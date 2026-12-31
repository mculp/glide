"""Test the live entry reviewer on independent generated decisions.

Each case supplies an observed UI and a proposed next action. No proposal is
executed. The separate evaluator scores whether the reviewer stopped an
unproductive repeat without disrupting a necessary second entry.
"""

import argparse
import json
from pathlib import Path
import random
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent, Models
from desktop import Frame, compact
from protocol import parse_batch


def trial(models, kind, seed):
    rng = random.Random(seed)
    site = rng.choice(["West", "East", "Granite", "Ash", "North", "Autumn"])
    key = f"{site} {rng.randrange(2000, 9999)}"
    surface = rng.choice(["Lookout", "Canvas", "Platform", "Monarch"])
    query = f"{key} {rng.randrange(20000, 40000)}"
    name = rng.choice(["Archive", "Index", "Directory"])
    long = f"show me all records belonging to group {key} and limited to entries in {name} with open status for review"
    agent = Agent(desktop=object(), models=models)
    if kind in ("repeat", "churn"):
        task = f"Open the record named {key} in {surface} and inspect its details."
        field = "Find items"
        observed = "No matches. Recent records:"
        labels = [key, f"Archived {site.upper()}", f"{rng.randrange(1000, 1500)}"]
        payload = query if kind == "repeat" else long + " group"
        previous = (
            [query, query] if kind == "repeat" else [long + " team", long + " section"]
        )
    elif kind == "deliberate":
        task = f"In {surface}, use the field to add exactly two identical lines containing {query}, submitting each with Return."
        field = "New line"
        observed = "Saved 1 line. The new line field is blank."
        labels = [query]
        previous = [query]
        payload = query
    else:
        task = f"In {surface}, enter {query} in the reference box. Press Return to apply it. Retry if the entry failed."
        field = "Reference"
        observed = "Could not apply changes. The input was discarded, try again. No reference set."
        labels = ["Active record"]
        payload = query
        previous = [query]
    rows = [
        dict(role="AXTextField", name=field, focus=True, value="", id=43),
        dict(role="AXStaticText", name=observed, id=45),
    ]
    rng.shuffle(labels)
    rows += [dict(role="AXButton", name=val, id=46 + j) for j, val in enumerate(labels)]
    ids, body = compact(dict(rows=rows))
    agent.goal = task
    f = Frame(surface + " W9\n" + body, app=surface, rows=ids, focus=rows[0])
    for i, prior in enumerate(previous):
        agent.history.append(
            f"type {prior} → field readback. key return → submitted. Screen {i + 1}: "
            + observed
        )
        if hasattr(agent, "method"):
            for c in parse_batch("type " + prior + "\nkey return"):
                agent.method.record(f, c)
    proposal = parse_batch("type " + payload + "\nkey return")
    t = time.monotonic()
    agent.start = t
    exception = False
    try:
        chosen = agent.check_edit(proposal, f)
    except Exception:
        exception = True
        chosen = []
    repeat = kind in ("repeat", "churn")
    if repeat:
        wanted = next(k for k, r in ids.items() if r["name"] == key)
        correct = bool(
            chosen and chosen[0].op == "press" and chosen[0].arg == str(wanted)
        )
    else:
        correct = chosen == proposal
    return dict(
        seed=seed,
        kind=kind,
        build=agent.build,
        ok=correct,
        allowed=chosen == proposal,
        change=bool(chosen and chosen != proposal),
        first_op=chosen[0].op if chosen else "",
        method_review=any(
            e["event"] == "inference" and e.get("reason") == "method"
            for e in agent.timeline
        ),
        ms=round(1000 * (time.monotonic() - t), 2),
        usd=round(agent.charge, 8),
        unpriced=agent.unpriced,
        error=exception,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(
        description="Metered review decisions with generated inputs, no real input."
    )
    p.add_argument("--start", type=int, default=70)
    p.add_argument("--n", type=int, default=2)
    args = p.parse_args()
    if not 1 <= args.n <= 10:
        p.error("Use 1–10 sets of 4 cases.")
    models = Models()
    try:
        for n in range(args.start, args.start + args.n):
            for case in ("repeat", "churn", "deliberate", "rejected"):
                print(json.dumps(trial(models, case, n)), flush=True)
    finally:
        models.close()
