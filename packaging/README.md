# Build the app and verify a DMG

[Install the ready-made DMG](../README.md#get-started) for everyday use. These steps are for release maintainers.

## Build

Use an Apple silicon Mac with Apple’s Command Line Tools and arm64 Python 3.11 or later. This build was tested with macOS 26.6.2 and Python 3.14. Use the repository root as your working directory.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: --require-hashes -r packaging/requirements.txt
.venv/bin/python -B packaging/build_app.py --dmg
.venv/bin/python -B tests/check_app.py dist/Glide-0.1.0-beta.2-macOS-arm64.dmg
```

The default output folder is `dist`. It contains **Glide.app**, the DMG and `SHA256SUMS`. Omit `--dmg` to build just the app without the three packaging dependencies. Use `--output PATH` for a different staging folder. Never point the build at the installed copy.

The builder downloads an [arm64 CPython archive](https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.14.11%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz) to `.app-cache`. For an offline rebuild pass `--runtime /path/to/archive.tar.gz`. The SHA-256 check runs before extraction in either case.

```text
31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c
```

The runtime notices come from `python/licenses` in the [corresponding full archive](https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.14.11%2B20261215-aarch64-apple-darwin-pgo%2Blto-full.tar.zst). Check its `python/PYTHON.json` license mapping when changing the bundled modules. SHA-256 for the full archive is `3a6941beec77f6dae5163b514498f3e802557e9a19c1147d5c8654a327c7c273`.

## What ships

- The Swift application owns the menu bar, panel, keyboard shortcut, onboarding, Keychain access and permission requests. It sends credentials to its direct child over anonymous pipes. The keys don’t appear in process arguments, user defaults, shell scripts or environment variables.
- The worker links the native driver and CPython. It starts with fixed bundle-relative import paths, no user packages, no bytecode writes and no shell. The parent configures it before the task bridge starts. It uses the system CA bundle for HTTPS.
- The app contains the [license notices](../THIRD_PARTY_NOTICES.md). The standalone package excludes testing code, credentials, build tools and the separate CLI launchers.
- The script applies ad hoc signatures to nested code, then to the app and the read-only disk image. These signatures check integrity. They do not identify a verified Apple developer. This release has no Apple notarization. See [Apple’s first-open instructions](https://support.apple.com/en-us/102445).

## Verify

`tests/check_app.py` verifies the digest and signatures, mounts the DMG without opening Finder, checks the background and icon locations, copies the app to a path with Unicode characters and spaces, and ejects the disk. It checks the untouched copy’s linked libraries, deployment targets, runtime and worker protocol. It then compiles a test-only panel into the temporary copy, simulates permission and credential states, and tests the full bridge without showing windows. Use `--snapshots PATH` to save the offscreen previews.

To test Apple’s password APIs separately, the following creates and deletes a disposable file keychain. It disables prompts in the test process, uses random data, and limits lookups to that keychain. The legacy APIs used for the temporary file are compiled only into the test.

```sh
xcrun swiftc -DGLIDE_SCRATCH_KEYCHAIN native/Credentials.swift tests/ScratchKeychain.swift -o .app-cache/check-keychain
.app-cache/check-keychain
```

For a release, also run the [controller and panel tests](../GUIDE.md#check-or-rebuild). Test the downloaded DMG on a clean Mac before relying on it for sensitive work. Confirm Finder installation, Gatekeeper behavior, secure paste, permission grants, reopening and a disposable live task. The offscreen checks cannot validate a user’s actual permissions or provider balance.
