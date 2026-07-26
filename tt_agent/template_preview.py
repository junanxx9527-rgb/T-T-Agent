from __future__ import annotations

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import struct
import zlib

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Cm

from .engine import DocxFormatEngine
from .header_footer import matching_section_rule
from .models import FormatRulePack


SAMPLE_TEXT = {
    "title": "论文题目示例",
    "heading-1": "1 一级标题示例",
    "heading-2": "1.1 二级标题示例",
    "heading-3": "1.1.1 三级标题示例",
    "body": (
        "这是正文格式预览文本，用于核对中文与西文字体、字号、行距、首行缩进和对齐方式。"
        "预览内容不会读取或复制论文正文，只展示当前已经确认的格式规则。"
    ),
    "caption": "图 1 图表题注示例",
}


def generate_template_preview(
    rules: FormatRulePack,
    destination: str | Path,
    *,
    engine: DocxFormatEngine | None = None,
) -> Path:
    output = Path(destination).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    source = output.parent / ".template-preview-source.docx"
    document = Document()
    available_styles = {style.name for style in document.styles}
    preview_rules = deepcopy(rules)
    if preview_rules.paragraphs:
        for rule in preview_rules.paragraphs:
            style = next(
                (name for name in rule.selector.style_names if name in available_styles),
                "Normal",
            )
            rule.selector.style_names = [style]
            rule.selector.text_pattern = None
            document.add_paragraph(SAMPLE_TEXT.get(rule.id, f"{rule.label}格式预览"), style=style)
            if rule.id == "body":
                document.add_paragraph(
                    "这是第二段正文示例，用于比较段前距、段后距和相邻段落的整体节奏。",
                    style=style,
                )
    elif (
        not preview_rules.tables
        and not preview_rules.structures
        and not preview_rules.sections
        and not preview_rules.figures
    ):
        document.add_paragraph("当前规则包只包含页面规则。", style="Normal")
    elif preview_rules.structures:
        document.add_paragraph("当前规则包的学术结构格式预览。", style="Normal")
    _add_structural_samples(document, preview_rules)
    if preview_rules.figures:
        figure = document.add_paragraph()
        figure.add_run().add_picture(BytesIO(_sample_png()), width=Cm(16))
        document.add_paragraph("图 1 图片尺寸与对齐预览", style="Caption")
    if preview_rules.tables:
        document.add_paragraph("表 1 三线表格式预览", style="Normal")
        geometry = next(
            (rule for rule in preview_rules.tables if rule.kind == "geometry"), None
        )
        column_count = (
            len(geometry.column_widths_cm)
            if geometry is not None and geometry.column_widths_cm
            else 3
        )
        table = document.add_table(rows=3, cols=column_count)
        sample_rows = [
            ["指标"] + [f"样本 {index + 1}" for index in range(column_count - 1)],
            ["均值"] + [f"{12.4 + index:.1f}" for index in range(column_count - 1)],
            ["标准差"] + [f"{0.8 + index / 10:.1f}" for index in range(column_count - 1)],
        ]
        for row_index, values in enumerate(sample_rows):
            for column_index, value in enumerate(values):
                table.cell(row_index, column_index).text = value
    if any(
        rule.kind == "equation_number" and rule.position == "right"
        for rule in preview_rules.structures
    ):
        equation = document.add_paragraph()
        math = OxmlElement("m:oMath")
        math_run = OxmlElement("m:r")
        math_text = OxmlElement("m:t")
        math_text.text = "y = ax + b"
        math_run.append(math_text)
        math.append(math_run)
        equation._p.append(math)
        equation.add_run("    (1)")
    section_rule = matching_section_rule(preview_rules.sections, 1)
    if (
        section_rule is not None
        and section_rule.page_number_required is not False
        and section_rule.page_number_position is not None
    ):
        section = document.sections[0]
        container_name = section_rule.page_number_position.split("_", 1)[0]
        container = section.header if container_name == "header" else section.footer
        _add_page_field(container.paragraphs[0])
    document.save(source)
    try:
        (engine or DocxFormatEngine()).fix(
            source,
            output,
            preview_rules,
            categories={
                "page",
                "header_footer",
                "typography",
                "paragraph",
                "figure_layout",
                "table",
                "table_content",
                "table_geometry",
                "table_pagination",
                "equation_layout",
            },
            allow_equation_layout_changes=True,
        )
    finally:
        source.unlink(missing_ok=True)
    return output


def _add_structural_samples(document: Document, rules: FormatRulePack) -> None:
    figure_rule = next(
        (rule for rule in rules.structures if rule.kind == "figure_caption"),
        None,
    )
    if figure_rule is not None and not rules.figures:
        prefix = "FIGURE" if rules.source.get("publisher") == "IEEE" else "图"
        caption = f"{prefix} {_sample_structure_number(figure_rule.numbering)}. Figure caption preview"

        def add_figure() -> None:
            paragraph = document.add_paragraph()
            paragraph.add_run().add_picture(BytesIO(_sample_png()), width=Cm(8))

        if figure_rule.position == "above":
            document.add_paragraph(caption, style="Caption")
            add_figure()
        else:
            add_figure()
            document.add_paragraph(caption, style="Caption")

    table_rule = next(
        (rule for rule in rules.structures if rule.kind == "table_caption"),
        None,
    )
    if table_rule is not None and not rules.tables:
        prefix = "TABLE" if rules.source.get("publisher") == "IEEE" else "表"
        caption = f"{prefix} {_sample_structure_number(table_rule.numbering)}. Table caption preview"

        def add_table() -> None:
            table = document.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "Item"
            table.cell(0, 1).text = "Value"
            table.cell(1, 0).text = "Sample"
            table.cell(1, 1).text = "1"

        if table_rule.position == "below":
            add_table()
            document.add_paragraph(caption, style="Caption")
        else:
            document.add_paragraph(caption, style="Caption")
            add_table()


def _sample_structure_number(numbering: str | None) -> str:
    if numbering == "continuous_roman_upper":
        return "I"
    if numbering == "chapter_hyphen":
        return "1-1"
    if numbering == "chapter_decimal":
        return "1.1"
    return "1"


def _sample_png() -> bytes:
    width, height = 160, 90
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            if 12 < x < width - 12 and 12 < y < height - 12:
                row.extend((52, 112, 150))
            else:
                row.extend((232, 237, 240))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _add_page_field(paragraph) -> None:
    field = OxmlElement("w:fldSimple")
    field.set("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}instr", "PAGE")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    field.append(run)
    paragraph._p.append(field)
