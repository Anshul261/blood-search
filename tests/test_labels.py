"""Sensitivity label search on generated Office files covering every metadata location."""

import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import tempfile
import unittest
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(os.environ.get("BLOOD_SEARCH_NATIVE", ROOT / "build/native/blood-search")).resolve()

try:
    import gi
    gi.require_version("Gsf", "1")
    from gi.repository import Gsf
except (ImportError, ValueError):
    Gsf = None

SITE = "11111111-2222-3333-4444-555555555555"
OTHER_SITE = "99999999-8888-7777-6666-555555555555"
A = "a1a1a1a1-0000-4000-8000-000000000001"
B = "b2b2b2b2-0000-4000-8000-000000000002"
C = "c3c3c3c3-0000-4000-8000-000000000003"
D = "d4d4d4d4-0000-4000-8000-000000000004"
E = "e5e5e5e5-0000-4000-8000-000000000005"
F = "f6f6f6f6-0000-4000-8000-000000000006"
G = "07070707-0000-4000-8000-000000000007"


def label_info(*labels):
    rows = "".join(
        f'<clbl:label id="{{{ident}}}" enabled="{enabled}" method="Privileged" siteId="{{{site}}}" removed="{removed}" />'
        for ident, site, enabled, removed in labels
    )
    return ('<?xml version="1.0" encoding="utf-8" standalone="yes"?>'
            '<clbl:labelList xmlns:clbl="http://schemas.microsoft.com/office/2020/mipLabelMetadata">'
            f"{rows}</clbl:labelList>")


def custom_xml(*labels):
    properties, pid = [], 2
    for ident, site, enabled in labels:
        for field, value in (("Enabled", enabled), ("SiteId", site), ("Name", "Generated")):
            properties.append(
                f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="{pid}" '
                f'name="MSIP_Label_{ident}_{field}"><vt:lpwstr>{value}</vt:lpwstr></property>')
            pid += 1
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            + "".join(properties) + "</Properties>")


