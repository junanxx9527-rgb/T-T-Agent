from __future__ import annotations

import re
from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from .docx_utils import approximately_equal
from .models import Issue, TableRule
from .table_content import CellLocation, iter_unique_cells


TWIPS_PER_CM = 1440 / 2.54
CM_TOLERANCE = 0.02
TABLE_CAPTION = re.compile(
    r"^(?:表|Table\s*)\s*[0-9一二三四五六七八九十]", re.IGNORECASE
)


def inspect_table_geometries(document: Any, rules: list[TableRule]) -> list[Issue]:
    issues: list[Issue] = []
    captions = _table_captions(document)
    for table_index, table in enumerate(document.tables):
        rule = matching_geometry_rule(captions.get(table_index), rules)
        if rule is None or not _rule_has_effect(rule):
            continue
        issues.extend(_inspect_table(table, table_index, rule))
    return issues


def fix_table_geometries(document: Any, rules: list[TableRule]) -> None:
    captions = _table_captions(document)
    for table_index, table in enumerate(document.tables):
        rule = matching_geometry_rule(captions.get(table_index), rules)
        if rule is None or not _rule_has_effect(rule):
            continue
        _fix_table(table, rule)


def matching_geometry_rule(caption: str | None, rules: list[TableRule]) -> TableRule | None:
    explicit = [
        rule
        for rule in rules
        if rule.kind == "geometry"
        and rule.caption_pattern
        and caption
        and re.search(rule.caption_pattern, caption)
    ]
    if explicit:
        return explicit[-1]
    return next(
        (
            rule
            for rule in rules
            if rule.kind == "geometry" and not rule.caption_pattern
        ),
        None,
    )


def table_grid_widths_cm(table: Any) -> list[float]:
    return [round(value / TWIPS_PER_CM, 3) for value in _grid_twips(table)]


def cell_margin_cm(table: Any, cell: Any, side: str) -> float | None:
    aliases = {"left": ("start", "left"), "right": ("end", "right")}
    names = aliases.get(side, (side,))
    tc_mar = cell._tc.tcPr.find(qn("w:tcMar"))
    value = _first_width(tc_mar, names)
    if value is None:
        tbl_mar = table._tbl.tblPr.find(qn("w:tblCellMar"))
        value = _first_width(tbl_mar, names)
    return None if value is None else round(value / TWIPS_PER_CM, 3)


def _inspect_table(table: Any, table_index: int, rule: TableRule) -> list[Issue]:
    issues: list[Issue] = []
    grid = _grid_twips(table)
    needs_widths = rule.table_width_cm is not None or bool(rule.column_widths_cm)
    if needs_widths and not grid:
        issues.append(
            _issue(
                table_index,
                rule,
                "grid.unavailable",
                "表格缺少可用的列网格，无法确定性设置宽度",
                "valid tblGrid",
                None,
                autofix=False,
            )
        )
    elif grid:
        actual_columns = [value / TWIPS_PER_CM for value in grid]
        if rule.column_widths_cm:
            if len(rule.column_widths_cm) != len(actual_columns):
                issues.append(
                    _issue(
                        table_index,
                        rule,
                        "column_count",
                        "列宽数量与表格网格列数不一致",
                        len(rule.column_widths_cm),
                        len(actual_columns),
                        autofix=False,
                    )
                )
            elif any(
                not approximately_equal(actual, expected, CM_TOLERANCE)
                for actual, expected in zip(actual_columns, rule.column_widths_cm)
            ):
                issues.append(
                    _issue(
                        table_index,
                        rule,
                        "column_widths",
                        "表格列宽与规则不符",
                        rule.column_widths_cm,
                        [round(value, 3) for value in actual_columns],
                    )
                )
        if rule.table_width_cm is not None:
            actual_width = sum(actual_columns)
            if not approximately_equal(actual_width, rule.table_width_cm, CM_TOLERANCE):
                issues.append(
                    _issue(
                        table_index,
                        rule,
                        "table_width",
                        "表格总宽度与规则不符",
                        rule.table_width_cm,
                        round(actual_width, 3),
                    )
                )

    expected_autofit = _expected_autofit(rule)
    if expected_autofit is not None and table.autofit != expected_autofit:
        issues.append(
            _issue(
                table_index,
                rule,
                "autofit",
                "表格自动调整设置与规则不符",
                expected_autofit,
                table.autofit,
            )
        )

    margins = (
        ("top", rule.cell_margin_top_cm),
        ("bottom", rule.cell_margin_bottom_cm),
        ("left", rule.cell_margin_left_cm),
        ("right", rule.cell_margin_right_cm),
    )
    for location in iter_unique_cells(table):
        for side, expected in margins:
            if expected is None:
                continue
            actual = cell_margin_cm(table, location.cell, side)
            if not approximately_equal(actual, expected, CM_TOLERANCE):
                issues.append(
                    _issue(
                        table_index,
                        rule,
                        f"cell_margin_{side}",
                        f"单元格{side}内边距与规则不符",
                        expected,
                        actual,
                        location=location,
                    )
                )
    return issues


