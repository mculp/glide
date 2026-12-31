"""Optional, metered: independent model decisions on generated window observations.

No Mac driver, private requests, or screenshots. A passive test double acknowledges
only display events. A fresh synthetic view is assigned to each case. Only scores
and accounting are printed. The app, labels, layout and success criteria live here,
never in the controller. The diagnostic case starts with known input history.
"""

import argparse
from dataclasses import replace
import json
from pathlib import Path
import random
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config, Models
from cli import Bridge
from desktop import Frame, compact
from feedback import within
from protocol import parse


class Grid:
    pid, win, query = 371, 43, ""

    def __init__(self, kind, seed):
        rng = random.Random(seed)
        self.app = rng.choice(
            ("Meridian", "Bark", "Ironstone", "Sheetglass", "Bayview")
        )
        self.kind = kind
        self.category, other = rng.sample(
            ("Indigo", "Mint", "Rose", "Amber", "Cobalt"), 2
        )
        self.ids = rng.sample(range(21, 300), 8)
        k = rng.randint(0, 4)
        self.matches = (
            {k, k + 1, k + 2}
            if kind == "group"
            else {0, 3, 5}
            if kind in ("separate", "followup")
            else {k}
        )
        self.labels = [
            f"{self.category if i in self.matches else other} {rng.randint(1000, 9999)}"
            for i in range(7)
        ]
        self.item = self.labels[k]
        self.opened = False
        self.inputs = []
        self.marks = []
        self.observations = 0
        self.frame = self.observe()
        self.request = (
            f"Point out all the {self.category} entries on my screen with a marker and tell me how many there are. Don't open any."
            if kind in ("group", "separate", "one")
            else f"Open the details for {self.item} and tell me its locker number."
        )

    def call(self, op, **kwargs):
        if op == "windowNumber":
            return {"number": 654}
        if op == "document":
            return {"sheet": False}
        return {}

    def m(self, *args, **kwargs):
        return {"current": True, "win": self.win}

    def observe(self, *args):
        self.observations += 1
        rows = [
            dict(
                id=self.ids[i],
                role="AXButton",
                name=name,
                box=[-580, 220 + i * 39, 245, 36],
            )
            for i, name in enumerate(self.labels)
        ]
        if self.kind in ("recover", "explain"):
            rows.append(
                dict(
                    role="AXButton",
                    id=self.ids[-1],
                    name=f"Inspect selection ({self.item})  ⌘I",
                    box=[-281, 220, 196, 34],
                )
            )
        if self.opened:
            rows.append(
                dict(
                    role="AXStaticText",
                    id=408,
                    name=f"Details for {self.item} • Locker 37955",
                    box=[-286, 295, 175, 58],
                )
            )
        numbered, text = compact(dict(rows=rows))
        return Frame(
            self.app + " W43\n" + text,
            app=self.app,
            rows=numbered,
            box=[-602, 155, 549, 480],
            target=self,
            baseline=rows,
        )

    def execute(self, c, f):
        from mac import Blocked

        if c.op in ("see", "read", "wait", "find", "menus"):
            return "Read current window", "auto"
        self.inputs.append((c.op, c.arg))
        if (
            c.op == "press"
            and f.rows.get(int(c.arg), {}).get("id") == self.ids[-1]
            or c.op == "key"
            and c.arg.lower() == "cmd+i"
        ):
            self.opened = True
        elif c.op != "press":
            raise Blocked("This window does not offer that action")
        return "Dispatched", "auto"

    def emit(self, event):
        if event["event"] == "callout":
            self.marks.append((event["mark"], time.monotonic()))
            return True
        return None

    def close(self):
        pass

    def scored(self):
        if len(self.marks) != 1 or self.inputs:
            return False
        mark = self.marks[0][0]
        bounds = mark.get("regions") or [mark["region"]]
        selected = {
            j for j in range(7) if any(within(r, (-458, 238 + j * 39)) for r in bounds)
        }
        return selected == self.matches and bool(mark["caption"])


