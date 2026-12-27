import json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.argv = ["app", "--selftest", "--hidden"]  # without these, importing app would open the running launcher
import app


class Settings(unittest.TestCase):
    """Works in a temporary folder: the real config.json and state.json are never touched."""
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "config.json").write_text(json.dumps({"title": "T", "hotkey": "x"}), encoding="utf-8")
        for p in (mock.patch.object(app, "ROOT", self.dir), mock.patch.object(app.State, "path", self.dir / "state.json"),
                  mock.patch.object(app.State, "data", {}), mock.patch.dict(app.CFG), mock.patch.object(app.Window, "hide")):
            p.start(); self.addCleanup(p.stop)
        self.api = app.Api(None, None)
    def config(self): return json.loads((self.dir / "config.json").read_text(encoding="utf-8"))

    def test_known_games(self):
        for f in ("duck.exe", "Script.lnk", "Shop Launcher.lnk", "Short.lnk", "Editor.exe"): (self.dir / f).touch()
        (self.dir / "Moonbase").mkdir()
        files = {Path(f).stem: str(self.dir / f) for f in ("duck.exe", "Script.lnk", "Shop Launcher.lnk", "Short.lnk", "Editor.exe", "Moonbase")}
        cats = [{"name": "Games", "apps": [{"name": n} for n in ("duck", "Moonbase", "Script", "Shop Launcher", "Short", "gone")]},
                {"name": "Apps", "apps": [{"name": "Editor"}]}]
        targets = {"Script": r"C:\s\play.cmd", "Shop Launcher": r"C:\s\shop-launcher.exe", "Short": r"C:\g\short.exe"}
        got = {(k.root, k.item) for k in app.known_games(cats, files, targets, {"Lib": r"C:\lib\Lib"})}
        self.assertEqual(got, {(files["duck"], "duck"), (files["Moonbase"], "Moonbase"), (r"C:\g\short.exe", "Short"), (r"C:\lib\Lib", "Lib")})
    def test_switches(self):
        self.assertEqual([self.api.config()[k] for k in ("returnAfterGames", "clockWhenAway")], [True, True])
        self.api.set_switch("clockWhenAway", False)
        self.assertIs(self.config()["clockWhenAway"], False); self.assertIs(self.api.config()["clockWhenAway"], False)
    def test_set_switch_rejects_other_keys(self):
        before = self.config(); self.api.set_switch("hotkey", True); self.assertEqual(self.config(), before)
    def test_not_a_game_then_forget(self):
        app.State.data["games"] = {r"c:\b.exe": {"answer": "game", "returns": 2}}
        self.api.not_a_game(r"C:\A.exe")
        self.assertEqual(app.State.games()[r"c:\a.exe"]["answer"], "no"); self.assertEqual(self.api.config()["ruledOut"], 1)
        self.assertIn("a.exe", (self.dir / "state.json").read_text()); app.Window.hide.assert_called_once()
        self.api.forget_games(); self.assertEqual(list(app.State.games()), [r"c:\b.exe"])
    def test_damaged_games_state(self):
        app.State.data["games"] = []; self.assertEqual(app.State.games(), {}); self.assertIs(app.State.games(), app.State.data["games"])
    def test_recent(self):
        for n in "abcdefga": app.State.add_recent(n)
        self.assertEqual(app.State.data["recent"], list("agfedc"))


class Form:
    """The window library's own window. Its browser only draws once Visible is set here, not when Windows shows it."""
    def __init__(self, name, log): self.__dict__.update(name=name, log=log)
    def __setattr__(self, k, v): self.log.append((self.name, k, v))
    def Invoke(self, action): action()


class Page:
    """A pretend window that writes down what happened to it, in order."""
    def __init__(self, name, log): self.name, self.log, self.native = name, log, Form(name, log)
    def evaluate_js(self, js): self.log.append((self.name, js))
    def show(self): self.log.append((self.name, "SHOW"))
    def hide(self): self.log.append((self.name, "HIDE"))


class User32:
    def __init__(self, log): self.log, self.style = log, 0
    def __getattr__(self, fn):
        def call(*a):
            if fn == "SetWindowLongW": self.style = a[2]
            self.log.append((fn, *a)); return self.style if fn == "GetWindowLongW" else 7
        return call


