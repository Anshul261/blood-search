#!/usr/bin/env python3
"""Drive and record the compiled app through an isolated X11 display."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gtk, Gdk

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparison", type=Path, default=ROOT / "docs/live-comparison.json")
    parser.add_argument("--native", type=Path, default=ROOT / "build/native/blood-search")
    parser.add_argument("--xdotool", default="xdotool")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/demo-v3")
    args = parser.parse_args()
    report = json.loads(args.comparison.read_text())
    corpus = Path(report["fixture"])
    database = Path(report["database"])
    args.output.mkdir(parents=True, exist_ok=True)
    binary = str(args.native.resolve())
    cli = [binary, "--db", str(database)]
    info = json.loads(subprocess.check_output(cli + ["status"]))
    if info["files"] != report["files"]:
        raise RuntimeError("Recreate the comparison fixture before recording.")
    events = []
    state = {"error": None}
    start = [0.0]
    loop = GLib.MainLoop()
    app_log = (args.output / "native-app.log").open("wb")
    record_log = (args.output / "recorder.log").open("wb")
    process = subprocess.Popen(cli + ["app"], stdout=app_log, stderr=app_log)
    recorder = None

    def xdo(*arguments):
        return subprocess.check_output([args.xdotool, *map(str, arguments)], timeout=10)

    def note(kind, **values):
        events.append({"time": round(time.perf_counter()-start[0], 4), "kind": kind, **values})

    def at(seconds, function):
        def action():
            try:
                if process.poll() is not None:
                    raise RuntimeError("The native app exited during recording.")
                function()
            except Exception as error:
                state["error"] = str(error)
                loop.quit()
            return GLib.SOURCE_REMOVE
        GLib.timeout_add(round(seconds*1000), action)

    def key(value):
        xdo("key", "--clearmodifiers", value)
        note("key", value=value)

    def type_text(value, delay=85, replace=True):
        if replace:
            key("ctrl+l")
            key("ctrl+a")
        xdo("type", "--clearmodifiers", "--delay", delay, "--", value)
        note("typed", value=value)

    def clipboard(expected):
        text = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
        if not text or expected.lower() not in text.lower():
            raise RuntimeError(f"Unexpected native clipboard result: {text!r}")
        note("clipboard-verified", path=text)

    def auto_state():
        status = json.loads(subprocess.check_output(cli + ["auto-refresh", "status"]))
        if not status["enabled"] or not status["active"]:
            raise RuntimeError("Native scheduled refresh was not enabled.")
        note("auto-refresh-verified", status=status)
        xdo("mousemove", 1260, 78, "click", 1)

    def new_file():
        xdo("mousemove", 200, 190, "click", 1)
        path = corpus / "Work/Project handoff.txt"
        with path.open("x") as output:
            output.write("Created during the native application recording.\n")
        note("created", path=str(path))

    def refresh_verified():
        status = json.loads(subprocess.check_output(cli + ["status"]))
        if status["files"] != report["files"]+1:
            raise RuntimeError("Native GUI refresh did not update the index.")
        note("refresh-verified", files=status["files"])

    try:
        Gtk.init([])
        window = xdo("search", "--sync", "--onlyvisible", "--name", "^Blood Search$").decode().splitlines()[0]
        xdo("windowmove", window, 0, 0)
        xdo("windowfocus", "--sync", window)
        start[0] = time.perf_counter()
        recorder = subprocess.Popen([
            "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "x11grab", "-draw_mouse", "0", "-framerate", "30",
            "-video_size", "1920x1440", "-i", os.environ["DISPLAY"],
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(args.output / "raw-app.mp4"),
        ], stdin=subprocess.PIPE, stdout=record_log, stderr=record_log)
        at(1.0, lambda: type_text("invoice"))
        at(3.0, lambda: key("Down"))
        at(3.6, lambda: key("ctrl+shift+c"))
        at(4.2, lambda: clipboard("invoice"))
        at(5.5, lambda: type_text("/"))
        at(7.4, lambda: key("Tab"))
        at(7.8, lambda: type_text("proposal", replace=False))
        at(10.0, lambda: key("ctrl+shift+c"))
        at(10.3, lambda: clipboard("proposal"))
        at(11.0, lambda: type_text("/live invoice", delay=65))
        at(15.2, lambda: type_text("/auto on"))
        at(16.8, lambda: key("Return"))
        at(18.4, auto_state)
        at(21.0, new_file)
        at(21.3, lambda: type_text("/refresh"))
        at(22.6, lambda: key("Return"))
        at(24.0, refresh_verified)
        at(24.3, lambda: type_text("handoff"))
        at(26.0, lambda: key("ctrl+shift+c"))
        at(26.3, lambda: clipboard("handoff"))
        GLib.timeout_add(29000, lambda: (loop.quit(), GLib.SOURCE_REMOVE)[1])
        loop.run()
    finally:
        if recorder is not None and recorder.poll() is None:
            recorder.stdin.write(b"q\n")
            recorder.stdin.flush()
            recorder.wait(timeout=20)
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        app_log.close()
        record_log.close()
        status = json.loads(subprocess.check_output(cli + ["auto-refresh", "status"]))
        if status["enabled"] or status["active"]:
            subprocess.run(cli + ["auto-refresh", "disable"], check=True, capture_output=True)
        (args.output / "recording-events.json").write_text(json.dumps(events, indent=2) + "\n")
        (args.output / "native-recording.json").write_text(json.dumps({
            "application": binary, "version": report["native_version"],
            "controller": "Python drives X11 keyboard/mouse events; the app is compiled native code.",
            "index_before_recording": info, "comparison_report": str(args.comparison.resolve()),
        }, indent=2) + "\n")
    if state["error"]:
        raise RuntimeError(state["error"])
    if recorder is None or recorder.returncode:
        raise RuntimeError("Screen recording failed.")
    print("Verified native UI: filename search, command completion, clipboard, scheduler and refresh.")
    print(args.output / "raw-app.mp4")


if __name__ == "__main__":
    main()
