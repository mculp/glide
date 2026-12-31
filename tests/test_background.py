"""Test the private target selection path with a recording native adapter."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config
from background import BackgroundDesktop, FocusRequired
from desktop import Frame
from mac import Blocked, Mac
from protocol import parse
from test_controller import Replies


class Adapter:
    """The frontmost app here represents the human user's keyboard destination."""

    def __init__(self):
        self.foreground = 118
        self.window = 2012
        self.handle = 14
        self.value = ""
        self.selection = [0, 0]
        self.destination = False
        self.valid = True
        self.takeover = False
        self.calls = []
        self.ignore = False

    def native(self, op, **kw):
        self.calls.append((op, kw))
        if op == "apps":
            return [
                dict(pid=11, name="Quarry", bundle="example.quarry"),
                dict(pid=118, name="Workspace", bundle="example.workspace"),
            ]
        if op == "front":
            return {"pid": self.foreground}
        if op == "windows":
            return [
                dict(
                    win=self.handle,
                    title="Page",
                    minimized=False,
                    focused=False,
                    sheets=False,
                    edited=False,
                )
            ]
        if op == "clear":
            self.handle += 1
            self.destination = False
            return dict(
                number=self.window if kw.get("backgroundNumber") == self.window else 0
            )
        if op in {"enable", "fence"}:
            return {}
        assert op == "background", op
        assert kw["pid"] == 11
        method = kw["method"]
        if method == "select":
            if (
                kw.get("number", self.window) != self.window
                or kw.get("win", self.handle) != self.handle
            ):
                raise Blocked("No matching window")
            return dict(win=self.handle, number=self.window)
        assert kw["win"] == self.handle and kw["number"] == self.window
        if method == "active":
            return dict(current=self.valid, win=self.handle)
        if method == "document":
            return dict(sheet=False)
        if method == "scan":
            return dict(
                rows=[
                    dict(
                        role="AXTextField",
                        id=64,
                        name="Panel A",
                        value=self.value,
                        focus=self.destination,
                        box=[60, 86, 250, 40],
                    ),
                    dict(role="AXButton", id=66, name="Part B", box=[70, 143, 91, 31]),
                ],
                title="Title",
                box=[50, 50, 610, 436],
                sheet=False,
                truncated=False,
            )
        if method == "focus":
            self.destination = True
            return {}
        if method == "focusInfo":
            if not self.destination:
                return {}
            return dict(
                tag=32,
                value=self.value,
                selection=list(self.selection),
                name="Panel A",
                role="AXTextField",
                length=len(self.value.encode("utf-16-le")) // 2,
            )
        if method == "read":
            return {"value": self.value}
        if method == "set":
            assert self.value == kw["original"]
            self.value = kw["text"]
            return {}
        if method == "write":
            assert (
                self.destination
                and self.value == kw["original"]
                and kw["expectedFocus"] == 32
                and kw["selection"] == self.selection
            )
            if not self.ignore:
                raw = self.value.encode("utf-16-le")
                i, n = self.selection
                self.value = (
                    raw[: i * 2].decode("utf-16-le")
                    + kw["text"]
                    + raw[2 * (i + n) :].decode("utf-16-le")
                )
            return {"via": "AXSelectedText"}
        if method == "press":
            if self.takeover:
                self.foreground = 11
            return {"via": "AXPress"}
        raise AssertionError(method)

    def writes(self):
        return [
            kw["method"]
            for op, kw in self.calls
            if kw.get("method") in {"write", "set", "press"}
        ]


