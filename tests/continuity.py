"""Live-model, synthetic three-app test. Submissions are never sent to macOS.

End a turn after a few model calls. Carry the returned checkpoint into the next
turn using only an empty continuation or the word 'continue'. The test knows
the goal, budgets and final conditions. It never chooses a UI action.
"""

import argparse
import json
import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Models
from cli import build_config
from metrics import build_id
from relay import Relay


def run(seed, models, calls, price, turns):
    room = Relay(seed)
    prior = None
    turn = "request"
    trace = []
    gaps = []
    total_tokens = 0
    calls_used = 0
    total_unknown = 0
    for i in range(turns):
        config = build_config("quick", budget=price)
        config.max_calls = calls
        agent = Agent(config, desktop=room, models=models)
        answer, m = agent.run(room.request if prior is None else turn, previous=prior)
        total_tokens += sum(rec.get("input") or 0 for rec in agent.metrics)
        calls_used += m["calls"]
        total_unknown += m["unpriced"]
        times = [x["at"] for x in agent.actions if x["ok"]]
        gaps.extend(round(b - a, 1) for a, b in zip(times, times[1:]))
        trace.append(m["reason"])
        if m["reason"] != "call_limit" or not agent.continuation:
            break
        prior = agent.continuation
        turn = "continue" if (i + seed) % 2 else ""
    checks = room.score(answer)
    return dict(
        build=build_id(),
        seed=seed,
        passed=all(checks.values()) and m["verified"],
        verified=m["verified"],
        conditions=checks,
        duplicates=len(room.commits) > 1,
        wrong_destination=any(n != room.account for n in room.commits),
        turns=len(trace),
        calls=calls_used,
        input=total_tokens,
        actions=m["task_actions"],
        ms=m["task_wall_ms"],
        p50_ms=statistics.median(gaps) if gaps else None,
        gaps=gaps,
        status=trace,
        usd=m["task_usd"],
        unpriced=total_unknown,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Synthetic UI, paid inference. No real desktop actions."
    )
    parser.add_argument("--start", type=int, default=400)
    parser.add_argument("--n", type=int, default=3)
    parser.add_argument("--calls", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.n <= 24 or not 3 <= args.calls <= 20:
        parser.error("Use 1–24 trials and 3–20 calls per turn.")
    session = Models()
    try:
        for n in range(args.start, args.start + args.n):
            print(json.dumps(run(n, session, args.calls, 0.035, 6)), flush=True)
    finally:
        session.close()
