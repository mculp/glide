"""Offline tests for the app's credential boundary and worker permission checks."""

import itertools
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "engine"), str(ROOT / "packaging")]
import bundled
import inference
from cli import Bridge, available


class AppTests(unittest.TestCase):
    def test_no_environment_credentials(self):
        env = dict(OPENAI_API_KEY="ignored-openai", OPENROUTER_API_KEY="ignored-router",
                   GEMINI_API_KEY="ignored-google", OPENAI_API_KEY_FILE="/missing-key")
        with patch.dict(os.environ, env), patch.object(sys, "_glide_app", True, create=True), \
                patch.object(inference, "_app_keys", {}):
            self.assertEqual(available(), {"router": False, "openai": False})
            inference.configure_app({"router": "example-router"})
            self.assertEqual(inference.key("router"), "example-router")
            self.assertEqual(available(), {"router": True, "openai": False})
            with self.assertRaises(RuntimeError):
                inference.key("google")
            inference.configure_app({"openai": "example-openai"})
            self.assertEqual(available(), {"router": False, "openai": True})

    def test_rejected_packet_is_atomic(self):
        good = {"router": "example-router"}
        with patch.object(inference, "_app_keys", good.copy()):
            for bad in (None, {}, [], {"unknown": "example"}, {"router": "with space"},
                        {"openai": "token\ninjection"}, {"openai": "a" * 1025},
                        {"router": None}, {"router": "new", "openai": False}):
                with self.assertRaises(ValueError):
                    inference.configure_app(bad)
                self.assertEqual(inference._app_keys, good)

    def test_preflight_all_permission_combinations(self):
        for ax, post, listen, screen, images in itertools.product((True, False), repeat=5):
            health = dict(ax=ax, post=post, listen=listen, screen=screen)
            with self.subTest(health=health, images=images):
                app = bundled.AppBridge(panel=True)
                app.active = True
                pending = object()
                app.pending = pending
                request = dict(op="reply", visual=images, task="unsent private answer")
                with patch.object(bundled, "Mac") as driver, patch.object(app, "send") as send, \
                        patch.object(Bridge, "handle") as run:
                    driver.return_value.return_value = health
                    app.handle(request)
                    driver.return_value.assert_called_once_with("health")
                    if ax and post and listen and (screen or not images):
                        run.assert_called_once_with(request)
                        send.assert_not_called()
                    else:
                        run.assert_not_called()
                        self.assertIs(app.pending, pending)
                        self.assertFalse(app.active)
                        self.assertNotIn(request["task"], repr(send.call_args))
                        self.assertEqual(send.call_args.args, ("permission_denied",))
                        missing = send.call_args.kwargs["missing"]
                        self.assertEqual("Screen Recording" in missing, images and not screen)
                        self.assertEqual("Accessibility" in missing, not (ax and post))
                        self.assertEqual("Input Monitoring" in missing, not listen)
                        driver.return_value.return_value = dict.fromkeys(health, True)
                        app.handle(request)
                        run.assert_called_once_with(request)

    def test_local_chat_and_forget_do_not_require_permissions(self):
        app = bundled.AppBridge(panel=True)
        with patch.object(bundled, "Mac") as driver, patch.object(Bridge, "handle") as run:
            for op in ("chat", "forget"):
                req = {"op": op}
                app.handle(req)
                run.assert_called_with(req)
            driver.assert_not_called()
