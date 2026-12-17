#!/usr/bin/env python3
"""Compare compiled and Python CLIs on the same generated corpus and SQLite index."""

import argparse
import hashlib
import json
import math
import random
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, default=ROOT / "build/native/blood-search")
    parser.add_argument("--files", type=int, default=100000)
    parser.add_argument("--runs", type=int, default=41)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--chart", type=Path)
    args = parser.parse_args()
    if args.files < 1 or args.runs < 1:
        parser.error("Files and runs must be positive.")
    with tempfile.TemporaryDirectory(prefix="blood-native-bench-") as directory:
        base = Path(directory)
        corpus = base / "corpus"
        for i in range(args.files):
            folder = corpus / f"group-{i // 1000:04d}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"document-{i:08d}.txt").touch()
        native_db = base / "native.sqlite3"
        python_db = base / "python.sqlite3"
        programs = {"native": [str(args.native.resolve())],
                    "python": [sys.executable, str(ROOT / "reference/python/super_search.py")]}
        results = {}
        for name, db in (("python", python_db), ("native", native_db)):
            command = programs[name] + ["--db", str(db)]
            start = time.perf_counter()
            subprocess.run(command + ["index", str(corpus)], check=True, capture_output=True)
            elapsed = time.perf_counter() - start
            info = json.loads(subprocess.check_output(command + ["status"]))
            results[name] = {"build_seconds": elapsed, "index_bytes": info["bytes"],
                             "fingerprint": info["fingerprint"]}
        if results["native"]["fingerprint"] != results["python"]["fingerprint"]:
            raise RuntimeError("Index contents differ.")
        query = f"document-{args.files // 2:08d}"
        commands = {name: program + ["--db", str(native_db), "find", "-0", query]
                    for name, program in programs.items()}
        expected = subprocess.check_output(commands["python"])
        samples = {"native": [], "python": []}
        rng = random.Random(47)
        for _ in range(args.runs + 1):
            order = list(commands)
            rng.shuffle(order)
            for name in order:
                start = time.perf_counter()
                output = subprocess.check_output(commands[name])
                duration = (time.perf_counter() - start) * 1000
                if output != expected:
                    raise RuntimeError(f"{name} returned different paths.")
                if _:
                    samples[name].append(duration)
        for name in results:
            results[name]["median_ms"] = statistics.median(samples[name])
            results[name]["samples_ms"] = samples[name]
        report = {
            "files": args.files, "runs": args.runs,
            "method": "Alternating randomized warm CLI launches against the same SQLite file. Includes process startup. Byte-identical results.",
            "native_version": subprocess.check_output(programs["native"] + ["--version"], text=True).strip(),
            "native_binary_sha256": hashlib.sha256(args.native.read_bytes()).hexdigest(),
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "speedup": results["python"]["median_ms"] / results["native"]["median_ms"],
            "results": results,
        }
        encoded = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.write_text(encoded)
        if args.chart:
            old = results["python"]["median_ms"]
            new = results["native"]["median_ms"]
            axis = max(30, math.ceil(max(old, new)/30)*30)
            args.chart.write_text(f'''<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="300" viewBox="0 0 1000 300" role="img" aria-labelledby="title desc">
<title id="title">Native CLI median latency: {new:.2f} milliseconds</title>
<desc id="desc">Python reference {old:.2f} ms; native CLI {new:.2f} ms. Same SQLite file, {args.files:,} generated files, {args.runs} alternating warm launches, identical results. Includes process startup.</desc>
<rect width="1000" height="300" fill="#ffffff"/>
<g font-family="Geist,Arial,sans-serif" fill="#171717">
<text x="24" y="38" font-size="24">{report["speedup"]:.1f}× lower CLI latency on this fixture</text>
<text x="24" y="98" font-size="17">Python reference</text>
<text x="24" y="158" font-size="17">Native CLI</text>
<rect x="210" y="73" width="{old/axis*640:.2f}" height="34" fill="#8b8b8b"/>
<rect x="210" y="133" width="{new/axis*640:.2f}" height="34" fill="#d32f2f"/>
<text x="922" y="98" text-anchor="end" font-size="18">{old:.2f} ms</text>
<text x="922" y="158" text-anchor="end" font-size="18">{new:.2f} ms</text>
<g fill="#555555" font-size="14">
<text x="210" y="206">0</text><text x="423" y="206">{axis//3}</text><text x="637" y="206">{axis*2//3}</text><text x="850" y="206">{axis} ms</text>
<text x="24" y="252">{args.files:,} generated files · {args.runs} alternating warm launches · Same index and identical results</text>
<text x="24" y="278">Includes process startup. Measures indexed CLI lookup, not live scans or total GUI latency.</text>
</g></g></svg>
''')
        print(encoded)


if __name__ == "__main__":
    main()
