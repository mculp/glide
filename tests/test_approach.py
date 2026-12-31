"""Counterfactual behavior on fresh windows, changed labels and accepted text inputs."""

from pathlib import Path
import sys
import json
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config
from approach import Approach, compact_records
from desktop import Frame
from protocol import RECONSIDER, parse, parse_batch
from inference import direct_cost, Client


class Desk:
    pid = 31
    win = 13
    query = ""

    def __init__(self):
        self.inputs = []
        self.events = []

    def close(self):
        pass

    def info(self, *args):
        return dict(
            role="AXTextField", name="Lookup", value="Time " + str(len(self.events))
        )

    def m(self, *a, **k):
        return dict(current=True, win=self.win)

    def call(self, *a, **k):
        return {"sheet": False}

    def observe(self, *args):
        return Frame(
            "Time " + str(len(self.events)),
            target=self,
            app="View A",
            focus=self.info(),
        )

    def execute(self, c, f):
        self.events.append(c.op)
        if c.op in ("type", "input", "set"):
            self.inputs.append(c.arg)
        return "Dispatch acknowledged", "auto"


class Stub:
    def __init__(self, *items):
        self.log = []
        self.items = iter(items)

    def request(self, route, system, text, image, limit, signals):
        self.log.append((system, text))
        return next(self.items), dict(route=route, ms=2, usd=0.001, input=23, output=4)


class C(unittest.TestCase):
    def test_repeated_method_across_churn_and_budget(self):
        d = Desk()
        entry = "sensitive-placeholder-" + "a" * 93
        first = Stub("type " + entry + "\nkey return", "OK")
        a = Agent(Config(max_calls=2), desktop=d, models=first)
        _, m = a.run("Reach target")
        self.assertEqual(m["status"], "partial")
        self.assertTrue(a.continuation.attempts[-1].submitted)
        self.assertEqual(d.inputs, [entry])
        d.win = 81
        second = Stub(
            "input " + entry + "\nkey return", "app New", "done complete", "PASS"
        )
        b = Agent(desktop=d, models=second)
        _, result = b.run("continue", previous=a.continuation)
        self.assertEqual(d.inputs, [entry])
        self.assertEqual(d.events, ["type", "key", "app"])
        self.assertEqual(second.log[1][0], RECONSIDER)
        self.assertTrue(result["verified"])
        self.assertIn("Reach target", second.log[1][1])
        self.assertEqual(len(result["recent_turns"]), 2)
        self.assertEqual(result["recent_turns"][-1]["method_changes"], 1)
        self.assertEqual(result["recent_turns"][0]["operations"], {"type": 1, "key": 1})
        for banned in (
            "sensitive-placeholder",
            "View A",
            "Reach target",
            "Lookup",
            "Time 2",
            "New",
        ):
            self.assertNotIn(banned, json.dumps(result))

    def test_reassess_different_long_submissions_on_same_surface(self):
        d = Desk()
        calls = []
        for n in range(3):
            calls.extend(
                ["type " + str(n) * 105 + "\nkey return", "OK" if n != 2 else "list"]
            )
        s = Stub(*calls, "done test", "PASS")
        a = Agent(desktop=d, models=s)
        _, m = a.run("Complete the request")
        self.assertEqual(s.log[5][0], RECONSIDER)
        self.assertEqual(len(d.inputs), 2)
        self.assertEqual(m["recent_turns"][0]["purposes"]["method"], 1)

    def test_unrelated_distinct_fields_do_not_trigger_duplicate(self):
        tracker = Approach()
        f = Frame(
            "View",
            app="Test",
            rows={
                1: dict(role="AXTextField", name="First", id=1),
                2: dict(role="AXTextField", name="Second", id=2),
            },
        )
        tracker.record(f, parse("set 1 same"))
        self.assertFalse(tracker.concern(f, parse_batch("set 2 same")))
        self.assertTrue(tracker.concern(f, parse_batch("set 1 same")))
        f.app = "Other"
        self.assertFalse(tracker.concern(f, parse_batch("set 1 same")))

    def test_validation_can_allow_intended_repeats(self):
        d = Desk()
        model = Stub("type X", "OK", "type X", "OK", "done twice", "PASS")
        _, m = Agent(desktop=d, models=model).run("Enter X twice")
        self.assertEqual(d.inputs, ["X", "X"])
        self.assertTrue(m["verified"])

    def test_missed_write_does_not_clear_findings(self):
        d = Desk()
        requests = []
        for n in range(16):
            requests += ["type Receipt-" + str(n), "OK"]
        model = Stub(*requests, "done ok", "PASS")
        runner = Agent(desktop=d, models=model)
        runner.remember("Reference from the original source")
        _, m = runner.run("Update the selected fields")
        self.assertTrue(m["verified"])
        self.assertEqual(runner.memory, ["Reference from the original source"])
        self.assertEqual(len(runner.entry_receipts), 3)
        self.assertTrue(
            all("Reference from the original source" in item for _, item in model.log)
        )

    def test_compact(self):
        records = compact_records(["duplicate", "line", "duplicate"], 200)
        self.assertEqual(records, ["line", "duplicate"])
        self.assertLessEqual(
            len(
                "\n".join(
                    compact_records(["x" * 600 + str(i) for i in range(14)], 2400)
                )
            ),
            2410,
        )

    def test_cost_buckets(self):
        price = direct_cost(
            "terra",
            12000,
            40,
            dict(
                cached_tokens=4000,
                cache_write_tokens=7000,
                cache_write_tokens_details=dict(
                    ttl_30m_tokens=5000, ttl_12h_tokens=2000
                ),
            ),
        )
        self.assertAlmostEqual(price, (1000 + 200 + 6250 + 5000 + 200) / 1e6)
        self.assertIsNone(direct_cost("terra", 10, 2, dict(cache_write_tokens=12)))
        self.assertAlmostEqual(direct_cost("terra", 1313, 5, {}), 0.001338)

    def test_changing_screens_do_not_request_implicit_cache_writes(self):
        class Stop(Exception):
            pass

        class Fake:
            def close(self):
                pass

            def request(self, method, path, body, headers):
                self.body = json.loads(body)
                raise Stop

        client = Client("openai:terra")
        client.token = "placeholder"
        client.conn = Fake()
        with self.assertRaises(Stop):
            client.ask("system", "state")
        self.assertEqual(client.conn.body["prompt_cache_options"], {"mode": "explicit"})
        self.assertFalse(client.conn.body["store"])
        self.assertNotIn("prompt_cache_breakpoint", json.dumps(client.conn.body))


if __name__ == "__main__":
    unittest.main()
