# Command reference

`blood-search` is the product command. `ssearch` is an equivalent shorter alias.
The source build produces `build/native/blood-search` and `blood-search-ui`.

## Global options

```sh
blood-search --version
blood-search --help
blood-search --db ~/.cache/work.sqlite3 index ~/work
```

`--db` goes before the subcommand. The default is
`$XDG_CACHE_HOME/super-search/index.sqlite3`, falling back to
`~/.cache/super-search/index.sqlite3`.

## Desktop

```sh
blood-search app
```

The window centers itself, stays above other windows, and fits its result list.
Repeated launches activate the existing window for the same index.

| Key | Action |
| --- | --- |
| Up / Down | Select a result or command |
| Enter | Open the selected file or run the selected command |
| Shift+Enter | Open the selected file's parent folder |
| Ctrl+Shift+C | Copy the selected path |
| Ctrl+L | Focus the search field |
| Tab | Complete the selected slash command |
| Escape | Close Settings, or close the launcher |

The app does not register a global shortcut. Bind `/usr/bin/blood-search app`
in the desktop environment's keyboard settings after installing the package.

### Slash commands

| Input | Meaning |
| --- | --- |
| `invoice` | Case-insensitive literal substring search across indexed paths |
| `/name invoice` | Match the filename only |
| `/path archive/invoice` | Match the full path |
| `/live invoice` | Search saved roots directly with Blood bfd |
| `/refresh` | Rebuild or check the saved index |
| `/folders` | Select new roots and index them |
| `/auto on` | Enable a five-minute refresh timer |
| `/auto off` | Disable the timer |
| `/label` | List label IDs with file counts; Enter shows that label's files |
| `/label a1b2c3d4` | Office files whose label ID starts with `a1b2c3d4` |
| `/labeled` or `/labeled invoice` | Labeled Office files, optionally matching a query |
| `/protected` or `/protected invoice` | Encrypted Office files, optionally matching a query |
| `/hide on` / `/hide off` | Hide or show labeled and encrypted files in normal results |
| `/help` | Show the command list |
| `//home/me/Documents` | Search the literal path `/home/me/Documents` |

Typing an action does not run it. Enter runs the selected action. Unknown commands
and extra arguments to actions are rejected. Commands are not shell expressions.

The desktop loads 300 matches at a time. **Load more** extends the result list.
Search starts after a 35 ms typing debounce. The small time printed beside
matches measures query execution, not total keypress-to-display latency.

## `index`

```sh
blood-search index ~/Documents ~/Downloads /mnt/archive
blood-search index
blood-search index ~/projects --threads 2 --exclude node_modules
```

| Argument | Default / meaning |
| --- | --- |
| `roots...` | One or more directories |
| No roots, existing index | Reuse saved roots, exclusions and follow setting |
| No roots, no index | Index the home directory |
| `--threads N` | bfd workers; `0` means automatic |
| `--follow` | Traverse directory symlinks |
| `--no-follow` | Disable traversal of directory symlinks |
| `--exclude GLOB` | Set explicit exclusion globs; repeatable |
| `--clear-excludes` | Remove saved exclusions |

Supplying new roots starts with default settings unless flags are supplied again.
Refreshes include hidden and ignored entries. Index and lock files are omitted
from their own snapshot. Files and symlink entries are indexed; ordinary
directories are not result entries.

If a root is absent or the scanner fails, the previous index remains available.
A successful scan with unreadable-entry warnings can publish a partial snapshot.
An unmounted drive whose mount directory still exists is not the same as a missing
directory.

## `find`

```sh
blood-search find invoice
blood-search find 'report[2026]' --name --limit 20
blood-search find invoice --under ~/Documents
blood-search find invoice -0
blood-search find invoice --json
blood-search find -- -draft
```

| Option | Meaning |
| --- | --- |
| `--name` | Match only the final filename |
| `--under DIR` | Restrict results to a directory |
| `--limit N` | Stop after N results; `0`, the default, means unlimited |
| `-0`, `--null` | NUL-terminated byte-exact paths |
| `--json` | One JSON object with a `path` field per result |
| `--label ID` | Only Office files with a sensitivity label whose ID starts with `ID` |
| `--labeled` | Only Office files with any sensitivity label |
| `--protected` | Only encrypted Office files |
| `--all` | Include files hidden by `hide-labeled on` |

