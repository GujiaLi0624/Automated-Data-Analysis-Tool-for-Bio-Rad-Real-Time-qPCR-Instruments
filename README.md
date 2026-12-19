# 基于 Bio-Rad 荧光定量 PCR 仪器的自动化分析软件

面向 Bio-Rad CFX Connect 荧光定量 PCR 仪的中文桌面分析工具：读取 CFX Manager 导出的 **Cq 结果表（.xlsx）** 与原始下机数据 **（.pcrd）**，自动完成相对表达量（2^-ΔΔCt）与溶解曲线分析，一键生成可直接打印为 PDF 的实验报告。

纯 Python + tkinter 实现，单文件 exe 打包，Windows 双击即用，全程离线、不上传任何数据。

---

## 一、主要功能

### 数据读取
- 读取 CFX 导出的 `Quantification Cq Results` 表格（自动识别含数据的 Cq 工作表，兼容大小写/空格不规范的条目名）
- 解析 `.pcrd` 原始数据：孔位设置、扩增曲线、溶解曲线、溶解峰、Tm 值、运行信息
- Cq 表与原始数据自动按孔位合并；仅有 xlsx 时也能完成相对表达量计算

### 相对表达量计算
- 内参基因（Reference）、目的基因（可多选）、对照组、校准样本均可自由指定
- 重复孔 Cq 求均值 → ΔCt → ΔΔCt → 2^-ΔΔCt → 表达量差值 (%)
- 重复孔一致性：重复孔 Cq 的 SD 与 CV，CV 偏大自动提示
- 组内统计：2^-ΔΔCt 的平均值、标准偏差（n−1）、CV

### 可视化
- 相对表达量柱形图：横坐标为样本，柱高为均值、误差线为 SD、叠加重复孔散点；期刊风格的灰阶配色、显著性括号与 P 值（Welch t 检验）
- 表达量热图：基因 × 样本，色标为 log2(2^-ΔΔCt)
- 扩增曲线 / 溶解曲线 / 溶解峰：可按样本、按基因筛选；扩增曲线自动扣除基线，纵轴为 ΔRn
- Tm 值汇总表
- 96 孔板视图：显示基因与样本、按基因着色、已选孔蓝框、隔行底色，板位大小四档可调
- 所有主区域支持拖动分栏，窗口内自适应缩放，不裁切

### 交互与输出
- 96 孔板独立选孔窗口，支持点选与拖动连续勾选；所有图表只使用勾选孔位
- 样本分组表：`显示` 列可勾选是否参与作图与报告；分组名可双击改为任意名称（支持 2 组、3 组以上）
- 报告包含分组：可按勾选的多组生成报告
- 输出：HTML 实验报告（可直接打印/另存为 PDF）、PDF 报告、结果 Excel、图表 PNG
- 报告章节：分析方法 → 柱形图 → 逐基因详细计算过程 → 结果表 → 各基因扩增/溶解曲线 → 原始 Cq 表 → Tm 汇总 → 运行信息与分组
- 可一键启动本机已安装的 Bio-Rad CFX Manager，与原始软件对照

---

## 二、安装与运行

### 方式一：一键安装包（推荐）

