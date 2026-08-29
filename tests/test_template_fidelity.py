from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.shared import Cm, Pt

from tt_agent.template_fidelity import compare_template_fidelity


class TemplateFidelityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_exact_copy_passes_deterministic_template_gate(self) -> None:
        template = self.work / "template.docx"
        candidate = self.work / "candidate.docx"
        self._create_template(template)
        candidate.write_bytes(template.read_bytes())

        report = compare_template_fidelity(template, candidate)

        self.assertEqual("PASS", report["status"])
        self.assertEqual(0, report["summary"]["blocking_difference_count"])
        self.assertFalse(report["checks"]["pixel_or_render_equivalence"])

    def test_cover_and_section_drift_require_review(self) -> None:
        template = self.work / "template.docx"
        candidate = self.work / "candidate.docx"
        self._create_template(template)
        document = Document(template)
        document.paragraphs[0].runs[0].font.size = Pt(10)
        document.sections[0].left_margin = Cm(1.0)
        document.save(candidate)

        report = compare_template_fidelity(template, candidate)

        self.assertEqual("REVIEW_REQUIRED", report["status"])
        codes = {item["code"] for item in report["differences"]}
        self.assertIn("cover.font_size_pt", codes)
        self.assertIn("section.left_margin_cm", codes)

    def test_single_section_generic_template_does_not_treat_body_as_cover(self) -> None:
        template = self.work / "article-template.docx"
        candidate = self.work / "article.docx"
        expected = Document()
        expected.add_paragraph("Example article body")
        expected.save(template)
        actual = Document(template)
        for index in range(5):
            actual.add_paragraph(f"Additional body paragraph {index}")
        actual.save(candidate)

        report = compare_template_fidelity(template, candidate)

        self.assertEqual("PASS", report["status"])
        self.assertFalse(report["checks"]["cover_paragraph_structure_and_format"])

    @staticmethod
    def _create_template(path: Path) -> None:
        document = Document()
        document.sections[0].left_margin = Cm(3.0)
        cover = document.add_paragraph("课程设计报告")
        cover.runs[0].font.size = Pt(18)
        body_section = document.add_section(WD_SECTION.NEW_PAGE)
        body_section.left_margin = Cm(2.5)
        body = document.add_paragraph("正文")
        body.runs[0].font.size = Pt(12)
        document.save(path)


if __name__ == "__main__":
    unittest.main()
