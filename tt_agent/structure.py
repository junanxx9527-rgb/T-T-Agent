from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from docx.table import Table
from docx.text.paragraph import Paragraph

from .models import Issue, StructuralRule


CAPTION_PATTERNS = {
    "figure_caption": re.compile(
        r"^\s*(?:图|Figure|Fig\.?)\s*([0-9]+(?:\s*[-.]\s*[0-9]+)?)(?![0-9])",
        re.I,
    ),
    "table_caption": re.compile(
        r"^\s*(?:表|Table)\s*((?:[0-9]+(?:\s*[-.]\s*[0-9]+)?|[IVXLCDM]+))(?![0-9A-Z])",
        re.I,
    ),
}
EQUATION_NUMBER_PATTERN = re.compile(
    r"(?:\(|（)\s*([0-9]+(?:\s*[-.]\s*[0-9]+)?)\s*(?:\)|）)\s*$"
)


@dataclass(slots=True)
class Block:
    index: int
    kind: str
    value: Any
    paragraph_index: int | None = None
    table_index: int | None = None


def inspect_structures(document: Any, rules: list[StructuralRule]) -> list[Issue]:
    blocks = _document_blocks(document)
    issues: list[Issue] = []
    for rule in rules:
        if rule.kind in CAPTION_PATTERNS:
            _inspect_caption_rule(blocks, rule, issues)
        elif rule.kind == "equation_number":
            _inspect_equation_rule(blocks, rule, issues)
    return issues


def fix_structure_numbering(document: Any, rules: list[StructuralRule]) -> None:
    blocks = _document_blocks(document)
    for rule in rules:
        if rule.numbering not in {
            "continuous_arabic",
            "continuous_roman_upper",
            "chapter_hyphen",
            "chapter_decimal",
        }:
            continue
        if rule.kind in CAPTION_PATTERNS:
            objects = _object_blocks(blocks, rule.kind)
            for object_block, expected in _numbering_expectations(blocks, objects, rule):
                if expected is None:
                    continue
                caption = _expected_neighbor(blocks, object_block, rule.position)
                match = _caption_match(caption, rule.kind)
                if match:
                    _replace_number(caption.value, match, expected)
        elif rule.kind == "equation_number":
            equations = [block for block in blocks if _is_equation_block(block)]
            for block, expected in _numbering_expectations(blocks, equations, rule):
                if expected is None:
                    continue
                match = EQUATION_NUMBER_PATTERN.search(block.value.text)
                if match:
                    _replace_number(block.value, match, expected)


def _inspect_caption_rule(
    blocks: list[Block],
    rule: StructuralRule,
    issues: list[Issue],
) -> None:
    used_caption_blocks: set[int] = set()
    objects = _object_blocks(blocks, rule.kind)
    expectations = dict(
        (block.index, expected)
        for block, expected in _numbering_expectations(blocks, objects, rule)
    )
    for object_block in objects:
        caption = _expected_neighbor(blocks, object_block, rule.position)
        match = _caption_match(caption, rule.kind)
        if not match:
            issues.append(
                Issue(
                    code=f"structure.{rule.kind}.position",
                    category="structure",
                    message=f"{rule.label}未位于要求的{_position_label(rule.position)}",
                    expected=rule.position,
                    actual=_block_description(caption),
                    severity=rule.severity,
                    autofix=False,
                    paragraph_index=object_block.paragraph_index,
                    table_index=object_block.table_index,
                    block_index=object_block.index,
                    rule_id=rule.id,
                )
            )
            continue
        used_caption_blocks.add(caption.index)
        if rule.numbering in {
            "continuous_arabic",
            "continuous_roman_upper",
            "chapter_hyphen",
            "chapter_decimal",
        }:
            expected = expectations[object_block.index]
            if expected is None:
                _append_missing_chapter_issue(issues, rule, object_block)
                continue
            actual = _normalize_number_token(match.group(1))
            if actual != expected:
                issues.append(
                    Issue(
                        code=f"structure.{rule.kind}.numbering",
                        category="structure",
                        message=f"{rule.label}编号不连续",
                        expected=expected,
                        actual=actual,
                        severity=rule.severity,
                        autofix=_span_is_editable(caption.value),
                        paragraph_index=caption.paragraph_index,
                        block_index=caption.index,
                        rule_id=rule.id,
                    )
                )

    for block in blocks:
        if block.kind != "paragraph" or block.index in used_caption_blocks:
            continue
        if CAPTION_PATTERNS[rule.kind].search(block.value.text):
            issues.append(
                Issue(
                    code=f"structure.{rule.kind}.orphan",
                    category="structure",
                    message=f"{rule.label}未与对应对象相邻",
                    expected=rule.position,
                    actual="orphan_caption",
                    severity=rule.severity,
                    autofix=False,
                    paragraph_index=block.paragraph_index,
                    block_index=block.index,
                    rule_id=rule.id,
                )
            )


