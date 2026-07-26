from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tt_agent.chat_planner import (
    ChatPlannerGateway,
    ChatPlannerManager,
    normalize_provider,
)
from tt_agent.workspace_service import WorkspaceService


class CapturingTransport:
    def __init__(self, plan: dict | None = None) -> None:
        self.calls: list[dict] = []
        self.plan = plan or valid_plan()

    def __call__(self, endpoint, headers, payload, timeout):
        self.calls.append(
            {
                "endpoint": endpoint,
                "headers": headers,
                "payload": payload,
                "timeout": timeout,
            }
        )
        return response_for(self.plan)


class ChatPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.transport = CapturingTransport()
        self.manager = ChatPlannerManager(
            self.work / "data",
            gateway=ChatPlannerGateway(self.transport),
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_prepare_is_local_and_preview_omits_absolute_attachment_path(self) -> None:
        attachment = self.work / "private" / "paper.docx"
        attachment.parent.mkdir()
        attachment.write_bytes(b"private")
        request = self.manager.prepare(
            user_message_id="message-1",
            user_message="请判断我接下来要做什么",
            attachments=[str(attachment)],
            conversation=[],
            workspace=None,
            tools=[],
            provider="compatible",
            model="local-test",
            endpoint="http://127.0.0.1:9000/v1/responses",
        )

        summary = self.manager.summary(request)
        self.assertEqual("pending_approval", request.status)
        self.assertEqual("responses-compatible", request.provider)
        self.assertEqual("verified", summary["input_integrity"])
        self.assertIn("paper.docx", summary["input_content"])
        self.assertNotIn(str(attachment.parent), summary["input_content"])
        self.assertFalse(self.transport.calls)

    def test_execute_requires_approval_and_uses_strict_schema(self) -> None:
        request = self._prepare()
        with self.assertRaisesRegex(RuntimeError, "explicit one-time approval"):
            self.manager.execute(request.id, api_key=None)
        self.assertFalse(self.transport.calls)

        self.manager.approve(request.id)
        completed = self.manager.execute(request.id, api_key=None)

        self.assertEqual("completed", completed.status)
        self.assertEqual(1, len(self.transport.calls))
        payload = self.transport.calls[0]["payload"]
        self.assertFalse(payload["store"])
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual("json_schema", payload["text"]["format"]["type"])

    def test_changed_input_invalidates_one_time_approval_without_transport(self) -> None:
        request = self._prepare()
        self.manager.approve(request.id)
        Path(request.input_file).write_text("tampered", encoding="utf-8")

        with self.assertRaisesRegex(RuntimeError, "invalidated"):
            self.manager.execute(request.id, api_key=None)

        self.assertEqual("approval_invalidated", self.manager.load(request.id).status)
        self.assertFalse(self.transport.calls)

    def test_model_cannot_propose_workspace_tool_from_home(self) -> None:
        self.transport.plan = valid_plan(tool="format.next_stage")
        request = self._prepare()
        self.manager.approve(request.id)

        with self.assertRaisesRegex(RuntimeError, "outside the active workspace"):
            self.manager.execute(request.id, api_key=None)

        self.assertEqual("failed", self.manager.load(request.id).status)

    def test_request_file_cannot_redirect_input_preview(self) -> None:
        request = self._prepare()
        secret = self.work / "secret.txt"
        secret.write_text("secret", encoding="utf-8")
        request_path = Path(request.input_file).parent / "request.json"
        payload = json.loads(request_path.read_text(encoding="utf-8"))
        payload["input_file"] = str(secret)
        request_path.write_text(json.dumps(payload), encoding="utf-8")

        with self.assertRaisesRegex(RuntimeError, "outside its request directory"):
            self.manager.load(request.id)

    def test_provider_alias_is_normalized(self) -> None:
        self.assertEqual("responses-compatible", normalize_provider("compatible"))
        self.assertEqual("responses-compatible", normalize_provider("responses-compatible"))

    def _prepare(self):
        return self.manager.prepare(
            user_message_id="message-1",
            user_message="请理解这句话",
            attachments=[],
            conversation=[],
            workspace=None,
            tools=[],
            provider="responses-compatible",
            model="local-test",
            endpoint="http://127.0.0.1:9000/v1/responses",
        )


class ChatPlannerWorkspaceIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.transport = CapturingTransport()
        planner = ChatPlannerManager(
            self.work / "data",
            gateway=ChatPlannerGateway(self.transport),
        )
        self.service = WorkspaceService(
            self.work / "data",
            chat_planner_manager=planner,
        )
        self.service.update_settings(
            {
                "default_model_provider": "responses-compatible",
                "default_model": "local-test",
                "compatible_endpoint": "http://127.0.0.1:9000/v1/responses",
            }
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_unknown_natural_language_requires_preview_then_model_approval(self) -> None:
        prepared = self.service.chat_send("请帮我判断下一步最合适的动作")
        action = prepared["conversation"]["messages"][-1]["action"]
        request_id = action["request_id"]

        self.assertEqual("planner_approval", action["type"])
        self.assertEqual("pending_approval", prepared["conversation"]["planner_requests"][0]["status"])
        self.assertFalse(prepared["conversation"]["network_used"])
        self.assertFalse(self.transport.calls)

        approved = self.service.approve_chat_planner(request_id)
        self.assertEqual("approved", approved["conversation"]["planner_requests"][0]["status"])
        self.assertFalse(self.transport.calls)

        completed = self.service.run_chat_planner(request_id)
        self.assertTrue(completed["conversation"]["network_used"])
        self.assertEqual("start_task", completed["conversation"]["messages"][-1]["action"]["type"])
        self.assertEqual("format", completed["conversation"]["messages"][-1]["action"]["kind"])
        self.assertEqual(1, len(self.transport.calls))

    def test_planner_can_be_approved_and_run_entirely_by_explicit_chat_commands(self) -> None:
        prepared = self.service.chat_send("请判断我真正想完成的学术任务")
        request_id = prepared["conversation"]["messages"][-1]["action"]["request_id"]

        ambiguous = self.service.chat_send("继续")
        self.assertEqual(
            "pending_approval",
            next(
                item
                for item in ambiguous["conversation"]["planner_requests"]
                if item["id"] == request_id
            )["status"],
        )
        self.assertIn("不会授权", ambiguous["conversation"]["messages"][-1]["content"])
        self.assertFalse(self.transport.calls)

        approved = self.service.chat_send("批准本次理解")
        self.assertIn("尚未发送", approved["conversation"]["messages"][-1]["content"])
        completed = self.service.chat_send("发送并理解")

        self.assertTrue(completed["conversation"]["network_used"])
        self.assertEqual("start_task", completed["conversation"]["messages"][-1]["action"]["type"])
        self.assertEqual(1, len(self.transport.calls))

    def test_new_message_supersedes_unexecuted_planner_request(self) -> None:
        first = self.service.chat_send("请理解第一条模糊指令")
        first_id = first["conversation"]["messages"][-1]["action"]["request_id"]

        second = self.service.chat_send("请改为理解第二条模糊指令")

        requests = {item["id"]: item for item in second["conversation"]["planner_requests"]}
        self.assertEqual("superseded", requests[first_id]["status"])
        active = [item for item in requests.values() if item["status"] == "pending_approval"]
        self.assertEqual(1, len(active))

    def test_missing_openai_key_does_not_mark_network_used(self) -> None:
        self.service.update_settings(
            {
                "default_model_provider": "openai",
                "default_model": "test-model",
            }
        )
        prepared = self.service.chat_send("这是一条无法被本地规则理解的指令")
        request_id = prepared["conversation"]["messages"][-1]["action"]["request_id"]
        self.service.approve_chat_planner(request_id)

        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            result = self.service.run_chat_planner(request_id)

        self.assertFalse(result["conversation"]["network_used"])
        self.assertIn("OPENAI_API_KEY", result["conversation"]["messages"][-1]["content"])
        self.assertFalse(self.transport.calls)

    def test_model_tool_proposal_waits_for_separate_user_confirmation(self) -> None:
        project = self.work / "research"
        self.service.create_research_project(
            "量子纠错",
            str(project),
            providers=["crossref"],
        )
        self.transport.plan = valid_plan(tool="research.approve_query")
        self.transport.plan["intent"] = "workspace"
        prepared = self.service.chat_send(
            "我已经认真核对了预览，请判断应执行哪项操作",
            project_dir=str(project),
        )
        request_id = prepared["conversation"]["messages"][-1]["action"]["request_id"]
        self.service.approve_chat_planner(request_id, str(project))
        planned = self.service.run_chat_planner(request_id, str(project))

        self.assertEqual("pending_approval", planned["workspace"]["session"]["state"])
        proposal = planned["conversation"]["messages"][-1]["action"]
        self.assertEqual("tool_proposal", proposal["type"])
        self.assertEqual("research.approve_query", proposal["tool_name"])

        executed = self.service.execute_chat_tool(request_id, str(project))
        self.assertEqual("approved", executed["workspace"]["session"]["state"])
        request = executed["conversation"]["planner_requests"][0]
        self.assertEqual("tool_executed", request["status"])

    def test_model_cannot_run_unapproved_network_query(self) -> None:
        project = self.work / "research-unapproved"
        self.service.create_research_project(
            "量子纠错",
            str(project),
            providers=["crossref"],
        )
        self.transport.plan = valid_plan(tool="research.run_approved_query")
        self.transport.plan["intent"] = "workspace"
        prepared = self.service.chat_send(
            "请分析当前研究任务并提出操作",
            project_dir=str(project),
        )
        request_id = prepared["conversation"]["messages"][-1]["action"]["request_id"]
        self.service.approve_chat_planner(request_id, str(project))
        self.service.run_chat_planner(request_id, str(project))

        result = self.service.execute_chat_tool(request_id, str(project))

        self.assertEqual("pending_approval", result["workspace"]["session"]["state"])
        self.assertEqual("tool_failed", result["conversation"]["planner_requests"][0]["status"])
        self.assertIn("没有执行完成", result["conversation"]["messages"][-1]["content"])


def valid_plan(tool: str = "none") -> dict:
    return {
        "message": "建议开始格式处理。",
        "intent": "format",
        "needs_clarification": False,
        "clarification_question": "",
        "tool_call": {
            "name": tool,
            "accepted": False,
            "note": "",
            "query": "",
            "question_id": "",
            "answer": "",
        },
    }


def response_for(plan: dict) -> dict:
    return {
        "status": "completed",
        "output": [
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": json.dumps(plan, ensure_ascii=False),
                    }
                ],
            }
        ],
    }


if __name__ == "__main__":
    unittest.main()
