from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from collections import Counter
from pathlib import Path

from docx import Document

from .agent_models import AgentQuestion, AgentSession, AgentStage, utc_now
from .authority_merge import merge_reference_and_requirements
from .docx_utils import document_content_fingerprint, document_text
from .engine import DocxFormatEngine
from .learner import learn_from_reference_docx
from .memory import LocalRuleMemory
from .pdf_export import PdfExportError, PdfExportResult, export_pdf
from .requirements import (
    FONT_SIZE_POINTS,
    ROLE_DEFINITIONS,
    CompilationReport,
    RequirementCompiler,
    save_compilation_report,
)
from .rules import load_rule_pack, save_rule_pack
from .template_preview import generate_template_preview
from .template_fidelity import compare_template_fidelity


SESSION_FILE = "session.json"
STAGE_LABELS = {
    "page": "页面与纸型",
    "header_footer": "页眉、页脚与页码",
    "figure_layout": "图片尺寸与对齐",
    "typography": "字体与字符外观",
    "paragraph": "段落与缩进",
    "table": "三线表边框",
    "table_content": "表格文字与单元格对齐",
    "table_geometry": "表格宽度、列宽与内边距",
    "table_pagination": "表格跨页与重复表头",
    "equation_layout": "公式居中与编号右对齐",
    "structure": "图表题注与公式编号",
    "character": "空格与标点正文修改",
}


