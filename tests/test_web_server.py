from __future__ import annotations

import http.client
import json
import tempfile
import unittest
from pathlib import Path

from tt_agent.web_server import create_workspace_server
from tt_agent.workspace_service import WorkspaceService


class LocalWorkspaceServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.static = self.work / "static"
        self.static.mkdir()
        (self.static / "index.html").write_text(
            "<!doctype html><title>TT test</title>", encoding="utf-8"
        )
        self.service = WorkspaceService(self.work / "data")
        self.server = create_workspace_server(
            self.service,
            static_root=self.static,
            token="test-token",
        )
        self.thread = __import__("threading").Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.connection = http.client.HTTPConnection(
            *self.server.server_address[:2], timeout=5
        )

    def tearDown(self) -> None:
        self.connection.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temporary.cleanup()

    def test_serves_static_assets_with_local_security_headers(self) -> None:
        self.connection.request("GET", "/")
        response = self.connection.getresponse()
        body = response.read().decode("utf-8")

        self.assertEqual(200, response.status)
        self.assertIn("TT test", body)
        self.assertEqual("DENY", response.getheader("X-Frame-Options"))
        self.assertIn("connect-src 'self'", response.getheader("Content-Security-Policy"))

    def test_runtime_token_is_same_origin_and_not_cached(self) -> None:
        self.connection.request("GET", "/api/runtime")
        response = self.connection.getresponse()
        body = json.loads(response.read().decode("utf-8"))

        self.assertEqual(200, response.status)
        self.assertEqual("test-token", body["rpcToken"])
        self.assertEqual("no-store", response.getheader("Cache-Control"))

    def test_rpc_rejects_missing_token_before_dispatch(self) -> None:
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "system.bootstrap"}
        )
        self.connection.request(
            "POST",
            "/api/rpc",
            body=body,
            headers={"Content-Type": "application/json"},
        )
        response = self.connection.getresponse()
        response.read()

        self.assertEqual(403, response.status)
        self.assertFalse((self.work / "data" / "workspace-index.json").exists())

    def test_rpc_dispatches_allowlisted_method_with_token(self) -> None:
        response = self._rpc("system.bootstrap")

        self.assertEqual("2.0", response["jsonrpc"])
        self.assertEqual("T-T Agent", response["result"]["product"]["name"])
        self.assertEqual(
            "explicit_per_request_approval",
            response["result"]["privacy"]["network_policy"],
        )

    def test_rpc_returns_method_not_found_without_traceback(self) -> None:
        response = self._rpc("filesystem.delete", {"path": str(self.work)})

        self.assertEqual(-32601, response["error"]["code"])
        self.assertNotIn("Traceback", response["error"]["message"])
        self.assertTrue(self.work.exists())

    def test_server_rejects_non_local_bind(self) -> None:
        with self.assertRaisesRegex(ValueError, "localhost"):
            create_workspace_server(
                self.service,
                static_root=self.static,
                host="0.0.0.0",
            )

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": "test-request",
                "method": method,
                "params": params or {},
            }
        )
        self.connection.request(
            "POST",
            "/api/rpc",
            body=body,
            headers={
                "Content-Type": "application/json",
                "X-TT-Token": "test-token",
            },
        )
        response = self.connection.getresponse()
        payload = json.loads(response.read().decode("utf-8"))
        self.assertEqual(200, response.status)
        return payload


if __name__ == "__main__":
    unittest.main()
