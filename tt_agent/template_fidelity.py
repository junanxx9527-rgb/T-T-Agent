from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from docx import Document

from .docx_utils import (
    alignment_name,
    centimeters,
    effective_font_color_hex,
    effective_font_name,
    effective_paragraph_value,
    effective_run_value,
    points,
)
from .engine import DocxFormatEngine
from .header_footer import detect_page_number_fields, inferred_page_number_position


@dataclass(slots=True)
class FidelityDifference:
    code: str
    location: str
    expected: Any
    actual: Any
    severity: str
    message: str


def compare_template_fidelity(
    template_path: str | Path,
    candidate_path: str | Path,
    *,
    allowed_difference_codes: set[str] | None = None,
) -> dict[str, Any]:
    """Compare deterministic template structure without claiming visual equivalence.

    The first Word section is treated as the cover region because cover drift was
    the highest-risk failure in the B001 course-report workflow. Body formatting
    remains governed by the normal rule-pack inspection. A PASS here still needs
    rendered PDF review before exact visual fidelity can be claimed.
    """
    template = Path(template_path).resolve()
    candidate = Path(candidate_path).resolve()
    expected = _profile(template)
    actual = _profile(candidate)
    differences: list[FidelityDifference] = []

    if len(expected["sections"]) != len(actual["sections"]):
        differences.append(
            FidelityDifference(
                code="structure.section_count",
                location="document",
                expected=len(expected["sections"]),
                actual=len(actual["sections"]),
                severity="error",
                message="Word section count differs from the controlling template.",
            )
        )
    for index, expected_section in enumerate(expected["sections"]):
        if index >= len(actual["sections"]):
            break
        actual_section = actual["sections"][index]
        for field_name, expected_value in expected_section.items():
            actual_value = actual_section.get(field_name)
            if not _same(expected_value, actual_value, tolerance=0.03):
                differences.append(
                    FidelityDifference(
                        code=f"section.{field_name}",
                        location=f"section:{index + 1}",
                        expected=expected_value,
                        actual=actual_value,
                        severity="error",
                        message=f"Section {index + 1} {field_name} differs from the template.",
                    )
                )

    expected_cover = expected["cover_paragraphs"]
    actual_cover = actual["cover_paragraphs"]
    if expected["cover_check_applicable"] and len(expected_cover) != len(actual_cover):
        differences.append(
            FidelityDifference(
                code="cover.nonempty_paragraph_count",
                location="cover",
                expected=len(expected_cover),
                actual=len(actual_cover),
                severity="error",
                message="Cover non-empty paragraph count differs from the template.",
            )
        )
    for index, expected_paragraph in enumerate(expected_cover if expected["cover_check_applicable"] else []):
        if index >= len(actual_cover):
            break
        actual_paragraph = actual_cover[index]
        for field_name, expected_value in expected_paragraph.items():
            if field_name == "ordinal" or expected_value is None:
                continue
            actual_value = actual_paragraph.get(field_name)
            tolerance = 0.1 if isinstance(expected_value, (int, float)) else None
            if not _same(expected_value, actual_value, tolerance=tolerance):
                differences.append(
                    FidelityDifference(
                        code=f"cover.{field_name}",
                        location=f"cover-paragraph:{index + 1}",
                        expected=expected_value,
                        actual=actual_value,
                        severity="error",
                        message=f"Cover paragraph {index + 1} {field_name} differs.",
                    )
                )

    if expected["table_shapes"] != actual["table_shapes"]:
        differences.append(
            FidelityDifference(
                code="structure.table_shapes",
                location="document",
                expected=expected["table_shapes"],
                actual=actual["table_shapes"],
                severity="warning",
                message="Table count or row/column topology differs from the template.",
            )
        )

    allowed = allowed_difference_codes or set()
    for item in differences:
        if item.code in allowed:
            item.severity = "info"
            item.message = "Authorized requirement/template deviation: " + item.message
    blockers = [item for item in differences if item.severity == "error"]
    return {
        "schema_version": "1.0",
        "status": "PASS" if not blockers else "REVIEW_REQUIRED",
        "template": str(template),
        "template_sha256": _sha256(template),
        "candidate": str(candidate),
        "candidate_sha256": _sha256(candidate),
        "summary": {
            "difference_count": len(differences),
            "blocking_difference_count": len(blockers),
            "authorized_difference_count": sum(
                item.severity == "info" for item in differences
            ),
        },
        "differences": [asdict(item) for item in differences],
        "checks": {
            "section_geometry": True,
            "cover_paragraph_structure_and_format": expected["cover_check_applicable"],
            "table_topology": True,
            "pixel_or_render_equivalence": False,
        },
        "limitations": [
            "A deterministic PASS does not prove pixel-level Word/WPS rendering equivalence.",
            "Final delivery still requires rendered-page inspection and, for high-risk templates, human acceptance.",
        ],
    }


