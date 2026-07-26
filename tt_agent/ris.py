from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .research_models import ResearchWork


def parse_ris(path: str | Path, *, source_label: str = "local-ris") -> list[ResearchWork]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.suffix.lower() != ".ris":
        raise ValueError("Local literature import currently requires a .ris file")
    payload = source.read_bytes()
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = payload.decode("gb18030")
    records = _records(text)
    works = []
    for index, record in enumerate(records, start=1):
        title = _first(record, "TI", "T1", "CT")
        if not title:
            continue
        doi = _normalize_doi(_first(record, "DO"))
        url = _first(record, "UR", "L1", "L2")
        if not doi and url:
            match = re.search(r"(?:doi\.org/|doi:)(10\.\d{4,9}/\S+)", url, re.I)
            doi = _normalize_doi(match.group(1)) if match else None
        local_id = hashlib.sha256(
            f"{source_label}|{title}|{index}".encode("utf-8")
        ).hexdigest()[:20]
        works.append(
            ResearchWork(
                id=f"doi:{doi}" if doi else f"ris:{local_id}",
                title=title,
                authors=_values(record, "AU", "A1", "A2", "A3"),
                year=_year(_first(record, "PY", "Y1", "DA")),
                venue=_first(record, "JO", "JF", "T2", "JA", "PB"),
                doi=doi,
                abstract=_first(record, "AB", "N2"),
                url=url,
                keywords=_values(record, "KW"),
                external_ids={"doi": doi} if doi else {},
                sources=[source_label],
            )
        )
    return works


def _records(text: str) -> list[dict[str, list[str]]]:
    records: list[dict[str, list[str]]] = []
    current: dict[str, list[str]] = {}
    last_tag: str | None = None
    for raw_line in text.splitlines():
        match = re.match(r"^([A-Z0-9]{2})\s{0,2}-\s?(.*)$", raw_line)
        if match:
            tag, value = match.group(1), match.group(2).strip()
            if tag == "ER":
                if current:
                    records.append(current)
                current = {}
                last_tag = None
                continue
            current.setdefault(tag, []).append(value)
            last_tag = tag
        elif raw_line.strip() and last_tag and current.get(last_tag):
            current[last_tag][-1] = (
                current[last_tag][-1] + " " + raw_line.strip()
            ).strip()
    if current:
        records.append(current)
    return records


def _first(record: dict[str, list[str]], *tags: str) -> str | None:
    for tag in tags:
        values = record.get(tag) or []
        if values and values[0].strip():
            return " ".join(values[0].split())
    return None


def _values(record: dict[str, list[str]], *tags: str) -> list[str]:
    values = []
    for tag in tags:
        values.extend(" ".join(value.split()) for value in record.get(tag, []))
    return list(dict.fromkeys(value for value in values if value))


def _normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    doi = value.strip().casefold()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix) :]
    return doi or None


def _year(value: str | None) -> int | None:
    match = re.search(r"\b(18|19|20|21)\d{2}\b", value or "")
    return int(match.group(0)) if match else None
