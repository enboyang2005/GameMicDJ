import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gamemicdj.config import Config, load_config, save_config  # noqa: E402
from gamemicdj.mixer import Mixer, RingBuffer, load_audio, resample, to_stereo  # noqa: E402
from gamemicdj.playlist import Playlist, scan_folder  # noqa: E402


def test_to_stereo():
    assert to_stereo(np.zeros((10, 1), np.float32)).shape == (10, 2)
    assert to_stereo(np.zeros(10, np.float32)).shape == (10, 2)
    assert to_stereo(np.zeros((10, 6), np.float32)).shape == (10, 2)


def test_resample_length_and_values():
    data = np.ones((44100, 2), np.float32) * 0.5
    out = resample(data, 44100, 48000)
    assert out.shape == (48000, 2)
    assert np.allclose(out, 0.5)


def test_ringbuffer_roundtrip_and_underflow():
    rb = RingBuffer(100)
    rb.write(np.full((30, 2), 1.0, np.float32))
    got = rb.read(40)
    assert np.all(got[:30] == 1.0) and np.all(got[30:] == 0.0)
    assert len(rb) == 0


def test_ringbuffer_drops_oldest_and_wraps():
    rb = RingBuffer(10)
    for i in range(5):
        rb.write(np.full((4, 2), float(i), np.float32))
    assert len(rb) == 10
    got = rb.read(10)[:, 0]
    # 最后 10 帧：2,2,3,3,3,3,4,4,4,4
    assert list(got) == [2, 2, 3, 3, 3, 3, 4, 4, 4, 4]


def test_mixer_mixes_music_and_mic():
    m = Mixer()
    m.music_volume = 0.5
    m.mic_volume = 1.0
    m.monitor_volume = 0.0
    m.load(np.full((100, 2), 0.4, np.float32))
    mic = np.full((10, 2), 0.1, np.float32)
    out, monitor = m.mix(mic, 10)
    assert np.allclose(out, 0.4 * 0.5 + 0.1)
    assert np.allclose(monitor, 0.0)  # 不监听 → 自己听不到


def test_mixer_mic_toggle_and_clip():
    m = Mixer()
    m.music_volume = 1.0
    m.load(np.full((100, 2), 0.9, np.float32))
    m.mic_enabled = False
    out, _ = m.mix(np.full((10, 2), 0.9, np.float32), 10)
    assert np.allclose(out, 0.9)
    m.mic_enabled = True
    out, _ = m.mix(np.full((10, 2), 0.9, np.float32), 10)
    assert out.max() <= 1.0


def test_mixer_track_end_and_pause():
    m = Mixer()
    m.load(np.ones((15, 2), np.float32))
    m.next_music(10)
    assert not m.track_ended.is_set()
    tail = m.next_music(10)
    assert np.all(tail[:5] == 1) and np.all(tail[5:] == 0)
    assert m.track_ended.is_set() and not m.playing
    assert np.all(m.next_music(10) == 0)


def test_mixer_seek():
    m = Mixer(rate=10)
    m.load(np.arange(100, dtype=np.float32).reshape(50, 2))
    m.seek(2.0)
    assert m.next_music(1)[0, 0] == 40


def test_playlist_modes():
    pl = Playlist(["a", "b", "c"])
    assert pl.next() == "a"
    assert pl.next() == "b"
    assert pl.prev() == "a"
    pl.select(2)
    assert pl.next(auto=True) == "a"  # 列表循环
    pl.mode = "sequential"
    pl.select(2)
    assert pl.next(auto=True) is None
    pl.mode = "single_loop"
    pl.select(1)
    assert pl.next(auto=True) == "b"
    assert pl.next() == "c"  # 手动切歌仍然换下一首
    pl.mode = "shuffle"
    pl.select(0)
    for _ in range(20):
        cur = pl.index
        pl.next()
        assert pl.index != cur


def test_playlist_remove_keeps_current():
    pl = Playlist(["a", "b", "c"])
    pl.select(2)
    pl.remove(0)
    assert pl.current == "c"
    pl.remove(1)
    assert pl.current is None


