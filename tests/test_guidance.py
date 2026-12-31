"""Offline contract and behavioral tests. No credentials, screenshots or input."""

import json
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config
from cli import Bridge
from desktop import Frame
from feedback import Scene, Trail, annotation, decode, planned, question, rect
from mac import Blocked
from protocol import ALTERNATIVES, parse, parse_batch
from test_controller import Replies
from test_conversation import Driver


class Window:
    pid, win, query = 14, 47, ""

    def __init__(self, productive=False):
        self.progress = 0
        self.events = []
        self.sent = []
        self.closed = False
        self.productive = productive

    def call(self, op):
        assert op == "windowNumber"
        return {"number": 111}

    def m(self, *a, **k):
        return {"current": True, "win": self.win}

    def observe(self, *a):
        rows = {
            k: dict(id=k, name=name, role="AXButton", box=[-40, 180 + i * 32, 110, 30])
            for i, (k, name) in enumerate(
                ((2, "Next page"), (6, "More"), (9, "Open tray"))
            )
        }
        return Frame(
            "Page " + str(self.progress),
            target=self,
            app="Synthetic",
            box=[-110, 150, 390, 200],
            rows=rows,
            evidence="Page " + str(self.progress),
        )

    def execute(self, cmd, frame):
        self.sent.append(str(cmd))
        if self.productive or cmd.arg == "9":
            self.progress += 1
        return "Dispatched via AXPress", "auto"

    def emit(self, item):
        self.events.append(item)
        return item["event"] == "callout"

    def close(self):
        self.closed = True


def fixture(*predictions, window=None, emit=None, **overrides):
    win = window or Window()
    config = Config(guidance=True, visual=False, **overrides)
    a = Agent(config, models=Replies(*predictions), desktop=win, emit=emit or win.emit)
    msg, m = a.run("Show the next page")
    return win, a, msg, m


