"""数据装载：把 CFX 导出的 Cq 表格与 .pcrd 原始数据合并成一个数据集。"""

from __future__ import annotations

import glob
import os
from dataclasses import dataclass, field

from .cqtable import load_cq_table
from .pcrd import PcrdRun, load_pcrd


@dataclass
class Dataset:
    cq_path: str = ""
    pcrd_path: str = ""
    wells: list[dict] = field(default_factory=list)      # {well,target,sample,content,cq,fluor}
    melt: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    melt_tm: dict[str, float] = field(default_factory=dict)
    amp: dict[str, list[tuple[int, float]]] = field(default_factory=dict)
    run_info: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    pcrd: PcrdRun | None = None

    @property
    def samples(self) -> list[str]:
        seen = {}
        for w in self.wells:
            s = (w.get("sample") or "").strip()
            if s and s not in seen:
                seen[s] = True
        return list(seen)

    @property
    def targets(self) -> list[str]:
        seen = {}
        for w in self.wells:
            t = (w.get("target") or "").strip()
            if t and t not in seen:
                seen[t] = True
        return list(seen)

    @property
    def has_melt(self) -> bool:
        return bool(self.melt)

    def title(self) -> str:
        info = self.run_info or {}
        for key in ("File Name", "文件名"):
            if info.get(key):
                return os.path.splitext(str(info[key]))[0]
        if self.pcrd_path:
            return os.path.splitext(os.path.basename(self.pcrd_path))[0]
        return os.path.splitext(os.path.basename(self.cq_path))[0]


def find_sibling_xlsx(pcrd_path: str):
    folder = os.path.dirname(pcrd_path)
    stem = os.path.splitext(os.path.basename(pcrd_path))[0]
    pattern = os.path.join(folder, "*.xlsx")
    ranked = []
    for p in glob.glob(pattern):
        name = os.path.basename(p).lower()
        if name.startswith("~$") or "amplification" in name:
            continue
        rank = None
        if stem.lower() in name and ("cq results" in name or "quantification cq" in name):
            rank = 0
        elif "cq results" in name or "quantification cq" in name:
            rank = 1
        elif stem.lower() in name and ("quantification" in name or "结果" in name):
            rank = 2
        if rank is not None:
            ranked.append((rank, p))
    return min(ranked)[1] if ranked else None


def find_sibling_cq_xlsx(path: str):
    """在同一目录中寻找真正的 Cq 结果表（排除 Amplification Results）。"""
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    ranked = []
    for p in glob.glob(os.path.join(folder, "*.xlsx")):
        name = os.path.basename(p).lower()
        if name.startswith("~$") or "amplification" in name:
            continue
        if "cq results" in name or "quantification cq" in name or "cq 结果" in name:
            ranked.append((0 if stem.lower() in name else 1, p))
    return min(ranked)[1] if ranked else None


def find_sibling_pcrd(xlsx_path: str):
    folder = os.path.dirname(xlsx_path)
    stem = os.path.splitext(os.path.basename(xlsx_path))[0]
    # 先按文件名前缀匹配
    for p in glob.glob(os.path.join(folder, "*.pcrd")):
        if os.path.splitext(os.path.basename(p))[0] in stem:
            return p
    cand = glob.glob(os.path.join(folder, "*.pcrd"))
    return cand[0] if len(cand) == 1 else None


def load_dataset(cq_path: str = "", pcrd_path: str = "") -> Dataset:
    ds = Dataset(cq_path=cq_path or "", pcrd_path=pcrd_path or "")

    cq_error = None
    if cq_path:
        try:
            wells, info = load_cq_table(cq_path)
            ds.wells = wells
            ds.run_info = info
        except Exception as exc:
            # 表格不可解析时，先试同目录下的 Cq 结果表，再退回 .pcrd 原始数据
            cq_error = exc
            mate = find_sibling_cq_xlsx(cq_path)
            if mate and os.path.normcase(mate) != os.path.normcase(cq_path):
                try:
                    wells, info = load_cq_table(mate)
                    ds.wells, ds.run_info, ds.cq_path = wells, info, mate
                    ds.warnings.append(
                        f"所选表格不含 Cq 数值，已自动改用同目录的 {os.path.basename(mate)}")
                    cq_error = None
                except Exception:
                    pass
            if cq_error is not None:
                ds.warnings.append(f"表格 {os.path.basename(cq_path)} 读取失败：{exc}")

    if pcrd_path:
        try:
            run = load_pcrd(pcrd_path)
            ds.pcrd = run
            ds.melt = run.melt
            ds.melt_tm = {w.well: w.melt_tm for w in run.wells if w.melt_tm}
            ds.amp = run.amp
            ds.warnings.extend(run.warnings)
            if not ds.wells:
                ds.wells = [{
                    "well": w.well, "target": w.target, "sample": w.sample,
                    "content": "Unkn", "cq": None, "fluor": w.fluor,
                } for w in run.wells]
                ds.warnings.append("仅载入了 .pcrd：该文件不含 CFX 计算的 Cq，"
                                   "请同时选择 Quantification Cq Results 表格。")
            # 补齐 run_info
            merged = {
                "File Name": os.path.basename(pcrd_path),
                "Run Started": run.run_started,
                "Run Ended": run.run_ended,
                "Base Serial Number": run.base_serial,
                "Optical Head Serial Number": run.optical_head,
                "CFX Maestro Version": run.software,
                "Protocol File Name": run.protocol_name,
                "Sample Vol": run.sample_volume,
                "Lid Temp": run.lid_temp,
            }
            for k, v in merged.items():
                if v and not ds.run_info.get(k):
                    ds.run_info[k] = v
        except Exception as exc:
            ds.warnings.append(f"读取 .pcrd 失败：{exc}")

    if not ds.wells:
        raise ValueError(str(cq_error) if cq_error else "没有可用的孔位数据。")
    return ds


def autoload(path: str) -> Dataset:
    """给一个文件（xlsx 或 pcrd），自动寻找同一目录下的配套文件。"""
    low = path.lower()
    if low.endswith(".pcrd"):
        mate = find_sibling_xlsx(path)
        return load_dataset(cq_path=mate or "", pcrd_path=path)
    if low.endswith((".xlsx", ".xlsm")):
        mate = find_sibling_pcrd(path)
        return load_dataset(cq_path=path, pcrd_path=mate or "")
    raise ValueError("请选择 .pcrd 或 .xlsx 文件。")
