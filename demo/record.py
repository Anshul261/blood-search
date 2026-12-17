#!/usr/bin/env python3
"""Record the real GTK app against generated files, without changing app code."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "reference/python"))
import super_search
import refresh

SPECIAL = {
    "Work/Invoices/Invoice - December.txt": "Demo invoice for December.\nPurchase order: DEMO-2026-12\n",
    "Archive/Invoice - March.txt": "Archived demo invoice.\nPurchase order: DEMO-2026-03\n",
    "Personal/Invoice - Laptop.txt": "Demo laptop receipt.\n",
    "Work/Proposals/Website proposal.md": "# Website proposal\nGenerated demonstration document.\n",
    "Work/Proposals/Research proposal.md": "# Research proposal\nGenerated demonstration document.\n",
    "Work/Notes/Meeting notes.txt": "Generated demonstration notes.\n",
}


def prepare(base, output):
    base.mkdir(parents=True, exist_ok=True)
    marker = base / ".super-search-demo"
    root = base / "DemoFiles"
    if root.exists() and not marker.exists():
        raise RuntimeError("Refusing to reuse a directory without the demo marker.")
    marker.write_text("Generated Blood Search demo fixture.\n")
    root.mkdir(exist_ok=True)
    handoff = root / "Work/Project handoff.txt"
    if handoff.exists():
        handoff.unlink()
    for name, contents in SPECIAL.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
    for i in range(100000 - len(SPECIAL)):
        folder = root / "Library" / f"Batch-{i // 1000:03d}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"document-{i:08d}.txt").touch()
    database = base / "index.sqlite3"
    command = [sys.executable, str(ROOT / "reference/python/super_search.py"), "--db", str(database)]
    subprocess.run([*command, "index", str(root)], check=True, capture_output=True)
    info = super_search.index_info(database, breakdown=True)
    if info["files"] != 100000:
        raise RuntimeError("The demo corpus must have exactly 100,000 files.")
    find = [*command, "find", "invoice", "-0"]
    expected = subprocess.check_output(find)
    if len(expected.split(b"\0")) != 4:
        raise RuntimeError("Expected three invoice matches.")
    samples = []
    for _ in range(21):
        started = time.perf_counter()
        if subprocess.check_output(find) != expected:
            raise RuntimeError("Benchmark result changed.")
        samples.append(1000 * (time.perf_counter() - started))
    metrics = {
        "files": info["files"],
        "index_bytes": info["bytes"],
        "index_mib": info["bytes"] / 1048576,
        "query": "invoice",
        "matches": 3,
        "runs": len(samples),
        "warm_cli_median_ms": statistics.median(samples),
        "warm_cli_samples_ms": samples,
        "method": "Warm filename search. 21 fresh CLI processes, including Python startup. Generated files.",
        "platform": "Linux / WSL2",
        "version": super_search.VERSION,
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
    }
    (output / "measurements.json").write_text(json.dumps(metrics, indent=2) + "\n")
    return root, database


def record(root, database, output):
    from desktop import SearchWindow, load_style, Gtk, Gio, GLib, Gdk

    app = Gtk.Application(application_id="io.github.Anshul261.SuperSearch.Film",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    events = []
    state = {"error": None, "recorder": None, "window": None, "enabled": False}
    started = [0.0]
    log = (output / "recorder.log").open("wb")

    def note(kind, **values):
        events.append({"time": round(time.perf_counter() - started[0], 4), "kind": kind, **values})

    def activate(application):
        load_style()
        window = SearchWindow(application, database)
        state["window"] = window
        window.move(0, 0)
        window.entry.grab_focus()
        geometry = [None]

        def allocated(_window, allocation):
            current = [allocation.width * 2, allocation.height * 2]
            if current != geometry[0] and started[0]:
                geometry[0] = current
                note("geometry", width=current[0], height=current[1])
        window.connect("size-allocate", allocated)

        def key(value, modifiers=0):
            if window.get_focus() is not window.entry:
                window.entry.grab_focus()
                window.entry.select_region(-1, -1)
            window.key_pressed(window, SimpleNamespace(keyval=value, state=modifiers))
            note("key", value=int(value), modifiers=int(modifiers))

        def at(second, callback):
            def call():
                try:
                    callback()
                except Exception as error:
                    state["error"] = str(error)
                    finish()
                return GLib.SOURCE_REMOVE
            GLib.timeout_add(round(second * 1000), call)

        def type_at(second, text, spacing=0.085):
            at(second, lambda: window.complete(""))
            for i in range(len(text)):
                prefix = text[:i + 1]
                at(second + (i + 1) * spacing,
                   lambda prefix=prefix: (window.complete(prefix), note("input", text=prefix)))

        def verify_invoice():
            if len(window.rows) != 3:
                raise RuntimeError("Invoice search did not return the expected real files.")
            note("query-result", text=window.entry.get_text(), status=window.message.get_text())

        def copied():
            value = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
            if not value or "Invoice" not in value:
                raise RuntimeError("Copy-path action failed.")
            note("copy-verified", path=value)

        def auto_verified():
            status = refresh.schedule_status(database)
            if not status["enabled"] or not status["active"]:
                raise RuntimeError("The demo timer was not actually enabled.")
            state["enabled"] = True
            note("auto-refresh-verified", status=status)
            window.settings.popup()

        def add_file():
            window.settings.popdown()
            path = root / "Work/Project handoff.txt"
            path.write_text("Generated during the recorded demo to verify index refresh.\n")
            note("file-created", path=str(path))

        def verified_refresh():
            if window.operation:
                raise RuntimeError("Index refresh did not finish before the next scene.")
            note("refresh-verified", files=super_search.index_info(database)["files"])

        def final_result():
            if len(window.rows) != 1 or window.rows[0][0] != "Project handoff.txt":
                raise RuntimeError("The newly created file was not found after refresh.")
            note("new-file-found", status=window.message.get_text())

        def finish():
            recorder = state["recorder"]
            if recorder is not None and recorder.poll() is None:
                recorder.stdin.write(b"q\n")
                recorder.stdin.flush()
                try:
                    recorder.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    recorder.kill()
                    recorder.wait()
                if recorder.returncode:
                    state["error"] = state["error"] or "ffmpeg recording failed."
            note("finished")
            window.close_window()
            window.destroy()
            application.quit()

        def begin():
            started[0] = time.perf_counter()
            state["recorder"] = subprocess.Popen([
                "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
                "-f", "x11grab", "-draw_mouse", "0", "-framerate", "30",
                "-video_size", "1920x1440", "-i", os.environ["DISPLAY"],
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output / "raw-app.mp4"),
            ], stdin=subprocess.PIPE, stdout=log, stderr=log)
            width, height = window.get_size()
            note("geometry", width=width * 2, height=height * 2)
            type_at(1.0, "invoice", .085)
            at(2.5, verify_invoice)
            at(3.0, lambda: key(Gdk.KEY_Down))
            at(3.6, lambda: key(Gdk.KEY_C, Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK))
            at(4.2, copied)
            type_at(5.5, "/", .08)
            at(7.4, lambda: key(Gdk.KEY_Tab))
            for i, char in enumerate("proposal"):
                at(7.8 + i * .085, lambda i=i: window.complete("/name " + "proposal"[:i + 1]))
            at(9.5, lambda: note("query-result", text=window.entry.get_text(), status=window.message.get_text()))
            type_at(11.0, "/path Archive/Invoice", .065)
            at(14.0, lambda: note("query-result", text=window.entry.get_text(), status=window.message.get_text()))
            type_at(15.2, "/auto on", .085)
            at(16.8, lambda: key(Gdk.KEY_Return))
            at(18.4, auto_verified)
            at(21.0, add_file)
            type_at(21.3, "/refresh", .085)
            at(22.6, lambda: key(Gdk.KEY_Return))
            at(24.0, verified_refresh)
            type_at(24.3, "handoff", .085)
            at(26.0, final_result)
            at(28.5, finish)
            return GLib.SOURCE_REMOVE
        GLib.timeout_add(700, begin)

    app.connect("activate", activate)
    try:
        app.run([])
    finally:
        recorder = state["recorder"]
        if recorder is not None and recorder.poll() is None:
            recorder.terminate()
            recorder.wait(timeout=10)
        log.close()
        # This timer belongs only to the generated fixture, never to the user's index.
        status = refresh.schedule_status(database)
        if status["enabled"] or status["active"]:
            refresh.disable(database)
        (output / "recording-events.json").write_text(json.dumps(events, indent=2) + "\n")
    if state["error"]:
        raise RuntimeError(state["error"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist/demo")
    parser.add_argument("--data", type=Path, default=Path("/tmp/opencode/BloodSearchDemo"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    root, database = prepare(args.data, args.output)
    record(root, database, args.output)
    print("Recorded real searches, clipboard copy, timer activation and index refresh.")
    print(args.output / "raw-app.mp4")


if __name__ == "__main__":
    main()
