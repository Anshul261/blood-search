# Blood Search

Local file search using [Blood's bfd and bgrep](https://github.com/anomalyco/blood).
A native Linux desktop app and CLI with a compact SQLite filename index.

No server, account, API key or telemetry. Searches have no API cost.
Optional auto-refresh exits after each scan, with no resident watcher.

## Watch the demo

[![Watch the Blood Search demo](docs/demo-poster-v2.png)](https://github.com/Anshul261/super_search/releases/download/v0.4.0/blood-search-demo-landscape-v2.mp4)

[Watch the landscape demo](https://github.com/Anshul261/super_search/releases/download/v0.4.0/blood-search-demo-landscape-v2.mp4)
· [Download the X feed version](https://github.com/Anshul261/super_search/releases/download/v0.4.0/blood-search-demo-portrait-v2.mp4)

The revised opening features 3D blood rain under red lighting, a liquid wordmark
reveal, and prominent Blood credits.

The demo records the working Linux app under WSL2 against 100,000 generated files.
App footage plays at 1×. The measured median warm CLI lookup was **20.2 ms** over
21 runs, including Python startup. The filename index occupied **16.0 MiB**.
These are measurements from this fixture, not guarantees for every filesystem.
[Measurement details and recording instructions](docs/demo.md).

## Built around Blood

- **Blood's `bfd`** discovers files, including hidden and ignored paths.
- **Blood's `bgrep`** searches current file contents through the CLI.
- **SQLite** handles indexed filename and path lookup.
- **Python and GTK** provide the CLI and desktop launcher.

Blood tools are made by [Anomaly](https://anoma.ly). Blood Search was built with
[OpenCode](https://opencode.ai). The app is written in Python; using the Blood
compiler is not required.

## Documentation

- [Complete command reference](docs/commands.md)
- [Architecture and index format](docs/architecture.md)
- [Development, testing and packaging](docs/development.md)
- [Demo production, measurements and X post](docs/demo.md)
- [Windows UI prototype](windows-preview/README.md)

## Platform status

The functional desktop app and CLI target Linux. The downloadable `.deb` targets
Ubuntu 22.04+ and Debian 12+ on x86-64. The demo was recorded on Linux under WSL2.

There is also a native Windows WPF **UI-only prototype**, rendered on a Windows
host. It uses sample data. Real indexing, native Blood invocation, file locking
and Task Scheduler integration have not been connected to that prototype.
See [Windows preview instructions](windows-preview/README.md).

## Install the desktop app

Download `blood-search_0.4.0_amd64.deb` from
[the release page](https://github.com/Anshul261/super_search/releases/tag/v0.4.0).
The package targets Ubuntu 22.04+ and Debian 12+ on x86-64.

```sh
sudo apt install ./blood-search_0.4.0_amd64.deb
```

Open **Blood Search** from the applications menu, or run `blood-search app`.
On first launch, choose directories with `/folders` or **Settings → Choose folders**,
then type a filename.
The app opens as a centered, floating Spotlight-style launcher. Type to search,
use the arrow keys to select, and press Enter to open a file. Shift+Enter opens its
folder, Ctrl+Shift+C copies its path, Ctrl+L focuses search, and Escape closes the
launcher. Nothing stays running after it closes, apart from an enabled refresh timer.
Repeated launches focus the existing window for that index.

Type `/` for the command palette. Tab completes the selected command; Enter runs
it. Typing a command does not execute it.

| Command | Action |
| --- | --- |
| `/name invoice` | Search filenames only |
| `/path projects/notes` | Search full paths |
| `/refresh` | Refresh the index now |
| `/folders` | Choose folders to index |
| `/auto on` or `/auto off` | Enable or disable 5-minute scheduled refresh |
| `/help` | Show the command list |

Searches are literal. Use `/path /home/me/Documents` or `//home/me/Documents`
to search a path that starts with `/`, instead of entering a command.

**Settings** holds folder selection, manual refresh, automatic refresh and the last
check time. The footer shows the real index size. Search results load in batches
of 300, with a **Load more** button.

To launch from anywhere, bind `blood-search app` to a shortcut in your desktop's
Keyboard Shortcuts settings. The packaged command is `/usr/bin/blood-search app`.
The app does not register a global shortcut automatically.

### Screenshots

These are native GTK windows with generated example files.

![File launcher](docs/screenshots/launcher.png)
![Slash commands](docs/screenshots/commands.png)

The download bundles both Blood tools. Python, GTK 3 and SQLite are system
dependencies installed by `apt` if needed. There is no bundled browser or Python
runtime. Desktop search covers filenames and paths; content search is available
through `ssearch text`.

`blood-search` and `ssearch` run the same CLI. The shorter alias and the existing
cache paths remain compatible with releases published under the name Super Search.
Installing the `blood-search` Debian package replaces the older `super-search` package.

## Install from source

Linux first. Requires Python 3.10+, SQLite with FTS5 and the trigram tokenizer,
and Blood's `bfd` and `bgrep`. Ubuntu 22.04+ meets the native tools' glibc requirement.
The CLI uses only Python's standard library and POSIX file locking.
The desktop also needs `python3-gi` and `gir1.2-gtk-3.0`.
Windows and macOS packages are not provided.

Install the Blood tools using their official instructions:

- [bfd](https://blood-lang.org/bfd)
- [bgrep](https://blood-lang.org/bgrep)

Then:

```sh
git clone https://github.com/Anshul261/super_search.git
cd super_search
sh install.sh
export PATH="$HOME/.local/bin:$PATH"
blood-search doctor
```

The installer puts the application in `~/.local/lib/super-search` and links
`~/.local/bin/blood-search` and `~/.local/bin/ssearch` to it.
Use `PREFIX=/your/prefix` to choose another location.
You can also run `python3 super_search.py` directly. The CLI first looks for
bundled Blood tools, then on `PATH`, then in `~/.local/bin`.

## Use

The examples use the shorter `ssearch` alias. `blood-search` accepts the same arguments.

```sh
# Index any directories you can read, including mounted drives.
ssearch index ~/Documents ~/Downloads /mnt/archive

# Search full paths by literal substring, ignoring case.
ssearch find invoice
ssearch find 'report[2026]' --name
ssearch find invoice --under ~/Documents --limit 20

# Byte-exact output for filenames containing newlines or unusual bytes.
ssearch find invoice -0
ssearch find invoice --json

# Read current file contents with bgrep. No index is needed.
ssearch text 'invoice total' ~/Documents
ssearch text 'TODO|FIXME' ~/projects --regex
ssearch text 'invoice' ~/Documents --glob '*.txt' --json

# A query beginning with "-" goes after "--".
ssearch find -- -draft
ssearch text -- -draft ~/Documents

# Rebuild using the previous roots. See the snapshot's age and size.
ssearch index
ssearch status
ssearch status --breakdown
```

The first `index` without roots uses your home directory. `text` without roots
uses your current directory. `find` searches the indexed roots.

Hidden files and ignored files are included by default. There is no project
sandbox, filename-extension allowlist, file-size cap, or default result cap.
OS permissions still apply. `bfd` reports unreadable entries, and `status`
records whether a scan emitted warnings.

Filename search returns files and symlink entries, not ordinary directories.
Directory symlinks are not traversed unless you pass `--follow` to `index` or
`text`. Blood's own limits still apply, including bfd's documented 256-level
directory-depth limit.

Text search is literal and case-insensitive by default. Use `--regex`,
`--case-sensitive`, or `--binary` as needed. `--binary` treats binary files as
text and can emit arbitrary bytes. PDF, Office and image text extraction is
not included. Text results stream in the engine's discovery order, without sorting.

## Automatic refresh

After building your first index, check **Auto-refresh every 5 minutes** in the app,
or use:

```sh
ssearch auto-refresh enable
ssearch auto-refresh enable --minutes 15
ssearch auto-refresh status
ssearch auto-refresh disable
```

This installs a timer in your systemd user session. It keeps working after the app
closes, while your user session is running. No root access is needed. It starts
within about 2 minutes, then runs about 5 minutes after each scan finishes,
with up to 30 seconds of scheduling jitter. It does not promise instant updates.
If your user session stops at logout, it resumes when you log back in.

Each scan uses 2 bfd workers, lower CPU priority and idle I/O priority. It compares
the full set of filenames with the previous scan. If they are unchanged, only the
last-checked metadata is updated. It does not read file contents, and it does not
rebuild the trigram index on unchanged scans.

The timer is specific to the index selected by `--db`. It reuses saved folders,
exclusions and symlink settings. If a configured directory is missing, the scan
fails and keeps the previous index.
Disable auto-refresh before uninstalling the application.

## Keeping it small

- `bfd` walks the filesystem once when you refresh the index.
- SQLite stores each original path once and a contentless trigram index.
  There is no second case-folded path column, permanent duplicate-check index
  or per-document token-count table.
- Queries of three or more characters use the trigram index. One- and
  two-character queries scan the path table.
- `bgrep` reads contents on demand. The CLI replaces itself with the native
  process, so there is no Python process buffering search results.
- Changed snapshots write a separate database and atomically replace the old one.
  Searches can continue during a refresh. Failed refreshes keep the old index.

The index is a snapshot. New, renamed and deleted files appear after a manual
or scheduled refresh. Indexes from v0.1.0 are upgraded on the next `ssearch index`.

The index lives at `$XDG_CACHE_HOME/super-search/index.sqlite3`, or
`~/.cache/super-search/index.sqlite3`. Each published index has mode `0600`.
Place `--db /path/to/index.sqlite3` **before** the subcommand to use another index.
You can use separate indexes for separate drives.

```sh
ssearch --db ~/.cache/work-search.sqlite3 index ~/work
ssearch --db ~/.cache/work-search.sqlite3 find notes
```

You can reduce scan CPU with `--threads 2`. Exclusions are explicit:

```sh
ssearch index ~/projects --threads 2 --exclude node_modules
```

Refreshes without roots reuse saved roots, exclusions and symlink settings.
Use `--clear-excludes` or `--no-follow` to reset them. Supplying new roots starts
with default settings unless you also supply flags.
For a whole-filesystem scan, choose exclusions
for virtual filesystems such as `/proc`, `/sys` and `/dev`; reading their contents
is not the same as reading ordinary files.

`find` and `text` exit with `0` for matches, `1` for no matches, and `2` for
errors. `index`, `status` and `doctor` use `0` for success and `2` for errors.
Use `-0` or JSON for machine-readable filename results.

## Test and measure

Install both Blood tools, then:

```sh
python3 -m unittest discover -s tests -v
xvfb-run -a python3 -m unittest discover -s tests -v
python3 benchmarks/bench.py --files 50000 --runs 15
python3 benchmarks/compare.py --files 100000 --runs 21
```

GTK integration tests need a display and the desktop dependencies. On a headless
machine, `xvfb-run` supplies a display. Without GTK, the desktop tests are skipped.
The comparison benchmark needs the v0.1.0 commit in your local Git history.

The benchmark creates disposable empty files. It measures index build time,
index size, warm filename-query latency including Python startup, and the
largest child process's peak RSS. It does not measure content search or
cold-disk latency. Performance on your filesystem will vary.

One same-corpus run with 100,000 synthetic files, Python 3.12.3 and bfd 0.1.2
reduced the index from 30.766 MiB to 13.992 MiB, a 54.52% reduction.
That is 146.72 bytes per path in this fixture. The new index built in 0.521 seconds,
an unchanged refresh took 0.154 seconds, and the median warm CLI query took
26.970 ms across 21 runs. Path length and trigram variety affect index size.
These are filename measurements, not whole-device or content-search guarantees.

## Build a package

Requires Python 3, `curl`, `dpkg-deb` and internet access during the build:

```sh
python3 packaging/build_deb.py
```

The builder downloads pinned bfd 0.1.2 and bgrep 0.1.7 baseline x86-64 releases,
checks each archive against upstream SHA-256 checksums, and writes a `.deb`
and checksum file under `dist/`. The baseline binaries do not require AVX2.
Only an explicit list of application files goes into the package. Local indexes,
`.env`, Git metadata and test fixtures are excluded.

The app requires no network connection after installation.
Blood's MIT license and Geist's SIL Open Font License are included in the package.
The bundled font comes from [Google Fonts' Geist source](https://github.com/google/fonts/tree/main/ofl/geist).
See [Blood](https://github.com/anomalyco/blood) for tool and platform limits.

## Troubleshooting

- **No index yet:** run `blood-search index ~/Documents`, or choose folders in Settings.
- **Desktop dependencies missing:** install `python3-gi` and `gir1.2-gtk-3.0`.
  On Debian/Ubuntu, use the system Python so it can load those packages.
- **Missing bfd or bgrep:** run `blood-search doctor`. A source installation needs
  the upstream tools; the `.deb` bundles them.
- **Stale results:** run `/refresh` or `blood-search index`. Content search reads
  files directly, but filenames come from the latest snapshot.
- **Auto-refresh unavailable:** it requires a running systemd user session.
  Check `systemctl --user is-system-running`.
- **Scan warnings:** inspect `blood-search status` and the scanner's stderr.
  Unreadable entries can result in a partial snapshot.

## Uninstall

If auto-refresh is enabled, disable each index's scheduled refresh first:

```sh
blood-search auto-refresh disable
sudo apt remove blood-search
```

For a source installation, remove the installed `blood-search` and `ssearch`
symlinks and `~/.local/lib/super-search`. Cached indexes remain local until you
delete them. For custom indexes, pass their `--db` location when disabling timers.

## License

MIT.
