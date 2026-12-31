"""Behavior-level controller tests. No credentials, Mac input, or actual API calls."""

import contextlib
import io
import json
import pathlib
import sys
import threading
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config, Models, Signals
from cli import Bridge
from desktop import Frame
from inference import Client
from mac import Blocked
from metrics import build_id
from protocol import parse_batch

secret = "needle-private-string"


class Desk:
    query = ""
    pid = 37

    def __init__(self):
        self.actions = []
        self.views = 0
        self.closed = False

    def observe(self, *args):
        self.views += 1
        return Frame("private screen " + secret + " #" + str(self.views), app="secret-app")

    def close(self):
        self.closed = True

    def m(self, kind, **options):
        return {"current": True, "win": 1}

    def execute(self, c, f):
        self.actions.append(str(c))
        return "dispatched", "auto"


class Replies:
    def __init__(self, *answers, price=0.00001):
        self.answers = iter(answers)
        self.price = price

    def request(self, route, system, text, image, limit, signals):
        item = next(self.answers)
        if callable(item):
            item = item(signals, text)
        return item, dict(usd=self.price, route=route, ms=30, input=20, output=2)


class Actions(unittest.TestCase):
    def test_stop_inflight_discards_unexecuted_action(self):
        def do_stop(signals, text):
            signals.stop_now()
            return "app secret-app"

        d = Desk()
        ans, m = Agent(desktop=d, models=Replies(do_stop)).run(secret)
        self.assertEqual(m["status"], "stopped")
        self.assertEqual(d.actions, [])
        self.assertTrue(d.closed)

    def test_steer_overrules_old_inference(self):
        def change(signals, text):
            signals.pause()
            signals.resume("use the new goal")
            return "app stale"

        def changed(signals, text):
            self.assertIn("use the new goal", text)
            self.assertIn("#2", text)
            return "app NewApp"

        d = Desk()
        ans, m = Agent(desktop=d, models=Replies(change, changed, "done correct", "PASS")).run(
            "use old goal"
        )
        self.assertEqual(d.actions, ["app NewApp"])
        self.assertTrue(m["verified"])
        self.assertEqual(m["steering_updates"], 1)

    def test_stop_cancels_pending_model(self):
        started = threading.Event()
        allowed = threading.Event()
        returned = threading.Event()

        class Slow:
            def ask(self, *a, **kw):
                started.set()
                allowed.wait(2)
                returned.set()
                return "app wrong", {"route": "mock", "usd": 0.01}

            def close(self):
                pass

        models = Models()
        models.clients["ds"] = Slow()
        d = Desk()
        sig = Signals()
        output = []
        thread = threading.Thread(
            target=lambda: output.append(Agent(desktop=d, models=models, signals=sig).run(secret))
        )
        thread.start()
        try:
            self.assertTrue(started.wait(1))
            sig.stop_now()
            thread.join(0.8)
            self.assertFalse(thread.is_alive())
            self.assertFalse(returned.is_set())
            self.assertEqual(output[0][1]["status"], "stopped")
            self.assertGreater(output[0][1]["unpriced"], 0)
        finally:
            allowed.set()
            thread.join(1)
        self.assertTrue(returned.wait(1))
        self.assertEqual(d.actions, [])

    def test_pause_then_resume_never_reuses_predicted_command(self):
        d = Desk()
        sig = Signals()

        def pause(signals, text):
            signals.pause()
            threading.Timer(0.09, signals.resume).start()
            return "app stale"

        a = Agent(
            signals=sig, desktop=d, models=Replies(pause, "app fresh", "done checked", "PASS")
        )
        ans, m = a.run(secret)
        self.assertEqual(m["steering_updates"], 0)
        self.assertEqual(d.actions, ["app fresh"])

    def test_budget_and_output_privacy(self):
        d = Desk()
        a = Agent(Config(budget=0.001), desktop=d, models=Replies("app " + secret, price=0.001))
        _, m = a.run(secret)
        self.assertEqual(m["reason"], "budget")
        self.assertEqual(m["calls"], 1)
        self.assertEqual(m["usd"], 0.001)
        self.assertFalse(m["verified"])
        self.assertEqual(m["build"], build_id())
        for s in (json.dumps(a.timeline), json.dumps(m)):
            self.assertNotIn(secret, s)
            self.assertNotIn("secret-app", s)

    def test_no_success_without_pass(self):
        d = Desk()
        r = Replies(
            "done answer", "PASS except one unresolved edit", "help no access", "help no access"
        )
        _, m = Agent(desktop=d, models=r).run(secret)
        self.assertFalse(m["verified"])

    def test_edit_check_cannot_bypass_controls(self):
        d = Desk()
        r = Replies("type unsafe", "key cmd+shift+q")
        _, m = Agent(desktop=d, models=r).run(secret)
        self.assertEqual(d.actions, [])
        self.assertEqual(m["reason"], "scope")

    def test_batch_stops_at_transition(self):
        self.assertEqual(
            [str(c) for c in parse_batch("set 2 Alpha\nset 3 Beta\npress 8")],
            ["set 2 Alpha", "set 3 Beta"],
        )
        self.assertEqual([str(c) for c in parse_batch("set 2 Alpha\nset 2 Beta")], ["set 2 Alpha"])
        for invalid in ["scroll left 4 1011 2", "press 2\nrun shell", 'type "\\u0000"']:
            with self.assertRaises(Blocked):
                parse_batch(invalid)

    def test_panel_pipe_is_json_only(self):
        out = io.StringIO()
        bridge = Bridge(True)
        with contextlib.redirect_stdout(out):
            bridge.send("finished", text="a\nb", metrics={"actions": 1})
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertEqual(json.loads(out.getvalue())["text"], "a\nb")


