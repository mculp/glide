"""Input for another visible Mac window. Never fall back to foreground input."""

from dataclasses import dataclass
from desktop import Desktop, Frame, SENSITIVE, safe
from evidence import expected_value
from mac import Blocked, Mac, Target


BACKGROUND = """
BACKGROUND MODE takes precedence over foreground instructions. The user may be working elsewhere. Use app NAME to inspect a running app directly. It returns the only available window or a list of windows. On a window list use raise WID to select the right one privately. The see command only refreshes an already selected window. No activation, launching apps, restoring windows, clipboard, global keyboard, menus, coordinate input or user mouse. You can see, image, read ID, find TEXT (filters the current view), press ID (direct accessibility action), set ID TEXT (replace a short simple field), or focus ID then type TEXT (private selection and insert at a verified caret). The user keeps keyboard focus. Use existing buttons or tabs. Never infer that a change took effect without readback. If an essential operation cannot be completed this way, use help and name the exact missing interaction. Never ask the user to type while you act.
"""


class FocusRequired(Exception):
    """A user may choose to continue with a different input mode."""


class NoUniqueWindow(Blocked):
    """The app is known, but a private window could not be selected."""


@dataclass(frozen=True)
class Slot:
    pid: int
    win: int
    number: int


class BackgroundMac(Mac):
    """Single worker, single pinned scope. Every input goes to a separate native dispatcher."""

    observations = {
        "apps",
        "windows",
        "enable",
        "health",
        "front",
        "releaseFrame",
        "sample",
        "fence",
    }
    methods = {
        "active",
        "scan",
        "protected",
        "focusInfo",
        "document",
        "image",
        "windowNumber",
        "press",
        "focus",
        "set",
        "read",
        "write",
    }

    def __init__(self, check=lambda: None):
        super().__init__(check)
        self.slot = None

    def select(self, pid, win=None, number=None):
        args = dict(pid=pid, method="select")
        if win is not None:
            args["win"] = win
        if number is not None:
            args["number"] = number
        choice = super().__call__("background", **args)
        if (
            not choice.get("number")
            or not choice.get("win")
            or (
                win is not None
                and choice["win"] != win
                or number is not None
                and choice["number"] != number
            )
        ):
            raise Blocked("Could not verify the requested background window")
        self.slot = Slot(pid, choice["win"], choice["number"])
        return Target(self, pid, self.slot.win)

    def activate(self, name, url=""):
        if url:
            raise FocusRequired("Opening a new destination needs foreground mode.")
        match = self.app(name)
        if not match:
            raise Blocked(
                "No running app by that name. Check the list. Launching needs foreground mode."
            )
        try:
            return self.select(match["pid"])
        except Blocked as exc:
            raise NoUniqueWindow(str(exc)) from exc

    def raise_window(self, pid, win=None):
        return self.select(pid, win=win)

    def __call__(self, op, **args):
        if op in self.observations:
            return super().__call__(op, **args)
        saved = self.slot
        if op == "clear":
            self.slot = None
            if (
                saved
                and args.get("lastOwner") == saved.pid
                and args.get("lastWindow") == saved.win
            ):
                return super().__call__("clear", **args, backgroundNumber=saved.number)
            return super().__call__("clear")
        if op == "resumeWindow":
            if not args.get("number"):
                return {"win": 0}
            return {"win": self.select(args["pid"], number=args["number"]).win}
        if op not in self.methods:
            raise FocusRequired(
                "That action requires foreground mode. No input was sent."
            )
        if (
            not saved
            or args.get("pid") != saved.pid
            or args.get("win", saved.win) != saved.win
        ):
            raise Blocked("Select a current window before using controls")
        args["win"] = saved.win
        args.pop("pointer", None)
        if op in {"write", "set", "press"} and super().__call__("front")["pid"] in (
            0,
            saved.pid,
        ):
            raise FocusRequired(
                "The target app has your keyboard. Switch to a different app and continue, or choose foreground mode."
            )
        result = super().__call__("background", method=op, number=saved.number, **args)
        if op in {"write", "set", "press"} and super().__call__("front")["pid"] in (
            0,
            saved.pid,
        ):
            raise FocusRequired(
                "The target app may have taken focus after input. I paused. Check the result before continuing."
            )
        return result


