"""Run the established behavior tests against compiled executables."""

import json
import os
from pathlib import Path
import random
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import unittest

import test_labels
import test_search

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(os.environ.get("BLOOD_SEARCH_NATIVE", ROOT / "build/native/blood-search")).resolve()
UI = BINARY.with_name("blood-search-ui")


@unittest.skipUnless(BINARY.is_file(), "Build the native executables first")
class NativeSearchTests(test_search.SearchTests):
    def run_cli(self, *args, expected=0, env=None):
        result = subprocess.run(
            [str(BINARY), "--db", str(self.db), *map(str, args)],
            capture_output=True, env=env, timeout=20,
        )
        self.assertEqual(result.returncode, expected, result.stderr.decode(errors="replace"))
        return result

    def test_failed_child_does_not_publish_partial_index(self):
        self.write("good.txt")
        self.run_cli("index", self.root)
        binary = self.base / "blood-search"
        shutil.copy2(BINARY, binary)
        tools = self.base / "bin"
        tools.mkdir()
        fake = tools / "bfd"
        fake.write_text("#!/bin/sh\nprintf '/partial.txt\\000'\nexit 2\n")
        fake.chmod(0o755)
        result = subprocess.run([binary, "--db", self.db, "index", self.root], capture_output=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(len(self.find("good.txt")), 1)
        self.find("partial", expected=1)
        self.assertFalse(list(self.base.glob(".index-*.tmp")))

    def test_native_search_matches_python_on_unicode_and_literal_queries(self):
        rng = random.Random(128)
        names = [
            "".join(rng.choices('abcXYZ012 %_"éß中Σς', k=24)) + ".txt"
            for _ in range(100)
        ]
        names += ["abc-bcd-cde.txt", "abcde.txt", "Straße.txt", "Ｆｏｏ.txt"]
        for name in names:
            self.write(name)
        self.run_cli("index", self.root)
        queries = ["abcde", "ab", "ß", ' %_"', '" OR "', "strasse", "Σ", "not-present"]
        queries += [name[2:9] for name in names[:40]]
        for query in queries:
            reference = subprocess.run(
                [sys.executable, str(test_search.SCRIPT), "--db", str(self.db), "find", "-0", "--", query],
                capture_output=True, check=False,
            )
            actual = self.run_cli("find", "-0", "--", query, expected=reference.returncode)
            self.assertEqual(set(actual.stdout.split(b"\0")), set(reference.stdout.split(b"\0")), repr(query))

    def test_python_index_can_be_read_and_refreshed_natively(self):
        self.write("legacy.txt")
        subprocess.run([sys.executable, test_search.SCRIPT, "--db", self.db, "index", self.root],
                       check=True, capture_output=True)
        old = json.loads(self.run_cli("status").stdout)
        self.assertEqual(len(self.find("legacy")), 1)
        self.run_cli("index")
        new = json.loads(self.run_cli("status").stdout)
        self.assertEqual(new["built_at"], old["built_at"])
        self.assertEqual(new["fingerprint"], old["fingerprint"])

    def test_invalid_utf8_directory_and_partial_sequences(self):
        raw_root = os.fsencode(self.root) + b"/root-\xff"
        os.mkdir(raw_root)
        paths = [raw_root + b"/one-\xe1\x80A.txt", raw_root + b"/two-\xf0\x90.txt"]
        for raw in paths:
            fd = os.open(raw, os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)
        self.run_cli("index", os.fsdecode(raw_root))
        self.assertEqual(self.find("txt"), set(paths))
        info = json.loads(self.run_cli("status").stdout)
        self.assertEqual(os.fsencode(info["roots"][0]), raw_root)
        self.run_cli("index")
        self.assertEqual(self.find("\ufffd"), set(paths))
        # The original implementation can consume the native metadata and index too.
        original = subprocess.run(
            [sys.executable, test_search.SCRIPT, "--db", self.db, "find", "-0", "\ufffd"],
            capture_output=True, check=True,
        )
        self.assertEqual(set(original.stdout.rstrip(b"\0").split(b"\0")), set(paths))

    def test_cancellation_keeps_snapshot_and_reaps_scanner(self):
        self.write("kept.txt")
        self.run_cli("index", self.root)
        binary = self.base / "blood-search"
        shutil.copy2(BINARY, binary)
        tools = self.base / "bin"
        tools.mkdir()
        fifo = self.base / "ready"
        os.mkfifo(fifo)
        fake = tools / "bfd"
        fake.write_text(f"#!/bin/sh\nprintf '%s' \"$$\" > '{fifo}'\nexec /bin/sleep 30\n")
        fake.chmod(0o755)
        ready = threading.Event()
        child_pid = []
        def receive():
            with fifo.open() as source:
                child_pid.append(int(source.read()))
                ready.set()
        reader = threading.Thread(target=receive, daemon=True)
        reader.start()
        process = subprocess.Popen([binary, "--db", self.db, "index", self.root],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.assertTrue(ready.wait(5), "Scanner did not start")
            process.send_signal(signal.SIGINT)
            _output, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 130, error)
            with self.assertRaises(ProcessLookupError):
                os.kill(child_pid[0], 0)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        self.assertEqual(len(self.find("kept.txt")), 1)
        self.assertFalse(list(self.base.glob(".index-*.tmp")))

    def test_executable_has_no_python_dependency(self):
        result = subprocess.run(["ldd", BINARY], capture_output=True, text=True, check=True)
        self.assertNotIn("python", result.stdout.lower())
        self.assertNotIn("gtk", result.stdout.lower(), "CLI startup must not load the GUI stack")
        self.assertTrue(BINARY.read_bytes().startswith(b"\x7fELF"))

    def test_live_blood_search_needs_no_index_and_sees_new_files(self):
        first = self.write(".hidden/Invoice.txt")
        self.write(".gitignore", "*\n")
        result = self.run_cli("live", "-0", "invoice", self.root)
        self.assertEqual(result.stdout.rstrip(b"\0"), os.fsencode(first))
        self.assertFalse(self.db.exists())
        second = self.write("another invoice.txt")
        result = self.run_cli("live", "-0", "invoice", self.root)
        self.assertEqual(set(result.stdout.rstrip(b"\0").split(b"\0")),
                         {os.fsencode(first), os.fsencode(second)})
        self.run_cli("live", "missing", self.root, expected=1)
        limited = self.run_cli("live", "-0", "--limit", "1", "invoice", self.root)
        self.assertEqual(len(limited.stdout.rstrip(b"\0").split(b"\0")), 1)
        overlap = self.run_cli("live", "-0", "invoice", self.root, self.root / ".hidden")
        self.assertEqual(len(overlap.stdout.rstrip(b"\0").split(b"\0")), 2)

    @unittest.skipUnless(os.environ.get("DISPLAY") and UI.is_file(), "A display and native GUI are required")
    def test_real_native_gui(self):
        self.write("invoice.txt")
        self.write("notes.txt")
        test_labels.ooxml(self.root / "labeled.docx", test_labels.label_info((test_labels.A, test_labels.SITE, 1, 0)))
        self.write(".blood-native-self-test", "Generated test fixture\n")
        self.run_cli("index", self.root)
        result = subprocess.run([UI, "--db", self.db, "app", "--self-test"],
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b'"passed":true', result.stdout)
        self.assertEqual(len(self.find("fresh.txt")), 1)
        self.assertEqual(self.run_cli("hide-labeled", "status").stdout, b"on\n")


if __name__ == "__main__":
    unittest.main()
