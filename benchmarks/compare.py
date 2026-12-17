#!/usr/bin/env python3
"""Compare v0.1.0 with the current checkout on the same disposable paths."""

import argparse
import json
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "4e7d4a0a0f7a615ba3466c24ad8e120820d5018e"


def measure(script, db, root, query, runs):
    command = [sys.executable, str(script), "--db", str(db)]
    started = time.perf_counter()
    subprocess.run([*command, "index", str(root)], check=True, stdout=subprocess.DEVNULL)
    build = time.perf_counter() - started
    search = [*command, "find", query, "-0"]
    expected = subprocess.check_output(search)
    if len(expected.split(b"\0")) != 2:
        raise RuntimeError("Expected exactly one result.")
    durations = []
    for _ in range(runs):
        started = time.perf_counter()
        if subprocess.check_output(search) != expected:
            raise RuntimeError("Search returned inconsistent results.")
        durations.append(1000 * (time.perf_counter() - started))
    started = time.perf_counter()
    subprocess.run([*command, "index"], check=True, stdout=subprocess.DEVNULL)
    refresh = time.perf_counter() - started
    with sqlite3.connect(db) as connection:
        count = connection.execute("SELECT count(*) FROM files").fetchone()[0]
        parts = dict(connection.execute("SELECT name,sum(pgsize) FROM dbstat GROUP BY name"))
    return {
        "files": count, "index_bytes": db.stat().st_size,
        "index_mib": round(db.stat().st_size / 1048576, 3),
        "bytes_per_path": round(db.stat().st_size / count, 2),
        "build_seconds": round(build, 3),
        "unchanged_refresh_seconds": round(refresh, 3),
        "warm_query_median_ms": round(statistics.median(durations), 3),
        "storage_bytes": parts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, default=100000)
    parser.add_argument("--runs", type=int, default=21)
    args = parser.parse_args()
    if args.files < 1 or args.runs < 1:
        parser.error("Files and runs must be positive.")
    with tempfile.TemporaryDirectory(prefix="ssearch-compare-") as directory:
        base = Path(directory)
        old = base / "baseline.py"
        old.write_bytes(subprocess.check_output(
            ["git", "show", f"{BASELINE}:super_search.py"], cwd=ROOT
        ))
        root = base / "corpus"
        for i in range(args.files):
            parent = root / f"group-{i // 1000:04d}"
            parent.mkdir(parents=True, exist_ok=True)
            (parent / f"document-{i:08d}.txt").touch()
        query = f"document-{args.files // 2:08d}"
        results = {
            "method": "Same synthetic empty files, warm cache, query includes Python startup.",
            "baseline_commit": BASELINE,
            "runs": args.runs,
            "baseline": measure(old, base / "old.sqlite3", root, query, args.runs),
            "current": measure(ROOT / "reference/python/super_search.py", base / "new.sqlite3", root, query, args.runs),
        }
        results["index_reduction_percent"] = round(
            100 * (1 - results["current"]["index_bytes"] / results["baseline"]["index_bytes"]), 2
        )
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
