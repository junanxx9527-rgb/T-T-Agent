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
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a cross-page table demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-table-pagination-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "table-pagination-errors.docx"
    fixed = output / "table-pagination-fixed.docx"
    pdf = output / "table-pagination-fixed.pdf"
    rules_path = output / "table-pagination-rules.json"
    requirements = output / "table-pagination-requirements.txt"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"table_pagination"},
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

    requirements.write_text(
        "表格跨页时重复前2行作为表头。\n"
        "表格各行不得跨页断行。\n"
        "表题与表格保持同页。\n",
        encoding="utf-8",
    )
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
    print(f"pages=verify-after-word-export")
    print(f"agent_state={session.state}")
    print("questions=" + ",".join(question.id for question in session.pending_questions))


def _rules() -> FormatRulePack:
    return FormatRulePack(
        schema_version="1.0",
        id="table-pagination-demo",
        name="表格跨页演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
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


def _create_document(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.4)
    section.bottom_margin = Cm(2.4)
    section.left_margin = Cm(2.6)
    section.right_margin = Cm(2.6)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(10)
    title_run = title.add_run("跨页表格与重复表头演示")
    title_run.bold = True
    title_run.font.size = Pt(18)
    document.add_paragraph(
        "下表包含两行表头和较长数据行，用于验证 Word 实际分页后的重复表头、"
        "行不拆分以及表题与表格同页。"
    )
    for index in range(17):
        paragraph = document.add_paragraph(f"分页前置内容 {index + 1:02d}：用于把表题推近页尾。")
        paragraph.paragraph_format.space_after = Pt(2)
        for run in paragraph.runs:
            run.font.size = Pt(10.5)

    caption = document.add_paragraph("表 1 多工况长周期试验记录")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.paragraph_format.space_before = Pt(8)
    caption.paragraph_format.space_after = Pt(4)
    caption.paragraph_format.keep_with_next = False

    table = document.add_table(rows=50, cols=4)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    table.cell(0, 0).merge(table.cell(0, 3)).text = "跨页重复表头 / REPEATED HEADER ROW 1"
    headings = ("序号", "工况", "测量值", "备注")
    for column, heading in enumerate(headings):
        table.cell(1, column).text = heading
    for row_index in range(2, 50):
        values = (
            str(row_index - 1),
            f"工况 {(row_index - 2) % 6 + 1}",
            f"{78.0 + row_index * 0.17:.2f}",
            (
                "该记录包含三行说明，用于验证较高表格行不会被拆到两页。\n"
                "第二行说明保持在同一表格行内。\n第三行说明结束。"
                if row_index in {15, 31}
                else "测量状态正常"
            ),
        )
        for column, value in enumerate(values):
            table.cell(row_index, column).text = value
    table.rows[5]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))

    for row_index, row in enumerate(table.rows):
        for cell in row.cells:
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            for paragraph in cell.paragraphs:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.paragraph_format.space_before = Pt(0)
                paragraph.paragraph_format.space_after = Pt(0)
                for run in paragraph.runs:
                    run.font.size = Pt(9.5)
                    run.bold = row_index < 2
    document.save(path)


if __name__ == "__main__":
    main()
