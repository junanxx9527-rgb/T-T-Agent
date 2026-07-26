from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from .models import Issue, StructuralRule
from .structure import EQUATION_NUMBER_PATTERN


@dataclass(slots=True)
class EquationLayout:
    paragraph_index: int
    section_index: int
    center_twips: int
    right_twips: int


def inspect_equation_layouts(document: Any, rules: list[StructuralRule]) -> list[Issue]:
    if not any(rule.kind == "equation_number" and rule.position == "right" for rule in rules):
        return []
    rule = next(
        rule
        for rule in rules
        if rule.kind == "equation_number" and rule.position == "right"
    )
    issues: list[Issue] = []
    for layout, paragraph in _equation_paragraphs(document):
        match = EQUATION_NUMBER_PATTERN.search(paragraph.text)
        if not match:
            continue
        eligibility = _autofix_eligibility(paragraph, match)
        if eligibility is not None:
            issues.append(
                Issue(
                    code="equation_layout.unsupported",
                    category="equation_layout",
                    message="公式布局包含不能安全重排的结构",
                    expected="内联 OMML 公式和普通文本末尾编号",
                    actual=eligibility,
                    severity=rule.severity,
                    autofix=False,
                    paragraph_index=layout.paragraph_index,
                    section_index=layout.section_index,
                    rule_id=rule.id,
                )
            )
            continue
        actual = _layout_state(paragraph)
        expected = {
            "alignment": "left",
            "indent_twips": {
                "left": 0,
                "right": 0,
                "firstLine": 0,
                "start": None,
                "end": None,
                "hanging": None,
                "hangingChars": None,
                "firstLineChars": None,
            },
            "tabs": [
                {"value": "center", "position": layout.center_twips, "leader": "none"},
                {"value": "right", "position": layout.right_twips, "leader": "none"},
            ],
            "sequence": "center-tab, inline-math, right-tab, number",
        }
        if actual != expected:
            issues.append(
                Issue(
                    code="equation_layout.center_right",
                    category="equation_layout",
                    message="公式未按正文区居中且编号未右对齐",
                    expected=expected,
                    actual=actual,
                    severity=rule.severity,
                    autofix=True,
                    paragraph_index=layout.paragraph_index,
                    section_index=layout.section_index,
                    rule_id=rule.id,
                )
            )
    return issues


def fix_equation_layouts(document: Any, rules: list[StructuralRule]) -> None:
    if not any(rule.kind == "equation_number" and rule.position == "right" for rule in rules):
        return
    before_payload = _equation_payload(document)
    before_text = _non_whitespace_document_text(document)
    for layout, paragraph in _equation_paragraphs(document):
        match = EQUATION_NUMBER_PATTERN.search(paragraph.text)
        if not match or _autofix_eligibility(paragraph, match) is not None:
            continue
        _normalize_equation_paragraph(paragraph, match, layout)
    if _equation_payload(document) != before_payload:
        raise RuntimeError("Safety check failed: equation or number content changed during layout repair")
    if _non_whitespace_document_text(document) != before_text:
        raise RuntimeError("Safety check failed: non-whitespace document text changed during equation layout")


def _equation_paragraphs(document: Any):
    section_index = 0
    for paragraph_index, paragraph in enumerate(document.paragraphs):
        if paragraph._p.xpath(".//m:oMath | .//m:oMathPara"):
            section = document.sections[min(section_index, len(document.sections) - 1)]
            usable_twips = round(
                section.page_width.twips
                - section.left_margin.twips
                - section.right_margin.twips
            )
            yield (
                EquationLayout(
                    paragraph_index=paragraph_index,
                    section_index=section_index,
                    center_twips=round(usable_twips / 2),
                    right_twips=usable_twips,
                ),
                paragraph,
            )
        p_pr = paragraph._p.pPr
        if p_pr is not None and p_pr.sectPr is not None:
            section_index += 1


def _autofix_eligibility(paragraph: Any, match: re.Match) -> str | None:
    if paragraph._p.xpath("./m:oMathPara"):
        return "block_omathpara"
    math_elements = paragraph._p.xpath("./m:oMath")
    if not math_elements:
        return "nested_or_missing_inline_math"
    if paragraph._p.xpath(".//w:hyperlink | .//w:fldChar | .//w:instrText"):
        return "field_or_hyperlink"
    if paragraph.text[: match.start()].strip():
        return "non_whitespace_text_before_number"
    number_runs = _number_runs(paragraph, match)
    if not number_runs:
        return "number_not_mappable_to_runs"
    children = list(paragraph._p)
    math_indices = [children.index(element) for element in math_elements]
    number_indices = [children.index(run._r) for run in number_runs if run._r in children]
    if not number_indices or max(math_indices) >= min(number_indices):
        return "number_not_after_inline_math"
    return None


def _number_runs(paragraph: Any, match: re.Match) -> list[Any]:
    start, end = match.span(0)
    cursor = 0
    result = []
    for run in paragraph.runs:
        run_start = cursor
        run_end = cursor + len(run.text)
        cursor = run_end
        if run_end > start and run_start < end:
            result.append(run)
    return result


