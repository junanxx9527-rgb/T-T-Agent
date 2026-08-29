from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document

from tt_agent.workspace_service import WorkspaceService, default_workspace_data_root
from tt_agent.credentials import CredentialStore


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "examples" / "rules" / "basic-thesis.json"


class WorkspaceServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.data = self.work / "workspace-data"
        self.paper = self.work / "private-paper.docx"
        document = Document()
        document.add_paragraph("绝不能进入工作区索引的论文正文。")
        document.save(self.paper)
        self.service = WorkspaceService(self.data)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_bootstrap_exposes_capabilities_without_credential_values(self) -> None:
        payload = self.service.dispatch("system.bootstrap")

        self.assertTrue(payload["capabilities"]["format"])
        self.assertTrue(payload["capabilities"]["research_metadata"])
        self.assertTrue(payload["capabilities"]["conversation"])
        self.assertTrue(payload["capabilities"]["academic_supervision_knowledge"])
        self.assertTrue(any(item["name"] == "research.run_approved_query" for item in payload["agent_tools"]))
        self.assertTrue(any(item["name"] == "knowledge.build_guidance" for item in payload["agent_tools"]))
        self.assertEqual("ready", payload["academic_knowledge"]["status"])
        self.assertEqual(
            "explicit_per_request_approval",
            payload["privacy"]["network_policy"],
        )
        self.assertTrue(payload["templates"])
        serialized = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("sk-", serialized)
        self.assertTrue(
            all(isinstance(value, bool) for value in payload["credential_status"].values())
        )

    def test_academic_knowledge_rpc_and_explicit_chat_route_are_local(self) -> None:
        status = self.service.dispatch("knowledge.status")
        packet = self.service.dispatch(
            "knowledge.guide",
            {"query": "观察性相关能否证明因果", "limit": 6},
        )
        chat = self.service.dispatch(
            "agent.chat_send",
            {"content": "导师式分析 观察性相关能否证明因果"},
        )

        self.assertEqual("ready", status["status"])
        self.assertIn("AK-DES-002", {item["card_id"] for item in packet["cards"]})
        last = chat["conversation"]["messages"][-1]
        self.assertEqual("knowledge_guidance", last["action"]["type"])
        self.assertFalse(chat["conversation"]["network_used"])

    def test_source_default_data_root_is_independent_of_working_directory(self) -> None:
        expected = ROOT / "local-data" / "workspace"
        self.assertEqual(expected.resolve(), default_workspace_data_root())

    def test_frozen_default_data_root_uses_current_user_local_app_data(self) -> None:
        local_app_data = self.work / "LocalAppData"
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.dict(os.environ, {"LOCALAPPDATA": str(local_app_data)}),
        ):
            actual = default_workspace_data_root()
        self.assertEqual(
            local_app_data.resolve() / "T-T Agent" / "workspace",
            actual,
        )

    def test_format_rpc_registers_only_project_metadata(self) -> None:
        project = self.work / "format-project"
        created = self.service.dispatch(
            "format.create",
            {
                "document": str(self.paper),
                "project_dir": str(project),
                "source_kind": "rules",
                "source_path": str(RULES),
                "export_pdf": False,
            },
        )

        self.assertEqual("format", created["kind"])
        self.assertEqual("awaiting_input", created["session"]["state"])
        opened = self.service.dispatch(
            "workspace.open", {"project_dir": str(project)}
        )
        self.assertEqual(created["session"]["id"], opened["session"]["id"])
        index_text = (self.data / "workspace-index.json").read_text(encoding="utf-8")
        self.assertIn("private-paper", index_text)
        self.assertNotIn("绝不能进入工作区索引", index_text)
        self.assertNotIn("rule_pack", index_text)

        restarted = WorkspaceService(self.data, startup_project=project)
        bootstrap = restarted.dispatch("system.bootstrap")
        self.assertEqual(str(project.resolve()), bootstrap["startup_project"])

    def test_format_rpc_passes_reference_and_requirements_together(self) -> None:
        project = self.work / "dual-authority-project"
        reference = self.work / "course-template.docx"
        requirements = self.work / "course-requirements.txt"
        template = Document()
        template.add_paragraph("1 正文")
        template.save(reference)
        requirements.write_text("上边距为2.5cm。", encoding="utf-8")

        created = self.service.dispatch(
            "format.create",
            {
                "document": str(self.paper),
                "project_dir": str(project),
                "source_kind": "reference",
                "source_path": str(reference),
                "requirements_path": str(requirements),
                "export_pdf": False,
            },
        )

        self.assertEqual("reference_plus_requirements", json.loads(
            Path(created["session"]["rule_pack_path"]).read_text(encoding="utf-8")
        )["source"]["type"])
        self.assertTrue(Path(created["session"]["compilation_report"]).is_file())

    def test_research_rpc_preserves_prepare_approve_execute_boundary(self) -> None:
        project = self.work / "research-project"
        created = self.service.dispatch(
            "research.create",
            {
                "idea": "量子纠错神经网络解码",
                "project_dir": str(project),
                "providers": ["crossref"],
                "limit": 5,
            },
        )

        self.assertEqual("pending_approval", created["session"]["state"])
        with self.assertRaisesRegex(RuntimeError, "explicit one-time approval"):
            self.service.dispatch("research.run", {"project_dir": str(project)})
        approved = self.service.dispatch(
            "research.approve", {"project_dir": str(project)}
        )
        self.assertEqual("approved", approved["session"]["state"])

    def test_language_rpc_returns_reviewable_candidates(self) -> None:
        project = self.work / "language-project"
        created = self.service.dispatch(
            "language.create",
            {"document": str(self.paper), "project_dir": str(project)},
        )

        self.assertEqual("language", created["kind"])
        self.assertIn(created["session"]["state"], {"reviewing", "ready"})
        reopened = self.service.dispatch(
            "language.open", {"project_dir": str(project)}
        )
        self.assertEqual(created["session"]["id"], reopened["session"]["id"])

    def test_research_payload_restores_evidence_and_synthesis_request(self) -> None:
        project = self.work / "research-restore"
        self.service.dispatch(
            "research.create",
            {
                "idea": "量子纠错",
                "project_dir": str(project),
                "providers": ["crossref"],
            },
        )
        self.service.dispatch(
            "research.add_document",
            {"project_dir": str(project), "source_file": str(self.paper)},
        )
        evidence = self.service.dispatch(
            "research.search_evidence",
            {"project_dir": str(project), "query": "论文正文"},
        )
        synthesis = self.service.dispatch(
            "research.synthesis_prepare",
            {
                "project_dir": str(project),
                "evidence_search_id": evidence["search"]["id"],
                "provider": "openai",
                "model": "test-model",
            },
        )

        reopened = self.service.dispatch(
            "research.open", {"project_dir": str(project)}
        )
        self.assertEqual(
            evidence["search"]["id"], reopened["evidence_searches"][0]["id"]
        )
        self.assertEqual(synthesis["id"], reopened["synthesis_requests"][0]["id"])
        opened_evidence = self.service.dispatch(
            "research.evidence_open",
            {
                "project_dir": str(project),
                "evidence_search_id": evidence["search"]["id"],
            },
        )
        self.assertEqual("论文正文", opened_evidence["evidence"]["query"])

    def test_language_payload_restores_model_request(self) -> None:
        project = self.work / "language-restore"
        self.service.dispatch(
            "language.create",
            {"document": str(self.paper), "project_dir": str(project)},
        )
        paragraphs = self.service.dispatch(
            "language.paragraphs", {"project_dir": str(project)}
        )["paragraphs"]
        request = self.service.dispatch(
            "language.model_prepare",
            {
                "project_dir": str(project),
                "paragraph_keys": [paragraphs[0]["key"]],
                "provider": "openai",
                "model": "test-model",
            },
        )

        reopened = self.service.dispatch(
            "language.open", {"project_dir": str(project)}
        )
        self.assertEqual(request["id"], reopened["model_requests"][0]["id"])

    def test_settings_are_allowlisted_and_never_accept_secret_fields(self) -> None:
        settings = self.service.dispatch(
            "settings.update",
            {"changes": {"theme": "dark", "pdf_provider": "wps"}},
        )
        self.assertEqual("dark", settings["theme"])
        self.assertEqual("wps", settings["pdf_provider"])

        with self.assertRaisesRegex(ValueError, "Unknown setting"):
            self.service.dispatch(
                "settings.update", {"changes": {"api_key": "secret"}}
            )

    def test_unknown_rpc_method_is_rejected(self) -> None:
        with self.assertRaisesRegex(KeyError, "Unknown workspace method"):
            self.service.dispatch("filesystem.delete", {"path": str(self.work)})

    def test_credential_rpc_never_returns_the_secret(self) -> None:
        class Protector:
            def protect(self, value: bytes) -> bytes:
                return b"protected-" + value[::-1]

            def unprotect(self, value: bytes) -> bytes:
                return value.removeprefix(b"protected-")[::-1]

        service = WorkspaceService(
            self.data,
            credential_store=CredentialStore(self.data, protector=Protector()),
        )
        secret = "sk-local-private-test"
        status = service.dispatch(
            "credentials.set", {"name": "OPENAI_API_KEY", "value": secret}
        )

        self.assertTrue(status["OPENAI_API_KEY"]["configured"])
        self.assertNotIn(secret, json.dumps(status))
        self.assertNotIn(
            secret,
            (self.data / "credentials.json").read_text(encoding="ascii"),
        )


if __name__ == "__main__":
    unittest.main()
