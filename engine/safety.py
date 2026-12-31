"""Generic interception for changes with consequences outside the current window."""

import ctypes
import re
import threading

from mac import Blocked, Stopped, keys, label
from protocol import Command


class Boundary(Stopped):
    pass


# These checks complement the model instructions. They are not an OS sandbox.
EXTERNAL = re.compile(
    r"(?i)^(?:send|post|publish|share|invite|buy|purchase|pay|place order|confirm payment|subscribe|transfer money|uninstall|delete|discard|revert|erase|empty trash|don.t save|don’t save|remove permanently|factory reset|allow always|authorize)(?:\b|$)"
)
SYSTEM_CHORDS = {
    keys(k)
    for k in (
        "cmd+option+esc",
        "cmd+shift+delete",
        "cmd+option+shift+delete",
        "cmd+ctrl+q",
        "cmd+shift+q",
        "cmd+option+shift+q",
    )
}


def intent_check(command, frame, goal):
    if not isinstance(command, Command):
        return
    op, arg = command.op, command.arg
    chord = keys(arg) if op == "key" else None
    if chord in SYSTEM_CHORDS:
        raise Boundary("Paused before a system-wide shortcut.")
    if chord == keys("cmd+q") and not re.search(
        r"(?i)\b(?:quit|exit|restart|relaunch)\b", goal
    ):
        raise Blocked("No request to quit the application.")
    text = ""
    if op in ("press", "tap") and frame:
        text = label(frame.rows.get(int(arg), {}))
    if op == "menu":
        text = arg.split(">")[-1].strip()
    if op in ("click", "double", "right") and frame and frame.box:
        x, y = map(float, arg.split())
        a, b, w, h = frame.box
        for row in frame.baseline or frame.rows.values():
            if not row.get("box"):
                continue
            left, top, width, height = row["box"]
            if (
                left <= a + x * w / 1000 < left + width
                and top <= b + y * h / 1000 < top + height
                and EXTERNAL.match(label(row))
            ):
                text = label(row)
                break
    match = EXTERNAL.match(text)
    if match and not re.search(r"(?i)\b" + re.escape(match[0]) + r"\b", goal):
        raise Boundary(
            "Stopped before an unrequested consequential action: " + match[0]
        )
    if chord in (keys("return"), keys("cmd+return")) and frame:
        focus = [frame.focus] + [r for r in frame.rows.values() if r.get("focus")]
        if any(
            re.search(
                r"(?i)^(message [#@]|send a message|write a message|reply to |new message|add a comment)",
                r.get("name", ""),
            )
            for r in focus
        ):
            if not re.search(r"(?i)\b(send|post|reply|comment)\b", goal):
                raise Boundary("Stopped before submitting a message.")


class Escape:
    """Monitor the Escape key only. No listener for pointer motion or typed text."""

    def __init__(self, signals):
        self.signals = signals
        self.done = threading.Event()

    def __enter__(self):
        cg = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        cg.CGEventSourceKeyState.argtypes = [ctypes.c_int, ctypes.c_ushort]
        cg.CGEventSourceKeyState.restype = ctypes.c_bool

        def watch():
            while not self.done.wait(0.018):
                if cg.CGEventSourceKeyState(1, 53):
                    self.signals.stop_now()
                    return

        self.thread = threading.Thread(target=watch, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.done.set()
        self.thread.join(0.1)
