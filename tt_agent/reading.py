from __future__ import annotations

import hashlib
import json
import math
import posixpath
import re
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from docx import Document
from pypdf import PdfReader

from .agent_models import utc_now
from .research import ResearchManager


READING_DIR = "reading"
LIBRARY_FILE = "library.json"
MAX_SOURCE_BYTES = 200 * 1024 * 1024
MAX_PDF_PAGES = 2000
MAX_EXTRACTED_CHARACTERS = 20_000_000
MAX_EPUB_UNCOMPRESSED_BYTES = 400 * 1024 * 1024
MAX_EPUB_SPINE_ITEMS = 5000
CHUNK_CHARACTERS = 1400
CHUNK_OVERLAP = 180


@dataclass(slots=True)
class ReadingDocument:
    id: str
    title: str
    kind: str
    source_path: str
    source_sha256: str
    source_size_bytes: int
    chunks_file: str
    chunks_sha256: str
    chunk_count: int
    text_character_count: int
    page_count: int | None = None
    extracted_page_count: int | None = None
    work_id: str | None = None
    warnings: list[str] = field(default_factory=list)
    imported_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReadingDocument":
        return cls(**data)


@dataclass(slots=True)
class EvidenceChunk:
    id: str
    document_id: str
    locator_type: str
    locator_value: str
    chunk_index: int
    text: str
    text_sha256: str
    character_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EvidenceChunk":
        return cls(**data)


