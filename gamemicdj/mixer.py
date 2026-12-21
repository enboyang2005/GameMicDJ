"""纯 numpy 的混音核心：不依赖声卡，便于测试。

所有音频统一为 48 kHz、双声道、float32。
"""
from __future__ import annotations

import threading

import numpy as np

SAMPLE_RATE = 48000
CHANNELS = 2


def to_stereo(data: np.ndarray) -> np.ndarray:
    """把任意声道数的 (帧, 声道) 数组转成双声道。"""
    if data.ndim == 1:
        data = data[:, None]
    if data.shape[1] == 1:
        return np.repeat(data, 2, axis=1)
    if data.shape[1] > 2:
        return data[:, :2]
    return data


def resample(data: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """线性插值重采样，足够用于语音聊天里的背景音乐。"""
    if src_rate == dst_rate or len(data) == 0:
        return data
    n_out = int(round(len(data) * dst_rate / src_rate))
    x_old = np.arange(len(data), dtype=np.float64)
    x_new = np.linspace(0, len(data) - 1, n_out)
    out = np.empty((n_out, data.shape[1]), dtype=np.float32)
    for ch in range(data.shape[1]):
        out[:, ch] = np.interp(x_new, x_old, data[:, ch])
    return out


def load_audio(path: str, rate: int = SAMPLE_RATE) -> np.ndarray:
    """读取音频文件（wav / flac / ogg / mp3 等 libsndfile 支持的格式）。"""
    import soundfile as sf

    data, file_rate = sf.read(path, dtype="float32", always_2d=True)
    data = to_stereo(data)
    data = resample(data, file_rate, rate)
    return np.ascontiguousarray(data, dtype=np.float32)


class RingBuffer:
    """线程安全的环形缓冲，用于在不同音频流之间传递数据。

    缓冲满时丢弃最旧的数据，保证延迟不会越积越大。
    """

    def __init__(self, capacity_frames: int, channels: int = CHANNELS):
        self._buf = np.zeros((capacity_frames, channels), dtype=np.float32)
        self._cap = capacity_frames
        self._read = 0
        self._size = 0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return self._size

    def clear(self) -> None:
        with self._lock:
            self._read = 0
            self._size = 0

    def write(self, data: np.ndarray) -> None:
        with self._lock:
            n = len(data)
            if n >= self._cap:
                data = data[-self._cap:]
                n = self._cap
            overflow = self._size + n - self._cap
            if overflow > 0:  # 丢掉最旧的
                self._read = (self._read + overflow) % self._cap
                self._size -= overflow
            start = (self._read + self._size) % self._cap
            first = min(n, self._cap - start)
            self._buf[start:start + first] = data[:first]
            self._buf[:n - first] = data[first:]
            self._size += n

    def read(self, n: int) -> np.ndarray:
        """读出 n 帧，不够的部分补静音。"""
        out = np.zeros((n, self._buf.shape[1]), dtype=np.float32)
        with self._lock:
            take = min(n, self._size)
            first = min(take, self._cap - self._read)
            out[:first] = self._buf[self._read:self._read + first]
            out[first:take] = self._buf[:take - first]
            self._read = (self._read + take) % self._cap
            self._size -= take
        return out


class Mixer:
    """把「当前音乐」和「麦克风」混成送进虚拟麦克风的声音。"""

    def __init__(self, rate: int = SAMPLE_RATE):
        self.rate = rate
        self._lock = threading.Lock()
        self._track: np.ndarray | None = None
        self._pos = 0
        self.playing = False
        self.music_volume = 0.6
        self.mic_volume = 1.0
        self.mic_enabled = True
        self.monitor_volume = 0.5
        self.apps_volume = 1.0  # 「一起听」软件的音量
        # 一首歌自然播完时置位，由界面线程轮询后切到下一首
        self.track_ended = threading.Event()

    # ---- 播放控制（界面线程调用） ----
    def load(self, track: np.ndarray, autoplay: bool = True) -> None:
        with self._lock:
            self._track = track
            self._pos = 0
            self.playing = autoplay
        self.track_ended.clear()

    def unload(self) -> None:
        with self._lock:
            self._track = None
            self._pos = 0
            self.playing = False

    def seek(self, seconds: float) -> None:
        with self._lock:
            if self._track is None:
                return
            frame = int(seconds * self.rate)
            self._pos = max(0, min(frame, len(self._track)))

    @property
    def position(self) -> float:
        return self._pos / self.rate

    @property
    def duration(self) -> float:
        track = self._track
        return 0.0 if track is None else len(track) / self.rate

    @property
    def has_track(self) -> bool:
        return self._track is not None

    # ---- 音频线程调用 ----
    def next_music(self, n: int) -> np.ndarray:
        """取出接下来 n 帧音乐（未乘音量）。"""
        out = np.zeros((n, CHANNELS), dtype=np.float32)
        with self._lock:
            if not self.playing or self._track is None:
                return out
            chunk = self._track[self._pos:self._pos + n]
            out[:len(chunk)] = chunk
            self._pos += len(chunk)
            if self._pos >= len(self._track):
                self.playing = False
                self.track_ended.set()
        return out

    def mix(self, mic: np.ndarray, n: int, apps: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """返回 (送进虚拟麦克风的声音, 给耳机监听的音乐)。apps 是「一起听」软件的声音。"""
        music = self.next_music(n)
        out = music * self.music_volume
        if apps is not None:
            out += apps[:n] * self.apps_volume
        if self.mic_enabled:
            out += mic[:n] * self.mic_volume
        np.clip(out, -1.0, 1.0, out=out)
        monitor = music * self.monitor_volume
        return out, monitor
