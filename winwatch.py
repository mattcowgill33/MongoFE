"""What Windows is doing right now: the readings comeback.py decides on. Only reads; nothing attaches to other programs."""
import ctypes, ctypes.wintypes as wt, os, time, winreg
from dataclasses import replace
import psutil
from comeback import Proc, fills, inside

# own DLL handles, so the types set here don't change app.py's calls
user32, dwmapi = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("dwmapi")
kernel32, powrprof = ctypes.WinDLL("kernel32"), ctypes.WinDLL("powrprof")
ENUM = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


class _MonitorInfo(ctypes.Structure): _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]
class _LastInput(ctypes.Structure): _fields_ = [("size", wt.UINT), ("tick", wt.DWORD)]
class _Guid(ctypes.Structure): _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]
class _Power(ctypes.Structure): _fields_ = [("ac", ctypes.c_ubyte), ("rest", ctypes.c_ubyte * 11)]


for dll, name, res, *args in (
        (user32, "GetForegroundWindow", wt.HWND), (user32, "IsWindowVisible", wt.BOOL, wt.HWND), (user32, "IsZoomed", wt.BOOL, wt.HWND),
        (user32, "GetWindow", wt.HWND, wt.HWND, wt.UINT), (user32, "GetWindowLongW", wt.LONG, wt.HWND, ctypes.c_int),
        (user32, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, ctypes.POINTER(wt.DWORD)),
        (user32, "GetClassNameW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int), (user32, "GetWindowTextW", ctypes.c_int, wt.HWND, wt.LPWSTR, ctypes.c_int),
        (user32, "GetWindowRect", wt.BOOL, wt.HWND, ctypes.POINTER(wt.RECT)), (user32, "MonitorFromWindow", wt.HMONITOR, wt.HWND, wt.DWORD),
        (user32, "GetMonitorInfoW", wt.BOOL, wt.HMONITOR, ctypes.POINTER(_MonitorInfo)), (user32, "EnumWindows", wt.BOOL, ENUM, wt.LPARAM),
        (user32, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int), (user32, "GetLastInputInfo", wt.BOOL, ctypes.POINTER(_LastInput)),
        (user32, "GetCursorPos", wt.BOOL, ctypes.POINTER(wt.POINT)), (user32, "OpenInputDesktop", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD),
        (user32, "CloseDesktop", wt.BOOL, wt.HANDLE), (dwmapi, "DwmGetWindowAttribute", ctypes.c_long, wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD),
        (kernel32, "GetTickCount", wt.DWORD), (kernel32, "LocalFree", wt.HANDLE, ctypes.c_void_p),
        (kernel32, "GetSystemPowerStatus", wt.BOOL, ctypes.POINTER(_Power)),
        (powrprof, "CallNtPowerInformation", wt.LONG, ctypes.c_int, ctypes.c_void_p, wt.ULONG, ctypes.c_void_p, wt.ULONG),
        (powrprof, "PowerGetActiveScheme", wt.DWORD, wt.HANDLE, ctypes.POINTER(ctypes.POINTER(_Guid)))):
    f = getattr(dll, name); f.restype, f.argtypes = res, args
for name in ("PowerReadACValueIndex", "PowerReadDCValueIndex"):
    f = getattr(powrprof, name); f.restype, f.argtypes = wt.DWORD, [wt.HANDLE, *[ctypes.POINTER(_Guid)] * 3, ctypes.POINTER(wt.DWORD)]

_last = None  # ((window, pid), Proc) of the last window in front


def _pid(h):
    pid = wt.DWORD(); user32.GetWindowThreadProcessId(h, ctypes.byref(pid)); return pid.value


def _text(fn, h):
    buf = ctypes.create_unicode_buffer(256); fn(h, buf, 256); return buf.value


def _look_up(pid):
    try:
        p = psutil.Process(pid)
        try: exe = p.exe()
        except psutil.Error: exe = ""
        try: parents = tuple(q.name() for q in p.parents())
        except psutil.Error: parents = ()
        return Proc(pid, exe, p.create_time(), "", parents)
    except psutil.Error: return None


def _proc(h, pid, title):
    """The program that owns a window. Looked up only when the window in front changes: it costs a few ms."""
    global _last
    if not _last or _last[0] != (h, pid):
        found = _look_up(pid)
        if not found: return None
        _last = ((h, pid), found)
    return replace(_last[1], title=title)


def front():
    """(the program in front, does it fill its monitor). None for the desktop, the taskbar and MongoFE itself."""
    h = user32.GetForegroundWindow()
    if not h or _text(user32.GetClassNameW, h) in ("Progman", "WorkerW", "Shell_TrayWnd"): return None, False
    pid = _pid(h)
    if pid == os.getpid(): return None, False
    r, mi = wt.RECT(), _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    user32.GetWindowRect(h, ctypes.byref(r)); user32.GetMonitorInfoW(user32.MonitorFromWindow(h, 2), ctypes.byref(mi))
    m, caption = mi.monitor, user32.GetWindowLongW(h, -16) & 0x00C00000 == 0x00C00000  # WS_CAPTION
    return _proc(h, pid, _text(user32.GetWindowTextW, h)), fills((r.left, r.top, r.right, r.bottom), (m.left, m.top, m.right, m.bottom),
                                                             bool(user32.IsZoomed(h)), caption)


def covers(win, mon, style, exstyle, zoomed, cls):
    """Is this window a full-screen program? Not the desktop, nor the see-through overlays graphics drivers keep over everything."""
    overlay = exstyle & (0x80 | 0x20 | 0x08000000)  # tool window, click-through, never active
    return not overlay and cls not in ("Progman", "WorkerW") and fills(win, mon, zoomed, style & 0x00C00000 == 0x00C00000)


def main_screen_covered():
    """Does any program fill the main monitor, even if another window is the active one?"""
    mi, found = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo)), []
    user32.GetMonitorInfoW(user32.MonitorFromWindow(None, 1), ctypes.byref(mi)); m = mi.monitor  # 1 = the main monitor

    @ENUM
    def cb(h, _):
        r, cloaked = wt.RECT(), ctypes.c_int(0)
        if not user32.IsWindowVisible(h) or _pid(h) == os.getpid(): return True
        user32.GetWindowRect(h, ctypes.byref(r)); dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)
        if not cloaked.value and covers((r.left, r.top, r.right, r.bottom), (m.left, m.top, m.right, m.bottom), user32.GetWindowLongW(h, -16),
                                        user32.GetWindowLongW(h, -20), bool(user32.IsZoomed(h)), _text(user32.GetClassNameW, h)): found.append(h)
        return not found
    user32.EnumWindows(cb, 0)
    return bool(found)