@dataclass(slots=True)
class EvidenceCandidate:
    rank: int
    score: float
    evidence_id: str
    document_id: str
    document_title: str
    source_sha256: str
    locator_type: str
    locator_value: str
    text: str
    text_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class EvidenceSearchResult:
    id: str
    query: str
    project_dir: str
    candidates_file: str
    report_file: str
    candidate_count: int
    document_count: int
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ReadingLibraryManager:
    """Local-only full-text extraction and evidence retrieval."""

    def add_document(
        self,
        project_dir: str | Path,
        source_file: str | Path,
        *,
        title: str | None = None,
        work_id: str | None = None,
    ) -> ReadingDocument:
        project = self._project(project_dir)
        source = Path(source_file).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(source)
        suffix = source.suffix.casefold()
        if suffix not in {".pdf", ".docx", ".epub"}:
            raise ValueError("Reading library currently supports PDF, DOCX, and EPUB files")
        size = source.stat().st_size
        if size <= 0:
            raise ValueError("Reading source is empty")
        if size > MAX_SOURCE_BYTES:
            raise ValueError("Reading source exceeds the 200 MB local safety limit")
        source_hash = _sha256_file(source)
        library = self._load_library(project)
        existing = next(
            (
                ReadingDocument.from_dict(item)
                for item in library["documents"]
                if item["source_sha256"] == source_hash
            ),
            None,
        )
        if existing:
            self._load_chunks(project, existing)
            return existing

        document_id = f"doc-{source_hash[:16]}"
        document_title = " ".join((title or source.stem).split())
        if not document_title:
            raise ValueError("Reading document title cannot be empty")
        if len(document_title) > 500:
            raise ValueError("Reading document title cannot exceed 500 characters")

        if suffix == ".pdf":
            chunks, metadata = _extract_pdf(source, document_id)
            kind = "pdf"
        elif suffix == ".epub":
            chunks, metadata = _extract_epub(source, document_id)
            kind = "epub"
        else:
            chunks, metadata = _extract_docx(source, document_id)
            kind = "docx"
        if not chunks:
            detail = "; ".join(metadata["warnings"]) or "no extractable text"
            raise RuntimeError(f"Reading source contains no extractable text: {detail}")

        document_dir = project / READING_DIR / "documents" / document_id
        document_dir.mkdir(parents=True, exist_ok=False)
        chunks_path = document_dir / "chunks.json"
        _write_json(chunks_path, [chunk.to_dict() for chunk in chunks])
        cleaned_work_id = " ".join(work_id.split()) if work_id else None
        entry = ReadingDocument(
            id=document_id,
            title=document_title,
            kind=kind,
            source_path=str(source),
            source_sha256=source_hash,
            source_size_bytes=size,
            chunks_file=str(chunks_path),
            chunks_sha256=_sha256_file(chunks_path),
            chunk_count=len(chunks),
            text_character_count=metadata["text_character_count"],
            page_count=metadata.get("page_count"),
            extracted_page_count=metadata.get("extracted_page_count"),
            work_id=cleaned_work_id or None,
            warnings=metadata["warnings"],
        )
        library["documents"].append(entry.to_dict())
        library["updated_at"] = utc_now()
        self._save_library(project, library)
        return entry

    def list_documents(self, project_dir: str | Path) -> list[ReadingDocument]:
        project = self._project(project_dir)
        library = self._load_library(project)
        documents = [ReadingDocument.from_dict(item) for item in library["documents"]]
        for document in documents:
            self._load_chunks(project, document)
        return documents

    def search_evidence(
        self,
        project_dir: str | Path,
        query: str,
        *,
        limit: int = 12,
    ) -> EvidenceSearchResult:
        project = self._project(project_dir)
        cleaned_query = " ".join(query.split())
        if not cleaned_query:
            raise ValueError("Evidence query cannot be empty")
        if len(cleaned_query) > 1000:
            raise ValueError("Evidence query cannot exceed 1000 characters")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Evidence result limit must be an integer between 1 and 50")
        documents = self.list_documents(project)
        if not documents:
            raise RuntimeError("Reading library has no imported PDF, DOCX, or EPUB documents")

        corpus: list[tuple[ReadingDocument, EvidenceChunk]] = []
        for document in documents:
            corpus.extend(
                (document, chunk) for chunk in self._load_chunks(project, document)
            )
        ranked = _rank_chunks(cleaned_query, corpus)
        candidates = [
            EvidenceCandidate(
                rank=index,
                score=round(score, 6),
                evidence_id=chunk.id,
                document_id=document.id,
                document_title=document.title,
                source_sha256=document.source_sha256,
                locator_type=chunk.locator_type,
                locator_value=chunk.locator_value,
                text=chunk.text,
                text_sha256=chunk.text_sha256,
            )
            for index, (score, document, chunk) in enumerate(ranked[:limit], start=1)
        ]
        request_id = str(uuid.uuid4())
        request_dir = project / READING_DIR / "evidence" / request_id
        request_dir.mkdir(parents=True, exist_ok=False)
        candidates_path = request_dir / "candidates.json"
        report_path = request_dir / "report.md"
        payload = {
            "schema_version": "1.0",
            "id": request_id,
            "mode": "local_lexical_retrieval",
            "network_used": False,
            "query": cleaned_query,
            "query_sha256": _sha256_text(cleaned_query),
            "document_count": len(documents),
            "candidate_count": len(candidates),
            "candidates": [candidate.to_dict() for candidate in candidates],
            "created_at": utc_now(),
        }
        _write_json(candidates_path, payload)
        report_path.write_text(
            _render_evidence_report(cleaned_query, candidates, documents),
            encoding="utf-8",
        )
        return EvidenceSearchResult(
            id=request_id,
            query=cleaned_query,
            project_dir=str(project),
            candidates_file=str(candidates_path),
            report_file=str(report_path),
            candidate_count=len(candidates),
            document_count=len(documents),
        )

    def load_evidence_search(
        self, project_dir: str | Path, request_id: str
    ) -> tuple[dict[str, Any], Path]:
        project = self._project(project_dir)
        normalized_id = _validated_uuid(request_id, "evidence search id")
        path = project / READING_DIR / "evidence" / normalized_id / "candidates.json"
        if not path.is_file():
            raise FileNotFoundError(path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema_version") != "1.0":
            raise RuntimeError("Unsupported evidence search format")
        if payload.get("id") != normalized_id:
            raise RuntimeError("Evidence search id does not match its directory")
        if payload.get("mode") != "local_lexical_retrieval":
            raise RuntimeError("Evidence search mode is invalid")
        if payload.get("network_used") is not False:
            raise RuntimeError("Evidence search network audit is invalid")
        candidates = payload.get("candidates")
        if not isinstance(candidates, list):
            raise RuntimeError("Evidence candidates must be a JSON array")
        if payload.get("candidate_count") != len(candidates):
            raise RuntimeError("Evidence candidate count changed")

        chunk_index: dict[str, tuple[ReadingDocument, EvidenceChunk]] = {}
        for document in self.list_documents(project):
            for chunk in self._load_chunks(project, document):
                chunk_index[chunk.id] = (document, chunk)
        seen: set[str] = set()
        for candidate in candidates:
            evidence_id = str(candidate.get("evidence_id") or "")
            if not evidence_id or evidence_id in seen:
                raise RuntimeError("Evidence candidate ids are empty or duplicated")
            seen.add(evidence_id)
            source = chunk_index.get(evidence_id)
            if source is None:
                raise RuntimeError(f"Evidence candidate is not in the reading library: {evidence_id}")
            document, chunk = source
            if (
                candidate.get("document_id") != document.id
                or candidate.get("source_sha256") != document.source_sha256
                or candidate.get("text") != chunk.text
                or candidate.get("text_sha256") != chunk.text_sha256
                or candidate.get("locator_type") != chunk.locator_type
                or candidate.get("locator_value") != chunk.locator_value
            ):
                raise RuntimeError(f"Evidence candidate integrity check failed: {evidence_id}")
        return payload, path

    def list_evidence_searches(
        self, project_dir: str | Path
    ) -> list[EvidenceSearchResult]:
        project = self._project(project_dir)
        root = project / READING_DIR / "evidence"
        if not root.is_dir():
            return []
        results: list[EvidenceSearchResult] = []
        for request_dir in root.iterdir():
            if not request_dir.is_dir():
                continue
            try:
                request_id = _validated_uuid(request_dir.name, "evidence search id")
            except ValueError:
                continue
            payload, candidates_path = self.load_evidence_search(project, request_id)
            query = payload.get("query")
            created_at = payload.get("created_at")
            document_count = payload.get("document_count")
            candidate_count = payload.get("candidate_count")
            if (
                not isinstance(query, str)
                or not isinstance(created_at, str)
                or isinstance(document_count, bool)
                or not isinstance(document_count, int)
                or isinstance(candidate_count, bool)
                or not isinstance(candidate_count, int)
            ):
                raise RuntimeError(f"Evidence search metadata is invalid: {request_id}")
            results.append(
                EvidenceSearchResult(
                    id=request_id,
                    query=query,
                    project_dir=str(project),
                    candidates_file=str(candidates_path),
                    report_file=str(request_dir / "report.md"),
                    candidate_count=candidate_count,
                    document_count=document_count,
                    created_at=created_at,
                )
            )
        return sorted(results, key=lambda item: item.created_at, reverse=True)

    def _project(self, project_dir: str | Path) -> Path:
        session = ResearchManager().load(project_dir)
        return Path(session.project_dir).resolve()

    def _load_library(self, project: Path) -> dict[str, Any]:
        path = project / READING_DIR / LIBRARY_FILE
        if not path.exists():
            return {
                "schema_version": "1.0",
                "data_scope": "local_full_text_only",
                "network_used": False,
                "documents": [],
                "updated_at": utc_now(),
            }
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema_version") != "1.0":
            raise RuntimeError("Unsupported reading library format")
        if payload.get("data_scope") != "local_full_text_only":
            raise RuntimeError("Reading library data scope is invalid")
        if payload.get("network_used") is not False:
            raise RuntimeError("Reading library network audit is invalid")
        if not isinstance(payload.get("documents"), list):
            raise RuntimeError("Reading library document index is invalid")
        return payload

    def _save_library(self, project: Path, payload: dict[str, Any]) -> None:
        _write_json(project / READING_DIR / LIBRARY_FILE, payload)

    def _load_chunks(
        self, project: Path, document: ReadingDocument
    ) -> list[EvidenceChunk]:
        path = Path(document.chunks_file).resolve()
        documents_root = (project / READING_DIR / "documents").resolve()
        try:
            path.relative_to(documents_root)
        except ValueError as exc:
            raise RuntimeError("Reading chunk path is outside the research project") from exc
        if path.name != "chunks.json" or not path.is_file():
            raise FileNotFoundError(path)
        if _sha256_file(path) != document.chunks_sha256:
            raise RuntimeError(f"Reading chunk integrity check failed for {document.id}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise RuntimeError("Reading chunks must be a JSON array")
        chunks = [EvidenceChunk.from_dict(item) for item in payload]
        if len(chunks) != document.chunk_count:
            raise RuntimeError(f"Reading chunk count changed for {document.id}")
        for chunk in chunks:
            if chunk.document_id != document.id:
                raise RuntimeError("Reading chunk document id mismatch")
            if _sha256_text(chunk.text) != chunk.text_sha256:
                raise RuntimeError(f"Reading evidence text hash mismatch: {chunk.id}")
        return chunks


def _extract_pdf(
    source: Path, document_id: str
) -> tuple[list[EvidenceChunk], dict[str, Any]]:
    reader = PdfReader(str(source))
    if reader.is_encrypted:
        try:
            unlocked = reader.decrypt("")
        except Exception as exc:
            raise RuntimeError("Encrypted PDF cannot be opened locally") from exc
        if not unlocked:
            raise RuntimeError("Encrypted PDF requires a password and was not imported")
    page_count = len(reader.pages)
    if page_count > MAX_PDF_PAGES:
        raise ValueError(f"PDF exceeds the local {MAX_PDF_PAGES}-page safety limit")
    chunks: list[EvidenceChunk] = []
    warnings: list[str] = []
    extracted_pages = 0
    total_characters = 0
    for page_index, page in enumerate(reader.pages, start=1):
        try:
            text = _normalize_extracted_text(page.extract_text() or "")
        except Exception as exc:
            warnings.append(f"Page {page_index}: text extraction failed ({exc})")
            continue
        if not text:
            warnings.append(f"Page {page_index}: no extractable text; OCR may be required")
            continue
        extracted_pages += 1
        total_characters += len(text)
        if total_characters > MAX_EXTRACTED_CHARACTERS:
            raise ValueError("Extracted PDF text exceeds the 20 million character limit")
        chunks.extend(
            _split_text(
                text,
                document_id=document_id,
                locator_type="page",
                locator_value=str(page_index),
            )
        )
    if extracted_pages < page_count:
        warnings.append(
            f"Text was extracted from {extracted_pages} of {page_count} pages; "
            "figures, equations, and scanned content require visual verification"
        )
    else:
        warnings.append(
            "PDF text extraction does not preserve all figure, equation, or table layout; "
            "verify critical evidence against the rendered page"
        )
    return chunks, {
        "page_count": page_count,
        "extracted_page_count": extracted_pages,
        "text_character_count": total_characters,
        "warnings": warnings,
    }


def _extract_docx(
    source: Path, document_id: str
) -> tuple[list[EvidenceChunk], dict[str, Any]]:
    document = Document(source)
    chunks: list[EvidenceChunk] = []
    total_characters = 0
    for paragraph_index, paragraph in enumerate(document.paragraphs, start=1):
        text = _normalize_extracted_text(paragraph.text)
        if not text:
            continue
        total_characters += len(text)
        chunks.extend(
            _split_text(
                text,
                document_id=document_id,
                locator_type="paragraph",
                locator_value=str(paragraph_index),
            )
        )
    for table_index, table in enumerate(document.tables, start=1):
        for row_index, row in enumerate(table.rows, start=1):
            values = []
            seen_cells: set[Any] = set()
            for cell in row.cells:
                cell_key = cell._tc
                if cell_key in seen_cells:
                    continue
                seen_cells.add(cell_key)
                value = _normalize_extracted_text(
                    " ".join(paragraph.text for paragraph in cell.paragraphs)
                )
                if value:
                    values.append(value)
            text = " | ".join(values)
            if not text:
                continue
            total_characters += len(text)
            chunks.extend(
                _split_text(
                    text,
                    document_id=document_id,
                    locator_type="table-row",
                    locator_value=f"{table_index}.{row_index}",
                )
            )
    if total_characters > MAX_EXTRACTED_CHARACTERS:
        raise ValueError("Extracted DOCX text exceeds the 20 million character limit")
    return chunks, {
        "page_count": None,
        "extracted_page_count": None,
        "text_character_count": total_characters,
        "warnings": [
            "DOCX paragraph and table text was extracted locally; page numbers, drawings, "
            "equation layout, footnotes, and tracked changes require visual verification"
        ],
    }


def _extract_epub(
    source: Path, document_id: str
) -> tuple[list[EvidenceChunk], dict[str, Any]]:
    if not zipfile.is_zipfile(source):
        raise RuntimeError("EPUB is not a valid ZIP-based publication")
    try:
        archive = zipfile.ZipFile(source)
    except (OSError, zipfile.BadZipFile) as exc:
        raise RuntimeError("EPUB archive cannot be opened locally") from exc
    with archive:
        infos = archive.infolist()
        if any(info.flag_bits & 0x1 for info in infos):
            raise RuntimeError("Encrypted EPUB content is not imported or bypassed")
        inflated_size = sum(info.file_size for info in infos)
        if inflated_size > MAX_EPUB_UNCOMPRESSED_BYTES:
            raise ValueError("EPUB exceeds the 400 MB uncompressed safety limit")
        names = {info.filename.replace("\\", "/") for info in infos}
        container_path = "META-INF/container.xml"
        if container_path not in names:
            raise RuntimeError("EPUB is missing META-INF/container.xml")
        container = _parse_epub_xml(archive.read(container_path), "container.xml")
        rootfile = next(
            (
                item.attrib.get("full-path")
                for item in container.iter()
                if _xml_local_name(item.tag) == "rootfile"
                and item.attrib.get("full-path")
            ),
            None,
        )
        if not rootfile:
            raise RuntimeError("EPUB container does not identify a package document")
        package_path = _safe_epub_member(rootfile)
        if package_path not in names:
            raise RuntimeError("EPUB package document is missing")
        package = _parse_epub_xml(archive.read(package_path), "package document")
        package_dir = posixpath.dirname(package_path)
        manifest: dict[str, tuple[str, str]] = {}
        warnings: list[str] = []
        for item in package.iter():
            if _xml_local_name(item.tag) != "item":
                continue
            item_id = item.attrib.get("id")
            href = item.attrib.get("href")
            if not item_id or not href:
                continue
            parsed_href = urlsplit(href)
            if parsed_href.scheme or parsed_href.netloc:
                warnings.append(f"Manifest item {item_id}: external resource was not imported")
                continue
            member = _epub_href_member(package_dir, href)
            manifest[item_id] = (member, item.attrib.get("media-type", ""))
        spine_ids = [
            item.attrib.get("idref")
            for item in package.iter()
            if _xml_local_name(item.tag) == "itemref" and item.attrib.get("idref")
        ]
        if len(spine_ids) > MAX_EPUB_SPINE_ITEMS:
            raise ValueError(
                f"EPUB exceeds the local {MAX_EPUB_SPINE_ITEMS}-item spine safety limit"
            )
        if not spine_ids:
            raise RuntimeError("EPUB package has no readable spine order")

        encrypted_members = _epub_encrypted_members(archive, names)
        chunks: list[EvidenceChunk] = []
        total_characters = 0
        extracted_items = 0
        for spine_index, item_id in enumerate(spine_ids, start=1):
            entry = manifest.get(item_id)
            if entry is None:
                warnings.append(f"Spine item {spine_index}: manifest entry is missing")
                continue
            member, media_type = entry
            if member in encrypted_members:
                raise RuntimeError(
                    "Encrypted or DRM-protected EPUB reading content is not imported or bypassed"
                )
            if member not in names:
                warnings.append(f"Spine item {spine_index}: content file is missing ({member})")
                continue
            if not _is_epub_markup(member, media_type):
                warnings.append(
                    f"Spine item {spine_index}: unsupported media type {media_type or 'unknown'}"
                )
                continue
            info = archive.getinfo(member)
            if info.file_size > MAX_EXTRACTED_CHARACTERS * 4:
                raise ValueError("A single EPUB reading item exceeds the local safety limit")
            raw = archive.read(member)
            text = _extract_epub_markup_text(raw)
            if not text:
                warnings.append(f"Spine item {spine_index}: no extractable text ({member})")
                continue
            extracted_items += 1
            total_characters += len(text)
            if total_characters > MAX_EXTRACTED_CHARACTERS:
                raise ValueError("Extracted EPUB text exceeds the 20 million character limit")
            chunks.extend(
                _split_text(
                    text,
                    document_id=document_id,
                    locator_type="epub-spine",
                    locator_value=f"{spine_index}:{member}",
                )
            )
        warnings.append(
            "EPUB locations use package spine order and internal file names, not stable print pages; "
            "figures, equations, tables, footnotes, and CSS layout require visual verification"
        )
        if extracted_items < len(spine_ids):
            warnings.append(
                f"Text was extracted from {extracted_items} of {len(spine_ids)} EPUB spine items"
            )
        return chunks, {
            "page_count": None,
            "extracted_page_count": None,
            "text_character_count": total_characters,
            "warnings": warnings,
        }


class _EpubTextParser(HTMLParser):
    _BLOCK_TAGS = {
        "address", "article", "aside", "blockquote", "br", "dd", "div", "dl",
        "dt", "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5",
        "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
        "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    }
    _SKIP_TAGS = {"script", "style", "svg"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        normalized = tag.casefold()
        if normalized in self._SKIP_TAGS:
            self.skip_depth += 1
            return
        if not self.skip_depth and normalized in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if not self.skip_depth and tag.casefold() in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        normalized = tag.casefold()
        if normalized in self._SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
            return
        if not self.skip_depth and normalized in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.parts.append(data)


def _parse_epub_xml(raw: bytes, label: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise RuntimeError(f"EPUB {label} is invalid XML") from exc


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _safe_epub_member(value: str) -> str:
    cleaned = unquote(value).replace("\\", "/")
    normalized = posixpath.normpath(cleaned)
    if (
        not normalized
        or normalized in {".", ".."}
        or normalized.startswith("/")
        or normalized.startswith("../")
    ):
        raise RuntimeError("EPUB contains an unsafe internal path")
    return normalized


def _epub_href_member(package_dir: str, href: str) -> str:
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc:
        raise RuntimeError("EPUB manifest contains an external reading item")
    member = posixpath.join(package_dir, parsed.path) if package_dir else parsed.path
    return _safe_epub_member(member)


def _epub_encrypted_members(
    archive: zipfile.ZipFile, names: set[str]
) -> set[str]:
    encryption_path = "META-INF/encryption.xml"
    if encryption_path not in names:
        return set()
    root = _parse_epub_xml(archive.read(encryption_path), "encryption metadata")
    members: set[str] = set()
    for item in root.iter():
        if _xml_local_name(item.tag) != "CipherReference":
            continue
        uri = item.attrib.get("URI")
        if uri:
            members.add(_safe_epub_member(urlsplit(uri).path))
    return members


def _is_epub_markup(member: str, media_type: str) -> bool:
    return media_type.casefold() in {"application/xhtml+xml", "text/html"} or Path(
        member
    ).suffix.casefold() in {".xhtml", ".html", ".htm"}


def _extract_epub_markup_text(raw: bytes) -> str:
    parser = _EpubTextParser()
    try:
        encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        parser.feed(raw.decode(encoding))
        parser.close()
    except (UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError("EPUB reading item is not valid UTF-8 markup") from exc
    return _normalize_extracted_text("".join(parser.parts))


def _split_text(
    text: str,
    *,
    document_id: str,
    locator_type: str,
    locator_value: str,
) -> list[EvidenceChunk]:
    if not text:
        return []
    chunks = []
    start = 0
    chunk_index = 0
    while start < len(text):
        end = min(len(text), start + CHUNK_CHARACTERS)
        if end < len(text):
            boundary = max(text.rfind("。", start + 600, end), text.rfind(". ", start + 600, end))
            if boundary > start:
                end = boundary + 1
        value = text[start:end].strip()
        if value:
            chunk_index += 1
            evidence_id = (
                f"{document_id}:{locator_type}-{locator_value}:chunk-{chunk_index}"
            )
            chunks.append(
                EvidenceChunk(
                    id=evidence_id,
                    document_id=document_id,
                    locator_type=locator_type,
                    locator_value=locator_value,
                    chunk_index=chunk_index,
                    text=value,
                    text_sha256=_sha256_text(value),
                    character_count=len(value),
                )
            )
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks


def _rank_chunks(
    query: str,
    corpus: list[tuple[ReadingDocument, EvidenceChunk]],
) -> list[tuple[float, ReadingDocument, EvidenceChunk]]:
    query_terms = _tokens(query)
    if not query_terms:
        raise ValueError("Evidence query contains no searchable terms")
    tokenized = [_token_sequence(chunk.text) for _, chunk in corpus]
    document_frequency = {
        term: sum(term in set(tokens) for tokens in tokenized) for term in query_terms
    }
    average_length = (
        sum(len(tokens) for tokens in tokenized) / len(tokenized) if tokenized else 1
    )
    ranked = []
    query_normalized = query.casefold()
    for (document, chunk), tokens in zip(corpus, tokenized):
        frequencies = {term: tokens.count(term) for term in query_terms}
        score = 0.0
        for term in query_terms:
            frequency = frequencies[term]
            if not frequency:
                continue
            df = document_frequency[term]
            inverse = math.log(1 + (len(corpus) - df + 0.5) / (df + 0.5))
            denominator = frequency + 1.5 * (
                1 - 0.75 + 0.75 * len(tokens) / max(average_length, 1)
            )
            score += inverse * (frequency * 2.5 / denominator)
        if query_normalized in chunk.text.casefold():
            score += 2.0
        if score > 0:
            ranked.append((score, document, chunk))
    return sorted(
        ranked,
        key=lambda item: (-item[0], item[1].title.casefold(), item[2].id),
    )


def _token_sequence(value: str) -> list[str]:
    normalized = value.casefold()
    terms = re.findall(r"[a-z0-9][a-z0-9._+-]*", normalized)
    for sequence in re.findall(r"[\u3400-\u9fff]+", normalized):
        if len(sequence) <= 2:
            terms.append(sequence)
        else:
            terms.extend(sequence[index : index + 2] for index in range(len(sequence) - 1))
    return terms


def _tokens(value: str) -> set[str]:
    return set(_token_sequence(value))


def _normalize_extracted_text(value: str) -> str:
    lines = [" ".join(line.split()) for line in value.replace("\x00", "").splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _render_evidence_report(
    query: str,
    candidates: list[EvidenceCandidate],
    documents: list[ReadingDocument],
) -> str:
    lines = [
        "# 本地全文证据候选",
        "",
        f"- 问题：{query}",
        f"- 本地文档：{len(documents)}",
        f"- 候选片段：{len(candidates)}",
        "- 联网：否",
        "",
        "## 候选证据",
        "",
    ]
    if not candidates:
        lines.extend(["当前本地全文中没有匹配片段。", ""])
    for candidate in candidates:
        locator = (
            f"第 {candidate.locator_value} 页"
            if candidate.locator_type == "page"
            else f"{candidate.locator_type} {candidate.locator_value}"
        )
        lines.extend(
            [
                f"### {candidate.rank}. {candidate.document_title}",
                "",
                f"- 证据 ID：`{candidate.evidence_id}`",
                f"- 位置：{locator}",
                f"- 本地相关性：{candidate.score:.6f}",
                f"- 文本 SHA-256：`{candidate.text_sha256}`",
                "",
                candidate.text,
                "",
            ]
        )
    lines.extend(
        [
            "## 使用边界",
            "",
            "候选由本地词项检索得到，不代表论断已被证明。PDF 图、公式、表格与扫描页可能未被",
            "完整提取；引用或形成结论前必须打开原文并按页码/段落位置复核。",
            "",
        ]
    )
    return "\n".join(lines)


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


def _validated_uuid(value: str, label: str) -> str:
    try:
        normalized = str(uuid.UUID(str(value)))
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"Invalid {label}") from exc
    if normalized != str(value).casefold():
        raise ValueError(f"Invalid {label}")
    return normalized
