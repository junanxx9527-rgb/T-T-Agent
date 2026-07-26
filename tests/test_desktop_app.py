from __future__ import annotations

import unittest

from tt_agent.agent_models import AgentQuestion, AgentSession, AgentStage
from tt_agent.desktop_app import _artifact_exists, _next_step_text


def make_session(state: str) -> AgentSession:
    return AgentSession(
        schema_version="1",
        id="test-session",
        state=state,
        project_dir="project",
        original_document="paper.docx",
        current_document="paper.docx",
        rule_pack_path="rules.json",
        memory_dir="memory",
    )


class DesktopAppViewStateTests(unittest.TestCase):
    def test_artifact_availability_uses_real_file_type(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            artifact = folder / "result.docx"
            artifact.write_bytes(b"docx")

            self.assertTrue(_artifact_exists(str(artifact)))
            self.assertFalse(_artifact_exists(str(folder)))
            self.assertTrue(_artifact_exists(str(folder), directory=True))
            self.assertFalse(_artifact_exists(str(folder / "missing.pdf")))

    def test_awaiting_input_reports_pending_confirmation_count(self) -> None:
        session = make_session("awaiting_input")
        session.questions = [
            AgentQuestion(id="a", prompt="A", reason="test"),
            AgentQuestion(id="b", prompt="B", reason="test", answer="yes"),
        ]

        self.assertEqual("还需确认 1 项", _next_step_text(session))

    def test_completed_pending_items_reports_remaining_count(self) -> None:
        session = make_session("completed_with_pending_items")
        session.stages = [
            AgentStage(id="a", label="A", category="a", issue_count=3, remaining_issue_count=2),
            AgentStage(id="b", label="B", category="b", issue_count=1, remaining_issue_count=1),
        ]

        self.assertEqual(
            "处理完成，3 项待人工检查",
            _next_step_text(session),
        )

    def test_ready_and_completed_have_actionable_copy(self) -> None:
        self.assertEqual("可以执行下一阶段", _next_step_text(make_session("ready")))
        self.assertEqual("处理完成，可以打开结果", _next_step_text(make_session("completed")))
        self.assertEqual(
            "请复核本阶段文档",
            _next_step_text(make_session("stage_review")),
        )


if __name__ == "__main__":
    unittest.main()
