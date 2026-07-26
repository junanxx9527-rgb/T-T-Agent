from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tt_agent.cli import build_parser
from tt_agent.web_app import NativeBridge
from tt_agent.workspace_service import WorkspaceService


class WebAppTests(unittest.TestCase):
    def test_workspace_cli_flags_are_parsed(self) -> None:
        args = build_parser().parse_args(
            ["workspace", "--browser", "--no-open", "--port", "9234"]
        )

        self.assertEqual("workspace", args.command)
        self.assertTrue(args.browser)
        self.assertTrue(args.no_open)
        self.assertEqual(9234, args.port)

    def test_native_bridge_opens_only_allowlisted_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            document = root / "result.docx"
            document.write_bytes(b"test")
            executable = root / "unsafe.exe"
            executable.write_bytes(b"test")
            bridge = NativeBridge()

            with patch("tt_agent.web_app.os.startfile", create=True) as startfile:
                self.assertTrue(bridge.open_path(str(document)))
                startfile.assert_called_once_with(str(document.resolve()))

            with self.assertRaisesRegex(ValueError, "cannot be opened"):
                bridge.open_path(str(executable))

    def test_native_bridge_rejects_missing_path(self) -> None:
        with self.assertRaises(FileNotFoundError):
            NativeBridge().open_path("missing-document.pdf")

    def test_native_bridge_opens_docx_with_selected_or_fallback_editor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            document = Path(directory) / "result.docx"
            document.write_bytes(b"test")
            bridge = NativeBridge()

            with patch(
                "tt_agent.web_app.open_document_in_editor",
                side_effect=[RuntimeError("Word missing"), document.resolve()],
            ) as opener:
                self.assertTrue(bridge.open_document(str(document), "auto"))
                self.assertEqual(
                    ["word", "wps"],
                    [call.args[1] for call in opener.call_args_list],
                )

            with patch("tt_agent.web_app.open_document_in_editor") as opener:
                self.assertTrue(bridge.open_document(str(document), "wps"))
                opener.assert_called_once_with(document.resolve(), "wps")

    def test_native_bridge_with_service_rejects_paths_outside_registered_projects(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / "outside.pdf"
            outside.write_bytes(b"test")
            bridge = NativeBridge(WorkspaceService(root / "data"))

            with self.assertRaisesRegex(ValueError, "registered project artifacts"):
                bridge.open_path(str(outside))


if __name__ == "__main__":
    unittest.main()
