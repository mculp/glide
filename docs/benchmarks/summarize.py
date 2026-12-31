"""Recalculate the public reaction and paired tables offline with Python 3.10+."""

import csv
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean, median, quantiles

HERE = Path(__file__).resolve().parent


def read(name):
    with (HERE / name).open(encoding="utf-8", newline="") as data:
        return list(csv.DictReader(data))


def p90(values):
    return quantiles(values, n=10, method="inclusive")[8]


def reactions():
    runs = read("reaction-runs.csv")
    events = defaultdict(list)
    for row in read("reaction.csv"):
        events[row["trial"]].append(row)
    assert set(events) == {run["trial"] for run in runs}
    for mode in ("pixels", "controls"):
        sample = [run for run in runs if run["mode"] == mode]
        gaps = []
        misses = 0
        cost = Decimal(0)
        for run in sample:
            data = events[run["trial"]]
            assert run["full_minute"] == "True"
            assert len(data) == int(run["hits"]) + int(run["misses"])
            previous = 0
            hits = []
            for event in data:
                until = Decimal(event["clicked_ms"])
                assert previous <= until < 60000
                if event["result"] == "hit":
                    start = Decimal(event["appeared_ms"])
                    assert previous <= start < until
                    assert until - start == Decimal(event["reaction_ms"])
                    hits.append(float(until - start))
                    previous = until
                else:
                    assert event["result"] == "miss"
                    misses += 1
            assert len(hits) == int(run["hits"])
            assert abs(mean(hits) - float(run["mean_ms"])) <= 0.051
            gaps.extend(hits)
            cost += Decimal(run["estimated_usd"])
        print(
            f"{mode} · {len(sample)} minutes · {len(gaps)} hits · {misses} misses · "
            f"{len(gaps) / len(sample):.1f} hits/min · mean {mean(gaps):.1f} ms · "
            f"median {median(gaps):.1f} ms · p90 {p90(gaps):.1f} ms · "
            f"{sum(t < 500 for t in gaps)}/{len(gaps)} under 500 ms · "
            f"${cost:.5f} total · ${cost / len(sample):.5f}/min"
        )


def paired():
    runs = read("paired.csv")
    samples = {r["seed"] for r in runs}
    common = samples - {r["seed"] for r in runs if r["passed"] != "1"}
    for controller in ("Glide", "Blood"):
        rows = [r for r in runs if r["controller"] == controller]
        assert len(samples) == len(rows) and {r["seed"] for r in rows} == samples
        passed = sum(int(r["passed"]) for r in rows)
        duration = median(float(r["elapsed_ms"]) for r in rows if r["seed"] in common)
        gaps = [float(t) for r in rows for t in r["input_gaps_ms"].split()]
        cost = sum(Decimal(r["estimated_usd"]) for r in rows)
        print(
            f"{controller} · {passed}/{len(rows)} verified · median on {len(common)} "
            f"shared successes {duration / 1000:.2f} s · input gap median "
            f"{median(gaps):.0f} ms · p90 {p90(gaps):.0f} ms · "
            f"{sum(t < 500 for t in gaps)}/{len(gaps)} under 500 ms · "
            f"${cost:.5f} total · ${cost / passed:.5f}/success"
        )


if __name__ == "__main__":
    reactions()
    paired()
