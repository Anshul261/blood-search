# Development and packaging

## Requirements

- Blood compiler 0.0.19, Clang 16 or newer, LLD and Make
- SQLite with FTS5 and the trigram tokenizer
- Blood `bfd` and `bgrep`
- GTK 3, SQLite and Fontconfig development packages
- For headless desktop tests: Xvfb
- For refresh scheduling: a systemd user session

On Debian/Ubuntu, desktop libraries are available with:

```sh
sudo apt install clang lld make libgtk-3-dev libsqlite3-dev libfontconfig1-dev gir1.2-gsf-1 xvfb
```

Install Blood from its [repository](https://github.com/anomalyco/blood#get-started):
`sh install.sh --version 0.0.19`. Blood is not stable before 1.0, so newer versions may
need source changes. Ubuntu 22.04 has no Clang 16; use [apt.llvm.org](https://apt.llvm.org).
`gir1.2-gsf-1` is only for tests, which write Office files with libgsf.

Install the native search tools using the official
[bfd](https://blood-lang.org/bfd) and [bgrep](https://blood-lang.org/bgrep) instructions.

Python is only a development dependency for tests, package assembly and benchmarks.
To run the historical Python GUI tests too, install `python3-gi` and
`gir1.2-gtk-3.0` and use the system Python.

## Run

```sh
make -C native
build/native/blood-search doctor
build/native/blood-search index ~/Documents
build/native/blood-search app
```

Install locally with `sh install.sh`. This creates `blood-search` and `ssearch`
symlinks under `~/.local/bin`, pointing to the application under
`~/.local/lib/super-search`. Set `PREFIX` for another install root.

## Test

```sh
python3 -m unittest discover -s tests -v
xvfb-run -a python3 -m unittest discover -s tests -v
```

The suite covers literal and Unicode queries, hidden/ignored files, unusual
filename bytes, overlapping roots, symlinks, index replacement, no-change refresh,
schema upgrades, text search, timer generation, GUI cancellation and slash commands.

Build the native executables before running tests. The native GUI test exercises
the compiled application, including query cancellation, command completion,
clipboard copying and index refresh. The Python reference is used for differential
tests and is not installed in the native package.

Use Xvfb for desktop tests on headless machines. The scheduler has also been checked
with a real user timer, including conversion from a Python timer while preserving
its interval.

Capture the native UI using an index containing example files:

```sh
xvfb-run -a build/native/blood-search-ui --db /path/to/example.sqlite3 app --capture /tmp/launcher.png --query invoice
xvfb-run -a build/native/blood-search-ui --db /path/to/example.sqlite3 app --capture /tmp/commands.png --query /
```

## Benchmark

```sh
python3 benchmarks/bench.py --files 100000 --runs 21
python3 benchmarks/compare.py --files 100000 --runs 21
python3 benchmarks/native.py --files 100000 --runs 41
```

All commands create disposable synthetic files. The historical comparison reads the original
v0.1.0 source from Git, so a shallow clone without that commit cannot run it.
It measures both implementations on the same paths.

`bench.py` reports warm query latency including interpreter startup, index size,
build time and the largest child-process peak RSS. It does not measure cold storage,
document extraction or semantic search.

`native.py` alternates the compiled CLI and Python reference against the same
SQLite file. It checks identical result bytes and matching indexer fingerprints.
Both timings include process startup.

## Build the Linux package

```sh
python3 packaging/build_deb.py
```

Build requirements are the ones above, Python, `curl`, `dpkg-deb` and internet access. Output is
`dist/blood-search_<version>_amd64.deb` plus a SHA-256 file.

The builder:

- Downloads pinned bfd 0.1.2 and bgrep 0.1.7 baseline x86-64 archives.
- Verifies them against upstream SHA-256 checksums before extracting binaries.
- Records versions, URLs and digests in `blood-manifest.json`.
- Includes the compiled CLI and GUI, GTK stylesheet, font, licenses and desktop launcher.
- Contains no Python application files and has no Python runtime dependency.
- Declares GTK, GLib, Fontconfig, SQLite and glibc dependencies for apt.
- Installs both command aliases and replaces the pre-0.4 `super-search` package.

Only explicitly listed files are bundled. The demo video, generated corpus,
local indexes, tests, `.env` and Git metadata are not part of the installer.

Inspect and verify a package:

```sh
dpkg-deb --info dist/blood-search_0.5.0_amd64.deb
dpkg-deb --contents dist/blood-search_0.5.0_amd64.deb
cd dist
sha256sum -c blood-search_0.5.0_amd64.deb.sha256
```

An extracted package can run without a system-wide installation. Its native tools
live under `usr/lib/super-search/bin`.

## CI and releases

The GitHub workflow installs Blood and GTK, runs the full suite under Xvfb, checks
the source installer and builds a Debian artifact.

The root `VERSION` file controls the package version. `blood/cli/version.blood` must say
the same; `make` stops when it does not. A release should include
the `.deb` and checksum. Demo videos are separate release assets so installers stay
small. Update the README's versioned links when publishing another release.

Builds target any x86-64 CPU. Set `BLOOD_CPU=x86-64-v3` for a build that needs AVX2.
Inspect symbol versions with `readelf --version-info` when changing the toolchain.
The programs require glibc 2.34.

## Windows work

See the [Windows preview](../windows-preview/README.md). It is a separate native
UI prototype, not a cross-compiled version of the native Linux app.
