"""设置的读取与保存（%APPDATA%\\GameMicDJ\\config.json）。"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field

DEFAULT_HOTKEYS = {
    "play_pause": "<ctrl>+<alt>+p",
    "next": "<ctrl>+<alt>+<right>",
    "prev": "<ctrl>+<alt>+<left>",
    "stop": "<ctrl>+<alt>+s",
    "toggle_mic": "<ctrl>+<alt>+m",
    "vol_up": "<ctrl>+<alt>+<up>",
    "vol_down": "<ctrl>+<alt>+<down>",
}


@dataclass
class Config:
    hostapi: str = ""
    mic_device: str = ""
    cable_device: str = ""
    monitor_device: str = ""
    music_volume: float = 0.6
    mic_volume: float = 1.0
    monitor_volume: float = 0.5
    mic_enabled: bool = True
    play_mode: str = "list_loop"
    playlist: list[str] = field(default_factory=list)
    routed_apps: list[str] = field(default_factory=list)      # 当前被改过输出的软件（异常退出时用来恢复）
    auto_route_apps: list[str] = field(default_factory=list)  # 旧版字段，读取时迁移到 app_modes
    app_modes: dict[str, str] = field(default_factory=dict)   # exe -> both / team，下次自动应用
    remember_apps: bool = True
    monitor_local: bool = False   # 自己是否也听本地音乐
    tip_dismissed: bool = False
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))


def config_path() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "GameMicDJ", "config.json")


def load_config(path: str | None = None) -> Config:
    path = path or config_path()
    cfg = Config()
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return cfg
    for key, value in raw.items():
        if hasattr(cfg, key):
            setattr(cfg, key, value)
    for exe in cfg.auto_route_apps or []:
        cfg.app_modes.setdefault(exe, "team")
    cfg.auto_route_apps = []
    merged = dict(DEFAULT_HOTKEYS)
    merged.update(cfg.hotkeys or {})
    cfg.hotkeys = merged
    return cfg


def save_config(cfg: Config, path: str | None = None) -> None:
    path = path or config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(asdict(cfg), f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
