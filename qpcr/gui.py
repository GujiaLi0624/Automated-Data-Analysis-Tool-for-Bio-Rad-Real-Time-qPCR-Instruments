"""qPCR 相对表达量分析程序 —— 图形界面（tkinter）。"""

from __future__ import annotations

import os
import queue
import sys
import faulthandler
import threading
import traceback
import webbrowser
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import charts as ch
from .analysis import AnalysisResult, Settings, analyze, detect_reference_candidates
from .dataset import Dataset, autoload, load_dataset
from .report import build_report, export_excel, export_charts_excel

# 闪退排查：把未捕获异常和原生崩溃信息写入日志
LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "qPCR分析程序")
try:
    os.makedirs(LOG_DIR, exist_ok=True)
except Exception:
    LOG_DIR = os.environ.get("TEMP", ".")
LOG_PATH = os.path.join(LOG_DIR, "error.log")
try:
    _LOG_FH = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    faulthandler.enable(_LOG_FH)
except Exception:
    _LOG_FH = None


def log_exception(context: str, exc_info=None):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {context}\n")
            traceback.print_exception(*(exc_info or sys.exc_info()), file=fh)
    except Exception:
        pass


def _sys_excepthook(exc_type, exc, tb):
    log_exception("未捕获异常", (exc_type, exc, tb))


sys.excepthook = _sys_excepthook

APP_TITLE = "qPCR 相对表达量分析程序 · Bio-Rad CFX"
BIORAD_CANDIDATES = [
    r"E:\Bio-Rad\CFX\BioRadCFXManager.exe",
    r"C:\Program Files (x86)\Bio-Rad\CFX\BioRadCFXManager.exe",
    r"C:\Program Files\Bio-Rad\CFX\BioRadCFXManager.exe",
]


def find_biorad_manager() -> str:
    """定位本机安装的 Bio-Rad CFX Manager。"""
    for path in BIORAD_CANDIDATES:
        if os.path.isfile(path):
            return path
    for drive in "CDEFGH":
        path = f"{drive}:\\Bio-Rad\\CFX\\BioRadCFXManager.exe"
        if os.path.isfile(path):
            return path
    return ""


FONT = ("Microsoft YaHei UI", 10)
FONT_SM = ("Microsoft YaHei UI", 9)
FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 12, "bold")

RESULT_COLUMNS = [
    ("target", "目的基因", 100),
    ("sample", "样本", 100),
    ("group", "分组", 70),
    ("n", "重复数", 60),
    ("ref_ct", "内参基因 Cq", 95),
    ("target_ct", "目的基因 Cq", 95),
    ("cq_sd", "重复孔 Cq SD", 100),
    ("cq_cv", "重复孔 Cq CV", 100),
    ("dct", "ΔCt", 72),
    ("ddct", "ΔΔCt", 72),
    ("rel", "2^-ΔΔCt", 88),
    ("diff", "表达量差值(%)", 100),
    ("mean", "组均值", 85),
    ("sd", "组内 SD", 82),
]


def _fmt(v, nd=2, dash="—"):
    if v is None:
        return dash
    return f"{v:.{nd}f}"


def _splitter(parent, orient: str = "horizontal") -> tk.PanedWindow:
    """可拖动的分栏容器（分隔条带手柄，鼠标悬停显示调整光标）。"""
    return tk.PanedWindow(
        parent, orient=orient, sashwidth=8, sashrelief="raised", borderwidth=1,
        background="#C9D0DA", opaqueresize=False, showhandle=True,
        handlesize=10, handlepad=6,
        sashcursor="sb_h_double_arrow" if orient == "horizontal"
        else "sb_v_double_arrow")


