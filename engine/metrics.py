"""Anonymous run receipt. No screen content, app names, goals, model output, or answers."""

import hashlib
import pathlib
import statistics
import sys
from collections import Counter, defaultdict
from functools import lru_cache


@lru_cache(1)
def build_id():
    """Hash the installed runtime at startup. Later edits only affect a new process."""
    root = pathlib.Path(__file__).resolve().parent
    paths = [
        *root.glob("*.py"),
        root / "glide.dylib",
        root / "Panel",
        root.parent / "glide",
        root.parent / "Glide.command",
    ]
    if getattr(sys, "_glide_app", False):
        paths.extend((pathlib.Path(sys.executable), root.parents[1] / "MacOS" / "Glide"))
    h = hashlib.sha256()
    for f in sorted(paths):
        if f.is_file():
            h.update(f.name.encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()[:16]


def model_stats(events):
    groups = defaultdict(list)
    for e in events:
        groups[e["route"]].append(e)

    def med(rows, kind):
        values = [e[kind] for e in rows if e.get(kind) is not None]
        return round(statistics.median(values), 1) if values else None

    return [
        {
            "route": route,
            "calls": len(rows),
            "input": sum(e.get("input", 0) for e in rows),
            "output": sum(e.get("output", 0) for e in rows),
            "cache_reads": sum(e.get("cache_reads") or 0 for e in rows),
            "cache_writes": sum(e.get("cache_writes") or 0 for e in rows),
            "api_ms_p50": med(rows, "ms"),
            "usd": round(sum(e.get("usd", 0) or 0 for e in rows), 8),
            "estimated": any(e.get("estimate", False) for e in rows),
        }
        for route, rows in groups.items()
    ]


def turn_summary(metrics, timeline):
    """Content-free diagnostics for the panel. Never include command arguments."""
    result = {
        k: metrics[k]
        for k in (
            "task_turn",
            "status",
            "reason",
            "calls",
            "usd",
            "unpriced",
            "wall_ms",
            "actions",
            "rejected",
            "active_turns",
            "decision_gap_p50",
            "action_gap_p50",
            "observations",
            "images",
            "steering_updates",
            "model_stats",
        )
    }
    result["operations"] = dict(
        Counter(e["op"] for e in timeline if e["event"] == "attempt")
    )
    result["purposes"] = dict(
        Counter(e["reason"] for e in timeline if e["event"] == "inference")
    )
    result["repeat_warnings"] = sum(e["event"] == "reassess" for e in timeline)
    result["method_changes"] = sum(e["event"] == "redirected" for e in timeline)
    result["navigation_changes"] = sum(e["event"] == "rerouted" for e in timeline)
    result["repeats_avoided"] = sum(e["event"] == "repeat_avoided" for e in timeline)
    result["unchanged_batches"] = sum(
        e["event"] == "effect" and not e["changed"] for e in timeline
    )
    return result
