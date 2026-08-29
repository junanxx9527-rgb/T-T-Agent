from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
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
from .header_footer import matching_section_rule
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
        self._inspect_document_settings(document, rules, issues)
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
            self._fix_document_settings(document, rules)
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
        for section_index, section in enumerate(document.sections):
            section_rule = matching_section_rule(rules.sections, section_index + 1)
            expected = {
                "page_width": self._section_value(section_rule, "page_width_cm", rules.page.width_cm),
                "page_height": self._section_value(section_rule, "page_height_cm", rules.page.height_cm),
                "top_margin": self._section_value(section_rule, "top_margin_cm", rules.page.top_cm),
                "bottom_margin": self._section_value(section_rule, "bottom_margin_cm", rules.page.bottom_cm),
                "left_margin": self._section_value(section_rule, "left_margin_cm", rules.page.left_cm),
                "right_margin": self._section_value(section_rule, "right_margin_cm", rules.page.right_cm),
            }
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

    @staticmethod
    def _inspect_document_settings(
        document: Any, rules: FormatRulePack, issues: list[Issue]
    ) -> None:
        expected = rules.page.update_fields_on_open
        if expected is None:
            return
        node = document.settings._element.find(qn("w:updateFields"))
        value = node.get(qn("w:val")) if node is not None else None
        actual = value not in {None, "0", "false", "off"}
        if actual != expected:
            issues.append(
                Issue(
                    code="page.update_fields_on_open",
                    category="page",
                    message="Document field-update-on-open setting differs",
                    expected=expected,
                    actual=actual,
                    severity="error",
                    autofix=True,
                )
            )

    def _inspect_paragraphs(
        self, document: Any, rules: FormatRulePack, issues: list[Issue]
    ) -> None:
        section_numbers = self._paragraph_section_numbers(document)
        regions = self._paragraph_regions(document, section_numbers)
        for paragraph_index, paragraph in enumerate(document.paragraphs):
            rule = self._matching_rule(
                paragraph,
                rules.paragraphs,
                section_numbers[paragraph_index],
                regions[paragraph_index],
            )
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
        if rule.left_indent_pt is not None:
            actual_indent_pt = points(
                effective_paragraph_value(paragraph, "left_indent")
            )
            actual_indent_pt = 0.0 if actual_indent_pt is None else actual_indent_pt
            checks.append(("left_indent_pt", actual_indent_pt, rule.left_indent_pt, 0.1))
            actual_indent_chars = self._effective_left_indent_chars(paragraph)
            if actual_indent_chars is not None:
                issues.append(
                    Issue(
                        code="paragraph.left_indent_chars_conflict",
                        category="paragraph",
                        message=(
                            f"Paragraph {paragraph_index + 1} has a character-based left "
                            "indent that can override the required point indent"
                        ),
                        expected=None,
                        actual=actual_indent_chars,
                        severity="error",
                        autofix=True,
                        paragraph_index=paragraph_index,
                        rule_id=rule.id,
                    )
                )
        if rule.right_tab_stop_pt is not None:
            actual_tab_stop, actual_tab_leader = self._effective_right_tab_stop(paragraph)
            checks.append(
                (
                    "right_tab_stop_pt",
                    actual_tab_stop,
                    rule.right_tab_stop_pt,
                    0.1,
                )
            )
            if rule.right_tab_leader is not None:
                checks.append(
                    (
                        "right_tab_leader",
                        actual_tab_leader,
                        rule.right_tab_leader,
                        None,
                    )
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
        if rule.number_separator_spaces is not None:
            match = re.match(
                r"^(?:\d+(?:\.\d+)*|[A-Z]\.\d+)([ \t\u3000]*)(?=\S)",
                paragraph.text,
            )
            if match is not None:
                separator = match.group(1)
                actual = len(separator) if set(separator) <= {" "} else [ord(ch) for ch in separator]
                if separator != " " * rule.number_separator_spaces:
                    issues.append(
                        Issue(
                            code="paragraph.number_separator_spaces",
                            category="paragraph",
                            message=(
                                f"Paragraph {paragraph_index + 1} numbering separator differs"
                            ),
                            expected=rule.number_separator_spaces,
                            actual=actual,
                            severity="error",
                            autofix=False,
                            paragraph_index=paragraph_index,
                            rule_id=rule.id,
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
        appendix_rule = enabled.get("single_appendix_plain_numbering")
        if appendix_rule is not None:
            self._inspect_single_appendix_numbering(document, appendix_rule, issues)
        section_numbers = self._paragraph_section_numbers(document)
        regions = self._paragraph_regions(document, section_numbers)
        for paragraph_index, paragraph in enumerate(document.paragraphs):
            text = paragraph.text
            paragraph_rule = self._matching_rule(
                paragraph,
                rules.paragraphs,
                section_numbers[paragraph_index],
                regions[paragraph_index],
            )
            if paragraph_rule and paragraph_rule.number_separator_spaces is not None:
                text = re.sub(
                    r"^((?:\d+(?:\.\d+)*|[A-Z]\.\d+))[ \t\u3000]+",
                    r"\1 ",
                    text,
                    count=1,
                )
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
        for section_index, section in enumerate(document.sections):
            section_rule = matching_section_rule(rules.sections, section_index + 1)
            values = {
                "page_width": self._section_value(section_rule, "page_width_cm", rules.page.width_cm),
                "page_height": self._section_value(section_rule, "page_height_cm", rules.page.height_cm),
                "top_margin": self._section_value(section_rule, "top_margin_cm", rules.page.top_cm),
                "bottom_margin": self._section_value(section_rule, "bottom_margin_cm", rules.page.bottom_cm),
                "left_margin": self._section_value(section_rule, "left_margin_cm", rules.page.left_cm),
                "right_margin": self._section_value(section_rule, "right_margin_cm", rules.page.right_cm),
            }
            for attribute, value in values.items():
                if value is not None:
                    setattr(section, attribute, Cm(value))

    @staticmethod
    def _fix_document_settings(document: Any, rules: FormatRulePack) -> None:
        expected = rules.page.update_fields_on_open
        if expected is None:
            return
        settings = document.settings._element
        node = settings.find(qn("w:updateFields"))
        if node is None:
            from docx.oxml import OxmlElement

            node = OxmlElement("w:updateFields")
            settings.append(node)
        node.set(qn("w:val"), "true" if expected else "false")

    def _fix_paragraphs(
        self,
        document: Any,
        rules: FormatRulePack,
        *,
        fix_layout: bool = True,
        fix_typography: bool = True,
    ) -> None:
        section_numbers = self._paragraph_section_numbers(document)
        regions = self._paragraph_regions(document, section_numbers)
        for paragraph_index, paragraph in enumerate(document.paragraphs):
            rule = self._matching_rule(
                paragraph,
                rules.paragraphs,
                section_numbers[paragraph_index],
                regions[paragraph_index],
            )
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
            if fix_layout and rule.left_indent_pt is not None:
                self._set_left_indent_pt(paragraph, rule.left_indent_pt)
            if fix_layout and rule.right_tab_stop_pt is not None:
                self._set_right_tab_stop(
                    paragraph,
                    rule.right_tab_stop_pt,
                    rule.right_tab_leader or "spaces",
                )
            if fix_layout and rule.first_line_indent_chars is not None:
                self._set_first_line_indent_chars(paragraph, rule.first_line_indent_chars)
            if fix_layout and rule.first_line_indent_pt is not None:
                paragraph_format.first_line_indent = Pt(rule.first_line_indent_pt)
            if fix_layout and rule.sync_style_layout and paragraph.style is not None:
                style_format = paragraph.style.paragraph_format
                if rule.alignment is not None:
                    style_format.alignment = NAME_TO_ALIGNMENT[rule.alignment]
                if rule.line_spacing is not None:
                    style_format.line_spacing = rule.line_spacing
                if rule.line_spacing_pt is not None:
                    style_format.line_spacing = Pt(rule.line_spacing_pt)
                if rule.space_before_pt is not None:
                    style_format.space_before = Pt(rule.space_before_pt)
                if rule.space_after_pt is not None:
                    style_format.space_after = Pt(rule.space_after_pt)
                if rule.left_indent_pt is not None:
                    self._set_left_indent_pt(paragraph.style, rule.left_indent_pt)
                if rule.right_tab_stop_pt is not None:
                    self._set_right_tab_stop(
                        paragraph.style,
                        rule.right_tab_stop_pt,
                        rule.right_tab_leader or "spaces",
                    )
                if rule.first_line_indent_pt is not None:
                    style_format.first_line_indent = Pt(rule.first_line_indent_pt)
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
        if "single_appendix_plain_numbering" in enabled:
            self._fix_single_appendix_numbering(document)
        section_numbers = self._paragraph_section_numbers(document)
        regions = self._paragraph_regions(document, section_numbers)
        for paragraph_index, paragraph in enumerate(document.paragraphs):
            paragraph_rule = self._matching_rule(
                paragraph,
                rules.paragraphs,
                section_numbers[paragraph_index],
                regions[paragraph_index],
            )
            preserve_number_separator = bool(
                paragraph_rule and paragraph_rule.number_separator_spaces is not None
            )
            for run in paragraph.runs:
                replacement = run.text
                if "repeated_spaces" in enabled and not preserve_number_separator:
                    replacement = re.sub(r" {2,}", " ", replacement)
                if "space_before_chinese_punctuation" in enabled:
                    replacement = re.sub(r" +([，。；：！？、])", r"\1", replacement)
                run.text = replacement

    @classmethod
    def _inspect_single_appendix_numbering(
        cls, document: Any, rule: Any, issues: list[Issue]
    ) -> None:
        appendix = cls._single_appendix_span(document)
        if appendix is None:
            return
        start, end, label = appendix
        for paragraph_index in range(start, end):
            paragraph = document.paragraphs[paragraph_index]
            match = (
                re.match(r"^附录(?P<prefix>\s*[A-Z])(?=[ \t\u3000]|$)", paragraph.text)
                if paragraph_index == start
                else re.match(
                    rf"^(?P<prefix>{re.escape(label)}\.)\d+(?=[ \t\u3000])",
                    paragraph.text,
                )
            )
            if match is None:
                continue
            issues.append(
                Issue(
                    code="character.single_appendix_plain_numbering",
                    category="character",
                    message=f"Paragraph {paragraph_index + 1}: {rule.label}",
                    expected="附录；子标题 1、2……",
                    actual=paragraph.text,
                    severity=rule.severity,
                    autofix=cls._paragraph_text_editable(paragraph),
                    paragraph_index=paragraph_index,
                    rule_id=rule.id,
                )
            )

    @classmethod
    def _fix_single_appendix_numbering(cls, document: Any) -> None:
        appendix = cls._single_appendix_span(document)
        if appendix is None:
            return
        start, end, label = appendix
        for paragraph_index in range(start, end):
            paragraph = document.paragraphs[paragraph_index]
            match = (
                re.match(r"^附录(?P<prefix>\s*[A-Z])(?=[ \t\u3000]|$)", paragraph.text)
                if paragraph_index == start
                else re.match(
                    rf"^(?P<prefix>{re.escape(label)}\.)\d+(?=[ \t\u3000])",
                    paragraph.text,
                )
            )
            if match is not None:
                cls._replace_paragraph_span(paragraph, match.span("prefix"), "")

    @classmethod
    def _single_appendix_span(cls, document: Any) -> tuple[int, int, str] | None:
        headings = []
        for index, paragraph in enumerate(document.paragraphs):
            style = paragraph.style.name.lower() if paragraph.style else ""
            match = re.match(r"^附录\s*([A-Z])(?=[ \t\u3000]|$)", paragraph.text)
            if style in {"heading 1", "标题 1"} and match is not None:
                headings.append((index, match.group(1)))
        if len(headings) != 1:
            return None
        start, label = headings[0]
        end = len(document.paragraphs)
        for index in range(start + 1, len(document.paragraphs)):
            paragraph = document.paragraphs[index]
            style = paragraph.style.name.lower() if paragraph.style else ""
            if style in {"heading 1", "标题 1"}:
                end = index
                break
        return start, end, label

    @staticmethod
    def _paragraph_text_editable(paragraph: Any) -> bool:
        return "".join(run.text for run in paragraph.runs) == paragraph.text

    @classmethod
    def _replace_paragraph_span(
        cls, paragraph: Any, span: tuple[int, int], replacement: str
    ) -> bool:
        if not cls._paragraph_text_editable(paragraph):
            return False
        start, end = span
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

    @staticmethod
    def _matching_rule(
        paragraph: Any,
        rules: list[ParagraphRule],
        section_number: int | None = None,
        region_name: str | None = None,
    ) -> ParagraphRule | None:
        ordered = sorted(
            rules,
            key=lambda item: (
                bool(item.selector.region_names),
                bool(item.selector.section_numbers),
            ),
            reverse=True,
        )
        for rule in ordered:
            if rule.selector.section_numbers and section_number not in rule.selector.section_numbers:
                continue
            if rule.selector.region_names and region_name not in rule.selector.region_names:
                continue
            style_match = paragraph.style.name in rule.selector.style_names
            pattern_match = bool(
                rule.selector.text_pattern
                and re.search(rule.selector.text_pattern, paragraph.text)
            )
            if style_match or pattern_match:
                return rule
        return None

    @staticmethod
    def _paragraph_section_numbers(document: Any) -> list[int]:
        """Map body paragraphs to the Word section that owns them.

        A paragraph-level ``sectPr`` closes the current section, so that
        paragraph still belongs to the old section and the following paragraph
        starts the next one.
        """
        section_number = 1
        result: list[int] = []
        for paragraph in document.paragraphs:
            result.append(section_number)
            properties = paragraph._p.pPr
            if properties is not None and properties.sectPr is not None:
                section_number += 1
        return result

    @staticmethod
    def _paragraph_regions(
        document: Any,
        section_numbers: list[int] | None = None,
    ) -> list[str]:
        """Classify body paragraphs into conservative academic document regions."""
        paragraphs = document.paragraphs
        if not paragraphs:
            return []
        sections = section_numbers or DocxFormatEngine._paragraph_section_numbers(document)
        texts = [" ".join(paragraph.text.split()) for paragraph in paragraphs]
        first_text = "\n".join(texts[:20])
        cover_markers = ("课程设计", "课程报告", "姓名", "学号", "班级", "指导教师", "学院")
        has_cover = any(marker in first_text for marker in cover_markers)
        cover_end = -1
        if has_cover:
            for index, paragraph in enumerate(paragraphs):
                if DocxFormatEngine._has_explicit_page_break(paragraph):
                    cover_end = index
                    break
                if index > 0 and sections[index] != sections[0]:
                    cover_end = index - 1
                    break
                if index > 0 and DocxFormatEngine._region_heading(texts[index]) in {
                    "front_matter",
                    "body",
                }:
                    cover_end = index - 1
                    break
            if cover_end < 0:
                cover_end = len(paragraphs) - 1

        regions: list[str] = []
        current = "front_matter" if has_cover else "body"
        body_seen = not has_cover
        for index, text in enumerate(texts):
            if index <= cover_end:
                regions.append("cover")
                continue
            heading_region = DocxFormatEngine._region_heading(text)
            if heading_region is not None:
                current = heading_region
                if heading_region == "body":
                    body_seen = True
            elif current == "front_matter" and body_seen:
                current = "body"
            regions.append(current)
        return regions

    @staticmethod
    def _region_heading(text: str) -> str | None:
        if not text:
            return None
        if re.fullmatch(r"(?:摘\s*要|Abstract|目\s*录)", text, re.IGNORECASE):
            return "front_matter"
        if re.match(r"^(?:参考文献|References)\s*$", text, re.IGNORECASE):
            return "references"
        if re.match(r"^(?:附录|Appendix)(?:\s|$)", text, re.IGNORECASE):
            return "appendix"
        if re.search(r"(?:课程设计评审|评审表|评分表)", text):
            return "review_sheet"
        if re.match(
            r"^(?:第[一二三四五六七八九十0-9]+章(?:\s|$)|[一二三四五六七八九十]+、|\d+(?:\.\d+)*[\s、.])",
            text,
        ):
            return "body"
        return None

    @staticmethod
    def _has_explicit_page_break(paragraph: Any) -> bool:
        return bool(paragraph._p.xpath('.//w:br[@w:type="page"]')) or bool(
            effective_paragraph_value(paragraph, "page_break_before")
        )

    @staticmethod
    def _section_value(section_rule: Any, field_name: str, fallback: Any) -> Any:
        if section_rule is None:
            return fallback
        value = getattr(section_rule, field_name)
        return fallback if value is None else value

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

    @staticmethod
    def _paragraph_properties(owner: Any) -> Any:
        element = owner._p if hasattr(owner, "_p") else owner._element
        return element.get_or_add_pPr()

    @classmethod
    def _set_left_indent_pt(cls, owner: Any, value: float) -> None:
        owner.paragraph_format.left_indent = Pt(value)
        ind = cls._paragraph_properties(owner).get_or_add_ind()
        for attribute in ("w:leftChars", "w:startChars"):
            ind.attrib.pop(qn(attribute), None)

    @staticmethod
    def _left_indent_chars_from_properties(properties: Any) -> float | None:
        if properties is None or properties.ind is None:
            return None
        for attribute in ("w:leftChars", "w:startChars"):
            raw = properties.ind.get(qn(attribute))
            if raw is not None:
                return int(raw) / 100
        return None

    @classmethod
    def _effective_left_indent_chars(cls, paragraph: Any) -> float | None:
        direct = cls._left_indent_chars_from_properties(paragraph._p.pPr)
        if direct is not None:
            return direct
        style = paragraph.style
        while style is not None:
            value = cls._left_indent_chars_from_properties(style._element.pPr)
            if value is not None:
                return value
            style = style.base_style
        return None

    @staticmethod
    def _tab_leader_name(value: Any) -> str:
        return "dots" if value == WD_TAB_LEADER.DOTS else "spaces"

    @classmethod
    def _effective_right_tab_stop(cls, paragraph: Any) -> tuple[float | None, str | None]:
        owners = [paragraph]
        style = paragraph.style
        while style is not None:
            owners.append(style)
            style = style.base_style
        for owner in owners:
            for tab_stop in owner.paragraph_format.tab_stops:
                if tab_stop.alignment == WD_TAB_ALIGNMENT.RIGHT:
                    return tab_stop.position.pt, cls._tab_leader_name(tab_stop.leader)
        return None, None

    @staticmethod
    def _set_right_tab_stop(owner: Any, value: float, leader: str) -> None:
        tab_stops = owner.paragraph_format.tab_stops
        tab_stops.clear_all()
        leader_value = WD_TAB_LEADER.DOTS if leader == "dots" else WD_TAB_LEADER.SPACES
        tab_stops.add_tab_stop(
            Pt(value),
            WD_TAB_ALIGNMENT.RIGHT,
            leader_value,
        )
