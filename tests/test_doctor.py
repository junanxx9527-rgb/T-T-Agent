from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tt_agent.cli import build_parser
from tt_agent.doctor import collect_doctor_report, format_doctor_report, write_doctor_report


class DoctorTests(unittest.TestCase):
    def test_collects_required_runtime_checks_without_leaving_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            workspace = Path(temporary)
            report = collect_doctor_report(workspace)

            self.assertTrue(report["passed"])
            self.assertEqual(0, report["summary"]["required_failures"])
            self.assertTrue(
                {
                    "python",
                    "package:python-docx",
                    "package:pypdf",
                    "package:pywebview",
                    "web-workspace",
                    "tkinter",
                    "workspace",
                }
                <= {check["id"] for check in report["checks"]}
            )
            self.assertEqual([], list(workspace.iterdir()))

    def test_writes_machine_report_and_formats_human_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "doctor.json"
            report = collect_doctor_report(temporary)
            write_doctor_report(report, output)

            self.assertTrue(output.is_file())
            text = format_doctor_report(report)
            self.assertIn("总体状态：可运行", text)
            self.assertIn("Microsoft Word / PDF", text)
            self.assertIn("WPS Writer / PDF", text)

    def test_cli_exposes_doctor_command(self) -> None:
        args = build_parser().parse_args(["doctor", "--workspace", "."])

        self.assertEqual("doctor", args.command)
        self.assertEqual(Path("."), args.workspace)


if __name__ == "__main__":
    unittest.main()
