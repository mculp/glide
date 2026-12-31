"""Placement must never depend on the accessibility tree's traversal order."""

from pathlib import Path
import sys
import unittest
from itertools import permutations

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from desktop import Frame, compact, same_row_hints
from feedback import Scene, Trail, target_change
from protocol import parse


class Tab:
    win, pid = 77, 23


def row(text, x, y, kind="StaticText", w=100, h=24, **kwargs):
    return dict(name=text, role="AX" + kind, box=[x, y, w, h], **kwargs)


class Labels(unittest.TestCase):
    def setUp(self):
        self.box = [-1211, -143, 710, 340]
        self.rows = [
            row("Alpha", -1100, -127),
            row("More", -980, -126, "Button"),
            row("Beta", -1100, -82),
            row("More", -980, -80, "Button"),
        ]

    def frame(self, rows=None, **kwargs):
        r, summary = compact(
            dict(rows=self.rows if rows is None else rows, box=self.box), **kwargs
        )
        return Frame(summary, rows=r, box=self.box, app="Example", target=Tab())

    def test_all_orders_and_old_numbers(self):
        for order in permutations(self.rows):
            f = self.frame(order)
            buttons = [i for i, r in f.rows.items() if r["role"] == "AXButton"]
            self.assertEqual(len(buttons), 2)
            scene = dict(Scene.capture(f, ()).marks())
            for k in buttons:
                token = "Alpha" if f.rows[k]["box"][1] == -126 else "Beta"
                self.assertIn(token, f.positions[k])
                self.assertIn(token, scene[str(k)])
                self.assertIn(token, f.summary.splitlines()[k - 1])

    def test_relative_placement_inverts(self):
        for i in (0, 2):
            self.rows[i]["box"][0] = -820
        self.assertIn("left of", self.frame().positions[4])

    def test_do_not_guess_between_comparable_neighbours(self):
        extra = row("Gamma", -862, -126)
        self.assertNotIn(2, self.frame(self.rows + [extra]).positions)

    def test_filter_does_not_restore_unmatched_content(self):
        f = self.frame(query="more")
        self.assertEqual(len(f.rows), 2)
        self.assertNotIn("Alpha", f.summary)
        self.assertFalse(f.positions)
        self.assertNotIn("Alpha", str(Scene.capture(f, ()).marks()))

    def test_offscreen_private_and_large_blocks(self):
        for r in (
            row("Hidden", -1320, -127),
            row("Secret", -1100, -127, protected=True),
            row("Hidden", -1100, -127, hidden=True),
            row("Editor", -1100, -127, editable=True),
            row("Input", -1100, -127, "TextField"),
            row("Overlap", -1050, -127),
            row("password: do-not-show", -1100, -127),
            row("Block", -1100, -173, h=130),
            row("Bad geometry", float("nan"), -127),
        ):
            f = self.frame([r, *self.rows[1:]])
            self.assertNotIn(2, f.positions, r["name"])

    def test_no_added_ids_or_truncating_other_controls(self):
        f = self.frame(chars=90)
        self.assertEqual(len(f.rows), 4)
        self.assertEqual(
            [r["name"] for r in f.rows.values()], ["Alpha", "More", "Beta", "More"]
        )
        self.assertNotIn("[right", f.summary)

    def test_history_and_group_marker_have_distinct_rows(self):
        f = self.frame()
        trail = Trail()
        for k in (2, 4):
            trail.start(f, parse(f"press {k}"))
            trail.complete(True, "Dispatched via AXPress")
            trail.observe(True)
        a, b = trail.pending()
        self.assertIn("Alpha", a.target)
        self.assertIn("Beta", b.target)
        self.assertFalse(trail.same_path(a, b))
        self.assertNotIn("Alpha", repr(trail.diagnostics()))
        mark = Scene.capture(f, trail.pending()).mark((23, 888), 4, "Here")
        self.assertEqual(tuple(mark["region"]), tuple(self.rows[-1]["box"]))
        self.assertEqual(tuple(mark["point"]), tuple(b.point))

    def test_unique_unlabelled_and_changing_controls(self):
        self.assertEqual(
            same_row_hints({1: self.rows[0], 2: self.rows[1]}, self.box), {}
        )
        blank = dict(self.rows[1], name="")
        self.assertIn("Alpha", same_row_hints({1: self.rows[0], 2: blank}, self.box)[2])
        before = self.frame()
        after = self.frame(
            [
                self.rows[2],
                dict(self.rows[1], selected=True),
                self.rows[0],
                self.rows[3],
            ]
        )
        self.assertEqual(target_change(before, parse("press 2"), after), "")
