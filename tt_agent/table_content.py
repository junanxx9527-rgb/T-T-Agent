from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.shared import Pt

from .docx_utils import (
    NAME_TO_ALIGNMENT,
    alignment_name,
    approximately_equal,
    effective_font_name,
    effective_paragraph_value,
    effective_run_value,
    points,
    set_font_name,
)
from .models import Issue, TableRule


TABLE_ALIGNMENT_TO_NAME = {
    WD_TABLE_ALIGNMENT.LEFT: "left",
    WD_TABLE_ALIGNMENT.CENTER: "center",
    WD_TABLE_ALIGNMENT.RIGHT: "right",
}
NAME_TO_TABLE_ALIGNMENT = {value: key for key, value in TABLE_ALIGNMENT_TO_NAME.items()}
VERTICAL_ALIGNMENT_TO_NAME = {
    WD_CELL_VERTICAL_ALIGNMENT.TOP: "top",
    WD_CELL_VERTICAL_ALIGNMENT.CENTER: "center",
    WD_CELL_VERTICAL_ALIGNMENT.BOTTOM: "bottom",
}
NAME_TO_VERTICAL_ALIGNMENT = {
    value: key for key, value in VERTICAL_ALIGNMENT_TO_NAME.items()
}


@dataclass(slots=True)
class CellLocation:
    row_index: int
    cell_index: int
    cell: Any


def inspect_table_contents(document: Any, rules: list[TableRule]) -> list[Issue]:
    issues: list[Issue] = []
    for rule in rules:
        if rule.kind != "content":
            continue
        for table_index, table in enumerate(document.tables):
            issues.extend(_inspect_table(table, table_index, rule))
    return issues


def fix_table_contents(document: Any, rules: list[TableRule]) -> None:
    for rule in rules:
        if rule.kind != "content":
            continue
        for table in document.tables:
            _fix_table(table, rule)


def iter_unique_cells(table: Any) -> Iterator[CellLocation]:
    seen: set[Any] = set()
    for row_index, row in enumerate(table.rows):
        for cell_index, cell in enumerate(row.cells):
            if cell._tc in seen:
                continue
            seen.add(cell._tc)
            yield CellLocation(row_index, cell_index, cell)


def rule_needs_header_rows(rule: TableRule) -> bool:
    return any(
        value is not None
        for value in (
            rule.header_alignment,
            rule.body_alignment,
            rule.header_bold,
            rule.body_bold,
        )
    )


