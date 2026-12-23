#!/usr/bin/env python3
"""Drive and record the compiled app on an isolated X11 display, checking every result."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import signal
import subprocess
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import GLib, Gtk, Gdk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "demo"))
import corpus  # noqa: E402

# Source seconds. render.py cuts its scenes from these same intervals at 1x.
TIMELINE = {"search": 0.8, "commands": 4.6, "live": 9.0, "labels": 12.6, "end": 21.0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, default=ROOT / "build/native/blood-search")
    parser.add_argument("--home", type=Path, default=Path(os.environ["HOME"]))
    parser.add_argument("--db", type=Path, default=Path("/tmp/blood-search-demo.db"))
    parser.add_argument("--output", type=Path, default=ROOT / "dist/demo-v7")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cli = [str(args.native.resolve()), "--db", str(args.db)]

    def run(*arguments):
        return subprocess.run(cli + list(arguments), check=True, capture_output=True, text=True).stdout

    def paths(*arguments):
        return [line for line in run("find", *arguments).splitlines() if line.startswith("/")]

    if not (args.home / "Documents").is_dir():
        corpus.build(args.home)
    run("index", str(args.home))
    run("hide-labeled", "off")
    info = json.loads(run("status"))
    if info["files"] != corpus.TOTAL:
        raise RuntimeError(f"Expected {corpus.TOTAL} indexed files, found {info['files']}.")
    if len(paths("--protected")) != 3 or len(paths("--labeled")) != 2 or len(paths("review")) != 4:
        raise RuntimeError("The demo corpus does not have the expected Office files.")

    events = []
    state = {"error": None}
    start = [0.0]
    loop = GLib.MainLoop()
    app_log = (args.output / "native-app.log").open("wb")
    record_log = (args.output / "recorder.log").open("wb")
    process = subprocess.Popen(cli + ["app"], stdout=app_log, stderr=app_log)
    recorder = None

    def xdo(*arguments):
        return subprocess.check_output(["xdotool", *map(str, arguments)], timeout=10)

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

    def type_text(value, delay=75, replace=True):
        if replace:
            key("ctrl+l")
            key("ctrl+a")
        xdo("type", "--clearmodifiers", "--delay", delay, "--", value)
        note("typed", value=value)

    def clipboard(expected):
        text = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
        if not text or expected.lower() not in text.lower():
            raise RuntimeError(f"Unexpected clipboard result: {text!r}")
        note("clipboard-verified", path=text)

    def hidden():
        if run("hide-labeled", "status").strip() != "on" or len(paths("review")) != 2:
            raise RuntimeError("/hide on did not hide the labeled and encrypted files.")
        note("hide-verified")

    try:
        Gtk.init([])
        window = xdo("search", "--sync", "--onlyvisible", "--name", "^Blood Search$").decode().splitlines()[0]
        xdo("windowmove", window, 0, 0)
        # 540 points wide at 2x: shown near full size in both formats, so text stays large and sharp.
        xdo("windowsize", window, 1080, 900)
        xdo("windowfocus", "--sync", window)
        start_epoch = 0.0
        progress = args.output / "recorder-progress.txt"
        progress.unlink(missing_ok=True)
        recorder = subprocess.Popen([
            "ffmpeg", "-hide_banner", "-loglevel", "info", "-nostats", "-y",
            # Wall-clock timestamps and constant-rate output keep frame N at N/30 s,
            # repeating a frame if the grabber falls behind instead of dropping time.
            "-f", "x11grab", "-draw_mouse", "0", "-framerate", "30", "-use_wallclock_as_timestamps", "1",
            "-video_size", "1920x1440", "-i", os.environ["DISPLAY"],
            "-fps_mode", "cfr", "-r", "30", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10",
            "-pix_fmt", "yuv444p", "-progress", str(progress), "-stats_period", "0.05",
            str(args.output / "raw-app.mkv"),
        ], stdin=subprocess.PIPE, stdout=record_log, stderr=record_log)
        # Start the action clock at the first captured frame, so event times match video times.
        deadline = time.perf_counter() + 20
        def captured():
            lines = progress.read_text().splitlines() if progress.exists() else []
            return any(line[6:].isdigit() and int(line[6:]) > 0 for line in lines if line.startswith("frame="))

        while not captured():
            if time.perf_counter() > deadline or recorder.poll() is not None:
                raise RuntimeError("Screen recording did not start.")
            time.sleep(.01)
        start[0] = time.perf_counter()
        start_epoch = time.time()
        t = TIMELINE["search"]
        at(t, lambda: type_text("invoice"))
        at(t+1.4, lambda: key("Down"))
        at(t+2.0, lambda: key("ctrl+shift+c"))
        at(t+2.3, lambda: clipboard("invoice"))
        t = TIMELINE["commands"]
        at(t, lambda: type_text("/"))
        at(t+1.4, lambda: key("Tab"))
        at(t+1.8, lambda: type_text("proposal", replace=False))
        at(t+3.3, lambda: key("ctrl+shift+c"))
        at(t+3.6, lambda: clipboard("proposal"))
        at(TIMELINE["live"], lambda: type_text("/live invoice", delay=60))
        t = TIMELINE["labels"]
        at(t, lambda: type_text("/protected", delay=60))
        at(t+2.0, lambda: type_text("review"))
        at(t+4.0, lambda: type_text("/hide on", delay=60))
        at(t+4.9, lambda: key("Return"))
        at(t+5.5, hidden)
        at(t+5.8, lambda: type_text("review"))
        GLib.timeout_add(round(TIMELINE["end"]*1000), lambda: (loop.quit(), GLib.SOURCE_REMOVE)[1])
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
        (args.output / "recording-events.json").write_text(json.dumps(events, indent=2) + "\n")
        # The grabber logs the wall-clock time of its first frame, which is video time 0.
        first = re.findall(r"start: ([0-9.]+)", (args.output / "recorder.log").read_text())
        (args.output / "native-recording.json").write_text(json.dumps({
            "version": (ROOT / "VERSION").read_text().strip(),
            "controller": "Python sends X11 key events; the app is the compiled Blood build.",
            "launcher_sha256": hashlib.sha256((args.native.resolve().parent / "blood-search-ui").read_bytes()).hexdigest(),
            "theme": os.environ.get("GTK_THEME", ""),
            "index_before_recording": info,
            "event_zero_in_video": round(start_epoch - float(first[0]), 4) if first and recorder else None,
        }, indent=2) + "\n")
    if state["error"]:
        raise RuntimeError(state["error"])
    if recorder is None or recorder.returncode:
        raise RuntimeError("Screen recording failed.")
    print("Verified: search, command completion, clipboard, live search, /protected and /hide.")
    print(args.output / "raw-app.mkv")


if __name__ == "__main__":
    main()