def _layout_state(paragraph: Any) -> dict[str, Any]:
    p_pr = paragraph._p.pPr
    tabs = []
    if p_pr is not None and p_pr.tabs is not None:
        for tab in p_pr.tabs.findall(qn("w:tab")):
            tabs.append(
                {
                    "value": tab.get(qn("w:val")),
                    "position": int(tab.get(qn("w:pos"), "0")),
                    "leader": tab.get(qn("w:leader"), "none"),
                }
            )
    indents = {
        "left": None,
        "right": None,
        "firstLine": None,
        "start": None,
        "end": None,
        "hanging": None,
        "hangingChars": None,
        "firstLineChars": None,
    }
    if p_pr is not None and p_pr.ind is not None:
        for name in indents:
            value = p_pr.ind.get(qn(f"w:{name}"))
            indents[name] = None if value is None else int(value)
    return {
        "alignment": (
            "left" if paragraph.alignment == WD_ALIGN_PARAGRAPH.LEFT else str(paragraph.alignment)
        ),
        "indent_twips": indents,
        "tabs": tabs,
        "sequence": _tab_sequence(paragraph),
    }


def _tab_sequence(paragraph: Any) -> str:
    children = list(paragraph._p)
    math_elements = paragraph._p.xpath("./m:oMath")
    match = EQUATION_NUMBER_PATTERN.search(paragraph.text)
    if not math_elements or not match:
        return "unsupported"
    number_runs = _number_runs(paragraph, match)
    if not number_runs:
        return "unsupported"
    math_start = min(children.index(element) for element in math_elements)
    math_end = max(children.index(element) for element in math_elements)
    number_index = min(
        (children.index(run._r) for run in number_runs if run._r in children),
        default=-1,
    )
    tab_indices = []
    for child_index, child in enumerate(children):
        if child.tag == qn("w:r"):
            tab_indices.extend(
                child_index for element in child.findall(qn("w:tab"))
            )
    if (
        len(tab_indices) == 2
        and tab_indices[0] < math_start
        and math_end < tab_indices[1] < number_index
    ):
        return "center-tab, inline-math, right-tab, number"
    return "incorrect"


def _normalize_equation_paragraph(paragraph: Any, match: re.Match, layout: EquationLayout) -> None:
    _remove_prefix_whitespace(paragraph, match.start())
    for tab in list(paragraph._p.xpath(".//w:r/w:tab")):
        tab.getparent().remove(tab)

    math_elements = paragraph._p.xpath("./m:oMath")
    number_match = EQUATION_NUMBER_PATTERN.search(paragraph.text)
    if not number_match:
        raise RuntimeError("Equation number disappeared while normalizing whitespace")
    number_runs = _number_runs(paragraph, number_match)
    children = list(paragraph._p)
    first_math = min(math_elements, key=children.index)
    first_number_run = min(
        (run._r for run in number_runs if run._r in children),
        key=children.index,
    )
    paragraph._p.insert(paragraph._p.index(first_math), _tab_run())
    paragraph._p.insert(paragraph._p.index(first_number_run), _tab_run())
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _set_zero_indents(paragraph)
    _set_tab_stops(paragraph, layout.center_twips, layout.right_twips)


def _remove_prefix_whitespace(paragraph: Any, prefix_length: int) -> None:
    cursor = 0
    for run in paragraph.runs:
        text = run.text
        run_start = cursor
        run_end = cursor + len(text)
        cursor = run_end
        remove_count = max(0, min(len(text), prefix_length - run_start))
        if remove_count:
            if text[:remove_count].strip():
                raise RuntimeError("Refusing to remove non-whitespace equation prefix")
            run.text = text[remove_count:]


def _tab_run() -> Any:
    run = OxmlElement("w:r")
    run.append(OxmlElement("w:tab"))
    return run


def _set_zero_indents(paragraph: Any) -> None:
    ind = paragraph._p.get_or_add_pPr().get_or_add_ind()
    ind.set(qn("w:left"), "0")
    ind.set(qn("w:right"), "0")
    ind.set(qn("w:firstLine"), "0")
    for attribute in (
        "w:start",
        "w:end",
        "w:hanging",
        "w:hangingChars",
        "w:firstLineChars",
    ):
        ind.attrib.pop(qn(attribute), None)


def _set_tab_stops(paragraph: Any, center_twips: int, right_twips: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    existing = p_pr.tabs
    if existing is not None:
        p_pr.remove(existing)
    tabs = OxmlElement("w:tabs")
    for value, position in (("center", center_twips), ("right", right_twips)):
        tab = OxmlElement("w:tab")
        tab.set(qn("w:val"), value)
        tab.set(qn("w:pos"), str(position))
        tab.set(qn("w:leader"), "none")
        tabs.append(tab)
    p_pr.insert_element_before(
        tabs,
        "w:suppressAutoHyphens",
        "w:kinsoku",
        "w:wordWrap",
        "w:overflowPunct",
        "w:topLinePunct",
        "w:autoSpaceDE",
        "w:autoSpaceDN",
        "w:bidi",
        "w:adjustRightInd",
        "w:snapToGrid",
        "w:spacing",
        "w:ind",
        "w:contextualSpacing",
        "w:mirrorIndents",
        "w:suppressOverlap",
        "w:jc",
        "w:textDirection",
        "w:textAlignment",
        "w:textboxTightWrap",
        "w:outlineLvl",
        "w:divId",
        "w:cnfStyle",
        "w:rPr",
        "w:sectPr",
        "w:pPrChange",
    )


def _equation_payload(document: Any) -> list[tuple[tuple[str, ...], str]]:
    payload = []
    for paragraph in document.paragraphs:
        if not paragraph._p.xpath(".//m:oMath | .//m:oMathPara"):
            continue
        math_text = tuple(element.text or "" for element in paragraph._p.xpath(".//m:t"))
        ordinary_text = re.sub(r"\s+", "", paragraph.text)
        payload.append((math_text, ordinary_text))
    return payload


def _non_whitespace_document_text(document: Any) -> str:
    parts = [re.sub(r"\s+", "", paragraph.text) for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.extend(re.sub(r"\s+", "", paragraph.text) for paragraph in cell.paragraphs)
    return "\n".join(parts)
