from __future__ import annotations

import html
import json
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from .research_models import ResearchWork


Transport = Callable[[str, dict[str, str]], bytes]
SUPPORTED_RESEARCH_PROVIDERS = (
    "crossref",
    "semantic-scholar",
    "openalex",
    "pubmed",
)


def search_provider(
    provider: str,
    query: str,
    limit: int,
    *,
    transport: Transport | None = None,
    environment: dict[str, str] | None = None,
) -> list[ResearchWork]:
    if provider not in SUPPORTED_RESEARCH_PROVIDERS:
        raise ValueError(f"Unsupported research provider: {provider}")
    if not query.strip():
        raise ValueError("Research query cannot be empty")
    if not 1 <= limit <= 100:
        raise ValueError("Research provider limit must be between 1 and 100")
    client = transport or _default_transport
    env = environment if environment is not None else os.environ
    if provider == "crossref":
        return _search_crossref(query, limit, client, env)
    if provider == "semantic-scholar":
        return _search_semantic_scholar(query, limit, client, env)
    if provider == "openalex":
        return _search_openalex(query, limit, client, env)
    return _search_pubmed(query, limit, client, env)


def _search_crossref(
    query: str,
    limit: int,
    transport: Transport,
    environment: dict[str, str],
) -> list[ResearchWork]:
    params = {
        "query.bibliographic": query,
        "rows": str(limit),
    }
    email = environment.get("TT_AGENT_CONTACT_EMAIL", "").strip()
    if email:
        params["mailto"] = email
    url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
    payload = _json(transport(url, _headers(environment)))
    works = []
    for item in payload.get("message", {}).get("items", []):
        title = _first(item.get("title"))
        if not title:
            continue
        doi = _normalize_doi(item.get("DOI"))
        authors = [
            " ".join(
                part
                for part in (author.get("given", ""), author.get("family", ""))
                if part
            ).strip()
            for author in item.get("author", [])
        ]
        authors = [author for author in authors if author]
        works.append(
            ResearchWork(
                id=f"doi:{doi}" if doi else f"crossref:{_stable_text_id(title)}",
                title=title,
                authors=authors,
                year=_crossref_year(item),
                venue=_first(item.get("container-title")),
                doi=doi,
                abstract=_clean_markup(item.get("abstract")),
                url=item.get("URL"),
                citation_count=_int_or_none(item.get("is-referenced-by-count")),
                keywords=[str(value) for value in item.get("subject", []) if value],
                external_ids={"doi": doi} if doi else {},
                sources=["crossref"],
            )
        )
    return works


def _search_semantic_scholar(
    query: str,
    limit: int,
    transport: Transport,
    environment: dict[str, str],
) -> list[ResearchWork]:
    fields = (
        "paperId,externalIds,title,authors,year,venue,abstract,url,"
        "citationCount,openAccessPdf,fieldsOfStudy"
    )
    params = {"query": query, "limit": str(limit), "fields": fields}
    url = (
        "https://api.semanticscholar.org/graph/v1/paper/search?"
        + urllib.parse.urlencode(params)
    )
    headers = _headers(environment)
    api_key = environment.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
    if api_key:
        headers["x-api-key"] = api_key
    payload = _json(transport(url, headers))
    works = []
    for item in payload.get("data", []):
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        external = {
            str(key).casefold(): str(value)
            for key, value in (item.get("externalIds") or {}).items()
            if value
        }
        doi = _normalize_doi(external.get("doi"))
        paper_id = str(item.get("paperId") or _stable_text_id(title))
        open_access = item.get("openAccessPdf") or {}
        works.append(
            ResearchWork(
                id=f"doi:{doi}" if doi else f"s2:{paper_id}",
                title=title,
                authors=[
                    str(author.get("name"))
                    for author in item.get("authors", [])
                    if author.get("name")
                ],
                year=_int_or_none(item.get("year")),
                venue=str(item.get("venue") or "") or None,
                doi=doi,
                abstract=str(item.get("abstract") or "") or None,
                url=str(item.get("url") or "") or None,
                open_access_url=str(open_access.get("url") or "") or None,
                citation_count=_int_or_none(item.get("citationCount")),
                keywords=[
                    str(value) for value in item.get("fieldsOfStudy") or [] if value
                ],
                external_ids=external,
                sources=["semantic-scholar"],
            )
        )
    return works


