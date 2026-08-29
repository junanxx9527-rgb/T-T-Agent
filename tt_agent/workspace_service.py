from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from .academic_knowledge import AcademicKnowledgeBase
from .agent_models import utc_now
from .chat_planner import ChatPlannerManager
from .credentials import CredentialStore
from .conversation import ConversationManager
from .desktop_controller import DesktopController
from .evidence_synthesis import EvidenceSynthesisManager
from .evaluation import EvaluationManager
from .language import LanguageReviewManager
from .language_model import LanguageModelRequestManager
from .memory import LocalRuleMemory
from .model_providers import normalize_provider, resolve_credential_environment
from .reading import ReadingLibraryManager
from .research import DEFAULT_RESEARCH_PROVIDERS, ResearchManager
from .research_providers import SUPPORTED_RESEARCH_PROVIDERS
from .template_catalog import TemplateCatalog


WORKSPACE_INDEX_FILE = "workspace-index.json"
SETTINGS_FILE = "settings.json"
AGENT_TOOL_MANIFEST = [
    {
        "name": "knowledge.build_guidance",
        "scope": "bundled_public_knowledge_read",
        "description": "从哈希校验的通用学术导师知识快照生成本地指导包，不联网、不读取论文正文",
    },
    {
        "name": "format.answer_question",
        "scope": "local_session_write",
        "description": "回答当前待确认的格式问题并重新生成模板预览",
    },
    {
        "name": "format.next_stage",
        "scope": "local_document_write",
        "description": "执行一个格式阶段并停在人工复核点",
    },
    {
        "name": "format.review_stage",
        "scope": "local_session_write",
        "description": "接受或退回当前格式中间稿",
    },
    {
        "name": "format.retry_pdf",
        "scope": "local_document_write",
        "description": "重新导出当前格式项目的 PDF 并写回原会话",
    },
    {
        "name": "format.review_final",
        "scope": "local_session_write",
        "description": "在用户查看 Word/WPS 或 PDF 实际渲染后接受或退回最终交付",
    },
    {
        "name": "research.approve_query",
        "scope": "network_approval_only",
        "description": "批准哈希绑定的查询配置，但不执行联网",
    },
    {
        "name": "research.run_approved_query",
        "scope": "network_request",
        "description": "执行已经单独批准且未变化的公开元数据查询",
    },
    {
        "name": "research.search_local_evidence",
        "scope": "local_private_read",
        "description": "只检索用户导入的本地全文证据",
    },
    {
        "name": "language.apply_review",
        "scope": "local_document_write",
        "description": "应用已逐项决定的语言候选并生成新 DOCX",
    },
]


