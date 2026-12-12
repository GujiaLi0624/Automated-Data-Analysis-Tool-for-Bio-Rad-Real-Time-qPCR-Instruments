"""读取 Bio-Rad CFX 导出的 "Quantification Cq Results" 表格。"""

from __future__ import annotations

import os
import re

from .xlsxread import load_workbook

# CFX 导出表头（中英文软件可能不同）
HEADER_ALIASES = {
    "well": ("well", "孔", "孔位", "well position"),
    "fluor": ("fluor", "dye", "荧光", "荧光染料"),
    "target": ("target", "gene", "基因", "靶标", "target name"),
    "content": ("content", "sample type", "类型", "内容", "孔类型"),
    "sample": ("sample", "sample name", "样本", "样本名", "样品"),
    "cq": ("cq", "ct", "cp", "阈值循环", "定量循环", "cq值", "ct值", "cq mean"),
    "cq_mean": ("cq mean", "ct mean", "cp mean", "平均cq", "平均ct"),
    "cq_sd": ("cq std. dev", "cq std dev", "ct sd", "cq 标准差", "标准差"),
}


def _norm(v) -> str:
    """归一化表头：去空格、去括号注释（如 Cq (dRn)）、转小写。"""
    text = str(v).strip().lower()
    text = re.sub(r"[（(].*?[)）]", "", text)
    return re.sub(r"\s+", "", text)


_ALIAS_MAP = {key: {_norm(a) for a in aliases} for key, aliases in HEADER_ALIASES.items()}


def _to_float(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        f = float(str(v).strip())
        return f if f == f else None  # 过滤 NaN
    except ValueError:
        return None


def load_cq_table(path: str):
    """返回 (wells, run_info)。wells 为 dict 列表。"""
    wb = load_workbook(path)

    # 同一导出文件里可能同时含 Amplification Results 和 Cq Results 两张表，
    # 按“有数值 Cq 的行数”择优，避免选中全空 Cq 的扩增表。
    best = None          # (score, rows, hdr_row, colmap)
    for name in wb.sheet_names:
        rows = wb.sheet(name)
        found = _find_header(rows)
        if found is None:
            continue
        hdr_row, colmap = found
        score = 0
        for row in rows[hdr_row + 1:]:
            idx = colmap.get("cq", colmap.get("cq_mean"))
            cq = _to_float(row[idx]) if (idx is not None and idx < len(row)) else None
            if cq is None and "cq" in colmap and "cq_mean" in colmap:
                idx2 = colmap["cq_mean"]
                cq = _to_float(row[idx2]) if idx2 < len(row) else None
            if cq is not None:
                score += 1
        if best is None or score > best[0]:
            best = (score, rows, hdr_row, colmap)

    if best is None:
        raise ValueError(_not_cq_table_message(wb))
    if best[0] == 0:
        raise ValueError(
            "该表格中没有可用的 Cq 数值。\n\n"
            "它可能是 Bio-Rad CFX 导出的 “Quantification Amplification Results”"
            "（扩增数据），而不是 “Quantification Cq Results”。\n"
            "请选择文件名中带 Quantification Cq Results 的那份 xlsx；"
            "或直接打开 .pcrd 原始文件，程序会自动配对。")

    sheet = best[1]
    hdr_row, colmap = best[2], best[3]
    wells = []
    for row in sheet[hdr_row + 1:]:
        def get(key):
            i = colmap.get(key)
            if i is None or i >= len(row):
                return ""
            return row[i]

        well = str(get("well")).strip()
        if not well and "cq" in colmap:
            # 部分导出没有孔位列，用行号代替，保证记录不丢失
            well = f"R{len(wells) + 1}"
        if not well:
            continue
        target = str(get("target")).strip()
        sample = str(get("sample")).strip()
        cq = _to_float(get("cq"))
        if cq is None:
            cq = _to_float(get("cq_mean"))
        wells.append({
            "well": well,
            "fluor": str(get("fluor")).strip(),
            "target": target,
            "sample": sample,
            "content": str(get("content")).strip(),
            "cq": cq,
            "target_raw": target,
        })

    run_info = _read_run_info(wb)
    return wells, run_info


def _find_header(rows):
    for ri, row in enumerate(rows[:80]):
        labels = [_norm(c) for c in row]
        if not labels:
            continue
        has_well = any(l in _ALIAS_MAP["well"] for l in labels)
        has_cq = any(l in _ALIAS_MAP["cq"] or l in _ALIAS_MAP["cq_mean"] for l in labels)
        has_sample = any(l in _ALIAS_MAP["target"] or l in _ALIAS_MAP["sample"] for l in labels)
        if has_cq and (has_well or has_sample):
            colmap = {}
            for ci, label in enumerate(labels):
                for key, aliases in _ALIAS_MAP.items():
                    if label in aliases and key not in colmap:
                        colmap[key] = ci
            return ri, colmap
    return None


def _not_cq_table_message(wb) -> str:
    """载入失败时给出工作表清单与首行内容，便于判断选错了文件。"""
    lines = []
    for name in wb.sheet_names[:6]:
        rows = wb.sheet(name)
        first = next(
            ([str(c) for c in row if str(c).strip()] for row in rows[:5]
             if any(str(c).strip() for c in row)),
            [],
        )
        preview = " | ".join(first[:8]) or "（空表）"
        lines.append(f"  · {name}：{preview}")
    return (
        "未在表格中找到 Cq 结果表头（Well / Target / Cq 等列）。\n\n"
        "请确认选择的是 Bio-Rad CFX 导出的“Quantification Cq Results”表，"
        "而不是其他 Excel（例如本程序导出的分析结果表）。\n\n"
        "检测到的工作表及首行内容：\n" + "\n".join(lines)
    )


def _read_run_info(wb) -> dict:
    info = {}
    for name in wb.sheet_names:
        rows = wb.sheet(name)
        if not rows:
            continue
        hit = 0
        for row in rows[:30]:
            if len(row) < 2:
                continue
            k = str(row[0]).strip()
            if not k:
                continue
            if k.lower() in ("file name", "run started", "run ended", "base serial number",
                             "cfx maestro version", "protocol file name", "plate setup file name",
                             "sample vol", "lid temp", "optical head serial number"):
                info[k] = str(row[1]).strip()
                hit += 1
        if hit >= 3:
            info["_sheet"] = name
            break
    return info


def guess_run_name(path: str) -> str:
    base = os.path.basename(path)
    m = re.match(r"(.+?)_\d{4}-\d{2}-\d{2}", base)
    if m:
        return m.group(1)
    return os.path.splitext(base)[0]
