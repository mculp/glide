"""Reproduce the on-device input test with disposable AppKit windows.
Manual use only. --build-only has no UI. --foreground takes keyboard focus.
Add --model with --foreground for the optional paid task using generated data.
No file, window or application names can be supplied as arguments.
"""

import argparse
import ctypes
import json
import plistlib
import secrets
import shutil
import subprocess as sp
import sys
import tempfile
import threading
import time
from pathlib import Path

source = Path(__file__).resolve().parent
sys.path.insert(0, str(source.parent / "engine"))
from agent import Agent, Config, Models, Signals
from background import BackgroundDesktop, BackgroundMac
from desktop import Frame
from feedback import annotation
from mac import Blocked, Mac, Target
from metrics import build_id
from protocol import parse
from safety import Escape

born = 0.0
records = []


def log(phase, **kw):
    event = dict(phase=phase, elapsed=round(time.monotonic() - born, 3), **kw)
    records.append(event)
    print(json.dumps(event), flush=True)


def ms(t):
    return round((time.monotonic() - t) * 1000, 1)


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
cg.CGEventCreate.argtypes = [ctypes.c_void_p]
cg.CGEventCreate.restype = ctypes.c_void_p
cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
cg.CGEventGetLocation.restype = CGPoint
cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
cf.CFRelease.argtypes = [ctypes.c_void_p]
cf.CFRelease.restype = None


def mouse():
    event = cg.CGEventCreate(None)
    point = cg.CGEventGetLocation(event)
    cf.CFRelease(event)
    return point.x, point.y


nonce = secrets.token_hex(3)
label = "Fern " + str(secrets.randbelow(8999) + 1000)
ref = "R" + str(secrets.randbelow(8999) + 1000)
code = str(secrets.randbelow(89999) + 10000)
procs = []
sig = Signals()


def poll(fn, maxsec=2):
    end = time.monotonic() + maxsec
    while True:
        sig.check()
        value = fn()
        if value:
            return value
        if time.monotonic() >= end:
            return False
        time.sleep(0.016)


def cap():
    if time.monotonic() - born > 44:
        sig.stop_now()
    sig.gate()


def launch(path, *args):
    p = sp.Popen(
        [str(path), *args],
        stdout=sp.PIPE,
        stdin=sp.PIPE,
        stderr=sp.DEVNULL,
        text=True,
        bufsize=1,
    )
    procs.append(p)
    return p


def fixture(name):
    start = time.monotonic()
    p = launch(
        here / (name + ".app") / "Contents" / "MacOS" / name, nonce, label, ref, code
    )
    p.state = {}

    def receive():
        for line in p.stdout:
            p.state = json.loads(line)

    threading.Thread(target=receive, daemon=True).start()
    assert poll(
        lambda: p.state.get("ready") and p.state.get("key") and p.state.get("active"), 6
    ), name + " failed"
    role = "receiver" if name == "Glide Scratchpad" else "target"

    def state():
        ax = desk("active", pid=p.pid)
        top = desk("front")["pid"]
        checks = dict(
            workspace=p.state.get("workspace"),
            active=p.state.get("active"),
            key=p.state.get("key"),
            app_ax=ax.get("current", False),
            window_ax=bool(ax.get("win")),
            global_ax=top == p.pid,
            global_none=not top,
        )
        return checks

    initial = state()
    log("launch_" + role, ms=ms(start), **initial)

    def agreed():
        v = state()
        return all(flag for key, flag in v.items() if key != "global_none")

    if not poll(agreed, 0.25) and p.poll() is None:
        desk("activate", pid=p.pid)
        log("activate_" + role, ms=ms(start))
    if not poll(agreed, 2.3):
        log("focus_unconfirmed_" + role, ms=ms(start), **state())
        raise RuntimeError("No AX consensus")
    log("ready_" + role, ms=ms(start), **state())
    return p


def alive():
    if (
        back.poll() is not None
        or desk("front")["pid"] != front.pid
        or front.poll() is not None
    ):
        raise RuntimeError("Fixture focus changed")
    cap()


def syncMark(args):
    g.stdin.write(json.dumps(args) + "\n")
    g.stdin.flush()
    import select

    assert select.select([g.stdout], [], [], 2)[0], "Marker timeout"
    result = json.loads(g.stdout.readline())
    return result