class Windows(unittest.TestCase):
    def setUp(self):
        self.log = []; W = app.Window; self.user32 = User32(self.log)
        for p in (mock.patch.object(app, "user32", self.user32), mock.patch.object(W, "w", Page("main", self.log)), mock.patch.object(W, "dw", Page("dash", self.log)),
                  mock.patch.object(W, "visible", False), mock.patch.object(W, "away", False), mock.patch.object(W, "rect", (0, 0, 100, 50)),
                  mock.patch.object(W, "drect", (-100, 0, 100, 50)), mock.patch.object(W, "refresh_rects"), mock.patch.object(app.time, "sleep")):
            p.start(); self.addCleanup(p.stop)
    def calls(self, name): return [c for c in self.log if c[0] == name]
    def index(self, find): return next(i for i, c in enumerate(self.log) if find(c))

    def test_away_never_takes_focus(self):
        app.Window.show_away()
        self.assertTrue(app.Window.away); self.assertFalse(app.Window.visible)
        self.assertEqual(self.calls("SetForegroundWindow") + self.calls("keybd_event"), [])
        self.assertNotIn(("main", "SHOW"), self.log); self.assertNotIn(("dash", "SHOW"), self.log)
        moves = self.calls("SetWindowPos"); self.assertTrue(moves)
        for c in moves: self.assertTrue(c[-1] & 0x10, c)
        locked = self.index(lambda c: c[0] == "SetWindowLongW")
        for name in ("main", "dash"): self.assertLess(locked, self.index(lambda c: c == (name, "Visible", True)))
        self.assertTrue(self.user32.style & 0x08000000)  # a click can't activate it either
    def test_away_page_is_dark_before_it_appears(self):
        app.Window.show_away()
        js = lambda word: lambda c: c[0] == "main" and word + "()" in c[1]
        shown = self.index(lambda c: c == ("main", "Visible", True))
        self.assertLess(self.index(js("onAway")), shown); self.assertLess(shown, self.index(js("onAwayShown")))
    def test_late_dashboard_setup_leaves_the_clock_alone(self):
        app.Window.show_away(); self.log.clear(); app.Window.place_dash(); self.assertEqual(self.calls("SetWindowPos"), [])
    def test_end_away_steps_aside(self):
        app.Window.show_away(); app.Window.end_away()
        self.assertFalse(app.Window.away); self.assertFalse(app.Window.visible); self.assertFalse(self.user32.style & 0x08000000)
        self.assertIn(("main", "HIDE"), self.log); self.assertIn(("dash", "HIDE"), self.log); self.assertEqual(self.calls("SetForegroundWindow"), [])
    def test_end_away_does_nothing_otherwise(self):
        app.Window.end_away(); self.assertEqual(self.log, [])
    def test_hotkey_opens_mongofe_from_the_clock(self):
        app.Window.show_away(); app.Window.toggle()
        self.assertTrue(app.Window.visible); self.assertFalse(app.Window.away); self.assertFalse(self.user32.style & 0x08000000)
        app.Window.end_away(); self.assertTrue(app.Window.visible)  # the same key press also counts as waking: must not hide it again
    def test_clock_does_not_open_over_mongofe(self):
        app.Window.visible = True
        with mock.patch.object(app.Window, "ours_in_front", return_value=True): app.Window.show_away()
        self.assertFalse(app.Window.away); self.assertEqual(self.log, [])
    def test_other_program_in_front_keeps_the_clock_on_top(self):
        app.Window.show_away(); self.log.clear()
        with mock.patch.object(app.Window, "ours_in_front", return_value=False), mock.patch.object(app.threading, "Thread", lambda target, daemon: mock.Mock(start=target)):
            app.Api(None, None).blurred()
        self.assertEqual(self.calls("SetWindowPos"), [])
    def test_clock_over_a_covered_mongofe_puts_it_back(self):
        app.Window.visible = True
        with mock.patch.object(app.Window, "ours_in_front", return_value=False):
            self.assertFalse(app.Window.in_front()); app.Window.show_away(); self.assertTrue(app.Window.away)
            self.assertEqual([c for c in self.log if c[0] == "dash"], [])  # the dashboard was already showing: left as it is
            self.log.clear(); app.Window.end_away()
        self.assertTrue(app.Window.visible); self.assertFalse(app.Window.away)
        self.assertNotIn(("main", "HIDE"), self.log); self.assertNotIn(("dash", "HIDE"), self.log)
        self.assertEqual([c[2] for c in self.calls("SetWindowPos")], [1])  # back underneath the other windows
        self.assertTrue(any("onAwayBack" in c[1] for c in self.log if c[0] == "main"))
    def test_on_screen_covers_the_clock(self):  # the stats and media loops run while this is true
        self.assertFalse(app.Window.on_screen()); app.Window.show_away(); self.assertTrue(app.Window.on_screen())
        app.Window.end_away(); self.assertFalse(app.Window.on_screen()); app.Window.show(); self.assertTrue(app.Window.on_screen())
    def test_dashboard_buttons_are_off_during_the_clock(self):
        app.Window.show_away(); self.assertTrue(any("onAway" in c[1] for c in self.log if c[0] == "dash"))
    def test_returned_game_is_passed_to_the_page(self):
        app.Window.show({"name": "It's \"Moon\"", "ask": True})
        shown, back = self.index(lambda c: c[0] == "main" and "onShown" in c[1]), self.index(lambda c: c[0] == "main" and "onReturn" in c[1])
        self.assertLess(shown, back); self.assertIn(json.dumps({"name": "It's \"Moon\"", "ask": True}), self.log[back][1])


