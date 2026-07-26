from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, StructuralRule


class EquationLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.rules = FormatRulePack(
            schema_version="1.0",
            id="equation-layout",
            name="公式布局",
            version="1.0.0",
            source={"status": "verified"},
            structures=[
                StructuralRule(
                    id="equation-numbers",
                    label="公式编号",
                    kind="equation_number",
                    position="right",
                )
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_centers_inline_omml_and_right_aligns_number_with_tabs(self) -> None:
        source = self.work / "equation.docx"
        fixed = self.work / "equation.fixed.docx"
        document = Document()
        paragraph = self._add_inline_equation(document, "E = mc^2", "    (1)")
        paragraph.runs[-1].bold = True
        document.save(source)

        before, after = DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"equation_layout"},
            allow_equation_layout_changes=True,
        )

        self.assertEqual(
            ["equation_layout.center_right"],
            [issue.code for issue in before.issues],
        )
        self.assertEqual(0, after.issue_count)
        repaired = Document(fixed)
        equation = repaired.paragraphs[0]
        self.assertEqual("\t\t(1)", equation.text)
        self.assertEqual("E = mc^2", equation._p.xpath(".//m:t")[0].text)
        self.assertTrue(next(run for run in equation.runs if "(1)" in run.text).bold)
        tabs = equation._p.pPr.tabs.findall(qn("w:tab"))
        self.assertEqual(
            [("center", "4320"), ("right", "8640")],
            [(tab.get(qn("w:val")), tab.get(qn("w:pos"))) for tab in tabs],
        )
        tabs[0].set(qn("w:leader"), "dot")
        drifted = self.work / "equation.drifted.docx"
        repaired.save(drifted)
        self.assertEqual(
            ["equation_layout.center_right"],
            [
                issue.code
                for issue in DocxFormatEngine().inspect(drifted, self.rules).issues
                if issue.category == "equation_layout"
            ],
        )

    def test_layout_change_requires_explicit_permission(self) -> None:
        source = self.work / "equation.docx"
        output = self.work / "equation.unchanged.docx"
        document = Document()
        self._add_inline_equation(document, "a+b=c", "  (2)")
        document.save(source)

        _, after = DocxFormatEngine().fix(
            source,
            output,
            self.rules,
            categories={"equation_layout"},
        )

        self.assertEqual(1, after.issue_count)
        self.assertEqual("  (2)", Document(output).paragraphs[0].text)

    def test_block_omathpara_is_reported_without_autofix(self) -> None:
        source = self.work / "block-equation.docx"
        document = Document()
        paragraph = document.add_paragraph()
        math_para = OxmlElement("m:oMathPara")
        math = OxmlElement("m:oMath")
        math_run = OxmlElement("m:r")
        math_text = OxmlElement("m:t")
        math_text.text = "x = 1"
        math_run.append(math_text)
        math.append(math_run)
        math_para.append(math)
        paragraph._p.append(math_para)
        paragraph.add_run(" (1)")
        document.save(source)

        report = DocxFormatEngine().inspect(source, self.rules)

        issue = next(item for item in report.issues if item.category == "equation_layout")
        self.assertEqual("equation_layout.unsupported", issue.code)
        self.assertEqual("block_omathpara", issue.actual)
        self.assertFalse(issue.autofix)

    def test_uses_each_section_text_width(self) -> None:
        from docx.enum.section import WD_SECTION
        from docx.shared import Cm

        source = self.work / "sections.docx"
        fixed = self.work / "sections.fixed.docx"
        document = Document()
        self._add_inline_equation(document, "x = 1", " (1)")
        section = document.add_section(WD_SECTION.NEW_PAGE)
        section.page_width = Cm(21)
        section.left_margin = Cm(3)
        section.right_margin = Cm(2)
        self._add_inline_equation(document, "x = 2", " (2)")
        document.save(source)

        DocxFormatEngine().fix(
            source,
            fixed,
            self.rules,
            categories={"equation_layout"},
            allow_equation_layout_changes=True,
        )

        repaired = Document(fixed)
        positions = [
            [int(tab.get(qn("w:pos"))) for tab in paragraph._p.pPr.tabs.findall(qn("w:tab"))]
            for paragraph in repaired.paragraphs
            if paragraph._p.xpath(".//m:oMath")
        ]
        self.assertEqual([4320, 8640], positions[0])
        self.assertEqual([4536, 9071], positions[1])

    @staticmethod
    def _add_inline_equation(document: Document, formula: str, number: str):
        paragraph = document.add_paragraph()
        math = OxmlElement("m:oMath")
        math_run = OxmlElement("m:r")
        math_text = OxmlElement("m:t")
        math_text.text = formula
        math_run.append(math_text)
        math.append(math_run)
        paragraph._p.append(math)
        paragraph.add_run(number)
        return paragraph


if __name__ == "__main__":
    unittest.main()
