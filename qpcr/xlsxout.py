"""极简 .xlsx 写出器（零依赖），支持表头加粗、列宽、数字格式、多工作表、
合并单元格，以及把 PNG 图片作为浮动对象嵌入工作表（drawing + media + rels）。"""

from __future__ import annotations

import zipfile
from xml.sax.saxutils import escape

# cellXfs 索引：
XF_GENERAL = 0
XF_BOLD = 1          # 加粗白字 + 蓝底 + 居中（表头）
XF_2DP = 2
XF_3DP = 3
XF_PCT = 4           # 0.00"%"（数值后追加百分号，不乘 100）
XF_BOLD_CENTER = 5
XF_6DP = 6           # 0.000000
XF_TITLE = 7         # 加粗居中 + 浅蓝底（分节标题行）

# 1 像素 = 9525 EMU（96 DPI）
PX_TO_EMU = 9525

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="2">
<numFmt numFmtId="164" formatCode="0.00&quot;%&quot;"/>
<numFmt numFmtId="165" formatCode="0.000000"/>
</numFmts>
<fonts count="3">
<font><sz val="11"/><name val="微软雅黑"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="微软雅黑"/></font>
<font><b/><sz val="11"/><name val="微软雅黑"/></font>
</fonts>
<fills count="4">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF2E75B6"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFDDEBF7"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="8">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="2" fillId="3" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _col_letter(idx: int) -> str:
    out = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def _cell_ref(row0: int, col0: int) -> str:
    return f"{_col_letter(col0)}{row0 + 1}"


def _merge_ref(r1: int, c1: int, r2: int, c2: int) -> str:
    return f"{_cell_ref(r1, c1)}:{_cell_ref(r2, c2)}"


