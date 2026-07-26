from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm

from tt_agent.docx_utils import document_content_fingerprint, document_text
from tt_agent.engine import DocxFormatEngine
from tt_agent.header_footer import detect_page_number_fields, page_number_format
from tt_agent.learner import learn_from_reference_docx
from tt_agent.models import FormatRulePack, SectionRule, SectionSelector


class HeaderFooterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="header-footer",
            name="页眉页脚",
            version="1.0.0",
            sections=[
                SectionRule(
                    id="all-sections",
                    label="全部节",
                    selector=SectionSelector(all_sections=True),
                    header_distance_cm=1.5,
                    footer_distance_cm=1.75,
                    different_first_page=True,
                    page_number_required=True,
                    page_number_format="lowerRoman",
                    page_number_start=3,
                    page_number_position="footer_center",
                )
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_repairs_section_settings_and_existing_page_field_alignment(self) -> None:
        source = self.work / "source.docx"
        fixed = self.work / "fixed.docx"
        document = Document()
        document.add_paragraph("论文正文保持不变。")
        section = document.sections[0]
        section.header_distance = Cm(0.7)
        section.footer_distance = Cm(0.8)
        section.different_first_page_header_footer = False
        page = section.footer.paragraphs[0]
        page.alignment = WD_ALIGN_PARAGRAPH.LEFT
        _add_page_field(page)
        document.save(source)
        original = Document(source)
        original_text = document_text(original)
        original_content = document_content_fingerprint(original)

        before, after = DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"header_footer"},
        )

        self.assertEqual(6, before.issue_count)
        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        section = repaired.sections[0]
        self.assertEqual(original_text, document_text(repaired))
        self.assertEqual(original_content, document_content_fingerprint(repaired))
        self.assertAlmostEqual(1.5, section.header_distance.cm, places=2)
        self.assertAlmostEqual(1.75, section.footer_distance.cm, places=2)
        self.assertTrue(section.different_first_page_header_footer)
        self.assertEqual(("lowerRoman", 3), page_number_format(section))
        fields = detect_page_number_fields(section)
        self.assertEqual(1, len(fields))
        self.assertEqual(WD_ALIGN_PARAGRAPH.CENTER, fields[0].paragraph.alignment)

    def test_missing_page_field_is_manual_and_never_inserted(self) -> None:
        source = self.work / "missing.docx"
        fixed = self.work / "missing-fixed.docx"
        document = Document()
        document.add_paragraph("没有页码字段。")
        document.save(source)

        before, after = DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"header_footer"},
        )

        missing = [issue for issue in before.issues if issue.code.endswith("page_number_missing")]
        self.assertEqual(1, len(missing))
        self.assertFalse(missing[0].autofix)
        self.assertEqual(1, after.issue_count)
        self.assertFalse(detect_page_number_fields(Document(fixed).sections[0]))

    def test_wrong_header_footer_container_is_not_moved(self) -> None:
        source = self.work / "wrong-container.docx"
        fixed = self.work / "wrong-container-fixed.docx"
        document = Document()
        document.add_paragraph("页码位于错误容器。")
        _add_page_field(document.sections[0].header.paragraphs[0])
        document.save(source)

        _, after = DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"header_footer"},
        )

        container_issue = next(
            issue for issue in after.issues if issue.code.endswith("page_number_container")
        )
        self.assertFalse(container_issue.autofix)
        fields = detect_page_number_fields(Document(fixed).sections[0])
        self.assertEqual(["header"], [field.container for field in fields])

    def test_specific_section_rule_overrides_all_sections_rule(self) -> None:
        source = self.work / "sections.docx"
        fixed = self.work / "sections-fixed.docx"
        document = Document()
        document.add_paragraph("第一节")
        _add_page_field(document.sections[0].footer.paragraphs[0])
        second = document.add_section(WD_SECTION.NEW_PAGE)
        second.footer.is_linked_to_previous = False
        _add_page_field(second.footer.paragraphs[0])
        document.add_paragraph("第二节")
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="section-overrides",
            name="节级页码",
            version="1.0.0",
            sections=[
                SectionRule(
                    id="all-sections",
                    label="全部节",
                    selector=SectionSelector(all_sections=True),
                    page_number_format="decimal",
                    page_number_position="footer_center",
                ),
                SectionRule(
                    id="section-2",
                    label="第二节",
                    selector=SectionSelector(section_numbers=[2]),
                    page_number_format="upperRoman",
                    page_number_start=1,
                    page_number_position="footer_right",
                ),
            ],
        )

        _, after = DocxFormatEngine().fix(
            source, fixed, rules, categories={"header_footer"}
        )

        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        self.assertEqual(("decimal", None), page_number_format(repaired.sections[0]))
        self.assertEqual(("upperRoman", 1), page_number_format(repaired.sections[1]))
        self.assertEqual(
            WD_ALIGN_PARAGRAPH.CENTER,
            detect_page_number_fields(repaired.sections[0])[0].paragraph.alignment,
        )
        self.assertEqual(
            WD_ALIGN_PARAGRAPH.RIGHT,
            detect_page_number_fields(repaired.sections[1])[0].paragraph.alignment,
        )

    def test_reference_learning_extracts_section_page_number_rules(self) -> None:
        reference = self.work / "reference.docx"
        document = Document()
        document.add_paragraph("参考文档")
        section = document.sections[0]
        section.header_distance = Cm(1.2)
        section.footer_distance = Cm(1.4)
        section.different_first_page_header_footer = True
        page = section.footer.paragraphs[0]
        page.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        _add_page_field(page)
        pg_num_type = OxmlElement("w:pgNumType")
        pg_num_type.set(qn("w:fmt"), "upperRoman")
        pg_num_type.set(qn("w:start"), "2")
        section._sectPr.append(pg_num_type)
        document.save(reference)

        learned = learn_from_reference_docx(reference, "reference", "参考")

        rule = learned.sections[0]
        self.assertEqual([1], rule.selector.section_numbers)
        self.assertAlmostEqual(1.2, rule.header_distance_cm, places=2)
        self.assertAlmostEqual(1.4, rule.footer_distance_cm, places=2)
        self.assertTrue(rule.different_first_page)
        self.assertTrue(rule.page_number_required)
        self.assertEqual("upperRoman", rule.page_number_format)
        self.assertEqual(2, rule.page_number_start)
        self.assertEqual("footer_right", rule.page_number_position)


def _add_page_field(paragraph) -> None:
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    field.append(run)
    paragraph._p.append(field)


if __name__ == "__main__":
    unittest.main()