def _profile(path: Path) -> dict[str, Any]:
    document = Document(path)
    section_numbers = DocxFormatEngine._paragraph_section_numbers(document)
    cover_check_applicable = _cover_check_applicable(document, section_numbers)
    cover_paragraphs = []
    for paragraph, section_number in zip(document.paragraphs, section_numbers):
        if section_number != 1:
            continue
        if not paragraph.text.strip():
            if _has_page_break(paragraph):
                break
            continue
        run = next((item for item in paragraph.runs if item.text.strip()), None)
        cover_paragraphs.append(
            {
                "ordinal": len(cover_paragraphs) + 1,
                "style": paragraph.style.name,
                "alignment": alignment_name(effective_paragraph_value(paragraph, "alignment")),
                "line_spacing": _spacing_value(effective_paragraph_value(paragraph, "line_spacing")),
                "space_before_pt": points(effective_paragraph_value(paragraph, "space_before")),
                "space_after_pt": points(effective_paragraph_value(paragraph, "space_after")),
                "font_ascii": effective_font_name(run) if run else None,
                "font_east_asia": effective_font_name(run, east_asia=True) if run else None,
                "font_size_pt": points(effective_run_value(run, "size")) if run else None,
                "font_color_hex": effective_font_color_hex(run) if run else None,
                "bold": effective_run_value(run, "bold") if run else None,
                "italic": effective_run_value(run, "italic") if run else None,
            }
        )
        if _has_page_break(paragraph):
            break
    return {
        "sections": [
            {
                "page_width_cm": centimeters(section.page_width),
                "page_height_cm": centimeters(section.page_height),
                "top_margin_cm": centimeters(section.top_margin),
                "bottom_margin_cm": centimeters(section.bottom_margin),
                "left_margin_cm": centimeters(section.left_margin),
                "right_margin_cm": centimeters(section.right_margin),
                "header_distance_cm": centimeters(section.header_distance),
                "footer_distance_cm": centimeters(section.footer_distance),
                "different_first_page": section.different_first_page_header_footer,
                "page_number_field_count": len(detect_page_number_fields(section)),
                "page_number_position": inferred_page_number_position(section),
            }
            for section in document.sections
        ],
        "cover_paragraphs": cover_paragraphs,
        "cover_check_applicable": cover_check_applicable,
        "table_shapes": [
            {"rows": len(table.rows), "columns": len(table.columns)}
            for table in document.tables
        ],
    }


def _cover_check_applicable(document: Any, section_numbers: list[int]) -> bool:
    first_region = [
        paragraph
        for paragraph, section_number in zip(document.paragraphs, section_numbers)
        if section_number == 1
    ]
    text = "\n".join(paragraph.text for paragraph in first_region[:20])
    markers = ("课程设计", "报告", "姓名", "学号", "班级", "学院", "UNIVERSITY")
    return len(document.sections) > 1 or any(marker in text for marker in markers)


def _has_page_break(paragraph: Any) -> bool:
    return bool(paragraph._p.xpath('.//w:br[@w:type="page"]')) or bool(
        effective_paragraph_value(paragraph, "page_break_before")
    )


def _spacing_value(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    point_value = points(value)
    return None if point_value is None else round(point_value, 3)


def _same(expected: Any, actual: Any, *, tolerance: float | None) -> bool:
    if tolerance is not None and isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(expected - actual) <= tolerance
    return expected == actual


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
