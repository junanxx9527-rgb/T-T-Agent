from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tt_agent.evaluation import EvaluationManager
from tt_agent.workspace_service import WorkspaceService


class EvaluationManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "pyproject.toml").write_text(
            '[project]\nname = "fixture"\nversion = "1.2.3"\n', encoding="utf-8"
        )
        (self.repo / "tt_agent").mkdir()
        (self.repo / "tt_agent" / "fixture.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.source = self.root / "course.pdf"
        self.source.write_bytes(b"course-material")
        self.run_dir = self.root / "B001"
        self.manager = EvaluationManager()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _create(self) -> dict:
        return self.manager.create(
            self.run_dir,
            benchmark_id="B001",
            name="HUTB AI Market Research Course Project",
            course_task="Artificial intelligence market research",
            repo_root=self.repo,
            important_configuration={"token": "must-not-leak", "mode": "local"},
            source_files=[self.source],
        )

    def test_full_persistent_lifecycle_keeps_trace_and_issue_log_separate(self) -> None:
        created = self._create()
        self.assertEqual("ready", created["run"]["status"])
        self.assertEqual("[REDACTED]", created["run"]["baseline"]["important_configuration"]["token"])
        self.assertEqual("1.2.3", created["run"]["baseline"]["agent_version"])
        self.assertEqual(64, len(created["run"]["baseline"]["prompt_version"]))
        self.assertEqual([], created["run"]["baseline"]["prompt_files"])

        self.manager.activate(self.run_dir)
        trace = self.manager.record_tool_call(
            self.run_dir,
            tool_name="research.example",
            params={"Authorization": "Bearer private-value", "query": "AI retail"},
            result={"count": 2},
            duration_ms=12,
        )
        self.assertEqual("[REDACTED]", trace["details"]["input_summary"]["Authorization"])
        issue = self.manager.add_issue(
            self.run_dir,
            category="EVIDENCE",
            sub_category="unsupported_claim",
            title="Unsupported number",
            description="The answer included an unsupported number.",
            severity="High",
            related_tool_calls=[trace["trace_id"]],
        )
        self.assertEqual("candidate", issue["status"])
        confirmed = self.manager.update_issue(
            self.run_dir, issue["issue_id"], status="confirmed", note="Verified against source"
        )
        self.assertEqual("confirmed", confirmed["status"])
        self.manager.add_intervention(
            self.run_dir,
            trigger="Where did that number come from?",
            agent_behavior="Unsupported number was displayed.",
            human_action="Removed the number.",
            reason="No evidence.",
            impact="Required correction.",
            related_issue_id=issue["issue_id"],
        )
        self.manager.add_failure(
            self.run_dir,
            category="Tool Failure",
            title="Fixture tool failed",
            description="Fixture failure",
            location="fixture.tool",
            recovered=True,
            recovery="Retried once",
            final_impact="No final impact",
        )
        artifact_path = self.run_dir / "draft.md"
        artifact_path.write_text("draft", encoding="utf-8")
        artifact = self.manager.add_artifact(
            self.run_dir, path=artifact_path, kind="draft", based_on=[trace["trace_id"]]
        )
        snapshot = self.manager.stage_snapshot(
            self.run_dir,
            stage="01 Requirement Understanding",
            completed=["Read course materials"],
            pending=["Choose field site"],
        )
        self.assertIn(artifact["artifact_id"], snapshot["artifacts"])

        report = self.manager.export_report(self.run_dir)
        self.assertTrue(report.is_file())
        report_text = report.read_text(encoding="utf-8")
        self.assertIn("AA-001", report_text)
        self.assertIn("Human Interventions", report_text)
        self.assertNotIn("must-not-leak", (self.run_dir / "evaluation-run.json").read_text(encoding="utf-8"))
        self.assertNotIn("private-value", (self.run_dir / "evaluation-trace.jsonl").read_text(encoding="utf-8"))

        reloaded = EvaluationManager().summary(self.run_dir)
        self.assertEqual(1, reloaded["counts"]["confirmed_issues"])
        self.assertEqual(1, reloaded["counts"]["interventions"])
        self.assertEqual(1, reloaded["counts"]["failures"])
        self.assertEqual(1, reloaded["counts"]["artifacts"])
        self.assertEqual(1, reloaded["metrics"]["Unsupported Claim Count"])

    def test_finds_parent_run_from_child_workspace(self) -> None:
        self._create()
        child = self.run_dir / "research"
        child.mkdir()
        self.assertEqual(self.run_dir.resolve(), self.manager.find_run_root(child))


class EvaluationWorkspaceIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.run_dir = self.root / "B001"
        self.research_dir = self.run_dir / "research"
        self.data_root = self.root / "workspace-data"
        self.service = WorkspaceService(data_root=self.data_root)
        self.service.create_research_project(
            "AI market research course project",
            str(self.research_dir),
            providers=["crossref"],
            limit=1,
        )
        self.service.evaluation.create(
            self.run_dir,
            benchmark_id="B001",
            name="HUTB AI Market Research Course Project",
            course_task="AI market research",
            repo_root=Path(__file__).resolve().parents[1],
        )
        self.service.evaluation.activate(self.run_dir)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_issue_command_and_correction_are_persisted_with_context(self) -> None:
        result = self.service.dispatch(
            "agent.chat_send",
            {
                "project_dir": str(self.research_dir),
                "content": "/issue 这里把推断当成了事实",
            },
        )
        self.assertIn("candidate", result["conversation"]["messages"][-1]["content"])
        self.assertIsNotNone(result["conversation"]["evaluation"])

        self.service.dispatch(
            "agent.chat_send",
            {
                "project_dir": str(self.research_dir),
                "content": "这个数字哪里来的，不要自己编",
            },
        )
        summary = self.service.evaluation.summary(self.run_dir)
        self.assertEqual(2, summary["counts"]["candidate_issues"])
        self.assertEqual(1, summary["counts"]["interventions"])
        trace = list(self.service.evaluation.iter_trace(self.run_dir))
        self.assertTrue(any(item["event_type"] == "tool_call" for item in trace))

        issues = json.loads(
            (self.run_dir / "evaluation-issues.json").read_text(encoding="utf-8")
        )["issues"]
        self.assertEqual("EVIDENCE", issues[-1]["category"])
        self.assertTrue(issues[-1]["related_messages"])

    def test_failed_rpc_is_recorded_as_trace_and_failure(self) -> None:
        with self.assertRaises(RuntimeError):
            self.service.dispatch(
                "research.search_evidence",
                {"project_dir": str(self.research_dir), "query": "missing library"},
            )
        summary = self.service.evaluation.summary(self.run_dir)
        self.assertEqual(1, summary["counts"]["failures"])
        failure_text = (self.run_dir / "evaluation-failures.json").read_text(encoding="utf-8")
        self.assertIn("File Failure", failure_text)


if __name__ == "__main__":
    unittest.main()
