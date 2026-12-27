"""MongoFE launcher v2: a full-screen launcher on the primary monitor, toggled with a hotkey.

Run with: .venv\\Scripts\\pythonw.exe app.py   (Start menu: "MongoFE")
"""
import asyncio, base64, ctypes, ctypes.wintypes as wt, hashlib, json, os, subprocess, sys, tempfile, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psutil
import webview

import winwatch
from comeback import Away, Ended, Known, Rules, Tracker, is_launcher, pad_moved, played_text

import warnings; warnings.filterwarnings("ignore")  # pycaw warns about unreadable properties on ghost devices
# let the page play UI sounds without needing a click first
os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = "--autoplay-policy=no-user-gesture-required"
HIDDEN = "--hidden" in sys.argv  # start in the background (used by the login startup entry)

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent  # installed exe: files sit beside it
UI = ROOT / "ui"
if not (ROOT / "config.json").exists():  # first run from source: start from the generic defaults (config.json is per-PC, not in git)
    (ROOT / "config.json").write_text((ROOT / "config.default.json").read_text(encoding="utf-8"), encoding="utf-8")
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
def _desktop():
    import winreg  # the real Desktop folder, even when OneDrive or IT redirects it
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        return Path(os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0]))
DESKTOP = Path(CFG["desktop"]) if CFG.get("desktop") else _desktop()
PUBLIC_DESKTOP = Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"
NO_WINDOW = 0x08000000
user32, dwmapi = ctypes.windll.user32, ctypes.windll.dwmapi
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wt.HWND]

# ---------- single instance ----------
_k32 = ctypes.windll.kernel32
_k32.CreateEventW.restype = _k32.OpenEventW.restype = wt.HANDLE
_k32.SetEvent.argtypes = [wt.HANDLE]
_k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
_mutex = _k32.CreateMutexW(None, False, "DeskLauncherV2")
if _k32.GetLastError() == 183 and "--selftest" not in sys.argv:  # already running: ask that instance to show itself (shortcut / Start menu)
    if "--hidden" not in sys.argv:
        ev = _k32.OpenEventW(0x0002, False, "DeskLauncherV2Show")  # EVENT_MODIFY_STATE
        if ev: _k32.SetEvent(ev)
    sys.exit(0)
_show_event = _k32.CreateEventW(None, False, False, "DeskLauncherV2Show")  # auto-reset


# ---------- icons (exe files + Start-menu apps), made by icon-tool.ps1 in Windows PowerShell ----------
class Icons:
    lock = threading.Lock()
    pending = set()

    @staticmethod
    def rel(kind, key):
        return f"icons/{kind}/{hashlib.sha1(key.lower().encode()).hexdigest()[:14]}.png"

    @classmethod
    def get(cls, kind, src):
        """Return the icon URL if cached, else queue it and return None."""
        rel = cls.rel(kind, src)
        if (UI / rel).exists():
            return rel
        with cls.lock:
            cls.pending.add((src, rel, 96))
        return None

    @classmethod
    def worker(cls):
        while True:
            time.sleep(0.7)
            with cls.lock:
                jobs, cls.pending = list(cls.pending), set()
            if not jobs:
                continue
            for _, rel, _ in jobs:
                (UI / rel).parent.mkdir(parents=True, exist_ok=True)
            f = Path(tempfile.gettempdir()) / "desk-icojobs.json"
            f.write_text(json.dumps([{"src": s, "out": str(UI / r), "px": px} for s, r, px in jobs]), encoding="utf-8")
            subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "icon-tool.ps1"),
                            "-Jobs", str(f)], creationflags=NO_WINDOW, timeout=300)


# ---------- launcher categories = desktop columns ----------
class DesktopApps:
    """Reads where each desktop shortcut sits (desktop-scan.ps1). Each icon column on the desktop is a
    category, top to bottom; names come from config "columns" (same name twice = merged)."""
    files, targets = {}, {}  # name -> its path; name -> what a shortcut points at
    spacing = [76, 113]  # desktop icon grid, updated by each scan
    _cache, _at = None, 0.0
    _lock = threading.Lock()

    @classmethod
    def categories(cls):
        with cls._lock:
            if cls._cache is None or time.time() - cls._at > 10:
                try:
                    cls._cache = cls._scan()
                except Exception:
                    if cls._cache is None: cls._cache = cls._fallback()
                cls._at = time.time()
            return cls._cache

    @classmethod
    def _icon(cls, name, file):
        rel = f"icons/{name}.png"
        if (UI / rel).exists(): return rel
        with Icons.lock: Icons.pending.add((file, rel, 256))  # made in the background; shows on the next open
        return None

    @classmethod
    def _scan(cls):
        out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "desktop-scan.ps1"),
                              "-Desktop", str(DESKTOP)], capture_output=True, text=True, creationflags=NO_WINDOW, timeout=30).stdout
        data = json.loads(out); sx = data["spacing"][0]; cls.spacing = data["spacing"]
        items = sorted((i for i in data["items"] if i["name"] != CFG["title"]),  # skip the launcher's own shortcut
                       key=lambda i: (i["x"], i["y"]))
        cols = []
        for it in items:
            if not cols or it["x"] - cols[-1][0]["x"] > sx / 2: cols.append([])
            cols[-1].append(it)
        names = [c["name"] for c in CFG.get("layout", {}).get("columns", [])]
        cats = []
        for i, col in enumerate(cols):
            name = names[i] if i < len(names) else ("More" if names else "Apps")  # no layout configured yet: one Apps category
            apps = [{"name": it["name"], "icon": cls._icon(it["name"], it["file"])} for it in sorted(col, key=lambda c: c["y"])]
            if cats and cats[-1]["name"] == name: cats[-1]["apps"] += apps
            else: cats.append({"name": name, "apps": apps})
        cls.files = {it["name"]: it["file"] for it in items}
        cls.targets = {it["name"]: it["target"] for it in items if it.get("target")}
        return cats

    @classmethod
    def _fallback(cls):
        cats = []  # desktop scan failed: use the configured layout, merging same-named neighbours
        for c in CFG.get("layout", {}).get("columns", []):
            apps = [{"name": n, "icon": f"icons/{n}.png"} for n in c["apps"] if n != CFG["title"] and any(
                    (d / f"{n}{ext}").exists() for d in (DESKTOP, PUBLIC_DESKTOP) for ext in (".lnk", ".url", ".exe", ""))]  # "" = a folder
            if cats and cats[-1]["name"] == c["name"]: cats[-1]["apps"] += apps
            else: cats.append({"name": c["name"], "apps": apps})
        return cats


