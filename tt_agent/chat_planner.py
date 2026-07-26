from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .agent_models import utc_now


OPENAI_RESPONSES_ENDPOINT = "https://api.openai.com/v1/responses"
PLANNER_HOME_DIR = "planner-requests"
PLANNER_WORKSPACE_DIR = "agent-planner"
MAX_CONTEXT_MESSAGES = 6
MAX_PLANNER_INPUT_CHARACTERS = 50_000

PLANNER_TOOL_NAMES = (
    "none",
    "format.answer_question",
    "format.next_stage",
    "format.review_stage",
    "format.retry_pdf",
    "research.approve_query",
    "research.run_approved_query",
    "research.search_local_evidence",
    "language.apply_review",
)

CHAT_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "message": {"type": "string"},
        "intent": {
            "type": "string",
            "enum": ["format", "research", "language", "workspace", "general", "unknown"],
        },
        "needs_clarification": {"type": "boolean"},
        "clarification_question": {"type": "string"},
        "tool_call": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "enum": list(PLANNER_TOOL_NAMES)},
                "accepted": {"type": "boolean"},
                "note": {"type": "string"},
                "query": {"type": "string"},
                "question_id": {"type": "string"},
                "answer": {"type": "string"},
            },
            "required": [
                "name",
                "accepted",
                "note",
                "query",
                "question_id",
                "answer",
            ],
            "additionalProperties": False,
        },
    },
    "required": [
        "message",
        "intent",
        "needs_clarification",
        "clarification_question",
        "tool_call",
    ],
    "additionalProperties": False,
}


@dataclass(slots=True)
class ChatPlannerRequest:
    schema_version: str
    id: str
    status: str
    project_dir: str | None
    provider: str
    endpoint: str
    model: str
    data_scope: str
    user_message_id: str
    input_file: str
    input_sha256: str
    configuration_sha256: str
    content_character_count: int
    approved_input_sha256: str | None = None
    approved_configuration_sha256: str | None = None
    approved_at: str | None = None
    network_attempted_at: str | None = None
    executed_at: str | None = None
    response_file: str | None = None
    plan_file: str | None = None
    plan: dict[str, Any] | None = None
    tool_started_at: str | None = None
    tool_executed_at: str | None = None
    error: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChatPlannerRequest":
        return cls(**data)


@dataclass(slots=True)
class ChatPlannerResult:
    parsed: dict[str, Any]
    raw_response: dict[str, Any]


class PlannerTransport(Protocol):
    def __call__(
        self,
        endpoint: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout: int,
    ) -> dict[str, Any]: ...


class ChatPlannerGateway:
    """Responses adapter that can only propose allowlisted application actions."""

    def __init__(self, transport: PlannerTransport | None = None) -> None:
        self.transport = transport or _http_transport

    def generate(
        self,
        request: ChatPlannerRequest,
        content: str,
        *,
        api_key: str | None,
        timeout: int = 120,
    ) -> ChatPlannerResult:
        if request.provider == "openai" and not api_key:
            raise RuntimeError("OPENAI_API_KEY is required for the OpenAI provider")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": request.model,
            "store": False,
            "instructions": (
                "You are the intent planner for a local-first academic document agent. "
                "Use only the supplied conversation text and workspace metadata. Never claim "
                "that a tool ran, never add academic facts, and never infer approval for network "
                "access from vague language. Propose at most one listed tool. If information is "
                "missing or the request is ambiguous, set needs_clarification to true, use tool "
                "name none, and ask one concise question in Chinese. When answering a pending "
                "format question, copy its exact id and one valid answer value. For a home conversation, "
                "classify the task intent but do not propose a workspace tool. The message must "
                "be concise Chinese. Unused tool arguments must be empty strings or false."
            ),
            "input": content,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "tt_agent_conversation_plan",
                    "strict": True,
                    "schema": CHAT_PLAN_SCHEMA,
                }
            },
        }
        raw = self.transport(request.endpoint, headers, payload, timeout)
        parsed = _parse_structured_response(raw)
        _validate_plan(parsed, json.loads(content))
        return ChatPlannerResult(parsed=parsed, raw_response=raw)


