from __future__ import annotations

import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from .requirements import extract_requirement_lines


OPENAI_RESPONSES_ENDPOINT = "https://api.openai.com/v1/responses"
ALLOWED_SCOPES = ["page", "title", "heading-1", "heading-2", "heading-3", "body", "caption"]
ALLOWED_FIELDS = [
    "width_cm",
    "height_cm",
    "top_cm",
    "bottom_cm",
    "left_cm",
    "right_cm",
    "font_ascii",
    "font_east_asia",
    "font_size_pt",
    "font_color_hex",
    "bold",
    "italic",
    "alignment",
    "line_spacing",
    "space_before_pt",
    "space_after_pt",
    "first_line_indent_chars",
    "paragraph_borders",
]

MODEL_RULE_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "scope": {"type": "string", "enum": ALLOWED_SCOPES},
                    "field": {"type": "string", "enum": ALLOWED_FIELDS},
                    "value": {"type": "string"},
                    "evidence_excerpt": {"type": "string"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "rationale": {"type": "string"},
                },
                "required": [
                    "scope",
                    "field",
                    "value",
                    "evidence_excerpt",
                    "confidence",
                    "rationale",
                ],
                "additionalProperties": False,
            },
        },
        "uncertainties": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "reason": {"type": "string"},
                    "evidence_excerpt": {"type": "string"},
                },
                "required": ["question", "reason", "evidence_excerpt"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["suggestions", "uncertainties"],
    "additionalProperties": False,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class ExternalModelRequest:
    schema_version: str
    id: str
    provider: str
    endpoint: str
    model: str
    data_scope: str
    source_files: list[str]
    source_sha256: str
    input_file: str
    content_sha256: str
    content_char_count: int
    content_preview: str
    status: str = "pending_approval"
    created_at: str = field(default_factory=utc_now)
    approved_at: str | None = None
    approved_content_sha256: str | None = None
    executed_at: str | None = None
    response_file: str | None = None
    suggestions_file: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExternalModelRequest":
        return cls(**data)


@dataclass(slots=True)
class ModelResult:
    parsed: dict[str, Any]
    raw_response: dict[str, Any]


class ResponsesTransport(Protocol):
    def __call__(
        self, endpoint: str, headers: dict[str, str], payload: dict[str, Any], timeout: int
    ) -> dict[str, Any]: ...


class OpenAIResponsesGateway:
    """Small Responses API adapter with strict structured output."""

    def __init__(self, transport: ResponsesTransport | None = None) -> None:
        self.transport = transport or _http_transport

    def generate(
        self,
        request: ExternalModelRequest,
        content: str,
        *,
        api_key: str | None,
        timeout: int = 120,
    ) -> ModelResult:
        if request.provider == "openai" and not api_key:
            raise RuntimeError("OPENAI_API_KEY is required for the OpenAI provider")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": request.model,
            "store": False,
            "instructions": (
                "Extract only explicit academic formatting requirements from the provided text. "
                "Never invent defaults. Each evidence_excerpt must be copied exactly from the input. "
                "Return values as compact strings using cm, pt, true/false, alignment names, or hex colors."
            ),
            "input": content,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "academic_format_rule_suggestions",
                    "strict": True,
                    "schema": MODEL_RULE_SCHEMA,
                }
            },
        }
        raw = self.transport(request.endpoint, headers, payload, timeout)
        parsed = _parse_structured_response(raw)
        _validate_grounding(parsed, content)
        return ModelResult(parsed=parsed, raw_response=raw)


