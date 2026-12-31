"""Terminal and floating-panel bridge. JSON lines move over anonymous pipes.
There is no listening port. Raw observations and typed strings stay off disk.
"""

import argparse
import json
import os
import queue
import secrets
import signal
import sys
import threading
import traceback
from dataclasses import replace

if sys.version_info < (3, 10):
    sys.exit("Glide needs Python 3.10 or newer. Check the Python selected by ./glide.")

from agent import Agent, Config, Models, Signals
from feedback import DIAG, question, decode, local_status, within, rect
from desktop import safe
from inference import key
from mac import Mac
from metrics import build_id
from safety import Escape


def preflight():
    m = Mac()
    ok = m("health")
    if not ok["ax"] or not ok["post"]:
        raise RuntimeError(
            "Grant Terminal Accessibility in System Settings, quit Terminal and reopen it."
        )
    return ok


def build_config(profile, visual=True, budget=0.25):
    if profile == "quick":
        return Config(visual=visual, budget=budget)
    if profile == "direct":
        return Config(
            route="openai:terra",
            image_route="openai:terra",
            judge="",
            visual=visual,
            budget=budget,
        )
    if profile == "economy":
        return Config(
            route="ds@together/spot",
            image_route="ds@together/spot",
            visual=visual,
            budget=budget,
        )
    if profile == "router":
        return Config(
            recovery="hy", reviewer="hy", judge="hy", visual=visual, budget=budget
        )
    raise ValueError("Unknown profile")


def available():
    out = {}
    for service in ("router", "openai"):
        try:
            out[service] = bool(key(service))
        except (RuntimeError, ValueError, OSError):
            out[service] = False
    return out


def clean_line(s):
    return "".join(
        ch for ch in str(s) if ch in "\n\t" or (ch.isprintable() and ord(ch) != 127)
    )


