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
from docx.shared import Inches, Pt
from PIL import Image, ImageDraw

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, StructuralRule
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a chapter-numbering DOCX demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-chapter-numbering-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    assets = output / "assets"
    assets.mkdir(parents=True)
    charts = [assets / "chapter-1.png", assets / "chapter-2.png"]
    _draw_chart(charts[0], (34, 113, 165), rising=True)
    _draw_chart(charts[1], (45, 135, 86), rising=False)

    source = output / "chapter-numbering-errors.docx"
    fixed = output / "chapter-numbering-fixed.docx"
    pdf = output / "chapter-numbering-fixed.pdf"
    rules_path = output / "chapter-numbering-rules.json"
    _create_document(source, charts)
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
    print(f"pdf={pdf}")
    print(f"issues={before.issue_count}->{after.issue_count}")
    print(f"agent_state={session.state}")


def _rules() -> FormatRulePack:
    return FormatRulePack(
        schema_version="1.0",
        id="chapter-numbering-demo",
        name="按章编号演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
        structures=[
            StructuralRule(
                id="chapter-figures",
                label="图题",
                kind="figure_caption",
                position="below",
                numbering="chapter_hyphen",
            ),
            StructuralRule(
                id="chapter-tables",
                label="表题",
                kind="table_caption",
                position="above",
                numbering="chapter_hyphen",
            ),
            StructuralRule(
                id="chapter-equations",
                label="公式编号",
                kind="equation_number",
                position="right",
                numbering="chapter_decimal",
            ),
        ],
    )


def _create_document(path: Path, charts: list[Path]) -> None:
    document = Document()
    title = document.add_paragraph("按章编号检查演示")
    title.style = "Title"
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph(
        "本文档包含两个章节，并故意设置错误的图、表和公式章内编号。"
    )
    for chapter, chart in enumerate(charts, start=1):
        if chapter > 1:
            document.add_page_break()
        document.add_heading(f"{chapter} 第{chapter}章实验", level=1)
        image_paragraph = document.add_paragraph()
        image_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        image_paragraph.add_run().add_picture(str(chart), width=Inches(4.8))
        caption = document.add_paragraph(f"图 {chapter}-{8 + chapter} 第{chapter}章响应趋势")
        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER

        table_caption = document.add_paragraph(f"表 {chapter}-{4 + chapter} 第{chapter}章统计摘要")
        table_caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
        table = document.add_table(rows=3, cols=3)
        table.style = "Table Grid"
        for cell, value in zip(table.rows[0].cells, ("条件", "样本量", "均值")):
            cell.text = value
        for row, values in zip(
            table.rows[1:],
            ((f"方案 {chapter}A", "20", f"{7 + chapter}.35"), (f"方案 {chapter}B", "20", f"{6 + chapter}.12")),
        ):
            for cell, value in zip(row.cells, values):
                cell.text = value

        equation = document.add_paragraph()
        equation.alignment = WD_ALIGN_PARAGRAPH.CENTER
        equation.paragraph_format.space_before = Pt(8)
        equation.paragraph_format.space_after = Pt(6)
        math = OxmlElement("m:oMath")
        math_run = OxmlElement("m:r")
        math_text = OxmlElement("m:t")
        math_text.text = f"R_{chapter} = a_{chapter}x + b_{chapter}"
        math_run.append(math_text)
        math.append(math_run)
        equation._p.append(math)
        equation.add_run(f"    ({chapter}.{6 + chapter})")
    document.save(path)


def _draw_chart(path: Path, color: tuple[int, int, int], *, rising: bool) -> None:
    image = Image.new("RGB", (960, 380), "white")
    draw = ImageDraw.Draw(image)
    for x in range(100, 901, 100):
        draw.line((x, 45, x, 320), fill=(225, 229, 233), width=2)
    for y in range(50, 321, 54):
        draw.line((100, y, 900, y), fill=(225, 229, 233), width=2)
    draw.line((100, 320, 900, 320), fill=(55, 62, 68), width=4)
    draw.line((100, 45, 100, 320), fill=(55, 62, 68), width=4)
    points = []
    for index in range(8):
        x = 125 + index * 105
        y = 285 - index * 27 if rising else 85 + index * 27
        points.append((x, y))
    draw.line(points, fill=color, width=8)
    for x, y in points:
        draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill=color)
    image.save(path)


if __name__ == "__main__":
    main()
