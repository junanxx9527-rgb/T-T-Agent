from __future__ import annotations

import hashlib
import importlib
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docx import Document

from .docx_utils import document_content_fingerprint, document_text
from .engine import DocxFormatEngine
from .rules import load_rule_pack, save_rule_pack


SUPPORTED_CORPUS_CLASSES = {"development_fixture", "independent_holdout"}


def run_benchmark(manifest_path: str | Path, output_dir: str | Path) -> dict[str, Any]:
    manifest_file = Path(manifest_path).resolve()
    output = Path(output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"基准输出目录已存在：{output}")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    _validate_manifest(manifest)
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
        missing, unexpected, true_positive = _counter_difference(
            expected_codes, actual_codes
        )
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
        passed = all(
            (
                not missing,
                not unexpected,
                after.issue_count == expected_final_issue_count,
                source_unchanged,
                content_check_passed,
            )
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
            "true_positive_count": true_positive,
            "false_positive_count": sum(unexpected.values()),
            "false_negative_count": sum(missing.values()),
            "expected_issue_codes": dict(sorted(expected_codes.items())),
            "detected_issue_codes": dict(sorted(actual_codes.items())),
            "post_fix_issue_codes": dict(sorted(after_codes.items())),
            "missing_issue_codes": dict(sorted(missing.items())),
            "unexpected_issue_codes": dict(sorted(unexpected.items())),
            "expected_categories": dict(sorted(expected_categories.items())),
            "detected_categories": dict(sorted(actual_categories.items())),
            "source": str(source),
            "rules": str(rules_path),
            "fixed": str(fixed),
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
    else:
        raise ValueError(f"不支持的基准构建方式：{builder_kind}")
    save_rule_pack(module._rules(), rules_path)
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
    expected_by_category = Counter()
    actual_by_category = Counter()
    for item in results:
        expected_by_category.update(item["expected_categories"])
        actual_by_category.update(item["detected_categories"])
    categories = {}
    for category in sorted(expected_by_category.keys() | actual_by_category.keys()):
        expected = expected_by_category[category]
        actual = actual_by_category[category]
        matched = min(expected, actual)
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
        "output": str(output),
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


def _ratio(numerator: int, denominator: int) -> float:
    return 1.0 if denominator == 0 else numerator / denominator


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
