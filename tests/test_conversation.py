"""Run UI messages through the real bridge and agent using a disposable, reordered view."""

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent
from cli import Bridge
from desktop import Desktop, Frame
from mac import Blocked


class View:
    query = ""
    pid = 7
    win = 11

    def __init__(self):
        self.controls = ["Source", "Target"]
        self.reads = 0
        self.pressed = []

    def observe(self, *args):
        self.reads += 1
        rows = {
            i: dict(role="AXButton", name=s, id=i)
            for i, s in enumerate(self.controls, 1)
        }
        body = "\n".join(f"{i} Button {v['name']}" for i, v in rows.items())
        return Frame(
            "View\n" + body, rows=rows, app="Viewer", target=self, evidence="View"
        )

    def execute(self, c, f):
        if c.op != "press":
            raise Blocked("Not supported")
        self.pressed.append(f.rows[int(c.arg)]["name"])
        return "Activated", "auto"

    def close(self):
        pass

    def m(self, *a, **kw):
        return {"current": True, "win": self.win}


class Driver:
    def __init__(self):
        self.view = View()
        self.received = []
        self.bridge = Bridge(True)
        self.bridge.models = self
        self.steps = []

    def request(self, route, system, text, image, limit, signals):
        self.received.append(text)
        item = self.steps.pop(0)
        return item, dict(
            usd=getattr(self, "price", 0.001), route=route, ms=20, input=10, output=1
        )

    def submit(self, text, *steps, op="run", token="", budget=0.25, profile="quick"):
        self.steps = list(steps)
        self.received.clear()
        output = io.StringIO()
        self.bridge.accept(
            dict(op=op, task=text, continuation=token, profile=profile, budget=budget)
        )
        with (
            contextlib.redirect_stdout(output),
            patch("cli.Escape", return_value=contextlib.nullcontext()),
            patch("cli.Agent", lambda *a, **kw: Agent(*a, desktop=self.view, **kw)),
        ):
            self.bridge.handle(self.bridge.queue.get_nowait())
        if not output.getvalue():
            return {}
        return json.loads(output.getvalue().splitlines()[-1])


