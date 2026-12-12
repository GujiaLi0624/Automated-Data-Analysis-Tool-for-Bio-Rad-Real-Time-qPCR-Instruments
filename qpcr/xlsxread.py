"""最小可用的 .xlsx 读取器（不依赖 openpyxl）。

Bio-Rad CFX 导出的 xlsx 里，zip 条目名大小写不规范
（`[content_types].xml`、`xl/sharedstrings.xml`），且 workbook.xml 的
sheet 名是 "0"。本模块直接解析 OOXML，规避这些问题。
"""

from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _norm(name: str) -> str:
    return name.lower()


def _col_to_index(ref: str) -> int:
    m = re.match(r"([A-Z]+)", ref)
    if not m:
        return 0
    idx = 0
    for ch in m.group(1):
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def _row_of(ref: str) -> int:
    m = re.search(r"(\d+)", ref)
    return int(m.group(1)) if m else 0


class Workbook:
    def __init__(self, sheets: dict[str, list[list]]):
        self.sheets = sheets

    @property
    def sheet_names(self) -> list[str]:
        return list(self.sheets)

    def sheet(self, name_or_index=0) -> list[list]:
        if isinstance(name_or_index, int):
            return list(self.sheets.values())[name_or_index]
        return self.sheets[name_or_index]


def load_workbook(path_or_bytes) -> Workbook:
    if isinstance(path_or_bytes, (bytes, bytearray)):
        buf = io.BytesIO(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as fh:
            buf = io.BytesIO(fh.read())

    zf = zipfile.ZipFile(buf)
    names = {_norm(n): n for n in zf.namelist()}

    # 共享字符串
    shared: list[str] = []
    ss_name = names.get("xl/sharedstrings.xml")
    if ss_name:
        root = ET.fromstring(zf.read(ss_name))
        for si in root:
            shared.append("".join(t.text or "" for t in si.iter(NS + "t")))

    # 工作表清单
    wb_name = names.get("xl/workbook.xml")
    rels_name = names.get("xl/_rels/workbook.xml.rels")
    sheet_order: list[tuple[str, str]] = []   # (显示名, 文件路径)
    if wb_name and rels_name:
        rels = {}
        rroot = ET.fromstring(zf.read(rels_name))
        for rel in rroot:
            rid = rel.get("Id")
            target = rel.get("Target") or ""
            if target.startswith("/"):
                target = target.lstrip("/")
            elif not target.startswith("xl/"):
                target = "xl/" + target
            rels[rid] = target
        wroot = ET.fromstring(zf.read(wb_name))
        for sh in wroot.iter(NS + "sheet"):
            rid = None
            for k, v in sh.attrib.items():
                if k.endswith("id"):
                    rid = v
            display = sh.get("name") or ""
            target = rels.get(rid, "")
            if target in names:
                sheet_order.append((display, names[target]))
    if not sheet_order:
        for key, real in names.items():
            if key.startswith("xl/worksheets/sheet"):
                sheet_order.append((re.sub(r".*/sheet|\.xml$", "", key), real))

    sheets: dict[str, list[list]] = {}
    for display, real in sheet_order:
        data = _read_sheet(zf.read(real), shared)
        label = display if display and display not in sheets else (display or real)
        if label in sheets:
            label = f"{label} ({len(sheets) + 1})"
        sheets[label] = data
    return Workbook(sheets)


def _read_sheet(xml_bytes: bytes, shared: list[str]) -> list[list]:
    root = ET.fromstring(xml_bytes)
    rows: dict[int, dict[int, object]] = {}
    max_col = 0
    for row in root.iter(NS + "row"):
        for c in row.iter(NS + "c"):
            ref = c.get("r") or ""
            t = c.get("t")
            r = _row_of(ref)
            col = _col_to_index(ref)
            if not r:
                continue
            value: object = None
            if t == "inlineStr":
                is_el = c.find(NS + "is")
                if is_el is not None:
                    value = "".join(x.text or "" for x in is_el.iter(NS + "t"))
            else:
                v = c.find(NS + "v")
                if v is not None and v.text is not None:
                    if t == "s":
                        try:
                            value = shared[int(v.text)]
                        except (ValueError, IndexError):
                            value = v.text
                    elif t in ("str", "e"):
                        value = v.text
                    else:
                        try:
                            num = float(v.text)
                            value = int(num) if num.is_integer() and abs(num) < 1e15 else num
                        except ValueError:
                            value = v.text
            if value is not None and value != "":
                rows.setdefault(r, {})[col] = value
                max_col = max(max_col, col)

    if not rows:
        return []
    out: list[list] = []
    last = max(rows)
    for r in range(1, last + 1):
        cells = rows.get(r, {})
        out.append([cells.get(c, "") for c in range(max_col + 1)])
    return out
