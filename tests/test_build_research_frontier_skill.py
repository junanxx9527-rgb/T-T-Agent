from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skill-packages" / "build-research-frontier" / "scripts" / "frontier_lab.py"


def load_frontier_lab():
    spec = importlib.util.spec_from_file_location("frontier_lab", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lab = load_frontier_lab()


def ns(**kwargs):
    return type("Args", (), kwargs)()


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path: Path, values: list[dict]) -> None:
    path.write_text("".join(json.dumps(value, ensure_ascii=False) + "\n" for value in values), encoding="utf-8")


def record(index: int, *, role: str = "recent_core", record_type: str = "paper") -> dict:
    return {
        "record_id": f"{record_type}-{index:03d}",
        "record_type": record_type,
        "title": f"Evidence record {index}",
        "canonical_url": f"https://example.org/{record_type}/{index}",
        "source_name": "official fixture source",
        "publication_date": "2026-01-01",
        "discovered_at": "2026-08-12T00:00:00Z",
        "last_checked_at": "2026-08-12T00:00:00Z",
        "evidence_tier": 1,
        "review_depth": "abstract_checked",
        "frontier_roles": [role],
        "access_status": "open",
        "license_status": "CC-BY-4.0",
        "summary": "Fixture paraphrase.",
        "evidence_refs": [f"fixture:{index}"],
        "limitations": [],
        "provenance": f"https://example.org/{record_type}/{index}",
    }


def init_project(tmp_path: Path, direction_id: str = "agentic-ai") -> Path:
    result = lab.init_project(
        ns(
            root=str(tmp_path / "directions"),
            direction="agentic AI",
            direction_id=direction_id,
            definition=None,
            include=None,
            exclude=None,
            recent_months=24,
            preview=None,
        )
    )
    return Path(result["project"])


def feedback(snapshot_id: str, failure_family: str) -> dict:
    return {
        "snapshot_id": snapshot_id,
        "overall_score": 2,
        "scores": {
            "frontier_coverage": 2,
            "source_quality": 3,
            "traceability": 4,
            "contradiction_coverage": 2,
            "actionability": 3,
            "noise_control": 2,
        },
        "notes": "Fixture feedback",
        "locations": [],
        "feedback_scope": "skill_workflow",
        "failure_family": failure_family,
        "consent": True,
    }