def ooxml(path, info=None, custom=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr("_rels/.rels", "<Relationships/>")
        package.writestr("word/document.xml", "<w:document>Generated body that must never be read.</w:document>")
        if info is not None:
            package.writestr("docMetadata/LabelInfo.xml", info)
        if custom is not None:
            package.writestr("docProps/custom.xml", custom)
    return path


def summary_information(properties):
    """DocumentSummaryInformation stream ([MS-OLEPS]) with user-defined UTF-8 string properties."""
    codepage = struct.pack("<HHHH", 2, 0, 65001, 0)

    def section(entries):
        header = 8 + 8 * len(entries)
        body, offsets = b"", b""
        for ident, data in entries:
            offsets += struct.pack("<II", ident, header + len(body))
            body += data + b"\0" * (-len(data) % 4)
        return struct.pack("<II", header + len(body), len(entries)) + offsets + body

    names = list(properties)
    dictionary = struct.pack("<I", len(names)) + b"".join(
        struct.pack("<II", i + 2, len(name.encode()) + 1) + name.encode() + b"\0" for i, name in enumerate(names))
    values = [(i + 2, struct.pack("<HHI", 0x1E, 0, len(text.encode()) + 1) + text.encode() + b"\0")
              for i, text in enumerate(properties.values())]
    first = section([(1, codepage)])
    second = section([(0, dictionary), (1, codepage), *values])
    header = struct.pack("<HHI16sI", 0xFFFE, 0, 0x00020006, bytes(16), 2)
    start = len(header) + 40
    return (header + uuid.UUID("d5cdd502-2e9c-101b-9397-08002b2cf9ae").bytes_le + struct.pack("<I", start)
            + uuid.UUID("d5cdd505-2e9c-101b-9397-08002b2cf9ae").bytes_le + struct.pack("<I", start + len(first))
            + first + second)


def ole(path, encrypted=False, stream=None, properties=None):
    """Compound file like an encrypted or legacy Office file, written with libgsf."""
    path.parent.mkdir(parents=True, exist_ok=True)
    output = Gsf.OutputStdio.new(str(path))
    root = Gsf.OutfileMSOle.new(output)
    if encrypted:
        package = root.new_child("EncryptedPackage", False)
        package.write(b"\x08\0\0\0\0\0\0\0ciphertext")
        package.close()
    if stream is not None:
        spaces = root.new_child("\x06DataSpaces", True)
        transform = spaces.new_child("TransformInfo", True)
        info = transform.new_child("LabelInfo", False)
        info.write(stream)
        info.close(); transform.close(); spaces.close()
    if properties is not None:
        summary = root.new_child("\x05DocumentSummaryInformation", False)
        summary.write(summary_information(properties))
        summary.close()
    body = root.new_child("WordDocument", False)
    body.write(b"generated")
    body.close()
    root.close()
    return path


@unittest.skipUnless(BINARY.is_file(), "Build the native executables first")
@unittest.skipUnless(Gsf is not None, "gir1.2-gsf-1 is required to generate compound files")
class LabelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "files"
        self.root.mkdir()
        self.db = self.base / "index.sqlite3"
        r = self.root
        self.files = {
            "applied": ooxml(r / "Reports/applied.docx", label_info((A, SITE, 1, 0))),
            "removed": ooxml(r / "removed.docx", label_info((B, SITE, 1, 1))),
            "legacy": ooxml(r / "legacy.xlsx", custom=custom_xml((C, SITE, "true"))),
            "both": ooxml(r / "Deck/both.pptx", label_info((A, SITE, "true", "false")),
                          custom_xml((C, SITE, "true"), (D, OTHER_SITE, "True"))),
            "encrypted": ole(r / "encrypted.docx", True, label_info((E, SITE, 1, 0)).encode()),
            "utf16": ole(r / "utf16.xlsx", True, b"\xff\xfe" + label_info((E, SITE, 1, 0)).encode("utf-16-le")),
            "password": ole(r / "password.docx", True),
            "old": ole(r / "old.doc", properties={f"MSIP_Label_{F}_Enabled": "true",
                                                  f"MSIP_Label_{F}_SiteId": SITE}),
            "plain": ooxml(r / "plain.docx"),
            "invoice_labeled": ooxml(r / "Invoice labeled.docx", label_info((A, SITE, 1, 0))),
            "invoice_plain": ooxml(r / "Invoice plain.docx"),
        }
        self.files["corrupt"] = r / "corrupt.pptx"
        self.files["corrupt"].write_bytes(b"not an office file")
        (r / "Invoice.txt").write_text("generated\n")
        (r / "graph.dot").write_text("digraph { a -> b }\n")

    def cli(self, *args, expected=0):
        result = subprocess.run([str(BINARY), "--db", str(self.db), *map(str, args)],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stderr.decode(errors="replace"))
        return result

    def find(self, *args, expected=0):
        output = self.cli("find", "-0", *args, expected=expected).stdout
        return {Path(os.fsdecode(p)).name for p in output.rstrip(b"\0").split(b"\0")} if output else set()

    def test_every_label_location_is_read(self):
        output = self.cli("index", self.root).stdout.decode()
        self.assertIn("Office files: 12 (7 labeled, 3 encrypted, 12 read).", output)
        summary = json.loads(self.cli("labels", "--json").stdout)
        self.assertEqual((summary["office_files"], summary["labeled"], summary["encrypted"], summary["unreadable"]),
                         (12, 7, 3, 1))
        counts = {label["id"]: label["files"] for label in summary["labels"]}
        self.assertEqual(counts, {A: 3, D: 1, C: 1, E: 2, F: 1})
        self.assertEqual(self.find("--label", A[:8]), {"applied.docx", "both.pptx", "Invoice labeled.docx"})
        self.assertEqual(self.find("--label", "{" + C.upper() + "}"), {"legacy.xlsx"})
        self.assertEqual(self.find("--label", D), {"both.pptx"})
        self.assertEqual(self.find("--label", B, expected=1), set())
        self.assertEqual(self.find("--protected"), {"encrypted.docx", "utf16.xlsx", "password.docx"})
        self.assertEqual(self.find("--labeled", "--protected"), {"encrypted.docx", "utf16.xlsx"})
        self.assertEqual(self.find("--labeled", "invoice"), {"Invoice labeled.docx"})
        self.assertEqual(self.find("--labeled", "--under", self.root / "Deck"), {"both.pptx"})
        text = self.cli("labels").stdout.decode()
        self.assertTrue(text.startswith("12 Office files: 7 labeled, 3 encrypted, 1 unreadable\n"), text)
        self.assertIn(A[:8] + "  3 files  " + A, text)

    def test_hiding_keeps_restricted_files_out_of_normal_results(self):
        self.cli("index", self.root)
        everything = {"Invoice labeled.docx", "Invoice plain.docx", "Invoice.txt"}
        self.assertEqual(self.find("invoice"), everything)
        self.assertEqual(self.cli("hide-labeled", "status").stdout, b"off\n")
        self.cli("hide-labeled", "on")
        self.assertEqual(self.find("invoice"), {"Invoice plain.docx", "Invoice.txt"})
        self.assertNotIn("password.docx", self.find(".docx"))
        self.assertEqual(self.find("invoice", "--all"), everything)
        self.assertEqual(self.find("--labeled", "invoice"), {"Invoice labeled.docx"})
        self.cli("index")
        self.assertEqual(self.cli("hide-labeled", "status").stdout, b"on\n")
        self.assertEqual(self.find("invoice"), {"Invoice plain.docx", "Invoice.txt"})
        self.cli("hide-labeled", "off")
        self.assertEqual(self.find("invoice"), everything)
        self.cli("find", "invoice", "--label", A, "--all", expected=2)

    def test_unchanged_files_reuse_cache_and_changed_labels_are_reread(self):
        self.cli("index", self.root)
        output = self.cli("index").stdout.decode()
        self.assertIn("No path changes", output)
        self.assertIn("Office files: 12 (7 labeled, 3 encrypted, 0 read).", output)
        path = self.files["plain"]
        ooxml(path, label_info((G, SITE, 1, 0)))
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        output = self.cli("index").stdout.decode()
        self.assertIn("No path changes", output)
        self.assertIn("(8 labeled, 3 encrypted, 1 read).", output)
        self.assertEqual(self.find("--label", G[:8]), {"plain.docx"})
        path.unlink()
        self.cli("index")
        self.assertEqual(self.find("--label", G[:8], expected=1), set())

    def test_index_without_label_table_still_searches(self):
        self.cli("index", self.root)
        with sqlite3.connect(self.db) as db:
            db.execute("DROP TABLE office")
        self.assertIn("Invoice plain.docx", self.find("invoice"))
        self.assertEqual(self.cli("labels", expected=1).stdout, b"No label data yet. Run: blood-search index\n")
        self.assertIn(b"No label data yet", self.cli("find", "--labeled", expected=2).stderr)
        self.cli("index")
        self.assertEqual(self.find("--labeled", "invoice"), {"Invoice labeled.docx"})

    def test_options_are_validated(self):
        self.cli("index", self.root)
        self.cli("find", expected=2)
        self.cli("hide-labeled", "maybe", expected=2)
        self.cli("live", "x", "--labeled", expected=2)


if __name__ == "__main__":
    unittest.main()
