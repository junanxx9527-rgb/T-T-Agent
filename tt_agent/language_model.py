from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .agent_models import utc_now
from .language import LanguageReviewManager


OPENAI_RESPONSES_ENDPOINT = "https://api.openai.com/v1/responses"
LANGUAGE_MODEL_DIR = "model-requests"
LANGUAGE_CATEGORIES = ("typo", "grammar", "logic", "terminology", "clarity")

LANGUAGE_SUGGESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "paragraph_key": {"type": "string"},
                    "category": {"type": "string", "enum": list(LANGUAGE_CATEGORIES)},
                    "original_text": {"type": "string"},
                    "replacement_text": {"type": "string"},
                    "rationale": {"type": "string"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "required": [
                    "paragraph_key",
                    "category",
                    "original_text",
                    "replacement_text",
                    "rationale",
                    "confidence",
                ],
                "additionalProperties": False,
            },
        },
        "uncertainties": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "paragraph_key": {"type": "string"},
                    "question": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["paragraph_key", "question", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["suggestions", "uncertainties"],
    "additionalProperties": False,
}


@dataclass(slots=True)
class LanguageModelRequest:
    schema_version: str
    id: str
    status: str
    project_dir: str
    provider: str
    endpoint: str
    model: str
    data_scope: str
    source_document: str
    source_sha256: str
    paragraph_keys: list[str]
    input_file: str
    input_sha256: str
    configuration_sha256: str
    content_character_count: int
    approved_input_sha256: str | None = None
    approved_configuration_sha256: str | None = None
    approved_at: str | None = None
    executed_at: str | None = None
    response_file: str | None = None
    suggestions_file: str | None = None
    suggestions_sha256: str | None = None
    imported_at: str | None = None
    imported_candidate_ids: list[str] = field(default_factory=list)
    error: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LanguageModelRequest":
        return cls(**data)


@dataclass(slots=True)
class LanguageModelResult:
    parsed: dict[str, Any]
    raw_response: dict[str, Any]


class LanguageModelTransport(Protocol):
    def __call__(
        self,
        endpoint: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout: int,
    ) -> dict[str, Any]: ...


class LanguageModelGateway:
    def __init__(self, transport: LanguageModelTransport | None = None) -> None:
        self.transport = transport or _http_transport

    def generate(
        self,
        request: LanguageModelRequest,
        content: str,
        *,
        api_key: str | None,
        timeout: int = 120,
    ) -> LanguageModelResult:
        if request.provider == "openai" and not api_key:
            raise RuntimeError("OPENAI_API_KEY is required for the OpenAI provider")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": request.model,
            "store": False,
            "instructions": (
                "Review only the supplied academic paragraphs. Return candidate edits, never a "
                "rewritten document. original_text must be an exact, unique substring of its "
                "paragraph. Use logic only for a local contradiction, unsupported transition, "
                "or unclear inference visible in the supplied text; do not introduce facts. "
                "When context is insufficient, return an uncertainty instead of guessing."
            ),
            "input": content,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "academic_language_candidates",
                    "strict": True,
                    "schema": LANGUAGE_SUGGESTION_SCHEMA,
                }
            },
        }
        raw = self.transport(request.endpoint, headers, payload, timeout)
        parsed = _parse_structured_response(raw)
        input_payload = json.loads(content)
        paragraphs = {
            item["key"]: item["text"] for item in input_payload["paragraphs"]
        }
        _validate_output(parsed, paragraphs)
        return LanguageModelResult(parsed=parsed, raw_response=raw)


