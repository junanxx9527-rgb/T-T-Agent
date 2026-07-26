from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.enum.table import (
    WD_CELL_VERTICAL_ALIGNMENT,
    WD_ROW_HEIGHT_RULE,
    WD_TABLE_ALIGNMENT,
)
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an academic table-content demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-table-content-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "table-content-errors.docx"
    fixed = output / "table-content-fixed.docx"
    source_pdf = output / "table-content-errors.pdf"
    fixed_pdf = output / "table-content-fixed.pdf"
    rules_path = output / "table-content-rules.json"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"table_content"},
    )
    export_pdf_with_word(source, source_pdf)
    export_pdf_with_word(fixed, fixed_pdf)
    (output / "audit.json").write_text(
        json.dumps(
            {"before": before.to_dict(), "after": after.to_dict()},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    session = AcademicFormatAgent().start(
        source,
        output / "agent-project",
        rules_path=rules_path,
        memory_dir=output / "local-rule-memory",
    )
    print(f"source={source}")
    print(f"fixed={fixed}")
    print(f"source_pdf={source_pdf}")
    print(f"fixed_pdf={fixed_pdf}")
    print(f"issues={before.issue_count}->{after.issue_count}")
    print(f"agent_state={session.state}")
    print("questions=" + ",".join(question.id for question in session.pending_questions))


def _rules() -> FormatRulePack:
    return FormatRulePack(
        schema_version="1.0",
        id="table-content-demo",
        name="学术表格内容格式演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
        tables=[
            TableRule(
                id="content",
                label="表格内容格式",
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


def _create_document(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(3)
    section.right_margin = Cm(2.5)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title.add_run("学术表格内容格式演示")
    title_run.bold = True
    title_run.font.size = Pt(18)
    document.add_paragraph(
        "错误版表格整体左对齐，文字统一右对齐并位于单元格顶端；修复版应整体居中，"
        "表头居中加粗，表体左对齐且不加粗。"
    )
    caption = document.add_paragraph("表 1 材料力学性能 / Mechanical properties")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    table = document.add_table(rows=4, cols=3)
    table.style = "Table Grid"
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    values = (
        ("材料 / Material", "强度 / MPa", "伸长率 / %"),
        ("铝合金 A", "312.4", "12.8"),
        ("铝合金 B", "328.7", "11.6"),
        ("复合材料 C", "415.2", "8.9"),
    )
    for row_index, row in enumerate(table.rows):
        row.height = Cm(1.15)
        row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
        for cell_index, cell in enumerate(row.cells):
            cell.width = Cm(4)
            cell.text = values[row_index][cell_index]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            for run in paragraph.runs:
                run.font.name = "Arial"
                run.font.size = Pt(12)
                run.bold = row_index != 0
    document.add_paragraph(
        "表格后的正文用于确认修复没有改变单元格文字、行列结构、合并关系或后续版面。"
    )
    document.save(path)


if __name__ == "__main__":
    main()
