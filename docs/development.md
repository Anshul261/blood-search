# Development and packaging

## Requirements

- Python 3.10 or newer
- SQLite with FTS5 and the trigram tokenizer
- Blood `bfd` and `bgrep`
- For the desktop: GTK 3 and PyGObject
- For headless desktop tests: Xvfb
- For refresh scheduling: a systemd user session

On Debian/Ubuntu, desktop libraries are available with:

```sh
sudo apt install python3-gi gir1.2-gtk-3.0 xvfb
```

Install the native search tools using the official
[bfd](https://blood-lang.org/bfd) and [bgrep](https://blood-lang.org/bgrep) instructions.

Use the system Python for distro-provided GI bindings. If creating a virtual
environment, use `--system-site-packages` to make those bindings visible.

## Run

```sh
python3 super_search.py doctor
python3 super_search.py index ~/Documents
python3 super_search.py app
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

The desktop tests skip if GTK or a display is unavailable. Run with Xvfb to exercise
them in a headless environment. Refresh-unit tests validate generated systemd units
but mock enabling/disabling the user schedule. The production process was also
tested separately against a real user timer.

Capture native UI screenshots with generated example files:

```sh
xvfb-run -a python3 tests/capture_desktop.py /tmp/launcher.png
xvfb-run -a python3 tests/capture_desktop.py /tmp/commands.png --query /
GTK_THEME=Adwaita:dark xvfb-run -a python3 tests/capture_desktop.py /tmp/dark.png --dark
```

## Benchmark

```sh
python3 benchmarks/bench.py --files 100000 --runs 21
python3 benchmarks/compare.py --files 100000 --runs 21
```

Both commands create disposable synthetic files. The comparison reads the original
v0.1.0 source from Git, so a shallow clone without that commit cannot run it.
It measures both implementations on the same paths.

`bench.py` reports warm query latency including interpreter startup, index size,
build time and the largest child-process peak RSS. It does not measure cold storage,
document extraction or semantic search.

## Build the Linux package

```sh
python3 packaging/build_deb.py
```

Build requirements are Python, `curl`, `dpkg-deb` and internet access. Output is
`dist/blood-search_<version>_amd64.deb` plus a SHA-256 file.

The builder:

- Downloads pinned bfd 0.1.2 and bgrep 0.1.7 baseline x86-64 archives.
- Verifies them against upstream SHA-256 checksums before extracting binaries.
- Records versions, URLs and digests in `blood-manifest.json`.
- Includes the application, GTK stylesheet, font, licenses and desktop launcher.
- Uses `/usr/bin/python3` so the packaged app finds distro-provided GI bindings.
- Declares Python, GTK, SQLite and glibc dependencies for apt.
- Installs both command aliases and replaces the pre-0.4 `super-search` package.

Only explicitly listed files are bundled. The demo video, generated corpus,
local indexes, tests, `.env` and Git metadata are not part of the installer.

Inspect and verify a package:

```sh
dpkg-deb --info dist/blood-search_0.4.0_amd64.deb
dpkg-deb --contents dist/blood-search_0.4.0_amd64.deb
cd dist
sha256sum -c blood-search_0.4.0_amd64.deb.sha256
```

An extracted package can run without a system-wide installation. Its native tools
live beside the Python files under `usr/lib/super-search/bin`.

## CI and releases

The GitHub workflow installs Blood and GTK, runs the full suite under Xvfb, checks
the source installer and builds a Debian artifact.

`VERSION` in `super_search.py` controls the package version. A release should include
the `.deb` and checksum. Demo videos are separate release assets so installers stay
small. Update the README's versioned links when publishing another release.

## Windows work

See the [Windows preview](../windows-preview/README.md). It is a separate native
UI prototype, not a cross-compiled version of the Python/GTK app.