def driver():
    if back.poll() != None:
        raise RuntimeError()
    win = desk.until(lambda: desk("windows", pid=back.pid), 2)
    assert len(win) == 1 and nonce in win[0]["title"]
    t = Target(desk, back.pid, win[0]["win"])
    s = t.scan(text=True)
    controls = {r["name"]: r for r in s["rows"] if r.get("name")}
    controls.update(
        {
            r["name"]: r
            for r in s["rows"]
            if r.get("name") and r["role"] in ("AXButton", "AXTextField")
        }
    )
    keys = [r["role"] for r in controls.values()]
    log(
        "window",
        roles=keys,
        identified=all(
            k in controls
            for k in ("Check entries", "Label", "Driver sample", "Reference")
        ),
    )
    row = controls["Check entries"]
    number = t.call("windowNumber")["number"]
    assert (
        number and number == back.state["number"] and desk("front")["pid"] == back.pid
    )
    f = Frame(
        "Synthetic controls",
        target=t,
        app="Glide Workbench",
        box=s["box"],
        rows={1: row, 2: controls["Label"], 3: controls["Reference"]},
    )
    mark = annotation(
        f, parse("point 2,3 These are the two fields I’ll update."), number
    )
    m0 = mouse()
    result = syncMark(mark)
    log("marker", **result)
    btn = annotation(f, parse("point 1 Confirm"), number)
    p = btn["point"]
    log("cursor", **syncMark({"aim": p}))
    sig.wait(0.58)
    a, b, w, h = s["box"]
    assert back.poll() is None and desk("front")["pid"] == back.pid
    expected = back.state["steps"] + 1
    start = time.monotonic()
    try:
        response = t.call(
            "point", box=s["box"], x=(p[0] - a) / w, y=(p[1] - b) / h, double=False
        )
        confirmed = bool(poll(lambda: back.state["steps"] == expected, 0.82))
        log(
            "quartz",
            route=response.get("via"),
            confirmed=confirmed,
            response_ms=ms(start),
            motion=mouse() != m0,
            focused=desk("front")["pid"] == back.pid,
        )
    except Blocked as e:
        log("quartz", error=str(e))
    syncMark({})
    if (
        back.state["steps"] != expected
        and back.poll() is None
        and desk("front")["pid"] == back.pid
    ):
        start = time.monotonic()
        try:
            t.call(
                "point", box=s["box"], x=(p[0] - a) / w, y=(p[1] - b) / h, double=False
            )
            log(
                "quartz_clear",
                confirmed=bool(poll(lambda: back.state["steps"] == expected, 0.82)),
                ms=ms(start),
                motion=mouse() != m0,
            )
        except Blocked as e:
            log("quartz_clear", error=str(e))
    if back.poll() is None and desk("front")["pid"] == back.pid:
        fresh = next(
            r
            for r in t.scan(text=True)["rows"]
            if r.get("name") == "Check entries" and r["role"] == "AXButton"
        )
        expected = back.state["steps"] + 1
        start = time.monotonic()
        try:
            response = t.call("tap", id=fresh["id"], box=fresh["box"])
            log(
                "precise",
                route=response.get("via"),
                confirmed=bool(poll(lambda: back.state["steps"] == expected, 0.82)),
                ms=ms(start),
                motion=mouse() != m0,
            )
        except Blocked as e:
            log("precise", error=str(e)[:110])
    if (
        back.state["steps"] == 2
        and back.poll() is None
        and desk("front")["pid"] == back.pid
    ):
        back.stdin.write("shift\n")
        back.stdin.flush()
        assert poll(lambda: back.state.get("repositioned"), 0.7)
        sig.wait(0.12)
        shifted = t.scan(text=True)
        assert shifted["box"] != s["box"] and t.call("windowNumber")["number"] == number
        by_name = {
            r["name"]: r
            for r in shifted["rows"]
            if r.get("name") and r["role"] in ("AXTextField", "AXButton")
        }
        f = Frame(
            "Synthetic controls",
            target=t,
            app="Glide Workbench",
            box=shifted["box"],
            rows={
                1: by_name["Check entries"],
                2: by_name["Label"],
                3: by_name["Reference"],
            },
        )
        mark = annotation(
            f, parse("point 2,3 These are the two fields I’ll update."), number
        )
        syncMark(mark)
        btn = annotation(f, parse("point 1 Confirm"), number)
        log("moved_cursor", **syncMark({"aim": btn["point"]}))
        sig.wait(0.22)
        start = time.monotonic()
        assert back.poll() is None and desk("front")["pid"] == back.pid
        try:
            response = t.call(
                "tap",
                id=by_name["Check entries"]["id"],
                box=by_name["Check entries"]["box"],
            )
            log(
                "relocated",
                route=response.get("via"),
                confirmed=bool(poll(lambda: back.state["steps"] == 3, 0.82)),
                ms=ms(start),
                motion=mouse() != m0,
            )
        except Blocked as e:
            log("relocated", error=str(e)[:110])
    sig.wait(0.094)
    log(
        "pointer_delivery",
        **{
            k: back.state[k]
            for k in (
                "downs",
                "buttonHits",
                "inWindow",
                "steps",
                "distance",
                "nearX",
                "nearY",
                "repositioned",
            )
        },
    )
    syncMark(mark)
    return number


