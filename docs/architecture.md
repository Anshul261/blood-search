# Architecture

Blood Search is a local Python application. It uses Blood's native executables for
filesystem discovery and text search, and SQLite for repeated filename queries.
There is no network service or model in the query path.

```mermaid
flowchart LR
    Disk[Readable files] --> BFD[Blood bfd]
    BFD --> Snapshot[Temporary path snapshot]
    Snapshot --> SQLite[SQLite path and trigram index]
    SQLite --> CLI[CLI filename search]
    SQLite --> GTK[GTK launcher]
    Disk --> BGREP[Blood bgrep]
    BGREP --> Text[Live CLI content search]
    Timer[systemd user timer] --> BFD
```

## Modules

| File | Responsibility |
| --- | --- |
| [`super_search.py`](../super_search.py) | CLI, discovery, index creation and filename lookup |
| [`commands.py`](../commands.py) | Slash-command definitions and pure input parsing |
| [`desktop.py`](../desktop.py) | Native GTK launcher, query workers and keyboard actions |
| [`refresh.py`](../refresh.py) | Per-user systemd units and schedule control |
| [`packaging/build_deb.py`](../packaging/build_deb.py) | Checksum-verified Blood downloads and Debian packaging |
| [`demo/`](../demo/) | Generated corpus, real UI recording and video editing |
| [`windows-preview/`](../windows-preview/) | Separate WPF UI prototype with sample data |

## Index format

The current SQLite `user_version` is `2`.

- `files(id INTEGER PRIMARY KEY, path BLOB NOT NULL)` stores each original path once.
- `paths` is a contentless FTS5 table using the trigram tokenizer, `detail=none`
  and `columnsize=0`.
- `metadata` stores one JSON record containing roots, scan options, file count,
  timestamps, a fingerprint and the scan-warning flag.

The index stores filenames and paths, not file contents or embeddings. Original
bytes are preserved in the path table. Searchable text decodes UTF-8 with replacement
and applies Unicode case folding.

The former format also stored a case-folded path column, a permanent uniqueness
index and FTS document-size data. Removing those copies reduced storage in the
published same-corpus experiment. Index size still depends on path length and
trigram variety.

## Building and refreshing

1. Resolve roots and saved options. Validate that roots are directories.
2. Acquire the per-index advisory file lock.
3. Run `bfd` with hidden/ignored paths included and NUL-separated absolute output.
4. Insert paths into a temporary SQLite table with a primary key to remove duplicates.
5. Hash sorted, length-prefixed path bytes with SHA-256.
6. If the fingerprint matches, update check metadata in the existing database.
7. Otherwise create the path table and trigram index, optimize, vacuum, commit,
   fsync the staging file and atomically replace the old database.

Temporary scan storage uses disk-backed SQLite storage to bound memory use.
Refresh does not hash file contents or examine modification times. Editing a file
without changing its path therefore does not rebuild the filename index.

Readers can keep using the old snapshot while a new one is being built. The lock
prevents simultaneous writers. A failed scan leaves the previous index in place.
Warning-only scans can produce a partial result; metadata records that warnings
were emitted.

Version 1 indexes can supply their saved roots/options to a refresh, which upgrades
them to version 2. Filename queries require the current schema.

## Querying

For a query of at least three characters, lookup forms quoted three-character
tokens and joins the FTS candidate row IDs to `files`. Long queries sample at most
16 distinct trigrams to bound query complexity.

Each candidate is checked against the complete case-folded query. This final
substring check removes false positives caused by tokens appearing separately.
Shorter queries scan the path table.

Directory and basename filters inspect original paths. Results are streamed and
not ranked semantically. The GUI applies a 120 ms debounce, cancels obsolete
queries and fetches results in batches of 300.

## Desktop lifecycle

GTK work runs on the main thread. SQLite queries and blocking operations run in
workers, with results delivered through `GLib.idle_add`. Cancellation interrupts
obsolete SQLite queries. A new input clears old results so Enter cannot open a
stale match.

The app uses a per-index application ID. Another launch for the same database
activates the existing window. Closing the launcher stops its UI process and
terminates an indexer started by that window. Scheduled refresh is independent.

The desktop's displayed query duration covers SQLite lookup and result collection.
It excludes the typing debounce and GTK paint time.

## Text search

The CLI replaces itself with `bgrep` using an argument list, without a shell.
It supplies literal, case-insensitive search by default and streams native output.
The filename snapshot does not constrain `text` roots.

## Refresh scheduling

Each database path maps to a distinct systemd service/timer name. The units live
under `$XDG_CONFIG_HOME/systemd/user`, falling back to `~/.config/systemd/user`.

The service is a oneshot process with two bfd workers, `Nice=10`, idle I/O priority
and a private umask. The timer uses `OnUnitInactiveSec`, so the interval starts
after a scan ends. No Blood Search watcher stays resident between scans.

The user session controls lifetime. The application does not enable lingering or
modify system-wide services.

## Portability

The production implementation currently relies on POSIX locking, signals,
process-group termination and atomic replacement behavior. It also assumes POSIX
path separators in several places. Those behaviors need Windows-specific handling.

The WPF preview demonstrates native Windows rendering only. It does not share the
SQLite index or invoke Blood tools yet. Upstream Windows bfd/bgrep binaries exist,
but their availability does not make this application a finished Windows port.
