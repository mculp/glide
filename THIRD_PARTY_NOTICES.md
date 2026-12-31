# Acknowledgments

Glide’s window capture work grew out of experiments with [DeskDive](https://github.com/lymvista/DeskDive). Its MIT notice is reproduced below. [winctl](https://github.com/NSExceptional/winctl) documents the distinction between screen and window coordinates that informed the mouse driver.

## DeskDive

```text
MIT License

Copyright (c) 2026 DeskDive contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Standalone Mac runtime

Glide.app includes CPython 3.14.11 from the [20261215 python-build-standalone distribution](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215), built for aarch64-apple-darwin. The app contains the shared runtime, a compressed selection of standard library modules, and native extensions. The build leaves out the interpreter launcher, installer, site-packages and development tools. It repackages and ad hoc signs the native code. Glide’s embedding entry point and Python code are separate projects from CPython.

The [runtime license directory](packaging/licenses) contains the CPython notices and the upstream terms for bzip2, Expat, libffi, liblzma, mpdecimal, OpenSSL 3, zlib, zlib-ng and Zstandard. The same files ship inside Glide.app in `Contents/Resources/Licenses`. The runtime and these libraries retain their own licenses. The packaging tools in `packaging/requirements.txt` are used at build time only.
