from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .agent_models import utc_now
from .models import FormatRulePack
from .requirements import new_role_rule


PAGE_FIELDS = {"width_cm", "height_cm", "top_cm", "bottom_cm", "left_cm", "right_cm"}
NUMBER_FIELDS = PAGE_FIELDS | {
    "font_size_pt",
    "line_spacing",
    "space_before_pt",
    "space_after_pt",
    "first_line_indent_chars",
}
BOOLEAN_FIELDS = {"bold", "italic", "paragraph_borders"}
ALIGNMENTS = {"left", "center", "right", "justify", "distribute"}


@dataclass(slots=True)
class MergeDecision:
    scope: str
    field: str
    proposed_value: str
    status: str
    reason: str
    evidence_excerpt: str
    confidence: float


@dataclass(slots=True)
class ModelMergeReport:
    request_id: str
    source_rules: str
    output_rules: str
    minimum_confidence: float
    decisions: list[MergeDecision] = field(default_factory=list)
    uncertainties: list[dict[str, str]] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["summary"] = {
            "applied_count": sum(item.status == "applied" for item in self.decisions),
            "conflict_count": sum(item.status == "conflict" for item in self.decisions),
            "skipped_count": sum(item.status.startswith("skipped") for item in self.decisions),
            "already_satisfied_count": sum(
                item.status == "already_satisfied" for item in self.decisions
            ),
            "uncertainty_count": len(self.uncertainties),
        }
        return payload


class ModelRuleMerger:
    """Merge grounded model suggestions only into currently unconstrained fields."""

    def merge(
        self,
        rules: FormatRulePack,
        suggestions: dict[str, Any],
        *,
        request_id: str,
        source_rules: str,
        output_rules: str,
        minimum_confidence: float = 0.85,
    ) -> ModelMergeReport:
        report = ModelMergeReport(
            request_id=request_id,
            source_rules=source_rules,
            output_rules=output_rules,
            minimum_confidence=minimum_confidence,
            uncertainties=list(suggestions.get("uncertainties", [])),
        )
        role_map = {rule.id: rule for rule in rules.paragraphs}
        for suggestion in suggestions.get("suggestions", []):
            scope = suggestion["scope"]
            field_name = suggestion["field"]
            raw_value = suggestion["value"]
            confidence = float(suggestion["confidence"])
            evidence = suggestion["evidence_excerpt"]
            if confidence < minimum_confidence:
                report.decisions.append(
                    self._decision(
                        suggestion,
                        "skipped_low_confidence",
                        f"置信度低于 {minimum_confidence}",
                    )
                )
                continue
            try:
                value = _parse_value(field_name, raw_value)
                target = _target_for(rules, role_map, scope, field_name)
            except ValueError as exc:
                report.decisions.append(
                    self._decision(suggestion, "skipped_invalid", str(exc))
                )
                continue
            existing = getattr(target, field_name)
            if existing is None:
                setattr(target, field_name, value)
                report.decisions.append(
                    self._decision(suggestion, "applied", "填补离线编译未识别的字段")
                )
            elif _equivalent(existing, value):
                report.decisions.append(
                    self._decision(suggestion, "already_satisfied", "与现有规则一致")
                )
            else:
                report.decisions.append(
                    self._decision(
                        suggestion,
                        "conflict",
                        f"现有值 {existing!r} 与模型建议 {value!r} 冲突，未覆盖",
                    )
                )

        summary = report.to_dict()["summary"]
        previous_model_conflicts = int(rules.source.get("model_conflict_count", 0))
        previous_model_warnings = int(rules.source.get("model_warning_count", 0))
        base_conflicts = max(
            0,
            int(rules.source.get("conflict_count", 0)) - previous_model_conflicts,
        )
        base_warnings = max(
            0,
            int(rules.source.get("warning_count", 0)) - previous_model_warnings,
        )
        model_warnings = summary["skipped_count"] + summary["uncertainty_count"]
        rules.source = {
            **rules.source,
            "status": "needs_review",
            "model_request_id": request_id,
            "model_applied_count": summary["applied_count"],
            "model_conflict_count": summary["conflict_count"],
            "model_warning_count": model_warnings,
            "model_uncertainty_count": summary["uncertainty_count"],
            "conflict_count": base_conflicts + summary["conflict_count"],
            "warning_count": base_warnings + model_warnings,
        }
        return report

    @staticmethod
    def _decision(suggestion: dict, status: str, reason: str) -> MergeDecision:
        return MergeDecision(
            scope=suggestion["scope"],
            field=suggestion["field"],
            proposed_value=suggestion["value"],
            status=status,
            reason=reason,
            evidence_excerpt=suggestion["evidence_excerpt"],
            confidence=float(suggestion["confidence"]),
        )


def save_merge_report(report: ModelMergeReport, path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _target_for(
    rules: FormatRulePack,
    role_map: dict,
    scope: str,
    field_name: str,
):
    if scope == "page":
        if field_name not in PAGE_FIELDS:
            raise ValueError(f"字段 {field_name} 不能应用到 page")
        return rules.page
    if field_name in PAGE_FIELDS:
        raise ValueError(f"页面字段 {field_name} 不能应用到 {scope}")
    if scope not in role_map:
        rule = new_role_rule(scope)
        rules.paragraphs.append(rule)
        role_map[scope] = rule
    return role_map[scope]


def _parse_value(field_name: str, raw: str) -> Any:
    value = raw.strip()
    if field_name in NUMBER_FIELDS:
        match = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(?:cm|pt|characters?|倍)?", value, re.I)
        if not match:
            raise ValueError(f"无法把 {raw!r} 解析为数值")
        return float(match.group(1))
    if field_name in BOOLEAN_FIELDS:
        normalized = value.lower()
        if normalized in {"true", "yes", "1", "是"}:
            return True
        if normalized in {"false", "no", "0", "否"}:
            return False
        raise ValueError(f"无法把 {raw!r} 解析为布尔值")
    if field_name == "alignment":
        normalized = value.lower()
        if normalized not in ALIGNMENTS:
            raise ValueError(f"不支持的对齐方式 {raw!r}")
        return normalized
    if field_name == "font_color_hex":
        normalized = value.removeprefix("#").upper()
        if not re.fullmatch(r"[0-9A-F]{6}", normalized):
            raise ValueError(f"不支持的颜色值 {raw!r}")
        return normalized
    if field_name in {"font_ascii", "font_east_asia"}:
        if not value or len(value) > 100:
            raise ValueError("字体名称为空或过长")
        return value
    raise ValueError(f"不支持的规则字段 {field_name}")


def _equivalent(existing: Any, proposed: Any) -> bool:
    if isinstance(existing, float) and isinstance(proposed, (int, float)):
        return abs(existing - proposed) <= 0.001
    return existing == proposed