def _search_openalex(
    query: str,
    limit: int,
    transport: Transport,
    environment: dict[str, str],
) -> list[ResearchWork]:
    api_key = environment.get("OPENALEX_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENALEX_API_KEY is required by the current OpenAlex API")
    params = {
        "search": query,
        "per_page": str(limit),
        "api_key": api_key,
    }
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
    payload = _json(transport(url, _headers(environment)))
    works = []
    for item in payload.get("results", []):
        title = str(item.get("display_name") or "").strip()
        if not title:
            continue
        doi = _normalize_doi(item.get("doi"))
        location = item.get("primary_location") or {}
        source = location.get("source") or {}
        open_access = item.get("open_access") or {}
        external_ids = {
            str(key).casefold(): str(value)
            for key, value in (item.get("ids") or {}).items()
            if value
        }
        works.append(
            ResearchWork(
                id=(
                    f"doi:{doi}"
                    if doi
                    else f"openalex:{str(item.get('id') or _stable_text_id(title)).rsplit('/', 1)[-1]}"
                ),
                title=title,
                authors=[
                    str((authorship.get("author") or {}).get("display_name"))
                    for authorship in item.get("authorships", [])
                    if (authorship.get("author") or {}).get("display_name")
                ],
                year=_int_or_none(item.get("publication_year")),
                venue=str(source.get("display_name") or "") or None,
                doi=doi,
                abstract=_openalex_abstract(item.get("abstract_inverted_index")),
                url=str(location.get("landing_page_url") or item.get("id") or "")
                or None,
                open_access_url=(
                    str(location.get("pdf_url") or open_access.get("oa_url") or "")
                    or None
                ),
                citation_count=_int_or_none(item.get("cited_by_count")),
                keywords=[
                    str(topic.get("display_name"))
                    for topic in item.get("topics", [])
                    if topic.get("display_name")
                ],
                external_ids=external_ids,
                sources=["openalex"],
            )
        )
    return works


def _search_pubmed(
    query: str,
    limit: int,
    transport: Transport,
    environment: dict[str, str],
) -> list[ResearchWork]:
    common = {
        "db": "pubmed",
        "retmode": "json",
        "tool": "tt_agent",
    }
    email = environment.get("TT_AGENT_CONTACT_EMAIL", "").strip()
    api_key = environment.get("NCBI_API_KEY", "").strip()
    if email:
        common["email"] = email
    if api_key:
        common["api_key"] = api_key
    search_params = {**common, "term": query, "retmax": str(limit)}
    search_url = (
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?"
        + urllib.parse.urlencode(search_params)
    )
    search_payload = _json(transport(search_url, _headers(environment)))
    ids = [str(value) for value in search_payload.get("esearchresult", {}).get("idlist", [])]
    if not ids:
        return []
    summary_params = {**common, "id": ",".join(ids)}
    summary_url = (
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?"
        + urllib.parse.urlencode(summary_params)
    )
    summary_payload = _json(transport(summary_url, _headers(environment)))
    results = summary_payload.get("result", {})
    works = []
    for pmid in ids:
        item = results.get(pmid) or {}
        title = _clean_markup(item.get("title"))
        if not title:
            continue
        article_ids = {
            str(value.get("idtype") or "").casefold(): str(value.get("value") or "")
            for value in item.get("articleids", [])
            if value.get("idtype") and value.get("value")
        }
        doi = _normalize_doi(article_ids.get("doi"))
        works.append(
            ResearchWork(
                id=f"doi:{doi}" if doi else f"pmid:{pmid}",
                title=title,
                authors=[
                    str(author.get("name"))
                    for author in item.get("authors", [])
                    if author.get("name")
                ],
                year=_year_from_text(item.get("pubdate") or item.get("sortpubdate")),
                venue=str(item.get("fulljournalname") or item.get("source") or "")
                or None,
                doi=doi,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                external_ids={"pmid": pmid, **article_ids},
                sources=["pubmed"],
            )
        )
    return works


def _default_transport(url: str, headers: dict[str, str]) -> bytes:
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def _headers(environment: dict[str, str]) -> dict[str, str]:
    email = environment.get("TT_AGENT_CONTACT_EMAIL", "").strip()
    agent = "T-T-Agent/0.1"
    if email:
        agent += f" (mailto:{email})"
    return {"Accept": "application/json", "User-Agent": agent}


def _json(payload: bytes) -> dict[str, Any]:
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Research provider returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Research provider returned a non-object JSON response")
    return value


def _clean_markup(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = html.unescape(re.sub(r"<[^>]+>", " ", str(value)))
    cleaned = " ".join(cleaned.split())
    return cleaned or None


def _first(value: Any) -> str | None:
    if isinstance(value, list) and value:
        return str(value[0]).strip() or None
    if isinstance(value, str):
        return value.strip() or None
    return None


def _crossref_year(item: dict[str, Any]) -> int | None:
    for field in ("published-print", "published-online", "published", "issued"):
        parts = (item.get(field) or {}).get("date-parts") or []
        if parts and parts[0]:
            return _int_or_none(parts[0][0])
    return None


def _openalex_abstract(inverted: Any) -> str | None:
    if not isinstance(inverted, dict) or not inverted:
        return None
    positions = [
        (int(position), str(token))
        for token, values in inverted.items()
        for position in values
    ]
    if not positions:
        return None
    return " ".join(token for _, token in sorted(positions))


def _normalize_doi(value: Any) -> str | None:
    if not value:
        return None
    doi = str(value).strip().casefold()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix) :]
    return doi or None


def _stable_text_id(value: str) -> str:
    import hashlib

    return hashlib.sha256(" ".join(value.casefold().split()).encode("utf-8")).hexdigest()[:20]


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _year_from_text(value: Any) -> int | None:
    match = re.search(r"\b(18|19|20|21)\d{2}\b", str(value or ""))
    return int(match.group(0)) if match else None
