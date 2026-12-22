import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from comeback import Away, Known, Proc, Rules, Tracker, fills, is_launcher, pad_moved, played_text

G = r"C:\Lib\steamapps\common\Moon"
def proc(exe, **k): return Proc(1, exe, 0.0, **k)
def rules(answers=None): return Rules([Known(G, "Moon"), Known(r"C:\Desk\duck.exe", "duck")], {} if answers is None else answers)


class Kinds(unittest.TestCase):
    def test_known_by_folder_any_case(self): self.assertEqual(rules().kind(proc(G.upper() + r"\bin\moon.exe")), "known")
    def test_similar_folder_is_not_inside(self): self.assertEqual(rules().kind(proc(G + r"2\x.exe")), "learnable")
    def test_exe_root_covers_only_itself(self):
        self.assertEqual(rules().kind(proc(r"c:\desk\DUCK.exe")), "known")
        self.assertEqual(rules().kind(proc(r"C:\Desk\other.exe")), "learnable")
    def test_never(self):
        for e in (r"C:\x\chrome.exe", r"C:\x\vlc.exe", r"C:\Windows\explorer.exe", r"C:\x\steam.exe", r"C:\x\My-Launcher.exe",
                  r"C:\x\scrcpy.exe", r"C:\x\Godot_v4_win64.exe", r"C:\x\MongoFE.exe", ""):
            self.assertEqual(rules().kind(proc(e)), "never", e)
    def test_started_by_godot(self): self.assertEqual(rules().kind(proc(r"C:\x\a.exe", parents=("Godot_v4.exe",))), "never")
    def test_no_answer_beats_a_known_folder(self):
        exe = G + r"\tool.exe"
        self.assertEqual(rules({exe.lower(): {"answer": "no", "returns": 0}}).kind(proc(exe)), "never")
    def test_game_answer_makes_it_known(self):
        exe = r"C:\x\a.exe"
        self.assertEqual(rules({exe.lower(): {"answer": "game", "returns": 2}}).kind(proc(exe)), "known")
    def test_damaged_answers_are_ignored(self):
        self.assertEqual(Rules([], "junk").kind(proc(r"C:\x\a.exe")), "learnable")
        self.assertEqual(Rules([], {r"c:\x\a.exe": "junk"}).kind(proc(r"C:\x\a.exe")), "learnable")
    def test_match_prefers_the_longest_root(self):
        r = Rules([Known(r"C:\a", "outer"), Known(r"C:\a\b", "inner")], {})
        self.assertEqual(r.match(r"C:\a\b\x.exe").item, "inner")
    def test_root(self):
        self.assertEqual(rules().root(G + r"\bin\moon.exe"), G)
        self.assertEqual(rules().root(r"C:\x\y\a.exe"), r"C:\x\y")
    def test_root_of_a_single_known_exe_is_its_folder(self):
        r = Rules([Known(r"C:\Pat\patcher.exe", "Pat"), Known(r"C:\Desk\duck.exe", "duck")], {}, shared=(r"C:\Desk",))
        self.assertEqual(r.root(r"C:\Pat\patcher.exe"), r"C:\Pat")
        self.assertEqual(r.root(r"C:\Desk\duck.exe"), r"C:\Desk\duck.exe")  # a folder full of unrelated programs isn't one game
        self.assertEqual(r.root(r"D:\solo.exe"), r"D:\solo.exe")
    def test_learned_once_is_known_next_time(self):
        exe = r"C:\x\a.exe"; self.assertEqual(rules({exe.lower(): {"answer": None, "returns": 0}}).kind(proc(exe)), "known")
    def test_is_launcher(self):
        self.assertTrue(is_launcher(r"C:\x\steam.exe")); self.assertFalse(is_launcher(r"C:\x\chrome.exe"))


class Helpers(unittest.TestCase):
    def test_fills(self):
        m = (0, 0, 3440, 1440)
        self.assertTrue(fills(m, m, False, False)); self.assertTrue(fills(m, m, True, False))
        self.assertFalse(fills((-8, -8, 3448, 1448), m, True, True))  # a maximised ordinary window
        self.assertFalse(fills((0, 0, 1920, 1080), m, False, False))
    def test_played_text(self):
        self.assertEqual([played_text(s) for s in (60, 2700, 3600, 4800)],
                         ["played 1 min", "played 45 min", "played 1 h", "played 1 h 20 min"])


