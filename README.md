# Blood Search

A compiled Linux file launcher built around **[Blood's bfd and bgrep](https://github.com/anomalyco/blood)**.
The desktop, CLI and scheduled indexer require **no Python runtime**.

- Blood `bfd` handles filesystem discovery and live filename matching.
- Blood `bgrep` handles live content search and regular expressions.
- SQLite provides a compact index for repeated filename lookups.
- The launcher, command line, indexer and Office label reader are written in Blood.
  They call two system C libraries: GTK 3 for the window and SQLite for the index.

Blood and its tools are made by [Anomaly](https://anoma.ly). The 0.5.0 package below
is the last C++ build; the source here is Blood.

## Install

Download `blood-search_0.5.0_amd64.deb` from
[the release page](https://github.com/Anshul261/blood-search/releases/tag/v0.5.0):

```sh
sudo apt install ./blood-search_0.5.0_amd64.deb
blood-search app
```

The package targets Ubuntu 22.04+ and Debian 12+, x86-64. It bundles verified Blood
binaries and uses system GTK, GLib and SQLite libraries. `ssearch` is an alias.
There is no server, account, model, telemetry or per-query API fee.

On first launch, select directories with `/folders` or **Settings → Choose folders**.
Type to search. Arrow keys select, Enter opens, Shift+Enter opens the containing
folder, Ctrl+Shift+C copies the path, and Escape closes the launcher.

Bind `/usr/bin/blood-search app` in your desktop's keyboard shortcut settings for
launch-from-anywhere access. Repeated launches focus the same index's existing window.

## Blood-powered search modes

```sh
# No index needed: Blood performs discovery and filename matching.
blood-search live invoice ~/Documents ~/Downloads

# No index needed: Blood searches current file contents.
blood-search text 'purchase order' ~/Documents
blood-search text 'TODO|FIXME' ~/projects --regex

# Indexed filename lookup for repeated searches across large trees.
blood-search index ~/Documents ~/Downloads
blood-search find invoice
blood-search find invoice --name --limit 20
blood-search find invoice --under ~/Documents --json
blood-search find invoice -0
```

Hidden and ignored files are included. Filesystem permissions still apply.
There is no default CLI result cap; `--limit` is explicit. The desktop loads 300
results at a time and offers **Load more**.

`live` uses bfd's matching semantics, including its documented ASCII-only
case-insensitive folding. Indexed `find` uses full Unicode case folding.
Content search is literal and case-insensitive by default; document extraction
for PDFs, Office files and images is not included.

## Sensitivity labels

Indexing also reads Microsoft Purview sensitivity labels from Word, Excel and
PowerPoint files. It reads only label metadata: `docMetadata/LabelInfo.xml`,
`MSIP_Label_*` custom properties and, for encrypted files, the unencrypted
`LabelInfo` stream. It never reads document text and never decrypts anything.

```sh
blood-search labels                       # each label ID with its file count
blood-search find --label 3f1c2a9e        # files with that label (ID prefix)
blood-search find --labeled invoice       # labeled files matching "invoice"
blood-search find --protected             # encrypted Office files
blood-search hide-labeled on              # keep labeled and encrypted files out of normal results
blood-search find invoice --all           # include them for one search
```

Labels are identified by ID, and the first 8 characters are enough for
`--label`. Files store label names only in the older custom-property format,
so names are not shown. Unchanged
files are not read again on refresh. `live` and `text` do not apply the hide
setting. Office files from before 2007 (`.doc`, `.xls`, `.ppt`) are read
through their document properties. Legacy `.dot` and `.pot` templates are
skipped because those extensions usually belong to Graphviz and gettext files.

## Slash commands

Type `/` to browse commands. Tab completes; Enter runs an action.

| Command | Action |
| --- | --- |
| `/name invoice` | Search indexed filenames only |
| `/path archive/invoice` | Search indexed full paths |
| `/live invoice` | Search saved roots directly with Blood bfd, including new files |
| `/refresh` | Refresh the index |
| `/folders` | Choose roots to index |
| `/auto on` / `/auto off` | Control five-minute scheduled refresh |
| `/label` | List sensitivity label IDs; pick one to show its files |
| `/labeled invoice` | Labeled Office files, optionally matching a query |
| `/protected` | Encrypted Office files |
| `/hide on` / `/hide off` | Keep labeled and encrypted files out of normal results |
| `/help` | Show all commands |

Use `/path /home/me/Documents` or `//home/me/Documents` for an absolute-path query.
The native launcher uses a 35 ms typing debounce. The displayed query time measures
execution and result collection, not total keypress-to-display latency.

![Native Blood Search](docs/screenshots/native-launcher.png)

Office results show their label ID or **Encrypted** before the folder.

![Label notes on Office results](docs/screenshots/native-labels.png)

## Automatic refresh

```sh
blood-search auto-refresh enable
blood-search auto-refresh enable --minutes 15
blood-search auto-refresh status
blood-search auto-refresh disable
```

A per-index systemd user timer runs a native oneshot indexer. Scans use two bfd
workers, low CPU/I/O priority, and reuse saved roots and filters. If paths have not
changed, only check metadata is updated. No app-specific watcher stays resident.

Timers work while the user session is running. The default interval is about five
minutes after each completed scan, not an instant filesystem watch.

Enabled timers from the Python release are migrated to the native executable when
the index is refreshed or the native desktop opens. Existing SQLite indexes remain
compatible.

## Index location and scope

The default remains `$XDG_CACHE_HOME/super-search/index.sqlite3`, falling back to
`~/.cache/super-search/index.sqlite3`, for compatibility with earlier releases.
Pass `--db` before the subcommand for another index:

```sh
blood-search --db ~/.cache/work.sqlite3 index ~/work
blood-search --db ~/.cache/work.sqlite3 find notes
```

The index stores paths, not file contents or embeddings. Files and symlink entries
are indexed; directory symlinks are traversed only with `--follow`. Exclusions are
explicit:

```sh
blood-search index ~/projects --threads 2 --exclude node_modules
blood-search index
blood-search status --breakdown
```

Refreshes without new roots preserve saved settings. Use `--clear-excludes` or
`--no-follow` to reset them. Changed snapshots replace the index atomically. Failed
refreshes preserve the previous snapshot. Warning-only scans can publish partial
results; warnings are reported in status and stderr.

## Performance and verification

![Native CLI benchmark](docs/native-benchmark.svg)

On the 100,000-file fixture, median warm CLI latency fell from **24.62 ms** in the
Python reference to **1.26 ms** in the native implementation across 41 alternating
runs. This is a measured indexed-lookup result, not a claim about all filesystem
operations or the full GUI response time.

The [native benchmark](benchmarks/native.py) alternates native and Python launches
against the **same SQLite file**, checks byte-identical results, and includes
process startup. It also verifies both indexers produce the same fingerprint.
See [recorded measurements](docs/native-measurements.json).

The native build in that test was the C++ version. The Blood version replaced it and
was compared with it on another set of 100,000 generated files. Both return the same
bytes and build the same index:

| Task | C++ | Blood |
| --- | ---: | ---: |
| Search: two letters | 40.3 ms | 11.2 ms |
| Search: common name | 7.05 ms | 2.05 ms |
| Search: rare name | 1.00 ms | 0.71 ms |
| Build the index | 428 ms | 374 ms |

[Raw samples](docs/cpp-vs-blood.json) and [script](benchmarks/cpp_vs_blood.py).

The separate live-scan test returned the same three paths across 201 warm runs:
Blood Search `live` **7.22 ms**, fd 10.5.2 **13.83 ms**, GNU find 4.9.0 **20.68 ms**.
That is **1.91× lower latency than fd** and **2.86× lower than GNU find** on this
fixture. No filename index was used in that comparison.
[Commands, versions and raw samples](docs/live-comparison.json).

Tests cover hidden and ignored files, Unicode and malformed UTF-8 paths, overlapping
roots, symlinks, literal patterns, index migration, interrupted/failed scans and
native GUI behavior. The native timer was also exercised through a real systemd
user session, including migration from an existing Python timer.

## Demo

[![Watch the native Blood Search demo](docs/demo-poster-v3.png)](https://github.com/Anshul261/blood-search/releases/download/v0.5.0/blood-search-demo-landscape-v5.mp4)

[X feed video](https://github.com/Anshul261/blood-search/releases/download/v0.5.0/blood-search-demo-portrait-v5.mp4)
· [Landscape video](https://github.com/Anshul261/blood-search/releases/download/v0.5.0/blood-search-demo-landscape-v5.mp4)

This video records the **compiled native v0.5 application** under WSL2. Indexed
lookup and live filesystem comparisons are presented separately, with test
conditions shown. The red-lit blood-rain opening and production sources are in
[`demo/`](demo/). [Recording and benchmark methods](docs/demo.md).

## Build from source

```sh
sudo apt install clang lld make libgtk-3-dev libsqlite3-dev libfontconfig1-dev
git clone https://github.com/Anshul261/blood-search.git
cd blood-search
make -C native
sh install.sh
export PATH="$HOME/.local/bin:$PATH"
blood-search doctor
```

The build needs the [Blood compiler](https://github.com/anomalyco/blood#get-started),
version 0.0.19, and Clang 16 or newer. Ubuntu 22.04 users can get Clang from
[apt.llvm.org](https://apt.llvm.org).

For source installs, install [bfd](https://blood-lang.org/bfd) and
[bgrep](https://blood-lang.org/bgrep) separately. The source installer creates both
command aliases under `~/.local/bin`. Set `PREFIX` for another destination.

Python is used only for development tests, comparison benchmarks, packaging helpers
and video production. The reference implementation is kept under
[`reference/python/`](reference/python/) and is not shipped in the native package.

## Documentation

- [Command reference](docs/commands.md)
- [Architecture and index format](docs/architecture.md)
- [Development, tests and packaging](docs/development.md)
- [Native demo and comparison methods](docs/demo.md)
- [Windows UI-only prototype](windows-preview/README.md)

The supported application target is Linux. The separate Windows WPF prototype
uses sample data and is not a production Windows port.

## Troubleshooting and removal

- Run `blood-search doctor` to check SQLite and the Blood binaries.
- For missing/stale snapshots, run `blood-search index` or `/refresh`.
- For immediate filesystem results, use `live` or `/live`.
- Check `systemctl --user is-system-running` if scheduling is unavailable.
- Inspect `blood-search status` and stderr after scan warnings.

Disable each enabled index timer before uninstalling:

```sh
blood-search auto-refresh disable
sudo apt remove blood-search
```

For a source install, remove the two command symlinks and
`~/.local/lib/super-search`. Index caches stay local until deleted.

## License

MIT. Blood's MIT license and Geist's SIL Open Font License are bundled with the
package. There is no bundled browser or language interpreter.