class ChatPlannerManager:
    """Hash-bound, one-time approval for natural-language model planning."""

    def __init__(
        self,
        data_root: str | Path,
        *,
        gateway: ChatPlannerGateway | None = None,
    ) -> None:
        self.data_root = Path(data_root).expanduser().resolve()
        self.gateway = gateway or ChatPlannerGateway()

    def prepare(
        self,
        *,
        user_message_id: str,
        user_message: str,
        attachments: list[str],
        conversation: list[dict[str, Any]],
        workspace: dict[str, Any] | None,
        tools: list[dict[str, str]],
        provider: str,
        model: str,
        endpoint: str | None = None,
    ) -> ChatPlannerRequest:
        cleaned_model = " ".join(str(model).split())
        if not cleaned_model:
            raise ValueError("Conversation model cannot be empty")
        normalized_provider = normalize_provider(provider)
        resolved_endpoint = validate_endpoint(normalized_provider, endpoint)
        project_dir = (
            str(Path(workspace["session"]["project_dir"]).resolve())
            if workspace is not None
            else None
        )
        allowed_tools = _tools_for_workspace(tools, workspace)
        input_payload = {
            "schema_version": "1.0",
            "data_scope": "conversation_text_attachment_names_workspace_metadata",
            "current_message": user_message,
            "attachments": [
                {"name": Path(value).name, "type": Path(value).suffix.casefold()}
                for value in attachments
            ],
            "recent_messages": _recent_messages(conversation, user_message_id),
            "workspace": _workspace_summary(workspace),
            "available_tools": allowed_tools,
        }
        content = json.dumps(input_payload, ensure_ascii=False, indent=2) + "\n"
        if len(content) > MAX_PLANNER_INPUT_CHARACTERS:
            raise ValueError(
                f"Conversation planner input cannot exceed {MAX_PLANNER_INPUT_CHARACTERS} characters"
            )
        request_id = str(uuid.uuid4())
        request_dir = self._request_dir(project_dir, request_id)
        request_dir.mkdir(parents=True, exist_ok=False)
        input_path = request_dir / "input.json"
        input_path.write_text(content, encoding="utf-8")
        input_hash = _sha256_text(content)
        configuration_hash = _configuration_hash(
            provider=normalized_provider,
            endpoint=resolved_endpoint,
            model=cleaned_model,
            project_dir=project_dir,
            user_message_id=user_message_id,
            input_sha256=input_hash,
        )
        request = ChatPlannerRequest(
            schema_version="1.0",
            id=request_id,
            status="pending_approval",
            project_dir=project_dir,
            provider=normalized_provider,
            endpoint=resolved_endpoint,
            model=cleaned_model,
            data_scope="conversation_text_attachment_names_workspace_metadata",
            user_message_id=user_message_id,
            input_file=str(input_path),
            input_sha256=input_hash,
            configuration_sha256=configuration_hash,
            content_character_count=len(content),
        )
        self.save(request)
        return request

    def approve(self, request_id: str, project_dir: str | Path | None = None) -> ChatPlannerRequest:
        request = self.load(request_id, project_dir)
        if request.status != "pending_approval":
            raise RuntimeError(
                f"Conversation planner cannot be approved from status {request.status!r}"
            )
        input_hash, configuration_hash = self._current_hashes(request)
        if (
            input_hash != request.input_sha256
            or configuration_hash != request.configuration_sha256
        ):
            raise RuntimeError("Conversation planner input or configuration changed after preview")
        request.status = "approved"
        request.approved_input_sha256 = input_hash
        request.approved_configuration_sha256 = configuration_hash
        request.approved_at = utc_now()
        request.updated_at = utc_now()
        request.error = None
        self.save(request)
        return request

    def execute(
        self,
        request_id: str,
        project_dir: str | Path | None = None,
        *,
        api_key: str | None,
    ) -> ChatPlannerRequest:
        request = self.load(request_id, project_dir)
        if request.status != "approved":
            raise RuntimeError("Conversation model request requires explicit one-time approval")
        if request.provider == "openai" and not api_key:
            raise RuntimeError("OPENAI_API_KEY is required for the OpenAI provider")
        input_hash, configuration_hash = self._current_hashes(request)
        if (
            input_hash != request.input_sha256
            or configuration_hash != request.configuration_sha256
            or input_hash != request.approved_input_sha256
            or configuration_hash != request.approved_configuration_sha256
        ):
            request.status = "approval_invalidated"
            request.error = "Approved conversation input or configuration changed"
            request.updated_at = utc_now()
            self.save(request)
            raise RuntimeError("Conversation request changed; approval has been invalidated")
        request.status = "executing"
        request.updated_at = utc_now()
        self.save(request)
        try:
            content = Path(request.input_file).read_text(encoding="utf-8")
            request.network_attempted_at = utc_now()
            request.updated_at = utc_now()
            self.save(request)
            result = self.gateway.generate(request, content, api_key=api_key)
            request_dir = Path(request.input_file).parent
            response_path = request_dir / "response.json"
            plan_path = request_dir / "plan.json"
            _write_json(response_path, result.raw_response)
            _write_json(plan_path, result.parsed)
            request.status = "completed"
            request.executed_at = utc_now()
            request.updated_at = utc_now()
            request.response_file = str(response_path)
            request.plan_file = str(plan_path)
            request.plan = result.parsed
            request.error = None
            self.save(request)
            return request
        except Exception as exc:
            request.status = "failed"
            request.error = str(exc)
            request.updated_at = utc_now()
            self.save(request)
            raise

    def cancel(self, request_id: str, project_dir: str | Path | None = None) -> ChatPlannerRequest:
        request = self.load(request_id, project_dir)
        if request.status not in {"pending_approval", "approved"}:
            raise RuntimeError(
                f"Conversation planner cannot be cancelled from status {request.status!r}"
            )
        request.status = "cancelled"
        request.updated_at = utc_now()
        request.error = None
        self.save(request)
        return request

    def supersede_active(self, project_dir: str | Path | None = None) -> None:
        for request in self.list_requests(project_dir):
            if request.status not in {"pending_approval", "approved"}:
                continue
            request.status = "superseded"
            request.updated_at = utc_now()
            request.error = "A newer conversation message replaced this request"
            self.save(request)

    def begin_tool(self, request_id: str, project_dir: str | Path | None = None) -> ChatPlannerRequest:
        request = self.load(request_id, project_dir)
        if request.status not in {"completed", "tool_failed"}:
            raise RuntimeError(f"Proposed tool cannot run from status {request.status!r}")
        if not request.plan or request.plan["tool_call"]["name"] == "none":
            raise RuntimeError("Conversation plan contains no tool proposal")
        request.status = "tool_executing"
        request.tool_started_at = utc_now()
        request.updated_at = utc_now()
        request.error = None
        self.save(request)
        return request

    def finish_tool(
        self,
        request_id: str,
        project_dir: str | Path | None = None,
        *,
        error: str | None = None,
    ) -> ChatPlannerRequest:
        request = self.load(request_id, project_dir)
        if request.status != "tool_executing":
            raise RuntimeError(f"Tool result cannot be recorded from status {request.status!r}")
        request.status = "tool_failed" if error else "tool_executed"
        request.error = error
        request.tool_executed_at = utc_now() if error is None else None
        request.updated_at = utc_now()
        self.save(request)
        return request

    def list_requests(self, project_dir: str | Path | None = None) -> list[ChatPlannerRequest]:
        root = self._root(project_dir)
        if not root.is_dir():
            return []
        requests: list[ChatPlannerRequest] = []
        for path in root.glob("*/request.json"):
            try:
                requests.append(self.load(path.parent.name, project_dir))
            except (OSError, TypeError, ValueError, RuntimeError, KeyError, json.JSONDecodeError):
                continue
        return sorted(requests, key=lambda item: item.created_at, reverse=True)

    def load(self, request_id: str, project_dir: str | Path | None = None) -> ChatPlannerRequest:
        path = self._request_path(project_dir, request_id)
        if not path.is_file():
            raise FileNotFoundError(path)
        request = ChatPlannerRequest.from_dict(json.loads(path.read_text(encoding="utf-8")))
        if request.project_dir != _normalized_optional_path(project_dir):
            raise RuntimeError("Conversation planner scope mismatch")
        expected_input = path.parent / "input.json"
        if Path(request.input_file).resolve() != expected_input.resolve():
            raise RuntimeError("Conversation planner input path is outside its request directory")
        return request

    def save(self, request: ChatPlannerRequest) -> None:
        path = self._request_path(request.project_dir, request.id)
        _write_json(path, request.to_dict())

    def summary(self, request: ChatPlannerRequest) -> dict[str, Any]:
        try:
            content = Path(request.input_file).read_text(encoding="utf-8")
            input_integrity = (
                "verified" if _sha256_text(content) == request.input_sha256 else "changed"
            )
        except OSError:
            content = ""
            input_integrity = "missing"
        return {
            "id": request.id,
            "status": request.status,
            "project_dir": request.project_dir,
            "provider": request.provider,
            "endpoint": request.endpoint,
            "model": request.model,
            "data_scope": request.data_scope,
            "user_message_id": request.user_message_id,
            "input_sha256": request.input_sha256,
            "input_integrity": input_integrity,
            "input_content": content,
            "content_character_count": request.content_character_count,
            "approved_at": request.approved_at,
            "network_attempted_at": request.network_attempted_at,
            "executed_at": request.executed_at,
            "plan": request.plan,
            "error": request.error,
        }

    def _current_hashes(self, request: ChatPlannerRequest) -> tuple[str, str]:
        content = Path(request.input_file).read_text(encoding="utf-8")
        input_hash = _sha256_text(content)
        configuration_hash = _configuration_hash(
            provider=request.provider,
            endpoint=request.endpoint,
            model=request.model,
            project_dir=request.project_dir,
            user_message_id=request.user_message_id,
            input_sha256=input_hash,
        )
        return input_hash, configuration_hash

    def _root(self, project_dir: str | Path | None) -> Path:
        if project_dir is None:
            return self.data_root / "conversations" / PLANNER_HOME_DIR
        return Path(project_dir).expanduser().resolve() / PLANNER_WORKSPACE_DIR

    def _request_dir(self, project_dir: str | Path | None, request_id: str) -> Path:
        _validate_request_id(request_id)
        return self._root(project_dir) / request_id

    def _request_path(self, project_dir: str | Path | None, request_id: str) -> Path:
        return self._request_dir(project_dir, request_id) / "request.json"


