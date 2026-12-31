"""Local, bounded observations of an agent's recent actions. No task vocabulary."""

from collections import deque

from desktop import normal, role, safe, stamp, textof
from protocol import PASSIVE

POINTER = {"click", "double", "right", "move", "drag"}
FIELDS = {"set", "input", "type"}


def intent(frame, command):
    """Names and approximate positions survive renumbering of the controls."""
    op, arg = command.op, command.arg
    if op in ("press", "tap", "focus", "read", "copy", "set"):
        key, _, value = arg.partition(" ")
        row = frame.rows.get(int(key))
        if row:
            location = tuple(round(n / 8) for n in row.get("box", ()))
            return op, role(row), normal(textof(row)), location, stamp(value)
    if op in POINTER:
        return op, tuple(int(n) // 20 for n in arg.split())
    return op, stamp(arg if op in FIELDS else normal(arg))


def description(frame, command):
    op, arg = command.op, command.arg
    if op in ("press", "tap", "focus", "read", "copy", "set"):
        r = frame.rows.get(int(arg.partition(" ")[0]))
        if r:
            return op + " " + safe(r.get("name") or role(r), 45)
    if op in FIELDS or op == "note":
        return op
    return safe(str(command), 60)


class Progress:
    """Observe edges between states. A repeated edge is a hint, never a stop signal."""

    def __init__(self):
        self.reads = deque(maxlen=8)
        self.steps = deque(maxlen=12)
        self.last_warning = None
        self.cycle = None

    def resumes_cycle(self, frame, command):
        return self.cycle == (frame.fingerprint, (intent(frame, command),))

    def add(self, before, commands, after):
        first = commands[0]
        if first.op == "note":
            return ""
        start, end = before.fingerprint, after.fingerprint
        key = tuple(intent(before, c) for c in commands)
        if first.op in PASSIVE:
            # An intervening read such as a different search or menu expansion
            # can obscure a read loop even when the app itself never changed.
            item = (key, end, bool(after.image))
            redundant = item in self.reads
            self.reads.append(item)
            if redundant and first.op != "wait":
                return (
                    "Repeated inspection returned the same information. "
                    "A search only filters the current view. Use a different route "
                    "or act on the available evidence."
                )
            return ""
        self.reads.clear()
        self.cycle = None
        self.steps.append((start, key, end, description(before, first)))
        edges = list(self.steps)
        # Allow independent trips to the same view. Detect an actual repeated
        # trail ending back at its starting point, including intervening reads.
        for size in range(1, len(edges) // 2 + 1):
            trail = edges[-size:]
            if trail[0][0] != end:
                continue
            if trail != edges[-2 * size : -size]:
                continue
            if self.last_warning == (start, key, end):
                return ""
            self.last_warning = (start, key, end)
            if size > 1:
                self.cycle = trail[0][:2]
            return (
                "The following sequence just returned to the same state twice: "
                + " → ".join(entry[-1] for entry in trail)
                + ". Compare the remaining goal with the current evidence. "
                "Try another approach unless the repetition is intentional."
            )
        self.last_warning = None
        return ""
