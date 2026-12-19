import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from quickstart import render, run


class QuickstartTest(unittest.TestCase):
    def test_inspect_then_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            demo = run(output=base / "sample")
            rules = Path(__file__).resolve().parents[1] / "examples/rules/basic-thesis.json"
            doc = demo / "sample.docx"
            original = hashlib.sha256(doc.read_bytes()).digest()
            self.assertEqual(json.loads((demo / "after.json").read_text(encoding="utf8"))["summary"]["issue_count"], 0)
            audit = run(doc, rules, output=base / "review")
            self.assertFalse((audit / "repaired.docx").exists())
            with self.assertRaises(FileExistsError):
                run(doc, rules, True, audit)
            with self.assertRaises(ValueError):
                run(doc)
            copy = run(doc, rules, True, base / "copy")
            self.assertTrue((copy / "repaired.docx").exists())
            self.assertTrue((copy / "after.json").exists())
            self.assertEqual(hashlib.sha256(doc.read_bytes()).digest(), original)
            self.assertIn("仅检查", (audit / "report.html").read_text(encoding="utf8"))

    def test_report_escapes_data(self):
        finding = dict(code="sample", actual="<script>alert(1)</script>", expected="a&b")
        result = render("sample", {"issues": [finding]})
        self.assertNotIn("<script>", result)
        self.assertIn("a&amp;b", result)

