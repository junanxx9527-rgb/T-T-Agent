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
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, StructuralRule
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an equation-layout DOCX demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-equation-layout-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "equation-layout-errors.docx"
    fixed = output / "equation-layout-fixed.docx"
    pdf = output / "equation-layout-fixed.pdf"
    rules_path = output / "equation-layout-rules.json"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"equation_layout", "structure"},
        allow_equation_layout_changes=True,
        allow_structure_changes=True,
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
    print("permissions=" + ",".join(question.id for question in session.pending_questions))


def _rules() -> FormatRulePack:
    return FormatRulePack(
        schema_version="1.0",
        id="equation-layout-demo",
        name="公式居中与编号右对齐演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
        structures=[
            StructuralRule(
                id="equation-numbers",
                label="公式编号",
                kind="equation_number",
                position="right",
                numbering="continuous_arabic",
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
    section.right_margin = Cm(2)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(16)
    run = title.add_run("公式居中与编号右对齐演示")
    run.bold = True
    run.font.size = Pt(18)
    intro = document.add_paragraph(
        "源文档中的公式使用不定数量的空格并设置了错误编号。修复后，公式以当前节正文区"
        "中心为基准，编号与正文区右边界对齐，公式和编号字符保持不变。"
    )
    intro.paragraph_format.line_spacing = 1.5
    intro.paragraph_format.space_after = Pt(12)

    document.add_paragraph("线性模型可写为：")
    _add_plain_equation(document, "y = ax + b", "      (4)")
    document.add_paragraph("归一化比值定义为：")
    _add_fraction_equation(document, "a + b", "c + d", "   (9)")
    document.add_paragraph("能量关系为：")
    _add_plain_equation(document, "E = mc²", "           (2)")
    document.save(path)


def _add_plain_equation(document: Document, formula: str, number: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph.paragraph_format.space_before = Pt(6)
    paragraph.paragraph_format.space_after = Pt(10)
    math = OxmlElement("m:oMath")
    math_run = OxmlElement("m:r")
    math_text = OxmlElement("m:t")
    math_text.text = formula
    math_run.append(math_text)
    math.append(math_run)
    paragraph._p.append(math)
    paragraph.add_run(number)


def _add_fraction_equation(
    document: Document,
    numerator: str,
    denominator: str,
    number: str,
) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph.paragraph_format.space_before = Pt(6)
    paragraph.paragraph_format.space_after = Pt(10)
    math = OxmlElement("m:oMath")
    fraction = OxmlElement("m:f")
    fraction.append(_math_part("m:num", numerator))
    fraction.append(_math_part("m:den", denominator))
    math.append(fraction)
    paragraph._p.append(math)
    paragraph.add_run(number)


def _math_part(tag: str, text: str):
    part = OxmlElement(tag)
    run = OxmlElement("m:r")
    value = OxmlElement("m:t")
    value.text = text
    run.append(value)
    part.append(run)
    return part


if __name__ == "__main__":
    main()
