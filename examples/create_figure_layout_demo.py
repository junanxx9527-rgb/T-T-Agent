from __future__ import annotations

import argparse
import json
import sys
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FigureRule, FigureSelector, FormatRulePack
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack
from tt_agent.template_preview import _sample_png


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an academic figure layout demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-figure-layout-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "figure-layout-errors.docx"
    fixed = output / "figure-layout-fixed.docx"
    source_pdf = output / "figure-layout-errors.pdf"
    fixed_pdf = output / "figure-layout-fixed.pdf"
    rules_path = output / "figure-layout-rules.json"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"figure_layout"},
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
        id="figure-layout-demo",
        name="学术图片尺寸与对齐演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
        figures=[
            FigureRule(
                id="all-figures",
                label="全部图片",
                selector=FigureSelector(all_figures=True),
                width_cm=12,
                alignment="center",
                preserve_aspect_ratio=True,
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
    title_run = title.add_run("学术图片尺寸与对齐演示")
    title_run.bold = True
    title_run.font.size = Pt(18)
    document.add_paragraph(
        "错误版图片宽 16 厘米且左对齐；修复版应在不改变纵横比和图片内容的前提下，"
        "统一为 12 厘米并居中。"
    )
    figure = document.add_paragraph()
    figure.alignment = WD_ALIGN_PARAGRAPH.LEFT
    figure.add_run().add_picture(BytesIO(_sample_png()), width=Cm(16))
    caption = document.add_paragraph("图 1 试验区域示意图")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph(
        "图片后的正文用于观察图片与页边距、题注及后续内容之间的实际版面关系。"
    )
    document.save(path)


if __name__ == "__main__":
    main()
