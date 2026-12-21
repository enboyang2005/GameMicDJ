"""全局热键（在游戏里也能切歌）。按键事件放进队列，由界面线程处理。"""
from __future__ import annotations

import queue


class HotkeyManager:
    def __init__(self, events: queue.Queue):
        self.events = events
        self._listener = None
        self.error = ""

    def start(self, bindings: dict[str, str]) -> None:
        self.stop()
        try:
            from pynput import keyboard
        except Exception as exc:  # 没装 pynput 时热键不可用，但不影响主功能
            self.error = f"热键不可用：{exc}"
            return
        mapping = {}
        for action, combo in bindings.items():
            if combo:
                mapping[combo] = (lambda a=action: self.events.put(("hotkey", a)))
        try:
            self._listener = keyboard.GlobalHotKeys(mapping)
            self._listener.start()
            self.error = ""
        except Exception as exc:
            self._listener = None
            self.error = f"热键设置有误：{exc}"

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