def scoped():
    class Scope(BackgroundMac):
        def __call__(self, op, **kwargs):
            cap()
            if (
                back.poll() is not None
                or kwargs.get("pid", back.pid) != back.pid
                or kwargs.get("lastOwner", back.pid) != back.pid
            ):
                raise RuntimeError("out of scope")
            if op in {"sample", "dock", "clipboard"}:
                raise Blocked("Not in the test")
            value = super().__call__(op, **kwargs)
            if op == "apps":
                return [a for a in value if a["pid"] == back.pid]
            return value

        def select(self, pid, *args, **kwargs):
            if back.poll() != None or pid != back.pid:
                raise RuntimeError("not the fixture")
            return super().select(pid, *args, **kwargs)

    def guard(what, name, pid, *extra):
        if pid and pid != back.pid:
            raise RuntimeError()
        alive()

    from unittest.mock import patch

    with patch("background.BackgroundMac", Scope):
        d = BackgroundDesktop(check=cap, visual=False, guard=guard)
    return d


def checkNative():
    d = scoped()
    try:
        t = d.m.select(back.pid, number=number)
        d.bind(t.pid)

        def view():
            alive()
            f = d.observe()
            assert f.target and f.target.win == t.win
            return f

        def ident(f, name):
            return next(
                str(k)
                for k, r in f.rows.items()
                if r.get("name") == name
                and r.get("role") in {"AXTextField", "AXButton"}
            )

        def change(name, arg):
            f = view()
            old = front.state.get("dots", 0)
            at = time.monotonic()
            try:
                result, mode = d.execute(parse(arg.format(id=ident(f, name))), f)
                after = view()
                read = after.rows[int(ident(after, name))].get("value", "")
                log(
                    "background_" + arg.split()[0],
                    verified=(
                        read == (nonce + "-2" if arg.startswith("set") else nonce)
                    )
                    if "focus" not in arg
                    else bool(after.focus.get("tag")),
                    result="insert"
                    if "AXSelectedText" in result
                    else "value"
                    if "AXValue" in result
                    else "other",
                    ms=ms(at),
                    dots=front.state.get("dots", 0) - old,
                )
                return read
            except Exception as e:
                log(
                    "background_" + arg.split()[0],
                    error=str(e)[:120] if isinstance(e, Blocked) else type(e).__name__,
                )
                return None

        f = view()
        got = change("Driver sample", "focus {id}")
        if got is not None:
            written = change("Driver sample", "type " + nonce)
            log("insertion_readback", expected=written == nonce)
        updated = change("Driver sample", "set {id} " + nonce + "-2")
        log("replacement_readback", expected=updated == nonce + "-2")
        target = int(ident(f, "Check entries"))
        prev = back.state["steps"]
        at = time.monotonic()
        try:
            d.execute(parse("press " + str(target)), view())
            ok = bool(poll(lambda: back.state["steps"] == prev + 1, 1))
            log("bg_button", verified=ok, ms=ms(at))
        except Exception as e:
            log(
                "bg_button",
                error=str(e)[:120] if isinstance(e, Blocked) else type(e).__name__,
            )
        alive()
        f = view()
        saved = d.close(f)
        if saved:
            d = scoped()
            same = d.reconnect(*saved) and bool(d.observe().target)
        else:
            same = False
        log("reconnect", same=same)
    finally:
        d.close()