class Markers(unittest.TestCase):
    def setUp(self):
        self.f = Window().observe()

    def test_bad_bounds(self):
        for b in (
            [1, 2, 3, 0],
            [1, False, 7, 2],
            [0, 0, float("inf"), 1],
            [0, 0, 1],
            [1, 2, 10**900, 1],
        ):
            self.assertIsNone(rect(b))

    def test_wrong_or_missing_target(self):
        for s in (
            "point 3 Absent",
            "point 2,10 Some missing",
            "point @123,456 No image",
        ):
            with self.assertRaises(Blocked):
                annotation(self.f, parse(s), 111)
        for opts in (
            dict(source="menus"),
            dict(box=[300, 100, 1, 1]),
            dict(target=None),
        ):
            with self.assertRaises(Blocked):
                annotation(replace(self.f, **opts), parse("point 2 A"), 111)
        with self.assertRaises(Blocked):
            annotation(self.f, parse("point 2 Hi"), 0)

    def test_only_bounded_references(self):
        for s in (
            "point 1",
            "point @1001,23 X",
            "point @-21,8 Y",
            "point @1,2,3 X",
            "point 1,9, Z",
            "point 0 A",
        ):
            with self.assertRaises(Blocked, msg=s):
                parse_batch(s)
        self.assertEqual(parse_batch("point 1 A\nkey return"), [parse("point 1 A")])

    def test_duplicate_marker_is_not_redispatched_and_final_answer_still_audited(self):
        w, a, msg, m = fixture(
            "point 2 Here", "point 2 Here again\ndone Marked", "PASS"
        )
        self.assertTrue(m["verified"])
        self.assertEqual(m["calls"], 3)
        self.assertEqual(sum(e["event"] == "callout" for e in w.events), 1)
        self.assertEqual(w.sent, [])
        w, a, msg, m = fixture(
            "point 2 Here\ndone Marked", "ask Need a detail", emit=lambda _: False
        )
        self.assertFalse(m["verified"])
        self.assertEqual(msg, "Need a detail")

    def test_convert_normalized_to_external_screen(self):
        f = replace(self.f, image=b"jpeg")
        a = annotation(f, parse("point @500,250 Location"), 111)
        self.assertEqual(a["point"], (85, 200))
        a = annotation(f, parse("point @750,500,250,250 Location"), 111)
        self.assertEqual(a["region"], (-12.5, 200, 195, 50))

    def test_geometry_does_not_mark_intervening_row(self):
        separated = annotation(self.f, parse("point 2,9 Two"), 111)
        self.assertEqual(len(separated["regions"]), 2)
        together = annotation(self.f, parse("point 2,6,9 Three"), 111)
        self.assertEqual(together["regions"], [(-40, 180, 110, 94)])
        self.assertEqual(together["pid"], 14)

    def test_chat_can_mark_disjoint_groups_without_accepting_freeform_commands(self):
        w, a, _, _ = fixture("press 2", "ask Need more")
        prev = replace(a.continuation, window=(14, 111))
        for ids in ([2, 9], [9, "6", 2], ["9", "6"], [2, 2]):
            _, mark = decode(json.dumps({"answer": "Matches", "mark": ids}), prev)
            cmd = parse("point " + ",".join(map(str, ids)) + " Matches")
            self.assertEqual(mark, annotation(self.f, cmd, 111))
        for invalid in (
            [],
            [2, 3],
            [2, False],
            [6, "last"],
            [9, "press 2"],
            [2] * 13,
            [[2, 9]],
            [{"x": 42}],
        ):
            _, mark = decode(json.dumps({"answer": "1", "mark": invalid}), prev)
            self.assertIsNone(mark)
        self.assertEqual(w.sent, ["press 2"])

    def test_readback_only_reports_method_in_private_trail(self):
        for method in ("keystrokes", "paste", "AXSelectedText", "AXValue"):
            t = Trail()
            t.start(self.f, parse("type private-value"))
            t.complete(
                True,
                f"Confirmed 13 characters in private-value via {method} (field readback only)",
            )
            self.assertEqual(t.pending()[-1].detail, method)
            self.assertNotIn("private-value", t.pending()[-1].line())

    def test_copied_diagnostics_omit_free_text_and_cross_turn_identity(self):
        trail = Trail()
        for cmd, msg in (
            ("press 2", "Dispatched via AXPress"),
            ("press 2", "Failed: private text Point hits another app"),
            ("click 230 591", "Failed: private text"),
            ("type private text", "Confirmed via keystrokes"),
        ):
            step = trail.start(self.f, parse(cmd))
            trail.complete(not msg.startswith("Failed"), msg)
            trail.observe(True)
            self.assertNotIn(step.method, json.dumps(trail.diagnostics()))
        rows = trail.diagnostics()
        self.assertEqual([r["op"] for r in rows], ["press", "press", "click", "type"])
        self.assertEqual([r.get("path") for r in rows], [1, 1, 2, None])
        self.assertEqual(rows[1]["attempt"], 2)
        self.assertEqual(rows[1]["issue"], "hit_test")
        self.assertEqual(rows[2]["issue"], "other")
        self.assertEqual(rows[3]["via"], "keystrokes")
        for text in ("private", "Next page", "230", "591", "Synthetic", "Dispatched"):
            self.assertNotIn(text, json.dumps(rows))
        resumed = Trail(trail.pending())
        self.assertEqual(resumed.diagnostics(), [])
        resumed.start(self.f, parse("press 2"))
        self.assertEqual(len(resumed.diagnostics()), 1)
        self.assertEqual(resumed.diagnostics()[0]["attempt"], 1)

    def test_annotation_requires_ack_and_never_dispatches_input(self):
        win, a, msg, m = fixture("point 2 Here", "done Found it", "PASS")
        self.assertEqual((win.sent, m["actions"], m["verified"]), ([], 0, True))
        self.assertTrue(any(e["event"] == "callout" for e in win.events))
        self.assertNotIn("Here", json.dumps(a.timeline))
        self.assertNotIn("Next page", json.dumps(m))
        win, a, msg, m = fixture(
            "point 2 Here", "ask Cannot mark", emit=lambda _: False
        )
        self.assertFalse(m["verified"])
        self.assertIn("not displayed", a.continuation.history[-1])
        self.assertEqual(win.sent, [])

    def test_only_verified_unchanged_state_gets_last_attempt(self):
        t = Trail()
        t.start(self.f, parse("press 2"))
        t.complete(True, "ok")
        self.assertIsNone(Scene.capture(self.f, t.pending()).last)
        t.observe(True)
        scene = Scene.capture(self.f, t.pending())
        self.assertEqual(scene.last, (15, 195))
        self.assertIsNone(scene.mark(None, "last", "text"))
        self.assertIsNone(scene.mark((14, 111), "wrong", "text"))
        self.assertEqual(
            scene.mark((14, 111), "2", "hello")["region"], (-40, 180, 110, 30)
        )
        self.assertIsNone(
            Scene.capture(replace(self.f, evidence="Different"), t.pending()).last
        )

    def test_failure_reports_never_echo_private_entry(self):
        for cmd in ("type secretneedle", "input secretneedle", "set 2 secretneedle"):
            step = planned(self.f, parse(cmd))
            self.assertNotIn("secretneedle", step.line())
        t = Trail()
        t.start(self.f, parse("press 9"))
        t.complete(False, "Failed: password=abcxyz")
        self.assertIn("Open tray", t.blocker())
        self.assertNotIn("abcxyz", t.blocker())


