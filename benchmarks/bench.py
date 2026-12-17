#!/usr/bin/env python3
"""Benchmark a disposable filename corpus. No user files are indexed."""

import argparse
import json
import os
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import tempfile
import time

SCRIPT = Path(__file__).resolve().parents[1] / "reference/python/super_search.py"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, default=50000)
    parser.add_argument("--runs", type=int, default=15)
    args = parser.parse_args()
    if args.files < 1 or args.runs < 1:
        parser.error("--files and --runs must be positive")
    with tempfile.TemporaryDirectory(prefix="ssearch-bench-") as directory:
        base = Path(directory)
        root = base / "corpus"
        root.mkdir()
        for group in range((args.files + 999) // 1000):
            folder = root / f"group-{group:04d}"
            folder.mkdir()
            for i in range(group * 1000, min((group + 1) * 1000, args.files)):
                (folder / f"document-{i:08d}.txt").touch()
        db = base / "index.sqlite3"
        command = [sys.executable, str(SCRIPT), "--db", str(db)]
        started = time.perf_counter()
        subprocess.run([*command, "index", str(root)], stdout=subprocess.DEVNULL, check=True)
        index_seconds = time.perf_counter() - started
        query = f"document-{args.files // 2:08d}"
        expected = os.fsencode(root / f"group-{(args.files // 2) // 1000:04d}" / f"{query}.txt") + b"\0"
        search = [*command, "find", query, "-0"]
        assert subprocess.check_output(search) == expected
        samples = []
        for _ in range(args.runs):
            started = time.perf_counter()
            assert subprocess.check_output(search) == expected
            samples.append((time.perf_counter() - started) * 1000)
        rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        # Linux reports KiB; macOS reports bytes. This is the largest child, not a sum.
        peak_mib = rss / (1048576 if sys.platform == "darwin" else 1024)
        print(json.dumps({
            "platform": platform.system(),
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "files": args.files,
            "query_runs": args.runs,
            "index_seconds": round(index_seconds, 3),
            "index_mib": round(db.stat().st_size / 1048576, 3),
            "warm_cli_query_median_ms": round(statistics.median(samples), 3),
            "warm_cli_query_min_ms": round(min(samples), 3),
            "peak_child_rss_mib": round(peak_mib, 3),
            "notes": "Synthetic empty files; warm cache; query includes Python startup. No content benchmark.",
        }, indent=2))


if __name__ == "__main__":
    main()
