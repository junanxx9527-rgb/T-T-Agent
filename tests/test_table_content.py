from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from tt_agent.docx_utils import (
    document_content_fingerprint,
    document_text,
    effective_font_name,
)
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule
from tt_agent.rules import validate_rule_pack
from tt_agent.template_preview import generate_template_preview


class TableContentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "table-content.docx"
        self.output = self.work / "table-content.fixed.docx"
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="table-content",
            name="表格内容格式",
            version="1.0.0",
            source={"status": "verified"},
            tables=[
                TableRule(
                    id="content",
                    label="表格内容",
                    kind="content",
                    header_rows=1,
                    table_alignment="center",
                    cell_vertical_alignment="center",
                    font_ascii="Times New Roman",
                    font_east_asia="宋体",
                    font_size_pt=10.5,
                    header_alignment="center",
                    body_alignment="left",
                    header_bold=True,
                    body_bold=False,
                )
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_repairs_table_content_without_changing_text_or_merges(self) -> None:
        document = Document()
        table = document.add_table(rows=3, cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.cell(0, 0).merge(table.cell(0, 1)).text = "指标 / Metric"
        table.cell(1, 0).text = "样本 A"
        table.cell(1, 1).text = "12.4"
        table.cell(2, 0).text = "样本 B"
        table.cell(2, 1).text = "13.1"
        for row in table.rows:
            for cell in row.cells:
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
                for paragraph in cell.paragraphs:
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    for run in paragraph.runs:
                        run.font.name = "Arial"
                        run.font.size = Pt(12)
                        run.bold = False
        document.save(self.source)
        original = Document(self.source)
        original_text = document_text(original)
        original_fingerprint = document_content_fingerprint(original)

        before, after = DocxFormatEngine().fix(
            self.source,
            self.output,
            self.rules,
            categories={"table_content"},
        )

        self.assertGreater(before.issue_count, 0)
        self.assertEqual(0, after.issue_count)
        repaired = Document(self.output)
        table = repaired.tables[0]
        self.assertEqual(WD_TABLE_ALIGNMENT.CENTER, table.alignment)
        self.assertEqual(original_text, document_text(repaired))
        self.assertEqual(original_fingerprint, document_content_fingerprint(repaired))
        self.assertEqual(1, len(table.rows[0].cells[0]._tc.xpath("./w:tcPr/w:gridSpan")))
        for row_index, row in enumerate(table.rows):
            for cell in row.cells:
                self.assertEqual(WD_CELL_VERTICAL_ALIGNMENT.CENTER, cell.vertical_alignment)
                paragraph = cell.paragraphs[0]
                expected_alignment = (
                    WD_ALIGN_PARAGRAPH.CENTER if row_index == 0 else WD_ALIGN_PARAGRAPH.LEFT
                )
                self.assertEqual(expected_alignment, paragraph.alignment)
                for run in paragraph.runs:
                    if not run.text.strip():
                        continue
                    self.assertEqual("Times New Roman", effective_font_name(run))
                    self.assertEqual("宋体", effective_font_name(run, east_asia=True))
                    self.assertAlmostEqual(10.5, run.font.size.pt, places=1)
                    self.assertEqual(row_index == 0, run.bold)

    def test_merged_header_is_inspected_once_per_real_cell(self) -> None:
        document = Document()
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "合并表头"
        table.cell(1, 0).text = "A"
        table.cell(1, 1).text = "B"
        document.save(self.source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="vertical",
            name="垂直对齐",
            version="1.0.0",
            tables=[
                TableRule(
                    id="content",
                    label="内容",
                    kind="content",
                    cell_vertical_alignment="center",
                )
            ],
        )

        report = DocxFormatEngine().inspect(self.source, rules)

        issues = [
            item for item in report.issues if item.code.endswith("cell_vertical_alignment")
        ]
        self.assertEqual(3, len(issues))
        self.assertEqual({(0, 0), (1, 0), (1, 1)}, {(i.row_index, i.cell_index) for i in issues})

    def test_missing_header_count_is_manual_but_global_fields_still_fix(self) -> None:
        document = Document()
        document.add_table(rows=2, cols=2).cell(0, 0).text = "表头"
        document.save(self.source)
        rule = self.rules.tables[0]
        rule.header_rows = None
        rule.header_alignment = "center"
        rule.body_alignment = None

        before, after = DocxFormatEngine().fix(
            self.source,
            self.output,
            self.rules,
            categories={"table_content"},
        )

        manual = [item for item in before.issues if not item.autofix]
        self.assertEqual(1, len(manual))
        self.assertEqual("table_content.header_rows.unspecified", manual[0].code)
        self.assertEqual(1, len([item for item in after.issues if not item.autofix]))
        repaired_run = Document(self.output).tables[0].cell(0, 0).paragraphs[0].runs[0]
        self.assertEqual("宋体", effective_font_name(repaired_run, east_asia=True))
        self.assertAlmostEqual(10.5, repaired_run.font.size.pt, places=1)

    def test_rule_validation_rejects_invalid_content_fields(self) -> None:
        self.rules.tables[0].cell_vertical_alignment = "middle"
        with self.assertRaisesRegex(ValueError, "vertical alignment"):
            validate_rule_pack(self.rules)
        self.rules.tables[0].cell_vertical_alignment = "center"
        self.rules.tables[0].font_size_pt = 10.3
        with self.assertRaisesRegex(ValueError, "font_size_pt"):
            validate_rule_pack(self.rules)

    def test_reference_learning_extracts_only_consistent_global_table_fields(self) -> None:
        document = Document()
        for _ in range(2):
            table = document.add_table(rows=2, cols=2)
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            for row in table.rows:
                for cell in row.cells:
                    cell.text = "样本"
                    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                    paragraph = cell.paragraphs[0]
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    run = paragraph.runs[0]
                    run.font.name = "Times New Roman"
                    run.font.size = Pt(10.5)
                    run.bold = False
        document.save(self.source)

        from tt_agent.learner import learn_from_reference_docx

        learned = learn_from_reference_docx(self.source, "reference", "参考")

        content = next(item for item in learned.tables if item.kind == "content")
        self.assertEqual("center", content.table_alignment)
        self.assertEqual("center", content.cell_vertical_alignment)
        self.assertEqual("center", content.paragraph_alignment)
        self.assertEqual("Times New Roman", content.font_ascii)
        self.assertEqual(10.5, content.font_size_pt)
        self.assertFalse(content.bold)
        self.assertIsNone(content.header_rows)

    def test_template_preview_applies_table_content_rule(self) -> None:
        preview = self.work / "table-preview.docx"

        generate_template_preview(self.rules, preview)

        document = Document(preview)
        self.assertEqual(1, len(document.tables))
        table = document.tables[0]
        self.assertEqual(WD_TABLE_ALIGNMENT.CENTER, table.alignment)
        header = table.cell(0, 0)
        body = table.cell(1, 0)
        self.assertEqual(WD_CELL_VERTICAL_ALIGNMENT.CENTER, header.vertical_alignment)
        self.assertEqual(WD_ALIGN_PARAGRAPH.CENTER, header.paragraphs[0].alignment)
        self.assertEqual(WD_ALIGN_PARAGRAPH.LEFT, body.paragraphs[0].alignment)
        self.assertTrue(header.paragraphs[0].runs[0].bold)
        self.assertFalse(body.paragraphs[0].runs[0].bold)


if __name__ == "__main__":
    unittest.main()
