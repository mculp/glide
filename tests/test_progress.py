"""State changes, repeated inspections and multi-step navigation without desktop input."""

import sys
import pathlib
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config, delta
from desktop import Frame, compact
from progress import Progress
from protocol import parse


class Window:
    pid, win = 1, 2
    query = ""

    def __init__(self):
        self.views = []
        self.effects = []

    def m(self, *args, **kwargs):
        return {"current": True, "win": 2}

    def observe(self, mode="auto", query=""):
        self.views.append(mode)
        return frame(
            self,
            "Scene " + str(len(self.effects)),
            image=(b"frame" + bytes([len(self.effects)]))
            if mode == "image" or not self.effects
            else None,
        )

    def close(self):
        pass

    def execute(self, c, f):
        self.effects.append(c.op)
        return "dispatched", "auto"


def frame(win, name, query="", image=None):
    rows = [
        dict(id=4, name=name, role="AXHeading"),
        dict(id=7, name="Next", role="AXButton"),
    ]
    ids, body = compact(dict(rows=rows), query)
    return Frame(
        body, target=win, rows=ids, app="View", baseline=rows, query=query, image=image
    )


class Replay:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.seen = []

    def request(self, route, system, text, image, limit, signals):
        self.seen.append((route, image))
        return next(self.answers), dict(usd=0.00001, route=route, ms=1)


class Changes(unittest.TestCase):
    def test_verifier_disconnect_is_resumable_without_replaying_input(self):
        window = Window()
        interrupted = Agent(desktop=window, models=Replay("press 2", "done complete"))
        _, m = interrupted.run("Read the second scene")
        self.assertEqual(
            (m["status"], m["reason"], m["unpriced"]), ("partial", "provider", 1)
        )
        self.assertEqual(window.effects, ["press"])
        follow = Agent(desktop=window, models=Replay("done complete", "PASS"))
        _, m = follow.run("", previous=interrupted.continuation)
        self.assertTrue(m["verified"])
        self.assertEqual(follow.goal, "Read the second scene")
        self.assertEqual((m["task_actions"], m["task_unpriced"]), (1, 1))
        self.assertEqual(window.effects, ["press"])

    def test_provider_failure_before_edit_rechecks_destination(self):
        window = Window()
        agent = Agent(desktop=window, models=Replay("type text"))
        _, m = agent.run("Fill this visible field")
        self.assertEqual(m["reason"], "provider")
        self.assertEqual(window.effects, [])
        follow = Agent(desktop=window, models=Replay("ask Which destination?"))
        _, m = follow.run("continue", previous=agent.continuation)
        self.assertTrue(follow.continuation.asking)
        self.assertIn("Fill this visible field", follow.goal)
        self.assertEqual(window.effects, [])

    def test_changes_include_toggles_but_do_not_guess_between_duplicates(self):
        w = Window()
        a = frame(w, "One")
        b = frame(w, "One")
        b.rows[2]["disabled"] = True
        self.assertIn("Next → disabled", delta(a, b))
        a.rows[3] = dict(a.rows[2])
        self.assertNotIn("→ disabled", delta(a, b))
        del a.rows[3]
        b.rows[3] = dict(b.rows[2])
        self.assertNotIn("→ disabled", delta(a, b))

    def test_filter_is_only_a_projection(self):
        w = Window()
        f = frame(w, "One")
        subset = frame(w, "One", "Next")
        self.assertNotEqual(f.summary, subset.summary)
        self.assertEqual(f.fingerprint, subset.fingerprint)
        self.assertNotEqual(f.fingerprint, frame(w, "Two", "Next").fingerprint)
        p = Progress()
        self.assertFalse(p.add(f, [parse("find Next")], subset))
        self.assertFalse(p.add(subset, [parse("see")], f))
        self.assertIn("Repeated", p.add(f, [parse("find Next")], subset))

    def test_input_resets_reads(self):
        w = Window()
        f = frame(w, "One")
        subset = frame(w, "One", "Next")
        p = Progress()
        p.add(f, [parse("find Next")], subset)
        p.add(subset, [parse("press 1")], f)
        self.assertFalse(p.add(f, [parse("find Next")], subset))

    def test_location_and_availability(self):
        w = Window()
        f = frame(w, "One")
        off = frame(w, "One")
        off.baseline[0]["disabled"] = True
        moving = frame(w, "One")
        moving.baseline[0]["box"] = [12, 20, 30, 40]
        self.assertEqual(len({f.fingerprint, off.fingerprint, moving.fingerprint}), 3)

    def test_empty_accessibility_has_pixel_evidence(self):
        self.assertNotEqual(
            Frame("same", image=b"before").fingerprint,
            Frame("same", image=b"after").fingerprint,
        )

    def test_useful_repeat_does_not_trigger_warning(self):
        w = Window()
        p = Progress()
        for index in range(9):
            self.assertFalse(
                p.add(
                    frame(w, str(index)), [parse("press 2")], frame(w, str(index + 1))
                )
            )

    def test_cycles_are_hints_instead_of_refusals(self):
        w = Window()
        a, b = frame(w, "One"), frame(w, "Two")
        p = Progress()
        for start, end in [(a, b), (b, a), (a, b)]:
            self.assertFalse(p.add(start, [parse("press 2")], end))
            p.add(end, [parse("see")], end)
        self.assertIn("returned", p.add(b, [parse("press 2")], a))

    def test_click_result_is_fresh_and_respects_image_preference(self):
        for on in (True, False):
            w = Window()
            model = Replay("click 10 12", "done changed", "PASS")
            answer, m = Agent(Config(visual=on), desktop=w, models=model).run(
                "Open the second scene."
            )
            self.assertTrue(m["verified"])
            self.assertEqual(w.effects, ["click"])
            self.assertEqual(w.views, ["inventory", "image" if on else "auto"])
            self.assertEqual(model.seen[1][1], (b"frame" + bytes([1])) if on else None)


if __name__ == "__main__":
    unittest.main()