class Background(unittest.TestCase):
    def setUp(self):
        self.server = Adapter()
        self.patched = patch.object(Mac, "__call__", self.server.native)
        self.patched.start()
        self.addCleanup(self.patched.stop)
        self.load = patch.object(
            Mac, "__init__", lambda mac, check: setattr(mac, "check", check)
        )
        self.load.start()
        self.addCleanup(self.load.stop)
        self.interrupt = patch.object(Mac, "interrupt", lambda *a: None)
        self.interrupt.start()
        self.addCleanup(self.interrupt.stop)
        self.d = BackgroundDesktop(visual=False)

    def select(self):
        self.d.execute(parse("app Quarry"), Frame(""))
        return self.d.observe()

    def test_no_selection_no_fallback_to_user_desktop(self):
        for how in ("auto", "image", "inventory", "find"):
            self.assertIsNone(self.d.observe(how).target)
        self.assertFalse(any(k.get("method") == "scan" for op, k in self.server.calls))
        with self.assertRaises(Blocked):
            self.d.execute(parse("app Unknown"), Frame(""))
        self.assertFalse(any(op == "launch" for op, k in self.server.calls))

    def test_title_list_has_no_input_target_even_after_private_field_selection(self):
        f = self.select()
        self.d.execute(parse("focus 1"), f)
        _, mode = self.d.execute(parse("list Quarry"), self.d.observe())
        titles = self.d.observe(mode)
        self.assertIsNone(titles.target)
        self.assertFalse(titles.focus)
        self.assertEqual(titles.source, "list")
        self.assertIn("W14", titles.summary)
        self.assertIn("raise WID", titles.summary)
        self.assertNotIn("Use see", titles.summary)
        with self.assertRaises(Blocked):
            self.d.execute(parse("type Misplaced"), titles)
        self.assertFalse(self.server.writes())
        self.d.execute(parse("raise W14"), titles)
        self.assertEqual(self.d.observe().target.win, 14)
        self.assertEqual(self.server.foreground, 118)

    def test_listing_alone_never_selects_a_window(self):
        _, mode = self.d.execute(parse("list Quarry"), self.d.inventory())
        titles = self.d.observe(mode)
        self.assertIsNone(self.d.m.slot)
        self.assertIsNone(titles.target)
        self.assertFalse(any(kw.get("method") == "scan" for _, kw in self.server.calls))
        self.assertFalse(self.server.writes())

    def test_named_app_with_several_windows_returns_choices_but_does_not_choose(self):
        from background import NoUniqueWindow

        one = dict(
            win=71,
            title="North",
            minimized=False,
            focused=False,
            sheets=False,
            edited=False,
        )
        two = dict(one, win=14, title="South")
        native = self.server.native

        def windows(_, op, **kw):
            if op == "windows":
                return [one, two]
            if kw.get("method") == "select" and not kw.get("win"):
                raise Blocked("Several available windows")
            return native(op, **kw)

        with patch.object(Mac, "__call__", windows):
            with self.assertRaises(NoUniqueWindow):
                self.d.m.activate("Quarry")
            _, mode = self.d.execute(parse("app Quarry"), self.d.inventory())
            listing = self.d.observe(mode)
            self.assertIn("W71", listing.summary)
            self.assertIn("South", listing.summary)
            self.assertIsNone(listing.target)
            self.assertIsNone(self.d.m.slot)
            self.assertEqual(self.server.writes(), [])
            self.d.execute(parse("raise W14"), listing)
            self.assertEqual(self.d.observe().target.win, 14)
            self.assertEqual(self.server.foreground, 118)

    def test_failed_single_window_selection_retains_actual_error(self):
        with patch.object(self.d.m, "select", side_effect=Blocked("Hidden window")):
            with self.assertRaisesRegex(Blocked, "Hidden window"):
                self.d.execute(parse("app Quarry"), self.d.inventory())
        self.assertIsNone(self.d.m.slot)

    def test_native_dispatch_does_not_post_keys_or_use_clipboard(self):
        f = self.select()
        for op in (
            "key",
            "clipboard",
            "point",
            "tap",
            "gesture",
            "launch",
            "minimize",
            "close",
            "raise",
            "menu",
            "activate",
        ):
            with self.assertRaises(FocusRequired):
                f.target.call(op)
        for cmd in (
            "key cmd+v",
            "menu File",
            "press 74",
            "copy 1",
            "click 150 440",
            "tap 2",
            "drag 100 100 200 200",
            "type abc",
        ):
            with self.assertRaises(Blocked):
                self.d.execute(parse(cmd), f)
        self.assertEqual(self.server.writes(), [])
        self.assertNotIn("clipboard", [op for op, k in self.server.calls])

    def test_semantic_press_and_replacement(self):
        f = self.select()
        self.d.execute(parse("set 1 Updated"), f)
        self.assertEqual(self.server.value, "Updated")
        self.d.execute(parse("press 2"), self.d.observe())
        self.assertEqual(self.server.writes(), ["set", "press"])
        self.assertTrue(all(not k.get("pointer") for _, k in self.server.calls))
        self.assertEqual(self.server.foreground, 118)

    def test_stop_when_human_enters_app(self):
        f = self.select()
        self.server.foreground = 11
        with self.assertRaises(FocusRequired):
            self.d.execute(parse("set 1 Value"), f)
        self.assertEqual(self.server.writes(), [])
        self.assertEqual(self.server.value, "")

    def test_background_indicator_is_bound_to_the_private_slot(self):
        events = []
        a = Agent(
            Config(background=True, guidance=True, visual=False),
            desktop=self.d,
            models=Replies("app Quarry", "press 2", "ask Which one?"),
            emit=events.append,
        )
        a.run("Browse")
        points = [e for e in events if e["event"] == "aim"]
        self.assertEqual(len(points), 1)
        self.assertEqual(
            points[0]["window"], {"pid": 11, "number": 2012, "box": (50, 50, 610, 436)}
        )
        self.assertEqual(points[0]["point"], (115.5, 158.5))
        self.assertFalse(any(e["event"] == "aim" for e in a.timeline))
        self.assertEqual(self.server.foreground, 118)

    def test_app_activates_itself_after_press(self):
        self.server.takeover = True
        a = Agent(
            Config(background=True, visual=False),
            desktop=self.d,
            models=Replies("app Quarry", "press 2", "press 2"),
        )
        answer, m = a.run("Browse")
        self.assertEqual(m["reason"], "focus_required")
        self.assertTrue(a.continuation.interrupted)
        self.assertEqual(self.server.writes(), ["press"])

    def test_resume_finds_new_handle_only_for_original_window(self):
        f = self.select()
        previous = f.target.win
        slot = self.d.close(f)
        self.assertEqual(slot, (11, 2012))
        self.assertTrue(self.d.reconnect(*slot))
        self.assertNotEqual(self.d.observe().target.win, previous)
        self.assertFalse(self.d.reconnect(11, 2011))
        self.assertIsNone(self.d.observe().target)

    def test_selection_is_local_and_utf16_correct(self):
        self.server.value = "😀 old."
        self.server.selection = [3, 3]
        f = self.select()
        self.d.execute(parse("focus 1"), f)
        t = self.d.observe()
        self.assertTrue(t.focus["tag"])
        self.d.execute(parse("type new"), t)
        self.assertEqual(self.server.value, "😀 new.")
        self.assertEqual(self.server.writes(), ["write"])
        self.assertEqual(self.server.foreground, 118)

    def test_caret_change_or_failed_readback_halts(self):
        f = self.select()
        self.d.execute(parse("focus 1"), f)
        t = self.d.observe()
        self.server.selection = [1, 0]
        with self.assertRaisesRegex(Blocked, "caret changed"):
            self.d.execute(parse("type Test"), t)
        self.assertFalse(self.server.writes())
        self.server.selection = [0, 0]
        self.server.ignore = True
        with self.assertRaisesRegex(Blocked, "unconfirmed"):
            self.d.execute(parse("type Test"), t)
        self.assertEqual(self.server.writes(), ["write"])
