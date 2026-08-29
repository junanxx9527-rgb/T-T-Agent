from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .agent import AcademicFormatAgent
from .agent_models import AgentSession
from .editor_bridge import ActiveDocument, get_active_document, open_document_in_editor
from .memory import LocalRuleMemory
from .rules import load_rule_pack
from .template_catalog import TemplateCatalog


SOURCE_EXTENSIONS = {
    "requirements": {".txt", ".md", ".docx", ".pdf"},
    "reference": {".docx"},
    "rules": {".json"},
    "template": set(),
    "memory": set(),
}

STATE_LABELS = {
    "awaiting_input": "等待确认",
    "ready": "可以执行",
    "running": "正在处理",
    "stage_review": "等待阶段复核",
    "final_review": "等待最终视觉验收",
    "completed": "处理完成",
    "completed_with_pending_items": "完成，仍有待处理项",
    "completed_with_warnings": "完成，存在警告",
    "needs_attention": "需要人工检查",
    "cancelled": "已取消",
}


@dataclass(frozen=True, slots=True)
class DesktopSnapshot:
    project_dir: str
    state: str
    state_label: str
    original_document: str
    pending_question_count: int
    initial_issue_count: int
    completed_stage_count: int
    stage_count: int
    final_document: str | None
    final_pdf: str | None
    final_report: str | None
    template_preview: str | None
    final_review_status: str
    final_acceptance_report: str | None


class DesktopController:
    """Validated desktop-facing adapter over the persistent format Agent."""

    def __init__(self, agent: AcademicFormatAgent | None = None) -> None:
        self.agent = agent or AcademicFormatAgent()

    def create_project(
        self,
        document: str | Path,
        project_dir: str | Path,
        *,
        source_kind: str,
        source_path: str | Path,
        requirements_path: str | Path | None = None,
        export_pdf: bool = False,
        pdf_provider: str = "auto",
        memory_dir: str | Path = "local-data/rule-packs",
    ) -> AgentSession:
        document_path = self._require_file(document, {".docx"}, "论文文档")
        if source_kind not in SOURCE_EXTENSIONS:
            raise ValueError(f"不支持的规范来源：{source_kind}")
        if source_kind == "template":
            standard_path = TemplateCatalog().rule_pack_path(str(source_path))
        elif source_kind == "memory":
            standard_path = LocalRuleMemory(memory_dir).rule_pack_path(str(source_path))
        else:
            standard_path = self._require_file(
                source_path,
                SOURCE_EXTENSIONS[source_kind],
                "格式规范",
            )
        project = Path(project_dir).expanduser().resolve()

        source_args = {
            "requirements_path": None,
            "reference_path": None,
            "rules_path": None,
        }
        target_kind = "rules" if source_kind in {"template", "memory"} else source_kind
        source_args[f"{target_kind}_path"] = standard_path
        if requirements_path is not None:
            if target_kind != "reference":
                raise ValueError("附加书面要求只能与参考 DOCX 一起使用")
            source_args["requirements_path"] = self._require_file(
                requirements_path,
                SOURCE_EXTENSIONS["requirements"],
                "书面格式要求",
            )
        return self.agent.start(
            document_path,
            project,
            memory_dir=memory_dir,
            export_pdf=export_pdf,
            pdf_provider=pdf_provider,
            **source_args,
        )

    def load_project(self, project_dir: str | Path) -> AgentSession:
        return self.agent.load(Path(project_dir).expanduser().resolve())

    def answer_question(
        self,
        project_dir: str | Path,
        question_id: str,
        allowed: bool,
    ) -> AgentSession:
        return self.agent.answer(project_dir, question_id, "yes" if allowed else "no")

    def answer_value(
        self,
        project_dir: str | Path,
        question_id: str,
        value: str,
    ) -> AgentSession:
        return self.agent.answer(project_dir, question_id, value)

    def run_project(self, project_dir: str | Path) -> AgentSession:
        return self.agent.run(project_dir)

    def run_next_stage(self, project_dir: str | Path) -> AgentSession:
        return self.agent.run_next_stage(project_dir)

    def review_stage(
        self,
        project_dir: str | Path,
        accepted: bool,
        *,
        note: str | None = None,
    ) -> AgentSession:
        return self.agent.review_stage(project_dir, accepted, note=note)

    def retry_pdf_export(
        self,
        project_dir: str | Path,
        *,
        provider: str | None = None,
    ) -> AgentSession:
        return self.agent.retry_pdf_export(project_dir, provider=provider)

    def review_final_delivery(
        self,
        project_dir: str | Path,
        accepted: bool,
        *,
        note: str | None = None,
    ) -> AgentSession:
        return self.agent.review_final_delivery(
            project_dir, accepted=accepted, note=note
        )

    def active_document(self, editor: str) -> ActiveDocument:
        return get_active_document(editor)

    def open_document_in_editor(self, document: str | Path, editor: str) -> Path:
        return open_document_in_editor(document, editor)

    @staticmethod
    def source_descriptor(session: AgentSession) -> tuple[str, str]:
        rules = load_rule_pack(session.rule_pack_path)
        source = rules.source
        source_type = source.get("type")
        if source_type == "compiled_requirements":
            return "requirements", str(source.get("path") or source.get("file") or "")
        if source_type == "reference_docx":
            return "reference", str(source.get("path") or source.get("file") or "")
        if source_type == "reference_plus_requirements":
            return "reference", str(source.get("reference_path") or "")
        if source_type == "catalog_template":
            return "template", str(source.get("catalog_template_id") or "")
        selected = str(source.get("selected_rules_path") or session.rule_pack_path)
        try:
            selected_path = Path(selected).resolve()
            memory = LocalRuleMemory(session.memory_dir)
            for entry in memory.list():
                if memory.rule_pack_path(entry.key).resolve() == selected_path:
                    return "memory", entry.key
        except (FileNotFoundError, KeyError, ValueError):
            pass
        return "rules", selected

    @staticmethod
    def snapshot(session: AgentSession) -> DesktopSnapshot:
        return DesktopSnapshot(
            project_dir=session.project_dir,
            state=session.state,
            state_label=STATE_LABELS.get(session.state, session.state),
            original_document=session.original_document,
            pending_question_count=len(session.pending_questions),
            initial_issue_count=sum(stage.issue_count for stage in session.stages),
            completed_stage_count=sum(
                stage.status in {"completed", "skipped"} for stage in session.stages
            ),
            stage_count=len(session.stages),
            final_document=session.final_document,
            final_pdf=session.final_pdf,
            final_report=session.final_report,
            template_preview=session.template_preview,
            final_review_status=session.final_review_status,
            final_acceptance_report=session.final_acceptance_report,
        )

    @staticmethod
    def _require_file(
        value: str | Path,
        extensions: set[str],
        label: str,
    ) -> Path:
        path = Path(value).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"{label}不存在：{path}")
        if path.suffix.lower() not in extensions:
            expected = "、".join(sorted(extensions))
            raise ValueError(f"{label}格式不支持，应为：{expected}")
        return path
