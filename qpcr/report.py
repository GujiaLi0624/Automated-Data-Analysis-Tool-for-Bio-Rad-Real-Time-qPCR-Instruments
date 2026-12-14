"""实验报告生成（自包含 HTML，可直接打印为 PDF）与结果 Excel 导出。"""

from __future__ import annotations

import base64
import datetime
import html
import os

from . import charts as ch
from .analysis import mean, stdev
from .xlsxout import (write_xlsx, XF_BOLD, XF_TITLE, XF_6DP, XF_PCT, XF_GENERAL)


def _fmt(v, nd=3, dash="—"):
    if v is None:
        return dash
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def _b64(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def build_report(dataset, result, out_dir: str, title: str = "",
                 melt_wells: set[str] | None = None) -> str:
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    title = title or dataset.title()
    images = os.path.join(out_dir, f"图表_{stamp}")
    os.makedirs(images, exist_ok=True)

    # ---- 图表 ----
    bar_png = ch.bar_chart(result, result.settings.control_group)
    if bar_png:
        ch.save_png(bar_png, os.path.join(images, "相对表达量柱形图.png"))

    well_meta = {w["well"]: w for w in dataset.wells}
    st = result.settings
    labels = {}
    for well, w in well_meta.items():
        t = (w.get("target") or "").strip()
        s = (w.get("sample") or "").strip()
        if t and s:
            labels[well] = f"{s} ({well})"

    use_wells = set()
    for row in result.rep_rows:
        use_wells.update(row.wells)
    used_samples = set(result.sample_ref)

    # ---- 按基因分别出图：每个基因 扩增曲线 + 溶解曲线 + 溶解峰(Melt Peak) ----
    gene_blocks = []
    gene_order = ([st.ref_gene] if st.ref_gene else []) + list(st.targets)

    def _gene_img(png: bytes, alt: str) -> str:
        return (f'<img alt="{alt}" src="{_b64(png)}">'
                if png else f'<p class="note">无{alt}</p>')

    for gene in gene_order:
        gw = {w["well"] for w in dataset.wells
              if (w.get("target") or "").strip() == gene
              and ((w.get("sample") or "").strip() in used_samples or not used_samples)}
        if melt_wells is not None:
            gw &= set(melt_wells)
        if not gw:
            continue
        amp_curves = {w: c for w, c in dataset.amp.items() if w in gw}
        melt_curves = {w: c for w, c in dataset.melt.items() if w in gw}
        amp_png = ch.amp_chart(amp_curves, labels, title=f"扩增曲线 · {gene}") if amp_curves else b""
        melt_png = ch.melt_curve_chart(melt_curves, labels, f"溶解曲线 · {gene}") if melt_curves else b""
        peak_png = (ch.melt_peak_chart(melt_curves, labels,
                                       title=f"溶解峰 (Melt Peak) · {gene}")
                    if melt_curves else b"")
        if not amp_png and not melt_png and not peak_png:
            continue
        if amp_png:
            ch.save_png(amp_png, os.path.join(images, f"扩增曲线_{gene}.png"))
        if melt_png:
            ch.save_png(melt_png, os.path.join(images, f"溶解曲线_{gene}.png"))
        if peak_png:
            ch.save_png(peak_png, os.path.join(images, f"溶解峰_{gene}.png"))
        tms = [dataset.melt_tm[w] for w in gw if w in (dataset.melt_tm or {})]
        tm_txt = (f"Tm {min(tms):.2f}–{max(tms):.2f} ℃（{len(tms)} 个孔）"
                  if tms else "无 Tm 数据")
        cells = "".join(
            f"<div>{_gene_img(png, alt)}</div>"
            for png, alt in ((amp_png, "扩增曲线"),
                             (melt_png, "溶解曲线"),
                             (peak_png, "溶解峰 Melt Peak")))
        gene_blocks.append(
            f'<h3>{html.escape(gene)}</h3>'
            f'<div class="grid3">{cells}</div>'
            f'<p class="note">{html.escape(tm_txt)}</p>')

    # ---- 结果表 ----
    rows_html = []
    for row in result.table:
        if row["type"] == "rep":
            cls = ' class="ctrl"' if row["is_control"] else ""
            rows_html.append(
                f"<tr{cls}><td>{html.escape(row['target'])}</td>"
                f"<td>{html.escape(row['sample'])}</td>"
                f"<td>{html.escape(row['group'])}</td>"
                f"<td>{row['n']}</td>"
                f"<td>{_fmt(row['ref_ct'], 2)}</td>"
                f"<td>{_fmt(row['target_ct'], 2)}</td>"
                f"<td>{_fmt(row.get('cq_sd'), 2)}</td>"
                f"<td>{_fmt(row.get('cq_cv'), 1)}%</td>"
                f"<td>{_fmt(row['dct'], 2)}</td>"
                f"<td>{_fmt(row['ddct'], 2)}</td>"
                f"<td>{_fmt(row['rel'], 3)}</td>"
                f"<td>{_fmt(row['diff_pct'], 1)}%</td>"
                "<td></td><td></td></tr>")
        else:
            rows_html.append(
                f'<tr class="sum"><td colspan="6">{html.escape(row["target"])} — '
                f'{html.escape(row["group"])} 汇总（{row["n"]} 个样本）</td>'
                f"<td>{_fmt(row.get('cq_sd'), 2)}</td>"
                f"<td>{_fmt(row.get('cq_cv'), 1)}%</td>"
                f"<td>{_fmt(row['dct'], 2)}</td>"
                f"<td>{_fmt(row['ddct'], 2)}</td>"
                f"<td><b>{_fmt(row['mean'], 3)}</b></td>"
                f"<td></td>"
                f"<td><b>{_fmt(row['mean'], 3)}</b></td>"
                f"<td>{_fmt(row['sd'], 3)}</td></tr>")

    # ---- 详细计算过程：逐重复孔计算，再对重复孔求平均/SD/CV（同 Excel 模板）----
    calc_blocks = []
    for gene in st.targets:
        grows = [r for r in result.rep_rows if r.target == gene]
        if not grows:
            continue
        base = result.control_dct.get(gene)
        base_txt = f"{base:.3f}" if base is not None else "—"
        body = []
        for r in sorted(grows, key=lambda x: (x.group != st.control_group, x.sample)):
            refs = r.ref_ct if r.ref_ct is not None else 0.0
            per_rel = []          # 每个重复孔的 2^-ΔΔCt
            block = []
            for cq in (r.cqs or [r.target_ct]):
                dct = cq - refs
                ddct = dct - (base or 0.0)
                rel = 2 ** (-ddct)
                per_rel.append(rel)
                block.append(
                    f"<td>{_fmt(cq, 3)}</td><td>{_fmt(dct, 3)}</td>"
                    f"<td>{_fmt(ddct, 3)}</td><td>{_fmt(rel, 4)}</td>")
            m = mean(per_rel)
            sd = stdev(per_rel)
            cv = (sd / m * 100.0) if (sd is not None and m) else None
            n = len(block)
            for i, cells in enumerate(block):
                row = "<tr>" + cells
                if i == 0:
                    row = ("<tr>"
                           f'<td rowspan="{n}">{html.escape(gene)}</td>'
                           f'<td rowspan="{n}">{html.escape(r.sample)}</td>'
                           f'<td rowspan="{n}">{_fmt(r.ref_ct, 3)}</td>' + cells)
                if i == n - 1:
                    row += (f"<td>{_fmt(m, 4)}</td>"
                            f"<td>{_fmt(sd, 4)}</td>"
                            f"<td>{_fmt(cv, 2)}%</td>")
                body.append(row + "</tr>")
        calc_blocks.append(
            f"<h3>{html.escape(gene)}（ΔΔCt 基准：{base_txt}）</h3>"
            f'<table><thead><tr><th>Primer</th><th>样品</th><th>内参基因 (CT)</th>'
            f"<th>目的基因 (ct)</th><th>ΔCT</th><th>ΔΔCT</th><th>2<sup>-ΔΔCT</sup></th>"
            f"<th>2<sup>-ΔΔCT</sup> 平均值</th><th>标准偏差</th><th>CV 值</th></tr></thead>"
            f"<tbody>{''.join(body)}</tbody></table>")

    warn_html = ""
    if result.warnings or dataset.warnings:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in list(dataset.warnings) + list(result.warnings))
        warn_html = f'<div class="warn"><b>数据提示</b><ul>{items}</ul></div>'

    info = dataset.run_info or {}
    info_rows = "".join(
        f"<tr><th>{html.escape(str(k))}</th><td>{html.escape(str(v))}</td></tr>"
        for k, v in info.items() if v and not str(k).startswith("_"))

    groups_html = "".join(
        f"<tr><td>{html.escape(s)}</td><td>{html.escape(st.groups.get(s, '未分组'))}</td></tr>"
        for s in dataset.samples if s not in st.exclude_samples)

    tm_rows = []
    raw_rows = []
    for w in sorted(dataset.wells, key=lambda x: x.get("well", "")):
        well = w.get("well", "")
        target = (w.get("target") or "").strip()
        sample = (w.get("sample") or "").strip()
        cq = w.get("cq")
        if not target and not sample:
            continue                      # 空孔不入表
        if cq is not None and abs(cq) < 1e-9:
            cq = None                     # 0 表示未检出
        cls = ' class="ctrl"' if sample == st.control_sample else ""
        raw_rows.append(
            f"<tr{cls}><td>{html.escape(well)}</td><td>{html.escape(sample or '—')}</td>"
            f"<td>{html.escape(target or '—')}</td>"
            f"<td>{html.escape(st.groups.get(sample, '未分组') if sample else '—')}</td>"
            f"<td>{_fmt(cq, 2)}</td></tr>")
        tm = dataset.melt_tm.get(well)
        if tm is None:
            continue
        tm_rows.append(
            f"<tr><td>{html.escape(well)}</td><td>{html.escape(target)}</td>"
            f"<td>{html.escape(sample)}</td><td>{_fmt(tm, 2)}</td></tr>")

    img_bar = _b64(bar_png) if bar_png else ""

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>qPCR 相对表达量分析报告 - {html.escape(title)}</title>
<style>
  :root {{ --line:#D8DEE9; --head:#2E75B6; }}
  @page {{ size: A4; margin: 14mm 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: "Microsoft YaHei","微软雅黑",Segoe UI,sans-serif; color:#1F2430;
         margin:0; padding:32px 40px 60px; background:#F5F7FA; }}
  .page {{ background:#fff; max-width:1180px; margin:0 auto; padding:36px 44px 48px;
           box-shadow:0 2px 18px rgba(0,0,0,.08); }}
  h1 {{ font-size:24px; margin:0 0 6px; color:#17365D; }}
  .sub {{ color:#66707F; font-size:13px; margin-bottom:22px; }}
  h2 {{ font-size:16px; margin:30px 0 12px; padding-left:10px; border-left:4px solid var(--head);
        color:#17365D; }}
  h3 {{ font-size:14px; margin:20px 0 8px; color:#2E5A88; }}
  table {{ border-collapse:collapse; width:100%; font-size:12.5px; }}
  th, td {{ border:1px solid var(--line); padding:6px 8px; text-align:center; }}
  th {{ background:#EAF1F9; font-weight:600; color:#17365D; }}
  thead th {{ position:sticky; top:0; }}
  tr.ctrl td {{ background:#FFF9E6; }}
  tr.sum td {{ background:#F0F4FA; font-weight:600; }}
  table.info th {{ width:210px; text-align:left; background:#F7F9FC; font-weight:600; }}
  table.info td {{ text-align:left; }}
  img {{ width:100%; border:1px solid var(--line); border-radius:4px; background:#fff; }}
  .warn {{ background:#FFF7E6; border:1px solid #FFD591; padding:10px 16px; font-size:13px;
           border-radius:4px; margin:16px 0; }}
  .warn ul {{ margin:6px 0 0 18px; padding:0; }}
  .note {{ font-size:12px; color:#66707F; line-height:1.7; }}
  .grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; }}
  .grid3 {{ display:grid; grid-template-columns:1fr 1fr 1fr; gap:14px; }}
  @media print {{ body {{ background:#fff; padding:0; }} .page {{ box-shadow:none; padding:0; }}
                  h2 {{ page-break-after:avoid; }} table,img {{ page-break-inside:avoid; }} }}
</style></head><body><div class="page">
<h1>qPCR 相对表达量分析报告</h1>
<div class="sub">数据文件：{html.escape(dataset.title())}　|　生成时间：
{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}</div>

<h2>一、分析方法</h2>
<p class="note">
内参基因：<b>{html.escape(st.ref_gene)}</b>；目的基因：<b>{html.escape('、'.join(st.targets) or '—')}</b>；
对照组：<b>{html.escape(st.control_group or '—')}</b>；校准样本：<b>{html.escape(st.control_sample or '未指定（以对照组均值为基准）')}</b>。<br>
计算方式：每个（样本 × 基因）的重复孔 Cq 先取均值 → ΔCt = Cq<sub>目的基因均值</sub> − Cq<sub>同一样本内参均值</sub>
→ ΔΔCt = ΔCt<sub>样本</sub> − ΔCt<sub>校准样本</sub>（同一目的基因）→ 相对表达量 = 2<sup>−ΔΔCt</sup>，
表达量差值(%) = (1 − 2<sup>−ΔΔCt</sup>) × 100。<br>
<b>重复孔一致性（CV）</b>：计算过程中的 CV = 同一（样本 × 基因）各<u>重复孔 2<sup>−ΔΔCt</sup></u>
的标准偏差 ÷ 平均值 × 100%，用于判断 3 个重复孔是否相差过大，一般 CV ≤ 2% 视为可接受；
结果表中的「重复孔 Cq SD / CV」则直接反映重复孔 Cq 的一致性。
柱形图误差线为组内样本 2<sup>−ΔΔCt</sup> 的标准偏差（n−1），散点为组内每个样本的实测值。
</p>
{warn_html}

<h2>二、相对表达量柱形图（含散点与误差线）</h2>
{('<img alt="相对表达量" src="' + img_bar + '">') if img_bar else '<p class="note">（无可用数据）</p>'}
<p class="note">柱高为该组 2<sup>−ΔΔCt</sup> 均值，误差线为组内标准偏差，散点为组内每个样本的 2<sup>−ΔΔCt</sup>。</p>

<h2>三、详细计算过程</h2>
<p class="note">
按下表逐<u>重复孔</u>计算（公式同 Excel 模板）：<br>
① 内参基因 (CT) = 该样本内参基因各重复孔 Cq 的均值（每个样本一个值）；<br>
② ΔCT = 该重复孔目的基因 ct − 内参基因 CT；<br>
③ ΔΔCT = 该孔 ΔCT − 基准值（基准 = 校准样本各重复孔 ΔCT 的平均值，每个基因单独取）；<br>
④ 2<sup>-ΔΔCT</sup> = 2 的 −ΔΔCT 次方；<br>
⑤ 2<sup>-ΔΔCT</sup> 平均值 / 标准偏差 / CV 值 = 该样本全部重复孔 2<sup>-ΔΔCT</sup> 的均值、
样本标准差（n−1）与变异系数（CV = 标准偏差 ÷ 平均值 × 100%），用于判断 3 个重复孔是否相差过大。
</p>
{''.join(calc_blocks) or '<p class="note">无可用数据。</p>'}

<h2>四、相对表达量结果表</h2>
<table>
<thead><tr><th>目的基因</th><th>样本</th><th>分组</th><th>重复数</th>
<th>内参基因 Cq</th><th>目的基因 Cq</th><th>重复孔 Cq SD</th><th>重复孔 Cq CV</th>
<th>ΔCt</th><th>ΔΔCt</th><th>2<sup>-ΔΔCt</sup></th>
<th>表达量差值(%)</th><th>组均值</th><th>组内 SD</th></tr></thead>
<tbody>{''.join(rows_html)}</tbody></table>
<p class="note">Cq 为同一（样本 × 基因）重复孔的均值；浅黄色行属于对照组；灰色汇总行为该组内样本统计值
（组内 SD 为 2<sup>-ΔΔCt</sup> 的标准偏差，重复孔 Cq SD/CV 为该组内各样本的平均值）。</p>

<h2>五、各基因的扩增曲线、溶解曲线与溶解峰（Melt Peak）</h2>
{''.join(gene_blocks) or '<p class="note">未载入 .pcrd 原始数据，无法绘制扩增/溶解曲线。</p>'}

<h2>六、原始 Cq 结果表</h2>
<p class="note">直接取自 CFX 导出的 Cq 结果表（逐孔原始值，未做任何换算）；浅黄色行为校准样本。</p>
<table>
<thead><tr><th>孔位</th><th>样本</th><th>目的基因</th><th>分组</th><th>Cq 值</th></tr></thead>
<tbody>{''.join(raw_rows) or '<tr><td colspan="5">无数据</td></tr>'}</tbody></table>

<h2>七、Tm 值汇总</h2>
<table><thead><tr><th>孔位</th><th>目的基因</th><th>样本</th><th>Tm (℃)</th></tr></thead>
<tbody>{''.join(tm_rows) or '<tr><td colspan="4">无数据</td></tr>'}</tbody></table>

<h2>八、运行信息与分组</h2>
<div class="grid2">
<table class="info"><thead><tr><th>运行信息</th><th>值</th></tr></thead><tbody>{info_rows}</tbody></table>
<table class="info"><thead><tr><th>样本</th><th>分组</th></tr></thead><tbody>{groups_html}</tbody></table>
</div>

<p class="note" style="margin-top:28px">本报告由 qPCR 分析程序自动生成。Cq 值取自 Bio-Rad CFX
“Quantification Cq Results”导出表，溶解曲线与 Tm 取自 .pcrd 原始下机数据。</p>
</div></body></html>"""

    report_path = os.path.join(out_dir, f"qPCR分析报告_{stamp}.html")
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return report_path


def export_excel(dataset, result, path: str) -> str:
    st = result.settings
    head = ["目的基因", "样本", "分组", "重复孔数", "内参基因", "内参基因 Cq", "目的基因 Cq",
            "重复孔 Cq SD", "重复孔 Cq CV(%)", "ΔCt", "ΔΔCt", "2^-ΔΔCt", "表达量差值(%)",
            "组均值 2^-ΔΔCt", "组内 SD", "组内平均重复孔 CV(%)"]
    rows = [head]
    for row in result.table:
        if row["type"] == "rep":
            rows.append([row["target"], row["sample"], row["group"], row["n"],
                         st.ref_gene,
                         round(row["ref_ct"], 3) if row["ref_ct"] is not None else "",
                         round(row["target_ct"], 3) if row["target_ct"] is not None else "",
                         round(row["cq_sd"], 3) if row.get("cq_sd") is not None else "",
                         round(row["cq_cv"], 2) if row.get("cq_cv") is not None else "",
                         round(row["dct"], 3) if row["dct"] is not None else "",
                         round(row["ddct"], 3) if row["ddct"] is not None else "",
                         round(row["rel"], 4) if row["rel"] is not None else "",
                         round(row["diff_pct"], 1) if row["diff_pct"] is not None else "",
                         "", "", ""])
        else:
            rows.append([row["target"], "组内汇总", row["group"], row["n"],
                         st.ref_gene, "", "",
                         round(row["cq_sd"], 3) if row.get("cq_sd") is not None else "",
                         round(row["cq_cv"], 2) if row.get("cq_cv") is not None else "",
                         round(row["dct"], 3) if row["dct"] is not None else "",
                         round(row["ddct"], 3) if row["ddct"] is not None else "",
                         "",
                         "",
                         round(row["mean"], 4) if row["mean"] is not None else "",
                         round(row["sd"], 4) if row["sd"] is not None else "",
                         round(row["cv"], 2) if row.get("cv") is not None else ""])

    summary = [["目的基因", "分组", "n", "2^-ΔΔCt 平均值", "组内 SD",
                "平均重复孔 Cq CV(%)", "均值-标准偏差", "均值+标准偏差"]]
    for gr in result.group_rows:
        lo = (gr.mean - gr.sd) if (gr.mean is not None and gr.sd is not None) else ""
        hi = (gr.mean + gr.sd) if (gr.mean is not None and gr.sd is not None) else ""
        summary.append([gr.target, gr.group, gr.n,
                        round(gr.mean, 4) if gr.mean is not None else "",
                        round(gr.sd, 4) if gr.sd is not None else "",
                        round(gr.cv, 2) if gr.cv is not None else "",
                        round(lo, 4) if lo != "" else "",
                        round(hi, 4) if hi != "" else ""])

    ct = [["孔位", "目的基因", "样本", "分组", "Cq", "Tm(℃)"]]
    for w in dataset.wells:
        ct.append([w.get("well", ""), w.get("target", ""), w.get("sample", ""),
                   st.groups.get((w.get("sample") or "").strip(), ""),
                   w.get("cq") if w.get("cq") is not None else "",
                   round(dataset.melt_tm[w["well"]], 2) if w.get("well") in dataset.melt_tm else ""])

    info = [["运行信息", "值"]]
    for k, v in (dataset.run_info or {}).items():
        if v and not str(k).startswith("_"):
            info.append([k, v])
    info.append([])
    info.append(["内参基因", st.ref_gene])
    info.append(["对照组", st.control_group])
    info.append(["校准样本", st.control_sample])
    info.append(["目的基因", "、".join(st.targets)])

    write_xlsx(path, [
        {"name": "相对表达量", "rows": rows,
         "widths": [14, 14, 12, 10, 12, 12, 12, 16, 16, 10, 10, 12, 14, 16, 12, 18]},
        {"name": "分组统计", "rows": summary, "widths": [14, 14, 8, 16, 12, 10, 16, 16]},
        {"name": "Cq与Tm", "rows": ct, "widths": [8, 14, 14, 12, 10, 10]},
        {"name": "运行信息", "rows": info, "widths": [26, 60]},
    ])
    return path


# ---------------- 图表汇总 Excel（计算表 + 柱形图 + Melt Peak） ----------------

_HEAD_CALC = ["Primer", "样品", "内参基因(CT)", "目的基因(ct)", "ΔCt", "ΔΔCt",
              "2^-ΔΔCt", "2^-ΔΔCt平均值", "标准偏差", "CV值"]


def _a1(row0: int, col0: int) -> str:
    out = ""
    c = col0 + 1
    while c:
        c, rem = divmod(c - 1, 26)
        out = chr(65 + rem) + out
    return f"{out}{row0 + 1}"


def _mg(r1: int, c1: int, r2: int, c2: int) -> str:
    return f"{_a1(r1, c1)}:{_a1(r2, c2)}"


def _gene_wells(dataset, result, gene: str, melt_wells) -> set[str]:
    """该基因在当前结果中涉及的孔位（受样本勾选 / melt_wells 过滤）。"""
    used_samples = set(result.sample_ref)
    gw = {w["well"] for w in dataset.wells
          if (w.get("target") or "").strip() == gene
          and ((w.get("sample") or "").strip() in used_samples or not used_samples)}
    if melt_wells is not None:
        gw &= set(melt_wells)
    return gw


def _well_labels(dataset) -> dict[str, str]:
    labels = {}
    for w in dataset.wells:
        well = w.get("well")
        t = (w.get("target") or "").strip()
        s = (w.get("sample") or "").strip()
        if well and t and s:
            labels[well] = f"{s} ({well})"
    return labels


def export_charts_excel(dataset, result, path: str,
                        melt_wells: set[str] | None = None) -> str:
    """导出一个专注的 Excel：每个目的基因一块——
    顶部为「详细计算过程」表（逐重复孔），其下左侧为 2^-ΔΔCt 柱形图、
    右侧为 Melt Peak（溶解峰）曲线，布局参考用户模板。"""
    st = result.settings
    labels = _well_labels(dataset)

    rows: list[list] = []
    merges: list[str] = []
    images: list[dict] = []
    cur = 0  # 当前写入行（0 基）

    ncol = len(_HEAD_CALC)

    for gene in st.targets:
        grows = [r for r in result.rep_rows if r.target == gene]
        if not grows:
            continue
        base = result.control_dct.get(gene)
        base_txt = f"{base:.3f}" if base is not None else "—"

        # 分节标题行（合并整行）
        rows.append([(f"{gene}（ΔΔCt 基准：{base_txt}）", XF_TITLE)] + [None] * (ncol - 1))
        merges.append(_mg(cur, 0, cur, ncol - 1))
        cur += 1

        # 表头行
        rows.append([(h, XF_BOLD) for h in _HEAD_CALC])
        cur += 1

        data_start = cur
        grows_sorted = sorted(grows, key=lambda x: (x.group != st.control_group, x.sample))
        for r in grows_sorted:
            refs = r.ref_ct if r.ref_ct is not None else 0.0
            cqs = r.cqs or [r.target_ct]
            per_rel = []
            block = []
            for cq in cqs:
                dct = cq - refs
                ddct = dct - (base or 0.0)
                rel = 2 ** (-ddct)
                per_rel.append(rel)
                block.append((cq, dct, ddct, rel))
            m = mean(per_rel)
            sd = stdev(per_rel)
            cv = (sd / m * 100.0) if (sd is not None and m) else None
            nrep = len(block)
            sample_start = cur
            for i, (cq, dct, ddct, rel) in enumerate(block):
                row = [None] * ncol
                if i == 0:
                    # 仅在该样本首行写 Primer/样品/内参CT 及均值/SD/CV，其余行留空
                    row[0] = (gene, XF_GENERAL)
                    row[1] = (r.sample, XF_GENERAL)
                    row[2] = (round(refs, 6), XF_6DP) if r.ref_ct is not None else ("—", XF_GENERAL)
                    row[7] = (round(m, 6), XF_6DP) if m is not None else ""
                    row[8] = (round(sd, 6), XF_6DP) if sd is not None else ""
                    row[9] = (round(cv, 2), XF_PCT) if cv is not None else ""
                row[3] = (round(cq, 6), XF_6DP)
                row[4] = (round(dct, 6), XF_6DP)
                row[5] = (round(ddct, 6), XF_6DP)
                row[6] = (round(rel, 6), XF_6DP)
                rows.append(row)
                cur += 1
            if nrep > 1:
                # 样品 / 内参基因(CT) 纵向合并
                merges.append(_mg(sample_start, 1, sample_start + nrep - 1, 1))
                merges.append(_mg(sample_start, 2, sample_start + nrep - 1, 2))
        # Primer 列在本基因全部数据行合并
        if cur - data_start > 1:
            merges.append(_mg(data_start, 0, cur - 1, 0))

        # 下方两图：左柱形图、右 Melt Peak（空一行后开始）
        chart_row = cur + 1
        bar_png = ch.bar_chart(result, st.control_group, only_target=gene)
        if bar_png:
            images.append({"data": bar_png, "col": 0, "row": chart_row,
                           "width": 400, "height": 300})
        gw = _gene_wells(dataset, result, gene, melt_wells)
        melt_curves = {w: c for w, c in dataset.melt.items() if w in gw}
        peak_png = (ch.melt_peak_chart(melt_curves, labels, title=f"Melt Peak · {gene}")
                    if melt_curves else b"")
        if peak_png:
            images.append({"data": peak_png, "col": 6, "row": chart_row,
                           "width": 430, "height": 300})
        cur = chart_row + 20  # 跳过图片所占行高，写下一个基因

    if not rows:
        rows = [[("无可导出的目的基因数据。", XF_TITLE)] + [None] * (ncol - 1)]
        merges.append(_mg(0, 0, 0, ncol - 1))

    write_xlsx(path, [
        {"name": "计算与图表",
         "rows": rows,
         "widths": [14, 16, 14, 14, 10, 10, 12, 16, 12, 10],
         "freeze": False,
         "merges": merges,
         "images": images},
    ])
    return path
