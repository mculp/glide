"""Bounded, task-local evidence about methods and attempts, independent of visible churn."""

from collections import deque
from dataclasses import dataclass, replace

from desktop import normal, safe, stamp
from progress import FIELDS
from protocol import PASSIVE


@dataclass(frozen=True, repr=False)
class Attempt:
    surface: str
    destination: str
    content: str
    size: int
    submitted: bool = False


def attempt(frame, command):
    if command.op not in FIELDS:
        return None
    if command.op == "set":
        field, _, text = command.arg.partition(" ")
        row = frame.rows.get(int(field), {})
    else:
        row = frame.focus or next(
            (r for r in frame.rows.values() if r.get("focus")), {}
        )
        text = command.arg
    # Prompts, pane titles, scroll position, AX IDs and editable contents change
    # on each input. Same method is a signal to reassess, never proof of failure.
    surface = stamp(frame.app or str(getattr(frame.target, "pid", 0)))
    descriptor = (
        row.get("role", ""),
        normal(row.get("name", "")),
        row.get("identifier", ""),
    )
    return Attempt(surface, stamp(repr(descriptor)), stamp(text), len(text))


def submission(command):
    return command.op == "key" and command.arg.lower().split("+")[-1] in (
        "return",
        "enter",
    )


class Approach:
    def __init__(self, saved=()):
        self.attempts = deque(saved, maxlen=10)
        self.pending = False

    def record(self, frame, command):
        entry = attempt(frame, command)
        if entry:
            self.attempts.append(entry)
            self.pending = True
        elif command.op not in PASSIVE:
            if self.pending and submission(command):
                self.attempts[-1] = replace(self.attempts[-1], submitted=True)
            self.pending = False

    def concern(self, frame, commands):
        """Consider writes within and across model batches, turns and new tabs."""
        for command in commands:
            new = attempt(frame, command)
            if not new:
                continue
            recent = [x for x in self.attempts if x.surface == new.surface]
            same = sum(
                x.content == new.content
                and (x.destination == new.destination or x.submitted and new.size >= 80)
                for x in recent
            )
            if same:
                return f"The same text was already attempted {same} time(s) in this area. A field readback only shows entry. Check whether it took effect before repeating."
            if (
                new.size >= 80
                and sum(x.submitted and x.size >= 80 for x in recent[-4:]) >= 2
            ):
                return "Multiple long inputs were submitted in this app. Check their actual results and reconsider the method before another submission."
        return ""

    def summary(self):
        count = len(self.attempts)
        if count < 3:
            return ""
        unique = len({a.content for a in self.attempts})
        return f"{count} recent text entries, {unique} distinct values, {sum(x.submitted for x in self.attempts)} followed by Return. Check outcomes separately."


def compact_records(records, budget):
    """Keep the most recent copy of repeated evidence and a bounded amount of history."""
    if sum(len(x) + 1 for x in records) <= budget:
        return list(reversed(dict.fromkeys(reversed(records))))
    selected = []
    seen = set()
    left = budget
    for item in reversed(records):
        if left < 50:
            break
        if not item or item in seen:
            continue
        seen.add(item)
        entry = safe(item, min(left, 780 if not selected else 440))
        selected.append(entry)
        left -= len(entry) + 1
    return list(reversed(selected))
