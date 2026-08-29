from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE

from tt_agent.cli import build_parser
from tt_agent.toc_refresh import _non_toc_text_sha256, refresh_toc_page_numbers


class TocRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_non_toc_text_signature_ignores_cached_toc_page_numbers(self) -> None:
        source = self.work / "source.docx"
        changed = self.work / "changed.docx"
        first = Document()
        first.add_paragraph("第一章", style="Heading 1")
        first.styles.add_style("TOC 1", WD_STYLE_TYPE.PARAGRAPH)
        toc = first.add_paragraph("第一章\t1")
        toc.style = "TOC 1"
        first.save(source)

        second = Document(source)
        second.paragraphs[-1].runs[-1].text = "第一章\t9"
        second.save(changed)

        self.assertEqual(
            _non_toc_text_sha256(source), _non_toc_text_sha256(changed)
        )

        second = Document(changed)
        second.paragraphs[0].runs[0].text = "第二章"
        second.save(changed)
        self.assertNotEqual(
            _non_toc_text_sha256(source), _non_toc_text_sha256(changed)
        )

    def test_refresh_requires_a_new_output_path(self) -> None:
        source = self.work / "source.docx"
        Document().save(source)
        with self.assertRaisesRegex(ValueError, "new DOCX"):
            refresh_toc_page_numbers(source, source, provider="wps")

    def test_cli_exposes_refresh_toc_pages(self) -> None:
        args = build_parser().parse_args(
            [
                "refresh-toc-pages",
                "source.docx",
                "--output",
                "fixed.docx",
                "--provider",
                "wps",
                "--report",
                "report.json",
            ]
        )
        self.assertEqual("refresh-toc-pages", args.command)
        self.assertEqual("wps", args.provider)


if __name__ == "__main__":
    unittest.main()
