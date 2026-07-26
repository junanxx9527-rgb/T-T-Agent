from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a precise three-line-table demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-three-line-table-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "three-line-table-errors.docx"
    fixed = output / "three-line-table-fixed.docx"
    pdf = output / "three-line-table-fixed.pdf"
    rules_path = output / "three-line-table-rules.json"
    requirements = output / "requirements-needs-clarification.txt"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"table"},
    )
    export_pdf_with_word(fixed, pdf)
    (output / "audit.json").write_text(
        json.dumps(
            {"before": before.to_dict(), "after": after.to_dict()},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    requirements.write_text("论文中的数据表均采用三线表。\n", encoding="utf-8")
    session = AcademicFormatAgent().start(
        source,
        output / "agent-project",
        requirements_path=requirements,
        memory_dir=output / "local-rule-memory",
    )
    print(f"source={source}")
    print(f"fixed={fixed}")
    print(f"pdf={pdf}")
    print(f"issues={before.issue_count}->{after.issue_count}")
    print(f"agent_state={session.state}")
    print(
        "numeric_questions="
        + str(sum(question.kind == "number" for question in session.pending_questions))
    )


def _rules() -> FormatRulePack:
    return FormatRulePack(
        schema_version="1.0",
        id="three-line-table-demo",
        name="三线表演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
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


def _create_document(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.4)
    section.bottom_margin = Cm(2.4)
    section.left_margin = Cm(2.8)
    section.right_margin = Cm(2.8)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(18)
    run = title.add_run("三线表精确修复演示")
    run.bold = True
    run.font.size = Pt(18)
    intro = document.add_paragraph(
        "源文档故意使用全网格边框。修复后仅保留顶线、表头分隔线和底线，"
        "表格文本及行列结构保持不变。"
    )
    intro.paragraph_format.space_after = Pt(14)

    _add_table(
        document,
        "表 1 试验组性能统计",
        ("试验组", "样本量", "均值", "标准差"),
        (("A 组", "36", "82.4", "3.1"), ("B 组", "36", "85.7", "2.8"), ("C 组", "36", "84.1", "2.9")),
        widths=(4.4, 3.0, 3.0, 3.0),
    )
    document.add_paragraph().paragraph_format.space_after = Pt(4)
    _add_table(
        document,
        "表 2 不同工况下的响应结果",
        ("工况", "温度 / ℃", "响应时间 / ms"),
        (("低负载", "25", "18.6"), ("额定负载", "45", "22.3"), ("高负载", "65", "29.8")),
        widths=(5.4, 4.0, 4.0),
    )
    document.save(path)


def _add_table(
    document: Document,
    caption: str,
    headers: tuple[str, ...],
    rows: tuple[tuple[str, ...], ...],
    *,
    widths: tuple[float, ...],
) -> None:
    caption_paragraph = document.add_paragraph(caption)
    caption_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption_paragraph.paragraph_format.space_before = Pt(10)
    caption_paragraph.paragraph_format.space_after = Pt(5)
    table = document.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for column_index, width in enumerate(widths):
        for cell in table.columns[column_index].cells:
            cell.width = Cm(width)
    for row_index, values in enumerate((headers, *rows)):
        for column_index, value in enumerate(values):
            cell = table.cell(row_index, column_index)
            cell.text = value
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            _set_cell_margins(cell, top=90, start=100, bottom=90, end=100)
            for paragraph in cell.paragraphs:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                for run in paragraph.runs:
                    run.font.size = Pt(10.5)
                    run.bold = row_index == 0


def _set_cell_margins(cell, **values: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for side, value in values.items():
        element = tc_mar.find(qn(f"w:{side}"))
        if element is None:
            element = OxmlElement(f"w:{side}")
            tc_mar.append(element)
        element.set(qn("w:w"), str(value))
        element.set(qn("w:type"), "dxa")


if __name__ == "__main__":
    main()
