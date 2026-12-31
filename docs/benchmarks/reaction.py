"""Measure Glide reactions inside a disposable, headless Chromium page.

The page records its own trusted clicks. The controller gets only a rendered
image or public accessibility data. No access to a Mac window or mouse.
"""

import argparse
import json
import os
from pathlib import Path
import statistics
import sys
import time

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "engine"))
from agent import Agent
from cli import available, build_config
from desktop import Frame, compact
from mac import Blocked, Stopped
from metrics import build_id

PROMPT = (
    "Click the blue square as fast as possible. After every hit, click the new "
    "blue square. Keep going for the full minute until the page says Time up."
)
EDGE = 768
SECONDS = 60


class Window:
    pid = win = 1

    def call(self, op, **kwargs):
        if op == "document":
            return {"sheet": False}
        raise Blocked("Unavailable")

    def info(self, chars):
        return {}


class Surface:
    """Convert rendered observations and normal controller commands to browser I/O."""

    pid = 1
    query = ""

    def __init__(self, page, mode):
        self.page = page
        self.window = Window()
        self.mode = mode
        self.session = page.context.new_cdp_session(page)
        self.session.send("Accessibility.enable")
        self.deadline = float("inf")

    def close(self):
        pass

    def m(self, op, **kwargs):
        return {"current": True, "win": 1}

    def controls(self):
        rows = []
        for node in self.session.send("Accessibility.getFullAXTree")["nodes"]:
            role = node.get("role", {}).get("value")
            ident = node.get("backendDOMNodeId")
            if not ident or node.get("ignored") or role not in ("StaticText", "button"):
                continue
            border = self.session.send(
                "DOM.getBoxModel", {"backendNodeId": ident}
            )["model"]["border"]
            x, y = min(border[::2]), min(border[1::2])
            box = [x, y, max(border[::2]) - x, max(border[1::2]) - y]
            rows.append(dict(
                role="AXButton" if role == "button" else "AXStaticText",
                name=node.get("name", {}).get("value", ""),
                id=ident, box=box,
            ))
        return rows

    def check(self):
        if time.monotonic() >= self.deadline:
            raise Stopped("Time up")

    def observe(self, kind="auto", query=""):
        self.check()
        rows = self.controls() if self.mode == "controls" else []
        ids, text = compact({"rows": rows}, query, 3200)
        image = None
        if self.mode == "pixels" or kind == "image" or not rows:
            image = self.page.screenshot(type="jpeg", quality=87)
            text += "\nCurrent window image. Use normalized X Y in [0,1000]."
        title = self.page.title()
        return Frame(
            title + "\n" + text, target=self.window, app=title, evidence=title,
            query=query, rows=ids, baseline=rows, box=[0, 0, EDGE, EDGE], image=image,
        )

    def execute(self, command, frame):
        self.check()
        op, arg = command.op, command.arg
        self.query = ""
        if op in ("press", "tap") and arg.isdigit() and int(arg) in frame.rows:
            x, y, width, height = frame.rows[int(arg)]["box"]
            self.page.mouse.click(x + width / 2, y + height / 2)
        elif op in ("click", "double", "move", "right") and frame.image:
            x, y = (int(value) * EDGE / 1000 for value in arg.split())
            if op == "move":
                self.page.mouse.move(x, y)
            else:
                self.page.mouse.click(
                    x, y, button="right" if op == "right" else "left",
                    click_count=2 if op == "double" else 1,
                )
        elif op == "wait":
            self.page.wait_for_timeout(min(1000, int(arg or 250)))
        elif op in ("image", "see", "find", "list"):
            self.query = arg if op == "find" else ""
            return "Observed", op if op in ("image", "find") else "auto"
        else:
            raise Blocked("Unavailable in this single-window test.")
        # Let the browser draw its next frame before taking another observation.
        self.page.evaluate("new Promise(r => requestAnimationFrame(() => r(true)))")
        return "Input dispatched. Observe the result.", "auto"


def new_page(browser):
    context = browser.new_context(
        viewport={"width": EDGE, "height": EDGE}, device_scale_factor=1,
        service_workers="block", permissions=[], accept_downloads=False,
    )
    context.route("**/*", lambda route: route.abort())
    page = context.new_page()
    page.set_content((HERE / "targets.html").read_text(encoding="utf-8"))
    return page


def measure(browser, mode, seed):
    page = new_page(browser)
    surface = Surface(page, mode)
    cfg = build_config("quick")
    cfg.max_calls = 400  # Let the one-minute clock govern the throughput trial.
    agent = Agent(cfg, desktop=surface)
    try:
        page.evaluate("args => window.startRound(args)", [seed, SECONDS])
        surface.deadline = time.monotonic() + SECONDS
        _, m = agent.run(PROMPT)
        data = page.evaluate("window.roundReport()")
    finally:
        agent.models.close()
        page.context.close()

    hits = data["hits"]
    times = [row["clicked"] - row["appeared"] for row in hits]
    return dict(
        build=build_id(), browser=browser.version, mode=mode, seed=seed,
        seconds=SECONDS, call_limit=cfg.max_calls, budget=cfg.budget,
        completed_window=data["over"], reason=m["reason"], calls=m["calls"],
        images=m["images"], rejects=m["rejected"], model_stats=m["model_stats"],
        usd=m["usd"], unpriced=m["unpriced"], agent_ms=m["wall_ms"],
        correct=len(hits), misses=len(data["misses"]),
        mean_ms=round(statistics.mean(times), 1) if times else None,
        median_ms=round(statistics.median(times), 1) if times else None,
        events=data,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["pixels", "controls"], required=True)
    p.add_argument("--seed", type=int, default=173205)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--paid", action="store_true", required=True,
                   help="Use paid model APIs with a $0.25 soft budget per run.")
    args = p.parse_args()
    if not 0 < args.seed < 2**32:
        p.error("Use a positive 32-bit seed.")
    if not all(available().values()):
        p.error("Quick requires OpenRouter and OpenAI credentials.")
    env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR", "HOME") if k in os.environ}
    with args.output.open("x", encoding="utf-8") as out, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, env=env)
        try:
            result = measure(browser, args.mode, args.seed)
        finally:
            browser.close()
        print(json.dumps(result, indent=2), file=out)
        print(json.dumps({k: v for k, v in result.items() if k != "events"}))


if __name__ == "__main__":
    main()
