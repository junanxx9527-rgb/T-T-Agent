from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm

from .docx_utils import (
    alignment_name,
    approximately_equal,
    centimeters,
    effective_paragraph_value,
)
from .models import Issue, SectionRule


POSITION_ALIGNMENT = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
}


@dataclass(slots=True)
class PageNumberField:
    container: str
    paragraph: Any


def inspect_headers_footers(document: Any, rules: list[SectionRule]) -> list[Issue]:
    issues: list[Issue] = []
    for section_index, section in enumerate(document.sections):
        rule = matching_section_rule(rules, section_index + 1)
        if rule is None:
            continue
        issues.extend(_inspect_section(section, section_index, rule))
    return issues


def fix_headers_footers(document: Any, rules: list[SectionRule]) -> None:
    for section_index, section in enumerate(document.sections):
        rule = matching_section_rule(rules, section_index + 1)
        if rule is None:
            continue
        _fix_section(section, rule)


def matching_section_rule(rules: list[SectionRule], section_number: int) -> SectionRule | None:
    specific = next(
        (rule for rule in rules if section_number in rule.selector.section_numbers),
        None,
    )
    if specific is not None:
        return specific
    return next((rule for rule in rules if rule.selector.all_sections), None)


def detect_page_number_fields(section: Any) -> list[PageNumberField]:
    fields: list[PageNumberField] = []
    seen: set[int] = set()
    for name, container in _existing_containers(section):
        for paragraph in container.paragraphs:
            identity = id(paragraph._p)
            if identity in seen or not _contains_page_field(paragraph):
                continue
            seen.add(identity)
            fields.append(PageNumberField(container=name, paragraph=paragraph))
    return fields


def _existing_containers(section: Any) -> list[tuple[str, Any]]:
    definitions = (
        ("header", "header", "default"),
        ("footer", "footer", "default"),
        ("first_page_header", "header", "first"),
        ("first_page_footer", "footer", "first"),
        ("even_page_header", "header", "even"),
        ("even_page_footer", "footer", "even"),
    )
    return [
        (attribute, getattr(section, attribute))
        for attribute, kind, variant in definitions
        if _has_effective_reference(section, kind, variant)
    ]


def _has_effective_reference(section: Any, kind: str, variant: str) -> bool:
    sections = list(section._document_part.document.sections)
    current_index = next(
        index
        for index, candidate in enumerate(sections)
        if candidate._sectPr is section._sectPr
    )
    reference_tag = qn(f"w:{kind}Reference")
    for candidate in reversed(sections[: current_index + 1]):
        for reference in candidate._sectPr.findall(reference_tag):
            if reference.get(qn("w:type"), "default") == variant:
                return True
    return False


def page_number_format(section: Any) -> tuple[str, int | None]:
    pg_num_type = section._sectPr.find(qn("w:pgNumType"))
    if pg_num_type is None:
        return "decimal", None
    return pg_num_type.get(qn("w:fmt"), "decimal"), _int_attr(pg_num_type, "w:start")


def inferred_page_number_position(section: Any) -> str | None:
    fields = detect_page_number_fields(section)
    positions = {
        f"{'header' if 'header' in field.container else 'footer'}_"
        f"{alignment_name(effective_paragraph_value(field.paragraph, 'alignment')) or 'left'}"
        for field in fields
    }
    return positions.pop() if len(positions) == 1 else None