class BackgroundDesktop(Desktop):
    """Only a named app or a selected window can establish an input destination."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, driver=BackgroundMac, **kwargs)

    def inventory(self):
        apps = self.m("apps")
        front = self.m("front")["pid"]
        names = ", ".join(
            safe(a["name"], 65) + (" (user active)" if a["pid"] == front else "")
            for a in apps
        )
        return Frame(
            "Background mode. Running: "
            + names[:1600]
            + ". Use app NAME now to inspect a running app. Use list NAME to choose among windows. Nothing will be brought forward."
        )

    def observe(self, kind="auto", query=""):
        self.check()
        if kind == "only" and self.source == "list":
            # A directory of windows has no input target. In particular it
            # must not inherit an editor from a different app selected earlier.
            titles, self.more = self.more, ""
            hint = (
                "Select a listed window with raise WID to inspect its controls. "
                "This keeps it in the background."
                if self.wins
                else "No windows listed. Choose another running app or explain the blocker."
            )
            return Frame(
                titles + "\n" + hint,
                wins=self.wins,
                evidence=titles[:1150],
                source="list",
            )
        if not self.pid and kind != "only":
            return self.inventory()
        f = super().observe(kind, query)
        if f.target and f.target.win:
            f.summary = "Background target · " + f.summary
        return f

    def window_list(self, name):
        if not name and not self.pid:
            raise Blocked("Name a running app to list its windows")
        return super().window_list(name)

    def execute(self, c, f):
        op = c.op
        if op not in {
            "app",
            "list",
            "raise",
            "processes",
            "see",
            "wait",
            "image",
            "find",
            "press",
            "focus",
            "set",
            "read",
            "type",
            "input",
        }:
            raise Blocked(
                "Background mode supports direct controls only. Use press, set, focus, type, or help. No input sent."
            )
        if op == "see":
            self.check()
            self.query = ""
            return "Rechecked selected window", "auto"
        if op in ("type", "input"):
            self.check()
            self.guard(c, self.name, self.pid, f)
            t = f.target
            if not t or not t.win or not f.focus.get("tag"):
                raise Blocked(
                    "Use focus ID to select an editable field before inserting text"
                )
            before = t.info(32768)
            if before.get("tag") != f.focus["tag"] or before.get(
                "selection"
            ) != f.focus.get("selection"):
                raise Blocked(
                    "The selected field or caret changed. Recheck before editing."
                )
            value = before["value"]
            if (
                SENSITIVE.search(value)
                or before["length"] != len(value.encode("utf-16-le")) // 2
            ):
                raise Blocked("The field is protected or incomplete")
            expected = expected_value(before, c.arg) if value else c.arg
            if expected is None or len(expected.encode("utf-16-le")) > 65536:
                raise Blocked("The app did not expose a verifiable insertion position")
            if expected == value:
                return "Text already present at this selection", "auto"
            self.query = ""
            delivery = t.call(
                "write",
                text=c.arg,
                original=value,
                selection=before.get("selection"),
                expectedFocus=before["tag"],
            )

            def readback():
                info = t.info(32768)
                return (
                    info.get("tag") == before["tag"] and info.get("value") == expected
                )

            try:
                self.m.until(readback, 0.45)
            except Blocked as exc:
                raise Blocked(
                    "Insertion unconfirmed. Inspect the value before another edit."
                ) from exc
            return (
                f"Confirmed {len(c.arg)} characters via {delivery['via']} (field readback only)",
                "auto",
            )
        try:
            result, mode = super().execute(c, f)
        except NoUniqueWindow:
            # The app name was resolved but no window was selected. Return
            # choices to the model in the same turn, never guess a destination.
            if op != "app":
                raise
            titles = self.window_list(c.arg)
            if len(self.wins) < 2:
                raise
            self.source = "list"
            self.more = titles
            return "Window selection required", "only"
        if op in ("app", "raise"):
            result = f"Selected {safe(self.name)} W{self.t.win} in background"
        if op == "focus":
            result = "Private field selection: " + result.removeprefix("Focus now: ")
        return result, mode
