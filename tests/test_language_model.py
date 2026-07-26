from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document

from tt_agent.language import LanguageReviewManager
from tt_agent.language_model import (
    LanguageModelGateway,
    LanguageModelRequestManager,
)


class CapturingLanguageTransport:
    def __init__(
        self,
        *,
        paragraph_key: str = "body-p1",
        original: str = "The results is stable.",
    ) -> None:
        self.paragraph_key = paragraph_key
        self.original = original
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
            "suggestions": [
                {
                    "paragraph_key": self.paragraph_key,
                    "category": "grammar",
                    "original_text": self.original,
                    "replacement_text": "The results are stable.",
                    "rationale": "Plural subject requires a plural verb.",
                    "confidence": 0.97,
                }
            ],
            "uncertainties": [],
        }
        return {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [
                        {"type": "output_text", "text": json.dumps(parsed)}
                    ],
                }
            ],
        }


class LanguageModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "paper.docx"
        document = Document()
        document.add_paragraph(
            "The results is stable. This paragraph reports the local experiment."
        )
        document.add_paragraph("A second paragraph is intentionally not selected.")
        document.save(self.source)
        self.project = self.work / "language-project"
        self.language = LanguageReviewManager()
        self.language.prepare(self.source, self.project)
        self.manager = LanguageModelRequestManager()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_prepare_requires_explicit_keys_and_writes_exact_local_preview(self) -> None:
        paragraphs = self.language.list_paragraphs(self.project)
        request = self._prepare()

        self.assertEqual(["body-p1", "body-p2"], [item["key"] for item in paragraphs])
        self.assertEqual("pending_approval", request.status)
        self.assertEqual("selected_paragraphs_only", request.data_scope)
        input_payload = json.loads(Path(request.input_file).read_text(encoding="utf-8"))
        self.assertEqual(["body-p1"], [item["key"] for item in input_payload["paragraphs"]])
        self.assertIn("The results is stable", input_payload["paragraphs"][0]["text"])
        self.assertNotIn("not selected", json.dumps(input_payload))
        self.assertEqual(64, len(request.configuration_sha256))
        self.assertEqual([request.id], [item.id for item in self.manager.list_requests(self.project)])
        with self.assertRaisesRegex(ValueError, "At least one"):
            self.manager.prepare(
                self.project,
                [],
                provider="openai",
                model="test-model",
            )

    def test_execute_requires_approval_without_transport_call(self) -> None:
        request = self._prepare()
        transport = CapturingLanguageTransport()

        with self.assertRaisesRegex(RuntimeError, "explicit one-time approval"):
            self.manager.execute(
                self.project,
                request.id,
                gateway=LanguageModelGateway(transport),
            )

        self.assertFalse(transport.calls)

    def test_input_or_endpoint_change_invalidates_before_transport(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        request_path = Path(request.input_file).parent / "request.json"
        payload = json.loads(request_path.read_text(encoding="utf-8"))
        payload["endpoint"] = "https://example.com/v1/responses"
        request_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        transport = CapturingLanguageTransport()

        with self.assertRaisesRegex(RuntimeError, "invalidated"):
            self.manager.execute(
                self.project,
                request.id,
                gateway=LanguageModelGateway(transport),
            )

        self.assertFalse(transport.calls)
        self.assertEqual(
            "approval_invalidated", self.manager.load(self.project, request.id).status
        )

    def test_completed_suggestion_imports_candidate_then_uses_normal_review(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        transport = CapturingLanguageTransport()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "language-secret"}):
            completed = self.manager.execute(
                self.project,
                request.id,
                gateway=LanguageModelGateway(transport),
            )

        self.assertEqual("completed", completed.status)
        self.assertEqual(64, len(completed.suggestions_sha256))
        call = transport.calls[0]
        self.assertEqual("Bearer language-secret", call["headers"]["Authorization"])
        self.assertFalse(call["payload"]["store"])
        self.assertTrue(call["payload"]["text"]["format"]["strict"])
        self.assertNotIn(
            "language-secret",
            (Path(request.input_file).parent / "request.json").read_text(encoding="utf-8"),
        )

        imported = self.manager.import_suggestions(self.project, request.id)
        self.assertEqual("imported", imported.status)
        self.assertEqual(1, len(imported.imported_candidate_ids))
        session = self.language.load(self.project)
        candidate = next(
            item for item in session.candidates if item.id in imported.imported_candidate_ids
        )
        self.assertEqual("model_grammar", candidate.category)
        self.assertEqual(f"model-request:{request.id}", candidate.rule_source)
        self.assertIsNone(candidate.decision)

        self.language.decide(self.project, candidate.id, "accepted")
        output = self.language.apply(self.project)
        self.assertIn(
            "The results are stable.",
            Document(output.output_document).paragraphs[0].text,
        )

    def test_unknown_paragraph_or_unmatched_original_fails_closed(self) -> None:
        for transport in (
            CapturingLanguageTransport(paragraph_key="body-p2"),
            CapturingLanguageTransport(original="text not in paragraph"),
        ):
            project = self.project if not (self.project / "model-requests").exists() else self.work / "other"
            if project != self.project:
                self.language.prepare(self.source, project)
            manager = LanguageModelRequestManager()
            request = manager.prepare(
                project,
                ["body-p1"],
                provider="openai",
                model="test-model",
            )
            manager.approve(project, request.id)
            with patch.dict(os.environ, {"OPENAI_API_KEY": "secret"}):
                with self.assertRaises(RuntimeError):
                    manager.execute(
                        project,
                        request.id,
                        gateway=LanguageModelGateway(transport),
                    )
            self.assertEqual("failed", manager.load(project, request.id).status)

    def test_tampered_suggestions_cannot_be_imported(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        transport = CapturingLanguageTransport()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "secret"}):
            completed = self.manager.execute(
                self.project,
                request.id,
                gateway=LanguageModelGateway(transport),
            )
        Path(completed.suggestions_file).write_text("{}\n", encoding="utf-8")

        with self.assertRaisesRegex(RuntimeError, "suggestion file changed"):
            self.manager.import_suggestions(self.project, request.id)

    def _prepare(self):
        return self.manager.prepare(
            self.project,
            ["body-p1"],
            provider="openai",
            model="test-model",
        )


if __name__ == "__main__":
    unittest.main()