def _inspect_equation_rule(
    blocks: list[Block],
    rule: StructuralRule,
    issues: list[Issue],
) -> None:
    equations = [block for block in blocks if _is_equation_block(block)]
    expectations = dict(
        (block.index, expected)
        for block, expected in _numbering_expectations(blocks, equations, rule)
    )
    for block in equations:
        match = EQUATION_NUMBER_PATTERN.search(block.value.text)
        if not match:
            issues.append(
                Issue(
                    code="structure.equation_number.missing",
                    category="structure",
                    message="公式缺少可识别的右侧编号",
                    expected=expectations[block.index],
                    actual=None,
                    severity=rule.severity,
                    autofix=False,
                    paragraph_index=block.paragraph_index,
                    block_index=block.index,
                    rule_id=rule.id,
                )
            )
            continue
        if rule.numbering in {
            "continuous_arabic",
            "continuous_roman_upper",
            "chapter_hyphen",
            "chapter_decimal",
        }:
            expected = expectations[block.index]
            if expected is None:
                _append_missing_chapter_issue(issues, rule, block)
                continue
            actual = _normalize_number_token(match.group(1))
            if actual != expected:
                issues.append(
                    Issue(
                        code="structure.equation_number.numbering",
                        category="structure",
                        message="公式编号不连续",
                        expected=expected,
                        actual=actual,
                        severity=rule.severity,
                        autofix=_span_is_editable(block.value),
                        paragraph_index=block.paragraph_index,
                        block_index=block.index,
                        rule_id=rule.id,
                    )
                )


def _document_blocks(document: Any) -> list[Block]:
    paragraph_indices = {id(paragraph._p): index for index, paragraph in enumerate(document.paragraphs)}
    table_indices = {id(table._tbl): index for index, table in enumerate(document.tables)}
    blocks: list[Block] = []
    for block_index, child in enumerate(document.element.body.iterchildren()):
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            blocks.append(
                Block(
                    index=block_index,
                    kind="paragraph",
                    value=paragraph,
                    paragraph_index=paragraph_indices.get(id(child)),
                )
            )
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            blocks.append(
                Block(
                    index=block_index,
                    kind="table",
                    value=table,
                    table_index=table_indices.get(id(child)),
                )
            )
    return blocks


def _object_blocks(blocks: list[Block], kind: str) -> list[Block]:
    if kind == "table_caption":
        return [block for block in blocks if block.kind == "table"]
    return [block for block in blocks if _has_drawing(block)]


def _expected_neighbor(
    blocks: list[Block], object_block: Block, position: str | None
) -> Block | None:
    offset = -1 if position == "above" else 1
    target = object_block.index + offset
    return next((block for block in blocks if block.index == target), None)


def _caption_match(block: Block | None, kind: str):
    if block is None or block.kind != "paragraph":
        return None
    return CAPTION_PATTERNS[kind].search(block.value.text)


def _has_drawing(block: Block) -> bool:
    return block.kind == "paragraph" and bool(
        block.value._p.xpath(".//w:drawing | .//w:pict")
    )


def _is_equation_block(block: Block) -> bool:
    return block.kind == "paragraph" and bool(
        block.value._p.xpath(".//m:oMath | .//m:oMathPara")
    )


def _span_is_editable(paragraph: Paragraph) -> bool:
    return "".join(run.text for run in paragraph.runs) == paragraph.text


