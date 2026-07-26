from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from tt_agent.docx_utils import document_text
from tt_agent.cli import main as cli_main
from tt_agent.engine import DocxFormatEngine
from tt_agent.learner import learn_from_reference_docx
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

    def test_refuses_to_overwrite_source(self) -> None:
        source = self.work / "paper.docx"
        self._create_broken_document(source)
        with self.assertRaises(ValueError):
            DocxFormatEngine().fix(source, source, load_rule_pack(RULES))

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
