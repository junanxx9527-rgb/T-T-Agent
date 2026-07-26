from __future__ import annotations

import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from tt_agent.cli import build_parser
from tt_agent.research import ResearchManager
from tt_agent.research_providers import search_provider


class FakeTransport:
    def __init__(self, responses: dict[str, dict] | None = None) -> None:
        self.responses = responses or {}
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, url: str, headers: dict[str, str]) -> bytes:
        self.calls.append((url, dict(headers)))
        for marker, response in self.responses.items():
            if marker in url:
                if isinstance(response, Exception):
                    raise response
                return json.dumps(response, ensure_ascii=False).encode("utf-8")
        raise AssertionError(f"Unexpected research URL: {url}")


class ResearchManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.project = self.work / "research-project"
        self.manager = ResearchManager()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_prepare_creates_hash_bound_preview_without_transport(self) -> None:
        session = self.manager.prepare(
            "量子纠错中的神经网络解码",
            self.project,
            providers=["crossref", "semantic-scholar"],
            limit=12,
        )

        self.assertEqual("pending_approval", session.state)
        self.assertEqual("query_text_only", session.data_scope)
        preview = json.loads(Path(session.query_preview_file).read_text(encoding="utf-8"))
        self.assertEqual(["量子纠错中的神经网络解码"], preview["queries"])
        self.assertEqual(12, preview["limit_per_provider"])
        self.assertIn("local_docx", preview["excluded_fields"])
        self.assertNotIn("api_key", json.dumps(session.to_dict()).casefold())

    def test_execute_requires_explicit_approval_and_is_one_time(self) -> None:
        self.manager.prepare(
            "quantum error correction",
            self.project,
            providers=["crossref"],
        )
        transport = FakeTransport({"api.crossref.org": _crossref_response()})

        with self.assertRaisesRegex(RuntimeError, "explicit one-time approval"):
            self.manager.execute(self.project, transport=transport)
        self.assertFalse(transport.calls)

        self.manager.approve(self.project)
        completed = self.manager.execute(self.project, transport=transport)
        self.assertEqual("completed", completed.state)
        self.assertEqual(1, completed.result_count)
        self.assertEqual(1, len(transport.calls))
        with self.assertRaisesRegex(RuntimeError, "explicit one-time approval"):
            self.manager.execute(self.project, transport=transport)

    def test_query_change_after_approval_invalidates_before_transport(self) -> None:
        session = self.manager.prepare(
            "quantum error correction",
            self.project,
            providers=["crossref"],
        )
        self.manager.approve(self.project)
        session_path = self.project / "research-session.json"
        payload = json.loads(session_path.read_text(encoding="utf-8"))
        payload["queries"] = ["changed query"]
        session_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        transport = FakeTransport({"api.crossref.org": _crossref_response()})

        with self.assertRaisesRegex(RuntimeError, "invalidated"):
            self.manager.execute(self.project, transport=transport)

        invalidated = self.manager.load(self.project)
        self.assertEqual("approval_invalidated", invalidated.state)
        self.assertFalse(transport.calls)
        self.assertNotEqual(session.query_sha256, "")

    def test_preview_change_after_approval_invalidates_before_transport(self) -> None:
        session = self.manager.prepare(
            "quantum error correction",
            self.project,
            providers=["crossref"],
        )
        self.manager.approve(self.project)
        Path(session.query_preview_file).write_text("{}\n", encoding="utf-8")
        transport = FakeTransport({"api.crossref.org": _crossref_response()})

        with self.assertRaisesRegex(RuntimeError, "invalidated"):
            self.manager.execute(self.project, transport=transport)

        self.assertEqual("approval_invalidated", self.manager.load(self.project).state)
        self.assertFalse(transport.calls)

    def test_duplicate_doi_merges_provider_provenance_and_ranks_results(self) -> None:
        self.manager.prepare(
            "neural quantum decoder",
            self.project,
            providers=["crossref", "semantic-scholar"],
        )
        self.manager.approve(self.project)
        transport = FakeTransport(
            {
                "api.crossref.org": _crossref_response(),
                "api.semanticscholar.org": _semantic_response(),
            }
        )

        completed = self.manager.execute(self.project, transport=transport)

        results = json.loads(Path(completed.results_file).read_text(encoding="utf-8"))
        self.assertEqual(1, len(results))
        self.assertEqual(
            ["crossref", "semantic-scholar"], results[0]["sources"]
        )
        self.assertEqual(27, results[0]["citation_count"])
        self.assertGreater(results[0]["relevance_score"], 0)
        self.assertIn("Alice Chen", results[0]["authors"])
        self.assertIn("Bob Li", results[0]["authors"])
        self.assertTrue(Path(completed.report_file).is_file())

    def test_same_title_merges_when_only_one_provider_has_a_doi(self) -> None:
        self.manager.prepare(
            "neural quantum decoder",
            self.project,
            providers=["crossref", "semantic-scholar"],
        )
        self.manager.approve(self.project)
        semantic = _semantic_response()
        semantic["data"][0]["externalIds"] = {"ArXiv": "2501.1"}
        transport = FakeTransport(
            {
                "api.crossref.org": _crossref_response(),
                "api.semanticscholar.org": semantic,
            }
        )

        completed = self.manager.execute(self.project, transport=transport)

        self.assertEqual(1, completed.result_count)
        result = json.loads(Path(completed.results_file).read_text(encoding="utf-8"))[0]
        self.assertEqual("10.1000/qec", result["doi"])
        self.assertEqual(["crossref", "semantic-scholar"], result["sources"])

    def test_partial_provider_failure_completes_with_warning(self) -> None:
        self.manager.prepare(
            "quantum decoder",
            self.project,
            providers=["crossref", "semantic-scholar"],
        )
        self.manager.approve(self.project)
        transport = FakeTransport(
            {
                "api.crossref.org": _crossref_response(),
                "api.semanticscholar.org": RuntimeError("provider unavailable"),
            }
        )

        completed = self.manager.execute(self.project, transport=transport)

        self.assertEqual("completed_with_warnings", completed.state)
        self.assertEqual(1, completed.result_count)
        failed = [item for item in completed.attempts if item.status == "failed"]
        self.assertEqual(1, len(failed))
        self.assertIn("provider unavailable", failed[0].error)

    def test_all_provider_failures_are_persisted_without_results(self) -> None:
        self.manager.prepare(
            "quantum decoder",
            self.project,
            providers=["crossref"],
        )
        self.manager.approve(self.project)
        transport = FakeTransport(
            {"api.crossref.org": RuntimeError("provider unavailable")}
        )

        with self.assertRaisesRegex(RuntimeError, "All approved"):
            self.manager.execute(self.project, transport=transport)

        failed = self.manager.load(self.project)
        self.assertEqual("failed", failed.state)
        self.assertEqual(0, failed.result_count)
        self.assertTrue(Path(failed.results_file).is_file())
        self.assertEqual([], json.loads(Path(failed.results_file).read_text(encoding="utf-8")))

    def test_local_chinese_ris_import_never_requires_network_approval(self) -> None:
        self.manager.prepare(
            "量子纠错",
            self.project,
            providers=["crossref"],
        )
        ris = self.work / "cnki-export.ris"
        ris.write_text(
            "TY  - JOUR\n"
            "TI  - 面向量子纠错的神经网络译码方法\n"
            "AU  - 张三\n"
            "AU  - 李四\n"
            "PY  - 2025\n"
            "JO  - 量子电子学报\n"
            "DO  - 10.1234/QEC.2025.1\n"
            "KW  - 量子纠错\n"
            "AB  - 本文研究神经网络译码。\n"
            "ER  -\n",
            encoding="utf-8",
        )

        imported = self.manager.import_ris(
            self.project, ris, source_label="CNKI-export"
        )

        self.assertEqual("pending_approval", imported.state)
        self.assertEqual(1, imported.result_count)
        results = json.loads(Path(imported.results_file).read_text(encoding="utf-8"))
        self.assertEqual("面向量子纠错的神经网络译码方法", results[0]["title"])
        self.assertEqual(["CNKI-export"], results[0]["sources"])
        self.assertEqual("10.1234/qec.2025.1", results[0]["doi"])

    def test_project_must_be_empty_and_cli_exposes_research_flow(self) -> None:
        occupied = self.work / "occupied"
        occupied.mkdir()
        (occupied / "keep.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.manager.prepare("idea", occupied)
        self.assertTrue((occupied / "keep.txt").is_file())

        args = build_parser().parse_args(
            [
                "research",
                "start",
                "idea",
                "--project",
                str(self.project),
                "--provider",
                "crossref",
                "--query",
                "exact query",
            ]
        )
        self.assertEqual("research", args.command)
        self.assertEqual(["crossref"], args.providers)
        self.assertEqual(["exact query"], args.queries)


class ResearchProviderTests(unittest.TestCase):
    def test_crossref_encodes_query_and_uses_polite_email(self) -> None:
        transport = FakeTransport({"api.crossref.org": _crossref_response()})
        works = search_provider(
            "crossref",
            "neural decoder",
            5,
            transport=transport,
            environment={"TT_AGENT_CONTACT_EMAIL": "test@example.com"},
        )
        query = urllib.parse.parse_qs(urllib.parse.urlparse(transport.calls[0][0]).query)
        self.assertEqual(["neural decoder"], query["query.bibliographic"])
        self.assertEqual(["test@example.com"], query["mailto"])
        self.assertIn("mailto:test@example.com", transport.calls[0][1]["User-Agent"])
        self.assertEqual("10.1000/qec", works[0].doi)

    def test_semantic_scholar_api_key_is_header_only(self) -> None:
        transport = FakeTransport({"api.semanticscholar.org": _semantic_response()})
        works = search_provider(
            "semantic-scholar",
            "quantum",
            5,
            transport=transport,
            environment={"SEMANTIC_SCHOLAR_API_KEY": "secret"},
        )
        self.assertEqual("secret", transport.calls[0][1]["x-api-key"])
        self.assertNotIn("secret", transport.calls[0][0])
        self.assertEqual(27, works[0].citation_count)

    def test_openalex_requires_current_api_key_before_transport(self) -> None:
        transport = FakeTransport()
        with self.assertRaisesRegex(RuntimeError, "OPENALEX_API_KEY"):
            search_provider(
                "openalex",
                "quantum",
                5,
                transport=transport,
                environment={},
            )
        self.assertFalse(transport.calls)

    def test_openalex_parses_inverted_abstract_and_open_access_location(self) -> None:
        transport = FakeTransport(
            {
                "api.openalex.org": {
                    "results": [
                        {
                            "id": "https://openalex.org/W123",
                            "display_name": "Open Quantum Decoder",
                            "doi": "https://doi.org/10.3000/openalex",
                            "publication_year": 2023,
                            "authorships": [
                                {"author": {"display_name": "Open Author"}}
                            ],
                            "primary_location": {
                                "source": {"display_name": "Open Journal"},
                                "landing_page_url": "https://example.org/article",
                                "pdf_url": "https://example.org/article.pdf",
                            },
                            "open_access": {"oa_status": "gold"},
                            "abstract_inverted_index": {
                                "decoder": [2],
                                "An": [0],
                                "open": [1],
                            },
                            "cited_by_count": 4,
                            "ids": {"openalex": "https://openalex.org/W123"},
                            "topics": [{"display_name": "Quantum Computing"}],
                        }
                    ]
                }
            }
        )

        works = search_provider(
            "openalex",
            "quantum",
            5,
            transport=transport,
            environment={"OPENALEX_API_KEY": "openalex-secret"},
        )

        query = urllib.parse.parse_qs(urllib.parse.urlparse(transport.calls[0][0]).query)
        self.assertEqual(["openalex-secret"], query["api_key"])
        self.assertEqual("An open decoder", works[0].abstract)
        self.assertEqual("https://example.org/article.pdf", works[0].open_access_url)

    def test_pubmed_uses_esearch_then_esummary(self) -> None:
        transport = FakeTransport(
            {
                "esearch.fcgi": {"esearchresult": {"idlist": ["123"]}},
                "esummary.fcgi": {
                    "result": {
                        "uids": ["123"],
                        "123": {
                            "title": "Quantum medicine",
                            "authors": [{"name": "A. Author"}],
                            "pubdate": "2024 Jan",
                            "fulljournalname": "Journal",
                            "articleids": [
                                {"idtype": "doi", "value": "10.2000/pubmed"}
                            ],
                        },
                    }
                },
            }
        )

        works = search_provider(
            "pubmed", "quantum", 5, transport=transport, environment={}
        )

        self.assertEqual(2, len(transport.calls))
        self.assertEqual(2024, works[0].year)
        self.assertEqual("123", works[0].external_ids["pmid"])


def _crossref_response() -> dict:
    return {
        "message": {
            "items": [
                {
                    "title": ["Neural Quantum Decoder"],
                    "author": [{"given": "Alice", "family": "Chen"}],
                    "published-online": {"date-parts": [[2024, 1, 2]]},
                    "container-title": ["Quantum Journal"],
                    "DOI": "https://doi.org/10.1000/QEC",
                    "abstract": "<jats:p>A neural decoder.</jats:p>",
                    "URL": "https://doi.org/10.1000/qec",
                    "is-referenced-by-count": 8,
                    "subject": ["Quantum Computing"],
                }
            ]
        }
    }


def _semantic_response() -> dict:
    return {
        "data": [
            {
                "paperId": "s2-paper",
                "externalIds": {"DOI": "10.1000/qec", "ArXiv": "2501.1"},
                "title": "Neural Quantum Decoder",
                "authors": [{"name": "Bob Li"}],
                "year": 2025,
                "venue": "QEC Conference",
                "abstract": "A longer abstract about neural quantum decoding.",
                "url": "https://www.semanticscholar.org/paper/s2-paper",
                "citationCount": 27,
                "openAccessPdf": {"url": "https://example.org/paper.pdf"},
                "fieldsOfStudy": ["Computer Science", "Physics"],
            }
        ]
    }


if __name__ == "__main__":
    unittest.main()
