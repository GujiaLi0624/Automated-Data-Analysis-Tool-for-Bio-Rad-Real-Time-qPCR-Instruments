"""qPCR 分析程序 安装向导（由 PyInstaller 打包为安装包 exe）。

安装动作：关闭旧版本 → 复制主程序 → 创建桌面/开始菜单快捷方式
→ 写入「应用和功能」卸载项（指向 主程序.exe --uninstall）。

静默安装（可批量部署）：
    qPCR分析程序_安装包.exe --silent [--dir <目录>] [--no-desktop]
                            [--no-startmenu] [--no-launch]
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

APP_NAME = "qPCR分析程序"
DISPLAY_NAME = "qPCR 分析程序"
VERSION = "1.0.0"
PUBLISHER = "GujiaLi0624"
UNINSTALL_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\qPCR分析程序"
NO_WINDOW = 0x08000000


def payload_path() -> str:
    """安装包内嵌的主程序位置。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for cand in (os.path.join(base, "payload", APP_NAME + ".exe"),
                 os.path.join(base, "..", "dist", APP_NAME + ".exe")):
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    raise FileNotFoundError("安装包内未找到主程序，请重新下载完整的安装包。")


def default_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", APP_NAME)


def _desktop_lnk() -> str:
    return os.path.join(os.path.expanduser("~"), "Desktop", APP_NAME + ".lnk")


def _startmenu_lnk() -> str:
    appdata = os.environ.get("APPDATA", "")
    return os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs",
                        APP_NAME + ".lnk")


def create_shortcut(lnk: str, target: str) -> None:
    """用 COM 创建快捷方式（无需第三方库）。"""
    def q(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut(%s);"
          "$s.TargetPath=%s;$s.WorkingDirectory=%s;$s.IconLocation=%s;$s.Save()"
          % (q(lnk), q(target), q(os.path.dirname(target)), q(target + ",0")))
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-Command", ps], creationflags=NO_WINDOW, capture_output=True)


def write_registry(install_dir: str, exe: str) -> None:
    import winreg

    key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_SUBKEY)
    size = int(os.path.getsize(exe) / 1024) if os.path.isfile(exe) else 0
    values = [
        ("DisplayName", winreg.REG_SZ, f"{DISPLAY_NAME} {VERSION}"),
        ("DisplayVersion", winreg.REG_SZ, VERSION),
        ("Publisher", winreg.REG_SZ, PUBLISHER),
        ("DisplayIcon", winreg.REG_SZ, exe),
        ("InstallLocation", winreg.REG_SZ, install_dir),
        ("UninstallString", winreg.REG_SZ, f'"{exe}" --uninstall'),
        ("NoModify", winreg.REG_DWORD, 1),
        ("NoRepair", winreg.REG_DWORD, 1),
        ("EstimatedSize", winreg.REG_DWORD, size),
    ]
    for name, kind, value in values:
        winreg.SetValueEx(key, name, 0, kind, value)
    winreg.CloseKey(key)


def install(target: str, desktop: bool = True, startmenu: bool = True,
            log=print) -> str:
    src = payload_path()
    target = os.path.abspath(target)
    log("正在关闭已运行的旧版本…")
    subprocess.run(["taskkill", "/IM", APP_NAME + ".exe", "/F"],
                   creationflags=NO_WINDOW, capture_output=True)
    time.sleep(1.0)

    if not os.path.isdir(target):
        try:
            os.makedirs(target)
        except PermissionError:
            raise PermissionError(
                f"没有权限写入 {target}。\n请改选用户目录，或右键以管理员身份运行安装包。")

    log("正在复制程序文件…")
    exe = os.path.join(target, APP_NAME + ".exe")
    try:
        shutil.copy2(src, exe)
    except PermissionError:
        raise PermissionError(
            f"无法写入 {exe}，程序可能仍在运行或该目录需要管理员权限。")

    if desktop:
        log("正在创建桌面快捷方式…")
        create_shortcut(_desktop_lnk(), exe)
    if startmenu:
        log("正在创建开始菜单项…")
        create_shortcut(_startmenu_lnk(), exe)

    log("正在写入卸载信息…")
    write_registry(target, exe)
    log("安装完成。")
    return exe