class Bridge:
    def __init__(self, panel=False):
        self.panel = panel
        self.signals = Signals()
        self.models = Models()
        self.queue = queue.Queue()
        self.active = False
        self.lock = threading.Lock()
        self.pending = None
        self.panel_bounds = None
        self.moved = threading.Event()
        self.chat_active = False
        self.mark_ack = threading.Event()
        self.mark_token = None
        self.mark_ok = False

    def send(self, event, **fields):
        with self.lock:
            if self.panel:
                print(
                    json.dumps(dict(event=event, **fields), ensure_ascii=True),
                    flush=True,
                )
            elif event == "answer":
                print(clean_line(fields["text"]), flush=True)
            elif event == "status":
                print(clean_line(fields["text"]), file=sys.stderr, flush=True)
            elif event == "metrics":
                print(json.dumps(fields), file=sys.stderr, flush=True)

    def accept(self, item):
        if not isinstance(item, dict):
            return True
        op = item.get("op")
        if op == "shutdown":
            return False
        if op == "displayed" and self.mark_token and item.get("id") == self.mark_token:
            self.mark_ok = item.get("shown") is True
            self.mark_ack.set()
            return True
        if op == "placement":
            self.panel_bounds = rect(item.get("box"))
            self.moved.set()
            return True
        if op == "stop":
            self.signals.stop_now()
        elif op == "chat" and self.panel and not self.active and not self.chat_active:
            self.signals = Signals()
            self.chat_active = True
            self.queue.put(item)
        elif self.chat_active:
            return True
        elif op == "pause" and self.active:
            self.signals.pause()
        elif op == "resume" and self.active:
            self.signals.resume()
        elif op == "steer" and self.active and item.get("task", "").strip():
            self.signals.resume(item["task"][:5000])
        elif op == "forget" and not self.active:
            self.queue.put(item)
        elif op in ("run", "reply") and not self.active:
            self.signals = Signals()
            self.signals.pause_as_turn = self.panel
            self.active = True
            self.queue.put(item)
        return True

    def read_input(self):
        try:
            for line in sys.stdin:
                try:
                    if not self.accept(json.loads(line)):
                        break
                except ValueError:
                    continue
                finally:
                    del line
        finally:
            self.signals.stop_now()
            self.queue.put(None)

    def answer_question(self, req):
        """No desktop object, control calls, action parser or continuation consumption."""
        token = req.get("continuation", "")
        profile = req.get("profile")
        text = clean_line(str(req.get("task", ""))).strip()
        if (
            not self.pending
            or self.pending[:2] != (token, profile)
            or not 0 < len(text) <= 5000
        ):
            self.chat_active = False
            self.send(
                "chat",
                continuation=token,
                text="This question no longer matches the active task.",
            )
            return
        prev = self.pending[2]
        fee = 0.0
        calls = unpriced = 0
        overlay = None
        if text.lower() == "/status" or prev.cost >= prev.limit:
            answer = local_status(prev)
            overlay = prev.scene.mark(prev.window, "last", "Last attempted target")
            if prev.cost >= prev.limit:
                answer += "\n\nTask limit reached. This local summary was free."
        else:
            try:
                content = question(prev, text)
                calls = 1
                reply, m = self.models.request(
                    build_config(profile).route, DIAG, content, None, 420, self.signals
                )
                fee = m.get("usd") or 0
                unpriced = int(m.get("usd") is None)
                if not m.get("complete", True):
                    answer = "The reply was cut short.\n" + local_status(prev)
                else:
                    answer, overlay = decode(reply, prev)
            except Exception:
                unpriced = calls
                answer = "I couldn’t get a model reply.\n" + local_status(prev)
        updated = replace(
            prev,
            chat=(*prev.chat, (safe(text, 620), safe(answer, 950)))[-6:],
            chat_calls=prev.chat_calls + calls,
            chat_cost=round(prev.chat_cost + fee, 8),
            cost=round(prev.cost + fee, 8),
            unpriced=prev.unpriced + unpriced,
        )
        self.pending = (token, profile, updated)
        self.chat_active = False
        self.send(
            "chat",
            continuation=token,
            text=clean_line(answer),
            mark=overlay,
            task_usd=updated.cost,
            task_unpriced=updated.unpriced,
            task_chat_calls=updated.chat_calls,
            task_chat_usd=updated.chat_cost,
        )

    def task(self, task, config, profile="quick", previous=None):
        config.guidance = self.panel and config.guidance
        cost = 0.0
        actions = 0
        status = "Starting"
        answer = ""
        metrics = {}
        prior_cost = previous.cost if previous else 0
        prior_actions = previous.actions if previous else 0
        continuation = None

        def emit(e):
            nonlocal cost, actions, status, answer, metrics
            kind = e["event"]
            if kind == "aim" and self.panel:
                point = e["point"]
                if config.background:
                    if e.get("window"):
                        self.send("aim", point=point, window=e["window"])
                    return
                self.moved.clear()
                obstacle = self.panel_bounds
                self.send("aim", point=point)
                if obstacle and within(obstacle, point):
                    self.moved.wait(0.18)
                return
            if kind == "callout" and self.panel:
                self.mark_token = secrets.token_hex(8)
                self.mark_ack.clear()
                self.send("callout", mark=e["mark"], id=self.mark_token)
                displayed = self.mark_ack.wait(0.45) and self.mark_ok
                self.mark_token = None
                return displayed
            if kind == "inference":
                cost += e.get("usd") or 0
            elif kind == "request":
                if e.get("reason") == "audit":
                    status = "Checking outcome"
                elif e.get("reason") == "check":
                    status = "Checking destination"
                elif e.get("reason") == "method":
                    status = "Reviewing approach"
                elif e.get("reason") == "reroute":
                    status = "Trying another way"
                elif status in (
                    "Checking outcome",
                    "Checking destination",
                    "Reviewing approach",
                    "Trying another way",
                ):
                    status = "Choosing next step"
                else:
                    return
            elif kind == "action":
                actions += int(e["ok"])
            elif kind == "detail":
                op = e["command"].op
                status = (
                    {
                        "app": "Selecting window"
                        if config.background
                        else "Activating app",
                        "see": "Reading controls",
                        "image": "Looking at window",
                        "press": "Pressing control",
                        "tap": "Clicking control",
                        "copy": "Copying",
                        "type": "Entering text",
                        "input": "Typing",
                        "focus": "Focusing",
                        "key": "Keyboard",
                        "click": "Clicking",
                        "set": "Updating field",
                        "wait": "Waiting",
                        "note": "Remembering",
                    }.get(op, op.capitalize())
                    if e["ok"]
                    else "Rechecking"
                )
            elif kind == "observe" and status == "Starting":
                status = "Reading desktop"
            elif kind == "provider_error":
                status = "Trying another route"
            elif kind == "steered":
                status = "Replanning"
            elif kind == "answer":
                answer = e["text"]
            elif kind == "end":
                metrics = {k: v for k, v in e.items() if k not in ("at", "event")}
            if self.panel and kind in (
                "action",
                "inspect",
                "observe",
                "request",
                "inference",
                "provider_error",
                "steered",
            ):
                self.send(
                    "progress",
                    text=status,
                    usd=round(prior_cost + cost, 6),
                    actions=prior_actions + actions,
                )

        try:
            with Escape(self.signals):
                a = Agent(config, signals=self.signals, emit=emit, models=self.models)
                answer, metrics = a.run(task, previous=previous)
                continuation = a.continuation
        except Exception as exc:
            metrics = dict(status="error", usd=cost, actions=actions, verified=False)
            answer = (
                "Run interrupted ("
                + type(exc).__name__
                + "). No further input will be sent."
            )
            if os.getenv("GLIDE_DEBUG") == "1":
                traceback.print_exc(file=sys.stderr)
        metrics.update(
            profile=profile,
            visual=config.visual,
            background=config.background,
            budget=config.budget,
            build=build_id(),
        )
        token = ""
        if self.panel and continuation is not None:
            token = secrets.token_hex(12)
            self.pending = (token, profile, continuation)
        self.active = False
        if self.panel:
            mark = None
            if continuation and continuation.interrupted and continuation.trail:
                last = continuation.trail[-1]
                mark = continuation.scene.mark(
                    continuation.window,
                    "last",
                    last.description
                    + (
                        " · Controls unchanged"
                        if last.compared == "controls only"
                        else " · No visible change"
                    ),
                )
            self.send(
                "finished",
                text=clean_line(answer),
                metrics=metrics,
                mark=mark,
                continuation=token,
                asking=bool(continuation and continuation.asking),
                interrupted=bool(continuation and continuation.interrupted),
            )
        else:
            self.send("metrics", **metrics)
            self.send("answer", text=clean_line(answer))
        return metrics

    def handle(self, req):
        # Only the executor owns pending. An answer can be applied at most once,
        # to the exact result shown. It must never turn into a standalone task.
        if req["op"] == "forget":
            self.pending = None
            return
        if req["op"] == "chat":
            return self.answer_question(req)
        profile = req["profile"]
        previous = None
        if req["op"] == "reply":
            if (
                not self.pending
                or self.pending[:2] != (req.get("continuation"), profile)
                or (not req.get("task", "").strip() and not self.pending[2].interrupted)
            ):
                self.active = False
                self.send(
                    "finished",
                    text="This reply no longer matches a task. Nothing ran.",
                    metrics=dict(status="error", reason="stale_reply", verified=False),
                )
                return
            previous = self.pending[2]
        self.pending = None
        # Only a fresh, explicit panel submission can extend a task. The UI shows
        # the exact cumulative amount before a continuation that raises it.
        ceiling = max(5, (max(previous.limit, previous.cost) + 1.01) if previous else 0)
        default = previous.limit if previous else 0.25
        config = build_config(
            profile,
            req.get("visual", True),
            max(0.01, min(float(req.get("budget", default)), ceiling)),
        )
        config.guidance = req.get("guidance", True) is True
        config.background = req.get("background") is True
        return self.task(req.get("task", ""), config, profile, previous=previous)

    def serve(self):
        threading.Thread(target=self.read_input, daemon=True).start()
        self.send("ready", text="Ready", build=build_id(), available=available())
        try:
            while True:
                req = self.queue.get()
                if req is None:
                    break
                self.handle(req)
                del req
        finally:
            self.pending = None
            self.models.close()


