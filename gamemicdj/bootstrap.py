"""首次运行时自动安装缺少的依赖（先用官方源，失败再用清华镜像）。

只用 Python 自带的模块，打包成 exe 后不会用到。
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import threading

REQUIRED = {  # import 名 → pip 包名
    "numpy": "numpy",
    "sounddevice": "sounddevice",
    "soundfile": "soundfile",
    "pynput": "pynput",
    "psutil": "psutil",
    "customtkinter": "customtkinter",
}
if sys.platform == "win32":
    REQUIRED["pycaw"] = "pycaw"
    REQUIRED["comtypes"] = "comtypes"
    REQUIRED["proctap"] = "proc-tap"

MIRRORS = (None, "https://pypi.tuna.tsinghua.edu.cn/simple", "https://mirrors.aliyun.com/pypi/simple/")


def missing() -> list[str]:
    return [pkg for mod, pkg in REQUIRED.items() if importlib.util.find_spec(mod) is None]


def _python_exe() -> str:
    """pythonw.exe 运行时用旁边的 python.exe 跑 pip，避免弹窗/无输出问题。"""
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        cand = exe[:-len("pythonw.exe")] + "python.exe"
        if os.path.exists(cand):
            return cand
    return exe


def pip_install(packages: list[str], log=print) -> bool:
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    for mirror in MIRRORS:
        cmd = [_python_exe(), "-m", "pip", "install", "--disable-pip-version-check", *packages]
        if mirror:
            cmd += ["-i", mirror]
        log("正在安装：" + " ".join(packages) + ("" if not mirror else f"\n（使用镜像 {mirror}）"))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, creationflags=flags, timeout=900)
        except Exception as exc:
            log(f"运行 pip 失败：{exc}")
            continue
        if r.returncode == 0:
            return True
        log((r.stderr or r.stdout)[-600:])
    return False


def ensure_deps() -> None:
    need = missing()
    if not need:
        return
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("GameMic DJ - 首次运行")
    root.geometry("460x160")
    root.resizable(False, False)
    tk.Label(root, text="第一次运行，正在自动安装需要的组件…", font=("Microsoft YaHei UI", 12)).pack(pady=(18, 6))
    msg = tk.StringVar(value="准备中")
    tk.Label(root, textvariable=msg, wraplength=430, justify="left", fg="#555").pack(padx=12)
    result = {}

    def work():
        result["ok"] = pip_install(need, log=lambda t: root.after(0, msg.set, t[-300:]))
        root.after(0, root.destroy)

    threading.Thread(target=work, daemon=True).start()
    root.mainloop()
    importlib.invalidate_caches()
    if not result.get("ok") or missing():
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror(
            "安装组件失败",
            "自动安装失败，请检查网络后重试。\n\n也可以打开命令提示符手动运行：\n"
            f'"{_python_exe()}" -m pip install ' + " ".join(missing() or need)
            + "\n\n或者直接下载打包好的 GameMicDJ.exe，不需要安装 Python。")
        r.destroy()
        sys.exit(1)