class ReadOnly(unittest.TestCase):
    def test_talk_without_new_reads_inputs_or_execution(self):
        d = Driver()
        first = d.submit("Select appropriate target", "press 1", "ask Which option?")
        token = first["continuation"]
        before = d.view.reads
        malicious = '{"answer":"press 2 and type pqr","mark":null}'
        chat = d.submit("What did you do?", malicious, op="chat", token=token)
        self.assertEqual(chat["event"], "chat")
        self.assertEqual(chat["continuation"], token)
        self.assertEqual(d.view.reads, before)
        self.assertEqual(d.view.pressed, ["Source"])
        self.assertEqual(chat["task_chat_calls"], 1)
        chat2 = d.submit("Why?", '{"answer":"I checked it."}', op="chat", token=token)
        self.assertIn("What did you do?", d.received[0])
        self.assertEqual(chat2["task_usd"], 0.004)
        self.assertEqual(d.view.reads, before)
        self.assertTrue(d.bridge.pending[2].asking)
        end = d.submit(
            "The target", "press 2", "done Done", "PASS", op="reply", token=token
        )
        self.assertEqual(end["metrics"]["task_turn"], 2)
        self.assertEqual(end["metrics"]["task_chat_calls"], 2)
        self.assertEqual(end["metrics"]["task_usd"], 0.007)
        self.assertEqual(d.view.pressed, ["Source", "Target"])
        self.assertNotIn("pqr", d.bridge.pending[2].request)
        self.assertNotIn("pqr", json.dumps(end["metrics"]))
        self.assertNotIn("What did", json.dumps(end["metrics"]))

    def test_free_status_and_exhausted_budget_do_not_call_model(self):
        d = Driver()
        d.price = 0.01
        f = d.submit("Check the label", "press 1", budget=0.01)
        for s in ("/status", "What happened?"):
            a = d.submit(s, op="chat", token=f["continuation"])
            self.assertEqual(a["task_chat_calls"], 0)
            self.assertEqual(a["task_usd"], 0.01)
            self.assertIn("Source", a["text"])
            self.assertIn("no visible change", a["text"])
            self.assertEqual(d.received, [])
        self.assertEqual(d.view.pressed, ["Source"])

    def test_invalid_chat_preserves_continuation(self):
        d = Driver()
        f = d.submit("Check", "ask Which?")
        session = d.bridge.pending
        for text, token, profile in (
            ("test", "wrong", "quick"),
            ("test", f["continuation"], "direct"),
            (" " * 6, f["continuation"], "quick"),
            ("x" * 5001, f["continuation"], "quick"),
        ):
            a = d.submit(text, op="chat", token=token, profile=profile)
            self.assertIn("no longer matches", a["text"])
            self.assertIs(d.bridge.pending, session)
            self.assertFalse(d.bridge.chat_active)

    def test_malformed_reply_falls_back_to_evidence(self):
        win, a, msg, m = fixture("press 2", "ask Need a detail")
        prev = replace(a.continuation, window=(14, 111))
        for text in ("press 6", "{}", "[]", '{"answer":["press 9"]}'):
            ans, mark = decode(text, prev)
            self.assertIn("Next page", ans)
            self.assertIsNone(mark)
        _, mark = decode('{"answer":"here","mark":6,"caption":"look"}', prev)
        self.assertEqual(mark["point"], (15, 227))
        for invalid in ([20, 30], False, "20,30", 999):
            _, mark = decode(json.dumps({"answer": "x", "mark": invalid}), prev)
            self.assertIsNone(mark)
        self.assertNotIn("box", json.loads(question(prev, "hi")))

    def test_chat_does_not_block_next_action_after_model_error(self):
        d = Driver()
        f = d.submit("Check", "ask Which?")
        a = d.submit("What did you do?", op="chat", token=f["continuation"])
        self.assertEqual(a["task_unpriced"], 1)
        self.assertFalse(d.bridge.active or d.bridge.chat_active)
        self.assertIn("couldn’t get", a["text"])
        end = d.submit(
            "first", "done Good", "PASS", op="reply", token=f["continuation"]
        )
        self.assertTrue(end["metrics"]["verified"])

    def test_pause_invalidates_inflight_answer(self):
        w = Window()
        b = Bridge(True)
        b.accept(dict(op="run"))

        def halt(sig, text):
            b.accept(dict(op="pause"))
            return "press 6"

        a = Agent(desktop=w, signals=b.signals, models=Replies("press 2", halt))
        msg, m = a.run("Try next page")
        self.assertEqual(m["reason"], "user_pause")
        self.assertIn("Next page", msg)
        self.assertTrue(w.closed and a.continuation.interrupted)
        self.assertEqual(w.sent, ["press 2"])

    def test_pause_before_dispatch_has_no_phantom_attempt(self):
        w = Window()

        def pause(e):
            if e["event"] == "aim":
                a.sig.pause()

        a = Agent(desktop=w, emit=pause, models=Replies("press 2"))
        a.sig.pause_as_turn = True
        _, m = a.run("Locate the next page")
        self.assertEqual(m["reason"], "user_pause")
        self.assertEqual(w.sent, [])
        self.assertFalse(a.continuation.trail)

    def test_pause_in_edit_preserves_tentative_method_without_stale_coordinates(self):
        from test_approach import Desk, Stub

        for before_return in (False, True):

            class Abrupt(Desk):
                def execute(self, c, f):
                    result = super().execute(c, f)
                    a.sig.pause()
                    if before_return:
                        a.sig.check()
                    return result

            d = Abrupt()
            a = Agent(desktop=d, models=Stub("type private-value", "OK"))
            a.sig.pause_as_turn = True
            _, m = a.run("Enter the reference once")
            self.assertEqual(m["reason"], "user_pause")
            self.assertEqual(d.inputs, ["private-value"])
            prev = a.continuation
            self.assertTrue(
                json.loads(question(prev, "Which step?"))["view_may_predate_action"]
            )
            self.assertFalse(prev.scene.items)
            self.assertEqual(len(prev.attempts), 1)
            self.assertNotIn("private-value", prev.trail[-1].line())
            model = Stub("type private-value", "ask Check the reference?")
            b = Agent(desktop=d, models=model)
            b.run("continue", previous=prev)
            self.assertIn("Interrupted before observing", model.log[0][1])
            self.assertIn("same text was already attempted", model.log[1][1])
            self.assertEqual(d.inputs, ["private-value"])