# ---------- Start-menu apps (search) ----------
class StartApps:
    apps = []

    @classmethod
    def load(cls):
        try:
            out = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                                  "Get-StartApps | Select Name,AppID | ConvertTo-Json -Compress"],
                                 capture_output=True, text=True, creationflags=NO_WINDOW, timeout=60).stdout
            items = json.loads(out)
            seen, apps = set(), []
            for a in items:
                n = a["Name"]
                if n.lower() in seen or n.lower().startswith(("uninstall", "readme", "help")):
                    continue
                seen.add(n.lower())
                apps.append({"name": n, "id": a["AppID"]})
            cls.apps = sorted(apps, key=lambda a: a["name"].lower())
            for a in cls.apps:
                Icons.get("apps", "shell:AppsFolder\\" + a["id"])
        except Exception:
            pass


# ---------- open windows (our own taskbar) ----------
GWL_EXSTYLE, WS_EX_TOOLWINDOW, GW_OWNER, DWMWA_CLOAKED = -20, 0x80, 4, 14
SKIP_EXE = {"textinputhost.exe", "applicationframehost.exe", "shellexperiencehost.exe", "searchhost.exe",
            "startmenuexperiencehost.exe", "systemsettings.exe_"}


def open_windows():
    own = os.getpid()
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        pid = wt.DWORD(); user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == own or not user32.IsWindowVisible(h) or user32.GetWindow(h, GW_OWNER):
            return True  # own process = launcher + dashboard windows
        if user32.GetWindowLongW(h, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        cloaked = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(h, DWMWA_CLOAKED, ctypes.byref(cloaked), 4)
        if cloaked.value:
            return True
        n = user32.GetWindowTextLengthW(h)
        if not n:
            return True
        buf = ctypes.create_unicode_buffer(n + 1); user32.GetWindowTextW(h, buf, n + 1)
        try:
            exe = psutil.Process(pid.value).exe()
        except Exception:
            exe = ""
        if Path(exe).name.lower() in SKIP_EXE or buf.value == "Program Manager":
            return True
        found.append({"hwnd": h, "title": buf.value, "exe": exe, "icon": Icons.get("exe", exe) if exe else None})
        return True

    user32.EnumWindows(cb, 0)
    return found


# ---------- system stats ----------
class Stats:
    def __init__(self):
        self.data = {}
        self._net = psutil.net_io_counters(); self._t = time.time()
        psutil.cpu_percent(None)
        threading.Thread(target=self._loop, daemon=True).start()

    def _gpu(self):
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu,clocks.gr,memory.used,memory.total,power.draw,name",
                 "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3, creationflags=NO_WINDOW).stdout
            u, t, clk, mu, mt, pw, name = [x.strip() for x in out.strip().split(",")]
            return {"load": float(u), "temp": float(t), "clock": float(clk), "vram": float(mu) / 1024,
                    "vramTotal": float(mt) / 1024, "name": name}
        except Exception:
            return None

    def _loop(self):
        while True:
            if not Window.on_screen():
                time.sleep(1); continue
            net = psutil.net_io_counters(); now = time.time(); dt = max(now - self._t, 0.1)
            down = (net.bytes_recv - self._net.bytes_recv) / dt; up = (net.bytes_sent - self._net.bytes_sent) / dt
            self._net, self._t = net, now
            vm = psutil.virtual_memory(); disk = psutil.disk_usage("C:\\")
            cores = psutil.cpu_percent(None, percpu=True)
            self.data = {"cpu": sum(cores) / len(cores), "cores": cores, "ram": vm.used / 2**30, "ramTotal": vm.total / 2**30,
                         "diskFree": disk.free / 2**30, "diskTotal": disk.total / 2**30, "down": down, "up": up,
                         "gpu": self._gpu(), "top": self._top(), "drives": self._drives(),
                         "uptime": time.time() - psutil.boot_time()}
            time.sleep(1.5)

    def _top(self):
        """Busiest apps right now, grouped by program name (so Chrome's many processes count once)."""
        agg, n = {}, psutil.cpu_count() or 1
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                name = (p.info["name"] or "").removesuffix(".exe")
                if not name or name in ("System Idle Process", "Idle", "python", "pythonw", "msedgewebview2"): continue  # skip idle + this launcher
                a = agg.setdefault(name, [0.0, 0])
                a[0] += p.cpu_percent(None) / n; a[1] += p.info["memory_info"].rss if p.info["memory_info"] else 0
            except (psutil.Error, AttributeError):
                pass
        rows = sorted(agg.items(), key=lambda kv: (kv[1][0], kv[1][1]), reverse=True)[:7]
        return [{"name": k, "cpu": v[0], "mem": v[1] / 2**20} for k, v in rows]

    def _drives(self):
        out = []
        for part in psutil.disk_partitions(all=False):
            try:
                u = psutil.disk_usage(part.mountpoint)
                out.append({"name": part.mountpoint.rstrip("\\"), "free": u.free / 2**30, "total": u.total / 2**30})
            except Exception:
                pass
        return out


# ---------- now playing (Windows media controls; prefers whatever is actually playing) ----------
class Media:
    def __init__(self):
        self.data = None; self._thumb_key = None; self._thumb = None; self._loop = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        self._loop = asyncio.new_event_loop(); self._loop.run_until_complete(self._poll())

    async def _session(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
        mgr = await M.request_async()
        for s in list(mgr.get_sessions()):
            if int(s.get_playback_info().playback_status) == 4:  # playing
                return s
        return mgr.get_current_session()

    async def _thumb_of(self, props):
        from winrt.windows.storage.streams import DataReader, InputStreamOptions
        stream = await props.thumbnail.open_read_async()
        size = stream.size
        reader = DataReader(stream.get_input_stream_at(0)); reader.input_stream_options = InputStreamOptions.READ_AHEAD
        await reader.load_async(size)
        buf = bytearray(size); reader.read_bytes(buf)
        return "data:image/jpeg;base64," + base64.b64encode(bytes(buf)).decode()

    async def _poll(self):
        while True:
            try:
                if Window.on_screen():
                    s = await self._session()
                    if s is None:
                        self.data = None
                    else:
                        p = await s.try_get_media_properties_async()
                        info = s.get_playback_info(); tl = s.get_timeline_properties()
                        key = (p.title, p.artist)
                        if key != self._thumb_key:
                            self._thumb_key = key
                            try: self._thumb = await self._thumb_of(p) if p.thumbnail else None
                            except Exception: self._thumb = None
                        self.data = {"title": p.title, "artist": p.artist, "playing": int(info.playback_status) == 4,
                                     "art": self._thumb, "pos": tl.position.total_seconds(), "end": tl.end_time.total_seconds(),
                                     "updated": tl.last_updated_time.timestamp() if tl.last_updated_time else time.time()}
            except Exception:
                self.data = None
            await asyncio.sleep(1)

    def command(self, cmd):
        async def go():
            s = await self._session()
            if s is None: return
            await {"toggle": s.try_toggle_play_pause_async, "next": s.try_skip_next_async,
                   "prev": s.try_skip_previous_async}[cmd]()
        if self._loop: asyncio.run_coroutine_threadsafe(go(), self._loop)


# ---------- Claude Code usage (this PC's session logs only) ----------
class ClaudeUsage:
    """Reads each session log once, then only what was added. The logs reach many GB and both screens ask every 30 s:
    re-reading them all took 13 s of CPU each time, and once a round took over 30 s the calls piled up until MongoFE hung."""
    def __init__(self): self.lock, self.at, self.result, self.offsets, self.seen = threading.Lock(), 0.0, None, {}, {}

    def read(self):
        with self.lock:  # a second caller waits and gets the same answer
            if time.time() - self.at > 20:
                since = datetime.now(timezone.utc) - timedelta(days=CFG.get("claudeHistoryDays", 14))
                self._scan(since)
                self.seen = {k: e for k, e in self.seen.items() if e[0] >= since}
                self.result, self.at = usage_blocks(sorted(self.seen.values())), time.time()
            return self.result

    def _scan(self, since):
        for f in (Path.home() / ".claude" / "projects").rglob("*.jsonl"):
            try:
                st, name = f.stat(), str(f); start = self.offsets.get(name, 0)
                if st.st_size < start: start = 0  # replaced by a shorter file
                if st.st_size == start or st.st_mtime < since.timestamp(): continue
                with open(f, "rb") as fh:
                    fh.seek(start)
                    for line in fh:
                        if not line.endswith(b"\n"): break  # still being written: next time
                        start += len(line)
                        if b'"usage"' in line: self._add(line, since)
                self.offsets[name] = start
            except OSError: pass

    def _add(self, line, since):
        try:
            d = json.loads(line); m = d.get("message") or {}; u = m.get("usage")
            if not u or d.get("type") != "assistant": return
            ts = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00"))
            if ts >= since: self.seen.setdefault((m.get("id"), d.get("requestId")), (ts, u.get("input_tokens", 0) + u.get("output_tokens", 0) + u.get("cache_creation_input_tokens", 0)))
        except Exception: pass  # a damaged line


def usage_blocks(entries):
    """Tokens per 5-hour block: a block starts at the hour of the first message after the previous
    block ended. Cache reads are not counted."""
    blocks = []
    for ts, tok in entries:
        if not blocks or ts >= blocks[-1][1]:
            start = ts.replace(minute=0, second=0, microsecond=0); blocks.append([start, start + timedelta(hours=5), 0])
        blocks[-1][2] += tok
    now = datetime.now(timezone.utc)
    active = blocks[-1] if blocks and now < blocks[-1][1] else None
    past = [b[2] for b in blocks if b is not active]
    limit = CFG.get("claudeLimitTokens") or (max(past) if past else 0) or 1
    used = active[2] if active else 0
    return {"used": used, "limit": limit, "pct": min(used / limit, 1.5),
            "resetIn": (active[1] - now).total_seconds() if active else None,
            "history": [{"start": b[0].timestamp(), "tokens": b[2], "active": b is active} for b in blocks[-10:]]}


claude_usage = ClaudeUsage().read


# ---------- audio (volume, mute, default output) ----------
class Audio:
    _devs, _devs_at = [], 0

    @staticmethod
    def _co():
        import comtypes
        try: comtypes.CoInitialize()
        except OSError: pass

    @classmethod
    def state(cls):
        cls._co()
        from pycaw.pycaw import AudioUtilities
        spk = AudioUtilities.GetSpeakers(); ev = spk.EndpointVolume
        if time.time() - cls._devs_at > 15:  # enumerating every device is slow; refresh occasionally
            cls._devs = [{"id": d.id, "name": d.FriendlyName} for d in AudioUtilities.GetAllDevices()
                         if d.id.startswith("{0.0.0.") and str(d.state).endswith("Active")]
            cls._devs_at = time.time()
        return {"volume": ev.GetMasterVolumeLevelScalar(), "muted": bool(ev.GetMute()), "device": spk.id, "devices": cls._devs}

    @classmethod
    def set_volume(cls, v):
        cls._co()
        from pycaw.pycaw import AudioUtilities
        ev = AudioUtilities.GetSpeakers().EndpointVolume
        ev.SetMasterVolumeLevelScalar(max(0.0, min(1.0, float(v))), None)
        if v > 0 and ev.GetMute(): ev.SetMute(0, None)

    @classmethod
    def toggle_mute(cls):
        cls._co()
        from pycaw.pycaw import AudioUtilities
        ev = AudioUtilities.GetSpeakers().EndpointVolume; ev.SetMute(0 if ev.GetMute() else 1, None)

    @classmethod
    def set_device(cls, dev_id):
        cls._co()
        from pycaw.pycaw import AudioUtilities
        AudioUtilities.SetDefaultDevice(dev_id)


# ---------- window + hotkey ----------
HWND_TOPMOST, HWND_NOTOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_SHOWWINDOW = -1, -2, 0x1, 0x2, 0x40
HWND_BOTTOM, SWP_NOACTIVATE, WS_EX_NOACTIVATE = 1, 0x10, 0x08000000


class Window:
    """The launcher (primary monitor) plus the optional dashboard (second monitor); they show/hide together."""
    w = None; dw = None
    visible = not HIDDEN
    away = False  # the clock is showing by itself, without focus; visible stays False
    behind = False  # MongoFE was open under other windows when the clock appeared: it goes back there
    lock = threading.RLock()  # show, hide and the away clock come from different threads
    rect = (0, 0, 0, 0); drect = None; dual = True
    DASH_TITLE = "MongoFE Dashboard"

    @classmethod
    def hwnd(cls, title=None):
        return user32.FindWindowW(None, title or CFG["title"])

    @classmethod
    def refresh_rects(cls):
        """Re-read monitor positions: Windows can move a monitor (arrangement change, reconnect) while we run."""
        mons = []
        cb = ctypes.WINFUNCTYPE(ctypes.c_int, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)(
            lambda m, dc, r, lp: mons.append((r[0].left, r[0].top, r[0].right - r[0].left, r[0].bottom - r[0].top)) or 1)
        user32.EnumDisplayMonitors(None, None, cb, 0)
        prim = next((m for m in mons if m[:2] == (0, 0)), None)
        if prim: cls.rect = prim
        other = next((m for m in mons if m != prim), None)
        cls.dual = other is not None  # one monitor left (unplugged while running): the dashboard stays hidden
        if other and cls.drect: cls.drect = other

    @classmethod
    def place_dash(cls):
        if cls.away: return
        d = cls.hwnd(cls.DASH_TITLE)
        if d and cls.drect: user32.SetWindowPos(d, HWND_TOPMOST if cls.visible else HWND_NOTOPMOST, *cls.drect, SWP_SHOWWINDOW if cls.visible else 0x10)

    @classmethod
    def cover(cls):
        """Cover each monitor fully (incl. taskbars) and bring the launcher to the front."""
        if cls.dw and cls.drect and cls.dual:
            d = cls.hwnd(cls.DASH_TITLE)
            if d: user32.SetWindowPos(d, HWND_TOPMOST, *cls.drect, SWP_SHOWWINDOW)
        h = cls.hwnd()
        if not h: return
        user32.SetWindowPos(h, HWND_TOPMOST, *cls.rect, SWP_SHOWWINDOW)
        user32.keybd_event(0x12, 0, 0, 0); user32.keybd_event(0x12, 0, 2, 0)  # tap Alt so Windows lets us take focus
        user32.SetForegroundWindow(h)

    @classmethod
    def ours_in_front(cls):
        pid = wt.DWORD(); user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value == os.getpid()

    @classmethod
    def in_front(cls): return cls.visible and cls.ours_in_front()  # visible stays True when another window covers it

    @classmethod
    def on_screen(cls): return cls.visible or cls.away

    @classmethod
    def unpin(cls):
        for t in (CFG["title"], cls.DASH_TITLE):
            h = cls.hwnd(t)
            if h: user32.SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE)

    @classmethod
    def show(cls, returned=None):
        """returned = the game that was just quit (see onReturn in index.html)."""
        with cls.lock:
            if cls.away: cls.away = cls.behind = False; cls._activatable(True)
            cls.visible = True
            cls.refresh_rects()
            if cls.dw and cls.dual: cls.dw.show(); cls.dw.evaluate_js("window.onShown && onShown()")
            cls.w.show(); cls.cover()
            cls.w.evaluate_js("window.onShown && onShown()")
            if returned: cls.w.evaluate_js(f"window.onReturn && void onReturn({json.dumps(returned)})")

    @classmethod
    def _activatable(cls, on):
        for t in (CFG["title"], cls.DASH_TITLE):
            h = cls.hwnd(t)
            if h:
                style = user32.GetWindowLongW(h, GWL_EXSTYLE)
                user32.SetWindowLongW(h, GWL_EXSTYLE, style & ~WS_EX_NOACTIVATE if on else style | WS_EX_NOACTIVATE)

    @staticmethod
    def _show_quietly(win, title, rect):
        """Show without taking focus (needs _activatable(False) first). win.show() would activate it, and if only Windows
        shows it, WebView2 still thinks it is hidden and draws nothing, so the form itself is made visible."""
        import clr
        from System import Action
        h = Window.hwnd(title)
        if h: user32.SetWindowPos(h, HWND_TOPMOST, *rect, SWP_NOACTIVATE)
        win.native.Invoke(Action(lambda: setattr(win.native, "Visible", True)))
        if h: user32.SetWindowPos(h, HWND_TOPMOST, *rect, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    @classmethod
    def show_away(cls):
        """The clock, over whatever is open. It never takes focus, so the user's window stays the active one."""
        with cls.lock:
            if cls.away or cls.in_front(): return
            cls.away, cls.behind, cls.visible = True, cls.visible, False
            cls.refresh_rects()
            cls.w.evaluate_js("window.onAway && onAway()")  # all dark first, so Home doesn't flash
            cls._activatable(False)
            dash = cls.dw and cls.drect and cls.dual and not cls.behind  # already on its screen otherwise
            if dash: cls._show_quietly(cls.dw, cls.DASH_TITLE, cls.drect)
            cls._show_quietly(cls.w, CFG["title"], cls.rect)
            if dash: cls.dw.evaluate_js("window.onShown && onShown(); window.onAway && onAway()")
            cls.w.evaluate_js("window.onAwayShown && onAwayShown()")

    @classmethod
    def end_away(cls):
        with cls.lock:
            if not cls.away: return  # opened by the hotkey or a controller in the meantime
            cls.w.evaluate_js("window.onAwayEnd && onAwayEnd()"); time.sleep(0.2)
            if not cls.behind: return cls.hide()
            h = cls.hwnd()
            if h: user32.SetWindowPos(h, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
            cls.away, cls.behind, cls.visible = False, False, True; cls._activatable(True)
            cls.w.evaluate_js("window.onAwayBack && onAwayBack()")

    @classmethod
    def hide(cls):
        with cls.lock:
            cls.visible = False
            for win in (cls.w, cls.dw):
                if win: win.evaluate_js("window.onHidden && onHidden()"); win.hide()
            if cls.away: cls.away = False; cls._activatable(True)
            # shortcut: WebView2 TrySuspendAsync fails through pywebview ("control is disposed"), so hidden
            # pages stop their own loops instead; ~6% of a core remains after first use, revisit if it matters

    @classmethod
    def toggle(cls):
        cls.hide() if cls.visible else cls.show()


def hot_corner_thread():
    """Open the launcher when the mouse rests in the top-left corner of the main monitor, but only while
    the desktop is the active window (not over any app or game). Fires once per visit to the corner."""
    cfg = CFG.get("hotCorner", {"enabled": True, "delayMs": 250})
    if not cfg.get("enabled", True): return
    x0, y0 = Window.rect[0], Window.rect[1]
    since, armed = None, True
    pt, r = wt.POINT(), wt.RECT()
    while True:
        time.sleep(0.05)
        user32.GetCursorPos(ctypes.byref(pt))
        near = abs(pt.x - x0) <= 2 and abs(pt.y - y0) <= 2
        if not near:
            since = None
            if abs(pt.x - x0) > 40 or abs(pt.y - y0) > 40: armed = True  # left the corner: can fire again
            continue
        if Window.visible or not armed: continue
        if since is None: since = time.time(); continue
        if (time.time() - since) * 1000 < cfg.get("delayMs", 250): continue
        armed = False
        cls_buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(user32.GetForegroundWindow(), cls_buf, 64)
        if cls_buf.value in ("Progman", "WorkerW"):  # only when the desktop itself is the active window
            Window.show()


def hotkey_thread():
    mods = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8}
    parts = CFG["hotkey"].lower().split("+")
    mod = sum(mods[p] for p in parts[:-1]) | 0x4000  # MOD_NOREPEAT
    vk = {"space": 0x20, "`": 0xC0, "tab": 0x09, "home": 0x24}.get(parts[-1]) or ord(parts[-1].upper())
    if not user32.RegisterHotKey(None, 1, mod, vk):
        (ROOT / "hotkey-error.txt").write_text(f"{CFG['hotkey']} is already used by another app; pick another in config.json\n")
        return
    (ROOT / "hotkey-error.txt").unlink(missing_ok=True)
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == 0x0312:
            Window.toggle()


# ---------- JS API ----------
try:
    _xinput = ctypes.windll.xinput1_4
except OSError:
    _xinput = None
# XInput bit -> W3C standard-gamepad button index (A B X Y LB RB View Menu LS RS Up Down Left Right)
_XI_BTN = {0x1000: 0, 0x2000: 1, 0x4000: 2, 0x8000: 3, 0x100: 4, 0x200: 5, 0x20: 8, 0x10: 9, 0x40: 10, 0x80: 11,
           0x1: 12, 0x2: 13, 0x4: 14, 0x8: 15}


def xinput_pads():
    """Every connected XInput pad as {buttons:[bool]*17, axes:[lx, ly]} (ly down = +, like the browser).
    Read from Python because WebView2's Gamepad API only sees input while the page has focus."""
    pads = []
    for slot in range(4) if _xinput else ():
        s = (ctypes.c_ubyte * 16)()
        if _xinput.XInputGetState(slot, s): continue
        w, lt, rt = s[4] | s[5] << 8, s[6], s[7]
        lx, ly = (ctypes.c_short.from_buffer(s, o).value / 32767 for o in (8, 10))
        btn = [False] * 17
        for bit, i in _XI_BTN.items(): btn[i] = bool(w & bit)
        btn[6], btn[7] = lt > 100, rt > 100
        pads.append({"slot": slot, "buttons": btn, "axes": [lx, -ly]})
    return pads


def pad_batteries():
    """Connected pads' batteries: {slot, wired, level 0-3}. Pads that don't report (type unknown) are left out."""
    out = []
    for slot in range(4) if _xinput else ():
        info = (ctypes.c_ubyte * 2)()  # XINPUT_BATTERY_INFORMATION: BatteryType, BatteryLevel
        if _xinput.XInputGetBatteryInformation(slot, 0, info) or info[0] in (0, 0xFF): continue  # 0 = disconnected
        out.append({"slot": slot, "wired": info[0] == 1, "level": info[1]})
    return out


class Pad:
    """Buttons pressed since the UI last asked. pad_thread samples at 250 Hz while MongoFE is shown, so a quick tap
    that starts and ends between two UI reads (each a JS->Python round trip) still counts."""
    lock = threading.Lock()
    latch = {}  # slot -> [bool] * 17
    touched = 0.0  # when a controller was last used (Windows doesn't count that as activity)

    @classmethod
    def read(cls):
        with cls.lock:
            pads = xinput_pads()
            for p in pads:
                seen = cls.latch.get(p["slot"])
                if seen: p["buttons"] = [a or b for a, b in zip(p["buttons"], seen)]
            cls.latch.clear()
            return pads


class State:
    """Per-PC state.json: "recent" (last launched or played names) and "games" (what the user said is or isn't a game)."""
    path = ROOT / "state.json"
    lock = threading.Lock()
    try: data = json.loads(path.read_text(encoding="utf-8"))
    except Exception: data = {}

    @classmethod
    def save(cls):
        with cls.lock: cls.path.write_text(json.dumps(cls.data), encoding="utf-8")

    @classmethod
    def games(cls):
        if not isinstance(cls.data.get("games"), dict): cls.data["games"] = {}
        return cls.data["games"]

    @classmethod
    def add_recent(cls, name):
        cls.data["recent"] = ([name] + [n for n in cls.data.get("recent", []) if n != name])[:6]
        cls.save()


class Library:
    """Installed Steam and Epic games, so games without a desktop shortcut still show (as the "Library" category)."""
    uris, folders = {}, {}  # name -> launch link; name -> install folder
    _cache, _at = [], 0.0

    @classmethod
    def games(cls):
        if time.time() - cls._at > 60:
            out = []
            for fn in (cls._steam, cls._epic):
                try: out += fn()
                except Exception: pass
            cls._cache, cls._at = sorted(out, key=lambda g: g["name"].lower()), time.time()
            cls.folders = {g["name"]: g.pop("folder") for g in cls._cache if g.get("folder")}
            cls.uris = {g["name"]: g.pop("uri") for g in cls._cache if "uri" in g} or cls.uris
        return cls._cache

    @staticmethod
    def _steam():
        import re, shutil, winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = Path(winreg.QueryValueEx(k, "SteamPath")[0])
        vdf = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        libs = {steam} | {Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf)}
        games = []
        for lib in libs:
            for m in (lib / "steamapps").glob("appmanifest_*.acf"):
                t = m.read_text(encoding="utf-8", errors="ignore")
                get = lambda key: (re.search(rf'"{key}"\s+"([^"]*)"', t) or [None, ""])[1]
                appid, name = get("appid"), get("name")
                if not appid or not name or appid == "228980" or not int(get("StateFlags") or 0) & 4: continue  # 228980 = redistributables
                g = {"name": name, "uri": f"steam://rungameid/{appid}", "icon": None,
                     "folder": str(lib / "steamapps" / "common" / get("installdir")) if get("installdir") else ""}
                def art(rel, names):  # copy Steam's locally cached art into ui/icons once; None if Steam has none
                    if not (UI / rel).exists():
                        cache = steam / "appcache" / "librarycache"
                        found = next((p for n in names for p in [*(cache / appid).rglob(n), cache / f"{appid}_{n}"] if p.exists()), None)
                        if found: (UI / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(found, UI / rel)
                    return rel if (UI / rel).exists() else None
                if cover := art(f"icons/library/steam-{appid}.jpg", ("library_600x900.jpg", "library_capsule.jpg", "header.jpg")):
                    g["icon"], g["art"] = cover, True
                if hero := art(f"icons/library/steam-{appid}-hero.jpg", ("library_hero.jpg",)): g["hero"] = hero
                games.append(g)
        return games

    @staticmethod
    def _epic():
        games = []
        for m in Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests").glob("*.item"):
            j = json.loads(m.read_text(encoding="utf-8", errors="ignore"))
            if "games" not in j.get("AppCategories", []) or j.get("bIsIncompleteInstall") or not Path(j.get("InstallLocation", "")).exists(): continue
            exe = Path(j["InstallLocation"]) / j.get("LaunchExecutable", "")
            games.append({"name": j["DisplayName"], "folder": j["InstallLocation"], "icon": Icons.get("exe", str(exe)) if exe.is_file() else None,
                          "uri": f"com.epicgames.launcher://apps/{j['CatalogNamespace']}%3A{j['CatalogItemId']}%3A{j['AppName']}?action=launch&silent=true"})
        return games


VERSION = (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "0"


class Update:
    """Checks the public GitHub repo's latest release; the quick menu offers it when it's newer than this copy."""
    latest = None

    @classmethod
    def thread(cls):
        import urllib.request
        ver = lambda v: tuple(int(x) for x in v.lstrip("v").split(".") if x.isdigit())
        while True:
            try:
                req = urllib.request.Request("https://api.github.com/repos/mattcowgill33/MongoFE/releases/latest", headers={"User-Agent": "MongoFE"})
                j = json.load(urllib.request.urlopen(req, timeout=15))
                cls.latest = {"version": j["tag_name"].lstrip("v"), "url": j["html_url"]} if ver(j["tag_name"]) > ver(VERSION) else None
            except Exception: pass  # offline: try again later
            time.sleep(12 * 3600)


class _Vib(ctypes.Structure): _fields_ = [("l", wt.WORD), ("r", wt.WORD)]


class Api:
    def __init__(self, stats, media):
        self._stats, self._media = stats, media

    def pad(self):
        return Pad.read()

    def apps(self):
        c = DesktopApps.categories()
        groups = [{"name": g["name"], "apps": [{"name": l["name"], "url": l.get("url", ""),
                             "icon": "sheets.svg" if "docs.google.com/spreadsheets" in l.get("url", "") else "link.svg"} for l in g["links"]]}
                  for g in link_groups()]
        desk = {a["name"]: a for cat in c for a in cat["apps"]}
        for g in Library.games():  # a desktop Steam shortcut with the game's name gets its backdrop too
            if g.get("hero") and g["name"] in desk: desk[g["name"]]["hero"] = g["hero"]
        lib = [g for g in Library.games() if g["name"] not in desk]
        pool = {**{g["name"]: g for g in lib}, **desk}
        recent = [pool[n] for n in State.data.get("recent", []) if n in pool]
        virtual = [{"name": "Recent", "apps": recent, "virtual": True}]
        # Recent and link folders come first; empty ones are hidden by the UI
        return virtual + groups + c + [{"name": "Library", "apps": lib, "virtual": True}]

    def version(self):
        return {"version": VERSION, "update": Update.latest}

    def rumble(self, strength=0.4, ms=80):
        """Short controller buzz (launch, end of a row). XInput pads only."""
        if not _xinput: return
        v = int(max(0.0, min(1.0, float(strength))) * 65535)
        for slot in range(4): _xinput.XInputSetState(slot, ctypes.byref(_Vib(v, v)))
        threading.Timer(min(float(ms), 500) / 1000, lambda: [_xinput.XInputSetState(s, ctypes.byref(_Vib(0, 0))) for s in range(4)]).start()

    def save_layout(self, cats, add=None, remove=None):
        """Organize screen: save categories to config "layout" and move the real desktop icons to match.
        add = {name: Start-menu app id} for new desktop shortcuts; remove = names whose shortcut goes to the Recycle Bin."""
        failed = [n for n in (remove or []) if not str(DesktopApps.files.get(n, "")).lower().endswith((".lnk", ".url"))  # never bin a real program or a folder, only shortcuts
                  or not recycle(DesktopApps.files.get(n))]
        clean, seen = [], set()
        for c in cats or []:
            apps = [a for a in (str(x) for x in c.get("apps", [])) if a and a not in seen and not seen.add(a)]
            if apps: clean.append((str(c.get("name", "")).strip()[:30] or "Apps", apps))
        if not clean: return {"ok": False, "error": "Nothing to save"}
        if any((d / f"{CFG['title']}.lnk").exists() for d in (DESKTOP, PUBLIC_DESKTOP)):
            clean[-1][1].append(CFG["title"])  # keep the launcher's own icon at the end
        rows = max(1, (Window.rect[3] - 58) // DesktopApps.spacing[1])  # icons that fit above the taskbar
        columns = [{"name": n, "apps": apps[i:i + rows]} for n, apps in clean for i in range(0, len(apps), rows)]
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        lay = cfg.setdefault("layout", {}); lay["columns"] = columns
        lay["add"] = {k: v for k, v in (lay.get("add") or {}).items() if k not in (remove or [])}
        # desktop-layout.ps1 creates these shortcuts as <name>.lnk, so names must be plain file names
        lay["add"].update({k: str(v) for k, v in (add or {}).items() if k.strip() and not set(k) & set('<>:"/\\|?*')})
        (ROOT / "config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        CFG["layout"] = cfg["layout"]
        out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "desktop-layout.ps1")],
                             capture_output=True, text=True, creationflags=NO_WINDOW, timeout=120).stdout
        with DesktopApps._lock: DesktopApps._cache = None
        notes = [l.strip() for l in out.splitlines() if "icons at" in l or "missing" in l or "FAILED" in l]
        notes += [f"couldn't remove {n} (shared desktop icon: needs admin)" for n in failed]
        return {"ok": True, "result": " · ".join(notes)}

    def open_url(self, url):
        if not str(url).lower().startswith(("https://", "http://")): return False  # only web links, never local commands
        os.startfile(url); self._after_launch(); return True

    def links(self):
        return link_groups()

    def save_links(self, groups):
        clean = []
        for g in groups or []:
            gname, links = str(g.get("name", "")).strip()[:30], []
            for l in g.get("links") or []:
                name, url = str(l.get("name", "")).strip()[:60], str(l.get("url", "")).strip()
                if not name: continue
                if url and not url.lower().startswith(("https://", "http://")):
                    return {"ok": False, "error": f"{name}: link must start with https://"}
                links.append({"name": name, "url": url})
            if gname or links: clean.append({"name": gname or "Links", "links": links})
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))  # re-read so other settings stay as on disk
        for k in ("links", "linksTitle"): cfg.pop(k, None)  # old single-folder format
        cfg["linkGroups"] = clean
        (ROOT / "config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        for k in ("links", "linksTitle"): CFG.pop(k, None)
        CFG["linkGroups"] = clean
        return {"ok": True}

    def _after_launch(self):
        threading.Timer(0.35, Window.hide).start()

    def launch(self, name):
        p = DesktopApps.files.get(name) or Library.uris.get(name)
        if not p:
            p = next((str(q) for q in (DESKTOP / f"{name}{e}" for e in (".lnk", ".url", ".exe", "")) if q.exists()), None)  # "" = a folder
        if not p: return False
        os.startfile(p); self._after_launch()
        if starts_other_programs(p, DesktopApps.targets.get(name, "")): ComeBack.tracker.launched(name, time.time())
        State.add_recent(name); return True

    def launch_id(self, app_id):
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id], creationflags=NO_WINDOW)
        self._after_launch()

    def big_picture(self):
        os.startfile("steam://open/bigpicture"); self._after_launch()

    def search_list(self):
        return [{**a, "icon": Icons.get("apps", "shell:AppsFolder\\" + a["id"])} for a in StartApps.apps]

    def windows(self):
        return open_windows()

    def focus_window(self, hwnd):
        Window.hide()
        def go():
            time.sleep(0.15)
            if user32.IsIconic(hwnd): user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.keybd_event(0x12, 0, 0, 0); user32.keybd_event(0x12, 0, 2, 0)
            user32.SetForegroundWindow(hwnd)
        threading.Thread(target=go, daemon=True).start()

    def poll(self):
        return {"stats": self._stats.data, "media": self._media.data, "pads": pad_batteries()}

    def set_look(self, key, value):
        """Quick menu > Look: accent colour or background style, saved in config.json."""
        if key not in ("accent", "background"): return
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))  # re-read so other settings stay as on disk
        cfg[key] = CFG[key] = str(value)[:20]
        (ROOT / "config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def set_switch(self, key, on):
        """Quick menu > Return after games / Clock when away."""
        if key not in ("returnAfterGames", "clockWhenAway"): return
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))  # re-read so other settings stay as on disk
        cfg[key] = CFG[key] = bool(on)
        (ROOT / "config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def not_a_game(self, exe):
        State.games()[str(exe).lower()] = {"answer": "no", "returns": 0}; State.save()
        Window.hide()

    def forget_games(self):
        games = State.games()  # changed in place: the game watcher holds the same dict
        for exe in [e for e, a in games.items() if isinstance(a, dict) and a.get("answer") == "no"]: del games[exe]
        State.save()

    def claude(self):
        return claude_usage() if CFG.get("claudeWidget", True) else None  # off: widgets hide, logs aren't read

    def set_claude_widget(self, on):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))  # re-read so other settings stay as on disk
        cfg["claudeWidget"] = CFG["claudeWidget"] = bool(on)
        (ROOT / "config.json").write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def media_cmd(self, cmd):
        self._media.command(cmd)

    def restart(self):
        """Quick menu > Restart MongoFE. The new copy waits for this one to exit (it holds the single-instance lock)."""
        me = subprocess.list2cmdline([sys.executable] + ([] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve())]))
        subprocess.Popen(f'cmd.exe /c ping -n 3 127.0.0.1 >nul & start "" {me}', creationflags=NO_WINDOW)  # ping = a ~2 s wait that needs no console
        threading.Timer(0.3, lambda: os._exit(0)).start()

    def hide(self):
        Window.hide()

    def blurred(self):
        # another app took focus: stop being topmost so it can come forward (moving between our two windows is fine)
        def go():
            time.sleep(0.2)
            if not Window.away and not Window.ours_in_front(): Window.unpin()
        threading.Thread(target=go, daemon=True).start()

    def focused(self):
        if Window.visible: Window.cover()


    def audio(self):
        try: return Audio.state()
        except Exception: return None

    def set_volume(self, v):
        Audio.set_volume(v)

    def toggle_mute(self):
        Audio.toggle_mute()

    def set_device(self, dev_id):
        Audio.set_device(dev_id)

    def power(self, action):
        """Only called after the user confirms in the UI."""
        cmd = {"sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
               "restart": ["shutdown.exe", "/r", "/t", "0"],
               "shutdown": ["shutdown.exe", "/s", "/t", "0"]}.get(action)
        if not cmd: return
        Window.hide()
        threading.Timer(0.5, lambda: subprocess.Popen(cmd, creationflags=NO_WINDOW)).start()

    def config(self):
        return {"hotkey": CFG["hotkey"], "visible": Window.visible, "idleMinutes": CFG.get("idleMinutes", 3), "pad": pad_style(),
                "accent": CFG.get("accent", "blue"), "background": CFG.get("background", "ribbons"),
                "returnAfterGames": CFG.get("returnAfterGames", True), "clockWhenAway": CFG.get("clockWhenAway", True),
                "ruledOut": sum(isinstance(a, dict) and a.get("answer") == "no" for a in State.games().values())}


