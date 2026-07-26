from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .agent_models import utc_now
from .reading import READING_DIR, ReadingLibraryManager
from .research import ResearchManager


OPENAI_RESPONSES_ENDPOINT = "https://api.openai.com/v1/responses"
SYNTHESIS_DIR = "synthesis"

EVIDENCE_SYNTHESIS_SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "evidence_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "uniqueItems": True,
                    },
                    "confidence": {
                        "type": "string",
                        "enum": ["high", "medium", "low"],
                    },
                    "caveat": {"type": "string"},
                },
                "required": ["claim", "evidence_ids", "confidence", "caveat"],
                "additionalProperties": False,
            },
        },
        "disagreements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "evidence_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "uniqueItems": True,
                    },
                },
                "required": ["description", "evidence_ids"],
                "additionalProperties": False,
            },
        },
        "gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["overview", "claims", "disagreements", "gaps"],
    "additionalProperties": False,
}


@dataclass(slots=True)
class EvidenceSynthesisRequest:
    schema_version: str
    id: str
    status: str
    project_dir: str
    provider: str
    endpoint: str
    model: str
    data_scope: str
    question: str
    evidence_search_id: str
    evidence_file: str
    evidence_file_sha256: str
    evidence_ids: list[str]
    input_file: str
    input_sha256: str
    content_character_count: int
    configuration_sha256: str
    approved_input_sha256: str | None = None
    approved_evidence_file_sha256: str | None = None
    approved_configuration_sha256: str | None = None
    approved_at: str | None = None
    executed_at: str | None = None
    response_file: str | None = None
    synthesis_file: str | None = None
    generated_synthesis_sha256: str | None = None
    reviewed_synthesis_sha256: str | None = None
    user_modified_synthesis: bool | None = None
    report_file: str | None = None
    reviewed_at: str | None = None
    review_note: str | None = None
    error: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvidenceSynthesisRequest":
        return cls(**data)


@dataclass(slots=True)
class EvidenceSynthesisResult:
    parsed: dict[str, Any]
    raw_response: dict[str, Any]


class SynthesisTransport(Protocol):
    def __call__(
        self,
        endpoint: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout: int,
    ) -> dict[str, Any]: ...


class EvidenceSynthesisGateway:
    def __init__(self, transport: SynthesisTransport | None = None) -> None:
        self.transport = transport or _http_transport

    def generate(
        self,
        request: EvidenceSynthesisRequest,
        content: str,
        *,
        api_key: str | None,
        timeout: int = 120,
    ) -> EvidenceSynthesisResult:
        if request.provider == "openai" and not api_key:
            raise RuntimeError("OPENAI_API_KEY is required for the OpenAI provider")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": request.model,
            "store": False,
            "instructions": (
                "Synthesize only from the supplied evidence excerpts. Every claim must cite "
                "one or more exact evidence_ids from the input. Do not use outside knowledge. "
                "Separate disagreements and missing evidence. The overview must not introduce "
                "facts absent from the claims. Return a draft for human review, not a final truth."
            ),
            "input": content,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "evidence_bound_literature_synthesis",
                    "strict": True,
                    "schema": EVIDENCE_SYNTHESIS_SCHEMA,
                }
            },
        }
        raw = self.transport(request.endpoint, headers, payload, timeout)
        parsed = _parse_structured_response(raw)
        _validate_synthesis(parsed, set(request.evidence_ids))
        return EvidenceSynthesisResult(parsed=parsed, raw_response=raw)