class AcademicFormatAgent:
    """Persistent human-in-the-loop agent over deterministic document tools."""

    def __init__(self, engine: DocxFormatEngine | None = None) -> None:
        self.engine = engine or DocxFormatEngine()

    def start(
        self,
        document: str | Path,
        project_dir: str | Path,
        *,
        rules_path: str | Path | None = None,
        reference_path: str | Path | None = None,
        requirements_path: str | Path | None = None,
        memory_dir: str | Path = "local-data/rule-packs",
        export_pdf: bool = False,
        pdf_provider: str = "auto",
    ) -> AgentSession:
        source = Path(document).resolve()
        if not source.exists():
            raise FileNotFoundError(source)
        if rules_path and (reference_path or requirements_path):
            raise ValueError(
                "rules_path cannot be combined with reference_path or requirements_path"
            )
        if not any((rules_path, reference_path, requirements_path)):
            raise ValueError("Provide rules_path, reference_path, requirements_path, or both reference and requirements")
        if pdf_provider not in {"auto", "word", "wps"}:
            raise ValueError("pdf_provider must be auto, word, or wps")

        project = Path(project_dir).resolve()
        session_path = project / SESSION_FILE
        if project.exists():
            if not project.is_dir():
                raise NotADirectoryError(f"项目目录不是文件夹：{project}")
            if session_path.exists():
                raise FileExistsError("该目录已经是 Agent 项目，请打开已有项目。")
            if next(project.iterdir(), None) is not None:
                raise FileExistsError("新项目目录必须为空，请选择空文件夹或新的目录。")
        rules_dir = project / "rules"
        session_rules = rules_dir / "active-rule-pack.json"
        compilation_report_path: Path | None = None
        compilation: CompilationReport | None = None
        reference: Path | None = None
        if rules_path:
            rules = load_rule_pack(rules_path)
            rules.source["selected_rules_path"] = str(Path(rules_path).resolve())
        elif reference_path and requirements_path:
            reference = Path(reference_path).resolve()
            learned = learn_from_reference_docx(
                reference,
                pack_id=f"learned-{_slug(reference.stem)}",
                name=f"从 {reference.name} 提取的规则",
            )
            learned.source["path"] = str(reference)
            compiled, compilation = RequirementCompiler().compile(requirements_path)
            rules, compilation = merge_reference_and_requirements(
                learned,
                compiled,
                compilation,
                reference_path=reference,
            )
            compilation_report_path = rules_dir / "authority-compilation-report.json"
        elif reference_path:
            reference = Path(reference_path).resolve()
            rules = learn_from_reference_docx(
                reference,
                pack_id=f"learned-{_slug(reference.stem)}",
                name=f"从 {reference.name} 提取的规则",
            )
            rules.source["path"] = str(reference)
        else:
            rules, compilation = RequirementCompiler().compile(requirements_path)
            compilation_report_path = rules_dir / "compilation-report.json"

        report = self.engine.inspect(source, rules)
        counts = Counter(issue.category for issue in report.issues)
        stages = _stages_from_report(report)
        questions = self._build_questions(
            rules,
            rules.source,
            counts,
            compilation,
            structure_autofix_count=sum(
                issue.category == "structure" and issue.autofix for issue in report.issues
            ),
            equation_layout_autofix_count=sum(
                issue.category == "equation_layout" and issue.autofix
                for issue in report.issues
            ),
        )
        project.mkdir(parents=True, exist_ok=True)
        rules_dir.mkdir(exist_ok=True)
        save_rule_pack(rules, session_rules)
        if compilation and compilation_report_path:
            save_compilation_report(compilation, compilation_report_path)
        self._write_json(project / "audit-initial.json", report.to_dict())
        session = AgentSession(
            schema_version="1.0",
            id=str(uuid.uuid4()),
            state="awaiting_input" if questions else "ready",
            project_dir=str(project),
            original_document=str(source),
            current_document=str(source),
            rule_pack_path=str(session_rules),
            memory_dir=str(Path(memory_dir).resolve()),
            export_pdf=export_pdf,
            pdf_provider=pdf_provider,
            questions=questions,
            stages=stages,
            compilation_report=(
                str(compilation_report_path) if compilation_report_path else None
            ),
            reference_document=(str(reference) if reference is not None else None),
        )
        session.add_event(
            "session_started",
            issue_count=report.issue_count,
            stage_count=len(stages),
            privacy_mode=session.privacy_mode,
        )
        if not any(question.kind in {"choice", "number"} for question in questions):
            self._generate_preview(session, rules)
        self.save(session)
        return session

    def retry_pdf_export(
        self,
        project_dir: str | Path,
        *,
        provider: str | None = None,
    ) -> AgentSession:
        session = self.load(project_dir)
        if not session.final_document:
            raise RuntimeError("项目尚未生成最终 DOCX，不能导出 PDF。")
        final_document = Path(session.final_document)
        if not final_document.is_file():
            raise FileNotFoundError(f"最终 DOCX 不存在：{final_document}")
        if not (session.state.startswith("completed") or session.state == "final_review"):
            raise RuntimeError("项目尚未完成，不能导出最终 PDF。")

        pdf_path = final_document.with_suffix(".pdf")
        selected_provider = provider or session.pdf_provider
        if provider is not None:
            session.pdf_provider = provider
        try:
            result = self._export_session_pdf(
                session,
                final_document,
                pdf_path,
                provider=selected_provider,
            )
        except Exception as exc:
            self._record_pdf_export_failure(
                session,
                pdf_path,
                provider=selected_provider,
                error=exc,
            )
            session.export_pdf = True
            session.state = "completed_with_warnings"
            session.add_event(
                "pdf_export_retry_failed",
                provider=selected_provider,
                error=str(exc),
                report=session.pdf_export_report,
            )
            self.save(session)
            raise
        session.export_pdf = True
        session.state = self._completed_state_from_final_report(session)
        self._write_final_acceptance_report(session)
        session.add_event(
            "pdf_export_retried",
            output=str(pdf_path),
            provider=result.provider,
            provider_label=result.provider_label,
            report=session.pdf_export_report,
        )
        self.save(session)
        return session

    def review_final_delivery(
        self,
        project_dir: str | Path,
        *,
        accepted: bool,
        note: str | None = None,
    ) -> AgentSession:
        """Record explicit visual acceptance of a reference-based delivery.

        Deterministic checks can prove rule conformance, but not that Word/WPS
        rendered a controlling template as intended.  Reference-based projects
        therefore remain pending until a person reviews the generated artifact.
        """
        session = self.load(project_dir)
        if not session.reference_document:
            raise RuntimeError("该项目未使用参考模板，不需要最终模板视觉验收。")
        if not session.final_document or not Path(session.final_document).is_file():
            raise RuntimeError("尚未生成最终 DOCX，不能进行最终验收。")
        blockers = self._final_delivery_blockers(session)
        if accepted and blockers:
            raise RuntimeError("仍存在阻塞项，不能接受最终交付：" + "；".join(blockers))
        session.final_review_status = "accepted" if accepted else "rejected"
        if accepted:
            session.state = "completed"
            action = "final_delivery_accepted"
            remembered = LocalRuleMemory(session.memory_dir).remember(
                load_rule_pack(session.rule_pack_path)
            )
            session.add_event(
                "rule_pack_promoted_after_final_acceptance",
                remembered_rule_pack=str(remembered),
            )
        else:
            session.state = "needs_attention"
            action = "final_delivery_rejected"
        session.add_event(action, note=note or "")
        self._write_final_acceptance_report(session, note=note)
        self.save(session)
        return session

    def answer(self, project_dir: str | Path, question_id: str, value: str) -> AgentSession:
        session = self.load(project_dir)
        question = next((item for item in session.questions if item.id == question_id), None)
        if question is None:
            raise ValueError(f"Unknown question id: {question_id}")
        if question.kind == "choice":
            normalized = _normalize_choice_answer(question, value)
            self._apply_field_answer(session, question, normalized)
        elif question.kind == "number":
            normalized = _normalize_number_answer(question, value)
            self._apply_field_answer(session, question, normalized)
        else:
            normalized = _normalize_answer(value)
        question.answer = normalized
        if question.kind in {"choice", "number"}:
            self._replan_after_rule_resolution(session)
        session.add_event("question_answered", question_id=question_id, answer=normalized)
        session.state = "ready" if not session.pending_questions else "awaiting_input"
        if question.kind in {"choice", "number"} and not any(
            item.kind in {"choice", "number"} and item.answer is None
            for item in session.questions
        ):
            self._generate_preview(session, load_rule_pack(session.rule_pack_path))
        self.save(session)
        return session

    def _replan_after_rule_resolution(self, session: AgentSession) -> None:
        if any(stage.attempt_count or stage.status != "pending" for stage in session.stages):
            raise RuntimeError("Cannot change resolved format fields after stage execution has started")
        rules = load_rule_pack(session.rule_pack_path)
        report = self.engine.inspect(session.original_document, rules)
        session.stages = _stages_from_report(report)
        self._write_json(Path(session.project_dir) / "audit-initial.json", report.to_dict())
        counts = Counter(issue.category for issue in report.issues)
        existing = {item.id for item in session.questions}
        format_categories = {
            "page",
            "header_footer",
            "typography",
            "paragraph",
            "figure_layout",
            "table",
            "table_content",
            "table_geometry",
            "table_pagination",
        }
        if sum(counts[item] for item in format_categories) and "apply-formatting" not in existing:
            session.questions.append(
                AgentQuestion(
                    id="apply-formatting",
                    prompt="是否允许 Agent 在新副本中分阶段修复确定性格式问题？",
                    reason="规则冲突解决后重新扫描发现了需要执行的格式修改。",
                )
            )
        structure_count = sum(
            issue.category == "structure" and issue.autofix for issue in report.issues
        )
        if structure_count and "apply-structure-changes" not in existing:
            session.questions.append(
                AgentQuestion(
                    id="apply-structure-changes",
                    prompt=f"是否允许 Agent 修复 {structure_count} 个现有图题、表题或公式编号？",
                    reason="规则冲突解决后重新扫描发现了结构编号修改。",
                )
            )
        equation_count = sum(
            issue.category == "equation_layout" and issue.autofix
            for issue in report.issues
        )
        if equation_count and "apply-equation-layout-changes" not in existing:
            session.questions.append(
                AgentQuestion(
                    id="apply-equation-layout-changes",
                    prompt=f"是否允许 Agent 修复 {equation_count} 个公式段落的布局？",
                    reason="规则冲突解决后重新扫描发现了公式布局修改。",
                )
            )
        if counts["character"] and "apply-character-changes" not in existing:
            session.questions.append(
                AgentQuestion(
                    id="apply-character-changes",
                    prompt="是否允许修改连续空格和中文标点前空格？",
                    reason="该步骤会改变正文字符，必须单独授权。",
                )
            )
        session.add_event(
            "plan_refreshed_after_rule_resolution",
            issue_count=report.issue_count,
            stage_count=len(session.stages),
        )

    def run(self, project_dir: str | Path) -> AgentSession:
        session = self.load(project_dir)
        if session.state in {
            "completed",
            "completed_with_pending_items",
            "completed_with_warnings",
            "final_review",
        }:
            return session
        if session.state == "cancelled":
            return session
        if session.pending_questions:
            raise RuntimeError(
                "Agent is waiting for answers: "
                + ", ".join(question.id for question in session.pending_questions)
            )
        awaiting_review = next(
            (stage for stage in session.stages if stage.status == "awaiting_review"),
            None,
        )
        if awaiting_review:
            raise RuntimeError(
                f"Stage {awaiting_review.id} is waiting for explicit review"
            )
        decisions = {question.id: question.answer for question in session.questions}
        if (
            decisions.get("confirm-rule-pack") == "no"
            or decisions.get("accept-unresolved") == "no"
            or decisions.get("accept-compiler-warnings") == "no"
        ):
            session.state = "cancelled"
            session.add_event("run_cancelled", reason="rule_pack_rejected")
            self.save(session)
            return session

        rules = load_rule_pack(session.rule_pack_path)
        session.state = "running"
        session.add_event("run_started")
        self.save(session)
        current = Path(session.current_document)
        stage_dir = Path(session.project_dir) / "stages"
        stage_dir.mkdir(exist_ok=True)
        apply_formatting = decisions.get("apply-formatting", "yes") == "yes"
        apply_equation_layout = decisions.get("apply-equation-layout-changes", "no") == "yes"
        apply_structures = decisions.get("apply-structure-changes", "no") == "yes"
        apply_characters = decisions.get("apply-character-changes", "no") == "yes"

        for index, stage in enumerate(session.stages, start=1):
            if stage.status == "completed":
                current = Path(stage.output_document or session.current_document)
                continue
            if stage.category == "character":
                should_run = apply_characters
            elif stage.category == "equation_layout":
                should_run = apply_equation_layout
            elif stage.category == "structure":
                should_run = apply_structures
            else:
                should_run = apply_formatting
            if not should_run:
                stage.status = "skipped"
                session.add_event("stage_skipped", stage=stage.category)
                continue
            output = stage_dir / f"{index:02d}-{stage.category}.docx"
            stage.status = "running"
            stage.input_document = str(current)
            input_sha256 = _file_sha256(current)
            input_evidence = _document_evidence(current)
            self.save(session)
            before, after = self.engine.fix(
                current,
                output,
                rules,
                allow_text_changes=stage.category == "character",
                allow_equation_layout_changes=stage.category == "equation_layout",
                allow_structure_changes=stage.category == "structure",
                categories={stage.category},
            )
            remaining_issues = [
                issue for issue in after.issues if issue.category == stage.category
            ]
            remaining = len(remaining_issues)
            blocking_remaining = _blocking_issue_count(
                stage.category,
                remaining_issues,
            )
            stage.output_document = str(output)
            stage.remaining_issue_count = remaining
            stage.generated_sha256 = _file_sha256(output)
            stage.audit_report = str(
                self._write_stage_audit(
                    stage,
                    before,
                    after,
                    input_sha256=input_sha256,
                    input_evidence=input_evidence,
                    output=output,
                    mode="batch",
                )
            )
            if blocking_remaining:
                stage.status = "failed"
                session.state = "needs_attention"
                session.current_document = str(output)
                session.add_event(
                    "stage_verification_failed",
                    stage=stage.category,
                    remaining_issue_count=remaining,
                    blocking_issue_count=blocking_remaining,
                )
                self.save(session)
                return session
            stage.status = "completed"
            current = output
            session.current_document = str(current)
            session.add_event(
                "stage_completed", stage=stage.category, fixed_issue_count=stage.issue_count
            )
            self.save(session)

        final_dir = Path(session.project_dir) / "final"
        final_dir.mkdir(exist_ok=True)
        final_document = final_dir / f"{Path(session.original_document).stem}.formatted.docx"
        shutil.copy2(current, final_document)
        final_report = self.engine.inspect(final_document, rules)
        report_path = final_dir / "audit-final.json"
        self._write_json(report_path, final_report.to_dict())
        session.final_document = str(final_document)
        session.final_report = str(report_path)
        fidelity_blockers = 0
        if session.reference_document:
            fidelity = compare_template_fidelity(
                session.reference_document,
                final_document,
                allowed_difference_codes=_authorized_template_difference_codes(rules),
            )
            fidelity_path = final_dir / "template-fidelity.json"
            self._write_json(fidelity_path, fidelity)
            session.template_fidelity_report = str(fidelity_path)
            fidelity_blockers = fidelity["summary"]["blocking_difference_count"]
            session.add_event(
                "template_fidelity_checked",
                status=fidelity["status"],
                blocking_difference_count=fidelity_blockers,
                report=str(fidelity_path),
            )

        pdf_failed = False
        if session.export_pdf:
            pdf_path = final_dir / f"{final_document.stem}.pdf"
            try:
                result = self._export_session_pdf(
                    session,
                    final_document,
                    pdf_path,
                    provider=session.pdf_provider,
                )
                session.add_event(
                    "pdf_exported",
                    output=str(pdf_path),
                    provider=result.provider,
                    provider_label=result.provider_label,
                    report=session.pdf_export_report,
                )
            except Exception as exc:
                pdf_failed = True
                self._record_pdf_export_failure(
                    session,
                    pdf_path,
                    provider=session.pdf_provider,
                    error=exc,
                )
                session.add_event(
                    "pdf_export_failed",
                    provider=session.pdf_provider,
                    error=str(exc),
                    report=session.pdf_export_report,
                )

        remembered = None
        if final_report.issue_count or fidelity_blockers:
            session.state = "completed_with_pending_items"
        elif pdf_failed:
            session.state = "completed_with_warnings"
        elif session.reference_document:
            session.final_review_status = "pending"
            session.state = "final_review"
        else:
            session.state = "completed"
        if not session.reference_document:
            remembered = LocalRuleMemory(session.memory_dir).remember(rules)
        self._write_final_acceptance_report(session)
        session.add_event(
            "run_completed",
            remaining_issue_count=final_report.issue_count,
            remembered_rule_pack=str(remembered) if remembered else None,
            rule_promotion_deferred=bool(session.reference_document),
        )
        self.save(session)
        return session

    def run_next_stage(self, project_dir: str | Path) -> AgentSession:
        session = self.load(project_dir)
        if session.state in {
            "completed",
            "completed_with_pending_items",
            "completed_with_warnings",
            "final_review",
        }:
            return session
        if session.state == "cancelled":
            return session
        if session.pending_questions:
            raise RuntimeError(
                "Agent is waiting for answers: "
                + ", ".join(question.id for question in session.pending_questions)
            )
        awaiting_review = next(
            (stage for stage in session.stages if stage.status == "awaiting_review"),
            None,
        )
        if awaiting_review:
            raise RuntimeError(
                f"Stage {awaiting_review.id} must be reviewed before continuing"
            )

        decisions = {question.id: question.answer for question in session.questions}
        if (
            decisions.get("confirm-rule-pack") == "no"
            or decisions.get("accept-unresolved") == "no"
            or decisions.get("accept-compiler-warnings") == "no"
        ):
            session.state = "cancelled"
            session.add_event("run_cancelled", reason="rule_pack_rejected")
            self.save(session)
            return session

        rules = load_rule_pack(session.rule_pack_path)
        current = Path(session.current_document)
        stage_dir = Path(session.project_dir) / "stages"
        stage_dir.mkdir(exist_ok=True)
        apply_formatting = decisions.get("apply-formatting", "yes") == "yes"
        apply_equation_layout = decisions.get("apply-equation-layout-changes", "no") == "yes"
        apply_structures = decisions.get("apply-structure-changes", "no") == "yes"
        apply_characters = decisions.get("apply-character-changes", "no") == "yes"

        for index, stage in enumerate(session.stages, start=1):
            if stage.status in {"completed", "skipped"}:
                if stage.status == "completed" and stage.output_document:
                    current = Path(stage.output_document)
                continue
            if stage.category == "character":
                should_run = apply_characters
            elif stage.category == "equation_layout":
                should_run = apply_equation_layout
            elif stage.category == "structure":
                should_run = apply_structures
            else:
                should_run = apply_formatting
            if not should_run:
                stage.status = "skipped"
                session.add_event("stage_skipped", stage=stage.category)
                self.save(session)
                continue

            stage.attempt_count += 1
            output = stage_dir / (
                f"{index:02d}-{stage.category}-attempt-{stage.attempt_count:02d}.docx"
            )
            stage.status = "running"
            stage.input_document = str(current)
            input_sha256 = _file_sha256(current)
            input_evidence = _document_evidence(current)
            session.state = "running"
            session.add_event("stage_started", stage=stage.category, mode="interactive")
            self.save(session)
            before, after = self.engine.fix(
                current,
                output,
                rules,
                allow_text_changes=stage.category == "character",
                allow_equation_layout_changes=stage.category == "equation_layout",
                allow_structure_changes=stage.category == "structure",
                categories={stage.category},
            )
            remaining_issues = [
                issue for issue in after.issues if issue.category == stage.category
            ]
            remaining = len(remaining_issues)
            blocking_remaining = _blocking_issue_count(
                stage.category,
                remaining_issues,
            )
            stage.output_document = str(output)
            stage.remaining_issue_count = remaining
            stage.generated_sha256 = _file_sha256(output)
            stage.reviewed_sha256 = None
            stage.review_note = None
            stage.audit_report = str(
                self._write_stage_audit(
                    stage,
                    before,
                    after,
                    input_sha256=input_sha256,
                    input_evidence=input_evidence,
                    output=output,
                    mode="interactive",
                )
            )
            session.current_document = str(output)
            if blocking_remaining:
                stage.status = "failed"
                session.state = "needs_attention"
                session.add_event(
                    "stage_verification_failed",
                    stage=stage.category,
                    remaining_issue_count=remaining,
                    blocking_issue_count=blocking_remaining,
                    mode="interactive",
                )
                self.save(session)
                return session

            stage.status = "awaiting_review"
            session.state = "stage_review"
            session.add_event(
                "stage_ready_for_review",
                stage=stage.category,
                input_document=stage.input_document,
                output_document=stage.output_document,
                remaining_issue_count=remaining,
                generated_sha256=stage.generated_sha256,
                audit_report=stage.audit_report,
            )
            self.save(session)
            return session

        session.current_document = str(current)
        session.state = "ready"
        self.save(session)
        return self.run(project_dir)

    def review_stage(
        self,
        project_dir: str | Path,
        accepted: bool,
        *,
        note: str | None = None,
    ) -> AgentSession:
        session = self.load(project_dir)
        awaiting = [stage for stage in session.stages if stage.status == "awaiting_review"]
        if len(awaiting) != 1 or session.state != "stage_review":
            raise RuntimeError("Agent does not have exactly one stage waiting for review")
        stage = awaiting[0]
        stage.review_note = note
        if accepted:
            if not stage.output_document or not Path(stage.output_document).is_file():
                raise FileNotFoundError(
                    f"Stage review output is missing: {stage.output_document}"
                )
            output = Path(stage.output_document)
            stage.reviewed_sha256 = _file_sha256(output)
            rules = load_rule_pack(session.rule_pack_path)
            reviewed_report = self.engine.inspect(output, rules)
            remaining_issues = [
                issue
                for issue in reviewed_report.issues
                if issue.category == stage.category
            ]
            stage.remaining_issue_count = len(remaining_issues)
            blocking_remaining = _blocking_issue_count(
                stage.category,
                remaining_issues,
            )
            user_modified = stage.reviewed_sha256 != stage.generated_sha256
            if blocking_remaining:
                if not stage.input_document or not Path(stage.input_document).is_file():
                    raise FileNotFoundError(
                        f"Stage review input is missing: {stage.input_document}"
                    )
                stage.status = "pending"
                session.current_document = stage.input_document
                session.state = "needs_attention"
                session.add_event(
                    "stage_review_validation_failed",
                    stage=stage.category,
                    remaining_issue_count=len(remaining_issues),
                    blocking_issue_count=blocking_remaining,
                    generated_sha256=stage.generated_sha256,
                    reviewed_sha256=stage.reviewed_sha256,
                    user_modified=user_modified,
                    note=note,
                    rejected_output=stage.output_document,
                )
                self._update_stage_review_audit(
                    stage,
                    decision="validation_failed",
                    note=note,
                    reviewed_report=reviewed_report,
                )
                self.save(session)
                return session
            stage.status = "completed"
            session.current_document = stage.output_document
            session.state = "ready"
            session.add_event(
                "stage_reviewed",
                stage=stage.category,
                accepted=True,
                note=note,
                generated_sha256=stage.generated_sha256,
                reviewed_sha256=stage.reviewed_sha256,
                user_modified=user_modified,
            )
            session.add_event(
                "stage_completed",
                stage=stage.category,
                fixed_issue_count=stage.issue_count,
                mode="interactive",
            )
            self._update_stage_review_audit(
                stage,
                decision="accepted",
                note=note,
                reviewed_report=reviewed_report,
            )
        else:
            if not stage.input_document or not Path(stage.input_document).is_file():
                raise FileNotFoundError(
                    f"Stage review input is missing: {stage.input_document}"
                )
            if stage.output_document and Path(stage.output_document).is_file():
                stage.reviewed_sha256 = _file_sha256(Path(stage.output_document))
            stage.status = "pending"
            session.current_document = stage.input_document
            session.state = "needs_attention"
            session.add_event(
                "stage_reviewed",
                stage=stage.category,
                accepted=False,
                note=note,
                rejected_output=stage.output_document,
                generated_sha256=stage.generated_sha256,
                reviewed_sha256=stage.reviewed_sha256,
                user_modified=(
                    stage.reviewed_sha256 != stage.generated_sha256
                    if stage.reviewed_sha256 and stage.generated_sha256
                    else None
                ),
            )
            self._update_stage_review_audit(
                stage,
                decision="rejected",
                note=note,
            )
        self.save(session)
        return session

    def _write_stage_audit(
        self,
        stage: AgentStage,
        before,
        after,
        *,
        input_sha256: str,
        input_evidence: dict,
        output: Path,
        mode: str,
    ) -> Path:
        input_path = Path(stage.input_document or "")
        input_sha256_after = _file_sha256(input_path)
        if input_sha256_after != input_sha256:
            output.unlink(missing_ok=True)
            raise RuntimeError(
                f"Stage input changed while processing: {stage.input_document}"
            )
        output_evidence = _document_evidence(output)
        output_sha256 = _file_sha256(output)
        must_preserve_content = stage.category not in {
            "character",
            "equation_layout",
            "structure",
        }
        content_preserved = (
            input_evidence["content_fingerprint"]
            == output_evidence["content_fingerprint"]
        )
        text_preserved = input_evidence["text_sha256"] == output_evidence["text_sha256"]
        if must_preserve_content and not content_preserved:
            output.unlink(missing_ok=True)
            raise RuntimeError(
                f"Stage audit detected an unauthorized content change: {stage.category}"
            )

        before_issues = [
            issue for issue in before.issues if issue.category == stage.category
        ]
        after_issues = [
            issue for issue in after.issues if issue.category == stage.category
        ]
        resolved, introduced = _issue_difference(before_issues, after_issues)
        audit_path = output.with_suffix(".audit.json")
        payload = {
            "schema_version": "1.0",
            "created_at": utc_now(),
            "stage": {
                "id": stage.id,
                "label": stage.label,
                "category": stage.category,
                "mode": mode,
                "attempt": stage.attempt_count if mode == "interactive" else 1,
            },
            "rule_pack": {
                "id": before.rule_pack_id,
                "version": before.rule_pack_version,
            },
            "input": {
                "path": str(input_path),
                "sha256_before": input_sha256,
                "sha256_after": input_sha256_after,
                **input_evidence,
            },
            "output": {
                "path": str(output),
                "sha256": output_sha256,
                **output_evidence,
            },
            "content_policy": {
                "mode": (
                    "must_preserve"
                    if must_preserve_content
                    else "explicitly_authorized_change"
                ),
                "text_preserved": text_preserved,
                "content_fingerprint_preserved": content_preserved,
            },
            "checks": {
                "input_file_unchanged": input_sha256_after == input_sha256,
                "output_exists": output.is_file(),
                "category_reinspection_completed": True,
            },
            "summary": {
                "before_issue_count": len(before_issues),
                "resolved_issue_count": len(resolved),
                "remaining_issue_count": len(after_issues),
                "introduced_issue_count": len(introduced),
                "blocking_remaining_count": _blocking_issue_count(
                    stage.category,
                    after_issues,
                ),
            },
            "issues": {
                "before": [issue.to_dict() for issue in before_issues],
                "resolved": [issue.to_dict() for issue in resolved],
                "remaining": [issue.to_dict() for issue in after_issues],
                "introduced": [issue.to_dict() for issue in introduced],
            },
            "review": None,
        }
        self._write_json(audit_path, payload)
        return audit_path

    def _update_stage_review_audit(
        self,
        stage: AgentStage,
        *,
        decision: str,
        note: str | None,
        reviewed_report=None,
    ) -> None:
        if not stage.audit_report:
            return
        audit_path = Path(stage.audit_report)
        if not audit_path.is_file():
            return
        payload = json.loads(audit_path.read_text(encoding="utf-8"))
        output = Path(stage.output_document or "")
        reviewed_evidence = _document_evidence(output) if output.is_file() else None
        reviewed_issues = (
            [
                issue
                for issue in reviewed_report.issues
                if issue.category == stage.category
            ]
            if reviewed_report is not None
            else []
        )
        payload["review"] = {
            "reviewed_at": utc_now(),
            "decision": decision,
            "note": note,
            "generated_sha256": stage.generated_sha256,
            "reviewed_sha256": stage.reviewed_sha256,
            "user_modified": (
                stage.reviewed_sha256 != stage.generated_sha256
                if stage.reviewed_sha256 and stage.generated_sha256
                else None
            ),
            "document_evidence": reviewed_evidence,
            "remaining_issue_count": (
                len(reviewed_issues) if reviewed_report is not None else None
            ),
            "blocking_remaining_count": (
                _blocking_issue_count(stage.category, reviewed_issues)
                if reviewed_report is not None
                else None
            ),
            "remaining_issues": [issue.to_dict() for issue in reviewed_issues],
        }
        self._write_json(audit_path, payload)

    def _export_session_pdf(
        self,
        session: AgentSession,
        final_document: Path,
        pdf_path: Path,
        *,
        provider: str,
    ) -> PdfExportResult:
        result = export_pdf(final_document, pdf_path, provider=provider)
        report_path = pdf_path.parent / "pdf-export.json"
        self._write_json(
            report_path,
            {
                "schema_version": "1.0",
                "created_at": utc_now(),
                "status": "succeeded",
                "requested_provider": provider,
                "privacy_mode": session.privacy_mode,
                "result": result.to_dict(),
            },
        )
        session.final_pdf = str(result.path)
        session.pdf_provider_used = result.provider
        session.pdf_export_report = str(report_path)
        return result

    def _record_pdf_export_failure(
        self,
        session: AgentSession,
        pdf_path: Path,
        *,
        provider: str,
        error: Exception,
    ) -> None:
        report_path = pdf_path.parent / "pdf-export.json"
        attempts = (
            [attempt.to_dict() for attempt in error.attempts]
            if isinstance(error, PdfExportError)
            else []
        )
        self._write_json(
            report_path,
            {
                "schema_version": "1.0",
                "created_at": utc_now(),
                "status": "failed",
                "requested_provider": provider,
                "privacy_mode": session.privacy_mode,
                "output": str(pdf_path),
                "error": str(error),
                "attempts": attempts,
            },
        )
        session.final_pdf = str(pdf_path) if pdf_path.is_file() else None
        session.pdf_provider_used = None
        session.pdf_export_report = str(report_path)

    def _final_delivery_blockers(self, session: AgentSession) -> list[str]:
        blockers: list[str] = []
        if session.final_report and Path(session.final_report).is_file():
            report = json.loads(Path(session.final_report).read_text(encoding="utf-8"))
            count = report.get("summary", {}).get("issue_count", 0)
            if count:
                blockers.append(f"最终规则审计仍有 {count} 项")
        if session.template_fidelity_report and Path(session.template_fidelity_report).is_file():
            report = json.loads(
                Path(session.template_fidelity_report).read_text(encoding="utf-8")
            )
            count = report.get("summary", {}).get("blocking_difference_count", 0)
            if count:
                blockers.append(f"模板一致性仍有 {count} 个阻塞差异")
        if session.export_pdf and not session.final_pdf:
            blockers.append("请求的 PDF 尚未成功导出")
        return blockers

    def _write_final_acceptance_report(
        self,
        session: AgentSession,
        *,
        note: str | None = None,
    ) -> Path | None:
        if not session.final_document:
            return None
        path = Path(session.project_dir) / "final" / "acceptance.json"
        blockers = self._final_delivery_blockers(session)
        payload = {
            "schema_version": "1.0",
            "created_at": utc_now(),
            "status": session.final_review_status,
            "reference_based": bool(session.reference_document),
            "deterministic_checks_passed": not any(
                item.startswith("最终规则审计") for item in blockers
            ),
            "template_fidelity_checks_passed": not any(
                item.startswith("模板一致性") for item in blockers
            ),
            "pdf_requested": session.export_pdf,
            "pdf_available": bool(session.final_pdf),
            "visual_review_required": bool(session.reference_document),
            "visual_review_completed": session.final_review_status
            in {"accepted", "rejected"},
            "accepted": session.final_review_status == "accepted",
            "blockers": blockers,
            "final_document": session.final_document,
            "final_document_sha256": _file_sha256(Path(session.final_document)),
            "final_pdf": session.final_pdf,
            "note": note or "",
        }
        self._write_json(path, payload)
        session.final_acceptance_report = str(path)
        return path

    @staticmethod
    def _completed_state_from_final_report(session: AgentSession) -> str:
        if session.final_report and Path(session.final_report).is_file():
            report = json.loads(Path(session.final_report).read_text(encoding="utf-8"))
            if report.get("summary", {}).get("issue_count", 0):
                return "completed_with_pending_items"
        if session.reference_document and session.final_review_status != "accepted":
            session.final_review_status = "pending"
            return "final_review"
        return "completed"

    def load(self, project_dir: str | Path) -> AgentSession:
        path = Path(project_dir).resolve() / SESSION_FILE
        if not path.exists():
            raise FileNotFoundError(path)
        return AgentSession.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def save(self, session: AgentSession) -> None:
        session.updated_at = utc_now()
        self._write_json(Path(session.project_dir) / SESSION_FILE, session.to_dict())

    @staticmethod
    def summary(session: AgentSession) -> dict:
        review_stage = next(
            (stage for stage in session.stages if stage.status == "awaiting_review"),
            None,
        )
        return {
            "id": session.id,
            "state": session.state,
            "privacy_mode": session.privacy_mode,
            "current_document": session.current_document,
            "pending_questions": [
                {"id": item.id, "prompt": item.prompt, "reason": item.reason}
                for item in session.pending_questions
            ],
            "stages": [
                {
                    "id": stage.id,
                    "label": stage.label,
                    "issue_count": stage.issue_count,
                    "status": stage.status,
                    "remaining_issue_count": stage.remaining_issue_count,
                    "input_document": stage.input_document,
                    "output_document": stage.output_document,
                    "generated_sha256": stage.generated_sha256,
                    "reviewed_sha256": stage.reviewed_sha256,
                    "review_note": stage.review_note,
                    "attempt_count": stage.attempt_count,
                    "audit_report": stage.audit_report,
                }
                for stage in session.stages
            ],
            "stage_review": (
                {
                    "id": review_stage.id,
                    "label": review_stage.label,
                    "input_document": review_stage.input_document,
                    "output_document": review_stage.output_document,
                    "remaining_issue_count": review_stage.remaining_issue_count,
                    "generated_sha256": review_stage.generated_sha256,
                    "audit_report": review_stage.audit_report,
                }
                if review_stage
                else None
            ),
            "final_document": session.final_document,
            "final_pdf": session.final_pdf,
            "pdf_provider": session.pdf_provider,
            "pdf_provider_used": session.pdf_provider_used,
            "pdf_export_report": session.pdf_export_report,
            "final_report": session.final_report,
            "compilation_report": session.compilation_report,
            "template_preview": session.template_preview,
            "reference_document": session.reference_document,
            "template_fidelity_report": session.template_fidelity_report,
            "final_acceptance_report": session.final_acceptance_report,
            "final_review_status": session.final_review_status,
        }

    @staticmethod
    def _build_questions(
        rules,
        source: dict,
        counts: Counter,
        compilation: CompilationReport | None = None,
        structure_autofix_count: int = 0,
        equation_layout_autofix_count: int = 0,
    ) -> list[AgentQuestion]:
        questions: list[AgentQuestion] = []
        structured_conflicts = 0
        conflict_fields: set[tuple[str, str]] = set()
        if compilation:
            evidence = {item.id: item for item in compilation.evidence}
            for conflict in compilation.conflicts:
                structured_conflicts += 1
                conflict_fields.add((conflict.scope, conflict.field))
                excerpts = [evidence[item].excerpt for item in conflict.evidence_ids if item in evidence]
                questions.append(
                    AgentQuestion(
                        id=f"resolve-{conflict.scope}-{conflict.field}",
                        kind="choice",
                        scope=conflict.scope,
                        field=conflict.field,
                        prompt=(
                            f"{_scope_label(conflict.scope)}的{_field_label(conflict.field)}"
                            "存在冲突，请选择本次采用的值。"
                        ),
                        reason="来源原文：" + " | ".join(dict.fromkeys(excerpts)),
                        options=[
                            {"value": value, "label": _value_label(conflict.field, value)}
                            for value in conflict.values
                        ],
                    )
                )
        missing_header_rules = [
            rule
            for rule in rules.tables
            if rule.header_rows is None
            and (
                rule.kind == "three_line"
                or (rule.kind == "pagination" and rule.repeat_header is True)
                or (
                    rule.kind == "content"
                    and any(
                        value is not None
                        for value in (
                            rule.header_alignment,
                            rule.body_alignment,
                            rule.header_bold,
                            rule.body_bold,
                        )
                    )
                )
            )
            and (f"table:{rule.id}", "header_rows") not in conflict_fields
        ]
        if missing_header_rules:
            questions.append(
                AgentQuestion(
                    id="specify-table-header-rows",
                    kind="number",
                    scope="table:all",
                    field="header_rows",
                    prompt="请填写表格表头占用的行数。",
                    reason=(
                        "三线表分隔线、跨页重复表头及表头/表体内容格式都依赖准确的表头范围；"
                        "Agent 不会默认按一行表头处理。"
                    ),
                    min_value=1,
                    max_value=50,
                    step_value=1,
                    integer_only=True,
                    unit="行",
                )
            )
        for rule in rules.tables:
            if rule.kind != "three_line":
                continue
            scope = f"table:{rule.id}"
            for field_name in (
                "top_border_pt",
                "header_bottom_border_pt",
                "bottom_border_pt",
            ):
                if getattr(rule, field_name) is not None or (scope, field_name) in conflict_fields:
                    continue
                questions.append(
                    AgentQuestion(
                        id=f"specify-{scope}-{field_name}",
                        kind="number",
                        scope=scope,
                        field=field_name,
                        prompt=f"请填写三线表的{_field_label(field_name)}。",
                        reason=(
                            "规范只声明了三线表但没有给出精确线宽；"
                            "Agent 不会用常见值代替正式要求。"
                        ),
                        min_value=0.25,
                        max_value=12.0,
                        step_value=0.125,
                        unit="磅",
                    )
                )
        if compilation:
            for gap in compilation.gaps:
                if not gap.scope.startswith(("section:", "figure:", "table:")) or (
                    gap.scope,
                    gap.field,
                ) in conflict_fields:
                    continue
                if gap.field == "page_number_start":
                    questions.append(
                        AgentQuestion(
                            id=f"specify-{gap.scope}-{gap.field}",
                            kind="number",
                            scope=gap.scope,
                            field=gap.field,
                            prompt="请填写页码起始值。",
                            reason=gap.message,
                            min_value=1,
                            max_value=100000,
                            step_value=1,
                            integer_only=True,
                        )
                    )
                elif gap.field in {"header_distance_cm", "footer_distance_cm"}:
                    questions.append(
                        AgentQuestion(
                            id=f"specify-{gap.scope}-{gap.field}",
                            kind="number",
                            scope=gap.scope,
                            field=gap.field,
                            prompt=f"请填写{_field_label(gap.field)}。",
                            reason=gap.message,
                            min_value=0,
                            max_value=10,
                            step_value=0.01,
                            unit="厘米",
                        )
                    )
                elif gap.field in {"width_cm", "max_width_cm"}:
                    questions.append(
                        AgentQuestion(
                            id=f"specify-{gap.scope}-{gap.field}",
                            kind="number",
                            scope=gap.scope,
                            field=gap.field,
                            prompt=f"请填写{_field_label(gap.field)}。",
                            reason=gap.message,
                            min_value=0.01,
                            max_value=100,
                            step_value=0.01,
                            unit="厘米",
                        )
                    )
                elif gap.scope == "table:content" and gap.field == "font_size_pt":
                    questions.append(
                        AgentQuestion(
                            id=f"specify-{gap.scope}-{gap.field}",
                            kind="number",
                            scope=gap.scope,
                            field=gap.field,
                            prompt="请填写表格文字字号。",
                            reason=gap.message,
                            min_value=1,
                            max_value=200,
                            step_value=0.5,
                            unit="磅",
                        )
                    )
                elif gap.scope == "table:geometry" and gap.field in {
                    "table_width_cm",
                    "cell_margin_top_cm",
                    "cell_margin_bottom_cm",
                    "cell_margin_left_cm",
                    "cell_margin_right_cm",
                }:
                    questions.append(
                        AgentQuestion(
                            id=f"specify-{gap.scope}-{gap.field}",
                            kind="number",
                            scope=gap.scope,
                            field=gap.field,
                            prompt=f"请填写{_field_label(gap.field)}。",
                            reason=gap.message,
                            min_value=0 if gap.field.startswith("cell_margin_") else 0.01,
                            max_value=10 if gap.field.startswith("cell_margin_") else 100,
                            step_value=0.01,
                            unit="厘米",
                        )
                    )
        if source.get("status") != "verified":
            questions.append(
                AgentQuestion(
                    id="confirm-rule-pack",
                    prompt="当前规则包尚未经过正式验证，是否确认将其用于本次论文？",
                    reason="避免把示例、推断或过期要求直接应用到正式论文。",
                )
            )
        conflict_count = max(0, int(source.get("conflict_count", 0)) - structured_conflicts)
        if conflict_count:
            questions.append(
                AgentQuestion(
                    id="accept-unresolved",
                    prompt=(
                        f"格式要求中有 {conflict_count} 个冲突字段。是否允许将这些字段保持原样，"
                        "仅执行无冲突规则？"
                    ),
                    reason="Agent 不会在互相矛盾的要求之间擅自选择。",
                )
            )
        warning_count = int(source.get("warning_count", 0))
        if warning_count:
            questions.append(
                AgentQuestion(
                    id="accept-compiler-warnings",
                    prompt=(
                        f"规则编译报告包含 {warning_count} 条警告。是否查看报告后，"
                        "仍按已识别部分继续？"
                    ),
                    reason="未识别或未声明的属性将保持原样，不会由 Agent 猜测。",
                )
            )
        if (
            counts["page"]
            + counts["typography"]
            + counts["paragraph"]
            + counts["table"]
            + counts["table_content"]
            + counts["table_geometry"]
            + counts["table_pagination"]
            + counts["header_footer"]
            + counts["figure_layout"]
        ):
            questions.append(
                AgentQuestion(
                    id="apply-formatting",
                    prompt="是否允许 Agent 在新副本中分阶段修复确定性格式问题？",
                    reason=(
                        "修改纸型、字体、段落、图片尺寸与对齐、表格边框和分页属性，"
                        "但不会覆盖原文件。"
                    ),
                )
            )
        if structure_autofix_count:
            questions.append(
                AgentQuestion(
                    id="apply-structure-changes",
                    prompt=(
                        f"是否允许 Agent 修复 {structure_autofix_count} 个现有图题、表题或"
                        "公式编号中的数字？"
                    ),
                    reason=(
                        "只替换可明确定位的编号数字，不移动对象、不补写标题，"
                        "也不改动标题其余文字。"
                    ),
                )
            )
        if equation_layout_autofix_count:
            questions.append(
                AgentQuestion(
                    id="apply-equation-layout-changes",
                    prompt=(
                        f"是否允许 Agent 修复 {equation_layout_autofix_count} 个公式段落的"
                        "居中和编号右对齐？"
                    ),
                    reason=(
                        "只把编号前的空白规范为居中/右对齐制表位，并按当前节正文宽度定位；"
                        "不修改公式内容或编号字符。"
                    ),
                )
            )
        if counts["character"]:
            questions.append(
                AgentQuestion(
                    id="apply-character-changes",
                    prompt="是否允许修改连续空格和中文标点前空格？",
                    reason="这一步会改变正文字符，因此必须与纯格式修改分开授权。",
                )
            )
        return questions

    def _apply_field_answer(
        self,
        session: AgentSession,
        question: AgentQuestion,
        value,
    ) -> None:
        rules = load_rule_pack(session.rule_pack_path)
        if question.scope == "page":
            target = rules.page
        elif question.scope and question.scope.startswith("section:"):
            rule_id = question.scope.split(":", 1)[1]
            target = next((rule for rule in rules.sections if rule.id == rule_id), None)
            if target is None:
                raise ValueError(f"节规则不存在：{rule_id}")
        elif question.scope and question.scope.startswith("figure:"):
            rule_id = question.scope.split(":", 1)[1]
            target = next((rule for rule in rules.figures if rule.id == rule_id), None)
            if target is None:
                raise ValueError(f"图片规则不存在：{rule_id}")
        elif question.scope == "table:all" and question.field == "header_rows":
            targets = [
                rule
                for rule in rules.tables
                if rule.header_rows is None
                and (
                    rule.kind == "three_line"
                    or (rule.kind == "pagination" and rule.repeat_header is True)
                    or (
                        rule.kind == "content"
                        and any(
                            value is not None
                            for value in (
                                rule.header_alignment,
                                rule.body_alignment,
                                rule.header_bold,
                                rule.body_bold,
                            )
                        )
                    )
                )
            ]
            if not targets:
                raise ValueError("没有待填写表头行数的表格规则")
            for target in targets:
                target.header_rows = value
            target = targets[0]
        elif question.scope and question.scope.startswith("table:"):
            rule_id = question.scope.split(":", 1)[1]
            target = next((rule for rule in rules.tables if rule.id == rule_id), None)
            if target is None:
                raise ValueError(f"表格规则不存在：{rule_id}")
        elif question.scope and question.scope.startswith("structure:"):
            kind = question.scope.split(":", 1)[1]
            target = next((rule for rule in rules.structures if rule.kind == kind), None)
            if target is None:
                raise ValueError(f"结构规则不存在：{kind}")
        else:
            target = next(
                (rule for rule in rules.paragraphs if rule.id == question.scope),
                None,
            )
            if target is None:
                raise ValueError(f"规则角色不存在：{question.scope}")
        if not question.field or not hasattr(target, question.field):
            raise ValueError(f"规则字段不存在：{question.scope}.{question.field}")
        setattr(target, question.field, value)
        resolutions = [
            item
            for item in rules.source.get("user_resolutions", [])
            if not (item.get("scope") == question.scope and item.get("field") == question.field)
        ]
        resolutions.append({"scope": question.scope, "field": question.field, "value": value})
        rules.source["user_resolutions"] = resolutions
        structured_total = sum(item.kind == "choice" for item in session.questions)
        unstructured_conflicts = int(
            rules.source.get(
                "unstructured_conflict_count",
                max(0, int(rules.source.get("conflict_count", 0)) - structured_total),
            )
        )
        rules.source["unstructured_conflict_count"] = unstructured_conflicts
        rules.source["conflict_count"] = unstructured_conflicts + sum(
            item.kind == "choice" and item.answer is None and item.id != question.id
            for item in session.questions
        )
        rules.source["gap_count"] = sum(
            item.kind == "number" and item.answer is None and item.id != question.id
            for item in session.questions
        )
        save_rule_pack(rules, session.rule_pack_path)

    def _generate_preview(self, session: AgentSession, rules) -> None:
        preview = Path(session.project_dir) / "rules" / "template-preview.docx"
        try:
            session.template_preview = str(
                generate_template_preview(rules, preview, engine=self.engine)
            )
            session.add_event("template_preview_generated", output=session.template_preview)
        except Exception as exc:
            session.add_event("template_preview_failed", error=str(exc))

    @staticmethod
    def _write_json(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def _normalize_answer(value: str) -> str:
    normalized = value.strip().lower()
    if normalized in {"yes", "y", "true", "1", "是", "确认", "允许"}:
        return "yes"
    if normalized in {"no", "n", "false", "0", "否", "拒绝", "不允许"}:
        return "no"
    raise ValueError("Answer must be yes or no")


def _normalize_choice_answer(question: AgentQuestion, value: str):
    candidate = value.strip()
    for option in question.options:
        raw_value = option["value"]
        if candidate in {
            str(raw_value),
            option["label"],
            json.dumps(raw_value, ensure_ascii=False),
        }:
            return raw_value
    allowed = "、".join(option["label"] for option in question.options)
    raise ValueError(f"Answer must be one of: {allowed}")


def _normalize_number_answer(question: AgentQuestion, value: str) -> float | int:
    import re

    units = {
        "磅": r"(?:pt|磅)",
        "行": r"行",
        "厘米": r"(?:cm|厘米)",
    }
    unit_pattern = units.get(question.unit or "", re.escape(question.unit or ""))
    optional_unit = rf"(?:{unit_pattern})?" if unit_pattern else ""
    match = re.fullmatch(
        rf"\s*(\d+(?:\.\d+)?)\s*{optional_unit}\s*",
        value,
        re.IGNORECASE,
    )
    if not match:
        suffix = f"，可带{question.unit}单位" if question.unit else ""
        raise ValueError(f"请输入数值{suffix}")
    number = float(match.group(1))
    if question.min_value is not None and number < question.min_value:
        raise ValueError(f"数值不能小于 {question.min_value:g}")
    if question.max_value is not None and number > question.max_value:
        raise ValueError(f"数值不能大于 {question.max_value:g}")
    if question.integer_only and not number.is_integer():
        raise ValueError("请输入整数")
    if question.step_value is not None:
        quotient = number / question.step_value
        if abs(quotient - round(quotient)) > 1e-9:
            raise ValueError(f"数值必须按 {question.step_value:g} 递增")
    return int(number) if question.integer_only else number


def _scope_label(scope: str) -> str:
    if scope == "page":
        return "页面"
    if scope.startswith("section:"):
        return "页眉页脚与页码"
    if scope.startswith("figure:"):
        return "图片"
    if scope.startswith("table:"):
        return "三线表"
    if scope.startswith("structure:"):
        return {
            "figure_caption": "图题",
            "table_caption": "表题",
            "equation_number": "公式编号",
        }.get(scope.split(":", 1)[1], scope)
    definition = ROLE_DEFINITIONS.get(scope)
    return definition[0] if definition else scope


def _field_label(field_name: str) -> str:
    return {
        "width_cm": "宽度",
        "max_width_cm": "最大宽度",
        "height_cm": "纸张高度",
        "top_cm": "上边距",
        "bottom_cm": "下边距",
        "left_cm": "左边距",
        "right_cm": "右边距",
        "page_width_cm": "纸张宽度",
        "page_height_cm": "纸张高度",
        "top_margin_cm": "上边距",
        "bottom_margin_cm": "下边距",
        "left_margin_cm": "左边距",
        "right_margin_cm": "右边距",
        "font_ascii": "西文字体",
        "font_east_asia": "中文字体",
        "font_size_pt": "字号",
        "font_color_hex": "字体颜色",
        "bold": "加粗",
        "italic": "斜体",
        "alignment": "对齐方式",
        "line_spacing": "行距",
        "space_before_pt": "段前距",
        "space_after_pt": "段后距",
        "first_line_indent_chars": "首行缩进",
        "paragraph_borders": "段落边框",
        "keep_with_next": "与下段同页",
        "keep_together": "段中不分页",
        "widow_control": "孤行控制",
        "page_break_before": "段前分页",
        "header_distance_cm": "页眉距边界",
        "footer_distance_cm": "页脚距边界",
        "different_first_page": "首页不同",
        "page_number_required": "是否显示页码",
        "page_number_format": "页码格式",
        "page_number_start": "页码起始值",
        "page_number_position": "页码位置",
        "preserve_aspect_ratio": "保持纵横比",
        "top_border_pt": "顶线线宽（磅）",
        "header_bottom_border_pt": "表头分隔线线宽（磅）",
        "bottom_border_pt": "底线线宽（磅）",
        "header_rows": "表头行数",
        "table_alignment": "表格整体对齐",
        "cell_vertical_alignment": "单元格垂直对齐",
        "paragraph_alignment": "表内文字对齐",
        "header_alignment": "表头文字对齐",
        "body_alignment": "表体文字对齐",
        "header_bold": "表头加粗",
        "body_bold": "表体加粗",
        "table_width_cm": "表格总宽度",
        "column_widths_cm": "列宽列表",
        "autofit": "根据内容自动调整",
        "cell_margin_top_cm": "单元格上内边距",
        "cell_margin_bottom_cm": "单元格下内边距",
        "cell_margin_left_cm": "单元格左内边距",
        "cell_margin_right_cm": "单元格右内边距",
        "position": "位置",
        "numbering": "编号方式",
        "start_at": "起始编号",
    }.get(field_name, field_name)


def _value_label(field_name: str, value) -> str:
    if isinstance(value, bool):
        return "启用" if value else "禁用"
    if field_name == "font_size_pt":
        chinese_name = next(
            (name for name, points in FONT_SIZE_POINTS.items() if points == value),
            None,
        )
        return f"{value:g} 磅（{chinese_name}）" if chinese_name else f"{value:g} 磅"
    if field_name.endswith("_cm"):
        return f"{value:g} 厘米"
    if field_name == "position":
        return {"above": "对象上方", "below": "对象下方", "right": "右侧"}.get(
            value, str(value)
        )
    if field_name == "page_number_format":
        return {
            "decimal": "阿拉伯数字",
            "lowerRoman": "小写罗马数字",
            "upperRoman": "大写罗马数字",
            "lowerLetter": "小写英文字母",
            "upperLetter": "大写英文字母",
        }.get(value, str(value))
    if field_name == "page_number_position":
        return {
            "header_left": "页眉左侧",
            "header_center": "页眉居中",
            "header_right": "页眉右侧",
            "footer_left": "页脚左侧",
            "footer_center": "页脚居中",
            "footer_right": "页脚右侧",
        }.get(value, str(value))
    if field_name == "numbering" and value == "continuous_arabic":
        return "连续阿拉伯数字"
    if field_name == "numbering" and value == "chapter_hyphen":
        return "按章编号（章-序号）"
    if field_name == "numbering" and value == "chapter_decimal":
        return "按章编号（章.序号）"
    return str(value)


def _authorized_template_difference_codes(rules) -> set[str]:
    codes: set[str] = set()
    page_mapping = {
        "width_cm": "page_width_cm",
        "height_cm": "page_height_cm",
        "top_cm": "top_margin_cm",
        "bottom_cm": "bottom_margin_cm",
        "left_cm": "left_margin_cm",
        "right_cm": "right_margin_cm",
    }
    paragraphs = {rule.id: rule for rule in rules.paragraphs}
    for resolution in rules.source.get("user_resolutions", []):
        scope = str(resolution.get("scope") or "")
        field_name = str(resolution.get("field") or "")
        if scope == "page" and field_name in page_mapping:
            codes.add(f"section.{page_mapping[field_name]}")
        elif scope.startswith("section:"):
            codes.add(f"section.{field_name}")
        elif scope in paragraphs and "cover" in paragraphs[scope].selector.region_names:
            codes.add(f"cover.{field_name}")
    return codes


def _stages_from_report(report) -> list[AgentStage]:
    """Build the deterministic execution plan from the latest inspection.

    This must be shared by initial project creation and conflict-resolution
    replanning.  Otherwise a field that was deliberately left unresolved at
    startup can be confirmed later without ever receiving an execution stage.
    """
    counts = Counter(issue.category for issue in report.issues)
    labels = {
        "page": "页面设置",
        "header_footer": "页眉页脚",
        "typography": "字体与字号",
        "paragraph": "段落与行距",
        "figure_layout": "图片与图题布局",
        "table": "表格样式",
        "table_content": "表格内容格式",
        "table_geometry": "表格尺寸与边距",
        "table_pagination": "表格跨页控制",
        "equation_layout": "公式布局",
        "structure": "图表公式编号",
        "character": "字符与标点",
    }
    category_order = [
        "page",
        "header_footer",
        "typography",
        "paragraph",
        "figure_layout",
        "table",
        "table_content",
        "table_geometry",
        "table_pagination",
        "equation_layout",
        "structure",
        "character",
    ]
    return [
        AgentStage(
            id=f"stage-{index:02d}-{category}",
            label=labels[category],
            category=category,
            issue_count=counts[category],
        )
        for index, category in enumerate(category_order, start=1)
        if counts[category]
    ]


def _blocking_issue_count(category: str, issues: list) -> int:
    manual_remainder_categories = {
        "structure",
        "equation_layout",
        "header_footer",
        "figure_layout",
        "table_content",
        "table_geometry",
    }
    if category in manual_remainder_categories:
        return sum(bool(issue.autofix) for issue in issues)
    return len(issues)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _document_evidence(path: Path) -> dict:
    document = Document(path)
    text = document_text(document)
    return {
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "text_character_count": len(text),
        "content_fingerprint": document_content_fingerprint(document),
        "paragraph_count": len(document.paragraphs),
        "table_count": len(document.tables),
    }


def _issue_identity(issue) -> tuple:
    return (
        issue.code,
        issue.category,
        issue.rule_id,
        issue.paragraph_index,
        issue.run_index,
        issue.section_index,
        issue.table_index,
        issue.row_index,
        issue.cell_index,
        issue.figure_index,
        issue.block_index,
        json.dumps(issue.expected, ensure_ascii=False, sort_keys=True),
    )


def _issue_difference(before: list, after: list) -> tuple[list, list]:
    after_counts = Counter(_issue_identity(issue) for issue in after)
    resolved = []
    for issue in before:
        identity = _issue_identity(issue)
        if after_counts[identity]:
            after_counts[identity] -= 1
        else:
            resolved.append(issue)

    before_counts = Counter(_issue_identity(issue) for issue in before)
    introduced = []
    for issue in after:
        identity = _issue_identity(issue)
        if before_counts[identity]:
            before_counts[identity] -= 1
        else:
            introduced.append(issue)
    return resolved, introduced


def _slug(value: str) -> str:
    cleaned = "-".join(value.lower().split())
    return "".join(character for character in cleaned if character.isalnum() or character == "-")
