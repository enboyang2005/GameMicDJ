"""把某个软件（网易云音乐、QQ 音乐、浏览器……）的声音单独送进虚拟麦克风。

原理：Windows 10 1803+ 支持「按应用选择输出设备」（设置 → 系统 → 声音 →
应用音量和设备首选项）。这里调用同一个系统接口，把目标软件的输出设备改成
VB-CABLE 的「CABLE Input」：
  · 这个软件的声音只进虚拟麦克风，队友能听到；
  · 它不再从你的耳机/音箱出声，你自己听不到；
  · 游戏声音、其他软件不受影响（只有选中的软件被「分离」出来）。

接口 IAudioPolicyConfigFactory 是 Windows 内部接口（EarTrumpet 等开源软件也在用），
不同系统版本的 IID 不同，所以两个都试。
"""
from __future__ import annotations

import ctypes
import sys

IS_WINDOWS = sys.platform == "win32"

# Win10 21H2 及以后 / 更早版本 的 IID，方法顺序一致
_IIDS = (
    "{ab3d4648-e242-459f-b02f-541c70306324}",
    "{2a59116d-6c4f-45e0-a74f-707e3fef9258}",
)
# IInspectable 有 6 个方法，之后是 19 个占位方法
_VT_SET = 6 + 19
_VT_GET = _VT_SET + 1
_VT_CLEAR_ALL = _VT_SET + 2

E_RENDER = 0
E_CONSOLE, E_MULTIMEDIA = 0, 1

_MMDEVAPI_TOKEN = "\\\\?\\SWD#MMDEVAPI#"
_RENDER_SUFFIX = "#{e6327cad-dcec-4949-ae8a-991e976a79d2}"

class RoutingError(RuntimeError):
    pass


# ---------------------------------------------------------------- 设备 ID
def find_render_endpoint(name_hint: str) -> str | None:
    """在注册表里按名字找播放设备的 endpoint ID（形如 {0.0.0.00000000}.{guid}）。

    name_hint 可以是 sounddevice 显示的名字，如「CABLE Input (VB-Audio Virtual Cable)」。
    """
    if not IS_WINDOWS:
        return None
    import winreg

    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
    desc_key = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"   # PKEY_Device_DeviceDesc
    iface_key = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"  # 接口名
    hint = name_hint.lower()
    best = None
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
        i = 0
        while True:
            try:
                guid = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(root, guid) as dev:
                    state, _ = winreg.QueryValueEx(dev, "DeviceState")
                with winreg.OpenKey(root, guid + r"\Properties") as props:
                    desc = winreg.QueryValueEx(props, desc_key)[0]
                    try:
                        iface = winreg.QueryValueEx(props, iface_key)[0]
                    except OSError:
                        iface = ""
            except OSError:
                continue
            if state != 1:  # 只要「已启用」的设备
                continue
            full = f"{desc} ({iface})".lower() if iface else desc.lower()
            endpoint = "{0.0.0.00000000}." + guid.lower()
            if full == hint:
                return endpoint
            # MME 会把名字截成 31 个字符，所以也接受前缀匹配
            if best is None and (full.startswith(hint) or hint.startswith(desc.lower())):
                best = endpoint
    return best


# ---------------------------------------------------------------- 系统接口
class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort),
                ("d4", ctypes.c_ubyte * 8)]


class AudioPolicy:
    def __init__(self):
        if not IS_WINDOWS:
            raise RoutingError("只支持 Windows 10 1803 及以上版本")
        self._combase = ctypes.WinDLL("combase")
        self._ole32 = ctypes.OleDLL("ole32")
        self._combase.WindowsCreateString.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32,
                                                      ctypes.POINTER(ctypes.c_void_p)]
        self._combase.WindowsDeleteString.argtypes = [ctypes.c_void_p]
        self._combase.RoInitialize(1)  # 已初始化时返回错误码，可以忽略
        self._factory = self._activate()

    def _hstring(self, text: str) -> ctypes.c_void_p:
        h = ctypes.c_void_p()
        hr = self._combase.WindowsCreateString(text, len(text), ctypes.byref(h))
        if hr != 0:
            raise RoutingError(f"WindowsCreateString 失败 0x{hr & 0xFFFFFFFF:08x}")
        return h

    def _activate(self) -> ctypes.c_void_p:
        cls = self._hstring("Windows.Media.Internal.AudioPolicyConfig")
        try:
            for iid_str in _IIDS:
                iid = _GUID()
                self._ole32.IIDFromString(iid_str, ctypes.byref(iid))
                factory = ctypes.c_void_p()
                hr = self._combase.RoGetActivationFactory(cls, ctypes.byref(iid), ctypes.byref(factory))
                if hr == 0 and factory.value:
                    return factory
        finally:
            self._combase.WindowsDeleteString(cls)
        raise RoutingError("这个 Windows 版本不支持按应用切换输出设备（需要 Win10 1803 或更新）")

    def _method(self, index: int, *argtypes):
        vtbl = ctypes.cast(self._factory, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
        return proto(vtbl[index])

    def set_app_output(self, pid: int, endpoint_id: str | None) -> None:
        """endpoint_id=None 表示恢复为「默认」。"""
        h = ctypes.c_void_p()
        if endpoint_id:
            h = self._hstring(_MMDEVAPI_TOKEN + endpoint_id + _RENDER_SUFFIX)
        fn = self._method(_VT_SET, ctypes.c_uint32, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
        try:
            for role in (E_MULTIMEDIA, E_CONSOLE):
                hr = fn(self._factory, pid, E_RENDER, role, h)
                if hr != 0:
                    raise RoutingError(f"切换输出设备失败（PID {pid}，0x{hr & 0xFFFFFFFF:08x}）")
        finally:
            if h.value:
                self._combase.WindowsDeleteString(h)

    def clear_all(self) -> None:
        """恢复所有软件为默认输出（等同于 Windows 设置里的「重置」）。"""
        fn = self._method(_VT_CLEAR_ALL)
        hr = fn(self._factory)
        if hr != 0:
            raise RoutingError(f"重置失败 0x{hr & 0xFFFFFFFF:08x}")


def pids_for_exe(exe: str) -> list[int]:
    import psutil

    exe = exe.lower()
    return [p.info["pid"] for p in psutil.process_iter(["pid", "name"])
            if (p.info.get("name") or "").lower() == exe]


class AppRouter:
    """记住哪些软件被我们改过，退出时恢复。"""

    def __init__(self):
        self._policy: AudioPolicy | None = None
        self.routed: set[str] = set()

    @property
    def policy(self) -> AudioPolicy:
        if self._policy is None:
            self._policy = AudioPolicy()
        return self._policy

    def route(self, exe: str, endpoint_id: str) -> int:
        pids = pids_for_exe(exe)
        if not pids:
            raise RoutingError(f"{exe} 没有在运行，请先打开它")
        ok = 0
        last_err: Exception | None = None
        for pid in pids:
            try:
                self.policy.set_app_output(pid, endpoint_id)
                ok += 1
            except RoutingError as exc:  # 有的子进程会拒绝，只要有一个成功就行
                last_err = exc
        if ok == 0 and last_err:
            raise last_err
        self.routed.add(exe.lower())
        return ok

    def restore(self, exe: str) -> None:
        for pid in pids_for_exe(exe):
            try:
                self.policy.set_app_output(pid, None)
            except RoutingError:
                pass
        self.routed.discard(exe.lower())

    def restore_all(self) -> None:
        for exe in list(self.routed):
            self.restore(exe)