class EvidenceSynthesisManager:
    """One-time approval for sending selected evidence excerpts to a model."""

    def prepare(
        self,
        project_dir: str | Path,
        evidence_search_id: str,
        *,
        provider: str,
        model: str,
        endpoint: str | None = None,
        max_evidence: int = 8,
    ) -> EvidenceSynthesisRequest:
        if isinstance(max_evidence, bool) or not isinstance(max_evidence, int):
            raise ValueError("max_evidence must be an integer")
        if not 1 <= max_evidence <= 20:
            raise ValueError("max_evidence must be between 1 and 20")
        cleaned_model = " ".join(model.split())
        if not cleaned_model:
            raise ValueError("Synthesis model cannot be empty")
        project = Path(ResearchManager().load(project_dir).project_dir).resolve()
        evidence, evidence_path = ReadingLibraryManager().load_evidence_search(
            project, evidence_search_id
        )
        selected = evidence["candidates"][:max_evidence]
        if not selected:
            raise RuntimeError("Evidence search has no candidates to synthesize")
        request_id = str(uuid.uuid4())
        request_dir = project / READING_DIR / SYNTHESIS_DIR / request_id
        request_dir.mkdir(parents=True, exist_ok=False)
        input_path = request_dir / "input.json"
        input_payload = {
            "schema_version": "1.0",
            "question": evidence["query"],
            "instruction_scope": "selected_evidence_excerpts_only",
            "evidence": [
                {
                    "evidence_id": item["evidence_id"],
                    "document_title": item["document_title"],
                    "source_sha256": item["source_sha256"],
                    "locator_type": item["locator_type"],
                    "locator_value": item["locator_value"],
                    "text": item["text"],
                    "text_sha256": item["text_sha256"],
                }
                for item in selected
            ],
        }
        _write_json(input_path, input_payload)
        content = input_path.read_text(encoding="utf-8")
        resolved_endpoint = _validate_endpoint(provider, endpoint)
        evidence_ids = [item["evidence_id"] for item in selected]
        evidence_file_hash = _sha256_file(evidence_path)
        input_hash = _sha256_text(content)
        configuration_hash = _configuration_hash_values(
            provider=provider,
            endpoint=resolved_endpoint,
            model=cleaned_model,
            data_scope="selected_evidence_excerpts_only",
            question=evidence["query"],
            evidence_search_id=evidence["id"],
            evidence_ids=evidence_ids,
            evidence_file_sha256=evidence_file_hash,
            input_sha256=input_hash,
        )
        request = EvidenceSynthesisRequest(
            schema_version="1.0",
            id=request_id,
            status="pending_approval",
            project_dir=str(project),
            provider=provider,
            endpoint=resolved_endpoint,
            model=cleaned_model,
            data_scope="selected_evidence_excerpts_only",
            question=evidence["query"],
            evidence_search_id=evidence["id"],
            evidence_file=str(evidence_path),
            evidence_file_sha256=evidence_file_hash,
            evidence_ids=evidence_ids,
            input_file=str(input_path),
            input_sha256=input_hash,
            content_character_count=len(content),
            configuration_sha256=configuration_hash,
        )
        self.save(request)
        return request

    def approve(
        self, project_dir: str | Path, request_id: str
    ) -> EvidenceSynthesisRequest:
        request = self.load(project_dir, request_id)
        if request.status != "pending_approval":
            raise RuntimeError(
                f"Synthesis request cannot be approved from status {request.status!r}"
            )
        input_hash, evidence_hash, configuration_hash = self._verify(request)
        request.status = "approved"
        request.approved_at = utc_now()
        request.approved_input_sha256 = input_hash
        request.approved_evidence_file_sha256 = evidence_hash
        request.approved_configuration_sha256 = configuration_hash
        request.error = None
        self.save(request)
        return request

    def execute(
        self,
        project_dir: str | Path,
        request_id: str,
        *,
        api_key_env: str = "OPENAI_API_KEY",
        api_key: str | None = None,
        gateway: EvidenceSynthesisGateway | None = None,
    ) -> EvidenceSynthesisRequest:
        request = self.load(project_dir, request_id)
        if request.status != "approved":
            raise RuntimeError("Evidence synthesis requires explicit one-time approval")
        try:
            input_hash, evidence_hash, configuration_hash = self._verify(request)
        except Exception as exc:
            request.status = "approval_invalidated"
            request.error = str(exc)
            self.save(request)
            raise RuntimeError(
                "Approved evidence excerpts changed; approval has been invalidated"
            ) from exc
        if (
            input_hash != request.approved_input_sha256
            or evidence_hash != request.approved_evidence_file_sha256
            or configuration_hash != request.approved_configuration_sha256
        ):
            request.status = "approval_invalidated"
            request.error = "Approved input or evidence file hash changed"
            self.save(request)
            raise RuntimeError(
                "Approved evidence excerpts changed; approval has been invalidated"
            )

        request.status = "executing"
        request.error = None
        self.save(request)
        content = Path(request.input_file).read_text(encoding="utf-8")
        try:
            result = (gateway or EvidenceSynthesisGateway()).generate(
                request,
                content,
                api_key=api_key if api_key is not None else os.environ.get(api_key_env),
            )
            request_dir = Path(request.input_file).parent
            response_path = request_dir / "response.json"
            synthesis_path = request_dir / "synthesis.json"
            report_path = request_dir / "report.md"
            _write_json(response_path, result.raw_response)
            _write_json(synthesis_path, result.parsed)
            report_path.write_text(
                _render_synthesis_report(request, result.parsed, review=None),
                encoding="utf-8",
            )
            request.status = "completed_pending_review"
            request.executed_at = utc_now()
            request.response_file = str(response_path)
            request.synthesis_file = str(synthesis_path)
            request.generated_synthesis_sha256 = _sha256_file(synthesis_path)
            request.report_file = str(report_path)
            request.error = None
            self.save(request)
            return request
        except Exception as exc:
            request.status = "failed"
            request.error = str(exc)
            self.save(request)
            raise

    def review(
        self,
        project_dir: str | Path,
        request_id: str,
        *,
        accepted: bool,
        note: str | None = None,
    ) -> EvidenceSynthesisRequest:
        request = self.load(project_dir, request_id)
        if request.status != "completed_pending_review":
            raise RuntimeError("Only a completed synthesis draft can be reviewed")
        synthesis_path = Path(request.synthesis_file or "")
        if not synthesis_path.is_file():
            raise FileNotFoundError(synthesis_path)
        parsed = json.loads(synthesis_path.read_text(encoding="utf-8"))
        _validate_synthesis(parsed, set(request.evidence_ids))
        request.reviewed_synthesis_sha256 = _sha256_file(synthesis_path)
        request.user_modified_synthesis = (
            request.reviewed_synthesis_sha256
            != request.generated_synthesis_sha256
        )
        request.status = "accepted" if accepted else "rejected"
        request.reviewed_at = utc_now()
        request.review_note = " ".join(note.split()) if note else None
        report_path = Path(request.report_file or "")
        if not report_path.is_file():
            raise FileNotFoundError(report_path)
        report_path.write_text(
            _render_synthesis_report(
                request,
                parsed,
                review={
                    "accepted": accepted,
                    "note": request.review_note,
                    "user_modified": request.user_modified_synthesis,
                },
            ),
            encoding="utf-8",
        )
        self.save(request)
        return request

    def load(
        self, project_dir: str | Path, request_id: str
    ) -> EvidenceSynthesisRequest:
        project = Path(ResearchManager().load(project_dir).project_dir).resolve()
        normalized_id = _validated_uuid(request_id)
        path = project / READING_DIR / SYNTHESIS_DIR / normalized_id / "request.json"
        if not path.is_file():
            raise FileNotFoundError(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        request = EvidenceSynthesisRequest.from_dict(payload)
        if request.id != normalized_id or Path(request.project_dir).resolve() != project:
            raise RuntimeError("Synthesis request path or id mismatch")
        return request

    def list_requests(
        self, project_dir: str | Path
    ) -> list[EvidenceSynthesisRequest]:
        project = Path(ResearchManager().load(project_dir).project_dir).resolve()
        root = project / READING_DIR / SYNTHESIS_DIR
        if not root.is_dir():
            return []
        requests: list[EvidenceSynthesisRequest] = []
        for request_dir in root.iterdir():
            if not request_dir.is_dir():
                continue
            try:
                request_id = _validated_uuid(request_dir.name)
            except ValueError:
                continue
            requests.append(self.load(project, request_id))
        return sorted(requests, key=lambda item: item.updated_at, reverse=True)

    def save(self, request: EvidenceSynthesisRequest) -> None:
        project = Path(request.project_dir).resolve()
        path = project / READING_DIR / SYNTHESIS_DIR / request.id / "request.json"
        request.updated_at = utc_now()
        _write_json(path, request.to_dict())

    @staticmethod
    def summary(request: EvidenceSynthesisRequest) -> dict[str, Any]:
        return {
            "id": request.id,
            "status": request.status,
            "provider": request.provider,
            "endpoint": request.endpoint,
            "model": request.model,
            "data_scope": request.data_scope,
            "question": request.question,
            "evidence_search_id": request.evidence_search_id,
            "evidence_ids": request.evidence_ids,
            "input_file": request.input_file,
            "input_sha256": request.input_sha256,
            "configuration_sha256": request.configuration_sha256,
            "content_character_count": request.content_character_count,
            "approved_at": request.approved_at,
            "executed_at": request.executed_at,
            "synthesis_file": request.synthesis_file,
            "generated_synthesis_sha256": request.generated_synthesis_sha256,
            "reviewed_synthesis_sha256": request.reviewed_synthesis_sha256,
            "user_modified_synthesis": request.user_modified_synthesis,
            "report_file": request.report_file,
            "reviewed_at": request.reviewed_at,
            "review_note": request.review_note,
            "error": request.error,
        }

    def _verify(self, request: EvidenceSynthesisRequest) -> tuple[str, str, str]:
        if request.data_scope != "selected_evidence_excerpts_only":
            raise RuntimeError("Synthesis data scope changed")
        project = Path(request.project_dir).resolve()
        request_dir = project / READING_DIR / SYNTHESIS_DIR / request.id
        input_path = Path(request.input_file).resolve()
        if input_path.parent != request_dir.resolve() or input_path.name != "input.json":
            raise RuntimeError("Synthesis input path is outside its request directory")
        content = input_path.read_text(encoding="utf-8")
        if len(content) != request.content_character_count:
            raise RuntimeError("Synthesis input character count changed")
        input_hash = _sha256_text(content)
        if input_hash != request.input_sha256:
            raise RuntimeError("Synthesis input changed after preview")
        evidence, evidence_path = ReadingLibraryManager().load_evidence_search(
            project, request.evidence_search_id
        )
        if evidence_path.resolve() != Path(request.evidence_file).resolve():
            raise RuntimeError("Synthesis evidence file path changed")
        evidence_hash = _sha256_file(evidence_path)
        if evidence_hash != request.evidence_file_sha256:
            raise RuntimeError("Evidence candidate file changed after preview")
        selected_by_id = {
            item["evidence_id"]: item for item in evidence["candidates"]
        }
        input_payload = json.loads(content)
        if input_payload.get("question") != request.question:
            raise RuntimeError("Synthesis question changed after preview")
        if input_payload.get("instruction_scope") != request.data_scope:
            raise RuntimeError("Synthesis input scope changed after preview")
        input_evidence = input_payload.get("evidence")
        if not isinstance(input_evidence, list):
            raise RuntimeError("Synthesis input evidence is invalid")
        if [item.get("evidence_id") for item in input_evidence] != request.evidence_ids:
            raise RuntimeError("Synthesis evidence selection changed after preview")
        if not request.evidence_ids or len(request.evidence_ids) != len(
            set(request.evidence_ids)
        ):
            raise RuntimeError("Synthesis evidence selection must be unique")
        for item in input_evidence:
            source = selected_by_id.get(item["evidence_id"])
            if source is None:
                raise RuntimeError("Selected evidence is no longer available")
            expected = {
                "evidence_id": source["evidence_id"],
                "document_title": source["document_title"],
                "source_sha256": source["source_sha256"],
                "locator_type": source["locator_type"],
                "locator_value": source["locator_value"],
                "text": source["text"],
                "text_sha256": source["text_sha256"],
            }
            if item != expected:
                raise RuntimeError(f"Selected evidence changed: {item['evidence_id']}")
        configuration_hash = _configuration_hash(request)
        if configuration_hash != request.configuration_sha256:
            raise RuntimeError("Synthesis provider, model, or configuration changed")
        if _validate_endpoint(request.provider, request.endpoint) != request.endpoint:
            raise RuntimeError("Synthesis endpoint is invalid")
        if not request.model.strip():
            raise RuntimeError("Synthesis model is empty")
        return input_hash, evidence_hash, configuration_hash


def _validate_endpoint(provider: str, endpoint: str | None) -> str:
    if provider == "openai":
        if endpoint and endpoint != OPENAI_RESPONSES_ENDPOINT:
            raise ValueError("The OpenAI provider uses the official Responses endpoint")
        return OPENAI_RESPONSES_ENDPOINT
    if provider != "responses-compatible":
        raise ValueError(f"Unsupported synthesis provider: {provider}")
    if not endpoint:
        raise ValueError("responses-compatible synthesis requires an endpoint")
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Synthesis endpoint must be an HTTP(S) URL")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Plain HTTP synthesis is allowed only on localhost")
    return endpoint


