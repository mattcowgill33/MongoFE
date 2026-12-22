import dataclasses, sys, time, unittest
from unittest import mock
from pathlib import Path
import psutil
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import winwatch
from comeback import Proc

ME = psutil.Process()


class Reads(unittest.TestCase):
    """Reads the real PC; nothing here shows a window or changes anything."""
    def test_alive(self):
        me = Proc(ME.pid, ME.exe(), ME.create_time())
        self.assertTrue(winwatch.alive(me))
        self.assertFalse(winwatch.alive(dataclasses.replace(me, started=me.started - 3600)))  # Windows reused the ID
    def test_root_running(self):
        self.assertTrue(winwatch.root_running(str(Path(ME.exe()).parent)))
        self.assertFalse(winwatch.root_running(r"C:\no\such"))
    def test_last_input(self): self.assertTrue(psutil.boot_time() - 5 < winwatch.last_input() <= time.time())
    def test_microphone_entry_left_by_a_crash_is_ignored(self):
        exe = ME.exe()
        first = min(p.info["create_time"] for p in psutil.process_iter(["exe", "create_time"]) if (p.info["exe"] or "").lower() == exe.lower())
        self.assertTrue(winwatch.mic_live(exe, ME.create_time() + 1))
        self.assertFalse(winwatch.mic_live(exe, first - 1))  # an earlier run crashed while using it
        self.assertFalse(winwatch.mic_live(r"C:\no\such.exe", time.time()))
        self.assertFalse(winwatch.mic_live(None, psutil.boot_time() - 60)); self.assertTrue(winwatch.mic_live(None, time.time()))  # store apps
    def test_covers_ignores_invisible_overlays(self):
        m = (0, 0, 3440, 1440); f = winwatch.covers
        self.assertTrue(f(m, m, style=0, exstyle=0, zoomed=False, cls="Game"))
        self.assertFalse(f(m, m, style=0, exstyle=0x8080080, zoomed=False, cls="CEF-OSC-WIDGET"))  # tool window: graphics driver overlay
        self.assertFalse(f(m, m, style=0, exstyle=0x20, zoomed=False, cls="Overlay"))  # clicks pass through it
        self.assertFalse(f(m, m, style=0, exstyle=0, zoomed=False, cls="Progman"))
        self.assertFalse(f((-8, -8, 3448, 1448), m, style=0x00C00000, exstyle=0, zoomed=True, cls="Browser"))
    def test_front_program_is_looked_up_once_per_window(self):
        winwatch._last = None
        with mock.patch.object(winwatch, "_look_up", wraps=winwatch._look_up) as look:
            a, b = winwatch._proc(5, ME.pid, "Loading"), winwatch._proc(5, ME.pid, "Moon")
            self.assertEqual(look.call_count, 1); self.assertEqual((a.title, b.title, a.pid, b.exe), ("Loading", "Moon", ME.pid, ME.exe()))
            winwatch._proc(6, ME.pid, "Moon"); self.assertEqual(look.call_count, 2)
    def test_types(self):
        p, filling = winwatch.front()
        self.assertTrue(p is None or isinstance(p, Proc)); self.assertIsInstance(filling, bool)
        self.assertFalse(winwatch.has_window(0))
        for fn in (winwatch.pressed, winwatch.locked, winwatch.video_playing, winwatch.mic_in_use, winwatch.main_screen_covered): self.assertIs(type(fn()), bool, fn.__name__)
        self.assertEqual([type(v) for v in winwatch.cursor()], [int, int]); self.assertIs(type(winwatch.screen_off_s()), int)


if __name__ == "__main__": unittest.main()
