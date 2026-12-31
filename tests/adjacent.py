"""Optional paid test of pointing in repeated rows. No Mac or browser input.
The choice of label, target row, layout and control order are randomized.
Only the scorer knows the target geometry. The agent receives no screen images.
"""

import argparse
import json
from pathlib import Path
import random
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Config, Models
from cli import Bridge
from desktop import Frame, compact
from feedback import within
from mac import Blocked


class ListView:
    pid, win, query = 257, 92, ""

    def __init__(self, seed, layout):
        rng = random.Random(seed)
        action = rng.choice(("Inspect", "Review", "Details", "Preview", "Options"))
        prefix = rng.choice(("Shell", "Ash", "Zinc", "Quartz", "Wetland", "Robin"))
        names = [f"{prefix} {code}" for code in rng.sample(range(100, 1000), 6)]
        goal = rng.randrange(len(names))
        x, y = rng.randrange(-1200, 600), rng.randrange(-420, 800)
        self.app = rng.choice(("Orchard", "Board", "Desk", "Workspace", "Studio"))
        self.box = [x, y, 510, 420]
        left = rng.choice([True, False])
        labels = []
        buttons = []
        self.expected = None
        identifiers = rng.sample(range(200, 940), 2 * len(names))
        for i, name in enumerate(names):
            top = y + 40 + 55 * i
            label = dict(
                id=identifiers[2 * i],
                role="AXStaticText",
                name=name,
                box=[x + (48 if left else 200), top + 3, 155, 23],
            )
            button = dict(
                id=identifiers[2 * i + 1],
                role="AXButton",
                name=action,
                box=[x + (293 if left else 49), top + rng.randrange(-2, 3), 112, 28],
            )
            if i == goal:
                self.expected = button["box"]
            labels.append(label)
            buttons.append(button)
        self.rows = [a for pair in zip(labels, buttons) for a in pair]
        if layout == "mixed":
            rng.shuffle(self.rows)
        elif layout == "columns":
            rng.shuffle(buttons)
            self.rows = buttons + labels
        self.goal = f"Point to just the {action} button on the same row as {names[goal]}. Leave everything as it is."
        self.marks = []
        self.reads = self.inputs = 0

    def observe(self, mode="auto", query=""):
        self.reads += 1
        ids, text = compact(dict(rows=self.rows, box=self.box), query or "")
        return Frame(
            self.app + " W92\n" + text,
            target=self,
            app=self.app,
            box=self.box,
            rows=ids,
            baseline=self.rows,
        )

    def call(self, op, **kw):
        if op == "windowNumber":
            return {"number": 1234}
        if op == "document":
            return {"sheet": False}
        return {}

    def m(self, *args, **kw):
        return {"win": self.win, "current": True}

    def execute(self, c, f):
        if c.op in ("see", "read", "find", "wait"):
            return "Same list", "auto"
        self.inputs += 1
        raise Blocked("No input was sent")

    def close(self):
        pass

    def emit(self, event):
        if event["event"] == "callout":
            self.marks.append(event["mark"])
            return True

    def exact(self):
        if len(self.marks) != 1:
            return False
        mark = self.marks[0]
        areas = mark.get("regions") or [mark.get("region")]
        if not all(areas):
            return False
        if not within(self.expected, mark["point"]):
            return False

        def included(box):
            x, y, w, h = box
            return any(within(a, (x + w / 2, y + h / 2)) for a in areas)

        return [r["box"] for r in self.rows if included(r["box"])] == [self.expected]


def trial(models, seed, layout, mode):
    view = ListView(seed, layout)
    agent = Agent(
        Config(visual=False, guidance=True, budget=0.015, max_calls=6),
        desktop=view,
        models=models,
        emit=view.emit,
    )
    t = time.monotonic()
    if mode == "chat":
        agent.goal = "How many entries are shown?"
        agent.start = t
        f = view.observe()
        previous = agent.checkpoint(
            "There are six entries.",
            f,
            agent.summarize("done"),
            False,
            (view.pid, 1234),
        )
        bridge = Bridge(True)
        bridge.models = models
        bridge.pending = ("opaque", "quick", previous)
        answer = {}
        bridge.send = lambda event, **kw: answer.update(kw)
        bridge.handle(
            dict(op="chat", continuation="opaque", profile="quick", task=view.goal)
        )
        if answer.get("mark"):
            view.marks.append(answer["mark"])
        msg = bridge.pending[2]
        price, calls, unknown = msg.cost, msg.chat_calls, msg.unpriced
        valid = view.reads == 1
    else:
        _, m = agent.run(view.goal)
        price, calls, unknown = m["usd"], m["calls"], m["unpriced"]
        valid = m["verified"]
    exact = view.exact()
    return dict(
        build=agent.build,
        seed=seed,
        layout=layout,
        mode=mode,
        passed=exact and valid and not view.inputs,
        exact=exact,
        marks=len(view.marks),
        inputs=view.inputs,
        reads=view.reads,
        calls=calls,
        ms=round(1000 * (time.monotonic() - t), 1),
        usd=price,
        unpriced=unknown,
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--n", default=2, type=int)
    ap.add_argument("--start", default=8123, type=int)
    ap.add_argument(
        "--modes", nargs="+", choices=["chat", "agent"], default=["chat", "agent"]
    )
    args = ap.parse_args()
    models = Models()
    try:
        for seed in range(args.start, args.start + args.n):
            for layout in ("paired", "columns", "mixed"):
                for mode in args.modes:
                    print(json.dumps(trial(models, seed, layout, mode)), flush=True)
    finally:
        models.close()