class LanguageModelRequestManager:
    """Hash-bound paragraph upload that can only add review candidates."""

    def prepare(
        self,
        project_dir: str | Path,
        paragraph_keys: list[str] | tuple[str, ...],
        *,
        provider: str,
        model: str,
        endpoint: str | None = None,
    ) -> LanguageModelRequest:
        language = LanguageReviewManager()
        session = language.load(project_dir)
        language.verify_sources(session)
        if session.state == "completed":
            raise RuntimeError("Completed language review cannot create model candidates")
        keys = [str(value).strip() for value in paragraph_keys]
        if not keys or any(not key for key in keys):
            raise ValueError("At least one paragraph key is required")
        if len(keys) > 50:
            raise ValueError("At most 50 paragraphs may be previewed in one request")
        if len(keys) != len(set(keys)):
            raise ValueError("Language model paragraph keys must be unique")
        paragraphs = {item["key"]: item for item in language.list_paragraphs(project_dir)}
        missing = [key for key in keys if key not in paragraphs]
        if missing:
            raise KeyError(f"Language paragraph does not exist: {missing[0]}")
        selected = [paragraphs[key] for key in keys]
        resolved_endpoint = _validate_endpoint(provider, endpoint)
        cleaned_model = " ".join(model.split())
        if not cleaned_model:
            raise ValueError("Language model cannot be empty")
        project = Path(session.project_dir).resolve()
        request_id = str(uuid.uuid4())
        request_dir = project / LANGUAGE_MODEL_DIR / request_id
        request_dir.mkdir(parents=True, exist_ok=False)
        input_path = request_dir / "input.json"
        input_payload = {
            "schema_version": "1.0",
            "data_scope": "selected_paragraphs_only",
            "source_sha256": session.source_sha256,
            "paragraphs": selected,
        }
        _write_json(input_path, input_payload)
        content = input_path.read_text(encoding="utf-8")
        input_hash = _sha256_text(content)
        configuration_hash = _configuration_hash_values(
            provider=provider,
            endpoint=resolved_endpoint,
            model=cleaned_model,
            data_scope="selected_paragraphs_only",
            source_sha256=session.source_sha256,
            paragraph_keys=keys,
            input_sha256=input_hash,
        )
        request = LanguageModelRequest(
            schema_version="1.0",
            id=request_id,
            status="pending_approval",
            project_dir=str(project),
            provider=provider,
            endpoint=resolved_endpoint,
            model=cleaned_model,
            data_scope="selected_paragraphs_only",
            source_document=session.source_document,
            source_sha256=session.source_sha256,
            paragraph_keys=keys,
            input_file=str(input_path),
            input_sha256=input_hash,
            configuration_sha256=configuration_hash,
            content_character_count=len(content),
        )
        self.save(request)
        return request

    def approve(
        self, project_dir: str | Path, request_id: str
    ) -> LanguageModelRequest:
        request = self.load(project_dir, request_id)
        if request.status != "pending_approval":
            raise RuntimeError(
                f"Language model request cannot be approved from {request.status!r}"
            )
        input_hash, configuration_hash = self._verify(request)
        request.status = "approved"
        request.approved_at = utc_now()
        request.approved_input_sha256 = input_hash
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
        gateway: LanguageModelGateway | None = None,
    ) -> LanguageModelRequest:
        request = self.load(project_dir, request_id)
        if request.status != "approved":
            raise RuntimeError("Language model request requires explicit one-time approval")
        try:
            input_hash, configuration_hash = self._verify(request)
        except Exception as exc:
            request.status = "approval_invalidated"
            request.error = str(exc)
            self.save(request)
            raise RuntimeError(
                "Approved language paragraphs changed; approval has been invalidated"
            ) from exc
        if (
            input_hash != request.approved_input_sha256
            or configuration_hash != request.approved_configuration_sha256
        ):
            request.status = "approval_invalidated"
            request.error = "Approved input or configuration hash changed"
            self.save(request)
            raise RuntimeError(
                "Approved language paragraphs changed; approval has been invalidated"
            )
        request.status = "executing"
        request.error = None
        self.save(request)
        content = Path(request.input_file).read_text(encoding="utf-8")
        try:
            result = (gateway or LanguageModelGateway()).generate(
                request,
                content,
                api_key=api_key if api_key is not None else os.environ.get(api_key_env),
            )
            request_dir = Path(request.input_file).parent
            response_path = request_dir / "response.json"
            suggestions_path = request_dir / "suggestions.json"
            _write_json(response_path, result.raw_response)
            _write_json(suggestions_path, result.parsed)
            request.status = "completed"
            request.executed_at = utc_now()
            request.response_file = str(response_path)
            request.suggestions_file = str(suggestions_path)
            request.suggestions_sha256 = _sha256_file(suggestions_path)
            request.error = None
            self.save(request)
            return request
        except Exception as exc:
            request.status = "failed"
            request.error = str(exc)
            self.save(request)
            raise

    def import_suggestions(
        self, project_dir: str | Path, request_id: str
    ) -> LanguageModelRequest:
        request = self.load(project_dir, request_id)
        if request.status != "completed":
            raise RuntimeError("Only completed language suggestions can be imported")
        self._verify(request)
        suggestions_path = Path(request.suggestions_file or "")
        if not suggestions_path.is_file():
            raise FileNotFoundError(suggestions_path)
        if _sha256_file(suggestions_path) != request.suggestions_sha256:
            raise RuntimeError("Language suggestion file changed after model execution")
        parsed = json.loads(suggestions_path.read_text(encoding="utf-8"))
        input_payload = json.loads(Path(request.input_file).read_text(encoding="utf-8"))
        paragraphs = {
            item["key"]: item["text"] for item in input_payload["paragraphs"]
        }
        _validate_output(parsed, paragraphs)
        language = LanguageReviewManager()
        before = {item.id for item in language.load(project_dir).candidates}
        session = language.add_model_suggestions(
            project_dir,
            request.id,
            parsed["suggestions"],
        )
        request.imported_candidate_ids = [
            item.id for item in session.candidates if item.id not in before
        ]
        request.status = "imported"
        request.imported_at = utc_now()
        self.save(request)
        return request

    def load(self, project_dir: str | Path, request_id: str) -> LanguageModelRequest:
        project = Path(LanguageReviewManager().load(project_dir).project_dir).resolve()
        normalized_id = _validated_uuid(request_id)
        path = project / LANGUAGE_MODEL_DIR / normalized_id / "request.json"
        if not path.is_file():
            raise FileNotFoundError(path)
        request = LanguageModelRequest.from_dict(
            json.loads(path.read_text(encoding="utf-8"))
        )
        if request.id != normalized_id or Path(request.project_dir).resolve() != project:
            raise RuntimeError("Language model request path or id mismatch")
        return request

    def list_requests(self, project_dir: str | Path) -> list[LanguageModelRequest]:
        project = Path(LanguageReviewManager().load(project_dir).project_dir).resolve()
        root = project / LANGUAGE_MODEL_DIR
        if not root.is_dir():
            return []
        requests: list[LanguageModelRequest] = []
        for request_dir in root.iterdir():
            if not request_dir.is_dir():
                continue
            try:
                request_id = _validated_uuid(request_dir.name)
            except ValueError:
                continue
            requests.append(self.load(project, request_id))
        return sorted(requests, key=lambda item: item.updated_at, reverse=True)

    def save(self, request: LanguageModelRequest) -> None:
        path = (
            Path(request.project_dir).resolve()
            / LANGUAGE_MODEL_DIR
            / request.id
            / "request.json"
        )
        request.updated_at = utc_now()
        _write_json(path, request.to_dict())

    @staticmethod
    def summary(request: LanguageModelRequest) -> dict[str, Any]:
        return {
            "id": request.id,
            "status": request.status,
            "provider": request.provider,
            "endpoint": request.endpoint,
            "model": request.model,
            "data_scope": request.data_scope,
            "source_sha256": request.source_sha256,
            "paragraph_keys": request.paragraph_keys,
            "input_file": request.input_file,
            "input_sha256": request.input_sha256,
            "configuration_sha256": request.configuration_sha256,
            "content_character_count": request.content_character_count,
            "approved_at": request.approved_at,
            "executed_at": request.executed_at,
            "suggestions_file": request.suggestions_file,
            "suggestions_sha256": request.suggestions_sha256,
            "imported_at": request.imported_at,
            "imported_candidate_ids": request.imported_candidate_ids,
            "error": request.error,
        }

    def _verify(self, request: LanguageModelRequest) -> tuple[str, str]:
        language = LanguageReviewManager()
        session = language.load(request.project_dir)
        language.verify_sources(session)
        if session.source_document != request.source_document:
            raise RuntimeError("Language model source path changed")
        if session.source_sha256 != request.source_sha256:
            raise RuntimeError("Language model source hash changed")
        request_dir = (
            Path(request.project_dir).resolve()
            / LANGUAGE_MODEL_DIR
            / request.id
        )
        input_path = Path(request.input_file).resolve()
        if input_path.parent != request_dir.resolve() or input_path.name != "input.json":
            raise RuntimeError("Language model input path is outside its request directory")
        content = input_path.read_text(encoding="utf-8")
        if len(content) != request.content_character_count:
            raise RuntimeError("Language model input character count changed")
        input_hash = _sha256_text(content)
        if input_hash != request.input_sha256:
            raise RuntimeError("Language model input changed after preview")
        payload = json.loads(content)
        if payload.get("data_scope") != request.data_scope:
            raise RuntimeError("Language model data scope changed")
        if payload.get("source_sha256") != request.source_sha256:
            raise RuntimeError("Language model input source hash changed")
        paragraphs = payload.get("paragraphs")
        if not isinstance(paragraphs, list):
            raise RuntimeError("Language model paragraphs are invalid")
        if [item.get("key") for item in paragraphs] != request.paragraph_keys:
            raise RuntimeError("Language model paragraph selection changed")
        current = {item["key"]: item for item in language.list_paragraphs(request.project_dir)}
        for item in paragraphs:
            key = item["key"]
            if key not in current or item != current[key]:
                raise RuntimeError(f"Language model paragraph changed: {key}")
        configuration_hash = _configuration_hash(request)
        if configuration_hash != request.configuration_sha256:
            raise RuntimeError("Language model provider, endpoint, or model changed")
        if _validate_endpoint(request.provider, request.endpoint) != request.endpoint:
            raise RuntimeError("Language model endpoint is invalid")
        return input_hash, configuration_hash


