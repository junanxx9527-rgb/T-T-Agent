from __future__ import annotations

import json
from pathlib import Path

from .models import FormatRulePack


SUPPORTED_SCHEMA_VERSION = "1.0"
SUPPORTED_SEMANTIC_REGIONS = {
    "cover",
    "front_matter",
    "body",
    "references",
    "appendix",
    "review_sheet",
}


def load_rule_pack(path: str | Path) -> FormatRulePack:
    with Path(path).open("r", encoding="utf-8") as stream:
        data = json.load(stream)
    rule_pack = FormatRulePack.from_dict(data)
    validate_rule_pack(rule_pack)
    return rule_pack


def save_rule_pack(rule_pack: FormatRulePack, path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as stream:
        json.dump(rule_pack.to_dict(), stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def validate_rule_pack(rule_pack: FormatRulePack) -> None:
    if rule_pack.schema_version != SUPPORTED_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported rule schema {rule_pack.schema_version!r}; "
            f"expected {SUPPORTED_SCHEMA_VERSION!r}"
        )
    if not rule_pack.id.strip() or not rule_pack.name.strip():
        raise ValueError("Rule pack id and name must not be empty")
    if (
        rule_pack.page.update_fields_on_open is not None
        and not isinstance(rule_pack.page.update_fields_on_open, bool)
    ):
        raise ValueError("Page update_fields_on_open must be boolean or null")
    section_ids: set[str] = set()
    claimed_sections: set[int] = set()
    all_sections_count = 0
    for rule in rule_pack.sections:
        if rule.id in section_ids:
            raise ValueError(f"Duplicate section rule id: {rule.id}")
        section_ids.add(rule.id)
        if rule.selector.all_sections:
            all_sections_count += 1
        if not rule.selector.all_sections and not rule.selector.section_numbers:
            raise ValueError(f"Section rule {rule.id!r} has no selector")
        for number in rule.selector.section_numbers:
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                raise ValueError("Section numbers must be positive integers")
            if number in claimed_sections:
                raise ValueError(f"Section {number} is selected by multiple override rules")
            claimed_sections.add(number)
        for field_name in (
            "page_width_cm",
            "page_height_cm",
            "top_margin_cm",
            "bottom_margin_cm",
            "left_margin_cm",
            "right_margin_cm",
        ):
            value = getattr(rule, field_name)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 < value <= 100
            ):
                raise ValueError(f"Section {field_name} must be between 0 and 100 cm")
        if rule.header_distance_cm is not None and not 0 <= rule.header_distance_cm <= 10:
            raise ValueError("header_distance_cm must be between 0 and 10")
        if rule.footer_distance_cm is not None and not 0 <= rule.footer_distance_cm <= 10:
            raise ValueError("footer_distance_cm must be between 0 and 10")
        if rule.page_number_format not in {
            None,
            "decimal",
            "lowerRoman",
            "upperRoman",
            "lowerLetter",
            "upperLetter",
        }:
            raise ValueError(f"Unsupported page number format: {rule.page_number_format}")
        if rule.page_number_start is not None and (
            isinstance(rule.page_number_start, bool)
            or not isinstance(rule.page_number_start, int)
            or rule.page_number_start < 1
        ):
            raise ValueError("page_number_start must be a positive integer")
        if rule.page_number_position not in {
            None,
            "header_left",
            "header_center",
            "header_right",
            "footer_left",
            "footer_center",
            "footer_right",
        }:
            raise ValueError(f"Unsupported page number position: {rule.page_number_position}")
        for field_name in ("different_first_page", "page_number_required"):
            value = getattr(rule, field_name)
            if value is not None and not isinstance(value, bool):
                raise ValueError(f"{field_name} must be boolean or null")
    if all_sections_count > 1:
        raise ValueError("Only one all-sections rule is allowed")
    figure_ids: set[str] = set()
    all_figures_count = 0
    for rule in rule_pack.figures:
        if rule.id in figure_ids:
            raise ValueError(f"Duplicate figure rule id: {rule.id}")
        figure_ids.add(rule.id)
        if rule.selector.all_figures:
            all_figures_count += 1
        if not rule.selector.all_figures and not rule.selector.caption_pattern:
            raise ValueError(f"Figure rule {rule.id!r} has no selector")
        if rule.selector.caption_pattern:
            try:
                import re

                re.compile(rule.selector.caption_pattern)
            except re.error as exc:
                raise ValueError(f"Invalid figure caption pattern: {exc}") from exc
        if rule.width_cm is not None and rule.max_width_cm is not None:
            raise ValueError("Figure width_cm and max_width_cm are mutually exclusive")
        for field_name in ("width_cm", "max_width_cm"):
            value = getattr(rule, field_name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 100
            ):
                raise ValueError(f"Figure {field_name} must be between 0 and 100 cm")
        if rule.alignment not in {None, "left", "center", "right"}:
            raise ValueError(f"Unsupported figure alignment: {rule.alignment}")
        if not isinstance(rule.preserve_aspect_ratio, bool):
            raise ValueError("Figure preserve_aspect_ratio must be boolean")
    if all_figures_count > 1:
        raise ValueError("Only one all-figures rule is allowed")
    seen: set[str] = set()
    for rule in rule_pack.paragraphs:
        if rule.id in seen:
            raise ValueError(f"Duplicate paragraph rule id: {rule.id}")
        seen.add(rule.id)
        if not rule.selector.style_names and not rule.selector.text_pattern:
            raise ValueError(f"Paragraph rule {rule.id!r} has no selector")
        for number in rule.selector.section_numbers:
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                raise ValueError("Paragraph selector section numbers must be positive integers")
        unknown_regions = set(rule.selector.region_names) - SUPPORTED_SEMANTIC_REGIONS
        if unknown_regions:
            raise ValueError(
                f"Unsupported paragraph semantic region: {sorted(unknown_regions)[0]}"
            )
        if rule.line_spacing is not None and rule.line_spacing_pt is not None:
            raise ValueError("line_spacing and line_spacing_pt are mutually exclusive")
        if (
            rule.first_line_indent_chars is not None
            and rule.first_line_indent_pt is not None
        ):
            raise ValueError(
                "first_line_indent_chars and first_line_indent_pt are mutually exclusive"
            )
        for field_name in (
            "line_spacing_pt",
            "left_indent_pt",
            "right_tab_stop_pt",
            "first_line_indent_pt",
        ):
            value = getattr(rule, field_name)
            maximum = 1000 if field_name == "right_tab_stop_pt" else 200
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value < 0
                or value > maximum
            ):
                raise ValueError(f"{field_name} must be between 0 and {maximum}")
        if rule.right_tab_leader not in {None, "spaces", "dots"}:
            raise ValueError("right_tab_leader must be spaces, dots, or null")
        if rule.right_tab_leader is not None and rule.right_tab_stop_pt is None:
            raise ValueError("right_tab_leader requires right_tab_stop_pt")
        if rule.number_separator_spaces is not None and (
            isinstance(rule.number_separator_spaces, bool)
            or not isinstance(rule.number_separator_spaces, int)
            or not 1 <= rule.number_separator_spaces <= 8
        ):
            raise ValueError("number_separator_spaces must be an integer between 1 and 8")
        if not isinstance(rule.sync_style_layout, bool):
            raise ValueError("sync_style_layout must be boolean")
    table_ids: set[str] = set()
    all_geometry_count = 0
    for rule in rule_pack.tables:
        if rule.id in table_ids:
            raise ValueError(f"Duplicate table rule id: {rule.id}")
        table_ids.add(rule.id)
        if rule.kind not in {"three_line", "pagination", "content", "geometry"}:
            raise ValueError(f"Unsupported table rule kind: {rule.kind}")
        if rule.header_rows is not None and (
            isinstance(rule.header_rows, bool)
            or not isinstance(rule.header_rows, int)
            or rule.header_rows < 1
        ):
            raise ValueError("Table header_rows must be a positive integer")
        if rule.kind == "pagination":
            for field_name in (
                "repeat_header",
                "allow_row_break_across_pages",
                "keep_caption_with_table",
            ):
                value = getattr(rule, field_name)
                if value is not None and not isinstance(value, bool):
                    raise ValueError(f"{field_name} must be boolean or null")
            continue
        if rule.kind == "content":
            if rule.table_alignment not in {None, "left", "center", "right"}:
                raise ValueError(f"Unsupported table alignment: {rule.table_alignment}")
            if rule.cell_vertical_alignment not in {None, "top", "center", "bottom"}:
                raise ValueError(
                    f"Unsupported cell vertical alignment: {rule.cell_vertical_alignment}"
                )
            for field_name in (
                "paragraph_alignment",
                "header_alignment",
                "body_alignment",
            ):
                value = getattr(rule, field_name)
                if value not in {None, "left", "center", "right", "justify"}:
                    raise ValueError(f"Unsupported {field_name}: {value}")
            if rule.font_size_pt is not None and (
                isinstance(rule.font_size_pt, bool)
                or not isinstance(rule.font_size_pt, (int, float))
                or not 1 <= rule.font_size_pt <= 200
            ):
                raise ValueError("Table content font_size_pt must be between 1 and 200")
            if (
                rule.font_size_pt is not None
                and abs(rule.font_size_pt * 2 - round(rule.font_size_pt * 2)) > 1e-9
            ):
                raise ValueError("Table content font_size_pt must use 0.5 pt increments")
            for field_name in ("font_ascii", "font_east_asia"):
                value = getattr(rule, field_name)
                if value is not None and (not isinstance(value, str) or not value.strip()):
                    raise ValueError(f"Table content {field_name} must be a non-empty string")
            for field_name in ("bold", "header_bold", "body_bold"):
                value = getattr(rule, field_name)
                if value is not None and not isinstance(value, bool):
                    raise ValueError(f"Table content {field_name} must be boolean or null")
            continue
        if rule.kind == "geometry":
            if rule.caption_pattern:
                try:
                    import re

                    re.compile(rule.caption_pattern)
                except re.error as exc:
                    raise ValueError(f"Invalid table caption pattern: {exc}") from exc
            else:
                all_geometry_count += 1
            if rule.table_width_cm is not None and (
                isinstance(rule.table_width_cm, bool)
                or not isinstance(rule.table_width_cm, (int, float))
                or not 0 < rule.table_width_cm <= 100
            ):
                raise ValueError("Table table_width_cm must be between 0 and 100")
            if not isinstance(rule.column_widths_cm, list):
                raise ValueError("Table column_widths_cm must be a list")
            if any(
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 < value <= 100
                for value in rule.column_widths_cm
            ):
                raise ValueError("Table column widths must be between 0 and 100 cm")
            if sum(rule.column_widths_cm) > 100:
                raise ValueError("Table column widths must total no more than 100 cm")
            if (
                rule.table_width_cm is not None
                and rule.column_widths_cm
                and abs(sum(rule.column_widths_cm) - rule.table_width_cm) > 0.03
            ):
                raise ValueError("Table width must equal the sum of column widths")
            if rule.autofit is not None and not isinstance(rule.autofit, bool):
                raise ValueError("Table autofit must be boolean or null")
            if rule.autofit is True and (
                rule.table_width_cm is not None or rule.column_widths_cm
            ):
                raise ValueError("Exact table widths require autofit=false")
            for field_name in (
                "cell_margin_top_cm",
                "cell_margin_bottom_cm",
                "cell_margin_left_cm",
                "cell_margin_right_cm",
            ):
                value = getattr(rule, field_name)
                if value is not None and (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not 0 <= value <= 10
                ):
                    raise ValueError(f"{field_name} must be between 0 and 10 cm")
            continue
        for field_name in (
            "top_border_pt",
            "header_bottom_border_pt",
            "bottom_border_pt",
        ):
            value = getattr(rule, field_name)
            if value is not None and not 0.25 <= value <= 12:
                raise ValueError(f"{field_name} must be between 0.25 and 12 pt")
            if value is not None and abs(value * 8 - round(value * 8)) > 1e-9:
                raise ValueError(f"{field_name} must use 0.125 pt increments")
    if all_geometry_count > 1:
        raise ValueError("Only one unscoped table geometry rule is allowed")
    structure_ids: set[str] = set()
    for rule in rule_pack.structures:
        if rule.id in structure_ids:
            raise ValueError(f"Duplicate structural rule id: {rule.id}")
        structure_ids.add(rule.id)
        if rule.kind not in {"figure_caption", "table_caption", "equation_number"}:
            raise ValueError(f"Unsupported structural rule kind: {rule.kind}")
        allowed_positions = {
            "figure_caption": {None, "above", "below"},
            "table_caption": {None, "above", "below"},
            "equation_number": {None, "right"},
        }
        if rule.position not in allowed_positions[rule.kind]:
            raise ValueError(
                f"Unsupported position {rule.position!r} for structural rule {rule.kind}"
            )
        if rule.numbering not in {
            None,
            "continuous_arabic",
            "continuous_roman_upper",
            "chapter_hyphen",
            "chapter_decimal",
        }:
            raise ValueError(f"Unsupported structural numbering: {rule.numbering}")
        if rule.start_at < 0:
            raise ValueError("Structural numbering start_at must not be negative")
        if rule.numbering == "continuous_roman_upper" and rule.start_at < 1:
            raise ValueError("Roman structural numbering must start at 1 or later")
        if rule.chapter_heading_pattern:
            try:
                import re

                pattern = re.compile(rule.chapter_heading_pattern)
            except re.error as exc:
                raise ValueError(f"Invalid chapter heading pattern: {exc}") from exc
            if pattern.groups < 1:
                raise ValueError("Chapter heading pattern must contain a capture group")