def _inspect_table(table: Any, table_index: int, rule: TableRule) -> list[Issue]:
    issues: list[Issue] = []
    if rule.table_alignment is not None:
        actual = TABLE_ALIGNMENT_TO_NAME.get(table.alignment)
        if actual != rule.table_alignment:
            issues.append(
                _issue(
                    table_index,
                    rule,
                    "table_alignment",
                    "表格整体对齐方式与规则不符",
                    rule.table_alignment,
                    actual,
                )
            )
    if rule_needs_header_rows(rule) and rule.header_rows is None:
        issues.append(
            _issue(
                table_index,
                rule,
                "header_rows.unspecified",
                "表头/表体格式需要明确表头行数",
                "user-specified header row count",
                None,
                autofix=False,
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
                autofix=False,
            )
        )

    header_available = rule.header_rows is not None and len(table.rows) >= rule.header_rows
    for location in iter_unique_cells(table):
        cell = location.cell
        if rule.cell_vertical_alignment is not None:
            actual = VERTICAL_ALIGNMENT_TO_NAME.get(cell.vertical_alignment)
            if actual != rule.cell_vertical_alignment:
                issues.append(
                    _issue(
                        table_index,
                        rule,
                        "cell_vertical_alignment",
                        "单元格垂直对齐方式与规则不符",
                        rule.cell_vertical_alignment,
                        actual,
                        location=location,
                    )
                )
        region = (
            "header"
            if header_available and location.row_index < rule.header_rows
            else "body"
        )
        expected_alignment = _region_value(rule, region, "alignment", header_available)
        expected_bold = _region_value(rule, region, "bold", header_available)
        for paragraph_index, paragraph in enumerate(cell.paragraphs):
            if expected_alignment is not None and _paragraph_has_content(paragraph):
                actual = alignment_name(
                    effective_paragraph_value(paragraph, "alignment")
                )
                if actual != expected_alignment:
                    issues.append(
                        _issue(
                            table_index,
                            rule,
                            f"{region}_alignment",
                            f"{region} 单元格段落对齐方式与规则不符",
                            expected_alignment,
                            actual,
                            location=location,
                            paragraph_index=paragraph_index,
                        )
                    )
            for run_index, run in enumerate(paragraph.runs):
                if not run.text.strip():
                    continue
                checks = (
                    ("font_ascii", effective_font_name(run), rule.font_ascii),
                    (
                        "font_east_asia",
                        effective_font_name(run, east_asia=True),
                        rule.font_east_asia,
                    ),
                    ("font_size_pt", points(effective_run_value(run, "size")), rule.font_size_pt),
                    (f"{region}_bold", effective_run_value(run, "bold"), expected_bold),
                )
                for field_name, actual, expected in checks:
                    if expected is None:
                        continue
                    equal = (
                        approximately_equal(actual, expected, 0.1)
                        if field_name == "font_size_pt"
                        else actual == expected
                    )
                    if not equal:
                        issues.append(
                            _issue(
                                table_index,
                                rule,
                                field_name,
                                f"{region} 单元格文字 {field_name} 与规则不符",
                                expected,
                                actual,
                                location=location,
                                paragraph_index=paragraph_index,
                                run_index=run_index,
                            )
                        )
    return issues


def _fix_table(table: Any, rule: TableRule) -> None:
    if rule.table_alignment is not None:
        table.alignment = NAME_TO_TABLE_ALIGNMENT[rule.table_alignment]
    header_available = rule.header_rows is not None and len(table.rows) >= rule.header_rows
    for location in iter_unique_cells(table):
        cell = location.cell
        if rule.cell_vertical_alignment is not None:
            cell.vertical_alignment = NAME_TO_VERTICAL_ALIGNMENT[
                rule.cell_vertical_alignment
            ]
        region = (
            "header"
            if header_available and location.row_index < rule.header_rows
            else "body"
        )
        expected_alignment = _region_value(rule, region, "alignment", header_available)
        expected_bold = _region_value(rule, region, "bold", header_available)
        for paragraph in cell.paragraphs:
            if expected_alignment is not None and _paragraph_has_content(paragraph):
                paragraph.alignment = NAME_TO_ALIGNMENT[expected_alignment]
            for run in paragraph.runs:
                if not run.text.strip():
                    continue
                if rule.font_ascii is not None:
                    set_font_name(run, rule.font_ascii)
                if rule.font_east_asia is not None:
                    set_font_name(run, rule.font_east_asia, east_asia=True)
                if rule.font_size_pt is not None:
                    run.font.size = Pt(rule.font_size_pt)
                if expected_bold is not None:
                    run.bold = expected_bold


def _region_value(
    rule: TableRule, region: str, field: str, header_available: bool
) -> Any:
    if header_available:
        specific = getattr(rule, f"{region}_{field}")
        if specific is not None:
            return specific
    return getattr(rule, "paragraph_alignment" if field == "alignment" else "bold")


def _paragraph_has_content(paragraph: Any) -> bool:
    return bool(paragraph.text.strip() or paragraph._p.xpath(".//w:drawing | .//w:pict"))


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
    paragraph_index: int | None = None,
    run_index: int | None = None,
) -> Issue:
    return Issue(
        code=f"table_content.{suffix}",
        category="table_content",
        message=f"表格 {table_index + 1}：{message}",
        expected=expected,
        actual=actual,
        severity=rule.severity,
        autofix=autofix,
        table_index=table_index,
        row_index=None if location is None else location.row_index,
        cell_index=None if location is None else location.cell_index,
        paragraph_index=paragraph_index,
        run_index=run_index,
        rule_id=rule.id,
    )
