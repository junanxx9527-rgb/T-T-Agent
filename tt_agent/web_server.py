from __future__ import annotations

import json
import mimetypes
import secrets
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .workspace_service import WorkspaceService


MAX_RPC_BYTES = 2 * 1024 * 1024


class LocalWorkspaceServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def create_workspace_server(
    service: WorkspaceService,
    *,
    static_root: str | Path,
    host: str = "127.0.0.1",
    port: int = 0,
    token: str | None = None,
) -> LocalWorkspaceServer:
    if host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("Workspace server may only bind to localhost")
    root = Path(static_root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Frontend assets do not exist: {root}")
    runtime_token = token or secrets.token_urlsafe(32)
    handler = _handler_factory(service, root, runtime_token)
    server = LocalWorkspaceServer((host, port), handler)
    server.workspace_token = runtime_token  # type: ignore[attr-defined]
    server.static_root = root  # type: ignore[attr-defined]
    return server


def start_workspace_server(
    service: WorkspaceService,
    *,
    static_root: str | Path,
    host: str = "127.0.0.1",
    port: int = 0,
) -> tuple[LocalWorkspaceServer, threading.Thread, str]:
    server = create_workspace_server(
        service, static_root=static_root, host=host, port=port
    )
    thread = threading.Thread(
        target=server.serve_forever,
        name="tt-agent-workspace-server",
        daemon=True,
    )
    thread.start()
    bound_host, bound_port = server.server_address[:2]
    return server, thread, f"http://{bound_host}:{bound_port}/"


def _handler_factory(
    service: WorkspaceService, static_root: Path, token: str
) -> type[BaseHTTPRequestHandler]:
    class WorkspaceHandler(BaseHTTPRequestHandler):
        server_version = "TTAgentLocal/1.0"

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "scope": "localhost",
                        "authentication": "ephemeral_token",
                    },
                )
                return
            if path == "/api/runtime":
                self._send_json(
                    HTTPStatus.OK,
                    {"rpcToken": token},
                    cache_control="no-store",
                )
                return
            self._serve_static(path)

        def do_POST(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path != "/api/rpc":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            if self.headers.get("X-TT-Token") != token:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid local token"})
                return
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0]
            if content_type.casefold() != "application/json":
                self._send_json(
                    HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                    {"error": "RPC requires application/json"},
                )
                return
            length_text = self.headers.get("Content-Length")
            try:
                length = int(length_text or "0")
            except ValueError:
                length = -1
            if length <= 0 or length > MAX_RPC_BYTES:
                self._send_json(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"error": "RPC body size is invalid"},
                )
                return
            try:
                request = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_rpc_error(None, -32700, "Invalid JSON")
                return
            if not isinstance(request, dict):
                self._send_rpc_error(None, -32600, "Invalid JSON-RPC request")
                return
            request_id = request.get("id")
            if request.get("jsonrpc") != "2.0" or not isinstance(
                request.get("method"), str
            ):
                self._send_rpc_error(request_id, -32600, "Invalid JSON-RPC request")
                return
            params = request.get("params", {})
            if not isinstance(params, dict):
                self._send_rpc_error(request_id, -32602, "RPC params must be an object")
                return
            try:
                result = service.dispatch(request["method"], params)
            except KeyError as exc:
                self._send_rpc_error(request_id, -32601, _exception_message(exc))
                return
            except (TypeError, ValueError) as exc:
                self._send_rpc_error(request_id, -32602, _exception_message(exc))
                return
            except FileNotFoundError as exc:
                self._send_rpc_error(request_id, -32004, _exception_message(exc))
                return
            except Exception as exc:
                self._send_rpc_error(request_id, -32000, _exception_message(exc))
                return
            self._send_json(
                HTTPStatus.OK,
                {"jsonrpc": "2.0", "id": request_id, "result": result},
                cache_control="no-store",
            )

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._send_json(
                HTTPStatus.METHOD_NOT_ALLOWED,
                {"error": "Cross-origin RPC is not supported"},
            )

        def _serve_static(self, request_path: str) -> None:
            relative = unquote(request_path).lstrip("/") or "index.html"
            candidate = (static_root / relative).resolve()
            try:
                candidate.relative_to(static_root)
            except ValueError:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            if not candidate.is_file():
                candidate = static_root / "index.html"
            if not candidate.is_file():
                self._send_json(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"error": "Frontend build is missing index.html"},
                )
                return
            content_type, _encoding = mimetypes.guess_type(candidate.name)
            cache_control = (
                "public, max-age=31536000, immutable"
                if candidate.parent.name == "assets"
                else "no-cache"
            )
            self._send_bytes(
                HTTPStatus.OK,
                candidate.read_bytes(),
                content_type or "application/octet-stream",
                cache_control=cache_control,
            )

        def _send_rpc_error(self, request_id: Any, code: int, message: str) -> None:
            self._send_json(
                HTTPStatus.OK,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": code, "message": message},
                },
                cache_control="no-store",
            )

        def _send_json(
            self,
            status: HTTPStatus,
            payload: dict[str, Any],
            *,
            cache_control: str = "no-store",
        ) -> None:
            self._send_bytes(
                status,
                json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
                cache_control=cache_control,
            )

        def _send_bytes(
            self,
            status: HTTPStatus,
            payload: bytes,
            content_type: str,
            *,
            cache_control: str,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
                "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return WorkspaceHandler


def _exception_message(exc: Exception) -> str:
    message = str(exc).strip()
    if isinstance(exc, KeyError) and len(message) >= 2:
        message = message.strip("'\"")
    return message[:2000] or exc.__class__.__name__
