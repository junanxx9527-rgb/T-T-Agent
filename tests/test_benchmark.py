from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from examples.create_figure_layout_demo import _create_document, _rules
from tt_agent.benchmark import run_benchmark
from tt_agent.holdout import HoldoutAnnotationManager
from tt_agent.rules import save_rule_pack


class BenchmarkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_runs_annotated_case_and_preserves_content(self) -> None:
        manifest = self._manifest(
            {
                "figure_layout.alignment": 1,
                "figure_layout.width": 1,
            }
        )
        report = run_benchmark(manifest, self.work / "result")

        self.assertEqual("passed", report["status"])
        self.assertEqual(2, report["summary"]["true_positive_count"])
        self.assertEqual(1.0, report["summary"]["detection_precision"])
        self.assertEqual(1.0, report["summary"]["detection_recall"])
        self.assertEqual(0, report["summary"]["post_fix_residual_count"])
        self.assertEqual(2, report["summary"]["autofixable_issue_count"])
        self.assertEqual(0, report["summary"]["autofixable_post_fix_residual_count"])
        self.assertEqual(1.0, report["summary"]["autofixable_repair_rate"])
        self.assertEqual(0, report["summary"]["manual_blocker_count"])
        self.assertTrue(report["cases"][0]["source_unchanged"])
        self.assertTrue(report["cases"][0]["content_preserved"])
        self.assertTrue((self.work / "result" / "report.md").is_file())

    def test_fails_when_annotation_does_not_match_detector(self) -> None:
        manifest = self._manifest({"figure_layout.width": 2})
        report = run_benchmark(manifest, self.work / "mismatch")

        self.assertEqual("failed", report["status"])
        self.assertEqual(1, report["summary"]["false_positive_count"])
        self.assertEqual(1, report["summary"]["false_negative_count"])

    def test_rejects_unknown_corpus_class(self) -> None:
        manifest = json.loads(self._manifest({"figure_layout.width": 1}).read_text())
        manifest["corpus_class"] = "marketing_claim"
        path = self.work / "invalid.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "语料类别"):
            run_benchmark(path, self.work / "invalid-output")

    def test_independent_holdout_uses_real_file_paths(self) -> None:
        source = self.work / "private-sample.docx"
        rules = self.work / "official-rules.json"
        _create_document(source)
        save_rule_pack(_rules(), rules)
        manager = HoldoutAnnotationManager()
        workspace = self.work / "annotation"
        manager.initialize(
            source,
            rules,
            workspace,
            case_id="journal-sample-001",
            label="真实样本 001",
            categories=["figure_layout"],
            claim_boundary="仅用于测试冻结留出协议",
        )
        for code in ("figure_layout.width", "figure_layout.alignment"):
            manager.add_annotation(
                workspace,
                code=code,
                category="figure_layout",
                expected_outcome="fixed",
                location={"figure_index": 0},
            )
        manifest = self.work / "holdout.json"
        manager.freeze(workspace, manifest)

        report = run_benchmark(manifest, self.work / "holdout-result")

        self.assertEqual("passed", report["status"])
        self.assertEqual("independent_holdout", report["corpus_class"])
        self.assertEqual(1, report["summary"]["issue_level_case_count"])
        self.assertEqual(2, report["summary"]["matched_annotation_count"])
        self.assertEqual(64, len(report["manifest_sha256"]))
        self.assertEqual(
            1, len(report["frozen_annotation_evidence"])
        )

    def test_independent_holdout_rejects_generated_builder(self) -> None:
        payload = json.loads(self._manifest({"figure_layout.width": 1}).read_text())
        payload["corpus_class"] = "independent_holdout"
        manifest = self.work / "fake-holdout.json"
        manifest.write_text(json.dumps(payload), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "不能使用项目内 builder"):
            run_benchmark(manifest, self.work / "fake-holdout-result")

    def test_template_profile_supports_clean_fixture_variant(self) -> None:
        payload = {
            "schema_version": "1.0",
            "id": "clean-template-profile",
            "name": "Clean template profile",
            "corpus_class": "development_fixture",
            "claim_boundary": "Only verifies fixture routing",
            "cases": [
                {
                    "id": "acm-clean",
                    "label": "ACM clean fixture",
                    "builder": "examples.create_international_template_fixture",
                    "builder_kind": "template_profile",
                    "fixture_variant": "clean",
                    "template_id": "acm-word-submission-2026",
                    "categories": ["paragraph", "typography", "structure"],
                    "content_policy": "preserve",
                    "expected_issue_codes": {},
                    "expected_categories": {},
                }
            ],
        }
        manifest = self.work / "clean-template-profile.json"
        manifest.write_text(json.dumps(payload), encoding="utf-8")

        report = run_benchmark(manifest, self.work / "clean-template-result")

        self.assertEqual("passed", report["status"])
        self.assertEqual(0, report["summary"]["false_positive_count"])

    def _manifest(self, expected_codes: dict[str, int]) -> Path:
        path = self.work / f"manifest-{len(list(self.work.glob('manifest-*.json')))}.json"
        payload = {
            "schema_version": "1.0",
            "id": "figure-test",
            "name": "图片基准测试",
            "corpus_class": "development_fixture",
            "claim_boundary": "仅用于测试运行器",
            "cases": [
                {
                    "id": "figure",
                    "label": "图片尺寸与对齐",
                    "builder": "examples.create_figure_layout_demo",
                    "categories": ["figure_layout"],
                    "content_policy": "preserve",
                    "expected_issue_codes": expected_codes,
                    "expected_categories": {"figure_layout": sum(expected_codes.values())},
                }
            ],
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path


if __name__ == "__main__":
    unittest.main()