def pad_style():
    """Button glyphs for the hints: Xbox unless config "padGlyphs" is "playstation"."""
    return "playstation" if str(CFG.get("padGlyphs", "")).lower() == "playstation" else "xbox"


def pad_thread():
    """Shown: sample the pads at 250 Hz into Pad.latch. Hidden: hold View + Menu for half a second to open MongoFE."""
    since, before = 0, []
    while True:
        pads = xinput_pads()
        if pad_moved(before, pads): Pad.touched = time.time()
        before = pads
        if Window.visible:
            with Pad.lock:
                for p in pads:
                    seen = Pad.latch.setdefault(p["slot"], [False] * 17)
                    for i, v in enumerate(p["buttons"]):
                        if v: seen[i] = True
            since = 0; time.sleep(0.004); continue
        held = any(p["buttons"][8] and p["buttons"][9] for p in pads)
        since = (since or time.time()) if held else 0
        if since and time.time() - since > 0.45:
            Window.show(); since = 0; time.sleep(1)
        time.sleep(0.05 if held else 0.15)


def starts_other_programs(path, target):
    """Could opening this start a game under another name? Scripts, links and launchers do; an ordinary program is only itself."""
    p = target or path
    return not os.path.isdir(p) and (not p.lower().endswith(".exe") or is_launcher(p))


