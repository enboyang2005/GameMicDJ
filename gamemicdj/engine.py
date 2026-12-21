"""声卡输入输出：真实麦克风 → 混音 → 虚拟麦克风（如 VB-CABLE），同时可在耳机里监听音乐。"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .mixer import CHANNELS, SAMPLE_RATE, Mixer, RingBuffer, to_stereo

BLOCK = 480  # 10 ms @ 48 kHz


@dataclass
class Device:
    index: int
    name: str
    hostapi: str
    inputs: int
    outputs: int

    @property
    def label(self) -> str:
        return self.name


def _sd():
    import sounddevice as sd  # 延迟导入，方便在没有声卡的环境里测试混音逻辑

    return sd


def list_hostapis() -> list[str]:
    return [h["name"] for h in _sd().query_hostapis()]


def preferred_hostapi() -> str:
    """Windows 上优先 WASAPI（延迟低），否则用系统默认。"""
    apis = list_hostapis()
    for name in ("Windows WASAPI", "MME"):
        if name in apis:
            return name
    return apis[0] if apis else ""


def list_devices(hostapi: str | None = None) -> list[Device]:
    sd = _sd()
    apis = sd.query_hostapis()
    out = []
    for i, d in enumerate(sd.query_devices()):
        api = apis[d["hostapi"]]["name"]
        if hostapi and api != hostapi:
            continue
        out.append(Device(i, d["name"], api, d["max_input_channels"], d["max_output_channels"]))
    return out


def guess_cable(devices: list[Device]) -> Device | None:
    """自动找虚拟声卡的「输入端」（我们往里写，游戏把它的输出端当麦克风）。"""
    keys = ("cable input", "voicemeeter input", "voicemeeter aux input", "virtual")
    for key in keys:
        for d in devices:
            if d.outputs > 0 and key in d.name.lower():
                return d
    return None


def _extra_settings(device_index: int):
    sd = _sd()
    api = sd.query_hostapis()[sd.query_devices(device_index)["hostapi"]]["name"]
    if "WASAPI" in api:
        try:
            # 让 Windows 自动在 48 kHz 和设备采样率之间转换
            return sd.WasapiSettings(auto_convert=True)
        except TypeError:
            return None
    return None


class AudioEngine:
    def __init__(self, mixer: Mixer):
        self.mixer = mixer
        self._streams: list = []
        self._mic_ring = RingBuffer(int(SAMPLE_RATE * 0.15))
        self._mon_ring = RingBuffer(int(SAMPLE_RATE * 0.25))
        self._has_mic = False
        self._has_monitor = False
        self.mic_level = 0.0
        self.out_level = 0.0
        self.last_status = ""
        self._sources: dict[str, RingBuffer] = {}  # 「一起听」软件的声音

    def add_source(self, key: str) -> RingBuffer:
        ring = RingBuffer(int(SAMPLE_RATE * 0.2))
        self._sources = {**self._sources, key: ring}  # 整体替换，音频线程读取时不用加锁
        return ring

    def remove_source(self, key: str) -> None:
        self._sources = {k: v for k, v in self._sources.items() if k != key}

    @property
    def running(self) -> bool:
        return bool(self._streams)

    # ---- 回调（在 PortAudio 的音频线程里执行，不能做耗时操作） ----
    def _mic_cb(self, indata, frames, time, status):
        data = to_stereo(np.asarray(indata, dtype=np.float32))
        self._mic_ring.write(data)

    def _cable_cb(self, outdata, frames, time, status):
        if status:
            self.last_status = str(status)
        mic = self._mic_ring.read(frames) if self._has_mic else np.zeros((frames, CHANNELS), np.float32)
        sources = self._sources
        apps = None
        if sources:
            apps = np.zeros((frames, CHANNELS), np.float32)
            for ring in sources.values():
                apps += ring.read(frames)
        out, monitor = self.mixer.mix(mic, frames, apps)
        self.mic_level = float(np.abs(mic).max()) if frames else 0.0
        self.out_level = float(np.abs(out).max()) if frames else 0.0
        outdata[:] = out
        if self._has_monitor:
            self._mon_ring.write(monitor)

    def _monitor_cb(self, outdata, frames, time, status):
        data = self._mon_ring.read(frames)
        outdata[:] = data

    # ---- 启停 ----
    def start(self, cable: int, mic: int | None = None, monitor: int | None = None) -> None:
        """cable: 虚拟麦克风输出设备；mic: 真实麦克风；monitor: 监听耳机（可为空）。"""
        sd = _sd()
        self.stop()
        self._mic_ring.clear()
        self._mon_ring.clear()
        self._has_mic = mic is not None
        self._has_monitor = monitor is not None
        streams = []
        try:
            if mic is not None:
                ch = max(1, min(2, sd.query_devices(mic)["max_input_channels"]))
                streams.append(sd.InputStream(
                    device=mic, channels=ch, samplerate=SAMPLE_RATE, blocksize=BLOCK,
                    dtype="float32", latency="low", callback=self._mic_cb,
                    extra_settings=_extra_settings(mic)))
            streams.append(sd.OutputStream(
                device=cable, channels=CHANNELS, samplerate=SAMPLE_RATE, blocksize=BLOCK,
                dtype="float32", latency="low", callback=self._cable_cb,
                extra_settings=_extra_settings(cable)))
            if monitor is not None:
                streams.append(sd.OutputStream(
                    device=monitor, channels=CHANNELS, samplerate=SAMPLE_RATE, blocksize=BLOCK,
                    dtype="float32", latency="low", callback=self._monitor_cb,
                    extra_settings=_extra_settings(monitor)))
            for s in streams:
                s.start()
        except Exception:
            for s in streams:
                try:
                    s.close()
                except Exception:
                    pass
            raise
        self._streams = streams

    def stop(self) -> None:
        for s in self._streams:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self._streams = []
        self.mic_level = self.out_level = 0.0


VIRTUAL_KEYS = ("cable", "voicemeeter", "virtual", "vb-audio")


def is_virtual(name: str) -> bool:
    n = name.lower()
    return any(k in n for k in VIRTUAL_KEYS)


def hostapi_defaults(hostapi: str) -> tuple[int | None, int | None]:
    """该驱动下的系统默认 (录音设备, 播放设备) 编号。"""
    for h in _sd().query_hostapis():
        if h["name"] == hostapi:
            di, do = h.get("default_input_device", -1), h.get("default_output_device", -1)
            return (di if di >= 0 else None, do if do >= 0 else None)
    return None, None


@dataclass
class AutoPick:
    mic: Device | None
    cable: Device | None
    speakers: Device | None


def auto_pick(devices: list[Device], default_in: int | None, default_out: int | None) -> AutoPick:
    """自动选择：真实麦克风、虚拟声卡输入端、真实耳机/音箱。"""
    by_index = {d.index: d for d in devices}
    real_in = [d for d in devices if d.inputs > 0 and not is_virtual(d.name)]
    real_out = [d for d in devices if d.outputs > 0 and not is_virtual(d.name)]
    mic = by_index.get(default_in) if default_in in by_index else None
    if mic is None or is_virtual(mic.name) or mic.inputs == 0:
        mic = real_in[0] if real_in else None
    spk = by_index.get(default_out) if default_out in by_index else None
    if spk is None or is_virtual(spk.name) or spk.outputs == 0:
        spk = real_out[0] if real_out else None
    cable = guess_cable([d for d in devices if d.outputs > 0])
    return AutoPick(mic, cable, spk)
