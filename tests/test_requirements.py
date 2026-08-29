from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from docx import Document
from reportlab.pdfgen import canvas

from tt_agent.requirements import RequirementCompiler, extract_requirement_lines


class RequirementCompilerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.compiler = RequirementCompiler()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_compiles_chinese_text_with_evidence(self) -> None:
        source = self.work / "requirements.txt"
        source.write_text(
            "A4纸，上下边距2.54cm，左边距3cm，右边距2.5cm。\n"
            "正文：中文宋体，英文 Times New Roman，小四，黑色，1.5倍行距，首行缩进2字符，两端对齐。\n"
            "一级标题：黑体，三号，加粗，左对齐，段前12磅，段后6磅。\n",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        body = next(rule for rule in rules.paragraphs if rule.id == "body")
        heading = next(rule for rule in rules.paragraphs if rule.id == "heading-1")
        self.assertEqual(21.0, rules.page.width_cm)
        self.assertEqual(29.7, rules.page.height_cm)
        self.assertEqual(2.54, rules.page.top_cm)
        self.assertEqual(3.0, rules.page.left_cm)
        self.assertEqual("宋体", body.font_east_asia)
        self.assertEqual("Times New Roman", body.font_ascii)
        self.assertEqual(12.0, body.font_size_pt)
        self.assertEqual("000000", body.font_color_hex)
        self.assertEqual(1.5, body.line_spacing)
        self.assertEqual(2.0, body.first_line_indent_chars)
        self.assertEqual("justify", body.alignment)
        self.assertEqual("黑体", heading.font_east_asia)
        self.assertTrue(heading.bold)
        self.assertEqual(12.0, heading.space_before_pt)
        self.assertEqual(6.0, heading.space_after_pt)
        self.assertFalse(report.conflicts)
        self.assertGreaterEqual(len(report.evidence), 14)
        self.assertTrue(all(item.location.startswith("line:") for item in report.evidence))

    def test_compiles_character_rules_separately(self) -> None:
        source = self.work / "characters.txt"
        source.write_text(
            "全文不得出现连续空格，中文标点前不得留空格。", encoding="utf-8"
        )

        rules, report = self.compiler.compile(source)

        self.assertEqual(
            {"repeated_spaces", "space_before_chinese_punctuation"},
            {rule.kind for rule in rules.characters},
        )
        self.assertEqual(2, len(report.evidence))

    def test_compiles_paragraph_pagination_controls(self) -> None:
        source = self.work / "paragraph-pagination.txt"
        source.write_text(
            "一级标题：不得孤悬，段中不得跨页，启用孤行控制，另起一页。\n"
            "正文：允许段落跨页，取消孤行控制。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        heading = next(rule for rule in rules.paragraphs if rule.id == "heading-1")
        body = next(rule for rule in rules.paragraphs if rule.id == "body")
        self.assertTrue(heading.keep_with_next)
        self.assertTrue(heading.keep_together)
        self.assertTrue(heading.widow_control)
        self.assertTrue(heading.page_break_before)
        self.assertFalse(body.keep_together)
        self.assertFalse(body.widow_control)
        self.assertFalse(report.conflicts)

    def test_compiles_semantic_academic_section_page_breaks(self) -> None:
        source = self.work / "academic-section-breaks.txt"
        source.write_text(
            "摘要与正文之间插入分页符。\n"
            "参考文献另起一页，附录另起一页。\n"
            "只有一个附录时不使用 A、B、C 编号，直接写附录。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        by_id = {rule.id: rule for rule in rules.paragraphs}
        self.assertTrue(by_id["body-start"].page_break_before)
        self.assertTrue(by_id["references"].page_break_before)
        self.assertTrue(by_id["appendix"].page_break_before)
        self.assertEqual([], by_id["body-start"].selector.style_names)
        self.assertIn(
            "single_appendix_plain_numbering",
            {rule.kind for rule in rules.characters},
        )
        self.assertFalse(report.conflicts)

    def test_compiles_figure_width_alignment_and_aspect_constraint(self) -> None:
        source = self.work / "figures.txt"
        source.write_text(
            "所有图片宽度为12cm，居中，并保持纵横比。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        rule = rules.figures[0]
        self.assertTrue(rule.selector.all_figures)
        self.assertEqual(12, rule.width_cm)
        self.assertEqual("center", rule.alignment)
        self.assertTrue(rule.preserve_aspect_ratio)
        self.assertFalse(report.conflicts)

    def test_compiles_figure_max_width(self) -> None:
        source = self.work / "figure-max-width.txt"
        source.write_text("插图宽度不超过140毫米。", encoding="utf-8")

        rules, _ = self.compiler.compile(source)

        self.assertEqual(14, rules.figures[0].max_width_cm)
        self.assertIsNone(rules.figures[0].width_cm)

    def test_single_figure_number_requires_explicit_selector(self) -> None:
        source = self.work / "single-figure.txt"
        source.write_text("图2宽度为10厘米。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        self.assertFalse(rules.figures)
        self.assertTrue(any("相邻题注正则" in item for item in report.warnings))

    def test_compiles_header_footer_and_page_number_rules(self) -> None:
        source = self.work / "header-footer.txt"
        source.write_text(
            "页眉距边界1.5cm，页脚距边界1.75cm，首页不同。\n"
            "页码采用小写罗马数字，从3开始，位于页脚居中。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        rule = rules.sections[0]
        self.assertTrue(rule.selector.all_sections)
        self.assertEqual(1.5, rule.header_distance_cm)
        self.assertEqual(1.75, rule.footer_distance_cm)
        self.assertTrue(rule.different_first_page)
        self.assertTrue(rule.page_number_required)
        self.assertEqual("lowerRoman", rule.page_number_format)
        self.assertEqual(3, rule.page_number_start)
        self.assertEqual("footer_center", rule.page_number_position)
        self.assertFalse(report.conflicts)

    def test_compiles_explicit_section_page_number_override(self) -> None:
        source = self.work / "section-page-number.txt"
        source.write_text(
            "第2节页码采用阿拉伯数字，从1开始，位于页脚右侧。",
            encoding="utf-8",
        )

        rules, _ = self.compiler.compile(source)

        rule = rules.sections[0]
        self.assertEqual([2], rule.selector.section_numbers)
        self.assertEqual("decimal", rule.page_number_format)
        self.assertEqual(1, rule.page_number_start)
        self.assertEqual("footer_right", rule.page_number_position)

    def test_semantic_page_number_scope_requires_section_mapping(self) -> None:
        source = self.work / "semantic-page-number.txt"
        source.write_text("正文页码从1开始，位于页脚居中。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        self.assertFalse(rules.sections)
        self.assertTrue(any("映射到 Word 节" in warning for warning in report.warnings))

    def test_invalid_page_number_start_becomes_numeric_clarification(self) -> None:
        source = self.work / "invalid-page-start.txt"
        source.write_text("页码从0开始，位于页脚居中。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        self.assertIsNone(rules.sections[0].page_number_start)
        self.assertEqual(
            1,
            sum(item.field == "page_number_start" for item in report.gaps),
        )

    def test_conflicting_values_are_left_unconstrained(self) -> None:
        source = self.work / "conflict.txt"
        source.write_text("正文使用小四。\n正文使用四号。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        body = next(rule for rule in rules.paragraphs if rule.id == "body")
        self.assertIsNone(body.font_size_pt)
        self.assertEqual(1, len(report.conflicts))
        self.assertEqual([12.0, 14.0], report.conflicts[0].values)
        self.assertEqual(1, rules.source["conflict_count"])

    def test_extracts_docx_paragraphs_and_tables(self) -> None:
        source = self.work / "requirements.docx"
        document = Document()
        document.add_paragraph("A4纸。")
        table = document.add_table(rows=1, cols=1)
        table.cell(0, 0).text = "正文：宋体，小四。"
        document.save(source)

        lines, source_type = extract_requirement_lines(source)
        rules, _ = self.compiler.compile(source)

        self.assertEqual("docx", source_type)
        self.assertTrue(any(line.location.startswith("table:") for line in lines))
        self.assertEqual("宋体", next(r for r in rules.paragraphs if r.id == "body").font_east_asia)

    def test_compiles_academic_structure_rules_with_evidence(self) -> None:
        source = self.work / "structures.txt"
        source.write_text(
            "图题置于图下，表题置于表上。\n"
            "图表和公式均连续编号，从1开始。\n"
            "公式编号位于右侧。",
            encoding="utf-8",
        )

        rules, report = RequirementCompiler().compile(source)

        structures = {rule.kind: rule for rule in rules.structures}
        self.assertEqual("below", structures["figure_caption"].position)
        self.assertEqual("above", structures["table_caption"].position)
        self.assertEqual("right", structures["equation_number"].position)
        self.assertTrue(
            all(rule.numbering == "continuous_arabic" for rule in structures.values())
        )
        self.assertTrue(
            any(item.scope == "structure:figure_caption" for item in report.evidence)
        )

    def test_compiles_continuous_numbering_start_value(self) -> None:
        source = self.work / "numbering-start.txt"
        source.write_text("图连续编号，从3开始。", encoding="utf-8")

        rules, _ = RequirementCompiler().compile(source)

        figure = next(rule for rule in rules.structures if rule.kind == "figure_caption")
        self.assertEqual(3, figure.start_at)

    def test_structure_conflict_is_left_for_user_choice(self) -> None:
        source = self.work / "structure-conflict.txt"
        source.write_text("图题位于图下。\n图题位于图上。", encoding="utf-8")

        rules, report = RequirementCompiler().compile(source)

        figure = next(rule for rule in rules.structures if rule.kind == "figure_caption")
        self.assertIsNone(figure.position)
        self.assertEqual(1, len(report.conflicts))
        self.assertEqual("structure:figure_caption", report.conflicts[0].scope)
        self.assertEqual(["below", "above"], report.conflicts[0].values)

    def test_compiles_chapter_scoped_numbering_examples(self) -> None:
        source = self.work / "chapter-numbering.txt"
        source.write_text(
            "图、表按章编号，格式为图2-1、表2-1。\n"
            "公式按章编号，格式为（2.1）。",
            encoding="utf-8",
        )

        rules, report = RequirementCompiler().compile(source)

        structures = {rule.kind: rule for rule in rules.structures}
        self.assertEqual("chapter_hyphen", structures["figure_caption"].numbering)
        self.assertEqual("chapter_hyphen", structures["table_caption"].numbering)
        self.assertEqual("chapter_decimal", structures["equation_number"].numbering)
        self.assertTrue(
            any(item.value == "chapter_decimal" for item in report.evidence)
        )

    def test_compiles_precise_three_line_table_rules(self) -> None:
        source = self.work / "three-line.txt"
        source.write_text(
            "所有表格采用三线表，前1行为表头，顶线和底线 1.5 磅，表头下横线 0.75 磅。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        table = rules.tables[0]
        self.assertEqual("three_line", table.kind)
        self.assertEqual(1.5, table.top_border_pt)
        self.assertEqual(0.75, table.header_bottom_border_pt)
        self.assertEqual(1.5, table.bottom_border_pt)
        self.assertFalse(report.gaps)

    def test_compiles_three_line_widths_from_following_sentence(self) -> None:
        source = self.work / "three-line-context.txt"
        source.write_text(
            "所有表格采用三线表，表头共1行。\n顶线 1.5 磅，底线 1.5 磅，中线 0.75 磅。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        table = rules.tables[0]
        self.assertEqual((1.5, 0.75, 1.5), (
            table.top_border_pt,
            table.header_bottom_border_pt,
            table.bottom_border_pt,
        ))
        self.assertFalse(report.gaps)

    def test_three_line_table_without_widths_records_clarifications(self) -> None:
        source = self.work / "three-line-gaps.txt"
        source.write_text("所有表格采用三线表。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        self.assertEqual(1, len(rules.tables))
        self.assertEqual(4, len(report.gaps))
        self.assertEqual(
            {"header_rows", "top_border_pt", "header_bottom_border_pt", "bottom_border_pt"},
            {item.field for item in report.gaps},
        )
        self.assertEqual(4, rules.source["gap_count"])

    def test_compiles_table_pagination_rules(self) -> None:
        source = self.work / "table-pagination.txt"
        source.write_text(
            "表格跨页时重复前2行作为表头。表格各行不得跨页断行。表题与表格保持同页。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        pagination = next(rule for rule in rules.tables if rule.kind == "pagination")
        self.assertEqual(2, pagination.header_rows)
        self.assertTrue(pagination.repeat_header)
        self.assertFalse(pagination.allow_row_break_across_pages)
        self.assertTrue(pagination.keep_caption_with_table)
        self.assertFalse(report.gaps)

    def test_repeat_header_without_count_requires_clarification(self) -> None:
        source = self.work / "repeat-header-gap.txt"
        source.write_text("表格跨页时重复表头。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        pagination = next(rule for rule in rules.tables if rule.kind == "pagination")
        self.assertTrue(pagination.repeat_header)
        self.assertIsNone(pagination.header_rows)
        self.assertIn("header_rows", {item.field for item in report.gaps})

    def test_invalid_header_count_requires_clarification(self) -> None:
        source = self.work / "invalid-header-count.txt"
        source.write_text("表格跨页时重复前0行作为表头。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        pagination = next(rule for rule in rules.tables if rule.kind == "pagination")
        self.assertIsNone(pagination.header_rows)
        self.assertEqual(
            1,
            sum(
                item.scope == "table:pagination" and item.field == "header_rows"
                for item in report.gaps
            ),
        )

    def test_whole_table_keep_together_is_warning_not_row_rule(self) -> None:
        source = self.work / "whole-table.txt"
        source.write_text("整张表格不得跨页。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        self.assertFalse(rules.tables)
        self.assertTrue(any("整张表保持同页" in item for item in report.warnings))

    def test_unrepresentable_table_width_becomes_clarification(self) -> None:
        source = self.work / "unsupported-width.txt"
        source.write_text(
            "三线表顶线 0.7 磅，底线 1.5 磅，中线 0.75 磅。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        self.assertIsNone(rules.tables[0].top_border_pt)
        self.assertIn("top_border_pt", {item.field for item in report.gaps})
        self.assertFalse(report.conflicts)

    def test_compiles_table_content_typography_and_alignment(self) -> None:
        source = self.work / "table-content.txt"
        source.write_text(
            "表格整体居中，表内文字中文宋体、西文 Times New Roman、五号，单元格垂直居中。\n"
            "表头共1行，表头文字居中并加粗。\n"
            "表体文字左对齐且不加粗。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        rule = next(item for item in rules.tables if item.kind == "content")
        self.assertEqual(1, rule.header_rows)
        self.assertEqual("center", rule.table_alignment)
        self.assertEqual("center", rule.cell_vertical_alignment)
        self.assertEqual("宋体", rule.font_east_asia)
        self.assertEqual("Times New Roman", rule.font_ascii)
        self.assertEqual(10.5, rule.font_size_pt)
        self.assertEqual("center", rule.header_alignment)
        self.assertEqual("left", rule.body_alignment)
        self.assertTrue(rule.header_bold)
        self.assertFalse(rule.body_bold)
        self.assertFalse(report.conflicts)

    def test_table_header_content_without_count_requires_clarification(self) -> None:
        source = self.work / "table-header-content.txt"
        source.write_text("表头文字居中并加粗。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        rule = next(item for item in rules.tables if item.kind == "content")
        self.assertIsNone(rule.header_rows)
        self.assertIn(
            "header_rows",
            {item.field for item in report.gaps if item.scope == "table:content"},
        )

    def test_unrepresentable_table_font_size_requires_clarification(self) -> None:
        source = self.work / "table-font-size.txt"
        source.write_text("表内文字字号为10.3磅。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        rule = next(item for item in rules.tables if item.kind == "content")
        self.assertIsNone(rule.font_size_pt)
        self.assertIn("font_size_pt", {item.field for item in report.gaps})

    def test_compiles_table_geometry_widths_margins_and_fixed_layout(self) -> None:
        source = self.work / "table-geometry.txt"
        source.write_text(
            "所有表格宽度为12cm，列宽依次为3、4、5cm，固定列宽。\n"
            "单元格上下内边距为0.1cm，单元格左右内边距为0.2cm。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        rule = next(item for item in rules.tables if item.kind == "geometry")
        self.assertEqual(12, rule.table_width_cm)
        self.assertEqual([3, 4, 5], rule.column_widths_cm)
        self.assertFalse(rule.autofit)
        self.assertEqual(0.1, rule.cell_margin_top_cm)
        self.assertEqual(0.1, rule.cell_margin_bottom_cm)
        self.assertEqual(0.2, rule.cell_margin_left_cm)
        self.assertEqual(0.2, rule.cell_margin_right_cm)
        self.assertFalse(report.conflicts)

    def test_conflicting_total_and_column_widths_keep_specific_columns(self) -> None:
        source = self.work / "table-geometry-conflict.txt"
        source.write_text(
            "所有表格宽度为13cm，列宽依次为3、4、5cm。",
            encoding="utf-8",
        )

        rules, report = self.compiler.compile(source)

        rule = next(item for item in rules.tables if item.kind == "geometry")
        self.assertIsNone(rule.table_width_cm)
        self.assertEqual([3, 4, 5], rule.column_widths_cm)
        self.assertTrue(any("总宽度与列宽之和" in item for item in report.warnings))

    def test_single_table_number_geometry_requires_caption_selector(self) -> None:
        source = self.work / "single-table-geometry.txt"
        source.write_text("表2宽度为12厘米。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        self.assertFalse(any(item.kind == "geometry" for item in rules.tables))
        self.assertTrue(any("相邻题注正则" in item for item in report.warnings))

    def test_invalid_table_width_requires_numeric_clarification(self) -> None:
        source = self.work / "invalid-table-width.txt"
        source.write_text("所有表格宽度为0cm。", encoding="utf-8")

        rules, report = self.compiler.compile(source)

        geometry = next(item for item in rules.tables if item.kind == "geometry")
        self.assertIsNone(geometry.table_width_cm)
        self.assertIn("table_width_cm", {item.field for item in report.gaps})

    def test_continuous_and_chapter_numbering_conflict_requires_choice(self) -> None:
        source = self.work / "numbering-conflict.txt"
        source.write_text("图连续编号。\n图按章编号，格式为图2-1。", encoding="utf-8")

        rules, report = RequirementCompiler().compile(source)

        figure = next(rule for rule in rules.structures if rule.kind == "figure_caption")
        self.assertIsNone(figure.numbering)
        conflict = next(item for item in report.conflicts if item.field == "numbering")
        self.assertEqual(
            ["continuous_arabic", "chapter_hyphen"],
            conflict.values,
        )

    def test_extracts_and_compiles_pdf_text(self) -> None:
        source = self.work / "requirements.pdf"
        pdf = canvas.Canvas(str(source))
        pdf.drawString(72, 760, "A4 document. Top margin 2.54 cm.")
        pdf.drawString(72, 740, "Body text: Times New Roman, 12 pt, 1.5 line spacing, justified.")
        pdf.save()

        rules, report = self.compiler.compile(source)

        body = next(rule for rule in rules.paragraphs if rule.id == "body")
        self.assertEqual("pdf", report.source_type)
        self.assertEqual(21.0, rules.page.width_cm)
        self.assertEqual(2.54, rules.page.top_cm)
        self.assertEqual("Times New Roman", body.font_ascii)
        self.assertEqual(12.0, body.font_size_pt)
        self.assertEqual(1.5, body.line_spacing)
        self.assertEqual("justify", body.alignment)
        self.assertTrue(any(item.location.startswith("page:1:") for item in report.evidence))


if __name__ == "__main__":
    unittest.main()
