"""Native GTK desktop window for the local filename index."""

import contextlib
import ctypes
import ctypes.util
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

import refresh
import super_search as search

ASSETS = Path(__file__).resolve().parent / "assets"


def load_style():
    font = ASSETS / "Geist.ttf"
    library = ctypes.util.find_library("fontconfig")
    if font.exists() and library:
        config = ctypes.CDLL(library)
        config.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        config.FcConfigAppFontAddFile.restype = ctypes.c_int
        config.FcConfigAppFontAddFile(None, os.fsencode(font))
    provider = Gtk.CssProvider()
    provider.load_from_path(str(ASSETS / "desktop.css"))
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def label(text="", style=None):
    widget = Gtk.Label(label=text, xalign=0)
    if style:
        widget.get_style_context().add_class(style)
    return widget


class SearchWindow(Gtk.ApplicationWindow):
    def __init__(self, application, database):
        super().__init__(application=application, title="Super Search")
        self.database = database
        self.set_default_size(920, 620)
        self.set_size_request(540, 400)
        self.set_icon_name("system-search")
        self.closed = False
        self.pending = None
        self.cancel = threading.Event()
        self.process = None
        self.operation = False
        self.limit = 300
        self.info = None
        self.signature = None
        self.connect("delete-event", self.close_window)
        self.connect("key-press-event", self.key_pressed)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=24)
        self.add(body)
        header = Gtk.Box(spacing=12)
        title = label("Super Search", "title")
        header.pack_start(title, True, True, 0)
        self.folders_button = Gtk.Button(label="Choose folders")
        self.folders_button.connect("clicked", self.choose_folders)
        header.pack_start(self.folders_button, False, False, 0)
        self.refresh_button = Gtk.Button(label="Refresh now")
        self.refresh_button.connect("clicked", lambda _button: self.rebuild())
        header.pack_start(self.refresh_button, False, False, 0)
        body.pack_start(header, False, False, 0)

        self.scope = label("Choose folders to create your first index.", "secondary")
        self.scope.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        body.pack_start(self.scope, False, False, 0)
        field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        search_label = label("Search files", "field-label")
        field.pack_start(search_label, False, False, 0)
        self.entry = Gtk.SearchEntry()
        self.entry.set_placeholder_text("A filename or part of a path")
        self.entry.set_hexpand(True)
        self.entry.set_tooltip_text("Ctrl+L to search. Enter to open the first result.")
        search_label.set_mnemonic_widget(self.entry)
        self.entry.connect("changed", self.query_changed)
        self.entry.connect("activate", lambda _entry: self.open_selected())
        field.pack_start(self.entry, False, False, 0)
        body.pack_start(field, False, False, 0)

        options = Gtk.Box(spacing=16)
        self.names = Gtk.CheckButton(label="File name only")
        self.names.connect("toggled", self.query_changed)
        options.pack_start(self.names, False, False, 0)
        self.auto = Gtk.CheckButton(label="Auto-refresh every 5 minutes")
        self.auto.connect("toggled", self.auto_changed)
        options.pack_end(self.auto, False, False, 0)
        body.pack_start(options, False, False, 0)
        self.message = label("Choose folders, then type to search.", "secondary")
        self.message.set_line_wrap(True)
        body.pack_start(self.message, False, False, 0)

        self.rows = Gtk.ListStore(str, str, object)
        self.table = Gtk.TreeView(model=self.rows)
        self.table.set_enable_search(False)
        self.table.set_headers_visible(True)
        self.table.connect("row-activated", lambda *_: self.open_selected())
        for i, title in enumerate(("File", "Folder")):
            cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE, ypad=10, xpad=8)
            column = Gtk.TreeViewColumn(title, cell, text=i)
            column.set_expand(True)
            column.set_resizable(True)
            column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            column.set_fixed_width(320 if i == 0 else 480)
            self.table.append_column(column)
        self.table.connect("size-allocate", self.resize_columns)
        self.table_width = None
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.table)
        body.pack_start(scroll, True, True, 0)

        actions = Gtk.Box(spacing=8)
        for text, callback in (
            ("Open file", lambda _button: self.open_selected()),
            ("Open folder", lambda _button: self.open_selected(folder=True)),
            ("Copy path", self.copy_path),
        ):
            button = Gtk.Button(label=text)
            button.connect("clicked", callback)
            actions.pack_start(button, False, False, 0)
        self.more = Gtk.Button(label="Load more")
        self.more.connect("clicked", self.load_more)
        self.more.set_no_show_all(True)
        actions.pack_end(self.more, False, False, 0)
        body.pack_start(actions, False, False, 0)
        self.index_label = label("No index yet. File contents stay on your device.", "secondary")
        self.index_label.set_line_wrap(True)
        body.pack_start(self.index_label, False, False, 0)
        self.show_all()
        self.entry.grab_focus()
        self.load_info()
        self.worker(lambda: refresh.schedule_status(database), self.schedule_loaded)
        self.monitor = GLib.timeout_add_seconds(30, self.check_snapshot)

    def worker(self, operation, callback):
        def work():
            try:
                result, error = operation(), None
            except Exception as caught:
                result, error = None, str(caught)
            GLib.idle_add(self.deliver, callback, result, error)
        threading.Thread(target=work, daemon=True).start()

    def deliver(self, callback, result, error):
        if not self.closed:
            callback(result, error)
        return GLib.SOURCE_REMOVE

    def load_info(self):
        try:
            self.info = search.index_info(self.database)
            stat = self.database.stat()
            self.signature = (stat.st_ino, stat.st_mtime_ns)
        except (OSError, RuntimeError, sqlite3.Error) as error:
            self.info = None
            self.refresh_button.set_sensitive(False)
            self.auto.set_sensitive(False)
            if self.database.exists():
                self.message.set_text(str(error) + " Choose folders to rebuild.")
            return
        info = self.info
        self.scope.set_text("   ·   ".join(info["roots"]))
        self.scope.set_tooltip_text("\n".join(info["roots"]))
        checked = info.get("checked_at", info["built_at"])[:19].replace("T", " ")
        warning = " Scan reported unreadable entries." if info["scan_warnings"] else ""
        size = (f'{info["bytes"] / 1024:.1f} KiB' if info["bytes"] < 1048576
                else f'{info["bytes"] / 1048576:.1f} MiB')
        self.index_label.set_text(
            f'{info["files"]:,} files · {size} index · '
            f"Checked {checked} UTC.{warning}"
        )
        self.refresh_button.set_sensitive(not self.operation)
        self.auto.set_sensitive(not self.operation)
        if not self.entry.get_text():
            self.message.set_text("Type to search your indexed files. Hidden and ignored files are included.")

    def check_snapshot(self):
        if self.closed:
            return GLib.SOURCE_REMOVE
        try:
            stat = self.database.stat()
            if (stat.st_ino, stat.st_mtime_ns) != self.signature:
                self.load_info()
                self.query_changed()
        except OSError:
            pass
        return GLib.SOURCE_CONTINUE

    def query_changed(self, *_):
        self.limit = 300
        self.cancel.set()
        if self.pending is not None:
            GLib.source_remove(self.pending)
        self.pending = GLib.timeout_add(120, self.start_query)

    def start_query(self):
        self.pending = None
        self.cancel.set()
        cancelled = self.cancel = threading.Event()
        query = self.entry.get_text()
        name_only = self.names.get_active()
        limit = self.limit
        self.more.hide()
        if not query or not self.info:
            self.rows.clear()
            self.message.set_text("Type to search." if self.info else "Choose folders to create an index.")
            return GLib.SOURCE_REMOVE
        self.message.set_text("Searching...")

        def work():
            started = time.perf_counter()
            with contextlib.closing(search.open_index(self.database)) as db:
                db.set_progress_handler(lambda: int(cancelled.is_set()), 1000)
                results = []
                for raw in search.find_paths(db, query, limit=limit + 1, name_only=name_only):
                    if cancelled.is_set():
                        break
                    results.append(raw)
            return results, (time.perf_counter() - started) * 1000

        def done(value, error):
            if cancelled.is_set():
                return
            self.rows.clear()
            if error:
                self.message.set_text("Search failed: " + error)
                return
            results, elapsed = value
            for raw in results[:limit]:
                path = Path(raw.decode("utf-8", "replace"))
                self.rows.append([path.name, str(path.parent), raw])
            if len(results) > limit:
                self.message.set_text(f"Showing {limit:,} matches · {elapsed:.0f} ms")
                self.more.show()
            else:
                self.message.set_text(f"{len(results):,} matches · {elapsed:.0f} ms")
            if results:
                self.table.get_selection().select_path(0)
        self.worker(work, done)
        return GLib.SOURCE_REMOVE

    def load_more(self, _button):
        self.limit += 300
        self.start_query()

    def resize_columns(self, table, allocation):
        if allocation.width != self.table_width:
            self.table_width = allocation.width
            first = max(160, int(allocation.width * 0.42))
            columns = table.get_columns()
            columns[0].set_fixed_width(first)
            columns[1].set_fixed_width(max(200, allocation.width - first))

    def selected(self):
        model, row = self.table.get_selection().get_selected()
        return model[row][2] if row is not None else None

    def open_selected(self, folder=False):
        raw = self.selected()
        if raw is None:
            return
        path = Path(os.fsdecode(raw))
        if folder:
            path = path.parent
        try:
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except GLib.Error as error:
            self.message.set_text("Could not open file: " + str(error))

    def copy_path(self, _button):
        raw = self.selected()
        if raw is not None:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(raw.decode("utf-8", "replace"), -1)
            self.message.set_text("Path copied.")

    def choose_folders(self, _button):
        chooser = Gtk.FileChooserDialog(
            title="Choose folders to search", transient_for=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        chooser.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Index folders", Gtk.ResponseType.OK)
        chooser.set_select_multiple(True)
        chooser.set_show_hidden(True)
        chooser.set_current_folder(str(Path.home()))
        response = chooser.run()
        roots = chooser.get_filenames()
        chooser.destroy()
        if response == Gtk.ResponseType.OK and roots:
            self.rebuild(roots)

    def set_busy(self, busy):
        self.operation = busy
        self.folders_button.set_sensitive(not busy)
        self.refresh_button.set_sensitive(not busy and self.info is not None)
        self.auto.set_sensitive(not busy and self.info is not None)

    def rebuild(self, roots=None):
        if self.operation:
            return
        self.set_busy(True)
        self.message.set_text("Refreshing the filename index. You can keep searching.")
        command = [
            sys.executable, str(Path(search.__file__).resolve()),
            "--db", str(self.database), "index", "--threads", "2", *(roots or []),
        ]

        def work():
            with tempfile.TemporaryFile() as errors:
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, start_new_session=True)
                self.process = process
                if self.closed:
                    os.killpg(process.pid, signal.SIGTERM)
                output, _ = process.communicate()
                self.process = None
                errors.seek(0, os.SEEK_END)
                errors.seek(max(0, errors.tell() - 8192))
                details = errors.read().decode("utf-8", "replace")
                if process.returncode:
                    raise RuntimeError(details or f"Indexer exited with {process.returncode}.")
                return output.decode("utf-8", "replace").strip()

        def done(result, error):
            self.set_busy(False)
            self.load_info()
            self.message.set_text("Refresh failed: " + error if error else result)
            if not error:
                self.query_changed()
        self.worker(work, done)

    def schedule_loaded(self, result, error):
        if error:
            self.auto.set_tooltip_text(error)
            return
        self.auto.handler_block_by_func(self.auto_changed)
        self.auto.set_active(result["enabled"] and result["active"])
        self.auto.handler_unblock_by_func(self.auto_changed)
        if not result["available"]:
            self.auto.set_tooltip_text("Requires a running systemd user session.")

    def auto_changed(self, button):
        enabled = button.get_active()
        self.set_busy(True)

        def done(_result, error):
            self.set_busy(False)
            if error:
                self.message.set_text("Could not change auto-refresh: " + error)
                self.worker(lambda: refresh.schedule_status(self.database), self.schedule_loaded)
            else:
                self.message.set_text(
                    "Auto-refresh runs every 5 minutes while you are logged in."
                    if enabled else "Auto-refresh disabled."
                )
        self.worker(lambda: refresh.enable(self.database) if enabled else refresh.disable(self.database), done)

    def key_pressed(self, _window, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK and event.keyval in (Gdk.KEY_l, Gdk.KEY_L):
            self.entry.grab_focus()
            return True
        if event.keyval == Gdk.KEY_Escape:
            self.entry.set_text("")
            return True
        return False

    def close_window(self, *_):
        self.closed = True
        self.cancel.set()
        if self.pending is not None:
            GLib.source_remove(self.pending)
        GLib.source_remove(self.monitor)
        process = self.process
        if process is not None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return False


def launch(database):
    app = Gtk.Application(application_id="io.github.Anshul261.SuperSearch", flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(application):
        load_style()
        window = SearchWindow(application, database)
        window.present()
    app.connect("activate", activate)
    return app.run([])