class Coming(unittest.TestCase):
    """One pass of the watcher with pretend readings."""
    def setUp(self):
        self.W = mock.Mock(away=False, visible=False, **{"in_front.return_value": False})
        self.ww = mock.Mock(**{"front.return_value": (None, False), "locked.return_value": False, "video_playing.return_value": False, "mic_in_use.return_value": False, "main_screen_covered.return_value": False,
                               "screen_off_s.return_value": 900, "cursor.return_value": (0, 0), "pressed.return_value": False, "last_input.return_value": 0.0})
        for p in (mock.patch.object(app, "Window", self.W), mock.patch.object(app, "winwatch", self.ww), mock.patch.dict(app.CFG, {"returnAfterGames": True, "clockWhenAway": True, "awayMinutes": 5}),
                  mock.patch.object(app.State, "data", {}), mock.patch.object(app.State, "save"), mock.patch.object(app.Pad, "touched", 0.0),
                  mock.patch.object(app.ComeBack, "tracker", app.Tracker(app.Rules([], {}), lambda p: False, lambda pid: False, lambda root: False)),
                  mock.patch.object(app.DesktopApps, "files", {"duck": r"C:\d\duck.exe", "Script": r"C:\d\Script.lnk", "Chat": r"C:\d\Chat.lnk"}),
                  mock.patch.object(app.DesktopApps, "targets", {"Script": r"C:\s\play.cmd", "Chat": r"C:\c\chat.exe"})):
            p.start(); self.addCleanup(p.stop)
        self.c = app.ComeBack(); self.c.refresh = lambda now: None
    def ended(self, **k):
        self.c.tracker.tick = mock.Mock(return_value=app.Ended(**{"exe": r"C:\d\duck.exe", "item": None, "title": "Quack", "seconds": 4800, "come_back": True, "ask": True, **k}))

    def test_comes_back_with_the_game(self):
        self.ended(); self.c.step(1000.0)
        self.W.show.assert_called_once_with({"name": "duck", "item": "duck", "text": "played 1 h 20 min", "exe": r"C:\d\duck.exe", "ask": True})
        self.assertEqual(app.State.data["recent"], ["duck"])
    def test_unknown_game_uses_its_window_title(self):
        self.ended(exe=r"C:\z\z.exe"); self.c.step(1000.0)
        self.assertEqual((self.W.show.call_args[0][0]["name"], self.W.show.call_args[0][0]["item"]), ("Quack", None)); self.assertNotIn("recent", app.State.data)
    def test_stays_away_when_told_to(self):
        self.ended(come_back=False); self.c.step(1000.0); self.W.show.assert_not_called(); self.assertEqual(app.State.data["recent"], ["duck"])
    def test_switched_off_or_already_open_counts_as_not_possible(self):
        for change in (lambda: app.CFG.update(returnAfterGames=False), lambda: (app.CFG.update(returnAfterGames=True), self.W.in_front.configure_mock(return_value=True))):
            change(); self.c.tracker.tick = mock.Mock(return_value=None); self.c.step(1000.0)
            self.assertIs(self.c.tracker.tick.call_args[0][4], True)
    def test_clock_after_five_minutes(self):
        self.c.step(299.0); self.W.show_away.assert_not_called(); self.c.step(300.0); self.W.show_away.assert_called_once()
    def test_what_keeps_the_clock_away(self):
        blocks = {"video": lambda: self.ww.video_playing.configure_mock(return_value=True), "mic": lambda: self.ww.mic_in_use.configure_mock(return_value=True),
                  "locked": lambda: self.ww.locked.configure_mock(return_value=True), "fullscreen": lambda: self.ww.front.configure_mock(return_value=(None, True)),
                  "fullscreen on the main screen, not in front": lambda: self.ww.main_screen_covered.configure_mock(return_value=True),
                  "open": lambda: self.W.in_front.configure_mock(return_value=True), "pad": lambda: setattr(app.Pad, "touched", 250.0), "off": lambda: app.CFG.update(clockWhenAway=False)}
        for name, block in blocks.items():
            with self.subTest(name): self.doCleanups(); self.setUp(); block(); self.c.step(400.0); self.W.show_away.assert_not_called()
    def test_open_behind_another_window_counts_as_gone(self):
        self.W.visible = True; self.ended(); self.c.step(1000.0); self.W.show.assert_called_once()
        self.c.tracker.tick = mock.Mock(return_value=None); self.c.step(400.0); self.W.show_away.assert_called_once()
    def test_never_returns_over_something_fullscreen(self):
        self.c.tracker.tick = mock.Mock(return_value=None); self.ww.front.return_value = (None, True); self.c.step(1000.0)
        self.assertIs(self.c.tracker.tick.call_args[0][4], True)
    def test_waking(self):
        for touched, pressed, called in ((0.0, True, "end_away"), (500.5, True, "show")):
            with self.subTest(called):
                self.doCleanups(); self.setUp(); self.c.step(500.0); self.W.away = True; app.Pad.touched = touched; self.ww.pressed.return_value = pressed
                self.c.step(501.0); getattr(self.W, called).assert_called_once_with()
                self.assertEqual(self.W.show.called + self.W.end_away.called, 1)
    def test_only_launches_that_can_start_a_game_are_remembered(self):
        self.assertTrue(app.starts_other_programs(r"C:\d\Script.lnk", r"C:\s\play.cmd")); self.assertTrue(app.starts_other_programs(r"C:\d\L.lnk", r"C:\l\x-launcher.exe"))
        self.assertTrue(app.starts_other_programs(r"C:\d\U.url", "")); self.assertFalse(app.starts_other_programs(r"C:\d\Chat.lnk", r"C:\c\chat.exe"))
    def test_a_failing_pass_does_not_stop_it(self):
        self.ww.front.side_effect = OSError("x")
        with mock.patch.object(app, "ROOT", Path(tempfile.gettempdir())): self.assertEqual(self.c.safe_step(), 1)



