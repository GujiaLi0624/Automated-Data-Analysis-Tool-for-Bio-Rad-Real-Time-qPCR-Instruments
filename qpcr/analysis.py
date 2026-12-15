"""相对表达量计算（与批量 R 脚本同口径）。

流程：
    1. 每个 (样本, 基因) 的重复孔 Cq 求均值；
    2. ΔCt = 目的基因 Cq 均值 − 同一样本内参基因 Cq 均值；
    3. ΔΔCt = 样本 ΔCt − 校准样本（默认 293T-RFP）ΔCt；
    4. 相对表达量 = 2^(−ΔΔCt)，表达量差值(%) = (1 − 相对表达量) × 100；
    5. 组内平均值 / 标准偏差 / CV 按组内样本的 2^-ΔΔCt 统计。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Settings:
    ref_gene: str = ""
    targets: list[str] = field(default_factory=list)
    groups: dict[str, str] = field(default_factory=dict)   # sample -> group name
    control_group: str = ""
    control_sample: str = ""                               # 校准样本（ΔΔCt 基准）
    exclude_samples: set[str] = field(default_factory=set)
    exclude_wells: set[str] = field(default_factory=set)    # 手动剔除的孔
    drop_outliers: bool = False
    outlier_threshold: float = 1.0


@dataclass
class SampleRow:
    """一个样本 × 一个目的基因（Cq 已取重复孔均值）。"""
    target: str
    sample: str
    group: str
    wells: list[str] = field(default_factory=list)
    cqs: list[float] = field(default_factory=list)      # 该基因各重复孔 Cq
    ref_ct: float | None = None
    target_ct: float | None = None
    dct: float | None = None
    ddct: float | None = None
    rel: float | None = None
    diff_pct: float | None = None
    is_control: bool = False

    @property
    def n(self) -> int:
        return len(self.wells)

    @property
    def cq_sd(self) -> float | None:
        """重复孔 Cq 的标准偏差。"""
        return stdev(self.cqs)

    @property
    def cq_cv(self) -> float | None:
        """重复孔 Cq 的变异系数（%），用于判断重复孔是否相差过大。"""
        m = mean(self.cqs)
        sd = stdev(self.cqs)
        if sd is None or not m:
            return None
        return sd / m * 100.0


@dataclass
class GroupRow:
    target: str
    group: str
    n: int = 0
    mean: float | None = None
    sd: float | None = None
    cv: float | None = None            # 组内各样本重复孔 Cq CV(%) 的平均值
    sem: float | None = None
    min: float | None = None
    max: float | None = None
    ddct: float | None = None
    cq_sd_avg: float | None = None
    cq_cv_avg: float | None = None


@dataclass
class AnalysisResult:
    settings: Settings
    rep_rows: list[SampleRow] = field(default_factory=list)
    group_rows: list[GroupRow] = field(default_factory=list)
    table: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sample_ref: dict[str, tuple[float | None, float | None]] = field(default_factory=dict)
    ref_cqs: dict[str, list[float]] = field(default_factory=dict)   # 样本 -> 内参重复孔 Cq
    control_dct: dict[str, float] = field(default_factory=dict)


def mean(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return sum(vals) / len(vals)


def stdev(values):
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return None
    m = sum(vals) / len(vals)
    var = sum((v - m) ** 2 for v in vals) / (len(vals) - 1)
    return math.sqrt(var)


def _pivot(wells, ref_gene, targets, exclude, exclude_wells=()):
    """按 (sample, target) 收集重复孔 Cq。"""
    by_sample_target: dict[tuple[str, str], list[tuple[str, float]]] = {}
    skipped_wells: list[str] = []
    for w in wells:
        sample = (w.get("sample") or "").strip()
        target = (w.get("target") or "").strip()
        cq = w.get("cq")
        content = (w.get("content") or "").lower()
        if not sample or not target or cq is None:
            continue
        if content and content not in ("unkn", "unknown", "unknown sample", "未知", ""):
            continue
        if sample in exclude:
            continue
        if target != ref_gene and target not in targets:
            continue
        well = w.get("well", "")
        if well and well in exclude_wells:
            skipped_wells.append(f"{well}({sample}/{target})")
            continue
        by_sample_target.setdefault((sample, target), []).append((well, float(cq)))
    return by_sample_target, skipped_wells


def analyze(wells, settings: Settings) -> AnalysisResult:
    res = AnalysisResult(settings=settings)
    if not settings.ref_gene:
        res.warnings.append("未选择内参基因。")
        return res

    data, skipped = _pivot(wells, settings.ref_gene, settings.targets,
                           settings.exclude_samples, settings.exclude_wells)
    if skipped:
        res.warnings.append("已手动剔除孔位：" + "、".join(skipped))

    # 离群重复孔识别：同一（样本, 基因）重复孔之间 Cq 差异过大
    for (sample, target), reps in list(data.items()):
        if len(reps) < 2:
            continue
        cqs = sorted(cq for _w, cq in reps)
        med = cqs[len(cqs) // 2] if len(cqs) % 2 else (cqs[len(cqs) // 2 - 1] + cqs[len(cqs) // 2]) / 2
        bad = [(w, cq) for w, cq in reps if abs(cq - med) > settings.outlier_threshold]
        if not bad:
            continue
        detail = "、".join(f"{w}={cq:.2f}" for w, cq in bad)
        # 仅当离群孔占少数时才自动剔除，否则无法判断哪个孔异常，交给人工处理
        if len(bad) * 2 >= len(reps):
            res.warnings.append(
                f"疑似离群孔：{sample} / {target} → {detail}，偏离孔占多数，"
                "无法自动判定，请用“手动剔除孔位…”选择要删除的孔。")
            continue
        if settings.drop_outliers:
            data[(sample, target)] = [(w, cq) for w, cq in reps if abs(cq - med) <= settings.outlier_threshold]
            res.warnings.append(
                f"已剔除离群孔：{sample} / {target} → {detail}（偏离中位数超过 "
                f"{settings.outlier_threshold:g} 个循环）")
        else:
            res.warnings.append(
                f"疑似离群孔：{sample} / {target} → {detail}，与其他重复孔差异较大，"
                "建议核对或勾选“剔除离群重复孔”，或用“手动剔除孔位…”指定要删除的孔。")

    # 1) 每个 (样本, 基因) 的重复孔 Cq 均值
    agg: dict[tuple[str, str], tuple[float, list[str], list[float]]] = {}
    for key, reps in data.items():
        vals = [cq for _w, cq in reps]
        agg[key] = (mean(vals), [w for w, _ in reps], vals)

    samples = sorted({s for (s, _t) in data})

    # 2) 每个样本的内参 Cq 均值
    for s in samples:
        item = agg.get((s, settings.ref_gene))
        res.sample_ref[s] = (item[0], stdev(item[2])) if item else (None, None)
        if item:
            res.ref_cqs[s] = item[2]
            sd = res.sample_ref[s][1]
            if sd is not None and sd > 0.5:
                res.warnings.append(
                    f"样本 {s} 的内参 {settings.ref_gene} 重复孔 Cq 标准差为 {sd:.2f}，建议检查该样本。")

    # 重复孔一致性（技术重复 Cq 的 CV）：CV 超过 2% 提示重复孔差异偏大
    for (sample, target), (_m, _w, vals) in sorted(agg.items()):
        sd = stdev(vals)
        m = mean(vals)
        if sd is None or not m:
            continue
        cv = sd / m * 100.0
        if cv > 2.0:
            res.warnings.append(
                f"{sample} / {target} 的 {len(vals)} 个重复孔 Cq 为 "
                + "、".join(f"{v:.2f}" for v in vals)
                + f"，SD={sd:.2f}，CV={cv:.1f}%，重复孔差异偏大，建议检查加样或重新检测。")

    table: list[dict] = []
    for target in settings.targets:
        rows: list[SampleRow] = []
        for s in samples:
            ref_ct = res.sample_ref.get(s, (None, None))[0]
            item = agg.get((s, target))
            if item is None or item[0] is None:
                continue
            if ref_ct is None:
                res.warnings.append(f"样本 {s} 缺少内参 {settings.ref_gene} 的 Cq，已跳过其 {target}。")
                continue
            rows.append(SampleRow(
                target=target, sample=s, group=settings.groups.get(s, "未分组"),
                wells=item[1], cqs=item[2], ref_ct=ref_ct, target_ct=item[0],
                dct=item[0] - ref_ct,
            ))
        if not rows:
            continue

        # 3) ΔΔCt 基准：优先指定的校准样本，其次对照组样本 ΔCt 均值
        baseline = None
        if settings.control_sample:
            for r in rows:
                if r.sample == settings.control_sample:
                    baseline = r.dct
                    break
            if baseline is None:
                res.warnings.append(
                    f"校准样本 {settings.control_sample} 没有 {target} 的有效 Cq，改用对照组均值。")
        if baseline is None and settings.control_group:
            baseline = mean([r.dct for r in rows if r.group == settings.control_group])
        if baseline is None and rows:
            # 对照组与校准样本都被排除时，用首个有数据样本作基准，保证报告能出图
            first = sorted(rows, key=lambda r: (r.group, r.sample))[0]
            baseline = first.dct
            res.warnings.append(
                f"目的基因 {target} 在对照组中没有有效数据，已改用样本 {first.sample} 的 ΔCt "
                f"作为基准，2^-ΔΔCt 仅用于相对比较。")
        if baseline is None:
            res.warnings.append(f"目的基因 {target} 没有可用的 ΔCt，无法计算 2^-ΔΔCt。")
            continue
        res.control_dct[target] = baseline

        for r in rows:
            r.ddct = r.dct - baseline
            r.rel = 2 ** (-r.ddct)
            r.diff_pct = (1.0 - r.rel) * 100.0
            r.is_control = r.group == settings.control_group
        res.rep_rows.extend(rows)

        # 4) 组内统计（按样本）
        groups: dict[str, list[SampleRow]] = {}
        for r in rows:
            groups.setdefault(r.group, []).append(r)
        for gname in sorted(groups, key=lambda g: (g != settings.control_group, g)):
            grows = groups[gname]
            rels = [r.rel for r in grows]
            m = mean(rels)
            sd = stdev(rels)
            sem = (sd / math.sqrt(len(rels))) if sd is not None else None
            # CV 以重复孔 Cq 为准：取组内各样本重复孔 Cq 的 CV 平均值
            cv = mean([r.cq_cv for r in grows])
            cq_sd = mean([r.cq_sd for r in grows])
            res.group_rows.append(GroupRow(
                target=target, group=gname, n=len(rels),
                mean=m, sd=sd, cv=cv, sem=sem,
                min=min(rels) if rels else None, max=max(rels) if rels else None,
                ddct=mean([r.ddct for r in grows]),
                cq_sd_avg=cq_sd, cq_cv_avg=cv,
            ))
            for r in grows:
                table.append({
                    "type": "rep",
                    "target": target,
                    "sample": r.sample,
                    "group": gname,
                    "n": r.n,
                    "ref_gene": settings.ref_gene,
                    "ref_ct": r.ref_ct,
                    "target_ct": r.target_ct,
                    "cqs": r.cqs,
                    "cq_sd": r.cq_sd,
                    "cq_cv": r.cq_cv,
                    "dct": r.dct,
                    "ddct": r.ddct,
                    "rel": r.rel,
                    "diff_pct": r.diff_pct,
                    "mean": None, "sd": None, "cv": None,
                    "is_control": r.is_control,
                })
            table.append({
                "type": "summary",
                "target": target,
                "sample": "组内汇总",
                "group": gname,
                "n": len(rels),
                "ref_gene": settings.ref_gene,
                "ref_ct": None,
                "target_ct": None,
                "cqs": [],
                "cq_sd": cq_sd,
                "cq_cv": cv,
                "dct": mean([r.dct for r in grows]),
                "ddct": mean([r.ddct for r in grows]),
                "rel": m,
                "diff_pct": None,
                "mean": m, "sd": sd, "cv": cv,
                "is_control": gname == settings.control_group,
            })

    res.table = table

    if not settings.targets:
        res.warnings.append("未选择目的基因。")
    missing = [t for t in settings.targets if not any(r.target == t for r in res.rep_rows)]
    if missing:
        res.warnings.append("以下目的基因没有可用的 Cq 数据：" + "、".join(missing))
    return res


def detect_reference_candidates(wells) -> list[tuple[str, int]]:
    """按出现样本数排序，推测候选内参基因。"""
    counts: dict[str, set] = {}
    for w in wells:
        t = (w.get("target") or "").strip()
        s = (w.get("sample") or "").strip()
        if t and s and w.get("cq") is not None:
            counts.setdefault(t, set()).add(s)
    return sorted(((t, len(s)) for t, s in counts.items()), key=lambda x: (-x[1], x[0]))