def normalize_provider(provider: str) -> str:
    cleaned = str(provider).strip().casefold()
    if cleaned == "compatible":
        return "responses-compatible"
    if cleaned not in {"openai", "responses-compatible"}:
        raise ValueError(f"Unsupported model provider: {provider}")
    return cleaned


def validate_endpoint(provider: str, endpoint: str | None) -> str:
    normalized = normalize_provider(provider)
    if normalized == "openai":
        if endpoint and endpoint != OPENAI_RESPONSES_ENDPOINT:
            raise ValueError("The OpenAI provider uses the fixed official Responses endpoint")
        return OPENAI_RESPONSES_ENDPOINT
    if not endpoint:
        raise ValueError("A Responses-compatible provider requires an endpoint")
    cleaned = endpoint.strip()
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Endpoint must be an HTTP(S) URL")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Plain HTTP is allowed only for a local model endpoint")
    return cleaned


def _recent_messages(messages: list[dict[str, Any]], current_id: str) -> list[dict[str, str]]:
    recent: list[dict[str, str]] = []
    for item in messages:
        if item.get("id") == current_id:
            continue
        role = item.get("role")
        content = item.get("content")
        if role in {"user", "assistant"} and isinstance(content, str):
            recent.append({"role": role, "content": content})
    return recent[-MAX_CONTEXT_MESSAGES:]