def _configuration_hash(request: EvidenceSynthesisRequest) -> str:
    return _configuration_hash_values(
        provider=request.provider,
        endpoint=request.endpoint,
        model=request.model,
        data_scope=request.data_scope,
        question=request.question,
        evidence_search_id=request.evidence_search_id,
        evidence_ids=request.evidence_ids,
        evidence_file_sha256=request.evidence_file_sha256,
        input_sha256=request.input_sha256,
    )


def _configuration_hash_values(
    *,
    provider: str,
    endpoint: str,
    model: str,
    data_scope: str,
    question: str,
    evidence_search_id: str,
    evidence_ids: list[str],
    evidence_file_sha256: str,
    input_sha256: str,
) -> str:
    payload = {
        "provider": provider,
        "endpoint": endpoint,
        "model": model,
        "data_scope": data_scope,
        "question": question,
        "evidence_search_id": evidence_search_id,
        "evidence_ids": evidence_ids,
        "evidence_file_sha256": evidence_file_sha256,
        "input_sha256": input_sha256,
    }
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return _sha256_text(canonical)


def _parse_structured_response(response: dict[str, Any]) -> dict[str, Any]:
    if response.get("status") not in {None, "completed"}:
        raise RuntimeError(f"Synthesis response status is {response.get('status')!r}")
    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "refusal":
                raise RuntimeError(f"Model refused synthesis: {content.get('refusal', '')}")
            if content.get("type") == "output_text":
                parsed = json.loads(content["text"])
                if not isinstance(parsed, dict):
                    raise RuntimeError("Synthesis output must be a JSON object")
                return parsed
    raise RuntimeError("Synthesis response contains no output_text")


