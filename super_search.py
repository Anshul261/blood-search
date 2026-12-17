#!/usr/bin/env python3
"""Local filename search with SQLite; discovery and text search with Blood."""

import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import quote

VERSION = "0.1.0"
SCHEMA = 1


def tool(name):
    import shutil

    found = shutil.which(name)
    local = Path.home() / ".local" / "bin" / name
    if found:
        return found
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    raise RuntimeError(
        f"{name} is missing. Install it from https://blood-lang.org/{name}."
    )


def default_db():
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache / "super-search" / "index.sqlite3"


def open_index(path):
    if not path.is_file():
        raise RuntimeError("No index yet. Run: ssearch index /path/to/files")
    db = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)
    if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
        db.close()
        raise RuntimeError("Unsupported index version. Rebuild with: ssearch index ROOT")
    db.execute("PRAGMA cache_size=-4096")
    return db


def metadata(db):
    return json.loads(db.execute("SELECT value FROM metadata").fetchone()[0])


def roots_for_index(paths):
    roots = list(dict.fromkeys(str(Path(p).expanduser().resolve()) for p in paths))
    if not roots:
        roots = [str(Path.home())]
    for root in roots:
        if not Path(root).is_dir():
            raise RuntimeError(f"Not a readable directory: {root}")
    return roots


def nul_records(stream):
    pending = b""
    while chunk := stream.read(65536):
        parts = (pending + chunk).split(b"\0")
        yield from parts[:-1]
        pending = parts[-1]
    if pending:
        raise RuntimeError("bfd returned an incomplete path record.")