在仓库的 [Releases](https://github.com/GujiaLi0624/Automated-Data-Analysis-Tool-for-Bio-Rad-Real-Time-qPCR-Instruments/releases) 页面下载 **`qPCR_Analyzer_Setup_v1.0.4.exe`**（qPCR 分析程序安装包，约 64 MB），双击后：

1. 选择安装位置（默认 `%LOCALAPPDATA%\Programs\qPCR分析程序`，**无需管理员权限**）
2. 勾选是否创建桌面快捷方式 / 开始菜单项 / 安装后运行
3. 点「开始安装」，完成后即可从桌面或开始菜单启动

卸载：`设置 → 应用 → 已安装的应用 → qPCR 分析程序 → 卸载`，或执行安装目录下的 `qPCR分析程序.exe --uninstall`。

静默安装（适合机房批量部署）：

```powershell
.\qPCR_Analyzer_Setup_v1.0.4.exe --silent --dir "D:\Apps\qPCR" --no-desktop --no-launch
```

### 方式二：直接运行 exe

下载 `qPCR分析程序.exe` 后双击即可，免安装、可放在 U 盘。缺点是升级需手动替换文件。

### 方式三：从源码运行

环境要求：Windows 10 / 11（64 位）、Python 3.10 及以上（开发环境为 3.14）；无需安装 Bio-Rad 软件即可分析。

```bash
git clone https://github.com/GujiaLi0624/Automated-Data-Analysis-Tool-for-Bio-Rad-Real-Time-qPCR-Instruments.git
cd Automated-Data-Analysis-Tool-for-Bio-Rad-Real-Time-qPCR-Instruments
python -m pip install -r requirements.txt
python main.py
```

### 打包 exe / 安装包

```powershell
python -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File .\build.ps1            # 主程序 → dist\qPCR分析程序.exe
powershell -ExecutionPolicy Bypass -File .\installer\build_setup.ps1   # 安装包 → dist\qPCR分析程序_安装包.exe
```

`build.ps1` 会自动检测 `python`（或 `py`），并校验 matplotlib / numpy / Pillow / PyInstaller 是否齐全。

---

## 三、使用步骤

1. `① 打开 Cq 结果表 (.xlsx)`：选择 CFX 导出的 `Quantification Cq Results.xlsx`
2. `② 打开原始数据 (.pcrd)`：选择同一次运行的 `.pcrd`，用于扩增/溶解曲线与 Tm
3. 左侧「分析设置」：指定内参基因、勾选目的基因、选择对照组与校准样本
4. 左侧「样本分组」：点「选中→对照组 / 实验组 / 实验组2」分组，双击「分组」列可自定义组名；`显示` 列控制样本是否参与作图
5. 顶部「孔位选择…」：在独立窗口点选或拖动勾选需要的孔
6. 切换到「结果表 / 相对表达量 / 曲线 / 孔板 / 运行信息」查看分析结果
7. `生成实验报告` / `生成 PDF 报告` / `导出 Excel`

---

## 四、计算原理

对每个（目的基因 × 样本）：

1. 重复孔 Cq 求均值：`Cq_mean = mean(重复孔 Cq)`
2. `ΔCt = Cq_mean(目的基因) − Cq_mean(同一样本内参基因)`
3. `ΔΔCt = ΔCt(样本) − ΔCt(基准)`
   - 基准优先取「校准样本」同一目的基因的 ΔCt；
   - 校准样本缺失时取「对照组」各样本 ΔCt 的均值；
   - 两者都没有时取首个样本 ΔCt，并在报告「数据提示」中注明。
4. `相对表达量 = 2^(-ΔΔCt)`
5. `表达量差值(%) = (1 − 2^(-ΔΔCt)) × 100`
6. 组内统计：对同组各样本的 2^-ΔΔCt 求 `平均值`、`标准偏差（n−1）`、`CV = 标准偏差 / 平均值 × 100%`
7. 重复孔一致性：`CV_rep = SD(重复孔 Cq) / Cq_mean × 100%`，用于判断 3 个重复孔是否差异过大（程序对 CV 偏大的样本给出提示）

---

## 五、输入数据说明

- **Cq 结果表**：CFX Manager 中 `Export → Current Analysis Results → Quantification Cq Results`（.xlsx）
- **原始数据**：`File → Export → All Data Sheets and Run Information`（.pcrd）
- 孔位信息（样本名、目的基因名）取自 Cq 表，因此两文件应为同一次运行
- 仓库**不包含**任何实验数据，请自行放置；`.pcrd`、`.xlsx` 已在 `.gitignore` 中忽略

---

## 六、项目结构

```
.
├── main.py                 # 启动入口
├── qpcr/
│   ├── __init__.py         # 包说明与版本号
│   ├── zipcrypto.py        # .pcrd 容器解密（ZipCrypto）
│   ├── pcrd.py             # .pcrd 解析：板设置 / 扩增 / 溶解 / 运行信息
│   ├── xlsxread.py         # 轻量 xlsx 读取器（仅标准库）
│   ├── cqtable.py          # 定位并读取 Quantification Cq Results 表
│   ├── dataset.py          # 合并 Cq 表与原始曲线数据
│   ├── analysis.py         # ΔCt / ΔΔCt / 2^-ΔΔCt 与组内统计
│   ├── charts.py           # 柱形图、热图、溶解曲线、溶解峰、扩增曲线
│   ├── report.py           # HTML 实验报告与 Excel 导出
│   ├── pdfout.py           # HTML → PDF（调用本机浏览器打印引擎）
│   ├── xlsxout.py          # 轻量 xlsx 写出器（仅标准库）
│   ├── uninstall.py        # 自带卸载（--uninstall）
│   └── gui.py              # tkinter 图形界面
├── installer/
│   ├── setup_gui.py        # 安装向导（可选路径、快捷方式、注册卸载项）
│   └── build_setup.ps1     # 打包安装包
├── icon.ico / icon.png     # 程序图标
├── make_icon.py            # 图标生成脚本
├── build.ps1               # PyInstaller 打包脚本
├── requirements.txt        # 运行依赖
├── README.md
└── .gitignore
```

---

## 七、已知限制

- 仅支持 Bio-Rad CFX 系列（CFX Connect / CFX96 / CFX384）导出的 Cq 表与 .pcrd；其他厂商格式未适配
- .pcrd 的板位数据按 12 列 × 8 行解析，CFX384（16 列）未验证
- PDF 报告依赖本机浏览器的打印引擎（Edge / Chrome），无浏览器时请使用 HTML 报告
- 显著性检验为 Welch 非配对双尾 t 检验，每组样本数 ≥ 2 时才绘制

---

## 八、隐私声明

- 程序完全离线运行，不联网、不收集任何数据
- 所有分析结果仅写入所选输出目录
- 仓库不含任何真实实验数据、样本名称或患者信息

---

## 九、版本

- v1.0.4 —— 修复切换内参基因后目的基因列表不更新的问题：原内参自动回到可选列表，并保留原有勾选
- v1.0.3 —— 新增「手动剔除孔位」：在 96 孔板上点选/拖动剔除任意孔（红框 ✕），可一键标记疑似离群孔；修复自动剔除离群孔时可能删光全部重复孔的问题
- v1.0.2 —— 样本分组体验优化：勾选即时响应（局部更新 + 图表刷新防抖），新增显示列全选/全不选，新增前缀搜索与按前缀自动分组
- v1.0.1 —— 新增「导出图表 Excel」：每张表含 2^-ΔΔCt 柱形图、详细计算过程表与 Melt Peak 溶解峰曲线；实验报告新增 Melt Peak 曲线
- v1.0.0 —— 首个公开版本：Cq/原始数据读取、相对表达量分析、曲线与孔板视图、实验报告（HTML/PDF/Excel）、exe 打包
