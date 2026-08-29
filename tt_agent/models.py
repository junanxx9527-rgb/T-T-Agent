from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class PageRule:
    width_cm: float | None = None
    height_cm: float | None = None
    top_cm: float | None = None
    bottom_cm: float | None = None
    left_cm: float | None = None
    right_cm: float | None = None
    update_fields_on_open: bool | None = None


@dataclass(slots=True)
class SectionSelector:
    all_sections: bool = False
    section_numbers: list[int] = field(default_factory=list)


@dataclass(slots=True)
class SectionRule:
    id: str
    label: str
    selector: SectionSelector
    page_width_cm: float | None = None
    page_height_cm: float | None = None
    top_margin_cm: float | None = None
    bottom_margin_cm: float | None = None
    left_margin_cm: float | None = None
    right_margin_cm: float | None = None
    header_distance_cm: float | None = None
    footer_distance_cm: float | None = None
    different_first_page: bool | None = None
    page_number_required: bool | None = None
    page_number_format: str | None = None
    page_number_start: int | None = None
    page_number_position: str | None = None
    severity: str = "error"


@dataclass(slots=True)
class FigureSelector:
    all_figures: bool = False
    caption_pattern: str | None = None


@dataclass(slots=True)
class FigureRule:
    id: str
    label: str
    selector: FigureSelector
    width_cm: float | None = None
    max_width_cm: float | None = None
    alignment: str | None = None
    preserve_aspect_ratio: bool = True
    severity: str = "error"


@dataclass(slots=True)
class ParagraphSelector:
    style_names: list[str] = field(default_factory=list)
    text_pattern: str | None = None
    section_numbers: list[int] = field(default_factory=list)
    region_names: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ParagraphRule:
    id: str
    label: str
    selector: ParagraphSelector
    font_ascii: str | None = None
    font_east_asia: str | None = None
    font_size_pt: float | None = None
    font_color_hex: str | None = None
    bold: bool | None = None
    italic: bool | None = None
    alignment: str | None = None
    line_spacing: float | None = None
    line_spacing_pt: float | None = None
    space_before_pt: float | None = None
    space_after_pt: float | None = None
    left_indent_pt: float | None = None
    right_tab_stop_pt: float | None = None
    right_tab_leader: str | None = None
    first_line_indent_chars: float | None = None
    first_line_indent_pt: float | None = None
    number_separator_spaces: int | None = None
    sync_style_layout: bool = False
    paragraph_borders: bool | None = None
    keep_with_next: bool | None = None
    keep_together: bool | None = None
    widow_control: bool | None = None
    page_break_before: bool | None = None


@dataclass(slots=True)
class CharacterRule:
    id: str
    label: str
    kind: str
    severity: str = "warning"


@dataclass(slots=True)
class StructuralRule:
    id: str
    label: str
    kind: str
    position: str | None = None
    numbering: str | None = None
    start_at: int = 1
    chapter_heading_pattern: str | None = None
    severity: str = "error"


@dataclass(slots=True)
class TableRule:
    id: str
    label: str
    kind: str
    header_rows: int | None = None
    top_border_pt: float | None = None
    header_bottom_border_pt: float | None = None
    bottom_border_pt: float | None = None
    repeat_header: bool | None = None
    allow_row_break_across_pages: bool | None = None
    keep_caption_with_table: bool | None = None
    table_alignment: str | None = None
    cell_vertical_alignment: str | None = None
    paragraph_alignment: str | None = None
    header_alignment: str | None = None
    body_alignment: str | None = None
    font_ascii: str | None = None
    font_east_asia: str | None = None
    font_size_pt: float | None = None
    bold: bool | None = None
    header_bold: bool | None = None
    body_bold: bool | None = None
    caption_pattern: str | None = None
    table_width_cm: float | None = None
    column_widths_cm: list[float] = field(default_factory=list)
    autofit: bool | None = None
    cell_margin_top_cm: float | None = None
    cell_margin_bottom_cm: float | None = None
    cell_margin_left_cm: float | None = None
    cell_margin_right_cm: float | None = None
    severity: str = "error"


@dataclass(slots=True)
class FormatRulePack:
    schema_version: str
    id: str
    name: str
    version: str
    source: dict[str, Any] = field(default_factory=dict)
    page: PageRule = field(default_factory=PageRule)
    sections: list[SectionRule] = field(default_factory=list)
    figures: list[FigureRule] = field(default_factory=list)
    paragraphs: list[ParagraphRule] = field(default_factory=list)
    tables: list[TableRule] = field(default_factory=list)
    structures: list[StructuralRule] = field(default_factory=list)
    characters: list[CharacterRule] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FormatRulePack":
        page = PageRule(**data.get("page", {}))
        sections = []
        for item in data.get("sections", []):
            item = dict(item)
            item["selector"] = SectionSelector(**item.get("selector", {}))
            sections.append(SectionRule(**item))
        figures = []
        for item in data.get("figures", []):
            item = dict(item)
            item["selector"] = FigureSelector(**item.get("selector", {}))
            figures.append(FigureRule(**item))
        paragraphs = []
        for item in data.get("paragraphs", []):
            item = dict(item)
            item["selector"] = ParagraphSelector(**item.get("selector", {}))
            paragraphs.append(ParagraphRule(**item))
        characters = [CharacterRule(**item) for item in data.get("characters", [])]
        tables = [TableRule(**item) for item in data.get("tables", [])]
        structures = [StructuralRule(**item) for item in data.get("structures", [])]
        return cls(
            schema_version=data["schema_version"],
            id=data["id"],
            name=data["name"],
            version=data["version"],
            source=data.get("source", {}),
            page=page,
            sections=sections,
            figures=figures,
            paragraphs=paragraphs,
            tables=tables,
            structures=structures,
            characters=characters,
        )


@dataclass(slots=True)
class Issue:
    code: str
    category: str
    message: str
    expected: Any
    actual: Any
    severity: str
    autofix: bool
    paragraph_index: int | None = None
    run_index: int | None = None
    section_index: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    cell_index: int | None = None
    figure_index: int | None = None
    block_index: int | None = None
    rule_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AuditReport:
    document: str
    rule_pack_id: str
    rule_pack_version: str
    issues: list[Issue]
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def issue_count(self) -> int:
        return len(self.issues)

    @property
    def autofix_count(self) -> int:
        return sum(issue.autofix for issue in self.issues)

    def to_dict(self) -> dict[str, Any]:
        return {
            "document": self.document,
            "rule_pack_id": self.rule_pack_id,
            "rule_pack_version": self.rule_pack_version,
            "created_at": self.created_at,
            "summary": {
                "issue_count": self.issue_count,
                "autofix_count": self.autofix_count,
                "manual_review_count": self.issue_count - self.autofix_count,
            },
            "issues": [issue.to_dict() for issue in self.issues],
        }
