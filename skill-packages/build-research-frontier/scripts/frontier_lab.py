#!/usr/bin/env python3
"""Deterministic local controller for the build-research-frontier Skill.

This program never performs network access. It binds query previews to approvals,
normalizes records, creates immutable candidate snapshots, validates evidence
contracts, records consented feedback, and proposes (but never releases) Skill
iterations.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


SCHEMA_VERSION = "1.0"
SKILL_VERSION = "0.1.0"
RECORD_TYPES = {"paper", "dataset", "experiment", "survey", "book", "software", "standard", "resource"}
REVIEW_DEPTHS = {"metadata_only", "abstract_checked", "fulltext_checked", "user_imported_fulltext"}
ROLES = {"recent_core", "foundation", "method", "data", "benchmark", "replication", "contradiction", "negative", "context"}
ACCESS = {"open", "metadata_only", "paywalled", "user_supplied", "unknown"}
FEEDBACK_DIMS = (
    "frontier_coverage",
    "source_quality",
    "traceability",
    "contradiction_coverage",
    "actionability",
    "noise_control",
)
CANONICAL_FILES = ("direction.json", "query-preview.json", "approval.json", "execution.json", "records.jsonl", "claims.jsonl", "gaps.jsonl")


class FrontierError(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FrontierError(f"Missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise FrontierError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise FrontierError(f"Expected JSON object: {path}")
    return value


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise FrontierError(f"Invalid JSONL at {path}:{line_no}: {exc}") from exc
        if not isinstance(value, dict):
            raise FrontierError(f"Expected object at {path}:{line_no}")
        rows.append(value)
    return rows


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(payload, encoding="utf-8")
    temp.replace(path)


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(payload, encoding="utf-8")
    temp.replace(path)


def append_jsonl(path: Path, value: dict[str, Any]) -> None:
    rows = read_jsonl(path)
    rows.append(value)
    write_jsonl(path, rows)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def file_hash(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def slugify(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not text:
        text = "direction-" + sha256_bytes(value.encode("utf-8"))[:10]
    return text[:80]


def require_project(project: Path) -> dict[str, Any]:
    direction = read_json(project / "direction.json")
    if direction.get("schema_version") != SCHEMA_VERSION:
        raise FrontierError(f"Unsupported direction schema: {direction.get('schema_version')}")
    return direction


def default_preview(direction: str, recent_months: int) -> dict[str, Any]:
    queries = [
        {"lane": "orientation", "query": direction, "content_depth": "metadata_and_abstract"},
        {"lane": "artifacts", "query": f"{direction} dataset benchmark code", "content_depth": "metadata"},
        {"lane": "adversarial", "query": f"{direction} failure limitation replication negative results", "content_depth": "metadata_and_abstract"},
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "direction": direction,
        "created_at": now(),
        "network_required": True,
        "recent_months": recent_months,
        "queries": queries,
        "sources": [
            {"name": "Crossref/OpenAlex or equivalent", "purpose": "metadata and citation discovery", "limit": 100},
            {"name": "official venue/repository pages", "purpose": "primary verification", "limit": 50},
            {"name": "official data/code repositories", "purpose": "artifact verification", "limit": 50},
        ],
        "intended_storage": "metadata, identifiers, hashes, and original paraphrases",
        "blocked_actions": ["authenticated scraping", "paywall bypass", "unlicensed bulk full-text download"],
        "stopping_rules": ["10-20 paper core spans required roles", "all planned evidence lanes attempted", "uncovered lanes recorded"],
    }


def init_project(args: argparse.Namespace) -> dict[str, Any]:
    if not args.direction.strip():
        raise FrontierError("Direction must not be empty")
    root = Path(args.root).resolve()
    direction_id = args.direction_id or slugify(args.direction)
    project = root / direction_id
    if project.exists() and any(project.iterdir()):
        raise FrontierError(f"Refusing to initialize non-empty direction folder: {project}")
    for folder in ("feedback", "candidates", "reports", "snapshots", "releases"):
        (project / folder).mkdir(parents=True, exist_ok=True)
    direction = {
        "schema_version": SCHEMA_VERSION,
        "direction_id": direction_id,
        "direction": args.direction.strip(),
        "working_definition": args.definition or "",
        "inclusions": args.include or [],
        "exclusions": args.exclude or [],
        "recent_months": args.recent_months,
        "created_at": now(),
        "status": "local_preparation",
    }
    write_json(project / "direction.json", direction)
    preview = read_json(Path(args.preview)) if args.preview else default_preview(args.direction.strip(), args.recent_months)
    preview["schema_version"] = SCHEMA_VERSION
    preview["direction"] = args.direction.strip()
    preview["updated_at"] = now()
    write_json(project / "query-preview.json", preview)
    for name in ("records.jsonl", "claims.jsonl", "gaps.jsonl", "lineage.jsonl", "feedback/events.jsonl"):
        write_jsonl(project / name, [])
    return {"project": str(project), "direction_id": direction_id, "preview_sha256": file_hash(project / "query-preview.json"), "network_executed": False}


def set_preview(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    direction = require_project(project)
    preview = read_json(Path(args.input))
    preview["schema_version"] = SCHEMA_VERSION
    preview["direction"] = direction["direction"]
    preview["updated_at"] = now()
    write_json(project / "query-preview.json", preview)
    approval = project / "approval.json"
    if approval.exists():
        approval.unlink()
    execution = project / "execution.json"
    if execution.exists():
        execution.unlink()
    direction["status"] = "local_preparation"
    write_json(project / "direction.json", direction)
    return {"project": str(project), "preview_sha256": file_hash(project / "query-preview.json"), "approval_invalidated": True}


def approve_preview(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    direction = require_project(project)
    preview = read_json(project / "query-preview.json")
    approval = {
        "schema_version": SCHEMA_VERSION,
        "direction_id": direction["direction_id"],
        "preview_sha256": file_hash(project / "query-preview.json"),
        "approved_at": now(),
        "actor": args.actor,
        "scope": "execute only the exact query preview",
        "one_time": True,
    }
    write_json(project / "approval.json", approval)
    direction["status"] = "network_approved" if preview.get("network_required", True) else "local_import_ready"
    write_json(project / "direction.json", direction)
    return approval


def approval_valid(project: Path) -> tuple[bool, str]:
    preview = read_json(project / "query-preview.json")
    if not preview.get("network_required", True):
        return True, "network_not_required"
    approval_path = project / "approval.json"
    if not approval_path.exists():
        return False, "missing approval"
    approval = read_json(approval_path)
    if approval.get("preview_sha256") != file_hash(project / "query-preview.json"):
        return False, "preview changed after approval"
    return True, "approved"


def begin_execution(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    direction = require_project(project)
    valid, reason = approval_valid(project)
    if not valid:
        raise FrontierError(f"Cannot begin network execution: {reason}")
    preview_hash = file_hash(project / "query-preview.json")
    execution_path = project / "execution.json"
    if execution_path.exists():
        existing = read_json(execution_path)
        if existing.get("preview_sha256") == preview_hash:
            return {**existing, "reused": True}
        raise FrontierError("Existing execution is bound to a different preview")
    execution = {
        "schema_version": SCHEMA_VERSION,
        "direction_id": direction["direction_id"],
        "preview_sha256": preview_hash,
        "started_at": now(),
        "status": "network_execution_started",
    }
    write_json(execution_path, execution)
    approval = read_json(project / "approval.json")
    approval["consumed_at"] = execution["started_at"]
    write_json(project / "approval.json", approval)
    direction["status"] = "network_execution_started"
    write_json(project / "direction.json", direction)
    return execution


def execution_valid(project: Path) -> tuple[bool, str]:
    preview = read_json(project / "query-preview.json")
    if not preview.get("network_required", True):
        return True, "network_not_required"
    execution_path = project / "execution.json"
    if not execution_path.exists():
        return False, "network execution not started"
    execution = read_json(execution_path)
    if execution.get("preview_sha256") != file_hash(project / "query-preview.json"):
        return False, "query preview changed after execution started"
    return True, "execution bound to approved preview"


def validate_record(record: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    required = ("record_id", "record_type", "title", "canonical_url", "source_name", "evidence_tier", "review_depth", "frontier_roles", "access_status", "license_status", "summary", "evidence_refs", "limitations", "provenance")
    for field in required:
        if field not in record:
            errors.append(f"missing {field}")
    if record.get("record_type") not in RECORD_TYPES:
        errors.append("invalid record_type")
    if record.get("review_depth") not in REVIEW_DEPTHS:
        errors.append("invalid review_depth")
    if record.get("access_status") not in ACCESS:
        errors.append("invalid access_status")
    tier = record.get("evidence_tier")
    if not isinstance(tier, int) or not 1 <= tier <= 5:
        errors.append("evidence_tier must be 1-5")
    roles = record.get("frontier_roles")
    if not isinstance(roles, list) or not roles or any(role not in ROLES for role in roles):
        errors.append("frontier_roles must be a non-empty valid list")
    if (
        record.get("review_depth") in {"fulltext_checked", "user_imported_fulltext"}
        and record.get("license_status") == "unknown"
        and record.get("access_status") != "user_supplied"
    ):
        errors.append("full-text review requires known license/access basis")
    for field in ("evidence_refs", "limitations"):
        if field in record and not isinstance(record[field], list):
            errors.append(f"{field} must be a list")
    return errors


def ingest(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    require_project(project)
    valid, reason = execution_valid(project)
    if not valid:
        raise FrontierError(f"Cannot ingest findings: {reason}")
    incoming = read_jsonl(Path(args.input))
    if not incoming:
        raise FrontierError("Input JSONL has no records")
    seen: set[str] = set()
    errors: list[str] = []
    for index, record in enumerate(incoming, 1):
        record_errors = validate_record(record)
        record_id = str(record.get("record_id", ""))
        if record_id in seen:
            record_errors.append("duplicate record_id in input")
        seen.add(record_id)
        errors.extend(f"record {index} ({record_id or '?'}): {message}" for message in record_errors)
    if errors:
        raise FrontierError("Record validation failed:\n" + "\n".join(errors))
    existing = {row["record_id"]: row for row in read_jsonl(project / "records.jsonl")}
    collisions = sorted(set(existing).intersection(seen))
    if collisions and not args.replace:
        raise FrontierError("Existing record IDs require --replace: " + ", ".join(collisions))
    for record in incoming:
        existing[record["record_id"]] = record
    rows = sorted(existing.values(), key=lambda row: row["record_id"])
    write_jsonl(project / "records.jsonl", rows)
    direction = read_json(project / "direction.json")
    direction["status"] = "evidence_collected"
    direction["last_ingested_at"] = now()
    write_json(project / "direction.json", direction)
    return {"ingested": len(incoming), "total": len(rows), "replaced": collisions}


def validate_claim(row: dict[str, Any], record_ids: set[str]) -> list[str]:
    errors: list[str] = []
    required = {"claim_id", "statement", "claim_type", "supporting_record_ids", "contradicting_record_ids", "scope", "uncertainty", "agent_inference"}
    missing = sorted(required - set(row))
    if missing:
        errors.append("missing " + ", ".join(missing))
    refs = set(row.get("supporting_record_ids", [])) | set(row.get("contradicting_record_ids", []))
    unknown = sorted(refs - record_ids)
    if unknown:
        errors.append("unknown record IDs: " + ", ".join(unknown))
    if not row.get("supporting_record_ids") and not row.get("contradicting_record_ids"):
        errors.append("claim needs supporting or contradicting evidence")
    return errors


def validate_gap(row: dict[str, Any]) -> list[str]:
    required = {"gap_id", "description", "evidence_basis", "nearest_prior_work", "contrary_search", "feasibility", "falsification_test", "novelty_status", "risks"}
    missing = sorted(required - set(row))
    return ["missing " + ", ".join(missing)] if missing else []


def ingest_analysis(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    require_project(project)
    valid, reason = execution_valid(project)
    if not valid:
        raise FrontierError(f"Cannot ingest analysis: {reason}")
    incoming = read_jsonl(Path(args.input))
    if not incoming:
        raise FrontierError("Input JSONL has no rows")
    is_claim = args.collection == "claims"
    id_field = "claim_id" if is_claim else "gap_id"
    output_name = "claims.jsonl" if is_claim else "gaps.jsonl"
    record_ids = {row["record_id"] for row in read_jsonl(project / "records.jsonl")}
    seen: set[str] = set()
    errors: list[str] = []
    for index, row in enumerate(incoming, 1):
        row_id = str(row.get(id_field, ""))
        row_errors = validate_claim(row, record_ids) if is_claim else validate_gap(row)
        if row_id in seen:
            row_errors.append(f"duplicate {id_field} in input")
        seen.add(row_id)
        errors.extend(f"row {index} ({row_id or '?'}): {message}" for message in row_errors)
    if errors:
        raise FrontierError("Analysis validation failed:\n" + "\n".join(errors))
    existing = {row[id_field]: row for row in read_jsonl(project / output_name)}
    collisions = sorted(set(existing).intersection(seen))
    if collisions and not args.replace:
        raise FrontierError(f"Existing {id_field}s require --replace: " + ", ".join(collisions))
    for row in incoming:
        existing[row[id_field]] = row
    rows = sorted(existing.values(), key=lambda row: row[id_field])
    write_jsonl(project / output_name, rows)
    return {"collection": args.collection, "ingested": len(incoming), "total": len(rows), "replaced": collisions}


def validate_claims_and_gaps(project: Path, record_ids: set[str]) -> list[str]:
    errors: list[str] = []
    for row in read_jsonl(project / "claims.jsonl"):
        errors.extend(f"claim {row.get('claim_id', '?')} {message}" for message in validate_claim(row, record_ids))
    for row in read_jsonl(project / "gaps.jsonl"):
        errors.extend(f"gap {row.get('gap_id', '?')} {message}" for message in validate_gap(row))
    return errors


def validation_result(project: Path) -> dict[str, Any]:
    direction = require_project(project)
    records = read_jsonl(project / "records.jsonl")
    errors: list[str] = []
    warnings: list[str] = []
    ids: set[str] = set()
    for index, record in enumerate(records, 1):
        record_id = str(record.get("record_id", ""))
        if record_id in ids:
            errors.append(f"duplicate record_id: {record_id}")
        ids.add(record_id)
        errors.extend(f"record {index} ({record_id or '?'}): {message}" for message in validate_record(record))
    errors.extend(validate_claims_and_gaps(project, ids))
    valid_execution, execution_reason = execution_valid(project)
    if not valid_execution and records:
        errors.append(f"records exist without valid execution binding: {execution_reason}")
    papers = [row for row in records if row.get("record_type") == "paper"]
    core = [row for row in papers if "recent_core" in row.get("frontier_roles", []) or "foundation" in row.get("frontier_roles", [])]
    roles = {role for row in records for role in row.get("frontier_roles", [])}
    if len(core) < 10:
        warnings.append(f"core paper portfolio has {len(core)} records; normal target is 10-20")
    if len(core) > 20:
        warnings.append(f"core paper portfolio has {len(core)} records; curate a smaller core and move extras to support")
    if not ({"contradiction", "negative", "replication"} & roles):
        warnings.append("no contradiction, negative-result, or replication role is represented")
    if not ({"data", "benchmark", "method"} & roles):
        warnings.append("no data, benchmark, or method role is represented")
    if records and all(row.get("evidence_tier") == 5 for row in records):
        errors.append("discovery signals cannot be the only evidence tier")
    release_ready = not errors and 10 <= len(core) <= 20 and not warnings
    return {
        "schema_version": SCHEMA_VERSION,
        "direction_id": direction["direction_id"],
        "valid": not errors,
        "release_ready": release_ready,
        "errors": errors,
        "warnings": warnings,
        "counts": {
            "records": len(records),
            "by_type": dict(sorted(Counter(row.get("record_type", "unknown") for row in records).items())),
            "by_review_depth": dict(sorted(Counter(row.get("review_depth", "unknown") for row in records).items())),
            "core_papers": len(core),
            "claims": len(read_jsonl(project / "claims.jsonl")),
            "gaps": len(read_jsonl(project / "gaps.jsonl")),
        },
        "execution": execution_reason,
    }


def validate_command(args: argparse.Namespace) -> dict[str, Any]:
    return validation_result(Path(args.project).resolve())


def build_reports(project: Path, result: dict[str, Any]) -> None:
    direction = read_json(project / "direction.json")
    records = read_jsonl(project / "records.jsonl")
    claims = read_jsonl(project / "claims.jsonl")
    gaps = read_jsonl(project / "gaps.jsonl")
    matrix = {
        "schema_version": SCHEMA_VERSION,
        "direction_id": direction["direction_id"],
        "generated_at": now(),
        "validation": result,
        "records": records,
        "claims": claims,
        "gaps": gaps,
    }
    write_json(project / "reports/evidence-matrix.json", matrix)
    lines = [
        f"# {direction['direction']} — Frontier Map",
        "",
        f"- Direction ID: `{direction['direction_id']}`",
        f"- Generated: `{matrix['generated_at']}`",
        f"- Status: `{'release-ready' if result['release_ready'] else 'candidate/incomplete'}`",
        f"- Records: {result['counts']['records']}; core papers: {result['counts']['core_papers']}",
        "",
        "## Evidence portfolio",
        "",
    ]
    for record in records:
        roles = ", ".join(record.get("frontier_roles", []))
        lines.append(f"- **{record.get('title', '')}** — {record.get('record_type')} / {record.get('review_depth')} / {roles}; `{record.get('record_id')}`")
    lines.extend(["", "## Claims", ""])
    lines.extend(f"- {row.get('statement', '')} (`{row.get('claim_id', '')}`; uncertainty: {row.get('uncertainty', 'unknown')})" for row in claims)
    lines.extend(["", "## Candidate gaps", ""])
    lines.extend(f"- {row.get('description', '')} (`{row.get('gap_id', '')}`; novelty: {row.get('novelty_status', 'unverified')})" for row in gaps)
    lines.extend(["", "## Validation limits", ""])
    lines.extend(f"- WARNING: {warning}" for warning in result["warnings"])
    lines.extend(f"- ERROR: {error}" for error in result["errors"])
    (project / "reports").mkdir(parents=True, exist_ok=True)
    (project / "reports/frontier-map.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def snapshot(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    result = validation_result(project)
    if not result["valid"]:
        raise FrontierError("Cannot snapshot invalid project:\n" + "\n".join(result["errors"]))
    build_reports(project, result)
    hashes = {name: file_hash(project / name) for name in CANONICAL_FILES if (project / name).exists()}
    identity = json.dumps({"hashes": hashes, "counts": result["counts"]}, sort_keys=True).encode("utf-8")
    snapshot_id = "fr-" + sha256_bytes(identity)[:16]
    target = project / "snapshots" / snapshot_id
    if target.exists():
        manifest = read_json(target / "manifest.json")
        return {"snapshot_id": snapshot_id, "reused": True, "manifest": manifest}
    predecessor = None
    stable_path = project / "releases/stable.json"
    if stable_path.exists():
        predecessor = read_json(stable_path).get("snapshot_id")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "skill_version": SKILL_VERSION,
        "snapshot_id": snapshot_id,
        "direction_id": read_json(project / "direction.json")["direction_id"],
        "created_at": now(),
        "status": "candidate",
        "predecessor_id": predecessor,
        "hashes": hashes,
        "counts": result["counts"],
        "validation": result,
    }
    target.mkdir(parents=True, exist_ok=False)
    for name in CANONICAL_FILES:
        source = project / name
        if source.exists():
            destination = target / "data" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
    for name in ("frontier-map.md", "evidence-matrix.json"):
        source = project / "reports" / name
        if source.exists():
            destination = target / "reports" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
    write_json(target / "manifest.json", manifest)
    append_jsonl(project / "lineage.jsonl", {"event": "candidate_snapshot_created", "snapshot_id": snapshot_id, "timestamp": now(), "predecessor_id": predecessor})
    return {"snapshot_id": snapshot_id, "reused": False, "manifest": manifest}


def accept_snapshot(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    require_project(project)
    manifest_path = project / "snapshots" / args.snapshot_id / "manifest.json"
    manifest = read_json(manifest_path)
    if not manifest.get("validation", {}).get("release_ready"):
        raise FrontierError("Snapshot is not release-ready; resolve warnings/errors before acceptance")
    previous = None
    stable_path = project / "releases/stable.json"
    if stable_path.exists():
        previous = read_json(stable_path).get("snapshot_id")
    stable = {"schema_version": SCHEMA_VERSION, "snapshot_id": args.snapshot_id, "accepted_at": now(), "actor": args.actor, "previous_snapshot_id": previous}
    write_json(stable_path, stable)
    manifest["status"] = "accepted"
    manifest["accepted_at"] = stable["accepted_at"]
    write_json(manifest_path, manifest)
    append_jsonl(project / "lineage.jsonl", {"event": "snapshot_accepted", "snapshot_id": args.snapshot_id, "timestamp": stable["accepted_at"], "actor": args.actor, "previous_snapshot_id": previous})
    return stable


def record_feedback(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    direction = require_project(project)
    payload = read_json(Path(args.input))
    if payload.get("consent") is not True:
        raise FrontierError("Feedback is not persisted without consent=true")
    if payload.get("feedback_scope") not in {"direction_knowledge", "skill_workflow"}:
        raise FrontierError("feedback_scope must be direction_knowledge or skill_workflow")
    overall = payload.get("overall_score")
    if not isinstance(overall, int) or not 1 <= overall <= 5:
        raise FrontierError("overall_score must be an integer from 1 to 5")
    scores = payload.get("scores")
    if not isinstance(scores, dict) or set(scores) != set(FEEDBACK_DIMS):
        raise FrontierError("scores must contain exactly the six feedback dimensions")
    if any(not isinstance(value, int) or not 1 <= value <= 5 for value in scores.values()):
        raise FrontierError("each feedback score must be an integer from 1 to 5")
    snapshot_id = payload.get("snapshot_id")
    if snapshot_id and not (project / "snapshots" / snapshot_id / "manifest.json").exists():
        raise FrontierError(f"Unknown snapshot_id: {snapshot_id}")
    previous_events = read_jsonl(project / "feedback/events.jsonl")
    recorded_at = now()
    event = dict(payload)
    event.update({
        "schema_version": SCHEMA_VERSION,
        "skill_version": SKILL_VERSION,
        "output_id": payload.get("output_id") or snapshot_id,
        "event_id": "fb-" + sha256_bytes((direction["direction_id"] + recorded_at + str(len(previous_events) + 1) + json.dumps(payload, sort_keys=True)).encode("utf-8"))[:16],
        "direction_id": direction["direction_id"],
        "recorded_at": recorded_at,
    })
    append_jsonl(project / "feedback/events.jsonl", event)
    return {"event_id": event["event_id"], "stable_skill_modified": False, "candidate_created": False}


def iteration_plan(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.root).resolve()
    events: list[dict[str, Any]] = []
    for path in root.glob("*/feedback/events.jsonl"):
        events.extend(row for row in read_jsonl(path) if row.get("consent") is True and row.get("feedback_scope") == "skill_workflow")
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        family = str(event.get("failure_family", "")).strip()
        if family:
            groups[family].append(event)
    eligible: list[dict[str, Any]] = []
    for family, rows in sorted(groups.items()):
        directions = sorted({str(row.get("direction_id")) for row in rows})
        if (len(rows) >= 5 and len(directions) >= 2) or args.explicit:
            eligible.append({"failure_family": family, "event_ids": [row.get("event_id") for row in rows], "event_count": len(rows), "directions": directions})
    plan = {
        "schema_version": SCHEMA_VERSION,
        "created_at": now(),
        "status": "candidate_proposal" if eligible else "insufficient_evidence",
        "explicit_user_request": bool(args.explicit),
        "eligible_families": eligible,
        "threshold": {"events": 5, "distinct_directions": 2},
        "stable_skill_modified": False,
        "release_requires": ["frozen evaluation pass", "regression comparison", "explicit user acceptance", "rollback pointer"],
    }
    if eligible:
        target = root / "_system" / "candidates" / ("iteration-" + sha256_bytes(json.dumps(plan, sort_keys=True).encode("utf-8"))[:12] + ".json")
        write_json(target, plan)
        plan["candidate_path"] = str(target)
    return plan


def status(args: argparse.Namespace) -> dict[str, Any]:
    project = Path(args.project).resolve()
    direction = require_project(project)
    stable = read_json(project / "releases/stable.json") if (project / "releases/stable.json").exists() else None
    return {"project": str(project), "direction": direction, "validation": validation_result(project), "stable": stable, "feedback_events": len(read_jsonl(project / "feedback/events.jsonl"))}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="Create a local direction project and query preview without networking")
    p.add_argument("--root", required=True)
    p.add_argument("--direction", required=True)
    p.add_argument("--direction-id")
    p.add_argument("--definition")
    p.add_argument("--include", action="append")
    p.add_argument("--exclude", action="append")
    p.add_argument("--recent-months", type=int, default=24)
    p.add_argument("--preview", help="Optional custom query-preview JSON")
    p.set_defaults(func=init_project)

    p = sub.add_parser("set-preview", help="Replace query preview and invalidate prior approval")
    p.add_argument("--project", required=True)
    p.add_argument("--input", required=True)
    p.set_defaults(func=set_preview)

    p = sub.add_parser("approve-preview", help="Bind a one-time approval to the current preview hash")
    p.add_argument("--project", required=True)
    p.add_argument("--actor", required=True)
    p.set_defaults(func=approve_preview)

    p = sub.add_parser("begin-execution", help="Consume approval and bind execution to the preview hash")
    p.add_argument("--project", required=True)
    p.set_defaults(func=begin_execution)

    p = sub.add_parser("ingest", help="Validate and ingest normalized evidence records")
    p.add_argument("--project", required=True)
    p.add_argument("--input", required=True)
    p.add_argument("--replace", action="store_true")
    p.set_defaults(func=ingest)

    p = sub.add_parser("ingest-analysis", help="Validate and ingest claims or candidate gaps")
    p.add_argument("--project", required=True)
    p.add_argument("--input", required=True)
    p.add_argument("--collection", choices=("claims", "gaps"), required=True)
    p.add_argument("--replace", action="store_true")
    p.set_defaults(func=ingest_analysis)

    p = sub.add_parser("validate", help="Validate knowledge contracts and release readiness")
    p.add_argument("--project", required=True)
    p.set_defaults(func=validate_command)

    p = sub.add_parser("snapshot", help="Create or reuse a content-addressed candidate snapshot")
    p.add_argument("--project", required=True)
    p.set_defaults(func=snapshot)

    p = sub.add_parser("accept-snapshot", help="Promote a release-ready candidate after explicit acceptance")
    p.add_argument("--project", required=True)
    p.add_argument("--snapshot-id", required=True)
    p.add_argument("--actor", required=True)
    p.set_defaults(func=accept_snapshot)

    p = sub.add_parser("record-feedback", help="Persist a consented six-dimension feedback event")
    p.add_argument("--project", required=True)
    p.add_argument("--input", required=True)
    p.set_defaults(func=record_feedback)

    p = sub.add_parser("iteration-plan", help="Propose, but never auto-release, a Skill iteration")
    p.add_argument("--root", required=True)
    p.add_argument("--explicit", action="store_true", help="User explicitly requested a candidate proposal")
    p.set_defaults(func=iteration_plan)

    p = sub.add_parser("status", help="Show project state, validation, stable snapshot, and feedback count")
    p.add_argument("--project", required=True)
    p.set_defaults(func=status)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        result = args.func(args)
    except FrontierError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    print(json.dumps({"ok": True, "result": result}, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
