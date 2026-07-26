from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from tt_agent.docx_utils import document_content_fingerprint, document_text
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule


class ThreeLineTableTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="three-line",
            name="三线表",
            version="1.0.0",
            source={"status": "verified"},
            tables=[
                TableRule(
                    id="three-line",
                    label="三线表",
                    kind="three_line",
                    header_rows=1,
                    top_border_pt=1.5,
                    header_bottom_border_pt=0.75,
                    bottom_border_pt=1.5,
                )
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_repairs_grid_table_without_changing_content_or_merges(self) -> None:
        source = self.work / "grid.docx"
        fixed = self.work / "fixed.docx"
        document = Document()
        table = document.add_table(rows=3, cols=3)
        table.style = "Table Grid"
        table.cell(0, 0).merge(table.cell(0, 1)).text = "合并表头"
        table.cell(0, 2).text = "指标"
        table.cell(1, 0).text = "A"
        table.cell(1, 1).text = "1"
        table.cell(1, 2).text = "2"
        table.cell(2, 0).text = "B"
        table.cell(2, 1).text = "3"
        table.cell(2, 2).text = "4"
        document.save(source)
        before_document = Document(source)
        original_text = document_text(before_document)
        original_content = document_content_fingerprint(before_document)

        before, after = DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"table"},
        )

        self.assertGreater(before.issue_count, 0)
        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        self.assertEqual(original_text, document_text(repaired))
        self.assertEqual(original_content, document_content_fingerprint(repaired))
        self.assertIsNotNone(repaired.tables[0].cell(0, 0)._tc.tcPr.find(qn("w:gridSpan")))
        borders = repaired.tables[0]._tbl.tblPr.find(qn("w:tblBorders"))
        self.assertEqual("12", borders.find(qn("w:top")).get(qn("w:sz")))
        self.assertEqual("12", borders.find(qn("w:bottom")).get(qn("w:sz")))
        self.assertEqual("nil", borders.find(qn("w:insideV")).get(qn("w:val")))
        header_border = (
            repaired.tables[0]
            .cell(0, 0)
            ._tc.tcPr.find(qn("w:tcBorders"))
            .find(qn("w:bottom"))
        )
        self.assertEqual("6", header_border.get(qn("w:sz")))

    def test_missing_precise_widths_are_manual_only(self) -> None:
        source = self.work / "table.docx"
        document = Document()
        document.add_table(rows=2, cols=2)
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="incomplete-three-line",
            name="三线表待确认",
            version="1.0.0",
            tables=[TableRule(id="three-line", label="三线表", kind="three_line")],
        )

        report = DocxFormatEngine().inspect(source, rules)

        missing = [issue for issue in report.issues if issue.code.endswith(".unspecified")]
        self.assertEqual(4, len(missing))
        self.assertTrue(all(not issue.autofix for issue in missing))


if __name__ == "__main__":
    unittest.main()
