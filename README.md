# Super Search

Local file search using [Blood's bfd and bgrep](https://github.com/anomalyco/blood).
A small Python CLI, a SQLite filename index, and native text search.

No server, account, API key, telemetry, or Python dependencies. Nothing stays running
between commands. Searches have no API cost.

## Install

Linux first. Requires Python 3.10+, SQLite with FTS5 and the trigram tokenizer,
and Blood's `bfd` and `bgrep`. Ubuntu 22.04+ meets the native tools' glibc requirement.
The CLI uses POSIX file locking; Windows is not supported in this version.

Install the Blood tools using their official instructions:

- [bfd](https://blood-lang.org/bfd)
- [bgrep](https://blood-lang.org/bgrep)

Then:

```sh
git clone https://github.com/Anshul261/super_search.git
cd super_search
sh install.sh
export PATH="$HOME/.local/bin:$PATH"
ssearch doctor
```

The installer copies one file to `~/.local/bin/ssearch`. Use `PREFIX=/your/prefix`
to choose another install location. You can also run `python3 super_search.py`
directly. The CLI looks for Blood tools on `PATH`, then in `~/.local/bin`.

## Use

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
not included. Results stream in the engine's discovery order, without sorting.

## Keeping it small

- `bfd` walks the filesystem once when you refresh the index.
- SQLite stores paths and a compact trigram index, not file contents.
- Queries of three or more characters use the trigram index. One- and
  two-character queries scan the path table.
- `bgrep` reads contents on demand. The CLI replaces itself with the native
  process, so there is no Python process buffering search results.
- Refreshes write a separate database and atomically replace the old one.
  Searches can continue during a refresh. Failed refreshes keep the old index.

The index is a snapshot. New, renamed and deleted files appear after `ssearch index`.
There is deliberately no file watcher or scheduled task.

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
python3 benchmarks/bench.py --files 50000 --runs 15
```

The benchmark creates disposable empty files. It measures index build time,
index size, warm filename-query latency including Python startup, and the
largest child process's peak RSS. It does not measure content search or
cold-disk latency. Performance on your filesystem will vary.

An example run on Linux x86_64 with Python 3.12.3, bfd 0.1.2 and 100,000
synthetic files built the index in 0.616 seconds. The index used 30.461 MiB.
The median warm CLI query took 44.873 ms over 21 runs, including Python startup.
The largest child process peaked at 27.434 MiB RSS. This is a filename benchmark,
not a claim about whole-device or document-content search.

Blood binaries are installed separately and are not bundled in this repository.
See their upstream project for compiler availability, supported platforms and
tool limitations.

## License

MIT.
