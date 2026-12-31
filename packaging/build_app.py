#!/usr/bin/env python3
"""Build a self-contained Apple silicon app and, optionally, its drag-install DMG."""

import argparse
import hashlib
import os
import pathlib
import platform
import plistlib
import shutil
import subprocess
import tarfile
import tempfile
import zipfile

Path = pathlib.Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".app-cache"
VERSION = "0.1.0-beta.2"
PRODUCT = f"Glide-{VERSION}-macOS-arm64"
PYTHON = "cpython-3.14.11%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
URL = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/" + PYTHON
SHA256 = "31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c"
TARGET = "arm64-apple-macosx14.2"
MODULES = """
    _bisect _blake2 _bz2 _codecs_cn _codecs_hk _codecs_iso2022 _codecs_jp
    _codecs_kr _codecs_tw _csv _ctypes _decimal _elementtree _heapq _hmac _json
    _lzma _md5 _multibytecodec _pickle _posixsubprocess _queue _random _scproxy
    _sha1 _sha2 _sha3 _socket _statistics _struct _zstd array binascii cmath fcntl
    grp math mmap pyexpat resource select termios unicodedata zlib
""".split()


def run(*args):
    subprocess.run(list(map(str, args)), cwd=ROOT, check=True)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unpack(archive, temp):
    if archive is None:
        archive = CACHE / "runtime.tar.gz"
        if not archive.exists():
            download = temp / "runtime.tar.gz"
            run("/usr/bin/curl", "--fail", "--location", "--silent", "--show-error",
                "--proto", "=https", "--retry", "3", "--output", download, URL)
            if digest(download) != SHA256:
                raise SystemExit("Downloaded Python runtime failed SHA-256 verification")
            shutil.copyfile(download, archive)
    if digest(archive) != SHA256:
        raise SystemExit(f"Wrong SHA-256 for {archive}. Expected {SHA256}")
    with tarfile.open(archive) as tf:
        # Only the files needed for the build, never symlinks or packaged tools.
        for member in tf:
            path = Path(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts:
                continue
            if not member.name.startswith(("python/include/", "python/lib/python3.14/",
                                           "python/lib/libpython3.14.dylib")):
                continue
            dest = temp / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tf.extractfile(member) as src, dest.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    return temp / "python"


def runtime(prefix, frameworks, resources):
    lib = prefix / "lib"
    shutil.copyfile(lib / "libpython3.14.dylib", frameworks / "libpython3.14.dylib")
    std = lib / "python3.14"
    for name in MODULES:
        (extension,) = (std / "lib-dynload").glob(f"{name}.*.so")
        shutil.copyfile(extension, frameworks / extension.name)
    excluded = {
        "test", "tests", "turtledemo", "tkinter", "idlelib", "ensurepip", "venv",
        "site-packages", "dist-packages", "lib-dynload", "sqlite3", "curses",
        "config-3.14-darwin", "__pycache__",
    }
    with zipfile.ZipFile(resources / "python314.zip", "w") as z:
        for f in sorted(std.rglob("*.py")):
            path = f.relative_to(std)
            if excluded.isdisjoint(path.parts):
                z.writestr(zipfile.ZipInfo(str(path)), f.read_bytes(),
                           compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    shutil.copytree(HERE / "licenses", resources / "Licenses")
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(ROOT / name, resources / "Licenses" / name)
    engine = resources / "engine"
    engine.mkdir()
    for src in [*sorted((ROOT / "engine").glob("*.py")), HERE / "bundled.py"]:
        shutil.copyfile(src, engine / src.name)


def sign(path):
    run("/usr/bin/codesign", "--force", "--timestamp=none", "--sign", "-", path)


def build_engine(prefix, helpers):
    frameworks = "Carbon Foundation CoreGraphics ApplicationServices AppKit ScreenCaptureKit Accelerate CoreMedia CoreVideo"
    binary = helpers / "GlideEngine"
    run("xcrun", "clang", "-target", TARGET, "-fobjc-arc", "-Wall", "-Wextra", "-O2",
        "-I", prefix / "include/python3.14", "-L", prefix / "lib", "-lpython3.14",
        "-Wl,-rpath,@executable_path/../Frameworks", "-Wl,-exported_symbol,_glideJSON",
        "-Wl,-exported_symbol,_glideInterrupt",
        *(a for k in frameworks.split() for a in ("-framework", k)),
        "native/capture.m", "native/stream.m", "native/mac.m", "native/Engine.m", "-o", binary)
    sign(binary)
    run(binary, "--self-test")


def swift(out, *sources):
    run("xcrun", "swiftc", "-target", TARGET, "-module-cache-path", CACHE / "modules",
        "-O", "-parse-as-library", *sources, "-o", out)


def art(temp, resources):
    art = temp / "Artwork"
    swift(art, "packaging/Artwork.swift")
    run(art, temp)
    run("/usr/bin/iconutil", "-c", "icns", temp / "Glide.iconset", "-o", resources / "Glide.icns")


def build(temp, archive):
    app = temp / "Glide.app"
    contents = app / "Contents"
    mac, helpers, frameworks, resources = (
        contents / s for s in ["MacOS", "Helpers", "Frameworks", "Resources"]
    )
    for d in (mac, helpers, frameworks, resources):
        d.mkdir(parents=True)
    shutil.copyfile(HERE / "Info.plist", contents / "Info.plist")
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    if VERSION != info["CFBundleShortVersionString"] + "-beta." + info["CFBundleVersion"]:
        raise SystemExit("Version mismatch")
    prefix = unpack(archive, temp)
    runtime(prefix, frameworks, resources)
    for f in sorted(frameworks.iterdir()):
        sign(f)
    build_engine(prefix, helpers)
    art(temp, resources)
    swift(mac / "Glide", "-DGLIDE_APP", "-module-name", "Glide",
          "native/Panel.swift", "native/Guidance.swift", "native/Credentials.swift",
          "native/Setup.swift", "native/App.swift")
    sign(app)
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", app)
    return app


def disk_image(temp, app):
    import dmgbuild
    dmg = temp / (PRODUCT + ".dmg")
    dmgbuild.build_dmg(str(dmg), "Glide", settings={
        "files": [str(app)],
        "symlinks": {"Applications": "/Applications"},
        "icon_locations": {"Glide.app": (155, 188), "Applications": (465, 188)},
        "window_rect": ((180, 160), (620, 360)),
        "background": str(temp / "Install.png"),
        "icon": str(app / "Contents/Resources/Glide.icns"),
        "icon_size": 112,
        "text_size": 14,
        "format": "ULFO",
        "filesystem": "HFS+",
        "size": "96M",
    })
    sign(dmg)
    run("/usr/bin/codesign", "--verify", "--strict", dmg)
    run("/usr/bin/hdiutil", "verify", dmg)
    return dmg


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runtime", type=Path, help="Existing pinned runtime archive, checked before use")
    p.add_argument("--dmg", action="store_true", help="Also produce a disk image and SHA256SUMS")
    p.add_argument("--output", type=Path, default=ROOT / "dist")
    args = p.parse_args()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("Build on an Apple silicon Mac.")
    os.umask(0o022)
    CACHE.mkdir(exist_ok=True)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".glide-", dir=out) as tmp:
        temp = Path(tmp)
        app = build(temp, args.runtime)
        if args.dmg:
            dmg = disk_image(temp, app)
            (temp / "SHA256SUMS").write_text(f"{digest(dmg)}  {dmg.name}\n")
            for item in (dmg, temp / "SHA256SUMS"):
                item.replace(out / item.name)
        existing = out / app.name
        if existing.exists() or existing.is_symlink():
            if existing.is_symlink() or not (existing / "Contents/Helpers/GlideEngine").is_file():
                raise SystemExit(f"Refusing to replace an unknown {existing}")
            existing.rename(temp / "previous.app")
        app.rename(existing)
        print(f"Built {existing}")


if __name__ == "__main__":
    main()