class ModelRequestManager:
    """Create, approve, and execute hash-bound one-time external requests."""

    def prepare(
        self,
        requirements_path: str | Path,
        project_dir: str | Path,
        *,
        provider: str,
        model: str,
        endpoint: str | None = None,
    ) -> ExternalModelRequest:
        source = Path(requirements_path).resolve()
        lines, _ = extract_requirement_lines(source)
        content = "\n".join(f"[{line.location}] {line.text}" for line in lines)
        if not content.strip():
            raise ValueError("Requirement source contains no extractable text")
        resolved_endpoint = _validate_endpoint(provider, endpoint)
        request_id = str(uuid.uuid4())
        request_dir = Path(project_dir).resolve() / "external-requests" / request_id
        request_dir.mkdir(parents=True, exist_ok=False)
        input_path = request_dir / "input.txt"
        input_path.write_text(content, encoding="utf-8")
        content_hash = _sha256_text(content)
        request = ExternalModelRequest(
            schema_version="1.0",
            id=request_id,
            provider=provider,
            endpoint=resolved_endpoint,
            model=model,
            data_scope="requirements_only",
            source_files=[str(source)],
            source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            input_file=str(input_path),
            content_sha256=content_hash,
            content_char_count=len(content),
            content_preview=content[:1000],
        )
        self.save(request, project_dir)
        return request

    def approve(self, project_dir: str | Path, request_id: str) -> ExternalModelRequest:
        request = self.load(project_dir, request_id)
        if request.status != "pending_approval":
            raise RuntimeError(f"Request cannot be approved from status {request.status!r}")
        content = Path(request.input_file).read_text(encoding="utf-8")
        current_hash = _sha256_text(content)
        if current_hash != request.content_sha256:
            raise RuntimeError("Request content changed after preview; prepare a new request")
        request.status = "approved"
        request.approved_at = utc_now()
        request.approved_content_sha256 = current_hash
        self.save(request, project_dir)
        return request

    def execute(
        self,
        project_dir: str | Path,
        request_id: str,
        *,
        api_key_env: str = "OPENAI_API_KEY",
        gateway: OpenAIResponsesGateway | None = None,
    ) -> ExternalModelRequest:
        request = self.load(project_dir, request_id)
        if request.status != "approved":
            raise RuntimeError("External model request requires explicit one-time approval")
        content = Path(request.input_file).read_text(encoding="utf-8")
        current_hash = _sha256_text(content)
        if current_hash != request.approved_content_sha256:
            request.status = "approval_invalidated"
            request.error = "Approved content hash no longer matches input"
            self.save(request, project_dir)
            raise RuntimeError("Approved request content changed; approval has been invalidated")

        request.status = "executing"
        self.save(request, project_dir)
        try:
            api_key = os.environ.get(api_key_env)
            result = (gateway or OpenAIResponsesGateway()).generate(
                request, content, api_key=api_key
            )
            request_dir = Path(request.input_file).parent
            response_path = request_dir / "response.json"
            suggestions_path = request_dir / "suggestions.json"
            response_path.write_text(
                json.dumps(result.raw_response, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            suggestions_path.write_text(
                json.dumps(result.parsed, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            request.status = "completed"
            request.executed_at = utc_now()
            request.response_file = str(response_path)
            request.suggestions_file = str(suggestions_path)
            request.error = None
            self.save(request, project_dir)
            return request
        except Exception as exc:
            request.status = "failed"
            request.error = str(exc)
            self.save(request, project_dir)
            raise

    def load(self, project_dir: str | Path, request_id: str) -> ExternalModelRequest:
        path = self._request_path(project_dir, request_id)
        if not path.exists():
            raise FileNotFoundError(path)
        return ExternalModelRequest.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def save(self, request: ExternalModelRequest, project_dir: str | Path) -> None:
        path = self._request_path(project_dir, request.id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(request.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def summary(request: ExternalModelRequest) -> dict[str, Any]:
        return {
            "id": request.id,
            "status": request.status,
            "provider": request.provider,
            "endpoint": request.endpoint,
            "model": request.model,
            "data_scope": request.data_scope,
            "source_files": request.source_files,
            "content_sha256": request.content_sha256,
            "input_file": request.input_file,
            "content_char_count": request.content_char_count,
            "content_preview": request.content_preview,
            "approved_at": request.approved_at,
            "suggestions_file": request.suggestions_file,
            "error": request.error,
        }

    @staticmethod
    def _request_path(project_dir: str | Path, request_id: str) -> Path:
        if not request_id or any(character not in "0123456789abcdef-" for character in request_id.lower()):
            raise ValueError("Invalid request id")
        return Path(project_dir).resolve() / "external-requests" / request_id / "request.json"


def _validate_endpoint(provider: str, endpoint: str | None) -> str:
    if provider == "openai":
        if endpoint and endpoint != OPENAI_RESPONSES_ENDPOINT:
            raise ValueError("The OpenAI provider uses the fixed official Responses endpoint")
        return OPENAI_RESPONSES_ENDPOINT
    if provider != "responses-compatible":
        raise ValueError(f"Unsupported provider: {provider}")
    if not endpoint:
        raise ValueError("responses-compatible provider requires --endpoint")
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Endpoint must be an HTTP(S) URL")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Plain HTTP is allowed only for a local model endpoint")
    return endpoint


def _parse_structured_response(response: dict[str, Any]) -> dict[str, Any]:
    if response.get("status") not in {None, "completed"}:
        raise RuntimeError(f"Model response status is {response.get('status')!r}")
    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "refusal":
                raise RuntimeError(f"Model refused request: {content.get('refusal', '')}")
            if content.get("type") == "output_text":
                parsed = json.loads(content["text"])
                if not isinstance(parsed, dict):
                    raise RuntimeError("Structured model output must be a JSON object")
                return parsed
    raise RuntimeError("Responses API result contains no output_text")


def _validate_grounding(parsed: dict[str, Any], source: str) -> None:
    if set(parsed) != {"suggestions", "uncertainties"}:
        raise RuntimeError("Structured output has unexpected top-level fields")
    if not isinstance(parsed["suggestions"], list) or not isinstance(
        parsed["uncertainties"], list
    ):
        raise RuntimeError("Structured output lists have invalid types")
    suggestion_fields = {
        "scope",
        "field",
        "value",
        "evidence_excerpt",
        "confidence",
        "rationale",
    }
    for item in parsed["suggestions"]:
        if not isinstance(item, dict) or set(item) != suggestion_fields:
            raise RuntimeError("Model suggestion does not match the local schema")
        if item["scope"] not in ALLOWED_SCOPES or item["field"] not in ALLOWED_FIELDS:
            raise RuntimeError("Model returned an unsupported rule target")
        if not isinstance(item["value"], str) or not isinstance(item["confidence"], (int, float)):
            raise RuntimeError("Model suggestion contains invalid value types")
        if not 0 <= item["confidence"] <= 1:
            raise RuntimeError("Model confidence must be between 0 and 1")
        excerpt = item["evidence_excerpt"].strip()
        if not excerpt or excerpt not in source:
            raise RuntimeError("Model suggestion is not grounded in an exact source excerpt")
    for item in parsed["uncertainties"]:
        if not isinstance(item, dict) or set(item) != {
            "question",
            "reason",
            "evidence_excerpt",
        }:
            raise RuntimeError("Model uncertainty does not match the local schema")
        excerpt = item["evidence_excerpt"].strip()
        if excerpt and excerpt not in source:
            raise RuntimeError("Model uncertainty is not grounded in the source")


def _http_transport(
    endpoint: str, headers: dict[str, str], payload: dict[str, Any], timeout: int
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
        raise RuntimeError(f"Model endpoint returned HTTP {exc.code}: {detail}") from exc


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