class Navigation(unittest.TestCase):
    def test_independent_unobserved_changes_do_not_force_a_new_route(self):
        w, a, msg, m = fixture("press 2", "press 6", "press 9", "done Changed", "PASS")
        self.assertEqual(w.sent, ["press 2", "press 6", "press 9"])
        self.assertEqual(m["recent_turns"][0]["navigation_changes"], 0)
        self.assertEqual(
            m["recent_turns"][0]["recent_inputs"][1]["compared"], "controls only"
        )
        self.assertTrue(m["verified"])

    def test_cycle_review_prefers_a_different_route_from_the_same_screen(self):
        class Switcher(Window):
            def execute(self, cmd, frame):
                self.sent.append(str(cmd))
                self.progress = 2 if cmd.arg == "9" else 1 - self.progress
                return "Dispatched via AXPress", "auto"

        w = Switcher()
        w, a, msg, m = fixture(
            "press 2",
            "press 6",
            "press 2",
            "press 6",
            "press 2\npress 9",
            "done Changed",
            "PASS",
            window=w,
        )
        self.assertEqual(
            w.sent, ["press 2", "press 6", "press 2", "press 6", "press 9"]
        )
        self.assertEqual(m["recent_turns"][0]["navigation_changes"], 1)
        self.assertTrue(m["verified"])

    def test_stall_describes_what_was_actually_observed(self):
        w, a, msg, m = fixture("press 2", "press 2", "press 2", "press 2")
        self.assertIn("controls", msg)
        self.assertIn("compare images", msg)
        self.assertFalse(m["images"])

    def test_an_accessibility_press_and_verified_pointer_are_distinct_routes(self):
        from desktop import Desktop
        from safety import Boundary, intent_check
        from unittest.mock import Mock

        f = Window().observe()
        c = parse("tap 2")
        self.assertEqual(planned(f, c).point, (15, 195))
        driver = Mock()
        f.target = Mock()
        f.target.call.return_value = {"via": "Quartz"}
        reply, _ = Desktop.execute(driver, c, f)
        self.assertIn("via Quartz", reply)
        f.target.call.assert_called_once_with("tap", id=2, box=f.rows[2]["box"])
        with self.assertRaises(Blocked):
            Desktop.execute(driver, parse("tap 47"), f)
        f.rows[2]["disabled"] = True
        with self.assertRaises(Blocked):
            Desktop.execute(driver, c, f)
        self.assertEqual(f.target.call.call_count, 1)
        f.rows[2]["name"] = "Delete"
        with self.assertRaises(Boundary):
            intent_check(c, f, "Find the control")
        for bad in ("tap abc", "tap 2 3", "tap 340,530", "tap 1; echo hi"):
            with self.assertRaises(Blocked):
                parse(bad)

    def test_alternatives_consider_the_delivered_method(self):
        f = Window().observe()
        for via, duplicate in (
            ("AXPress", False),
            ("Quartz", True),
            ("WindowClick", True),
        ):
            trail = Trail()
            trail.start(f, parse("press 2"))
            trail.complete(True, "Dispatched via " + via)
            trail.observe(True)
            self.assertEqual(trail.repeat(f, parse("tap 2")), duplicate)
            self.assertEqual(trail.repeat(f, parse("click 320 225")), duplicate)
            self.assertFalse(trail.repeat(f, parse("tap 6")))

    def test_never_repeat_a_stall_or_batch_unrelated_alternatives(self):
        win, a, msg, m = fixture(
            "press 2", "press 2", "press 2\npress 9\npress 6", "done Next page", "PASS"
        )
        self.assertTrue(m["verified"])
        self.assertEqual(win.sent, ["press 2", "press 2", "press 9"])
        self.assertEqual(m["recent_turns"][-1]["navigation_changes"], 1)
        self.assertEqual(a.continuation.trail[0].detail, "AXPress")

    def test_no_new_option_gives_an_actionable_explanation(self):
        win, a, msg, m = fixture("press 2", "press 2", "press 2\npress 43", "press 2")
        self.assertEqual(m["reason"], "no_alternative")
        self.assertIn("Next page", msg)
        self.assertIn("2 times", msg)
        self.assertEqual(win.sent, ["press 2", "press 2"])
        for reply in ("", "continue", "/resume", "Resume"):
            observed = []

            class Review(Replies):
                def request(self, route, system, *args):
                    observed.append(system)
                    return super().request(route, system, *args)

            w = Window()
            again = Agent(desktop=w, models=Review("press 9", "done Good", "PASS"))
            again.run(reply, previous=a.continuation)
            self.assertEqual(observed[0], ALTERNATIVES)
            self.assertEqual(w.sent, ["press 9"])
            self.assertEqual(again.goal, a.continuation.request)

    def test_successful_repetition_is_preserved(self):
        w, a, msg, m = fixture(
            "press 2", "press 2", "press 2", "done Good", "PASS", window=Window(True)
        )
        self.assertTrue(m["verified"])
        self.assertEqual(w.sent, ["press 2"] * 3)
        self.assertEqual(m["recent_turns"][-1]["navigation_changes"], 0)

    def test_nearby_point_is_same_path_but_other_window_is_new(self):
        w = Window()
        f = w.observe()
        t = Trail()
        t.start(f, parse("click 300 210"))
        t.complete(True, "via Quartz")
        t.observe(True)
        self.assertTrue(t.repeat(f, parse("click 307 213")))
        self.assertFalse(t.repeat(f, parse("click 605 230")))
        self.assertFalse(t.repeat(f, parse("press 2")))
        w.win = 78
        self.assertFalse(t.repeat(f, parse("click 300 210")))
