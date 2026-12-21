"""GameMic DJ 主界面（customtkinter）。

设计目标：打开就能用。
  · 自动选麦克风 / 虚拟声卡 / 耳机，自动启动，不用点「启动」；
  · 自动列出「正在出声的软件」，一个开关就送给队友（自己听不到）；
  · 没装 VB-CABLE 时一键安装；
  · 本地音乐双击就放。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import __version__, vbcable, winaudio
from .appcapture import AppCaptures, root_pids
from .approuting import AppRouter
from .config import Config, load_config, save_config
from .engine import AudioEngine, Device, auto_pick, hostapi_defaults, list_devices, list_hostapis, preferred_hostapi
from .hotkeys import HotkeyManager
from .mixer import Mixer, load_audio
from .playlist import MODES, Playlist, is_audio, scan_folder

FONT = "Microsoft YaHei UI" if sys.platform == "win32" else "TkDefaultFont"
GREEN, RED, ORANGE, GREY = "#2fa572", "#e5534b", "#d29922", "#8b949e"
CARD = ("#f2f2f2", "#212121")

HOTKEY_LABELS = {
    "play_pause": "播放/暂停", "next": "下一首", "prev": "上一首", "stop": "停止",
    "toggle_mic": "开关人声", "vol_up": "音量+", "vol_down": "音量-",
}


def F(size=13, weight="normal"):
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


def fmt_time(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def pretty_combo(combo: str) -> str:
    keys = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "right": "→", "left": "←", "up": "↑", "down": "↓"}
    parts = [p.strip("<>") for p in combo.split("+")]
    return "+".join(keys.get(p, p.upper()) for p in parts)


class Card(ctk.CTkFrame):
    def __init__(self, master, title: str, **kw):
        super().__init__(master, corner_radius=12, fg_color=CARD, **kw)
        ctk.CTkLabel(self, text=title, font=F(15, "bold"), anchor="w").pack(fill="x", padx=14, pady=(10, 4))


MODE_LABELS = {"mine": "只自己听", "both": "一起听", "team": "只给队友"}
LABEL_TO_MODE = {v: k for k, v in MODE_LABELS.items()}


class AppRow(ctk.CTkFrame):
    """「正在出声的软件」里的一行：名字、音量条、三档模式。"""

    def __init__(self, master, exe: str, name: str, on_change):
        super().__init__(master, fg_color="transparent")
        self.exe = exe
        self._mode = "mine"
        self.columnconfigure(0, weight=1)
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        self.name_lbl = ctk.CTkLabel(head, text=name, font=F(14, "bold"), anchor="w")
        self.name_lbl.pack(side="left")
        self.sub_lbl = ctk.CTkLabel(head, text="", font=F(12), text_color=GREY, anchor="w")
        self.sub_lbl.pack(side="left", padx=10)
        self.meter = ctk.CTkProgressBar(self, height=6)
        self.meter.set(0)
        self.meter.grid(row=1, column=0, sticky="ew", pady=(2, 4))
        self.seg = ctk.CTkSegmentedButton(self, values=list(MODE_LABELS.values()), font=F(12),
                                          command=lambda v: on_change(self.exe, LABEL_TO_MODE[v]))
        self.seg.set(MODE_LABELS["mine"])
        self.seg.grid(row=2, column=0, sticky="ew", pady=(0, 10))

    def update_state(self, peak: float, mode: str, active: bool):
        self.meter.set(min(1.0, peak * 1.5))
        if mode != self._mode or self.seg.get() != MODE_LABELS[mode]:
            self._mode = mode
            self.seg.set(MODE_LABELS[mode])
        if mode == "team":
            self.sub_lbl.configure(text="只有队友听得到", text_color=GREEN)
        elif mode == "both":
            self.sub_lbl.configure(text="你和队友都听得到", text_color=GREEN)
        else:
            self.sub_lbl.configure(text="正在播放 · 只有你听得到" if peak > 0.001 else
                                   ("就绪" if active else "暂停中"), text_color=GREY)
        self.meter.configure(progress_color=GREEN if mode != "mine" else ("#3a7ebf", "#1f6aa5"))


class App(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("green")
        super().__init__()
        self.title(f"GameMic DJ · 游戏麦音乐播放器  v{__version__}")
        self.geometry("1000x680")
        self.minsize(900, 600)

        self.cfg: Config = load_config()
        self.mixer = Mixer()
        self.engine = AudioEngine(self.mixer)
        self.router = AppRouter()
        self.captures = AppCaptures(self.engine)
        self.modes: dict[str, str] = {}      # exe -> mine / both / team（本次运行）
        self._auto_failed: set[str] = set()
        self._restarting: set[str] = set()
        self.events: queue.Queue = queue.Queue()
        self.hotkeys = HotkeyManager(self.events)
        self.playlist = Playlist([p for p in self.cfg.playlist if os.path.exists(p)], self.cfg.play_mode)

        self.mixer.music_volume = self.cfg.music_volume
        self.mixer.mic_volume = self.cfg.mic_volume
        self.mixer.monitor_volume = self.cfg.monitor_volume
        self.mixer.mic_enabled = self.cfg.mic_enabled

        self.hostapi = ""
        self.devices: list[Device] = []
        self.mic: Device | None = None
        self.cable: Device | None = None
        self.speakers: Device | None = None
        self.cable_endpoint: str | None = None
        self.engine_error = ""
        self._rows: dict[str, AppRow] = {}
        self._load_token = 0
        self._last_seek = 0.0
        self._installing = False

        self._build()
        self._refresh_playlist()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._startup)

    # ================================================================ 界面
    def _build(self):
        # 顶栏
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 6))
        ctk.CTkLabel(top, text="🎧 GameMic DJ", font=F(22, "bold")).pack(side="left")
        self.status_lbl = ctk.CTkLabel(top, text="● 正在启动…", font=F(13), text_color=GREY)
        self.status_lbl.pack(side="left", padx=16)
        ctk.CTkButton(top, text="⚙ 设置", width=80, font=F(13), command=self.open_settings).pack(side="right")
        ctk.CTkButton(top, text="? 帮助", width=80, font=F(13), fg_color="transparent", border_width=1,
                      command=self.show_help).pack(side="right", padx=8)

        # 提示条
        self.banner = ctk.CTkFrame(self, corner_radius=10, fg_color=("#fff4d6", "#3a2f12"))
        self.banner_lbl = ctk.CTkLabel(self.banner, text="", font=F(13), justify="left", anchor="w", wraplength=640)
        self.banner_lbl.pack(side="left", padx=14, pady=10, fill="x", expand=True)
        self.banner_btn2 = ctk.CTkButton(self.banner, text="", width=90, font=F(13), fg_color="transparent",
                                         border_width=1)
        self.banner_btn = ctk.CTkButton(self.banner, text="", width=120, font=F(13))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12, pady=6)
        body.columnconfigure(0, weight=5, uniform="c")
        body.columnconfigure(1, weight=6, uniform="c")
        body.rowconfigure(0, weight=1)
        left = ctk.CTkFrame(body, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(4, 6))
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 4))

        # ---- 麦克风
        mic = Card(left, "🎙 我的麦克风")
        mic.pack(fill="x", pady=(0, 10))
        row = ctk.CTkFrame(mic, fg_color="transparent")
        row.pack(fill="x", padx=14)
        self.mic_name_lbl = ctk.CTkLabel(row, text="—", font=F(12), text_color=GREY, anchor="w")
        self.mic_name_lbl.pack(side="left", fill="x", expand=True)
        self.mic_on = tk.BooleanVar(value=self.mixer.mic_enabled)
        ctk.CTkSwitch(row, text="开麦", font=F(13), variable=self.mic_on, command=self._toggle_mic).pack(side="right")
        self.mic_meter = ctk.CTkProgressBar(mic, height=8)
        self.mic_meter.set(0)
        self.mic_meter.pack(fill="x", padx=14, pady=(6, 4))
        self.mic_vol = self._slider(mic, "人声音量", self.mixer.mic_volume, 2.0,
                                    lambda v: setattr(self.mixer, "mic_volume", v))

        # ---- 正在出声的软件
        apps = Card(left, "🎵 正在出声的软件")
        apps.pack(fill="both", expand=True)
        ctk.CTkLabel(apps, text="每个软件选一种：只自己听 / 一起听（你和队友都听到）/ 只给队友（你听不到）。游戏声音不受影响。",
                     font=F(12), text_color=GREY, wraplength=360, justify="left", anchor="w").pack(fill="x", padx=14)
        self.apps_box = ctk.CTkScrollableFrame(apps, fg_color="transparent")
        self.apps_box.pack(fill="both", expand=True, padx=8, pady=6)
        self.apps_empty = ctk.CTkLabel(self.apps_box, font=F(13), text_color=GREY, justify="left",
                                       text="还没有软件在出声。\n打开网易云音乐 / QQ音乐 / 浏览器放首歌，\n它会自动出现在这里。")
        self.apps_empty.pack(pady=30)
        self.remember = tk.BooleanVar(value=self.cfg.remember_apps)
        ctk.CTkCheckBox(apps, text="记住每个软件的选择，下次自动应用", font=F(12), variable=self.remember,
                        command=lambda: setattr(self.cfg, "remember_apps", self.remember.get())
                        ).pack(anchor="w", padx=14, pady=(0, 10))

        # ---- 本地音乐
        music = Card(right, "📁 本地音乐")
        music.pack(fill="both", expand=True)
        bar = ctk.CTkFrame(music, fg_color="transparent")
        bar.pack(fill="x", padx=14)
        ctk.CTkButton(bar, text="＋ 添加歌曲", width=100, font=F(13), command=self.add_files).pack(side="left")
        ctk.CTkButton(bar, text="＋ 添加文件夹", width=110, font=F(13), command=self.add_folder).pack(side="left", padx=6)
        ctk.CTkButton(bar, text="清空", width=60, font=F(13), fg_color="transparent", border_width=1,
                      command=self.clear_playlist).pack(side="right")
        ctk.CTkButton(bar, text="移除", width=60, font=F(13), fg_color="transparent", border_width=1,
                      command=self.remove_selected).pack(side="right", padx=6)

        lb_wrap = ctk.CTkFrame(music, corner_radius=8)
        lb_wrap.pack(fill="both", expand=True, padx=14, pady=8)
        self.listbox = tk.Listbox(lb_wrap, activestyle="none", selectmode="extended", bd=0, highlightthickness=0,
                                  bg="#2b2b2b", fg="#e6e6e6", selectbackground="#2fa572",
                                  selectforeground="white", font=(FONT, 11))
        sb = ctk.CTkScrollbar(lb_wrap, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        sb.pack(side="right", fill="y", pady=8)
        self.listbox.bind("<Double-Button-1>", lambda e: self.play_selected())
        self.listbox.bind("<Return>", lambda e: self.play_selected())
        self.listbox.bind("<Delete>", lambda e: self.remove_selected())
        self.lb_hint = ctk.CTkLabel(lb_wrap, text="点「添加歌曲」或「添加文件夹」，然后双击歌曲播放",
                                    font=F(12), text_color=GREY, fg_color="#2b2b2b")

        self.now_lbl = ctk.CTkLabel(music, text="没有在播放", font=F(14, "bold"), anchor="w")
        self.now_lbl.pack(fill="x", padx=14)
        prog = ctk.CTkFrame(music, fg_color="transparent")
        prog.pack(fill="x", padx=14)
        self.seek = ctk.CTkSlider(prog, from_=0, to=1, command=self._on_seek)
        self.seek.set(0)
        self.seek.pack(side="left", fill="x", expand=True)
        self.time_lbl = ctk.CTkLabel(prog, text="00:00 / 00:00", font=F(12), width=100)
        self.time_lbl.pack(side="left", padx=(8, 0))

        ctl = ctk.CTkFrame(music, fg_color="transparent")
        ctl.pack(pady=6)
        ctk.CTkButton(ctl, text="⏮", width=48, font=F(16), command=self.prev_track).pack(side="left", padx=4)
        self.play_btn = ctk.CTkButton(ctl, text="▶", width=64, height=40, font=F(18), command=self.play_pause)
        self.play_btn.pack(side="left", padx=4)
        ctk.CTkButton(ctl, text="⏭", width=48, font=F(16), command=self.next_track).pack(side="left", padx=4)
        self.mode_btn = ctk.CTkButton(ctl, text=MODES.get(self.playlist.mode, ""), width=150, font=F(12),
                                      fg_color="transparent", border_width=1, command=self._cycle_mode)
        self.mode_btn.pack(side="left", padx=(16, 0))

        self.music_vol = self._slider(music, "音乐音量（队友听到）", self.mixer.music_volume, 1.0,
                                      lambda v: setattr(self.mixer, "music_volume", v))
        self.monitor_on = tk.BooleanVar(value=self.cfg.monitor_local)
        ctk.CTkCheckBox(music, text="我自己也想听本地音乐（默认关闭）", font=F(12), variable=self.monitor_on,
                        command=self._toggle_monitor).pack(anchor="w", padx=14, pady=(0, 12))

        # 底栏
        self.foot_lbl = ctk.CTkLabel(self, text="", font=F(11), text_color=GREY, anchor="w", justify="left")
        self.foot_lbl.pack(fill="x", padx=18, pady=(0, 10))

    def _slider(self, parent, text, value, maximum, setter):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(2, 10))
        ctk.CTkLabel(row, text=text, font=F(12), width=130, anchor="w").pack(side="left")
        pct = ctk.CTkLabel(row, text=f"{int(value * 100)}%", font=F(12), width=44)

        def changed(v):
            v = round(float(v), 2)
            setter(v)
            pct.configure(text=f"{int(v * 100)}%")

        s = ctk.CTkSlider(row, from_=0, to=maximum, command=changed)
        s.set(value)
        s.pack(side="left", fill="x", expand=True, padx=6)
        pct.pack(side="left")
        s.changed = changed  # 给热键用
        return s

    # ================================================================ 启动与设备
    def _startup(self):
        self.hotkeys.start(self.cfg.hotkeys)
        self._update_footer()
        self._recover_routes()
        self.setup_devices()
        self.after(50, self._tick)
        self.after(500, self._poll_sessions)

    def setup_devices(self):
        try:
            apis = list_hostapis()
        except Exception as exc:
            self._set_status(f"● 读取声卡失败：{exc}", RED)
            return
        self.hostapi = self.cfg.hostapi if self.cfg.hostapi in apis else preferred_hostapi()
        self.devices = list_devices(self.hostapi)
        din, dout = hostapi_defaults(self.hostapi)
        pick = auto_pick(self.devices, din, dout)

        def saved(name, cond):
            for d in self.devices:
                if d.name == name and cond(d):
                    return d
            return None

        self.mic = saved(self.cfg.mic_device, lambda d: d.inputs > 0) or pick.mic
        self.cable = saved(self.cfg.cable_device, lambda d: d.outputs > 0) or pick.cable
        self.speakers = saved(self.cfg.monitor_device, lambda d: d.outputs > 0) or pick.speakers
        self.mic_name_lbl.configure(text=self.mic.name if self.mic else "没找到麦克风")
        self.cable_endpoint = None
        if self.cable is not None:
            try:
                self.cable_endpoint = (winaudio.match_device(winaudio.list_render_devices(), self.cable.name)
                                       or winaudio.RenderDevice("", "")).id or None
            except Exception:
                self.cable_endpoint = None
        self.start_engine()

    def start_engine(self):
        self.engine.stop()
        self.engine_error = ""
        if self.cable is None:
            self._set_status("● 还没装虚拟声卡", RED)
            self._show_banner("还没检测到虚拟声卡 VB-CABLE（免费）。装上它，音乐才能通过游戏麦克风传出去。",
                              "一键安装", self.install_cable, "官网下载", vbcable.open_page)
            return
        mon = self.speakers.index if (self.monitor_on.get() and self.speakers) else None
        if mon == self.cable.index:
            mon = None
        mic = self.mic.index if self.mic else None
        try:
            self.engine.start(cable=self.cable.index, mic=mic, monitor=mon)
        except Exception as exc:
            if self.hostapi != "MME" and "MME" in list_hostapis():  # WASAPI 打不开就自动换 MME
                self.cfg.hostapi = "MME"
                self.setup_devices()
                return
            self.engine_error = str(exc)
            self._set_status("● 启动失败", RED)
            self._show_banner(f"打开声卡失败：{exc}\n可以在「设置」里换一个设备或音频驱动。", "打开设置", self.open_settings)
            return
        self._set_status("● 运行中 · 队友能听到你和音乐", GREEN)
        if not self.cfg.tip_dismissed:
            self._show_banner("最后一步：在游戏 / Discord / YY / KOOK 的语音设置里，把「麦克风」选成「CABLE Output」。",
                              "知道了", self._dismiss_tip)
        else:
            self._hide_banner()

    def _dismiss_tip(self):
        self.cfg.tip_dismissed = True
        self._save()
        self._hide_banner()

    def _set_status(self, text, color):
        self.status_lbl.configure(text=text, text_color=color)

    def _show_banner(self, text, btn_text=None, btn_cmd=None, btn2_text=None, btn2_cmd=None):
        self.banner_lbl.configure(text=text)
        self.banner_btn.pack_forget()
        self.banner_btn2.pack_forget()
        if btn_text:
            self.banner_btn.configure(text=btn_text, command=btn_cmd)
            self.banner_btn.pack(side="right", padx=(4, 12), pady=10)
        if btn2_text:
            self.banner_btn2.configure(text=btn2_text, command=btn2_cmd)
            self.banner_btn2.pack(side="right", padx=4, pady=10)
        if not self.banner.winfo_ismapped():
            self.banner.pack(fill="x", padx=16, pady=(0, 6), after=self.status_lbl.master)

    def _hide_banner(self):
        self.banner.pack_forget()

    def install_cable(self):
        if self._installing:
            return
        if not messagebox.askyesno(
                "安装虚拟声卡",
                "将从 VB-Audio 官网（vb-audio.com）下载 VB-CABLE 官方安装包，并以管理员身份打开它。\n\n"
                "这会在系统里安装一个虚拟声卡驱动，装完需要重启电脑。\n"
                "以后不需要时，可以再次运行它的安装程序，点「Remove Driver」卸载。\n\n继续吗？"):
            return
        self._installing = True
        self._show_banner("正在下载 VB-CABLE …")

        def work():
            try:
                vbcable.install(progress=lambda t: self.events.put(("banner", t)))
                self.events.put(("cable_installed", None))
            except Exception as exc:
                self.events.put(("cable_failed", exc))

        threading.Thread(target=work, daemon=True).start()

    # ================================================================ 软件声音分离
    def _poll_sessions(self):
        try:
            sessions = winaudio.list_sessions()
        except Exception:
            sessions = []
        by_exe = {s.exe: s for s in sessions}
        # 设置过模式的软件即使暂时没声音也显示
        for exe, mode in self.modes.items():
            if mode != "mine" and exe not in by_exe:
                by_exe[exe] = winaudio.AppSession(exe, winaudio.display_name(exe), [], 0.0, set(), False)
        for exe, s in by_exe.items():
            if not s.pids:
                continue
            want = self.cfg.app_modes.get(exe) if self.remember.get() else None
            # 记住的选择自动应用
            if want and self.modes.get(exe, "mine") == "mine" and exe not in self._auto_failed:
                if not self.set_mode(exe, want, quiet=True):
                    self._auto_failed.add(exe)
            # 「一起听」的软件重启过（进程号变了）就重新开始录
            if self.modes.get(exe) == "both":
                roots = set(root_pids(exe, s.pids))
                if roots and roots != self.captures.pids(exe) and exe not in self._restarting:
                    self._restarting.add(exe)
                    self.captures.start_async(exe, s.pids, lambda exc, e=exe: self.events.put(("restarted", e)))
        visible = [s for s in by_exe.values() if s.active or s.peak > 0 or self.modes.get(s.exe, "mine") != "mine"]
        visible.sort(key=lambda s: (self.modes.get(s.exe, "mine") == "mine", -s.peak, s.name))
        names = [s.exe for s in visible]
        if names != list(self._rows):
            for row in self._rows.values():
                row.destroy()
            self._rows = {}
            for s in visible:
                row = AppRow(self.apps_box, s.exe, s.name, self.set_mode)
                row.pack(fill="x", padx=6, pady=2)
                self._rows[s.exe] = row
            if visible:
                self.apps_empty.pack_forget()
            else:
                self.apps_empty.pack(pady=30)
        for s in visible:
            mode = self.modes.get(s.exe)
            if mode is None:  # 用户在 Windows 里手动改到了 CABLE
                mode = "team" if (self.cable_endpoint and s.device_ids == {self.cable_endpoint}) else "mine"
            self._rows[s.exe].update_state(s.peak, mode, s.active)
        self.after(700, self._poll_sessions)

    def set_mode(self, exe: str, mode: str, quiet: bool = False) -> bool:
        """切换一个软件的模式：mine 只自己听 / both 一起听 / team 只给队友。"""
        prev = self.modes.get(exe, "mine")
        if mode != "mine" and not self.cable_endpoint and self.cable is None:
            if not quiet:
                messagebox.showwarning("需要虚拟声卡", "请先安装 VB-CABLE（点上方「一键安装」）。")
            self._refresh_row(exe, prev)
            return False
        # 先撤销之前的模式
        if prev == "team" or (mode != "team" and exe in self.router.routed):
            self.router.restore(exe)
        if prev == "both":
            self.captures.stop(exe)
        try:
            if mode == "team":
                if not self.cable_endpoint:
                    raise RuntimeError("没找到 CABLE Input 设备")
                self.router.route(exe, self.cable_endpoint)
            elif mode == "both":
                pids = winaudio.pids_of(exe)
                if not pids:
                    raise RuntimeError(f"{exe} 没有在运行")
                # 第一次录音可能要几秒，放到后台，界面先显示「一起听」
                self._restarting.add(exe)  # 启动期间轮询不要再重复启动
                self.captures.start_async(exe, pids, lambda exc: self.events.put(("capture_done", exe, exc, quiet)))
        except Exception as exc:
            self.modes[exe] = "mine"
            self._refresh_row(exe, "mine")
            if not quiet:
                hint = ("\n\n也可以手动设置：Windows 设置 → 系统 → 声音 → 音量合成器，"
                        f"把 {exe} 的输出设备改成 CABLE Input。") if mode == "team" else ""
                messagebox.showerror("切换失败", f"{exc}{hint}")
            return False
        self.modes[exe] = mode
        if mode == "mine":
            self.cfg.app_modes.pop(exe, None)
        else:
            self.cfg.app_modes[exe] = mode
        self._auto_failed.discard(exe)
        self._refresh_row(exe, mode)
        self._save()
        return True

    def _refresh_row(self, exe: str, mode: str):
        row = self._rows.get(exe)
        if row is not None:
            row.update_state(0.0, mode, True)

    def _recover_routes(self):
        """上次异常退出时残留的设置，先恢复。"""
        if self.cfg.routed_apps:
            self.router.routed.update(self.cfg.routed_apps)
            try:
                self.router.restore_all()
            except Exception:
                pass

    # ================================================================ 本地音乐
    def _refresh_playlist(self):
        self.listbox.delete(0, "end")
        for i, path in enumerate(self.playlist.items):
            mark = "♪  " if i == self.playlist.index else "    "
            self.listbox.insert("end", mark + os.path.splitext(os.path.basename(path))[0])
        if self.playlist.items:
            self.lb_hint.place_forget()
            if 0 <= self.playlist.index < len(self.playlist):
                self.listbox.see(self.playlist.index)
        else:
            self.lb_hint.place(relx=0.5, rely=0.5, anchor="center")

    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="选择歌曲", filetypes=[("音频文件", "*.mp3 *.wav *.flac *.ogg *.oga *.opus *.aiff *.aif"),
                                         ("所有文件", "*.*")])
        self.playlist.add([p for p in paths if is_audio(p)])
        self._refresh_playlist()

    def add_folder(self):
        folder = filedialog.askdirectory(title="选择音乐文件夹")
        if folder:
            self.playlist.add(scan_folder(folder))
            self._refresh_playlist()

    def remove_selected(self):
        playing = self.playlist.current
        for idx in sorted(self.listbox.curselection(), reverse=True):
            self.playlist.remove(idx)
        if playing and self.playlist.current is None:
            self.stop_track()
        self._refresh_playlist()

    def clear_playlist(self):
        self.stop_track()
        self.playlist.clear()
        self._refresh_playlist()

    def _cycle_mode(self):
        keys = list(MODES)
        self.playlist.mode = keys[(keys.index(self.playlist.mode) + 1) % len(keys)]
        self.mode_btn.configure(text=MODES[self.playlist.mode])

    def _play_path(self, path):
        if not path:
            self.stop_track()
            return
        self._load_token += 1
        token = self._load_token
        self.now_lbl.configure(text=f"加载中：{os.path.basename(path)}")
        self._refresh_playlist()

        def work():
            try:
                self.events.put(("loaded", token, path, load_audio(path)))
            except Exception as exc:
                self.events.put(("load_error", token, path, exc))

        threading.Thread(target=work, daemon=True).start()

    def play_selected(self):
        sel = self.listbox.curselection()
        if sel:
            self._play_path(self.playlist.select(sel[0]))

    def play_pause(self):
        if not self.mixer.has_track:
            sel = self.listbox.curselection()
            if sel:
                self._play_path(self.playlist.select(sel[0]))
            else:
                self._play_path(self.playlist.current or self.playlist.next())
            return
        if not self.mixer.playing and self.mixer.position >= self.mixer.duration:
            self.mixer.seek(0)
        self.mixer.playing = not self.mixer.playing

    def stop_track(self):
        self._load_token += 1
        self.mixer.unload()
        self.now_lbl.configure(text="没有在播放")

    def next_track(self, auto=False):
        self._play_path(self.playlist.next(auto=auto))

    def prev_track(self):
        if self.mixer.has_track and self.mixer.position > 3:
            self.mixer.seek(0)
        else:
            self._play_path(self.playlist.prev())

    def _on_seek(self, value):
        self._last_seek = time.time()
        self.mixer.seek(float(value))

    def _toggle_mic(self):
        self.mixer.mic_enabled = self.mic_on.get()

    def _toggle_monitor(self):
        self.cfg.monitor_local = self.monitor_on.get()
        if self.cable is not None:
            self.start_engine()

    # ================================================================ 循环
    def _tick(self):
        try:
            while True:
                self._handle(self.events.get_nowait())
        except queue.Empty:
            pass
        if self.mixer.track_ended.is_set():
            self.mixer.track_ended.clear()
            self.next_track(auto=True)
        pos, dur = self.mixer.position, self.mixer.duration
        self.time_lbl.configure(text=f"{fmt_time(pos)} / {fmt_time(dur)}")
        if time.time() - self._last_seek > 0.4 and dur > 0:
            self.seek.set(pos)
        self.play_btn.configure(text="⏸" if self.mixer.playing else "▶")
        self.mic_meter.set(min(1.0, self.engine.mic_level * 1.5) if self.mixer.mic_enabled else 0)
        self.after(50, self._tick)

    def _handle(self, ev):
        kind = ev[0]
        if kind == "loaded":
            _, token, path, data = ev
            if token == self._load_token:
                self.mixer.load(data)
                self.seek.configure(to=max(self.mixer.duration, 0.1))
                self.now_lbl.configure(text=f"♪ {os.path.splitext(os.path.basename(path))[0]}")
        elif kind == "load_error":
            _, token, path, exc = ev
            if token == self._load_token:
                self.now_lbl.configure(text=f"无法播放：{os.path.basename(path)}")
        elif kind == "capture_done":
            _, exe, exc, quiet = ev
            self._restarting.discard(exe)
            if self.modes.get(exe) != "both":  # 启动期间用户已经切走了
                self.captures.stop(exe)
                return
            if exc is not None and self.modes.get(exe) == "both":
                self.modes[exe] = "mine"
                if not quiet:
                    self.cfg.app_modes.pop(exe, None)
                self._auto_failed.add(exe)
                self._refresh_row(exe, "mine")
                if not quiet:
                    messagebox.showerror("「一起听」失败", str(exc))
        elif kind == "restarted":
            self._restarting.discard(ev[1])
            if self.modes.get(ev[1]) != "both":
                self.captures.stop(ev[1])
        elif kind == "hotkey":
            self._hotkey(ev[1])
        elif kind == "banner":
            self._show_banner(ev[1])
        elif kind == "cable_installed":
            self._installing = False
            self._show_banner("安装窗口已打开：点「Install Driver」，装完后重启电脑，再打开本软件就能用了。",
                              "我装好了，重新检测", self.setup_devices)
        elif kind == "cable_failed":
            self._installing = False
            self._show_banner(f"自动安装失败：{ev[1]}", "官网下载", vbcable.open_page, "重试", self.install_cable)

    def _hotkey(self, action):
        if action == "play_pause":
            self.play_pause()
        elif action == "next":
            self.next_track()
        elif action == "prev":
            self.prev_track()
        elif action == "stop":
            self.stop_track()
        elif action == "toggle_mic":
            self.mic_on.set(not self.mic_on.get())
            self._toggle_mic()
        elif action in ("vol_up", "vol_down"):
            v = self.mixer.music_volume + (0.05 if action == "vol_up" else -0.05)
            v = max(0.0, min(1.0, round(v, 2)))
            self.music_vol.set(v)
            self.music_vol.changed(v)

    def _update_footer(self):
        parts = [f"{HOTKEY_LABELS.get(k, k)} {pretty_combo(v)}" for k, v in self.cfg.hotkeys.items() if v]
        text = "游戏里也能用的快捷键：" + "   ".join(parts)
        if self.hotkeys.error:
            text += f"\n{self.hotkeys.error}"
        self.foot_lbl.configure(text=text)

    # ================================================================ 设置
    def open_settings(self):
        SettingsWindow(self)

    def show_help(self):
        messagebox.showinfo("怎么用", HELP_TEXT)

    def _save(self):
        self.cfg.hostapi = self.hostapi
        self.cfg.mic_device = self.mic.name if self.mic else ""
        self.cfg.cable_device = self.cable.name if self.cable else ""
        self.cfg.monitor_device = self.speakers.name if self.speakers else ""
        self.cfg.music_volume = self.mixer.music_volume
        self.cfg.mic_volume = self.mixer.mic_volume
        self.cfg.monitor_volume = self.mixer.monitor_volume
        self.cfg.mic_enabled = self.mixer.mic_enabled
        self.cfg.play_mode = self.playlist.mode
        self.cfg.playlist = list(self.playlist.items)
        self.cfg.remember_apps = self.remember.get()
        self.cfg.routed_apps = sorted(self.router.routed)
        try:
            save_config(self.cfg)
        except OSError:
            pass

    def on_close(self):
        self.hotkeys.stop()
        self.captures.stop_all()
        self.engine.stop()
        try:
            self.router.restore_all()
        except Exception:
            pass
        self._save()
        self.destroy()


class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, app: App):
        super().__init__(app)
        self.app = app
        self.title("设置")
        self.geometry("560x430")
        self.resizable(False, False)
        self.transient(app)
        self.after(100, self.grab_set)

        self.api_var = tk.StringVar(value=app.hostapi)
        self.mic_var = tk.StringVar(value=app.mic.name if app.mic else "")
        self.cable_var = tk.StringVar(value=app.cable.name if app.cable else "")
        self.spk_var = tk.StringVar(value=app.speakers.name if app.speakers else "")

        frm = ctk.CTkFrame(self, fg_color="transparent")
        frm.pack(fill="both", expand=True, padx=18, pady=14)
        frm.columnconfigure(1, weight=1)
        self.api_menu = self._row(frm, 0, "音频驱动", self.api_var, list_hostapis(), self._api_changed)
        self.mic_menu = self._row(frm, 1, "我的麦克风", self.mic_var, [])
        self.cable_menu = self._row(frm, 2, "虚拟麦克风（输出到）", self.cable_var, [])
        self.spk_menu = self._row(frm, 3, "我的耳机 / 音箱", self.spk_var, [])
        self._fill(app.hostapi)
        ctk.CTkLabel(frm, text="一般不用改：软件会自动选好。虚拟麦克风选「CABLE Input」，\n"
                               "游戏里的麦克风选「CABLE Output」。",
                     font=F(12), text_color=GREY, justify="left").grid(row=4, column=0, columnspan=2,
                                                                         sticky="w", pady=(6, 10))
        btns = ctk.CTkFrame(frm, fg_color="transparent")
        btns.grid(row=5, column=0, columnspan=2, sticky="ew")
        ctk.CTkButton(btns, text="安装虚拟声卡", font=F(13), fg_color="transparent", border_width=1,
                      command=app.install_cable).pack(side="left")
        ctk.CTkButton(btns, text="Windows 声音设置", font=F(13), fg_color="transparent", border_width=1,
                      command=lambda: self._open("ms-settings:apps-volume")).pack(side="left", padx=8)
        ctk.CTkButton(btns, text="恢复所有软件的默认输出", font=F(13), fg_color="transparent", border_width=1,
                      command=self._reset_all).pack(side="left")
        ctk.CTkButton(frm, text="保存并应用", font=F(14), height=38, command=self._apply).grid(
            row=6, column=0, columnspan=2, sticky="ew", pady=(18, 0))

    def _row(self, frm, r, label, var, values, cmd=None):
        ctk.CTkLabel(frm, text=label, font=F(13), anchor="w").grid(row=r, column=0, sticky="w", pady=6, padx=(0, 10))
        m = ctk.CTkOptionMenu(frm, variable=var, values=values or [""], font=F(12), dynamic_resizing=False,
                              command=cmd)
        m.grid(row=r, column=1, sticky="ew", pady=6)
        return m

    def _fill(self, hostapi):
        self.devices = list_devices(hostapi)
        ins = [d.name for d in self.devices if d.inputs > 0] or [""]
        outs = [d.name for d in self.devices if d.outputs > 0] or [""]
        self.mic_menu.configure(values=ins)
        self.cable_menu.configure(values=outs)
        self.spk_menu.configure(values=outs)
        din, dout = hostapi_defaults(hostapi)
        pick = auto_pick(self.devices, din, dout)
        for var, vals, fallback in ((self.mic_var, ins, pick.mic), (self.cable_var, outs, pick.cable),
                                    (self.spk_var, outs, pick.speakers)):
            if var.get() not in vals:
                # 没装虚拟声卡时宁可留空，也不能把耳机当成虚拟麦克风（否则会自己听到音乐）
                var.set(fallback.name if fallback else ("" if var is self.cable_var else vals[0]))

    def _api_changed(self, value):
        self._fill(value)

    def _apply(self):
        cfg = self.app.cfg
        cfg.hostapi = self.api_var.get()
        cfg.mic_device = self.mic_var.get()
        cfg.cable_device = self.cable_var.get()
        cfg.monitor_device = self.spk_var.get()
        save_config(cfg)
        self.app.setup_devices()
        self.destroy()

    def _reset_all(self):
        try:
            self.app.router.restore_all()
            self.app.router.policy.clear_all()
            self.app.captures.stop_all()
            self.app.modes.clear()
            self.app.cfg.app_modes = {}
            self.app._save()
            messagebox.showinfo("完成", "所有软件都恢复成默认输出设备了。", parent=self)
        except Exception as exc:
            messagebox.showerror("失败", str(exc), parent=self)

    @staticmethod
    def _open(uri):
        try:
            os.startfile(uri)  # type: ignore[attr-defined]
        except Exception:
            pass


HELP_TEXT = """\
三步用起来：

1. 第一次用会提示安装免费的虚拟声卡 VB-CABLE，点「一键安装」，在弹出的窗口点「Install Driver」，装完重启电脑。

2. 在游戏 / Discord / YY / KOOK 的语音设置里，把「麦克风」选成「CABLE Output」。

3. 放歌：
   · 网易云 / QQ音乐 / 浏览器 里的歌：放起来后，它会出现在左边「正在出声的软件」，选一种模式：
       只自己听：和平时一样，队友听不到
       一起听：你和队友都能听到
       只给队友：只有队友听到，你自己听不到
   · 本地歌曲：右边添加歌曲，双击播放。

本地音乐默认只给队友听（右下角可以勾选自己也听）。你说话的声音也会一起送出去（可以用「开麦」开关）。

小提示：
· 队友觉得音乐太大声：调低音乐软件自己的音量，或调低「音乐音量」。
· 关掉游戏语音里的「噪音抑制」，音乐会更清楚。
· 游戏以管理员身份运行时，本软件也要以管理员身份运行，快捷键才能在游戏里生效。
"""


def main():
    app = App()
    app.mainloop()