def _fix_table(table: Any, rule: TableRule) -> None:
    expected_autofit = _expected_autofit(rule)
    if expected_autofit is not None:
        table.autofit = expected_autofit

    grid = _grid_twips(table)
    target: list[int] | None = None
    if rule.column_widths_cm and len(rule.column_widths_cm) == len(grid):
        target = [_cm_to_twips(value) for value in rule.column_widths_cm]
        if rule.table_width_cm is not None:
            target[-1] += _cm_to_twips(rule.table_width_cm) - sum(target)
    elif rule.table_width_cm is not None and grid and sum(grid) > 0:
        total = _cm_to_twips(rule.table_width_cm)
        target = [round(total * value / sum(grid)) for value in grid]
        target[-1] += total - sum(target)
    if target and all(value > 0 for value in target):
        _set_grid_widths(table, target)
        _set_table_width(table, sum(target))
        _set_cell_widths(table, target)

    margins = (
        ("top", rule.cell_margin_top_cm),
        ("bottom", rule.cell_margin_bottom_cm),
        ("start", rule.cell_margin_left_cm),
        ("end", rule.cell_margin_right_cm),
    )
    for location in iter_unique_cells(table):
        for side, value in margins:
            if value is not None:
                _set_cell_margin(location.cell, side, _cm_to_twips(value))


def _expected_autofit(rule: TableRule) -> bool | None:
    if rule.table_width_cm is not None or rule.column_widths_cm:
        return False
    return rule.autofit


def _grid_twips(table: Any) -> list[int]:
    grid = table._tbl.tblGrid
    if grid is None:
        return []
    values = []
    for column in grid.gridCol_lst:
        raw = column.get(qn("w:w"))
        if raw is None:
            return []
        try:
            value = int(raw)
        except ValueError:
            return []
        if value <= 0:
            return []
        values.append(value)
    return values


def _set_grid_widths(table: Any, widths: list[int]) -> None:
    for column, width in zip(table._tbl.tblGrid.gridCol_lst, widths):
        column.set(qn("w:w"), str(width))


def _set_table_width(table: Any, width: int) -> None:
    tbl_pr = table._tbl.tblPr
    element = tbl_pr.find(qn("w:tblW"))
    if element is None:
        element = OxmlElement("w:tblW")
        tbl_pr.insert(0, element)
    element.set(qn("w:type"), "dxa")
    element.set(qn("w:w"), str(width))


def _set_cell_widths(table: Any, widths: list[int]) -> None:
    for row in table._tbl.tr_lst:
        position = row.grid_before
        for cell in row.tc_lst:
            span = cell.grid_span or 1
            if position + span <= len(widths):
                tc_w = cell.get_or_add_tcPr().get_or_add_tcW()
                tc_w.set(qn("w:type"), "dxa")
                tc_w.set(qn("w:w"), str(sum(widths[position : position + span])))
            position += span


def _set_cell_margin(cell: Any, side: str, width: int) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.find(qn("w:tcMar"))
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    aliases = ("left",) if side == "start" else (("right",) if side == "end" else ())
    for alias in aliases:
        old = tc_mar.find(qn(f"w:{alias}"))
        if old is not None:
            tc_mar.remove(old)
    element = tc_mar.find(qn(f"w:{side}"))
    if element is None:
        element = OxmlElement(f"w:{side}")
        tc_mar.append(element)
    element.set(qn("w:type"), "dxa")
    element.set(qn("w:w"), str(width))


def _first_width(parent: Any | None, names: tuple[str, ...]) -> int | None:
    if parent is None:
        return None
    for name in names:
        element = parent.find(qn(f"w:{name}"))
        if element is None:
            continue
        if element.get(qn("w:type"), "dxa") != "dxa":
            return None
        raw = element.get(qn("w:w"))
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            return None
    return None


def _table_captions(document: Any) -> dict[int, str]:
    children = list(document.element.body.iterchildren())
    captions: dict[int, str] = {}
    table_index = 0
    for index, child in enumerate(children):
        if child.tag != qn("w:tbl"):
            continue
        candidates = []
        for adjacent in (index - 1, index + 1):
            if 0 <= adjacent < len(children) and children[adjacent].tag == qn("w:p"):
                candidates.append(Paragraph(children[adjacent], document).text.strip())
        caption = next((text for text in candidates if TABLE_CAPTION.match(text)), None)
        if caption:
            captions[table_index] = caption
        table_index += 1
    return captions


def _rule_has_effect(rule: TableRule) -> bool:
    return any(
        value is not None
        for value in (
            rule.table_width_cm,
            rule.autofit,
            rule.cell_margin_top_cm,
            rule.cell_margin_bottom_cm,
            rule.cell_margin_left_cm,
            rule.cell_margin_right_cm,
        )
    ) or bool(rule.column_widths_cm)


def _cm_to_twips(value: float) -> int:
    return round(value * TWIPS_PER_CM)


def _issue(
    table_index: int,
    rule: TableRule,
    suffix: str,
    message: str,
    expected: Any,
    actual: Any,
    *,
    autofix: bool = True,
    location: CellLocation | None = None,
) -> Issue:
    return Issue(
        code=f"table_geometry.{suffix}",
        category="table_geometry",
        message=f"表格 {table_index + 1}：{message}",
        expected=expected,
        actual=actual,
        severity=rule.severity,
        autofix=autofix,
        table_index=table_index,
        row_index=None if location is None else location.row_index,
        cell_index=None if location is None else location.cell_index,
        rule_id=rule.id,
    )
