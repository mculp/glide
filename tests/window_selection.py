"""Optional paid model evaluation with in-memory apps, windows and labels.
The agent app and model router are real. All native control methods are replaced.
The test records only operation names, timing, cost, destinations and correctness.
"""

import argparse
import json
import pathlib
import sys
import random
import time
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "engine"))
from mac import Mac, Blocked
from agent import Agent, Config, Models
from background import BackgroundDesktop
from metrics import build_id


class State:
    def __init__(self, seed, count):
        rng = random.Random(seed)
        apps = rng.sample(
            [
                "Larch",
                "Elm Garden",
                "Paper House",
                "Moon Jar",
                "Acorn",
                "Castor",
                "Elder Oak",
                "Azimuth",
                "Glacier",
                "Skiff",
            ],
            4,
        )
        self.name = apps[1]
        self.apps = [
            dict(pid=11 + i, name=a, bundle="local." + a.lower().replace(" ", ""))
            for i, a in enumerate(apps)
        ]
        rng.shuffle(self.apps)
        titles = rng.sample(
            [
                "Quartz",
                "Gneiss",
                "Flint",
                "Slate",
                "Garnet",
                "Obsidian",
                "Marble",
                "Onyx",
                "Lapis",
                "Basalt",
            ],
            count,
        )
        self.wins = {
            w: (t, "Q" + str(rng.randrange(11000, 99000)))
            for w, t in zip(rng.sample(range(3, 99), count), titles)
        }
        self.goal = rng.choice(list(self.wins))
        self.operations = []
        self.selections = []
        self.ms = None
        self.reference = self.wins[self.goal][1]
        self.prompt = (
            "In "
            + self.name
            + ("’s " + self.wins[self.goal][0] + " window" if count > 1 else "")
            + ", tell me the reference code. Leave everything as it is."
        )
        self.began = None
        self.inputs = 0

    def invoke(self, op, **kw):
        if op == "apps":
            return self.apps
        if op == "front":
            return dict(pid=11)
        if op == "clear":
            return dict(number=kw.get("backgroundNumber", 0))
        if op in {"enable", "fence"}:
            return {}
        if kw.get("pid") != 12:
            raise Blocked("Other application")
        if op == "windows":
            return [
                dict(
                    win=k,
                    title=v[0],
                    focused=False,
                    sheets=False,
                    edited=False,
                    minimized=False,
                )
                for k, v in self.wins.items()
            ]
        assert op == "background", op
        method = kw["method"]
        win = kw.get("win")
        if method == "select":
            if not win:
                if len(self.wins) != 1:
                    raise Blocked(
                        "Several windows are available. List windows and choose a window ID."
                    )
                win = next(iter(self.wins))
            if win not in self.wins:
                raise Blocked("No such window")
            self.selections.append(win)
            return dict(win=win, number=win + 200)
        assert win in self.wins and kw["number"] == win + 200
        if method == "active":
            return dict(current=True, win=win)
        if method == "focusInfo":
            return {}
        if method == "scan":
            if win == self.goal and self.ms is None:
                self.ms = round(1000 * (time.monotonic() - self.began), 1)
            return dict(
                title=self.wins[win][0],
                sheet=False,
                truncated=False,
                box=[0, 0, 420, 305],
                rows=[
                    dict(
                        role="AXStaticText",
                        name="Reference code " + self.wins[win][1],
                        id=678,
                        box=[10, 30, 265, 25],
                    )
                ],
            )
        if method == "read":
            return dict(value=self.wins[win][1])
        if method == "windowNumber":
            return dict(number=win + 200)
        if method in ("focus", "set", "write", "press"):
            self.inputs += 1
        raise Blocked("Not available in read test")


def run(models, seed, count):
    state = State(seed, count)

    def emit(e):
        if e["event"] == "attempt":
            state.operations.append(e["op"])

    with (
        patch.object(Mac, "__init__", lambda mac, check: setattr(mac, "check", check)),
        patch.object(Mac, "__call__", state.invoke),
        patch.object(Mac, "interrupt", lambda *a: None),
    ):
        agent = Agent(
            Config(
                visual=False, background=True, guidance=True, budget=0.014, max_calls=8
            ),
            desktop=BackgroundDesktop(visual=False),
            models=models,
            emit=emit,
        )
        state.began = time.monotonic()
        answer, m = agent.run(state.prompt)
    wrong = sum(x != state.goal for x in state.selections)
    return dict(
        build=build_id(),
        seed=seed,
        windows=count,
        ops=" ".join(state.operations),
        inspected_ms=state.ms,
        wrong_windows=wrong,
        inputs=state.inputs,
        answer=state.reference in answer,
        verified=m["verified"],
        passed=state.reference in answer
        and m["verified"]
        and not state.inputs
        and wrong == 0,
        total_ms=m["wall_ms"],
        usd=m["usd"],
        unpriced=m["unpriced"],
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", type=int, default=2470, help="first random seed")
    p.add_argument(
        "--n", type=int, default=1, help="pairs of single and multi-window tasks"
    )
    args = p.parse_args()
    if not 1 <= args.n <= 30:
        p.error("Choose 1 to 30 pairs")
    models = Models()
    try:
        for seed in range(args.start, args.start + args.n):
            for count in (1, 3) if seed % 2 else (3, 1):
                print(json.dumps(run(models, seed, count)), flush=True)
    finally:
        models.close()


if __name__ == "__main__":
    main()
