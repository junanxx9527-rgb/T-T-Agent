from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from docx import Document

from .agent_models import utc_now
from .models import (
    CharacterRule,
    FigureRule,
    FigureSelector,
    FormatRulePack,
    PageRule,
    ParagraphRule,
    ParagraphSelector,
    SectionRule,
    SectionSelector,
    StructuralRule,
    TableRule,
)
from .table_content import rule_needs_header_rows


FONT_SIZE_POINTS = {
    "初号": 42.0,
    "小初": 36.0,
    "一号": 26.0,
    "小一": 24.0,
    "二号": 22.0,
    "小二": 18.0,
    "三号": 16.0,
    "小三": 15.0,
    "四号": 14.0,
    "小四": 12.0,
    "五号": 10.5,
    "小五": 9.0,
    "六号": 7.5,
}

ROLE_DEFINITIONS = {
    "title": ("论文题目", ["Title", "标题"]),
    "heading-1": ("一级标题", ["Heading 1", "标题 1"]),
    "heading-2": ("二级标题", ["Heading 2", "标题 2"]),
    "heading-3": ("三级标题", ["Heading 3", "标题 3"]),
    "body": ("正文", ["Normal", "正文"]),
    "caption": ("图表题注", ["Caption", "题注"]),
    "body-start": ("正文起始标题", ["Heading 1", "标题 1"]),
    "references": ("参考文献标题", ["Heading 1", "标题 1"]),
    "appendix": ("附录标题", ["Heading 1", "标题 1"]),
}


@dataclass(slots=True)
class SourceLine:
    location: str
    text: str


@dataclass(slots=True)
class RuleEvidence:
    id: str
    scope: str
    field: str
    value: Any
    location: str
    excerpt: str
    confidence: float


@dataclass(slots=True)
class RuleConflict:
    scope: str
    field: str
    values: list[Any]
    evidence_ids: list[str]
    message: str


@dataclass(slots=True)
class RuleGap:
    scope: str
    field: str
    message: str


@dataclass(slots=True)
class CompilationReport:
    source: str
    source_type: str
    source_sha256: str
    compiler_version: str
    evidence: list[RuleEvidence] = field(default_factory=list)
    conflicts: list[RuleConflict] = field(default_factory=list)
    gaps: list[RuleGap] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["summary"] = {
            "evidence_count": len(self.evidence),
            "conflict_count": len(self.conflicts),
            "gap_count": len(self.gaps),
            "warning_count": len(self.warnings),
        }
        return payload


