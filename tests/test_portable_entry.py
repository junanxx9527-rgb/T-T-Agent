from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "portable_entry.py"
SPEC = importlib.util.spec_from_file_location("portable_entry", SCRIPT_PATH)
assert SPEC and SPEC.loader
PORTABLE_ENTRY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORTABLE_ENTRY)


class PortableEntryTests(unittest.TestCase):
    def test_catalog_report_proves_bundled_rule_pack_is_loadable(self) -> None:
        report = PORTABLE_ENTRY.collect_catalog_report()

        self.assertTrue(report["passed"])
        tqe = next(item for item in report["templates"] if item["id"] == "ieee-tqe-v4")
        self.assertEqual(tqe["coverage"], "partial")
        self.assertTrue(tqe["rule_pack_valid"])

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "catalog.json"
            PORTABLE_ENTRY.write_catalog_report(report, output)
            self.assertIn('"ieee-tqe-v4"', output.read_text(encoding="utf-8"))

    def test_capabilities_report_covers_conversation_security_and_local_rpc(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = PORTABLE_ENTRY.collect_capabilities_report(root)

            self.assertTrue(report["passed"])
            self.assertTrue(all(report["checks"].values()))
            self.assertTrue(report["checks"]["stateful_format_answer_without_network"])
            self.assertTrue(report["checks"]["academic_knowledge_without_network"])
            self.assertTrue(
                report["checks"]["local_research_attachment_import_without_network"]
            )
            self.assertIn("COMPATIBLE_API_KEY", report["credential_names"])
            self.assertFalse(any(root.iterdir()))


if __name__ == "__main__":
    unittest.main()
