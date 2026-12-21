"""Windows 音频会话：找出「正在出声的软件」和播放设备 ID（基于 pycaw / comtypes）。"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

IS_WINDOWS = sys.platform == "win32"

E_RENDER = 0
DEVICE_STATE_ACTIVE = 1
SESSION_ACTIVE = 1

# 常见软件的中文名
FRIENDLY = {
    "cloudmusic.exe": "网易云音乐",
    "qqmusic.exe": "QQ音乐",
    "kugou.exe": "酷狗音乐",
    "kwmusic.exe": "酷我音乐",
    "spotify.exe": "Spotify",
    "foobar2000.exe": "foobar2000",
    "potplayermini64.exe": "PotPlayer",
    "potplayermini.exe": "PotPlayer",
    "vlc.exe": "VLC",
    "applemusic.exe": "Apple Music",
    "itunes.exe": "iTunes",
    "msedge.exe": "Edge 浏览器",
    "chrome.exe": "Chrome 浏览器",
    "firefox.exe": "Firefox 浏览器",
    "360se.exe": "360 浏览器",
    "qqbrowser.exe": "QQ 浏览器",
    "bilibili.exe": "哔哩哔哩",
    "neteasemusic.exe": "网易云音乐",
    "lx-music-desktop.exe": "洛雪音乐",
}

# 这些不该出现在列表里
_HIDE = {"gamemicdj.exe", "python.exe", "pythonw.exe", "audiodg.exe", "explorer.exe",
         "discord.exe", "yy.exe", "kook.exe", "teamspeak.exe", "ts3client_win64.exe",
         "wechat.exe", "weixin.exe", "qq.exe"}


@dataclass
class RenderDevice:
    id: str      # {0.0.0.00000000}.{guid}
    name: str    # 「CABLE Input (VB-Audio Virtual Cable)」


@dataclass
class AppSession:
    exe: str          # 小写 exe 名
    name: str         # 显示名
    pids: list[int]
    peak: float       # 0~1 当前音量
    device_ids: set[str]
    active: bool


def display_name(exe: str) -> str:
    exe = exe.lower()
    if exe in FRIENDLY:
        return FRIENDLY[exe]
    return os.path.splitext(exe)[0]


def _enum_devices():
    from pycaw.utils import AudioUtilities

    enum = AudioUtilities.GetDeviceEnumerator()
    coll = enum.EnumAudioEndpoints(E_RENDER, DEVICE_STATE_ACTIVE)
    for i in range(coll.GetCount()):
        dev = coll.Item(i)
        if dev is not None:
            yield dev


def list_render_devices() -> list[RenderDevice]:
    if not IS_WINDOWS:
        return []
    from pycaw.utils import AudioUtilities

    out = []
    for dev in _enum_devices():
        try:
            d = AudioUtilities.CreateDevice(dev)
            out.append(RenderDevice(d.id, d.FriendlyName or ""))
        except Exception:
            continue
    return out


def match_device(devices: list[RenderDevice], name_hint: str) -> RenderDevice | None:
    """按 sounddevice 里的名字找系统设备（MME 会把名字截断成 31 个字符）。"""
    hint = name_hint.lower().strip()
    if not hint:
        return None
    for d in devices:
        if d.name.lower() == hint:
            return d
    for d in devices:
        n = d.name.lower()
        if n.startswith(hint) or hint.startswith(n):
            return d
    return None


def list_sessions(own_pid: int | None = None) -> list[AppSession]:
    """所有播放设备上的音频会话，按软件合并。"""
    if not IS_WINDOWS:
        return []
    import psutil
    from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2
    from pycaw.api.endpointvolume import IAudioMeterInformation
    import comtypes

    own_pid = own_pid or os.getpid()
    apps: dict[str, AppSession] = {}
    for dev in _enum_devices():
        try:
            dev_id = dev.GetId()
            mgr = dev.Activate(IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None)
            mgr = mgr.QueryInterface(IAudioSessionManager2)
            sessions = mgr.GetSessionEnumerator()
            count = sessions.GetCount()
        except Exception:
            continue
        for i in range(count):
            try:
                ctl = sessions.GetSession(i).QueryInterface(IAudioSessionControl2)
                pid = ctl.GetProcessId()
                if pid in (0, own_pid):
                    continue
                state = ctl.GetState()
                try:
                    peak = ctl.QueryInterface(IAudioMeterInformation).GetPeakValue()
                except Exception:
                    peak = 0.0
                exe = psutil.Process(pid).name().lower()
            except Exception:
                continue
            if exe in _HIDE:
                continue
            app = apps.get(exe)
            if app is None:
                app = apps[exe] = AppSession(exe, display_name(exe), [], 0.0, set(), False)
            if pid not in app.pids:
                app.pids.append(pid)
            app.peak = max(app.peak, float(peak))
            app.device_ids.add(dev_id)
            app.active = app.active or state == SESSION_ACTIVE
    return list(apps.values())


def pids_of(exe: str) -> list[int]:
    import psutil

    exe = exe.lower()
    return [p.info["pid"] for p in psutil.process_iter(["pid", "name"])
            if (p.info.get("name") or "").lower() == exe]
