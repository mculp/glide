"""Small native interface. App and window identities come from macOS."""

import base64
import ctypes
import json
import pathlib
import sys
import threading
import time


class Blocked(Exception):
    pass


class Missing(Blocked):
    pass


class Stopped(Exception):
    pass


CODES = (
    dict(zip("asdfhgzxcv", range(10)))
    | dict(zip("bqweryt123465=97-80]ou[ip", range(11, 36)))
    | {
        "return": 36,
        "enter": 36,
        "l": 37,
        "j": 38,
        "'": 39,
        "k": 40,
        ";": 41,
        "\\": 42,
        ",": 43,
        "/": 44,
        "n": 45,
        "m": 46,
        ".": 47,
        "tab": 48,
        "space": 49,
        "`": 50,
        "delete": 51,
        "backspace": 51,
        "esc": 53,
        "escape": 53,
        "home": 115,
        "end": 119,
        "pageup": 116,
        "pagedown": 121,
        "left": 123,
        "right": 124,
        "down": 125,
        "up": 126,
        "forwarddelete": 117,
        "-": 27,
    }
)
CODES.update(
    zip(
        ("f" + str(i) for i in range(1, 13)),
        [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111],
    )
)
FLAGS = {
    "cmd": 1 << 20,
    "command": 1 << 20,
    "ctrl": 1 << 18,
    "control": 1 << 18,
    "alt": 1 << 19,
    "option": 1 << 19,
    "shift": 1 << 17,
}


def norm(s):
    return " ".join(str(s).casefold().replace("…", "").split()).strip(" .")


def label(r):
    return r.get("name") or r.get("value", "")


def keys(chord):
    chord = (
        chord.lower()
        .replace("⌘", "cmd+")
        .replace("⇧", "shift+")
        .replace("⌥", "alt+")
        .strip()
    )
    if chord.endswith("++"):
        chord = chord[:-1] + "shift+="
    *mods, key = chord.split("+")
    if key not in CODES or any(m not in FLAGS for m in mods):
        raise Blocked("Unknown key chord")
    flags = 0
    for m in mods:
        flags |= FLAGS[m]
    return CODES[key], flags


class Mac:
    def __init__(self, check=lambda: None):
        # In the Mac app the driver is linked directly into the signed worker.
        self.lib = ctypes.CDLL(
            None if getattr(sys, "_glide_app", False)
            else str(pathlib.Path(__file__).with_name("glide.dylib"))
        )
        self.lib.glideInterrupt.argtypes = [ctypes.c_bool]
        self.lib.glideInterrupt.restype = None
        self.lib.glideJSON.restype = ctypes.c_char_p
        self.lib.glideJSON.argtypes = [ctypes.c_char_p]
        self.check = check
        self.owner = threading.get_ident()

    def interrupt(self, value):
        self.lib.glideInterrupt(value)

    def __call__(self, op, **kwargs):
        if threading.get_ident() != self.owner:
            raise RuntimeError("AX must run on the executor thread")
        if op != "clear":
            self.check()
        result = json.loads(
            self.lib.glideJSON(json.dumps(dict(op=op, **kwargs)).encode())
        )
        if isinstance(result, dict) and "error" in result:
            raise Blocked(result["error"])
        return result

    def app(self, name):
        s = norm(name)
        apps = self("apps")
        exact = [a for a in apps if norm(a["bundle"]) == s or norm(a["name"]) == s]
        options = exact or [a for a in apps if norm(a["bundle"].split(".")[-1]) == s]
        if len(options) > 1:
            raise Blocked("Multiple apps match. Use an exact bundle identifier.")
        return options[0] if options else None

    def until(self, fn, timeout=1.5, interval=0.018):
        end = time.monotonic() + timeout
        while True:
            self.check()
            answer = fn()
            if answer:
                return answer
            if time.monotonic() >= end:
                raise Missing("Expected state did not appear")
            time.sleep(interval)

    def activate(self, name, url=""):
        found = self.app(name)
        bundle = found and found["bundle"] or name
        if url or not found or not self("windows", pid=found["pid"]):
            pid = self("launch", name=bundle, url=url)["pid"]
        else:
            pid = found["pid"]
        return self.raise_window(pid)

    def raise_window(self, pid, win=None):
        if win:
            self("raise", pid=pid, win=win)
        elif self("front")["pid"] != pid:
            self("activate", pid=pid)
        self("enable", pid=pid)

        def state():
            a = self("active", pid=pid)
            if a["current"] and (win is None or a["win"] == win):
                return Target(self, pid, a["win"])

        try:
            return self.until(state, 0.42)
        except Missing:
            if win:
                self("raise", pid=pid, win=win)
            else:
                a = next((x for x in self("apps") if x["pid"] == pid), None)
                if not a:
                    raise
                self("launch", name=a["bundle"] or a["name"])
            return self.until(state, 1.8)


class Target:
    def __init__(self, mac, pid, win):
        self.mac = mac
        self.pid = pid
        self.win = win

    def call(self, op, **args):
        return self.mac(op, pid=self.pid, win=self.win, **args)

    def scan(self, limit=780, chars=240, text=False, find=""):
        return self.call("scan", limit=limit, chars=chars, text=text, find=find)

    def key(self, chord, expected=None):
        code, flags = keys(chord)
        opts = dict(expectedFocus=expected) if expected is not None else {}
        return self.call("key", code=code, flags=flags, **opts)

    def write(self, text, keys=False, expected=None):
        opts = dict(expectedFocus=expected) if expected is not None else {}
        return self.call("write", text=text, keys=keys, **opts)

    def image(self, edge=1120):
        d = self.call("image", edge=edge)
        return base64.b64decode(d["jpeg"]), d["box"]

    def press(self, row):
        return self.call("press", id=row["id"], pointer=True)

    def focus(self, row):
        return self.call("focus", id=row["id"])

    def info(self, chars=512):
        return self.call("focusInfo", chars=chars)
