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
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, ParagraphRule, ParagraphSelector
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a paragraph pagination demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-paragraph-pagination-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "paragraph-pagination-errors.docx"
    fixed = output / "paragraph-pagination-fixed.docx"
    source_pdf = output / "paragraph-pagination-errors.pdf"
    fixed_pdf = output / "paragraph-pagination-fixed.pdf"
    rules_path = output / "paragraph-pagination-rules.json"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"paragraph"},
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
        id="paragraph-pagination-demo",
        name="段落分页演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
        paragraphs=[
            ParagraphRule(
                id="heading-1",
                label="一级标题",
                selector=ParagraphSelector(style_names=["Heading 1"]),
                keep_with_next=True,
                keep_together=True,
                widow_control=True,
                page_break_before=True,
            ),
            ParagraphRule(
                id="heading-2",
                label="二级标题",
                selector=ParagraphSelector(style_names=["Heading 2"]),
                keep_with_next=True,
                keep_together=True,
                widow_control=True,
                page_break_before=False,
            ),
            ParagraphRule(
                id="body",
                label="正文",
                selector=ParagraphSelector(style_names=["Normal"]),
                keep_together=True,
                widow_control=True,
            ),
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
    section.right_margin = Cm(2.6)

    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(12)
    run = title.add_run("段落分页控制演示")
    run.bold = True
    run.font.size = Pt(18)
    document.add_paragraph(
        "本页是章节前置内容。修复后，一级标题会从下一页开始；后续二级标题不会孤悬在页底。"
    )
    for index in range(9):
        _body(document, f"章节前置段落 {index + 1:02d}：用于观察段前分页对实际版面的影响。")

    heading_1 = document.add_paragraph("1 试验方法", style="Heading 1")
    _set_bad_pagination(heading_1, page_break_before=False)
    for index in range(18):
        _body(document, f"方法说明 {index + 1:02d}：试验条件、设备参数和操作步骤均按既定流程记录。")

    heading_2 = document.add_paragraph("1.1 临界工况说明", style="Heading 2")
    _set_bad_pagination(heading_2, page_break_before=True)
    long_body = _body(
        document,
        "这是必须与二级标题保持在一起的长段落。\n"
        "第一行描述临界工况的判定边界。\n"
        "第二行记录采样频率和持续时间。\n"
        "第三行说明异常值排除原则。\n"
        "第四行给出复核过程和最终结论。",
    )
    long_body.paragraph_format.keep_together = False
    long_body.paragraph_format.widow_control = False
    document.save(path)


def _body(document: Document, text: str):
    paragraph = document.add_paragraph(text, style="Normal")
    paragraph.paragraph_format.line_spacing = 1.25
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.paragraph_format.keep_together = False
    paragraph.paragraph_format.widow_control = False
    for run in paragraph.runs:
        run.font.size = Pt(10.5)
    return paragraph


def _set_bad_pagination(paragraph, *, page_break_before: bool) -> None:
    paragraph.paragraph_format.keep_with_next = False
    paragraph.paragraph_format.keep_together = False
    paragraph.paragraph_format.widow_control = False
    paragraph.paragraph_format.page_break_before = page_break_before


if __name__ == "__main__":
    main()