def _sheet_xml(rows, widths=None, freeze_header=True,
               merges=None, drawing_rid: str | None = None) -> str:
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">']
    if freeze_header:
        parts.append('<sheetViews><sheetView workbookViewId="0">'
                     '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                     '</sheetView></sheetViews>')
    if widths:
        parts.append("<cols>")
        for i, w in enumerate(widths):
            parts.append(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>')
        parts.append("</cols>")
    parts.append("<sheetData>")
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            xf = None
            # 单元格可用 (value, xf_index) 元组指定样式
            if isinstance(value, (tuple, list)) and len(value) == 2:
                value, xf = value
            if value is None or value == "":
                continue
            ref = f"{_col_letter(c)}{r}"
            if isinstance(value, bool):
                cells.append(f'<c r="{ref}" s="{xf if xf is not None else XF_GENERAL}" t="b"><v>{int(value)}</v></c>')
            elif isinstance(value, (int, float)):
                style = xf if xf is not None else XF_GENERAL
                if xf is None and isinstance(value, float) and abs(value) < 1e9:
                    style = XF_3DP
                cells.append(f'<c r="{ref}" s="{style}"><v>{value!r}</v></c>')
            else:
                text = escape(str(value))
                cells.append(
                    f'<c r="{ref}" s="{xf if xf is not None else XF_GENERAL}" t="inlineStr">'
                    f'<is><t xml:space="preserve">{text}</t></is></c>')
        parts.append(f'<row r="{r}">{"".join(cells)}</row>')
    parts.append("</sheetData>")
    if merges:
        parts.append('<mergeCells count="{}">'.format(len(merges))
                     + "".join(f'<mergeCell ref="{m}"/>' for m in merges)
                     + "</mergeCells>")
    if drawing_rid:
        parts.append(f'<drawing r:id="{drawing_rid}"/>')
    parts.append("</worksheet>")
    return "".join(parts)


def _drawing_xml(entries) -> str:
    """entries: [{col,row,width,height, rid(=在本 drawing 内的 rId 序号), pic_id}]"""
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
           'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
           'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">']
    for e in entries:
        cx = int(round(e["width"] * PX_TO_EMU))
        cy = int(round(e["height"] * PX_TO_EMU))
        out.append(
            "<xdr:oneCellAnchor>"
            f"<xdr:from><xdr:col>{e['col']}</xdr:col><xdr:colOff>0</xdr:colOff>"
            f"<xdr:row>{e['row']}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
            f"<xdr:ext cx=\"{cx}\" cy=\"{cy}\"/>"
            "<xdr:pic>"
            "<xdr:nvPicPr>"
            f"<xdr:cNvPr id=\"{e['pic_id']}\" name=\"Picture {e['pic_id']}\"/>"
            "<xdr:cNvPicPr><a:picLocks noChangeAspect=\"1\"/></xdr:cNvPicPr>"
            "</xdr:nvPicPr>"
            "<xdr:blipFill>"
            f"<a:blip r:embed=\"rId{e['rid']}\"/>"
            "<a:stretch><a:fillRect/></a:stretch>"
            "</xdr:blipFill>"
            "<xdr:spPr>"
            f"<a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"{cx}\" cy=\"{cy}\"/></a:xfrm>"
            "<a:prstGeom prst=\"rect\"><a:avLst/></a:prstGeom>"
            "</xdr:spPr>"
            "</xdr:pic>"
            "<xdr:clientData/>"
            "</xdr:oneCellAnchor>")
    out.append("</xdr:wsDr>")
    return "".join(out)


def _rels_xml(items) -> str:
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for rid, typ, target in items:
        parts.append(f'<Relationship Id="{rid}" Type="{typ}" Target="{target}"/>')
    parts.append("</Relationships>")
    return "".join(parts)


def write_xlsx(path: str, sheets: list[dict]) -> str:
    """sheets: [{name, rows, widths, freeze, merges, images}]
    images: [{data(bytes), col, row, width, height}]（col/row 从 0 开始，单位像素）"""
    n = len(sheets)

    # 1) 收集全部媒体图片与每个工作表的 drawing
    media: list[bytes] = []
    sheet_drawings: dict[int, list[dict]] = {}   # sheet_index -> entries
    for si, s in enumerate(sheets):
        imgs = s.get("images") or []
        if not imgs:
            continue
        entries = []
        for img in imgs:
            entries.append({
                "col": int(img["col"]), "row": int(img["row"]),
                "width": int(img["width"]), "height": int(img["height"]),
                "media_idx": len(media),
            })
            media.append(img["data"])
        sheet_drawings[si] = entries

    # 2) [Content_Types].xml
    content_types = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
                     '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
                     '<Default Extension="xml" ContentType="application/xml"/>']
    if media:
        content_types.append('<Default Extension="png" ContentType="image/png"/>')
    content_types.append(
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>')
    content_types.append(
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>')
    for i in range(n):
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
            f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
    for k in range(len(sheet_drawings)):
        content_types.append(
            f'<Override PartName="/xl/drawings/drawing{k + 1}.xml" '
            f'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>')
    content_types.append("</Types>")

    # 3) workbook.xml
    wb_sheets = "".join(
        f'<sheet name="{escape(s["name"])}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
        for i, s in enumerate(sheets))
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f'<sheets>{wb_sheets}</sheets></workbook>')

    # 4) workbook.xml.rels（工作表 + 样式）
    wb_rels = []
    for i in range(n):
        wb_rels.append(
            (f"rId{i + 1}",
             "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
             f"worksheets/sheet{i + 1}.xml"))
    wb_rels.append(
        (f"rId{n + 1}",
         "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
         "styles.xml"))

    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" '
                 'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                 'Target="xl/workbook.xml"/></Relationships>')

    # 5) 每个 drawing 的映射（drawing 序号 k -> 其条目），分配 pic 内的 rId
    drawing_list = []   # [(sheet_index, entries_with_rid)]
    for k, (si, entries) in enumerate(sheet_drawings.items()):
        en = []
        for j, e in enumerate(entries):
            en.append({**e, "rid": j + 1, "pic_id": j + 1})
        drawing_list.append((si, en))

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "".join(content_types))
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", _rels_xml(wb_rels))
        zf.writestr("xl/styles.xml", STYLES)
        # 媒体图片
        for mi, data in enumerate(media):
            zf.writestr(f"xl/media/image{mi + 1}.png", data)
        # drawing 及其 rels
        for k, (_si, entries) in enumerate(drawing_list):
            zf.writestr(f"xl/drawings/drawing{k + 1}.xml", _drawing_xml(entries))
            drels = [(f"rId{e['rid']}",
                      "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                      f"../media/image{e['media_idx'] + 1}.png") for e in entries]
            zf.writestr(f"xl/drawings/_rels/drawing{k + 1}.xml.rels", _rels_xml(drels))
        # 工作表（含指向 drawing 的 rels）
        for i, s in enumerate(sheets):
            drawing_rid = None
            if i in sheet_drawings:
                # 找到该 sheet 对应的 drawing 序号
                k = next(idx for idx, (si, _e) in enumerate(drawing_list) if si == i)
                drawing_rid = "rId1"
                srels = [("rId1",
                          "http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing",
                          f"../drawings/drawing{k + 1}.xml")]
                zf.writestr(f"xl/worksheets/_rels/sheet{i + 1}.xml.rels", _rels_xml(srels))
            zf.writestr(f"xl/worksheets/sheet{i + 1}.xml",
                        _sheet_xml(s["rows"], s.get("widths"),
                                   s.get("freeze", True),
                                   s.get("merges"),
                                   drawing_rid))
    return path
