"""When MongoFE should come back by itself: what counts as a game, when one was quit, when the user is away.
Plain rules with no Windows calls (winwatch.py reads Windows), so tests/test_comeback.py can cover them."""
import os
from dataclasses import dataclass
from ntpath import basename, dirname

LAUNCHERS = {"steam.exe", "steamwebhelper.exe", "battle.net.exe", "epicgameslauncher.exe", "epicwebhelper.exe", "eadesktop.exe",
             "ubisoftconnect.exe", "upc.exe", "galaxyclient.exe", "riotclientservices.exe", "riotclientux.exe", "curseforge.exe",
             "playnite.desktopapp.exe", "playnite.fullscreenapp.exe"}
NEVER = LAUNCHERS | {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
    "vlc.exe", "mpv.exe", "mpc-hc.exe", "mpc-hc64.exe", "mpc-be.exe", "mpc-be64.exe", "wmplayer.exe", "microsoft.media.player.exe",
    "potplayer.exe", "potplayermini.exe", "potplayermini64.exe",
    "scrcpy.exe", "moonlight.exe", "sunshine.exe", "parsecd.exe", "streaming_client.exe", "steamlink.exe",
    "mongofe.exe", "msedgewebview2.exe"}
WINDIR = os.environ.get("WINDIR", r"C:\Windows")


@dataclass(frozen=True)
class Proc:
    pid: int
    exe: str  # full path, "" if Windows won't say
    started: float
    title: str = ""
    parents: tuple = ()  # exe names, nearest first


@dataclass(frozen=True)
class Known:
    root: str  # a game's folder, or one .exe
    item: str | None  # its name in MongoFE


def inside(path, root):
    path, root = path.lower(), root.lower().rstrip("\\")
    return bool(root) and (path == root or path.startswith(root + "\\"))


def is_launcher(exe):
    name = basename(exe).lower()
    return name in LAUNCHERS or "launcher" in name


class Rules:
    def __init__(self, known, answers, shared=()):
        """shared = folders of unrelated programs (Desktop, Downloads): a program there is a game on its own, not its folder."""
        self.shared = {d.lower().rstrip("\\") for d in shared}
        self.known = sorted(known, key=lambda k: -len(k.root))  # longest first: the most specific match wins
        self.answers = answers if isinstance(answers, dict) else {}

    def answer(self, exe):
        """'no', 'game' (confirmed), 'seen' (counted as a game before, not confirmed yet) or None."""
        a = self.answers.get(exe.lower())
        return (a.get("answer") or "seen") if isinstance(a, dict) else None

    def kind(self, p):
        """'known' (counts right away), 'learnable' (counts once it has filled the screen for a while) or 'never'."""
        name, said = basename(p.exe).lower(), self.answer(p.exe)
        if not p.exe or said == "no": return "never"
        if any(n.lower().startswith("godot") for n in (name, *p.parents)): return "never"  # a developer's own test runs
        if name in NEVER or is_launcher(p.exe) or inside(p.exe, WINDIR): return "never"
        return "known" if said or self.match(p.exe) else "learnable"

    def match(self, exe):
        return next((k for k in self.known if inside(exe, k.root)), None)

    def root(self, exe):
        """What a second program of the same game must be inside."""
        k, folder = self.match(exe), dirname(exe)
        if k and k.root.lower() != exe.lower(): return k.root
        return exe if folder.lower() in self.shared or not basename(folder) else folder


def fills(win, mon, maximized, caption):
    """Does a window cover its whole monitor? A maximised ordinary window doesn't count, even with the taskbar hidden."""
    return win[0] <= mon[0] and win[1] <= mon[1] and win[2] >= mon[2] and win[3] >= mon[3] and not (maximized and caption)