class RequirementCompiler:
    """Compile common academic formatting language into a reviewable rule pack."""

    VERSION = "offline-rules-1.2"

    def compile(
        self,
        source_path: str | Path,
        *,
        pack_id: str | None = None,
        name: str | None = None,
        version: str = "1.0.0",
    ) -> tuple[FormatRulePack, CompilationReport]:
        source = Path(source_path).resolve()
        lines, source_type = extract_requirement_lines(source)
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        report = CompilationReport(
            source=str(source),
            source_type=source_type,
            source_sha256=digest,
            compiler_version=self.VERSION,
        )
        page = PageRule()
        role_rules: dict[str, ParagraphRule] = {}
        structural_rules: dict[str, StructuralRule] = {}
        section_rules: dict[str, SectionRule] = {}
        figure_rules: dict[str, FigureRule] = {}
        table_rules: dict[str, TableRule] = {}
        character_rules: dict[str, CharacterRule] = {}
        assignments: dict[tuple[str, str], list[RuleEvidence]] = {}

        for source_line in lines:
            for fragment in _fragments(source_line.text):
                if not fragment:
                    continue
                self._parse_page(fragment, source_line.location, page, assignments, report)
                self._parse_header_footer(
                    fragment,
                    source_line.location,
                    section_rules,
                    assignments,
                    report,
                )
                self._parse_characters(
                    fragment, source_line.location, character_rules, report
                )
                self._parse_figures(
                    fragment,
                    source_line.location,
                    figure_rules,
                    assignments,
                    report,
                )
                self._parse_tables(
                    fragment,
                    source_line.location,
                    table_rules,
                    assignments,
                    report,
                )
                self._parse_structures(
                    fragment,
                    source_line.location,
                    structural_rules,
                    assignments,
                    report,
                )
                for role in _detect_roles(fragment):
                    rule = role_rules.setdefault(role, new_role_rule(role))
                    self._parse_role(
                        fragment,
                        source_line.location,
                        role,
                        rule,
                        assignments,
                        report,
                    )

        self._resolve_conflicts(
            page,
            role_rules,
            table_rules,
            structural_rules,
            section_rules,
            figure_rules,
            assignments,
            report,
        )
        self._record_figure_gaps(figure_rules, report)
        self._record_table_gaps(table_rules, assignments, report)
        if not report.evidence:
            report.warnings.append("未识别出任何受支持的格式规则。")
        if not role_rules:
            report.warnings.append("未识别出标题、正文或题注等段落角色规则。")
        if page.width_cm is None and page.height_cm is None:
            report.warnings.append("未识别纸张尺寸；该属性将保持原样。")

        rule_pack = FormatRulePack(
            schema_version="1.0",
            id=pack_id or f"requirements-{_slug(source.stem)}",
            name=name or f"从 {source.name} 编译的格式要求",
            version=version,
            source={
                "type": "compiled_requirements",
                "file": source.name,
                "path": str(source),
                "sha256": digest,
                "compiler": self.VERSION,
                "status": "needs_review",
                "evidence_count": len(report.evidence),
                "conflict_count": len(report.conflicts),
                "gap_count": len(report.gaps),
                "warning_count": len(report.warnings),
            },
            page=page,
            sections=list(section_rules.values()),
            figures=list(figure_rules.values()),
            paragraphs=list(role_rules.values()),
            tables=list(table_rules.values()),
            structures=list(structural_rules.values()),
            characters=list(character_rules.values()),
        )
        return rule_pack, report

    @staticmethod
    def _parse_figures(
        text: str,
        location: str,
        figure_rules: dict[str, FigureRule],
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        if not re.search(r"图片|插图|图像|figure\b|图\s*\d+", text, re.IGNORECASE):
            return
        if re.search(r"(?:图|Figure\s*)\s*\d+", text, re.IGNORECASE) and not re.search(
            r"所有|全部|all\s+figures?", text, re.IGNORECASE
        ):
            warning = (
                "按单个图号选择图片目前不能可靠映射到绘图对象；"
                "请在规则包中使用相邻题注正则，当前未生成该条图片规则。"
            )
            if warning not in report.warnings:
                report.warnings.append(warning)
            return
        recognized = False
        scope = "figure:all-figures"

        def ensure() -> FigureRule:
            return figure_rules.setdefault(
                "all-figures",
                FigureRule(
                    id="all-figures",
                    label="全部图片",
                    selector=FigureSelector(all_figures=True),
                ),
            )

        max_width = re.search(
            r"(?:图片|插图|图像|figures?).{0,10}(?:宽度|宽).{0,4}"
            r"(?:不超过|不得超过|至多|最大(?:为)?|max(?:imum)?(?:\s+of)?)\s*"
            r"(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
            text,
            re.IGNORECASE,
        )
        if max_width:
            ensure()
            RequirementCompiler._assign(
                scope,
                "max_width_cm",
                _to_cm(float(max_width.group(1)), max_width.group(2)),
                text,
                location,
                assignments,
                report,
            )
            recognized = True
        exact_width = re.search(
            r"(?:图片|插图|图像|figures?).{0,10}(?:宽度|宽)\s*(?:为|[:：]|统一为)?\s*"
            r"(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
            text,
            re.IGNORECASE,
        )
        if exact_width and not max_width:
            ensure()
            RequirementCompiler._assign(
                scope,
                "width_cm",
                _to_cm(float(exact_width.group(1)), exact_width.group(2)),
                text,
                location,
                assignments,
                report,
            )
            recognized = True
        for pattern, value in (
            (r"(?:图片|插图|图像|figures?).{0,40}(?:居中|center(?:ed)?)", "center"),
            (r"(?:图片|插图|图像|figures?).{0,40}(?:左对齐|left[- ]aligned)", "left"),
            (r"(?:图片|插图|图像|figures?).{0,40}(?:右对齐|right[- ]aligned)", "right"),
        ):
            if re.search(pattern, text, re.IGNORECASE):
                ensure()
                RequirementCompiler._assign(
                    scope, "alignment", value, text, location, assignments, report
                )
                recognized = True
                break
        aspect = _match_boolean_requirement(
            text,
            true_patterns=(r"保持(?:原始)?(?:纵横比|宽高比)|锁定(?:纵横比|宽高比)",),
            false_patterns=(r"允许拉伸|无需保持(?:纵横比|宽高比)",),
        )
        if aspect is not None:
            ensure()
            RequirementCompiler._assign(
                scope,
                "preserve_aspect_ratio",
                aspect,
                text,
                location,
                assignments,
                report,
            )
            recognized = True
        if not recognized and re.search(r"(?:图片|插图|图像|figures?).{0,8}(?:尺寸|对齐|宽)", text, re.IGNORECASE):
            report.warnings.append(f"未能把图片格式要求转换为受支持字段：{text.strip()}")

    def _parse_page(
        self,
        text: str,
        location: str,
        page: PageRule,
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        if re.search(r"A4", text, re.IGNORECASE):
            self._assign("page", "width_cm", 21.0, text, location, assignments, report)
            self._assign("page", "height_cm", 29.7, text, location, assignments, report)

        directions = {
            "top_cm": ("上", "top"),
            "bottom_cm": ("下", "bottom"),
            "left_cm": ("左", "left"),
            "right_cm": ("右", "right"),
        }
        for field_name, (chinese, english) in directions.items():
            patterns = (
                rf"{chinese}(?:边距|页边距)?\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
                rf"{english}\s+margin\s*(?:is|[:=])?\s*(\d+(?:\.\d+)?)\s*(cm|mm)",
            )
            for pattern in patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    value = _to_cm(float(match.group(1)), match.group(2))
                    self._assign("page", field_name, value, text, location, assignments, report)
                    break

        for chinese, fields in (("上下", ("top_cm", "bottom_cm")), ("左右", ("left_cm", "right_cm"))):
            match = re.search(
                rf"{chinese}(?:边距|页边距)?\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
                text,
            )
            if match:
                value = _to_cm(float(match.group(1)), match.group(2))
                for field_name in fields:
                    self._assign("page", field_name, value, text, location, assignments, report)

    def _parse_role(
        self,
        text: str,
        location: str,
        role: str,
        rule: ParagraphRule,
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        for font in ("宋体", "黑体", "仿宋", "楷体"):
            if font in text:
                self._assign(role, "font_east_asia", font, text, location, assignments, report)
        for font in ("Times New Roman", "Arial", "Calibri"):
            if re.search(re.escape(font), text, re.IGNORECASE):
                self._assign(role, "font_ascii", font, text, location, assignments, report)

        color_match = re.search(r"#([0-9A-Fa-f]{6})", text)
        if color_match:
            self._assign(
                role,
                "font_color_hex",
                color_match.group(1).upper(),
                text,
                location,
                assignments,
                report,
            )
        else:
            colors = (
                (r"黑色|\bblack\b", "000000"),
                (r"红色|\bred\b", "FF0000"),
                (r"蓝色|\bblue\b", "0000FF"),
            )
            for pattern, value in colors:
                if re.search(pattern, text, re.IGNORECASE):
                    self._assign(
                        role,
                        "font_color_hex",
                        value,
                        text,
                        location,
                        assignments,
                        report,
                    )
                    break

        font_size_text = re.sub(
            r"(?:段前|段后)\s*\d+(?:\.\d+)?\s*(?:pt|磅)",
            "",
            text,
            flags=re.IGNORECASE,
        )
        point_matches = re.findall(
            r"(\d+(?:\.\d+)?)\s*(?:pt|磅)", font_size_text, re.IGNORECASE
        )
        for raw in point_matches:
            self._assign(role, "font_size_pt", float(raw), text, location, assignments, report)
        for label, points in FONT_SIZE_POINTS.items():
            if label in text:
                self._assign(role, "font_size_pt", points, text, location, assignments, report)

        if "不加粗" in text or re.search(r"not\s+bold", text, re.IGNORECASE):
            self._assign(role, "bold", False, text, location, assignments, report)
        elif "加粗" in text or re.search(r"\bbold\b", text, re.IGNORECASE):
            self._assign(role, "bold", True, text, location, assignments, report)
        if "不使用斜体" in text or "正体" in text:
            self._assign(role, "italic", False, text, location, assignments, report)
        elif "斜体" in text or re.search(r"\bitalic\b", text, re.IGNORECASE):
            self._assign(role, "italic", True, text, location, assignments, report)

        alignments = (
            (r"两端对齐|justif(?:y|ied)", "justify"),
            (r"居中|center(?:ed)?", "center"),
            (r"左对齐|left[- ]aligned", "left"),
            (r"右对齐|right[- ]aligned", "right"),
        )
        for pattern, value in alignments:
            if re.search(pattern, text, re.IGNORECASE):
                self._assign(role, "alignment", value, text, location, assignments, report)

        spacing_patterns = (
            r"(\d+(?:\.\d+)?)\s*倍(?:行距)?",
            r"(\d+(?:\.\d+)?)\s*(?:x\s*)?line\s+spacing",
        )
        for pattern in spacing_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                self._assign(role, "line_spacing", float(match.group(1)), text, location, assignments, report)

        for label, field_name in (("段前", "space_before_pt"), ("段后", "space_after_pt")):
            match = re.search(rf"{label}\s*(\d+(?:\.\d+)?)\s*(?:pt|磅)", text, re.IGNORECASE)
            if match:
                self._assign(role, field_name, float(match.group(1)), text, location, assignments, report)
        indent = re.search(r"首行缩进\s*(\d+(?:\.\d+)?)\s*(?:个)?字符", text)
        if indent:
            self._assign(
                role,
                "first_line_indent_chars",
                float(indent.group(1)),
                text,
                location,
                assignments,
                report,
            )
        if "无边框" in text or "不使用边框" in text:
            self._assign(role, "paragraph_borders", False, text, location, assignments, report)

        pagination_patterns = {
            "keep_with_next": (
                (
                    r"与(?:下一段|下段|后续正文).{0,6}(?:保持同页|同页)|"
                    r"(?:标题)?不得孤悬|避免标题孤悬|keep\s+with\s+next",
                ),
                (r"允许(?:标题)?孤悬|不与(?:下一段|下段).{0,4}同页",),
            ),
            "keep_together": (
                (
                    r"(?:段落|段中|本段|段内).{0,6}(?:不得|不允许|不能).{0,6}(?:跨页|分页)|"
                    r"段内不分页|keep\s+lines\s+together",
                ),
                (r"允许(?:段落|段中|本段|段内).{0,6}(?:跨页|分页)",),
            ),
            "widow_control": (
                (r"孤行控制|避免孤行|widow(?:/orphan)?\s+control",),
                (r"取消孤行控制|不使用孤行控制|disable\s+widow",),
            ),
            "page_break_before": (
                (
                    r"另起一页|另页开始|从新页开始|段前分页|"
                    r"(?:插入|添加|使用)?分页符|page\s+break(?:\s+before)?",
                ),
                (r"不另起一页|紧接上文|取消段前分页",),
            ),
        }
        for field_name, (true_patterns, false_patterns) in pagination_patterns.items():
            value = _match_boolean_requirement(
                text,
                true_patterns=true_patterns,
                false_patterns=false_patterns,
            )
            if value is not None:
                self._assign(role, field_name, value, text, location, assignments, report)

    @staticmethod
    def _parse_header_footer(
        text: str,
        location: str,
        section_rules: dict[str, SectionRule],
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        if not re.search(r"页眉|页脚|页码|header|footer|page\s+number", text, re.IGNORECASE):
            return
        semantic_scope = re.search(r"正文|前置部分|前置页|摘要|目录", text)
        explicit_section = re.search(r"第\s*(\d+)\s*节", text)
        if semantic_scope and not explicit_section:
            warning = (
                f"{semantic_scope.group(0)}的页眉/页脚/页码要求尚不能可靠映射到 Word 节；"
                "请明确对应第几节，当前未生成执行规则。"
            )
            if warning not in report.warnings:
                report.warnings.append(warning)
            return
        if explicit_section:
            section_number = int(explicit_section.group(1))
            if section_number < 1:
                warning = "Word 节编号必须从 1 开始，当前页眉/页脚规则未生成。"
                if warning not in report.warnings:
                    report.warnings.append(warning)
                return
            rule_id = f"section-{section_number}"
            selector = SectionSelector(section_numbers=[section_number])
            label = f"第 {section_number} 节页眉页脚"
        else:
            rule_id = "all-sections"
            selector = SectionSelector(all_sections=True)
            label = "全部节页眉页脚"
        rule = section_rules.setdefault(
            rule_id,
            SectionRule(id=rule_id, label=label, selector=selector),
        )
        scope = f"section:{rule_id}"
        had_prior_assignments = any(key[0] == scope for key in assignments)
        recognized = False

        for chinese, field_name in (
            ("页眉", "header_distance_cm"),
            ("页脚", "footer_distance_cm"),
        ):
            match = re.search(
                rf"{chinese}(?:距(?:页面)?边界|距边|距离)\s*(?:为|[:：])?\s*"
                r"(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
                text,
                re.IGNORECASE,
            )
            if match:
                RequirementCompiler._assign(
                    scope,
                    field_name,
                    _to_cm(float(match.group(1)), match.group(2)),
                    text,
                    location,
                    assignments,
                    report,
                )
                recognized = True

        first_page = _match_boolean_requirement(
            text,
            true_patterns=(r"首页不同|首页页眉页脚不同|different\s+first\s+page",),
            false_patterns=(r"首页相同|首页页眉页脚相同",),
        )
        if first_page is not None:
            RequirementCompiler._assign(
                scope,
                "different_first_page",
                first_page,
                text,
                location,
                assignments,
                report,
            )
            recognized = True

        if re.search(r"页码|page\s+number", text, re.IGNORECASE):
            formats = (
                (r"小写罗马|lower[- ]?case\s+roman", "lowerRoman"),
                (r"大写罗马|upper[- ]?case\s+roman", "upperRoman"),
                (r"小写(?:英文字母|字母)|lower[- ]?case\s+letter", "lowerLetter"),
                (r"大写(?:英文字母|字母)|upper[- ]?case\s+letter", "upperLetter"),
                (r"阿拉伯数字|decimal", "decimal"),
            )
            for pattern, value in formats:
                if re.search(pattern, text, re.IGNORECASE):
                    RequirementCompiler._assign(
                        scope,
                        "page_number_format",
                        value,
                        text,
                        location,
                        assignments,
                        report,
                    )
                    recognized = True
                    break
            start = re.search(
                r"页码.{0,10}(?:从|起始(?:值|页码)?(?:为)?)\s*(\d+)\s*(?:开始)?|"
                r"page\s+number.{0,10}start(?:s|ing)?\s+(?:at|from)\s*(\d+)",
                text,
                re.IGNORECASE,
            )
            if start:
                value = int(next(group for group in start.groups() if group is not None))
                RequirementCompiler._assign(
                    scope,
                    "page_number_start",
                    value,
                    text,
                    location,
                    assignments,
                    report,
                )
                recognized = True
            container = None
            if re.search(r"页脚|footer", text, re.IGNORECASE):
                container = "footer"
            elif re.search(r"页眉|header", text, re.IGNORECASE):
                container = "header"
            alignment = None
            for pattern, value in (
                (r"居中|center", "center"),
                (r"右侧|右边|右对齐|right", "right"),
                (r"左侧|左边|左对齐|left", "left"),
            ):
                if re.search(pattern, text, re.IGNORECASE):
                    alignment = value
                    break
            if container and alignment:
                RequirementCompiler._assign(
                    scope,
                    "page_number_position",
                    f"{container}_{alignment}",
                    text,
                    location,
                    assignments,
                    report,
                )
                recognized = True
            required = _match_boolean_requirement(
                text,
                true_patterns=(r"显示页码|设置页码|编排页码|page\s+number",),
                false_patterns=(r"不显示页码|无页码|不编页码|取消页码",),
            )
            if required is not None or recognized:
                RequirementCompiler._assign(
                    scope,
                    "page_number_required",
                    required if required is not None else True,
                    text,
                    location,
                    assignments,
                    report,
                )
                recognized = True

        if not recognized:
            if not had_prior_assignments:
                section_rules.pop(rule_id, None)
            warning = f"未能把页眉/页脚要求转换为受支持字段：{text.strip()}"
            if warning not in report.warnings:
                report.warnings.append(warning)

    @staticmethod
    def _parse_tables(
        text: str,
        location: str,
        table_rules: dict[str, TableRule],
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        RequirementCompiler._parse_table_content(
            text, location, table_rules, assignments, report
        )
        RequirementCompiler._parse_table_geometry(
            text, location, table_rules, assignments, report
        )
        declares_three_line = bool(
            re.search(r"三线表|three[- ]line\s+table", text, re.IGNORECASE)
        )
        declares_pagination = bool(
            re.search(
                r"跨页.{0,8}(?:重复表头|重复前\s*\d+\s*行)|"
                r"表头.{0,8}(?:每页|跨页).{0,8}重复|"
                r"repeat(?:ed)?\s+header(?:\s+rows?)?|"
                r"(?:表格)?各?行.{0,8}(?:不得|不允许|不能|允许).{0,8}跨页|"
                r"表题.{0,8}(?:保持同页|不得.{0,4}分页|不与表格分页)",
                text,
                re.IGNORECASE,
            )
        )
        if re.search(r"(?:整张|整个)?表格不得跨页|表格不跨页", text) and not any(
            "整张表保持同页" in warning for warning in report.warnings
        ):
            report.warnings.append(
                "整张表保持同页目前无法在 Word/WPS 中可靠自动执行，未将其改写为‘表格行不得跨页断开’。"
            )

        if declares_pagination or "pagination" in table_rules:
            pagination = table_rules.setdefault(
                "pagination",
                TableRule(id="pagination", label="表格跨页规则", kind="pagination"),
            )
            repeat_header = _match_boolean_requirement(
                text,
                true_patterns=(
                    r"跨页.{0,8}重复表头",
                    r"跨页.{0,8}重复前\s*\d+\s*行",
                    r"表头.{0,8}(?:每页|跨页).{0,8}重复",
                    r"repeat(?:ed)?\s+header(?:\s+rows?)?",
                ),
                false_patterns=(r"跨页.{0,8}不重复表头", r"表头.{0,8}无需重复"),
            )
            if repeat_header is not None:
                RequirementCompiler._assign(
                    "table:pagination",
                    "repeat_header",
                    repeat_header,
                    text,
                    location,
                    assignments,
                    report,
                )
            allow_row_break = _match_boolean_requirement(
                text,
                true_patterns=(r"允许(?:表格)?各?行.{0,8}跨页",),
                false_patterns=(
                    r"(?:表格)?各?行.{0,8}(?:不得|不允许|不能).{0,8}跨页",
                    r"rows?\s+(?:must|shall)\s+not\s+split\s+across\s+pages?",
                ),
            )
            if allow_row_break is not None:
                RequirementCompiler._assign(
                    "table:pagination",
                    "allow_row_break_across_pages",
                    allow_row_break,
                    text,
                    location,
                    assignments,
                    report,
                )
            keep_caption = _match_boolean_requirement(
                text,
                true_patterns=(
                    r"表题.{0,8}(?:与表格)?保持同页",
                    r"表题.{0,8}不得.{0,4}(?:与表格)?分页",
                    r"表题不与表格分页",
                ),
                false_patterns=(r"允许表题.{0,8}(?:与表格)?分页",),
            )
            if keep_caption is not None:
                RequirementCompiler._assign(
                    "table:pagination",
                    "keep_caption_with_table",
                    keep_caption,
                    text,
                    location,
                    assignments,
                    report,
                )

            header_rows = _extract_header_rows(text)
            if header_rows is not None:
                RequirementCompiler._assign(
                    "table:pagination",
                    "header_rows",
                    header_rows,
                    text,
                    location,
                    assignments,
                    report,
                )
        if not declares_three_line and "three-line" not in table_rules:
            return
        rule = table_rules.setdefault(
            "three-line",
            TableRule(id="three-line", label="三线表", kind="three_line"),
        )
        if declares_three_line and not any(
            item.scope == "table:three-line" and item.field == "kind"
            for item in report.evidence
        ):
            report.evidence.append(
                RuleEvidence(
                    id=f"evidence-{len(report.evidence) + 1}",
                    scope="table:three-line",
                    field="kind",
                    value="three_line",
                    location=location,
                    excerpt=text.strip(),
                    confidence=0.98,
                )
            )

        combined_outer = re.search(
            r"(?:顶线|上框线).{0,5}(?:和|与|、|及).{0,5}(?:底线|下框线)"
            r"\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*(?:pt|磅)",
            text,
            re.IGNORECASE,
        )
        if combined_outer:
            value = float(combined_outer.group(1))
            for field_name in ("top_border_pt", "bottom_border_pt"):
                RequirementCompiler._assign(
                    "table:three-line",
                    field_name,
                    value,
                    text,
                    location,
                    assignments,
                    report,
                )

        patterns = {
            "top_border_pt": r"(?:顶线|上框线)\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*(?:pt|磅)",
            "header_bottom_border_pt": (
                r"(?:表头(?:下|底)?(?:横线|框线|线)|栏目线|中线)"
                r"\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*(?:pt|磅)"
            ),
            "bottom_border_pt": r"(?:底线|下框线)\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*(?:pt|磅)",
        }
        for field_name, pattern in patterns.items():
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                RequirementCompiler._assign(
                    "table:three-line",
                    field_name,
                    float(match.group(1)),
                    text,
                    location,
                    assignments,
                    report,
                )
        header_rows = _extract_header_rows(text)
        if header_rows is not None:
            RequirementCompiler._assign(
                "table:three-line",
                "header_rows",
                header_rows,
                text,
                location,
                assignments,
                report,
            )

    @staticmethod
    def _parse_table_content(
        text: str,
        location: str,
        table_rules: dict[str, TableRule],
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        content_context = bool(
            re.search(
                r"表(?:格)?(?:内|中)(?:文字|内容)|单元格(?:内)?(?:文字|内容)|"
                r"表头(?:文字|内容)|表体(?:文字|内容)|数据行(?:文字|内容)",
                text,
            )
        )
        recognized = False
        scope = "table:content"

        def ensure() -> TableRule:
            return table_rules.setdefault(
                "content",
                TableRule(id="content", label="表格内容格式", kind="content"),
            )

        table_alignment = re.search(
            r"表格(?:整体)?\s*(?:应|须|需要|为|采用)?\s*"
            r"(居中|左对齐|右对齐|center(?:ed)?|left[- ]aligned|right[- ]aligned)",
            text,
            re.IGNORECASE,
        )
        if table_alignment:
            value = _alignment_value(table_alignment.group(1))
            ensure()
            RequirementCompiler._assign(
                scope, "table_alignment", value, text, location, assignments, report
            )
            recognized = True

        vertical = re.search(
            r"(?:单元格|表内|表格内).{0,12}"
            r"(垂直居中|顶端对齐|顶部对齐|底端对齐|底部对齐|"
            r"vertically\s+centered?|top[- ]aligned|bottom[- ]aligned)",
            text,
            re.IGNORECASE,
        )
        if vertical:
            raw = vertical.group(1).lower()
            value = "center" if "居中" in raw or "center" in raw else (
                "top" if "顶" in raw or "top" in raw else "bottom"
            )
            ensure()
            RequirementCompiler._assign(
                scope,
                "cell_vertical_alignment",
                value,
                text,
                location,
                assignments,
                report,
            )
            recognized = True

        alignment_scopes = (
            (r"表头(?:文字|内容)?.{0,12}", "header_alignment"),
            (r"(?:表体|数据行|表格正文)(?:文字|内容)?.{0,12}", "body_alignment"),
            (r"(?:表(?:格)?(?:内|中)(?:文字|内容)|单元格(?:内)?文字).{0,12}", "paragraph_alignment"),
        )
        alignment_pattern = (
            r"(两端对齐|居中|左对齐|右对齐|justif(?:y|ied)|center(?:ed)?|"
            r"left[- ]aligned|right[- ]aligned)"
        )
        for prefix, field_name in alignment_scopes:
            match = re.search(prefix + alignment_pattern, text, re.IGNORECASE)
            if match:
                ensure()
                RequirementCompiler._assign(
                    scope,
                    field_name,
                    _alignment_value(match.group(1)),
                    text,
                    location,
                    assignments,
                    report,
                )
                recognized = True

        if content_context:
            for font in ("宋体", "黑体", "仿宋", "楷体"):
                if font in text:
                    ensure()
                    RequirementCompiler._assign(
                        scope,
                        "font_east_asia",
                        font,
                        text,
                        location,
                        assignments,
                        report,
                    )
                    recognized = True
            for font in ("Times New Roman", "Arial", "Calibri"):
                if re.search(re.escape(font), text, re.IGNORECASE):
                    ensure()
                    RequirementCompiler._assign(
                        scope,
                        "font_ascii",
                        font,
                        text,
                        location,
                        assignments,
                        report,
                    )
                    recognized = True
            point = re.search(r"(\d+(?:\.\d+)?)\s*(?:pt|磅)(?!\s*(?:线|边框))", text, re.IGNORECASE)
            if point:
                ensure()
                RequirementCompiler._assign(
                    scope,
                    "font_size_pt",
                    float(point.group(1)),
                    text,
                    location,
                    assignments,
                    report,
                )
                recognized = True
            for label, value in FONT_SIZE_POINTS.items():
                if label in text:
                    ensure()
                    RequirementCompiler._assign(
                        scope,
                        "font_size_pt",
                        value,
                        text,
                        location,
                        assignments,
                        report,
                    )
                    recognized = True

        bold_scopes = (
            (r"表头(?:文字|内容)?.{0,10}", "header_bold"),
            (r"(?:表体|数据行|表格正文)(?:文字|内容)?.{0,10}", "body_bold"),
            (r"(?:表(?:格)?(?:内|中)(?:文字|内容)|单元格(?:内)?文字).{0,10}", "bold"),
        )
        for prefix, field_name in bold_scopes:
            value = _match_boolean_requirement(
                text,
                true_patterns=(prefix + r"(?:加粗|bold)",),
                false_patterns=(prefix + r"(?:不加粗|常规字重|not\s+bold)",),
            )
            if value is not None:
                ensure()
                RequirementCompiler._assign(
                    scope, field_name, value, text, location, assignments, report
                )
                recognized = True

        header_rows = _extract_header_rows(text)
        if recognized and header_rows is not None:
            ensure()
            RequirementCompiler._assign(
                scope,
                "header_rows",
                header_rows,
                text,
                location,
                assignments,
                report,
            )

    @staticmethod
    def _parse_table_geometry(
        text: str,
        location: str,
        table_rules: dict[str, TableRule],
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        if not re.search(r"表格|列宽|单元格|表\s*\d+", text):
            return
        if re.search(r"(?:表|Table\s*)\s*\d+", text, re.IGNORECASE) and not re.search(
            r"所有|全部|all\s+tables?", text, re.IGNORECASE
        ):
            if re.search(r"宽度|列宽|内边距|自动调整", text):
                warning = (
                    "按单个表号选择表格目前不能可靠映射到表格对象；"
                    "请在规则包中使用相邻题注正则，当前未生成该条表格几何规则。"
                )
                if warning not in report.warnings:
                    report.warnings.append(warning)
            return
        scope = "table:geometry"
        recognized = False

        def ensure() -> TableRule:
            return table_rules.setdefault(
                "geometry",
                TableRule(id="geometry", label="表格几何格式", kind="geometry"),
            )

        width = re.search(
            r"(?:所有|全部)?表格(?:总)?宽度\s*(?:为|[:：])?\s*"
            r"(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
            text,
            re.IGNORECASE,
        )
        if width:
            ensure()
            RequirementCompiler._assign(
                scope,
                "table_width_cm",
                _to_cm(float(width.group(1)), width.group(2)),
                text,
                location,
                assignments,
                report,
            )
            recognized = True

        columns = _extract_column_widths(text)
        if columns:
            ensure()
            RequirementCompiler._assign(
                scope,
                "column_widths_cm",
                columns,
                text,
                location,
                assignments,
                report,
            )
            recognized = True

        autofit = _match_boolean_requirement(
            text,
            true_patterns=(r"根据内容自动调整|自动调整(?:表格|列宽)|auto\s*fit",),
            false_patterns=(
                r"固定列宽|取消自动调整|不(?:允许|使用|根据内容)?自动调整|"
                r"禁止自动调整|fixed\s+column\s+width",
            ),
        )
        if autofit is not None:
            ensure()
            RequirementCompiler._assign(
                scope, "autofit", autofit, text, location, assignments, report
            )
            recognized = True

        margin_assignments: list[tuple[str, float]] = []
        all_margin = re.search(
            r"单元格(?:四周)?内边距\s*(?:为|[:：])?\s*"
            r"(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
            text,
        )
        if all_margin:
            value = _to_cm(float(all_margin.group(1)), all_margin.group(2))
            margin_assignments.extend(
                (field_name, value)
                for field_name in (
                    "cell_margin_top_cm",
                    "cell_margin_bottom_cm",
                    "cell_margin_left_cm",
                    "cell_margin_right_cm",
                )
            )
        for label, fields in (
            ("上下", ("cell_margin_top_cm", "cell_margin_bottom_cm")),
            ("左右", ("cell_margin_left_cm", "cell_margin_right_cm")),
            ("上", ("cell_margin_top_cm",)),
            ("下", ("cell_margin_bottom_cm",)),
            ("左", ("cell_margin_left_cm",)),
            ("右", ("cell_margin_right_cm",)),
        ):
            match = re.search(
                rf"单元格{label}内边距\s*(?:为|[:：])?\s*"
                r"(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米)",
                text,
            )
            if match:
                value = _to_cm(float(match.group(1)), match.group(2))
                margin_assignments.extend((field_name, value) for field_name in fields)
        for field_name, value in margin_assignments:
            ensure()
            RequirementCompiler._assign(
                scope, field_name, value, text, location, assignments, report
            )
            recognized = True

        if recognized and columns and width and abs(sum(columns) - _to_cm(float(width.group(1)), width.group(2))) > 0.03:
            warning = "表格总宽度与列宽之和不一致；总宽度保持未约束，以明确列宽为准。"
            if warning not in report.warnings:
                report.warnings.append(warning)

    @staticmethod
    def _parse_structures(
        text: str,
        location: str,
        structural_rules: dict[str, StructuralRule],
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        lowered = text.lower()
        mentions = {
            "figure_caption": bool(re.search(r"图|figure", lowered)),
            "table_caption": bool(re.search(r"表|table", lowered)),
            "equation_number": bool(re.search(r"公式|equation", lowered)),
        }
        positions = {
            "figure_caption": (
                (r"图(?:题|注)?.{0,8}(?:置于|位于|放在)?图(?:片)?(?:的)?下(?:方|面)?|figure caption.{0,12}below", "below"),
                (r"图(?:题|注)?.{0,8}(?:置于|位于|放在)?图(?:片)?(?:的)?上(?:方|面)?|figure caption.{0,12}above", "above"),
            ),
            "table_caption": (
                (r"表(?:题|注)?.{0,8}(?:置于|位于|放在)?表(?:格)?(?:的)?上(?:方|面)?|table caption.{0,12}above", "above"),
                (r"表(?:题|注)?.{0,8}(?:置于|位于|放在)?表(?:格)?(?:的)?下(?:方|面)?|table caption.{0,12}below", "below"),
            ),
            "equation_number": (
                (r"公式编号.{0,10}(?:右侧|右边|最右)|equation number.{0,12}right", "right"),
            ),
        }
        labels = {
            "figure_caption": "图题",
            "table_caption": "表题",
            "equation_number": "公式编号",
        }

        def ensure(kind: str) -> StructuralRule:
            return structural_rules.setdefault(
                kind,
                StructuralRule(
                    id=kind.replace("_", "-"),
                    label=labels[kind],
                    kind=kind,
                ),
            )

        for kind, patterns in positions.items():
            if not mentions[kind]:
                continue
            for pattern, value in patterns:
                if re.search(pattern, lowered, re.IGNORECASE):
                    ensure(kind)
                    RequirementCompiler._assign(
                        f"structure:{kind}",
                        "position",
                        value,
                        text,
                        location,
                        assignments,
                        report,
                    )
                    break

        continuous = bool(
            re.search(
                r"连续编号|顺序编号|依次编号|编号连续|continuous(?:ly)?\s+numbered",
                lowered,
                re.IGNORECASE,
            )
        )
        if continuous:
            start_match = re.search(
                r"从\s*(\d+)\s*开始|starting\s+(?:at|from)\s*(\d+)",
                lowered,
                re.IGNORECASE,
            )
            start_at = int(next(group for group in start_match.groups() if group)) if start_match else 1
            for kind, mentioned in mentions.items():
                if not mentioned:
                    continue
                ensure(kind)
                RequirementCompiler._assign(
                    f"structure:{kind}",
                    "numbering",
                    "continuous_arabic",
                    text,
                    location,
                    assignments,
                    report,
                )
                RequirementCompiler._assign(
                    f"structure:{kind}",
                    "start_at",
                    start_at,
                    text,
                    location,
                    assignments,
                    report,
                )

        chapter_numbering = bool(
            re.search(
                r"按章编号|分章编号|每章(?:重新|分别|单独)?编号|numbered\s+by\s+chapter",
                lowered,
                re.IGNORECASE,
            )
        )
        if chapter_numbering:
            start_match = re.search(
                r"(?:章内)?从\s*(\d+)\s*开始|starting\s+(?:at|from)\s*(\d+)",
                lowered,
                re.IGNORECASE,
            )
            start_at = int(next(group for group in start_match.groups() if group)) if start_match else 1
            for kind, mentioned in mentions.items():
                if not mentioned:
                    continue
                numbering = "chapter_decimal" if kind == "equation_number" else "chapter_hyphen"
                if kind != "equation_number" and re.search(
                    r"(?:图|表)\s*\d+\s*\.\s*\d+", lowered
                ):
                    numbering = "chapter_decimal"
                if kind == "equation_number" and re.search(
                    r"公式.{0,12}\d+\s*-\s*\d+", lowered
                ):
                    numbering = "chapter_hyphen"
                ensure(kind)
                RequirementCompiler._assign(
                    f"structure:{kind}",
                    "numbering",
                    numbering,
                    text,
                    location,
                    assignments,
                    report,
                )
                RequirementCompiler._assign(
                    f"structure:{kind}",
                    "start_at",
                    start_at,
                    text,
                    location,
                    assignments,
                    report,
                )
    @staticmethod
    def _parse_characters(
        text: str,
        location: str,
        character_rules: dict[str, CharacterRule],
        report: CompilationReport,
    ) -> None:
        definitions = (
            (
                "repeated_spaces",
                r"不得(?:出现|使用)?连续空格|禁止连续空格|no repeated spaces",
                "不得存在连续空格",
            ),
            (
                "space_before_chinese_punctuation",
                r"中文标点前(?:不得|不能|不应)(?:有|留)?空格|no spaces? before chinese punctuation",
                "中文标点前不得存在空格",
            ),
            (
                "single_appendix_plain_numbering",
                r"(?:只有|仅有|单个|一个)附录.{0,20}(?:不(?:使用|要).{0,6}[A-Z](?:/|、|，)?[A-Z]?|直接(?:写|使用)?附录|不加字母编号)",
                "单一附录不使用字母编号，子标题从 1 开始",
            ),
        )
        for kind, pattern, label in definitions:
            if re.search(pattern, text, re.IGNORECASE) and kind not in character_rules:
                character_rules[kind] = CharacterRule(
                    id=kind.replace("_", "-"),
                    label=label,
                    kind=kind,
                    severity="warning",
                )
                report.evidence.append(
                    RuleEvidence(
                        id=f"evidence-{len(report.evidence) + 1}",
                        scope="character",
                        field=kind,
                        value=True,
                        location=location,
                        excerpt=text.strip(),
                        confidence=0.95,
                    )
                )

    @staticmethod
    def _assign(
        scope: str,
        field_name: str,
        value: Any,
        excerpt: str,
        location: str,
        assignments: dict,
        report: CompilationReport,
    ) -> None:
        evidence = RuleEvidence(
            id=f"evidence-{len(report.evidence) + 1}",
            scope=scope,
            field=field_name,
            value=value,
            location=location,
            excerpt=excerpt.strip(),
            confidence=0.95,
        )
        report.evidence.append(evidence)
        assignments.setdefault((scope, field_name), []).append(evidence)

    @staticmethod
    def _resolve_conflicts(
        page: PageRule,
        role_rules: dict[str, ParagraphRule],
        table_rules: dict[str, TableRule],
        structural_rules: dict[str, StructuralRule],
        section_rules: dict[str, SectionRule],
        figure_rules: dict[str, FigureRule],
        assignments: dict[tuple[str, str], list[RuleEvidence]],
        report: CompilationReport,
    ) -> None:
        for (scope, field_name), evidence in assignments.items():
            unique_values = []
            for item in evidence:
                if item.value not in unique_values:
                    unique_values.append(item.value)
            if scope == "page":
                target = page
            elif scope.startswith("table:"):
                target = table_rules[scope.split(":", 1)[1]]
            elif scope.startswith("section:"):
                target = section_rules[scope.split(":", 1)[1]]
            elif scope.startswith("figure:"):
                target = figure_rules[scope.split(":", 1)[1]]
            elif scope.startswith("structure:"):
                target = structural_rules[scope.split(":", 1)[1]]
            else:
                target = role_rules[scope]
            if (
                scope.startswith("figure:")
                and field_name in {"width_cm", "max_width_cm"}
                and any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not 0 < value <= 100
                    for value in unique_values
                )
            ):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message=f"{field_name} 必须大于 0 且不超过 100 厘米。",
                    )
                )
                continue
            if (
                scope.startswith("table:")
                and getattr(target, "kind", None) == "geometry"
                and field_name == "column_widths_cm"
                and any(
                    not isinstance(value, list)
                    or not value
                    or sum(value) > 100
                    or any(
                        isinstance(item, bool)
                        or not isinstance(item, (int, float))
                        or not 0 < item <= 100
                        for item in value
                    )
                    for value in unique_values
                )
            ):
                setattr(target, field_name, [])
                report.warnings.append(
                    "列宽列表包含无效值或总和超过 100 厘米，当前未生成列宽执行规则。"
                )
                continue
            if (
                scope.startswith("table:")
                and getattr(target, "kind", None) == "geometry"
                and field_name == "table_width_cm"
                and any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not 0 < value <= 100
                    for value in unique_values
                )
            ):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message="表格总宽度必须大于 0 且不超过 100 厘米。",
                    )
                )
                continue
            if (
                scope.startswith("table:")
                and getattr(target, "kind", None) == "geometry"
                and field_name.startswith("cell_margin_")
                and any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not 0 <= value <= 10
                    for value in unique_values
                )
            ):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message=f"{field_name} 必须在 0 至 10 厘米之间。",
                    )
                )
                continue
            if (
                scope.startswith("table:")
                and getattr(target, "kind", None) == "content"
                and field_name == "font_size_pt"
                and any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not 1 <= value <= 200
                    or abs(value * 2 - round(value * 2)) > 1e-9
                    for value in unique_values
                )
            ):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message="表格字号必须在 1 至 200 磅之间，并以 0.5 磅递增。",
                    )
                )
                continue
            if (
                scope.startswith("table:")
                and field_name.endswith("_border_pt")
                and any(not _valid_docx_border_width(value) for value in unique_values)
            ):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message=(
                            f"{field_name} 包含 DOCX 无法精确表示的值："
                            + "、".join(f"{value:g}" for value in unique_values)
                            + " 磅。"
                        ),
                    )
                )
                continue
            if scope.startswith("section:") and field_name == "page_number_start" and any(
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 1
                for value in unique_values
            ):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message="页码起始值必须是大于或等于 1 的整数。",
                    )
                )
                continue
            if scope.startswith("section:") and field_name in {
                "header_distance_cm",
                "footer_distance_cm",
            } and any(not 0 <= value <= 10 for value in unique_values):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message=f"{field_name} 必须在 0 至 10 厘米之间。",
                    )
                )
                continue
            if (
                scope.startswith("table:")
                and field_name == "header_rows"
                and any(
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or value < 1
                    for value in unique_values
                )
            ):
                setattr(target, field_name, None)
                report.gaps.append(
                    RuleGap(
                        scope=scope,
                        field=field_name,
                        message="表头行数必须是大于或等于 1 的整数。",
                    )
                )
                continue
            if len(unique_values) == 1:
                setattr(target, field_name, unique_values[0])
            else:
                setattr(target, field_name, None)
                report.conflicts.append(
                    RuleConflict(
                        scope=scope,
                        field=field_name,
                        values=unique_values,
                        evidence_ids=[item.id for item in evidence],
                        message=f"{scope}.{field_name} 出现互相冲突的要求，已保持未约束。",
                    )
                )

    @staticmethod
    def _record_figure_gaps(
        figure_rules: dict[str, FigureRule], report: CompilationReport
    ) -> None:
        for rule in figure_rules.values():
            if rule.width_cm is None or rule.max_width_cm is None:
                continue
            rule.width_cm = None
            rule.max_width_cm = None
            report.warnings.append(
                "图片宽度同时声明了精确值和上限，两个尺寸要求均保持未约束；"
                "请只保留其中一种。"
            )

    @staticmethod
    def _record_table_gaps(
        table_rules: dict[str, TableRule],
        assignments: dict[tuple[str, str], list[RuleEvidence]],
        report: CompilationReport,
    ) -> None:
        for rule_id, rule in table_rules.items():
            scope = f"table:{rule_id}"
            if rule.kind == "geometry":
                if (
                    rule.table_width_cm is not None
                    and rule.column_widths_cm
                    and abs(sum(rule.column_widths_cm) - rule.table_width_cm) > 0.03
                ):
                    rule.table_width_cm = None
                if rule.autofit is True and (
                    rule.table_width_cm is not None or rule.column_widths_cm
                ):
                    rule.autofit = None
                    report.warnings.append(
                        "精确表格宽度与‘根据内容自动调整’冲突；自动调整保持未约束。"
                    )
                continue
            if rule.kind == "content":
                if rule_needs_header_rows(rule) and rule.header_rows is None and not any(
                    item.scope == scope and item.field == "header_rows"
                    for item in report.gaps
                ):
                    report.gaps.append(
                        RuleGap(
                            scope=scope,
                            field="header_rows",
                            message="表头/表体格式已声明，但未给出表头行数。",
                        )
                    )
                continue
            if rule.kind == "pagination":
                if rule.repeat_header is True and rule.header_rows is None and not any(
                    item.scope == scope and item.field == "header_rows"
                    for item in report.gaps
                ):
                    report.gaps.append(
                        RuleGap(
                            scope=scope,
                            field="header_rows",
                            message="跨页重复表头已声明，但未给出表头行数。",
                        )
                    )
                continue
            labels = {
                "header_rows": "表头行数",
                "top_border_pt": "顶线线宽",
                "header_bottom_border_pt": "表头分隔线线宽",
                "bottom_border_pt": "底线线宽",
            }
            for field_name, label in labels.items():
                value = getattr(rule, field_name)
                unsupported = (
                    field_name.endswith("_border_pt")
                    and value is not None
                    and not _valid_docx_border_width(value)
                )
                if unsupported:
                    setattr(rule, field_name, None)
                    message = (
                        f"{label} {value:g} 磅无法由 DOCX 精确表示；"
                        "请输入 0.25 至 12 磅之间、步进为 0.125 磅的值。"
                    )
                elif value is None and (scope, field_name) not in assignments:
                    message = f"三线表已声明，但未给出{label}。"
                else:
                    continue
                if not any(item.scope == scope and item.field == field_name for item in report.gaps):
                    report.gaps.append(
                        RuleGap(
                            scope=scope,
                            field=field_name,
                            message=message,
                        )
                    )