def main():
    ap = argparse.ArgumentParser(
        prog="glide", description="Run one Mac desktop task or inspect the local setup."
    )
    ap.add_argument("task", nargs="?")
    ap.add_argument("--version", action="version", version="Glide 0.1.0-beta.1")
    ap.add_argument("--panel", action="store_true")
    ap.add_argument(
        "--background",
        action="store_true",
        help="Operate on direct controls of other open windows without activating them",
    )
    ap.add_argument(
        "--check",
        action="store_true",
        help="Report permissions and presence of credentials. No model calls.",
    )
    ap.add_argument(
        "--profile", choices=["quick", "direct", "economy", "router"], default="quick"
    )
    ap.add_argument(
        "--no-images", action="store_true", help="Only send text observations"
    )
    ap.add_argument(
        "--budget",
        type=float,
        default=0.25,
        help="Stop before a new request once known costs reach this many USD",
    )
    ap.add_argument("--max-calls", type=int, default=96)
    a = ap.parse_args()
    if not os.path.isfile(os.path.join(os.path.dirname(__file__), "glide.dylib")):
        ap.error("Missing native driver. Run ./build from the Glide folder first.")
    if a.check:
        print(
            json.dumps(
                dict(mac=Mac()("health"), build=build_id(), available=available())
            )
        )
        return 0
    b = Bridge(panel=a.panel)
    signal.signal(signal.SIGINT, lambda *_: b.signals.stop_now())
    try:
        preflight()
    except RuntimeError as e:
        b.send("fatal" if a.panel else "status", text=str(e))
        return 2
    if a.panel:
        b.serve()
        return 0
    if not a.task or not a.task.strip():
        ap.error("Provide a quoted task or use --check")
    if a.max_calls < 1 or a.max_calls > 500 or not 0 < a.budget <= 10:
        ap.error("Use a positive budget up to $10 and 1–500 calls")
    cfg = build_config(a.profile, not a.no_images, a.budget)
    cfg.background = a.background
    cfg.max_calls = a.max_calls
    b.send(
        "status",
        text="Glide · "
        + a.profile
        + " · Running on this Mac. Escape stops. Task and window observations go to the configured model providers.",
    )
    m = b.task(a.task, cfg, a.profile)
    b.models.close()
    return 0 if m.get("verified") else 1


if __name__ == "__main__":
    sys.exit(main())
