"""Capture native UI states against disposable example files under Xvfb."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reference/python"))
import super_search
from desktop import SearchWindow, load_style, Gtk, Gio, GLib, Gdk
from commands import matching_commands, parse_input


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--width", type=int, default=740)
    parser.add_argument("--query", default="notes")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ssearch-example-") as directory:
        root = Path(directory) / "Documents"
        root.mkdir()
        for name in ("Project notes.txt", "Meeting notes.txt", "Release notes.txt",
                     "Research notes.txt", "Reading notes.txt", "Invoice.txt"):
            (root / name).write_text("Example file for the desktop screenshot.")
        db = Path(directory) / "index.sqlite3"
        subprocess.run([sys.executable, super_search.__file__, "--db", str(db), "index", str(root)],
                       check=True, stdout=subprocess.DEVNULL)
        app = Gtk.Application(application_id="io.github.Anshul261.SuperSearch.Capture",
                              flags=Gio.ApplicationFlags.NON_UNIQUE)

        def activate(application):
            Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", args.dark)
            load_style()
            window = SearchWindow(application, db)
            window.resize(args.width, 560)
            window.entry.set_text(args.query)
            mode, _query = parse_input(args.query)
            expected = len(matching_commands(args.query)) if mode == "command" else 5

            def capture():
                if len(window.rows) != expected:
                    return GLib.SOURCE_CONTINUE
                native = window.get_window()
                image = Gdk.pixbuf_get_from_window(native, 0, 0, window.get_allocated_width(),
                                                  window.get_allocated_height())
                image.savev(str(args.output), "png", [], [])
                window.close_window()
                window.destroy()
                application.quit()
                return GLib.SOURCE_REMOVE
            GLib.timeout_add(200, capture)
            GLib.timeout_add_seconds(10, application.quit)
        app.connect("activate", activate)
        app.run([])
        if not args.output.exists():
            raise RuntimeError("The screenshot was not produced.")


if __name__ == "__main__":
    main()
