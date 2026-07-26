from __future__ import annotations

import os
import time
import webbrowser
from pathlib import Path
from typing import Any

from .editor_bridge import open_document_in_editor
from .web_server import start_workspace_server
from .workspace_service import WorkspaceService


FRONTEND_ROOT = Path(__file__).resolve().parent / "web_dist"
OPENABLE_SUFFIXES = {".docx", ".pdf", ".json", ".md", ".txt", ".ris"}
FILE_TYPES = {
    "docx": ("Word document (*.docx)",),
    "reference": ("Word document (*.docx)",),
    "requirements": (
        "Format requirements (*.txt;*.md;*.docx;*.pdf)",
    ),
    "rules": ("JSON rule pack (*.json)",),
    "json": ("JSON file (*.json)",),
    "pdf": ("PDF document (*.pdf)",),
    "ris": ("RIS bibliography (*.ris)",),
    "reading": ("Local full text (*.pdf;*.docx)",),
    "file": ("Supported files (*.docx;*.pdf;*.json;*.md;*.txt;*.ris)",),
}


class NativeBridge:
    """Small native surface for dialogs and opening generated local artifacts."""

    def __init__(self, service: WorkspaceService | None = None) -> None:
        self._window: Any | None = None
        self._service = service

    def attach(self, window: Any) -> None:
        self._window = window

    def choose_file(self, kind: str = "file") -> str | None:
        if self._window is None:
            raise RuntimeError("Native window is not ready")
        import webview

        result = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=FILE_TYPES.get(kind, FILE_TYPES["file"]),
        )
        return str(Path(result[0]).resolve()) if result else None

    def choose_folder(self) -> str | None:
        if self._window is None:
            raise RuntimeError("Native window is not ready")
        import webview

        result = self._window.create_file_dialog(
            webview.FOLDER_DIALOG,
            allow_multiple=False,
        )
        return str(Path(result[0]).resolve()) if result else None

    def open_path(self, value: str) -> bool:
        path = Path(value).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(path)
        self._validate_workspace_path(path)
        if path.is_file() and path.suffix.casefold() not in OPENABLE_SUFFIXES:
            raise ValueError(f"File type cannot be opened from the workspace: {path.suffix}")
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            raise RuntimeError("Opening local artifacts is currently supported on Windows")
        startfile(str(path))
        return True

    def open_document(self, value: str, editor: str = "auto") -> bool:
        document = Path(value).expanduser().resolve()
        if not document.is_file():
            raise FileNotFoundError(document)
        self._validate_workspace_path(document)
        if document.suffix.casefold() != ".docx":
            raise ValueError("Specified editor opening only accepts .docx files")
        requested = editor
        if requested == "auto" and self._service is not None:
            requested = self._service.store.get_settings()["editor"]
        if requested not in {"auto", "word", "wps"}:
            raise ValueError("Editor must be auto, word, or wps")
        candidates = ("word", "wps") if requested == "auto" else (requested,)
        failures: list[str] = []
        for candidate in candidates:
            try:
                open_document_in_editor(document, candidate)
                return True
            except RuntimeError as exc:
                failures.append(str(exc))
        raise RuntimeError("；".join(failures))

    def _validate_workspace_path(self, path: Path) -> None:
        if self._service is None:
            return
        roots = [Path(item.project_dir).resolve() for item in self._service.store.list_records()]
        if not any(path == root or path.is_relative_to(root) for root in roots):
            raise ValueError("Only registered project artifacts can be opened")


def main(
    project: str | Path | None = None,
    *,
    browser_mode: bool = False,
    no_open: bool = False,
    port: int = 0,
) -> int:
    service = WorkspaceService(startup_project=project)
    server, thread, url = start_workspace_server(
        service,
        static_root=FRONTEND_ROOT,
        port=port,
    )
    print(f"T-T Agent workspace: {url}")
    try:
        if no_open:
            while thread.is_alive():
                time.sleep(0.25)
            return 0
        if browser_mode:
            webbrowser.open(url)
            while thread.is_alive():
                time.sleep(0.25)
            return 0

        try:
            import webview
        except ImportError:
            webbrowser.open(url)
            while thread.is_alive():
                time.sleep(0.25)
            return 0

        bridge = NativeBridge(service)
        window = webview.create_window(
            "T-T Agent",
            url=url,
            js_api=bridge,
            width=1280,
            height=820,
            min_size=(940, 680),
            background_color="#f4f5f2",
            text_select=True,
        )
        bridge.attach(window)
        webview.start(gui="edgechromium")
        return 0
    except KeyboardInterrupt:
        return 130
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
