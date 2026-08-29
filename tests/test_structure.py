from __future__ import annotations

import base64
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Pt

from tt_agent.docx_utils import document_content_fingerprint, document_text
from tt_agent.cli import main
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, StructuralRule
from tt_agent.rules import save_rule_pack, validate_rule_pack


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class StructureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "structures.docx"
        self.output = self.work / "structures.fixed.docx"
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="structures",
            name="结构测试规则",
            version="1.0.0",
            structures=[
                StructuralRule(
                    id="figure-captions",
                    label="图题",
                    kind="figure_caption",
                    position="below",
                    numbering="continuous_arabic",
                ),
                StructuralRule(
                    id="table-captions",
                    label="表题",
                    kind="table_caption",
                    position="above",
                    numbering="continuous_arabic",
                ),
                StructuralRule(
                    id="equation-numbers",
                    label="公式编号",
                    kind="equation_number",
                    position="right",
                    numbering="continuous_arabic",
                ),
            ],
        )
        self._create_document(self.source)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_detects_and_repairs_only_existing_number_tokens(self) -> None:
        engine = DocxFormatEngine()
        before = engine.inspect(self.source, self.rules)
        numbering = [issue for issue in before.issues if issue.code.endswith(".numbering")]
        self.assertEqual(3, len(numbering))
        self.assertTrue(all(issue.autofix for issue in numbering))

        original = document_text(Document(self.source))
        engine.fix(
            self.source,
            self.output,
            self.rules,
            categories={"structure", "equation_layout"},
        )
        self.assertEqual(original, document_text(Document(self.output)))

        engine.fix(
            self.source,
            self.output,
            self.rules,
            categories={"structure", "equation_layout"},
            allow_structure_changes=True,
            allow_equation_layout_changes=True,
        )
        fixed = Document(self.output)
        fixed_text = document_text(fixed)
        self.assertIn("图 1 第一幅图", fixed_text)
        self.assertIn("表 1 测试数据", fixed_text)
        self.assertIn("(1)", fixed_text)
        self.assertEqual(0, engine.inspect(self.output, self.rules).issue_count)

    def test_reports_missing_or_misplaced_items_without_autofix(self) -> None:
        broken = self.work / "misplaced.docx"
        document = Document()
        self._add_picture(document)
        document.add_paragraph("")
        document.add_paragraph("图 1 错位图题")
        document.add_table(rows=1, cols=1)
        self._add_equation(document, None)
        document.save(broken)

        report = DocxFormatEngine().inspect(broken, self.rules)
        codes = {issue.code for issue in report.issues}
        self.assertIn("structure.figure_caption.position", codes)
        self.assertIn("structure.figure_caption.orphan", codes)
        self.assertIn("structure.table_caption.position", codes)
        self.assertIn("structure.equation_number.missing", codes)
        self.assertTrue(all(not issue.autofix for issue in report.issues))

    def test_rejects_unsupported_structure_contract(self) -> None:
        self.rules.structures[0].numbering = "roman"
        with self.assertRaisesRegex(ValueError, "Unsupported structural numbering"):
            validate_rule_pack(self.rules)

    def test_repairs_ieee_upper_roman_table_numbers(self) -> None:
        source = self.work / "roman-tables.docx"
        output = self.work / "roman-tables.fixed.docx"
        document = Document()
        document.add_paragraph("TABLE IV. First table")
        document.add_table(rows=1, cols=1)
        document.add_paragraph("TABLE ii. Second table")
        document.add_table(rows=1, cols=1)
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="ieee-tables",
            name="IEEE table numbering",
            version="1.0.0",
            structures=[
                StructuralRule(
                    id="table-captions",
                    label="Table captions",
                    kind="table_caption",
                    position="above",
                    numbering="continuous_roman_upper",
                )
            ],
        )
        engine = DocxFormatEngine()

        before = engine.inspect(source, rules)
        self.assertEqual(2, before.issue_count)
        self.assertTrue(all(issue.autofix for issue in before.issues))
        engine.fix(
            source,
            output,
            rules,
            categories={"structure"},
            allow_structure_changes=True,
        )

        fixed_text = document_text(Document(output))
        self.assertIn("TABLE I. First table", fixed_text)
        self.assertIn("TABLE II. Second table", fixed_text)
        self.assertEqual(0, engine.inspect(output, rules).issue_count)

    def test_repairs_chapter_scoped_figure_table_and_equation_numbers(self) -> None:
        source = self.work / "chapter-structures.docx"
        output = self.work / "chapter-structures.fixed.docx"
        document = Document()
        document.add_heading("1 绪论", level=1)
        self._add_picture(document)
        document.add_paragraph("图 1-9 第一章第一幅图")
        self._add_picture(document)
        document.add_paragraph("图 1-2 第一章第二幅图")
        document.add_paragraph("表 1-4 第一章数据")
        document.add_table(rows=1, cols=1)
        self._add_equation(document, "1.8")
        document.add_heading("第 2 章 方法", level=1)
        self._add_picture(document)
        document.add_paragraph("图 2-5 第二章第一幅图")
        document.add_paragraph("表 2-7 第二章数据")
        document.add_table(rows=1, cols=1)
        self._add_equation(document, "2.6")
        document.save(source)
        rules = self._chapter_rules()
        engine = DocxFormatEngine()

        before = engine.inspect(source, rules)
        self.assertEqual(8, before.issue_count)
        self.assertTrue(all(issue.autofix for issue in before.issues))
        engine.fix(
            source,
            output,
            rules,
            categories={"structure", "equation_layout"},
            allow_structure_changes=True,
            allow_equation_layout_changes=True,
        )

        fixed_text = document_text(Document(output))
        for expected in ("图 1-1", "图 1-2", "图 2-1", "表 1-1", "表 2-1", "(1.1)", "(2.1)"):
            self.assertIn(expected, fixed_text)
        self.assertEqual(0, engine.inspect(output, rules).issue_count)

    def test_chapter_numbering_without_heading_is_manual_only(self) -> None:
        source = self.work / "missing-chapter.docx"
        document = Document()
        self._add_picture(document)
        document.add_paragraph("图 9-1 无章标题图片")
        document.save(source)

        report = DocxFormatEngine().inspect(source, self._chapter_rules())

        self.assertEqual(
            ["structure.figure_caption.chapter_context"],
            [issue.code for issue in report.issues],
        )
        self.assertFalse(report.issues[0].autofix)

    def test_custom_chapter_heading_pattern_controls_context(self) -> None:
        source = self.work / "custom-chapter.docx"
        document = Document()
        document.add_paragraph("Chapter 03 Experimental Setup")
        self._add_picture(document)
        document.add_paragraph("图 3-1 自定义章标题图片")
        document.save(source)
        rules = self._chapter_rules()
        rules.structures = [rules.structures[0]]
        rules.structures[0].chapter_heading_pattern = r"^Chapter\s+(\d+)"

        report = DocxFormatEngine().inspect(source, rules)

        self.assertEqual(0, report.issue_count)

    def test_content_fingerprint_covers_formula_text_hidden_from_paragraph_text(self) -> None:
        document = Document()
        self._add_equation(document, 1)
        visible_text = document_text(document)
        before = document_content_fingerprint(document)

        math_text = document.element.body.xpath(".//m:t")[0]
        math_text.text = "z=9"

        self.assertEqual(visible_text, document_text(document))
        self.assertNotEqual(before, document_content_fingerprint(document))

    def test_content_fingerprint_ignores_tab_stops_but_keeps_inline_tabs(self) -> None:
        document = Document()
        paragraph = document.add_paragraph("目录项")
        before_tab_stop = document_content_fingerprint(document)

        paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(415.15))

        self.assertEqual(before_tab_stop, document_content_fingerprint(document))

        run = paragraph.add_run()
        run.add_tab()

        self.assertNotEqual(before_tab_stop, document_content_fingerprint(document))

    def test_cli_requires_dedicated_structure_switch(self) -> None:
        rules_path = self.work / "rules.json"
        report_path = self.work / "report.json"
        save_rule_pack(self.rules, rules_path)

        exit_code = main(
            [
                "fix",
                str(self.source),
                "--rules",
                str(rules_path),
                "--output",
                str(self.output),
                "--report",
                str(report_path),
                "--fix-structure-numbering",
                "--fix-equation-layout",
            ]
        )

        self.assertEqual(0, exit_code)
        self.assertIn("图 1 第一幅图", document_text(Document(self.output)))

    @classmethod
    def _create_document(cls, path: Path) -> None:
        document = Document()
        cls._add_picture(document)
        document.add_paragraph("图 3 第一幅图")
        cls._add_picture(document)
        document.add_paragraph("图 2 第二幅图")
        document.add_paragraph("表 2 测试数据")
        document.add_table(rows=2, cols=2)
        cls._add_equation(document, 4)
        document.save(path)

    @staticmethod
    def _add_picture(document: Document) -> None:
        paragraph = document.add_paragraph()
        paragraph.add_run().add_picture(BytesIO(PNG_1X1))

    @staticmethod
    def _add_equation(document: Document, number: int | str | None) -> None:
        paragraph = document.add_paragraph()
        math = OxmlElement("m:oMath")
        math_run = OxmlElement("m:r")
        math_text = OxmlElement("m:t")
        math_text.text = "x=1"
        math_run.append(math_text)
        math.append(math_run)
        paragraph._p.append(math)
        if number is not None:
            paragraph.add_run(f" ({number})")

    @staticmethod
    def _chapter_rules() -> FormatRulePack:
        return FormatRulePack(
            schema_version="1.0",
            id="chapter-structures",
            name="按章编号规则",
            version="1.0.0",
            structures=[
                StructuralRule(
                    id="chapter-figures",
                    label="图题",
                    kind="figure_caption",
                    position="below",
                    numbering="chapter_hyphen",
                ),
                StructuralRule(
                    id="chapter-tables",
                    label="表题",
                    kind="table_caption",
                    position="above",
                    numbering="chapter_hyphen",
                ),
                StructuralRule(
                    id="chapter-equations",
                    label="公式编号",
                    kind="equation_number",
                    position="right",
                    numbering="chapter_decimal",
                ),
            ],
        )


if __name__ == "__main__":
    unittest.main()
