"""一键下载并安装 VB-CABLE 虚拟声卡（官方安装包，需要管理员权限）。"""
from __future__ import annotations

import os
import sys
import tempfile
import urllib.request
import webbrowser
import zipfile

PAGE = "https://vb-audio.com/Cable/"
PACKS = (
    "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip",
    "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack45.zip",
    "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack43.zip",
)


def download(progress=None) -> str:
    """下载并解压，返回解压目录。progress(text) 用来更新界面文字。"""
    target = os.path.join(tempfile.gettempdir(), "GameMicDJ_VBCABLE")
    os.makedirs(target, exist_ok=True)
    last_err: Exception | None = None
    for url in PACKS:
        zip_path = os.path.join(target, os.path.basename(url))
        try:
            if progress:
                progress(f"正在下载 {os.path.basename(url)} …")
            urllib.request.urlretrieve(url, zip_path)
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(target)
            return target
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"下载失败：{last_err}")


def run_installer(folder: str) -> None:
    """以管理员身份打开官方安装程序，用户在里面点「Install Driver」。"""
    exe = "VBCABLE_Setup_x64.exe" if sys.maxsize > 2**32 or os.environ.get("PROCESSOR_ARCHITEW6432") else "VBCABLE_Setup.exe"
    path = os.path.join(folder, exe)
    if not os.path.exists(path):
        raise RuntimeError(f"安装包里没找到 {exe}")
    import ctypes

    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", path, None, folder, 1)
    if rc <= 32:
        raise RuntimeError("安装程序没有启动（可能取消了管理员授权）")


def install(progress=None) -> None:
    run_installer(download(progress))


def open_page() -> None:
    webbrowser.open(PAGE)
