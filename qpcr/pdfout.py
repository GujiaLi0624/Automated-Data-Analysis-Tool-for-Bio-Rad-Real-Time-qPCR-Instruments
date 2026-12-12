"""把 HTML 报告打印成 PDF（调用系统自带 Edge / Chrome 的无头模式）。"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

BROWSER_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def find_browser() -> str:
    for path in BROWSER_CANDIDATES:
        if os.path.isfile(path):
            return path
    return ""


def html_to_pdf(html_path: str, pdf_path: str = "") -> str:
    """把本地 HTML 打印为 PDF，返回 PDF 路径。"""
    html_path = os.path.abspath(html_path)
    pdf_path = pdf_path or os.path.splitext(html_path)[0] + ".pdf"
    exe = find_browser()
    if not exe:
        raise RuntimeError(
            "未找到 Microsoft Edge 或 Chrome，无法直接生成 PDF。\n"
            "HTML 报告已生成，可在浏览器中按 Ctrl+P 另存为 PDF。")

    uri = "file:///" + html_path.replace("\\", "/")
    profile = tempfile.mkdtemp(prefix="qpcr_pdf_")
    try:
        subprocess.run(
            [exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
             f"--user-data-dir={profile}", f"--print-to-pdf={pdf_path}", uri],
            check=False, timeout=180,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except Exception as exc:
        raise RuntimeError(f"调用浏览器打印 PDF 失败：{exc}") from exc
    finally:
        shutil.rmtree(profile, ignore_errors=True)

    if not os.path.isfile(pdf_path) or os.path.getsize(pdf_path) == 0:
        raise RuntimeError("PDF 生成失败，请改用浏览器打开 HTML 报告后打印。")
    return pdf_path
