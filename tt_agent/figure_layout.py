from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from docx.enum.shape import WD_INLINE_SHAPE
from docx.shape import InlineShape
from docx.shared import Cm

from .docx_utils import (
    NAME_TO_ALIGNMENT,
    alignment_name,
    approximately_equal,
    effective_paragraph_value,
)
from .models import FigureRule, Issue


EMU_PER_CM = 360000
WIDTH_TOLERANCE_CM = 0.02


@dataclass(slots=True)
class FigureCandidate:
    index: int
    paragraph_index: int
    paragraph: Any
    inline_nodes: list[Any]
    anchor_count: int
    legacy_count: int
    caption: str | None

    @property
    def is_safe_inline_picture(self) -> bool:
        if (
            len(self.inline_nodes) != 1
            or self.anchor_count
            or self.legacy_count
            or self.paragraph.text.strip()
        ):
            return False
        try:
            return InlineShape(self.inline_nodes[0]).type in {
                WD_INLINE_SHAPE.PICTURE,
                WD_INLINE_SHAPE.LINKED_PICTURE,
            }
        except (AttributeError, KeyError, TypeError):
            return False


def inspect_figure_layouts(document: Any, rules: list[FigureRule]) -> list[Issue]:
    issues: list[Issue] = []
    for candidate in figure_candidates(document):
        rule = matching_figure_rule(candidate, rules)
        if rule is None or not _rule_has_effect(rule):
            continue
        if not candidate.is_safe_inline_picture:
            issues.append(_unsupported_issue(candidate, rule))
            continue
        shape = InlineShape(candidate.inline_nodes[0])
        width_cm = shape.width / EMU_PER_CM
        if rule.width_cm is not None and not approximately_equal(
            width_cm, rule.width_cm, WIDTH_TOLERANCE_CM
        ):
            issues.append(
                _issue(
                    candidate,
                    rule,
                    "width",
                    "图片宽度与规则不符",
                    rule.width_cm,
                    round(width_cm, 3),
                )
            )
        if rule.max_width_cm is not None and width_cm > rule.max_width_cm + WIDTH_TOLERANCE_CM:
            issues.append(
                _issue(
                    candidate,
                    rule,
                    "max_width",
                    "图片宽度超过上限",
                    rule.max_width_cm,
                    round(width_cm, 3),
                )
            )
        if rule.alignment is not None:
            actual = alignment_name(
                effective_paragraph_value(candidate.paragraph, "alignment")
            )
            if actual != rule.alignment:
                issues.append(
                    _issue(
                        candidate,
                        rule,
                        "alignment",
                        "图片所在段落的对齐方式与规则不符",
                        rule.alignment,
                        actual,
                    )
                )
    return issues


def fix_figure_layouts(document: Any, rules: list[FigureRule]) -> None:
    for candidate in figure_candidates(document):
        rule = matching_figure_rule(candidate, rules)
        if rule is None or not _rule_has_effect(rule) or not candidate.is_safe_inline_picture:
            continue
        shape = InlineShape(candidate.inline_nodes[0])
        current_width = int(shape.width)
        target_width: int | None = None
        if rule.width_cm is not None:
            target_width = int(Cm(rule.width_cm))
        elif rule.max_width_cm is not None and (
            current_width / EMU_PER_CM > rule.max_width_cm + WIDTH_TOLERANCE_CM
        ):
            target_width = int(Cm(rule.max_width_cm))
        if target_width is not None and target_width != current_width:
            current_height = int(shape.height)
            if rule.preserve_aspect_ratio and current_width > 0 and current_height > 0:
                shape.height = int(round(current_height * target_width / current_width))
            shape.width = target_width
        if rule.alignment is not None:
            candidate.paragraph.alignment = NAME_TO_ALIGNMENT[rule.alignment]


def figure_candidates(document: Any) -> list[FigureCandidate]:
    candidates: list[FigureCandidate] = []
    paragraphs = list(document.paragraphs)
    for paragraph_index, paragraph in enumerate(paragraphs):
        inline_nodes = list(paragraph._p.xpath(".//wp:inline"))
        anchors = paragraph._p.xpath(".//wp:anchor")
        legacy = paragraph._p.xpath(".//w:pict")
        if not inline_nodes and not anchors and not legacy:
            continue
        candidates.append(
            FigureCandidate(
                index=len(candidates),
                paragraph_index=paragraph_index,
                paragraph=paragraph,
                inline_nodes=inline_nodes,
                anchor_count=len(anchors),
                legacy_count=len(legacy),
                caption=_adjacent_caption(paragraphs, paragraph_index),
            )
        )
    return candidates


def matching_figure_rule(
    candidate: FigureCandidate, rules: list[FigureRule]
) -> FigureRule | None:
    explicit = [
        rule
        for rule in rules
        if rule.selector.caption_pattern
        and candidate.caption
        and re.search(rule.selector.caption_pattern, candidate.caption)
    ]
    if explicit:
        return explicit[-1]
    return next((rule for rule in rules if rule.selector.all_figures), None)


def _adjacent_caption(paragraphs: list[Any], index: int) -> str | None:
    for adjacent in (index + 1, index - 1):
        if 0 <= adjacent < len(paragraphs):
            text = paragraphs[adjacent].text.strip()
            if re.match(r"^(?:图|Figure\s*)\s*[0-9一二三四五六七八九十]", text, re.IGNORECASE):
                return text
    return None


def _rule_has_effect(rule: FigureRule) -> bool:
    return rule.width_cm is not None or rule.max_width_cm is not None or rule.alignment is not None


def _unsupported_issue(candidate: FigureCandidate, rule: FigureRule) -> Issue:
    kinds = []
    if candidate.anchor_count:
        kinds.append("浮动对象")
    if candidate.legacy_count:
        kinds.append("旧式图片对象")
    if len(candidate.inline_nodes) > 1:
        kinds.append("同段多图")
    if candidate.paragraph.text.strip():
        kinds.append("图文混排")
    if len(candidate.inline_nodes) == 1:
        try:
            if InlineShape(candidate.inline_nodes[0]).type not in {
                WD_INLINE_SHAPE.PICTURE,
                WD_INLINE_SHAPE.LINKED_PICTURE,
            }:
                kinds.append("非图片内嵌对象")
        except (AttributeError, KeyError, TypeError):
            kinds.append("无法识别的内嵌对象")
    return Issue(
        code="figure_layout.unsupported",
        category="figure_layout",
        message=f"图片 {candidate.index + 1} 需要人工处理：{'、'.join(dict.fromkeys(kinds)) or '对象结构不明确'}",
        expected="单张内嵌图片段落",
        actual=kinds or "ambiguous",
        severity=rule.severity,
        autofix=False,
        paragraph_index=candidate.paragraph_index,
        figure_index=candidate.index,
        rule_id=rule.id,
    )


def _issue(
    candidate: FigureCandidate,
    rule: FigureRule,
    suffix: str,
    message: str,
    expected: Any,
    actual: Any,
) -> Issue:
    return Issue(
        code=f"figure_layout.{suffix}",
        category="figure_layout",
        message=f"图片 {candidate.index + 1}：{message}",
        expected=expected,
        actual=actual,
        severity=rule.severity,
        autofix=True,
        paragraph_index=candidate.paragraph_index,
        figure_index=candidate.index,
        rule_id=rule.id,
    )