def _inspect_section(section: Any, section_index: int, rule: SectionRule) -> list[Issue]:
    issues: list[Issue] = []
    for field_name, attribute in (
        ("header_distance_cm", "header_distance"),
        ("footer_distance_cm", "footer_distance"),
    ):
        expected = getattr(rule, field_name)
        if expected is None:
            continue
        actual = centimeters(getattr(section, attribute))
        if not approximately_equal(actual, expected, 0.03):
            issues.append(
                _issue(section_index, rule, field_name, expected, actual, True)
            )
    if (
        rule.different_first_page is not None
        and section.different_first_page_header_footer != rule.different_first_page
    ):
        issues.append(
            _issue(
                section_index,
                rule,
                "different_first_page",
                rule.different_first_page,
                section.different_first_page_header_footer,
                True,
            )
        )
    actual_format, actual_start = page_number_format(section)
    if rule.page_number_format is not None and actual_format != rule.page_number_format:
        issues.append(
            _issue(
                section_index,
                rule,
                "page_number_format",
                rule.page_number_format,
                actual_format,
                True,
            )
        )
    if rule.page_number_start is not None and actual_start != rule.page_number_start:
        issues.append(
            _issue(
                section_index,
                rule,
                "page_number_start",
                rule.page_number_start,
                actual_start,
                True,
            )
        )

    fields = detect_page_number_fields(section)
    if rule.page_number_required is False and fields:
        issues.append(
            _issue(
                section_index,
                rule,
                "page_number_unwanted",
                "no PAGE field",
                [field.container for field in fields],
                False,
            )
        )
        return issues
    required = rule.page_number_required is True or rule.page_number_position is not None
    if required and not fields:
        issues.append(
            _issue(
                section_index,
                rule,
                "page_number_missing",
                rule.page_number_position or "existing PAGE field",
                None,
                False,
            )
        )
        return issues
    if rule.page_number_position is None:
        return issues
    expected_container, expected_alignment = rule.page_number_position.split("_", 1)
    wrong_containers = [
        field.container
        for field in fields
        if expected_container not in field.container
    ]
    if wrong_containers:
        issues.append(
            _issue(
                section_index,
                rule,
                "page_number_container",
                expected_container,
                wrong_containers,
                False,
            )
        )
    wrong_alignments = [
        alignment_name(effective_paragraph_value(field.paragraph, "alignment")) or "left"
        for field in fields
        if expected_container in field.container
        and (
            alignment_name(effective_paragraph_value(field.paragraph, "alignment")) or "left"
        ) != expected_alignment
    ]
    if wrong_alignments:
        issues.append(
            _issue(
                section_index,
                rule,
                "page_number_alignment",
                expected_alignment,
                wrong_alignments,
                True,
            )
        )
    return issues


def _fix_section(section: Any, rule: SectionRule) -> None:
    if rule.header_distance_cm is not None:
        section.header_distance = Cm(rule.header_distance_cm)
    if rule.footer_distance_cm is not None:
        section.footer_distance = Cm(rule.footer_distance_cm)
    if rule.different_first_page is not None:
        section.different_first_page_header_footer = rule.different_first_page
    if rule.page_number_format is not None or rule.page_number_start is not None:
        pg_num_type = _get_or_add_pg_num_type(section._sectPr)
        if rule.page_number_format is not None:
            pg_num_type.set(qn("w:fmt"), rule.page_number_format)
        if rule.page_number_start is not None:
            pg_num_type.set(qn("w:start"), str(rule.page_number_start))
    if rule.page_number_position is None:
        return
    expected_container, expected_alignment = rule.page_number_position.split("_", 1)
    for field in detect_page_number_fields(section):
        if expected_container in field.container:
            field.paragraph.alignment = POSITION_ALIGNMENT[expected_alignment]


def _contains_page_field(paragraph: Any) -> bool:
    for element in paragraph._p.iter(qn("w:fldSimple")):
        if re.search(r"\bPAGE\b", element.get(qn("w:instr"), ""), re.IGNORECASE):
            return True
    instruction = " ".join(
        element.text or "" for element in paragraph._p.iter(qn("w:instrText"))
    )
    return bool(re.search(r"\bPAGE\b", instruction, re.IGNORECASE))


def _get_or_add_pg_num_type(sect_pr: Any) -> Any:
    element = sect_pr.find(qn("w:pgNumType"))
    if element is None:
        element = OxmlElement("w:pgNumType")
        sect_pr.insert_element_before(
            element,
            "w:formProt",
            "w:vAlign",
            "w:noEndnote",
            "w:titlePg",
            "w:textDirection",
            "w:bidi",
            "w:rtlGutter",
            "w:docGrid",
            "w:sectPrChange",
        )
    return element


def _int_attr(element: Any, name: str) -> int | None:
    value = element.get(qn(name))
    return int(value) if value is not None else None


def _issue(
    section_index: int,
    rule: SectionRule,
    suffix: str,
    expected: Any,
    actual: Any,
    autofix: bool,
) -> Issue:
    return Issue(
        code=f"header_footer.{suffix}",
        category="header_footer",
        message=f"Section {section_index + 1} {suffix} differs",
        expected=expected,
        actual=actual,
        severity=rule.severity,
        autofix=autofix,
        section_index=section_index,
        rule_id=rule.id,
    )
