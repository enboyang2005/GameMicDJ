"""「一起听」模式：单独录下某个软件的声音（Windows 按进程录音），混进虚拟麦克风。

软件照常从你的耳机出声，同时队友也能听到。只录这个软件，不会录到游戏声音。
依赖 proc-tap（WASAPI Process Loopback，需要 Windows 10 20H1 / 2004 或更新）。
"""
from __future__ import annotations

import threading

import numpy as np

from .mixer import CHANNELS


def root_pids(exe: str, pids: list[int]) -> list[int]:
    """多进程软件（浏览器、网易云）只抓最上层的进程，子进程会一起被录到。"""
    import psutil

    roots = set()
    for pid in pids:
        try:
            p = psutil.Process(pid)
            while True:
                parent = p.parent()
                if parent is None or parent.name().lower() != exe.lower():
                    break
                p = parent
            roots.add(p.pid)
        except Exception:
            continue
    return sorted(roots)


class AppCaptures:
    """管理所有「一起听」的软件。每个进程一个环形缓冲，由音频引擎混音。"""

    def __init__(self, engine):
        self.engine = engine
        self._caps: dict[str, dict[int, object]] = {}  # exe -> {pid: ProcessAudioCapture}
        self._lock = threading.RLock()  # 第一次开始录音可能要几秒，会在后台线程里调用

    @property
    def exes(self) -> set[str]:
        return set(self._caps)

    def pids(self, exe: str) -> set[int]:
        return set(self._caps.get(exe, {}))

    def start(self, exe: str, pids: list[int]) -> None:
        with self._lock:
            self._start(exe, pids)

    def start_async(self, exe: str, pids: list[int], done) -> None:
        """在后台开始录音，避免界面卡住。done(exc 或 None) 在后台线程里调用。"""
        def work():
            try:
                self.start(exe, pids)
                done(None)
            except Exception as exc:
                done(exc)

        threading.Thread(target=work, daemon=True).start()

    def _start(self, exe: str, pids: list[int]) -> None:
        from proctap import ProcessAudioCapture

        roots = root_pids(exe, pids)
        if not roots:
            raise RuntimeError(f"{exe} 没有在运行")
        self._stop(exe)
        caps: dict[int, object] = {}
        errors = []
        for pid in roots:
            key = f"{exe}:{pid}"
            ring = self.engine.add_source(key)

            def on_data(data: bytes, _frames: int, ring=ring) -> None:
                arr = np.frombuffer(data, dtype=np.float32)
                usable = len(arr) - len(arr) % CHANNELS
                ring.write(arr[:usable].reshape(-1, CHANNELS))

            try:
                cap = ProcessAudioCapture(pid, on_data=on_data, resample_quality="fast")
                cap.start()
                caps[pid] = cap
            except Exception as exc:
                self.engine.remove_source(key)
                errors.append(exc)
        if not caps:
            raise RuntimeError(f"无法录下 {exe} 的声音：{errors[0] if errors else '未知错误'}"
                               "（需要 Windows 10 2004 或更新版本）")
        self._caps[exe] = caps

    def stop(self, exe: str) -> None:
        with self._lock:
            self._stop(exe)

    def _stop(self, exe: str) -> None:
        for pid, cap in self._caps.pop(exe, {}).items():
            try:
                cap.close()
            except Exception:
                pass
            self.engine.remove_source(f"{exe}:{pid}")

    def stop_all(self) -> None:
        for exe in list(self._caps):
            self.stop(exe)
