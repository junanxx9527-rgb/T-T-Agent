from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .academic_knowledge import AcademicKnowledgeBase
from .agent import AcademicFormatAgent
from .benchmark import run_benchmark
from .doctor import collect_doctor_report, format_doctor_report, write_doctor_report
from .editor_bridge import get_active_document, open_document_in_editor
from .evidence_synthesis import EvidenceSynthesisManager
from .engine import DocxFormatEngine
from .evaluation import (
    FAILURE_CATEGORIES,
    ISSUE_CATEGORIES,
    ISSUE_STATUSES,
    SEVERITIES,
    EvaluationManager,
)
from .holdout import HoldoutAnnotationManager
from .learner import learn_from_reference_docx
from .language import LanguageReviewManager
from .language_model import LanguageModelRequestManager
from .memory import LocalRuleMemory
from .model_gateway import ModelRequestManager
from .model_merge import ModelRuleMerger, save_merge_report
from .model_providers import list_provider_profiles
from .pdf_export import export_pdf
from .reading import ReadingLibraryManager
from .requirements import RequirementCompiler, save_compilation_report
from .research import ResearchManager
from .research_providers import SUPPORTED_RESEARCH_PROVIDERS
from .rules import load_rule_pack, save_rule_pack
from .template_catalog import TemplateCatalog
from .toc_refresh import refresh_toc_page_numbers


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tt-agent", description="Local academic DOCX format compliance engine"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    desktop = subparsers.add_parser("desktop", help="Open the local Windows desktop workspace")
    desktop.add_argument("--project", type=Path)

    workspace = subparsers.add_parser(
        "workspace", help="Open the React-based local academic Agent workspace"
    )
    workspace.add_argument("--project", type=Path)
    workspace.add_argument("--browser", action="store_true")
    workspace.add_argument("--no-open", action="store_true")
    workspace.add_argument("--port", type=int, default=0)

    learn = subparsers.add_parser("learn", help="Create a draft rule pack from a reference DOCX")
    learn.add_argument("document", type=Path)
    learn.add_argument("--output", type=Path, required=True)
    learn.add_argument("--id", dest="pack_id")
    learn.add_argument("--name")
    learn.add_argument("--version", default="1.0.0")

    inspect = subparsers.add_parser("inspect", help="Inspect a DOCX using a rule pack")
    inspect.add_argument("document", type=Path)
    inspect.add_argument("--rules", type=Path, required=True)
    inspect.add_argument("--report", type=Path, required=True)

    fix = subparsers.add_parser("fix", help="Repair supported issues in a new DOCX")
    fix.add_argument("document", type=Path)
    fix.add_argument("--rules", type=Path, required=True)
    fix.add_argument("--output", type=Path, required=True)
    fix.add_argument("--report", type=Path, required=True)
    fix.add_argument("--pdf", type=Path)
    fix.add_argument("--pdf-provider", choices=("auto", "word", "wps"), default="auto")
    fix.add_argument(
        "--fix-characters",
        action="store_true",
        help="Explicitly allow supported whitespace and punctuation text changes",
    )
    fix.add_argument(
        "--fix-structure-numbering",
        action="store_true",
        help="Explicitly allow renumbering existing figure, table, and equation labels",
    )
    fix.add_argument(
        "--fix-equation-layout",
        action="store_true",
        help="Explicitly allow replacing equation-number whitespace with center/right tabs",
    )

    pdf = subparsers.add_parser(
        "export-pdf",
        help="Export a DOCX to PDF using local Word or WPS",
    )
    pdf.add_argument("document", type=Path)
    pdf.add_argument("--output", type=Path, required=True)
    pdf.add_argument("--provider", choices=("auto", "word", "wps"), default="auto")

    toc_refresh = subparsers.add_parser(
        "refresh-toc-pages",
        help="Refresh cached TOC page numbers in a new DOCX using local Word or WPS",
    )
    toc_refresh.add_argument("document", type=Path)
    toc_refresh.add_argument("--output", type=Path, required=True)
    toc_refresh.add_argument(
        "--provider", choices=("auto", "word", "wps"), default="auto"
    )
    toc_refresh.add_argument("--report", type=Path)

    benchmark = subparsers.add_parser(
        "benchmark", help="Run an annotated DOCX format benchmark"
    )
    benchmark.add_argument("manifest", type=Path)
    benchmark.add_argument("--output", type=Path, required=True)

    holdout = subparsers.add_parser(
        "holdout",
        help="Create and freeze private issue-level holdout annotations",
    )
    holdout_commands = holdout.add_subparsers(
        dest="holdout_command", required=True
    )
    holdout_init = holdout_commands.add_parser(
        "init", help="Create a text-free local annotation workspace"
    )
    holdout_init.add_argument("document", type=Path)
    holdout_init.add_argument("--rules", type=Path, required=True)
    holdout_init.add_argument("--workspace", type=Path, required=True)
    holdout_init.add_argument("--id", required=True)
    holdout_init.add_argument("--label", required=True)
    holdout_init.add_argument(
        "--category",
        action="append",
        required=True,
        help="Inspection category; repeat for multiple categories",
    )
    holdout_init.add_argument(
        "--claim-boundary",
        default="仅代表该冻结清单中的真实文档、规则版本与人工问题级标注。",
    )
    holdout_add = holdout_commands.add_parser(
        "add", help="Add one blind issue annotation using 1-based locations"
    )
    holdout_add.add_argument("--workspace", type=Path, required=True)
    holdout_add.add_argument("--code", required=True)
    holdout_add.add_argument("--category", required=True)
    holdout_add.add_argument(
        "--outcome", choices=("fixed", "manual"), required=True
    )
    for name in (
        "paragraph",
        "run",
        "section",
        "table",
        "row",
        "cell",
        "figure",
        "block",
    ):
        holdout_add.add_argument(f"--{name}", type=int)
    holdout_add.add_argument("--note", default="")
    holdout_remove = holdout_commands.add_parser(
        "remove", help="Remove one draft annotation"
    )
    holdout_remove.add_argument("--workspace", type=Path, required=True)
    holdout_remove.add_argument("--annotation", required=True)
    holdout_status = holdout_commands.add_parser(
        "status", help="Verify source, rules, map, and annotation state"
    )
    holdout_status.add_argument("--workspace", type=Path, required=True)
    holdout_freeze = holdout_commands.add_parser(
        "freeze", help="Freeze annotations and write an independent manifest"
    )
    holdout_freeze.add_argument("--workspace", type=Path, required=True)
    holdout_freeze.add_argument("--manifest", type=Path, required=True)
    holdout_freeze.add_argument(
        "--confirm-clean",
        action="store_true",
        help="Explicitly confirm a zero-issue real document",
    )
    holdout_combine = holdout_commands.add_parser(
        "combine", help="Combine frozen single-case manifests into one suite"
    )
    holdout_combine.add_argument(
        "--manifest", type=Path, action="append", required=True
    )
    holdout_combine.add_argument("--output", type=Path, required=True)
    holdout_combine.add_argument("--id", required=True)
    holdout_combine.add_argument("--name", required=True)
    holdout_combine.add_argument("--claim-boundary", required=True)

    doctor = subparsers.add_parser("doctor", help="Check local desktop and editor capabilities")
    doctor.add_argument("--workspace", type=Path, default=Path.cwd())
    doctor.add_argument("--output", type=Path)

    editor = subparsers.add_parser("editor", help="Connect to a local Word or WPS instance")
    editor_commands = editor.add_subparsers(dest="editor_command", required=True)
    editor_active = editor_commands.add_parser(
        "active", help="Read the saved active DOCX path without modifying the document"
    )
    editor_active.add_argument("--editor", choices=("word", "wps"), required=True)
    editor_open = editor_commands.add_parser(
        "open", help="Open a local DOCX in an explicitly selected editor"
    )
    editor_open.add_argument("document", type=Path)
    editor_open.add_argument("--editor", choices=("word", "wps"), required=True)

    templates = subparsers.add_parser("templates", help="Browse verified local template entries")
    template_commands = templates.add_subparsers(dest="template_command", required=True)
    template_commands.add_parser("list", help="List local catalog templates")
    template_search = template_commands.add_parser("search", help="Search by journal or alias")
    template_search.add_argument("query")
    template_show = template_commands.add_parser("show", help="Show coverage and official sources")
    template_show.add_argument("template_id")

    memory = subparsers.add_parser("memory", help="Browse reusable private local rule packs")
    memory_commands = memory.add_subparsers(dest="memory_command", required=True)
    memory_list = memory_commands.add_parser("list", help="List remembered rule revisions")
    memory_list.add_argument("--root", type=Path, default=Path("local-data/rule-packs"))
    memory_search = memory_commands.add_parser("search", help="Search remembered rules")
    memory_search.add_argument("query")
    memory_search.add_argument("--root", type=Path, default=Path("local-data/rule-packs"))
    memory_show = memory_commands.add_parser("show", help="Verify and show one remembered rule")
    memory_show.add_argument("selector")
    memory_show.add_argument("--root", type=Path, default=Path("local-data/rule-packs"))

    knowledge = subparsers.add_parser(
        "knowledge", help="Use the hash-verified general academic supervision knowledge base"
    )
    knowledge_commands = knowledge.add_subparsers(
        dest="knowledge_command", required=True
    )
    knowledge_commands.add_parser("status", help="Show snapshot coverage and freshness")
    for command_name in ("search", "guide"):
        knowledge_query = knowledge_commands.add_parser(command_name)
        knowledge_query.add_argument("query")
        knowledge_query.add_argument("--limit", type=int, default=8)
        knowledge_query.add_argument("--category")
        knowledge_query.add_argument("--applies-to")
        if command_name == "guide":
            knowledge_query.add_argument("--output", type=Path)
    knowledge_eval = knowledge_commands.add_parser(
        "eval", help="Run frozen retrieval-capability coverage evaluation"
    )
    knowledge_eval.add_argument("--limit", type=int, default=8)
    knowledge_eval.add_argument("--output", type=Path)

    agent = subparsers.add_parser("agent", help="Run the persistent human-in-the-loop agent")
    agent_commands = agent.add_subparsers(dest="agent_command", required=True)

    agent_start = agent_commands.add_parser("start", help="Create and analyze an agent project")
    agent_start.add_argument("document", type=Path)
    agent_start.add_argument("--project", type=Path, required=True)
    source = agent_start.add_mutually_exclusive_group(required=True)
    source.add_argument("--rules", type=Path)
    source.add_argument("--reference", type=Path)
    source.add_argument("--requirements", type=Path)
    source.add_argument("--template")
    source.add_argument("--memory-rule")
    agent_start.add_argument(
        "--requirements-overlay",
        type=Path,
        help="Combine explicit written requirements with --reference",
    )
    agent_start.add_argument("--memory", type=Path, default=Path("local-data/rule-packs"))
    agent_start.add_argument("--pdf", action="store_true")
    agent_start.add_argument(
        "--pdf-provider",
        choices=("auto", "word", "wps"),
        default="auto",
    )

    agent_status = agent_commands.add_parser("status", help="Show current agent state and questions")
    agent_status.add_argument("--project", type=Path, required=True)

    agent_answer = agent_commands.add_parser("answer", help="Answer a pending agent question")
    agent_answer.add_argument("--project", type=Path, required=True)
    agent_answer.add_argument("--question", required=True)
    agent_answer.add_argument("--value", required=True)

    agent_run = agent_commands.add_parser("run", help="Continue the agent until completion or pause")
    agent_run.add_argument("--project", type=Path, required=True)

    agent_next_stage = agent_commands.add_parser(
        "next-stage",
        help="Run one formatting stage and pause for review",
    )
    agent_next_stage.add_argument("--project", type=Path, required=True)

    agent_review_stage = agent_commands.add_parser(
        "review-stage",
        help="Accept or reject the stage output waiting for review",
    )
    agent_review_stage.add_argument("--project", type=Path, required=True)
    stage_decision = agent_review_stage.add_mutually_exclusive_group(required=True)
    stage_decision.add_argument("--accept", action="store_true")
    stage_decision.add_argument("--reject", action="store_true")
    agent_review_stage.add_argument("--note")

    agent_review_final = agent_commands.add_parser(
        "review-final",
        help="Accept or reject the rendered final output of a reference-based project",
    )
    agent_review_final.add_argument("--project", type=Path, required=True)
    final_decision = agent_review_final.add_mutually_exclusive_group(required=True)
    final_decision.add_argument("--accept", action="store_true")
    final_decision.add_argument("--reject", action="store_true")
    agent_review_final.add_argument("--note")

    agent_retry_pdf = agent_commands.add_parser(
        "retry-pdf", help="Retry local Word PDF export and update the agent session"
    )
    agent_retry_pdf.add_argument("--project", type=Path, required=True)
    agent_retry_pdf.add_argument(
        "--provider",
        choices=("auto", "word", "wps"),
    )

    compile_requirements = subparsers.add_parser(
        "compile-requirements",
        help="Compile TXT, Markdown, DOCX, or PDF requirements into a draft rule pack",
    )
    compile_requirements.add_argument("requirements", type=Path)
    compile_requirements.add_argument("--output", type=Path, required=True)
    compile_requirements.add_argument("--report", type=Path, required=True)
    compile_requirements.add_argument("--id", dest="pack_id")
    compile_requirements.add_argument("--name")
    compile_requirements.add_argument("--version", default="1.0.0")

    model = subparsers.add_parser("model", help="Prepare and authorize external model requests")
    model_commands = model.add_subparsers(dest="model_command", required=True)

    model_commands.add_parser(
        "providers", help="List model-provider contracts and credential boundaries"
    )

    model_prepare = model_commands.add_parser(
        "prepare", help="Create a local request preview without sending data"
    )
    model_prepare.add_argument("requirements", type=Path)
    model_prepare.add_argument("--project", type=Path, required=True)
    model_prepare.add_argument(
        "--provider", choices=("openai", "responses-compatible"), required=True
    )
    model_prepare.add_argument("--model", required=True)
    model_prepare.add_argument("--endpoint")

    for command_name in ("status", "approve", "run"):
        command = model_commands.add_parser(command_name)
        command.add_argument("--project", type=Path, required=True)
        command.add_argument("--request", required=True)
        if command_name == "run":
            command.add_argument("--api-key-env")
    model_apply = model_commands.add_parser(
        "apply", help="Merge completed model suggestions into a new draft rule pack"
    )
    model_apply.add_argument("--project", type=Path, required=True)
    model_apply.add_argument("--request", required=True)
    model_apply.add_argument("--rules", type=Path, required=True)
    model_apply.add_argument("--output", type=Path, required=True)
    model_apply.add_argument("--report", type=Path, required=True)
    model_apply.add_argument("--minimum-confidence", type=float, default=0.85)

    research = subparsers.add_parser(
        "research", help="Prepare and run approved public literature metadata searches"
    )
    research_commands = research.add_subparsers(
        dest="research_command", required=True
    )
    research_start = research_commands.add_parser(
        "start", help="Create a local query preview without making network requests"
    )
    research_start.add_argument("idea")
    research_start.add_argument("--project", type=Path, required=True)
    research_start.add_argument(
        "--provider",
        action="append",
        choices=SUPPORTED_RESEARCH_PROVIDERS,
        dest="providers",
    )
    research_start.add_argument(
        "--query",
        action="append",
        dest="queries",
        help="Exact query to preview; repeat for multiple queries",
    )
    research_start.add_argument("--limit", type=int, default=20)
    for command_name in ("status", "approve", "run"):
        research_command = research_commands.add_parser(command_name)
        research_command.add_argument("--project", type=Path, required=True)
    research_import = research_commands.add_parser(
        "import-ris", help="Import a local RIS export without a network request"
    )
    research_import.add_argument("source", type=Path)
    research_import.add_argument("--project", type=Path, required=True)
    research_import.add_argument("--source-label", default="local-ris")
    research_add_document = research_commands.add_parser(
        "add-document", help="Extract a local PDF or DOCX into the local reading library"
    )
    research_add_document.add_argument("source", type=Path)
    research_add_document.add_argument("--project", type=Path, required=True)
    research_add_document.add_argument("--title")
    research_add_document.add_argument("--work-id")
    research_reading_status = research_commands.add_parser(
        "reading-status", help="List hash-verified local full-text documents"
    )
    research_reading_status.add_argument("--project", type=Path, required=True)
    research_evidence = research_commands.add_parser(
        "search-evidence", help="Retrieve local evidence excerpts without network access"
    )
    research_evidence.add_argument("query")
    research_evidence.add_argument("--project", type=Path, required=True)
    research_evidence.add_argument("--limit", type=int, default=12)
    synthesis_prepare = research_commands.add_parser(
        "synthesis-prepare",
        help="Create an exact local preview of evidence excerpts for model synthesis",
    )
    synthesis_prepare.add_argument("--project", type=Path, required=True)
    synthesis_prepare.add_argument("--evidence", required=True)
    synthesis_prepare.add_argument(
        "--provider", choices=("openai", "responses-compatible"), required=True
    )
    synthesis_prepare.add_argument("--model", required=True)
    synthesis_prepare.add_argument("--endpoint")
    synthesis_prepare.add_argument("--max-evidence", type=int, default=8)
    for command_name in ("synthesis-status", "synthesis-approve", "synthesis-run"):
        synthesis_command = research_commands.add_parser(command_name)
        synthesis_command.add_argument("--project", type=Path, required=True)
        synthesis_command.add_argument("--request", required=True)
        if command_name == "synthesis-run":
            synthesis_command.add_argument("--api-key-env")
    synthesis_review = research_commands.add_parser(
        "synthesis-review", help="Accept or reject a completed evidence-bound draft"
    )
    synthesis_review.add_argument("--project", type=Path, required=True)
    synthesis_review.add_argument("--request", required=True)
    synthesis_decision = synthesis_review.add_mutually_exclusive_group(required=True)
    synthesis_decision.add_argument("--accept", action="store_true")
    synthesis_decision.add_argument("--reject", action="store_true")
    synthesis_review.add_argument("--note")

    language = subparsers.add_parser(
        "language", help="Review local typo and terminology candidates without overwriting DOCX"
    )
    language_commands = language.add_subparsers(
        dest="language_command", required=True
    )
    language_prepare = language_commands.add_parser(
        "prepare", help="Create local language candidates without changing the document"
    )
    language_prepare.add_argument("document", type=Path)
    language_prepare.add_argument("--project", type=Path, required=True)
    language_prepare.add_argument("--glossary", type=Path)
    language_status = language_commands.add_parser("status")
    language_status.add_argument("--project", type=Path, required=True)
    language_decide = language_commands.add_parser(
        "decide", help="Accept, reject, or mark one candidate for manual handling"
    )
    language_decide.add_argument("--project", type=Path, required=True)
    language_decide.add_argument("--candidate", required=True)
    language_decision = language_decide.add_mutually_exclusive_group(required=True)
    language_decision.add_argument("--accept", action="store_true")
    language_decision.add_argument("--reject", action="store_true")
    language_decision.add_argument("--manual", action="store_true")
    language_decide.add_argument("--note")
    language_apply = language_commands.add_parser(
        "apply", help="Apply accepted candidates to a new hash-verified DOCX"
    )
    language_apply.add_argument("--project", type=Path, required=True)
    language_paragraphs = language_commands.add_parser(
        "paragraphs", help="List local paragraph keys before selecting model input"
    )
    language_paragraphs.add_argument("--project", type=Path, required=True)
    language_model_prepare = language_commands.add_parser(
        "model-prepare", help="Preview exact paragraphs for optional model candidates"
    )
    language_model_prepare.add_argument("--project", type=Path, required=True)
    language_model_prepare.add_argument(
        "--paragraph", action="append", dest="paragraphs", required=True
    )
    language_model_prepare.add_argument(
        "--provider", choices=("openai", "responses-compatible"), required=True
    )
    language_model_prepare.add_argument("--model", required=True)
    language_model_prepare.add_argument("--endpoint")
    for command_name in (
        "model-status",
        "model-approve",
        "model-run",
        "model-import",
    ):
        language_model_command = language_commands.add_parser(command_name)
        language_model_command.add_argument("--project", type=Path, required=True)
        language_model_command.add_argument("--request", required=True)
        if command_name == "model-run":
            language_model_command.add_argument("--api-key-env")

    evaluation = subparsers.add_parser(
        "evaluation", help="Record a real-task evaluation run without changing Agent capabilities"
    )
    evaluation_commands = evaluation.add_subparsers(
        dest="evaluation_command", required=True
    )
    evaluation_create = evaluation_commands.add_parser(
        "create", help="Freeze a ready baseline for a real task"
    )
    evaluation_create.add_argument("--run", type=Path, required=True)
    evaluation_create.add_argument("--id", required=True)
    evaluation_create.add_argument("--name", required=True)
    evaluation_create.add_argument("--course-task", required=True)
    evaluation_create.add_argument("--repo", type=Path, default=Path.cwd())
    evaluation_create.add_argument("--model")
    evaluation_create.add_argument("--source", type=Path, action="append", default=[])
    for command_name in ("status", "activate", "report", "complete"):
        command = evaluation_commands.add_parser(command_name)
        command.add_argument("--run", type=Path, required=True)
    evaluation_issue = evaluation_commands.add_parser("issue")
    evaluation_issue.add_argument("--run", type=Path, required=True)
    evaluation_issue.add_argument("--category", choices=sorted(ISSUE_CATEGORIES), required=True)
    evaluation_issue.add_argument("--title", required=True)
    evaluation_issue.add_argument("--description", required=True)
    evaluation_issue.add_argument("--severity", choices=sorted(SEVERITIES), default="Medium")
    evaluation_issue.add_argument("--status", choices=sorted(ISSUE_STATUSES), default="candidate")
    evaluation_issue.add_argument("--sub-category", default="")
    evaluation_issue.add_argument("--stage")
    evaluation_update = evaluation_commands.add_parser("update-issue")
    evaluation_update.add_argument("--run", type=Path, required=True)
    evaluation_update.add_argument("--issue", required=True)
    evaluation_update.add_argument("--status", choices=sorted(ISSUE_STATUSES), required=True)
    evaluation_update.add_argument("--note")
    evaluation_intervention = evaluation_commands.add_parser("intervention")
    evaluation_intervention.add_argument("--run", type=Path, required=True)
    evaluation_intervention.add_argument(
        "--type", choices=("confirmation", "correction", "takeover"), default="correction"
    )
    evaluation_intervention.add_argument("--trigger", required=True)
    evaluation_intervention.add_argument("--agent-behavior", required=True)
    evaluation_intervention.add_argument("--human-action", required=True)
    evaluation_intervention.add_argument("--reason", required=True)
    evaluation_intervention.add_argument("--impact", required=True)
    evaluation_intervention.add_argument("--stage")
    evaluation_intervention.add_argument("--issue")
    evaluation_failure = evaluation_commands.add_parser("failure")
    evaluation_failure.add_argument("--run", type=Path, required=True)
    evaluation_failure.add_argument(
        "--category", choices=sorted(FAILURE_CATEGORIES), required=True
    )
    evaluation_failure.add_argument("--title", required=True)
    evaluation_failure.add_argument("--description", required=True)
    evaluation_failure.add_argument("--location", required=True)
    evaluation_failure.add_argument("--recovered", action="store_true")
    evaluation_failure.add_argument("--recovery")
    evaluation_failure.add_argument("--impact", required=True)
    evaluation_failure.add_argument("--stage")
    evaluation_artifact = evaluation_commands.add_parser("artifact")
    evaluation_artifact.add_argument("--run", type=Path, required=True)
    evaluation_artifact.add_argument("path", type=Path)
    evaluation_artifact.add_argument("--kind", required=True)
    evaluation_artifact.add_argument("--stage")
    evaluation_snapshot = evaluation_commands.add_parser("snapshot")
    evaluation_snapshot.add_argument("--run", type=Path, required=True)
    evaluation_snapshot.add_argument("--stage", required=True)
    evaluation_snapshot.add_argument("--completed", action="append", default=[])
    evaluation_snapshot.add_argument("--pending", action="append", default=[])
    evaluation_snapshot.add_argument("--notes", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "desktop":
            from .desktop_app import main as desktop_main

            return desktop_main(args.project)

        if args.command == "workspace":
            from .web_app import main as workspace_main

            return workspace_main(
                args.project,
                browser_mode=args.browser,
                no_open=args.no_open,
                port=args.port,
            )

        if args.command == "evaluation":
            manager = EvaluationManager()
            if args.evaluation_command == "create":
                from .workspace_service import WorkspaceStore, default_workspace_data_root

                workspace_settings = WorkspaceStore(
                    default_workspace_data_root()
                ).get_settings()
                payload = manager.create(
                    args.run,
                    benchmark_id=args.id,
                    name=args.name,
                    course_task=args.course_task,
                    repo_root=args.repo,
                    model=args.model or workspace_settings["default_model"],
                    important_configuration={
                        "privacy_mode": "local_only",
                        "network_policy": "explicit_per_request_approval",
                        "workspace_settings": workspace_settings,
                    },
                    source_files=args.source,
                )
            elif args.evaluation_command == "status":
                payload = manager.summary(args.run)
            elif args.evaluation_command == "activate":
                payload = manager.activate(args.run)
            elif args.evaluation_command == "report":
                report = manager.export_report(args.run)
                payload = {"report_file": str(report), "evaluation": manager.summary(args.run)}
            elif args.evaluation_command == "complete":
                payload = manager.complete(args.run)
            elif args.evaluation_command == "issue":
                payload = manager.add_issue(
                    args.run,
                    category=args.category,
                    title=args.title,
                    description=args.description,
                    severity=args.severity,
                    status=args.status,
                    sub_category=args.sub_category,
                    task_stage=args.stage,
                )
            elif args.evaluation_command == "update-issue":
                payload = manager.update_issue(
                    args.run, args.issue, status=args.status, note=args.note
                )
            elif args.evaluation_command == "intervention":
                payload = manager.add_intervention(
                    args.run,
                    intervention_type=args.type,
                    trigger=args.trigger,
                    agent_behavior=args.agent_behavior,
                    human_action=args.human_action,
                    reason=args.reason,
                    impact=args.impact,
                    task_stage=args.stage,
                    related_issue_id=args.issue,
                )
            elif args.evaluation_command == "failure":
                payload = manager.add_failure(
                    args.run,
                    category=args.category,
                    title=args.title,
                    description=args.description,
                    location=args.location,
                    recovered=args.recovered,
                    recovery=args.recovery,
                    final_impact=args.impact,
                    task_stage=args.stage,
                )
            elif args.evaluation_command == "artifact":
                payload = manager.add_artifact(
                    args.run, path=args.path, kind=args.kind, task_stage=args.stage
                )
            elif args.evaluation_command == "snapshot":
                payload = manager.stage_snapshot(
                    args.run,
                    stage=args.stage,
                    completed=args.completed,
                    pending=args.pending,
                    notes=args.notes,
                )
            else:
                return 2
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0

        if args.command == "learn":
            pack_id = args.pack_id or _slug(args.document.stem)
            name = args.name or args.document.stem
            pack = learn_from_reference_docx(
                args.document, pack_id=pack_id, name=name, version=args.version
            )
            save_rule_pack(pack, args.output)
            print(f"Draft rule pack written to {args.output}")
            return 0

        if args.command == "inspect":
            rules = load_rule_pack(args.rules)
            report = DocxFormatEngine().inspect(args.document, rules)
            _write_json(args.report, report.to_dict())
            print(f"Found {report.issue_count} issue(s); report: {args.report}")
            return 1 if report.issue_count else 0

        if args.command == "fix":
            rules = load_rule_pack(args.rules)
            before, after = DocxFormatEngine().fix(
                args.document,
                args.output,
                rules,
                allow_text_changes=args.fix_characters,
                allow_equation_layout_changes=args.fix_equation_layout,
                allow_structure_changes=args.fix_structure_numbering,
            )
            payload = {
                "before": before.to_dict(),
                "after": after.to_dict(),
                "fixed_issue_count": before.issue_count - after.issue_count,
            }
            _write_json(args.report, payload)
            if args.pdf:
                export_pdf(args.output, args.pdf, provider=args.pdf_provider)
            print(
                f"Fixed {payload['fixed_issue_count']} issue(s); "
                f"{after.issue_count} remain; output: {args.output}"
            )
            has_remaining_error = any(issue.severity == "error" for issue in after.issues)
            return 2 if has_remaining_error else 0

        if args.command == "export-pdf":
            result = export_pdf(args.document, args.output, provider=args.provider)
            print(
                f"PDF written to {result.path} via {result.provider_label} "
                f"({result.page_count} page(s))"
            )
            return 0

        if args.command == "refresh-toc-pages":
            result = refresh_toc_page_numbers(
                args.document, args.output, provider=args.provider
            )
            if args.report:
                _write_json(args.report, result.to_dict())
            print(
                f"TOC page numbers refreshed in {result.path} via "
                f"{result.provider_label} ({result.page_count} page(s))"
            )
            return 0

        if args.command == "benchmark":
            report = run_benchmark(args.manifest, args.output)
            print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
            print(f"Benchmark report: {Path(args.output).resolve() / 'report.md'}")
            return 0 if report["status"] == "passed" else 2

        if args.command == "holdout":
            manager = HoldoutAnnotationManager()
            if args.holdout_command == "init":
                payload = manager.initialize(
                    args.document,
                    args.rules,
                    args.workspace,
                    case_id=args.id,
                    label=args.label,
                    categories=args.category,
                    claim_boundary=args.claim_boundary,
                )
            elif args.holdout_command == "add":
                payload = manager.add_annotation(
                    args.workspace,
                    code=args.code,
                    category=args.category,
                    expected_outcome=args.outcome,
                    location=_holdout_location(args),
                    note=args.note,
                )
            elif args.holdout_command == "remove":
                payload = manager.remove_annotation(
                    args.workspace, args.annotation
                )
            elif args.holdout_command == "status":
                payload = manager.status(args.workspace)
            elif args.holdout_command == "freeze":
                payload = manager.freeze(
                    args.workspace,
                    args.manifest,
                    confirm_clean=args.confirm_clean,
                )
            elif args.holdout_command == "combine":
                payload = manager.combine(
                    args.manifest,
                    args.output,
                    suite_id=args.id,
                    name=args.name,
                    claim_boundary=args.claim_boundary,
                )
            else:
                return 2
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0

        if args.command == "doctor":
            report = collect_doctor_report(args.workspace)
            if args.output:
                write_doctor_report(report, args.output)
            print(format_doctor_report(report))
            return 0 if report["passed"] else 2

        if args.command == "editor":
            if args.editor_command == "active":
                document = get_active_document(args.editor)
                print(json.dumps(document.to_dict(), ensure_ascii=False, indent=2))
                return 0
            if args.editor_command == "open":
                document = open_document_in_editor(args.document, args.editor)
                print(f"Opened {document} in {args.editor}")
                return 0
            return 2

        if args.command == "templates":
            catalog = TemplateCatalog()
            if args.template_command == "list":
                entries = catalog.list()
                payload = [entry.to_dict() for entry in entries]
            elif args.template_command == "search":
                entries = catalog.search(args.query)
                payload = [entry.to_dict() for entry in entries]
            elif args.template_command == "show":
                payload = catalog.get(args.template_id).to_dict()
            else:
                return 2
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0

        if args.command == "memory":
            memory = LocalRuleMemory(args.root)
            if args.memory_command == "list":
                payload = [entry.to_dict() for entry in memory.list()]
            elif args.memory_command == "search":
                payload = [entry.to_dict() for entry in memory.search(args.query)]
            elif args.memory_command == "show":
                entry = memory.get(args.selector)
                payload = entry.to_dict()
                payload["resolved_rule_pack"] = str(memory.rule_pack_path(entry.key))
            else:
                return 2
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0

        if args.command == "knowledge":
            knowledge = AcademicKnowledgeBase()
            if args.knowledge_command == "status":
                payload = knowledge.status()
            elif args.knowledge_command == "search":
                payload = {
                    "query": args.query,
                    "hits": [
                        hit.to_dict(knowledge.sources)
                        for hit in knowledge.search(
                            args.query,
                            limit=args.limit,
                            category=args.category,
                            applies_to=args.applies_to,
                        )
                    ],
                }
            elif args.knowledge_command == "guide":
                payload = knowledge.build_guidance(
                    args.query,
                    limit=args.limit,
                    category=args.category,
                    applies_to=args.applies_to,
                )
                if args.output:
                    _write_json(args.output, payload)
            elif args.knowledge_command == "eval":
                payload = knowledge.evaluate_retrieval(limit=args.limit)
                if args.output:
                    _write_json(args.output, payload)
            else:
                return 2
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            if args.knowledge_command == "eval":
                return 0 if payload["summary"]["scenario_passed"] == payload["summary"]["scenario_count"] else 2
            return 0

        if args.command == "compile-requirements":
            rules, report = RequirementCompiler().compile(
                args.requirements,
                pack_id=args.pack_id,
                name=args.name,
                version=args.version,
            )
            save_rule_pack(rules, args.output)
            save_compilation_report(report, args.report)
            print(
                f"Compiled {len(report.evidence)} evidence item(s), "
                f"{len(report.conflicts)} conflict(s), {len(report.gaps)} clarification(s); "
                f"rules: {args.output}"
            )
            return 1 if report.conflicts or report.gaps else 0

        if args.command == "language":
            manager = LanguageReviewManager()
            if args.language_command == "prepare":
                session = manager.prepare(
                    args.document,
                    args.project,
                    glossary_path=args.glossary,
                )
            elif args.language_command == "status":
                session = manager.load(args.project)
            elif args.language_command == "decide":
                decision = (
                    "accepted"
                    if args.accept
                    else "rejected"
                    if args.reject
                    else "manual"
                )
                session = manager.decide(
                    args.project,
                    args.candidate,
                    decision,
                    note=args.note,
                )
            elif args.language_command == "apply":
                session = manager.apply(args.project)
            elif args.language_command == "paragraphs":
                print(
                    json.dumps(
                        manager.list_paragraphs(args.project),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 0
            elif args.language_command.startswith("model-"):
                model_manager = LanguageModelRequestManager()
                if args.language_command == "model-prepare":
                    request = model_manager.prepare(
                        args.project,
                        args.paragraphs,
                        provider=args.provider,
                        model=args.model,
                        endpoint=args.endpoint,
                    )
                elif args.language_command == "model-status":
                    request = model_manager.load(args.project, args.request)
                elif args.language_command == "model-approve":
                    request = model_manager.approve(args.project, args.request)
                elif args.language_command == "model-run":
                    request = model_manager.execute(
                        args.project,
                        args.request,
                        api_key_env=args.api_key_env,
                    )
                elif args.language_command == "model-import":
                    request = model_manager.import_suggestions(
                        args.project,
                        args.request,
                    )
                else:
                    return 2
                print(
                    json.dumps(
                        model_manager.summary(request),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 0 if request.status not in {"failed", "approval_invalidated"} else 2
            else:
                return 2
            print(json.dumps(manager.summary(session), ensure_ascii=False, indent=2))
            return 0

        if args.command == "model":
            if args.model_command == "providers":
                print(json.dumps(list_provider_profiles(), ensure_ascii=False, indent=2))
                return 0
            manager = ModelRequestManager()
            if args.model_command == "prepare":
                request = manager.prepare(
                    args.requirements,
                    args.project,
                    provider=args.provider,
                    model=args.model,
                    endpoint=args.endpoint,
                )
            elif args.model_command == "status":
                request = manager.load(args.project, args.request)
            elif args.model_command == "approve":
                request = manager.approve(args.project, args.request)
            elif args.model_command == "run":
                request = manager.execute(
                    args.project, args.request, api_key_env=args.api_key_env
                )
            elif args.model_command == "apply":
                request = manager.load(args.project, args.request)
                if request.status != "completed" or not request.suggestions_file:
                    raise RuntimeError("Only completed model requests can be applied")
                rules = load_rule_pack(args.rules)
                suggestions = json.loads(
                    Path(request.suggestions_file).read_text(encoding="utf-8")
                )
                merge_report = ModelRuleMerger().merge(
                    rules,
                    suggestions,
                    request_id=request.id,
                    source_rules=str(args.rules.resolve()),
                    output_rules=str(args.output.resolve()),
                    minimum_confidence=args.minimum_confidence,
                )
                save_rule_pack(rules, args.output)
                save_merge_report(merge_report, args.report)
                print(json.dumps(merge_report.to_dict(), ensure_ascii=False, indent=2))
                return 0
            else:
                return 2
            print(json.dumps(manager.summary(request), ensure_ascii=False, indent=2))
            return 0 if request.status not in {"failed", "approval_invalidated"} else 2

        if args.command == "research":
            manager = ResearchManager()
            if args.research_command == "start":
                session = manager.prepare(
                    args.idea,
                    args.project,
                    providers=args.providers,
                    queries=args.queries,
                    limit=args.limit,
                )
            elif args.research_command == "status":
                session = manager.load(args.project)
            elif args.research_command == "approve":
                session = manager.approve(args.project)
            elif args.research_command == "run":
                session = manager.execute(args.project)
            elif args.research_command == "import-ris":
                session = manager.import_ris(
                    args.project,
                    args.source,
                    source_label=args.source_label,
                )
            elif args.research_command == "add-document":
                document = ReadingLibraryManager().add_document(
                    args.project,
                    args.source,
                    title=args.title,
                    work_id=args.work_id,
                )
                print(json.dumps(document.to_dict(), ensure_ascii=False, indent=2))
                return 0
            elif args.research_command == "reading-status":
                documents = ReadingLibraryManager().list_documents(args.project)
                print(
                    json.dumps(
                        [document.to_dict() for document in documents],
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 0
            elif args.research_command == "search-evidence":
                result = ReadingLibraryManager().search_evidence(
                    args.project,
                    args.query,
                    limit=args.limit,
                )
                print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
                return 0
            elif args.research_command.startswith("synthesis-"):
                synthesis = EvidenceSynthesisManager()
                if args.research_command == "synthesis-prepare":
                    request = synthesis.prepare(
                        args.project,
                        args.evidence,
                        provider=args.provider,
                        model=args.model,
                        endpoint=args.endpoint,
                        max_evidence=args.max_evidence,
                    )
                elif args.research_command == "synthesis-status":
                    request = synthesis.load(args.project, args.request)
                elif args.research_command == "synthesis-approve":
                    request = synthesis.approve(args.project, args.request)
                elif args.research_command == "synthesis-run":
                    request = synthesis.execute(
                        args.project,
                        args.request,
                        api_key_env=args.api_key_env,
                    )
                elif args.research_command == "synthesis-review":
                    request = synthesis.review(
                        args.project,
                        args.request,
                        accepted=args.accept,
                        note=args.note,
                    )
                else:
                    return 2
                print(json.dumps(synthesis.summary(request), ensure_ascii=False, indent=2))
                return 0 if request.status not in {"failed", "approval_invalidated"} else 2
            else:
                return 2
            print(json.dumps(manager.summary(session), ensure_ascii=False, indent=2))
            return 0 if session.state not in {"failed", "approval_invalidated"} else 2

        if args.command == "agent":
            agent = AcademicFormatAgent()
            if args.agent_command == "start":
                rules_path = args.rules
                if args.template:
                    rules_path = TemplateCatalog().rule_pack_path(args.template)
                elif args.memory_rule:
                    rules_path = LocalRuleMemory(args.memory).rule_pack_path(
                        args.memory_rule
                    )
                session = agent.start(
                    args.document,
                    args.project,
                    rules_path=rules_path,
                    reference_path=args.reference,
                    requirements_path=args.requirements_overlay or args.requirements,
                    memory_dir=args.memory,
                    export_pdf=args.pdf,
                    pdf_provider=args.pdf_provider,
                )
            elif args.agent_command == "status":
                session = agent.load(args.project)
            elif args.agent_command == "answer":
                session = agent.answer(args.project, args.question, args.value)
            elif args.agent_command == "run":
                session = agent.run(args.project)
            elif args.agent_command == "next-stage":
                session = agent.run_next_stage(args.project)
            elif args.agent_command == "review-stage":
                session = agent.review_stage(
                    args.project,
                    accepted=args.accept,
                    note=args.note,
                )
            elif args.agent_command == "review-final":
                session = agent.review_final_delivery(
                    args.project,
                    accepted=args.accept,
                    note=args.note,
                )
            elif args.agent_command == "retry-pdf":
                session = agent.retry_pdf_export(
                    args.project,
                    provider=args.provider,
                )
            else:
                return 2
            print(json.dumps(agent.summary(session), ensure_ascii=False, indent=2))
            return 0 if session.state not in {"failed", "needs_attention"} else 2
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def _slug(value: str) -> str:
    cleaned = "-".join(value.lower().split())
    return "".join(character for character in cleaned if character.isalnum() or character == "-")


def _holdout_location(args: argparse.Namespace) -> dict[str, int]:
    mapping = {
        "paragraph": "paragraph_index",
        "run": "run_index",
        "section": "section_index",
        "table": "table_index",
        "row": "row_index",
        "cell": "cell_index",
        "figure": "figure_index",
        "block": "block_index",
    }
    location = {}
    for argument, field in mapping.items():
        value = getattr(args, argument)
        if value is not None:
            if value < 1:
                raise ValueError(f"--{argument} 必须是从 1 开始的正整数")
            location[field] = value - 1
    return location
