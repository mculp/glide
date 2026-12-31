import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Signals
from desktop import Desktop, Frame, compact, safe
from mac import Blocked, Stopped, keys
from protocol import Command, parse, parse_batch
from safety import Boundary, intent_check


class Host:
    def __init__(self):
        self.out = []

    def __call__(self, *a, **k):
        self.out.append(a[0])
        return {}


class Field:
    def __init__(self, effect, before=""):
        self.effect = effect
        self.value = before
        self.writes = 0
        self.pid = self.win = 1

    def info(self, n):
        return {"value": self.value}

    def write(self, v, keys=False, expected=None):
        self.writes += 1
        if self.effect == "visible":
            self.value += v
        return {"via": "test"}

    def scan(self, **kw):
        return {
            "rows": [
                dict(
                    name="inserted" if self.effect == "rendered" and self.writes else self.value,
                    role="AXTextArea",
                )
            ]
        }


class T(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(keys("cmd+a"), (0, 1 << 20))
        self.assertEqual(keys("option+shift+tab"), (48, (1 << 19) | (1 << 17)))
        for invalid in ("run", "ctrl+blah", "cmd+", "a\nxyz"):
            with self.assertRaises(Blocked):
                keys(invalid)

    def test_local(self):
        self.assertEqual(len(parse_batch("press 4\npress 5")), 1)
        self.assertEqual(len(parse_batch("type abc\nkey return")), 2)
        self.assertEqual(parse('type "   hello   "').arg, "   hello   ")
        self.assertEqual(parse("click 28,160").arg, "28 160")
        self.assertEqual(parse("raise W123").arg, "123")
        for invalid in (
            "exec echo 1",
            "click 1800 104",
            "click -1 0",
            "wait -100",
            'type ""',
            "press 4 && key return",
        ):
            with self.assertRaises(Blocked):
                parse(invalid)

    def test_redaction(self):
        self.assertNotIn("123456789012", safe("api_key=123456789012"))
        self.assertNotIn("abcdef", safe("Bearer abcdef"))

    def test_unrequested(self):
        row = {"role": "AXButton", "name": "Delete this"}
        f = Frame("test", rows={2: row})
        with self.assertRaises(Boundary):
            intent_check(Command("press", "2"), f, "Read these records")

    def test_random_ids(self):
        a = dict(role="AXTextField", name="Foo", value="Value1", id=4)
        b = dict(role="AXTextField", name="Bar", value="Value2", id=6)
        self.assertEqual(
            Frame("aa", rows={1: a, 2: b}).fingerprint, Frame("bb", rows={2: a, 1: b}).fingerprint
        )
        ids, body = compact(dict(rows=[a, b]), "Bar")
        self.assertEqual(ids[1]["id"], 6)
        self.assertNotIn("Foo", body)

    def test_readback(self):
        d = object.__new__(Desktop)
        d.m = Host()
        d.check = lambda: None
        d.guard = lambda *a: None
        d.name = "unit"
        d.pid = 1
        for effect, ok in [("ignored", False), ("visible", True), ("rendered", True)]:
            field = Field(effect)
            frame = Frame("field", target=field)
            if ok:
                self.assertEqual(d.execute(parse("type inserted"), frame)[1], "auto")
            else:
                with self.assertRaises(Blocked):
                    d.execute(parse("type inserted"), frame)
            self.assertEqual(field.writes, 1)
        old = Field("ignored", "earlier inserted text")
        with self.assertRaises(Blocked):
            d.execute(
                parse("type inserted"),
                Frame("", old, {1: {"name": old.value, "role": "AXTextField"}}),
            )

    def test_proof(self):
        from evidence import insertion

        start = {"value": "A😀β Cd", "tag": 2, "selection": [3, 1]}

        def field(text, tag=2):
            return {"value": text, "tag": tag}

        self.assertTrue(insertion(start, field("A😀𠮷 Cd"), "𠮷"))
        self.assertFalse(insertion(start, field("A😀𠮷 Cd", 3), "𠮷"))
        self.assertFalse(insertion(start, field("A😀β Cd𠮷"), "𠮷"))
        self.assertFalse(insertion(start, field("A😀𠮷 Cd"), "𠮷 "))
        self.assertTrue(insertion(field("aaaaaa"), field("aaaaaaaa"), "aa"))
        self.assertFalse(insertion(field("value1"), field("value2"), "2"))
        self.assertTrue(insertion(field("ae"), field("aBCDe"), "BCD"))
        self.assertTrue(insertion(field("a"), field("a\r\n"), "\n"))
        self.assertFalse(insertion(field("a"), field("a"), "\n"))
        self.assertFalse(insertion(field("a"), field("Aaaa"), "a"))

    def test_stale_caret(self):
        d = object.__new__(Desktop)
        d.m = Host()
        d.check = lambda: None
        d.guard = lambda *a: None
        d.name = "unit"
        d.pid = 1
        field = Field("visible")
        frame = Frame("field", field, focus={"tag": 100})
        with self.assertRaises(Blocked):
            d.execute(parse("type Test"), frame)
        self.assertEqual(field.writes, 0)

    def test_stop(self):
        s = Signals()
        s.stop.set()
        with self.assertRaises(Stopped):
            s.check()

    def test_verify_requirement(self):
        class L:
            def request(self, *a):
                return "NEXT: no evidence", {"usd": 0.000001}

        agent = Agent(desktop=Host(), models=L())
        self.assertFalse(agent.review("all done", Frame("No controls")))
        self.assertEqual(agent.escalate, 2)

    def test_process_sensor(self):
        if sys.platform != "darwin":
            return
        import os
        import time

        from mac import Mac

        m = Mac()
        a = m("sample")
        wall = time.monotonic()
        cpu = time.process_time()
        while time.monotonic() - wall < 0.23:
            pass
        expect = (time.process_time() - cpu) / (time.monotonic() - wall)
        b = m("sample")

        def at(s):
            return next(r[4] for r in s["rows"] if r[0] == os.getpid())

        actual = (at(b) - at(a)) / (b["time"] - a["time"]) / 1e9
        self.assertLess(abs(actual - expect), 0.11)


if __name__ == "__main__":
    unittest.main()
