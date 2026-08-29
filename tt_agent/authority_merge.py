from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from .models import FormatRulePack, ParagraphRule
from .requirements import CompilationReport, RuleConflict, RuleEvidence


PARAGRAPH_FIELDS = (
    "font_ascii",
    "font_east_asia",
    "font_size_pt",
    "font_color_hex",
    "bold",
    "italic",
    "alignment",
    "line_spacing",
    "line_spacing_pt",
    "space_before_pt",
    "space_after_pt",
    "first_line_indent_chars",
    "first_line_indent_pt",
    "paragraph_borders",
    "keep_with_next",
    "keep_together",
    "widow_control",
    "page_break_before",
)

SECTION_FIELDS = (
    "header_distance_cm",
    "footer_distance_cm",
    "different_first_page",
    "page_number_required",
    "page_number_format",
    "page_number_start",
    "page_number_position",
)

PAGE_FIELDS = (
    "width_cm",
    "height_cm",
    "top_cm",
    "bottom_cm",
    "left_cm",
    "right_cm",
)

PAGE_TO_SECTION_FIELD = {
    "width_cm": "page_width_cm",
    "height_cm": "page_height_cm",
    "top_cm": "top_margin_cm",
    "bottom_cm": "bottom_margin_cm",
    "left_cm": "left_margin_cm",
    "right_cm": "right_margin_cm",
}


def merge_reference_and_requirements(
    reference_rules: FormatRulePack,
    requirement_rules: FormatRulePack,
    compilation: CompilationReport,
    *,
    reference_path: str | Path,
) -> tuple[FormatRulePack, CompilationReport]:
    """Combine two authorities without silently resolving disagreements.

    Reference-DOCX properties remain the base. Explicit written properties are
    applied when the template is silent or agrees; disagreements become typed
    Agent choices and the affected field is left unconstrained until answered.
    """
    merged = deepcopy(reference_rules)
    report = deepcopy(compilation)
    reference = str(Path(reference_path).resolve())

    for field_name in PAGE_FIELDS:
        if merged.sections:
            for section in merged.sections:
                _merge_field(
                    section,
                    requirement_rules.page,
                    scope=f"section:{section.id}",
                    field_name=PAGE_TO_SECTION_FIELD[field_name],
                    explicit_field_name=field_name,
                    explicit_scope="page",
                    report=report,
                    reference=reference,
                )
        else:
            _merge_field(
                merged.page,
                requirement_rules.page,
                scope="page",
                field_name=field_name,
                report=report,
                reference=reference,
            )

    for requirement in requirement_rules.paragraphs:
        targets = _paragraph_targets(merged.paragraphs, requirement)
        if not targets:
            copied = deepcopy(requirement)
            if copied.id == "body" and not copied.selector.region_names:
                copied.selector.region_names = ["body"]
            merged.paragraphs.append(copied)
            continue
        for target in targets:
            for field_name in PARAGRAPH_FIELDS:
                _merge_field(
                    target,
                    requirement,
                    scope=target.id,
                    field_name=field_name,
                    report=report,
                    reference=reference,
                )

    for requirement in requirement_rules.sections:
        targets = [
            item
            for item in merged.sections
            if requirement.selector.all_sections
            or set(item.selector.section_numbers)
            & set(requirement.selector.section_numbers)
        ]
        if not targets:
            merged.sections.append(deepcopy(requirement))
            continue
        for target in targets:
            for field_name in SECTION_FIELDS:
                _merge_field(
                    target,
                    requirement,
                    scope=f"section:{target.id}",
                    field_name=field_name,
                    report=report,
                    reference=reference,
                )

    merged.figures = _prefer_explicit(requirement_rules.figures, merged.figures)
    merged.tables = _prefer_explicit(requirement_rules.tables, merged.tables)
    merged.structures = _prefer_explicit(requirement_rules.structures, merged.structures)
    merged.characters = _prefer_explicit(requirement_rules.characters, merged.characters)
    merged.id = f"combined-{reference_rules.id}-{requirement_rules.id}"
    merged.name = f"{reference_rules.name} + {requirement_rules.name}"
    merged.source = {
        "type": "reference_plus_requirements",
        "status": "needs_review",
        "reference_path": reference,
        "reference_source": reference_rules.source,
        "requirements_path": requirement_rules.source.get("path"),
        "requirements_source": requirement_rules.source,
        "evidence_count": len(report.evidence),
        "conflict_count": len(report.conflicts),
        "gap_count": len(report.gaps),
        "warning_count": len(report.warnings),
        "authority_policy": "explicit_conflicts_require_user_choice",
    }
    return merged, report


def _paragraph_targets(
    candidates: list[ParagraphRule],
    requirement: ParagraphRule,
) -> list[ParagraphRule]:
    required_styles = set(requirement.selector.style_names)
    targets = [
        item
        for item in candidates
        if required_styles & set(item.selector.style_names)
    ]
    if requirement.id == "body":
        targets = [
            item
            for item in targets
            if not item.selector.region_names or "body" in item.selector.region_names
        ]
    return targets


def _merge_field(
    target: Any,
    explicit: Any,
    *,
    scope: str,
    field_name: str,
    explicit_field_name: str | None = None,
    explicit_scope: str | None = None,
    report: CompilationReport,
    reference: str,
) -> None:
    source_field = explicit_field_name or field_name
    explicit_value = getattr(explicit, source_field)
    if explicit_value is None:
        return
    template_value = getattr(target, field_name)
    if template_value is None or template_value == explicit_value:
        setattr(target, field_name, explicit_value)
        return
    evidence_id = f"T-{len(report.evidence) + 1:04d}"
    report.evidence.append(
        RuleEvidence(
            id=evidence_id,
            scope=scope,
            field=field_name,
            value=template_value,
            location=reference,
            excerpt=f"参考 DOCX 的 {scope}.{field_name} = {template_value}",
            confidence=1.0,
        )
    )
    explicit_ids = [
        item.id
        for item in report.evidence
        if item.scope in {scope, explicit_scope, getattr(explicit, "id", None)}
        and item.field == source_field
        and item.value == explicit_value
    ]
    report.conflicts.append(
        RuleConflict(
            scope=scope,
            field=field_name,
            values=[template_value, explicit_value],
            evidence_ids=[evidence_id, *explicit_ids],
            message=(
                f"参考 DOCX 与书面要求对 {scope}.{field_name} 的规定不一致；"
                "必须由用户选择本次权威值。"
            ),
        )
    )
    setattr(target, field_name, None)


def _prefer_explicit(explicit: list[Any], learned: list[Any]) -> list[Any]:
    if not explicit:
        return deepcopy(learned)
    result = deepcopy(explicit)
    used = {item.id for item in result}
    for item in learned:
        if item.id not in used:
            result.append(deepcopy(item))
    return result