With `--label`, `--labeled` or `--protected`, the query is optional. Filters
combine, so `--labeled --protected` lists labeled files that are also encrypted.

Queries are literal and case-insensitive. They are not glob, regex, fuzzy or
semantic searches. Unicode case folding is applied. Queries of at least three
characters use the trigram index; shorter queries scan stored paths.

The CLI preserves unusual filename bytes with `-0`. Terminal output escapes
non-printable names, while ordinary pipe output is newline-delimited.

## `labels` and `hide-labeled`

```sh
blood-search labels
blood-search labels --json
blood-search hide-labeled on
blood-search hide-labeled off
blood-search hide-labeled status
```

`labels` prints the number of indexed Office files, how many are labeled,
encrypted or unreadable, and each label ID with its file count. It exits `1`
when the index has no label data yet; run `index` to add it.

`hide-labeled on` stores a setting in the index. Normal `find` results and the
launcher then leave out labeled and encrypted Office files. Label filters and
`--all` still return them. The setting survives refreshes.

## `text`

```sh
blood-search text 'purchase order' ~/Documents
blood-search text 'TODO|FIXME' ~/projects --regex
blood-search text invoice ~/Documents --glob '*.txt' --json
blood-search text -- -draft ~/Documents
```

Content search invokes Blood's `bgrep` directly. It does not need a filename index.
No roots means the current directory. Explicit roots may be files or directories.

| Option | Meaning |
| --- | --- |
| `--regex` | Interpret the query as a regular expression |
| `--case-sensitive` | Disable the default case-insensitive matching |
| `--binary` | Treat binary files as text |
| `--follow` | Follow directory symlinks |
| `--json` | Emit bgrep's ripgrep-compatible JSON Lines |
| `--glob GLOB` | Include or exclude paths; repeatable |
| `--threads N` | Worker count; `0` means automatic |

Text search includes hidden and ignored files and disables bgrep configuration
files for predictable CLI behavior. PDF, Office and image extraction is not included.
Binary-as-text output can contain arbitrary bytes.

## `live`

```sh
blood-search live invoice ~/Documents ~/Downloads
blood-search live invoice ~/Documents --name --limit 20 --json
blood-search live 'report.*2026' ~/Documents --regex
```

Blood's bfd performs both discovery and filename matching, without a SQLite lookup.
No roots means the current directory. The desktop `/live` command uses the roots,
symlink setting and exclusions saved in its index configuration.

Options are `--name`, `--regex`, `--case-sensitive`, `--follow`, `--exclude`,
`--threads`, `--limit`, `--null` and `--json`. Matching is literal by default.
Case-insensitive live matching follows bfd's documented ASCII-only folding;
indexed `find` retains full Unicode case folding. Hidden and ignored files are
included, and duplicate paths from overlapping roots are removed.

## `auto-refresh`

```sh
blood-search auto-refresh enable
blood-search auto-refresh enable --minutes 15
blood-search auto-refresh status
blood-search auto-refresh disable
```

An index must already exist. Intervals range from 1 to 1,440 minutes.
The systemd timer runs in the current user's session and uses two bfd workers.
Timers are per-index, so include `--db` when managing a nondefault index.

The default timer runs about five minutes after each completed scan, with up to
30 seconds of timing slack. It is not an instant file watcher. Stopping the user
session stops its timer; logging back in starts the user session again.

## `status` and `doctor`

```sh
blood-search status
blood-search status --breakdown
blood-search doctor
```

`status` reports roots, file count, build/check times, follow/exclude settings,
scanner warnings, database size, bytes per path and schema version.
`--breakdown` adds SQLite page usage by table when `dbstat` is available.

`doctor` checks SQLite FTS5/trigram and JSON support, bfd and bgrep. It does not check
GTK availability or the systemd user session.

## Exit codes

`find`, `live` and `text` use `0` for matches, `1` for no matches and `2` for errors.
Other CLI operations use `0` for success and `2` for errors. A keyboard interrupt
exits with `130`. Piped output follows POSIX SIGPIPE behavior.
