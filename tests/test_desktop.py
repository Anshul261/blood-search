from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reference/python"))
import super_search

try:
    from desktop import SearchWindow, load_style, Gtk, GLib, Gio, Gdk
    GTK_AVAILABLE = Gtk.init_check([])[0]
except (ImportError, ValueError):
    GTK_AVAILABLE = False

@unittest.skipUnless(GTK_AVAILABLE, "GTK 3 and a display are required")
class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = Gtk.Application(application_id="io.github.Anshul261.SuperSearch.Test",
                                  flags=Gio.ApplicationFlags.NON_UNIQUE)
        cls.app.register(None)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "documents"
        self.root.mkdir()
        (self.root / "invoice.txt").write_text("A test document")
        (self.root / "notes.txt").write_text("Another test document")
        self.db = self.base / "index.sqlite3"
        subprocess.run([
            sys.executable, super_search.__file__, "--db", str(self.db),
            "index", str(self.root),
        ], check=True, capture_output=True)
        load_style()
        self.window = SearchWindow(self.app, self.db)
        self.addCleanup(self.close)

    def close(self):
        self.window.close_window()
        self.window.destroy()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)

    def wait_for(self, predicate):
        loop = GLib.MainLoop()
        expired = []
        def check():
            if predicate():
                loop.quit()
                return False
            return True
        def timeout():
            expired.append(True)
            loop.quit()
            return False
        poll = GLib.timeout_add(10, check)
        deadline = GLib.timeout_add_seconds(10, timeout)
        loop.run()
        if expired:
            GLib.source_remove(poll)
            self.fail("Desktop operation did not finish within 10 seconds.")
        GLib.source_remove(deadline)

    def test_live_query_no_results_and_stale_query_cancellation(self):
        window = self.window
        window.entry.set_text("invoice")
        self.wait_for(lambda: len(window.rows) == 1)
        self.assertEqual(window.rows[0][0], "invoice.txt")
        window.entry.set_text("notes")
        window.entry.set_text("does-not-exist")
        self.wait_for(lambda: window.message.get_text().startswith("0 matches"))
        self.assertEqual(len(window.rows), 0)
        window.entry.set_text("")
        self.wait_for(lambda: window.message.get_text() == "Type to search.")

    def test_refresh_picks_up_new_file(self):
        window = self.window
        (self.root / "fresh.txt").write_text("New file")
        window.rebuild()
        self.wait_for(lambda: not window.operation)
        window.entry.set_text("fresh")
        self.wait_for(lambda: len(window.rows) == 1)
        self.assertEqual(window.rows[0][0], "fresh.txt")
        self.assertEqual(window.info["files"], 3)

    def test_empty_first_run(self):
        self.close()
        self.db.unlink()
        self.window = SearchWindow(self.app, self.db)
        self.assertFalse(self.window.auto.get_sensitive())
        self.assertIn("Choose folders", self.window.message.get_text())

    def test_slash_palette_completion_and_keyboard_selection(self):
        window = self.window
        window.entry.set_text("/")
        self.assertEqual(len(window.rows), 6)
        self.assertEqual(window.selected().token, "/name")
        window.key_pressed(window, SimpleNamespace(keyval=Gdk.KEY_Down, state=0))
        self.assertEqual(window.selected().token, "/path")
        window.key_pressed(window, SimpleNamespace(keyval=Gdk.KEY_Tab, state=0))
        self.assertEqual(window.entry.get_text(), "/path ")
        self.assertFalse(window.entry.get_selection_bounds(),
                         "Typing after completion must append to the command, not replace it.")
        window.entry.set_text("/name invoice")
        self.wait_for(lambda: len(window.rows) == 1 and not window.command_mode)
        self.assertEqual(window.rows[0][0], "invoice.txt")

    def test_typing_action_does_not_execute_until_enter(self):
        window = self.window
        with patch.object(window, "choose_folders") as choose:
            window.entry.set_text("/folders")
            choose.assert_not_called()
            window.entry.emit("activate")
            choose.assert_called_once_with(None)
        with patch.object(window, "rebuild") as rebuild:
            window.entry.set_text("/refresh")
            rebuild.assert_not_called()
            window.entry.emit("activate")
            rebuild.assert_called_once_with()
        window.entry.set_text("/help")
        window.entry.emit("activate")
        self.assertEqual(window.entry.get_text(), "/")

    def test_commands_do_not_open_files_or_accept_extra_arguments(self):
        window = self.window
        with patch("desktop.Gio.AppInfo.launch_default_for_uri") as launch:
            window.entry.set_text("/")
            window.open_selected(folder=True)
            window.entry.set_text("/refresh unexpected")
            window.entry.emit("activate")
            launch.assert_not_called()
            self.assertEqual(len(window.rows), 0)

    def test_auto_command_calls_scheduler(self):
        window = self.window
        with patch("desktop.refresh.enable") as enable:
            window.entry.set_text("/auto on")
            window.entry.emit("activate")
            self.wait_for(lambda: not window.operation)
            enable.assert_called_once_with(self.db)
            self.assertTrue(window.auto.get_active())
        with patch("desktop.refresh.disable") as disable:
            window.entry.set_text("/auto off")
            window.entry.emit("activate")
            self.wait_for(lambda: not window.operation)
            disable.assert_called_once_with(self.db)
            self.assertFalse(window.auto.get_active())

    def test_old_results_are_cleared_before_new_search(self):
        window = self.window
        window.entry.set_text("invoice")
        self.wait_for(lambda: len(window.rows) == 1)
        window.entry.set_text("notes")
        with patch("desktop.Gio.AppInfo.launch_default_for_uri") as launch:
            window.entry.emit("activate")
            launch.assert_not_called()
        self.wait_for(lambda: len(window.rows) == 1)
        self.assertEqual(window.rows[0][0], "notes.txt")

    def test_shift_enter_opens_parent_and_escape_closes(self):
        window = self.window
        window.entry.set_text("invoice")
        self.wait_for(lambda: len(window.rows) == 1)
        with patch("desktop.Gio.AppInfo.launch_default_for_uri") as launch:
            window.key_pressed(window, SimpleNamespace(
                keyval=Gdk.KEY_Return, state=Gdk.ModifierType.SHIFT_MASK))
            launch.assert_called_once_with(self.root.as_uri(), None)
        self.wait_for(lambda: window.closed)
        self.window = SearchWindow(self.app, self.db)
        self.window.key_pressed(self.window, SimpleNamespace(keyval=Gdk.KEY_Escape, state=0))
        self.wait_for(lambda: self.window.closed)


if __name__ == "__main__":
    unittest.main()
