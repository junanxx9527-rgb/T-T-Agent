from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .agent_models import utc_now


@dataclass(slots=True)
class ResearchWork:
    id: str
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    doi: str | None = None
    abstract: str | None = None
    url: str | None = None
    open_access_url: str | None = None
    citation_count: int | None = None
    keywords: list[str] = field(default_factory=list)
    external_ids: dict[str, str] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    relevance_score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ResearchWork":
        return cls(**data)


@dataclass(slots=True)
class ResearchAttempt:
    provider: str
    query: str
    status: str
    result_count: int = 0
    error: str | None = None
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ResearchAttempt":
        return cls(**data)


@dataclass(slots=True)
class ResearchImport:
    source_label: str
    source_file: str
    source_sha256: str
    imported_count: int
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ResearchImport":
        return cls(**data)


@dataclass(slots=True)
class ResearchSession:
    schema_version: str
    id: str
    state: str
    project_dir: str
    idea: str
    queries: list[str]
    providers: list[str]
    limit_per_provider: int
    query_sha256: str
    data_scope: str = "query_text_only"
    query_preview_file: str | None = None
    query_preview_sha256: str | None = None
    approved_query_sha256: str | None = None
    approved_preview_sha256: str | None = None
    approved_at: str | None = None
    executed_at: str | None = None
    attempts: list[ResearchAttempt] = field(default_factory=list)
    imports: list[ResearchImport] = field(default_factory=list)
    results_file: str | None = None
    report_file: str | None = None
    result_count: int = 0
    error: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ResearchSession":
        payload = dict(data)
        payload["attempts"] = [
            ResearchAttempt.from_dict(item) for item in data.get("attempts", [])
        ]
        payload["imports"] = [
            ResearchImport.from_dict(item) for item in data.get("imports", [])
        ]
        return cls(**payload)