class ClaudeLogs(unittest.TestCase):
    """The logs can be many GB, and both screens ask every 30 s for as long as MongoFE or its clock is showing."""
    def setUp(self):
        self.home = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.home)
        (self.home / ".claude" / "projects" / "p").mkdir(parents=True); self.log = self.home / ".claude" / "projects" / "p" / "a.jsonl"
        for p in (mock.patch.object(app.Path, "home", return_value=self.home), mock.patch.dict(app.CFG, {"claudeHistoryDays": 14, "claudeLimitTokens": 1000})):
            p.start(); self.addCleanup(p.stop)
        self.usage = app.ClaudeUsage()
    def line(self, i, tokens=10, days=0):
        ts = (app.datetime.now(app.timezone.utc) - app.timedelta(days=days)).isoformat().replace("+00:00", "Z")
        return json.dumps({"type": "assistant", "requestId": f"r{i}", "timestamp": ts, "message": {"id": f"m{i}", "usage": {"input_tokens": tokens}}}) + "\n"
    def add(self, text, f=None):
        with open(f or self.log, "a", encoding="utf-8", newline="") as fh: fh.write(text)
    def used(self): self.usage.at = 0; return self.usage.read()["used"]

    def test_only_reads_what_was_added(self):
        self.add(self.line(1) * 3 + self.line(2)); self.assertEqual(self.used(), 20)  # a repeated message counts once
        size = self.log.stat().st_size; self.add(self.line(3))
        with mock.patch.object(app.json, "loads", wraps=json.loads) as parsed: self.assertEqual(self.used(), 30)
        self.assertEqual(parsed.call_count, 1); self.assertGreater(self.usage.offsets[str(self.log)], size)
    def test_half_written_line_is_read_once_complete(self):
        self.add(self.line(1)); half = self.line(2); self.add(half[:40]); self.assertEqual(self.used(), 10); self.add(half[40:]); self.assertEqual(self.used(), 20)
    def test_replaced_file_is_read_again(self):
        self.add(self.line(1) + self.line(2)); self.used(); self.log.write_text(self.line(3), encoding="utf-8"); self.assertEqual(self.used(), 30)
    def test_message_copied_to_another_session_counts_once(self):
        self.add(self.line(1)); self.add(self.line(1), self.log.with_name("b.jsonl")); self.assertEqual(self.used(), 10)
    def test_old_messages_and_damaged_lines_are_ignored(self):
        self.add(self.line(1, days=20) + '{"usage" broken\n' + self.line(2)); self.assertEqual(self.used(), 10); self.assertEqual(len(self.usage.seen), 1)
    def test_both_screens_share_one_read(self):
        self.add(self.line(1)); reads = []; scan = self.usage._scan
        self.usage._scan = lambda since: (reads.append(1), app.time.sleep(.1), scan(since))
        t = [app.threading.Thread(target=self.usage.read) for _ in range(5)]
        for x in t: x.start()
        for x in t: x.join()
        self.assertEqual(len(reads), 1)

if __name__ == "__main__": unittest.main()
