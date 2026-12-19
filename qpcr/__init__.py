"""qPCR 相对表达量分析程序（Bio-Rad CFX）。

模块：
    zipcrypto   —— .pcrd 容器解密（ZipCrypto，Bio-Rad 固定口令）
    pcrd        —— .pcrd 解析：板设置 / 扩增曲线 / 溶解曲线 / 运行信息
    xlsxread    —— 最小 xlsx 读取器（兼容 CFX 导出的大小写不规范条目）
    cqtable     —— 读取 Quantification Cq Results 表格
    dataset     —— 合并 Cq 表与原始数据
    analysis    —— ΔCt / ΔΔCt / 2^-ΔΔCt 与组内统计
    charts      —— 柱形图、溶解曲线、溶解峰、扩增曲线
    report      —— HTML 实验报告与 Excel 导出
    gui         —— tkinter 图形界面
"""

__version__ = "1.0.4"
__all__ = ["zipcrypto", "pcrd", "xlsxread", "cqtable", "dataset", "analysis", "charts", "report"]
