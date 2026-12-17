#!/usr/bin/env python3
"""Compare equivalent live filename searches; report indexed lookup separately."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "Work/Invoices/Invoice - December.txt": "Demo invoice.\nPurchase order: DEMO-12\n",
    "Archive/Invoice - March.txt": "Archived demo invoice.\nPurchase order: DEMO-03\n",
    "Personal/Invoice - Laptop.txt": "Generated demo receipt.\n",
    "Work/Proposals/Website proposal.md": "# Generated website proposal\n",
    "Work/Proposals/Research proposal.md": "# Generated research proposal\n",
    "Work/Notes/Meeting notes.txt": "Generated meeting notes.\n",
}


def prepare(base, count):
    base.mkdir(parents=True, exist_ok=True)
    marker = base / ".blood-comparison-fixture"
    corpus = base / "DemoFiles"
    if corpus.exists() and not marker.exists():
        raise RuntimeError("Refusing to reuse an unmarked fixture directory.")
    marker.write_text("Generated comparison fixture.\n")
    for name, text in FILES.items():
        path = corpus / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    handoff = corpus / "Work/Project handoff.txt"
    handoff.unlink(missing_ok=True)
    for i in range(count-len(FILES)):
        folder = corpus / "Library" / f"Batch-{i//1000:03d}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"document-{i:08d}.txt").touch()
    return corpus


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, default=ROOT / "build/native/blood-search")
    parser.add_argument("--fd", type=Path, required=True)
    parser.add_argument("--find", type=Path, default=Path("/usr/bin/find"))
    parser.add_argument("--data", type=Path, default=Path("/tmp/opencode/BloodSearchNativeFilm"))
    parser.add_argument("--output", type=Path, default=ROOT / "docs/live-comparison.json")
    parser.add_argument("--runs", type=int, default=41)
    parser.add_argument("--files", type=int, default=100000)
    args = parser.parse_args()
    if args.runs < 1 or args.files < len(FILES):
        parser.error("Use positive runs and at least six files.")
    native, fd, find = map(lambda p: str(p.resolve()), (args.native, args.fd, args.find))
    corpus = prepare(args.data.resolve(), args.files)
    database = args.data.resolve() / "index.sqlite3"
    subprocess.run([native, "--db", str(database), "index", str(corpus)], check=True, capture_output=True)
    info = json.loads(subprocess.check_output([native, "--db", str(database), "status"]))
    if info["files"] != args.files:
        raise RuntimeError("Unexpected files in the fixture.")
    expected = {os.fsencode(corpus / name) for name in FILES if "invoice" in name.lower()}
    commands = {
        "blood_search_live": [
            native, "live", "-0", "invoice", str(corpus)
        ],
        "fd": [
            fd, "-H", "-I", "-a", "-0", "-t", "f", "-t", "l", "-p", "-F", "-i",
            "-c", "never", "--", "invoice", str(corpus)
        ],
        "gnu_find": [
            find, str(corpus), "(", "-type", "f", "-o", "-type", "l", ")",
            "-a", "-ipath", "*invoice*", "-print0"
        ],
    }
    environment = dict(os.environ, LC_ALL="C")
    samples = {name: [] for name in commands}
    rng = random.Random(614)
    for round_number in range(args.runs+2):
        order = list(commands)
        rng.shuffle(order)
        for name in order:
            started = time.perf_counter()
            completed = subprocess.run(commands[name], capture_output=True, check=True, env=environment)
            duration = (time.perf_counter()-started)*1000
            records = completed.stdout.rstrip(b"\0").split(b"\0") if completed.stdout else []
            if len(records) != len(expected) or set(records) != expected:
                raise RuntimeError(f"{name} returned different paths.")
            if completed.stderr:
                raise RuntimeError(f"{name} emitted scan errors: {completed.stderr!r}")
            if round_number >= 2:
                samples[name].append(duration)
    results = {name: {"median_ms": statistics.median(values), "samples_ms": values}
               for name, values in samples.items()}
    live = results["blood_search_live"]["median_ms"]
    report = {
        "files": args.files, "query": "invoice", "matches": len(expected), "runs": args.runs,
        "method": "Randomized alternating live filesystem scans. Two excluded warmup rounds per tool. Same roots, ASCII case-insensitive literal full-path substring, regular files and symlinks, hidden/ignored paths included, NUL output. Every output checked.",
        "cache": "Warm OS filesystem cache. No filename index is used by any timed command.",
        "platform": platform.platform(),
        "native_version": subprocess.check_output([native, "--version"], text=True).strip(),
        "blood_tools": subprocess.check_output([native, "doctor"], text=True).strip(),
        "fd_version": subprocess.check_output([fd, "--version"], text=True).strip(),
        "find_version": subprocess.check_output([find, "--version"], text=True).splitlines()[0],
        "binary_sha256": {
            "blood_search": hashlib.sha256(Path(native).read_bytes()).hexdigest(),
            "fd": hashlib.sha256(Path(fd).read_bytes()).hexdigest(),
            "find": hashlib.sha256(Path(find).read_bytes()).hexdigest(),
        },
        "commands": commands,
        "results": results,
        "speedup_vs_fd": results["fd"]["median_ms"]/live,
        "speedup_vs_find": results["gnu_find"]["median_ms"]/live,
        "index_info_for_recording_only": info,
        "fixture": str(corpus),
        "database": str(database),
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in
                      ("files", "runs", "fd_version", "find_version", "speedup_vs_fd", "speedup_vs_find")}, indent=2))
    print(json.dumps({name: result["median_ms"] for name, result in results.items()}, indent=2))


if __name__ == "__main__":
    main()
