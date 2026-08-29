from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tt_agent.model_gateway import ModelRequestManager, OpenAIResponsesGateway


class CapturingTransport:
    def __init__(self, response: dict | None = None) -> None:
        self.calls: list[dict] = []
        self.response = response or _valid_response()

    def __call__(self, endpoint, headers, payload, timeout):
        self.calls.append(
            {
                "endpoint": endpoint,
                "headers": headers,
                "payload": payload,
                "timeout": timeout,
            }
        )
        return self.response


class ModelGatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "requirements.txt"
        self.source.write_text(
            "正文：中文宋体，英文 Times New Roman，小四。", encoding="utf-8"
        )
        self.project = self.work / "project"
        self.manager = ModelRequestManager()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_prepare_creates_preview_but_does_not_send(self) -> None:
        request = self.manager.prepare(
            self.source,
            self.project,
            provider="openai",
            model="test-model",
        )

        self.assertEqual("pending_approval", request.status)
        self.assertEqual("requirements_only", request.data_scope)
        self.assertEqual([str(self.source.resolve())], request.source_files)
        self.assertIn("正文", request.content_preview)
        self.assertTrue(Path(request.input_file).exists())
        self.assertNotIn("api_key", json.dumps(request.to_dict()).lower())

    def test_execute_requires_prior_approval(self) -> None:
        request = self._prepare()
        transport = CapturingTransport()

        with self.assertRaises(RuntimeError):
            self.manager.execute(
                self.project,
                request.id,
                gateway=OpenAIResponsesGateway(transport),
            )

        self.assertFalse(transport.calls)

    def test_content_change_invalidates_approval(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        Path(request.input_file).write_text("tampered", encoding="utf-8")
        transport = CapturingTransport()

        with self.assertRaises(RuntimeError):
            self.manager.execute(
                self.project,
                request.id,
                gateway=OpenAIResponsesGateway(transport),
            )

        invalidated = self.manager.load(self.project, request.id)
        self.assertEqual("approval_invalidated", invalidated.status)
        self.assertFalse(transport.calls)

    def test_approved_request_uses_strict_schema_and_is_one_time(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        transport = CapturingTransport()

        with patch.dict(os.environ, {"OPENAI_API_KEY": "secret-test-key"}):
            completed = self.manager.execute(
                self.project,
                request.id,
                gateway=OpenAIResponsesGateway(transport),
            )

        self.assertEqual("completed", completed.status)
        self.assertTrue(Path(completed.suggestions_file).exists())
        self.assertEqual(1, len(transport.calls))
        call = transport.calls[0]
        self.assertEqual("Bearer secret-test-key", call["headers"]["Authorization"])
        self.assertFalse(call["payload"]["store"])
        self.assertTrue(call["payload"]["text"]["format"]["strict"])
        self.assertEqual("json_schema", call["payload"]["text"]["format"]["type"])
        saved_request = Path(self.project / "external-requests" / request.id / "request.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("secret-test-key", saved_request)
        with self.assertRaises(RuntimeError):
            self.manager.execute(
                self.project,
                request.id,
                gateway=OpenAIResponsesGateway(transport),
            )

    def test_ungrounded_model_output_is_rejected(self) -> None:
        request = self._prepare()
        self.manager.approve(self.project, request.id)
        bad = _valid_response(evidence="not present in source")
        transport = CapturingTransport(bad)

        with patch.dict(os.environ, {"OPENAI_API_KEY": "secret"}):
            with self.assertRaises(RuntimeError):
                self.manager.execute(
                    self.project,
                    request.id,
                    gateway=OpenAIResponsesGateway(transport),
                )

        failed = self.manager.load(self.project, request.id)
        self.assertEqual("failed", failed.status)
        self.assertIn("not grounded", failed.error)

    def test_plain_http_is_limited_to_local_compatible_endpoint(self) -> None:
        local = self.manager.prepare(
            self.source,
            self.project / "local",
            provider="responses-compatible",
            model="local-model",
            endpoint="http://127.0.0.1:8000/v1/responses",
        )
        self.assertTrue(local.endpoint.startswith("http://127.0.0.1"))
        with self.assertRaises(ValueError):
            self.manager.prepare(
                self.source,
                self.project / "remote",
                provider="responses-compatible",
                model="remote-model",
                endpoint="http://example.com/v1/responses",
            )

    def test_compatible_alias_is_persisted_as_canonical_provider(self) -> None:
        request = self.manager.prepare(
            self.source,
            self.project / "alias",
            provider="compatible",
            model="local-model",
            endpoint="http://127.0.0.1:8000/v1/responses",
        )
        self.assertEqual("responses-compatible", request.provider)

    def test_compatible_provider_never_falls_back_to_openai_key(self) -> None:
        request = self.manager.prepare(
            self.source,
            self.project / "compatible-key",
            provider="responses-compatible",
            model="compatible-model",
            endpoint="https://example.com/v1/responses",
        )
        self.manager.approve(self.project / "compatible-key", request.id)
        transport = CapturingTransport()

        with patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "must-not-leave",
                "COMPATIBLE_API_KEY": "compatible-secret",
            },
        ):
            self.manager.execute(
                self.project / "compatible-key",
                request.id,
                gateway=OpenAIResponsesGateway(transport),
            )

        self.assertEqual(
            "Bearer compatible-secret",
            transport.calls[0]["headers"]["Authorization"],
        )
        self.assertNotIn("must-not-leave", json.dumps(transport.calls[0]))

    def test_compatible_provider_rejects_explicit_openai_key_environment(self) -> None:
        request = self.manager.prepare(
            self.source,
            self.project / "wrong-key",
            provider="responses-compatible",
            model="compatible-model",
            endpoint="https://example.com/v1/responses",
        )
        self.manager.approve(self.project / "wrong-key", request.id)
        transport = CapturingTransport()

        with self.assertRaisesRegex(ValueError, "OPENAI_API_KEY"):
            self.manager.execute(
                self.project / "wrong-key",
                request.id,
                api_key_env="OPENAI_API_KEY",
                gateway=OpenAIResponsesGateway(transport),
            )

        self.assertFalse(transport.calls)

    def _prepare(self):
        return self.manager.prepare(
            self.source,
            self.project,
            provider="openai",
            model="test-model",
        )


def _valid_response(evidence: str = "正文：中文宋体") -> dict:
    payload = {
        "suggestions": [
            {
                "scope": "body",
                "field": "font_east_asia",
                "value": "宋体",
                "evidence_excerpt": evidence,
                "confidence": 0.99,
                "rationale": "Explicit font requirement",
            }
        ],
        "uncertainties": [],
    }
    return {
        "status": "completed",
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": json.dumps(payload, ensure_ascii=False)}],
            }
        ],
    }


if __name__ == "__main__":
    unittest.main()
