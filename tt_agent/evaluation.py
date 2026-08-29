from __future__ import annotations

import hashlib
import json
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


RUN_FILE = "evaluation-run.json"
TRACE_FILE = "evaluation-trace.jsonl"
ISSUES_FILE = "evaluation-issues.json"
INTERVENTIONS_FILE = "evaluation-interventions.json"
FAILURES_FILE = "evaluation-failures.json"
ARTIFACTS_FILE = "evaluation-artifacts.json"
STAGES_FILE = "evaluation-stages.json"
REPORT_DIR = "reports"
BASELINE_MANIFEST_FILE = "baseline-files.json"

ISSUE_CATEGORIES = {
    "REQ",
    "PLAN",
    "RESEARCH",
    "EVIDENCE",
    "FILE",
    "TOOL",
    "CONTEXT",
    "WRITE",
    "CITE",
    "DATA",
    "VALIDATE",
    "DOC",
    "UX",
    "PERF",
    "SYSTEM",
}
ISSUE_STATUSES = {"candidate", "confirmed", "duplicate", "resolved", "wont_fix"}
SEVERITIES = {"Critical", "High", "Medium", "Low"}
FAILURE_CATEGORIES = {
    "Tool Failure",
    "Model Failure",
    "Parsing Failure",
    "File Failure",
    "Citation Failure",
    "Export Failure",
    "Validation Failure",
    "User Rejection",
    "Unknown Failure",
}
DEFAULT_STAGES = [
    "01 Requirement Understanding",
    "02 Research Planning",
    "03 Field Research Preparation",
    "04 Evidence Collection",
    "05 Evidence Organization",
    "06 Case Analysis",
    "07 Additional Research",
    "08 Outline",
    "09 Draft Writing",
    "10 Citation / References",
    "11 Tables / Figures",
    "12 Revision",
    "13 Integrity Check",
    "14 Formatting",
    "15 Export",
    "16 Final Review",
]

