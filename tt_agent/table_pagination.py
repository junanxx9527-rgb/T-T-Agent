from __future__ import annotations

from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from .models import Issue, TableRule
from .structure import CAPTION_PATTERNS


FALSE_VALUES = {"0", "false", "off"}


def inspect_table_pagination(document: Any, rules: list[TableRule]) -> list[Issue]:
    issues: list[Issue] = []
    for rule in rules:
        if rule.kind != "pagination":
            continue
        for table_index, table in enumerate(document.tables):
            issues.extend(_inspect_table(document, table, table_index, rule))
    return issues


def fix_table_pagination(document: Any, rules: list[TableRule]) -> None:
    for rule in rules:
        if rule.kind != "pagination":
            continue
        for table in document.tables:
            _fix_table(document, table, rule)


def _inspect_table(document: Any, table: Any, table_index: int, rule: TableRule) -> list[Issue]:
    issues: list[Issue] = []
    if rule.repeat_header is not None:
        if rule.repeat_header and rule.header_rows is None:
            issues.append(
                _issue(
                    table_index,
                    rule,
                    "header_rows.unspecified",
                    "跨页重复表头需要明确表头行数",
                    "user-specified header row count",
                    None,
                    False,
                )
            )
        elif rule.header_rows is not None and len(table.rows) < rule.header_rows:
            issues.append(
                _issue(
                    table_index,
                    rule,
                    "header_rows",
                    "表格行数少于规则声明的表头行数",
                    rule.header_rows,
                    len(table.rows),
                    False,
                )
            )
        else:
            repeated = [_row_property(row, "tblHeader") for row in table.rows]
            expected = [
                bool(rule.repeat_header and index < (rule.header_rows or 0))
                for index in range(len(table.rows))
            ]
            if repeated != expected:
                issues.append(
                    _issue(
                        table_index,
                        rule,
                        "repeat_header",
                        "跨页重复表头设置不符合规则",
                        expected,
                        repeated,
                        True,
                    )
                )

    if rule.allow_row_break_across_pages is not None:
        actual = [not _row_property(row, "cantSplit") for row in table.rows]
        expected = [rule.allow_row_break_across_pages] * len(table.rows)
        if actual != expected:
            issues.append(
                _issue(
                    table_index,
                    rule,
                    "row_break",
                    "表格行的跨页断行设置不符合规则",
                    expected,
                    actual,
                    True,
                )
            )

    if rule.keep_caption_with_table is not None:
        caption = _preceding_table_caption(document, table)
        if caption is not None:
            actual = _paragraph_property(caption, "keepNext")
            if actual != rule.keep_caption_with_table:
                paragraph_index = _paragraph_index(document, caption)
                issue = _issue(
                    table_index,
                    rule,
                    "keep_caption",
                    "表题与后续表格的同页设置不符合规则",
                    rule.keep_caption_with_table,
                    actual,
                    True,
                )
                issue.paragraph_index = paragraph_index
                issues.append(issue)
    return issues


def _fix_table(document: Any, table: Any, rule: TableRule) -> None:
    if rule.repeat_header is not None and (
        not rule.repeat_header
        or (rule.header_rows is not None and len(table.rows) >= rule.header_rows)
    ):
        for index, row in enumerate(table.rows):
            _set_row_property(
                row,
                "tblHeader",
                bool(rule.repeat_header and index < (rule.header_rows or 0)),
            )
    if rule.allow_row_break_across_pages is not None:
        for row in table.rows:
            _set_row_property(row, "cantSplit", not rule.allow_row_break_across_pages)
    if rule.keep_caption_with_table is not None:
        caption = _preceding_table_caption(document, table)
        if caption is not None:
            _set_paragraph_property(caption, "keepNext", rule.keep_caption_with_table)


def _preceding_table_caption(document: Any, table: Any) -> Paragraph | None:
    previous = table._tbl.getprevious()
    if previous is None or previous.tag != qn("w:p"):
        return None
    paragraph = Paragraph(previous, document._body)
    return paragraph if CAPTION_PATTERNS["table_caption"].search(paragraph.text) else None


def _paragraph_index(document: Any, paragraph: Paragraph) -> int | None:
    target = paragraph._p
    return next(
        (index for index, item in enumerate(document.paragraphs) if item._p is target),
        None,
    )


def _row_property(row: Any, name: str) -> bool:
    tr_pr = row._tr.trPr
    element = tr_pr.find(qn(f"w:{name}")) if tr_pr is not None else None
    return _on_off(element)


def _paragraph_property(paragraph: Paragraph, name: str) -> bool:
    p_pr = paragraph._p.pPr
    element = p_pr.find(qn(f"w:{name}")) if p_pr is not None else None
    return _on_off(element)


def _on_off(element: Any | None) -> bool:
    if element is None:
        return False
    value = element.get(qn("w:val"))
    return value is None or value.lower() not in FALSE_VALUES


def _set_row_property(row: Any, name: str, enabled: bool) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    element = tr_pr.find(qn(f"w:{name}"))
    if enabled:
        if element is None:
            element = OxmlElement(f"w:{name}")
            tr_pr.append(element)
        element.attrib.pop(qn("w:val"), None)
    elif element is not None:
        tr_pr.remove(element)


def _set_paragraph_property(paragraph: Paragraph, name: str, enabled: bool) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    element = p_pr.find(qn(f"w:{name}"))
    if enabled:
        if element is None:
            element = OxmlElement(f"w:{name}")
            p_pr.append(element)
        element.attrib.pop(qn("w:val"), None)
    elif element is not None:
        p_pr.remove(element)


def _issue(
    table_index: int,
    rule: TableRule,
    suffix: str,
    message: str,
    expected: Any,
    actual: Any,
    autofix: bool,
) -> Issue:
    return Issue(
        code=f"table.pagination.{suffix}",
        category="table_pagination",
        message=f"Table {table_index + 1}: {message}",
        expected=expected,
        actual=actual,
        severity=rule.severity,
        autofix=autofix,
        table_index=table_index,
        rule_id=rule.id,
    )
