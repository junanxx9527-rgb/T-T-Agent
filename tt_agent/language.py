from __future__ import annotations

import hashlib
import json
import re
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterator

from docx import Document
from lxml import etree

from .agent_models import utc_now


LANGUAGE_SESSION_FILE = "language-session.json"

CONSERVATIVE_TYPO_RULES = {
    "按步就班": "按部就班",
    "报怨": "抱怨",
    "并行不背": "并行不悖",
    "不径而走": "不胫而走",
    "功亏一匮": "功亏一篑",
    "既往不究": "既往不咎",
    "迫不急待": "迫不及待",
    "相题并论": "相提并论",
    "再接再励": "再接再厉",
    "一如继往": "一如既往",
    "因该": "应该",
    "即然": "既然",
    "松驰": "松弛",
    "严竣": "严峻",
}


@dataclass(slots=True)
class LanguageCandidate:
    id: str
    category: str
    rule_source: str
    location: str
    paragraph_kind: str
    paragraph_key: str
    original: str
    replacement: str
    excerpt: str
    confidence: str
    reason: str
    autofix: bool
    run_index: int | None
    run_start: int | None
    run_end: int | None
    paragraph_start: int
    paragraph_end: int
    decision: str | None = None
    decision_note: str | None = None
    decided_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LanguageCandidate":
        return cls(**data)


@dataclass(slots=True)
class LanguageSession:
    schema_version: str
    id: str
    state: str
    project_dir: str
    source_document: str
    source_sha256: str
    glossary_file: str | None
    glossary_sha256: str | None
    candidates: list[LanguageCandidate] = field(default_factory=list)
    output_document: str | None = None
    audit_file: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LanguageSession":
        payload = dict(data)
        payload["candidates"] = [
            LanguageCandidate.from_dict(item) for item in data.get("candidates", [])
        ]
        return cls(**payload)

    @property
    def pending_candidates(self) -> list[LanguageCandidate]:
        return [candidate for candidate in self.candidates if candidate.decision is None]


@dataclass(frozen=True, slots=True)
class _TermRule:
    preferred: str
    variant: str
    case_sensitive: bool


@dataclass(frozen=True, slots=True)
class _ParagraphRecord:
    kind: str
    key: str
    location: str
    paragraph: Any