def _validate_synthesis(parsed: dict[str, Any], evidence_ids: set[str]) -> None:
    if set(parsed) != {"overview", "claims", "disagreements", "gaps"}:
        raise RuntimeError("Synthesis output has unexpected top-level fields")
    if not isinstance(parsed["overview"], str):
        raise RuntimeError("Synthesis overview must be text")
    if not isinstance(parsed["claims"], list) or not isinstance(
        parsed["disagreements"], list
    ) or not isinstance(parsed["gaps"], list):
        raise RuntimeError("Synthesis output lists have invalid types")
    for claim in parsed["claims"]:
        if not isinstance(claim, dict) or set(claim) != {
            "claim",
            "evidence_ids",
            "confidence",
            "caveat",
        }:
            raise RuntimeError("Synthesis claim does not match the local schema")
        if not isinstance(claim["claim"], str) or not claim["claim"].strip():
            raise RuntimeError("Synthesis claim cannot be empty")
        if claim["confidence"] not in {"high", "medium", "low"}:
            raise RuntimeError("Synthesis confidence is invalid")
        if not isinstance(claim["caveat"], str):
            raise RuntimeError("Synthesis claim caveat must be text")
        _validate_evidence_ids(claim["evidence_ids"], evidence_ids)
    for disagreement in parsed["disagreements"]:
        if not isinstance(disagreement, dict) or set(disagreement) != {
            "description",
            "evidence_ids",
        }:
            raise RuntimeError("Synthesis disagreement does not match the local schema")
        if not isinstance(disagreement["description"], str):
            raise RuntimeError("Synthesis disagreement description must be text")
        _validate_evidence_ids(disagreement["evidence_ids"], evidence_ids)
    if not all(isinstance(gap, str) for gap in parsed["gaps"]):
        raise RuntimeError("Synthesis gaps must be text")