class World:
    """A pretend PC: which programs run, which have a window, and what is in front."""
    def __init__(self, answers=None):
        self.answers = {} if answers is None else answers
        self.running, self.windows, self.roots, self.t = {}, set(), False, 0
        self.tracker = Tracker(rules(self.answers), lambda p: p.pid in self.running, lambda pid: pid in self.windows, lambda root: self.roots)
    def start(self, pid, exe, at=None, **k):
        p = Proc(pid, exe, float(self.t if at is None else at), **k)
        self.running[pid] = p; self.windows.add(pid); return p
    def play(self, seconds, front=None, filling=True, pressed=False, locked=False):
        """Tick once a second; returns every Ended seen."""
        out = []
        for _ in range(seconds):
            e = self.tracker.tick(float(self.t), front, filling, pressed, locked); self.t += 1
            if e: out.append(e)
        return out
    def quit(self, p): self.running.pop(p.pid, None); self.windows.discard(p.pid)


MOON, OTHER = G + r"\moon.exe", r"C:\x\a.exe"
BROWSER = Proc(99, r"C:\x\chrome.exe", 0.0)


class Following(unittest.TestCase):
    def finish(self, w, game, **k): w.quit(game); return w.play(7, BROWSER, **k)

    def test_known_game_quit(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); (e,) = self.finish(w, g)
        self.assertEqual((e.come_back, e.seconds, e.item, e.ask, e.exe), (True, 90, "Moon", True, MOON))
    def test_waits_five_seconds(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.quit(g)
        self.assertEqual(w.play(5, None), []); self.assertEqual(len(w.play(1, None)), 1)
    def test_known_game_too_short(self):
        w = World(); g = w.start(1, MOON); w.play(40, g); self.assertEqual(self.finish(w, g), [])
    def test_learnable_needs_five_minutes(self):
        w = World(); g = w.start(1, OTHER, title="Aha"); w.play(300, g); self.assertEqual(self.finish(w, g), [])  # 299 s counted
        w = World(); g = w.start(1, OTHER, title="Aha"); w.play(302, g); (e,) = self.finish(w, g)
        self.assertEqual((e.item, e.title, e.come_back), (None, "Aha", True))
    def test_learnable_in_a_window_never_counts(self):
        w = World(); g = w.start(1, OTHER); w.play(600, g, filling=False); self.assertEqual(self.finish(w, g), [])
    def test_sleep_does_not_count_as_playing(self):
        w = World(); g = w.start(1, OTHER); w.play(10, g); w.t += 5000; w.play(10, g); self.assertEqual(self.finish(w, g), [])
    def test_program_lingers_after_its_window_closes(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.windows.clear(); self.assertEqual(w.play(7, BROWSER), [])
        (e,) = self.finish(w, g); self.assertEqual((e.come_back, e.seconds), (True, 90))
    def test_the_key_that_quit_the_game_does_not_cancel(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.quit(g); w.play(1, BROWSER, pressed=True)
        (e,) = w.play(6, BROWSER); self.assertTrue(e.come_back)
    def test_doing_something_else_cancels(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.quit(g); w.play(2, BROWSER); w.play(1, BROWSER, pressed=True)
        (e,) = w.play(5, BROWSER); self.assertFalse(e.come_back)
    def test_switched_away_before_it_ended(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.play(10, BROWSER); (e,) = self.finish(w, g); self.assertFalse(e.come_back)
    def test_locked(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); (e,) = self.finish(w, g, locked=True); self.assertFalse(e.come_back)
    def test_another_game_still_running(self):
        w = World(); a = w.start(1, MOON); b = w.start(2, r"C:\Desk\duck.exe"); w.play(90, a); w.play(90, b)
        (e,) = self.finish(w, b); self.assertFalse(e.come_back); self.assertTrue(w.tracker.game_running())
    def test_hands_over_to_a_second_program(self):
        w = World(); a = w.start(1, MOON); w.play(90, a); w.roots = True; self.assertEqual(self.finish(w, a), [])
        b = w.start(2, G + r"\bin\moon2.exe"); w.play(60, b); w.roots = False; total = w.t
        (e,) = self.finish(w, b); self.assertEqual((e.come_back, e.seconds), (True, total))
    def test_a_leftover_helper_does_not_hold_the_session_forever(self):
        w = World(); a = w.start(1, MOON); w.play(90, a); w.roots = True; w.quit(a)
        (e,) = w.play(90, BROWSER); self.assertFalse(e.come_back)
    def test_another_window_comes_forward_just_before_the_game_closes(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.play(2, BROWSER); (e,) = self.finish(w, g); self.assertTrue(e.come_back)
    def test_learned_game_is_remembered_even_without_a_return(self):
        w = World(); g = w.start(1, OTHER); w.play(302, g); w.play(10, BROWSER); self.finish(w, g)
        self.assertEqual(w.answers[OTHER.lower()], {"answer": None, "returns": 0})
        g = w.start(2, OTHER); w.play(90, g, filling=False); (e,) = self.finish(w, g); self.assertEqual((e.come_back, e.ask), (True, True))
    def test_went_to_the_tray(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.windows.clear()
        self.assertEqual(w.play(40, BROWSER), []); self.assertFalse(w.tracker.game_running())
        w.quit(g); self.assertEqual(w.play(10, BROWSER), [])
    def test_window_comes_back(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); w.windows.clear(); w.play(3, None, pressed=True); w.windows.add(1); w.play(10, g)
        (e,) = self.finish(w, g); self.assertEqual((e.come_back, e.seconds), (True, 103))
    def test_remembers_what_was_launched(self):
        for started, item in ((160, "Script game"), (500, None)):
            w = World(); w.t = started; w.tracker.launched("Script game", 100.0); g = w.start(1, OTHER); w.play(302, g)
            (e,) = self.finish(w, g); self.assertEqual(e.item, item)
    def test_confirmed_after_two_returns(self):
        w = World(); asks = []
        for _ in range(3):
            g = w.start(1, MOON); w.play(90, g); asks += [e.ask for e in self.finish(w, g)]
        self.assertEqual(asks, [True, True, False]); self.assertEqual(w.answers[MOON.lower()]["answer"], "game")
    def test_in_front_and_closing(self):
        w = World(); g = w.start(1, MOON); w.play(90, g); self.assertTrue(w.tracker.in_front); self.assertFalse(w.tracker.closing)
        w.quit(g); w.play(1, BROWSER); self.assertFalse(w.tracker.in_front); self.assertTrue(w.tracker.closing)


class Leaving(unittest.TestCase):
    def test_away_after_five_minutes(self):
        a = Away(); self.assertFalse(a.tick(299, 0, False, 5, 900)); self.assertTrue(a.tick(300, 0, False, 5, 900))
    def test_blocker_restarts_the_wait(self):
        a = Away(); self.assertFalse(a.tick(1000, 0, True, 5, 900))
        self.assertFalse(a.tick(1299, 0, False, 5, 900)); self.assertTrue(a.tick(1300, 0, False, 5, 900))
    def test_not_once_screens_are_off(self):
        self.assertFalse(Away().tick(900, 0, False, 5, 900)); self.assertTrue(Away().tick(9000, 0, False, 5, 0))
    def test_woken(self):
        a = Away(); a.begin((100, 100))
        self.assertIsNone(a.woken((103, 101), False, False))  # jitter
        self.assertEqual(a.woken((140, 100), False, False), "desk")
        self.assertEqual(a.woken((100, 100), True, False), "desk")
        self.assertEqual(a.woken((140, 100), True, True), "pad")
    def test_pad_moved(self):
        p = lambda b=0, x=0.0: [{"slot": 0, "buttons": [bool(b)] + [False] * 16, "axes": [x, 0.0]}]
        self.assertFalse(pad_moved(p(x=.35), p(x=.38)))  # drift
        self.assertTrue(pad_moved(p(), p(b=1))); self.assertTrue(pad_moved(p(), p(x=.9)))
        self.assertFalse(pad_moved(p(b=1), p(b=1))); self.assertFalse(pad_moved([], p(b=1)))


if __name__ == "__main__": unittest.main()
