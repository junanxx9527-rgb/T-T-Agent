from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.shared import Cm, Inches, Pt
from PIL import Image, ImageDraw

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, StructuralRule
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an academic structure demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-structure-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    assets = output / "assets"
    assets.mkdir(parents=True)

    chart_a = assets / "experiment-a.png"
    chart_b = assets / "experiment-b.png"
    _draw_chart(chart_a, (36, 113, 163), rising=True)
    _draw_chart(chart_b, (180, 65, 70), rising=False)

    source = output / "academic-structure-errors.docx"
    fixed = output / "academic-structure-fixed.docx"
    pdf = output / "academic-structure-fixed.pdf"
    rules_path = output / "academic-structure-rules.json"
    report_path = output / "audit.json"
    _create_document(source, chart_a, chart_b)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"structure", "equation_layout"},
        allow_structure_changes=True,
        allow_equation_layout_changes=True,
    )
    export_pdf_with_word(fixed, pdf)
    report_path.write_text(
        json.dumps(
            {"before": before.to_dict(), "after": after.to_dict()},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    agent_project = output / "agent-project"
    session = AcademicFormatAgent().start(
        source,
        agent_project,
        rules_path=rules_path,
        memory_dir=output / "local-rule-memory",
    )
    print(f"source={source}")
    print(f"fixed={fixed}")
    print(f"pdf={pdf}")
    print(f"issues={before.issue_count}->{after.issue_count}")
    print(f"agent_state={session.state}")


def _rules() -> FormatRulePack:
    return FormatRulePack(
        schema_version="1.0",
        id="academic-structure-demo",
        name="学术结构演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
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


def _create_document(path: Path, chart_a: Path, chart_b: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    title = document.add_paragraph("学术结构检查演示")
    title.style = "Title"
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph(
        "本文档故意设置错误的图、表和公式编号，用于验证 T-T Agent 的结构检查与保守修复。"
    )

    for image, caption in (
        (chart_a, "图 3 实验组响应趋势"),
        (chart_b, "图 2 对照组响应趋势"),
    ):
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run().add_picture(str(image), width=Inches(4.8))
        caption_paragraph = document.add_paragraph(caption)
        caption_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    table_caption = document.add_paragraph("表 5 实验统计摘要")
    table_caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    table = document.add_table(rows=3, cols=3)
    table.style = "Table Grid"
    for cell, value in zip(
        table.rows[0].cells,
        ("组别", "样本量", "均值"),
    ):
        cell.text = value
    for row, values in zip(table.rows[1:], (("实验组", "24", "8.62"), ("对照组", "24", "6.17"))):
        for cell, value in zip(row.cells, values):
            cell.text = value

    equation = document.add_paragraph()
    equation.alignment = WD_ALIGN_PARAGRAPH.CENTER
    equation.paragraph_format.space_before = Pt(8)
    equation.paragraph_format.space_after = Pt(6)
    math = OxmlElement("m:oMath")
    math_run = OxmlElement("m:r")
    math_text = OxmlElement("m:t")
    math_text.text = "y = ax + b"
    math_run.append(math_text)
    math.append(math_run)
    equation._p.append(math)
    equation.add_run("    (7)")
    document.save(path)


def _draw_chart(path: Path, color: tuple[int, int, int], *, rising: bool) -> None:
    image = Image.new("RGB", (960, 420), "white")
    draw = ImageDraw.Draw(image)
    for x in range(100, 901, 100):
        draw.line((x, 50, x, 350), fill=(225, 229, 233), width=2)
    for y in range(50, 351, 60):
        draw.line((100, y, 900, y), fill=(225, 229, 233), width=2)
    draw.line((100, 350, 900, 350), fill=(55, 62, 68), width=4)
    draw.line((100, 50, 100, 350), fill=(55, 62, 68), width=4)
    points = []
    for index in range(8):
        x = 120 + index * 105
        y = 315 - index * 32 if rising else 105 + index * 28
        points.append((x, y))
    draw.line(points, fill=color, width=8)
    for x, y in points:
        draw.ellipse((x - 10, y - 10, x + 10, y + 10), fill=color)
    image.save(path)


if __name__ == "__main__":
    main()
