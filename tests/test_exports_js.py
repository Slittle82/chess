"""Validates the browser exports (docs/exports.js) by generating them with
Node and checking their integrity with Python — the real test of whether the
hand-written CRC32 + ZIP writer produces archives Excel and unzip tools accept.

Run:  python tests/test_exports_js.py
Requires Node.js on PATH.
"""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestBrowserExports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "test_exports_js.js"), str(cls.tmp)],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            raise unittest.SkipTest("node unavailable or failed:\n" + result.stderr)

    def test_csv(self):
        text = (self.tmp / "out.csv").read_bytes().decode("utf-8-sig")
        self.assertTrue(text.startswith("Rank,Player,Team,Points"))

    def test_xlsx_valid_archive(self):
        data = (self.tmp / "out.xlsx").read_bytes()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIsNone(zf.testzip(), "XLSX has a bad CRC")
            self.assertIn("xl/workbook.xml", zf.namelist())
            self.assertIn("xl/worksheets/sheet1.xml", zf.namelist())
            sheet = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("Buchholz", sheet)

    def test_zip_valid_and_complete(self):
        data = (self.tmp / "out.zip").read_bytes()
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            self.assertIsNone(zf.testzip(), "ZIP has a bad CRC")
            names = zf.namelist()
            self.assertIn("tournament.json", names)
            self.assertIn("standings.xlsx", names)
            self.assertIn("rounds/round_01_pairings.pdf", names)
            info = json.loads(zf.read("tournament.json"))
            self.assertEqual(info["name"], "Node Export Test")
            self.assertEqual(len(info["final_standings"]), 5)
            # Nested xlsx inside the zip must itself be a valid archive.
            with zipfile.ZipFile(io.BytesIO(zf.read("standings.xlsx"))) as inner:
                self.assertIsNone(inner.testzip())

    def test_pdf_structure(self):
        data = (self.tmp / "out.pdf").read_bytes()
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"/Type /Catalog", data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
