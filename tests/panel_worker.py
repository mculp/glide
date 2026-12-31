"""Pipe integration test only. No network, input monitoring or macOS control."""

from contextlib import nullcontext
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from agent import Agent
from cli import Bridge
from desktop import Frame
from feedback import DIAG


class Window:
    pid, win, query = 1, 21, ""

    def __init__(self):
        self.count = 0

    def m(self, *args, **kwargs):
        return {"current": True, "win": self.win}

    def observe(self, *args):
        return Frame(
            f"Screen {self.count}",
            app="Test",
            target=self,
            rows={1: dict(role="AXButton", name="Option " + str(self.count))},
        )

    def execute(self, command, frame):
        assert command.op == "press" and self.count < 2
        self.count += 1
        return f"Applied change {self.count}", "auto"

    def close(self):
        pass


class Stub:
    def __init__(self):
        self.calls = 0

    def request(self, route, system, text, image, limit, signals):
        if system == DIAG:
            record = json.loads(text)
            assert record["latest_question"] == "What just happened?"
            assert len(record["recent_actions"]) == 2 and image is None
            assert "local summary" in record["discussion"][-1][-1]
            return '{"answer":"Second change was attempted.","mark":null}', dict(
                usd=0.001, route=route, ms=1, input=1, output=1
            )
        # A deterministic substitute for remote inference exercises the real
        # protocol and accounting, including continuity through a second limit.
        n = self.calls
        self.calls += 1
        assert ("First private request 🤖" in text) == (n <= 4)
        assert ("the second one" in text) == (1 <= n <= 4)
        assert ("First or second?" in text) == (1 <= n <= 4)
        assert ("Applied change 1" in text) == (2 <= n <= 4)
        assert ("Applied change 2" in text) == (3 <= n <= 4)
        assert ("New request" in text) == (n >= 5)
        answer = (
            "ask First or second?",
            "press 1",
            "press 1",
            "done Confirmed",
            "PASS",
            "done Fresh",
            "PASS",
        )[n]
        return answer, dict(
            usd=0.025 if n <= 1 else 0.01, route=route, ms=1, input=1, output=1
        )

    def close(self):
        assert self.calls == 7


if __name__ == "__main__":
    window = Window()
    bridge = Bridge(True)
    bridge.models = Stub()

    def isolated(config, **kwargs):
        if window.count == 1:
            config.max_calls = 1
        return Agent(config, desktop=window, **kwargs)

    with (
        patch("cli.Agent", isolated),
        patch("cli.Escape", return_value=nullcontext()),
        patch("cli.available", return_value=dict(openai=True, router=True)),
    ):
        bridge.serve()