def _workspace_summary(workspace: dict[str, Any] | None) -> dict[str, Any] | None:
    if workspace is None:
        return None
    session = workspace["session"]
    summary: dict[str, Any] = {"kind": workspace["kind"], "state": session["state"]}
    if workspace["kind"] == "format":
        pending = []
        for item in session.get("questions", []):
            if item.get("answer") is not None:
                continue
            options = item.get("options", [])
            if item["kind"] == "confirmation" and not options:
                options = [
                    {"value": "yes", "label": "允许"},
                    {"value": "no", "label": "不允许"},
                ]
            options = [
                {
                    "value": (
                        option["value"]
                        if isinstance(option["value"], str)
                        else json.dumps(option["value"], ensure_ascii=False)
                    ),
                    "label": option["label"],
                }
                for option in options
            ]
            pending.append(
                {
                    "id": item["id"],
                    "prompt": item["prompt"],
                    "kind": item["kind"],
                    "options": options,
                    "min_value": item.get("min_value"),
                    "max_value": item.get("max_value"),
                    "step_value": item.get("step_value"),
                    "integer_only": item.get("integer_only", False),
                    "unit": item.get("unit"),
                }
            )
        summary["pending_questions"] = pending
    return summary


def _tools_for_workspace(
    tools: list[dict[str, str]], workspace: dict[str, Any] | None
) -> list[dict[str, str]]:
    if workspace is None:
        return []
    prefix = f"{workspace['kind']}."
    return [
        {"name": item["name"], "scope": item["scope"], "description": item["description"]}
        for item in tools
        if item["name"].startswith(prefix)
    ]