def alive(p):
    try: return abs(psutil.Process(p.pid).create_time() - p.started) < 1
    except psutil.Error: return False


def has_window(pid):
    """Does it have a window on the taskbar or on screen? Minimised counts, hidden in the tray doesn't."""
    found = []

    @ENUM
    def cb(h, _):
        if _pid(h) != pid or not user32.IsWindowVisible(h) or user32.GetWindow(h, 4): return True  # 4 = GW_OWNER
        cloaked = ctypes.c_int(0); dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)
        if not cloaked.value: found.append(h)
        return not found
    user32.EnumWindows(cb, 0)
    return bool(found)


def root_running(root):
    """Is any program from this folder (or this one .exe) running?"""
    return any(p.info["exe"] and inside(p.info["exe"], root) for p in psutil.process_iter(["exe"]))


def pressed():
    """Was any key or mouse button pressed since the last call? Which one is never looked at or kept."""
    return any([user32.GetAsyncKeyState(k) & 1 for k in range(1, 255)])  # a list: every key must be read, to reset it


def last_input():
    i = _LastInput(size=ctypes.sizeof(_LastInput)); user32.GetLastInputInfo(ctypes.byref(i))
    return time.time() - ((kernel32.GetTickCount() - i.tick) & 0xFFFFFFFF) / 1000  # the mask handles the 49-day wrap


def cursor():
    p = wt.POINT(); user32.GetCursorPos(ctypes.byref(p)); return p.x, p.y


def locked():
    d = user32.OpenInputDesktop(0, False, 0x0100)
    if d: user32.CloseDesktop(d)
    return not d


def video_playing():
    """Is a program asking Windows to keep the screen on?"""
    v = wt.ULONG(0); powrprof.CallNtPowerInformation(16, None, 0, ctypes.byref(v), 4)  # 16 = SystemExecutionState
    return bool(v.value & 2)  # ES_DISPLAY_REQUIRED


def mic_live(exe, since):
    """Is a "microphone in use" entry real? A program that crashed while using it leaves one behind for years. exe None = a store app."""
    if since < psutil.boot_time(): return False
    if exe is None: return True
    return any((p.info["exe"] or "").lower() == exe.lower() and p.info["create_time"] <= since for p in psutil.process_iter(["exe", "create_time"]))


def mic_in_use():
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"

    def busy(path):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                try:
                    if winreg.QueryValueEx(k, "LastUsedTimeStop")[0] == 0:
                        since = winreg.QueryValueEx(k, "LastUsedTimeStart")[0] / 1e7 - 11644473600  # 1601 -> 1970
                        if mic_live(path.rsplit("\\", 1)[1].replace("#", "\\") if "\\NonPackaged\\" in path else None, since): return True
                except OSError: pass
                subs = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError: return False
        return any(busy(path + "\\" + s) for s in subs)
    return busy(base)


def screen_off_s():
    """Seconds until Windows turns the screens off; 0 = never."""
    sub = _Guid(0x7516B95F, 0xF776, 0x4464, (ctypes.c_ubyte * 8)(0x8C, 0x53, 0x06, 0x16, 0x7F, 0x40, 0xCC, 0x99))  # display settings
    idle = _Guid(0x3C0BC021, 0xC8A8, 0x4E07, (ctypes.c_ubyte * 8)(0xA9, 0x73, 0x6B, 0x14, 0xCB, 0xCB, 0x2B, 0x7E))  # turn off after
    power, scheme, v = _Power(), ctypes.POINTER(_Guid)(), wt.DWORD(0)
    kernel32.GetSystemPowerStatus(ctypes.byref(power))
    if powrprof.PowerGetActiveScheme(None, ctypes.byref(scheme)): return 0
    read = powrprof.PowerReadDCValueIndex if power.ac == 0 else powrprof.PowerReadACValueIndex  # 0 = on battery
    read(None, scheme, ctypes.byref(sub), ctypes.byref(idle), ctypes.byref(v)); kernel32.LocalFree(scheme)
    return int(v.value)
