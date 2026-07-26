from __future__ import annotations

from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from .models import Issue, TableRule


TABLE_BORDER_SIDES = ("top", "left", "bottom", "right", "insideH", "insideV")
CELL_BORDER_SIDES = (
    "top",
    "left",
    "bottom",
    "right",
    "start",
    "end",
    "insideH",
    "insideV",
    "tl2br",
    "tr2bl",
)


def inspect_tables(document: Any, rules: list[TableRule]) -> list[Issue]:
    issues: list[Issue] = []
    for rule in rules:
        if rule.kind != "three_line":
            continue
        for table_index, table in enumerate(document.tables):
            issues.extend(_inspect_three_line_table(table, table_index, rule))
    return issues


def fix_tables(document: Any, rules: list[TableRule]) -> None:
    for rule in rules:
        if rule.kind != "three_line" or not _has_complete_rule(rule):
            continue
        for table in document.tables:
            _fix_three_line_table(table, rule)


def _inspect_three_line_table(table: Any, table_index: int, rule: TableRule) -> list[Issue]:
    issues: list[Issue] = []
    if rule.header_rows is None:
        issues.append(
            Issue(
                code="table.three_line.header_rows.unspecified",
                category="table",
                message=f"Table {table_index + 1} requires an exact header row count",
                expected="user-specified header row count",
                actual=None,
                severity=rule.severity,
                autofix=False,
                table_index=table_index,
                rule_id=rule.id,
            )
        )
        for field_name in (
            "top_border_pt",
            "header_bottom_border_pt",
            "bottom_border_pt",
        ):
            if getattr(rule, field_name) is None:
                issues.append(_missing_width_issue(table_index, rule, field_name))
        return issues
    if len(table.rows) < rule.header_rows:
        issues.append(
            Issue(
                code="table.three_line.header_rows",
                category="table",
                message=f"Table {table_index + 1} has fewer rows than the configured header",
                expected=rule.header_rows,
                actual=len(table.rows),
                severity=rule.severity,
                autofix=False,
                table_index=table_index,
                rule_id=rule.id,
            )
        )
        return issues

    widths = (
        ("top_border_pt", "top", rule.top_border_pt),
        ("bottom_border_pt", "bottom", rule.bottom_border_pt),
    )
    borders = _child(table._tbl.tblPr, "tblBorders")
    for field_name, side, expected in widths:
        actual = _border_width(_child(borders, side))
        if expected is None:
            issues.append(_missing_width_issue(table_index, rule, field_name))
        elif actual != _normalized_width(expected):
            issues.append(
                _border_issue(
                    table_index,
                    rule,
                    f"table.three_line.{side}",
                    f"Table {table_index + 1} {side} border differs",
                    expected,
                    actual,
                )
            )

    expected_header = rule.header_bottom_border_pt
    header_widths = [
        _border_width(_child(_child(cell._tc.tcPr, "tcBorders"), "bottom"))
        for row in table.rows[: rule.header_rows]
        for cell in row.cells
    ]
    if expected_header is None:
        issues.append(_missing_width_issue(table_index, rule, "header_bottom_border_pt"))
    elif any(width != _normalized_width(expected_header) for width in header_widths):
        issues.append(
            _border_issue(
                table_index,
                rule,
                "table.three_line.header_bottom",
                f"Table {table_index + 1} header separator differs",
                expected_header,
                header_widths,
            )
        )

    extras = _visible_extra_borders(table, rule.header_rows)
    if extras:
        issues.append(
            Issue(
                code="table.three_line.extra_borders",
                category="table",
                message=f"Table {table_index + 1} contains borders outside the three-line layout",
                expected="no vertical, internal, or diagonal borders",
                actual=extras,
                severity=rule.severity,
                autofix=_has_complete_rule(rule),
                table_index=table_index,
                rule_id=rule.id,
            )
        )
    return issues


def _fix_three_line_table(table: Any, rule: TableRule) -> None:
    borders = _get_or_add_borders(table._tbl.tblPr, "tblBorders")
    for child in list(borders):
        borders.remove(child)
    for side in TABLE_BORDER_SIDES:
        element = OxmlElement(f"w:{side}")
        borders.append(element)
        if side == "top":
            _set_border(element, rule.top_border_pt)
        elif side == "bottom":
            _set_border(element, rule.bottom_border_pt)
        else:
            _set_nil(element)

    for row_index, row in enumerate(table.rows):
        for cell in row.cells:
            cell_borders = _child(cell._tc.tcPr, "tcBorders")
            if cell_borders is not None:
                for side in CELL_BORDER_SIDES:
                    element = _child(cell_borders, side)
                    if element is not None:
                        cell_borders.remove(element)
            if row_index == rule.header_rows - 1:
                cell_borders = _get_or_add_borders(cell._tc.tcPr, "tcBorders")
                _set_border(
                    _get_or_add(cell_borders, "bottom"),
                    rule.header_bottom_border_pt,
                )


