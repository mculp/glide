"""Inspect a Glide disk image and test a relocated copy without opening Finder.

Run on macOS with the build tools and pinned dmgbuild dependencies. Uses
mock credentials, no desktop operations, network, real Keychain or TCC prompts.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile
import zipfile

from ds_store import DSStore

ROOT = Path(__file__).resolve().parents[1]


def run(*args, **opts):
    return subprocess.run(list(map(str, args)), check=True, timeout=120,
                          capture_output=True, **opts).stdout


def verify_app(app):
    run("codesign", "--verify", "--deep", "--strict", app)
    contents = app / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == "com.mculp.glide" and info["LSUIElement"]
    assert info["LSMinimumSystemVersion"] == "14.2"
    resources = contents / "Resources"
    assert (resources / info["CFBundleIconFile"]).is_file()
    assert (resources / "Licenses/LICENSE.cpython.txt").is_file()
    files = [f for f in contents.rglob("*") if f.is_file()]
    assert not any(f.is_symlink() for f in contents.rglob("*"))
    for f in files:
        assert f.name not in {".env", ".DS_Store", "Glide.command", "glide", "Panel"}
        assert f.suffix not in {".log", ".pyc", ".command", ".jsonl", ".key", ".p12"}
        assert b"/Users/" not in f.read_bytes(), f.name
    with zipfile.ZipFile(resources / "python314.zip") as z:
        assert z.testzip() is None
        assert all(s.endswith(".py") and "site-packages" not in s for s in z.namelist())
    native = [p for p in files if p.parent.name in {"MacOS", "Helpers", "Frameworks"}]
    assert len(native) > 3
    for binary in native:
        run("codesign", "--verify", "--strict", binary)
        assert run("lipo", "-archs", binary).strip() == b"arm64"
    linked = run("otool", "-L", *native).decode()
    for line in linked.splitlines():
        if line.startswith("\t"):
            assert line.strip().startswith(("/usr/lib/", "/System/Library/", "@rpath/libpython3.14.dylib")), line
    targets = re.findall(r"minos (.*)", run("otool", "-l", *native).decode())
    assert len(targets) == len(native)
    assert all(tuple(map(int, v.split(".")[:2])) <= (14, 2) for v in targets)
    print(f"PASS • {len(native)} arm64 binaries, macOS targets, libraries, licenses, signatures and paths")


def worker(app, cwd):
    exe = app / "Contents/Helpers/GlideEngine"
    # The launcher strips these. Verify that the interpreter ignores them too.
    env = {"PATH": "/nonexistent", "HOME": str(cwd), "PYTHONPATH": str(cwd),
           "PYTHONHOME": "/missing", "OPENAI_API_KEY": "do-not-use", "OPENROUTER_API_KEY": "not-a-key"}
    (cwd / "inference.py").write_text("raise RuntimeError('unsafe import')\n")
    check = json.loads(run(exe, "--self-test", env=env, cwd=cwd))
    assert all(check["checks"].values()) and len(check["build"]) == 16
    for names in [("router",), ("openai",), ("openai", "router")]:
        keys = {name: f"dummy-test-{name}" for name in names}
        packet = json.dumps({"op": "configure", "keys": keys}) + '\n{"op":"shutdown"}\n'
        result = run(exe, input=packet.encode(), env=env, cwd=cwd)
        assert b"dummy-test" not in result
        msg = json.loads(result)
        assert msg["event"] == "ready" and msg["build"] == check["build"]
        assert msg["available"] == {k: k in names for k in ("openai", "router")}
    for packet in [b"not JSON", b"{}", b'{"op":"run"}', b'{"op":"configure","keys":{}}',
                   b'{"op":"configure","keys":{"openai":"invalid key"}}',
                   b'{"op":"configure","keys":{"other":"wrong-provider"}}']:
        p = subprocess.run([exe], input=packet + b"\n", capture_output=True, env=env, cwd=cwd, timeout=5)
        assert p.returncode == 64 and not p.stdout and not p.stderr
    print("PASS • moved worker, TLS, import isolation, all provider combinations, rejected invalid startup")
    return check["build"]


def preview(app, snapshots):
    # Replace only the temporary copy's executable after verification.
    swift = ["native/" + f + ".swift" for f in ("Panel", "Guidance", "Setup", "Credentials", "App")]
    exe = app / "Contents/MacOS/Glide"
    run("xcrun", "swiftc", "-DGLIDE_APP", "-DGLIDE_PREVIEW", "-target", "arm64-apple-macosx14.2",
        "-module-cache-path", ROOT / ".app-cache/modules", *swift, "tests/SetupPreview.swift",
        "-o", exe, cwd=ROOT)
    run("codesign", "--force", "--sign", "-", app)
    snapshots.mkdir(parents=True, exist_ok=True)
    print(run(exe, "--preview", snapshots).decode().strip())


def check(dmg, temp, snapshots):
    checksum = hashlib.sha256(dmg.read_bytes()).hexdigest()
    assert f"{checksum}  {dmg.name}" in (dmg.parent / "SHA256SUMS").read_text().splitlines()
    run("hdiutil", "verify", dmg)
    run("codesign", "--verify", "--strict", dmg)
    mount = temp / "Disk"
    mount.mkdir()
    app = temp / "Applications with spaces – 试" / "Glide.app"
    run("hdiutil", "attach", "-nobrowse", "-noautoopen", "-readonly", "-mountpoint", mount, dmg)
    try:
        assert os.readlink(mount / "Applications") == "/Applications"
        assert (mount / ".background.tiff").is_file()
        assert (mount / ".VolumeIcon.icns").is_file()
        with DSStore.open(str(mount / ".DS_Store"), "r") as db:
            assert tuple(db["Glide.app"]["Iloc"]) == (155, 188)
            assert tuple(db["Applications"]["Iloc"]) == (465, 188)
            assert db["."]["icvp"]["backgroundType"] == 2
            assert db["."]["icvp"]["iconSize"] == 112
        run("codesign", "--verify", "--deep", "--strict", mount / "Glide.app")
        run("ditto", mount / "Glide.app", app)
    finally:
        run("hdiutil", "detach", mount)
    print("PASS • checksum, image signature, read-only mount, Finder layout, Applications link, copy and eject")
    verify_app(app)
    build = worker(app, temp)
    preview(app, snapshots or temp / "snapshots")
    print(f"Glide build {build} • SHA-256 {checksum}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dmg", type=Path)
    parser.add_argument("--snapshots", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="glide-check-") as d:
        try:
            check(args.dmg.resolve(), Path(d), args.snapshots.resolve() if args.snapshots else None)
        except subprocess.CalledProcessError as exc:
            print((exc.stderr or b"").decode(errors="replace")[:2000])
            raise
