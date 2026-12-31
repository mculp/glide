"""Observation and actuation only. No knowledge of the goal or of app workflows."""

import hashlib
import math
from collections import Counter
import re
import time
from dataclasses import dataclass, field
from functools import cached_property

from evidence import insertion, rendered
from mac import Blocked, Mac, Missing, Target, keys, label, norm

# Redaction is deliberately also used for diagnostics. Screenshots are a separate, optional input.
SENSITIVE = re.compile(
    r'(?i)(?:bearer\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA)[a-zA-Z0-9._-]{12,}|(?:api[_-]?key|password|authorization|client[_-]?secret|access[_-]?token)["\x27 ]*[:=]\s*["\x27]?[^\s,"\x27}]+|-----BEGIN [A-Z ]*PRIVATE KEY-----)'
)


def safe(s, n=200):
    s = " ".join(SENSITIVE.sub("[redacted]", str(s)).split())
    return s if len(s) <= n else s[: n * 2 // 3] + " … " + s[-n // 3 :]


def normal(s):
    return " ".join(str(s).split()).casefold()


def textof(r):
    parts = [r.get("name", ""), r.get("value", ""), r.get("url", "")]
    return " ".join(dict.fromkeys(x for x in parts if x))


def role(r):
    s = r.get("sub") or r["role"]
    return s.removeprefix("AX")


def stamp(s):
    return hashlib.blake2s(s.encode(), digest_size=8).hexdigest()


@dataclass
class Frame:
    summary: str
    target: object = None
    rows: dict = field(default_factory=dict)
    wins: dict = field(default_factory=dict)
    box: list = field(default_factory=list)
    image: bytes | None = None
    app: str = ""
    evidence: str = ""
    query: str = ""
    focus: dict = field(default_factory=dict)
    source: str = ""
    baseline: list | None = None

    @cached_property
    def positions(self):
        return same_row_hints(self.rows, self.box)

    @cached_property
    def fingerprint(self):
        """Compare the window, independently of control numbering and display filters."""
        prefix = (
            self.app,
            getattr(self.target, "pid", 0),
            getattr(self.target, "win", 0),
        )
        # The full scan remains available when the controller is looking at a
        # filtered list. Never infer a state change from the filter itself.
        rows = self.baseline if self.baseline is not None else self.rows.values()
        if rows:
            title = self.evidence.partition(" | accessibility matches for ")[0]
            title = title.partition(" | Focus: ")[0]
            focus = self.focus.get("selection", ())
            identity = sorted(
                (
                    role(r),
                    textof(r),
                    bool(r.get("focus")),
                    bool(r.get("selected")),
                    bool(r.get("disabled")),
                    r.get("expanded", -1),
                    tuple(round(v / 6) for v in r.get("box", ())),
                )
                for r in rows
            )
            return stamp(repr((prefix, title, focus, identity)))
        if self.image:
            return stamp(
                repr(prefix) + hashlib.blake2s(self.image, digest_size=12).hexdigest()
            )
        return stamp(repr(prefix) + self.summary)


def describe_focus(info):
    if not info:
        return ""
    kind = info.get("kind") or info.get("sub") or info.get("role", "")
    desc = safe(kind.removeprefix("AX"), 50)
    if info.get("tag"):
        desc += " @" + str(info["tag"])
    if info.get("name"):
        desc += " “" + safe(info["name"], 80) + "”"
    if info.get("containers"):
        desc += " in " + safe(" > ".join(info["containers"]), 125)
    if info.get("editable"):
        desc += " [editable"
        if info.get("selection"):
            i, n = info["selection"]
            desc += (", " + str(n) + " selected") if n else (", caret " + str(i))
        desc += "]"
    return desc


def same_row_hints(rows, window=None):
    """Describe repeated controls in relation to nearby, visible static text.

    Accessibility order is often unrelated to display order. Give the model
    relative placement, never a claim about what a control does. Only consider
    rows already selected for this observation. A hint cannot expand a search
    or serve as a handle for a later click.
    """
    kinds = {
        "Button",
        "Link",
        "CheckBox",
        "RadioButton",
        "Switch",
        "PopUpButton",
        "TextField",
        "TextArea",
        "ComboBox",
        "MenuButton",
        "DisclosureTriangle",
    }
    candidates = {}
    anchors = []
    for key, row in rows.items():
        kind = role(row)
        if kind not in kinds and kind not in ("StaticText", "Heading"):
            continue
        box = row.get("box") or ()
        if len(box) != 4 or not all(
            isinstance(a, (int, float)) and math.isfinite(a) for a in box
        ):
            continue
        x, y, w, h = box
        if w <= 0 or h <= 0 or row.get("hidden") or row.get("protected"):
            continue
        if window and len(window) == 4:
            a, b, width, height = window
            if not (a <= x + w / 2 < a + width and b <= y + h / 2 < b + height):
                continue
        if kind in kinds:
            candidates[key] = (kind, normal(row.get("name", "")))
        elif not row.get("editable") and label(row):
            text = safe(label(row), 44)
            if text and "[redacted]" not in text:
                anchors.append((x, y + h / 2, w, h, text))
    if not anchors:
        return {}
    counts = Counter(candidates.values())
    hints = {}
    for key, pair in candidates.items():
        if pair[1] and counts[pair] == 1:
            continue
        x, y, w, h = rows[key]["box"]
        options = []
        for left, cy, width, height, text in anchors:
            # Reject wrapping blocks, separate rows and overlapping text.
            unit = min(h, height)
            if max(h, height) > 2.5 * unit or abs(cy - y - h / 2) > 0.45 * unit:
                continue
            gap = max(x - left - width, left - x - w)
            if 0 <= gap <= 16 * unit:
                options.append((gap, "right" if x > left else "left", text))
        if options:
            options.sort()
            gap, direction, text = options[0]
            if len(options) > 1 and options[1][0] - gap < min(h / 2, 10):
                continue
            hints[key] = f" [{direction} of “{text}”]"
    return hints


def compact(snapshot, query="", chars=4350):
    """Keep IDs local to this snapshot. Prefer focused controls, named interactives and visible context."""
    rows = snapshot["rows"]
    items = []
    q = normal(query)
    focused = next((i for i, r in enumerate(rows) if r.get("focus")), -999)
    for i, r in enumerate(rows):
        name = textof(r)
        kind = role(r)
        if q and q not in normal(name):
            continue
        if (
            not name
            and not r.get("focus")
            and kind
            in (
                "Group",
                "SplitGroup",
                "Image",
                "Toolbar",
                "Column",
                "Row",
                "Cell",
                "List",
                "Table",
                "Unknown",
                "ProgressIndicator",
            )
        ):
            continue
        if kind in (
            "StandardWindow",
            "Window",
            "FullScreenButton",
            "ZoomButton",
            "MinimizeButton",
            "CloseButton",
            "GrowArea",
            "ScrollBar",
        ):
            continue
        if (
            i
            and rows[i - 1].get("name") == name
            and kind == "StaticText"
            and not r.get("focus")
        ):
            continue
        labels = (
            (" *" if r.get("focus") else "")
            + (" selected" if r.get("selected") else "")
            + (" disabled" if r.get("disabled") else "")
            + (
                (" expanded" if r["expanded"] else " collapsed")
                if "expanded" in r
                else ""
            )
        )
        desc = safe(name, 760 if r.get("focus") else 250 if q else 160)
        if r.get("kind") and normal(r["kind"]).replace(" ", "") != normal(kind):
            kind += " (" + safe(r["kind"], 36) + ")"
        if (
            r.get("name")
            and r.get("value")
            and r["role"] in ("AXComboBox", "AXTextField", "AXTextArea")
        ):
            desc = (
                safe(r["name"], 80)
                + " = "
                + safe(r["value"], 700 if r.get("focus") else 180)
            )
        row = f"{kind}{labels} {desc}".strip()
        score = (
            (800 if r.get("focus") else 0)
            + (260 if q else 0)
            + (100 if r.get("selected") else 0)
        )
        score += (
            90
            if kind
            in (
                "TextArea",
                "TextField",
                "SearchField",
                "ComboBox",
                "MenuItem",
                "Heading",
                "TabButton",
                "PopUpButton",
            )
            else 35
            if kind in ("Button", "Link", "CheckBox", "RadioButton")
            else 0
        )
        score += 55 if abs(i - focused) < 9 else 0
        score += 22 if i < 18 or i > len(rows) - 25 else 0
        if r.get("disabled"):
            score -= 30
        items.append((score, i, row, r))
    kept = []
    n = 0
    for _, i, desc, r in sorted(items, key=lambda item: -item[0]):
        if n + len(desc) + 5 <= chars:
            kept.append((i, desc, r))
            n += len(desc) + 5
    kept.sort(key=lambda v: v[0])
    ids = {i: r for i, (_, d, r) in enumerate(kept, 1)}
    lines = [f"{i} {d}" for i, (_, d, r) in enumerate(kept, 1)]
    hints = same_row_hints(ids, snapshot.get("box"))
    # Preserve every selected control and its ID, even on a crowded screen.
    if n + sum(map(len, hints.values())) <= chars:
        for key, hint in hints.items():
            lines[key - 1] += hint
    body = "\n".join(lines)
    if len(items) > len(kept) or snapshot.get("truncated"):
        body += "\n[partial; use find or image]"
    return ids, body


def process_table(m, order="cpu", duration=0.32):
    """A read-only process table. The model chooses what to inspect and how to interpret it."""
    before = m("sample")
    start = time.monotonic()
    apps = {a["pid"]: a["name"] for a in m("apps")}
    while time.monotonic() - start < duration:
        m.check()
        time.sleep(min(0.02, max(0, duration - time.monotonic() + start)))
    after = m("sample")
    dt = after["time"] - before["time"]
    if dt <= 0:
        raise Blocked("No sampling interval")
    prior = {r[0]: r for r in before["rows"]}
    data = {r[0]: r for r in after["rows"]}
    out = []
    for pid, ppid, name, mem, t, physical, born in data.values():
        last = prior.get(pid)
        if (
            not last
            or last[6] != born
            or last[2] != name
            or last[5] != physical
            or t < last[4]
        ):
            continue
        p = pid
        seen = set()
        while p > 1 and p not in seen and p not in apps and p in data:
            seen.add(p)
            p = data[p][1]
        out.append(
            dict(
                pid=pid,
                parent=ppid,
                name=safe(name, 70),
                memory=mem / 1048576,
                physical=physical,
                cpu=100 * (t - last[4]) / 1e9 / dt,
                app=apps.get(p, ""),
            )
        )
    key = order or "cpu"
    out.sort(key=lambda r: r[key], reverse=key in ("cpu", "memory"))
    h = f"Process table, sorted by {key}. {len(out)} processes over {dt:.2f}s. CPU % of one core; memory physical footprint MiB (~RSS if marked).\nPID PPID CPU% MiB process [GUI owner]"
    return (
        h
        + "\n"
        + "\n".join(
            f"{x['pid']} {x['parent']} {x['cpu']:.1f} {'' if x['physical'] else '~'}{x['memory']:.1f} {x['name']} [{x['app'] or 'no GUI owner'}]"
            for x in out[:18]
        )
    )


class Desktop:
    def __init__(
        self, check=lambda: None, visual=True, edge=1152, guard=None, driver=None
    ):
        self.m = (driver or Mac)(check)
        self.check = check
        self.visual = visual
        self.edge = edge
        self.guard = guard or (lambda *a: None)
        self.visited = set()
        self.pid = None
        self.name = ""
        self.t = None
        self.wins = {}
        self.after = ""
        self.query = ""
        self.more = ""
        self.last = None
        self.active_since = 0
        self.captured = None
        self.source = ""
        self.copied = None
        self.paste_stale = False
        self.resumed_window = None

    def reconnect(self, pid, number):
        """Require the same visible window and acquire a new turn-local AX handle."""
        try:
            handle = self.m("resumeWindow", pid=pid, number=number)["win"]
            if handle:
                self.bind(pid)
                self.resumed_window = handle
                return True
        except Blocked:
            self.pid = None
        return False

    def release_capture(self):
        if self.captured is not None:
            try:
                self.captured.call("releaseFrame")
            except Blocked:
                pass
            self.captured = None

    def close(self, final=None):
        target = final.target if final else None
        hint = {}
        if target and target.win and target.pid == self.pid:
            hint = dict(lastOwner=target.pid, lastWindow=target.win)
        number = self.m("clear", **hint).get("number")
        self.copied = None
        return (target.pid, number) if hint and number else None

    def inventory(self):
        apps = self.m("apps")
        pid = self.m("front")["pid"]

        def fmt(a):
            name = a["name"]
            suffix = a["bundle"].split(".")[-1]
            if norm(suffix) != norm(name) and suffix.isalpha() and len(suffix) > 2:
                name += " (" + suffix + ")"
            return safe(name, 65)

        return Frame(
            "Desktop. Front: "
            + next((fmt(a) for a in apps if a["pid"] == pid), "none")
            + ". Running: "
            + ", ".join(fmt(a) for a in apps)[:1600]
            + ". Use see to inspect current window, app to switch, or list APP."
        )

    def bind(self, pid, enable=True):
        if not pid:
            raise Blocked("No foreground app")
        self.name = next((a["name"] for a in self.m("apps") if a["pid"] == pid), "")
        self.guard("observe", self.name, pid, None)
        if pid != self.pid:
            self.release_capture()
        self.pid = pid
        if enable and pid not in self.visited:
            self.m("enable", pid=pid)
            self.visited.add(pid)
        self.active_since = time.monotonic()

    def window_list(self, name):
        a = self.m.app(name) if name else None
        if name and not a:
            raise Blocked("App not running")
        pid = a["pid"] if a else self.pid or self.m("front")["pid"]
        label = (
            a["name"]
            if a
            else next((x["name"] for x in self.m("apps") if x["pid"] == pid), "")
        )
        self.guard("observe", label, pid, None)
        wins = self.m("windows", pid=pid)
        self.wins = {w["win"]: (pid, w) for w in wins}
        return (
            "Windows of "
            + label
            + ":\n"
            + (
                "\n".join(
                    f"W{w['win']} {'front ' if w['focused'] else ''}{'minimized ' if w['minimized'] else ''}{'edited ' if w['edited'] else ''}{'has sheet ' if w['sheets'] else ''}{safe(w['title'], 145)}"
                    for w in wins[:60]
                )
                or "(none)"
            )
        )

    def observe(self, kind="auto", query=""):
        self.check()
        if kind == "inventory":
            return self.inventory()
        if kind == "only":
            target = None
            info = {}
            if self.pid and self.t and self.t.pid == self.pid:
                a = self.m("active", pid=self.pid)
                if a["current"] and a["win"] == self.t.win:
                    target = self.t
                    try:
                        info = target.info(240) if target.win else {}
                    except Blocked:
                        pass
            context = (
                (
                    "\nActive window: "
                    + safe(self.name)
                    + " W"
                    + str(target.win)
                    + (" | Focus: " + describe_focus(info) if info else "")
                )
                if target
                else "\nNo active input target. Use see or app before typing."
            )
            f = Frame(
                self.more + context,
                target=target,
                wins=self.wins,
                evidence=self.more[:1150],
                app=self.name,
                source=self.source,
                focus=info,
            )
            self.more = ""
            return f
        if not self.pid:
            if kind == "auto":
                return self.inventory()
            self.bind(self.m("front")["pid"])
        expected, self.resumed_window = self.resumed_window, None
        a = self.m("active", pid=self.pid)
        if not a["current"] or (expected is not None and a["win"] != expected):
            self.release_capture()
            self.t = None
            self.pid = None
            state = self.inventory()
            state.summary = "Focus moved. " + state.summary
            return state
        if self.captured and self.captured.win != a["win"]:
            self.release_capture()
        t = Target(self.m, self.pid, a["win"])
        self.t = t
        self.guard("observe", self.name, self.pid, t)
        if not t.win:
            return Frame(
                self.name + " front; no window. Use list, menus, or an app shortcut.",
                target=t,
                app=self.name,
            )
        visual = kind == "image" and self.visual
        limits = (3500, 1400) if query else ((260, 260) if visual else (880, 600))
        s = t.scan(limit=limits[0], text=True, chars=limits[1])
        header = f"{safe(self.name)} W{t.win} {safe(s['title'], 120)}" + (
            " [sheet]" if s["sheet"] else ""
        )
        rows, body = compact(s, query, 1500 if visual else 4200)
        if query:
            header += " | accessibility matches for " + safe(query, 90)
        if not rows and query:
            body += "\nNo match in scanned tree."
        info = {}
        try:
            info = t.info(380)
        except Blocked:
            pass
        if info:
            header += " | Focus: " + describe_focus(info)
            if not any(r.get("focus") for r in rows.values()) and info.get("value"):
                header += " = " + safe(info["value"], 220)
        f = Frame(
            header + "\n" + body,
            t,
            rows,
            self.wins,
            s["box"],
            app=self.name,
            evidence=header,
            query=query,
            focus=info,
            baseline=s["rows"] if not s["truncated"] else None,
        )
        if kind == "image" and not self.visual:
            f.summary += "\nVisual capture disabled. Use native controls."
        if visual or (
            self.visual
            and not query
            and not rows
            and not s["truncated"]
            and time.monotonic() - self.active_since > 0.12
        ):
            if self.m("protected", pid=t.pid, win=t.win)["protected"]:
                f.summary += "\nSecure field; manual input required."
            else:
                try:
                    f.image, f.box = t.image(self.edge)
                    self.captured = t
                    f.summary += "\nImage of this window. Use normalized X Y in [0,1000] (independent axes)."
                except Blocked as e:
                    f.summary += "\nImage unavailable: " + str(e)
        self.last = f
        return f

    def execute(self, c, f):
        """Perform one primitive. The next observation is always requested by the controller."""
        op, arg = c.op, c.arg
        t = f.target
        m = self.m
        self.check()
        self.guard(c, self.name, self.pid, f)
        self.query = ""
        self.more = ""
        self.source = op
        if op == "app":
            self.guard("activate", arg, None, None)
            self.t = m.activate(arg)
            self.bind(self.t.pid)
            return "Foreground confirmed: " + self.name, "auto"
        if op == "raise":
            pair = self.wins.get(int(arg))
            if not pair:
                raise Blocked("Unknown window id. List windows again.")
            pid, w = pair
            self.guard("raise", w["title"], pid, w)
            self.t = m.raise_window(pid, int(arg))
            self.bind(pid)
            return "Focused W" + arg, "auto"
        if op == "list":
            self.more = self.window_list(arg)
            return "Read windows", "only"
        if op == "dock":
            items = m("dock")
            self.more = (
                "Dock labels (blank badge means no count visible):\n"
                + "\n".join(
                    safe(i["title"], 80)
                    + (" [badge: " + safe(i["badge"], 45) + "]" if i["badge"] else "")
                    for i in items
                    if i["title"]
                )[:2800]
            )
            return "Read Dock", "only"
        if op == "processes":
            self.more = process_table(m, arg)
            return "Read system table", "only"
        if op == "wait":
            end = time.monotonic() + min(int(arg or "250"), 5000) / 1000
            while time.monotonic() < end:
                self.check()
                time.sleep(0.012)
            return "Waited", "auto"
        if op == "see":
            self.bind(m("front")["pid"])
            return "Current window", "auto"
        if op == "image":
            return "Requested image", "image"
        if op == "find":
            self.query = arg
            return "Search for " + safe(arg, 60), "find"
        if op in ("menu", "menus"):
            pid = self.pid or m("front")["pid"]
            path = [s.strip() for s in arg.split(">") if s.strip()]
            if op == "menu" and not path:
                raise Blocked("Missing menu path")
            data = m(op, pid=pid, path=path)
            if op == "menus":
                self.more = (
                    "Menus: "
                    + " | ".join(
                        safe(i["name"], 110)
                        + (" [disabled]" if not i["enabled"] else "")
                        for i in data
                    )[:3000]
                )
                return "Read menu", "only"
            return "Menu invoked", "auto"
        if not t:
            raise Blocked("No current window reference. Use see or app.")
        if op == "set":
            n, _, value = arg.partition(" ")
            r = f.rows.get(int(n))
            if not r or r["role"] not in ("AXTextField", "AXComboBox", "AXTextArea"):
                raise Blocked("Select an editable field in the latest observation")
            old = t.call("read", id=r["id"])["value"]
            if len(old) > 500 or "\n" in old or SENSITIVE.search(old):
                raise Blocked("Target contains a document or protected data")
            if old != r.get("value", "") and old != r.get("name", ""):
                raise Blocked("Field has changed or is truncated")
            if old != value:
                t.call("set", id=r["id"], text=value, original=old)
            if not m.until(lambda: t.call("read", id=r["id"])["value"] == value, 0.44):
                raise Blocked("Check value before retry")
            return "Read back " + safe(r.get("name") or role(r), 65) + " = " + safe(
                value, 125
            ) + " in " + self.name + " W" + str(t.win) + (
                " via AXValue" if old != value else " (already matched)"
            ), "auto"
        if op in ("press", "tap", "focus", "read", "copy"):
            r = f.rows.get(int(arg))
            if not r:
                raise Blocked("Control id not in current observation")
            desc = safe(label(r), 66)
            if op == "tap":
                if not r.get("box") or r.get("disabled"):
                    raise Blocked("Control missing bounds or disabled")
                via = t.call("tap", id=r["id"], box=r["box"])["via"]
                return "Clicked " + desc + " via " + via, "auto"
            if op == "press":
                via = t.press(r).get("via", "accessibility")
                return "Pressed " + desc + " via " + via, "auto"
            if op == "focus":
                t.focus(r)
                status = t.info(160)
                return "Focus now: " + describe_focus(status), "auto"
            value = t.call("read", id=r["id"])
            text = r.get("url") or value.get("value") or value.get("name", "")
            if not text:
                raise Missing("No text on that control")
            if op == "read":
                self.more = "Value of " + desc + ": " + safe(text, 4200)
                return "Read control", "only"
            m("clipboard", value=text)
            self.copied = text
            self.paste_stale = False
            return "Clipboard verified: " + safe(text, 190), "auto"
        if op == "key":
            keycode, mods = keys(arg)
            if keycode == 9 and mods & (1 << 20) and self.paste_stale:
                raise Blocked(
                    "Clipboard may have changed during the conversation. Copy again before pasting."
                )
            if (
                keycode == 9
                and mods & (1 << 20)
                and self.copied is not None
                and not t.call("pastecheck", expected=self.copied)["valid"]
            ):
                raise Blocked(
                    "Clipboard changed since copying. Recheck the source before pasting."
                )
            expected = f.focus.get("tag") if keycode in (9, 36, 51, 117) else None
            t.key(arg, expected=expected)
            if keycode == 8 and mods & (1 << 20):
                self.copied = None
                self.paste_stale = False
            return "Key " + arg, "auto"
        if op in ("type", "input"):
            before = t.info(32768)
            token = before.get("tag")
            if f.focus.get("tag") and token != f.focus["tag"]:
                raise Blocked("The focused field changed since observation")

            def contents():
                return t.scan(limit=2400, text=True, chars=min(16000, len(arg) + 4000))

            # Rendered-only editors sometimes expose no caret or readable value.
            baseline = f.baseline
            if baseline is None and not before.get("selection"):
                scan = contents()
                if not scan.get("truncated"):
                    baseline = scan["rows"]
            result = t.write(arg, keys=op == "input", expected=token)
            self.m("fence")
            try:
                for delay in (0, 0.027, 0.079):
                    if delay:
                        time.sleep(delay)
                    info = t.info(32768)
                    if insertion(before, info, arg):
                        return f"Confirmed {len(arg)} characters in " + describe_focus(
                            info
                        ) + " via " + result["via"] + " (field readback only)", "auto"
                    if token and info.get("tag") != token:
                        break
                if baseline is not None and arg.strip():
                    after = contents()
                    if rendered(after["rows"], arg) > rendered(baseline, arg):
                        return "New text rendered in " + self.name + " W" + str(
                            t.win
                        ) + " after " + result[
                            "via"
                        ] + ". Verify destination and persistence.", "auto"
            except Blocked as e:
                raise Blocked(
                    "Dispatched input. State changed before verification: " + str(e)
                )
            raise Blocked(
                "Input delivered but exact changes not confirmed. Check destination and contents before editing again."
            )
        if op in ("click", "double", "right", "move", "drag", "scroll"):
            if op == "scroll":
                bits = arg.split()
                vertical = bits[0] in ("up", "down")
                amount = min(40, int(bits[1]) if len(bits) > 1 else 5) * (
                    1 if bits[0] in ("up", "left") else -1
                )
                x, y = map(int, bits[2:]) if len(bits) == 4 else (500, 500)
                t.call(
                    "gesture",
                    kind=op,
                    box=f.box,
                    x=x / 1000,
                    y=y / 1000,
                    dx=0 if vertical else amount,
                    dy=amount if vertical else 0,
                )
            else:
                if not f.image:
                    raise Blocked("Request image before using coordinates")
                x, y, *extra = [min(0.999, float(v) / 1000) for v in arg.split()]
                if op in ("click", "double"):
                    via = t.call(
                        "point", box=f.box, x=x, y=y, double=op == "double"
                    ).get("via", "Quartz")
                    return op + " " + arg + " via " + via, "auto"
                else:
                    t.call(
                        "gesture",
                        kind=op,
                        box=f.box,
                        x=x,
                        y=y,
                        ex=extra[0] if extra else x,
                        ey=extra[1] if extra else y,
                    )
            return op + " " + arg, "auto"
        raise Blocked("Unsupported command")
