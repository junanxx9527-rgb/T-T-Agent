from __future__ import annotations

import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shape import InlineShape
from docx.shared import Cm

from tt_agent.docx_utils import document_content_fingerprint, document_text
from tt_agent.engine import DocxFormatEngine
from tt_agent.figure_layout import EMU_PER_CM
from tt_agent.learner import learn_from_reference_docx
from tt_agent.models import FigureRule, FigureSelector, FormatRulePack
from tt_agent.rules import validate_rule_pack
from tt_agent.template_preview import _sample_png, generate_template_preview


class FigureLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "figures.docx"
        self.output = self.work / "figures.fixed.docx"
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="figure-layout",
            name="图片规则",
            version="1.0.0",
            figures=[
                FigureRule(
                    id="all-figures",
                    label="全部图片",
                    selector=FigureSelector(all_figures=True),
                    width_cm=12,
                    alignment="center",
                )
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_repairs_width_and_alignment_without_changing_content(self) -> None:
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        shape = paragraph.add_run().add_picture(BytesIO(_sample_png()), width=Cm(16))
        original_ratio = shape.width / shape.height
        document.add_paragraph("图 1 示例图片")
        document.save(self.source)
        original = Document(self.source)
        original_text = document_text(original)
        original_fingerprint = document_content_fingerprint(original)

        before, after = DocxFormatEngine().fix(self.source, self.output, self.rules)

        self.assertEqual(2, before.issue_count)
        self.assertEqual(0, after.issue_count)
        repaired = Document(self.output)
        repaired_shape = InlineShape(repaired.paragraphs[0]._p.xpath(".//wp:inline")[0])
        self.assertAlmostEqual(12, repaired_shape.width / EMU_PER_CM, places=2)
        self.assertAlmostEqual(original_ratio, repaired_shape.width / repaired_shape.height, places=4)
        self.assertEqual(WD_ALIGN_PARAGRAPH.CENTER, repaired.paragraphs[0].alignment)
        self.assertEqual(original_text, document_text(repaired))
        self.assertEqual(original_fingerprint, document_content_fingerprint(repaired))

    def test_max_width_scales_down_but_does_not_scale_up(self) -> None:
        document = Document()
        large = document.add_paragraph().add_run().add_picture(
            BytesIO(_sample_png()), width=Cm(15)
        )
        small = document.add_paragraph().add_run().add_picture(
            BytesIO(_sample_png()), width=Cm(6)
        )
        document.save(self.source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="max-width",
            name="最大宽度",
            version="1.0.0",
            figures=[
                FigureRule(
                    id="all-figures",
                    label="全部图片",
                    selector=FigureSelector(all_figures=True),
                    max_width_cm=10,
                )
            ],
        )

        before, after = DocxFormatEngine().fix(self.source, self.output, rules)

        self.assertEqual(1, before.issue_count)
        self.assertEqual(0, after.issue_count)
        repaired = Document(self.output)
        widths = [
            InlineShape(item._p.xpath(".//wp:inline")[0]).width / EMU_PER_CM
            for item in repaired.paragraphs
        ]
        self.assertAlmostEqual(10, widths[0], places=2)
        self.assertAlmostEqual(6, widths[1], places=2)
        self.assertGreater(large.width, small.width)

    def test_floating_object_is_manual_only_and_unchanged(self) -> None:
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run().add_picture(BytesIO(_sample_png()), width=Cm(15))
        inline = paragraph._p.xpath(".//wp:inline")[0]
        inline.tag = qn("wp:anchor")
        document.save(self.source)
        fingerprint = document_content_fingerprint(Document(self.source))

        before, after = DocxFormatEngine().fix(self.source, self.output, self.rules)

        self.assertEqual(1, before.issue_count)
        self.assertFalse(before.issues[0].autofix)
        self.assertEqual("figure_layout.unsupported", before.issues[0].code)
        self.assertEqual(1, after.issue_count)
        self.assertEqual(fingerprint, document_content_fingerprint(Document(self.output)))

    def test_multiple_images_and_mixed_text_are_manual_only(self) -> None:
        document = Document()
        multiple = document.add_paragraph()
        multiple.add_run().add_picture(BytesIO(_sample_png()), width=Cm(5))
        multiple.add_run().add_picture(BytesIO(_sample_png()), width=Cm(5))
        mixed = document.add_paragraph("说明文字")
        mixed.add_run().add_picture(BytesIO(_sample_png()), width=Cm(5))
        document.save(self.source)

        report = DocxFormatEngine().inspect(self.source, self.rules)

        self.assertEqual(2, report.issue_count)
        self.assertTrue(all(not issue.autofix for issue in report.issues))
        self.assertIn("同段多图", report.issues[0].message)
        self.assertIn("图文混排", report.issues[1].message)

    def test_caption_selector_overrides_all_figures_rule(self) -> None:
        document = Document()
        document.add_paragraph().add_run().add_picture(BytesIO(_sample_png()), width=Cm(8))
        document.add_paragraph("图 1 普通图片")
        document.add_paragraph().add_run().add_picture(BytesIO(_sample_png()), width=Cm(8))
        document.add_paragraph("图 2 特殊图片")
        document.save(self.source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="caption-selector",
            name="题注选择器",
            version="1.0.0",
            figures=[
                FigureRule(
                    id="all",
                    label="全部",
                    selector=FigureSelector(all_figures=True),
                    width_cm=10,
                ),
                FigureRule(
                    id="special",
                    label="特殊图",
                    selector=FigureSelector(caption_pattern="特殊图片"),
                    width_cm=12,
                ),
            ],
        )

        DocxFormatEngine().fix(self.source, self.output, rules)

        repaired = Document(self.output)
        widths = [
            InlineShape(paragraph._p.xpath(".//wp:inline")[0]).width / EMU_PER_CM
            for paragraph in repaired.paragraphs
            if paragraph._p.xpath(".//wp:inline")
        ]
        self.assertAlmostEqual(10, widths[0], places=2)
        self.assertAlmostEqual(12, widths[1], places=2)

    def test_learns_consistent_inline_figure_rule(self) -> None:
        document = Document()
        for _ in range(2):
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.add_run().add_picture(BytesIO(_sample_png()), width=Cm(11))
        document.save(self.source)

        learned = learn_from_reference_docx(self.source, "reference", "参考")

        self.assertEqual(1, len(learned.figures))
        self.assertAlmostEqual(11, learned.figures[0].width_cm, places=2)
        self.assertEqual("center", learned.figures[0].alignment)

    def test_rule_validation_rejects_ambiguous_or_invalid_figure_rules(self) -> None:
        self.rules.figures[0].max_width_cm = 14
        with self.assertRaisesRegex(ValueError, "mutually exclusive"):
            validate_rule_pack(self.rules)
        self.rules.figures[0].max_width_cm = None
        self.rules.figures[0].alignment = "justify"
        with self.assertRaisesRegex(ValueError, "alignment"):
            validate_rule_pack(self.rules)

    def test_figure_only_template_preview_contains_repaired_sample(self) -> None:
        preview = self.work / "template-preview.docx"

        generate_template_preview(self.rules, preview)

        document = Document(preview)
        self.assertFalse(any("只包含页面规则" in item.text for item in document.paragraphs))
        shape = InlineShape(document.paragraphs[0]._p.xpath(".//wp:inline")[0])
        self.assertAlmostEqual(12, shape.width / EMU_PER_CM, places=2)
        self.assertEqual(WD_ALIGN_PARAGRAPH.CENTER, document.paragraphs[0].alignment)


if __name__ == "__main__":
    unittest.main()