class ComeBack:
    """Brings MongoFE back when a game is quit, and shows the clock when the user is away. The rules are in comeback.py."""
    tracker = Tracker(Rules([], State.games()), winwatch.alive, winwatch.has_window, winwatch.root_running)

    def __init__(self):
        self.away, self.woke, self.began = Away(), 0.0, 0.0
        self._known_at, self._desktop, self._errors = 0.0, None, set()

    def run(self):
        while True: time.sleep(self.safe_step())

    def safe_step(self):
        """One pass; returns how long to wait for the next. A failing pass is logged once per error and skipped."""
        try: return self.step(time.time())
        except Exception as e:
            if repr(e) not in self._errors:
                self._errors.add(repr(e))
                with open(ROOT / "comeback.log", "a", encoding="utf-8") as f: f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {e!r}\n")
            return 1

    def refresh(self, now):
        """Which games are installed. The desktop is only scanned again when a file on it changed: a scan starts PowerShell."""
        if now - self._known_at < 60: return
        self._known_at = now
        desktop = [d.stat().st_mtime if d.exists() else 0 for d in (DESKTOP, PUBLIC_DESKTOP)]
        if desktop != self._desktop or DesktopApps._cache is None: DesktopApps.categories(); self._desktop = desktop
        Library.games()
        self.tracker.rules = Rules(known_games(DesktopApps._cache or [], DesktopApps.files, DesktopApps.targets, Library.folders), State.games(),
                                   (str(DESKTOP), str(PUBLIC_DESKTOP), str(Path.home()), str(Path.home() / "Downloads")))

    def step(self, now):
        if Window.away: return self.wait_for_return(now)
        self.refresh(now)
        t, (front, filling), locked = self.tracker, winwatch.front(), winwatch.locked()
        pressed = winwatch.pressed() if t.in_front or t.closing else False
        cannot = locked or filling or Window.in_front() or not CFG.get("returnAfterGames", True)
        ended = t.tick(now, front, filling, pressed, cannot)
        if ended: self.finished(ended)
        elif CFG.get("clockWhenAway", True) and not t.closing: self.maybe_clock(now, filling, locked)
        return 0.05 if Window.away else 0.25 if t.in_front or t.closing else 2

    def finished(self, e):
        same = lambda p: p.lower() == e.exe.lower()
        exact = next((n for n, f in DesktopApps.files.items() if same(DesktopApps.targets.get(n) or f)), None)
        known = self.tracker.rules.match(e.exe)
        item = known.item if known else exact or e.item
        if item: State.add_recent(item)
        else: State.save()
        if e.come_back:
            Window.show({"name": item or e.title or Path(e.exe).stem, "item": item, "text": played_text(e.seconds), "exe": e.exe, "ask": e.ask})

    def maybe_clock(self, now, filling, locked):
        last = max(winwatch.last_input(), Pad.touched, self.woke)
        if now - last < 60 and not Window.in_front(): return  # in use: skip the other checks
        blocked = Window.in_front() or locked or filling or winwatch.main_screen_covered() or self.tracker.game_running() or winwatch.video_playing() or winwatch.mic_in_use()
        if not self.away.tick(now, last, blocked, CFG.get("awayMinutes", 5), winwatch.screen_off_s()): return
        self.away.begin(winwatch.cursor()); self.began = now
        winwatch.pressed()  # forget earlier presses
        Window.show_away()

    def wait_for_return(self, now):
        who = self.away.woken(winwatch.cursor(), winwatch.pressed(), Pad.touched > self.began)
        if who:
            self.woke = now
            Window.show() if who == "pad" else Window.end_away()
        return 0.05