class Stream:
    status = 200

    def __init__(self, *chunks):
        self.chunks = chunks

    def request(self, *args):
        pass

    def getresponse(self):
        return self

    def __iter__(self):
        for c in self.chunks:
            yield b"data: " + json.dumps(c).encode() + b"\n"

    def close(self):
        pass


def ask(route, *chunks):
    client = Client(route)
    client.token = "test"
    client.conn = Stream(*chunks)
    return client.ask("test", "test")


class Streaming(unittest.TestCase):
    def test_incomplete_command_never_reaches_executor(self):
        for reason in (None, "length", "content_filter", "error"):
            msg, m = ask(
                "ds",
                dict(
                    choices=[dict(delta={"content": "key return"}, finish_reason=reason)],
                    usage={"cost": 0.0001},
                ),
            )
            self.assertEqual(msg, "")
            self.assertIs(m["complete"], False)
            self.assertEqual(m["usd"], 0.0001)

    def test_usage_trailer(self):
        msg, m = ask(
            "ds",
            {"choices": [{"delta": {"content": "app Window"}, "finish_reason": "stop"}]},
            {
                "choices": [],
                "usage": {"cost": 0.00015, "prompt_tokens": 264, "completion_tokens": 3},
            },
        )
        self.assertEqual(msg, "app Window")
        self.assertTrue(m["complete"])
        self.assertEqual(m["usd"], 0.00015)

    def test_only_final_output_item_can_act(self):
        records = []
        for i, phase, text in [(0, "commentary", "type X"), (1, "final_answer", "see")]:
            records.extend(
                [
                    dict(type="response.output_item.added", output_index=i, item=dict(phase=phase)),
                    dict(type="response.output_text.delta", output_index=i, delta=text),
                ]
            )
        msg, m = ask("openai:terra", *records)
        self.assertEqual(msg, "")
        self.assertFalse(m["complete"])
        msg, m = ask(
            "openai:terra",
            *records,
            dict(
                type="response.completed",
                response=dict(status="completed", usage=dict(input_tokens=500, output_tokens=4)),
            ),
        )
        self.assertEqual(msg, "see")
        self.assertAlmostEqual(m["usd"], 0.00052)

    def test_commentary_only(self):
        msg, m = ask(
            "openai:terra",
            dict(type="response.output_item.added", output_index=1, item=dict(phase="commentary")),
            dict(type="response.output_text.delta", output_index=1, delta="key return"),
            dict(type="response.completed", response=dict(status="completed")),
        )
        self.assertEqual(msg, "")
        self.assertFalse(m["complete"])


if __name__ == "__main__":
    unittest.main()