def test_scan_and_load_audio(tmp_path):
    sf = pytest.importorskip("soundfile")
    sub = tmp_path / "sub"
    sub.mkdir()
    tone = (0.3 * np.sin(np.linspace(0, 440 * 2 * np.pi, 22050))).astype(np.float32)
    sf.write(sub / "tone.wav", tone, 22050)
    (tmp_path / "notes.txt").write_text("x")
    files = scan_folder(str(tmp_path))
    assert [os.path.basename(f) for f in files] == ["tone.wav"]
    data = load_audio(files[0])
    assert data.shape == (48000, 2)
    assert abs(np.abs(data).max() - 0.3) < 0.01


def test_config_roundtrip(tmp_path):
    path = str(tmp_path / "c" / "config.json")
    cfg = Config(music_volume=0.3, playlist=["x.mp3"], routed_apps=["cloudmusic.exe"])
    save_config(cfg, path)
    loaded = load_config(path)
    assert loaded.music_volume == 0.3
    assert loaded.playlist == ["x.mp3"]
    assert loaded.routed_apps == ["cloudmusic.exe"]
    assert "play_pause" in loaded.hotkeys


def test_approuting_imports_off_windows():
    from gamemicdj import approuting

    assert approuting.find_render_endpoint("CABLE Input") is None or sys.platform == "win32"
    assert approuting._VT_SET == 25


def _dev(i, name, ins, outs):
    from gamemicdj.engine import Device

    return Device(i, name, "Windows WASAPI", ins, outs)


def test_auto_pick_skips_virtual_devices():
    from gamemicdj.engine import auto_pick

    devs = [
        _dev(0, "CABLE Output (VB-Audio Virtual Cable)", 2, 0),
        _dev(1, "麦克风 (Realtek(R) Audio)", 2, 0),
        _dev(2, "CABLE Input (VB-Audio Virtual Cable)", 0, 2),
        _dev(3, "耳机 (Realtek(R) Audio)", 0, 2),
    ]
    # 用户把 CABLE 设成了系统默认，也要选回真实设备
    pick = auto_pick(devs, default_in=0, default_out=2)
    assert pick.mic.index == 1
    assert pick.cable.index == 2
    assert pick.speakers.index == 3
    pick = auto_pick(devs[1:2] + devs[3:], default_in=1, default_out=3)
    assert pick.cable is None


def test_match_device_handles_mme_truncation():
    from gamemicdj.winaudio import RenderDevice, match_device

    devs = [RenderDevice("a", "扬声器 (Realtek(R) Audio)"), RenderDevice("b", "CABLE Input (VB-Audio Virtual Cable)")]
    assert match_device(devs, "CABLE Input (VB-Audio Virtual C").id == "b"
    assert match_device(devs, "CABLE Input (VB-Audio Virtual Cable)").id == "b"
    assert match_device(devs, "") is None


def test_display_name():
    from gamemicdj.winaudio import display_name

    assert display_name("CloudMusic.exe") == "网易云音乐"
    assert display_name("foo.exe") == "foo"


def test_bootstrap_lists_missing():
    from gamemicdj import bootstrap

    assert isinstance(bootstrap.missing(), list)


def test_mixer_adds_app_audio():
    m = Mixer()
    m.music_volume = 0.0
    m.mic_enabled = False
    m.apps_volume = 0.5
    out, _ = m.mix(np.zeros((8, 2), np.float32), 8, np.full((8, 2), 0.4, np.float32))
    assert np.allclose(out, 0.2)


def test_engine_sources_are_mixed():
    from gamemicdj.engine import AudioEngine

    eng = AudioEngine(Mixer())
    eng.mixer.mic_enabled = False
    ring = eng.add_source("app:1")
    ring.write(np.full((480, 2), 0.25, np.float32))
    out = np.zeros((480, 2), np.float32)
    eng._cable_cb(out, 480, None, None)
    assert np.allclose(out, 0.25)
    eng.remove_source("app:1")
    eng._cable_cb(out, 480, None, None)
    assert np.allclose(out, 0.0)


def test_root_pids_walks_up_same_exe():
    import psutil

    from gamemicdj.appcapture import root_pids

    me = psutil.Process()
    roots = root_pids(me.name(), [me.pid])
    assert len(roots) == 1


def test_config_migrates_old_auto_route(tmp_path):
    import json

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"auto_route_apps": ["cloudmusic.exe"]}), encoding="utf-8")
    cfg = load_config(str(path))
    assert cfg.app_modes == {"cloudmusic.exe": "team"}
    assert cfg.auto_route_apps == []
