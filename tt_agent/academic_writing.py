from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SESSION_FILE = "academic-writing-session.json"
EVIDENCE_FILE = "evidence-context.json"
PLAN_FILE = "writing-plan.json"
SECTIONS_DIR = "sections"
REVIEW_FILE = "full-review.json"
REPORT_FILE = "report.md"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _clean_text(value: Any, field: str) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise ValueError(f"{field} cannot be empty")
    return text


def _count_content_characters(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


class AcademicWritingManager:
    """Persistent evidence-first academic writing project.

    Model generation is deliberately external to this manager. Drafts enter through
    structured, evidence-bound section artifacts and are rejected when they cite an
    unknown evidence or reference identifier.
    """

    def create(
        self,
        project_dir: str | Path,
        *,
        parent_run_id: str,
        title: str,
        target_characters: int,
        minimum_characters: int = 0,
        model_provider: str,
        model: str,
        execution_mode: str,
    ) -> dict[str, Any]:
        project = Path(project_dir).resolve()
        project.mkdir(parents=True, exist_ok=False)
        if target_characters < 1:
            raise ValueError("target_characters must be positive")
        if minimum_characters < 0 or minimum_characters > target_characters:
            raise ValueError("minimum_characters must be between 0 and target_characters")
        session = {
            "schema_version": "1.0",
            "project_type": "academic_writing",
            "project_dir": str(project),
            "parent_run_id": _clean_text(parent_run_id, "parent_run_id"),
            "title": _clean_text(title, "title"),
            "target_characters": int(target_characters),
            "minimum_characters": int(minimum_characters),
            "model_provider": _clean_text(model_provider, "model_provider"),
            "model": _clean_text(model, "model"),
            "execution_mode": _clean_text(execution_mode, "execution_mode"),
            "status": "created",
            "created_at": _now(),
            "updated_at": _now(),
            "content_status": "not_started",
        }
        _write_json(project / SESSION_FILE, session)
        return session

    def load(self, project_dir: str | Path) -> dict[str, Any]:
        project = Path(project_dir).resolve()
        session_path = project / SESSION_FILE
        if not session_path.is_file():
            raise FileNotFoundError(session_path)
        session = _load_json(session_path)
        if session.get("project_type") != "academic_writing":
            raise RuntimeError("Unsupported academic writing session")
        return session

    def import_evidence(self, project_dir: str | Path, index_file: str | Path) -> dict[str, Any]:
        project = Path(self.load(project_dir)["project_dir"])
        source = Path(index_file).resolve()
        payload = _load_json(source)
        records = payload.get("evidence")
        references = payload.get("references")
        if not isinstance(records, list) or not records:
            raise ValueError("evidence index must contain a non-empty evidence list")
        if not isinstance(references, list):
            raise ValueError("evidence index references must be a list")
        ids: set[str] = set()
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("evidence record must be an object")
            evidence_id = _clean_text(record.get("evidence_id"), "evidence_id")
            if evidence_id in ids:
                raise ValueError(f"duplicate evidence_id: {evidence_id}")
            ids.add(evidence_id)
            if record.get("kind") not in {
                "FACT",
                "OBSERVATION",
                "ANALYSIS",
                "INFERENCE",
                "UNKNOWN",
                "GAP",
            }:
                raise ValueError(f"invalid evidence kind for {evidence_id}")
            _clean_text(record.get("statement"), f"statement for {evidence_id}")
            source_path = record.get("source_path")
            if source_path:
                resolved = Path(source_path).resolve()
                if not resolved.is_file():
                    raise FileNotFoundError(resolved)
                expected = record.get("source_sha256")
                if expected and _sha256(resolved) != expected:
                    raise RuntimeError(f"source hash mismatch: {evidence_id}")
        ref_ids = [_clean_text(item.get("reference_id"), "reference_id") for item in references]
        if len(ref_ids) != len(set(ref_ids)):
            raise ValueError("reference ids must be unique")
        imported = {
            "schema_version": "1.0",
            "source_index": str(source),
            "source_index_sha256": _sha256(source),
            "evidence": records,
            "references": references,
            "imported_at": _now(),
        }
        _write_json(project / EVIDENCE_FILE, imported)
        self._update(project, status="evidence_ready")
        return imported

    def set_plan(self, project_dir: str | Path, plan_file: str | Path) -> dict[str, Any]:
        project = Path(self.load(project_dir)["project_dir"])
        evidence = self._evidence(project)
        allowed = {item["evidence_id"] for item in evidence["evidence"]}
        plan = _load_json(Path(plan_file).resolve())
        spine = plan.get("spine")
        if not isinstance(spine, dict):
            raise ValueError("writing plan must contain a manuscript spine")
        for field_name in ("central_problem", "specific_gap"):
            _clean_text(spine.get(field_name), f"spine.{field_name}")
        contributions = spine.get("contributions")
        if not isinstance(contributions, list) or not contributions:
            raise ValueError("spine.contributions must be a non-empty list")
        for index, contribution in enumerate(contributions, start=1):
            _clean_text(contribution, f"spine.contributions[{index}]")
        evidence_chain = spine.get("evidence_chain")
        if not isinstance(evidence_chain, list) or not evidence_chain:
            raise ValueError("spine.evidence_chain must be a non-empty list")
        unknown_spine_evidence = set(evidence_chain) - allowed
        if unknown_spine_evidence:
            raise RuntimeError(
                f"spine cites unknown evidence: {sorted(unknown_spine_evidence)[0]}"
            )
        forbidden = spine.get("forbidden_overclaims")
        if not isinstance(forbidden, list) or not forbidden:
            raise ValueError("spine.forbidden_overclaims must be a non-empty list")
        for index, boundary in enumerate(forbidden, start=1):
            _clean_text(boundary, f"spine.forbidden_overclaims[{index}]")
        sections = plan.get("sections")
        if not isinstance(sections, list) or not sections:
            raise ValueError("writing plan must contain sections")
        seen: set[str] = set()
        for section in sections:
            section_id = _clean_text(section.get("section_id"), "section_id")
            if section_id in seen:
                raise ValueError(f"duplicate section_id: {section_id}")
            seen.add(section_id)
            _clean_text(section.get("title"), f"title for {section_id}")
            for claim in section.get("claims", []):
                unknown = set(claim.get("evidence_ids", [])) - allowed
                if unknown:
                    raise RuntimeError(f"plan cites unknown evidence: {sorted(unknown)[0]}")
        plan["source_file"] = str(Path(plan_file).resolve())
        plan["source_sha256"] = _sha256(Path(plan_file).resolve())
        plan["accepted_at"] = _now()
        _write_json(project / PLAN_FILE, plan)
        self._update(project, status="planned", content_status="planned")
        return plan

    def add_section(self, project_dir: str | Path, section_file: str | Path) -> dict[str, Any]:
        project = Path(self.load(project_dir)["project_dir"])
        evidence = self._evidence(project)
        plan = _load_json(project / PLAN_FILE)
        allowed_evidence = {item["evidence_id"] for item in evidence["evidence"]}
        evidence_kinds = {
            item["evidence_id"]: item["kind"] for item in evidence["evidence"]
        }
        allowed_refs = {item["reference_id"] for item in evidence["references"]}
        planned = {item["section_id"]: item for item in plan["sections"]}
        section = _load_json(Path(section_file).resolve())
        section_id = _clean_text(section.get("section_id"), "section_id")
        if section_id not in planned:
            raise RuntimeError(f"section is not in accepted plan: {section_id}")
        section["title"] = _clean_text(
            section.get("title") or planned[section_id].get("title"),
            f"title for {section_id}",
        )
        paragraphs = section.get("paragraphs")
        if not isinstance(paragraphs, list) or not paragraphs:
            raise ValueError("section paragraphs must be a non-empty list")
        for index, paragraph in enumerate(paragraphs, start=1):
            _clean_text(paragraph.get("text"), f"paragraph {index} text")
            kind = paragraph.get("kind")
            if kind not in {
                "FACT",
                "OBSERVATION",
                "ANALYSIS",
                "INFERENCE",
                "UNKNOWN",
                "LIMITATION",
            }:
                raise ValueError(f"invalid paragraph kind at {section_id}:{index}")
            evidence_ids = paragraph.get("evidence_ids", [])
            if kind not in {"LIMITATION", "UNKNOWN"} and not evidence_ids:
                raise RuntimeError(f"paragraph lacks evidence at {section_id}:{index}")
            unknown_evidence = set(evidence_ids) - allowed_evidence
            if unknown_evidence:
                raise RuntimeError(f"section cites unknown evidence: {sorted(unknown_evidence)[0]}")
            cited_kinds = {evidence_kinds[item] for item in evidence_ids}
            if kind == "FACT" and "FACT" not in cited_kinds:
                raise RuntimeError(
                    f"FACT paragraph lacks FACT evidence at {section_id}:{index}"
                )
            if kind == "OBSERVATION" and "OBSERVATION" not in cited_kinds:
                raise RuntimeError(
                    f"OBSERVATION paragraph lacks OBSERVATION evidence at {section_id}:{index}"
                )
            if kind in {"ANALYSIS", "INFERENCE"} and cited_kinds <= {"GAP", "UNKNOWN"}:
                raise RuntimeError(
                    f"{kind} paragraph lacks usable evidence at {section_id}:{index}"
                )
            unknown_refs = set(paragraph.get("reference_ids", [])) - allowed_refs
            if unknown_refs:
                raise RuntimeError(f"section cites unknown reference: {sorted(unknown_refs)[0]}")
        section["source_file"] = str(Path(section_file).resolve())
        section["source_sha256"] = _sha256(Path(section_file).resolve())
        section["content_characters"] = _count_content_characters(
            "\n".join(item["text"] for item in paragraphs)
        )
        section["accepted_at"] = _now()
        _write_json(project / SECTIONS_DIR / f"{section_id}.json", section)
        self._update(project, status="writing", content_status="drafting")
        return section

    def review(self, project_dir: str | Path) -> dict[str, Any]:
        project = Path(self.load(project_dir)["project_dir"])
        session = self.load(project)
        plan = _load_json(project / PLAN_FILE)
        evidence = self._evidence(project)
        section_files = sorted((project / SECTIONS_DIR).glob("*.json"))
        sections = [_load_json(path) for path in section_files]
        expected = [item["section_id"] for item in plan["sections"]]
        actual = [item["section_id"] for item in sections]
        missing_sections = [item for item in expected if item not in actual]
        combined = "\n".join(p["text"] for s in sections for p in s["paragraphs"])
        total = _count_content_characters(combined)
        used_evidence = {eid for s in sections for p in s["paragraphs"] for eid in p.get("evidence_ids", [])}
        used_refs = {rid for s in sections for p in s["paragraphs"] for rid in p.get("reference_ids", [])}
        all_evidence = {item["evidence_id"] for item in evidence["evidence"]}
        all_refs = {item["reference_id"] for item in evidence["references"]}
        failures: list[str] = []
        if missing_sections:
            failures.append("missing_sections")
        minimum = int(session.get("minimum_characters", 0))
        if total < minimum:
            failures.append("content_below_project_minimum")
        if total < int(session["target_characters"] * 0.9):
            failures.append("content_below_project_target_tolerance")
        if used_evidence - all_evidence:
            failures.append("unknown_evidence")
        if used_refs - all_refs:
            failures.append("unknown_references")
        report = {
            "schema_version": "1.0",
            "status": "CONTENT_READY" if not failures else "REVISION_REQUIRED",
            "reviewed_at": _now(),
            "expected_sections": expected,
            "actual_sections": actual,
            "missing_sections": missing_sections,
            "content_characters": total,
            "target_characters": session["target_characters"],
            "minimum_characters": minimum,
            "used_evidence_ids": sorted(used_evidence),
            "used_reference_ids": sorted(used_refs),
            "failures": failures,
        }
        _write_json(project / REVIEW_FILE, report)
        self._render_markdown(project, session, sections, evidence, report)
        self._update(
            project,
            status="content_ready" if not failures else "revision_required",
            content_status=report["status"],
        )
        return report

    def status(self, project_dir: str | Path) -> dict[str, Any]:
        project = Path(self.load(project_dir)["project_dir"])
        session = self.load(project)
        return {
            "session": session,
            "evidence_ready": (project / EVIDENCE_FILE).is_file(),
            "plan_ready": (project / PLAN_FILE).is_file(),
            "sections": [path.stem for path in sorted((project / SECTIONS_DIR).glob("*.json"))]
            if (project / SECTIONS_DIR).is_dir()
            else [],
            "review": _load_json(project / REVIEW_FILE) if (project / REVIEW_FILE).is_file() else None,
            "report_file": str(project / REPORT_FILE) if (project / REPORT_FILE).is_file() else None,
        }

    def _evidence(self, project: Path) -> dict[str, Any]:
        path = project / EVIDENCE_FILE
        if not path.is_file():
            raise RuntimeError("evidence context is not ready")
        return _load_json(path)

    def _update(self, project: Path, **changes: Any) -> None:
        session = self.load(project)
        session.update(changes)
        session["updated_at"] = _now()
        _write_json(project / SESSION_FILE, session)

    def _render_markdown(
        self,
        project: Path,
        session: dict[str, Any],
        sections: list[dict[str, Any]],
        evidence: dict[str, Any],
        review: dict[str, Any],
    ) -> None:
        lines = [f"# {session['title']}", ""]
        for section in sections:
            lines.extend([f"## {section['title']}", ""])
            for paragraph in section["paragraphs"]:
                lines.extend([paragraph["text"], ""])
        used = set(review["used_reference_ids"])
        lines.extend(["## 参考文献", ""])
        for item in evidence["references"]:
            if item["reference_id"] in used:
                lines.append(item["formatted"])
        lines.append("")
        (project / REPORT_FILE).write_text("\n".join(lines), encoding="utf-8")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m tt_agent.academic_writing")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("--project", required=True)
    create.add_argument("--parent-run", required=True)
    create.add_argument("--title", required=True)
    create.add_argument("--target-characters", type=int, default=6000)
    create.add_argument("--minimum-characters", type=int, default=0)
    create.add_argument("--provider", default="openai")
    create.add_argument("--model", default="gpt-5.6")
    create.add_argument("--execution-mode", default="responses_api")
    ingest = commands.add_parser("import-evidence")
    ingest.add_argument("--project", required=True)
    ingest.add_argument("--index", required=True)
    plan = commands.add_parser("set-plan")
    plan.add_argument("--project", required=True)
    plan.add_argument("--input", required=True)
    section = commands.add_parser("add-section")
    section.add_argument("--project", required=True)
    section.add_argument("--input", required=True)
    review = commands.add_parser("review")
    review.add_argument("--project", required=True)
    status = commands.add_parser("status")
    status.add_argument("--project", required=True)
    return parser


def main() -> None:
    args = _parser().parse_args()
    manager = AcademicWritingManager()
    if args.command == "create":
        result = manager.create(
            args.project,
            parent_run_id=args.parent_run,
            title=args.title,
            target_characters=args.target_characters,
            minimum_characters=args.minimum_characters,
            model_provider=args.provider,
            model=args.model,
            execution_mode=args.execution_mode,
        )
    elif args.command == "import-evidence":
        result = manager.import_evidence(args.project, args.index)
    elif args.command == "set-plan":
        result = manager.set_plan(args.project, args.input)
    elif args.command == "add-section":
        result = manager.add_section(args.project, args.input)
    elif args.command == "review":
        result = manager.review(args.project)
    else:
        result = manager.status(args.project)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
