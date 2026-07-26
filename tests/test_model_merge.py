from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tt_agent.model_merge import ModelRuleMerger
from tt_agent.requirements import RequirementCompiler


class ModelRuleMergerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "requirements.txt"
        self.source.write_text("正文使用宋体。", encoding="utf-8")
        self.rules, _ = RequirementCompiler().compile(self.source)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_only_fills_unconstrained_fields(self) -> None:
        report = ModelRuleMerger().merge(
            self.rules,
            _suggestions(
                [
                    _item("font_size_pt", "12 pt", 0.98),
                    _item("font_east_asia", "黑体", 0.99),
                    _item("line_spacing", "1.5", 0.4),
                ]
            ),
            request_id="request-1",
            source_rules="rules.json",
            output_rules="merged.json",
        )

        body = next(rule for rule in self.rules.paragraphs if rule.id == "body")
        self.assertEqual(12.0, body.font_size_pt)
        self.assertEqual("宋体", body.font_east_asia)
        self.assertIsNone(body.line_spacing)
        statuses = [item.status for item in report.decisions]
        self.assertEqual(["applied", "conflict", "skipped_low_confidence"], statuses)
        summary = report.to_dict()["summary"]
        self.assertEqual(1, summary["applied_count"])
        self.assertEqual(1, summary["conflict_count"])
        self.assertEqual(1, self.rules.source["conflict_count"])
        self.assertEqual(2, self.rules.source["warning_count"])

    def test_repeated_merge_replaces_previous_model_counts(self) -> None:
        merger = ModelRuleMerger()
        first = _suggestions([_item("line_spacing", "1.5", 0.4)])
        merger.merge(
            self.rules,
            first,
            request_id="request-repeat-1",
            source_rules="rules.json",
            output_rules="merged.json",
        )
        self.assertEqual(2, self.rules.source["warning_count"])

        merger.merge(
            self.rules,
            first,
            request_id="request-repeat-2",
            source_rules="merged.json",
            output_rules="merged-again.json",
        )
        self.assertEqual(2, self.rules.source["warning_count"])

    def test_rejects_invalid_scope_field_and_value(self) -> None:
        report = ModelRuleMerger().merge(
            self.rules,
            _suggestions(
                [
                    _item("top_cm", "2.5 cm", 0.99, scope="body"),
                    _item("alignment", "diagonal", 0.99),
                ]
            ),
            request_id="request-2",
            source_rules="rules.json",
            output_rules="merged.json",
        )
        self.assertEqual(
            ["skipped_invalid", "skipped_invalid"],
            [item.status for item in report.decisions],
        )

    def test_can_create_missing_supported_role(self) -> None:
        report = ModelRuleMerger().merge(
            self.rules,
            _suggestions([_item("font_size_pt", "16", 0.99, scope="heading-1")]),
            request_id="request-3",
            source_rules="rules.json",
            output_rules="merged.json",
        )
        heading = next(rule for rule in self.rules.paragraphs if rule.id == "heading-1")
        self.assertEqual(16.0, heading.font_size_pt)
        self.assertEqual("applied", report.decisions[0].status)


def _item(field: str, value: str, confidence: float, scope: str = "body") -> dict:
    return {
        "scope": scope,
        "field": field,
        "value": value,
        "evidence_excerpt": "正文使用宋体",
        "confidence": confidence,
        "rationale": "test",
    }


def _suggestions(items: list[dict]) -> dict:
    return {"suggestions": items, "uncertainties": []}


if __name__ == "__main__":
    unittest.main()
