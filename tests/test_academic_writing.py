import json
import tempfile
import unittest
from pathlib import Path

from tt_agent.academic_writing import AcademicWritingManager


class AcademicWritingManagerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.project = self.root / "project"
        self.manager = AcademicWritingManager()
        self.manager.create(
            self.project,
            parent_run_id="run-1",
            title="Evidence-first report",
            target_characters=5000,
            minimum_characters=5000,
            model_provider="openai",
            model="gpt-5.6",
            execution_mode="fixture",
        )
        evidence = {
            "evidence": [
                {"evidence_id": "E-1", "kind": "FACT", "statement": "A supported fact"}
            ],
            "references": [
                {"reference_id": "R-1", "formatted": "[1] Example reference."}
            ],
        }
        self.evidence_file = self.root / "evidence.json"
        self.evidence_file.write_text(json.dumps(evidence), encoding="utf-8")
        self.manager.import_evidence(self.project, self.evidence_file)
        plan = {
            "spine": {
                "central_problem": "How to write an evidence-bound report",
                "specific_gap": "The draft has not yet been validated",
                "contributions": ["A bounded supported report"],
                "evidence_chain": ["E-1"],
                "forbidden_overclaims": ["Do not claim universal validity"],
            },
            "sections": [
                {"section_id": "01", "title": "First", "claims": [{"evidence_ids": ["E-1"]}]}
            ]
        }
        self.plan_file = self.root / "plan.json"
        self.plan_file.write_text(json.dumps(plan), encoding="utf-8")
        self.manager.set_plan(self.project, self.plan_file)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_rejects_unknown_evidence_in_section(self) -> None:
        section = {
            "section_id": "01",
            "paragraphs": [
                {"kind": "FACT", "text": "Unsupported", "evidence_ids": ["E-404"], "reference_ids": []}
            ],
        }
        source = self.root / "bad.json"
        source.write_text(json.dumps(section), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "unknown evidence"):
            self.manager.add_section(self.project, source)

    def test_review_requires_minimum_content(self) -> None:
        section = {
            "section_id": "01",
            "paragraphs": [
                {"kind": "FACT", "text": "Short supported text", "evidence_ids": ["E-1"], "reference_ids": ["R-1"]}
            ],
        }
        source = self.root / "section.json"
        source.write_text(json.dumps(section), encoding="utf-8")
        self.manager.add_section(self.project, source)
        review = self.manager.review(self.project)
        self.assertEqual("REVISION_REQUIRED", review["status"])
        self.assertIn("content_below_project_minimum", review["failures"])

    def test_plan_requires_manuscript_spine(self) -> None:
        bad = self.root / "plan-without-spine.json"
        bad.write_text(
            json.dumps({"sections": [{"section_id": "01", "title": "First"}]}),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "manuscript spine"):
            self.manager.set_plan(self.project, bad)

    def test_fact_paragraph_cannot_use_observation_as_verified_fact(self) -> None:
        observation_index = self.root / "observation-evidence.json"
        observation_index.write_text(
            json.dumps(
                {
                    "evidence": [
                        {
                            "evidence_id": "O-1",
                            "kind": "OBSERVATION",
                            "statement": "An AI product displayed a percentage",
                        }
                    ],
                    "references": [],
                }
            ),
            encoding="utf-8",
        )
        other_project = self.root / "observation-project"
        self.manager.create(
            other_project,
            parent_run_id="run-2",
            title="Observation boundary",
            target_characters=100,
            model_provider="openai",
            model="gpt-5.6",
            execution_mode="fixture",
        )
        self.manager.import_evidence(other_project, observation_index)
        plan = self.root / "observation-plan.json"
        plan.write_text(
            json.dumps(
                {
                    "spine": {
                        "central_problem": "Whether observed output is policy fact",
                        "specific_gap": "No independent policy source",
                        "contributions": ["Separate output from verification"],
                        "evidence_chain": ["O-1"],
                        "forbidden_overclaims": ["Do not call the percentage verified"],
                    },
                    "sections": [{"section_id": "01", "title": "Finding"}],
                }
            ),
            encoding="utf-8",
        )
        self.manager.set_plan(other_project, plan)
        section = self.root / "observation-section.json"
        section.write_text(
            json.dumps(
                {
                    "section_id": "01",
                    "paragraphs": [
                        {
                            "kind": "FACT",
                            "text": "The percentage is current policy.",
                            "evidence_ids": ["O-1"],
                            "reference_ids": [],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(RuntimeError, "lacks FACT evidence"):
            self.manager.add_section(other_project, section)


if __name__ == "__main__":
    unittest.main()
