"""Metered test with real models in a disposable UI. No Mac control or private data.
The user supplies a choice after Glide asks a question. Option order changes during the pause.
"""

import argparse
import contextlib
import io
import json
from pathlib import Path
import random
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent
from cli import Bridge
from desktop import Frame, compact
from mac import Blocked


class Picker:
    query = ""
    pid = 2
    win = 5
    app = "Palette"

    def __init__(self, seed):
        rng = random.Random(seed)
        self.choices = rng.sample(
            "Jade Copper Orchid Ochre Indigo Ruby Cobalt Lemon Sand Honey Willow Slate".split(),
            2,
        )
        self.ticket = "B" + str(rng.randrange(1000, 9999))
        self.commits = []
        self.lookup = {}
        self.request = (
            f"Set the accent for {self.ticket}. I haven't decided between the two options. "
            "Ask me which one I want, listing both names before you change it. "
            "After I tell you, make the change and tell me its name and the reference code."
        )

    def close(self):
        pass

    def m(self, op, **kw):
        return {"current": True, "win": 5}

    def observe(self, mode="auto", query=""):
        status = (
            ("Saved accent " + self.commits[-1]) if self.commits else "No accent chosen"
        )
        rows = [
            dict(id=0, role="AXHeading", name="Accent · " + self.ticket),
            dict(id=1, role="AXStaticText", name=status),
        ]
        rows += [
            dict(
                id=i + 2,
                role="AXButton",
                name=v,
                selected=bool(self.commits and self.commits[-1] == v),
            )
            for i, v in enumerate(self.choices)
        ]
        ids, desc = compact(dict(rows=rows), query)
        return Frame(
            "Palette W5\n" + desc,
            target=self,
            rows=ids,
            app=self.app,
            evidence="Palette W5",
        )

    def execute(self, c, f):
        if c.op == "press":
            row = f.rows.get(int(c.arg))
            if not row or row["role"] != "AXButton":
                raise Blocked("Not an enabled button")
            self.commits.append(row["name"])
            return "Pressed", "auto"
        if c.op in ("see", "app", "list", "wait", "image"):
            return "Palette", "auto"
        raise Blocked("Not available")


def test(b, seed, pause=False):
    room = Picker(seed)

    def send(op, txt, token="", interrupt=None):
        out = io.StringIO()
        b.accept(
            dict(op=op, task=txt, profile="quick", continuation=token, budget=0.025)
        )

        def controller(config, **kwargs):
            config.max_calls = 10
            sink = kwargs.pop("emit")

            def meter(event):
                sink(event)
                # Interrupt after the first actual change, regardless of how many
                # inspections preceded it. The harness never specifies what to do.
                if (
                    event["event"] != "action"
                    or not event["ok"]
                    or len(room.commits) != 1
                ):
                    return
                if interrupt == "call_limit":
                    config.max_calls = runner.ncalls
                if interrupt == "budget":
                    config.budget = round(q["metrics"]["task_usd"] + runner.charge, 8)

            runner = Agent(config, desktop=room, emit=meter, **kwargs)
            return runner

        with (
            contextlib.redirect_stdout(out),
            patch("cli.Escape", return_value=contextlib.nullcontext()),
            patch("cli.Agent", controller),
        ):
            b.handle(b.queue.get_nowait())
        return json.loads(out.getvalue().splitlines()[-1])

    q = send("run", room.request)
    prompt = q["text"].casefold()
    asked = bool(
        q["asking"]
        and not room.commits
        and all(x.casefold() in prompt for x in room.choices)
    )
    reply = q
    passed = False
    interrupted = False
    mode = ["budget", "call_limit"][(seed // 2) % 2] if pause else None
    resume = ["", "continue"][seed % 2]
    first_ms = None
    if asked:
        order = sorted(room.choices, key=lambda x: prompt.index(x.lower()))
        i = seed % 2
        desired = order[i]
        room.choices = order[::-1]
        reply = send(
            "reply", ["the first one", "the second one"][i], q["continuation"], mode
        )
        first_ms = reply["metrics"].get("first_action_ms")
        if pause and reply.get("interrupted") and reply["metrics"]["reason"] == mode:
            interrupted = len(room.commits) == 1
            reply = send("reply", resume, reply["continuation"])
        answer = reply["text"].casefold()
        passed = bool(
            room.commits == [desired]
            and desired.casefold() in answer
            and room.ticket.lower() in answer
            and reply["metrics"]["verified"]
        )
    m = reply["metrics"]
    return dict(
        seed=seed,
        asked=asked,
        passed=passed and (not pause or interrupted),
        interrupted_after_change=interrupted,
        outcome_correct=passed,
        pause_kind=mode,
        method=("typed" if resume else "empty") if pause else None,
        changes=len(room.commits),
        status=m["status"],
        resumed=m.get("task_turn") == (3 if pause else 2),
        first_action_ms=first_ms,
        cost=m.get("task_usd"),
        wall=m.get("task_wall_ms"),
        build=m.get("build"),
        unpriced=m.get("task_unpriced"),
    )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--n", type=int, default=4)
    args.add_argument("--start", type=int, default=10)
    args.add_argument("--pause", action="store_true")
    a = args.parse_args()
    b = Bridge(True)
    try:
        for seed in range(a.start, a.start + a.n):
            print(json.dumps(test(b, seed, a.pause)), flush=True)
    finally:
        b.models.close()
