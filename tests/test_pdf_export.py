from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document
from pypdf import PdfWriter

from tt_agent.pdf_export import (
    PdfExportError,
    export_pdf,
    export_pdf_with_wps,
)


class PdfExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.source = self.work / "paper.docx"
        document = Document()
        document.add_paragraph("PDF provider test")
        document.save(self.source)
        self.output = self.work / "paper.pdf"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    @staticmethod
    def _write_pdf(path: Path) -> None:
        writer = PdfWriter()
        writer.add_blank_page(width=595.3, height=841.9)
        with path.open("wb") as stream:
            writer.write(stream)

    def test_auto_falls_back_from_word_to_wps_and_returns_evidence(self) -> None:
        progids = []

        def fake_run(args, **kwargs):
            progid = kwargs["env"]["TT_AGENT_PDF_PROGID"]
            progids.append(progid)
            if progid == "Word.Application":
                return subprocess.CompletedProcess(args, 1, "", "Word unavailable")
            self._write_pdf(Path(kwargs["env"]["TT_AGENT_PDF_OUTPUT"]))
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("tt_agent.pdf_export.os.name", "nt"), patch(
            "tt_agent.pdf_export.subprocess.run", side_effect=fake_run
        ):
            result = export_pdf(self.source, self.output, provider="auto")

        self.assertEqual(["Word.Application", "Kwps.Application"], progids)
        self.assertEqual("wps", result.provider)
        self.assertEqual("WPS Writer", result.provider_label)
        self.assertEqual(1, result.page_count)
        self.assertTrue(result.path.is_file())
        self.assertEqual(2, len(result.attempts))
        self.assertFalse(result.attempts[0].succeeded)
        self.assertTrue(result.attempts[1].succeeded)
        self.assertEqual(64, len(result.source_sha256))
        self.assertEqual(64, len(result.output_sha256))

    def test_explicit_wps_compatibility_wrapper_uses_only_wps(self) -> None:
        progids = []

        def fake_run(args, **kwargs):
            progids.append(kwargs["env"]["TT_AGENT_PDF_PROGID"])
            self._write_pdf(Path(kwargs["env"]["TT_AGENT_PDF_OUTPUT"]))
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("tt_agent.pdf_export.os.name", "nt"), patch(
            "tt_agent.pdf_export.subprocess.run", side_effect=fake_run
        ):
            output = export_pdf_with_wps(self.source, self.output)

        self.assertEqual(["Kwps.Application"], progids)
        self.assertEqual(self.output, output)

    def test_source_change_aborts_export_and_deletes_output(self) -> None:
        def fake_run(args, **kwargs):
            self._write_pdf(Path(kwargs["env"]["TT_AGENT_PDF_OUTPUT"]))
            self.source.write_bytes(self.source.read_bytes() + b"changed")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("tt_agent.pdf_export.os.name", "nt"), patch(
            "tt_agent.pdf_export.subprocess.run", side_effect=fake_run
        ):
            with self.assertRaisesRegex(PdfExportError, "source DOCX changed"):
                export_pdf(self.source, self.output, provider="wps")

        self.assertFalse(self.output.exists())

    def test_invalid_outputs_are_rejected_for_every_auto_provider(self) -> None:
        def fake_run(args, **kwargs):
            Path(kwargs["env"]["TT_AGENT_PDF_OUTPUT"]).write_bytes(b"not-a-pdf")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("tt_agent.pdf_export.os.name", "nt"), patch(
            "tt_agent.pdf_export.subprocess.run", side_effect=fake_run
        ):
            with self.assertRaises(PdfExportError) as caught:
                export_pdf(self.source, self.output, provider="auto")

        self.assertEqual(3, len(caught.exception.attempts))
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
