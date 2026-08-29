from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from docx import Document

from .docx_utils import (
    alignment_name,
    centimeters,
    effective_font_name,
    effective_font_color_hex,
    effective_paragraph_value,
    effective_run_value,
    has_visible_paragraph_borders,
    points,
)
from .header_footer import (
    detect_page_number_fields,
    inferred_page_number_position,
    page_number_format,
)
from .figure_layout import EMU_PER_CM, figure_candidates
from .models import (
    FigureRule,
    FigureSelector,
    FormatRulePack,
    PageRule,
    ParagraphRule,
    ParagraphSelector,
    SectionRule,
    SectionSelector,
    TableRule,
)
from .table_content import (
    TABLE_ALIGNMENT_TO_NAME,
    VERTICAL_ALIGNMENT_TO_NAME,
    iter_unique_cells,
)
from .table_geometry import cell_margin_cm, table_grid_widths_cm


DEFAULT_STYLE_NAMES = ["Title", "Heading 1", "Heading 2", "Heading 3", "Normal", "Caption"]


def learn_from_reference_docx(
    path: str | Path, pack_id: str, name: str, version: str = "1.0.0"
) -> FormatRulePack:
    """Extract representative style rules from a known-good reference DOCX."""
    source = Path(path)
    document = Document(source)
    section_values = [
        {
            "width_cm": centimeters(section.page_width),
            "height_cm": centimeters(section.page_height),
            "top_cm": centimeters(section.top_margin),
            "bottom_cm": centimeters(section.bottom_margin),
            "left_cm": centimeters(section.left_margin),
            "right_cm": centimeters(section.right_margin),
        }
        for section in document.sections
    ]
    page = PageRule(
        width_cm=_common_numeric_value([item["width_cm"] for item in section_values], 0.02),
        height_cm=_common_numeric_value([item["height_cm"] for item in section_values], 0.02),
        top_cm=_common_numeric_value([item["top_cm"] for item in section_values], 0.02),
        bottom_cm=_common_numeric_value([item["bottom_cm"] for item in section_values], 0.02),
        left_cm=_common_numeric_value([item["left_cm"] for item in section_values], 0.02),
        right_cm=_common_numeric_value([item["right_cm"] for item in section_values], 0.02),
    )
    paragraph_rules = []
    used_ids: set[str] = set()
    section_numbers = _paragraph_section_numbers(document)
    region_names = _paragraph_regions(document, section_numbers)
    region_order = list(dict.fromkeys(region_names))
    for region_name in region_order:
        for section_number in range(1, len(document.sections) + 1):
            in_section = [
                paragraph
                for paragraph, owner, region in zip(
                    document.paragraphs, section_numbers, region_names
                )
                if owner == section_number and region == region_name
            ]
            if not in_section:
                continue
            style_order = list(DEFAULT_STYLE_NAMES)
            style_order.extend(
                paragraph.style.name
                for paragraph in in_section
                if paragraph.style.name not in style_order
            )
            for style_name in style_order:
                paragraph = next(
                    (
                        item
                        for item in in_section
                        if item.style.name == style_name and item.text.strip()
                    ),
                    None,
                )
                if paragraph is None:
                    continue
                run = next((item for item in paragraph.runs if item.text.strip()), None)
                if run is None:
                    continue
                rule_name = (
                    style_name
                    if len(document.sections) == 1 and region_order == ["body"]
                    else f"{region_name}-section-{section_number}-{style_name}"
                )
                rule_id = _unique_rule_id(rule_name, used_ids)
                used_ids.add(rule_id)
                line_spacing = effective_paragraph_value(paragraph, "line_spacing")
                paragraph_rules.append(
                    ParagraphRule(
                        id=rule_id,
                        label=f"{region_name} / 第 {section_number} 节 / {style_name}",
                        selector=ParagraphSelector(
                            style_names=[style_name],
                            section_numbers=[section_number],
                            region_names=[region_name],
                        ),
                        font_ascii=effective_font_name(run),
                        font_east_asia=effective_font_name(run, east_asia=True),
                        font_size_pt=points(effective_run_value(run, "size")),
                        font_color_hex=_explicit_color(effective_font_color_hex(run)),
                        bold=effective_run_value(run, "bold"),
                        italic=effective_run_value(run, "italic"),
                        alignment=alignment_name(
                            effective_paragraph_value(paragraph, "alignment")
                        ),
                        line_spacing=(
                            line_spacing if isinstance(line_spacing, float) else None
                        ),
                        space_before_pt=points(
                            effective_paragraph_value(paragraph, "space_before")
                        ),
                        space_after_pt=points(
                            effective_paragraph_value(paragraph, "space_after")
                        ),
                        left_indent_pt=points(
                            effective_paragraph_value(paragraph, "left_indent")
                        ),
                        first_line_indent_chars=_first_line_indent_chars(paragraph),
                        paragraph_borders=has_visible_paragraph_borders(paragraph),
                        keep_with_next=effective_paragraph_value(
                            paragraph, "keep_with_next"
                        ),
                        keep_together=effective_paragraph_value(
                            paragraph, "keep_together"
                        ),
                        widow_control=effective_paragraph_value(
                            paragraph, "widow_control"
                        ),
                        page_break_before=effective_paragraph_value(
                            paragraph, "page_break_before"
                        ),
                    )
                )
    section_rules = []
    for index, section in enumerate(document.sections, start=1):
        fields = detect_page_number_fields(section)
        number_format, number_start = page_number_format(section)
        has_number_settings = section._sectPr.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pgNumType"
        ) is not None
        section_rules.append(
            SectionRule(
                id=f"section-{index}",
                label=f"第 {index} 节页眉页脚",
                selector=SectionSelector(section_numbers=[index]),
                page_width_cm=section_values[index - 1]["width_cm"],
                page_height_cm=section_values[index - 1]["height_cm"],
                top_margin_cm=section_values[index - 1]["top_cm"],
                bottom_margin_cm=section_values[index - 1]["bottom_cm"],
                left_margin_cm=section_values[index - 1]["left_cm"],
                right_margin_cm=section_values[index - 1]["right_cm"],
                header_distance_cm=centimeters(section.header_distance),
                footer_distance_cm=centimeters(section.footer_distance),
                different_first_page=section.different_first_page_header_footer,
                page_number_required=bool(fields),
                page_number_format=(
                    number_format if fields or has_number_settings else None
                ),
                page_number_start=number_start,
                page_number_position=inferred_page_number_position(section),
            )
        )
    figures = figure_candidates(document)
    figure_rules = []
    figure_learning_warning = None
    if figures and all(item.is_safe_inline_picture for item in figures):
        widths = [item.inline_nodes[0].extent.cx / EMU_PER_CM for item in figures]
        alignments = [
            alignment_name(effective_paragraph_value(item.paragraph, "alignment"))
            for item in figures
        ]
        same_width = max(widths) - min(widths) <= 0.02
        same_alignment = len(set(alignments)) == 1
        if same_width or same_alignment:
            figure_rules.append(
                FigureRule(
                    id="all-figures",
                    label="全部图片",
                    selector=FigureSelector(all_figures=True),
                    width_cm=round(widths[0], 3) if same_width else None,
                    alignment=alignments[0] if same_alignment else None,
                    preserve_aspect_ratio=True,
                )
            )
        else:
            figure_learning_warning = "参考文档中的图片尺寸和对齐不一致，未沉淀通用图片规则。"
    elif figures:
        figure_learning_warning = "参考文档包含浮动、组合或图文混排对象，未沉淀通用图片规则。"
    source_metadata = {
        "type": "reference_docx",
        "file": source.name,
        "status": "needs_review",
    }
    if figure_learning_warning:
        source_metadata["figure_learning_warning"] = figure_learning_warning
    table_rules, table_learning_warning = _learn_table_content(document)
    if table_learning_warning:
        source_metadata["table_content_learning_warning"] = table_learning_warning
    geometry_rules, geometry_learning_warning = _learn_table_geometry(document)
    table_rules.extend(geometry_rules)
    if geometry_learning_warning:
        source_metadata["table_geometry_learning_warning"] = geometry_learning_warning
    return FormatRulePack(
        schema_version="1.0",
        id=pack_id,
        name=name,
        version=version,
        source=source_metadata,
        page=page,
        sections=section_rules,
        figures=figure_rules,
        paragraphs=paragraph_rules,
        tables=table_rules,
    )