def runModel():
    d = scoped()
    models = Models()
    signals = Signals()
    signals.stop = sig.stop
    ops = []

    def record(e):
        if e["event"] == "attempt":
            ops.append(e["op"])
        if (
            e["event"] == "aim"
            and e.get("window")
            and e["window"]["pid"] == back.pid
            and e["window"]["number"] == number
            and g.poll() == None
        ):
            live = syncMark(dict(aim=e["point"], window=e["window"]))
            log("bg_cursor", **live)

    try:
        agent = Agent(
            Config(
                visual=False, background=True, guidance=True, budget=0.035, max_calls=12
            ),
            desktop=d,
            models=models,
            signals=signals,
            emit=record,
        )
        req = f'In Glide Workbench put "{label}" into Label and "{ref}" into Reference. Check the entries once and tell me the receipt number. Leave the driver sample alone.'
        before_steps = back.state["steps"]
        answer, m = agent.run(req)
        log(
            "durations",
            spans=[
                {
                    k: e[k]
                    for k in ("event", "at", "ms", "op", "reason", "ok", "turn")
                    if k in e
                }
                for e in agent.timeline
                if e["event"] in ("observe", "inference", "inspect", "action")
            ],
        )
        poll(lambda: back.state.get("correct", 0) > 0, 0.3)
        inputs = [
            a
            for a in agent.actions
            if a["op"] in {"press", "type", "input", "set"} and a["ok"]
        ]
        log(
            "target_writes",
            at=[a["at"] for a in inputs],
            turns=[a["turn"] for a in inputs],
            press_count=back.state["steps"] - before_steps,
        )
        log(
            "agent",
            ops=ops,
            verified=m["verified"],
            correct=back.state["steps"] == before_steps + 1
            and back.state["correct"] == 1
            and back.state["refOK"]
            and back.state["labelOK"]
            and code in answer,
            result=m["reason"],
            calls=m["calls"],
            usd=m["usd"],
            unpriced=m["unpriced"],
            median=m["action_gap_p50"],
            start=m["first_action_ms"],
            decision=m["decision_gap_p50"],
            ms=m["wall_ms"],
        )
        if agent.continuation:
            from cli import Bridge

            bridge = Bridge(True)
            bridge.models = models
            bridge.pending = ("synthetic", "quick", agent.continuation)
            result = {}
            bridge.send = lambda e, **kw: result.update(kw)
            counts = back.state["steps"]
            t = time.monotonic()
            bridge.handle(
                dict(
                    op="chat",
                    continuation="synthetic",
                    profile="quick",
                    task="Which button did you use? What evidence did it return? Don't take any actions.",
                )
            )
            log(
                "chat",
                named="check entries" in result.get("text", "").lower(),
                receipt=code in result.get("text", ""),
                held=back.state["steps"] == counts,
                usd=result.get("task_chat_usd"),
                ms=ms(t),
            )
    finally:
        models.close()


def report(name, f):
    try:
        f()
    except Exception as e:
        import traceback

        log(
            name + "_error",
            error=type(e).__name__,
            line=traceback.extract_tb(e.__traceback__)[-1].lineno,
            detail=str(e)[:98] if isinstance(e, Blocked) else None,
        )
        sig.check()


def build(folder):
    def compile(*args):
        sp.run(
            [
                "swiftc",
                "-parse-as-library",
                "-O",
                "-module-cache-path",
                str(folder / "module-cache"),
                "-framework",
                "AppKit",
                "-framework",
                "QuartzCore",
                *args,
            ],
            check=True,
        )

    compile(source / "Fixture.swift", "-o", folder / "Fixture")
    compile(
        source / "Marker.swift",
        source.parent / "native/Guidance.swift",
        "-o",
        folder / "Marker",
    )
    for scope, title in (
        ("receiver", "Glide Scratchpad"),
        ("target", "Glide Workbench"),
    ):
        target = folder / (title + ".app") / "Contents"
        (target / "MacOS").mkdir(parents=True, exist_ok=True)
        shutil.copy2(folder / "Fixture", target / "MacOS" / title)
        with (target / "Info.plist").open("wb") as f:
            plistlib.dump(
                dict(
                    CFBundleName=title,
                    CFBundleIdentifier="local.glide.harness." + scope,
                    CFBundleExecutable=title,
                    CFBundlePackageType="APPL",
                    NSPrincipalClass="NSApplication",
                    NSHighResolutionCapable=True,
                    CFBundleVersion="1",
                ),
                f,
            )
        sp.run(["codesign", "-s", "-", "--force", str(target.parent)], check=True)