class LanguageReviewManager:
    """Local candidate review and conservative run-level DOCX replacement."""

    def prepare(
        self,
        document_path: str | Path,
        project_dir: str | Path,
        *,
        glossary_path: str | Path | None = None,
    ) -> LanguageSession:
        source = Path(document_path).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(source)
        if source.suffix.casefold() != ".docx":
            raise ValueError("Language review currently requires a DOCX document")
        project = Path(project_dir).expanduser().resolve()
        _create_empty_project(project)

        glossary: Path | None = None
        glossary_hash: str | None = None
        term_rules: list[_TermRule] = []
        if glossary_path:
            glossary = Path(glossary_path).expanduser().resolve()
            term_rules = _load_glossary(glossary)
            glossary_hash = _sha256_file(glossary)

        source_hash = _sha256_file(source)
        document = Document(source)
        candidates = _inspect_document(document, source_hash, term_rules)
        session = LanguageSession(
            schema_version="1.0",
            id=str(uuid.uuid4()),
            state="reviewing" if candidates else "ready",
            project_dir=str(project),
            source_document=str(source),
            source_sha256=source_hash,
            glossary_file=str(glossary) if glossary else None,
            glossary_sha256=glossary_hash,
            candidates=candidates,
        )
        self.save(session)
        _write_json(
            project / "candidates.json",
            {
                "schema_version": "1.0",
                "source_document": str(source),
                "source_sha256": source_hash,
                "candidate_count": len(candidates),
                "candidates": [candidate.to_dict() for candidate in candidates],
            },
        )
        return session

    def decide(
        self,
        project_dir: str | Path,
        candidate_id: str,
        decision: str,
        *,
        note: str | None = None,
    ) -> LanguageSession:
        session = self.load(project_dir)
        self.verify_sources(session)
        if session.state not in {"reviewing", "ready"}:
            raise RuntimeError(f"Language session cannot be reviewed from {session.state!r}")
        if decision not in {"accepted", "rejected", "manual"}:
            raise ValueError("Language candidate decision must be accepted, rejected, or manual")
        candidate = next(
            (item for item in session.candidates if item.id == candidate_id), None
        )
        if candidate is None:
            raise KeyError(f"Language candidate does not exist: {candidate_id}")
        if candidate.decision is not None:
            raise RuntimeError("Language candidate has already been decided")
        if decision == "accepted" and not candidate.autofix:
            raise RuntimeError(
                "This candidate crosses DOCX run boundaries and must be handled manually"
            )
        candidate.decision = decision
        candidate.decision_note = " ".join(note.split()) if note else None
        candidate.decided_at = utc_now()
        session.state = "ready" if not session.pending_candidates else "reviewing"
        self.save(session)
        self._write_candidate_snapshot(session)
        return session

    def apply(self, project_dir: str | Path) -> LanguageSession:
        session = self.load(project_dir)
        self.verify_sources(session)
        if session.state == "completed":
            return session
        if session.pending_candidates:
            raise RuntimeError(
                f"Language review still has {len(session.pending_candidates)} pending candidate(s)"
            )
        source = Path(session.source_document)
        source_hash_before = _sha256_file(source)
        before_structure = _nontext_docx_signature(source)
        document = Document(source)
        records = {record.key: record for record in _paragraph_records(document)}
        accepted = [
            candidate
            for candidate in session.candidates
            if candidate.decision == "accepted"
        ]
        replacements: dict[tuple[str, int], list[LanguageCandidate]] = {}
        for candidate in accepted:
            if (
                candidate.run_index is None
                or candidate.run_start is None
                or candidate.run_end is None
            ):
                raise RuntimeError(f"Accepted candidate is not safely repairable: {candidate.id}")
            key = (candidate.paragraph_key, candidate.run_index)
            replacements.setdefault(key, []).append(candidate)

        expected_run_texts: dict[tuple[str, int], str] = {}
        for (paragraph_key, run_index), items in replacements.items():
            record = records.get(paragraph_key)
            if record is None:
                raise RuntimeError(f"Language paragraph no longer exists: {paragraph_key}")
            if run_index >= len(record.paragraph.runs):
                raise RuntimeError(f"Language run no longer exists: {paragraph_key}/{run_index}")
            run = record.paragraph.runs[run_index]
            value = run.text
            for candidate in sorted(items, key=lambda item: item.run_start or 0, reverse=True):
                start = int(candidate.run_start)
                end = int(candidate.run_end)
                if value[start:end] != candidate.original:
                    raise RuntimeError(f"Language candidate context changed: {candidate.id}")
                value = value[:start] + candidate.replacement + value[end:]
            run.text = value
            expected_run_texts[(paragraph_key, run_index)] = value

        final_dir = Path(session.project_dir) / "final"
        final_dir.mkdir(exist_ok=True)
        output = final_dir / f"{source.stem}.language-reviewed.docx"
        document.save(output)
        if _sha256_file(source) != source_hash_before:
            output.unlink(missing_ok=True)
            raise RuntimeError("Source DOCX changed while applying language decisions")
        after_structure = _nontext_docx_signature(output)
        if before_structure != after_structure:
            output.unlink(missing_ok=True)
            raise RuntimeError("Language output changed DOCX structure or non-text content")

        after_document = Document(output)
        after_candidates = _inspect_document(
            after_document,
            _sha256_file(output),
            _load_glossary(Path(session.glossary_file)) if session.glossary_file else [],
        )
        after_records = {
            record.key: record for record in _paragraph_records(after_document)
        }
        failed_replacements = []
        for (paragraph_key, run_index), expected in expected_run_texts.items():
            record = after_records.get(paragraph_key)
            if (
                record is None
                or run_index >= len(record.paragraph.runs)
                or record.paragraph.runs[run_index].text != expected
            ):
                failed_replacements.append(f"{paragraph_key}/{run_index}")
        if failed_replacements:
            output.unlink(missing_ok=True)
            raise RuntimeError(
                "Accepted language replacement failed save/reopen verification: "
                + failed_replacements[0]
            )
        audit_path = final_dir / "language-audit.json"
        audit = {
            "schema_version": "1.0",
            "source": {
                "path": str(source),
                "sha256_before": source_hash_before,
                "sha256_after": _sha256_file(source),
                "unchanged": _sha256_file(source) == source_hash_before,
            },
            "output": {
                "path": str(output),
                "sha256": _sha256_file(output),
            },
            "checks": {
                "nontext_structure_preserved": before_structure == after_structure,
                "accepted_replacements_applied": not failed_replacements,
            },
            "summary": {
                "candidate_count": len(session.candidates),
                "accepted_count": len(accepted),
                "rejected_count": sum(
                    candidate.decision == "rejected" for candidate in session.candidates
                ),
                "manual_count": sum(
                    candidate.decision == "manual" for candidate in session.candidates
                ),
                "remaining_detected_candidate_count": len(after_candidates),
            },
            "decisions": [candidate.to_dict() for candidate in session.candidates],
            "created_at": utc_now(),
        }
        _write_json(audit_path, audit)
        session.output_document = str(output)
        session.audit_file = str(audit_path)
        session.state = "completed"
        self.save(session)
        return session

    def list_paragraphs(self, project_dir: str | Path) -> list[dict[str, Any]]:
        session = self.load(project_dir)
        self.verify_sources(session)
        document = Document(session.source_document)
        return [
            {
                "key": record.key,
                "kind": record.kind,
                "location": record.location,
                "text": record.paragraph.text,
                "text_sha256": hashlib.sha256(
                    record.paragraph.text.encode("utf-8")
                ).hexdigest(),
                "character_count": len(record.paragraph.text),
            }
            for record in _paragraph_records(document)
            if record.paragraph.text.strip()
        ]

    def add_model_suggestions(
        self,
        project_dir: str | Path,
        request_id: str,
        suggestions: list[dict[str, Any]],
    ) -> LanguageSession:
        session = self.load(project_dir)
        self.verify_sources(session)
        if session.state == "completed":
            raise RuntimeError("Completed language review cannot accept new suggestions")
        document = Document(session.source_document)
        records = {record.key: record for record in _paragraph_records(document)}
        added: list[LanguageCandidate] = []
        for suggestion in suggestions:
            paragraph_key = suggestion["paragraph_key"]
            record = records.get(paragraph_key)
            if record is None:
                raise RuntimeError(f"Model paragraph does not exist: {paragraph_key}")
            original = suggestion["original_text"]
            text = record.paragraph.text
            positions = [
                match.start() for match in re.finditer(re.escape(original), text)
            ]
            if len(positions) != 1:
                raise RuntimeError(
                    f"Model original text must occur exactly once in {paragraph_key}"
                )
            start = positions[0]
            end = start + len(original)
            all_overlaps = [
                candidate
                for candidate in [*session.candidates, *added]
                if candidate.paragraph_key == paragraph_key
                and start < candidate.paragraph_end
                and end > candidate.paragraph_start
            ]
            if any(
                candidate.paragraph_start == start
                and candidate.paragraph_end == end
                and candidate.replacement == suggestion["replacement_text"]
                for candidate in all_overlaps
            ):
                continue
            overlaps = [
                candidate
                for candidate in all_overlaps
                if candidate.decision not in {"rejected", "manual"}
            ]
            if overlaps:
                raise RuntimeError(
                    f"Model suggestion overlaps an existing candidate in {paragraph_key}"
                )
            confidence_value = float(suggestion["confidence"])
            confidence = (
                "high"
                if confidence_value >= 0.9
                else "medium"
                if confidence_value >= 0.7
                else "low"
            )
            candidate = _candidate_from_span(
                record,
                text,
                start,
                end,
                suggestion["replacement_text"],
                category=f"model_{suggestion['category']}",
                rule_source=f"model-request:{request_id}",
                confidence=confidence,
                reason=suggestion["rationale"],
                source_sha256=session.source_sha256,
            )[0]
            if any(character in candidate.replacement for character in "\r\n\t"):
                candidate.autofix = False
                candidate.run_index = None
                candidate.run_start = None
                candidate.run_end = None
            added.append(candidate)
        session.candidates.extend(added)
        if session.pending_candidates:
            session.state = "reviewing"
        self.save(session)
        self._write_candidate_snapshot(session)
        return session

    def load(self, project_dir: str | Path) -> LanguageSession:
        path = Path(project_dir).expanduser().resolve() / LANGUAGE_SESSION_FILE
        if not path.is_file():
            raise FileNotFoundError(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        session = LanguageSession.from_dict(payload)
        if Path(session.project_dir).resolve() != path.parent.resolve():
            raise RuntimeError("Language session project path mismatch")
        return session

    def save(self, session: LanguageSession) -> None:
        session.updated_at = utc_now()
        _write_json(
            Path(session.project_dir).resolve() / LANGUAGE_SESSION_FILE,
            session.to_dict(),
        )

    @staticmethod
    def summary(session: LanguageSession) -> dict[str, Any]:
        return {
            "id": session.id,
            "state": session.state,
            "source_document": session.source_document,
            "source_sha256": session.source_sha256,
            "glossary_file": session.glossary_file,
            "candidate_count": len(session.candidates),
            "pending_count": len(session.pending_candidates),
            "accepted_count": sum(
                candidate.decision == "accepted" for candidate in session.candidates
            ),
            "rejected_count": sum(
                candidate.decision == "rejected" for candidate in session.candidates
            ),
            "manual_count": sum(
                candidate.decision == "manual" for candidate in session.candidates
            ),
            "candidates": [candidate.to_dict() for candidate in session.candidates],
            "output_document": session.output_document,
            "audit_file": session.audit_file,
        }

    def verify_sources(self, session: LanguageSession) -> None:
        source = Path(session.source_document)
        if _sha256_file(source) != session.source_sha256:
            raise RuntimeError("Language source DOCX changed after candidate preparation")
        if session.glossary_file:
            glossary = Path(session.glossary_file)
            if _sha256_file(glossary) != session.glossary_sha256:
                raise RuntimeError("Language glossary changed after candidate preparation")

    def _write_candidate_snapshot(self, session: LanguageSession) -> None:
        _write_json(
            Path(session.project_dir) / "candidates.json",
            {
                "schema_version": "1.0",
                "source_document": session.source_document,
                "source_sha256": session.source_sha256,
                "candidate_count": len(session.candidates),
                "pending_count": len(session.pending_candidates),
                "candidates": [candidate.to_dict() for candidate in session.candidates],
            },
        )


def _inspect_document(
    document: Any,
    source_sha256: str,
    term_rules: list[_TermRule],
) -> list[LanguageCandidate]:
    candidates: list[LanguageCandidate] = []
    for record in _paragraph_records(document):
        text = record.paragraph.text
        if not text:
            continue
        for original, replacement in CONSERVATIVE_TYPO_RULES.items():
            candidates.extend(
                _find_candidates(
                    record,
                    text,
                    original,
                    replacement,
                    category="common_typo",
                    rule_source="builtin-conservative-v1",
                    confidence="medium",
                    reason="常见固定词组错写候选；仍需结合上下文确认。",
                    source_sha256=source_sha256,
                    case_sensitive=True,
                )
            )
        for match in re.finditer(r"([，。；：、！？,.!?;:])\1+", text):
            candidates.extend(
                _candidate_from_span(
                    record,
                    text,
                    match.start(),
                    match.end(),
                    match.group(1),
                    category="duplicate_punctuation",
                    rule_source="builtin-conservative-v1",
                    confidence="high",
                    reason="连续重复标点候选。",
                    source_sha256=source_sha256,
                )
            )
        for term in term_rules:
            candidates.extend(
                _find_candidates(
                    record,
                    text,
                    term.variant,
                    term.preferred,
                    category="terminology_variant",
                    rule_source="user-glossary",
                    confidence="high",
                    reason=f"用户术语表要求统一为“{term.preferred}”。",
                    source_sha256=source_sha256,
                    case_sensitive=term.case_sensitive,
                )
            )
    unique: dict[tuple[str, int, int, str], LanguageCandidate] = {}
    for candidate in candidates:
        key = (
            candidate.paragraph_key,
            candidate.paragraph_start,
            candidate.paragraph_end,
            candidate.replacement,
        )
        unique.setdefault(key, candidate)
    return sorted(
        unique.values(),
        key=lambda item: (item.location, item.paragraph_start, item.category),
    )


def _find_candidates(
    record: _ParagraphRecord,
    text: str,
    original: str,
    replacement: str,
    *,
    category: str,
    rule_source: str,
    confidence: str,
    reason: str,
    source_sha256: str,
    case_sensitive: bool,
) -> list[LanguageCandidate]:
    flags = 0 if case_sensitive else re.IGNORECASE
    return [
        candidate
        for match in re.finditer(re.escape(original), text, flags)
        for candidate in _candidate_from_span(
            record,
            text,
            match.start(),
            match.end(),
            replacement,
            category=category,
            rule_source=rule_source,
            confidence=confidence,
            reason=reason,
            source_sha256=source_sha256,
        )
    ]


def _candidate_from_span(
    record: _ParagraphRecord,
    text: str,
    start: int,
    end: int,
    replacement: str,
    *,
    category: str,
    rule_source: str,
    confidence: str,
    reason: str,
    source_sha256: str,
) -> list[LanguageCandidate]:
    run_match = _single_run_span(record.paragraph, start, end)
    run_index, run_start, run_end = run_match if run_match else (None, None, None)
    original = text[start:end]
    identity = json.dumps(
        [source_sha256, record.key, start, end, original, replacement, category],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    candidate_id = "lang-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    excerpt_start = max(0, start - 30)
    excerpt_end = min(len(text), end + 30)
    return [
        LanguageCandidate(
            id=candidate_id,
            category=category,
            rule_source=rule_source,
            location=record.location,
            paragraph_kind=record.kind,
            paragraph_key=record.key,
            original=original,
            replacement=replacement,
            excerpt=text[excerpt_start:excerpt_end],
            confidence=confidence,
            reason=reason,
            autofix=run_match is not None,
            run_index=run_index,
            run_start=run_start,
            run_end=run_end,
            paragraph_start=start,
            paragraph_end=end,
        )
    ]


def _single_run_span(paragraph: Any, start: int, end: int) -> tuple[int, int, int] | None:
    if "".join(run.text for run in paragraph.runs) != paragraph.text:
        return None
    offset = 0
    for index, run in enumerate(paragraph.runs):
        run_end = offset + len(run.text)
        if start >= offset and end <= run_end:
            content_nodes = [
                child
                for child in run._r
                if etree.QName(child).localname != "rPr"
            ]
            if (
                len(content_nodes) != 1
                or etree.QName(content_nodes[0]).localname != "t"
            ):
                return None
            return index, start - offset, end - offset
        offset = run_end
    return None


def _paragraph_records(document: Any) -> Iterator[_ParagraphRecord]:
    for index, paragraph in enumerate(document.paragraphs, start=1):
        yield _ParagraphRecord(
            kind="body",
            key=f"body-p{index}",
            location=f"正文第 {index} 段",
            paragraph=paragraph,
        )
    for table_index, table in enumerate(document.tables, start=1):
        seen_cells: set[Any] = set()
        for row_index, row in enumerate(table.rows, start=1):
            for cell_index, cell in enumerate(row.cells, start=1):
                if cell._tc in seen_cells:
                    continue
                seen_cells.add(cell._tc)
                for paragraph_index, paragraph in enumerate(cell.paragraphs, start=1):
                    key = (
                        f"table-{table_index}-r{row_index}-c{cell_index}-p{paragraph_index}"
                    )
                    yield _ParagraphRecord(
                        kind="table-cell",
                        key=key,
                        location=(
                            f"表 {table_index} 第 {row_index} 行第 {cell_index} 列"
                            f"第 {paragraph_index} 段"
                        ),
                        paragraph=paragraph,
                    )


def _load_glossary(path: Path) -> list[_TermRule]:
    if not path.is_file():
        raise FileNotFoundError(path)
    if path.suffix.casefold() != ".json":
        raise ValueError("Language glossary must be a JSON file")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("schema_version") != "1.0":
        raise ValueError("Unsupported language glossary schema")
    terms = payload.get("terms")
    if not isinstance(terms, list):
        raise ValueError("Language glossary terms must be a list")
    rules = []
    seen_variants: set[tuple[str, bool]] = set()
    for item in terms:
        if not isinstance(item, dict) or set(item) - {
            "preferred",
            "variants",
            "case_sensitive",
        }:
            raise ValueError("Language glossary term has unexpected fields")
        preferred = " ".join(str(item.get("preferred") or "").split())
        variants = item.get("variants")
        case_sensitive = item.get("case_sensitive", True)
        if not preferred or not isinstance(variants, list) or not variants:
            raise ValueError("Language glossary term requires preferred and variants")
        if not isinstance(case_sensitive, bool):
            raise ValueError("Language glossary case_sensitive must be boolean")
        for raw_variant in variants:
            variant = " ".join(str(raw_variant).split())
            if not variant or variant == preferred:
                raise ValueError("Language glossary variant must differ from preferred")
            key = (variant if case_sensitive else variant.casefold(), case_sensitive)
            if key in seen_variants:
                raise ValueError(f"Duplicate language glossary variant: {variant}")
            seen_variants.add(key)
            rules.append(_TermRule(preferred, variant, case_sensitive))
    return rules


def _nontext_docx_signature(path: Path) -> str:
    digest = hashlib.sha256()
    text_names = re.compile(
        r"^word/(document|header\d+|footer\d+|footnotes|endnotes|comments)\.xml$"
    )
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if name in {"docProps/core.xml", "docProps/app.xml"}:
                continue
            data = archive.read(name)
            if text_names.match(name):
                root = etree.fromstring(data)
                for element in root.iter():
                    if etree.QName(element).localname in {
                        "t",
                        "instrText",
                        "delText",
                    }:
                        element.text = ""
                data = etree.tostring(root, method="c14n")
            digest.update(name.encode("utf-8"))
            digest.update(b"\0")
            digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def _create_empty_project(project: Path) -> None:
    if project.exists():
        if not project.is_dir():
            raise ValueError("Language project path must be a directory")
        if any(project.iterdir()):
            raise FileExistsError("Language project directory must be new or empty")
    else:
        project.mkdir(parents=True)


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