def played_text(seconds):
    h, m = divmod(max(1, int(seconds // 60)), 60)
    return "played " + " ".join(([f"{h} h"] if h else []) + ([f"{m} min"] if m else []))


KNOWN_S, LEARN_S, MIN_RUN_S = 60, 300, 60  # in front in total / filling the screen in total / shortest run that brings MongoFE back
HANDOVER_S, TRAY_S, HELPER_S = 5, 30, 60  # wait for a second program / window gone but still running / a leftover helper program
LAUNCH_S = 300  # a launch from MongoFE explains a program that starts within this time
FRONT_S = 3  # it was still "in front" if it was there this recently: other windows can come forward before it closes
CONFIRM = 2  # returns without "Not a game" until a program counts as confirmed


@dataclass
class Ended:
    exe: str
    item: str | None  # its MongoFE item, if MongoFE can start it again
    title: str
    seconds: float
    come_back: bool
    ask: bool  # show "Not a game"


@dataclass
class _Session:
    proc: Proc
    started: float
    front_at: float  # when it was last in front
    closing: float | None = None  # when its window went away
    dead: float | None = None
    was_front: bool = False
    cancelled: bool = False


class Tracker:
    """Follows games from the front window, once a tick, and says when one was quit."""
    def __init__(self, rules, alive, has_window, root_running):
        self.rules, self._alive, self._has_window, self._root_running = rules, alive, has_window, root_running
        self._time, self._sessions, self._launches = {}, [], []  # _time: (pid, started) -> seconds that count
        self._last = self._front = None

    def launched(self, name, now):
        self._launches = [(n, t) for n, t in self._launches if now - t < 12 * 3600][-20:] + [(name, now)]

    @property
    def in_front(self): return any(self._front == s.proc.pid for s in self._sessions if s.closing is None)

    @property
    def closing(self): return any(s.closing is not None for s in self._sessions)

    def game_running(self): return any(self._has_window(s.proc.pid) for s in self._sessions)

    def tick(self, now, front, filling, pressed, locked):
        step = min(max(now - self._last, 0), 3) if self._last is not None else 0  # capped: sleep isn't playing
        self._last, self._front = now, front.pid if front else None
        if front: self._follow(front, filling, step, now)
        for s in self._sessions:
            if s.proc.pid == self._front and s.closing is None: s.front_at = now
        ended = None
        for s in list(self._sessions):
            if ended: break  # two at once: the other one is reported on the next tick
            ended = self._check(s, now, pressed, locked)
        return ended

    def _follow(self, p, filling, step, now):
        if any(s.proc.pid == p.pid and s.proc.started == p.started for s in self._sessions): return
        kind = self.rules.kind(p)
        if kind == "never": return
        for s in self._sessions:  # the game handed over to a second program in its folder
            if s.dead is not None and inside(p.exe, self.rules.root(s.proc.exe)):
                s.proc, s.closing, s.dead, s.cancelled = p, None, None, False; return
        if kind == "learnable" and not filling: return
        key = (p.pid, p.started)
        if len(self._time) > 50 and key not in self._time: self._time.clear()  # old programs: start over rather than grow
        self._time[key] = self._time.get(key, 0) + step
        if self._time[key] >= (KNOWN_S if kind == "known" else LEARN_S):
            del self._time[key]; self._sessions.append(_Session(p, p.started, now))
            if kind == "learnable": self.rules.answers[p.exe.lower()] = {"answer": None, "returns": 0}  # known from now on

    def _check(self, s, now, pressed, locked):
        alive = self._alive(s.proc) if s.dead is None else False
        if alive and self._has_window(s.proc.pid):
            s.closing, s.cancelled = None, False; return None
        if s.closing is None: s.closing, s.was_front = now, now - s.front_at <= FRONT_S  # this tick's key press is usually what quit it
        elif pressed: s.cancelled = True
        if alive:
            if now - s.closing >= TRAY_S: self._sessions.remove(s)
            return None
        if s.dead is None: s.dead = now
        gone = now - s.dead
        if gone < HANDOVER_S: return None
        if gone < HELPER_S and self._root_running(self.rules.root(s.proc.exe)): return None
        self._sessions.remove(s)
        return self._end(s, gone >= HELPER_S, locked)

    def _end(self, s, late, locked):
        exe, seconds = s.proc.exe, s.closing - s.started
        known = self.rules.match(exe)
        item = known.item if known else next((n for n, t in reversed(self._launches) if 0 <= s.started - t <= LAUNCH_S), None)
        back = s.was_front and not (s.cancelled or late or locked) and seconds >= MIN_RUN_S and not self.game_running()
        ask = self.rules.answer(exe) != "game"
        if back and ask:
            a = self.rules.answers.get(exe.lower())
            a = self.rules.answers[exe.lower()] = {"answer": None, "returns": (a.get("returns", 0) if isinstance(a, dict) else 0) + 1}
            if a["returns"] >= CONFIRM: a["answer"] = "game"
        return Ended(exe, item, s.proc.title, seconds, back, ask)


def pad_moved(before, after):
    """Did someone touch a controller between two readings? A stick that rests off-centre doesn't count, nor does one that just connected."""
    old = {p["slot"]: p for p in before}
    for p in after:
        o = old.get(p["slot"])
        if not o: continue
        if any(b and not a for a, b in zip(o["buttons"], p["buttons"])): return True
        if any(abs(b) > .3 and abs(b - a) > .2 for a, b in zip(o["axes"], p["axes"])): return True
    return False


class Away:
    """When the clock appears, and what ended it. Times in seconds."""
    def __init__(self): self._blocked, self._cursor = 0, (0, 0)

    def tick(self, now, last_input, blocked, minutes, screen_off_s):
        if blocked: self._blocked = now; return False
        quiet = now - max(last_input, self._blocked)  # a film that just ended starts the wait again
        return quiet >= minutes * 60 and not (screen_off_s and quiet >= screen_off_s)

    def begin(self, cursor): self._cursor = cursor

    def woken(self, cursor, pressed, pad):
        """'pad' (open Home), 'desk' (step aside) or None. A pixel or two of mouse jitter doesn't count."""
        if pad: return "pad"
        return "desk" if pressed or max(abs(a - b) for a, b in zip(cursor, self._cursor)) > 8 else None
