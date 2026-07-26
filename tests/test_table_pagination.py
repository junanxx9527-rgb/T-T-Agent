from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from tt_agent.docx_utils import document_content_fingerprint, document_text
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule


class TablePaginationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="table-pagination",
            name="表格跨页",
            version="1.0.0",
            tables=[
                TableRule(
                    id="pagination",
                    label="表格跨页规则",
                    kind="pagination",
                    header_rows=2,
                    repeat_header=True,
                    allow_row_break_across_pages=False,
                    keep_caption_with_table=True,
                )
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_repairs_repeat_headers_row_splitting_and_caption_pagination(self) -> None:
        source = self.work / "source.docx"
        fixed = self.work / "fixed.docx"
        document = Document()
        caption = document.add_paragraph("表 1 跨页数据")
        table = document.add_table(rows=5, cols=2)
        for row_index, row in enumerate(table.rows):
            for column_index, cell in enumerate(row.cells):
                cell.text = f"R{row_index + 1}C{column_index + 1}"
        wrong_header = OxmlElement("w:tblHeader")
        table.rows[3]._tr.get_or_add_trPr().append(wrong_header)
        document.save(source)
        original = Document(source)
        original_text = document_text(original)
        original_content = document_content_fingerprint(original)

        before, after = DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"table_pagination"},
        )

        self.assertEqual(3, before.issue_count)
        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        self.assertEqual(original_text, document_text(repaired))
        self.assertEqual(original_content, document_content_fingerprint(repaired))
        repeated = [
            row._tr.trPr.find(qn("w:tblHeader")) is not None
            for row in repaired.tables[0].rows
        ]
        self.assertEqual([True, True, False, False, False], repeated)
        self.assertTrue(
            all(
                row._tr.trPr.find(qn("w:cantSplit")) is not None
                for row in repaired.tables[0].rows
            )
        )
        self.assertIsNotNone(repaired.paragraphs[0]._p.pPr.find(qn("w:keepNext")))

    def test_false_rules_remove_existing_properties(self) -> None:
        source = self.work / "remove-source.docx"
        fixed = self.work / "remove-fixed.docx"
        document = Document()
        document.add_paragraph("表 2 可分页数据")
        table = document.add_table(rows=2, cols=1)
        for row in table.rows:
            tr_pr = row._tr.get_or_add_trPr()
            tr_pr.append(OxmlElement("w:tblHeader"))
            tr_pr.append(OxmlElement("w:cantSplit"))
        document.paragraphs[0]._p.get_or_add_pPr().append(OxmlElement("w:keepNext"))
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="allow-pagination",
            name="允许分页",
            version="1.0.0",
            tables=[
                TableRule(
                    id="pagination",
                    label="允许分页",
                    kind="pagination",
                    repeat_header=False,
                    allow_row_break_across_pages=True,
                    keep_caption_with_table=False,
                )
            ],
        )

        _, after = DocxFormatEngine().fix(
            source, fixed, rules, categories={"table_pagination"}
        )

        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        for row in repaired.tables[0].rows:
            self.assertIsNone(row._tr.trPr.find(qn("w:tblHeader")))
            self.assertIsNone(row._tr.trPr.find(qn("w:cantSplit")))
        self.assertIsNone(repaired.paragraphs[0]._p.pPr.find(qn("w:keepNext")))

    def test_repeat_header_without_count_is_manual_only(self) -> None:
        source = self.work / "missing-count.docx"
        document = Document()
        document.add_table(rows=2, cols=1)
        document.save(source)
        rules = FormatRulePack(
            schema_version="1.0",
            id="missing-count",
            name="缺少表头行数",
            version="1.0.0",
            tables=[
                TableRule(
                    id="pagination",
                    label="跨页重复表头",
                    kind="pagination",
                    repeat_header=True,
                )
            ],
        )

        report = DocxFormatEngine().inspect(source, rules)

        self.assertEqual(1, report.issue_count)
        self.assertEqual("table.pagination.header_rows.unspecified", report.issues[0].code)
        self.assertFalse(report.issues[0].autofix)


if __name__ == "__main__":
    unittest.main()
