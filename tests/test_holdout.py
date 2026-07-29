from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from docx import Document

from examples.create_figure_layout_demo import _create_document, _rules
from tt_agent.benchmark import run_benchmark
from tt_agent.cli import build_parser
from tt_agent.holdout import HoldoutAnnotationManager
from tt_agent.rules import save_rule_pack


class HoldoutAnnotationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.source = self.work / "private-sample.docx"
        self.rules = self.work / "official-rules.json"
        self.workspace = self.work / "annotation"
        _create_document(self.source)
        save_rule_pack(_rules(), self.rules)
        self.manager = HoldoutAnnotationManager()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_creates_text_free_map_and_freezes_issue_level_manifest(self) -> None:
        status = self._initialize()

        self.assertEqual("draft", status["status"])
        document_map = json.loads(
            (self.workspace / "document-map.json").read_text(encoding="utf-8")
        )
        serialized = json.dumps(document_map, ensure_ascii=False)
        self.assertNotIn("学术图片尺寸与对齐演示", serialized)
        self.assertEqual(5, document_map["paragraph_count"])
        self.assertEqual(1, document_map["figure_count"])
        self._add_real_annotations()
        manifest = self.work / "private-manifest.json"

        frozen = self.manager.freeze(self.workspace, manifest)
        payload = json.loads(manifest.read_text(encoding="utf-8"))

        self.assertEqual("frozen", frozen["status"])
        self.assertEqual(2, frozen["issue_count"])
        self.assertEqual(2, len(payload["cases"][0]["expected_issues"]))
        self.assertEqual([], payload["cases"][0]["expected_residual_issues"])
        with self.assertRaisesRegex(ValueError, "不可修改"):
            self.manager.add_annotation(
                self.workspace,
                code="figure_layout.width",
                category="figure_layout",
                expected_outcome="fixed",
                location={"figure_index": 0},
            )

    def test_frozen_source_change_blocks_benchmark_before_output(self) -> None:
        self._initialize()
        self._add_real_annotations()
        manifest = self.work / "private-manifest.json"
        self.manager.freeze(self.workspace, manifest)
        document = Document(self.source)
        document.add_paragraph("changed after annotation freeze")
        document.save(self.source)
        output = self.work / "result"

        with self.assertRaisesRegex(ValueError, "源 DOCX SHA-256"):
            run_benchmark(manifest, output)

        self.assertFalse(output.exists())

    def test_wrong_issue_location_is_not_counted_as_true_positive(self) -> None:
        self._initialize()
        for code in ("figure_layout.width", "figure_layout.alignment"):
            self.manager.add_annotation(
                self.workspace,
                code=code,
                category="figure_layout",
                expected_outcome="fixed",
                location={"paragraph_index": 0},
            )
        manifest = self.work / "wrong-location.json"
        self.manager.freeze(self.workspace, manifest)

        report = run_benchmark(manifest, self.work / "wrong-location-result")

        self.assertEqual("failed", report["status"])
        self.assertEqual(0, report["summary"]["true_positive_count"])
        self.assertEqual(2, report["summary"]["false_positive_count"])
        self.assertEqual(2, report["summary"]["false_negative_count"])
        self.assertEqual(0.0, report["categories"]["figure_layout"]["precision"])
        self.assertEqual(0.0, report["categories"]["figure_layout"]["recall"])
        self.assertEqual(
            2, len(report["cases"][0]["missing_expected_issues"])
        )
        self.assertEqual(
            2, len(report["cases"][0]["unexpected_actual_issues"])
        )

    def test_annotation_change_after_freeze_blocks_benchmark(self) -> None:
        self._initialize()
        self._add_real_annotations()
        manifest = self.work / "private-manifest.json"
        self.manager.freeze(self.workspace, manifest)
        state_path = self.workspace / "holdout.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["annotations"][0]["note"] = "changed after freeze"
        state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        output = self.work / "tampered-result"

        with self.assertRaisesRegex(ValueError, "冻结标注文件 SHA-256"):
            run_benchmark(manifest, output)

        self.assertFalse(output.exists())

    def test_clean_freeze_requires_explicit_confirmation(self) -> None:
        clean_source = self.work / "clean.docx"
        clean_rules = self.work / "clean-rules.json"
        Document().save(clean_source)
        rules = _rules()
        rules.figures = []
        save_rule_pack(rules, clean_rules)
        clean_workspace = self.work / "clean-annotation"
        self.manager.initialize(
            clean_source,
            clean_rules,
            clean_workspace,
            case_id="clean-sample",
            label="合规真实样本",
            categories=["figure_layout"],
            claim_boundary="仅用于测试零问题显式确认",
        )

        with self.assertRaisesRegex(ValueError, "显式"):
            self.manager.freeze(
                clean_workspace, self.work / "clean-manifest.json"
            )

        frozen = self.manager.freeze(
            clean_workspace,
            self.work / "clean-manifest.json",
            confirm_clean=True,
        )
        self.assertEqual(0, frozen["issue_count"])

    def test_combines_frozen_cases_into_verified_suite(self) -> None:
        self._initialize()
        self._add_real_annotations()
        first_manifest = self.work / "first.json"
        self.manager.freeze(self.workspace, first_manifest)
        second_workspace = self.work / "annotation-002"
        self.manager.initialize(
            self.source,
            self.rules,
            second_workspace,
            case_id="journal-sample-002",
            label="真实样本 002",
            categories=["figure_layout"],
            claim_boundary="仅代表测试中的冻结真实路径",
        )
        for code in ("figure_layout.width", "figure_layout.alignment"):
            self.manager.add_annotation(
                second_workspace,
                code=code,
                category="figure_layout",
                expected_outcome="fixed",
                location={"figure_index": 0},
            )
        second_manifest = self.work / "second.json"
        self.manager.freeze(second_workspace, second_manifest)
        suite = self.work / "suite.json"

        combined = self.manager.combine(
            [first_manifest, second_manifest],
            suite,
            suite_id="journal-holdout-v1",
            name="真实期刊留出集 v1",
            claim_boundary="只代表两个冻结测试案例",
        )
        report = run_benchmark(suite, self.work / "suite-result")

        self.assertEqual(2, combined["case_count"])
        self.assertEqual("passed", report["status"])
        self.assertEqual(4, report["summary"]["matched_annotation_count"])

    def test_cli_exposes_holdout_workflow(self) -> None:
        args = build_parser().parse_args(
            [
                "holdout",
                "add",
                "--workspace",
                "annotation",
                "--code",
                "paragraph.alignment",
                "--category",
                "paragraph",
                "--outcome",
                "fixed",
                "--paragraph",
                "2",
            ]
        )

        self.assertEqual("holdout", args.command)
        self.assertEqual("add", args.holdout_command)
        self.assertEqual(2, args.paragraph)

    def _initialize(self) -> dict:
        return self.manager.initialize(
            self.source,
            self.rules,
            self.workspace,
            case_id="journal-sample-001",
            label="真实样本 001",
            categories=["figure_layout"],
            claim_boundary="仅代表测试中的冻结真实路径",
        )

    def _add_real_annotations(self) -> None:
        for code in ("figure_layout.width", "figure_layout.alignment"):
            self.manager.add_annotation(
                self.workspace,
                code=code,
                category="figure_layout",
                expected_outcome="fixed",
                location={"figure_index": 0},
            )


if __name__ == "__main__":
    unittest.main()
