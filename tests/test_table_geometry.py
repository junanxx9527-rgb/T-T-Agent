from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from tt_agent.docx_utils import document_content_fingerprint, document_text
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule
from tt_agent.learner import learn_from_reference_docx
from tt_agent.rules import validate_rule_pack
from tt_agent.table_geometry import (
    TWIPS_PER_CM,
    cell_margin_cm,
    table_grid_widths_cm,
)
from tt_agent.template_preview import generate_template_preview


class TableGeometryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "table-geometry.docx"
        self.output = self.work / "table-geometry.fixed.docx"
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="table-geometry",
            name="表格几何规则",
            version="1.0.0",
            source={"status": "verified"},
            tables=[
                TableRule(
                    id="geometry",
                    label="表格几何",
                    kind="geometry",
                    table_width_cm=12,
                    column_widths_cm=[3, 4, 5],
                    cell_margin_top_cm=0.1,
                    cell_margin_bottom_cm=0.1,
                    cell_margin_left_cm=0.2,
                    cell_margin_right_cm=0.2,
                )
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_repairs_grid_cell_widths_and_margins_without_changing_content(self) -> None:
        document = Document()
        table = document.add_table(rows=3, cols=3)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "合并表头"
        table.cell(0, 2).text = "指标"
        for row_index in range(1, 3):
            for column_index in range(3):
                table.cell(row_index, column_index).text = f"R{row_index}C{column_index}"
        document.save(self.source)
        original = Document(self.source)
        original_text = document_text(original)
        original_fingerprint = document_content_fingerprint(original)

        before, after = DocxFormatEngine().fix(
            self.source,
            self.output,
            self.rules,
            categories={"table_geometry"},
        )

        self.assertGreater(before.issue_count, 0)
        self.assertEqual(0, after.issue_count)
        repaired = Document(self.output)
        table = repaired.tables[0]
        self.assertFalse(table.autofit)
        self.assertEqual(original_text, document_text(repaired))
        self.assertEqual(original_fingerprint, document_content_fingerprint(repaired))
        for actual, expected in zip(table_grid_widths_cm(table), [3, 4, 5]):
            self.assertAlmostEqual(expected, actual, places=2)
        merged_width = int(
            table._tbl.tr_lst[0].tc_lst[0].tcPr.tcW.get(qn("w:w"))
        )
        self.assertAlmostEqual(7, merged_width / TWIPS_PER_CM, places=2)
        for row in table.rows:
            for cell in row.cells:
                self.assertAlmostEqual(0.1, cell_margin_cm(table, cell, "top"), places=2)
                self.assertAlmostEqual(0.1, cell_margin_cm(table, cell, "bottom"), places=2)
                self.assertAlmostEqual(0.2, cell_margin_cm(table, cell, "left"), places=2)
                self.assertAlmostEqual(0.2, cell_margin_cm(table, cell, "right"), places=2)

    def test_total_width_only_preserves_existing_column_proportions(self) -> None:
        document = Document()
        table = document.add_table(rows=2, cols=3)
        grid = table._tbl.tblGrid.gridCol_lst
        for column, width in zip(grid, (1000, 2000, 3000)):
            column.set(qn("w:w"), str(width))
        document.save(self.source)
        rule = self.rules.tables[0]
        rule.column_widths_cm = []
        rule.table_width_cm = 12

        DocxFormatEngine().fix(
            self.source,
            self.output,
            self.rules,
            categories={"table_geometry"},
        )

        widths = table_grid_widths_cm(Document(self.output).tables[0])
        self.assertAlmostEqual(2, widths[0], places=2)
        self.assertAlmostEqual(4, widths[1], places=2)
        self.assertAlmostEqual(6, widths[2], places=2)

    def test_column_count_mismatch_is_manual_only(self) -> None:
        document = Document()
        document.add_table(rows=2, cols=2)
        document.save(self.source)

        before, after = DocxFormatEngine().fix(
            self.source,
            self.output,
            self.rules,
            categories={"table_geometry"},
        )

        mismatch = next(item for item in before.issues if item.code.endswith("column_count"))
        self.assertFalse(mismatch.autofix)
        self.assertTrue(any(item.code.endswith("column_count") for item in after.issues))
        self.assertEqual(2, len(table_grid_widths_cm(Document(self.output).tables[0])))

    def test_caption_rule_overrides_unscoped_geometry(self) -> None:
        document = Document()
        document.add_paragraph("表 1 普通表格")
        document.add_table(rows=2, cols=2)
        document.add_paragraph("表 2 特殊试验表")
        document.add_table(rows=2, cols=2)
        document.save(self.source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="caption-geometry",
            name="题注几何规则",
            version="1.0.0",
            tables=[
                TableRule(
                    id="all",
                    label="全部表格",
                    kind="geometry",
                    table_width_cm=10,
                ),
                TableRule(
                    id="special",
                    label="特殊表格",
                    kind="geometry",
                    caption_pattern="特殊试验表",
                    table_width_cm=14,
                ),
            ],
        )

        DocxFormatEngine().fix(
            self.source,
            self.output,
            rules,
            categories={"table_geometry"},
        )

        tables = Document(self.output).tables
        self.assertAlmostEqual(10, sum(table_grid_widths_cm(tables[0])), places=2)
        self.assertAlmostEqual(14, sum(table_grid_widths_cm(tables[1])), places=2)

    def test_template_preview_uses_declared_column_count(self) -> None:
        preview = self.work / "geometry-preview.docx"

        generate_template_preview(self.rules, preview)

        table = Document(preview).tables[0]
        self.assertEqual(3, len(table.columns))
        self.assertEqual(0, DocxFormatEngine().inspect(preview, self.rules).issue_count)

    def test_rule_validation_rejects_conflicting_geometry(self) -> None:
        self.rules.tables[0].table_width_cm = 13
        with self.assertRaisesRegex(ValueError, "sum of column widths"):
            validate_rule_pack(self.rules)
        self.rules.tables[0].table_width_cm = 12
        self.rules.tables[0].autofit = True
        with self.assertRaisesRegex(ValueError, "autofit=false"):
            validate_rule_pack(self.rules)

    def test_reference_learning_extracts_consistent_fixed_geometry(self) -> None:
        document = Document()
        for _ in range(2):
            document.add_table(rows=2, cols=3)
        document.save(self.source)
        reference = self.work / "reference.docx"
        DocxFormatEngine().fix(
            self.source,
            reference,
            self.rules,
            categories={"table_geometry"},
        )

        learned = learn_from_reference_docx(reference, "reference", "参考")

        geometry = next(item for item in learned.tables if item.kind == "geometry")
        self.assertFalse(geometry.autofit)
        self.assertAlmostEqual(12, geometry.table_width_cm, places=2)
        self.assertEqual(3, len(geometry.column_widths_cm))
        for actual, expected in zip(geometry.column_widths_cm, [3, 4, 5]):
            self.assertAlmostEqual(expected, actual, places=2)
        self.assertAlmostEqual(0.1, geometry.cell_margin_top_cm, places=2)
        self.assertAlmostEqual(0.2, geometry.cell_margin_left_cm, places=2)


if __name__ == "__main__":
    unittest.main()
