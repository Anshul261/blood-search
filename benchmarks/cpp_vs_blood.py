#!/usr/bin/env python3
"""Compare the last C++ build with the Blood build on the same generated files and index."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "demo"))
import corpus  # noqa: E402

SEARCHES = {"rare_name": ["invoice"], "common_name": ["img", "--name"], "two_letters": ["py"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpp", type=Path, required=True, help="blood-search built from commit 3a1cab7")
    parser.add_argument("--blood", type=Path, default=ROOT / "build/native/blood-search")
    parser.add_argument("--data", type=Path, required=True, help="Folder for the generated files and indexes")
    parser.add_argument("--output", type=Path, default=ROOT / "docs/cpp-vs-blood.json")
    parser.add_argument("--runs", type=int, default=41)
    parser.add_argument("--builds", type=int, default=5)
    args = parser.parse_args()
    data = args.data.resolve()
    home = data / "home"
    if not home.exists():
        corpus.build(home)
    programs = {"cpp": str(args.cpp.resolve()), "blood": str(args.blood.resolve())}
    environment = dict(os.environ, HOME=str(data))
    rng = random.Random(23)

    def timed(name, *arguments):
        command = [programs[name], "--db", str(data / f"{name}.sqlite3"), *arguments]
        started = time.perf_counter()
        output = subprocess.run(command, check=True, capture_output=True, env=environment).stdout
        return (time.perf_counter() - started) * 1000, output

    def compare(rounds, warmups, action):
        samples = {name: [] for name in programs}
        for number in range(rounds + warmups):
            for name in rng.sample(list(programs), 2):
                duration = action(name)
                if number >= warmups:
                    samples[name].append(duration)
        return {name: {"median_ms": statistics.median(values), "samples_ms": values}
                for name, values in samples.items()}

    def build(name):
        (data / f"{name}.sqlite3").unlink(missing_ok=True)
        return timed(name, "index", str(home))[0]

    results = {"index_build": compare(args.builds, 1, build)}
    info = {name: json.loads(timed(name, "status")[1]) for name in programs}
    if info["cpp"]["fingerprint"] != info["blood"]["fingerprint"] or info["blood"]["files"] != corpus.TOTAL:
        raise RuntimeError("The two indexes differ.")
    matches = {}
    for label, query in SEARCHES.items():
        expected = timed("cpp", "find", "-0", *query)[1]
        matches[label] = expected.count(b"\0")

        def search(name):
            duration, output = timed(name, "find", "-0", *query)
            if output != expected:
                raise RuntimeError(f"{name} returned different paths for {query}.")
            return duration
        results[label] = compare(args.runs, 2, search)
    report = {
        "files": corpus.TOTAL, "runs": args.runs, "index_builds": args.builds,
        "method": "Fresh processes in random order, warm OS cache, startup included, output captured. "
                  "Both programs return the same bytes for every search and build the same index.",
        "queries": SEARCHES, "matches": matches, "platform": platform.platform(),
        "index_bytes": {name: value["bytes"] for name, value in info.items()},
        "binary_sha256": {name: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                          for name, path in programs.items()},
        "results": results,
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(matches, report["index_bytes"])
    for label, result in results.items():
        cpp, blood = result["cpp"]["median_ms"], result["blood"]["median_ms"]
        print(f"{label:12} C++ {cpp:8.2f} ms   Blood {blood:8.2f} ms   {cpp / blood:.2f}x")


if __name__ == "__main__":
    main()
