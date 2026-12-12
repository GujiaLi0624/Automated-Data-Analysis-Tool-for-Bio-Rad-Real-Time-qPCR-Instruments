"""解析 Bio-Rad CFX (.pcrd) 实验文件：板设置、扩增曲线、溶解曲线、运行信息。"""

from __future__ import annotations

import io
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .zipcrypto import extract_payload

WELL_ROWS = "ABCDEFGH"


@dataclass
class WellInfo:
    well: str
    row: int
    col: int
    index: int              # 0..95，A01 起
    target: str = ""
    sample: str = ""
    fluor: str = ""
    content: str = ""
    cq: float | None = None
    melt_tm: float | None = None


@dataclass
class PcrdRun:
    path: str = ""
    file_name: str = ""
    run_started: str = ""
    run_ended: str = ""
    base_serial: str = ""
    optical_head: str = ""
    software: str = ""
    protocol_name: str = ""
    sample_volume: str = ""
    lid_temp: str = ""
    fluor_name: str = "SYBR"
    channel_position: int = 0
    rows: int = 8
    cols: int = 12
    wells: list[WellInfo] = field(default_factory=list)
    amp: dict[str, list[tuple[int, float]]] = field(default_factory=dict)   # well -> [(cycle, RFU)]
    melt: dict[str, list[tuple[float, float]]] = field(default_factory=dict)  # well -> [(T, RFU)]
    melt_step: int = -1
    pcrd_reads: int = 0
    warnings: list[str] = field(default_factory=list)


def _f(text, default=None):
    if text is None:
        return default
    text = text.strip()
    if not text or text.lower() in ("nan", "na", "-"):
        return default
    try:
        return float(text)
    except ValueError:
        return default


def _parse_well_name(well: str):
    m = re.match(r"([A-Za-z])\s*(\d+)", well.strip())
    if not m:
        return None
    return WELL_ROWS.index(m.group(1).upper()), int(m.group(2)) - 1


def load_pcrd(path: str) -> PcrdRun:
    payload = extract_payload(path)
    return parse_pcrd_bytes(payload, path)


def parse_pcrd_bytes(payload: bytes, path: str = "") -> PcrdRun:
    root = ET.parse(io.BytesIO(payload)).getroot()
    run = PcrdRun(path=path, file_name=os.path.basename(path) if path else "")

    ps = root.find("plateSetup2")
    if ps is not None:
        run.rows = int(ps.get("rows", "8") or 8)
        run.cols = int(ps.get("columns", "12") or 12)

    # ---- 荧光通道 ----
    dl = ps.find("dyeLayersList/dyeLayer") if ps is not None else None
    if dl is not None:
        run.fluor_name = dl.get("plateName", "SYBR") or "SYBR"
        fluor = dl.find("fluor")
        if fluor is not None:
            run.fluor_name = fluor.get("fluorName") or run.fluor_name
            try:
                run.channel_position = int(fluor.get("channelPosition") or 0)
            except ValueError:
                run.channel_position = 0

    # ---- 孔位信息 ----
    wells: list[WellInfo] = []
    if dl is not None:
        ws = dl.find("wellSamples")
        if ws is not None:
            for idx, w in enumerate(list(ws)):
                r, c = divmod(idx, run.cols)
                name = f"{WELL_ROWS[r]}{c + 1:02d}" if r < len(WELL_ROWS) else str(idx)
                wells.append(WellInfo(
                    well=name, row=r, col=c, index=idx,
                    target=(w.get("geneName") or "").strip(),
                    sample=(w.get("conditionName") or "").strip(),
                    content=(w.get("wellSampleType") or "").strip(),
                    fluor=run.fluor_name,
                ))
    well_by_index = {w.index: w for w in wells}
    well_by_name = {w.well: w for w in wells}

    # ---- 运行信息 (protocolRunInfo / RunReport) ----
    _read_run_info(root, run)

    # ---- plate reads ----
    pds = root.find("runData/plateReadDataVector")
    if pds is None:
        run.warnings.append("该文件不含原始读板数据（可能是模板文件），无法读取溶解曲线。")
        run.wells = wells
        return run

    step_temps: dict[int, list[float]] = {}
    cycles_by_step: dict[int, list[tuple[int, dict[int, float]]]] = {}

    n_ch = 6
    rd = root.find("runData")
    if rd is not None:
        try:
            n_ch = int(rd.get("channelCount") or 6)
        except ValueError:
            n_ch = 6

    reads = list(pds)
    run.pcrd_reads = len(reads)
    per_row = run.cols  # 每个通道按 (行 × 列) 顺序排列，行跨度等于列数

    for rw in reads:
        pr = rw.find("PlateRead")
        if pr is None:
            continue
        hdr = pr.find("Hdr/PlateReadDataHeader")
        if hdr is None:
            continue
        step = int(_f(hdr.findtext("Step"), 0) or 0)
        cyc = int(_f(hdr.findtext("Cycle"), 0) or 0)
        tmp = _f(hdr.findtext("BlockTmp"))
        par = pr.find("Data/PAr")
        if par is None or not par.text:
            continue
        vals = par.text.split(";")
        base = run.channel_position * (run.rows + 1) * run.cols
        row_vals: dict[int, float] = {}
        for idx, w in well_by_index.items():
            r, c = divmod(idx, run.cols)
            rec = base + r * per_row + c
            k = rec * 4
            if k + 3 < len(vals):
                try:
                    row_vals[idx] = float(vals[k])
                except ValueError:
                    pass
        if tmp is not None:
            step_temps.setdefault(step, []).append(tmp)
        cycles_by_step.setdefault(step, []).append((cyc, row_vals))

    # 选择扩增步骤：循环数最多、温度基本恒定的步骤
    amp_step = None
    melt_step = None
    best_amp = -1
    temp_span = {}
    for step, temps in step_temps.items():
        span = (max(temps) - min(temps)) if temps else 0.0
        temp_span[step] = span
        n = len(cycles_by_step.get(step, []))
        if span < 3.0 and n > best_amp:
            best_amp = n
            amp_step = step
    # 溶解步骤：温度单调上升且跨度 > 5 ℃、读板数 > 10
    for step, temps in step_temps.items():
        if len(temps) > 10 and (max(temps) - min(temps)) > 5.0:
            increasing = sum(1 for a, b in zip(temps, temps[1:]) if b >= a) >= len(temps) * 0.8
            if increasing:
                melt_step = step
                break

    run.melt_step = -1 if melt_step is None else melt_step

    for step, rows in cycles_by_step.items():
        if step == amp_step and amp_step is not None:
            for cyc, row_vals in rows:
                for idx, val in row_vals.items():
                    w = well_by_index.get(idx)
                    if w is not None:
                        run.amp.setdefault(w.well, []).append((cyc, val))
        if step == melt_step and melt_step is not None:
            temps = step_temps.get(step, [])
            for (cyc, row_vals), t in zip(rows, temps):
                for idx, val in row_vals.items():
                    w = well_by_index.get(idx)
                    if w is not None:
                        run.melt.setdefault(w.well, []).append((t, val))

    for k in run.amp:
        run.amp[k].sort(key=lambda p: p[0])
    for k in run.melt:
        run.melt[k].sort(key=lambda p: p[0])

    # 计算 Tm（-dF/dT 峰）
    for name, curve in run.melt.items():
        tm = melt_tm(curve)
        if name in well_by_name:
            well_by_name[name].melt_tm = tm

    if not run.melt:
        run.warnings.append("未在原始数据中找到溶解曲线（该次运行可能没有溶解步骤）。")
    if not run.amp:
        run.warnings.append("未在原始数据中找到扩增曲线。")

    run.wells = wells
    return run


