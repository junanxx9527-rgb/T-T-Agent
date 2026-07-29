from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from .docx_utils import (
    NAME_TO_ALIGNMENT,
    alignment_name,
    approximately_equal,
    centimeters,
    document_content_fingerprint,
    document_text,
    effective_font_name,
    effective_font_color_hex,
    effective_paragraph_value,
    effective_run_value,
    has_visible_paragraph_borders,
    points,
    remove_paragraph_borders,
    set_font_name,
    set_font_color_hex,
)
from .equation_layout import fix_equation_layouts, inspect_equation_layouts
from .figure_layout import fix_figure_layouts, inspect_figure_layouts
from .header_footer import fix_headers_footers, inspect_headers_footers
from .models import AuditReport, FormatRulePack, Issue, ParagraphRule
from .structure import fix_structure_numbering, inspect_structures
from .table_format import fix_tables, inspect_tables
from .table_content import fix_table_contents, inspect_table_contents
from .table_geometry import fix_table_geometries, inspect_table_geometries
from .table_pagination import fix_table_pagination, inspect_table_pagination


class DocxFormatEngine:
    """Inspect and repair deterministic DOCX formatting rules."""

    def inspect(self, path: str | Path, rules: FormatRulePack) -> AuditReport:
        source = Path(path)
        document = Document(source)
        issues: list[Issue] = []
        self._inspect_sections(document, rules, issues)
        issues.extend(inspect_headers_footers(document, rules.sections))
        self._inspect_paragraphs(document, rules, issues)
        issues.extend(inspect_figure_layouts(document, rules.figures))
        issues.extend(inspect_tables(document, rules.tables))
        issues.extend(inspect_table_contents(document, rules.tables))
        issues.extend(inspect_table_geometries(document, rules.tables))
        issues.extend(inspect_table_pagination(document, rules.tables))
        issues.extend(inspect_structures(document, rules.structures))
        issues.extend(inspect_equation_layouts(document, rules.structures))
        self._inspect_characters(document, rules, issues)
        return AuditReport(
            document=str(source.resolve()),
            rule_pack_id=rules.id,
            rule_pack_version=rules.version,
            issues=issues,
        )

    def fix(
        self,
        source_path: str | Path,
        output_path: str | Path,
        rules: FormatRulePack,
        *,
        allow_text_changes: bool = False,
        allow_structure_changes: bool = False,
        allow_equation_layout_changes: bool = False,
        categories: set[str] | None = None,
    ) -> tuple[AuditReport, AuditReport]:
        source = Path(source_path)
        destination = Path(output_path)
        if source.resolve() == destination.resolve():
            raise ValueError("Output path must differ from source path")

        before = self.inspect(source, rules)
        document = Document(source)
        original_text = document_text(document)
        original_content = document_content_fingerprint(document)
        selected = categories or {
            "page",
            "header_footer",
            "paragraph",
            "figure_layout",
            "typography",
            "table",
            "table_content",
            "table_geometry",
            "table_pagination",
            "structure",
            "equation_layout",
            "character",
        }
        if "page" in selected:
            self._fix_sections(document, rules)
        if "header_footer" in selected:
            fix_headers_footers(document, rules.sections)
        if selected & {"paragraph", "typography"}:
            self._fix_paragraphs(
                document,
                rules,
                fix_layout="paragraph" in selected,
                fix_typography="typography" in selected,
            )
        if "figure_layout" in selected:
            fix_figure_layouts(document, rules.figures)
        if document_text(document) != original_text:
            raise RuntimeError("Safety check failed: document text changed during formatting repair")
        if document_content_fingerprint(document) != original_content:
            raise RuntimeError(
                "Safety check failed: formulas, fields, images, or document structure changed "
                "during formatting repair"
            )
        if "table" in selected:
            fix_tables(document, rules.tables)
        if "table_content" in selected:
            fix_table_contents(document, rules.tables)
            if document_text(document) != original_text:
                raise RuntimeError(
                    "Safety check failed: table content formatting changed document text"
                )
            if document_content_fingerprint(document) != original_content:
                raise RuntimeError(
                    "Safety check failed: table content formatting changed document content"
                )
        if "table_geometry" in selected:
            fix_table_geometries(document, rules.tables)
            if document_text(document) != original_text:
                raise RuntimeError(
                    "Safety check failed: table geometry formatting changed document text"
                )
            if document_content_fingerprint(document) != original_content:
                raise RuntimeError(
                    "Safety check failed: table geometry formatting changed document content"
                )
        if "table_pagination" in selected:
            fix_table_pagination(document, rules.tables)
        if allow_equation_layout_changes and "equation_layout" in selected:
            fix_equation_layouts(document, rules.structures)
        if allow_structure_changes and "structure" in selected:
            fix_structure_numbering(document, rules.structures)
        if allow_text_changes and "character" in selected:
            self._fix_characters(document, rules)
        expected_text = document_text(document)
        expected_content = document_content_fingerprint(document)

        destination.parent.mkdir(parents=True, exist_ok=True)
        document.save(destination)
        reopened = Document(destination)
        if document_text(reopened) != expected_text:
            destination.unlink(missing_ok=True)
            raise RuntimeError("Safety check failed: saved document text differs from source")
        if document_content_fingerprint(reopened) != expected_content:
            destination.unlink(missing_ok=True)
            raise RuntimeError(
                "Safety check failed: saved formulas, fields, images, or document structure "
                "differs from the repaired document"
            )
        after = self.inspect(destination, rules)
        return before, after

    def _inspect_sections(
        self, document: Any, rules: FormatRulePack, issues: list[Issue]
    ) -> None:
        expected = {
            "page_width": rules.page.width_cm,
            "page_height": rules.page.height_cm,
            "top_margin": rules.page.top_cm,
            "bottom_margin": rules.page.bottom_cm,
            "left_margin": rules.page.left_cm,
            "right_margin": rules.page.right_cm,
        }
        for section_index, section in enumerate(document.sections):
            for attribute, expected_cm in expected.items():
                if expected_cm is None:
                    continue
                actual_cm = centimeters(getattr(section, attribute))
                if not approximately_equal(actual_cm, expected_cm, 0.03):
                    issues.append(
                        Issue(
                            code=f"page.{attribute}",
                            category="page",
                            message=f"Section {section_index + 1} {attribute} differs",
                            expected=expected_cm,
                            actual=actual_cm,
                            severity="error",
                            autofix=True,
                            section_index=section_index,
                        )
                    )

    def _inspect_paragraphs(
        self, document: Any, rules: FormatRulePack, issues: list[Issue]
    ) -> None:
        for paragraph_index, paragraph in enumerate(document.paragraphs):
            rule = self._matching_rule(paragraph, rules.paragraphs)
            if rule is None or not paragraph.text.strip():
                continue
            self._inspect_paragraph_layout(paragraph, paragraph_index, rule, issues)
            for run_index, run in enumerate(paragraph.runs):
                if not run.text.strip():
                    continue
                self._inspect_run(run, paragraph_index, run_index, rule, issues)

    def _inspect_paragraph_layout(
        self, paragraph: Any, paragraph_index: int, rule: ParagraphRule, issues: list[Issue]
    ) -> None:
        checks: list[tuple[str, Any, Any, float | None]] = []
        if rule.alignment is not None:
            checks.append(
                (
                    "alignment",
                    alignment_name(effective_paragraph_value(paragraph, "alignment")),
                    rule.alignment,
                    None,
                )
            )
        if rule.line_spacing is not None:
            actual_spacing = effective_paragraph_value(paragraph, "line_spacing")
            actual_spacing = actual_spacing if isinstance(actual_spacing, float) else None
            checks.append(("line_spacing", actual_spacing, rule.line_spacing, 0.01))
        if rule.line_spacing_pt is not None:
            actual_spacing_pt = points(
                effective_paragraph_value(paragraph, "line_spacing")
            )
            checks.append(
                ("line_spacing_pt", actual_spacing_pt, rule.line_spacing_pt, 0.1)
            )
        for attribute, expected in (
            ("space_before", rule.space_before_pt),
            ("space_after", rule.space_after_pt),
        ):
            if expected is not None:
                actual = points(effective_paragraph_value(paragraph, attribute))
                checks.append((attribute, actual, expected, 0.1))
        if rule.first_line_indent_chars is not None:
            actual_chars = self._first_line_indent_chars(paragraph)
            checks.append(
                ("first_line_indent_chars", actual_chars, rule.first_line_indent_chars, 0.01)
            )
        if rule.first_line_indent_pt is not None:
            actual_indent_pt = points(
                effective_paragraph_value(paragraph, "first_line_indent")
            )
            checks.append(
                (
                    "first_line_indent_pt",
                    actual_indent_pt,
                    rule.first_line_indent_pt,
                    0.1,
                )
            )
        if rule.paragraph_borders is not None:
            checks.append(
                (
                    "paragraph_borders",
                    has_visible_paragraph_borders(paragraph),
                    rule.paragraph_borders,
                    None,
                )
            )
        for attribute in (
            "keep_with_next",
            "keep_together",
            "widow_control",
            "page_break_before",
        ):
            expected = getattr(rule, attribute)
            if expected is not None:
                checks.append(
                    (
                        attribute,
                        effective_paragraph_value(paragraph, attribute),
                        expected,
                        None,
                    )
                )

        for name, actual, expected, tolerance in checks:
            equal = actual == expected if tolerance is None else approximately_equal(actual, expected, tolerance)
            if not equal:
                issues.append(
                    Issue(
                        code=f"paragraph.{name}",
                        category="paragraph",
                        message=f"Paragraph {paragraph_index + 1} {name} differs",
                        expected=expected,
                        actual=actual,
                        severity="error",
                        autofix=True,
                        paragraph_index=paragraph_index,
                        rule_id=rule.id,
                    )
                )

    def _inspect_run(
        self,
        run: Any,
        paragraph_index: int,
        run_index: int,
        rule: ParagraphRule,
        issues: list[Issue],
    ) -> None:
        checks = [
            ("font_ascii", effective_font_name(run), rule.font_ascii),
            ("font_east_asia", effective_font_name(run, east_asia=True), rule.font_east_asia),
            ("font_size_pt", points(effective_run_value(run, "size")), rule.font_size_pt),
            ("font_color_hex", effective_font_color_hex(run), rule.font_color_hex),
            ("bold", effective_run_value(run, "bold"), rule.bold),
            ("italic", effective_run_value(run, "italic"), rule.italic),
        ]
        for name, actual, expected in checks:
            if expected is None:
                continue
            equal = (
                approximately_equal(actual, expected, 0.1)
                if name == "font_size_pt"
                else actual == expected
            )
            if not equal:
                issues.append(
                    Issue(
                        code=f"run.{name}",
                        category="typography",
                        message=f"Paragraph {paragraph_index + 1}, run {run_index + 1} {name} differs",
                        expected=expected,
                        actual=actual,
                        severity="error",
                        autofix=True,
                        paragraph_index=paragraph_index,
                        run_index=run_index,
                        rule_id=rule.id,
                    )
                )

    def _inspect_characters(
        self, document: Any, rules: FormatRulePack, issues: list[Issue]
    ) -> None:
        enabled = {rule.kind: rule for rule in rules.characters}
        for paragraph_index, paragraph in enumerate(document.paragraphs):
            text = paragraph.text
            checks = {
                "repeated_spaces": r" {2,}",
                "space_before_chinese_punctuation": r" +[，。；：！？、]",
            }
            for kind, pattern in checks.items():
                rule = enabled.get(kind)
                if rule and re.search(pattern, text):
                    issues.append(
                        Issue(
                            code=f"character.{kind}",
                            category="character",
                            message=f"Paragraph {paragraph_index + 1}: {rule.label}",
                            expected="no match",
                            actual="match",
                            severity=rule.severity,
                            autofix=False,
                            paragraph_index=paragraph_index,
                            rule_id=rule.id,
                        )
                    )

    def _fix_sections(self, document: Any, rules: FormatRulePack) -> None:
        values = {
            "page_width": rules.page.width_cm,
            "page_height": rules.page.height_cm,
            "top_margin": rules.page.top_cm,
            "bottom_margin": rules.page.bottom_cm,
            "left_margin": rules.page.left_cm,
            "right_margin": rules.page.right_cm,
        }
        for section in document.sections:
            for attribute, value in values.items():
                if value is not None:
                    setattr(section, attribute, Cm(value))

    def _fix_paragraphs(
        self,
        document: Any,
        rules: FormatRulePack,
        *,
        fix_layout: bool = True,
        fix_typography: bool = True,
    ) -> None:
        for paragraph in document.paragraphs:
            rule = self._matching_rule(paragraph, rules.paragraphs)
            if rule is None or not paragraph.text.strip():
                continue
            paragraph_format = paragraph.paragraph_format
            if fix_layout and rule.alignment is not None:
                paragraph_format.alignment = NAME_TO_ALIGNMENT[rule.alignment]
            if fix_layout and rule.line_spacing is not None:
                paragraph_format.line_spacing = rule.line_spacing
            if fix_layout and rule.line_spacing_pt is not None:
                paragraph_format.line_spacing = Pt(rule.line_spacing_pt)
            if fix_layout and rule.space_before_pt is not None:
                paragraph_format.space_before = Pt(rule.space_before_pt)
            if fix_layout and rule.space_after_pt is not None:
                paragraph_format.space_after = Pt(rule.space_after_pt)
            if fix_layout and rule.first_line_indent_chars is not None:
                self._set_first_line_indent_chars(paragraph, rule.first_line_indent_chars)
            if fix_layout and rule.first_line_indent_pt is not None:
                paragraph_format.first_line_indent = Pt(rule.first_line_indent_pt)
            if fix_layout and rule.paragraph_borders is False:
                remove_paragraph_borders(paragraph)
            if fix_layout:
                for attribute in (
                    "keep_with_next",
                    "keep_together",
                    "widow_control",
                    "page_break_before",
                ):
                    value = getattr(rule, attribute)
                    if value is not None:
                        setattr(paragraph_format, attribute, value)
            if not fix_typography:
                continue
            for run in paragraph.runs:
                if not run.text.strip():
                    continue
                if rule.font_ascii is not None:
                    set_font_name(run, rule.font_ascii)
                if rule.font_east_asia is not None:
                    set_font_name(run, rule.font_east_asia, east_asia=True)
                if rule.font_size_pt is not None:
                    run.font.size = Pt(rule.font_size_pt)
                if rule.font_color_hex is not None:
                    set_font_color_hex(run, rule.font_color_hex)
                if rule.bold is not None:
                    run.font.bold = rule.bold
                if rule.italic is not None:
                    run.font.italic = rule.italic

    def _fix_characters(self, document: Any, rules: FormatRulePack) -> None:
        enabled = {rule.kind for rule in rules.characters}
        for paragraph in document.paragraphs:
            for run in paragraph.runs:
                replacement = run.text
                if "repeated_spaces" in enabled:
                    replacement = re.sub(r" {2,}", " ", replacement)
                if "space_before_chinese_punctuation" in enabled:
                    replacement = re.sub(r" +([，。；：！？、])", r"\1", replacement)
                run.text = replacement

    @staticmethod
    def _matching_rule(paragraph: Any, rules: list[ParagraphRule]) -> ParagraphRule | None:
        for rule in rules:
            style_match = paragraph.style.name in rule.selector.style_names
            pattern_match = bool(
                rule.selector.text_pattern
                and re.search(rule.selector.text_pattern, paragraph.text)
            )
            if style_match or pattern_match:
                return rule
        return None

    @staticmethod
    def _first_line_indent_chars(paragraph: Any) -> float | None:
        p_pr = paragraph._p.pPr
        if p_pr is None or p_pr.ind is None:
            return None
        raw = p_pr.ind.get(qn("w:firstLineChars"))
        return None if raw is None else int(raw) / 100

    @staticmethod
    def _set_first_line_indent_chars(paragraph: Any, chars: float) -> None:
        ind = paragraph._p.get_or_add_pPr().get_or_add_ind()
        ind.set(qn("w:firstLineChars"), str(round(chars * 100)))
        for attribute in ("w:firstLine", "w:hanging", "w:hangingChars"):
            ind.attrib.pop(qn(attribute), None)
