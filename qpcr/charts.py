"""图表绘制：相对表达量柱形图、溶解曲线、溶解峰、扩增曲线、标准曲线。"""

from __future__ import annotations

import io
import math
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

CJK_CANDIDATES = ["Microsoft YaHei", "微软雅黑", "SimHei", "Noto Sans CJK SC",
                  "Source Han Sans SC", "PingFang SC", "WenQuanYi Zen Hei", "SimSun"]

# 配色（对照组灰蓝，实验组按组区分）
PALETTE = ["#8497B0", "#2E75B6", "#ED7D31", "#548235", "#7030A0", "#C00000",
           "#00B0A0", "#BF9000", "#4472C4", "#A9D18E"]


def setup_font() -> str:
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in CJK_CANDIDATES:
        if name in available:
            plt.rcParams["font.sans-serif"] = [name, "DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            return name
    plt.rcParams["axes.unicode_minus"] = False
    return "DejaVu Sans"


setup_font()


def _fig_to_png(fig, dpi=150) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def _betacf(a, b, x) -> float:
    """正则化不完全贝塔函数的连分式展开。"""
    MAXIT, EPS, FPMIN = 200, 3e-12, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < EPS:
            break
    return h


def _betainc(a, b, x) -> float:
    """正则化不完全贝塔函数 I_x(a, b)。"""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def welch_p(a, b):
    """Welch t 检验的双尾 p 值；样本不足时返回 None。"""
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return None
    m1 = sum(a) / n1
    m2 = sum(b) / n2
    v1 = sum((v - m1) ** 2 for v in a) / (n1 - 1)
    v2 = sum((v - m2) ** 2 for v in b) / (n2 - 1)
    se2 = v1 / n1 + v2 / n2
    if se2 <= 0:
        return None
    t = (m1 - m2) / math.sqrt(se2)
    df = se2 ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    return _betainc(df / 2.0, 0.5, df / (df + t * t))


def _p_text(p: float) -> str:
    if p < 0.0001:
        return "P < 0.0001"
    if p < 0.001:
        return f"P = {p:.4f}"
    return f"P = {p:.4f}"


_GRAYS = ["#8C8C8C", "#595959", "#BFBFBF", "#A6A6A6", "#737373", "#404040"]


def _shade(group: str, idx: int, control_group: str) -> str:
    if control_group and group == control_group:
        return "#D9D9D9"
    return _GRAYS[idx % len(_GRAYS)]


def _sample_series(result, target: str, control_group: str):
    """[(样本名, 分组, [各重复孔的 2^-ΔΔCt])]，对照组排在最前。"""
    base = (getattr(result, "control_dct", {}) or {}).get(target)
    out = []
    for r in getattr(result, "rep_rows", []):
        if r.target != target:
            continue
        if r.cqs and r.ref_ct is not None and base is not None:
            rels = [2 ** (-((cq - r.ref_ct) - base)) for cq in r.cqs]
        elif r.rel is not None:
            rels = [r.rel]
        else:
            continue
        out.append((r.sample, r.group, rels))
    out.sort(key=lambda x: (x[1] != control_group, x[1], x[0]))
    return out


def _draw_bars(ax, series, control_group: str, log: bool):
    """每根柱 = 一个样本；柱高为重复孔 2^-ΔΔCt 均值，误差线为重复孔 SD。"""
    from matplotlib.patches import Patch

    groups = []
    for _s, g, _v in series:
        if g not in groups:
            groups.append(g)
    groups.sort(key=lambda g: (g != control_group, g))
    xs = list(range(len(series)))
    heights, errs, colors = [], [], []
    for _s, g, rels in series:
        m = sum(rels) / len(rels)
        sd = ((sum((v - m) ** 2 for v in rels) / (len(rels) - 1)) ** 0.5
              if len(rels) > 1 else 0.0)
        heights.append(m)
        errs.append(sd)
        colors.append(_shade(g, groups.index(g), control_group))
    ax.bar(xs, heights, width=0.62, yerr=errs, capsize=4, color=colors,
           edgecolor="#1A1A1A", linewidth=1.0, zorder=3,
           error_kw={"elinewidth": 1.0, "ecolor": "#1A1A1A", "capthick": 1.0})
    for x, (_s, _g, rels) in zip(xs, series):
        n = len(rels)
        span = 0.13 if n > 1 else 0.0
        offs = [0.0] if n == 1 else [(-span + 2 * span * k / (n - 1)) for k in range(n)]
        for off, v in zip(offs, rels):
            ax.scatter([x + off], [v], s=26, color="#1A1A1A", edgecolor="white",
                       linewidth=0.5, zorder=5)
    ax.axhline(1.0, color="#9A9A9A", linestyle=(0, (4, 3)), linewidth=0.7, zorder=1)
    handles = [Patch(facecolor=_shade(g, i, control_group), edgecolor="#1A1A1A",
                     linewidth=0.9, label=g) for i, g in enumerate(groups)]
    if log:
        ax.set_yscale("log")
    return groups, handles, heights, errs


def _add_brackets(ax, series, control_group: str, heights, errs, step_ratio=0.13):
    """对照组与各实验组之间画显著性括号（每组至少 2 个样本）。"""
    if not control_group:
        return
    pos_by_group: dict[str, list[int]] = {}
    for i, (_s, g, _v) in enumerate(series):
        pos_by_group.setdefault(g, []).append(i)
    if len(pos_by_group.get(control_group, [])) < 2:
        return
    ymax = max([h + (e or 0) for h, e in zip(heights, errs)] or [1.0])
    step = ymax * step_ratio
    level = ymax
    ctrl_pos = pos_by_group[control_group]
    ctrl_vals = [sum(series[i][2]) / len(series[i][2]) for i in ctrl_pos]
    x0 = sum(ctrl_pos) / len(ctrl_pos)
    for g, pos in pos_by_group.items():
        if g == control_group or len(pos) < 2:
            continue
        p = welch_p(ctrl_vals, [sum(series[i][2]) / len(series[i][2]) for i in pos])
        if p is None:
            continue
        x1 = sum(pos) / len(pos)
        level = level + step
        ax.plot([x0, x0, x1, x1],
                [level - step * 0.22, level, level, level - step * 0.22],
                color="#1A1A1A", linewidth=0.9, zorder=6, solid_capstyle="butt")
        ax.text((x0 + x1) / 2, level + step * 0.05, _p_text(p), ha="center",
                va="bottom", fontsize=7.5, color="#1A1A1A")
    return level + step


def _style_axes(ax, ylabel: str = "Relative expression (2$^{-\\Delta\\Delta C_t}$)"):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_linewidth(1.6)
        ax.spines[side].set_color("#1A1A1A")
    ax.tick_params(direction="out", length=4, width=1.2, labelsize=9, colors="#1A1A1A")
    for lbl in ax.get_yticklabels():
        lbl.set_fontweight("bold")
    ax.set_ylabel(ylabel, fontsize=10.5, fontweight="bold")
    ax.grid(False)


def _finish_axes(ax, series, control_group, heights, errs, log=False, gene=""):
    label = f"Relative expression of {gene}" if gene else "Relative expression"
    if log:
        label += " (log)"
    _style_axes(ax, label)
    ax.set_xticks(range(len(series)))
    ax.set_xticklabels([s for s, _g, _v in series], rotation=45, ha="right",
                       fontsize=9, fontweight="bold")
    ax.set_xlim(-0.65, len(series) - 0.35)
    top = _add_brackets(ax, series, control_group, heights, errs) or 0
    ymax = max([h + (e or 0) for h, e in zip(heights, errs)] or [1.0])
    ymax = max(ymax, top or 0)
    if not log:
        ax.set_ylim(0, ymax * 1.14 if ymax > 0 else 1.2)


def bar_chart(result, control_group: str = "", log: bool = False,
              only_target: str = "") -> bytes:
    """顶刊风格柱形图：横坐标 = 样本，每个样本一根柱（按分组着灰阶），
    柱高为重复孔 2^-ΔΔCt 均值，误差线为重复孔 SD，散点为各重复孔。"""
    genes = []
    for r in getattr(result, "rep_rows", []):
        if only_target and r.target != only_target:
            continue
        if r.target not in genes:
            genes.append(r.target)
    if not genes:
        return b""

    # ---- 单基因：一张图 ----
    if only_target:
        series = _sample_series(result, only_target, control_group)
        if not series:
            return b""
        fig, ax = plt.subplots(figsize=(max(3.0, 0.62 * len(series) + 1.9), 3.4))
        _groups, handles, heights, errs = _draw_bars(ax, series, control_group, log)
        _finish_axes(ax, series, control_group, heights, errs, log, only_target)
        if len(handles) > 1:
            leg = ax.legend(handles=handles, frameon=False, fontsize=8.5,
                            ncol=min(len(handles), 4), loc="lower right",
                            bbox_to_anchor=(1.0, 1.02), handlelength=1.1,
                            borderpad=0.1, columnspacing=1.2, handletextpad=0.5)
            for txt in leg.get_texts():
                txt.set_fontweight("bold")
        return _fig_to_png(fig, dpi=200)

    # ---- 全部基因：每个基因一个小图（横坐标同样是样本名）----
    n = len(genes)
    ncols = 2 if n > 1 else 1
    nrows = (n + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(3.3 * ncols, 3.0 * nrows),
                             squeeze=False)
    handles = []
    for k, gene in enumerate(genes):
        ax = axes[k // ncols][k % ncols]
        series = _sample_series(result, gene, control_group)
        if not series:
            ax.axis("off")
            continue
        _g, hh, heights, errs = _draw_bars(ax, series, control_group, log)
        _finish_axes(ax, series, control_group, heights, errs, log, gene)
        handles = handles or hh
    for k in range(n, nrows * ncols):
        axes[k // ncols][k % ncols].axis("off")
    if handles:
        fig.legend(handles=handles, loc="upper right", ncol=len(handles),
                   frameon=False, fontsize=9, bbox_to_anchor=(0.99, 1.0))
    fig.tight_layout(rect=(0, 0, 1, 0.985))
    return _fig_to_png(fig, dpi=200)


def heatmap_chart(result, title: str = "表达量热图 · log2(2^-ΔΔCt)") -> bytes:
    """基因 × 样本热图，格内标注 2^-ΔΔCt（缺失为灰色）。"""
    import numpy as np

    targets: list[str] = []
    samples: list[str] = []
    for r in result.rep_rows:
        if r.target not in targets:
            targets.append(r.target)
        if r.sample not in samples:
            samples.append(r.sample)
    if not targets or not samples:
        return b""
    ctrl = {r.sample for r in result.rep_rows if r.is_control}
    samples.sort(key=lambda s: (s not in ctrl, s))
    mat = np.full((len(targets), len(samples)), np.nan)
    for r in result.rep_rows:
        if r.rel and r.rel > 0:
            mat[targets.index(r.target), samples.index(r.sample)] = math.log2(r.rel)

    fig, ax = plt.subplots(figsize=(max(4.4, 0.72 * len(samples) + 2.4),
                                    max(3.0, 0.52 * len(targets) + 1.5)))
    cmap = plt.get_cmap("RdBu_r").copy()
    cmap.set_bad("#EFEFEF")
    vals = mat[~np.isnan(mat)]
    vmax = max(1.0, float(np.max(np.abs(vals)))) if vals.size else 1.0
    im = ax.imshow(np.ma.masked_invalid(mat), cmap=cmap, vmin=-vmax, vmax=vmax,
                   aspect="auto")
    ax.set_xticks(range(len(samples)))
    ax.set_xticklabels(samples, rotation=35, ha="right", fontsize=9)
    ax.set_yticks(range(len(targets)))
    ax.set_yticklabels(targets, fontsize=9)
    for i in range(len(targets)):
        for j in range(len(samples)):
            v = mat[i, j]
            if not np.isnan(v):
                ax.text(j, i, f"{2 ** v:.2f}", ha="center", va="center",
                        fontsize=7.5, color="#1F2430")
    ax.set_title(title, fontsize=12, pad=10)
    cb = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    cb.ax.tick_params(labelsize=8)
    fig.tight_layout()
    return _fig_to_png(fig)


def melt_curve_chart(curves: dict[str, list[tuple[float, float]]],
                     labels: dict[str, str] | None = None,
                     title: str = "溶解曲线") -> bytes:
    if not curves:
        return b""
    labels = _unique_labels(curves, labels or {})
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    for i, (well, curve) in enumerate(sorted(curves.items())):
        if len(curve) < 3:
            continue
        xs = [p[0] for p in curve]
        ys = [p[1] for p in curve]
        ax.plot(xs, ys, linewidth=1.1, color=PALETTE[i % len(PALETTE)],
                label=labels.get(well, well), alpha=0.9)
    ax.set_xlabel("温度 (℃)")
    ax.set_ylabel("荧光强度 (RFU)")
    ax.set_title(title, fontsize=12, pad=10)
    ax.grid(linestyle=":", color="#DDDDDD")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if len(curves) <= 24:
        ax.legend(fontsize=7, ncol=2, frameon=False, loc="best")
    return _fig_to_png(fig)


def melt_peak_chart(curves: dict[str, list[tuple[float, float]]],
                    labels: dict[str, str] | None = None,
                    smooth_window: int = 5,
                    title: str = "溶解峰 (-dF/dT)") -> bytes:
    if not curves:
        return b""
    labels = _unique_labels(curves, labels or {})
    from .pcrd import _smooth
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    for i, (well, curve) in enumerate(sorted(curves.items())):
        if len(curve) < 5:
            continue
        temps = [p[0] for p in curve]
        vals = _smooth([p[1] for p in curve], smooth_window)
        d = []
        for j in range(len(temps) - 1):
            dt = temps[j + 1] - temps[j]
            d.append(-(vals[j + 1] - vals[j]) / dt if dt else 0.0)
        ax.plot(temps[:-1], d, linewidth=1.2, color=PALETTE[i % len(PALETTE)],
                label=labels.get(well, well), alpha=0.9)
    ax.set_xlabel("温度 (℃)")
    ax.set_ylabel("-dF/dT")
    ax.set_title(title, fontsize=12, pad=10)
    ax.grid(linestyle=":", color="#DDDDDD")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if len(curves) <= 24:
        ax.legend(fontsize=7, ncol=2, frameon=False, loc="best")
    return _fig_to_png(fig)


def _unique_labels(curves, labels: dict[str, str]) -> dict[str, str]:
    """同名基因的多个重复孔在图例中补上孔位，避免图例重名。"""
    from collections import Counter
    base = {w: (labels.get(w) or w) for w in curves}
    count = Counter(base.values())
    return {w: (f"{base[w]} ({w})" if count[base[w]] > 1 else base[w]) for w in curves}


def amp_chart(curves: dict[str, list[tuple[int, float]]],
              labels: dict[str, str] | None = None,
              log: bool = False, title: str = "扩增曲线",
              baseline_subtract: bool = True) -> bytes:
    if not curves:
        return b""
    labels = _unique_labels(curves, labels or {})
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    for i, (well, curve) in enumerate(sorted(curves.items())):
        if len(curve) < 3:
            continue
        xs = [p[0] for p in curve]
        ys = [p[1] for p in curve]
        if baseline_subtract:
            # 与 CFX 一致：扣除每个孔起始若干循环的基线，得到 ΔRn
            n = max(3, min(8, len(ys) // 5))
            base = sum(ys[:n]) / n
            ys = [v - base for v in ys]
        if log:
            ys = [v if v > 0 else float("nan") for v in ys]
        ax.plot(xs, ys, linewidth=1.0, color=PALETTE[i % len(PALETTE)],
                label=labels.get(well, well), alpha=0.9)
    if log:
        ax.set_yscale("log")
    elif baseline_subtract:
        ax.axhline(0, color="#AAAAAA", linestyle="--", linewidth=0.8, zorder=1)
    ax.set_xlabel("循环数")
    ax.set_ylabel("ΔRn（扣除基线）" if baseline_subtract else "荧光强度 (RFU)")
    ax.set_title(title, fontsize=12, pad=10)
    ax.grid(linestyle=":", color="#DDDDDD")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if len(curves) <= 24:
        ax.legend(fontsize=7, ncol=2, frameon=False, loc="best")
    return _fig_to_png(fig)


def save_png(data: bytes, path: str) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path