def _visible_extra_borders(table: Any, header_rows: int) -> list[str]:
    extras: list[str] = []
    table_borders = _child(table._tbl.tblPr, "tblBorders")
    for side in ("left", "right", "insideH", "insideV"):
        element = _child(table_borders, side)
        if element is None or element.get(qn("w:val")) not in {"nil", "none"}:
            state = "inherited-or-unspecified" if element is None else element.get(qn("w:val"))
            extras.append(f"table:{side}:{state}")
    for row_index, row in enumerate(table.rows):
        for cell_index, cell in enumerate(row.cells):
            cell_borders = _child(cell._tc.tcPr, "tcBorders")
            for side in CELL_BORDER_SIDES:
                if side == "bottom" and row_index == header_rows - 1:
                    continue
                if _is_visible(_child(cell_borders, side)):
                    extras.append(f"row:{row_index + 1}:cell:{cell_index + 1}:{side}")
    return extras


def _missing_width_issue(table_index: int, rule: TableRule, field_name: str) -> Issue:
    return Issue(
        code=f"table.three_line.{field_name}.unspecified",
        category="table",
        message=f"Table {table_index + 1} requires an exact {field_name} value",
        expected="user-specified point value",
        actual=None,
        severity=rule.severity,
        autofix=False,
        table_index=table_index,
        rule_id=rule.id,
    )


def _border_issue(
    table_index: int,
    rule: TableRule,
    code: str,
    message: str,
    expected: float,
    actual: Any,
) -> Issue:
    return Issue(
        code=code,
        category="table",
        message=message,
        expected=_normalized_width(expected),
        actual=actual,
        severity=rule.severity,
        autofix=True,
        table_index=table_index,
        rule_id=rule.id,
    )


def _has_complete_rule(rule: TableRule) -> bool:
    return all(
        value is not None
        for value in (
            rule.header_rows,
            rule.top_border_pt,
            rule.header_bottom_border_pt,
            rule.bottom_border_pt,
        )
    )


def _normalized_width(value: float) -> float:
    return round(round(value * 8) / 8, 3)


def _border_width(element: Any | None) -> float | None:
    if not _is_visible(element):
        return None
    raw = element.get(qn("w:sz"))
    return None if raw is None else round(int(raw) / 8, 3)


def _is_visible(element: Any | None) -> bool:
    if element is None:
        return False
    return element.get(qn("w:val"), "single") not in {"nil", "none"}


def _set_border(element: Any, width_pt: float | None) -> None:
    if width_pt is None:
        raise ValueError("A precise border width is required")
    if not 0.25 <= width_pt <= 12 or abs(width_pt * 8 - round(width_pt * 8)) > 1e-9:
        raise ValueError("DOCX border width must be 0.25-12 pt in 0.125 pt increments")
    element.set(qn("w:val"), "single")
    element.set(qn("w:sz"), str(round(width_pt * 8)))
    element.set(qn("w:space"), "0")
    element.set(qn("w:color"), "auto")


def _set_nil(element: Any) -> None:
    element.set(qn("w:val"), "nil")
    for attribute in ("w:sz", "w:space", "w:color"):
        element.attrib.pop(qn(attribute), None)


def _child(parent: Any | None, local_name: str) -> Any | None:
    return None if parent is None else parent.find(qn(f"w:{local_name}"))


def _get_or_add(parent: Any, local_name: str) -> Any:
    element = _child(parent, local_name)
    if element is None:
        element = OxmlElement(f"w:{local_name}")
        parent.append(element)
    return element


def _get_or_add_borders(parent: Any, local_name: str) -> Any:
    element = _child(parent, local_name)
    if element is not None:
        return element
    element = OxmlElement(f"w:{local_name}")
    if local_name == "tblBorders":
        parent.insert_element_before(
            element,
            "w:shd",
            "w:tblLayout",
            "w:tblCellMar",
            "w:tblLook",
            "w:tblPrChange",
        )
    else:
        parent.insert_element_before(
            element,
            "w:shd",
            "w:noWrap",
            "w:tcMar",
            "w:textDirection",
            "w:tcFitText",
            "w:vAlign",
            "w:hideMark",
            "w:headers",
            "w:cellIns",
            "w:cellDel",
            "w:cellMerge",
            "w:tcPrChange",
        )
    return element