@dataclass(frozen=True, slots=True)
class WorkspaceRecord:
    kind: str
    project_dir: str
    title: str
    state: str
    session_id: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class WorkspaceStore:
    """Local metadata index that never stores document or evidence text."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.index_path = self.root / WORKSPACE_INDEX_FILE
        self.settings_path = self.root / SETTINGS_FILE

    def list_records(self) -> list[WorkspaceRecord]:
        payload = self._read_json(
            self.index_path,
            {"schema_version": "1.0", "projects": []},
        )
        records = [WorkspaceRecord(**item) for item in payload.get("projects", [])]
        return sorted(records, key=lambda item: item.updated_at, reverse=True)

    def remember(self, record: WorkspaceRecord) -> None:
        records = [
            item
            for item in self.list_records()
            if Path(item.project_dir).resolve() != Path(record.project_dir).resolve()
        ]
        records.insert(0, record)
        self._write_json(
            self.index_path,
            {
                "schema_version": "1.0",
                "content_policy": "metadata_only_no_paper_text",
                "projects": [item.to_dict() for item in records[:100]],
            },
        )

    def forget(self, project_dir: str | Path) -> None:
        target = Path(project_dir).expanduser().resolve()
        records = [
            item
            for item in self.list_records()
            if Path(item.project_dir).resolve() != target
        ]
        self._write_json(
            self.index_path,
            {
                "schema_version": "1.0",
                "content_policy": "metadata_only_no_paper_text",
                "projects": [item.to_dict() for item in records],
            },
        )

    def get_settings(self) -> dict[str, Any]:
        defaults = _default_settings(self.root.parent / "rule-packs")
        stored = self._read_json(self.settings_path, {})
        if not stored:
            return defaults
        return _validate_settings({**defaults, **stored})

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(changes, dict):
            raise TypeError("Settings changes must be a JSON object")
        defaults = _default_settings(self.root.parent / "rule-packs")
        unknown = sorted(set(changes) - set(defaults))
        if unknown:
            raise ValueError(f"Unknown setting(s): {', '.join(unknown)}")
        settings = _validate_settings({**self.get_settings(), **changes})
        self._write_json(self.settings_path, settings)
        return settings

    @staticmethod
    def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
        if not path.is_file():
            return dict(default)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise RuntimeError(f"Workspace metadata must be a JSON object: {path}")
        return payload

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)


class WorkspaceService:
    """Allowlisted application RPC over the existing local-first managers."""

    def __init__(
        self,
        data_root: str | Path | None = None,
        *,
        format_controller: DesktopController | None = None,
        research_manager: ResearchManager | None = None,
        reading_manager: ReadingLibraryManager | None = None,
        synthesis_manager: EvidenceSynthesisManager | None = None,
        language_manager: LanguageReviewManager | None = None,
        language_model_manager: LanguageModelRequestManager | None = None,
        chat_planner_manager: ChatPlannerManager | None = None,
        credential_store: CredentialStore | None = None,
        academic_knowledge: AcademicKnowledgeBase | None = None,
        evaluation_manager: EvaluationManager | None = None,
        startup_project: str | Path | None = None,
    ) -> None:
        resolved_data_root = (
            default_workspace_data_root() if data_root is None else Path(data_root)
        )
        self.store = WorkspaceStore(resolved_data_root)
        self.format = format_controller or DesktopController()
        self.research = research_manager or ResearchManager()
        self.reading = reading_manager or ReadingLibraryManager()
        self.synthesis = synthesis_manager or EvidenceSynthesisManager()
        self.language = language_manager or LanguageReviewManager()
        self.language_model = language_model_manager or LanguageModelRequestManager()
        self.credentials = credential_store or CredentialStore(resolved_data_root)
        self.knowledge = academic_knowledge or AcademicKnowledgeBase()
        self.evaluation = evaluation_manager or EvaluationManager()
        self.conversation = ConversationManager(resolved_data_root)
        self.chat_planner = chat_planner_manager or ChatPlannerManager(resolved_data_root)
        self.startup_project: str | None = None
        self._methods: dict[str, Callable[..., Any]] = {
            "system.bootstrap": self.bootstrap,
            "settings.update": self.update_settings,
            "credentials.status": self.credential_status,
            "credentials.set": self.set_credential,
            "credentials.delete": self.delete_credential,
            "agent.chat_history": self.chat_history,
            "agent.chat_send": self.chat_send,
            "agent.planner_open": self.open_chat_planner,
            "agent.planner_approve": self.approve_chat_planner,
            "agent.planner_cancel": self.cancel_chat_planner,
            "agent.planner_run": self.run_chat_planner,
            "agent.tool_execute": self.execute_chat_tool,
            "knowledge.status": self.knowledge_status,
            "knowledge.guide": self.knowledge_guide,
            "evaluation.create": self.create_evaluation_run,
            "evaluation.open": self.open_evaluation_run,
            "evaluation.activate": self.activate_evaluation_run,
            "evaluation.issue_add": self.add_evaluation_issue,
            "evaluation.issue_update": self.update_evaluation_issue,
            "evaluation.intervention_add": self.add_evaluation_intervention,
            "evaluation.failure_add": self.add_evaluation_failure,
            "evaluation.artifact_add": self.add_evaluation_artifact,
            "evaluation.stage_snapshot": self.snapshot_evaluation_stage,
            "evaluation.report": self.export_evaluation_report,
            "evaluation.complete": self.complete_evaluation_run,
            "workspace.list": self.list_workspaces,
            "workspace.open": self.open_workspace,
            "workspace.forget": self.forget_workspace,
            "format.create": self.create_format_project,
            "format.open": self.open_format_project,
            "format.answer": self.answer_format_question,
            "format.next": self.run_format_stage,
            "format.review": self.review_format_stage,
            "format.review_final": self.review_format_delivery,
            "format.retry_pdf": self.retry_format_pdf,
            "research.create": self.create_research_project,
            "research.open": self.open_research_project,
            "research.approve": self.approve_research_query,
            "research.run": self.run_research_query,
            "research.import_ris": self.import_research_ris,
            "research.add_document": self.add_reading_document,
            "research.search_evidence": self.search_research_evidence,
            "research.evidence_list": self.list_research_evidence,
            "research.evidence_open": self.open_research_evidence,
            "research.synthesis_prepare": self.prepare_synthesis,
            "research.synthesis_list": self.list_syntheses,
            "research.synthesis_open": self.open_synthesis,
            "research.synthesis_approve": self.approve_synthesis,
            "research.synthesis_run": self.run_synthesis,
            "research.synthesis_review": self.review_synthesis,
            "language.create": self.create_language_project,
            "language.open": self.open_language_project,
            "language.decide": self.decide_language_candidate,
            "language.apply": self.apply_language_review,
            "language.paragraphs": self.list_language_paragraphs,
            "language.model_prepare": self.prepare_language_model,
            "language.model_list": self.list_language_models,
            "language.model_open": self.open_language_model,
            "language.model_approve": self.approve_language_model,
            "language.model_run": self.run_language_model,
            "language.model_import": self.import_language_model,
        }
        if startup_project is not None:
            opened = self.open_workspace(str(startup_project))
            self.startup_project = opened["session"]["project_dir"]

    def dispatch(self, method: str, params: dict[str, Any] | None = None) -> Any:
        if not isinstance(method, str) or method not in self._methods:
            raise KeyError(f"Unknown workspace method: {method}")
        values = params or {}
        if not isinstance(values, dict):
            raise TypeError("RPC params must be a JSON object")
        if method.startswith("evaluation."):
            return self._methods[method](**values)
        evaluation_root = self.evaluation.find_run_root(values.get("project_dir"))
        active_evaluation = False
        if evaluation_root is not None:
            active_evaluation = self.evaluation.load(evaluation_root)["status"] == "active"
        started = time.perf_counter()
        try:
            result = self._methods[method](**values)
        except Exception as exc:
            if active_evaluation and evaluation_root is not None:
                self.evaluation.record_tool_call(
                    evaluation_root,
                    tool_name=method,
                    params=values,
                    error=exc,
                    duration_ms=round((time.perf_counter() - started) * 1000),
                )
            raise
        if active_evaluation and evaluation_root is not None:
            self.evaluation.record_tool_call(
                evaluation_root,
                tool_name=method,
                params=values,
                result=result,
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
        return result

    def bootstrap(self) -> dict[str, Any]:
        settings = self.store.get_settings()
        memory = LocalRuleMemory(settings["memory_dir"])
        return {
            "schema_version": "1.0",
            "product": {"name": "T-T Agent", "locale": "zh-CN"},
            "privacy": {
                "default_mode": "local_only",
                "network_policy": "explicit_per_request_approval",
                "workspace_index_policy": "metadata_only_no_paper_text",
            },
            "capabilities": {
                "format": True,
                "research_metadata": True,
                "local_full_text": True,
                "evidence_synthesis": True,
                "language_candidates": True,
                "paragraph_model_review": True,
                "word_pdf": os.name == "nt",
                "wps_pdf": os.name == "nt",
                "conversation": True,
                "conversation_model_planner": True,
                "academic_supervision_knowledge": True,
                "evaluation_observability": True,
            },
            "agent_tools": AGENT_TOOL_MANIFEST,
            "academic_knowledge": self.knowledge.status(),
            "settings": settings,
            "credential_status": {
                name: bool(item["configured"])
                for name, item in self.credentials.status().items()
            },
            "credential_sources": {
                name: item["source"]
                for name, item in self.credentials.status().items()
            },
            "research_providers": list(SUPPORTED_RESEARCH_PROVIDERS),
            "templates": [entry.to_dict() for entry in TemplateCatalog().list()],
            "private_rules": [entry.to_dict() for entry in memory.list()],
            "workspaces": self.list_workspaces(),
            "startup_project": self.startup_project,
        }

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        return self.store.update_settings(changes)

    def credential_status(self) -> dict[str, dict[str, str | bool]]:
        return self.credentials.status()

    def set_credential(
        self, name: str, value: str
    ) -> dict[str, dict[str, str | bool]]:
        self.credentials.set(name, value)
        return self.credentials.status()

    def delete_credential(self, name: str) -> dict[str, dict[str, str | bool]]:
        self.credentials.delete(name)
        return self.credentials.status()

    def chat_history(self, project_dir: str | None = None) -> dict[str, Any]:
        if project_dir is not None:
            self.open_workspace(project_dir)
        return self._conversation_payload(project_dir)

    def chat_send(
        self,
        content: str,
        project_dir: str | None = None,
        attachments: list[str] | None = None,
    ) -> dict[str, Any]:
        if project_dir is not None:
            workspace = self.open_workspace(project_dir)
        else:
            workspace = None
        user_message = self.conversation.append(
            "user",
            content,
            project_dir=project_dir,
            attachments=attachments,
        )
        evaluation_root = self.evaluation.find_run_root(project_dir)
        if evaluation_root is not None and self.evaluation.load(evaluation_root)["status"] == "active":
            correction = self.evaluation.is_correction(content)
            issue_command = self.evaluation.is_issue_command(content)
            if correction or issue_command:
                messages = self.conversation.list_messages(project_dir)
                related_messages = [item.id for item in messages[-2:]]
                recent = self.evaluation.recent_context(evaluation_root)
                description = content.strip()
                if content.strip().casefold().startswith("/issue"):
                    description = content.strip()[len("/issue") :].strip() or "用户标记了最近一次可观察问题。"
                issue = self.evaluation.add_issue(
                    evaluation_root,
                    category=self.evaluation.detect_issue_category(content),
                    title=(description[:120] or "用户标记的当前问题"),
                    description=description,
                    severity="High" if any(word in content for word in ("编造", "引用不对", "数据丢失")) else "Medium",
                    status="candidate",
                    actual_behavior="用户指出最近一次 Agent 行为可能有误；等待证据复核。",
                    related_messages=related_messages,
                    related_tool_calls=recent["tool_calls"],
                    related_artifacts=recent["artifacts"],
                    user_impact="需要人工纠正或额外复核。" if correction else "等待确认。",
                )
                if correction:
                    self.evaluation.add_intervention(
                        evaluation_root,
                        trigger=content,
                        agent_behavior="最近一次可观察输出或操作被用户纠正。",
                        human_action=content,
                        reason="用户明确给出纠错信号。",
                        impact="新增 Candidate Issue，并保留后续确认空间。",
                        intervention_type="correction",
                        related_issue_id=issue["issue_id"],
                        related_messages=related_messages,
                    )
                if issue_command:
                    self.conversation.append(
                        "assistant",
                        f"已把刚才的问题记录为 {issue['issue_id']}（candidate）；它已关联当前阶段、最近消息、工具调用和产物，尚未自动认定为已确认缺陷。",
                        project_dir=project_dir,
                        action={"type": "evaluation_issue", "issue_id": issue["issue_id"]},
                    )
                    return {
                        "conversation": self._conversation_payload(project_dir),
                        "workspace": workspace,
                    }
        compact = " ".join(content.split()).casefold().replace(" ", "")
        planner_command = self._handle_planner_chat_command(
            compact, project_dir, workspace
        )
        if planner_command is not None:
            return planner_command
        routed = self._route_chat(
            content,
            workspace,
            attachments=user_message.attachments,
        )
        if routed is None:
            settings = self.store.get_settings()
            model = settings["default_model"]
            if not model:
                reply = (
                    "我还不能可靠地把这句话映射为确定操作。你可以说得更具体一些，"
                    "或在设置中配置对话模型；配置模型后，每次外发仍会先展示精确预览。"
                )
                action = {"type": "configure_model"}
            else:
                try:
                    provider = normalize_provider(settings["default_model_provider"])
                    endpoint = (
                        settings["compatible_endpoint"]
                        if provider == "responses-compatible"
                        else None
                    )
                    self.chat_planner.supersede_active(project_dir)
                    request = self.chat_planner.prepare(
                        user_message_id=user_message.id,
                        user_message=user_message.content,
                        attachments=user_message.attachments,
                        conversation=[
                            item.to_dict()
                            for item in self.conversation.list_messages(project_dir)
                        ],
                        workspace=workspace,
                        tools=AGENT_TOOL_MANIFEST,
                        provider=provider,
                        model=model,
                        endpoint=endpoint,
                    )
                    reply = (
                        "本地规则无法确定这句话的操作含义。我已准备好一次模型理解请求；"
                        "请先核对将发送的对话内容和工作区元数据。"
                    )
                    action = {
                        "type": "planner_approval",
                        "request_id": request.id,
                    }
                except Exception as exc:
                    reply = f"模型理解请求没有准备成功：{exc}"
                    action = {"type": "configure_model"}
        else:
            reply, action, workspace = routed
        self.conversation.append(
            "assistant",
            reply,
            project_dir=project_dir,
            action=action,
        )
        return {
            "conversation": self._conversation_payload(project_dir),
            "workspace": workspace,
        }

    def open_chat_planner(
        self, request_id: str, project_dir: str | None = None
    ) -> dict[str, Any]:
        if project_dir is not None:
            self.open_workspace(project_dir)
        return self.chat_planner.summary(
            self.chat_planner.load(request_id, project_dir)
        )

    def approve_chat_planner(
        self, request_id: str, project_dir: str | None = None
    ) -> dict[str, Any]:
        if project_dir is not None:
            workspace = self.open_workspace(project_dir)
        else:
            workspace = None
        self.chat_planner.approve(request_id, project_dir)
        return {
            "conversation": self._conversation_payload(project_dir),
            "workspace": workspace,
        }

    def cancel_chat_planner(
        self, request_id: str, project_dir: str | None = None
    ) -> dict[str, Any]:
        if project_dir is not None:
            workspace = self.open_workspace(project_dir)
        else:
            workspace = None
        self.chat_planner.cancel(request_id, project_dir)
        return {
            "conversation": self._conversation_payload(project_dir),
            "workspace": workspace,
        }

    def run_chat_planner(
        self, request_id: str, project_dir: str | None = None
    ) -> dict[str, Any]:
        if project_dir is not None:
            workspace = self.open_workspace(project_dir)
        else:
            workspace = None
        pending = self.chat_planner.load(request_id, project_dir)
        try:
            api_key = self._model_api_key(pending.provider)
            request = self.chat_planner.execute(
                request_id,
                project_dir,
                api_key=api_key,
            )
        except Exception as exc:
            current = self.chat_planner.load(request_id, project_dir)
            if current.network_attempted_at is not None:
                self.conversation.mark_network_used(project_dir)
            self.conversation.append(
                "assistant",
                f"模型理解没有完成：{exc}",
                project_dir=project_dir,
            )
            return {
                "conversation": self._conversation_payload(project_dir),
                "workspace": workspace,
            }
        self.conversation.mark_network_used(project_dir)
        plan = request.plan or {}
        tool_call = plan.get("tool_call", {"name": "none"})
        action: dict[str, Any] | None = None
        if (
            workspace is None
            and not plan.get("needs_clarification")
            and plan.get("intent") in {"format", "research", "language"}
        ):
            action = {"type": "start_task", "kind": plan["intent"]}
        elif tool_call.get("name") != "none":
            action = {
                "type": "tool_proposal",
                "request_id": request.id,
                "tool_name": tool_call["name"],
                "arguments": {
                    key: value for key, value in tool_call.items() if key != "name"
                },
            }
        message = (
            plan.get("clarification_question")
            if plan.get("needs_clarification")
            else plan.get("message")
        )
        self.conversation.append(
            "assistant",
            str(message or "模型没有返回可用的说明。"),
            project_dir=project_dir,
            action=action,
        )
        return {
            "conversation": self._conversation_payload(project_dir),
            "workspace": workspace,
        }

    def execute_chat_tool(
        self, request_id: str, project_dir: str | None = None
    ) -> dict[str, Any]:
        pending = self.chat_planner.load(request_id, project_dir)
        pending_tool = (pending.plan or {}).get("tool_call", {}).get("name")
        if project_dir is None and pending_tool != "knowledge.build_guidance":
            raise RuntimeError("A proposed workspace tool requires an active project")
        workspace = self.open_workspace(project_dir) if project_dir is not None else None
        request = self.chat_planner.begin_tool(request_id, project_dir)
        tool_call = (request.plan or {})["tool_call"]
        try:
            if tool_call["name"] == "knowledge.build_guidance":
                packet = self.knowledge.build_guidance(tool_call["query"], limit=8)
                reply = _knowledge_reply(packet)
                action = {"type": "knowledge_guidance", "packet": packet}
            else:
                if project_dir is None or workspace is None:
                    raise RuntimeError("A workspace tool requires an active project")
                workspace, reply = self._execute_planned_tool(
                    tool_call, project_dir, workspace
                )
                action = None
        except Exception as exc:
            self.chat_planner.finish_tool(
                request_id, project_dir, error=str(exc)
            )
            self.conversation.append(
                "assistant",
                f"这个操作没有执行完成：{exc}",
                project_dir=project_dir,
            )
            return {
                "conversation": self._conversation_payload(project_dir),
                "workspace": (
                    self.open_workspace(project_dir)
                    if project_dir is not None
                    else None
                ),
            }
        self.chat_planner.finish_tool(request_id, project_dir)
        self.conversation.append(
            "assistant", reply, project_dir=project_dir, action=action
        )
        return {
            "conversation": self._conversation_payload(project_dir),
            "workspace": workspace,
        }

    def knowledge_status(self) -> dict[str, Any]:
        return self.knowledge.status()

    def knowledge_guide(
        self,
        query: str,
        limit: int = 8,
        category: str | None = None,
        applies_to: str | None = None,
    ) -> dict[str, Any]:
        return self.knowledge.build_guidance(
            query,
            limit=limit,
            category=category,
            applies_to=applies_to,
        )

    def _conversation_payload(self, project_dir: str | None) -> dict[str, Any]:
        payload = self.conversation.payload(project_dir)
        payload["planner_requests"] = [
            self.chat_planner.summary(item)
            for item in self.chat_planner.list_requests(project_dir)
        ]
        evaluation_root = self.evaluation.find_run_root(project_dir)
        payload["evaluation"] = (
            self.evaluation.summary(evaluation_root) if evaluation_root is not None else None
        )
        return payload

    def create_evaluation_run(
        self,
        run_dir: str,
        benchmark_id: str,
        name: str,
        course_task: str,
        repo_root: str,
        model: str | None = None,
        important_configuration: dict[str, Any] | None = None,
        source_files: list[str] | None = None,
    ) -> dict[str, Any]:
        return self.evaluation.create(
            run_dir,
            benchmark_id=benchmark_id,
            name=name,
            course_task=course_task,
            repo_root=repo_root,
            model=model,
            important_configuration=important_configuration,
            source_files=source_files,
        )

    def open_evaluation_run(self, run_dir: str) -> dict[str, Any]:
        return self.evaluation.summary(run_dir)

    def activate_evaluation_run(self, run_dir: str) -> dict[str, Any]:
        return self.evaluation.activate(run_dir)

    def add_evaluation_issue(self, run_dir: str, **values: Any) -> dict[str, Any]:
        return self.evaluation.add_issue(run_dir, **values)

    def update_evaluation_issue(
        self, run_dir: str, issue_id: str, status: str, note: str | None = None
    ) -> dict[str, Any]:
        return self.evaluation.update_issue(run_dir, issue_id, status=status, note=note)

    def add_evaluation_intervention(self, run_dir: str, **values: Any) -> dict[str, Any]:
        return self.evaluation.add_intervention(run_dir, **values)

    def add_evaluation_failure(self, run_dir: str, **values: Any) -> dict[str, Any]:
        return self.evaluation.add_failure(run_dir, **values)

    def add_evaluation_artifact(self, run_dir: str, path: str, kind: str, **values: Any) -> dict[str, Any]:
        return self.evaluation.add_artifact(run_dir, path=path, kind=kind, **values)

    def snapshot_evaluation_stage(
        self,
        run_dir: str,
        stage: str,
        completed: list[str],
        pending: list[str],
        notes: str = "",
    ) -> dict[str, Any]:
        return self.evaluation.stage_snapshot(
            run_dir, stage=stage, completed=completed, pending=pending, notes=notes
        )

    def export_evaluation_report(self, run_dir: str) -> dict[str, Any]:
        path = self.evaluation.export_report(run_dir)
        return {"report_file": str(path), "evaluation": self.evaluation.summary(run_dir)}

    def complete_evaluation_run(self, run_dir: str) -> dict[str, Any]:
        return self.evaluation.complete(run_dir)

    def _handle_planner_chat_command(
        self,
        compact: str,
        project_dir: str | None,
        workspace: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        requests = self.chat_planner.list_requests(project_dir)
        latest_active = next(
            (
                item
                for item in requests
                if item.status in {"pending_approval", "approved"}
            ),
            None,
        )
        if compact in {"继续", "好", "可以", "确认", "下一步"} and latest_active:
            instruction = (
                "批准本次理解"
                if latest_active.status == "pending_approval"
                else "发送并理解"
            )
            self.conversation.append(
                "assistant",
                f"普通的“{compact}”不会授权模型外发。请明确说“{instruction}”。",
                project_dir=project_dir,
            )
            return {
                "conversation": self._conversation_payload(project_dir),
                "workspace": workspace,
            }
        commands = {
            "批准本次理解": "approve",
            "批准模型理解": "approve",
            "发送并理解": "run",
            "执行本次理解": "run",
            "确认执行": "tool",
            "执行这个操作": "tool",
            "取消本次理解": "cancel",
            "取消模型理解": "cancel",
        }
        command = commands.get(compact)
        if command is None:
            return None
        statuses = {
            "approve": {"pending_approval"},
            "run": {"approved"},
            "tool": {"completed", "tool_failed"},
            "cancel": {"pending_approval", "approved"},
        }[command]
        request = next(
            (
                item
                for item in requests
                if item.status in statuses
                and (
                    command != "tool"
                    or (
                        item.plan is not None
                        and item.plan.get("tool_call", {}).get("name") != "none"
                        and (
                            project_dir is not None
                            or item.plan.get("tool_call", {}).get("name")
                            == "knowledge.build_guidance"
                        )
                    )
                )
            ),
            None,
        )
        if request is None:
            self.conversation.append(
                "assistant",
                "当前没有处于对应状态的模型理解请求。",
                project_dir=project_dir,
            )
            return {
                "conversation": self._conversation_payload(project_dir),
                "workspace": workspace,
            }
        if command == "run":
            return self.run_chat_planner(request.id, project_dir)
        if command == "tool":
            return self.execute_chat_tool(request.id, project_dir)
        if command == "approve":
            self.chat_planner.approve(request.id, project_dir)
            reply = "本次模型理解已批准，但尚未发送。请说“发送并理解”继续。"
        else:
            self.chat_planner.cancel(request.id, project_dir)
            reply = "本次模型理解请求已取消，没有发送任何内容。"
        self.conversation.append("assistant", reply, project_dir=project_dir)
        return {
            "conversation": self._conversation_payload(project_dir),
            "workspace": workspace,
        }

    def _route_chat(
        self,
        content: str,
        workspace: dict[str, Any] | None,
        *,
        attachments: list[str] | None = None,
    ) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None] | None:
        cleaned = " ".join(content.split())
        compact = cleaned.casefold().replace(" ", "")
        knowledge_prefixes = ("用学术知识库分析", "导师式分析", "科研导师建议")
        knowledge_prefix = next(
            (prefix for prefix in knowledge_prefixes if compact.startswith(prefix)),
            None,
        )
        if knowledge_prefix is not None:
            query = cleaned[len(knowledge_prefix) :].lstrip("：:,， ")
            if not query:
                return (
                    "请在命令后写明要分析的研究问题，例如：导师式分析 我的观察性结果能否写成因果结论？",
                    None,
                    workspace,
                )
            packet = self.knowledge.build_guidance(query, limit=8)
            return (
                _knowledge_reply(packet),
                {"type": "knowledge_guidance", "packet": packet},
                workspace,
            )
        if workspace is None:
            pending_kinds = self._pending_home_task_kinds()
            intent = _task_choice_intent(compact, pending_kinds)
            if intent is None:
                intent = _home_chat_intent(compact, attachments or [])
            if intent is None:
                clarification_kinds = _attachment_task_choices(attachments or [])
                if not clarification_kinds:
                    clarification_kinds = pending_kinds
                if clarification_kinds:
                    labels = {
                        "format": "格式处理",
                        "research": "文献研究",
                        "language": "语言检查",
                    }
                    choices = "、".join(labels[item] for item in clarification_kinds)
                    return (
                        f"我看到了本地附件，但还不能确定你要做哪类任务。请直接告诉我是{choices}。",
                        {"type": "choose_task", "kinds": clarification_kinds},
                        None,
                    )
                return None
            labels = {
                "format": "格式处理",
                "research": "文献研究",
                "language": "语言检查",
            }
            return (
                f"我理解为要开始{labels[intent]}任务。下一步选择本地材料和输出目录；"
                "涉及联网或论文片段外发时，我会在执行前单独向你确认。",
                {"type": "start_task", "kind": intent},
                None,
            )

        project_dir = workspace["session"]["project_dir"]
        kind = workspace["kind"]
        state = workspace["session"]["state"]
        try:
            if kind == "format":
                pending_question = next(
                    (
                        item
                        for item in workspace["session"].get("questions", [])
                        if item.get("required", True) and item.get("answer") is None
                    ),
                    None,
                )
                if pending_question is not None:
                    answer = _parse_format_chat_answer(cleaned, pending_question)
                    if answer is None:
                        return (
                            "我还不能唯一确定你的回答。当前问题："
                            f"{pending_question['prompt']}"
                            f"{_format_question_instruction(pending_question)}",
                            None,
                            workspace,
                        )
                    try:
                        updated = self.answer_format_question(
                            project_dir,
                            pending_question["id"],
                            answer,
                        )
                    except (TypeError, ValueError) as exc:
                        return (
                            f"这个回答还不能用于当前问题：{exc}。"
                            f"{_format_question_instruction(pending_question)}",
                            None,
                            workspace,
                        )
                    next_question = next(
                        (
                            item
                            for item in updated["session"].get("questions", [])
                            if item.get("required", True) and item.get("answer") is None
                        ),
                        None,
                    )
                    recorded = _format_answer_label(answer, pending_question)
                    if next_question is not None:
                        reply = (
                            f"已记录“{recorded}”。下一项：{next_question['prompt']}"
                            f"{_format_question_instruction(next_question)}"
                        )
                    else:
                        reply = (
                            f"已记录“{recorded}”。所有必要格式问题都已确认；"
                            "你可以说“执行下一阶段”。"
                        )
                    return reply, None, updated
                if compact in {
                    "执行下一阶段",
                    "继续下一阶段",
                    "开始下一阶段",
                    "处理下一阶段",
                    "继续处理下一阶段",
                }:
                    updated = self.run_format_stage(project_dir)
                    return "下一阶段已经执行，结果已停在复核点。", None, updated
                if compact in {
                    "接受阶段",
                    "接受这个阶段",
                    "确认阶段",
                    "阶段通过",
                    "本阶段通过",
                    "确认通过",
                    "这个阶段没问题",
                    "这阶段没问题",
                }:
                    updated = self.review_format_stage(project_dir, True)
                    return "这一阶段已接受，我会以该中间稿继续。", None, updated
                rejection = _format_stage_rejection(cleaned, compact)
                if rejection is not None:
                    note = rejection or None
                    updated = self.review_format_stage(project_dir, False, note=note)
                    return "这一阶段已退回，输入稿和备注都已保留。", None, updated
                if state == "final_review" and compact in {
                    "接受最终稿",
                    "最终稿通过",
                    "确认最终稿",
                    "最终格式没问题",
                }:
                    updated = self.review_format_delivery(project_dir, True)
                    return "最终稿的视觉验收已记录，项目现在才正式完成。", None, updated
                if state == "final_review" and any(
                    compact.startswith(prefix)
                    for prefix in ("退回最终稿", "最终稿不通过", "最终格式有问题")
                ):
                    note = cleaned.split("：", 1)[1].strip() if "：" in cleaned else ""
                    updated = self.review_format_delivery(project_dir, False, note=note or None)
                    return "最终稿已退回，项目保持为需要处理状态。", None, updated
                if (
                    "pdf" in compact
                    and any(word in compact for word in ("重新导出", "重试", "再导出一次"))
                ):
                    provider = (
                        "wps"
                        if "wps" in compact
                        else "word"
                        if "word" in compact
                        else None
                    )
                    updated = self.retry_format_pdf(project_dir, provider=provider)
                    return "PDF 导出已重新执行并写回原会话。", None, updated
                if compact in {"继续", "下一步", "怎么办"}:
                    guidance = {
                        "awaiting_input": "当前还有格式问题需要确认。请直接告诉我你的选择。",
                        "stage_review": "当前中间稿等待复核。你可以说“接受阶段”，或“退回阶段：备注”。",
                        "final_review": "最终 DOCX 已生成但尚未完成视觉验收。请在 Word/WPS 或 PDF 中查看后，说“接受最终稿”或“退回最终稿：备注”。",
                    }.get(state, "请明确说“执行下一阶段”，我会生成中间稿并停下等待复核。")
                    return guidance, None, workspace
                return None

            if kind == "research":
                local_attachments = attachments or []
                ris_attachments = [
                    item for item in local_attachments if Path(item).suffix.casefold() == ".ris"
                ]
                reading_attachments = [
                    item
                    for item in local_attachments
                    if Path(item).suffix.casefold() in {".pdf", ".docx", ".epub"}
                ]
                unsupported_attachments = [
                    item
                    for item in local_attachments
                    if item not in ris_attachments and item not in reading_attachments
                ]
                import_requested = any(
                    word in compact
                    for word in (
                        "导入",
                        "加入",
                        "添加",
                        "收录",
                        "放入阅读库",
                        "加入阅读库",
                        "作为本地全文",
                    )
                )
                if local_attachments and import_requested:
                    if unsupported_attachments:
                        return (
                            f"这条消息包含 {len(unsupported_attachments)} 个不能导入研究工作区的附件。"
                            "请只保留 RIS、PDF、DOCX 或 EPUB 后重新发送；本次没有导入任何文件。",
                            None,
                            workspace,
                        )
                    if not ris_attachments and not reading_attachments:
                        return (
                            "研究工作区只能从对话导入 RIS，或把 PDF/DOCX/EPUB 加入本地全文库。",
                            None,
                            workspace,
                        )
                    updated = workspace
                    for source in ris_attachments:
                        updated = self.import_research_ris(
                            project_dir,
                            source,
                            source_label="chat-ris",
                        )
                    for source in reading_attachments:
                        self.add_reading_document(project_dir, source)
                    if reading_attachments:
                        updated = self.open_research_project(project_dir)
                    parts = []
                    if ris_attachments:
                        parts.append(f"{len(ris_attachments)} 个 RIS")
                    if reading_attachments:
                        parts.append(f"{len(reading_attachments)} 份本地全文")
                    return (
                        f"已在本地导入{'和'.join(parts)}；没有联网，也没有把附件发送给模型。",
                        None,
                        updated,
                    )
                if local_attachments and not import_requested:
                    return (
                        "我看到了本地附件，但尚未导入。你可以明确说“导入这些 RIS”，"
                        "或“把这些 PDF/DOCX/EPUB 加入本地全文库”。",
                        None,
                        workspace,
                    )
                if compact in {
                    "批准本次查询",
                    "我批准本次查询",
                    "同意本次查询",
                    "确认批准本次查询",
                }:
                    updated = self.approve_research_query(project_dir)
                    return "查询配置已获得一次授权；尚未联网。要真正检索，请明确说“执行已批准检索”。", None, updated
                if compact in {
                    "执行已批准检索",
                    "开始执行已批准检索",
                    "开始已批准检索",
                    "执行这次已批准检索",
                }:
                    updated = self.run_research_query(project_dir)
                    return "已执行获批的公开元数据检索，结果已写入本地项目。", None, updated
                evidence_prefixes = (
                    "检索证据:",
                    "检索证据：",
                    "在本地全文中检索:",
                    "在本地全文中检索：",
                    "查找本地证据:",
                    "查找本地证据：",
                )
                if any(compact.startswith(prefix) for prefix in evidence_prefixes):
                    query = cleaned.split(":" if ":" in cleaned else "：", 1)[1].strip()
                    if not query:
                        return "请在冒号后写出要检索的具体问题。", None, workspace
                    result = self.search_research_evidence(project_dir, query)
                    count = result["search"]["candidate_count"]
                    updated = self.open_research_project(project_dir)
                    return f"本地全文证据检索完成，共找到 {count} 个候选片段；没有联网。", None, updated
                if state == "pending_approval" and compact in {
                    "继续",
                    "好",
                    "可以",
                    "确认",
                    "执行",
                    "下一步",
                }:
                    return "查询尚未授权。若预览无误，请明确说“批准本次查询”；普通的“继续”不会授权。", None, workspace
                if state == "approved" and compact in {
                    "继续",
                    "好",
                    "可以",
                    "确认",
                    "执行",
                    "下一步",
                }:
                    return "查询已授权但尚未联网。若要执行，请明确说“执行已批准检索”。", None, workspace
                if compact in {"继续", "下一步", "怎么办"}:
                    return "可以继续导入本地全文、说“检索证据：你的问题”，或在证据卡中准备综述。", None, workspace
                return None

            if kind == "language":
                pending_candidates = [
                    item
                    for item in workspace["session"].get("candidates", [])
                    if item.get("decision") is None
                ]
                decision = _parse_language_chat_decision(cleaned, compact)
                if decision is not None:
                    if not pending_candidates:
                        return "当前没有尚未决定的语言候选。", None, workspace
                    candidate = pending_candidates[0]
                    selected, note = decision
                    if selected == "accepted" and not candidate.get("autofix", False):
                        return (
                            "当前候选跨越多个 Word run，不能安全自动写入。"
                            "请说“当前项人工处理”，或在候选卡中选择人工处理。",
                            None,
                            workspace,
                        )
                    updated = self.decide_language_candidate(
                        project_dir,
                        candidate["id"],
                        selected,
                        note=note,
                    )
                    remaining = len(
                        [
                            item
                            for item in updated["session"].get("candidates", [])
                            if item.get("decision") is None
                        ]
                    )
                    labels = {
                        "accepted": "接受",
                        "rejected": "忽略",
                        "manual": "人工处理",
                    }
                    if remaining:
                        reply = f"当前候选已标记为“{labels[selected]}”，还有 {remaining} 项待决定。"
                    else:
                        reply = (
                            f"当前候选已标记为“{labels[selected]}”。全部候选都已决定；"
                            "可以说“生成语言检查稿”。"
                        )
                    return reply, None, updated
                if compact in {
                    "生成语言检查稿",
                    "生成检查稿",
                    "生成语言新稿",
                    "应用已接受修改",
                }:
                    if pending_candidates:
                        return f"还有 {len(pending_candidates)} 项候选未决定，暂时不能生成新稿。", None, workspace
                    updated = self.apply_language_review(project_dir)
                    return "新的语言检查稿与审计已经生成，原文没有被覆盖。", None, updated
                if compact in {"继续", "下一步", "怎么办"}:
                    return "请先逐项接受、忽略或标记人工处理；全部决定后可说“生成语言检查稿”。", None, workspace
                return None
        except Exception as exc:
            return f"这次操作没有执行：{exc}", None, workspace
        return None

    def _pending_home_task_kinds(self) -> list[str]:
        messages = self.conversation.list_messages(None)
        for message in reversed(messages[:-1]):
            if message.role != "assistant":
                continue
            action = message.action or {}
            if action.get("type") != "choose_task":
                return []
            kinds = action.get("kinds", [])
            if not isinstance(kinds, list):
                return []
            return [
                item
                for item in kinds
                if item in {"format", "research", "language"}
            ]
        return []

    def _execute_planned_tool(
        self,
        tool_call: dict[str, Any],
        project_dir: str,
        workspace: dict[str, Any],
    ) -> tuple[dict[str, Any], str]:
        name = tool_call["name"]
        expected_kind = name.split(".", 1)[0]
        if workspace["kind"] != expected_kind:
            raise RuntimeError("工具与当前工作区类型不匹配")
        if name == "format.answer_question":
            updated = self.answer_format_question(
                project_dir,
                tool_call["question_id"],
                tool_call["answer"],
            )
            return updated, "格式问题的回答已记录，模板预览和待确认状态已更新。"
        if name == "format.next_stage":
            return self.run_format_stage(project_dir), "下一阶段已经执行，结果已停在复核点。"
        if name == "format.review_stage":
            accepted = bool(tool_call["accepted"])
            updated = self.review_format_stage(
                project_dir,
                accepted,
                note=tool_call["note"] or None,
            )
            return updated, "这一阶段已接受。" if accepted else "这一阶段已退回，备注已经保留。"
        if name == "format.review_final":
            accepted = bool(tool_call["accepted"])
            updated = self.review_format_delivery(
                project_dir,
                accepted,
                note=tool_call["note"] or None,
            )
            return updated, "最终稿已接受。" if accepted else "最终稿已退回，备注已经保留。"
        if name == "format.retry_pdf":
            return self.retry_format_pdf(project_dir), "PDF 已重新导出并写回原会话。"
        if name == "research.approve_query":
            return self.approve_research_query(project_dir), "查询配置已获得一次授权，但尚未联网。"
        if name == "research.run_approved_query":
            return self.run_research_query(project_dir), "已执行获批的公开元数据检索。"
        if name == "research.search_local_evidence":
            result = self.search_research_evidence(project_dir, tool_call["query"])
            updated = self.open_research_project(project_dir)
            count = result["search"]["candidate_count"]
            return updated, f"本地证据检索完成，共找到 {count} 个候选片段；没有联网。"
        if name == "language.apply_review":
            return self.apply_language_review(project_dir), "新的语言检查稿与审计已经生成。"
        raise RuntimeError(f"不支持的 Agent 工具：{name}")

    def _model_api_key(self, provider: str) -> str | None:
        return self.credentials.get(resolve_credential_environment(provider))

    def list_workspaces(self) -> list[dict[str, Any]]:
        return [item.to_dict() for item in self.store.list_records()]

    def forget_workspace(self, project_dir: str) -> dict[str, Any]:
        self.store.forget(project_dir)
        return {"forgotten": str(Path(project_dir).expanduser().resolve())}

    def open_workspace(self, project_dir: str) -> dict[str, Any]:
        project = Path(project_dir).expanduser().resolve()
        markers = {
            "format": project / "session.json",
            "research": project / "research-session.json",
            "language": project / "language-session.json",
        }
        matches = [kind for kind, path in markers.items() if path.is_file()]
        if len(matches) != 1:
            raise RuntimeError("Project must contain exactly one supported session file")
        if matches[0] == "format":
            return self.open_format_project(str(project))
        if matches[0] == "research":
            return self.open_research_project(str(project))
        return self.open_language_project(str(project))

    def create_format_project(
        self,
        document: str,
        project_dir: str,
        source_kind: str,
        source_path: str,
        requirements_path: str | None = None,
        export_pdf: bool = True,
        pdf_provider: str | None = None,
    ) -> dict[str, Any]:
        settings = self.store.get_settings()
        session = self.format.create_project(
            document,
            project_dir,
            source_kind=source_kind,
            source_path=source_path,
            requirements_path=requirements_path,
            export_pdf=export_pdf,
            pdf_provider=pdf_provider or settings["pdf_provider"],
            memory_dir=settings["memory_dir"],
        )
        return self._format_payload(session)

    def open_format_project(self, project_dir: str) -> dict[str, Any]:
        return self._format_payload(self.format.load_project(project_dir))

    def answer_format_question(
        self, project_dir: str, question_id: str, value: str | bool
    ) -> dict[str, Any]:
        if isinstance(value, bool):
            session = self.format.answer_question(project_dir, question_id, value)
        else:
            session = self.format.answer_value(project_dir, question_id, str(value))
        return self._format_payload(session)

    def run_format_stage(self, project_dir: str) -> dict[str, Any]:
        return self._format_payload(self.format.run_next_stage(project_dir))

    def review_format_stage(
        self, project_dir: str, accepted: bool, note: str | None = None
    ) -> dict[str, Any]:
        return self._format_payload(
            self.format.review_stage(project_dir, accepted, note=note)
        )

    def retry_format_pdf(
        self, project_dir: str, provider: str | None = None
    ) -> dict[str, Any]:
        return self._format_payload(
            self.format.retry_pdf_export(project_dir, provider=provider)
        )

    def review_format_delivery(
        self, project_dir: str, accepted: bool, note: str | None = None
    ) -> dict[str, Any]:
        return self._format_payload(
            self.format.review_final_delivery(
                project_dir, accepted, note=note
            )
        )

    def create_research_project(
        self,
        idea: str,
        project_dir: str,
        providers: list[str] | None = None,
        limit: int = 20,
        queries: list[str] | None = None,
    ) -> dict[str, Any]:
        session = self.research.prepare(
            idea,
            project_dir,
            providers=providers or list(DEFAULT_RESEARCH_PROVIDERS),
            limit=limit,
            queries=queries,
        )
        return self._research_payload(session)

    def open_research_project(self, project_dir: str) -> dict[str, Any]:
        return self._research_payload(self.research.load(project_dir))

    def approve_research_query(self, project_dir: str) -> dict[str, Any]:
        return self._research_payload(self.research.approve(project_dir))

    def run_research_query(self, project_dir: str) -> dict[str, Any]:
        return self._research_payload(
            self.research.execute(
                project_dir,
                environment=self.credentials.environment(),
            )
        )

    def import_research_ris(
        self, project_dir: str, source_file: str, source_label: str = "local-ris"
    ) -> dict[str, Any]:
        return self._research_payload(
            self.research.import_ris(
                project_dir, source_file, source_label=source_label
            )
        )

    def add_reading_document(
        self,
        project_dir: str,
        source_file: str,
        title: str | None = None,
        work_id: str | None = None,
    ) -> dict[str, Any]:
        document = self.reading.add_document(
            project_dir, source_file, title=title, work_id=work_id
        )
        self._research_payload(self.research.load(project_dir))
        return {
            "document": document.to_dict(),
            "documents": [
                item.to_dict() for item in self.reading.list_documents(project_dir)
            ],
        }

    def search_research_evidence(
        self, project_dir: str, query: str, limit: int = 12
    ) -> dict[str, Any]:
        result = self.reading.search_evidence(project_dir, query, limit=limit)
        evidence, _path = self.reading.load_evidence_search(project_dir, result.id)
        return {"search": result.to_dict(), "evidence": evidence}

    def list_research_evidence(self, project_dir: str) -> list[dict[str, Any]]:
        return [
            item.to_dict()
            for item in self.reading.list_evidence_searches(project_dir)
        ]

    def open_research_evidence(
        self, project_dir: str, evidence_search_id: str
    ) -> dict[str, Any]:
        evidence, path = self.reading.load_evidence_search(
            project_dir, evidence_search_id
        )
        request_dir = path.parent
        return {
            "search": {
                "id": evidence["id"],
                "query": evidence["query"],
                "project_dir": str(Path(project_dir).expanduser().resolve()),
                "candidates_file": str(path),
                "report_file": str(request_dir / "report.md"),
                "candidate_count": evidence["candidate_count"],
                "document_count": evidence["document_count"],
                "created_at": evidence["created_at"],
            },
            "evidence": evidence,
        }

    def prepare_synthesis(
        self,
        project_dir: str,
        evidence_search_id: str,
        provider: str,
        model: str,
        endpoint: str | None = None,
        max_evidence: int = 8,
    ) -> dict[str, Any]:
        request = self.synthesis.prepare(
            project_dir,
            evidence_search_id,
            provider=normalize_provider(provider),
            model=model,
            endpoint=endpoint,
            max_evidence=max_evidence,
        )
        return self.synthesis.summary(request)

    def open_synthesis(self, project_dir: str, request_id: str) -> dict[str, Any]:
        return self.synthesis.summary(self.synthesis.load(project_dir, request_id))

    def list_syntheses(self, project_dir: str) -> list[dict[str, Any]]:
        return [
            self.synthesis.summary(item)
            for item in self.synthesis.list_requests(project_dir)
        ]

    def approve_synthesis(self, project_dir: str, request_id: str) -> dict[str, Any]:
        return self.synthesis.summary(self.synthesis.approve(project_dir, request_id))

    def run_synthesis(
        self,
        project_dir: str,
        request_id: str,
        api_key_env: str | None = None,
    ) -> dict[str, Any]:
        request = self.synthesis.load(project_dir, request_id)
        return self.synthesis.summary(
            self.synthesis.execute(
                project_dir,
                request_id,
                api_key_env=api_key_env,
                api_key=self._model_api_key(request.provider),
            )
        )

    def review_synthesis(
        self,
        project_dir: str,
        request_id: str,
        accepted: bool,
        note: str | None = None,
    ) -> dict[str, Any]:
        return self.synthesis.summary(
            self.synthesis.review(
                project_dir, request_id, accepted=accepted, note=note
            )
        )

    def create_language_project(
        self,
        document: str,
        project_dir: str,
        glossary: str | None = None,
    ) -> dict[str, Any]:
        session = self.language.prepare(document, project_dir, glossary_path=glossary)
        return self._language_payload(session)

    def open_language_project(self, project_dir: str) -> dict[str, Any]:
        return self._language_payload(self.language.load(project_dir))

    def decide_language_candidate(
        self,
        project_dir: str,
        candidate_id: str,
        decision: str,
        note: str | None = None,
    ) -> dict[str, Any]:
        return self._language_payload(
            self.language.decide(
                project_dir, candidate_id, decision, note=note
            )
        )

    def apply_language_review(self, project_dir: str) -> dict[str, Any]:
        return self._language_payload(self.language.apply(project_dir))

    def list_language_paragraphs(self, project_dir: str) -> dict[str, Any]:
        return {"paragraphs": self.language.list_paragraphs(project_dir)}

    def prepare_language_model(
        self,
        project_dir: str,
        paragraph_keys: list[str],
        provider: str,
        model: str,
        endpoint: str | None = None,
    ) -> dict[str, Any]:
        request = self.language_model.prepare(
            project_dir,
            paragraph_keys,
            provider=normalize_provider(provider),
            model=model,
            endpoint=endpoint,
        )
        return self.language_model.summary(request)

    def open_language_model(
        self, project_dir: str, request_id: str
    ) -> dict[str, Any]:
        return self.language_model.summary(
            self.language_model.load(project_dir, request_id)
        )

    def list_language_models(self, project_dir: str) -> list[dict[str, Any]]:
        return [
            self.language_model.summary(item)
            for item in self.language_model.list_requests(project_dir)
        ]

    def approve_language_model(
        self, project_dir: str, request_id: str
    ) -> dict[str, Any]:
        return self.language_model.summary(
            self.language_model.approve(project_dir, request_id)
        )

    def run_language_model(
        self,
        project_dir: str,
        request_id: str,
        api_key_env: str | None = None,
    ) -> dict[str, Any]:
        request = self.language_model.load(project_dir, request_id)
        return self.language_model.summary(
            self.language_model.execute(
                project_dir,
                request_id,
                api_key_env=api_key_env,
                api_key=self._model_api_key(request.provider),
            )
        )

    def import_language_model(
        self, project_dir: str, request_id: str
    ) -> dict[str, Any]:
        request = self.language_model.import_suggestions(project_dir, request_id)
        return {
            "request": self.language_model.summary(request),
            "language": self._language_payload(self.language.load(project_dir)),
        }

    def _format_payload(self, session: Any) -> dict[str, Any]:
        snapshot = self.format.snapshot(session)
        title = Path(session.original_document).stem
        self._remember("format", session.project_dir, title, session.state, session.id)
        return {"kind": "format", "session": session.to_dict(), "snapshot": asdict(snapshot)}

    def _research_payload(self, session: Any) -> dict[str, Any]:
        self._remember("research", session.project_dir, session.idea, session.state, session.id)
        documents = [
            item.to_dict() for item in self.reading.list_documents(session.project_dir)
        ]
        return {
            "kind": "research",
            "session": session.to_dict(),
            "summary": self.research.summary(session),
            "documents": documents,
            "results": [
                item.to_dict() for item in self.research.list_results(session.project_dir)
            ],
            "evidence_searches": self.list_research_evidence(session.project_dir),
            "synthesis_requests": self.list_syntheses(session.project_dir),
        }

    def _language_payload(self, session: Any) -> dict[str, Any]:
        title = Path(session.source_document).stem
        self._remember("language", session.project_dir, title, session.state, session.id)
        return {
            "kind": "language",
            "session": session.to_dict(),
            "summary": self.language.summary(session),
            "model_requests": self.list_language_models(session.project_dir),
        }

    def _remember(
        self,
        kind: str,
        project_dir: str,
        title: str,
        state: str,
        session_id: str,
    ) -> None:
        self.store.remember(
            WorkspaceRecord(
                kind=kind,
                project_dir=str(Path(project_dir).resolve()),
                title=" ".join(title.split())[:300] or kind,
                state=state,
                session_id=session_id,
                updated_at=utc_now(),
            )
        )


def default_workspace_data_root() -> Path:
    if getattr(sys, "frozen", False):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data).expanduser().resolve() / "T-T Agent" / "workspace"
        return Path.home().resolve() / "AppData" / "Local" / "T-T Agent" / "workspace"
    return Path(__file__).resolve().parents[1] / "local-data" / "workspace"


def _default_settings(memory_dir: str | Path) -> dict[str, Any]:
    return {
        "theme": "system",
        "editor": "auto",
        "pdf_provider": "auto",
        "memory_dir": str(Path(memory_dir).expanduser().resolve()),
        "default_model_provider": "openai",
        "default_model": "",
        "compatible_endpoint": "",
    }


def _validate_settings(values: dict[str, Any]) -> dict[str, Any]:
    settings = dict(values)
    if settings["theme"] not in {"system", "light", "dark"}:
        raise ValueError("theme must be system, light, or dark")
    if settings["editor"] not in {"auto", "word", "wps"}:
        raise ValueError("editor must be auto, word, or wps")
    if settings["pdf_provider"] not in {"auto", "word", "wps"}:
        raise ValueError("pdf_provider must be auto, word, or wps")
    settings["default_model_provider"] = normalize_provider(
        settings["default_model_provider"]
    )
    for key in ("memory_dir", "default_model", "compatible_endpoint"):
        if not isinstance(settings[key], str):
            raise TypeError(f"{key} must be a string")
    settings["memory_dir"] = str(Path(settings["memory_dir"]).expanduser().resolve())
    settings["default_model"] = " ".join(settings["default_model"].split())
    settings["compatible_endpoint"] = settings["compatible_endpoint"].strip()
    return settings


def _home_chat_intent(compact: str, attachments: list[str] | None = None) -> str | None:
    research_subject = any(
        word in compact
        for word in ("论文", "文献", "研究现状", "前人成果", "选题", "综述")
    )
    research_action = any(
        word in compact
        for word in ("检索", "查论文", "查文献", "找论文", "找文献", "调研", "做综述", "生成综述", "总结前人")
    )
    if research_subject and research_action:
        return "research"
    language_subject = any(
        word in compact
        for word in ("错字", "病句", "语言", "术语", "语法", "表达", "润色", "校对")
    )
    language_action = any(
        word in compact
        for word in ("检查", "查错字", "纠正", "修改", "改正", "润色", "校对", "审阅", "看看")
    )
    if language_subject and language_action:
        return "language"
    format_subject = any(
        word in compact for word in ("格式", "排版", "期刊模板", "学校模板")
    )
    format_action = any(
        word in compact
        for word in ("修改", "调整", "改格式", "格式化", "排版", "套用", "按模板", "处理格式")
    )
    request_action = any(
        word in compact
        for word in ("帮我", "请给我", "替我", "我要", "我想", "需要", "开始", "创建", "新建")
    )
    if format_subject and (format_action or request_action):
        return "format"
    suffixes = [Path(item).suffix.casefold() for item in attachments or []]
    vague_action = any(
        word in compact
        for word in ("帮我", "请", "处理", "修改", "改一下", "检查", "导入", "开始", "按", "根据")
    )
    if ".ris" in suffixes and vague_action:
        return "research"
    docx_count = suffixes.count(".docx")
    has_format_spec = any(item in {".txt", ".md", ".json"} for item in suffixes)
    if vague_action and (docx_count >= 2 or (docx_count >= 1 and has_format_spec)):
        return "format"
    return None


def _attachment_task_choices(attachments: list[str]) -> list[str]:
    suffixes = {Path(item).suffix.casefold() for item in attachments}
    if ".ris" in suffixes:
        return ["research"]
    if ".docx" in suffixes:
        return ["format", "language"]
    if ".pdf" in suffixes:
        return ["research", "format"]
    if ".epub" in suffixes:
        return ["research"]
    if suffixes.intersection({".txt", ".md", ".json"}):
        return ["format"]
    return []


def _task_choice_intent(compact: str, kinds: list[str]) -> str | None:
    if not kinds:
        return None
    aliases = {
        "格式": "format",
        "格式处理": "format",
        "排版": "format",
        "改格式": "format",
        "文献": "research",
        "文献研究": "research",
        "研究": "research",
        "查文献": "research",
        "语言": "language",
        "语言检查": "language",
        "错字病句": "language",
        "校对": "language",
    }
    selected = aliases.get(compact)
    if selected in kinds:
        return selected
    ordinal = {"第一个": 0, "第一项": 0, "第二个": 1, "第二项": 1, "第三个": 2, "第三项": 2}
    index = ordinal.get(compact)
    if index is not None and index < len(kinds):
        return kinds[index]
    return None


def _parse_format_chat_answer(content: str, question: dict[str, Any]) -> str | bool | None:
    compact = re.sub(r"[\s，。！？,.!?：:]", "", content).casefold()
    kind = question.get("kind", "confirmation")
    if kind == "confirmation":
        negative = {
            "否",
            "不是",
            "不允许",
            "不允许修改",
            "不同意",
            "拒绝",
            "不要",
            "不要修改",
            "不可以",
            "不确认",
        }
        affirmative = {
            "是",
            "是的",
            "确认",
            "确认允许",
            "允许",
            "允许修改",
            "同意",
            "可以",
            "可以修改",
            "我允许",
            "我同意",
        }
        if compact in negative:
            return False
        if compact in affirmative:
            return True
        return None

    if kind == "choice":
        candidate = compact
        for prefix in ("我的选择是", "我选择", "我选", "选择", "采用", "使用", "按", "选"):
            if candidate.startswith(prefix):
                candidate = candidate[len(prefix) :]
                break
        options = question.get("options", [])
        matches: list[str] = []
        for option in options:
            labels = {
                re.sub(r"[\s，。！？,.!?：:]", "", str(option.get("label", ""))).casefold(),
                re.sub(r"[\s，。！？,.!?：:]", "", str(option.get("value", ""))).casefold(),
            }
            if candidate in labels or any(label and label in compact for label in labels):
                matches.append(str(option.get("label", option.get("value", ""))))
        if len(set(matches)) == 1:
            return matches[0]
        ordinal = {
            "第一个": 0,
            "第一项": 0,
            "第二个": 1,
            "第二项": 1,
            "第三个": 2,
            "第三项": 2,
        }.get(candidate)
        if ordinal is not None and ordinal < len(options):
            option = options[ordinal]
            return str(option.get("label", option.get("value", "")))
        return None

    if kind == "number":
        numbers = re.findall(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])", content)
        if len(numbers) != 1:
            return None
        return f"{numbers[0]}{question.get('unit') or ''}"
    return None


def _format_question_instruction(question: dict[str, Any]) -> str:
    kind = question.get("kind", "confirmation")
    if kind == "confirmation":
        return " 请明确回答“允许”或“不允许”。"
    if kind == "choice":
        labels = "、".join(str(item.get("label", item.get("value", ""))) for item in question.get("options", []))
        return f" 可选值：{labels}。"
    if kind == "number":
        minimum = question.get("min_value")
        maximum = question.get("max_value")
        if minimum is not None and maximum is not None:
            range_text = f"{minimum:g} 至 {maximum:g}"
        else:
            range_text = "规范要求范围内"
        integer = "整数" if question.get("integer_only") else "数值"
        unit = question.get("unit") or ""
        step = question.get("step_value")
        step_text = f"，步长 {step:g}" if step is not None else ""
        return f" 请回复{range_text}的{integer}{unit}{step_text}。"
    return ""


def _format_answer_label(answer: str | bool, question: dict[str, Any]) -> str:
    if isinstance(answer, bool):
        return "允许" if answer else "不允许"
    return str(answer)


def _format_stage_rejection(cleaned: str, compact: str) -> str | None:
    prefixes = (
        "退回阶段",
        "退回这个阶段",
        "本阶段不通过",
        "这个阶段不通过",
        "这阶段不通过",
    )
    matched = next((item for item in prefixes if compact.startswith(item)), None)
    if matched is None:
        return None
    normalized_cleaned = cleaned.replace("，", ",", 1)
    for marker in ("：", ":", ","):
        if marker in normalized_cleaned:
            return normalized_cleaned.split(marker, 1)[1].strip()
    return ""


def _parse_language_chat_decision(
    cleaned: str, compact: str
) -> tuple[str, str | None] | None:
    commands = {
        "accepted": (
            "接受当前项",
            "接受这项",
            "接受第一项",
            "应用当前修改",
        ),
        "rejected": (
            "忽略当前项",
            "忽略这项",
            "忽略第一项",
            "拒绝当前项",
            "不采用当前修改",
        ),
        "manual": (
            "当前项人工处理",
            "这项人工处理",
            "第一项人工处理",
            "标记当前项人工处理",
        ),
    }
    selected = next(
        (
            (decision, command)
            for decision, variants in commands.items()
            for command in variants
            if compact.startswith(command)
        ),
        None,
    )
    if selected is None:
        return None
    decision, _command = selected
    note = None
    for marker in ("：", ":", "，", ","):
        if marker in cleaned:
            note = cleaned.split(marker, 1)[1].strip() or None
            break
    return decision, note


def _knowledge_reply(packet: dict[str, Any]) -> str:
    cards = packet.get("cards", [])
    if not cards:
        return "本地学术知识库没有找到足够匹配的指导卡；请补充研究范式、对象和当前阶段。"
    primary = cards[:3]
    guidance = "\n".join(
        f"{index}. {item['guidance']}" for index, item in enumerate(primary, 1)
    )
    questions = packet.get("mentor_questions", [])[:3]
    question_text = "\n".join(f"- {item}" for item in questions)
    source_ids = ", ".join(item["source_id"] for item in packet.get("sources", []))
    return (
        f"基于本地学术导师知识快照，当前最重要的判断是：\n{guidance}\n"
        f"下一步先回答：\n{question_text}\n"
        f"来源：{source_ids}。\n"
        "边界：这是通用科研判断支持，不替代专项领域导师、统计咨询或伦理审查。"
    )