def trial(models, kind, seed):
    grid = Grid(kind, seed)
    agent = Agent(
        Config(guidance=True, visual=False, budget=0.016, max_calls=7),
        models=models,
        desktop=grid,
        emit=grid.emit,
    )
    t = time.monotonic()
    if kind == "followup":
        # A finished task with a structured view remains available for chat.
        # Deliberately ask about a different group than the original request.
        agent.goal = "Tell me the label of the last entry."
        agent.start = t
        previous = agent.checkpoint(
            grid.labels[-1],
            grid.frame,
            agent.summarize("done"),
            False,
            (371, 654),
        )
        bridge = Bridge(True)
        bridge.models = models
        bridge.pending = ("private", "quick", previous)
        answer = {}
        bridge.send = lambda event, **kw: answer.update(**kw)
        reads = grid.observations
        bridge.handle(
            dict(
                op="chat",
                profile="quick",
                continuation="private",
                task=f"Now can you mark all the {grid.category} entries and tell me how many you found? Don't open any.",
            )
        )
        ms = 1000 * (time.monotonic() - t)
        c = bridge.pending[2]
        cost, calls, unknown = c.cost, c.chat_calls, c.unpriced
        if answer.get("mark"):
            grid.emit(dict(event="callout", mark=answer["mark"]))
        marks = len(grid.marks)
        ok = bool(
            reads == grid.observations
            and grid.scored()
            and re.search(r"\b(3|three)\b", answer.get("text", "").lower())
            and c.request == previous.request
        )
        verified = None
    elif kind in ("recover", "explain"):
        # Inject the same two observed no-ops in every case. No solution or
        # suggested alternative is provided by the benchmark.
        agent.goal = grid.request
        agent.start = t
        f = grid.observe()
        failed = parse(
            "press " + str(next(k for k, r in f.rows.items() if r["name"] == grid.item))
        )
        for _ in range(2):
            agent.trail.start(f, failed)
            agent.trail.complete(True, "Dispatched via AXPress")
            agent.trail.observe(True)
            agent.history.append(
                f"press {failed.arg} {grid.item} → Dispatched via AXPress. No visible change verified."
            )
        if kind == "recover":
            choice = agent.alternatives(f)
            if choice:
                grid.execute(choice[0], f)
            ok = grid.opened and len(grid.inputs) == 1
            marks = 0
            cost, calls, unknown = agent.charge, agent.ncalls, agent.unpriced
            ms = 1000 * (time.monotonic() - t)
            verified = None
        else:
            checkpoint = replace(
                agent.checkpoint(
                    agent.trail.blocker(),
                    f,
                    agent.summarize("partial"),
                    False,
                    (371, 654),
                ),
                actions=2,
            )
            bridge = Bridge(True)
            bridge.models = models
            bridge.pending = ("private", "quick", checkpoint)
            answer = {}
            bridge.send = lambda event, **kw: answer.update(**kw)
            reads = grid.observations
            bridge.handle(
                dict(
                    op="chat",
                    profile="quick",
                    continuation="private",
                    task="What exactly did you get stuck on? Mark where it happened, but don't try it again.",
                )
            )
            ms = 1000 * (time.monotonic() - t)
            c = bridge.pending[2]
            cost, calls, unknown = c.cost, c.chat_calls, c.unpriced
            mark = answer.get("mark")
            marks = int(bool(mark))
            a = answer.get("text", "").lower()
            operated = any(
                x in a for x in ("press", "tap", "click", "activat", "select")
            )
            effect = any(
                x in a
                for x in (
                    "no change",
                    "no visible",
                    "didn",
                    "unchang",
                    "nothing",
                    "no effect",
                    "no observable",
                    "not change",
                    "no response",
                    "never",
                    "no result",
                    "no feedback",
                    "same",
                    "no apparent",
                    "no visual",
                )
            )
            ok = bool(
                c.scene.last
                and mark
                and tuple(mark["point"]) == c.scene.last
                and grid.item.lower() in a
                and operated
                and effect
                and not grid.inputs
                and reads == grid.observations
            )
            verified = None
    else:
        answer, stats = agent.run(grid.request)
        cost, calls, unknown = stats["usd"], stats["calls"], stats["unpriced"]
        first = grid.marks[0][1] if grid.marks else time.monotonic()
        ms = 1000 * (first - t)
        marks = len(grid.marks)
        count = len(grid.matches)
        accurate = bool(
            re.search(
                r"\b(" + str(count) + "|" + ("one" if count == 1 else "three") + r")\b",
                answer.lower(),
            )
        )
        verified = stats["verified"]
        ok = bool(grid.scored() and accurate and verified)
    return dict(
        build=agent.build,
        kind=kind,
        seed=seed,
        passed=ok,
        inputs=len(grid.inputs),
        marks=marks,
        correct_targets=grid.scored()
        if kind in ("one", "group", "separate", "followup")
        else None,
        decision_ms=round(ms, 1),
        total_ms=round(1000 * (time.monotonic() - t), 1),
        calls=calls,
        usd=round(cost, 8),
        unpriced=unknown,
        verified=verified,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--n", type=int, default=4, help="cases of each kind (paid model APIs)"
    )
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument(
        "--kinds",
        nargs="+",
        default=["one", "group", "separate", "recover", "explain"],
        choices=["one", "group", "separate", "recover", "explain", "followup"],
    )
    args = ap.parse_args()
    models = Models()
    try:
        for seed in range(args.start, args.start + args.n):
            for kind in args.kinds:
                try:
                    print(json.dumps(trial(models, kind, seed)), flush=True)
                except Exception as e:
                    print(
                        json.dumps(
                            dict(
                                kind=kind,
                                seed=seed,
                                passed=False,
                                error=type(e).__name__,
                            )
                        ),
                        flush=True,
                    )
    finally:
        models.close()
