from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, TableRule
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an academic table-geometry demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-table-geometry-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "table-geometry-errors.docx"
    fixed = output / "table-geometry-fixed.docx"
    source_pdf = output / "table-geometry-errors.pdf"
    fixed_pdf = output / "table-geometry-fixed.pdf"
    rules_path = output / "table-geometry-rules.json"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"table_geometry"},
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
        id="table-geometry-demo",
        name="学术表格几何演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
        tables=[
            TableRule(
                id="geometry",
                label="表格几何格式",
                kind="geometry",
                table_width_cm=12,
                column_widths_cm=[3, 4, 5],
                cell_margin_top_cm=0.12,
                cell_margin_bottom_cm=0.12,
                cell_margin_left_cm=0.2,
                cell_margin_right_cm=0.2,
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
    title_run = title.add_run("学术表格宽度、列宽与内边距演示")
    title_run.bold = True
    title_run.font.size = Pt(18)
    document.add_paragraph(
        "错误版使用自动调整和三列等宽；修复版关闭自动调整，总宽度为 12 厘米，"
        "三列依次为 3、4、5 厘米，并统一单元格内边距。"
    )
    caption = document.add_paragraph("表 1 不同测量项目的空间分配")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    table = document.add_table(rows=4, cols=3)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    values = (
        ("编号", "测量项目", "结果与不确定度"),
        ("A-01", "屈服强度", "312.4 +/- 2.1 MPa"),
        ("A-02", "抗拉强度", "415.2 +/- 3.0 MPa"),
        ("A-03", "断后伸长率", "12.8 +/- 0.4 %"),
    )
    for row_index, row in enumerate(table.rows):
        row.height = Cm(1.05)
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        for cell_index, cell in enumerate(row.cells):
            cell.text = values[row_index][cell_index]
            for run in cell.paragraphs[0].runs:
                run.font.size = Pt(10.5)
                run.bold = row_index == 0
    document.add_paragraph(
        "表格后的正文用于确认列宽修复没有改变文字、行列、边框或后续内容位置。"
    )
    document.save(path)


if __name__ == "__main__":
    main()
