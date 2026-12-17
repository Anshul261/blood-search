import contextlib
import fcntl
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reference/python"))
import super_search as app

SCRIPT = Path(app.__file__)


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "files"
        self.root.mkdir()
        self.db = self.base / "index.sqlite3"

    def run_cli(self, *args, expected=0, env=None):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--db", str(self.db), *map(str, args)],
            capture_output=True, env=env,
        )
        self.assertEqual(result.returncode, expected, result.stderr.decode(errors="replace"))
        return result

    def write(self, name, content="needle content\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def find(self, query, *args, expected=0):
        output = self.run_cli("find", "-0", *args, "--", query, expected=expected).stdout
        return set(output.rstrip(b"\0").split(b"\0")) if output else set()

    def test_hidden_ignored_overlap_and_literal_queries(self):
        names = [
            ".hidden/secret.txt", "ignored/notes.txt", "report[1]_%'\".txt",
            "Straße.txt", "a\nnewline.txt", "-leading.txt",
        ]
        for name in names:
            self.write(name)
        self.write(".gitignore", "ignored/\n")
        self.run_cli("index", self.root, self.root / "ignored")
        for query, name in [
            ("secret", names[0]), ("notes", names[1]), ("[1]_%'\"", names[2]),
            ("STRASSE", names[3]), ("\nnew", names[4]), ("-leading", names[5]),
        ]:
            self.assertEqual(self.find(query, "--name"), {os.fsencode(self.root / name)})
        self.assertEqual(json.loads(self.run_cli("status").stdout)["files"], 7)

    def test_refresh_and_failed_refresh_preserve_old_index(self):
        old = self.write("old.txt")
        self.run_cli("index", self.root)
        old.unlink()
        new = self.write("new.txt")
        self.assertEqual(self.find("old"), {os.fsencode(old)})
        self.run_cli("index", self.base / "missing", expected=2)
        self.assertEqual(self.find("old"), {os.fsencode(old)})
        self.run_cli("index")
        self.find("old", expected=1)
        self.assertEqual(self.find("new.txt"), {os.fsencode(new)})

    def test_filters_limits_and_case_sensitive_root_boundary(self):
        a = self.write("sub/Alpha.txt")
        b = self.write("submarine/Beta.txt")
        c = self.write("SUB/Gamma.txt")
        self.run_cli("index", self.root)
        self.assertEqual(self.find("txt", "--under", self.root / "sub"), {os.fsencode(a)})
        self.assertEqual(len(self.find("txt", "--limit", "1")), 1)
        self.assertEqual(self.find("txt"), {os.fsencode(p) for p in (a, b, c)})
        self.find("sub", "--name", expected=1)
        self.find("", expected=2)
        self.run_cli("find", "txt", "--limit", "-1", expected=2)

    def test_non_utf8_paths_and_json_roundtrip(self):
        raw = os.fsencode(self.root) + b"/bad-\xff-name.txt"
        fd = os.open(raw, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        self.run_cli("index", self.root)
        self.assertEqual(self.find("name.txt"), {raw})
        record = json.loads(self.run_cli("find", "name.txt", "--json").stdout)
        self.assertEqual(os.fsencode(record["path"]), raw)

    def test_symlinks_and_exclusions(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "target.txt").write_text("text")
        (self.root / "linked").symlink_to(outside, target_is_directory=True)
        self.write("kept.txt")
        self.write("excluded.txt")
        self.run_cli("index", self.root, "--exclude", "excluded.txt")
        self.find("target.txt", expected=1)
        self.find("excluded.txt", expected=1)
        self.run_cli("index", self.root, "--follow")
        self.assertEqual(len(self.find("target.txt")), 1)
        self.run_cli("index", "--exclude", "excluded.txt")
        self.assertEqual(len(self.find("target.txt")), 1)
        self.find("excluded.txt", expected=1)
        self.run_cli("index")
        self.find("excluded.txt", expected=1)
        self.run_cli("index", "--clear-excludes", "--no-follow")
        self.find("target.txt", expected=1)
        self.assertEqual(len(self.find("excluded.txt")), 1)

    def test_index_lock_and_private_permissions(self):
        self.write("one.txt")
        self.run_cli("index", self.root)
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        with self.db.with_name(self.db.name + ".lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.run_cli("index", self.root, expected=2)
        self.assertEqual(len(self.find("one.txt")), 1)

    def test_failed_child_does_not_publish_partial_index(self):
        self.write("good.txt")
        self.run_cli("index", self.root)
        fake_bin = self.base / "bin"
        fake_bin.mkdir()
        fake = fake_bin / "bfd"
        fake.write_text("#!/bin/sh\nprintf '/partial.txt\\000'\nexit 2\n")
        fake.chmod(0o755)
        env = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}")
        runner = self.base / "fault-runner.py"
        runner.write_bytes(SCRIPT.read_bytes())
        result = subprocess.run(
            [sys.executable, str(runner), "--db", str(self.db), "index", str(self.root)],
            env=env, capture_output=True,
        )
        self.assertEqual(result.returncode, 2, result.stderr.decode())
        self.assertEqual(len(self.find("good.txt")), 1)
        self.find("partial", expected=1)
        self.assertFalse(list(self.base.glob(".index-*.tmp")))

    def test_text_literal_regex_hidden_no_match_and_option_query(self):
        target = self.write(".hidden.txt", "a.b\naxb\n-needle\n")
        self.write(".gitignore", "*\n")
        result = self.run_cli("text", "a.b", self.root)
        self.assertIn(os.fsencode(target), result.stdout)
        self.assertNotIn(b"axb", result.stdout)
        self.assertIn(b"axb", self.run_cli("text", "a.b", self.root, "--regex").stdout)
        self.assertIn(b"-needle", self.run_cli("text", "--", "-needle", self.root).stdout)
        self.run_cli("text", "missing", self.root, expected=1)
        self.run_cli("text", "[", self.root, "--regex", expected=2)

    def test_missing_index_and_schema(self):
        self.run_cli("find", "anything", expected=2)
        self.db.touch()
        self.run_cli("find", "anything", expected=2)

    def test_trigram_results_match_brute_force(self):
        rng = random.Random(128)
        names = [
            "".join(rng.choices('abcXYZ012 %_"éß中', k=24)) + ".txt"
            for _ in range(180)
        ]
        names.extend(["abc-bcd-cde.txt", "abcde.txt", "ab.txt"])
        for name in names:
            self.write(name)
        self.run_cli("index", self.root)
        queries = ["abcde", "ab", "ß", ' %_"', '" OR "', "not-present"]
        queries += [name[start:start + length] for name in names[:60]
                    for start, length in [(0, 1), (2, 3), (4, 8), (0, 23)]]
        with contextlib.closing(app.open_index(self.db)) as db:
            rows = [(raw, raw.decode("utf-8", "replace").casefold())
                    for (raw,) in db.execute("SELECT path FROM files")]
            for query in queries:
                expected = {raw for raw, text in rows if query.casefold() in text}
                self.assertEqual(set(app.find_paths(db, query)), expected, repr(query))

    def test_unchanged_refresh_preserves_index_and_reports_size(self):
        self.write("unchanged.txt")
        self.run_cli("index", self.root)
        before = json.loads(self.run_cli("status", "--breakdown").stdout)
        inode = self.db.stat().st_ino
        output = self.run_cli("index").stdout
        after = json.loads(self.run_cli("status", "--breakdown").stdout)
        self.assertIn(b"No path changes", output)
        self.assertEqual(self.db.stat().st_ino, inode)
        self.assertEqual(after["built_at"], before["built_at"])
        # NTP and WSL synchronization can move the wall clock backwards.
        self.assertNotEqual(after["checked_at"], before["checked_at"])
        self.assertEqual(after["bytes_per_path"], after["bytes"])
        self.assertNotIn("sqlite_autoindex_files_1", after["storage_bytes"])
        self.assertNotIn("paths_docsize", after["storage_bytes"])

    def test_v1_index_can_refresh_without_reentering_roots(self):
        import sqlite3

        self.write("migrated.txt")
        with sqlite3.connect(self.db) as db:
            db.executescript("PRAGMA user_version=1; CREATE TABLE metadata(value TEXT);")
            db.execute("INSERT INTO metadata VALUES (?)", (json.dumps({"roots": [str(self.root)]}),))
        self.run_cli("index")
        self.assertEqual(len(self.find("migrated.txt")), 1)


if __name__ == "__main__":
    unittest.main()