def checks(events, model):
    """Use the receiving app's counters as well as the sender's status."""
    by_phase = {e["phase"]: e for e in events}

    def matches(phase, **expected):
        return all(by_phase.get(phase, {}).get(k) == v for k, v in expected.items())

    attempts = ("quartz", "precise", "relocated")
    measured = [p for p in (*attempts, "quartz_clear") if p in by_phase]
    result = dict(
        clean=matches("cleanup", exited=True)
        and not any(p.endswith("_error") or p == "interrupted" for p in by_phase),
        marker=matches("marker", ok=True, note=True, key=False, **{"pass": True})
        and matches("cursor", cursor=True, key=False, **{"pass": True}),
        click=all(matches(p, confirmed=True) for p in attempts)
        and matches(
            "pointer_delivery",
            downs=3,
            inWindow=3,
            buttonHits=3,
            steps=3,
            repositioned=True,
        ),
        stationary=bool(measured)
        and all(matches(p, motion=False) for p in measured)
        and matches("pointer_delivery", distance=0)
        and matches("receiver", distance=0),
        text=matches("insertion_readback", expected=True)
        and matches("replacement_readback", expected=True),
        button=matches("bg_button", verified=True),
        reconnected=matches("reconnect", same=True),
        focus=matches(
            "receiver", key=True, active=True, slips=0, resigned=0, inactive=0
        )
        and by_phase.get("receiver", {}).get("dots", 0) > 0,
    )
    if model:
        aims = [e for e in events if e["phase"] == "bg_cursor"]
        result.update(
            background_cursor=len(aims) > 0
            and all(v.get("cursor") and not v.get("key", True) for v in aims),
            task=matches("agent", correct=True, verified=True)
            and matches("target_writes", press_count=1),
            chat=matches("chat", named=True, receipt=True, held=True),
        )
    return result


def run():
    global here, born, desk, g, back, front, number
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        "--build-only",
        action="store_true",
        help="Compile the two disposable apps and marker without opening anything.",
    )
    choice.add_argument(
        "--foreground",
        action="store_true",
        help="Take the foreground and click inside a temporary app. Leave input idle. Escape stops.",
    )
    parser.add_argument(
        "--model",
        action="store_true",
        help="Also use paid Quick calls on generated data. Requires --foreground.",
    )
    options = parser.parse_args()
    if options.model and not options.foreground:
        parser.error("--model requires --foreground")
    if not __debug__:
        parser.error("Use Python without -O for this test.")
    with tempfile.TemporaryDirectory(prefix="glide-trial-") as tmp:
        here = Path(tmp)
        build(here)
        if options.build_only:
            print("Built both temporary apps and the marker without opening windows.")
            return 0
        print(
            "Starting the two-window check. Leave the keyboard and mouse idle. Escape stops.",
            flush=True,
        )
        born = time.monotonic()
        desk = Mac(cap)
        log("start", build=build_id())
        try:
            with Escape(sig):
                health = desk("health")
                if not health["ax"] or not health["post"]:
                    log("permissions_missing", ax=health["ax"], post=health["post"])
                    raise RuntimeError("Check Terminal permissions.")
                g = launch(here / "Marker")
                back = fixture("Glide Workbench")
                number = back.state["number"]
                report("pointer", driver)
                desk("clear")
                front = fixture("Glide Scratchpad")
                assert poll(lambda: front.state["dots"] >= 3)
                alive()
                sig.wait(0.21)
                log("marker_dismiss", **syncMark({"status": True}))
                report("native", checkNative)
                alive()
                if options.model:
                    report("model", runModel)
                sig.wait(0.13)
                status = front.state
                log(
                    "receiver",
                    **{
                        k: status[k]
                        for k in (
                            "key",
                            "active",
                            "slips",
                            "dots",
                            "resigned",
                            "inactive",
                            "distance",
                        )
                    },
                )
        except Exception as e:
            import traceback

            log(
                "interrupted",
                error=type(e).__name__,
                line=traceback.extract_tb(e.__traceback__)[-1].lineno,
            )
        finally:
            for p in procs[::-1]:
                if p.poll() is None:
                    p.terminate()
            for p in procs:
                try:
                    p.wait(1)
                except sp.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=1)
            log("cleanup", exited=all(p.poll() is not None for p in procs))

        result = checks(records, options.model)
        log("summary", ok=all(result.values()), checks=result)
        return 0 if all(result.values()) else 1


if __name__ == "__main__":
    sys.exit(run())
