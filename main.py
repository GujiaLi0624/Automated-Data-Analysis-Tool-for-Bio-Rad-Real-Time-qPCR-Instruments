"""qPCR 相对表达量分析程序 —— 启动入口。"""

import os
import sys

if getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(sys.executable))

if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        from qpcr.uninstall import run_uninstall
        run_uninstall()
        sys.exit(0)

    from qpcr.gui import main
    main()
