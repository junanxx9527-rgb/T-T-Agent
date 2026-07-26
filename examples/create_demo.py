"""Create local demo DOCX files for trying the MVP without private documents."""

from __future__ import annotations

import argparse
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


def create_reference(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(3.0)
    section.right_margin = Cm(2.5)

    title = document.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.line_spacing = 1.0
    title.paragraph_format.space_after = Pt(12)
    _add_run(title, "T-T Agent 格式引擎示例", 18, "黑体", bold=True)

    heading = document.add_paragraph(style="Heading 1")
    heading.alignment = WD_ALIGN_PARAGRAPH.LEFT
    heading.paragraph_format.line_spacing = 1.5
    heading.paragraph_format.space_before = Pt(12)
    heading.paragraph_format.space_after = Pt(6)
    _add_run(heading, "1 绪论", 16, "黑体", bold=True)

    body = document.add_paragraph(style="Normal")
    body.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    body.paragraph_format.line_spacing = 1.5
    _set_indent_chars(body, 2)
    _add_run(body, "这是用于提取格式规则的参考正文。", 12, "宋体")
    document.save(path)


def create_broken(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(18)
    section.page_height = Cm(24)
    section.top_margin = Cm(1)
    section.bottom_margin = Cm(1)
    section.left_margin = Cm(1)
    section.right_margin = Cm(1)

    title = document.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _add_run(title, "T-T Agent 格式引擎示例", 10, "宋体")

    heading = document.add_paragraph(style="Heading 1")
    _add_run(heading, "1 绪论", 10, "宋体")

    body = document.add_paragraph(style="Normal")
    body.alignment = WD_ALIGN_PARAGRAPH.LEFT
    body.paragraph_format.line_spacing = 1.0
    _add_run(body, "这是一段  带有格式错误的正文 ，用于演示检查和修复。", 10, "黑体")
    document.save(path)


def _add_run(paragraph, text: str, size: float, east_asia: str, bold: bool = False) -> None:
    run = paragraph.add_run(text)
    run.font.name = "Arial"
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = False
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), east_asia)


def _set_indent_chars(paragraph, value: float) -> None:
    ind = paragraph._p.get_or_add_pPr().get_or_add_ind()
    ind.set(qn("w:firstLineChars"), str(round(value * 100)))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/demo"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    create_reference(args.output_dir / "reference.docx")
    create_broken(args.output_dir / "paper-with-errors.docx")
    print(f"Demo documents written to {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