class SetupWindow:
    def __init__(self):
        self.root = self._build_root()
        self.exe = ""

    def _build_root(self):
        import tkinter as tk
        from tkinter import ttk

        root = tk.Tk()
        root.title(f"{DISPLAY_NAME} {VERSION} 安装")
        w, h = 620, 400
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2 - 40}")
        root.resizable(False, False)
        try:
            root.iconbitmap(default="")
        except Exception:
            pass

        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        font = ("Microsoft YaHei UI", 10)
        style.configure(".", font=font)
        style.configure("H1.TLabel", font=("Microsoft YaHei UI", 15, "bold"),
                        foreground="#17365D")
        style.configure("Hint.TLabel", font=("Microsoft YaHei UI", 9),
                        foreground="#66707F")

        pad = {"padx": 26}
        ttk.Label(root, text=f"{DISPLAY_NAME} {VERSION}", style="H1.TLabel").pack(
            anchor="w", pady=(20, 2), **pad)
        ttk.Label(root, text="Bio-Rad 荧光定量 PCR 数据分析 · 相对表达量与溶解曲线",
                  style="Hint.TLabel").pack(anchor="w", **pad)

        ttk.Separator(root).pack(fill="x", pady=14, padx=26)

        ttk.Label(root, text="安装位置").pack(anchor="w", **pad)
        row = ttk.Frame(root)
        row.pack(fill="x", padx=26, pady=(4, 0))
        self.var_dir = tk.StringVar(value=default_dir())
        entry = ttk.Entry(row, textvariable=self.var_dir)
        entry.pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="浏览…", command=self.on_browse).pack(side="left", padx=(8, 0))

        opts = ttk.Frame(root)
        opts.pack(anchor="w", padx=26, pady=(14, 0))
        self.var_desktop = tk.BooleanVar(value=True)
        self.var_start = tk.BooleanVar(value=True)
        self.var_launch = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="创建桌面快捷方式",
                        variable=self.var_desktop).pack(side="left")
        ttk.Checkbutton(opts, text="创建开始菜单项",
                        variable=self.var_start).pack(side="left", padx=(16, 0))
        ttk.Checkbutton(opts, text="安装后运行程序",
                        variable=self.var_launch).pack(side="left", padx=(16, 0))

        self.lbl_status = ttk.Label(root, text="点击「开始安装」继续。", style="Hint.TLabel")
        self.lbl_status.pack(anchor="w", padx=26, pady=(18, 4))
        self.bar = ttk.Progressbar(root, mode="determinate", maximum=100)
        self.bar.pack(fill="x", padx=26)

        btns = ttk.Frame(root)
        btns.pack(fill="x", padx=26, pady=20)
        self.btn_install = ttk.Button(btns, text="开始安装", style="Accent.TButton",
                                      command=self.on_install)
        self.btn_install.pack(side="right")
        ttk.Button(btns, text="退出", command=root.destroy).pack(side="right", padx=(0, 8))
        ttk.Label(root, text="安装不需要管理员权限，程序与数据全部保存在本机。",
                  style="Hint.TLabel").pack(anchor="w", padx=26, pady=(0, 12))
        return root

    def on_browse(self):
        from tkinter import filedialog
        path = filedialog.askdirectory(title="选择安装位置",
                                       initialdir=self.var_dir.get() or default_dir())
        if path:
            self.var_dir.set(os.path.join(path, APP_NAME))

    def _status(self, text: str, value: int):
        self.lbl_status.config(text=text)
        self.bar["value"] = value
        self.root.update_idletasks()

    def on_install(self):
        from tkinter import messagebox

        target = self.var_dir.get().strip() or default_dir()
        self.btn_install.config(state="disabled")
        try:
            self._status("正在关闭已运行的旧版本…", 10)
            steps = [
                ("正在复制程序文件…", 40),
                ("正在创建快捷方式…", 60),
                ("正在写入卸载信息…", 80),
            ]
            subprocess.run(["taskkill", "/IM", APP_NAME + ".exe", "/F"],
                           creationflags=NO_WINDOW, capture_output=True)
            time.sleep(0.8)
            os.makedirs(target, exist_ok=True)
            self._status(steps[0][0], steps[0][1])
            self.exe = os.path.join(target, APP_NAME + ".exe")
            shutil.copy2(payload_path(), self.exe)
            self._status(steps[1][0], steps[1][1])
            if self.var_desktop.get():
                create_shortcut(_desktop_lnk(), self.exe)
            if self.var_start.get():
                create_shortcut(_startmenu_lnk(), self.exe)
            self._status(steps[2][0], steps[2][1])
            write_registry(os.path.abspath(target), self.exe)
            self._status("安装完成。", 100)
        except Exception as exc:                     # noqa: BLE001
            self.btn_install.config(state="normal")
            self._status("安装失败。", 0)
            messagebox.showerror("安装失败", f"{exc}")
            return

        messagebox.showinfo("安装完成",
                            f"{DISPLAY_NAME} 已安装到：\n{target}\n\n"
                            "可从桌面快捷方式或开始菜单启动。")
        if self.var_launch.get():
            try:
                os.startfile(self.exe)
            except Exception:
                pass
        self.root.destroy()


def main(argv: list[str]) -> int:
    if "--silent" in argv:
        target = default_dir()
        if "--dir" in argv:
            i = argv.index("--dir")
            if i + 1 < len(argv):
                target = argv[i + 1]
        install(target,
                desktop="--no-desktop" not in argv,
                startmenu="--no-startmenu" not in argv,
                log=lambda m: print(m))
        if "--no-launch" not in argv:
            exe = os.path.join(target, APP_NAME + ".exe")
            if os.path.isfile(exe):
                os.startfile(exe)
        return 0

    SetupWindow().root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