def show_event_thread():
    """A second launch (desktop/taskbar shortcut) signals this event instead of starting a new copy."""
    while True:
        if _k32.WaitForSingleObject(_show_event, 0xFFFFFFFF) == 0 and not Window.visible:
            Window.show()


def recycle(path):
    """Send one file to the Recycle Bin (undoable). False if it fails, e.g. a Public Desktop icon without admin."""
    if not path or not os.path.exists(path): return False
    class OP(ctypes.Structure):
        _fields_ = [("hwnd", wt.HWND), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p),
                    ("fFlags", ctypes.c_ushort), ("aborted", wt.BOOL), ("maps", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]
    buf = ctypes.create_unicode_buffer(path + "\0")  # double-null terminated list
    op = OP(None, 3, ctypes.cast(buf, ctypes.c_wchar_p), None, 0x40 | 0x10 | 0x04 | 0x400)  # FO_DELETE; ALLOWUNDO|NOCONFIRMATION|SILENT|NOERRORUI
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.aborted and not os.path.exists(path)


def known_games(cats, files, targets, folders):
    """What counts as a game right away: installed Steam/Epic games, and what the desktop's Games column points straight at."""
    out = [Known(folder, name) for name, folder in folders.items()]
    for name in (a["name"] for c in cats if c["name"] == "Games" for a in c["apps"]):
        path = files.get(name, "")
        if not os.path.isdir(path):
            if path.lower().endswith(".lnk"): path = targets.get(name, "")
            if not path.lower().endswith(".exe") or is_launcher(path): continue  # scripts and launchers start the game; it is learned
        out.append(Known(path, name))
    return out


