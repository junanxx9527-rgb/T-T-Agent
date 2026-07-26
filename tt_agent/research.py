from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from pathlib import Path
from typing import Any

from .agent_models import utc_now
from .research_models import (
    ResearchAttempt,
    ResearchImport,
    ResearchSession,
    ResearchWork,
)
from .research_providers import (
    SUPPORTED_RESEARCH_PROVIDERS,
    Transport,
    search_provider,
)
from .ris import parse_ris


RESEARCH_SESSION_FILE = "research-session.json"
QUERY_PREVIEW_FILE = "query-preview.json"
RESULTS_FILE = "results.json"
REPORT_FILE = "report.md"
DEFAULT_RESEARCH_PROVIDERS = ("crossref", "semantic-scholar", "pubmed")


class ResearchManager:
    """Hash-bound local literature discovery sessions.

    Preparing, approving, and importing RIS are local-only operations. Only
    ``execute`` calls public metadata providers, and it requires an unchanged,
    explicitly approved query preview.
    """

    def prepare(
        self,
        idea: str,
        project_dir: str | Path,
        *,
        providers: list[str] | tuple[str, ...] | None = None,
        limit: int = 20,
        queries: list[str] | tuple[str, ...] | None = None,
    ) -> ResearchSession:
        cleaned_idea = _clean_query(idea, label="Research idea")
        cleaned_queries = [
            _clean_query(query, label="Research query")
            for query in (queries or [cleaned_idea])
        ]
        cleaned_queries = list(dict.fromkeys(cleaned_queries))
        cleaned_providers = _validate_providers(providers or DEFAULT_RESEARCH_PROVIDERS)
        _validate_limit(limit)

        project = Path(project_dir).expanduser().resolve()
        _create_empty_project(project)
        query_hash = _query_hash(cleaned_queries, cleaned_providers, limit)
        preview_path = project / QUERY_PREVIEW_FILE
        preview = _query_preview(cleaned_queries, cleaned_providers, limit, query_hash)
        _write_json(preview_path, preview)
        preview_hash = _sha256_file(preview_path)

        session = ResearchSession(
            schema_version="1.0",
            id=str(uuid.uuid4()),
            state="pending_approval",
            project_dir=str(project),
            idea=cleaned_idea,
            queries=cleaned_queries,
            providers=cleaned_providers,
            limit_per_provider=limit,
            query_sha256=query_hash,
            query_preview_file=str(preview_path),
            query_preview_sha256=preview_hash,
        )
        self.save(session)
        return session

    def approve(self, project_dir: str | Path) -> ResearchSession:
        session = self.load(project_dir)
        if session.state != "pending_approval":
            raise RuntimeError(
                f"Research query cannot be approved from state {session.state!r}"
            )
        current_query_hash, current_preview_hash = self._verify_preview(session)
        session.state = "approved"
        session.approved_at = utc_now()
        session.approved_query_sha256 = current_query_hash
        session.approved_preview_sha256 = current_preview_hash
        session.error = None
        self.save(session)
        return session

    def execute(
        self,
        project_dir: str | Path,
        *,
        transport: Transport | None = None,
        environment: dict[str, str] | None = None,
    ) -> ResearchSession:
        session = self.load(project_dir)
        if session.state != "approved":
            raise RuntimeError("Research execution requires explicit one-time approval")
        try:
            query_hash, preview_hash = self._verify_preview(session)
        except Exception as exc:
            self._invalidate_approval(session, str(exc))
            raise RuntimeError(
                "Approved research query changed; approval has been invalidated"
            ) from exc
        if (
            query_hash != session.approved_query_sha256
            or preview_hash != session.approved_preview_sha256
        ):
            self._invalidate_approval(session, "Approved query or preview hash changed")
            raise RuntimeError(
                "Approved research query changed; approval has been invalidated"
            )

        session.state = "executing"
        session.attempts = []
        session.error = None
        self.save(session)
        discovered: list[ResearchWork] = []
        for query in session.queries:
            for provider in session.providers:
                try:
                    works = search_provider(
                        provider,
                        query,
                        session.limit_per_provider,
                        transport=transport,
                        environment=environment,
                    )
                    discovered.extend(works)
                    session.attempts.append(
                        ResearchAttempt(
                            provider=provider,
                            query=query,
                            status="completed",
                            result_count=len(works),
                        )
                    )
                except Exception as exc:
                    session.attempts.append(
                        ResearchAttempt(
                            provider=provider,
                            query=query,
                            status="failed",
                            error=str(exc),
                        )
                    )
                self.save(session)

        existing = self._load_results(session)
        merged = _rank_works(_deduplicate([*existing, *discovered]), session)
        failures = [attempt for attempt in session.attempts if attempt.status == "failed"]
        successes = [attempt for attempt in session.attempts if attempt.status == "completed"]
        if not successes and not merged:
            session.state = "failed"
            session.error = "All approved research provider requests failed"
            session.executed_at = utc_now()
            self._write_outputs(session, merged)
            self.save(session)
            raise RuntimeError(session.error)

        session.state = "completed_with_warnings" if failures else "completed"
        session.executed_at = utc_now()
        session.error = None
        self._write_outputs(session, merged)
        self.save(session)
        return session

    def import_ris(
        self,
        project_dir: str | Path,
        source_file: str | Path,
        *,
        source_label: str = "local-ris",
    ) -> ResearchSession:
        session = self.load(project_dir)
        source = Path(source_file).expanduser().resolve()
        label = " ".join(source_label.split())
        if not label or len(label) > 100:
            raise ValueError("RIS source label must contain 1 to 100 characters")
        source_hash = _sha256_file(source)
        imported = parse_ris(source, source_label=label)
        existing = self._load_results(session)
        merged = _rank_works(_deduplicate([*existing, *imported]), session)
        session.imports.append(
            ResearchImport(
                source_label=label,
                source_file=str(source),
                source_sha256=source_hash,
                imported_count=len(imported),
            )
        )
        self._write_outputs(session, merged)
        self.save(session)
        return session

    def load(self, project_dir: str | Path) -> ResearchSession:
        path = _session_path(project_dir)
        if not path.is_file():
            raise FileNotFoundError(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise RuntimeError("Research session must be a JSON object")
        session = ResearchSession.from_dict(payload)
        expected_project = str(path.parent.resolve())
        if str(Path(session.project_dir).resolve()) != expected_project:
            raise RuntimeError("Research session project path does not match its location")
        return session

    def list_results(self, project_dir: str | Path) -> list[ResearchWork]:
        session = self.load(project_dir)
        return self._load_results(session)

    def save(self, session: ResearchSession) -> None:
        path = _session_path(session.project_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        session.updated_at = utc_now()
        _write_json(path, session.to_dict())

    @staticmethod
    def summary(session: ResearchSession) -> dict[str, Any]:
        return {
            "id": session.id,
            "state": session.state,
            "data_scope": session.data_scope,
            "providers": session.providers,
            "queries": session.queries,
            "limit_per_provider": session.limit_per_provider,
            "query_sha256": session.query_sha256,
            "query_preview_file": session.query_preview_file,
            "approved_at": session.approved_at,
            "executed_at": session.executed_at,
            "result_count": session.result_count,
            "results_file": session.results_file,
            "report_file": session.report_file,
            "attempts": [attempt.to_dict() for attempt in session.attempts],
            "imports": [item.to_dict() for item in session.imports],
            "error": session.error,
        }

    def _verify_preview(self, session: ResearchSession) -> tuple[str, str]:
        if session.data_scope != "query_text_only":
            raise RuntimeError("Research session data scope changed after preparation")
        providers = _validate_providers(session.providers)
        _validate_limit(session.limit_per_provider)
        queries = [_clean_query(value, label="Research query") for value in session.queries]
        if queries != session.queries or len(set(queries)) != len(queries):
            raise RuntimeError("Research query list is not canonical")
        current_query_hash = _query_hash(queries, providers, session.limit_per_provider)
        if current_query_hash != session.query_sha256:
            raise RuntimeError("Research query configuration changed after preparation")
        preview_path = Path(session.query_preview_file or "").resolve()
        project = Path(session.project_dir).resolve()
        if preview_path.parent != project or preview_path.name != QUERY_PREVIEW_FILE:
            raise RuntimeError("Research query preview path is outside the project")
        current_preview_hash = _sha256_file(preview_path)
        if current_preview_hash != session.query_preview_sha256:
            raise RuntimeError("Research query preview changed after preparation")
        expected_preview = _query_preview(
            queries, providers, session.limit_per_provider, current_query_hash
        )
        actual_preview = json.loads(preview_path.read_text(encoding="utf-8"))
        if actual_preview != expected_preview:
            raise RuntimeError("Research query preview does not match the session")
        return current_query_hash, current_preview_hash

    def _invalidate_approval(self, session: ResearchSession, reason: str) -> None:
        session.state = "approval_invalidated"
        session.error = reason
        self.save(session)

    def _load_results(self, session: ResearchSession) -> list[ResearchWork]:
        if not session.results_file:
            return []
        path = Path(session.results_file).resolve()
        project = Path(session.project_dir).resolve()
        if path.parent != project or path.name != RESULTS_FILE:
            raise RuntimeError("Research results path is outside the project")
        if not path.exists():
            raise FileNotFoundError(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise RuntimeError("Research results must be a JSON array")
        return [ResearchWork.from_dict(item) for item in payload]

    def _write_outputs(
        self, session: ResearchSession, works: list[ResearchWork]
    ) -> None:
        project = Path(session.project_dir).resolve()
        results_path = project / RESULTS_FILE
        report_path = project / REPORT_FILE
        _write_json(results_path, [work.to_dict() for work in works])
        report_path.write_text(_render_report(session, works), encoding="utf-8")
        session.results_file = str(results_path)
        session.report_file = str(report_path)
        session.result_count = len(works)


def _query_preview(
    queries: list[str], providers: list[str], limit: int, query_hash: str
) -> dict[str, Any]:
    provider_notes = {
        "crossref": "Public bibliographic metadata; contact email is optional.",
        "semantic-scholar": "Public paper metadata; API key is optional but recommended.",
        "openalex": "Public scholarly metadata; OPENALEX_API_KEY is required.",
        "pubmed": "NCBI bibliographic metadata; contact email and API key are optional.",
    }
    return {
        "schema_version": "1.0",
        "action": "public_literature_metadata_search",
        "data_scope": "query_text_only",
        "outbound_fields": ["query_text", "result_limit", "provider_credentials_if_configured"],
        "excluded_fields": ["local_docx", "local_pdf", "paper_full_text", "local_ris_content"],
        "queries": queries,
        "providers": providers,
        "limit_per_provider": limit,
        "query_sha256": query_hash,
        "provider_notes": {provider: provider_notes[provider] for provider in providers},
        "notice": "Approval authorizes one execution of exactly this preview.",
    }


def _query_hash(queries: list[str], providers: list[str], limit: int) -> str:
    payload = {
        "data_scope": "query_text_only",
        "queries": queries,
        "providers": providers,
        "limit_per_provider": limit,
    }
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_providers(values: list[str] | tuple[str, ...]) -> list[str]:
    providers = [str(value).strip().casefold() for value in values]
    if not providers:
        raise ValueError("At least one research provider is required")
    if len(set(providers)) != len(providers):
        raise ValueError("Research providers must not contain duplicates")
    unsupported = [
        provider for provider in providers if provider not in SUPPORTED_RESEARCH_PROVIDERS
    ]
    if unsupported:
        raise ValueError(f"Unsupported research provider(s): {', '.join(unsupported)}")
    return providers


def _validate_limit(value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
        raise ValueError("Research provider limit must be an integer between 1 and 100")


def _clean_query(value: str, *, label: str) -> str:
    cleaned = " ".join(str(value).split())
    if not cleaned:
        raise ValueError(f"{label} cannot be empty")
    if len(cleaned) > 1000:
        raise ValueError(f"{label} cannot exceed 1000 characters")
    return cleaned


def _create_empty_project(project: Path) -> None:
    if project.exists():
        if not project.is_dir():
            raise ValueError("Research project path must be a directory")
        if any(project.iterdir()):
            raise FileExistsError("Research project directory must be new or empty")
    else:
        project.mkdir(parents=True)


def _session_path(project_dir: str | Path) -> Path:
    return Path(project_dir).expanduser().resolve() / RESEARCH_SESSION_FILE


def _sha256_file(path: str | Path) -> str:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(source)
    return hashlib.sha256(source.read_bytes()).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _deduplicate(works: list[ResearchWork]) -> list[ResearchWork]:
    merged: list[ResearchWork] = []
    for work in works:
        existing = next((item for item in merged if _same_work(item, work)), None)
        if existing is None:
            merged.append(ResearchWork.from_dict(work.to_dict()))
        else:
            _merge_work(existing, work)
    return merged


def _same_work(left: ResearchWork, right: ResearchWork) -> bool:
    if left.doi and right.doi:
        return _normalize_doi(left.doi) == _normalize_doi(right.doi)
    left_title = re.sub(r"[^\w\u3400-\u9fff]+", "", left.title.casefold())
    right_title = re.sub(r"[^\w\u3400-\u9fff]+", "", right.title.casefold())
    return bool(left_title and left_title == right_title)


def _normalize_doi(value: str) -> str:
    doi = value.strip().casefold()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix) :]
    return doi


def _merge_work(left: ResearchWork, right: ResearchWork) -> ResearchWork:
    left.id = left.id if not right.doi else f"doi:{_normalize_doi(right.doi)}"
    left.title = left.title or right.title
    left.authors = _union(left.authors, right.authors)
    left.year = left.year if left.year is not None else right.year
    left.venue = left.venue or right.venue
    left.doi = left.doi or right.doi
    if len(right.abstract or "") > len(left.abstract or ""):
        left.abstract = right.abstract
    left.url = left.url or right.url
    left.open_access_url = left.open_access_url or right.open_access_url
    counts = [value for value in (left.citation_count, right.citation_count) if value is not None]
    left.citation_count = max(counts) if counts else None
    left.keywords = _union(left.keywords, right.keywords)
    left.external_ids.update(right.external_ids)
    left.sources = _union(left.sources, right.sources)
    return left


def _union(left: list[str], right: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in [*left, *right]:
        key = value.casefold().strip()
        if key and key not in seen:
            seen.add(key)
            result.append(value)
    return result


def _rank_works(works: list[ResearchWork], session: ResearchSession) -> list[ResearchWork]:
    query_tokens = _tokens(" ".join([session.idea, *session.queries]))
    for work in works:
        title_tokens = _tokens(work.title)
        body_tokens = _tokens(" ".join([work.abstract or "", *work.keywords]))
        if not query_tokens:
            score = 0.0
        else:
            title_hits = len(query_tokens & title_tokens) / len(query_tokens)
            body_hits = len(query_tokens & body_tokens) / len(query_tokens)
            citation_signal = math.log1p(max(work.citation_count or 0, 0)) / 20
            score = min(1.0, 0.72 * title_hits + 0.23 * body_hits + 0.05 * citation_signal)
        work.relevance_score = round(score, 4)
    return sorted(
        works,
        key=lambda item: (
            -item.relevance_score,
            -(item.citation_count or 0),
            -(item.year or 0),
            item.title.casefold(),
        ),
    )


def _tokens(value: str) -> set[str]:
    value = value.casefold()
    result = set(re.findall(r"[a-z0-9][a-z0-9._+-]+", value))
    for sequence in re.findall(r"[\u3400-\u9fff]+", value):
        if len(sequence) <= 2:
            result.add(sequence)
        else:
            result.update(sequence[index : index + 2] for index in range(len(sequence) - 1))
    return result


def _render_report(session: ResearchSession, works: list[ResearchWork]) -> str:
    failed = [attempt for attempt in session.attempts if attempt.status == "failed"]
    lines = [
        "# 文献检索报告",
        "",
        f"- 研究选题：{session.idea}",
        f"- 数据范围：仅向已批准的数据源发送查询文本，不发送本地论文或 RIS 内容",
        f"- 查询：{'；'.join(session.queries)}",
        f"- 数据源：{', '.join(session.providers)}",
        f"- 去重后结果：{len(works)}",
        f"- 会话状态：{session.state}",
        "",
    ]
    if failed:
        lines.extend(["## 数据源警告", ""])
        for attempt in failed:
            lines.append(f"- {attempt.provider} / {attempt.query}: {attempt.error}")
        lines.append("")
    lines.extend(["## 检索结果", ""])
    if not works:
        lines.extend(["暂无可用结果。", ""])
    for index, work in enumerate(works, start=1):
        lines.append(f"### {index}. {work.title}")
        lines.append("")
        metadata = []
        if work.authors:
            metadata.append("作者：" + ", ".join(work.authors))
        if work.year:
            metadata.append(f"年份：{work.year}")
        if work.venue:
            metadata.append("来源：" + work.venue)
        if work.doi:
            metadata.append("DOI：" + work.doi)
        metadata.append("数据源：" + ", ".join(work.sources))
        metadata.append(f"相关性：{work.relevance_score:.4f}")
        lines.extend(f"- {item}" for item in metadata)
        if work.url:
            lines.append(f"- 链接：{work.url}")
        if work.open_access_url:
            lines.append(f"- 开放获取：{work.open_access_url}")
        if work.abstract:
            excerpt = " ".join(work.abstract.split())[:600]
            lines.extend(["", excerpt])
        lines.append("")
    lines.extend(
        [
            "## 结论边界",
            "",
            "本报告是公开元数据与本地 RIS 的检索整理结果，不等同于全文精读或证据化综述。",
            "标题、摘要、引文数和开放获取状态可能不完整，关键结论必须回到原文核对。",
            "",
        ]
    )
    return "\n".join(lines)
