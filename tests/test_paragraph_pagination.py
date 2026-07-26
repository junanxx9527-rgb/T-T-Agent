from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document

from tt_agent.docx_utils import document_content_fingerprint, document_text
from tt_agent.engine import DocxFormatEngine
from tt_agent.learner import learn_from_reference_docx
from tt_agent.models import FormatRulePack, ParagraphRule, ParagraphSelector


class ParagraphPaginationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="paragraph-pagination",
            name="段落分页",
            version="1.0.0",
            paragraphs=[
                ParagraphRule(
                    id="heading-1",
                    label="一级标题",
                    selector=ParagraphSelector(style_names=["Heading 1"]),
                    keep_with_next=True,
                    keep_together=True,
                    widow_control=True,
                    page_break_before=True,
                ),
                ParagraphRule(
                    id="body",
                    label="正文",
                    selector=ParagraphSelector(style_names=["Normal"]),
                    keep_together=True,
                    widow_control=True,
                ),
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_repairs_pagination_without_changing_content(self) -> None:
        source = self.work / "source.docx"
        fixed = self.work / "fixed.docx"
        document = Document()
        heading = document.add_paragraph("1 方法", style="Heading 1")
        body = document.add_paragraph("这是需要保持完整的正文段落。", style="Normal")
        for paragraph in (heading, body):
            paragraph.paragraph_format.keep_together = False
            paragraph.paragraph_format.widow_control = False
        heading.paragraph_format.keep_with_next = False
        heading.paragraph_format.page_break_before = False
        document.save(source)
        original = Document(source)
        original_text = document_text(original)
        original_content = document_content_fingerprint(original)

        before, after = DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"paragraph"},
        )

        self.assertEqual(6, before.issue_count)
        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        self.assertEqual(original_text, document_text(repaired))
        self.assertEqual(original_content, document_content_fingerprint(repaired))
        heading_format = repaired.paragraphs[0].paragraph_format
        self.assertTrue(heading_format.keep_with_next)
        self.assertTrue(heading_format.keep_together)
        self.assertTrue(heading_format.widow_control)
        self.assertTrue(heading_format.page_break_before)
        body_format = repaired.paragraphs[1].paragraph_format
        self.assertTrue(body_format.keep_together)
        self.assertTrue(body_format.widow_control)

    def test_reference_learning_preserves_effective_pagination_properties(self) -> None:
        reference = self.work / "reference.docx"
        document = Document()
        heading = document.add_paragraph("1 结果", style="Heading 1")
        heading.paragraph_format.keep_with_next = True
        heading.paragraph_format.keep_together = True
        heading.paragraph_format.widow_control = True
        heading.paragraph_format.page_break_before = True
        document.save(reference)

        learned = learn_from_reference_docx(reference, "reference", "参考格式")

        rule = next(item for item in learned.paragraphs if item.id == "heading-1")
        self.assertTrue(rule.keep_with_next)
        self.assertTrue(rule.keep_together)
        self.assertTrue(rule.widow_control)
        self.assertTrue(rule.page_break_before)


if __name__ == "__main__":
    unittest.main()
