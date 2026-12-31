"""A full driver reset between turns must keep the right window without retaining controls."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent
from desktop import Desktop
from mac import Blocked


class Server:
    def __init__(self):
        self.number = 18006
        self.handle = 33
        self.pid = 15
        self.live = True
        self.swap = False
        self.scans = []

    def interrupt(self, value):
        pass

    def __call__(self, op, **args):
        if op == "apps":
            return [dict(name="Room", pid=self.pid, bundle="test.Room")]
        if op == "front":
            return dict(pid=self.pid)
        if op == "enable":
            return {}
        if op == "active":
            return dict(current=self.live, win=self.handle)
        if op == "scan":
            assert args["win"] == self.handle
            self.scans.append(self.handle)
            return dict(
                rows=[dict(id=self.handle + 500, name="Option", role="AXButton")],
                box=[0, 0, 240, 250],
                sheet=False,
                title="Work",
                truncated=False,
            )
        if op == "focusInfo":
            return {}
        if op == "clear":
            ok = (
                args.get("lastWindow") == self.handle
                and args.get("lastOwner") == self.pid
            )
            self.handle += 92
            return dict(number=self.number if self.live and ok else 0)
        if op == "resumeWindow":
            if args["pid"] != self.pid:
                raise Blocked("Application closed")
            same = args["number"] == self.number and self.live
            saved = self.handle if same else 0
            if self.swap:
                self.handle += 2
            return dict(win=saved)
        raise AssertionError(op)


class Model:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.requests = []

    def request(self, route, system, text, *rest):
        self.requests.append(text)
        return next(self.answers), dict(route=route, ms=1, usd=0.0001)


class Continuity(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        fake = patch("desktop.Mac", return_value=self.server)
        fake.start()
        self.addCleanup(fake.stop)

    def pause(self):
        a = Agent(desktop=Desktop(), models=Model("see", "ask Which option?"))
        _, m = a.run("Choose a value")
        self.assertEqual(m["status"], "waiting")
        return a.continuation

    def respond(self, state):
        model = Model("ask Choose another?")
        agent = Agent(desktop=Desktop(), models=model)
        agent.run("First", previous=state)
        return (
            model.requests[0]
            .split("CURRENT OBSERVATION")[-1]
            .split("END OBSERVATION")[0]
        )

    def test_new_handle_and_no_reactivation(self):
        saved = self.pause()
        self.assertEqual(saved.window, (15, 18006))
        view = self.respond(saved)
        self.assertIn("Room W125", view)
        self.assertNotIn("W33", view)
        self.assertEqual(self.server.scans, [33, 125])

    def test_never_scan_a_different_window_or_background_app(self):
        for kind in ("number", "pid", "live", "swap"):
            with self.subTest(kind=kind):
                self.server.__init__()
                saved = self.pause()
                setattr(
                    self.server,
                    kind,
                    dict(number=111, pid=37, live=False, swap=True)[kind],
                )
                self.assertIn("Desktop.", self.respond(saved))
                self.assertEqual(self.server.scans, [33])

    def test_missing_identity_means_inventory(self):
        self.server.number = 0
        saved = self.pause()
        self.assertIsNone(saved.window)
        self.assertIn("Desktop.", self.respond(saved))
        self.assertEqual(self.server.scans, [33])


if __name__ == "__main__":
    unittest.main()
