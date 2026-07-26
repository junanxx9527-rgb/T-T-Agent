from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document

from tt_agent.evidence_synthesis import (
    EvidenceSynthesisGateway,
    EvidenceSynthesisManager,
)
from tt_agent.reading import ReadingLibraryManager
from tt_agent.research import ResearchManager


class CapturingSynthesisTransport:
    def __init__(self, evidence_id: str, *, cited_id: str | None = None) -> None:
        self.evidence_id = evidence_id
        self.cited_id = cited_id or evidence_id
        self.calls: list[dict] = []

    def __call__(self, endpoint, headers, payload, timeout):
        self.calls.append(
            {
                "endpoint": endpoint,
                "headers": dict(headers),
                "payload": payload,
                "timeout": timeout,
            }
        )
        parsed = {
            "overview": "The selected evidence reports improved logical fidelity.",
            "claims": [
                {
                    "claim": "The method reports improved logical fidelity under noise.",
                    "evidence_ids": [self.cited_id],
                    "confidence": "medium",
                    "caveat": "Only one local excerpt was supplied.",
                }
            ],
            "disagreements": [],
            "gaps": ["Independent replication evidence is missing."],
        }
        return {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps(parsed),
                        }
                    ],
                }
            ],
        }


class EvidenceSynthesisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.project = self.work / "research-project"
        ResearchManager().prepare(
            "neural decoder logical fidelity",
            self.project,
            providers=["crossref"],
        )
        source = self.work / "paper.docx"
        document = Document()
        document.add_paragraph(
            "The neural decoder improved logical fidelity under the tested noise model."
        )
        document.add_paragraph(
            "The study did not evaluate independent hardware replication."
        )
        document.save(source)
        reading = ReadingLibraryManager()
        reading.add_document(self.project, source, title="Local Decoder Paper")
        self.evidence = reading.search_evidence(
            self.project, "logical fidelity under noise", limit=5
        )
        payload = json.loads(
            Path(self.evidence.candidates_file).read_text(encoding="utf-8")
        )
        self.evidence_id = payload["candidates"][0]["evidence_id"]
        self.manager = EvidenceSynthesisManager()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_prepare_writes_exact_excerpt_preview_without_network(self) -> None:
        request = self._prepare()

        self.assertEqual("pending_approval", request.status)
        self.assertEqual("selected_evidence_excerpts_only", request.data_scope)
        self.assertEqual([self.evidence_id], request.evidence_ids)
        input_payload = json.loads(Path(request.input_file).read_text(encoding="utf-8"))
        self.assertEqual(self.evidence.query, input_payload["question"])
        self.assertEqual(self.evidence_id, input_payload["evidence"][0]["evidence_id"])
        self.assertIn("logical fidelity", input_payload["evidence"][0]["text"])
        self.assertNotIn("source_path", json.dumps(input_payload))
        self.assertEqual(64, len(request.configuration_sha256))
        self.assertEqual([request.id], [item.id for item in self.manager.list_requests(self.project)])

    def test_execute_requires_approval_and_sends_nothing(self) -> None:
        request = self._prepare()
        transport = CapturingSynthesisTransport(self.evidence_id)

        with self.assertRaisesRegex(RuntimeError, "explicit one-time approval"):
            self.manager.execute(
                self.project,
                request.id,
                gateway=EvidenceSynthesisGateway(transport),
            )

        self.assertFalse(transport.calls)

    def test_changed_endpoint_invalidates_approval_before_transport(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        request_path = Path(request.input_file).parent / "request.json"
        payload = json.loads(request_path.read_text(encoding="utf-8"))
        payload["endpoint"] = "https://example.com/v1/responses"
        request_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        transport = CapturingSynthesisTransport(self.evidence_id)

        with self.assertRaisesRegex(RuntimeError, "invalidated"):
            self.manager.execute(
                self.project,
                request.id,
                gateway=EvidenceSynthesisGateway(transport),
            )

        self.assertFalse(transport.calls)
        self.assertEqual(
            "approval_invalidated", self.manager.load(self.project, request.id).status
        )

    def test_changed_excerpt_invalidates_approval_before_transport(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        Path(request.input_file).write_text("{}\n", encoding="utf-8")
        transport = CapturingSynthesisTransport(self.evidence_id)

        with self.assertRaisesRegex(RuntimeError, "invalidated"):
            self.manager.execute(
                self.project,
                request.id,
                gateway=EvidenceSynthesisGateway(transport),
            )

        self.assertFalse(transport.calls)

    def test_approved_draft_is_schema_checked_and_requires_human_review(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        transport = CapturingSynthesisTransport(self.evidence_id)

        with patch.dict(os.environ, {"OPENAI_API_KEY": "synthesis-secret"}):
            completed = self.manager.execute(
                self.project,
                request.id,
                gateway=EvidenceSynthesisGateway(transport),
            )

        self.assertEqual("completed_pending_review", completed.status)
        self.assertEqual(64, len(completed.generated_synthesis_sha256))
        self.assertEqual(1, len(transport.calls))
        call = transport.calls[0]
        self.assertEqual("Bearer synthesis-secret", call["headers"]["Authorization"])
        self.assertFalse(call["payload"]["store"])
        self.assertTrue(call["payload"]["text"]["format"]["strict"])
        saved_request = (Path(request.input_file).parent / "request.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("synthesis-secret", saved_request)
        report = Path(completed.report_file).read_text(encoding="utf-8")
        self.assertIn("等待人工复核", report)
        self.assertIn(self.evidence_id, report)

        reviewed = self.manager.review(
            self.project,
            request.id,
            accepted=True,
            note="已与原文核对",
        )
        self.assertEqual("accepted", reviewed.status)
        self.assertFalse(reviewed.user_modified_synthesis)
        self.assertEqual(
            reviewed.generated_synthesis_sha256,
            reviewed.reviewed_synthesis_sha256,
        )
        reviewed_report = Path(reviewed.report_file).read_text(encoding="utf-8")
        self.assertIn("状态：已接受", reviewed_report)
        self.assertIn("已与原文核对", reviewed_report)
        with self.assertRaisesRegex(RuntimeError, "explicit one-time approval"):
            self.manager.execute(
                self.project,
                request.id,
                gateway=EvidenceSynthesisGateway(transport),
            )

    def test_unknown_model_evidence_id_fails_closed(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        transport = CapturingSynthesisTransport(
            self.evidence_id, cited_id="unknown-evidence"
        )

        with patch.dict(os.environ, {"OPENAI_API_KEY": "secret"}):
            with self.assertRaisesRegex(RuntimeError, "unknown evidence id"):
                self.manager.execute(
                    self.project,
                    request.id,
                    gateway=EvidenceSynthesisGateway(transport),
                )

        self.assertEqual("failed", self.manager.load(self.project, request.id).status)

    def test_plain_http_compatible_endpoint_is_local_only(self) -> None:
        local = self.manager.prepare(
            self.project,
            self.evidence.id,
            provider="responses-compatible",
            model="local-model",
            endpoint="http://127.0.0.1:8000/v1/responses",
        )
        self.assertTrue(local.endpoint.startswith("http://127.0.0.1"))

        with self.assertRaisesRegex(ValueError, "only on localhost"):
            self.manager.prepare(
                self.project,
                self.evidence.id,
                provider="responses-compatible",
                model="remote-model",
                endpoint="http://example.com/v1/responses",
            )

    def _prepare(self):
        return self.manager.prepare(
            self.project,
            self.evidence.id,
            provider="openai",
            model="test-model",
        )


if __name__ == "__main__":
    unittest.main()
