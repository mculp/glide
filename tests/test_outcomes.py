"""Synthetic clicks and selections. The same state is used for both action paths."""

from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from desktop import Frame
from feedback import Trail, target_change
from protocol import parse


def snapshot(**extra):
    base = dict(
        role="AXCheckBox", name="Highlights", value="unchecked", box=[10, 10, 80, 80]
    )
    base.update(extra)
    return Frame(
        "Panel", target=Target(), rows={1: base}, app="Fixture", box=[0, 0, 100, 100]
    )


class Target:
    pid, win = 15, 16


class Outcomes(unittest.TestCase):
    def test_control_changes_match_in_both_modes(self):
        for s in ("press 1", "tap 1", "click 500 500"):
            before = snapshot()
            new = snapshot(value="checked")
            new.rows[7] = new.rows.pop(1)
            self.assertEqual(
                target_change(before, parse(s), new), "Target now checked."
            )
            self.assertEqual(
                target_change(new, parse("press 7"), before), "Target now unchecked."
            )

    def test_no_invention_from_ambiguous_observations(self):
        before = snapshot()
        after = snapshot(selected=True)
        for view in (
            replace(after, app="Other"),
            replace(after, query="H"),
            replace(after, source="menu"),
            replace(after, rows={2: after.rows[1], 4: after.rows[1]}),
            snapshot(role="AXTextField", focus=True),
            snapshot(name="Elsewhere", disabled=True),
        ):
            self.assertEqual(target_change(before, parse("press 1"), view), "")

    def test_focus_is_separate_from_activation(self):
        self.assertIn(
            "unverified",
            target_change(snapshot(), parse("press 1"), snapshot(focus=True)),
        )
        self.assertEqual(
            "Target now selected.",
            target_change(
                snapshot(), parse("press 1"), snapshot(focus=True, selected=True)
            ),
        )

    def test_chat_can_explain_and_export_contains_only_counts(self):
        step = parse("press 1")
        trail = Trail()
        trail.start(snapshot(), step)
        trail.complete(True, "via AXPress")
        trail.observe(
            False,
            "controls only",
            target_change(snapshot(), step, snapshot(value="never print field values")),
        )
        self.assertIn("value changed", trail.pending()[0].line())
        self.assertNotIn("never print", trail.pending()[0].line())
        self.assertNotIn("value changed", str(trail.diagnostics()))
        self.assertNotIn("Highlights", str(trail.diagnostics()))