@contextlib.contextmanager
def index_lock(destination):
    lock = destination.with_name(destination.name + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another index refresh is already running.") from None
        yield lock


def build_index(args):
    import datetime
    import shutil
    import subprocess
    import tempfile
    import time

    destination = args.db
    saved = {}
    if not args.roots and destination.is_file():
        with contextlib.closing(open_index(destination)) as db:
            saved = metadata(db)
    roots = roots_for_index(args.roots or saved.get("roots", []))
    follow = saved.get("follow", False) if args.follow is None else args.follow
    exclusions = saved.get("exclude", []) if args.exclude is None else args.exclude
    if args.clear_excludes:
        exclusions = []
    command = [
        tool("bfd"), "-H", "-I", "-a", "-0", "-t", "f", "-t", "l",
        "--show-errors", "-c", "never", "-j", str(args.threads),
    ]
    if follow:
        command.append("--follow")
    for pattern in exclusions:
        command.extend(["--exclude", pattern])
    command.extend(["--", "", *roots])
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    started = time.perf_counter()
    with index_lock(destination) as lock:
        fd, name = tempfile.mkstemp(prefix=".index-", suffix=".tmp", dir=destination.parent)
        os.close(fd)
        staging = Path(name)
        try:
            with contextlib.closing(sqlite3.connect(staging)) as db:
                db.executescript("""
                    PRAGMA journal_mode=OFF;
                    PRAGMA synchronous=OFF;
                    PRAGMA cache_size=-8192;
                    PRAGMA temp_store=FILE;
                    CREATE TABLE files (
                        id INTEGER PRIMARY KEY,
                        path BLOB NOT NULL UNIQUE,
                        search_path TEXT NOT NULL
                    );
                    CREATE TABLE metadata (value TEXT NOT NULL);
                    CREATE VIRTUAL TABLE paths USING fts5(
                        search_path, content='files', content_rowid='id',
                        tokenize='trigram case_sensitive 1', detail=none
                    );
                """)
                own_files = {os.fsencode(p) for p in (destination, staging, lock)}
                batch = []
                with tempfile.TemporaryFile() as errors:
                    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors) as process:
                        try:
                            for raw in nul_records(process.stdout):
                                if raw and raw not in own_files:
                                    batch.append((raw, raw.decode("utf-8", "replace").casefold()))
                                if len(batch) >= 4096:
                                    db.executemany(
                                        "INSERT OR IGNORE INTO files(path, search_path) VALUES (?, ?)",
                                        batch,
                                    )
                                    batch.clear()
                            db.executemany(
                                "INSERT OR IGNORE INTO files(path, search_path) VALUES (?, ?)", batch
                            )
                            code = process.wait()
                        finally:
                            if process.poll() is None:
                                process.terminate()
                                try:
                                    process.wait(timeout=2)
                                except subprocess.TimeoutExpired:
                                    process.kill()
                            process.stdout.close()
                    errors.seek(0)
                    warnings = bool(errors.read(1))
                    errors.seek(0)
                    shutil.copyfileobj(errors, sys.stderr.buffer)
                if code:
                    raise RuntimeError(f"bfd exited with {code}. Previous index kept.")
                db.execute("INSERT INTO paths(paths) VALUES ('rebuild')")
                count = db.execute("SELECT count(*) FROM files").fetchone()[0]
                info = {
                    "roots": roots,
                    "files": count,
                    "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "follow": follow,
                    "exclude": exclusions,
                    "scan_warnings": warnings,
                }
                db.execute("INSERT INTO metadata VALUES (?)", (json.dumps(info),))
                db.execute(f"PRAGMA user_version={SCHEMA}")
                db.commit()
            with staging.open("rb") as handle:
                os.fsync(handle.fileno())
            os.replace(staging, destination)
            directory_fd = os.open(destination.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            staging.unlink(missing_ok=True)
    elapsed = time.perf_counter() - started
    print(f"Indexed {count:,} paths in {elapsed:.2f}s. {destination.stat().st_size / 1048576:.2f} MiB.")
    if warnings:
        print("Some entries could not be scanned; see bfd's warnings above.", file=sys.stderr)
    return 0


def candidates(query):
    # Sample trigrams to bound SQL work. instr below checks the complete substring.
    grams = list(dict.fromkeys(query[i:i + 3] for i in range(len(query) - 2)))
    if len(grams) > 16:
        grams = [grams[i * (len(grams) - 1) // 15] for i in range(16)]
    return " AND ".join('"' + gram.replace('"', '""') + '"' for gram in grams)


def find_paths(db, query, limit=0, under=None, name_only=False):
    query = query.casefold()
    if not query or "\0" in query:
        raise ValueError("Query must be nonempty and contain no NUL bytes.")
    params = []
    if len(query) >= 3:
        sql = """SELECT f.path FROM paths
                 JOIN files f ON f.id=paths.rowid WHERE paths MATCH ?"""
        params.append(candidates(query))
    else:
        sql = "SELECT f.path FROM files f WHERE 1"
    sql += " AND instr(f.search_path, ?) > 0"
    params.append(query)
    # These filters run on original paths so case folding cannot change root boundaries.
    prefix = os.fsencode(str(under).rstrip(os.sep) + os.sep) if under is not None else None
    count = 0
    for (raw,) in db.execute(sql, params):
        if prefix is not None and not raw.startswith(prefix):
            continue
        if name_only and query not in raw.rsplit(b"/", 1)[-1].decode("utf-8", "replace").casefold():
            continue
        yield raw
        count += 1
        if limit and count >= limit:
            return


def search(args):
    with contextlib.closing(open_index(args.db)) as db:
        found = False
        under = Path(args.under).expanduser().resolve() if args.under else None
        for raw in find_paths(db, args.query, args.limit, under, args.name):
            found = True
            if args.json:
                print(json.dumps({"path": os.fsdecode(raw)}, ensure_ascii=True))
            elif args.null:
                sys.stdout.buffer.write(raw + b"\0")
            elif sys.stdout.isatty():
                path = os.fsdecode(raw)
                print(path if path.isprintable() else ascii(path))
            else:
                sys.stdout.buffer.write(raw + b"\n")
    return 0 if found else 1


def text_search(args):
    command = [
        tool("bgrep"), "--no-config", "--hidden", "--no-ignore",
        "--line-number", "--with-filename", "--no-heading",
        "--color", "never", "-j", str(args.threads),
    ]
    if not args.regex:
        command.append("--fixed-strings")
    if not args.case_sensitive:
        command.append("--ignore-case")
    if args.follow:
        command.append("--follow")
    if args.binary:
        command.append("--text")
    if args.json:
        command.append("--json")
    for pattern in args.glob:
        command.extend(["--glob", pattern])
    roots = [str(Path(p).expanduser().absolute()) for p in args.roots] or [str(Path.cwd())]
    command.extend(["-e", args.query, "--", *roots])
    os.execv(command[0], command)


def status(args):
    with contextlib.closing(open_index(args.db)) as db:
        info = metadata(db)
    info["database"] = str(args.db)
    info["bytes"] = args.db.stat().st_size
    print(json.dumps(info, indent=2))
    return 0


def doctor(_args):
    import subprocess

    print(f"super-search {VERSION}; Python {sys.version.split()[0]}; SQLite {sqlite3.sqlite_version}")
    ok = True
    with contextlib.closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE probe USING fts5(path, tokenize='trigram')")
    for name in ("bfd", "bgrep"):
        try:
            path = tool(name)
            result = subprocess.run([path, "--version"], capture_output=True, text=True, check=True)
            print(f"{result.stdout.strip()}: {path}")
        except (RuntimeError, subprocess.CalledProcessError) as error:
            print(str(error), file=sys.stderr)
            ok = False
    return 0 if ok else 2


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("Must be zero or greater.")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--db", type=Path, default=default_db(), help="Index file location.")
    commands = parser.add_subparsers(dest="command", required=True)
    index = commands.add_parser("index", help="Build or refresh an atomic filename snapshot.")
    index.add_argument("roots", nargs="*", help="Directories. Reuse saved roots, or home on first run.")
    index.add_argument("--threads", type=nonnegative, default=0, help="bfd workers; 0 means auto.")
    index.add_argument("--follow", action=argparse.BooleanOptionalAction, default=None,
                       help="Follow directory symlinks. Saved on refresh.")
    exclusions = index.add_mutually_exclusive_group()
    exclusions.add_argument("--exclude", action="append", help="Set exclusion globs; repeatable. Saved on refresh.")
    exclusions.add_argument("--clear-excludes", action="store_true", help="Remove saved exclusion globs.")
    index.set_defaults(run=build_index)
    find = commands.add_parser("find", help="Search indexed paths by case-insensitive literal substring.")
    find.add_argument("query")
    find.add_argument("--limit", type=nonnegative, default=0, help="Stop after N matches; 0 means all.")
    find.add_argument("--under", help="Restrict results to this directory.")
    find.add_argument("--name", action="store_true", help="Match only the filename.")
    output = find.add_mutually_exclusive_group()
    output.add_argument("-0", "--null", action="store_true", help="NUL-separated, byte-exact paths.")
    output.add_argument("--json", action="store_true", help="One JSON object per path.")
    find.set_defaults(run=search)
    text = commands.add_parser("text", help="Search current file contents with bgrep; no index needed.")
    text.add_argument("query")
    text.add_argument("roots", nargs="*", help="Files or directories; default is the current directory.")
    text.add_argument("--regex", action="store_true", help="Interpret the query as a regular expression.")
    text.add_argument("--case-sensitive", action="store_true")
    text.add_argument("--binary", action="store_true", help="Treat binary files as text.")
    text.add_argument("--follow", action="store_true", help="Follow directory symlinks.")
    text.add_argument("--json", action="store_true", help="bgrep's ripgrep-compatible JSON Lines.")
    text.add_argument("--glob", action="append", default=[], help="bgrep include/exclude glob; repeatable.")
    text.add_argument("--threads", type=nonnegative, default=0, help="bgrep workers; 0 means auto.")
    text.set_defaults(run=text_search)
    commands.add_parser("status", help="Show index roots, age, size and scan warnings.").set_defaults(run=status)
    commands.add_parser("doctor", help="Check Python, SQLite and Blood tools.").set_defaults(run=doctor)
    args = parser.parse_args(argv)
    args.db = args.db.expanduser().absolute()
    try:
        return args.run(args)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        print(f"ssearch: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    import signal

    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
