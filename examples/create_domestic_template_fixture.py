"""Build deterministic, non-private format fixtures for domestic template profiles."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt

from tt_agent.models import FormatRulePack
from tt_agent.rules import load_rule_pack
from tt_agent.template_catalog import TemplateCatalog


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _rules(template_id: str) -> FormatRulePack:
    catalog = TemplateCatalog()
    return load_rule_pack(catalog.rule_pack_path(template_id))


def _create_document(
    path: Path,
    template_id: str,
    fixture_variant: str = "errors",
) -> None:
    builders = {
        ("hep-fcs-word-2025", "errors"): _create_fcs,
        ("jeit-submission-2026", "errors"): _create_jeit,
        ("sjtu-graduate-thesis-2025", "errors"): _create_sjtu,
        ("ustc-undergraduate-thesis-2025", "errors"): _create_ustc,
        ("hep-fcs-word-2025", "clean"): _create_fcs_clean,
        ("jeit-submission-2026", "clean"): _create_jeit_clean,
        ("sjtu-graduate-thesis-2025", "clean"): _create_sjtu_clean,
        ("ustc-undergraduate-thesis-2025", "clean"): _create_ustc_clean,
    }
    try:
        builder = builders[(template_id, fixture_variant)]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported domestic fixture: {template_id}/{fixture_variant}"
        ) from exc
    builder(path)


def _create_fcs(path: Path) -> None:
    document = Document()
    document.add_paragraph("Synthetic topic: local academic format verification", style="Title")
    _add_figure(document)
    document.add_paragraph("Figure 4 Deterministic response", style="Caption")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Coverage"
    table.cell(1, 1).text = "fixture"
    _add_equation(document, "(7)")
    document.save(path)


def _create_jeit(path: Path) -> None:
    document = Document()
    body = document.add_paragraph(style="Body Text")
    body.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _add_bad_run(body, "这是不涉及真实研究内容的格式回归样稿。")
    _add_figure(document)
    document.add_paragraph("图 4 确定性响应", style="Caption")
    document.add_paragraph("表 5 格式回归结果", style="Caption")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "指标"
    table.cell(0, 1).text = "结果"
    table.cell(1, 0).text = "覆盖"
    table.cell(1, 1).text = "样稿"
    document.save(path)


def _create_sjtu(path: Path) -> None:
    document = Document()
    _set_bad_page(document)
    _add_bad_heading(document, "Heading 1", "第1章 格式回归", page_break=False)
    _add_bad_heading(document, "Heading 2", "1.1 测试方法")
    _add_bad_heading(document, "Heading 3", "1.1.1 测试步骤")
    _add_figure(document)
    document.add_paragraph("图 1 格式回归图", style="Caption")
    document.add_paragraph("表 1 格式回归表", style="Caption")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "值"
    table.cell(1, 0).text = "样稿"
    table.cell(1, 1).text = "1"
    _add_equation(document, "(1)")
    document.save(path)


def _create_ustc(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(18.0)
    section.page_height = Cm(24.0)
    _add_bad_heading(document, "Heading 1", "第1章 格式回归", page_break=False)
    _add_bad_heading(document, "Heading 2", "1.1 测试方法")
    _add_bad_heading(document, "Heading 3", "1.1.1 测试步骤")
    body = document.add_paragraph(style="Body Text")
    body.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _add_bad_run(body, "这是用于检查排版能力的非真实论文正文。")
    _add_figure(document)
    figure_caption = document.add_paragraph(style="Caption")
    figure_caption.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _add_bad_run(figure_caption, "图 1 格式回归图")
    table_caption = document.add_paragraph(style="Caption")
    table_caption.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _add_bad_run(table_caption, "表 1 格式回归表")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "值"
    table.cell(1, 0).text = "样稿"
    table.cell(1, 1).text = "1"
    _add_equation(document, "(1)")
    document.save(path)


def _create_fcs_clean(path: Path) -> None:
    document = Document()
    document.add_paragraph(
        "Clean fixture without unconfirmed table parameters",
        style="Title",
    )
    document.save(path)


def _create_jeit_clean(path: Path) -> None:
    document = Document()
    body = document.add_paragraph(style="Body Text")
    body.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    _add_run(body, "这是不包含表格歧义的合规正文样稿。", 10.5, "Euclid", "宋体")
    document.save(path)


def _create_sjtu_clean(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(3.5)
    section.bottom_margin = Cm(4.0)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)
    _add_clean_heading(
        document,
        "Heading 1",
        "第1章 合规样稿",
        16.0,
        page_break=True,
        bold=True,
    )
    _add_clean_heading(document, "Heading 2", "1.1 方法", 14.0, bold=True)
    _add_clean_heading(document, "Heading 3", "1.1.1 步骤", 12.0, bold=True)
    document.save(path)


def _create_ustc_clean(path: Path) -> None:
    document = Document()
    section = document.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    _add_clean_heading(
        document,
        "Heading 1",
        "第1章 合规样稿",
        16.0,
        page_break=True,
    )
    _add_clean_heading(document, "Heading 2", "1.1 方法", 15.0)
    _add_clean_heading(document, "Heading 3", "1.1.1 步骤", 14.0)
    body = document.add_paragraph(style="Body Text")
    body.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    _add_run(body, "这是用于零误报检查的合规正文。", 12.0, "Times New Roman", "宋体")
    document.save(path)


def _set_bad_page(document: Document) -> None:
    section = document.sections[0]
    section.page_width = Cm(18.0)
    section.page_height = Cm(24.0)
    section.top_margin = Cm(1.0)
    section.bottom_margin = Cm(1.0)
    section.left_margin = Cm(1.0)
    section.right_margin = Cm(1.0)


def _add_bad_heading(
    document: Document,
    style: str,
    text: str,
    *,
    page_break: bool | None = None,
) -> None:
    paragraph = document.add_paragraph(style=style)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if page_break is not None:
        paragraph.paragraph_format.page_break_before = page_break
    _add_bad_run(paragraph, text)


def _add_bad_run(paragraph, text: str) -> None:
    run = paragraph.add_run(text)
    run.font.name = "Arial"
    run.font.size = Pt(10)
    run.font.bold = False
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")


def _add_clean_heading(
    document: Document,
    style: str,
    text: str,
    size: float,
    *,
    page_break: bool | None = None,
    bold: bool | None = None,
) -> None:
    paragraph = document.add_paragraph(style=style)
    paragraph.alignment = (
        WD_ALIGN_PARAGRAPH.CENTER if style == "Heading 1" else WD_ALIGN_PARAGRAPH.LEFT
    )
    if page_break is not None:
        paragraph.paragraph_format.page_break_before = page_break
    _add_run(
        paragraph,
        text,
        size,
        "Times New Roman",
        "黑体",
        bold=bold,
        color="000000",
    )


def _add_run(
    paragraph,
    text: str,
    size: float,
    ascii_font: str,
    east_asia_font: str,
    *,
    bold: bool | None = None,
    color: str | None = None,
) -> None:
    run = paragraph.add_run(text)
    run.font.name = ascii_font
    run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        from docx.shared import RGBColor

        run.font.color.rgb = RGBColor.from_string(color)
    fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
    fonts.set(qn("w:ascii"), ascii_font)
    fonts.set(qn("w:hAnsi"), ascii_font)
    fonts.set(qn("w:eastAsia"), east_asia_font)


def _add_figure(document: Document) -> None:
    paragraph = document.add_paragraph()
    paragraph.add_run().add_picture(BytesIO(PNG_1X1), width=Inches(2.0))


def _add_equation(document: Document, number: str) -> None:
    paragraph = document.add_paragraph()
    math = OxmlElement("m:oMath")
    math_run = OxmlElement("m:r")
    math_text = OxmlElement("m:t")
    math_text.text = "y = ax + b"
    math_run.append(math_text)
    math.append(math_run)
    paragraph._p.append(math)
    paragraph.add_run(f"    {number}")
