"""Private bootstrap for the Mac app. No shell, socket, CLI keys or key files."""

import json
import pathlib
import ssl
import sys

from cli import Bridge, available, build_config
from inference import configure_app
from mac import Mac
from metrics import build_id


class AppBridge(Bridge):
    def handle(self, req):
        # macOS can refresh permissions at different times in parent and child.
        # Check in the process doing the work before consuming a continuation.
        if req["op"] in ("run", "reply"):
            health = Mac()("health")
            missing = []
            if not health["ax"] or not health["post"]:
                missing.append("Accessibility")
            if not health["listen"]:
                missing.append("Input Monitoring")
            if req.get("visual", True) and not health["screen"]:
                missing.append("Screen Recording")
            if missing:
                self.active = False
                self.send("permission_denied", missing=missing)
                return
        return super().handle(req)


def self_test():
    # No permission checks, keychain access, window inspection or network calls.
    import encodings.idna
    import unicodedata

    home = pathlib.Path(sys.executable).resolve().parents[1]
    driver = Mac()
    checks = {
        "isolated": bool(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode),
        "portable": all(pathlib.Path(p).resolve().is_relative_to(home) for p in sys.path),
        "driver": driver("clear") == {"ok": True, "number": 0},
        "tls": ssl.create_default_context().cert_store_stats()["x509_ca"] > 0,
        "profiles": all(build_config(p) for p in ("quick", "economy", "router", "direct")),
        "no_inherited_keys": not any(available().values()),
    }
    print(json.dumps(dict(build=build_id(), checks=checks)), flush=True)
    return 0 if all(checks.values()) else 1


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    try:
        packet = json.loads(sys.stdin.buffer.readline(8193))
        if not isinstance(packet, dict) or packet.get("op") != "configure":
            return 64
        configure_app(packet.get("keys"))
        del packet
    except (ValueError, TypeError, UnicodeError):
        return 64
    AppBridge(panel=True).serve()
    return 0