class PlateCanvas(tk.Canvas):
    """独立的 96 孔板选择画布（用于孔位选择窗口）。"""

    def __init__(self, master, app, cell: int = 56,
                 set_attr: str = "sel_wells", accent: str = "#2E75B6", mark: str = ""):
        self.app = app
        self.cell = cell
        self.pad = 28
        self.set_attr = set_attr
        self.accent = accent
        self.mark = mark
        super().__init__(master, width=self.pad + cell * 12 + 6,
                         height=self.pad + cell * 8 + 6,
                         background="#FFFFFF", highlightthickness=1,
                         highlightbackground="#D8DEE9")
        self._drag = ""
        self.bind("<Button-1>", self._on_click)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<Configure>", lambda e: self.redraw())
        self.redraw()

    def _well_at(self, x, y):
        ox, oy, cell = self.pad, self.pad, self.cell
        if x < ox or y < oy:
            return ""
        ci, ri = int((x - ox) // cell), int((y - oy) // cell)
        if 0 <= ri < 8 and 0 <= ci < 12:
            return f"{'ABCDEFGH'[ri]}{ci + 1:02d}"
        return ""

    def redraw(self):
        self.delete("all")
        ds = self.app.dataset
        ox, oy, cell = self.pad, self.pad, self.cell
        for ci in range(12):
            self.create_text(ox + cell * (ci + 0.5), oy / 2, text=str(ci + 1),
                             font=("Microsoft YaHei UI", 9), fill="#66707F")
        for ri in range(8):
            self.create_text(ox / 2, oy + cell * (ri + 0.5), text="ABCDEFGH"[ri],
                             font=("Microsoft YaHei UI", 9), fill="#66707F")
        melt_wells = set(ds.melt) if ds else set()
        chosen = getattr(self.app, self.set_attr, set())
        content = {}
        if ds:
            for w in ds.wells:
                t = (w.get("target") or "").strip()
                s = (w.get("sample") or "").strip()
                if t or s:
                    content[w["well"]] = (t, s)
        targets: list[str] = []
        for t, _ in content.values():
            if t and t not in targets:
                targets.append(t)
        target_colors = {t: ch.PALETTE[i % len(ch.PALETTE)]
                         for i, t in enumerate(targets)}
        for ri in range(8):
            for ci in range(12):
                well = f"{'ABCDEFGH'[ri]}{ci + 1:02d}"
                x0, y0 = ox + cell * ci, oy + cell * ri
                selected = well in chosen
                target, sample = content.get(well, ("", ""))
                if target:
                    fill, ink = self.app._tint(target_colors[target], 0.78), "#1F2430"
                elif selected:
                    fill, ink = "#EDF3FA", "#1F2430"
                elif well in melt_wells:
                    fill, ink = "#F5F9FD", "#1F2430"
                else:
                    fill = "#FFFFFF" if ri % 2 == 0 else "#F5F9FD"
                    ink = "#C2CAD6"
                self.create_rectangle(
                    x0 + 1, y0 + 1, x0 + cell - 1, y0 + cell - 1, fill=fill,
                    outline=self.accent if selected else "#C9D3E0",
                    width=2 if selected else 1)
                if selected and self.mark:
                    self.create_text(x0 + cell - 9, y0 + 9, text=self.mark,
                                     fill=self.accent,
                                     font=("Microsoft YaHei UI", 10, "bold"))
                cx = x0 + cell / 2
                if target or sample:
                    if target:
                        self.create_text(cx, y0 + cell * 0.32, text=target[:10],
                                         fill=ink,
                                         font=("Microsoft YaHei UI", 7, "bold"))
                    if sample and cell >= 46:
                        self.create_text(cx, y0 + cell * 0.68, text=sample[:12],
                                         fill=ink, font=("Microsoft YaHei UI", 6))
                else:
                    self.create_text(cx, y0 + cell / 2, text=f"{'ABCDEFGH'[ri]}{ci + 1}",
                                     fill=ink, font=("Microsoft YaHei UI", 8))

    def _on_click(self, event):
        well = self._well_at(event.x, event.y)
        if not well:
            return
        sel = getattr(self.app, self.set_attr, set())
        if well in sel:
            sel.discard(well)
            self._drag = "remove"
        else:
            sel.add(well)
            self._drag = "add"
        self.app.after_well_change()

    def _on_drag(self, event):
        if not self._drag:
            return
        well = self._well_at(event.x, event.y)
        if not well:
            return
        sel = getattr(self.app, self.set_attr, set())
        changed = False
        if self._drag == "add" and well not in sel:
            sel.add(well)
            changed = True
        elif self._drag == "remove" and well in sel:
            sel.discard(well)
            changed = True
        if changed:
            self.app.after_well_change()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w = min(1460, int(sw * 0.92))
        h = min(920, int(sh * 0.88))
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 2 - 20)}")
        self.minsize(1080, 660)
        try:
            self.state("zoomed")
        except tk.TclError:
            pass

        self.dataset: Dataset | None = None
        self.result: AnalysisResult | None = None
        self.sample_groups: dict[str, str] = {}
        self.exclude_wells: set[str] = set()
        self._excl_win = None
        self._excl_canvas = None
        self._excl_lbl = None
        self._excl_job = None
        self._img_refs = {}
        self._photo_cache: dict[str, tuple] = {}
        self._chart_png: dict[str, bytes] = {}
        self._pending_charts: set[str] = set()
        self._melt_job = None
        self.sel_wells: set[str] = set()
        self._well_win = None
        self._well_canvas = None
        self._well_lbl = None
        self.report_callback_exception = self._tk_error

        self._init_style()
        self.var_status = tk.StringVar(value="请选择 CFX 导出的 .xlsx 结果表，或直接选择 .pcrd 原始文件。")
        self._build_ui()
        self.after(120, self._drain_charts)

    def _tk_error(self, exc, val, tb):
        """Tk 回调异常：记录日志并提示，而不是直接退出。"""
        log_exception("Tk 回调异常", (exc, val, tb))
        try:
            messagebox.showerror(
                "程序出错", f"{val}\n\n错误日志已写入：\n{LOG_PATH}")
        except Exception:
            pass

    # ---------------- UI ----------------
    def _init_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", font=FONT)
        style.configure("TLabel", font=FONT)
        style.configure("TCheckbutton", font=FONT)
        style.configure("TLabelframe.Label", font=FONT_BOLD, foreground="#17365D")
        style.configure("Treeview", font=FONT_SM, rowheight=24)
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Accent.TButton", font=FONT_BOLD)
        style.configure("TNotebook.Tab", font=FONT, padding=(14, 6))

    def _build_ui(self):
        # 顶部工具条
        top = ttk.Frame(self, padding=(12, 10, 12, 5))
        top.pack(fill="x")
        ttk.Button(top, text="① 打开 Cq 结果表 (.xlsx)", command=self.on_open_xlsx).pack(side="left")
        ttk.Button(top, text="② 打开原始数据 (.pcrd)", command=self.on_open_pcrd).pack(side="left", padx=(8, 0))
        ttk.Button(top, text="一键载入同目录数据", command=self.on_open_any).pack(side="left", padx=(8, 0))
        self.lbl_file = ttk.Label(top, text="未载入数据", foreground="#66707F")
        self.lbl_file.pack(side="left", padx=(16, 0))
        ttk.Button(top, text="启动 Bio-Rad CFX Manager",
                   command=self.on_open_biorad).pack(side="right")

        # 第二行：孔位勾选（始终可见，不依赖当前标签页）
        selbar = ttk.Frame(self, padding=(12, 2, 12, 8))
        selbar.pack(fill="x")
        ttk.Label(selbar, text="孔位选择", font=FONT_BOLD,
                  foreground="#17365D").pack(side="left")
        self.lbl_sel = ttk.Label(selbar, text="已选 0 孔", foreground="#66707F")
        self.lbl_sel.pack(side="left", padx=(8, 12))
        ttk.Button(selbar, text="全选", width=6, command=self.select_all_wells).pack(side="left")
        ttk.Button(selbar, text="清空", width=6, command=self.clear_wells).pack(side="left", padx=4)
        ttk.Button(selbar, text="按分析孔", width=8,
                   command=self.select_analysis_wells).pack(side="left")
        ttk.Button(selbar, text="打开孔位选择…",
                   command=self.open_well_window).pack(side="left", padx=(10, 0))
        ttk.Label(selbar, text="勾选的孔用于报告附图",
                  foreground="#8A94A6").pack(side="left", padx=12)

        body = _splitter(self, "horizontal")
        body.pack(fill="both", expand=True, padx=12, pady=(4, 10))

        left = ttk.Frame(body, padding=(0, 0, 6, 0))
        right = ttk.Frame(body)
        body.add(left, minsize=340, stretch="never")
        body.add(right, minsize=560, stretch="always")

        self._build_left(left)
        self._build_right(right)

        # 状态栏
        bar = ttk.Frame(self, padding=(12, 2, 12, 8))
        bar.pack(fill="x")
        self.status = ttk.Label(bar, textvariable=self.var_status, foreground="#2E5A88")
        self.status.pack(side="left")

    def _build_left(self, parent):
        # --- 分析设置 ---
        box = ttk.LabelFrame(parent, text=" 分析设置 ", padding=10)
        box.pack(fill="x")

        ttk.Label(box, text="内参基因（Reference）").grid(row=0, column=0, sticky="w")
        self.cmb_ref = ttk.Combobox(box, state="readonly", width=26)
        self.cmb_ref.grid(row=1, column=0, sticky="we", pady=(2, 8))
        self.cmb_ref.bind("<<ComboboxSelected>>", lambda e: self.on_ref_changed())

        ttk.Label(box, text="对照组（校准组）").grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.cmb_ctrl = ttk.Combobox(box, state="readonly", width=18)
        self.cmb_ctrl.grid(row=1, column=1, sticky="we", pady=(2, 8), padx=(10, 0))
        self.cmb_ctrl.bind("<<ComboboxSelected>>", lambda e: self.recompute())

        ttk.Label(box, text="校准样本（ΔΔCt 基准，默认 293T-RFP）").grid(
            row=2, column=0, columnspan=2, sticky="w")
        self.cmb_ctrl_sample = ttk.Combobox(box, state="readonly", width=26)
        self.cmb_ctrl_sample.grid(row=3, column=0, columnspan=2, sticky="we", pady=(2, 8))
        self.cmb_ctrl_sample.bind("<<ComboboxSelected>>", lambda e: self.recompute())

        ttk.Label(box, text="目的基因（可多选，Ctrl/Shift 连选）").grid(row=4, column=0, columnspan=2, sticky="w")
        listwrap = ttk.Frame(box)
        listwrap.grid(row=5, column=0, columnspan=2, sticky="we", pady=(2, 6))
        self.lst_targets = tk.Listbox(listwrap, selectmode="extended", height=6,
                                      font=FONT, activestyle="none", exportselection=False)
        self.lst_targets.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(listwrap, orient="vertical", command=self.lst_targets.yview)
        sb.pack(side="left", fill="y")
        self.lst_targets.configure(yscrollcommand=sb.set)
        self.lst_targets.bind("<<ListboxSelect>>", self.on_targets_changed)

        btnrow = ttk.Frame(box)
        btnrow.grid(row=6, column=0, columnspan=2, sticky="we")
        ttk.Button(btnrow, text="全选", width=8, command=self.select_all_targets).pack(side="left")
        ttk.Button(btnrow, text="全不选", width=8, command=self.clear_targets).pack(side="left", padx=6)

        self.var_log = tk.BooleanVar(value=False)
        ttk.Checkbutton(btnrow, text="柱形图用对数纵轴", variable=self.var_log,
                        command=self.refresh_charts).pack(side="left", padx=(10, 0))

        self.var_drop = tk.BooleanVar(value=False)
        ttk.Checkbutton(btnrow, text="剔除离群重复孔", variable=self.var_drop,
                        command=self.recompute).pack(side="left", padx=(10, 0))

        exclrow = ttk.Frame(box)
        exclrow.grid(row=7, column=0, columnspan=2, sticky="we", pady=(6, 0))
        ttk.Button(exclrow, text="手动剔除孔位…",
                   command=self.open_exclude_window).pack(side="left")
        self.lbl_excl = ttk.Label(exclrow, text="已剔除 0 孔", foreground="#66707F")
        self.lbl_excl.pack(side="left", padx=(8, 0))

        box.columnconfigure(0, weight=3)
        box.columnconfigure(1, weight=2)

        # --- 样本分组 ---
        grp = ttk.LabelFrame(parent, text=" 样本分组（双击可修改） ", padding=10)
        # 先不 pack：等底部按钮占好位置后再让分组表填充剩余空间

        tb = ttk.Frame(grp)
        tb.pack(fill="x", pady=(0, 4))
        ttk.Button(tb, text="选中→对照组", command=lambda: self.set_group_for_selected("对照组")).pack(side="left")
        ttk.Button(tb, text="选中→实验组", command=lambda: self.set_group_for_selected("实验组")).pack(side="left", padx=4)
        ttk.Button(tb, text="选中→实验组2", command=lambda: self.set_group_for_selected("实验组2")).pack(side="left")
        ttk.Button(tb, text="全部→实验组", command=lambda: self.set_group_for_selected("实验组", all_rows=True)).pack(side="left", padx=4)

        # 前缀搜索 + 按前缀自动分组
        sb = ttk.Frame(grp)
        sb.pack(fill="x", pady=(0, 4))
        ttk.Label(sb, text="前缀").pack(side="left")
        self.var_prefix = tk.StringVar()
        self.ent_prefix = ttk.Entry(sb, textvariable=self.var_prefix, width=11)
        self.ent_prefix.pack(side="left", padx=(3, 4))
        self.ent_prefix.bind("<KeyRelease>", self.on_prefix_changed)
        self.ent_prefix.bind("<Return>", lambda e: self.apply_prefix())
        self.cmb_prefix_group = ttk.Combobox(sb, width=7, state="readonly",
                                             values=["对照组", "实验组", "实验组2"])
        self.cmb_prefix_group.set("实验组")
        self.cmb_prefix_group.pack(side="left")
        ttk.Button(sb, text="清空", width=5, command=self.clear_prefix).pack(side="left", padx=(4, 0))
        self.lbl_grp_count = ttk.Label(sb, text="", foreground="#66707F")
        self.lbl_grp_count.pack(side="right")

        # 显示列批量勾选
        ub = ttk.Frame(grp)
        ub.pack(fill="x", pady=(0, 6))
        ttk.Button(ub, text="全选", width=6, command=lambda: self.set_all_samples(True)).pack(side="left")
        ttk.Button(ub, text="全不选", width=7, command=lambda: self.set_all_samples(False)).pack(side="left", padx=4)
        self.var_auto_group = tk.BooleanVar(value=True)
        ttk.Checkbutton(ub, text="输入即分组", variable=self.var_auto_group).pack(side="left", padx=(4, 0))

        # 报告包含哪些分组（可勾选 2~3 组，未勾选的不进报告）
        self.frm_report_groups = ttk.Frame(grp)
        self.frm_report_groups.pack(fill="x", pady=(0, 6))
        self.report_group_vars: dict[str, tk.BooleanVar] = {}
        self.frm_report_group_box = ttk.Frame(self.frm_report_groups)
        self.frm_report_group_box.pack(fill="x")
        self._sync_report_groups()

        cols = ("use", "sample", "group", "refcq", "n")
        self.tv_group = ttk.Treeview(grp, columns=cols, show="headings", height=10)
        for cid, text, w in (("use", "显示", 52), ("sample", "样本", 140),
                             ("group", "分组", 100), ("refcq", "内参 Cq 均值", 100),
                             ("n", "孔数", 55)):
            self.tv_group.heading(cid, text=text)
            self.tv_group.column(cid, width=w, anchor="center")
        self.tv_group.pack(fill="both", expand=True)
        self.tv_group.bind("<Double-1>", self.on_group_double_click)
        self.tv_group.bind("<Button-1>", self.on_group_use_click)
        self.tv_group.tag_configure("ctrl", background="#FFF3D6")

        # --- 操作 ---
        ops = ttk.Frame(parent)
        ops.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(ops, text="生成实验报告", style="Accent.TButton",
                   command=self.on_report).pack(side="left")
        ttk.Button(ops, text="生成 PDF 报告", command=self.on_report_pdf).pack(side="left", padx=(6, 0))
        ttk.Button(ops, text="导出 Excel", command=self.on_export).pack(side="left", padx=8)
        ttk.Button(ops, text="导出图表 Excel", command=self.on_export_charts).pack(side="left")
        ttk.Button(ops, text="打开输出目录", command=self.on_open_outdir).pack(side="left")

        # 底部按钮先占位，分组表再填充剩余高度
        grp.pack(fill="both", expand=True, pady=(10, 0))

    def _build_right(self, parent):
        self.nb = ttk.Notebook(parent)
        self.nb.bind("<<NotebookTabChanged>>",
                     lambda e: self.after(60, self.draw_plate_map))
        self.nb.pack(fill="both", expand=True)

        # 结果表
        tab1 = ttk.Frame(self.nb)
        self.nb.add(tab1, text="结果表")
        wrap = ttk.Frame(tab1)
        wrap.pack(fill="both", expand=True)
        self.tv_result = ttk.Treeview(wrap, columns=[c[0] for c in RESULT_COLUMNS], show="headings")
        for cid, text, w in RESULT_COLUMNS:
            self.tv_result.heading(cid, text=text)
            self.tv_result.column(cid, width=w, anchor="center", stretch=False)
        ys = ttk.Scrollbar(wrap, orient="vertical", command=self.tv_result.yview)
        xs = ttk.Scrollbar(tab1, orient="horizontal", command=self.tv_result.xview)
        self.tv_result.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        self.tv_result.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        xs.pack(fill="x")
        self.tv_result.tag_configure("ctrl", background="#FFF9E6")
        self.tv_result.tag_configure("sum", background="#EDF3FA",
                                     font=("Microsoft YaHei UI", 9, "bold"))

        # 图表页：柱形图 + 热图（对应 CFX 的 Gene Expression 视图，左右可拖动分栏）
        self.chart_tabs = {}
        tab_bar = ttk.Frame(self.nb)
        self.nb.add(tab_bar, text="相对表达量")
        bar_pw = _splitter(tab_bar, "horizontal")
        bar_pw.pack(fill="both", expand=True, padx=6, pady=6)
        for key, title in (("bar", "相对表达量 (2^-ΔΔCt)"),
                           ("heat", "表达量热图")):
            box = ttk.LabelFrame(bar_pw, text=f" {title} ", padding=4)
            bar_pw.add(box, minsize=240, stretch="always")
            if key == "bar":
                row = ttk.Frame(box)
                row.pack(fill="x", pady=(0, 2))
                ttk.Label(row, text="单基因查看").pack(side="left")
                self.cmb_bar_gene = ttk.Combobox(row, state="readonly", width=16,
                                                 values=("全部",))
                self.cmb_bar_gene.set("全部")
                self.cmb_bar_gene.pack(side="left", padx=(6, 0))
                self.cmb_bar_gene.bind("<<ComboboxSelected>>",
                                       lambda e: self.refresh_charts())
            canvas = tk.Canvas(box, background="#FFFFFF", highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            canvas.bind("<Configure>", lambda e, k=key: self._redraw_chart(k))
            self.chart_tabs[key] = canvas

        # 曲线页：三条曲线放在同一页，统一由样本下拉框控制
        tab_curve = ttk.Frame(self.nb)
        self.nb.add(tab_curve, text="曲线")
        ctl = ttk.Frame(tab_curve, padding=(10, 8, 10, 4))
        ctl.pack(fill="x")
        ttk.Label(ctl, text="样本").pack(side="left")
        self.cmb_curve_sample = ttk.Combobox(ctl, state="readonly", width=26)
        self.cmb_curve_sample.pack(side="left", padx=(6, 10))
        self.cmb_curve_sample.bind("<<ComboboxSelected>>",
                                   lambda e: self.refresh_curve_charts())
        ttk.Label(ctl, text="基因").pack(side="left", padx=(10, 0))
        self.cmb_curve_gene = ttk.Combobox(ctl, state="readonly", width=14,
                                           values=("全部",))
        self.cmb_curve_gene.set("全部")
        self.cmb_curve_gene.pack(side="left", padx=(6, 10))
        self.cmb_curve_gene.bind("<<ComboboxSelected>>",
                                 lambda e: self.refresh_curve_charts())
        self.lbl_curve_info = ttk.Label(ctl, text="", foreground="#66707F")
        self.lbl_curve_info.pack(side="left")

        # 四宫格：横竖分隔条都可以拖动，随时放大某一张图
        grid = _splitter(tab_curve, "horizontal")
        grid.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        col_left = _splitter(grid, "vertical")
        col_right = _splitter(grid, "vertical")
        grid.add(col_left, minsize=240, stretch="always")
        grid.add(col_right, minsize=240, stretch="always")

        for key, title, holder in (
            ("amp", "扩增曲线", col_left),
            ("melt", "溶解曲线", col_right),
            ("peak", "溶解峰 (-dF/dT)", col_left),
        ):
            box = ttk.LabelFrame(holder, text=f" {title} ", padding=4)
            holder.add(box, minsize=120, stretch="always")
            c = tk.Canvas(box, background="#FFFFFF", highlightthickness=0)
            c.pack(fill="both", expand=True)
            c.bind("<Configure>", lambda e, k=key: self._redraw_chart(k))
            self.chart_tabs[key] = c

        # 溶解峰 (Tm) 表，对应 CFX 的 Peak spreadsheet
        box_tm = ttk.LabelFrame(col_right, text=" 溶解峰 (Tm) ", padding=4)
        col_right.add(box_tm, minsize=120, stretch="always")
        self.tv_tm = ttk.Treeview(box_tm, columns=("well", "target", "tm"),
                                  show="headings", height=6)
        for col, text, width in (("well", "孔位", 62), ("target", "基因", 120),
                                 ("tm", "Tm (℃)", 92)):
            self.tv_tm.heading(col, text=text)
            self.tv_tm.column(col, width=width, anchor="center", stretch=True)
        sb_tm = ttk.Scrollbar(box_tm, orient="vertical", command=self.tv_tm.yview)
        self.tv_tm.configure(yscrollcommand=sb_tm.set)
        self.tv_tm.pack(side="left", fill="both", expand=True)
        sb_tm.pack(side="right", fill="y")

        # 孔板视图（对应 CFX 的 Plate 视图，板图与右侧信息栏之间可拖动）
        tab_plate = ttk.Frame(self.nb)
        self.nb.add(tab_plate, text="孔板")
        plate_pw = _splitter(tab_plate, "horizontal")
        plate_pw.pack(fill="both", expand=True, padx=6, pady=6)
        holder = ttk.Frame(plate_pw)
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        plate_pw.add(holder, minsize=320, stretch="always")
        self.plate_map = tk.Canvas(holder, background="#FFFFFF",
                                   highlightthickness=1,
                                   highlightbackground="#C9D3E0")
        vsb = ttk.Scrollbar(holder, orient="vertical", command=self.plate_map.yview)
        hsb = ttk.Scrollbar(holder, orient="horizontal", command=self.plate_map.xview)
        self.plate_map.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.plate_map.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="we")
        self.plate_map.bind("<Configure>", lambda e: self.draw_plate_map())
        self.plate_map.bind("<Button-1>", self.on_map_click)
        side = ttk.Frame(plate_pw, padding=(8, 4, 4, 4))
        plate_pw.add(side, minsize=220, width=300, stretch="never")
        ttk.Label(side, text="板位大小", font=FONT_BOLD,
                  foreground="#17365D").pack(anchor="w")
        self.cmb_map_size = ttk.Combobox(side, state="readonly", width=8,
                                         values=("小", "标准", "大", "特大"))
        self.cmb_map_size.set("标准")
        self.cmb_map_size.pack(anchor="w", pady=(4, 14))
        self.cmb_map_size.bind("<<ComboboxSelected>>",
                               lambda e: self.draw_plate_map())
        ttk.Label(side, text="孔位信息", font=FONT_BOLD,
                  foreground="#17365D").pack(anchor="w")
        self.txt_well = tk.Text(side, width=34, height=13, font=FONT_SM,
                                relief="flat", background="#FFFFFF",
                                highlightthickness=1, highlightbackground="#C9D3E0",
                                padx=8, pady=6)
        self.txt_well.pack(fill="x", pady=(6, 14))
        ttk.Label(side, text="基因图例", font=FONT_BOLD,
                  foreground="#17365D").pack(anchor="w")
        self.txt_legend = tk.Text(side, width=30, height=12, font=FONT_SM,
                                  relief="flat", background="#FFFFFF",
                                  highlightthickness=1, highlightbackground="#C9D3E0",
                                  padx=8, pady=6)
        self.txt_legend.pack(fill="both", expand=True, pady=(6, 0))

        # 运行信息页（对应 CFX 的 Run Information / QC）
        tab_info = ttk.Frame(self.nb)
        self.nb.add(tab_info, text="运行信息")
        self.txt_info = tk.Text(tab_info, wrap="word", font=FONT_SM, relief="flat",
                                background="#FAFBFD", padx=14, pady=12)
        self.txt_info.pack(fill="both", expand=True)

        # 提示页
        tab_msg = ttk.Frame(self.nb)
        self.nb.add(tab_msg, text="提示")
        self.txt_msg = tk.Text(tab_msg, wrap="word", font=FONT_SM, relief="flat",
                               background="#FAFBFD", padx=14, pady=12)
        self.txt_msg.pack(fill="both", expand=True)

    # ---------------- 孔位选择窗口 ----------------
    def open_well_window(self):
        if self._well_win is not None and self._well_win.winfo_exists():
            self._well_win.deiconify()
            self._well_win.lift()
            self._well_win.focus_set()
            return
        win = tk.Toplevel(self)
        self._well_win = win
        win.title("孔位选择 · 96 孔板")
        win.transient(self)
        win.geometry("840x640")
        win.minsize(720, 580)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(1, weight=1)

        bar = ttk.Frame(win, padding=(12, 10))
        bar.grid(row=0, column=0, sticky="we")
        self._well_lbl = ttk.Label(bar, text="", font=FONT_BOLD, foreground="#17365D")
        self._well_lbl.pack(side="left")
        ttk.Button(bar, text="全选", width=7,
                   command=self.select_all_wells).pack(side="left", padx=(14, 0))
        ttk.Button(bar, text="清空", width=7,
                   command=self.clear_wells).pack(side="left", padx=6)
        ttk.Button(bar, text="按分析孔", width=10,
                   command=self.select_analysis_wells).pack(side="left")
        ttk.Button(bar, text="关闭", width=7,
                   command=self.close_well_window).pack(side="right")

        holder = ttk.Frame(win)
        holder.grid(row=1, column=0, sticky="n", pady=(2, 0))
        self._well_canvas = PlateCanvas(holder, self, cell=56)
        self._well_canvas.pack()
        ttk.Label(win, foreground="#66707F",
                  text="单击切换单孔；从未选孔按住拖动 = 连续勾选，从已选孔按住拖动 = 连续取消。"
                       "蓝框为已选，颜色代表基因。").grid(row=2, column=0, pady=(6, 12))

        win.protocol("WM_DELETE_WINDOW", self.close_well_window)
        self._sync_well_window()

    def close_well_window(self):
        if self._well_win is not None:
            try:
                self._well_win.destroy()
            except Exception:
                pass
        self._well_win = None
        self._well_canvas = None
        self._well_lbl = None

    def _sync_well_window(self):
        if self._well_lbl is None:
            return
        try:
            self._well_lbl.configure(text=f"已选 {len(self.sel_wells)} 孔")
            if self._well_canvas is not None:
                self._well_canvas.redraw()
        except Exception:
            pass

    def after_well_change(self):
        self._sync_well_window()
        self._update_sel_label()

    def _update_sel_label(self):
        if hasattr(self, "lbl_sel"):
            self.lbl_sel.configure(text=f"已选 {len(self.sel_wells)} 孔")

    def select_all_wells(self):
        if self.dataset:
            self.sel_wells = set(self.dataset.melt)
            self.after_well_change()

    def clear_wells(self):
        self.sel_wells = set()
        self.after_well_change()

    def select_analysis_wells(self):
        if self.result:
            wells = set()
            for r in self.result.rep_rows:
                wells.update(r.wells)
            self.sel_wells = wells
            self.after_well_change()

    # ---------------- 手动剔除孔位窗口 ----------------
    def open_exclude_window(self):
        if not self.dataset:
            messagebox.showinfo("提示", "请先载入数据。")
            return
        if self._excl_win is not None and self._excl_win.winfo_exists():
            self._excl_win.deiconify()
            self._excl_win.lift()
            self._excl_win.focus_set()
            return
        win = tk.Toplevel(self)
        self._excl_win = win
        win.title("手动剔除孔位 · 96 孔板")
        win.transient(self)
        win.geometry("840x660")
        win.minsize(720, 600)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(1, weight=1)

        bar = ttk.Frame(win, padding=(12, 10))
        bar.grid(row=0, column=0, sticky="we")
        self._excl_lbl = ttk.Label(bar, text="", font=FONT_BOLD, foreground="#B03A2E")
        self._excl_lbl.pack(side="left")
        ttk.Button(bar, text="清空", width=7,
                   command=self.clear_exclude_wells).pack(side="left", padx=(14, 0))
        ttk.Button(bar, text="标记疑似离群孔", width=14,
                   command=self.mark_outlier_wells).pack(side="left", padx=6)
        ttk.Button(bar, text="关闭", width=7,
                   command=self.close_exclude_window).pack(side="right")

        holder = ttk.Frame(win)
        holder.grid(row=1, column=0, sticky="n", pady=(2, 0))
        cell = 50
        self._excl_canvas = PlateCanvas(holder, self, cell=cell,
                                        set_attr="exclude_wells",
                                        accent="#C0392B", mark="✕")
        self._excl_canvas.pack()
        ttk.Label(win, foreground="#66707F",
                  text="单击或拖动选择要剔除的孔（红框 ✕）。被剔除的孔不参与 ΔCt 计算，\n"
                       "也不进入柱形图与实验报告（曲线页仍显示原始数据）。").grid(
            row=2, column=0, pady=(6, 12))
        win.protocol("WM_DELETE_WINDOW", self.close_exclude_window)
        self._sync_exclude_window()

    def close_exclude_window(self):
        if self._excl_win is not None:
            try:
                self._excl_win.destroy()
            except Exception:
                pass
        self._excl_win = None
        self._excl_canvas = None
        self._excl_lbl = None

    def _sync_exclude_window(self):
        n = len(self.exclude_wells)
        if hasattr(self, "lbl_excl"):
            self.lbl_excl.configure(text=f"已剔除 {n} 孔")
        if self._excl_lbl is not None:
            try:
                self._excl_lbl.configure(text=f"已剔除 {n} 孔")
                if self._excl_canvas is not None:
                    self._excl_canvas.redraw()
            except Exception:
                pass

    def after_exclude_change(self):
        self._sync_exclude_window()
        self._schedule_exclude_recompute()

    def _schedule_exclude_recompute(self, delay: int = 250):
        """拖动选择时合并重算，松手停顿后再统一计算。"""
        job = getattr(self, "_excl_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._excl_job = self.after(delay, self._do_exclude_recompute)

    def _do_exclude_recompute(self):
        self._excl_job = None
        self._sync_exclude_window()
        self.recompute(quick_charts=True)

    def clear_exclude_wells(self):
        self.exclude_wells.clear()
        self.after_exclude_change()

    def mark_outlier_wells(self, threshold: float = 1.0):
        """把偏离中位数超过 threshold 个循环的少数重复孔加入剔除列表。"""
        ds = self.dataset
        if not ds:
            return
        hidden = set(self.hidden_samples())
        buckets: dict[tuple[str, str], list[tuple[str, float]]] = {}
        for w in ds.wells:
            if w.get("cq") is None:
                continue
            s = (w.get("sample") or "").strip()
            t = (w.get("target") or "").strip()
            if not s or not t or s in hidden:
                continue
            buckets.setdefault((s, t), []).append((w["well"], float(w["cq"])))
        added = 0
        ambiguous = 0
        for reps in buckets.values():
            if len(reps) < 3:
                # 只有 2 个重复孔时无法判断哪个异常，交由人工判断
                if len(reps) == 2 and abs(reps[0][1] - reps[1][1]) > threshold:
                    ambiguous += 1
                continue
            cqs = sorted(cq for _w, cq in reps)
            med = (cqs[len(cqs) // 2] if len(cqs) % 2 else
                   (cqs[len(cqs) // 2 - 1] + cqs[len(cqs) // 2]) / 2)
            bad = [(w, cq) for w, cq in reps if abs(cq - med) > threshold]
            if not bad or len(bad) * 2 >= len(reps):
                continue
            for well, _cq in bad:
                if well not in self.exclude_wells:
                    self.exclude_wells.add(well)
                    added += 1
        self.after_exclude_change()
        msg = f"已标记 {added} 个疑似离群孔"
        if ambiguous:
            msg += f"；另有 {ambiguous} 组仅 2 个重复孔的差异较大，请在孔板上人工选择"
        messagebox.showinfo("标记完成", msg)

    # ---------------- 孔板视图 ----------------
    @staticmethod
    def _tint(color: str, ratio: float = 0.72) -> str:
        color = color.lstrip("#")
        r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
        r, g, b = (int(v + (255 - v) * ratio) for v in (r, g, b))
        return f"#{r:02X}{g:02X}{b:02X}"

    def draw_plate_map(self):
        c = getattr(self, "plate_map", None)
        if c is None:
            return
        c.delete("all")
        ds = self.dataset
        if c.winfo_width() < 120:
            self.after(80, self.draw_plate_map)
            return
        cw = max(c.winfo_width(), 460)
        chh = max(c.winfo_height(), 320)
        fit = int(min((cw - 44) / 12, (chh - 36) / 8))
        fit = max(24, min(fit, 64))
        factor = {"小": 0.75, "大": 1.25, "特大": 1.6}.get(
            self.cmb_map_size.get() if hasattr(self, "cmb_map_size") else "标准", 1.0)
        cell = max(18, int(fit * factor))
        ox, oy = 34, 24
        c.configure(scrollregion=(0, 0, ox + 12 * cell + 6, oy + 8 * cell + 6))
        self._map_geom = (ox, oy, cell)
        for ci in range(12):
            c.create_text(ox + cell * (ci + 0.5), oy / 2, text=str(ci + 1),
                          font=("Microsoft YaHei UI", 9), fill="#66707F")
        for ri in range(8):
            c.create_text(ox / 2, oy + cell * (ri + 0.5), text="ABCDEFGH"[ri],
                          font=("Microsoft YaHei UI", 9), fill="#66707F")

        wells = ds.wells if ds else []
        info = {w["well"]: w for w in wells}
        targets: list[str] = []
        for w in wells:
            t = (w.get("target") or "").strip()
            if t and t not in targets:
                targets.append(t)
        colors = {t: ch.PALETTE[i % len(ch.PALETTE)] for i, t in enumerate(targets)}
        for ri in range(8):
            for ci in range(12):
                well = f"{'ABCDEFGH'[ri]}{ci + 1:02d}"
                x0, y0 = ox + cell * ci, oy + cell * ri
                w = info.get(well)
                if w:
                    t = (w.get("target") or "").strip()
                    fill = self._tint(colors.get(t, "#8497B0"), 0.78)
                    ink = "#1F2430"
                else:
                    fill = "#FFFFFF" if ri % 2 == 0 else "#F5F9FD"
                    ink = "#B9C9D8"
                c.create_rectangle(x0 + 1, y0 + 1, x0 + cell - 1, y0 + cell - 1,
                                   fill=fill, outline="#CFE0EF")
                if w:
                    if t:
                        c.create_text(x0 + cell / 2, y0 + cell * 0.34, text=t[:11],
                                      fill=ink,
                                      font=("Microsoft YaHei UI", 7, "bold"))
                    if cell >= 34:
                        sample = (w.get("sample") or "").strip()
                        c.create_text(x0 + cell / 2, y0 + cell * 0.70,
                                      text=sample[:8], fill=ink,
                                      font=("Microsoft YaHei UI", 6))
                else:
                    c.create_text(x0 + cell / 2, y0 + cell / 2, text=well,
                                  fill=ink, font=("Microsoft YaHei UI", 7))

        if hasattr(self, "txt_legend"):
            self.txt_legend.delete("1.0", "end")
            if not targets:
                self.txt_legend.insert("1.0", "无数据")
            for i, t in enumerate(targets):
                tag = f"lg{i}"
                self.txt_legend.tag_configure(tag, foreground=colors[t])
                self.txt_legend.insert("end", "■ ", tag)
                self.txt_legend.insert("end", f"{t}\n")

    def on_map_click(self, event):
        geom = getattr(self, "_map_geom", None)
        if not geom:
            return
        ox, oy, cell = geom
        if event.x < ox or event.y < oy:
            return
        ci, ri = int((event.x - ox) // cell), int((event.y - oy) // cell)
        if 0 <= ri < 8 and 0 <= ci < 12:
            self._show_well_info(f"{'ABCDEFGH'[ri]}{ci + 1:02d}")

    def _show_well_info(self, well: str):
        if not hasattr(self, "txt_well"):
            return
        ds = self.dataset
        w = next((x for x in (ds.wells if ds else []) if x["well"] == well), None)
        if not w:
            text = f"孔位    {well}\n\n（空孔 / 无数据）"
        else:
            sample = (w.get("sample") or "").strip()
            target = (w.get("target") or "").strip()
            group = self.result.settings.groups.get(sample, "") if self.result else ""
            cq = w.get("cq")
            tm = (ds.melt_tm or {}).get(well)
            cq_line = f"Cq      {cq:.2f}" if cq is not None else "Cq      —"
            text = (f"孔位    {well}\n样本    {sample or '—'}\n基因    {target or '—'}\n"
                    f"分组    {group or '—'}\n{cq_line}\n")
            text += f"Tm      {tm:.2f} ℃\n" if tm else "Tm      —\n"
            text += "溶解曲线  有" if well in ds.melt else "溶解曲线  无"
        self.txt_well.delete("1.0", "end")
        self.txt_well.insert("1.0", text)

    def _fill_run_info(self):
        if not hasattr(self, "txt_info"):
            return
        ds = self.dataset
        lines: list[str] = []
        if ds:
            for k, v in (ds.run_info or {}).items():
                if v and not str(k).startswith("_"):
                    lines.append(f"{k}：{v}")
            if lines:
                lines.append("")
            lines.append(f"原始数据：{ds.pcrd_path or '—'}")
            lines.append(f"Cq 结果表：{ds.cq_path or '—'}")
            lines.append(f"孔位数量：{len(ds.wells)}（有 Cq {sum(1 for w in ds.wells if w.get('cq') is not None)}）")
            lines.append(f"溶解曲线：{len(ds.melt)} 条；扩增曲线：{len(ds.amp)} 条")
            if self.result:
                st = self.result.settings
                lines += ["", f"内参基因：{st.ref_gene}", f"校准样本：{st.control_sample}",
                          f"对照组：{st.control_group}", f"目的基因：{'、'.join(st.targets)}"]
        else:
            lines.append("尚未载入数据。")
        warn = list(ds.warnings) if ds else []
        if self.result:
            warn += list(self.result.warnings)
        if warn:
            lines += ["", "数据检查 / 质控："] + [f"· {x}" for x in warn]
        self.txt_info.delete("1.0", "end")
        self.txt_info.insert("1.0", "\n".join(lines))

    # ---------------- 数据载入 ----------------
    def on_open_any(self):
        path = filedialog.askopenfilename(
            title="选择 CFX 导出结果或原始数据",
            filetypes=[("CFX 结果/原始数据", "*.xlsx *.pcrd"), ("所有文件", "*.*")])
        if not path:
            return
        self.load_any(path)

    def on_open_xlsx(self):
        path = filedialog.askopenfilename(title="选择 Quantification Cq Results 表格",
                                          filetypes=[("Excel 表格", "*.xlsx *.xlsm")])
        if path:
            self.load_any(path)

    def on_open_pcrd(self):
        path = filedialog.askopenfilename(title="选择 .pcrd 原始数据",
                                          filetypes=[("Bio-Rad 原始数据", "*.pcrd")])
        if path:
            self.load_any(path)

    def load_any(self, path):
        try:
            self.configure(cursor="watch")
            self.update_idletasks()
            ds = autoload(path)
        except Exception as exc:
            messagebox.showerror("载入失败", f"{exc}")
            return
        finally:
            self.configure(cursor="")

        self.dataset = ds
        self.after_load()

    def after_load(self):
        ds = self.dataset
        assert ds is not None
        name = os.path.basename(ds.cq_path or ds.pcrd_path)
        extra = "含溶解曲线" if ds.has_melt else "无溶解曲线"
        self.lbl_file.configure(text=f"{name}　({len(ds.wells)} 孔 · {extra})")

        # 初始孔位选择：有 Cq 且有溶解曲线的孔
        used = {w["well"] for w in ds.wells
                if w.get("cq") is not None and (w.get("target") or "").strip()}
        self.sel_wells = (used & set(ds.melt)) if ds.melt else set()
        if ds.melt and not self.sel_wells:
            self.sel_wells = set(ds.melt)
        self._update_sel_label()
        self._sync_well_window()

        # 新的数据文件：清空手动剔除的孔
        self.exclude_wells = set()
        self._sync_exclude_window()

        if not any(w.get("cq") is not None for w in ds.wells):
            messagebox.showwarning(
                "缺少 Cq 数值",
                "当前数据不含任何 Cq 数值，无法计算相对表达量。\n\n"
                "原因通常是选到了 “Quantification Amplification Results”（扩增数据）表。\n"
                "请在 Bio-Rad CFX Maestro 中导出 “Quantification Cq Results”，"
                "或直接打开 .pcrd 原始文件（程序会自动配对同目录的 Cq 结果表）。")

        # 内参候选
        cands = detect_reference_candidates(ds.wells)
        genes = [c[0] for c in cands] or ds.targets
        self.cmb_ref["values"] = genes
        ref = genes[0] if genes else ""
        self.cmb_ref.set(ref)

        # 目的基因列表（排除当前内参）
        self._rebuild_target_list()
        self.lst_targets.selection_set(0, "end")

        # 分组默认：出现在最多目的基因上的样本 → 对照组
        self.sample_groups = self._guess_groups(ds)
        self.sample_use = {s: True for s in ds.samples}
        groups = sorted(set(self.sample_groups.values()))
        self.cmb_ctrl["values"] = groups
        self.cmb_ctrl.set("对照组" if "对照组" in groups else (groups[0] if groups else ""))

        # 校准样本：优先 293T-RFP，其次对照组内第一个样本
        self.cmb_ctrl_sample["values"] = ds.samples
        ctrl_name = self.cmb_ctrl.get()
        ctrl_members = [s for s in ds.samples if self.sample_groups.get(s) == ctrl_name]
        if "293T-RFP" in ds.samples:
            self.cmb_ctrl_sample.set("293T-RFP")
        elif ctrl_members:
            self.cmb_ctrl_sample.set(ctrl_members[0])
        else:
            self.cmb_ctrl_sample.set(ds.samples[0] if ds.samples else "")

        # 曲线页样本下拉框
        self.cmb_curve_sample["values"] = ds.samples
        default_sample = "293T-RFP" if "293T-RFP" in ds.samples else (
            ds.samples[0] if ds.samples else "")
        self.cmb_curve_sample.set(default_sample)
        if hasattr(self, "cmb_curve_gene"):
            self.cmb_curve_gene["values"] = ["全部"] + list(ds.targets)
            self.cmb_curve_gene.set("全部")

        warnings = list(ds.warnings)
        if warnings:
            self.var_status.set("；".join(warnings))
        else:
            self.var_status.set("数据已载入。选择内参、目的基因与分组后将自动计算。")
        self.refresh_group_table()
        self.recompute()
        self.draw_plate_map()
        self._fill_run_info()

    def _guess_groups(self, ds: Dataset) -> dict[str, str]:
        target_count: dict[str, set] = {}
        for w in ds.wells:
            s = (w.get("sample") or "").strip()
            t = (w.get("target") or "").strip()
            if s and t and w.get("cq") is not None:
                target_count.setdefault(s, set()).add(t)
        groups = {}
        assumed_ctrl = None
        if target_count:
            assumed_ctrl = max(target_count, key=lambda s: len(target_count[s]))
        for s in ds.samples:
            low = s.lower()
            if any(k in low for k in ("control", "ctrl", "对照", "wt", "nc", "mock")):
                groups[s] = "对照组"
            elif s == assumed_ctrl:
                groups[s] = "对照组"
            else:
                groups[s] = "实验组"
        return groups

    # ---------------- 分组编辑 ----------------
    def refresh_group_table(self):
        ds = self.dataset
        tv = self.tv_group
        selected = set(tv.selection())
        tv.delete(*tv.get_children())
        if not ds:
            if hasattr(self, "lbl_grp_count"):
                self.lbl_grp_count.configure(text="")
            return
        ctrl = self.cmb_ctrl.get()
        ref_gene = self.cmb_ref.get()
        # 单次遍历统计各样本的内参 Cq 与有效孔数，避免逐样本重复扫描全部孔
        ref_sum: dict[str, float] = {}
        ref_n: dict[str, int] = {}
        n_wells: dict[str, int] = {}
        for w in ds.wells:
            if w.get("cq") is None:
                continue
            s = (w.get("sample") or "").strip()
            n_wells[s] = n_wells.get(s, 0) + 1
            if (w.get("target") or "").strip() == ref_gene:
                ref_sum[s] = ref_sum.get(s, 0.0) + w["cq"]
                ref_n[s] = ref_n.get(s, 0) + 1
        prefix = self.var_prefix.get().strip().lower() if hasattr(self, "var_prefix") else ""
        shown = 0
        for s in ds.samples:
            if prefix and not s.lower().startswith(prefix):
                continue
            shown += 1
            g = self.sample_groups.get(s, "实验组")
            ref_txt = f"{ref_sum[s] / ref_n[s]:.2f}" if ref_n.get(s) else "—"
            tv.insert("", "end", iid=s,
                      values=("☑" if self.sample_use.get(s, True) else "☐",
                              s, g, ref_txt, n_wells.get(s, 0)),
                      tags=("ctrl",) if g == ctrl else ())
        keep = [s for s in selected if tv.exists(s)]
        if keep:
            tv.selection_set(keep)
        if hasattr(self, "lbl_grp_count"):
            self.lbl_grp_count.configure(
                text=f"{shown}/{len(ds.samples)}" if prefix else f"{len(ds.samples)} 个")
        self._sync_report_groups()

    def on_group_use_click(self, event):
        """点「显示」列切换该样本是否参与柱形图/热图/报告。

        只更新当前行的单元格并合并图表刷新，避免整表重建造成的卡顿。"""
        tv = self.tv_group
        row = tv.identify_row(event.y)
        if not row or tv.identify_column(event.x) != "#1":
            return
        on = not self.sample_use.get(row, True)
        self.sample_use[row] = on
        tv.set(row, "use", "☑" if on else "☐")
        self._schedule_chart_refresh()
        return "break"  # 不改变行选中状态，勾选更顺滑

    def _schedule_chart_refresh(self, delay: int = 160):
        """合并连续勾选操作，停顿后再统一重绘图表。"""
        job = getattr(self, "_chart_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._chart_job = self.after(delay, self._do_chart_refresh)

    def _do_chart_refresh(self):
        self._chart_job = None
        if self.result:
            self.refresh_charts(quick=True)

    def set_all_samples(self, on: bool):
        """批量设置「显示」列；输入前缀时只作用于匹配的样本。"""
        ds = self.dataset
        if not ds:
            return
        prefix = self.var_prefix.get().strip().lower() if hasattr(self, "var_prefix") else ""
        targets = ([s for s in ds.samples if s.lower().startswith(prefix)]
                   if prefix else list(ds.samples))
        for s in targets:
            self.sample_use[s] = on
            if self.tv_group.exists(s):
                self.tv_group.set(s, "use", "☑" if on else "☐")
        self._schedule_chart_refresh()

    # ---------------- 前缀搜索 / 自动分组 ----------------
    def _prefix_matched(self) -> list[str]:
        ds = self.dataset
        if not ds:
            return []
        p = self.var_prefix.get().strip().lower() if hasattr(self, "var_prefix") else ""
        if not p:
            return []
        return [s for s in ds.samples if s.lower().startswith(p)]

    def on_prefix_changed(self, event=None):
        """输入停顿 350ms 后再过滤/分组，避免每敲一个键就重算。"""
        job = getattr(self, "_prefix_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._prefix_job = self.after(350, self.apply_prefix)

    def apply_prefix(self):
        self._prefix_job = None
        if not self.dataset:
            return
        matched = self._prefix_matched()
        if not matched or not self.var_auto_group.get():
            self.refresh_group_table()
            return
        group = self.cmb_prefix_group.get() or "实验组"
        changed = False
        for s in matched:
            if self.sample_groups.get(s) != group:
                self.sample_groups[s] = group
                changed = True
        groups = sorted(set(self.sample_groups.values()))
        self.cmb_ctrl["values"] = groups
        if self.cmb_ctrl.get() not in groups:
            self.cmb_ctrl.set("对照组" if "对照组" in groups else (groups[0] if groups else ""))
        self.refresh_group_table()
        if changed:
            self.recompute(quick_charts=True)

    def clear_prefix(self):
        self.var_prefix.set("")
        self.refresh_group_table()

    def hidden_samples(self) -> list[str]:
        """未勾选的样本（不参与柱形图/热图/报告）。"""
        return [s for s, on in self.sample_use.items() if not on]

    def chart_result(self):
        """按样本勾选过滤后的结果，供柱形图与热图使用。"""
        off = self.hidden_samples()
        if not off or not self.result:
            return self.result
        from dataclasses import replace
        st = replace(self.result.settings,
                     exclude_samples=list(self.result.settings.exclude_samples) + off)
        if st.control_sample in off:
            st.control_sample = ""
        return analyze(self.dataset.wells, st)

    def _sync_report_groups(self):
        """按当前分组刷新「报告包含分组」勾选项。"""
        box = getattr(self, "frm_report_group_box", None)
        if box is None:
            return
        groups = sorted(set(self.sample_groups.values()),
                        key=lambda g: (g != self.cmb_ctrl.get(), g))
        old = {g: v.get() for g, v in self.report_group_vars.items()}
        for w in box.winfo_children():
            w.destroy()
        self.report_group_vars = {}
        ttk.Label(box, text="报告包含分组：").pack(side="left")
        for g in groups:
            var = tk.BooleanVar(value=old.get(g, True))
            self.report_group_vars[g] = var
            ttk.Checkbutton(box, text=g, variable=var).pack(side="left")

    def report_view(self):
        """按分组勾选 + 样本勾选过滤数据与结果（用于生成报告）。"""
        checked = {g for g, v in self.report_group_vars.items() if v.get()}
        keep = {s for s, g in self.sample_groups.items()
                if (not checked or g in checked) and self.sample_use.get(s, True)}
        excl = set(self.exclude_wells)
        keep_all = keep == set(self.sample_groups)
        if keep_all and not excl:
            return self.dataset, self.result
        st = self.collect_settings()
        st.exclude_samples = [s for s in self.sample_groups if s not in keep]
        st.exclude_wells = excl
        if st.control_sample and st.control_sample not in keep:
            st.control_sample = ""
        res = analyze(self.dataset.wells, st)
        import copy
        ds = copy.copy(self.dataset)
        ds.wells = [w for w in self.dataset.wells
                    if w.get("well") not in excl
                    and (keep_all or (w.get("sample") or "").strip() in keep)]
        ds.amp = {w: c for w, c in self.dataset.amp.items() if w not in excl}
        ds.melt = {w: c for w, c in self.dataset.melt.items() if w not in excl}
        if self.dataset.melt_tm:
            ds.melt_tm = {w: t for w, t in self.dataset.melt_tm.items() if w not in excl}
        return ds, res

    def on_group_double_click(self, event):
        row = self.tv_group.identify_row(event.y)
        col = self.tv_group.identify_column(event.x)
        if not row:
            return
        if col != "#3":
            return
        x, y, w, h = self.tv_group.bbox(row, col)
        cur = self.sample_groups.get(row, "实验组")
        entry = ttk.Entry(self.tv_group)
        entry.insert(0, cur)
        entry.select_range(0, "end")
        entry.focus_set()
        entry.place(x=x, y=y, width=w, height=h)

        def commit(event=None):
            val = entry.get().strip() or cur
            entry.destroy()
            self.sample_groups[row] = val
            groups = sorted(set(self.sample_groups.values()))
            self.cmb_ctrl["values"] = groups
            if self.cmb_ctrl.get() not in groups:
                self.cmb_ctrl.set(groups[0] if groups else "")
            self.refresh_group_table()
            self.recompute(quick_charts=True)

        entry.bind("<Return>", commit)
        entry.bind("<FocusOut>", commit)
        entry.bind("<Escape>", lambda e: entry.destroy())

    def set_group_for_selected(self, group, all_rows=False):
        rows = self.tv_group.get_children() if all_rows else self.tv_group.selection()
        if not rows:
            return
        for s in rows:
            self.sample_groups[s] = group
        groups = sorted(set(self.sample_groups.values()))
        self.cmb_ctrl["values"] = groups
        if self.cmb_ctrl.get() not in groups:
            self.cmb_ctrl.set("对照组" if "对照组" in groups else (groups[0] if groups else ""))
        self.refresh_group_table()
        self.recompute(quick_charts=True)

    def select_all_targets(self):
        self.lst_targets.selection_set(0, "end")
        self.recompute()

    def clear_targets(self):
        self.lst_targets.selection_clear(0, "end")
        self.recompute()

    # ---------------- 内参 / 目的基因联动 ----------------
    def on_targets_changed(self, event=None):
        if getattr(self, "_refreshing_targets", False):
            return
        self.recompute()

    def on_ref_changed(self):
        """切换内参基因：重建目的基因列表（原内参将回到可选列表）。"""
        self._rebuild_target_list()
        self.recompute()

    def _rebuild_target_list(self):
        ds = self.dataset
        if not ds:
            return
        ref = self.cmb_ref.get().strip()
        genes = [c[0] for c in detect_reference_candidates(ds.wells)] or list(ds.targets)
        if ref and ref not in genes:
            genes.insert(0, ref)
        old = [self.lst_targets.get(i) for i in self.lst_targets.curselection()]
        all_selected = bool(old) and len(old) == self.lst_targets.size()
        new_targets = [g for g in genes if g != ref]

        self._refreshing_targets = True
        try:
            self.lst_targets.delete(0, "end")
            for g in new_targets:
                self.lst_targets.insert("end", g)
            if all_selected:
                self.lst_targets.selection_set(0, "end")
            else:
                for i, g in enumerate(new_targets):
                    if g in old:
                        self.lst_targets.selection_set(i)
            if hasattr(self, "cmb_bar_gene"):
                cur = self.cmb_bar_gene.get()
                values = ["全部"] + new_targets
                self.cmb_bar_gene["values"] = values
                if cur in values:
                    self.cmb_bar_gene.set(cur)
                else:
                    self.cmb_bar_gene.set(new_targets[0] if new_targets else "全部")
        finally:
            self._refreshing_targets = False

    # ---------------- 计算 ----------------
    def collect_settings(self) -> Settings:
        ref = self.cmb_ref.get().strip()
        idxs = self.lst_targets.curselection()
        targets = [self.lst_targets.get(i) for i in idxs]
        return Settings(
            ref_gene=ref,
            targets=targets,
            groups=dict(self.sample_groups),
            control_group=self.cmb_ctrl.get().strip(),
            control_sample=self.cmb_ctrl_sample.get().strip(),
            exclude_wells=set(self.exclude_wells),
            drop_outliers=bool(self.var_drop.get()),
        )

    def recompute(self, quick_charts: bool = False):
        if not self.dataset:
            return
        st = self.collect_settings()
        if not st.ref_gene:
            return
        try:
            res = analyze(self.dataset.wells, st)
        except Exception:
            self.txt_msg.delete("1.0", "end")
            self.txt_msg.insert("1.0", traceback.format_exc())
            return
        self.result = res
        try:
            self.render_result_table()
            self.refresh_charts(quick=quick_charts)
            self.render_messages()
        except Exception:
            log_exception("界面刷新异常")

    def render_result_table(self):
        tv = self.tv_result
        tv.delete(*tv.get_children())
        res = self.result
        if not res:
            return
        for row in res.table:
            if row["type"] == "rep":
                values = (
                    row["target"], row["sample"], row["group"], row["n"],
                    _fmt(row["ref_ct"]), _fmt(row["target_ct"]),
                    _fmt(row.get("cq_sd")),
                    f"{row['cq_cv']:.1f}%" if row.get("cq_cv") is not None else "—",
                    _fmt(row["dct"]), _fmt(row["ddct"]), _fmt(row["rel"], 3),
                    f"{row['diff_pct']:.1f}%" if row["diff_pct"] is not None else "—",
                    "", "",
                )
                tv.insert("", "end", values=values, tags=("ctrl",) if row["is_control"] else ())
            else:
                values = (
                    row["target"], "组内汇总", row["group"], row["n"],
                    "", "",
                    _fmt(row.get("cq_sd")),
                    f"{row['cq_cv']:.1f}%" if row.get("cq_cv") is not None else "—",
                    _fmt(row["dct"]), _fmt(row["ddct"]), "",
                    "",
                    _fmt(row["mean"], 3), _fmt(row["sd"], 3),
                )
                tv.insert("", "end", values=values, tags=("sum",))

    def render_messages(self):
        self.txt_msg.delete("1.0", "end")
        lines = []
        if self.dataset and self.dataset.warnings:
            lines.append("【数据载入提示】")
            lines.extend("· " + w for w in self.dataset.warnings)
            lines.append("")
        if self.result and self.result.warnings:
            lines.append("【分析提示】")
            lines.extend("· " + w for w in self.result.warnings)
            lines.append("")
        lines.append("【计算说明】")
        lines.append("每个（样本 × 基因）的重复孔 Cq 先求均值")
        lines.append("ΔCt = 目的基因 Cq 均值 − 同一样本内参基因 Cq 均值")
        ctrl_sample = self.cmb_ctrl_sample.get().strip() or "对照组均值"
        lines.append(f"ΔΔCt = 样本 ΔCt − 校准样本（{ctrl_sample}）ΔCt")
        lines.append("2^-ΔΔCt = 2^(−ΔΔCt)；表达量差值(%) = (1 − 2^-ΔΔCt) × 100")
        lines.append("重复孔 Cq SD / CV = 同一（样本 × 基因）各重复孔 Cq 的标准偏差与变异系数，"
                     "用于判断 3 个技术重复孔是否相差过大，CV ≤ 2%（SD ≤ 0.5）视为可接受")
        lines.append("组均值 / 组内 SD = 组内各样本 2^-ΔΔCt 的均值与标准偏差（n−1），即柱形图的误差线")
        lines.append("报告「详细计算过程」按每个重复孔单独计算 ΔCT → ΔΔCT → 2^-ΔΔCt，"
                     "再对该样本全部重复孔求平均值、标准偏差与 CV")
        lines.append("校准样本自身的 2^-ΔΔCt 恒为 1.000")
        if self.dataset and self.dataset.has_melt:
            lines.append("")
            lines.append("【溶解曲线】取自 .pcrd 原始下机数据，Tm 为 −dF/dT 主峰温度。")
        self.txt_msg.insert("1.0", "\n".join(lines))

    # ---------------- 图表 ----------------
    def refresh_charts(self, quick: bool = False):
        if not self.result or not self.dataset:
            return
        res = self.chart_result() or self.result
        st = res.settings
        png = ch.bar_chart(res, st.control_group, log=self.var_log.get(),
                           only_target="" if self.cmb_bar_gene.get() == "全部"
                           else self.cmb_bar_gene.get())
        self._chart_png["bar"] = png
        self._photo_cache.pop("bar", None)
        self._pending_charts.add("bar")
        heat = ch.heatmap_chart(res)
        if heat:
            self._chart_png["heat"] = heat
            self._photo_cache.pop("heat", None)
            self._pending_charts.add("heat")
        if not quick:
            self.refresh_curve_charts()

    def refresh_curve_charts(self):
        """三条曲线只跟随「样本」下拉框，与孔位勾选无关。"""
        if not self.dataset or "amp" not in self.chart_tabs:
            return
        ds = self.dataset
        sample = self.cmb_curve_sample.get().strip() if hasattr(self, "cmb_curve_sample") else ""
        gene = self.cmb_curve_gene.get().strip() if hasattr(self, "cmb_curve_gene") else "全部"
        wells = {w["well"] for w in ds.wells
                 if (w.get("sample") or "").strip() == sample
                 and (gene in ("", "全部") or (w.get("target") or "").strip() == gene)}
        labels = {w["well"]: (w.get("target") or "").strip() or w["well"]
                  for w in ds.wells if w["well"] in wells}
        amp_curves = {w: c for w, c in ds.amp.items() if w in wells}
        melt_curves = {w: c for w, c in ds.melt.items() if w in wells}
        pngs = (
            ("amp", ch.amp_chart(amp_curves, labels, title=f"扩增曲线 · {sample}")),
            ("melt", ch.melt_curve_chart(melt_curves, labels, f"溶解曲线 · {sample}")),
            ("peak", ch.melt_peak_chart(melt_curves, labels, title=f"溶解峰 (-dF/dT) · {sample}")),
        )
        for key, data in pngs:
            self._chart_png[key] = data
            self._photo_cache.pop(key, None)
            self._pending_charts.add(key)
        if hasattr(self, "lbl_curve_info"):
            self.lbl_curve_info.configure(
                text=f"{sample}：{len(wells)} 个孔，{len(amp_curves)} 条扩增曲线，"
                     f"{len(melt_curves)} 条溶解曲线")
        if hasattr(self, "tv_tm"):
            self.tv_tm.delete(*self.tv_tm.get_children())
            rows = []
            for w in ds.wells:
                if (w.get("sample") or "").strip() != sample:
                    continue
                if gene not in ("", "全部") and (w.get("target") or "").strip() != gene:
                    continue
                tm = (ds.melt_tm or {}).get(w["well"])
                if tm:
                    rows.append((w["well"], (w.get("target") or "").strip(), tm))
            for well, target, tm in sorted(rows, key=lambda r: (r[1], r[0])):
                self.tv_tm.insert("", "end", values=(well, target, f"{tm:.2f}"))

    def _drain_charts(self):
        try:
            if self.winfo_exists() and self._pending_charts:
                keys = list(self._pending_charts)
                self._pending_charts.clear()
                for key in keys:
                    self._show_image(self.chart_tabs.get(key),
                                     self._chart_png.get(key, b""), key)
        except Exception:
            log_exception("刷新图表异常")
        try:
            if self.winfo_exists():
                self.after(150, self._drain_charts)
        except Exception:
            pass

    def _show_image(self, canvas: tk.Canvas | None, png: bytes, key: str = ""):
        if canvas is None:
            return
        canvas.delete("all")
        if not png:
            canvas.create_text(20, 20, anchor="nw", text="（无可用数据）",
                               font=FONT, fill="#66707F")
            return
        cw = max(canvas.winfo_width(), 200)
        chh = max(canvas.winfo_height(), 200)
        cached = self._photo_cache.get(key)
        if key and cached and cached[0] == cw and cached[1] == chh:
            photo = cached[2]
            self._img_refs[canvas] = photo
            canvas.create_image(cw // 2, max(6, (chh - photo.height()) // 2),
                                anchor="n", image=photo)
            return
        try:
            from PIL import Image, ImageTk
            import io as _io
            img = Image.open(_io.BytesIO(png))
            scale = min(cw / img.width, chh / img.height, 2.2)
            if abs(scale - 1.0) > 0.02:
                resized = img.resize((max(1, int(img.width * scale)),
                                      max(1, int(img.height * scale))), Image.LANCZOS)
                img.close()
                img = resized
            photo = ImageTk.PhotoImage(img)
            draw_h = img.height
            img.close()
            self._img_refs[canvas] = photo
            if key:
                self._photo_cache[key] = (cw, chh, photo)
            canvas.create_image(cw // 2, max(6, (chh - draw_h) // 2), anchor="n", image=photo)
        except Exception:
            tmp = os.path.join(os.environ.get("TEMP", "."), f"qpcr_chart_{id(canvas)}.png")
            with open(tmp, "wb") as fh:
                fh.write(png)
            try:
                photo = tk.PhotoImage(file=tmp)
            except tk.TclError:
                return
            factor = max(1, int(photo.width() / cw) + 1)
            photo = photo.subsample(factor, factor)
            self._img_refs[canvas] = photo
            canvas.create_image(cw // 2, 10, anchor="n", image=photo)

    def _redraw_chart(self, key: str):
        png = self._chart_png.get(key, b"")
        if png:
            self._show_image(self.chart_tabs.get(key), png, key)

    # ---------------- 输出 ----------------
    def _out_dir(self) -> str:
        base = os.path.dirname(self.dataset.cq_path or self.dataset.pcrd_path) if self.dataset else os.getcwd()
        out = os.path.join(base, "分析结果")
        os.makedirs(out, exist_ok=True)
        return out

    def on_export(self):
        if not self._check_ready():
            return
        out = self._out_dir()
        import datetime
        path = os.path.join(out, f"qPCR结果_{datetime.datetime.now():%Y%m%d-%H%M}.xlsx")
        try:
            export_excel(self.dataset, self.result, path)
        except Exception as exc:
            messagebox.showerror("导出失败", str(exc))
            return
        self.var_status.set(f"已导出：{path}")
        if messagebox.askyesno("导出完成", f"已保存到：\n{path}\n\n是否打开所在文件夹？"):
            os.startfile(out)

    def on_export_charts(self):
        if not self._check_ready():
            return
        out = self._out_dir()
        import datetime
        path = os.path.join(out, f"qPCR图表_{datetime.datetime.now():%Y%m%d-%H%M}.xlsx")
        try:
            ds, res = self.report_view()
            export_charts_excel(ds, res, path, melt_wells=set(self.sel_wells))
        except Exception as exc:
            messagebox.showerror("导出失败", f"{exc}\n\n{traceback.format_exc()}")
            return
        self.var_status.set(f"已导出：{path}")
        if messagebox.askyesno("导出完成", f"已保存到：\n{path}\n\n是否打开所在文件夹？"):
            os.startfile(out)

    def on_report(self):
        if not self._check_ready():
            return
        out = self._out_dir()
        try:
            self.configure(cursor="watch")
            self.update_idletasks()
            ds, res = self.report_view()
            path = build_report(ds, res, out, melt_wells=set(self.sel_wells))
        except Exception as exc:
            messagebox.showerror("生成失败", f"{exc}\n\n{traceback.format_exc()}")
            return
        finally:
            self.configure(cursor="")
        self.var_status.set(f"报告已生成：{path}")
        try:
            webbrowser.open("file:///" + path.replace("\\", "/"))
        except Exception:
            pass

    def on_report_pdf(self):
        from .pdfout import html_to_pdf
        if not self._check_ready():
            return
        out = self._out_dir()
        try:
            self.configure(cursor="watch")
            self.update_idletasks()
            ds, res = self.report_view()
            html_path = build_report(ds, res, out, melt_wells=set(self.sel_wells))
            pdf_path = html_to_pdf(html_path)
        except Exception as exc:
            messagebox.showerror("生成 PDF 失败", str(exc))
            return
        finally:
            self.configure(cursor="")
        self.var_status.set(f"PDF 已生成：{pdf_path}")
        os.startfile(pdf_path)

    def on_open_outdir(self):
        if not self.dataset:
            return
        os.startfile(self._out_dir())

    def on_open_biorad(self):
        exe = find_biorad_manager()
        if not exe:
            messagebox.showinfo(
                "未找到 Bio-Rad 软件",
                "未在常见位置找到 BioRadCFXManager.exe。\n\n"
                "本程序分析数据不依赖 Bio-Rad 软件；如需查看原始文件，"
                "请从开始菜单手动启动 CFX Manager。")
            return
        try:
            os.startfile(exe)
            self.var_status.set(f"已启动 Bio-Rad CFX Manager：{exe}")
        except Exception as exc:
            messagebox.showerror("启动失败", str(exc))

    def _check_ready(self) -> bool:
        if not self.dataset:
            messagebox.showinfo("提示", "请先载入数据。")
            return False
        if not self.result or not self.result.rep_rows:
            messagebox.showinfo("提示", "请先选择内参基因、目的基因并设置分组。")
            return False
        return True


def main():
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    try:
        app = App()
        app.mainloop()
    except Exception as exc:
        log_exception("主程序异常")
        try:
            messagebox.showerror(
                "程序异常退出", f"{exc}\n\n错误日志：\n{LOG_PATH}")
        except Exception:
            pass


if __name__ == "__main__":
    main()
