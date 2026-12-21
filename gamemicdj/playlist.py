"""播放列表与播放顺序。"""
from __future__ import annotations

import os
import random

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".aiff", ".aif"}

MODES = {
    "list_loop": "列表循环",
    "single_loop": "单曲循环",
    "shuffle": "随机播放",
    "sequential": "顺序播放（播完停止）",
}


def is_audio(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in AUDIO_EXTS


def scan_folder(folder: str) -> list[str]:
    found = []
    for root, _dirs, files in os.walk(folder):
        for name in sorted(files):
            if is_audio(name):
                found.append(os.path.join(root, name))
    return found


class Playlist:
    def __init__(self, items: list[str] | None = None, mode: str = "list_loop"):
        self.items: list[str] = list(items or [])
        self.index = -1
        self.mode = mode
        self._rng = random.Random()

    def __len__(self) -> int:
        return len(self.items)

    @property
    def current(self) -> str | None:
        if 0 <= self.index < len(self.items):
            return self.items[self.index]
        return None

    def add(self, paths: list[str]) -> None:
        for p in paths:
            if p not in self.items:
                self.items.append(p)

    def remove(self, idx: int) -> None:
        if not 0 <= idx < len(self.items):
            return
        del self.items[idx]
        if idx < self.index:
            self.index -= 1
        elif idx == self.index:
            self.index = -1

    def clear(self) -> None:
        self.items.clear()
        self.index = -1

    def select(self, idx: int) -> str | None:
        if 0 <= idx < len(self.items):
            self.index = idx
            return self.items[idx]
        return None

    def next(self, auto: bool = False) -> str | None:
        """下一首。auto=True 表示上一首自然播完（单曲循环/顺序播放才有区别）。"""
        n = len(self.items)
        if n == 0:
            return None
        if auto and self.mode == "single_loop" and self.index >= 0:
            return self.current
        if self.mode == "shuffle" and n > 1:
            choices = [i for i in range(n) if i != self.index]
            return self.select(self._rng.choice(choices))
        nxt = self.index + 1
        if nxt >= n:
            if auto and self.mode == "sequential":
                return None
            nxt = 0
        return self.select(nxt)

    def prev(self) -> str | None:
        n = len(self.items)
        if n == 0:
            return None
        return self.select((self.index - 1) % n if self.index >= 0 else 0)
