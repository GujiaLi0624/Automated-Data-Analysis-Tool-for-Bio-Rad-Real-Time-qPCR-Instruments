"""自带卸载：删除安装目录、快捷方式与注册表卸载项。

由 `qPCR分析程序.exe --uninstall` 触发；安装程序写入的卸载入口也指向这里。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

APP_NAME = "qPCR分析程序"
DISPLAY_NAME = "qPCR 分析程序"
UNINSTALL_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\qPCR分析程序"


def _shortcut_paths() -> list[str]:
    appdata = os.environ.get("APPDATA", "")
    return [
        os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs",
                     APP_NAME + ".lnk"),
        os.path.join(os.path.expanduser("~"), "Desktop", APP_NAME + ".lnk"),
    ]


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def build_uninstall_script(install_dir: str, script_path: str) -> str:
    targets = ", ".join(_ps_quote(p) for p in _shortcut_paths())
    return "\n".join([
        "$ErrorActionPreference = 'SilentlyContinue'",
        "Start-Sleep -Seconds 3",
        f"Remove-Item -LiteralPath {targets} -Force",
        f"Remove-Item -LiteralPath {_ps_quote('HKCU:' + UNINSTALL_SUBKEY)} -Recurse -Force",
        f"Remove-Item -LiteralPath {_ps_quote(install_dir)} -Recurse -Force",
        f"Remove-Item -LiteralPath {_ps_quote(script_path)} -Force",
        "",
    ])


def run_uninstall() -> None:
    import tkinter as tk
    from tkinter import messagebox

    if not getattr(sys, "frozen", False):
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(DISPLAY_NAME, "源码运行时无需卸载。")
        root.destroy()
        return

    exe = sys.executable
    install_dir = os.path.dirname(exe)

    root = tk.Tk()
    root.withdraw()
    if not messagebox.askyesno(
            "卸载 " + DISPLAY_NAME,
            f"将从以下位置卸载 {DISPLAY_NAME}：\n\n{install_dir}\n\n"
            "卸载会删除程序文件、桌面与开始菜单快捷方式，是否继续？"):
        root.destroy()
        return
    root.destroy()

    fd, script = tempfile.mkstemp(suffix=".ps1", prefix="qPCR卸载_")
    with os.fdopen(fd, "w", encoding="utf-8-sig") as fh:
        fh.write(build_uninstall_script(install_dir, script))
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
        creationflags=0x08000000,          # CREATE_NO_WINDOW
        close_fds=True)