def link_groups():
    """Link folders from config "linkGroups"; older configs had one folder as "links" + "linksTitle"."""
    if "linkGroups" in CFG: return CFG["linkGroups"]
    return [{"name": CFG.get("linksTitle") or "Links", "links": CFG["links"]}] if CFG.get("links") else []


def selftest():
    """MongoFE.exe --selftest: check each backend part and write selftest.txt (for diagnosing a new PC)."""
    Window.visible = True; out = []
    stats, media = Stats(), Media(); time.sleep(4)
    def check(name, fn):
        try: v = fn(); out.append(f"{'OK  ' if v else 'EMPTY'} {name}: {str(v)[:300]}")
        except Exception as e: out.append(f"FAIL {name}: {e!r}")
    check("stats", lambda: stats.data)
    check("media", lambda: media.data)
    check("audio", Audio.state)
    check("claude usage", claude_usage)
    check("desktop categories", lambda: [(c["name"], len(c["apps"])) for c in Api(stats, media).apps()])
    check("game library", lambda: [g["name"] for g in Library.games()])
    check("known games", lambda: [k.item for k in known_games(DesktopApps.categories(), DesktopApps.files, DesktopApps.targets, Library.folders)])
    check("start apps (search)", lambda: (StartApps.load(), len(StartApps.apps))[1])
    check("open windows", lambda: len(open_windows()))
    (ROOT / "selftest.txt").write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    if "--selftest" in sys.argv: return selftest()
    import shutil  # drop WebView2's HTTP cache so updated UI files always load (localStorage is kept)
    for d in ("Cache", "Code Cache"): shutil.rmtree(ROOT / ".webview" / "EBWebView" / "Default" / d, ignore_errors=True)
    screens = webview.screens
    prim = next((s for s in screens if s.x == 0 and s.y == 0), screens[0])
    Window.rect = (prim.x, prim.y, prim.width, prim.height)
    stats, media = Stats(), Media()
    threading.Thread(target=Icons.worker, daemon=True).start()
    threading.Thread(target=StartApps.load, daemon=True).start()
    threading.Thread(target=Update.thread, daemon=True).start()
    Window.w = webview.create_window(CFG["title"], str(UI / "index.html"), js_api=Api(stats, media),
                                     x=prim.x, y=prim.y, width=prim.width, height=prim.height,
                                     frameless=True, easy_drag=False, hidden=HIDDEN, background_color="#07080c")
    Window.w.events.shown += lambda: Window.visible and threading.Timer(0.3, Window.cover).start()
    other = next((s for s in screens if (s.x, s.y) != (prim.x, prim.y)), None)
    if other and CFG.get("dashboard", True):
        Window.drect = (other.x, other.y, other.width, other.height)
        Window.dw = webview.create_window(Window.DASH_TITLE, str(UI / "dash.html"), js_api=Api(stats, media),
                                          x=other.x, y=other.y, width=other.width, height=other.height,
                                          frameless=True, easy_drag=False, focus=False, hidden=HIDDEN, background_color="#07080c")
        Window.dw.events.shown += lambda: threading.Timer(0.4, Window.place_dash).start()
    threading.Thread(target=hotkey_thread, daemon=True).start()
    threading.Thread(target=hot_corner_thread, daemon=True).start()
    threading.Thread(target=show_event_thread, daemon=True).start()
    threading.Thread(target=ComeBack().run, daemon=True).start()
    if _xinput: threading.Thread(target=pad_thread, daemon=True).start()
    webview.start(http_server=True, private_mode=False, storage_path=str(ROOT / ".webview"))


if __name__ == "__main__":
    main()
