from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.section import WD_SECTION
from docx.enum.text import (
    WD_ALIGN_PARAGRAPH,
    WD_BREAK,
    WD_TAB_ALIGNMENT,
    WD_TAB_LEADER,
)
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from tt_agent.docx_utils import document_text
from tt_agent.cli import main as cli_main
from tt_agent.engine import DocxFormatEngine
from tt_agent.learner import learn_from_reference_docx
from tt_agent.models import CharacterRule, FormatRulePack, PageRule, ParagraphRule, ParagraphSelector
from tt_agent.rules import load_rule_pack, save_rule_pack


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "examples" / "rules" / "basic-thesis.json"


class EngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_inspect_fix_and_reinspect_preserves_text(self) -> None:
        source = self.work / "broken.docx"
        fixed = self.work / "fixed.docx"
        self._create_broken_document(source)
        rules = load_rule_pack(RULES)
        original_text = document_text(Document(source))

        before, after = DocxFormatEngine().fix(source, fixed, rules)

        self.assertGreater(before.issue_count, 10)
        issue_codes = {issue.code for issue in before.issues}
        self.assertIn("page.page_width", issue_codes)
        self.assertIn("run.font_color_hex", issue_codes)
        self.assertIn("paragraph.paragraph_borders", issue_codes)
        self.assertEqual(2, after.issue_count)
        self.assertTrue(all(issue.category == "character" for issue in after.issues))
        self.assertEqual(original_text, document_text(Document(fixed)))
        self.assertTrue(fixed.exists())

    def test_character_repairs_require_explicit_opt_in(self) -> None:
        source = self.work / "broken.docx"
        fixed = self.work / "fixed.docx"
        self._create_broken_document(source)
        rules = load_rule_pack(RULES)

        _, after = DocxFormatEngine().fix(
            source, fixed, rules, allow_text_changes=True
        )

        self.assertEqual(0, after.issue_count)
        self.assertIn("这是 一段存在格式问题的正文，用于测试。", document_text(Document(fixed)))

    def test_single_appendix_plain_numbering_requires_explicit_text_changes(self) -> None:
        source = self.work / "appendix.docx"
        fixed = self.work / "appendix.fixed.docx"
        document = Document()
        document.add_paragraph("附录 A 调研日志", style="Heading 1")
        document.add_paragraph("A.1  调研日志摘要", style="Heading 2")
        document.add_paragraph("A.2  截图与观察记录", style="Heading 2")
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="single-appendix",
            name="单一附录",
            version="1.0.0",
            characters=[
                CharacterRule(
                    id="single-appendix-plain-numbering",
                    label="单一附录不使用字母编号",
                    kind="single_appendix_plain_numbering",
                )
            ],
        )

        before = DocxFormatEngine().inspect(source, rules)
        self.assertEqual(3, before.issue_count)
        self.assertTrue(all(issue.category == "character" for issue in before.issues))

        _, after = DocxFormatEngine().fix(
            source, fixed, rules, allow_text_changes=True
        )

        self.assertEqual(0, after.issue_count)
        self.assertEqual(
            ["附录 调研日志", "1  调研日志摘要", "2  截图与观察记录"],
            [paragraph.text for paragraph in Document(fixed).paragraphs],
        )

    def test_refuses_to_overwrite_source(self) -> None:
        source = self.work / "paper.docx"
        self._create_broken_document(source)
        with self.assertRaises(ValueError):
            DocxFormatEngine().fix(source, source, load_rule_pack(RULES))

    def test_disables_automatic_field_update_on_open(self) -> None:
        source = self.work / "field-update.docx"
        fixed = self.work / "field-update.fixed.docx"
        document = Document()
        node = __import__("docx.oxml", fromlist=["OxmlElement"]).OxmlElement("w:updateFields")
        node.set(qn("w:val"), "true")
        document.settings._element.append(node)
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="field-update",
            name="Field update",
            version="1.0",
            page=PageRule(update_fields_on_open=False),
        )

        before, after = DocxFormatEngine().fix(source, fixed, rules)

        self.assertIn("page.update_fields_on_open", {issue.code for issue in before.issues})
        self.assertEqual(0, after.issue_count)
        reopened = Document(fixed)
        updated = reopened.settings._element.find(qn("w:updateFields"))
        self.assertEqual("false", updated.get(qn("w:val")))

    def test_run_color_resolves_paragraph_style_after_default_character_style(self) -> None:
        source = self.work / "styled-color.docx"
        fixed = self.work / "styled-color.fixed.docx"
        document = Document()
        document.styles["Heading 1"].font.color.rgb = RGBColor(47, 84, 150)
        document.add_paragraph("1 标题", style="Heading 1")
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="black-heading",
            name="黑色标题",
            version="1.0",
            paragraphs=[
                ParagraphRule(
                    id="heading",
                    label="标题",
                    selector=ParagraphSelector(style_names=["Heading 1"]),
                    font_color_hex="000000",
                )
            ],
        )

        before, after = DocxFormatEngine().fix(source, fixed, rules)

        self.assertEqual(["run.font_color_hex"], [issue.code for issue in before.issues])
        self.assertEqual(0, after.issue_count)
        self.assertEqual(
            RGBColor(0, 0, 0),
            Document(fixed).paragraphs[0].runs[0].font.color.rgb,
        )

    def test_repairs_exact_point_line_spacing_and_first_line_indent(self) -> None:
        source = self.work / "exact-paragraph.docx"
        fixed = self.work / "exact-paragraph.fixed.docx"
        document = Document()
        paragraph = document.add_paragraph("Exact paragraph", style="Normal")
        paragraph.paragraph_format.line_spacing = Pt(10)
        paragraph.paragraph_format.first_line_indent = Pt(4)
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="exact-paragraph",
            name="Exact paragraph",
            version="1.0",
            paragraphs=[
                ParagraphRule(
                    id="body",
                    label="Body",
                    selector=ParagraphSelector(style_names=["Normal"]),
                    line_spacing_pt=13.5,
                    first_line_indent_pt=12.0,
                )
            ],
        )

        before, after = DocxFormatEngine().fix(source, fixed, rules)

        self.assertEqual(
            {"paragraph.line_spacing_pt", "paragraph.first_line_indent_pt"},
            {issue.code for issue in before.issues},
        )
        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed).paragraphs[0].paragraph_format
        self.assertAlmostEqual(13.5, repaired.line_spacing.pt, places=1)
        self.assertAlmostEqual(12.0, repaired.first_line_indent.pt, places=1)

    def test_repairs_left_indent_and_detects_number_separator_spaces(self) -> None:
        source = self.work / "toc-spacing.docx"
        fixed = self.work / "toc-spacing.fixed.docx"
        document = Document()
        if "toc 2" not in {style.name for style in document.styles}:
            document.styles.add_style("toc 2", WD_STYLE_TYPE.PARAGRAPH)
        paragraph = document.add_paragraph("1.1 标题\t1", style="toc 2")
        paragraph.paragraph_format.left_indent = Pt(0)
        paragraph.paragraph_format.tab_stops.add_tab_stop(
            Pt(450), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.SPACES
        )
        paragraph.style._element.get_or_add_pPr().get_or_add_ind().set(
            qn("w:leftChars"), "400"
        )
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="toc-spacing",
            name="TOC spacing",
            version="1.0",
            paragraphs=[
                ParagraphRule(
                    id="toc-2",
                    label="TOC level 2",
                    selector=ParagraphSelector(style_names=["toc 2"]),
                    left_indent_pt=12.0,
                    right_tab_stop_pt=415.15,
                    right_tab_leader="dots",
                    number_separator_spaces=2,
                    sync_style_layout=True,
                )
            ],
        )

        before, after = DocxFormatEngine().fix(source, fixed, rules)

        self.assertEqual(
            {
                "paragraph.left_indent_pt",
                "paragraph.left_indent_chars_conflict",
                "paragraph.right_tab_stop_pt",
                "paragraph.right_tab_leader",
                "paragraph.number_separator_spaces",
            },
            {issue.code for issue in before.issues},
        )
        self.assertEqual(
            ["paragraph.number_separator_spaces"],
            [issue.code for issue in after.issues],
        )
        self.assertFalse(after.issues[0].autofix)
        self.assertAlmostEqual(
            12.0,
            Document(fixed).paragraphs[0].paragraph_format.left_indent.pt,
            places=1,
        )
        self.assertAlmostEqual(
            12.0,
            Document(fixed).styles["toc 2"].paragraph_format.left_indent.pt,
            places=1,
        )
        repaired_document = Document(fixed)
        self.assertIsNone(
            repaired_document.styles["toc 2"]._element.pPr.ind.get(
                qn("w:leftChars")
            )
        )
        repaired_tab = next(
            tab
            for tab in repaired_document.paragraphs[0].paragraph_format.tab_stops
            if tab.alignment == WD_TAB_ALIGNMENT.RIGHT
        )
        self.assertAlmostEqual(415.15, repaired_tab.position.pt, places=1)
        self.assertEqual(WD_TAB_LEADER.DOTS, repaired_tab.leader)

    def test_required_double_number_separator_is_not_reported_as_repeated_spaces(self) -> None:
        source = self.work / "required-double-space.docx"
        document = Document()
        document.add_paragraph("1.1  标题", style="Heading 2")
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="required-double-space",
            name="Required double space",
            version="1.0",
            paragraphs=[
                ParagraphRule(
                    id="heading-2",
                    label="Heading 2",
                    selector=ParagraphSelector(style_names=["Heading 2"]),
                    number_separator_spaces=2,
                )
            ],
            characters=[
                CharacterRule(
                    id="repeated-spaces",
                    label="Repeated spaces",
                    kind="repeated_spaces",
                )
            ],
        )

        report = DocxFormatEngine().inspect(source, rules)

        self.assertEqual(0, report.issue_count)

    def test_learn_and_reload_rule_pack(self) -> None:
        reference = self.work / "reference.docx"
        output = self.work / "learned.json"
        self._create_reference_document(reference)

        learned = learn_from_reference_docx(reference, "reference", "Reference")
        save_rule_pack(learned, output)
        reloaded = load_rule_pack(output)

        self.assertEqual("reference", reloaded.id)
        self.assertGreaterEqual(len(reloaded.paragraphs), 3)
        self.assertEqual("reference_docx", reloaded.source["type"])
        json.loads(output.read_text(encoding="utf-8"))

    def test_reference_learning_keeps_cover_and_body_rules_in_their_sections(self) -> None:
        reference = self.work / "sectioned-reference.docx"
        source = self.work / "sectioned-source.docx"
        fixed = self.work / "sectioned-fixed.docx"

        template = Document()
        cover = template.add_paragraph("课程设计报告", style="Normal")
        cover.runs[0].font.size = Pt(18)
        template.sections[0].left_margin = Cm(3.2)
        body_section = template.add_section(WD_SECTION.NEW_PAGE)
        body_section.left_margin = Cm(2.5)
        body = template.add_paragraph("正文内容", style="Normal")
        body.runs[0].font.size = Pt(12)
        template.save(reference)

        paper = Document(reference)
        paper.paragraphs[0].runs[0].font.size = Pt(10)
        paper.paragraphs[-1].runs[0].font.size = Pt(10)
        paper.sections[0].left_margin = Cm(1.0)
        paper.sections[1].left_margin = Cm(1.0)
        paper.save(source)

        rules = learn_from_reference_docx(reference, "sectioned", "Sectioned")
        self.assertEqual([1], rules.paragraphs[0].selector.section_numbers)
        self.assertEqual([2], rules.paragraphs[1].selector.section_numbers)

        _, after = DocxFormatEngine().fix(source, fixed, rules)

        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        self.assertAlmostEqual(18.0, repaired.paragraphs[0].runs[0].font.size.pt, places=1)
        self.assertAlmostEqual(12.0, repaired.paragraphs[-1].runs[0].font.size.pt, places=1)
        self.assertAlmostEqual(3.2, repaired.sections[0].left_margin.cm, places=1)
        self.assertAlmostEqual(2.5, repaired.sections[1].left_margin.cm, places=1)

    def test_reference_learning_separates_cover_and_body_inside_one_section(self) -> None:
        reference = self.work / "single-section-course-template.docx"
        source = self.work / "single-section-course-source.docx"
        fixed = self.work / "single-section-course-fixed.docx"

        template = Document()
        cover = template.add_paragraph("《人工智能市场调研》课程设计报告", style="Normal")
        cover.runs[0].font.size = Pt(18)
        boundary = template.add_paragraph()
        boundary.add_run().add_break(WD_BREAK.PAGE)
        heading = template.add_paragraph("1 调研背景", style="Normal")
        heading.runs[0].font.size = Pt(12)
        template.save(reference)

        paper = Document(reference)
        paper.paragraphs[0].runs[0].font.size = Pt(9)
        paper.paragraphs[-1].runs[0].font.size = Pt(9)
        paper.save(source)

        rules = learn_from_reference_docx(reference, "single-section", "Single section")
        region_sets = {tuple(rule.selector.region_names) for rule in rules.paragraphs}
        self.assertIn(("cover",), region_sets)
        self.assertIn(("body",), region_sets)

        _, after = DocxFormatEngine().fix(source, fixed, rules)

        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        self.assertAlmostEqual(18.0, repaired.paragraphs[0].runs[0].font.size.pt, places=1)
        self.assertAlmostEqual(12.0, repaired.paragraphs[-1].runs[0].font.size.pt, places=1)

    def test_cli_inspect_and_fix_flow(self) -> None:
        source = self.work / "broken.docx"
        fixed = self.work / "fixed.docx"
        inspect_report = self.work / "inspect.json"
        fix_report = self.work / "fix.json"
        self._create_broken_document(source)

        inspect_code = cli_main(
            ["inspect", str(source), "--rules", str(RULES), "--report", str(inspect_report)]
        )
        fix_code = cli_main(
            [
                "fix",
                str(source),
                "--rules",
                str(RULES),
                "--output",
                str(fixed),
                "--report",
                str(fix_report),
                "--fix-characters",
            ]
        )

        self.assertEqual(1, inspect_code)
        self.assertEqual(0, fix_code)
        self.assertTrue(fixed.exists())
        self.assertGreater(json.loads(inspect_report.read_text(encoding="utf-8"))["summary"]["issue_count"], 0)
        self.assertEqual(0, json.loads(fix_report.read_text(encoding="utf-8"))["after"]["summary"]["issue_count"])

    @staticmethod
    def _ensure_styles(document: Document) -> None:
        names = {style.name for style in document.styles}
        if "Title" not in names:
            document.styles.add_style("Title", WD_STYLE_TYPE.PARAGRAPH)
        if "Heading 1" not in names:
            document.styles.add_style("Heading 1", WD_STYLE_TYPE.PARAGRAPH)

    def _create_broken_document(self, path: Path) -> None:
        document = Document()
        self._ensure_styles(document)
        section = document.sections[0]
        section.page_width = Cm(18)
        section.page_height = Cm(24)
        section.top_margin = Cm(1)
        section.bottom_margin = Cm(1)
        section.left_margin = Cm(1)
        section.right_margin = Cm(1)

        title = document.add_paragraph(style="Title")
        title.alignment = WD_ALIGN_PARAGRAPH.LEFT
        title.paragraph_format.line_spacing = 2.0
        title_run = title.add_run("测试论文")
        title_run.font.size = Pt(10)
        title_run.font.color.rgb = RGBColor(255, 0, 0)

        heading = document.add_paragraph(style="Heading 1")
        heading.add_run("1 绪论").font.size = Pt(10)

        body = document.add_paragraph(style="Normal")
        body.alignment = WD_ALIGN_PARAGRAPH.LEFT
        body.paragraph_format.line_spacing = 1.0
        body.add_run("这是  一段存在格式问题的正文 ，用于测试。")
        document.save(path)

    def _create_reference_document(self, path: Path) -> None:
        document = Document()
        self._ensure_styles(document)
        section = document.sections[0]
        section.page_width = Cm(21)
        section.page_height = Cm(29.7)
        section.top_margin = Cm(2.54)
        section.bottom_margin = Cm(2.54)
        section.left_margin = Cm(3)
        section.right_margin = Cm(2.5)
        for style, text, size, east_asia in (
            ("Title", "参考论文", 18, "黑体"),
            ("Heading 1", "1 绪论", 16, "黑体"),
            ("Normal", "这是正文。", 12, "宋体"),
        ):
            paragraph = document.add_paragraph(style=style)
            run = paragraph.add_run(text)
            run.font.name = "Times New Roman"
            run.font.size = Pt(size)
            run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), east_asia)
        document.save(path)


if __name__ == "__main__":
    unittest.main()