def _validate_output(parsed: dict[str, Any], paragraphs: dict[str, str]) -> None:
    if set(parsed) != {"suggestions", "uncertainties"}:
        raise RuntimeError("Language model output has unexpected top-level fields")
    if not isinstance(parsed["suggestions"], list) or not isinstance(
        parsed["uncertainties"], list
    ):
        raise RuntimeError("Language model output lists have invalid types")
    spans: dict[str, list[tuple[int, int]]] = {}
    expected_fields = {
        "paragraph_key",
        "category",
        "original_text",
        "replacement_text",
        "rationale",
        "confidence",
    }
    for suggestion in parsed["suggestions"]:
        if not isinstance(suggestion, dict) or set(suggestion) != expected_fields:
            raise RuntimeError("Language suggestion does not match the local schema")
        key = suggestion["paragraph_key"]
        if key not in paragraphs:
            raise RuntimeError(f"Language suggestion cited an unselected paragraph: {key}")
        if suggestion["category"] not in LANGUAGE_CATEGORIES:
            raise RuntimeError("Language suggestion category is invalid")
        original = suggestion["original_text"]
        replacement = suggestion["replacement_text"]
        if not isinstance(original, str) or not original or len(original) > 2000:
            raise RuntimeError("Language suggestion original text is invalid")
        if not isinstance(replacement, str) or not replacement or len(replacement) > 2000:
            raise RuntimeError("Language suggestion replacement text is invalid")
        if original == replacement:
            raise RuntimeError("Language suggestion replacement must change the text")
        if not isinstance(suggestion["rationale"], str) or not suggestion["rationale"].strip():
            raise RuntimeError("Language suggestion rationale cannot be empty")
        confidence = suggestion["confidence"]
        if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
            raise RuntimeError("Language suggestion confidence is invalid")
        if not 0 <= confidence <= 1:
            raise RuntimeError("Language suggestion confidence is outside 0..1")
        positions = [
            match.start()
            for match in re.finditer(re.escape(original), paragraphs[key])
        ]
        if len(positions) != 1:
            raise RuntimeError(
                f"Language original text must occur exactly once in {key}"
            )
        span = (positions[0], positions[0] + len(original))
        if any(span[0] < end and span[1] > start for start, end in spans.get(key, [])):
            raise RuntimeError(f"Language suggestions overlap in {key}")
        spans.setdefault(key, []).append(span)
    uncertainty_fields = {"paragraph_key", "question", "reason"}
    for uncertainty in parsed["uncertainties"]:
        if not isinstance(uncertainty, dict) or set(uncertainty) != uncertainty_fields:
            raise RuntimeError("Language uncertainty does not match the local schema")
        if uncertainty["paragraph_key"] not in paragraphs:
            raise RuntimeError("Language uncertainty cited an unselected paragraph")
        if not isinstance(uncertainty["question"], str) or not isinstance(
            uncertainty["reason"], str
        ):
            raise RuntimeError("Language uncertainty question and reason must be text")