def _validate_plan(plan: dict[str, Any], input_payload: dict[str, Any]) -> None:
    if not isinstance(plan, dict) or set(plan) != {
        "message",
        "intent",
        "needs_clarification",
        "clarification_question",
        "tool_call",
    }:
        raise RuntimeError("Conversation plan has an invalid top-level shape")
    if not isinstance(plan["message"], str) or not plan["message"].strip():
        raise RuntimeError("Conversation plan message cannot be empty")
    if plan["intent"] not in {"format", "research", "language", "workspace", "general", "unknown"}:
        raise RuntimeError("Conversation plan intent is invalid")
    if not isinstance(plan["needs_clarification"], bool):
        raise RuntimeError("Conversation clarification flag must be boolean")
    if not isinstance(plan["clarification_question"], str):
        raise RuntimeError("Conversation clarification question must be a string")
    tool = plan["tool_call"]
    if not isinstance(tool, dict) or set(tool) != {
        "name",
        "accepted",
        "note",
        "query",
        "question_id",
        "answer",
    }:
        raise RuntimeError("Conversation tool proposal has an invalid shape")
    if tool["name"] not in PLANNER_TOOL_NAMES:
        raise RuntimeError("Conversation tool proposal is not allowlisted")
    if not isinstance(tool["accepted"], bool) or not all(
        isinstance(tool[key], str)
        for key in ("note", "query", "question_id", "answer")
    ):
        raise RuntimeError("Conversation tool arguments are invalid")
    if plan["needs_clarification"] and tool["name"] != "none":
        raise RuntimeError("A clarification response cannot also propose a tool")
    available = {item["name"] for item in input_payload.get("available_tools", [])}
    if tool["name"] != "none" and tool["name"] not in available:
        raise RuntimeError("Conversation model proposed a tool outside the active workspace")
    if tool["name"] == "research.search_local_evidence":
        query = " ".join(tool["query"].split())
        if not query or len(query) > 2_000:
            raise RuntimeError("Local evidence query must contain 1 to 2000 characters")
    if tool["name"] == "format.answer_question":
        pending = {
            item["id"]: item
            for item in (input_payload.get("workspace") or {}).get("pending_questions", [])
        }
        question = pending.get(tool["question_id"])
        if question is None:
            raise RuntimeError("Conversation model referenced an unknown format question")
        options = {item["value"] for item in question.get("options", [])}
        if options and tool["answer"] not in options:
            raise RuntimeError("Conversation model proposed an invalid format answer")
        if not tool["answer"].strip():
            raise RuntimeError("Conversation model proposed an empty format answer")


def _configuration_hash(**values: Any) -> str:
    content = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return _sha256_text(content)


def _normalized_optional_path(value: str | Path | None) -> str | None:
    return str(Path(value).expanduser().resolve()) if value is not None else None


def _validate_request_id(request_id: str) -> None:
    try:
        if str(uuid.UUID(str(request_id))) != str(request_id).lower():
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise ValueError("Invalid conversation planner request id") from exc


def _sha256_text(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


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
                    raise RuntimeError("Conversation plan must be a JSON object")
                return parsed
    raise RuntimeError("Responses API result contains no output_text")


def _http_transport(
    endpoint: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int,
) -> dict[str, Any]:
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:2_000]
        raise RuntimeError(f"Conversation model HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Conversation model network error: {exc.reason}") from exc
