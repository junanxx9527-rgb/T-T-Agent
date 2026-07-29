from __future__ import annotations

import hashlib
import importlib
import json
import re
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx import Document

from .docx_utils import document_content_fingerprint, document_text
from .engine import DocxFormatEngine
from .holdout import LOCATION_FIELDS, verify_frozen_annotation
from .rules import load_rule_pack, save_rule_pack


SUPPORTED_CORPUS_CLASSES = {"development_fixture", "independent_holdout"}


def run_benchmark(manifest_path: str | Path, output_dir: str | Path) -> dict[str, Any]:
    manifest_file = Path(manifest_path).resolve()
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"基准输出目录已存在：{output}")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    _validate_manifest(manifest)
    if manifest["corpus_class"] == "independent_holdout":
        for case in manifest["cases"]:
            verify_frozen_annotation(case, manifest_file.parent)
    output.mkdir(parents=True)

    engine = DocxFormatEngine()
    results = []
    for case in manifest["cases"]:
        case_dir = output / "cases" / case["id"]
        source, rules_path = _materialize_case(case, case_dir, manifest_file.parent)
        rules = load_rule_pack(rules_path)
        source_hash_before = _sha256(source)
        content_before = document_content_fingerprint(Document(source))
        fixed = case_dir / "fixed.docx"
        before, after = engine.fix(
            source,
            fixed,
            rules,
            categories=set(case["categories"]),
            allow_text_changes=case.get("allow_text_changes", False),
            allow_structure_changes=case.get("allow_structure_changes", False),
            allow_equation_layout_changes=case.get(
                "allow_equation_layout_changes", False
            ),
        )
        source_unchanged = source_hash_before == _sha256(source)
        fixed_document = Document(fixed)
        content_after = document_content_fingerprint(fixed_document)
        final_text = document_text(fixed_document)
        content_preserved = content_before == content_after
        expected_codes = Counter(case["expected_issue_codes"])
        actual_codes = Counter(issue.code for issue in before.issues)
        after_codes = Counter(issue.code for issue in after.issues)
        autofixable_detected_count = sum(issue.autofix for issue in before.issues)
        manual_blocker_count = before.issue_count - autofixable_detected_count
        autofixable_post_fix_count = sum(issue.autofix for issue in after.issues)
        missing_codes, unexpected_codes, code_true_positive = _counter_difference(
            expected_codes, actual_codes
        )
        expected_issue_annotations = case.get("expected_issues", [])
        expected_residual_annotations = case.get(
            "expected_residual_issues", []
        )
        if "expected_issues" in case:
            (
                missing_annotations,
                unexpected_annotations,
                true_positive,
            ) = _compare_annotated_issues(
                expected_issue_annotations, before.issues
            )
            (
                missing_residual_annotations,
                unexpected_residual_annotations,
                residual_true_positive,
            ) = _compare_annotated_issues(
                expected_residual_annotations, after.issues
            )
            issue_level_evaluation = True
        else:
            missing_annotations = []
            unexpected_annotations = []
            true_positive = code_true_positive
            missing_residual_annotations = []
            unexpected_residual_annotations = []
            residual_true_positive = min(
                case.get("expected_final_issue_count", 0),
                after.issue_count,
            )
            issue_level_evaluation = False
        expected_categories = Counter(case["expected_categories"])
        actual_categories = Counter(issue.category for issue in before.issues)
        content_policy = case.get("content_policy", "preserve")
        missing_required_text = [
            text for text in case.get("required_final_text", []) if text not in final_text
        ]
        forbidden_present_text = [
            text for text in case.get("forbidden_final_text", []) if text in final_text
        ]
        if content_policy == "preserve":
            content_check_passed = content_preserved
        else:
            content_check_passed = not missing_required_text and not forbidden_present_text
        expected_final_issue_count = case.get("expected_final_issue_count", 0)
        checks = [
            not missing_codes,
            not unexpected_codes,
            after.issue_count == expected_final_issue_count,
            source_unchanged,
            content_check_passed,
        ]
        if issue_level_evaluation:
            checks.extend(
                (
                    not missing_annotations,
                    not unexpected_annotations,
                    not missing_residual_annotations,
                    not unexpected_residual_annotations,
                )
            )
        passed = all(checks)
        false_positive_count = (
            len(unexpected_annotations)
            if issue_level_evaluation
            else sum(unexpected_codes.values())
        )
        false_negative_count = (
            len(missing_annotations)
            if issue_level_evaluation
            else sum(missing_codes.values())
        )
        result = {
            "id": case["id"],
            "label": case["label"],
            "passed": passed,
            "content_policy": content_policy,
            "source_unchanged": source_unchanged,
            "content_preserved": content_preserved,
            "content_check_passed": content_check_passed,
            "missing_required_final_text": missing_required_text,
            "forbidden_final_text_present": forbidden_present_text,
            "expected_issue_count": sum(expected_codes.values()),
            "detected_issue_count": before.issue_count,
            "post_fix_issue_count": after.issue_count,
            "autofixable_detected_count": autofixable_detected_count,
            "manual_blocker_count": manual_blocker_count,
            "autofixable_post_fix_count": autofixable_post_fix_count,
            "true_positive_count": true_positive,
            "false_positive_count": false_positive_count,
            "false_negative_count": false_negative_count,
            "issue_level_evaluation": issue_level_evaluation,
            "expected_annotation_count": len(expected_issue_annotations),
            "matched_annotation_count": true_positive,
            "missing_expected_issues": missing_annotations,
            "unexpected_actual_issues": unexpected_annotations,
            "expected_residual_annotation_count": len(
                expected_residual_annotations
            ),
            "matched_residual_annotation_count": residual_true_positive,
            "missing_expected_residual_issues": missing_residual_annotations,
            "unexpected_residual_issues": unexpected_residual_annotations,
            "expected_issue_codes": dict(sorted(expected_codes.items())),
            "detected_issue_codes": dict(sorted(actual_codes.items())),
            "post_fix_issue_codes": dict(sorted(after_codes.items())),
            "missing_issue_codes": dict(sorted(missing_codes.items())),
            "unexpected_issue_codes": dict(sorted(unexpected_codes.items())),
            "expected_categories": dict(sorted(expected_categories.items())),
            "detected_categories": dict(sorted(actual_categories.items())),
            "source": str(source),
            "rules": str(rules_path),
            "fixed": str(fixed),
            "source_sha256_expected": case.get("source_sha256"),
            "rules_sha256_expected": case.get("rules_sha256"),
            "annotation_sha256": case.get("annotation_sha256"),
        }
        (case_dir / "audit.json").write_text(
            json.dumps(
                {"before": before.to_dict(), "after": after.to_dict()},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        results.append(result)

    report = _aggregate(manifest, manifest_file, output, results)
    (output / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output / "report.md").write_text(_markdown_report(report), encoding="utf-8")
    return report


def _materialize_case(
    case: dict[str, Any], case_dir: Path, manifest_dir: Path
) -> tuple[Path, Path]:
    case_dir.mkdir(parents=True)
    source = case_dir / "source.docx"
    rules_path = case_dir / "rules.json"
    if "builder" not in case:
        input_source = _manifest_path(manifest_dir, case["source"])
        input_rules = _manifest_path(manifest_dir, case["rules"])
        if not input_source.is_file():
            raise FileNotFoundError(f"基准 DOCX 不存在：{input_source}")
        if not input_rules.is_file():
            raise FileNotFoundError(f"基准规则包不存在：{input_rules}")
        shutil.copy2(input_source, source)
        shutil.copy2(input_rules, rules_path)
        return source, rules_path
    module = importlib.import_module(case["builder"])
    builder_kind = case.get("builder_kind", "standard")
    if builder_kind == "standard":
        module._create_document(source)
    elif builder_kind == "chapter_numbering":
        assets = case_dir / "assets"
        assets.mkdir()
        charts = [assets / "chapter-1.png", assets / "chapter-2.png"]
        module._draw_chart(charts[0], (34, 113, 165), rising=True)
        module._draw_chart(charts[1], (45, 135, 86), rising=False)
        module._create_document(source, charts)
    elif builder_kind == "academic_structure":
        assets = case_dir / "assets"
        assets.mkdir()
        chart_a = assets / "experiment-a.png"
        chart_b = assets / "experiment-b.png"
        module._draw_chart(chart_a, (36, 113, 163), rising=True)
        module._draw_chart(chart_b, (180, 65, 70), rising=False)
        module._create_document(source, chart_a, chart_b)
    elif builder_kind == "template_profile":
        template_id = case["template_id"]
        module._create_document(
            source,
            template_id,
            case.get("fixture_variant", "errors"),
        )
    else:
        raise ValueError(f"不支持的基准构建方式：{builder_kind}")
    rules = (
        module._rules(case["template_id"])
        if builder_kind == "template_profile"
        else module._rules()
    )
    save_rule_pack(rules, rules_path)
    return source, rules_path


def _manifest_path(manifest_dir: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path.resolve() if path.is_absolute() else (manifest_dir / path).resolve()


def _counter_difference(
    expected: Counter, actual: Counter
) -> tuple[Counter, Counter, int]:
    missing = expected - actual
    unexpected = actual - expected
    true_positive = sum((expected & actual).values())
    return missing, unexpected, true_positive


def _compare_annotated_issues(
    expected: list[dict[str, Any]], actual_issues: list[Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    remaining = [
        {
            "code": issue.code,
            "category": issue.category,
            "location": {
                field: getattr(issue, field)
                for field in sorted(LOCATION_FIELDS)
                if getattr(issue, field) is not None
            },
        }
        for issue in actual_issues
    ]
    missing: list[dict[str, Any]] = []
    matched = 0
    for annotation in expected:
        expected_location = annotation["location"]
        match_index = next(
            (
                index
                for index, actual in enumerate(remaining)
                if actual["code"] == annotation["code"]
                and actual["category"] == annotation["category"]
                and all(
                    actual["location"].get(field) == value
                    for field, value in expected_location.items()
                )
            ),
            None,
        )
        if match_index is None:
            missing.append(annotation)
        else:
            remaining.pop(match_index)
            matched += 1
    return missing, remaining, matched


def _aggregate(
    manifest: dict[str, Any],
    manifest_file: Path,
    output: Path,
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    true_positive = sum(item["true_positive_count"] for item in results)
    false_positive = sum(item["false_positive_count"] for item in results)
    false_negative = sum(item["false_negative_count"] for item in results)
    expected_total = sum(item["expected_issue_count"] for item in results)
    detected_total = sum(item["detected_issue_count"] for item in results)
    residual_total = sum(item["post_fix_issue_count"] for item in results)
    autofixable_total = sum(item["autofixable_detected_count"] for item in results)
    autofixable_residual = sum(
        item["autofixable_post_fix_count"] for item in results
    )
    manual_blocker_total = sum(item["manual_blocker_count"] for item in results)
    issue_level_cases = [
        item for item in results if item["issue_level_evaluation"]
    ]
    expected_by_category = Counter()
    actual_by_category = Counter()
    matched_by_category = Counter()
    for item in results:
        expected_by_category.update(item["expected_categories"])
        actual_by_category.update(item["detected_categories"])
        if item["issue_level_evaluation"]:
            missing_by_category = Counter(
                issue["category"] for issue in item["missing_expected_issues"]
            )
            matched_by_category.update(
                Counter(item["expected_categories"]) - missing_by_category
            )
        else:
            for category in (
                set(item["expected_categories"])
                | set(item["detected_categories"])
            ):
                matched_by_category[category] += min(
                    item["expected_categories"].get(category, 0),
                    item["detected_categories"].get(category, 0),
                )
    categories = {}
    for category in sorted(expected_by_category.keys() | actual_by_category.keys()):
        expected = expected_by_category[category]
        actual = actual_by_category[category]
        matched = matched_by_category[category]
        categories[category] = {
            "expected": expected,
            "detected": actual,
            "precision": _ratio(matched, actual),
            "recall": _ratio(matched, expected),
        }
    passed = all(item["passed"] for item in results)
    return {
        "schema_version": "1.0",
        "benchmark_id": manifest["id"],
        "benchmark_name": manifest["name"],
        "corpus_class": manifest["corpus_class"],
        "claim_boundary": manifest["claim_boundary"],
        "status": "passed" if passed else "failed",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "manifest": str(manifest_file),
        "manifest_sha256": _sha256(manifest_file),
        "output": str(output),
        "frozen_annotation_evidence": [
            {
                "case_id": item["id"],
                "source_sha256": item["source_sha256_expected"],
                "rules_sha256": item["rules_sha256_expected"],
                "annotation_sha256": item["annotation_sha256"],
            }
            for item in results
            if item["issue_level_evaluation"]
        ],
        "summary": {
            "case_count": len(results),
            "passed_case_count": sum(item["passed"] for item in results),
            "expected_issue_count": expected_total,
            "detected_issue_count": detected_total,
            "true_positive_count": true_positive,
            "false_positive_count": false_positive,
            "false_negative_count": false_negative,
            "detection_precision": _ratio(
                true_positive, true_positive + false_positive
            ),
            "detection_recall": _ratio(
                true_positive, true_positive + false_negative
            ),
            "post_fix_residual_count": residual_total,
            "same_detector_repair_rate": _ratio(
                detected_total - residual_total, detected_total
            ),
            "autofixable_issue_count": autofixable_total,
            "autofixable_post_fix_residual_count": autofixable_residual,
            "autofixable_repair_rate": _ratio(
                autofixable_total - autofixable_residual, autofixable_total
            ),
            "manual_blocker_count": manual_blocker_total,
            "issue_level_case_count": len(issue_level_cases),
            "expected_annotation_count": sum(
                item["expected_annotation_count"] for item in issue_level_cases
            ),
            "matched_annotation_count": sum(
                item["matched_annotation_count"] for item in issue_level_cases
            ),
            "expected_residual_annotation_count": sum(
                item["expected_residual_annotation_count"]
                for item in issue_level_cases
            ),
            "matched_residual_annotation_count": sum(
                item["matched_residual_annotation_count"]
                for item in issue_level_cases
            ),
            "source_integrity_pass_count": sum(
                item["source_unchanged"] for item in results
            ),
            "content_policy_pass_count": sum(
                item["content_check_passed"] for item in results
            ),
        },
        "categories": categories,
        "cases": results,
    }


def _markdown_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        f"# {report['benchmark_name']}",
        "",
        f"- 状态：`{report['status']}`",
        f"- 语料类别：`{report['corpus_class']}`",
        f"- 结论边界：{report['claim_boundary']}",
        "",
        "## 总体指标",
        "",
        "| 指标 | 结果 |",
        "| --- | ---: |",
        f"| 案例通过 | {summary['passed_case_count']} / {summary['case_count']} |",
        f"| 标注问题 | {summary['expected_issue_count']} |",
        f"| 检出问题 | {summary['detected_issue_count']} |",
        f"| 检出精确率 | {summary['detection_precision']:.2%} |",
        f"| 检出召回率 | {summary['detection_recall']:.2%} |",
        f"| 修复后残留 | {summary['post_fix_residual_count']} |",
        f"| 同检测器修复率 | {summary['same_detector_repair_rate']:.2%} |",
        f"| 可自动修复项 | {summary['autofixable_issue_count']} |",
        f"| 可自动修复项残留 | {summary['autofixable_post_fix_residual_count']} |",
        f"| 可自动修复项成功率 | {summary['autofixable_repair_rate']:.2%} |",
        f"| 人工澄清阻塞项 | {summary['manual_blocker_count']} |",
        f"| 位置级标注案例 | {summary['issue_level_case_count']} |",
        f"| 位置级标注匹配 | {summary['matched_annotation_count']} / "
        f"{summary['expected_annotation_count']} |",
        f"| 位置级残留匹配 | {summary['matched_residual_annotation_count']} / "
        f"{summary['expected_residual_annotation_count']} |",
        f"| 源文件完整性 | {summary['source_integrity_pass_count']} / {summary['case_count']} |",
        f"| 内容策略通过 | {summary['content_policy_pass_count']} / {summary['case_count']} |",
        "",
        "## 分类指标",
        "",
        "| 类别 | 标注 | 检出 | 精确率 | 召回率 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, metrics in report["categories"].items():
        lines.append(
            f"| `{name}` | {metrics['expected']} | {metrics['detected']} | "
            f"{metrics['precision']:.2%} | {metrics['recall']:.2%} |"
        )
    lines.extend(
        [
            "",
            "## 案例",
            "",
            "| 案例 | 结果 | 标注 | 检出 | 残留 | 内容策略 |",
            "| --- | --- | ---: | ---: | ---: | --- |",
        ]
    )
    for case in report["cases"]:
        lines.append(
            f"| {case['label']} | {'通过' if case['passed'] else '失败'} | "
            f"{case['expected_issue_count']} | {case['detected_issue_count']} | "
            f"{case['post_fix_issue_count']} | `{case['content_policy']}` |"
        )
    lines.extend(
        [
            "",
            "## 解释限制",
            "",
            "该报告中的修复率使用同一格式检查器进行修复后复检，适合发现工程回归，",
            "不能替代独立人工标注的真实期刊留出集。只有 `independent_holdout` 语料",
            "才可用于对外声明跨模板准确率。",
            "",
        ]
    )
    return "\n".join(lines)


def _validate_manifest(manifest: dict[str, Any]) -> None:
    required = {"schema_version", "id", "name", "corpus_class", "claim_boundary", "cases"}
    missing = required - manifest.keys()
    if missing:
        raise ValueError("基准清单缺少字段：" + ", ".join(sorted(missing)))
    if manifest["corpus_class"] not in SUPPORTED_CORPUS_CLASSES:
        raise ValueError(f"不支持的语料类别：{manifest['corpus_class']}")
    if not manifest["cases"]:
        raise ValueError("基准清单至少需要一个案例")
    case_ids = [case.get("id") for case in manifest["cases"]]
    if any(not case_id for case_id in case_ids) or len(case_ids) != len(set(case_ids)):
        raise ValueError("基准案例 ID 不能为空或重复")
    for case in manifest["cases"]:
        has_builder = "builder" in case
        has_files = "source" in case and "rules" in case
        if has_builder == has_files:
            raise ValueError(
                f"案例 {case['id']} 必须二选一：builder，或 source + rules"
            )
        if manifest["corpus_class"] == "independent_holdout" and has_builder:
            raise ValueError(
                f"独立留出案例 {case['id']} 不能使用项目内 builder 生成"
            )
        if manifest["corpus_class"] == "independent_holdout":
            frozen_fields = {
                "source_sha256",
                "rules_sha256",
                "annotation_file",
                "annotation_sha256",
                "expected_issues",
                "expected_residual_issues",
            }
            missing_frozen = frozen_fields - case.keys()
            if missing_frozen:
                raise ValueError(
                    f"独立留出案例 {case['id']} 缺少冻结字段："
                    + ", ".join(sorted(missing_frozen))
                )
            for field in (
                "source_sha256",
                "rules_sha256",
                "annotation_sha256",
            ):
                if not re.fullmatch(r"[0-9a-fA-F]{64}", str(case[field])):
                    raise ValueError(
                        f"独立留出案例 {case['id']} 的 {field} 无效"
                    )
            _validate_expected_annotations(case)
            if case.get("content_policy", "preserve") != "preserve":
                raise ValueError(
                    f"独立留出案例 {case['id']} 在协议 v1 只允许 preserve"
                )
        if case.get("builder_kind") == "template_profile" and not case.get(
            "template_id"
        ):
            raise ValueError(f"案例 {case['id']} 缺少 template_id")
        for field in (
            "label",
            "categories",
            "expected_issue_codes",
            "expected_categories",
        ):
            if field not in case:
                raise ValueError(f"案例 {case['id']} 缺少字段：{field}")
        expected_code_count = sum(case["expected_issue_codes"].values())
        expected_category_count = sum(case["expected_categories"].values())
        if expected_code_count != expected_category_count:
            raise ValueError(
                f"案例 {case['id']} 的问题代码数与类别数不一致"
            )
        if case.get("content_policy", "preserve") not in {
            "preserve",
            "authorized_structure",
            "authorized_text",
        }:
            raise ValueError(f"案例 {case['id']} 的内容策略不受支持")
        if case.get("content_policy", "preserve") != "preserve" and not (
            case.get("required_final_text") or case.get("forbidden_final_text")
        ):
            raise ValueError(
                f"案例 {case['id']} 的授权内容变化缺少修复后文本断言"
            )


def _validate_expected_annotations(case: dict[str, Any]) -> None:
    annotations = case["expected_issues"]
    residual = case["expected_residual_issues"]
    ids = [item.get("id") for item in annotations]
    if any(not annotation_id for annotation_id in ids) or len(ids) != len(set(ids)):
        raise ValueError(f"独立留出案例 {case['id']} 的问题标注 ID 为空或重复")
    for item in (*annotations, *residual):
        if set(item) != {"id", "code", "category", "location"}:
            raise ValueError(
                f"独立留出案例 {case['id']} 的问题级标注字段无效"
            )
        if not item["location"] or set(item["location"]) - LOCATION_FIELDS:
            raise ValueError(
                f"独立留出案例 {case['id']} 的问题级标注位置无效"
            )
        if any(
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            for value in item["location"].values()
        ):
            raise ValueError(
                f"独立留出案例 {case['id']} 的问题级标注位置无效"
            )
    expected_codes = Counter(item["code"] for item in annotations)
    expected_categories = Counter(item["category"] for item in annotations)
    if expected_codes != Counter(case["expected_issue_codes"]):
        raise ValueError(
            f"独立留出案例 {case['id']} 的问题级代码与汇总不一致"
        )
    if expected_categories != Counter(case["expected_categories"]):
        raise ValueError(
            f"独立留出案例 {case['id']} 的问题级类别与汇总不一致"
        )
    annotation_by_id = {item["id"]: item for item in annotations}
    if any(
        item["id"] not in annotation_by_id
        or item != annotation_by_id[item["id"]]
        for item in residual
    ):
        raise ValueError(
            f"独立留出案例 {case['id']} 的残留标注不是原始标注子集"
        )
    if case.get("expected_final_issue_count", 0) != len(residual):
        raise ValueError(
            f"独立留出案例 {case['id']} 的残留数量与问题级标注不一致"
        )


def _ratio(numerator: int, denominator: int) -> float:
    return 1.0 if denominator == 0 else numerator / denominator


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