def _unique_rule_id(style_name: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", style_name.lower()).strip("-") or "paragraph"
    candidate = base
    counter = 2
    while candidate in used:
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def _first_line_indent_chars(paragraph: Any) -> float | None:
    from .engine import DocxFormatEngine

    return DocxFormatEngine._first_line_indent_chars(paragraph)


def _paragraph_section_numbers(document: Any) -> list[int]:
    from .engine import DocxFormatEngine

    return DocxFormatEngine._paragraph_section_numbers(document)


def _paragraph_regions(document: Any, section_numbers: list[int]) -> list[str]:
    from .engine import DocxFormatEngine

    return DocxFormatEngine._paragraph_regions(document, section_numbers)


def _explicit_color(value: str) -> str | None:
    return value if re.fullmatch(r"[0-9A-F]{6}", value) else None


def _learn_table_content(document: Any) -> tuple[list[TableRule], str | None]:
    if not document.tables:
        return [], None
    table_alignments = [TABLE_ALIGNMENT_TO_NAME.get(table.alignment) for table in document.tables]
    cells = [location.cell for table in document.tables for location in iter_unique_cells(table)]
    vertical_alignments = [
        VERTICAL_ALIGNMENT_TO_NAME.get(cell.vertical_alignment) for cell in cells
    ]
    paragraphs = [
        paragraph
        for cell in cells
        for paragraph in cell.paragraphs
        if paragraph.text.strip()
    ]
    runs = [run for paragraph in paragraphs for run in paragraph.runs if run.text.strip()]
    values = {
        "table_alignment": _common_value(table_alignments),
        "cell_vertical_alignment": _common_value(vertical_alignments),
        "paragraph_alignment": _common_value(
            [
                alignment_name(effective_paragraph_value(paragraph, "alignment"))
                for paragraph in paragraphs
            ]
        ),
        "font_ascii": _common_value([effective_font_name(run) for run in runs]),
        "font_east_asia": _common_value(
            [effective_font_name(run, east_asia=True) for run in runs]
        ),
        "font_size_pt": _common_numeric_value(
            [points(effective_run_value(run, "size")) for run in runs], 0.1
        ),
        "bold": _common_value([effective_run_value(run, "bold") for run in runs]),
    }
    if not any(value is not None for value in values.values()):
        return [], "参考文档中的表格内容格式不一致，未沉淀通用表格内容规则。"
    return [
        TableRule(
            id="content",
            label="表格内容格式",
            kind="content",
            **values,
        )
    ], None


def _common_value(values: list[Any]) -> Any:
    if not values or values[0] is None:
        return None
    return values[0] if all(value == values[0] for value in values[1:]) else None


def _common_numeric_value(values: list[float | None], tolerance: float) -> float | None:
    if not values or values[0] is None:
        return None
    first = values[0]
    return first if all(value is not None and abs(value - first) <= tolerance for value in values[1:]) else None


def _learn_table_geometry(document: Any) -> tuple[list[TableRule], str | None]:
    if not document.tables:
        return [], None
    autofit = _common_value([table.autofit for table in document.tables])
    grids = [table_grid_widths_cm(table) for table in document.tables]
    column_widths: list[float] = []
    if autofit is False and grids and grids[0] and all(
        len(grid) == len(grids[0])
        and all(abs(actual - expected) <= 0.02 for actual, expected in zip(grid, grids[0]))
        for grid in grids[1:]
    ):
        column_widths = [round(value, 3) for value in grids[0]]
    all_cells = [
        (table, location.cell)
        for table in document.tables
        for location in iter_unique_cells(table)
    ]
    margins = {}
    for side in ("top", "bottom", "left", "right"):
        margins[f"cell_margin_{side}_cm"] = _common_numeric_value(
            [cell_margin_cm(table, cell, side) for table, cell in all_cells],
            0.02,
        )
    values = {
        "table_width_cm": round(sum(column_widths), 3) if column_widths else None,
        "column_widths_cm": column_widths,
        "autofit": autofit,
        **margins,
    }
    if not column_widths and autofit is None and not any(
        value is not None for value in margins.values()
    ):
        return [], "参考文档中的表格几何属性不一致，未沉淀通用几何规则。"
    return [
        TableRule(
            id="geometry",
            label="表格几何格式",
            kind="geometry",
            **values,
        )
    ], None