def _validate_evidence_ids(values: Any, allowed: set[str]) -> None:
    if not isinstance(values, list) or not values or len(values) != len(set(values)):
        raise RuntimeError("Synthesis evidence ids must be a non-empty unique list")
    unknown = [value for value in values if value not in allowed]
    if unknown:
        raise RuntimeError(f"Synthesis cited unknown evidence id: {unknown[0]}")


def _render_synthesis_report(
    request: EvidenceSynthesisRequest,
    parsed: dict[str, Any],
    *,
    review: dict[str, Any] | None,
) -> str:
    lines = [
        "# 证据约束的综述草稿",
        "",
        f"- 问题：{request.question}",
        f"- 模型：{request.provider} / {request.model}",
        f"- 数据范围：{request.data_scope}",
        f"- 证据片段：{len(request.evidence_ids)}",
        "- 全文发送：否",
        "",
        "## 概览",
        "",
        parsed["overview"],
        "",
        "## 论断",
        "",
    ]
    if not parsed["claims"]:
        lines.extend(["模型未形成可引用论断。", ""])
    for index, claim in enumerate(parsed["claims"], start=1):
        lines.extend(
            [
                f"### {index}. {claim['claim']}",
                "",
                f"- 置信度：{claim['confidence']}",
                "- 证据：" + ", ".join(f"`{value}`" for value in claim["evidence_ids"]),
                f"- 限制：{claim['caveat'] or '未提供'}",
                "",
            ]
        )
    lines.extend(["## 分歧", ""])
    if not parsed["disagreements"]:
        lines.extend(["当前证据片段中未识别到明确分歧。", ""])
    for item in parsed["disagreements"]:
        lines.extend(
            [
                f"- {item['description']}（证据："
                + ", ".join(f"`{value}`" for value in item["evidence_ids"])
                + "）",
                "",
            ]
        )
    lines.extend(["## 证据缺口", ""])
    lines.extend(f"- {gap}" for gap in parsed["gaps"])
    if not parsed["gaps"]:
        lines.append("- 模型未列出证据缺口；这不代表不存在缺口。")
    lines.extend(["", "## 人工复核", ""])
    if review is None:
        lines.append("- 状态：等待人工复核")
    else:
        lines.append("- 状态：已接受" if review["accepted"] else "- 状态：已退回")
        lines.append(f"- 备注：{review['note'] or '无'}")
        lines.append(
            "- 草稿被人工修改：是"
            if review.get("user_modified")
            else "- 草稿被人工修改：否"
        )
    lines.extend(
        [
            "",
            "## 使用边界",
            "",
            "本文件是模型基于已批准证据片段生成的草稿。证据 ID 约束只能证明引用来源存在，",
            "不能自动证明模型对片段的解释正确；接受前必须回到候选报告和原文逐条核对。",
            "",
        ]
    )
    return "\n".join(lines)


def _http_transport(
    endpoint: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int,
) -> dict[str, Any]:
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:2000]
        raise RuntimeError(f"Synthesis endpoint returned HTTP {exc.code}: {detail}") from exc


def _validated_uuid(value: str) -> str:
    try:
        normalized = str(uuid.UUID(str(value)))
    except (ValueError, AttributeError) as exc:
        raise ValueError("Invalid synthesis request id") from exc
    if normalized != str(value).casefold():
        raise ValueError("Invalid synthesis request id")
    return normalized


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
