from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class AgentQuestion:
    id: str
    prompt: str
    reason: str
    required: bool = True
    answer: Any | None = None
    kind: str = "confirmation"
    options: list[dict[str, Any]] = field(default_factory=list)
    scope: str | None = None
    field: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    step_value: float | None = None
    integer_only: bool = False
    unit: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentQuestion":
        return cls(**data)


@dataclass(slots=True)
class AgentStage:
    id: str
    label: str
    category: str
    issue_count: int
    status: str = "pending"
    input_document: str | None = None
    output_document: str | None = None
    remaining_issue_count: int | None = None
    generated_sha256: str | None = None
    reviewed_sha256: str | None = None
    review_note: str | None = None
    attempt_count: int = 0
    audit_report: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentStage":
        return cls(**data)


@dataclass(slots=True)
class AgentEvent:
    action: str
    detail: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentEvent":
        return cls(**data)


@dataclass(slots=True)
class AgentSession:
    schema_version: str
    id: str
    state: str
    project_dir: str
    original_document: str
    current_document: str
    rule_pack_path: str
    memory_dir: str
    export_pdf: bool = False
    pdf_provider: str = "auto"
    pdf_provider_used: str | None = None
    pdf_export_report: str | None = None
    privacy_mode: str = "local_only"
    questions: list[AgentQuestion] = field(default_factory=list)
    stages: list[AgentStage] = field(default_factory=list)
    events: list[AgentEvent] = field(default_factory=list)
    final_document: str | None = None
    final_pdf: str | None = None
    final_report: str | None = None
    compilation_report: str | None = None
    template_preview: str | None = None
    reference_document: str | None = None
    template_fidelity_report: str | None = None
    final_acceptance_report: str | None = None
    final_review_status: str = "not_required"
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentSession":
        payload = dict(data)
        payload["questions"] = [AgentQuestion.from_dict(item) for item in data.get("questions", [])]
        payload["stages"] = [AgentStage.from_dict(item) for item in data.get("stages", [])]
        payload["events"] = [AgentEvent.from_dict(item) for item in data.get("events", [])]
        return cls(**payload)

    @property
    def pending_questions(self) -> list[AgentQuestion]:
        return [question for question in self.questions if question.required and question.answer is None]

    def add_event(self, action: str, **detail: Any) -> None:
        self.events.append(AgentEvent(action=action, detail=detail))
        self.updated_at = utc_now()
