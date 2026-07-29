"""Build deterministic, non-private fixtures for international template profiles."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.shared import Inches, Pt, RGBColor

from tt_agent.models import FormatRulePack
from tt_agent.rules import load_rule_pack
from tt_agent.template_catalog import TemplateCatalog


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _rules(template_id: str) -> FormatRulePack:
    return load_rule_pack(TemplateCatalog().rule_pack_path(template_id))


def _create_document(
    path: Path,
    template_id: str,
    fixture_variant: str = "errors",
) -> None:
    builders = {
        ("acm-word-submission-2026", "errors"): _create_acm_errors,
        ("acm-word-submission-2026", "clean"): _create_acm_clean,
        ("ieee-tqe-v4", "errors"): _create_tqe_errors,
        ("ieee-tqe-v4", "clean"): _create_tqe_clean,
    }
    try:
        builder = builders[(template_id, fixture_variant)]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported international fixture: {template_id}/{fixture_variant}"
        ) from exc
    builder(path)


def _create_acm_errors(path: Path) -> None:
    document = Document()
    for style_name in (
        "Title_document",
        "Abstract",
        "Head1",
        "Head2",
        "Head3",
        "Para",
        "PostHeadPara",
        "FigureCaption",
        "TableCaption",
        "DisplayFormula",
        "ReferenceHead",
        "Bib_entry",
    ):
        _ensure_paragraph_style(document, style_name)

    for style_name, text in (
        ("Title_document", "Synthetic ACM formatting fixture"),
        ("Abstract", "This abstract contains no research claim."),
        ("Head1", "1 FIRST-LEVEL HEADING"),
        ("Head2", "1.1 Second-Level Heading"),
        ("Head3", "1.1.1 Third-Level Heading"),
        ("PostHeadPara", "This is the first paragraph after a heading."),
        ("Para", "This paragraph exists only for deterministic format testing."),
        ("ReferenceHead", "REFERENCES"),
        ("Bib_entry", "[1] Synthetic reference entry."),
    ):
        paragraph = document.add_paragraph(style=style_name)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        paragraph.paragraph_format.space_before = Pt(1)
        paragraph.paragraph_format.space_after = Pt(1)
        _add_bad_run(paragraph, text)

    _add_figure(document)
    figure_caption = document.add_paragraph(
        "Figure 4: Deterministic response",
        style="FigureCaption",
    )
    _make_bad_paragraph(figure_caption)

    table_caption = document.add_paragraph(
        "Table 5: Deterministic summary",
        style="TableCaption",
    )
    _make_bad_paragraph(table_caption)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Coverage"
    table.cell(1, 1).text = "Fixture"

    equation = document.add_paragraph(style="DisplayFormula")
    _add_math(equation, "y = ax + b")
    equation.add_run("    (7)")
    _make_bad_paragraph(equation)
    document.save(path)


def _create_acm_clean(path: Path) -> None:
    document = Document()
    for style_name in (
        "Title_document",
        "Abstract",
        "Head1",
        "Head2",
        "Head3",
        "Para",
        "PostHeadPara",
        "FigureCaption",
        "TableCaption",
        "DisplayFormula",
        "ReferenceHead",
        "Bib_entry",
    ):
        _ensure_paragraph_style(document, style_name)

    _add_clean_acm_paragraph(
        document,
        "Title_document",
        "Synthetic ACM compliant fixture",
        "Linux Biolinum O",
        12,
        bold=True,
        alignment=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=18,
        after=0,
    )
    _add_clean_acm_paragraph(
        document,
        "Abstract",
        "This abstract contains no research claim.",
        "Linux Libertine O",
        8,
        alignment=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=12,
        before=10,
        after=0,
    )
    _add_clean_acm_paragraph(
        document,
        "Head1",
        "1 FIRST-LEVEL HEADING",
        "Linux Biolinum O",
        9,
        bold=True,
        alignment=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=11.25,
        before=16,
        after=3,
    )
    _add_clean_acm_paragraph(
        document,
        "Head2",
        "1.1 Second-Level Heading",
        "Linux Biolinum O",
        9,
        bold=True,
        alignment=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=11.25,
        before=12,
        after=3,
    )
    _add_clean_acm_paragraph(
        document,
        "Head3",
        "1.1.1 Third-Level Heading",
        "Linux Biolinum O",
        9,
        bold=False,
        italic=True,
        alignment=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=11.25,
        before=12,
        after=3,
        keep_with_next=True,
    )
    _add_clean_acm_paragraph(
        document,
        "PostHeadPara",
        "This is the first paragraph after a heading.",
        "Linux Libertine O",
        9,
        alignment=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=13.5,
        after=0,
        first_line_indent=0,
    )
    _add_clean_acm_paragraph(
        document,
        "Para",
        "This paragraph exists only for deterministic format testing.",
        "Linux Libertine O",
        9,
        alignment=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=13.5,
        after=0,
        first_line_indent=12,
    )
    _add_figure(document)
    _add_clean_acm_paragraph(
        document,
        "FigureCaption",
        "Figure 1: Deterministic response",
        "Linux Biolinum O",
        8,
        alignment=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=10,
        before=3,
        after=9,
        keep_with_next=True,
    )
    _add_clean_acm_paragraph(
        document,
        "TableCaption",
        "Table 1: Deterministic summary",
        "Linux Biolinum O",
        8,
        alignment=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=10,
        before=9,
        after=6,
        keep_with_next=True,
    )
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Coverage"
    table.cell(1, 1).text = "Fixture"
    formula = _add_clean_acm_paragraph(
        document,
        "DisplayFormula",
        "",
        "Linux Libertine O",
        9,
        alignment=WD_ALIGN_PARAGRAPH.CENTER,
        line_spacing=13.5,
        before=6,
        after=9,
    )
    _add_math(formula, "y = ax + b")
    formula_run = formula.add_run(" (1)")
    formula_run.font.name = "Linux Libertine O"
    formula_run.font.size = Pt(9)
    formula_run.font.color.rgb = RGBColor(0, 0, 0)
    _add_clean_acm_paragraph(
        document,
        "ReferenceHead",
        "REFERENCES",
        "Linux Biolinum O",
        9,
        bold=True,
        alignment=WD_ALIGN_PARAGRAPH.LEFT,
        line_spacing=11.25,
        before=15,
        after=3,
        keep_with_next=True,
    )
    _add_clean_acm_paragraph(
        document,
        "Bib_entry",
        "[1] Synthetic reference entry.",
        "Linux Libertine O",
        7,
        alignment=WD_ALIGN_PARAGRAPH.JUSTIFY,
        line_spacing=8.4,
        after=3,
        widow_control=False,
    )
    document.save(path)


def _create_tqe_errors(path: Path) -> None:
    document = Document()
    document.add_paragraph("IEEE TQE deterministic structure fixture", style="Title")
    _add_figure(document)
    document.add_paragraph("FIGURE 3. Quantum response sample", style="Caption")
    document.add_paragraph("TABLE IV. Measurement summary", style="Caption")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Fidelity"
    table.cell(1, 1).text = "0.98"
    equation = document.add_paragraph()
    _add_math(equation, "F = |<psi|phi>|^2")
    equation.add_run("    (7)")
    document.save(path)


def _create_tqe_clean(path: Path) -> None:
    document = Document()
    document.add_paragraph(
        "IEEE TQE clean fixture without unsupported layout assertions",
        style="Title",
    )
    document.save(path)


def _ensure_paragraph_style(document: Document, name: str) -> None:
    if name not in document.styles:
        document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)


def _make_bad_paragraph(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph.paragraph_format.space_before = Pt(1)
    paragraph.paragraph_format.space_after = Pt(1)
    for run in paragraph.runs:
        run.font.name = "Arial"
        run.font.size = Pt(10)
        run.font.bold = False
        run.font.italic = False
        run.font.color.rgb = RGBColor(255, 0, 0)


def _add_bad_run(paragraph, text: str) -> None:
    run = paragraph.add_run(text)
    run.font.name = "Arial"
    run.font.size = Pt(10)
    run.font.bold = False
    run.font.italic = False
    run.font.color.rgb = RGBColor(255, 0, 0)


def _add_clean_acm_paragraph(
    document: Document,
    style_name: str,
    text: str,
    font_name: str,
    size: float,
    *,
    bold: bool | None = None,
    italic: bool | None = None,
    alignment=None,
    line_spacing: float | None = None,
    before: float | None = None,
    after: float | None = None,
    first_line_indent: float | None = None,
    keep_with_next: bool | None = None,
    widow_control: bool | None = None,
):
    paragraph = document.add_paragraph(style=style_name)
    if alignment is not None:
        paragraph.alignment = alignment
    if line_spacing is not None:
        paragraph.paragraph_format.line_spacing = Pt(line_spacing)
    if before is not None:
        paragraph.paragraph_format.space_before = Pt(before)
    if after is not None:
        paragraph.paragraph_format.space_after = Pt(after)
    if first_line_indent is not None:
        paragraph.paragraph_format.first_line_indent = Pt(first_line_indent)
    if keep_with_next is not None:
        paragraph.paragraph_format.keep_with_next = keep_with_next
    if widow_control is not None:
        paragraph.paragraph_format.widow_control = widow_control
    run = paragraph.add_run(text)
    run.font.name = font_name
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor(0, 0, 0)
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    return paragraph


def _add_figure(document: Document) -> None:
    paragraph = document.add_paragraph()
    paragraph.add_run().add_picture(BytesIO(PNG_1X1), width=Inches(2.0))


def _add_math(paragraph, text: str) -> None:
    math = OxmlElement("m:oMath")
    math_run = OxmlElement("m:r")
    math_text = OxmlElement("m:t")
    math_text.text = text
    math_run.append(math_text)
    math.append(math_run)
    paragraph._p.append(math)
