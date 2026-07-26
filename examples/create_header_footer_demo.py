from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from tt_agent.agent import AcademicFormatAgent
from tt_agent.engine import DocxFormatEngine
from tt_agent.models import FormatRulePack, SectionRule, SectionSelector
from tt_agent.pdf_export import export_pdf_with_word
from tt_agent.rules import save_rule_pack


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a section page-number demo")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "output" / "academic-header-footer-demo",
    )
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Demo output already exists: {output}")
    output.mkdir(parents=True)

    source = output / "header-footer-errors.docx"
    fixed = output / "header-footer-fixed.docx"
    source_pdf = output / "header-footer-errors.pdf"
    fixed_pdf = output / "header-footer-fixed.pdf"
    rules_path = output / "header-footer-rules.json"
    _create_document(source)
    rules = _rules()
    save_rule_pack(rules, rules_path)
    before, after = DocxFormatEngine().fix(
        source,
        fixed,
        rules,
        categories={"header_footer"},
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
        id="header-footer-demo",
        name="两节页码演示规则",
        version="1.0.0",
        source={"type": "demo", "status": "verified"},
        sections=[
            SectionRule(
                id="section-1",
                label="前置部分",
                selector=SectionSelector(section_numbers=[1]),
                header_distance_cm=1.5,
                footer_distance_cm=1.75,
                different_first_page=False,
                page_number_required=True,
                page_number_format="lowerRoman",
                page_number_start=1,
                page_number_position="footer_center",
            ),
            SectionRule(
                id="section-2",
                label="正文部分",
                selector=SectionSelector(section_numbers=[2]),
                header_distance_cm=1.2,
                footer_distance_cm=1.5,
                different_first_page=False,
                page_number_required=True,
                page_number_format="decimal",
                page_number_start=1,
                page_number_position="footer_right",
            ),
        ],
    )


def _create_document(path: Path) -> None:
    document = Document()
    first = document.sections[0]
    _configure_page(first)
    _page_content(document, "前置部分第一页", "错误版页码为连续阿拉伯数字且左对齐。")
    document.add_page_break()
    _page_content(document, "前置部分第二页", "修复后本节应显示小写罗马页码 ii。")
    _add_page_field(first.footer.paragraphs[0], WD_ALIGN_PARAGRAPH.LEFT)

    second = document.add_section(WD_SECTION.NEW_PAGE)
    _configure_page(second)
    second.footer.is_linked_to_previous = False
    _add_page_field(second.footer.paragraphs[0], WD_ALIGN_PARAGRAPH.LEFT)
    _page_content(document, "正文第一章", "修复后正文页码从 1 重新开始并位于页脚右侧。")
    document.add_page_break()
    _page_content(document, "正文第二页", "本页应显示阿拉伯页码 2。")
    document.save(path)


def _configure_page(section) -> None:
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(3)
    section.right_margin = Cm(2.5)
    section.header_distance = Cm(0.6)
    section.footer_distance = Cm(0.7)
    section.different_first_page_header_footer = False


def _page_content(document: Document, heading: str, body: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(80)
    run = paragraph.add_run(heading)
    run.bold = True
    run.font.size = Pt(20)
    detail = document.add_paragraph(body)
    detail.alignment = WD_ALIGN_PARAGRAPH.CENTER
    detail.paragraph_format.space_before = Pt(18)


def _add_page_field(paragraph, alignment) -> None:
    paragraph.alignment = alignment
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " PAGE ")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    field.append(run)
    paragraph._p.append(field)


if __name__ == "__main__":
    main()