def _replace_number(paragraph: Paragraph, match: re.Match, value: str) -> bool:
    if not _span_is_editable(paragraph):
        return False
    start, end = match.span(1)
    replacement = value
    cursor = 0
    inserted = False
    for run in paragraph.runs:
        text = run.text
        run_start, run_end = cursor, cursor + len(text)
        cursor = run_end
        if run_end <= start or run_start >= end:
            continue
        local_start = max(0, start - run_start)
        local_end = min(len(text), end - run_start)
        prefix = text[:local_start]
        suffix = text[local_end:]
        if not inserted:
            run.text = prefix + replacement + suffix
            inserted = True
        else:
            run.text = prefix + suffix
    return inserted


def _numbering_expectations(
    blocks: list[Block],
    objects: list[Block],
    rule: StructuralRule,
) -> list[tuple[Block, str | None]]:
    if rule.numbering == "continuous_arabic":
        return [
            (block, str(rule.start_at + ordinal))
            for ordinal, block in enumerate(objects)
        ]
    if rule.numbering == "continuous_roman_upper":
        return [
            (block, _to_roman(rule.start_at + ordinal))
            for ordinal, block in enumerate(objects)
        ]
    if rule.numbering not in {"chapter_hyphen", "chapter_decimal"}:
        return [(block, None) for block in objects]
    object_indices = {block.index for block in objects}
    counters: dict[str, int] = {}
    current_chapter: str | None = None
    expected_by_index: dict[int, str | None] = {}
    separator = "-" if rule.numbering == "chapter_hyphen" else "."
    for block in blocks:
        chapter = _chapter_number(block, rule.chapter_heading_pattern)
        if chapter is not None:
            current_chapter = chapter
        if block.index not in object_indices:
            continue
        if current_chapter is None:
            expected_by_index[block.index] = None
            continue
        ordinal = counters.get(current_chapter, rule.start_at - 1) + 1
        counters[current_chapter] = ordinal
        expected_by_index[block.index] = f"{current_chapter}{separator}{ordinal}"
    return [(block, expected_by_index.get(block.index)) for block in objects]


def _chapter_number(block: Block, custom_pattern: str | None) -> str | None:
    if block.kind != "paragraph":
        return None
    text = block.value.text.strip()
    if custom_pattern:
        match = re.search(custom_pattern, text)
        return _normalize_chapter(match.group(1)) if match else None
    style_name = (block.value.style.name or "").strip().lower()
    is_level_one = style_name in {"heading 1", "标题 1", "标题1"}
    match = re.match(r"^\s*(?:第\s*)?([0-9]+)\s*章", text)
    if match:
        return _normalize_chapter(match.group(1))
    if is_level_one:
        match = re.match(r"^\s*([0-9]+)(?=\s|[.、])", text)
        if match:
            return _normalize_chapter(match.group(1))
    return None


def _normalize_chapter(value: str) -> str:
    return str(int(value))


def _normalize_number_token(value: str) -> str:
    return re.sub(r"\s+", "", value)


def _to_roman(value: int) -> str:
    if not 1 <= value <= 3999:
        raise ValueError("Roman numbering supports values from 1 to 3999")
    numerals = (
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    )
    parts: list[str] = []
    remaining = value
    for number, numeral in numerals:
        count, remaining = divmod(remaining, number)
        parts.append(numeral * count)
    return "".join(parts)


def _append_missing_chapter_issue(
    issues: list[Issue], rule: StructuralRule, block: Block
) -> None:
    issues.append(
        Issue(
            code=f"structure.{rule.kind}.chapter_context",
            category="structure",
            message=f"{rule.label}无法确定所属章号",
            expected="前置一级标题或匹配 chapter_heading_pattern 的章标题",
            actual=None,
            severity=rule.severity,
            autofix=False,
            paragraph_index=block.paragraph_index,
            table_index=block.table_index,
            block_index=block.index,
            rule_id=rule.id,
        )
    )


def _block_description(block: Block | None) -> str:
    if block is None:
        return "document_boundary"
    if block.kind == "table":
        return "table"
    if _has_drawing(block):
        return "figure"
    return block.value.text[:80] or "blank_paragraph"


def _position_label(position: str | None) -> str:
    return {"above": "对象上方", "below": "对象下方", "right": "右侧"}.get(
        position, "指定位置"
    )
