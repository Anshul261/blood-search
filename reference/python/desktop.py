"""Keyboard-first GTK file launcher."""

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
from commands import Command, matching_commands, parse_input

ASSETS = Path(__file__).resolve().parents[2] / "assets"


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
        super().__init__(application=application, title="Blood Search")
        self.database = database
        self.set_default_size(740, 560)
        self.set_size_request(480, 0)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_decorated(False)
        self.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self.set_keep_above(True)
        self.set_icon_name("system-search")
        self.get_style_context().add_class("launcher")
        self.closed = False
        self.pending = None
        self.cancel = threading.Event()
        self.process = None
        self.operation = False
        self.limit = 300
        self.info = None
        self.signature = None
        self.command_mode = False
        self.schedule_revision = 0
        self.connect("delete-event", self.close_window)
        self.connect("key-press-event", self.key_pressed)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        self.add(body)
        header = Gtk.Box(spacing=8)
        title = label("Blood Search", "title")
        header.pack_start(title, True, True, 0)
        commands_button = Gtk.Button(label="Commands  /")
        commands_button.connect("clicked", lambda _button: self.complete("/"))
        header.pack_start(commands_button, False, False, 0)
        settings_button = Gtk.Button(label="Settings")
        header.pack_start(settings_button, False, False, 0)
        close_button = Gtk.Button(label="Esc")
        close_button.set_tooltip_text("Close launcher")
        close_button.connect("clicked", lambda _button: self.close())
        header.pack_start(close_button, False, False, 0)
        body.pack_start(header, False, False, 0)

        self.settings = Gtk.Popover(relative_to=settings_button)
        settings_button.connect("clicked", lambda _button: self.settings.popup())
        settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=16)
        self.settings.add(settings_box)
        settings_box.pack_start(label("Search settings", "field-label"), False, False, 0)
        self.scope = label("Choose folders to create your first index.", "secondary")
        self.scope.set_max_width_chars(48)
        self.scope.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        settings_box.pack_start(self.scope, False, False, 0)
        self.folders_button = Gtk.Button(label="Choose folders")
        self.folders_button.connect("clicked", self.choose_folders)
        settings_box.pack_start(self.folders_button, False, False, 0)
        self.refresh_button = Gtk.Button(label="Refresh now")
        self.refresh_button.connect("clicked", lambda _button: self.rebuild())
        settings_box.pack_start(self.refresh_button, False, False, 0)
        self.auto = Gtk.CheckButton(label="Auto-refresh every 5 minutes")
        self.auto.connect("toggled", self.auto_changed)
        settings_box.pack_start(self.auto, False, False, 0)
        self.index_details = label("No index yet.", "secondary")
        self.index_details.set_line_wrap(True)
        self.index_details.set_max_width_chars(48)
        settings_box.pack_start(self.index_details, False, False, 0)
        settings_box.show_all()

        self.entry = Gtk.SearchEntry()
        self.entry.set_placeholder_text("Search files or type /")
        self.entry.set_hexpand(True)
        self.entry.get_accessible().set_name("Search files or slash commands")
        self.entry.set_tooltip_text("Ctrl+L to focus. Arrow keys to select. Enter to open. / for commands.")
        self.entry.get_style_context().add_class("launcher-search")
        self.entry.connect("changed", self.query_changed)
        self.entry.connect("activate", lambda _entry: self.activate_selected())
        body.pack_start(self.entry, False, False, 0)
        self.message = label("Choose folders with /folders to get started.", "secondary")
        self.message.set_line_wrap(True)
        body.pack_start(self.message, False, False, 0)

        self.rows = Gtk.ListStore(str, str, object)
        self.table = Gtk.TreeView(model=self.rows)
        self.table.get_accessible().set_name("Search results and commands")
        self.table.set_enable_search(False)
        self.table.set_headers_visible(False)
        self.table.connect("row-activated", lambda *_: self.activate_selected())
        cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE, ypad=4, xpad=12)
        column = Gtk.TreeViewColumn()
        column.pack_start(cell, True)
        column.set_cell_data_func(cell, self.render_row)
        column.set_expand(True)
        column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        self.table.append_column(column)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.table)
        self.scroll = scroll
        body.pack_start(scroll, True, True, 0)

        self.keys = label("↑↓ Select    Enter Open    Shift+Enter Folder    Ctrl+Shift+C Copy", "secondary")
        self.keys.set_line_wrap(True)
        body.pack_start(self.keys, False, False, 0)
        footer = Gtk.Box(spacing=8)
        self.index_label = label("Local files · No index yet", "secondary")
        self.index_label.set_ellipsize(Pango.EllipsizeMode.END)
        footer.pack_start(self.index_label, True, True, 0)
        self.more = Gtk.Button(label="Load more")
        self.more.connect("clicked", self.load_more)
        self.more.set_no_show_all(True)
        footer.pack_end(self.more, False, False, 0)
        body.pack_start(footer, False, False, 0)
        self.show_all()
        self.entry.grab_focus()
        self.load_info()
        self.fit_results()
        self.reload_schedule()
        self.monitor = GLib.timeout_add_seconds(30, self.check_snapshot)

    def render_row(self, _column, cell, model, row, _data=None):
        title = GLib.markup_escape_text(model[row][0])
        detail = GLib.markup_escape_text(model[row][1])
        cell.set_property("markup", f"<span weight='500'>{title}</span>\n"
                          f"<span size='10240' alpha='80%'>{detail}</span>")

    def fit_results(self):
        count = len(self.rows)
        self.scroll.set_visible(count > 0)
        self.scroll.set_min_content_height(min(count, 6) * 48)
        width, _height = self.get_size()
        self.resize(width, 1)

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
                self.message.set_text(str(error) + " Use /folders to rebuild.")
            return
        info = self.info
        self.scope.set_text("   ·   ".join(info["roots"]))
        self.scope.set_tooltip_text("\n".join(info["roots"]))
        checked = info.get("checked_at", info["built_at"])[:19].replace("T", " ")
        warning = " Scan reported unreadable entries." if info["scan_warnings"] else ""
        size = (f'{info["bytes"] / 1024:.1f} KiB' if info["bytes"] < 1048576
                else f'{info["bytes"] / 1048576:.1f} MiB')
        self.index_details.set_text(
            f'{info["files"]:,} files · {size} index · '
            f"Checked {checked} UTC.{warning}"
        )
        self.index_label.set_text(f'{info["files"]:,} indexed files · {size} · Local')
        self.index_label.set_tooltip_text(self.index_details.get_text())
        self.refresh_button.set_sensitive(not self.operation)
        self.auto.set_sensitive(not self.operation)
        if not self.entry.get_text():
            self.message.set_text("Type to find a file. Use / for commands.")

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
            self.pending = None
        self.rows.clear()
        self.more.hide()
        mode, query = parse_input(self.entry.get_text())
        if mode == "command":
            self.show_commands(query)
            return
        self.command_mode = False
        self.keys.set_text("↑↓ Select    Enter Open    Shift+Enter Folder    Ctrl+Shift+C Copy")
        self.pending = GLib.timeout_add(120, self.start_query)

    def show_commands(self, text):
        self.command_mode = True
        choices = matching_commands(text)
        for command in choices:
            self.rows.append([command.token, command.description, command])
        self.message.set_text(
            f"Commands · {len(choices)} available" if choices else
            "Unknown command. Type / for help, or // to search a path starting with /."
        )
        self.keys.set_text("↑↓ Select    Tab Complete    Enter Run    Esc Close")
        if choices:
            self.table.get_selection().select_path(0)
        self.fit_results()

    def start_query(self):
        self.pending = None
        self.cancel.set()
        cancelled = self.cancel = threading.Event()
        mode, query = parse_input(self.entry.get_text())
        if mode == "command":
            self.rows.clear()
            self.show_commands(query)
            return GLib.SOURCE_REMOVE
        name_only = mode == "name"
        limit = self.limit
        self.more.hide()
        if not query or not self.info:
            self.rows.clear()
            self.message.set_text(
                "Refreshing the index..." if self.operation else
                "Type to search." if self.info else "Choose folders with /folders to create an index."
            )
            self.fit_results()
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
                self.fit_results()
                return
            results, elapsed = value
            for raw in results[:limit]:
                path = Path(raw.decode("utf-8", "replace"))
                self.rows.append([path.name, str(path.parent), raw])
            if len(results) > limit:
                self.message.set_text(f"Showing {limit:,} matches · {elapsed:.1f} ms")
                self.more.show()
            else:
                self.message.set_text(f"{len(results):,} matches · {elapsed:.1f} ms")
            if results:
                self.table.get_selection().select_path(0)
            self.fit_results()
        self.worker(work, done)
        return GLib.SOURCE_REMOVE

    def load_more(self, _button):
        self.limit += 300
        self.start_query()

    def complete(self, text):
        self.entry.grab_focus()
        self.entry.set_text(text)
        self.entry.set_position(-1)
        self.entry.select_region(-1, -1)

    def activate_selected(self):
        selected = self.selected()
        if not isinstance(selected, Command):
            self.open_selected()
            return
        token = selected.token
        if token in ("/name", "/path", "/auto"):
            self.complete(selected.completion)
        elif token == "/help":
            self.complete("/")
        elif token == "/folders":
            self.choose_folders(None)
        elif token == "/refresh":
            if not self.info:
                self.message.set_text("Choose folders with /folders before refreshing.")
            else:
                self.rebuild()
        elif token in ("/auto on", "/auto off"):
            if not self.info:
                self.message.set_text("Choose folders with /folders before scheduling refresh.")
            elif self.operation:
                self.message.set_text("Wait for the current operation to finish.")
            else:
                self.change_auto(token == "/auto on")

    def selected(self):
        model, row = self.table.get_selection().get_selected()
        return model[row][2] if row is not None else None

    def open_selected(self, folder=False):
        raw = self.selected()
        if not isinstance(raw, bytes):
            return
        path = Path(os.fsdecode(raw))
        if folder:
            path = path.parent
        try:
            Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
            self.close()
        except GLib.Error as error:
            self.message.set_text("Could not open file: " + str(error))

    def copy_path(self, _button):
        raw = self.selected()
        if isinstance(raw, bytes):
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(raw.decode("utf-8", "replace"), -1)
            self.message.set_text("Path copied.")

    def choose_folders(self, _button):
        if self.operation:
            self.message.set_text("Wait for the current operation to finish.")
            return
        self.settings.popdown()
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
            self.complete("")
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

    def reload_schedule(self):
        revision = self.schedule_revision

        def done(result, error):
            if revision == self.schedule_revision:
                self.schedule_loaded(result, error)
        self.worker(lambda: refresh.schedule_status(self.database), done)

    def auto_changed(self, button):
        self.change_auto(button.get_active())

    def change_auto(self, enabled):
        self.schedule_revision += 1
        self.set_busy(True)

        def done(_result, error):
            self.set_busy(False)
            if error:
                self.message.set_text("Could not change auto-refresh: " + error)
                self.reload_schedule()
            else:
                self.auto.handler_block_by_func(self.auto_changed)
                self.auto.set_active(enabled)
                self.auto.handler_unblock_by_func(self.auto_changed)
                self.message.set_text(
                    "Auto-refresh runs every 5 minutes while you are logged in."
                    if enabled else "Auto-refresh disabled."
                )
        self.worker(lambda: refresh.enable(self.database) if enabled else refresh.disable(self.database), done)

    def key_pressed(self, _window, event):
        if self.settings.get_visible():
            if event.keyval == Gdk.KEY_Escape:
                self.settings.popdown()
                self.entry.grab_focus()
                return True
            return False
        if event.state & Gdk.ModifierType.CONTROL_MASK and event.keyval in (Gdk.KEY_l, Gdk.KEY_L):
            self.entry.grab_focus()
            return True
        if (event.state & Gdk.ModifierType.CONTROL_MASK and
                event.state & Gdk.ModifierType.SHIFT_MASK and
                event.keyval in (Gdk.KEY_c, Gdk.KEY_C)):
            self.copy_path(None)
            return True
        if event.keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if self.get_focus() not in (self.entry, self.table):
            return False
        if event.keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            model, row = self.table.get_selection().get_selected()
            if len(model):
                current = model.get_path(row).get_indices()[0] if row is not None else -1
                delta = 1 if event.keyval == Gdk.KEY_Down else -1
                position = max(0, min(len(model) - 1, current + delta))
                self.table.get_selection().select_path(position)
                self.table.scroll_to_cell(Gtk.TreePath.new_from_indices([position]), None, False, 0, 0)
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if event.state & Gdk.ModifierType.SHIFT_MASK:
                self.open_selected(folder=True)
            else:
                self.activate_selected()
            return True
        if event.keyval == Gdk.KEY_Tab and self.command_mode:
            command = self.selected()
            if isinstance(command, Command):
                self.complete(command.completion)
                return True
        return False

    def close_window(self, *_):
        if self.closed:
            return False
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
    import hashlib

    key = hashlib.sha256(os.fsencode(database.resolve())).hexdigest()[:16]
    app = Gtk.Application(application_id="io.github.Anshul261.SuperSearch.i" + key)

    def activate(application):
        window = application.get_active_window()
        if window is None:
            load_style()
            window = SearchWindow(application, database)
        window.entry.grab_focus()
        window.present()
    app.connect("activate", activate)
    return app.run([])