def _validate_endpoint(provider: str, endpoint: str | None) -> str:
    if provider == "openai":
        if endpoint and endpoint != OPENAI_RESPONSES_ENDPOINT:
            raise ValueError("The OpenAI provider uses the official Responses endpoint")
        return OPENAI_RESPONSES_ENDPOINT
    if provider != "responses-compatible":
        raise ValueError(f"Unsupported language model provider: {provider}")
    if not endpoint:
        raise ValueError("responses-compatible language model requires an endpoint")
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Language model endpoint must be an HTTP(S) URL")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Plain HTTP language model is allowed only on localhost")
    return endpoint


def _configuration_hash(request: LanguageModelRequest) -> str:
    return _configuration_hash_values(
        provider=request.provider,
        endpoint=request.endpoint,
        model=request.model,
        data_scope=request.data_scope,
        source_sha256=request.source_sha256,
        paragraph_keys=request.paragraph_keys,
        input_sha256=request.input_sha256,
    )


def _configuration_hash_values(
    *,
    provider: str,
    endpoint: str,
    model: str,
    data_scope: str,
    source_sha256: str,
    paragraph_keys: list[str],
    input_sha256: str,
) -> str:
    canonical = json.dumps(
        {
            "provider": provider,
            "endpoint": endpoint,
            "model": model,
            "data_scope": data_scope,
            "source_sha256": source_sha256,
            "paragraph_keys": paragraph_keys,
            "input_sha256": input_sha256,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return _sha256_text(canonical)


def _parse_structured_response(response: dict[str, Any]) -> dict[str, Any]:
    if response.get("status") not in {None, "completed"}:
        raise RuntimeError(f"Language model response status is {response.get('status')!r}")
    for item in response.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") == "refusal":
                raise RuntimeError(f"Model refused language review: {content.get('refusal', '')}")
            if content.get("type") == "output_text":
                parsed = json.loads(content["text"])
                if not isinstance(parsed, dict):
                    raise RuntimeError("Language model output must be a JSON object")
                return parsed
    raise RuntimeError("Language model response contains no output_text")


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
        raise RuntimeError(f"Language model endpoint returned HTTP {exc.code}: {detail}") from exc


def _validated_uuid(value: str) -> str:
    try:
        normalized = str(uuid.UUID(str(value)))
    except (ValueError, AttributeError) as exc:
        raise ValueError("Invalid language model request id") from exc
    if normalized != str(value).casefold():
        raise ValueError("Invalid language model request id")
    return normalized


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
