"""qPCR 相对表达量分析程序 —— 启动入口。"""

import os
import sys

if getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(sys.executable))

from qpcr.gui import main

if __name__ == "__main__":
    main()
