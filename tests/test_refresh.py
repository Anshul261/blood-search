import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reference/python"))
import refresh
import super_search as app


class RefreshTests(unittest.TestCase):
    def test_units_quote_paths_and_limit_workers(self):
        db = Path('/tmp/a $HOME %h "quoted" \\path/index.sqlite3')
        units = refresh.unit_contents(db, 7)
        service = units[refresh.unit_name(db) + ".service"]
        timer = units[refresh.unit_name(db) + ".timer"]
        self.assertIn('$$HOME %%h \\"quoted\\" \\\\path', service)
        self.assertIn('"--threads" "2"', service)
        self.assertIn("OnUnitInactiveSec=7min", timer)
        self.assertIn("Nice=10", service)
        with tempfile.TemporaryDirectory() as directory:
            files = []
            for name, content in units.items():
                path = Path(directory) / name
                path.write_text(content)
                files.append(str(path))
            result = subprocess.run(["systemd-analyze", "verify", *files], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode())

    def test_interval_and_control_characters_rejected(self):
        for minutes in (-1, 0, 1441):
            with self.assertRaises(ValueError):
                refresh.unit_contents(Path("/tmp/index.sqlite3"), minutes)
        with self.assertRaises(ValueError):
            refresh.systemd_arg("/tmp/new\nline")
        self.assertNotEqual(refresh.unit_name(Path("/a")), refresh.unit_name(Path("/b")))

    def test_enable_requires_index(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("refresh.control") as control:
                with self.assertRaises(RuntimeError):
                    refresh.enable(Path(directory) / "missing.sqlite3")
                control.assert_not_called()

    def test_enable_disable_and_private_unit_files(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "files"
            root.mkdir()
            db = base / "index.sqlite3"
            subprocess.run([sys.executable, app.__file__, "--db", str(db), "index", str(root)],
                           check=True, capture_output=True)
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(base / "config")}):
                with patch("refresh.control") as control:
                    refresh.enable(db, 5)
                    unit_dir = base / "config/systemd/user"
                    self.assertEqual(len(list(unit_dir.iterdir())), 2)
                    for path in unit_dir.iterdir():
                        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    control.assert_any_call("enable", "--now", refresh.unit_name(db) + ".timer")
                    refresh.disable(db)
                    self.assertEqual(list(unit_dir.iterdir()), [])

    def test_status_is_not_enabled_when_timer_failed(self):
        result = subprocess.CompletedProcess([], 0,
            "LoadState=loaded\nUnitFileState=enabled\nActiveState=failed\n", "")
        with patch("refresh.control", return_value=result):
            status = refresh.schedule_status(Path("/tmp/index.sqlite3"))
            self.assertTrue(status["enabled"])
            self.assertFalse(status["active"])


if __name__ == "__main__":
    unittest.main()
