"""Read-only explanations of an interrupted or disputed completion check."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config, Signals
from feedback import local_status, question
from test_conversation import Driver
from test_controller import Replies

MISSING = "The selected state was not visible on the prior screen."


class Progress(unittest.TestCase):
    def test_panel_shows_check_before_reply_and_charges_once(self):
        d = Driver()
        sequence = []
        send = d.bridge.send
        request = d.request

        def record(event, **fields):
            if event == "progress":
                sequence.append((fields["text"], fields["usd"]))
            send(event, **fields)

        def call(*args):
            if d.steps[0] == "PASS":
                sequence.append(("reply pending", None))
            return request(*args)

        d.bridge.send = record
        d.request = call
        f = d.submit("Check the label", "done The label is visible", "PASS")
        i = sequence.index(("reply pending", None))
        self.assertEqual(sequence[i - 1], ("Checking outcome", 0.001))
        self.assertEqual(f["metrics"]["task_usd"], 0.002)
        self.assertEqual(f["metrics"]["calls"], 2)

    def test_pending_check_is_reported_before_answer(self):
        events = []

        def paused(sig, text):
            self.assertEqual(events[-1]["event"], "request")
            self.assertEqual(events[-1]["reason"], "audit")
            sig.pause()
            return "PASS"

        signals = Signals()
        signals.pause_as_turn = True
        d = Driver()
        a = Agent(
            models=Replies("press 1", "done I changed it.", paused),
            desktop=d.view,
            signals=signals,
            emit=events.append,
        )
        answer, m = a.run("Change my selection")
        self.assertEqual(m["reason"], "user_pause")
        self.assertFalse(m["verified"])
        self.assertIn("checking whether the task was complete", answer)
        self.assertIn(
            "checking whether the task was complete", local_status(a.continuation)
        )
        self.assertEqual(len(d.view.pressed), 1)
        self.assertNotIn("Change my selection", str(m))

    def test_status_includes_failed_check_at_limit_and_is_free(self):
        d = Driver()
        d.price = 0.01
        f = d.submit(
            "Inspect selection",
            "press 1",
            "done All done",
            "NEXT: " + MISSING,
            budget=0.03,
        )
        self.assertEqual(f["metrics"]["reason"], "budget")
        calls = len(d.view.pressed)
        self.assertNotIn(MISSING, json.dumps(f["metrics"]))
        answer = d.submit("/status", token=f["continuation"], op="chat")
        self.assertIn(MISSING, answer["text"])
        self.assertIn("Recent activity", answer["text"])
        self.assertIn("limit", answer["text"])
        self.assertEqual(answer["task_chat_calls"], 0)
        self.assertEqual(len(d.view.pressed), calls)

    def test_unresolved_check_survives_pause_and_clears_on_success(self):
        d = Driver()
        a = Agent(
            Config(max_calls=3),
            models=Replies("press 1", "done It worked.", "NEXT " + MISSING),
            desktop=d.view,
        )
        _, m = a.run("Change selection")
        self.assertFalse(m["verified"])
        self.assertEqual(a.continuation.last_check, MISSING)
        self.assertEqual(
            json.loads(question(a.continuation, "Why?"))["previous_check"], MISSING
        )
        b = Agent(
            models=Replies("done I checked the new screen.", "PASS"), desktop=d.view
        )
        _, metrics = b.run("continue", previous=a.continuation)
        self.assertTrue(metrics["verified"])
        self.assertFalse(b.continuation.last_check)
        self.assertNotIn(MISSING, local_status(b.continuation))
        self.assertNotIn(MISSING, json.dumps(metrics))

    def test_question_about_check_does_not_repeat_input(self):
        d = Driver()
        f = d.submit(
            "Inspect selection",
            "press 1",
            "done Finished",
            "NEXT " + MISSING,
            "ask Which one?",
        )
        self.assertIn("continuation", f)
        before = list(d.view.pressed)
        answer = d.submit(
            "What was still uncertain?",
            json.dumps({"answer": MISSING, "mark": None}),
            op="chat",
            token=f["continuation"],
        )
        self.assertEqual(json.loads(d.received[-1])["previous_check"], MISSING)
        self.assertIn(MISSING, answer["text"])
        self.assertEqual(d.view.pressed, before)

    def test_marker_status_never_echoes_a_credential_like_fragment(self):
        d = Driver()
        a = Agent(
            Config(max_calls=2),
            models=Replies("done Finished", "NEXT: authorization: FAKE-PRIVATE-VALUE"),
            desktop=d.view,
        )
        _, m = a.run("Check the status")
        self.assertNotIn("FAKE-PRIVATE-VALUE", local_status(a.continuation))
        self.assertNotIn("FAKE-PRIVATE-VALUE", json.dumps(m))