_SECRET_KEY = re.compile(
    r"(?:api[_-]?key|access[_-]?token|token|authorization|password|passwd|cookie|secret|credential)",
    re.IGNORECASE,
)
_SECRET_VALUE_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
)
_ARTIFACT_KEYS = {
    "audit_report",
    "candidates_file",
    "compilation_report",
    "final_document",
    "final_pdf",
    "final_report",
    "output_document",
    "plan_file",
    "query_preview_file",
    "report_file",
    "response_file",
    "results_file",
    "suggestions_file",
    "template_preview",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EvaluationManager:
    """Persistent, sidecar evaluation records for a long-running real task.

    This manager stores only observable inputs, outputs, public plans, tool
    summaries, failures, files, artifacts, feedback, and state changes. It has
    no field or API for hidden model reasoning.
    """

    def create(
        self,
        run_dir: str | Path,
        *,
        benchmark_id: str,
        name: str,
        course_task: str,
        repo_root: str | Path,
        model: str | None = None,
        important_configuration: dict[str, Any] | None = None,
        source_files: Iterable[str | Path] | None = None,
        stages: list[str] | None = None,
    ) -> dict[str, Any]:
        root = Path(run_dir).expanduser().resolve()
        if root.exists() and not root.is_dir():
            raise ValueError("Evaluation run path must be a directory")
        root.mkdir(parents=True, exist_ok=True)
        run_path = root / RUN_FILE
        if run_path.exists():
            raise FileExistsError(f"Evaluation run already exists: {run_path}")

        clean_id = " ".join(str(benchmark_id).split())
        clean_name = " ".join(str(name).split())
        clean_task = " ".join(str(course_task).split())
        if not clean_id or not clean_name or not clean_task:
            raise ValueError("Benchmark id, name, and course task are required")

        repository = Path(repo_root).expanduser().resolve()
        baseline = _git_baseline(repository)
        manifest_path = root / BASELINE_MANIFEST_FILE
        manifest = _source_manifest(repository)
        _write_json(manifest_path, manifest)
        baseline["source_manifest_file"] = str(manifest_path)
        baseline["source_tree_sha256"] = _sha256_json(manifest)
        baseline["agent_version"] = _agent_version(repository)
        baseline.update(_prompt_baseline(repository))
        baseline["model"] = " ".join(str(model or "").split()) or None
        baseline["execution_mode"] = (
            "configured_model_with_per_request_approval"
            if baseline["model"]
            else "local_deterministic_until_explicit_model_approval"
        )
        baseline["important_configuration"] = redact(important_configuration or {})

        sources = [_file_record(value) for value in (source_files or [])]
        stage_names = stages or list(DEFAULT_STAGES)
        if not stage_names or any(not str(item).strip() for item in stage_names):
            raise ValueError("Evaluation stages must be non-empty strings")

        now = utc_now()
        payload = {
            "schema_version": "1.0",
            "benchmark_id": clean_id,
            "run_id": str(uuid.uuid4()),
            "name": clean_name,
            "course_task": clean_task,
            "status": "ready",
            "current_stage": stage_names[0],
            "stages": stage_names,
            "baseline": baseline,
            "source_files": sources,
            "files": {
                "trace": str(root / TRACE_FILE),
                "issues": str(root / ISSUES_FILE),
                "interventions": str(root / INTERVENTIONS_FILE),
                "failures": str(root / FAILURES_FILE),
                "artifacts": str(root / ARTIFACTS_FILE),
                "stage_snapshots": str(root / STAGES_FILE),
            },
            "created_at": now,
            "started_at": None,
            "completed_at": None,
            "updated_at": now,
            "baseline_deviations": [],
        }
        _write_json(run_path, payload)
        for filename, kind in (
            (ISSUES_FILE, "issues"),
            (INTERVENTIONS_FILE, "interventions"),
            (FAILURES_FILE, "failures"),
            (ARTIFACTS_FILE, "artifacts"),
            (STAGES_FILE, "stage_snapshots"),
        ):
            _write_json(root / filename, {"schema_version": "1.0", kind: []})
        (root / TRACE_FILE).touch(exist_ok=False)
        return self.summary(root)

    def find_run_root(self, path: str | Path | None) -> Path | None:
        if path is None:
            return None
        current = Path(path).expanduser().resolve()
        if current.is_file():
            current = current.parent
        for candidate in (current, *current.parents):
            if (candidate / RUN_FILE).is_file():
                return candidate
        return None

    def load(self, run_dir: str | Path) -> dict[str, Any]:
        root = self.find_run_root(run_dir)
        if root is None:
            raise FileNotFoundError(Path(run_dir).expanduser().resolve() / RUN_FILE)
        payload = _read_json(root / RUN_FILE)
        if payload.get("schema_version") != "1.0":
            raise RuntimeError("Unsupported evaluation run format")
        if str(payload.get("run_id", "")) != str(uuid.UUID(str(payload["run_id"]))):
            raise RuntimeError("Evaluation run id is invalid")
        return payload

    def summary(self, run_dir: str | Path) -> dict[str, Any]:
        root = self.find_run_root(run_dir)
        if root is None:
            raise FileNotFoundError(Path(run_dir).expanduser().resolve() / RUN_FILE)
        run = self.load(root)
        issues = self._items(root, ISSUES_FILE, "issues")
        interventions = self._items(root, INTERVENTIONS_FILE, "interventions")
        failures = self._items(root, FAILURES_FILE, "failures")
        artifacts = self._items(root, ARTIFACTS_FILE, "artifacts")
        snapshots = self._items(root, STAGES_FILE, "stage_snapshots")
        metrics = _metrics(issues, interventions, failures, snapshots)
        return {
            "run_dir": str(root),
            "run": run,
            "counts": {
                "trace": sum(1 for _ in self.iter_trace(root)),
                "issues": len(issues),
                "candidate_issues": sum(item["status"] == "candidate" for item in issues),
                "confirmed_issues": sum(item["status"] == "confirmed" for item in issues),
                "interventions": len(interventions),
                "failures": len(failures),
                "artifacts": len(artifacts),
                "stage_snapshots": len(snapshots),
            },
            "metrics": metrics,
        }

    def activate(self, run_dir: str | Path) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        if run["status"] != "ready":
            raise RuntimeError(f"Evaluation run cannot start from {run['status']!r}")
        run["status"] = "active"
        run["started_at"] = utc_now()
        self._save_run(root, run)
        self.record_trace(
            root,
            event_type="run_started",
            status="completed",
            summary="Evaluation run activated",
            details={"benchmark_id": run["benchmark_id"]},
        )
        return self.summary(root)

    def complete(self, run_dir: str | Path) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        if run["status"] != "active":
            raise RuntimeError(f"Evaluation run cannot complete from {run['status']!r}")
        run["status"] = "completed"
        run["completed_at"] = utc_now()
        self._save_run(root, run)
        self.record_trace(
            root,
            event_type="run_completed",
            status="completed",
            summary="Evaluation run completed",
        )
        self.export_report(root)
        return self.summary(root)

    def record_trace(
        self,
        run_dir: str | Path,
        *,
        event_type: str,
        status: str,
        summary: str,
        stage: str | None = None,
        details: dict[str, Any] | None = None,
        related_messages: list[str] | None = None,
        related_files: list[str] | None = None,
        related_artifacts: list[str] | None = None,
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        item = {
            "trace_id": f"TR-{uuid.uuid4().hex[:12]}",
            "run_id": run["run_id"],
            "timestamp": utc_now(),
            "event_type": _clean(event_type, 100),
            "task_stage": stage or run["current_stage"],
            "status": _clean(status, 40),
            "summary": _clean(summary, 1000),
            "details": redact(details or {}),
            "related_messages": list(dict.fromkeys(related_messages or [])),
            "related_files": list(dict.fromkeys(related_files or [])),
            "related_artifacts": list(dict.fromkeys(related_artifacts or [])),
        }
        _append_jsonl(root / TRACE_FILE, item)
        return item

    def record_tool_call(
        self,
        run_dir: str | Path,
        *,
        tool_name: str,
        params: dict[str, Any],
        result: Any = None,
        error: Exception | None = None,
        duration_ms: int,
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        safe_params = summarize_value(params)
        input_sha = _sha256_json(safe_params)
        previous = [
            item
            for item in self.iter_trace(root)
            if item.get("event_type") == "tool_call"
            and item.get("details", {}).get("tool_name") == tool_name
            and item.get("details", {}).get("input_sha256") == input_sha
        ]
        item = self.record_trace(
            root,
            event_type="tool_call",
            status="failed" if error else "completed",
            summary=f"{tool_name} {'failed' if error else 'completed'}",
            details={
                "tool_name": tool_name,
                "started_and_finished_in_same_call": True,
                "input_summary": safe_params,
                "input_sha256": input_sha,
                "result_summary": summarize_value(result),
                "duration_ms": max(0, int(duration_ms)),
                "error_type": error.__class__.__name__ if error else None,
                "error": str(error) if error else None,
                "retry": bool(previous),
                "retry_count": len(previous),
            },
        )
        if error is not None:
            self.add_failure(
                root,
                category=_failure_category(tool_name, error),
                task_stage=run["current_stage"],
                title=f"{tool_name} failed",
                description=str(error),
                location=tool_name,
                recovered=False,
                recovery=None,
                final_impact="Unknown until the user path is retried",
                related_tool_calls=[item["trace_id"]],
            )
        else:
            for path, key in _artifact_paths(result):
                self.add_artifact(
                    root,
                    path=path,
                    kind=key,
                    task_stage=run["current_stage"],
                    based_on=[item["trace_id"]],
                    status="current",
                    deduplicate=True,
                )
        return item

    def add_issue(
        self,
        run_dir: str | Path,
        *,
        category: str,
        title: str,
        description: str,
        severity: str = "Medium",
        status: str = "candidate",
        sub_category: str = "",
        task_stage: str | None = None,
        expected_behavior: str = "",
        actual_behavior: str = "",
        evidence: list[dict[str, Any]] | None = None,
        related_messages: list[str] | None = None,
        related_tool_calls: list[str] | None = None,
        related_files: list[str] | None = None,
        related_artifacts: list[str] | None = None,
        frequency: str = "observed_once",
        user_impact: str = "",
        workaround: str = "",
        root_cause_hypothesis: str = "",
        possible_improvement: str = "",
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        _choice(category, ISSUE_CATEGORIES, "issue category")
        _choice(status, ISSUE_STATUSES, "issue status")
        _choice(severity, SEVERITIES, "severity")
        items = self._items(root, ISSUES_FILE, "issues")
        item = {
            "issue_id": _next_id(items, "AA", "issue_id"),
            "run_id": run["run_id"],
            "timestamp": utc_now(),
            "category": category,
            "sub_category": _clean(sub_category, 120),
            "task_stage": task_stage or run["current_stage"],
            "title": _clean(title, 300),
            "description": _clean(description, 5000),
            "expected_behavior": _clean(expected_behavior, 3000),
            "actual_behavior": _clean(actual_behavior, 3000),
            "evidence": redact(evidence or []),
            "related_messages": list(dict.fromkeys(related_messages or [])),
            "related_tool_calls": list(dict.fromkeys(related_tool_calls or [])),
            "related_files": list(dict.fromkeys(related_files or [])),
            "related_artifacts": list(dict.fromkeys(related_artifacts or [])),
            "severity": severity,
            "frequency": _clean(frequency, 120),
            "user_impact": _clean(user_impact, 3000),
            "workaround": _clean(workaround, 3000),
            "root_cause_hypothesis": _clean(root_cause_hypothesis, 3000),
            "possible_improvement": _clean(possible_improvement, 3000),
            "status": status,
            "updated_at": utc_now(),
        }
        items.append(item)
        self._save_items(root, ISSUES_FILE, "issues", items)
        self.record_trace(
            root,
            event_type="issue_recorded",
            status="completed",
            summary=f"{item['issue_id']} recorded as {status}",
            stage=item["task_stage"],
            details={"issue_id": item["issue_id"], "category": category, "severity": severity},
            related_messages=item["related_messages"],
            related_artifacts=item["related_artifacts"],
        )
        return item

    def update_issue(
        self,
        run_dir: str | Path,
        issue_id: str,
        *,
        status: str,
        note: str | None = None,
    ) -> dict[str, Any]:
        root, _run = self._root_and_run(run_dir)
        _choice(status, ISSUE_STATUSES, "issue status")
        items = self._items(root, ISSUES_FILE, "issues")
        item = next((entry for entry in items if entry["issue_id"] == issue_id), None)
        if item is None:
            raise KeyError(f"Unknown issue: {issue_id}")
        item["status"] = status
        item["updated_at"] = utc_now()
        if note:
            item.setdefault("status_notes", []).append(
                {"status": status, "note": _clean(note, 3000), "timestamp": utc_now()}
            )
        self._save_items(root, ISSUES_FILE, "issues", items)
        return item

    def add_intervention(
        self,
        run_dir: str | Path,
        *,
        trigger: str,
        agent_behavior: str,
        human_action: str,
        reason: str,
        impact: str,
        intervention_type: str = "correction",
        task_stage: str | None = None,
        time_cost_minutes: float | None = None,
        related_issue_id: str | None = None,
        related_messages: list[str] | None = None,
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        if intervention_type not in {"confirmation", "correction", "takeover"}:
            raise ValueError("Intervention type must be confirmation, correction, or takeover")
        items = self._items(root, INTERVENTIONS_FILE, "interventions")
        item = {
            "intervention_id": _next_id(items, "HI", "intervention_id"),
            "run_id": run["run_id"],
            "task_stage": task_stage or run["current_stage"],
            "timestamp": utc_now(),
            "intervention_type": intervention_type,
            "trigger": _clean(trigger, 2000),
            "agent_behavior": _clean(agent_behavior, 3000),
            "human_action": _clean(human_action, 3000),
            "reason": _clean(reason, 3000),
            "impact": _clean(impact, 3000),
            "time_cost_minutes": time_cost_minutes,
            "related_issue_id": related_issue_id,
            "related_messages": list(dict.fromkeys(related_messages or [])),
        }
        items.append(item)
        self._save_items(root, INTERVENTIONS_FILE, "interventions", items)
        self.record_trace(
            root,
            event_type="human_intervention",
            status="completed",
            summary=f"{item['intervention_id']} recorded",
            stage=item["task_stage"],
            details={"intervention_id": item["intervention_id"], "type": intervention_type},
            related_messages=item["related_messages"],
        )
        return item

    def add_failure(
        self,
        run_dir: str | Path,
        *,
        category: str,
        title: str,
        description: str,
        location: str,
        recovered: bool,
        recovery: str | None,
        final_impact: str,
        task_stage: str | None = None,
        related_tool_calls: list[str] | None = None,
        related_files: list[str] | None = None,
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        _choice(category, FAILURE_CATEGORIES, "failure category")
        items = self._items(root, FAILURES_FILE, "failures")
        item = {
            "failure_id": _next_id(items, "F", "failure_id"),
            "run_id": run["run_id"],
            "timestamp": utc_now(),
            "category": category,
            "task_stage": task_stage or run["current_stage"],
            "title": _clean(title, 300),
            "description": _clean(description, 5000),
            "location": _clean(location, 500),
            "recovered": bool(recovered),
            "recovery": _clean(recovery or "", 3000) or None,
            "final_impact": _clean(final_impact, 3000),
            "related_tool_calls": list(dict.fromkeys(related_tool_calls or [])),
            "related_files": list(dict.fromkeys(related_files or [])),
        }
        items.append(item)
        self._save_items(root, FAILURES_FILE, "failures", items)
        return item

    def add_artifact(
        self,
        run_dir: str | Path,
        *,
        path: str | Path,
        kind: str,
        task_stage: str | None = None,
        based_on: list[str] | None = None,
        version: str | None = None,
        status: str = "current",
        deduplicate: bool = False,
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        artifact_path = Path(path).expanduser().resolve()
        if not artifact_path.is_file():
            raise FileNotFoundError(artifact_path)
        items = self._items(root, ARTIFACTS_FILE, "artifacts")
        digest = _sha256_file(artifact_path)
        if deduplicate:
            existing = next(
                (
                    item
                    for item in items
                    if item["path"] == str(artifact_path) and item["sha256"] == digest
                ),
                None,
            )
            if existing is not None:
                return existing
        item = {
            "artifact_id": _next_id(items, "ART", "artifact_id"),
            "run_id": run["run_id"],
            "timestamp": utc_now(),
            "task_stage": task_stage or run["current_stage"],
            "kind": _clean(kind, 120),
            "path": str(artifact_path),
            "sha256": digest,
            "size_bytes": artifact_path.stat().st_size,
            "version": version or f"v{1 + sum(item['path'] == str(artifact_path) for item in items)}",
            "based_on": list(dict.fromkeys(based_on or [])),
            "status": _clean(status, 80),
        }
        items.append(item)
        self._save_items(root, ARTIFACTS_FILE, "artifacts", items)
        return item

    def stage_snapshot(
        self,
        run_dir: str | Path,
        *,
        stage: str,
        completed: list[str],
        pending: list[str],
        notes: str = "",
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        if stage not in run["stages"]:
            raise ValueError(f"Unknown evaluation stage: {stage}")
        items = self._items(root, STAGES_FILE, "stage_snapshots")
        issues = self._items(root, ISSUES_FILE, "issues")
        interventions = self._items(root, INTERVENTIONS_FILE, "interventions")
        failures = self._items(root, FAILURES_FILE, "failures")
        artifacts = self._items(root, ARTIFACTS_FILE, "artifacts")
        item = {
            "snapshot_id": _next_id(items, "SS", "snapshot_id"),
            "run_id": run["run_id"],
            "timestamp": utc_now(),
            "task_stage": stage,
            "completed": [_clean(value, 1000) for value in completed],
            "pending": [_clean(value, 1000) for value in pending],
            "failures": [item["failure_id"] for item in failures if item["task_stage"] == stage],
            "candidate_issues": [
                item["issue_id"]
                for item in issues
                if item["task_stage"] == stage and item["status"] == "candidate"
            ],
            "human_intervention_count": sum(
                item["task_stage"] == stage for item in interventions
            ),
            "artifacts": [item["artifact_id"] for item in artifacts if item["task_stage"] == stage],
            "notes": _clean(notes, 5000),
        }
        items.append(item)
        self._save_items(root, STAGES_FILE, "stage_snapshots", items)
        run["current_stage"] = stage
        self._save_run(root, run)
        self.record_trace(
            root,
            event_type="stage_snapshot",
            status="completed",
            summary=f"Snapshot saved for {stage}",
            stage=stage,
            details={"snapshot_id": item["snapshot_id"]},
            related_artifacts=item["artifacts"],
        )
        return item

    def add_baseline_deviation(
        self,
        run_dir: str | Path,
        *,
        reason: str,
        change: str,
        from_commit: str,
        to_commit: str,
    ) -> dict[str, Any]:
        root, run = self._root_and_run(run_dir)
        item = {
            "timestamp": utc_now(),
            "reason": _clean(reason, 3000),
            "change": _clean(change, 5000),
            "from_commit": _clean(from_commit, 100),
            "to_commit": _clean(to_commit, 100),
        }
        run["baseline_deviations"].append(item)
        self._save_run(root, run)
        return item

    def export_report(self, run_dir: str | Path) -> Path:
        root, run = self._root_and_run(run_dir)
        issues = self._items(root, ISSUES_FILE, "issues")
        interventions = self._items(root, INTERVENTIONS_FILE, "interventions")
        failures = self._items(root, FAILURES_FILE, "failures")
        artifacts = self._items(root, ARTIFACTS_FILE, "artifacts")
        snapshots = self._items(root, STAGES_FILE, "stage_snapshots")
        metrics = _metrics(issues, interventions, failures, snapshots)
        report_dir = root / REPORT_DIR
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / f"{run['benchmark_id']}-evaluation-report.md"
        lines = [
            f"# {run['benchmark_id']} Evaluation Report",
            "",
            "## Run",
            "",
            f"- Name: {run['name']}",
            f"- Status: {run['status']}",
            f"- Run ID: {run['run_id']}",
            f"- Course task: {run['course_task']}",
            f"- Current stage: {run['current_stage']}",
            f"- Created: {run['created_at']}",
            f"- Started: {run['started_at'] or 'not started'}",
            f"- Completed: {run['completed_at'] or 'not completed'}",
            "",
            "## Baseline",
            "",
            f"- Git commit: {run['baseline'].get('git_commit') or 'unknown'}",
            f"- Git branch: {run['baseline'].get('git_branch') or 'unknown'}",
            f"- Dirty worktree: {run['baseline'].get('git_dirty')}",
            f"- Source tree SHA-256: {run['baseline'].get('source_tree_sha256')}",
            f"- Agent version: {run['baseline'].get('agent_version')}",
            f"- Prompt version: {run['baseline'].get('prompt_version') or 'unknown'}",
            f"- Model: {run['baseline'].get('model') or 'not configured'}",
            "",
            "## Key Metrics",
            "",
        ]
        lines.extend(f"- {key}: {value}" for key, value in metrics.items())
        lines.extend(["", "## Stage Snapshots", ""])
        if snapshots:
            for item in snapshots:
                lines.extend(
                    [
                        f"### {item['task_stage']} ({item['snapshot_id']})",
                        "",
                        f"- Completed: {'; '.join(item['completed']) or 'none'}",
                        f"- Pending: {'; '.join(item['pending']) or 'none'}",
                        f"- Failures: {', '.join(item['failures']) or 'none'}",
                        f"- Candidate issues: {', '.join(item['candidate_issues']) or 'none'}",
                        f"- Human interventions: {item['human_intervention_count']}",
                        f"- Artifacts: {', '.join(item['artifacts']) or 'none'}",
                        "",
                    ]
                )
        else:
            lines.extend(["No stage snapshots yet.", ""])
        lines.extend(["## Confirmed Issues", ""])
        lines.extend(_issue_markdown(item) for item in issues if item["status"] == "confirmed")
        if not any(item["status"] == "confirmed" for item in issues):
            lines.extend(["No confirmed issues yet.", ""])
        lines.extend(["## Candidate Issues", ""])
        lines.extend(_issue_markdown(item) for item in issues if item["status"] == "candidate")
        if not any(item["status"] == "candidate" for item in issues):
            lines.extend(["No candidate issues yet.", ""])
        lines.extend(["## Human Interventions", ""])
        for item in interventions:
            lines.extend(
                [
                    f"- {item['intervention_id']} [{item['intervention_type']}] "
                    f"{item['human_action']} (stage: {item['task_stage']})",
                ]
            )
        if not interventions:
            lines.append("No human interventions yet.")
        lines.extend(["", "## Failures", ""])
        for item in failures:
            lines.append(
                f"- {item['failure_id']} [{item['category']}] {item['title']}; "
                f"recovered={item['recovered']}; impact={item['final_impact']}"
            )
        if not failures:
            lines.append("No failures yet.")
        lines.extend(["", "## Artifacts", ""])
        for item in artifacts:
            lines.append(
                f"- {item['artifact_id']} [{item['kind']}] {item['path']} "
                f"({item['sha256']})"
            )
        if not artifacts:
            lines.append("No artifacts yet.")
        lines.extend(
            [
                "",
                "## Postmortem",
                "",
                "Postmortem is intentionally evidence-led. Complete this section only after the real course task ends.",
                "",
                "### Agent Strengths",
                "",
                "Pending final evidence review.",
                "",
                "### Failure Clusters and Root Causes",
                "",
                "Pending final evidence review; do not convert individual issues directly into patches.",
                "",
                "### Capability, Architecture, Prompt, Tool, and UX Gaps",
                "",
                "Pending final evidence review.",
                "",
                "### Prioritized Backlog (P0/P1/P2)",
                "",
                "Pending user-reviewed improvement proposal. No Agent changes are authorized by this report.",
                "",
            ]
        )
        report_path.write_text("\n".join(lines), encoding="utf-8")
        return report_path

    def iter_trace(self, run_dir: str | Path) -> Iterable[dict[str, Any]]:
        root = self.find_run_root(run_dir)
        if root is None:
            return []
        path = root / TRACE_FILE
        if not path.is_file():
            return []
        items = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                items.append(json.loads(line))
        return items

    def recent_context(self, run_dir: str | Path, limit: int = 3) -> dict[str, list[str]]:
        root, _run = self._root_and_run(run_dir)
        trace = list(self.iter_trace(root))[-limit:]
        artifacts = self._items(root, ARTIFACTS_FILE, "artifacts")[-limit:]
        return {
            "tool_calls": [item["trace_id"] for item in trace if item["event_type"] == "tool_call"],
            "artifacts": [item["artifact_id"] for item in artifacts],
        }

    @staticmethod
    def detect_issue_category(content: str) -> str:
        compact = "".join(content.casefold().split())
        if any(word in compact for word in ("引用", "参考文献")):
            return "CITE"
        if any(word in compact for word in ("数字哪里来", "编造", "没有依据", "推断当事实")):
            return "EVIDENCE"
        if any(word in compact for word in ("模板", "老师要求", "看漏", "理解错")):
            return "REQ"
        if any(word in compact for word in ("格式", "排版", "页码", "字体")):
            return "DOC"
        if any(word in compact for word in ("忘了", "前面不是", "矛盾")):
            return "CONTEXT"
        return "SYSTEM"

    @staticmethod
    def is_correction(content: str) -> bool:
        compact = "".join(content.casefold().split())
        return any(
            phrase in compact
            for phrase in (
                "不是这个意思",
                "理解错了",
                "这个数字哪里来的",
                "不要自己编",
                "你没看模板",
                "重新检查",
                "这个引用不对",
                "前面不是这么说的",
                "怎么又忘了",
                "这个格式还是错的",
            )
        )

    @staticmethod
    def is_issue_command(content: str) -> bool:
        cleaned = content.strip().casefold()
        return cleaned.startswith("/issue") or "把刚才这个问题记下来" in cleaned

    def _root_and_run(self, run_dir: str | Path) -> tuple[Path, dict[str, Any]]:
        root = self.find_run_root(run_dir)
        if root is None:
            raise FileNotFoundError(Path(run_dir).expanduser().resolve() / RUN_FILE)
        return root, self.load(root)

    def _save_run(self, root: Path, run: dict[str, Any]) -> None:
        run["updated_at"] = utc_now()
        _write_json(root / RUN_FILE, run)

    @staticmethod
    def _items(root: Path, filename: str, key: str) -> list[dict[str, Any]]:
        payload = _read_json(root / filename)
        items = payload.get(key)
        if payload.get("schema_version") != "1.0" or not isinstance(items, list):
            raise RuntimeError(f"Invalid evaluation file: {root / filename}")
        return items

    @staticmethod
    def _save_items(
        root: Path, filename: str, key: str, items: list[dict[str, Any]]
    ) -> None:
        _write_json(root / filename, {"schema_version": "1.0", key: items})


def redact(value: Any, *, key: str = "") -> Any:
    if _SECRET_KEY.search(key):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(item_key): redact(item_value, key=str(item_key)) for item_key, item_value in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item, key=key) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, str):
        cleaned = value
        for pattern in _SECRET_VALUE_PATTERNS:
            cleaned = pattern.sub("[REDACTED]", cleaned)
        return cleaned
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return repr(value)[:1000]


def summarize_value(value: Any, *, depth: int = 0) -> Any:
    value = redact(value)
    if depth >= 4:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            key: summarize_value(item, depth=depth + 1)
            for key, item in list(value.items())[:40]
        }
    if isinstance(value, list):
        return [summarize_value(item, depth=depth + 1) for item in value[:20]]
    if isinstance(value, str) and len(value) > 1000:
        return {
            "character_count": len(value),
            "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest(),
            "preview": value[:300],
        }
    return value


def _metrics(
    issues: list[dict[str, Any]],
    interventions: list[dict[str, Any]],
    failures: list[dict[str, Any]],
    snapshots: list[dict[str, Any]],
) -> dict[str, int | float | None]:
    total_tasks = len(snapshots)
    corrected_stages = {item["task_stage"] for item in interventions if item["intervention_type"] == "correction"}
    without_correction = sum(item["task_stage"] not in corrected_stages for item in snapshots)
    return {
        "Total Major Tasks": total_tasks,
        "Agent Completed Without Correction": without_correction,
        "Human Confirmation Count": sum(item["intervention_type"] == "confirmation" for item in interventions),
        "Human Correction Count": sum(item["intervention_type"] == "correction" for item in interventions),
        "Human Takeover Count": sum(item["intervention_type"] == "takeover" for item in interventions),
        "Tool Failure Count": sum(item["category"] == "Tool Failure" for item in failures),
        "Unsupported Claim Count": sum(
            item["category"] == "EVIDENCE" and item["sub_category"] == "unsupported_claim"
            for item in issues
        ),
        "Citation Error Count": sum(item["category"] == "CITE" for item in issues),
        "Export Failure Count": sum(item["category"] == "Export Failure" for item in failures),
        "Confirmed Issue Count": sum(item["status"] == "confirmed" for item in issues),
        "Autonomy Rate": round(without_correction / total_tasks, 4) if total_tasks else None,
    }


def _issue_markdown(item: dict[str, Any]) -> str:
    return (
        f"### {item['issue_id']} - {item['title']}\n\n"
        f"- Category: {item['category']} / {item['sub_category'] or 'unspecified'}\n"
        f"- Severity: {item['severity']}\n"
        f"- Stage: {item['task_stage']}\n"
        f"- Description: {item['description']}\n"
        f"- Expected: {item['expected_behavior'] or 'not recorded'}\n"
        f"- Actual: {item['actual_behavior'] or 'not recorded'}\n"
        f"- User impact: {item['user_impact'] or 'not recorded'}\n"
    )


def _artifact_paths(value: Any, key: str = "") -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    if isinstance(value, dict):
        for item_key, item_value in value.items():
            found.extend(_artifact_paths(item_value, str(item_key)))
    elif isinstance(value, list):
        for item in value:
            found.extend(_artifact_paths(item, key))
    elif key in _ARTIFACT_KEYS and isinstance(value, str):
        path = Path(value).expanduser()
        if path.is_file():
            found.append((path.resolve(), key))
    return found


def _failure_category(tool_name: str, error: Exception) -> str:
    compact = f"{tool_name} {error}".casefold()
    tool = tool_name.casefold()
    if "pdf" in tool or "export" in tool:
        return "Export Failure"
    if "citation" in compact or "reference" in compact:
        return "Citation Failure"
    if any(word in compact for word in ("file", "document", "library", "path")):
        return "File Failure"
    if isinstance(error, (FileNotFoundError, PermissionError, OSError)):
        return "File Failure"
    if isinstance(error, (ValueError, TypeError, json.JSONDecodeError)):
        return "Parsing Failure"
    if "model" in compact or "planner" in compact:
        return "Model Failure"
    return "Tool Failure"


def _git_baseline(repo_root: Path) -> dict[str, Any]:
    def run(*args: str) -> str | None:
        try:
            result = subprocess.run(
                ["git", *args],
                cwd=repo_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout.strip() if result.returncode == 0 else None

    commit = run("rev-parse", "HEAD")
    branch = run("branch", "--show-current")
    status = run("status", "--porcelain=v1", "--untracked-files=all")
    diff = run("diff", "--binary", "HEAD")
    return {
        "repo_root": str(repo_root),
        "git_commit": commit,
        "git_branch": branch,
        "git_dirty": bool(status),
        "git_status": status.splitlines() if status else [],
        "git_diff_sha256": hashlib.sha256((diff or "").encode("utf-8")).hexdigest(),
        "captured_at": utc_now(),
    }


def _source_manifest(repo_root: Path) -> dict[str, Any]:
    roots = [
        repo_root / "tt_agent",
        repo_root / "tests",
        repo_root / "frontend" / "src",
        repo_root / "scripts",
    ]
    direct = [repo_root / "pyproject.toml", repo_root / "README.md", repo_root / "AGENTS.md"]
    paths = [path for path in direct if path.is_file()]
    for root in roots:
        if root.is_dir():
            paths.extend(path for path in root.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    records = [
        {
            "path": path.relative_to(repo_root).as_posix(),
            "sha256": _sha256_file(path),
            "size_bytes": path.stat().st_size,
        }
        for path in sorted(set(paths))
    ]
    return {"schema_version": "1.0", "file_count": len(records), "files": records}


def _agent_version(repo_root: Path) -> str:
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.is_file():
        return "unknown"
    match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else "unknown"


def _prompt_baseline(repo_root: Path) -> dict[str, Any]:
    """Freeze the prompt-bearing policy files without storing prompt contents."""
    candidates = (
        "tt_agent/agent.py",
        "tt_agent/chat_planner.py",
        "tt_agent/evidence_synthesis.py",
        "tt_agent/language_model.py",
        "tt_agent/model_gateway.py",
    )
    records = []
    for relative in candidates:
        path = repo_root / Path(relative)
        if path.is_file():
            records.append({"path": relative, "sha256": _sha256_file(path)})
    return {
        "prompt_version": _sha256_json(records),
        "prompt_files": records,
    }


def _file_record(path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    return {
        "path": str(source),
        "suffix": source.suffix.casefold(),
        "sha256": _sha256_file(source),
        "size_bytes": source.stat().st_size,
        "last_modified": datetime.fromtimestamp(source.stat().st_mtime, timezone.utc).isoformat(),
    }


def _next_id(items: list[dict[str, Any]], prefix: str, key: str) -> str:
    highest = 0
    for item in items:
        match = re.fullmatch(rf"{re.escape(prefix)}-(\d+)", str(item.get(key, "")))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}-{highest + 1:03d}"


def _choice(value: str, allowed: set[str], label: str) -> None:
    if value not in allowed:
        raise ValueError(f"Unsupported {label}: {value}")


def _clean(value: str, maximum: int) -> str:
    cleaned = " ".join(str(value).split())
    if len(cleaned) > maximum:
        raise ValueError(f"Value cannot exceed {maximum} characters")
    return cleaned


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_json(value: Any) -> str:
    content = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"JSON file must contain an object: {path}")
    return payload


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(line)
        stream.flush()