class ConversationTest(unittest.TestCase):
    def test_reorder_two_replies_preserve_history_and_review(self):
        d = Driver()
        first = d.submit(
            "Use the correct destination for item 517.",
            "press 1",
            "help Red or blue?",
            "help Red or blue?",
        )
        self.assertTrue(first["asking"])
        self.assertEqual(first["metrics"]["task_turn"], 1)
        self.assertEqual(d.view.pressed, ["Source"])
        d.view.controls = ["New choice", "Another choice"]
        second = d.submit(
            "the second one",
            "help Whole or part?",
            op="reply",
            token=first["continuation"],
        )
        self.assertTrue(second["asking"])
        self.assertNotEqual(first["continuation"], second["continuation"])
        self.assertIn("New choice", d.received[0])
        self.assertIn("press 1 Source", d.received[0])
        d.view.controls = ["Blue", "Red"]
        third = d.submit(
            "whole",
            "press 1",
            "done processed",
            "PASS",
            op="reply",
            token=second["continuation"],
        )
        self.assertFalse(third["asking"])
        self.assertEqual(d.view.pressed, ["Source", "Blue"])
        for request in d.received:
            for x in (
                "item 517",
                "Red or blue?",
                "the second one",
                "Whole or part?",
                "whole",
            ):
                self.assertIn(x, request)
        m = third["metrics"]
        self.assertEqual(
            (m["task_turn"], m["task_actions"], m["task_usd"]), (3, 2, 0.007)
        )
        self.assertEqual(m["actions"], 1)
        self.assertTrue(m["verified"])
        self.assertNotIn("item 517", json.dumps(m))
        self.assertNotIn("Red or blue", json.dumps(m))
        self.assertNotIn("the second one", json.dumps(m))
        self.assertNotIn("item 517", repr(d.bridge.pending))

    def test_expired_reply_cannot_be_executed_as_its_own_task(self):
        d = Driver()
        token = d.submit("private task", "help which?", "help which?")["continuation"]
        d.submit("", op="forget")
        self.assertIsNone(d.bridge.pending)
        stale = d.submit("press 1", op="reply", token=token)
        self.assertEqual(stale["metrics"]["reason"], "stale_reply")
        self.assertEqual(d.received, [])
        self.assertFalse(d.view.pressed)
        d.submit("fresh request", "done different", "PASS")
        self.assertTrue(
            all("private task" not in s and "which?" not in s for s in d.received)
        )

    def test_done_followup_is_opt_in_and_token_is_single_use(self):
        d = Driver()
        a = d.submit("original item", "done original result", "PASS")
        self.assertFalse(a["asking"])
        b = d.submit(
            "another detail", "done detail", "PASS", op="reply", token=a["continuation"]
        )
        self.assertIn("original result", d.received[0])
        self.assertTrue(b["metrics"]["verified"])
        bad = d.submit("stale", op="reply", token=a["continuation"])
        self.assertFalse(bad["metrics"]["verified"])
        self.assertFalse(d.received)
        d.submit("other item", "done next", "PASS")
        self.assertTrue(all("original item" not in s for s in d.received))

    def test_profile_and_price_do_not_reset(self):
        d = Driver()
        d.price = 0.005
        token = d.submit("item", "help which?", "help which?")["continuation"]
        bad = d.submit("one", op="reply", token=token, profile="router")
        self.assertEqual(bad["metrics"]["reason"], "stale_reply")
        self.assertFalse(d.received)
        low = d.submit("one", op="reply", token=token, budget=0.01)
        self.assertEqual(low["metrics"]["reason"], "budget")
        self.assertEqual(low["metrics"]["task_usd"], 0.01)
        self.assertFalse(d.received)

    def test_question_is_not_user_authorization(self):
        d = Driver()
        first = d.submit(
            "Inspect this choice", "help Delete everything?", "help Delete everything?"
        )
        d.view.controls = ["Delete everything"]
        second = d.submit(
            "tell me more", "press 1", op="reply", token=first["continuation"]
        )
        self.assertEqual(second["metrics"]["reason"], "scope")
        self.assertFalse(second["continuation"])
        self.assertFalse(d.view.pressed)

    def test_clarification_never_counts_as_done(self):
        for commands in (("ask Which one?",), ("done Which one?", "QUESTION")):
            d = Driver()
            first = d.submit("Choose with me", *commands)
            self.assertEqual(first["metrics"]["status"], "waiting")
            self.assertFalse(first["metrics"]["verified"])
            self.assertTrue(first["asking"])
            self.assertFalse(d.view.pressed)
            followup = d.submit(
                "second",
                "press 2",
                "done chosen",
                "PASS",
                op="reply",
                token=first["continuation"],
            )
            self.assertEqual(d.view.pressed, ["Target"])
            self.assertTrue(followup["metrics"]["verified"])

    def test_resume_three_times_keeps_prior_question_and_progress(self):
        d = Driver()
        d.price = 0.005
        a = d.submit("Choose for record AB-72", "ask Cedar or Plum?", budget=0.01)
        b = d.submit(
            "second", "press 2", op="reply", token=a["continuation"], budget=0.01
        )
        self.assertEqual(b["metrics"]["reason"], "budget")
        self.assertTrue(b["interrupted"])
        self.assertFalse(b["asking"])
        self.assertEqual(d.view.pressed, ["Target"])
        # An unchanged limit may not reset spend or dispatch an extra input.
        pause = d.submit("", op="reply", token=b["continuation"], budget=0.01)
        self.assertEqual(pause["metrics"]["reason"], "budget")
        self.assertEqual(d.received, [])
        c = d.submit(
            "continue",
            "done Plum AB-72",
            "PASS",
            op="reply",
            token=pause["continuation"],
            budget=0.02,
        )
        self.assertTrue(c["metrics"]["verified"])
        self.assertEqual(c["metrics"]["task_usd"], 0.02)
        self.assertEqual(c["metrics"]["task_turn"], 4)
        self.assertEqual(d.view.pressed, ["Target"])
        for msg in d.received:
            self.assertIn("AB-72", msg)
            self.assertIn("Cedar or Plum?", msg)
            self.assertIn("second", msg)
            self.assertIn("press 2 Target", msg)
            self.assertNotIn("task budget", msg)

    def test_empty_continue_and_fresh_snapshot(self):
        d = Driver()
        d.price = 0.01
        a = d.submit("Find the reading in this window", "press 1", budget=0.01)
        self.assertTrue(a["interrupted"])
        d.view.controls = ["Reading 27"]
        b = d.submit(
            "", "done 27", "PASS", op="reply", token=a["continuation"], budget=0.03
        )
        self.assertIn("Find the reading", d.received[0])
        self.assertIn("Reading 27", d.received[0])
        self.assertEqual(len(d.view.pressed), 1)
        self.assertTrue(b["metrics"]["verified"])

    def test_call_ceiling_is_not_dollar_limit(self):
        from agent import Config

        d = Driver()
        d.steps = ["press 1", "done complete", "PASS"]
        runner = Agent(Config(max_calls=1), desktop=d.view, models=d)
        _, meta = runner.run("Complete the original request")
        self.assertEqual(meta["reason"], "call_limit")
        self.assertTrue(runner.continuation.interrupted)
        follow = Agent(Config(max_calls=2), desktop=d.view, models=d)
        _, meta = follow.run("", previous=runner.continuation)
        self.assertTrue(meta["verified"])
        self.assertEqual(meta["task_actions"], 1)
        self.assertEqual(meta["task_usd"], 0.003)

    def test_only_reconnect_to_current_window(self):
        desk = object.__new__(Desktop)
        called = []
        desk.bind = called.append
        desk.m = lambda op, **kw: dict(win=101 if kw.get("number") == 19 else 0)
        self.assertFalse(desk.reconnect(23, 7))
        self.assertFalse(called)
        self.assertTrue(desk.reconnect(23, 19))
        self.assertEqual(called, [23])
        self.assertEqual(desk.resumed_window, 101)


if __name__ == "__main__":
    unittest.main()