def melt_tm(curve: list[tuple[float, float]]):
    """由 (-dF/dT) 主峰给出 Tm。curve 需按温度升序。"""
    if len(curve) < 5:
        return None
    smooth = _smooth([f for _, f in curve], 5)
    temps = [t for t, _ in curve]
    deriv = []
    for i in range(len(temps) - 1):
        dt = temps[i + 1] - temps[i]
        if dt <= 0:
            deriv.append(0.0)
        else:
            deriv.append(-(smooth[i + 1] - smooth[i]) / dt)
    if not deriv:
        return None
    peak = max(deriv)
    if peak <= 0:
        return None
    # 峰值温度用抛物线插值细化
    i = deriv.index(peak)
    t = temps[i]
    if 0 < i < len(deriv) - 1:
        y0, y1, y2 = deriv[i - 1], deriv[i], deriv[i + 1]
        denom = (y0 - 2 * y1 + y2)
        if denom != 0:
            delta = 0.5 * (y0 - y2) / denom
            if abs(delta) <= 1.0:
                t = temps[i] + delta * (temps[i + 1] - temps[i])
    return t


def _smooth(values: list[float], window: int) -> list[float]:
    if window <= 1 or len(values) < window:
        return list(values)
    half = window // 2
    out = []
    for i in range(len(values)):
        lo = max(0, i - half)
        hi = min(len(values), i + half + 1)
        seg = values[lo:hi]
        out.append(sum(seg) / len(seg))
    return out


def _read_run_info(root, run: PcrdRun) -> None:
    rr = root.find("runReport")
    info = {}
    if rr is not None:
        for el in rr.iter():
            if el.text and el.text.strip() and len(list(el)) == 0:
                info.setdefault(el.tag, el.text.strip())
    # RunInfo（协议运行信息）
    scope = root.find("protocolRunInfo")
    if scope is not None:
        for el in scope.iter():
            if el.text and el.text.strip() and len(list(el)) == 0:
                info.setdefault(el.tag, el.text.strip())

    proto = root.find("protocol2")
    if proto is not None:
        hdr = proto.find("header")
        if hdr is not None:
            run.protocol_name = hdr.get("name", "") or ""
        run.sample_volume = proto.get("volume", "") or ""
        run.lid_temp = proto.get("lidTemperature", "") or ""
        base_list = proto.find("protocol2BaseList")
        if base_list is not None and not run.protocol_name:
            run.protocol_name = "—"

    def pick(*keys):
        for k in keys:
            v = info.get(k)
            if v:
                return v
        return ""

    run.run_started = pick("RunStartTime", "StartTime", "RunStart", "Created", "startTime")
    run.run_ended = pick("RunEndTime", "EndTime", "RunEnd", "endTime")
    run.base_serial = pick("BaseSerialNumber", "BaseSerNum", "SerialNumber", "BaseUnitSerialNumber")
    run.optical_head = pick("OpticalHeadSerialNumber", "AlphaSerNum", "HeadSerialNumber")
    run.software = pick("ClientAppVersion", "SoftwareVersion", "Version")

    if not run.run_started:
        hdr = root.find("hardwareSoftwareInfo")
        if hdr is not None:
            run.software = run.software or hdr.get("productVersion", "")