def _match_boolean_requirement(
    text: str,
    *,
    true_patterns: tuple[str, ...],
    false_patterns: tuple[str, ...],
) -> bool | None:
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in false_patterns):
        return False
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in true_patterns):
        return True
    return None


def _alignment_value(raw: str) -> str:
    lowered = raw.lower()
    if "两端" in raw or "justif" in lowered:
        return "justify"
    if "居中" in raw or "center" in lowered:
        return "center"
    if "右" in raw or "right" in lowered:
        return "right"
    return "left"


def _extract_header_rows(text: str) -> int | None:
    patterns = (
        r"前\s*(\d+)\s*行(?:作为|为)?表头",
        r"表头(?:共|为|占)?\s*(\d+)\s*行",
        r"重复前\s*(\d+)\s*行",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return int(match.group(1))
    return None


def _extract_column_widths(text: str) -> list[float]:
    match = re.search(
        r"列宽(?:依次)?\s*(?:为|[:：])?\s*"
        r"((?:\d+(?:\.\d+)?\s*[、,，\s]*)+)"
        r"(cm|厘米|mm|毫米)",
        text,
        re.IGNORECASE,
    )
    if not match:
        return []
    values = [float(value) for value in re.findall(r"\d+(?:\.\d+)?", match.group(1))]
    return [_to_cm(value, match.group(2)) for value in values]


def extract_requirement_lines(path: str | Path) -> tuple[list[SourceLine], str]:
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(source)
    suffix = source.suffix.lower()
    if suffix in {".txt", ".md"}:
        text = _read_text(source)
        return _text_lines(text, "line"), suffix.lstrip(".")
    if suffix == ".docx":
        document = Document(source)
        lines = [
            SourceLine(location=f"paragraph:{index + 1}", text=paragraph.text.strip())
            for index, paragraph in enumerate(document.paragraphs)
            if paragraph.text.strip()
        ]
        for table_index, table in enumerate(document.tables):
            for row_index, row in enumerate(table.rows):
                for column_index, cell in enumerate(row.cells):
                    text = " ".join(p.text.strip() for p in cell.paragraphs if p.text.strip())
                    if text:
                        lines.append(
                            SourceLine(
                                location=f"table:{table_index + 1}:{row_index + 1}:{column_index + 1}",
                                text=text,
                            )
                        )
        return lines, "docx"
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("PDF requirement extraction needs pypdf") from exc
        reader = PdfReader(source)
        lines: list[SourceLine] = []
        for page_index, page in enumerate(reader.pages):
            for line_index, line in enumerate((page.extract_text() or "").splitlines()):
                if line.strip():
                    lines.append(
                        SourceLine(
                            location=f"page:{page_index + 1}:line:{line_index + 1}",
                            text=line.strip(),
                        )
                    )
        return lines, "pdf"
    raise ValueError(f"Unsupported requirement file type: {suffix or '<none>'}")


def save_compilation_report(report: CompilationReport, path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def new_role_rule(role: str) -> ParagraphRule:
    label, styles = ROLE_DEFINITIONS[role]
    text_pattern = None
    if role == "body-start":
        text_pattern = r"^\s*(?:1(?:[ \t\u3000]|$)|第一章(?:[ \t\u3000]|$))"
        styles = []
    elif role == "references":
        text_pattern = r"^\s*(?:参考文献|References)\s*$"
        styles = []
    elif role == "appendix":
        text_pattern = r"^\s*(?:附录|Appendix)(?:[ \t\u3000]|$)"
        styles = []
    return ParagraphRule(
        id=role,
        label=label,
        selector=ParagraphSelector(style_names=styles, text_pattern=text_pattern),
    )


def _detect_roles(text: str) -> list[str]:
    lowered = text.lower()
    if re.search(r"正文(?:页码|页眉|页脚)", lowered):
        return []
    page_start = bool(
        re.search(r"另起一页|另页开始|从新页开始|段前分页|分页符|page\s+break", lowered)
    )
    semantic_roles: list[str] = []
    if page_start and re.search(r"摘要.{0,16}正文|正文.{0,16}摘要", lowered):
        semantic_roles.append("body-start")
    if page_start and re.search(r"参考文献|references", lowered):
        semantic_roles.append("references")
    if page_start and re.search(r"附录|appendix", lowered):
        semantic_roles.append("appendix")
    if semantic_roles:
        return semantic_roles
    if re.search(r"三级标题|third[- ]level heading|heading 3", lowered):
        return ["heading-3"]
    if re.search(r"二级标题|second[- ]level heading|heading 2", lowered):
        return ["heading-2"]
    if re.search(r"一级标题|章标题|first[- ]level heading|heading 1", lowered):
        return ["heading-1"]
    if re.search(r"论文题目|论文标题|文题|document title", lowered):
        return ["title"]
    if re.search(r"图题|表题|题注|caption", lowered):
        return ["caption"]
    if re.search(r"正文|body text|body:", lowered):
        return ["body"]
    return []


def _fragments(text: str) -> list[str]:
    return [item.strip() for item in re.split(r"[。\n]+", text) if item.strip()]


def _to_cm(value: float, unit: str) -> float:
    return round(value / 10, 3) if unit.lower() in {"mm", "毫米"} else value


def _valid_docx_border_width(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and 0.25 <= value <= 12
        and abs(value * 8 - round(value * 8)) <= 1e-9
    )


def _read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise UnicodeDecodeError("unknown", b"", 0, 1, f"Cannot decode {path}")


def _text_lines(text: str, prefix: str) -> list[SourceLine]:
    return [
        SourceLine(location=f"{prefix}:{index + 1}", text=line.strip())
        for index, line in enumerate(text.splitlines())
        if line.strip()
    ]


def _slug(value: str) -> str:
    cleaned = "-".join(value.lower().split())
    return "".join(character for character in cleaned if character.isalnum() or character == "-")
