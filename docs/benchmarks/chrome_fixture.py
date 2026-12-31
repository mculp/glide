"""Recreate the Chrome benchmark. No agent, input automation or screen capture."""

import argparse
import json
import os
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
PAGE = Path(__file__).with_name("relay.html").read_bytes()
FLAGS = (
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-sync",
    "--disable-background-networking",
    "--disable-extensions",
    "--disable-session-crashed-bubble",
    "--disable-search-engine-choice-screen",
    "--start-maximized",
)


def profile_for(origin):
    site = {
        "setting": 2,
        "last_modified": str(int((time.time() + 11644473600) * 1_000_000)),
    }
    exceptions = {"javascript": {origin + ",*": site}}
    return {
        "profile": {"content_settings": {"exceptions": exceptions}},
        "browser": {"has_seen_welcome_page": True},
        "signin": {"allowed": False},
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, body=b"ok"):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.respond(self.server.page)
            self.server.landing.set()
        elif self.path in ("/loaded", "/shown"):
            self.server.events.append((self.path, time.monotonic()))
            self.respond()
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/check" or self.headers.get("Origin") != self.server.origin:
            self.send_error(403)
            return
        self.server.events.append(("/check", time.monotonic()))
        self.respond()


def score(events, settings, origin):
    profile = settings["profile"]
    exceptions = profile.get("content_settings", {}).get("exceptions", {})
    site = exceptions.get("javascript", {}).get(origin + ",*", {})
    defaults = profile.get("default_content_setting_values", {})
    names = [name for name, _ in events]
    print("Page signals", names)
    print("Site allowed", site.get("setting") == 1)
    print("Global default untouched", "javascript" not in defaults)
    try:
        loaded = names.index("/loaded")
        clicked = names.index("/check", loaded + 1)
        shown = names.index("/shown", clicked + 1)
    except ValueError:
        return False
    print(f"Script loaded to result {events[shown][1] - events[loaded][1]:.3f} s")
    return site.get("setting") == 1 and "javascript" not in defaults


def run(folder, label):
    env = {key: os.environ[key] for key in (
        "HOME", "PATH", "TMPDIR", "USER", "LANG", "LOGNAME", "SHELL", "__CF_USER_TEXT_ENCODING"
    ) if key in os.environ}
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.origin = f"http://127.0.0.1:{server.server_port}"
        server.events = []
        server.landing = threading.Event()
        server.page = PAGE.replace(b"MODEL", label.encode())
        prefs = folder / "Default" / "Preferences"
        prefs.parent.mkdir()
        prefs.write_text(json.dumps(profile_for(server.origin)), encoding="utf-8")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        chrome = subprocess.Popen(
            [CHROME, f"--user-data-dir={folder}", *FLAGS, server.origin + "/"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            if not server.landing.wait(12):
                print("Chrome did not load the test page.")
                return False
            time.sleep(2)
            if server.events or chrome.poll() is not None:
                print("Setup failed. Expected a running browser with JavaScript blocked.")
                return False
            print("Confirm the new window says Relay test. Give the agent the prompt in README.md.")
            print("Check the result and window title yourself before ending the test.")
            input("Press Return here when finished to close the test profile. ")
        finally:
            if chrome.poll() is None:
                chrome.terminate()
                try:
                    chrome.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    chrome.kill()
                    chrome.wait()
            server.shutdown()
        saved = json.loads(prefs.read_text(encoding="utf-8"))
        return score(server.events, saved, server.origin)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open-chrome", action="store_true", required=True)
    parser.add_argument("--label", choices=["Skydive", "Glide", "Blood", "Test"], default="Test")
    args = parser.parse_args()
    if not CHROME.is_file():
        parser.error("Install Chrome in /Applications on macOS.")
    with tempfile.TemporaryDirectory(prefix="glide-chrome-") as directory:
        passed = run(Path(directory), args.label)
    print("Page and saved settings passed" if passed else "Repair unverified")
    raise SystemExit(0 if passed else 1)