class BuildResearchFrontierSkillTests(unittest.TestCase):
    def test_preview_change_invalidates_approval_and_execution(self) -> None:
        with TemporaryDirectory() as temp:
            tmp_path = Path(temp)
            project = init_project(tmp_path)
            first = lab.approve_preview(ns(project=str(project), actor="user"))
            execution = lab.begin_execution(ns(project=str(project)))
            self.assertEqual(first["preview_sha256"], execution["preview_sha256"])

            changed = lab.read_json(project / "query-preview.json")
            changed["queries"].append({"lane": "freshness", "query": "agentic AI 2026", "content_depth": "metadata"})
            changed_path = tmp_path / "changed.json"
            write_json(changed_path, changed)
            lab.set_preview(ns(project=str(project), input=str(changed_path)))

            self.assertFalse((project / "approval.json").exists())
            self.assertFalse((project / "execution.json").exists())
            with self.assertRaisesRegex(lab.FrontierError, "missing approval"):
                lab.begin_execution(ns(project=str(project)))

    def test_ingest_requires_execution_binding(self) -> None:
        with TemporaryDirectory() as temp:
            tmp_path = Path(temp)
            project = init_project(tmp_path)
            records_path = tmp_path / "records.jsonl"
            write_jsonl(records_path, [record(1)])
            lab.approve_preview(ns(project=str(project), actor="user"))
            with self.assertRaisesRegex(lab.FrontierError, "execution not started"):
                lab.ingest(ns(project=str(project), input=str(records_path), replace=False))

    def test_release_ready_snapshot_and_acceptance(self) -> None:
        with TemporaryDirectory() as temp:
            tmp_path = Path(temp)
            project = init_project(tmp_path)
            rows = [record(index) for index in range(1, 11)]
            rows.append(record(11, role="contradiction", record_type="experiment"))
            rows.append(record(12, role="data", record_type="dataset"))
            records_path = tmp_path / "records.jsonl"
            write_jsonl(records_path, rows)

            lab.approve_preview(ns(project=str(project), actor="user"))
            lab.begin_execution(ns(project=str(project)))
            lab.ingest(ns(project=str(project), input=str(records_path), replace=False))
            validation = lab.validation_result(project)
            self.assertTrue(validation["valid"])
            self.assertTrue(validation["release_ready"])

            created = lab.snapshot(ns(project=str(project)))
            self.assertTrue((project / "snapshots" / created["snapshot_id"] / "data" / "records.jsonl").exists())
            self.assertTrue((project / "snapshots" / created["snapshot_id"] / "reports" / "frontier-map.md").exists())
            accepted = lab.accept_snapshot(ns(project=str(project), snapshot_id=created["snapshot_id"], actor="user"))
            self.assertEqual(accepted["snapshot_id"], created["snapshot_id"])
            self.assertEqual(lab.read_json(project / "releases" / "stable.json")["snapshot_id"], created["snapshot_id"])

    def test_feedback_threshold_does_not_self_modify_stable_skill(self) -> None:
        with TemporaryDirectory() as temp:
            tmp_path = Path(temp)
            projects = [init_project(tmp_path, "direction-a"), init_project(tmp_path, "direction-b")]
            for project in projects:
                snapshot_id = "fr-fixture"
                write_json(project / "snapshots" / snapshot_id / "manifest.json", {"snapshot_id": snapshot_id})
                for index in range(2):
                    path = tmp_path / f"feedback-{project.name}-{index}.json"
                    write_json(path, feedback(snapshot_id, "missing-negative-evidence"))
                    result = lab.record_feedback(ns(project=str(project), input=str(path)))
                    self.assertFalse(result["stable_skill_modified"])
                    event = lab.read_jsonl(project / "feedback" / "events.jsonl")[-1]
                    self.assertEqual(event["skill_version"], lab.SKILL_VERSION)
                    self.assertEqual(event["output_id"], snapshot_id)

            plan = lab.iteration_plan(ns(root=str(tmp_path / "directions"), explicit=False))
            self.assertEqual(plan["status"], "insufficient_evidence")

            path = tmp_path / "feedback-fifth.json"
            write_json(path, feedback("fr-fixture", "missing-negative-evidence"))
            lab.record_feedback(ns(project=str(projects[0]), input=str(path)))
            plan = lab.iteration_plan(ns(root=str(tmp_path / "directions"), explicit=False))
            self.assertEqual(plan["status"], "candidate_proposal")
            self.assertFalse(plan["stable_skill_modified"])
            self.assertEqual(len(plan["eligible_families"][0]["directions"]), 2)

    def test_claims_and_gaps_are_evidence_bound(self) -> None:
        with TemporaryDirectory() as temp:
            tmp_path = Path(temp)
            project = init_project(tmp_path)
            records_path = tmp_path / "records.jsonl"
            write_jsonl(records_path, [record(1)])
            lab.approve_preview(ns(project=str(project), actor="user"))
            lab.begin_execution(ns(project=str(project)))
            lab.ingest(ns(project=str(project), input=str(records_path), replace=False))

            claims_path = tmp_path / "claims.jsonl"
            write_jsonl(
                claims_path,
                [{
                    "claim_id": "claim-001",
                    "statement": "Fixture claim.",
                    "claim_type": "source_reported",
                    "supporting_record_ids": ["paper-001"],
                    "contradicting_record_ids": [],
                    "scope": "fixture",
                    "uncertainty": "high",
                    "agent_inference": False,
                }],
            )
            result = lab.ingest_analysis(ns(project=str(project), input=str(claims_path), collection="claims", replace=False))
            self.assertEqual(result["ingested"], 1)

            bad_claims_path = tmp_path / "bad-claims.jsonl"
            bad = json.loads(claims_path.read_text(encoding="utf-8").splitlines()[0])
            bad["claim_id"] = "claim-002"
            bad["supporting_record_ids"] = ["missing-paper"]
            write_jsonl(bad_claims_path, [bad])
            with self.assertRaisesRegex(lab.FrontierError, "unknown record IDs"):
                lab.ingest_analysis(ns(project=str(project), input=str(bad_claims_path), collection="claims", replace=False))

    def test_unknown_license_blocks_fulltext_claim(self) -> None:
        item = record(1)
        item["review_depth"] = "fulltext_checked"
        item["license_status"] = "unknown"
        self.assertIn("full-text review requires known license/access basis", lab.validate_record(item))


if __name__ == "__main__":
    unittest.main()
