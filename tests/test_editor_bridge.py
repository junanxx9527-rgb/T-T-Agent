from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tt_agent.editor_bridge import (
    ActiveDocument,
    _server_executable,
    _validate_active_document,
    get_active_document,
    open_document_in_editor,
)


class EditorBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.paper = self.work / "paper.docx"
        self.paper.write_bytes(b"saved-docx")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_reads_saved_word_document_without_modifying_file(self) -> None:
        before = self.paper.read_bytes()
        payload = {
            "progid": "Word.Application",
            "path": str(self.paper),
            "name": self.paper.name,
            "saved": True,
            "read_only": False,
        }
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=json.dumps(payload), stderr=""
        )

        with patch("tt_agent.editor_bridge.subprocess.run", return_value=completed) as run:
            document = get_active_document("word")

        self.assertEqual(str(self.paper.resolve()), document.path)
        self.assertEqual("Microsoft Word", document.editor_label)
        self.assertEqual(before, self.paper.read_bytes())
        call = run.call_args
        self.assertFalse(call.kwargs["check"])
        self.assertEqual("Word.Application", call.kwargs["env"]["TT_AGENT_EDITOR_PROGIDS"])
        self.assertNotIn(str(self.paper), call.args[0])

    def test_wps_tries_only_the_allowlisted_progids(self) -> None:
        payload = {
            "progid": "Kwps.Application",
            "path": str(self.paper),
            "name": self.paper.name,
            "saved": True,
            "read_only": True,
        }
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=json.dumps(payload), stderr=""
        )

        with patch("tt_agent.editor_bridge.subprocess.run", return_value=completed) as run:
            document = get_active_document("wps")

        self.assertTrue(document.read_only)
        self.assertEqual(
            "Kwps.Application;Wps.Application",
            run.call_args.kwargs["env"]["TT_AGENT_EDITOR_PROGIDS"],
        )

    def test_rejects_unsaved_changes(self) -> None:
        document = ActiveDocument(
            editor="word",
            editor_label="Microsoft Word",
            progid="Word.Application",
            path=str(self.paper),
            name=self.paper.name,
            read_only=False,
            saved=False,
        )

        with self.assertRaisesRegex(RuntimeError, "未保存修改"):
            _validate_active_document(document)

    def test_rejects_non_docx_active_document(self) -> None:
        legacy = self.work / "paper.doc"
        legacy.write_bytes(b"legacy")
        document = ActiveDocument(
            editor="word",
            editor_label="Microsoft Word",
            progid="Word.Application",
            path=str(legacy),
            name=legacy.name,
            read_only=False,
            saved=True,
        )

        with self.assertRaisesRegex(RuntimeError, "另存为 .docx"):
            _validate_active_document(document)

    def test_reports_missing_editor_instance(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="没有检测到正在运行的编辑器实例\n"
        )

        with patch("tt_agent.editor_bridge.subprocess.run", return_value=completed):
            with self.assertRaisesRegex(RuntimeError, "无法读取 WPS Writer"):
                get_active_document("wps")

    def test_opens_result_with_allowlisted_editor_executable(self) -> None:
        executable = self.work / "wps.exe"
        executable.write_bytes(b"exe")
        with (
            patch(
                "tt_agent.editor_bridge._find_editor_executable",
                return_value=executable,
            ),
            patch("tt_agent.editor_bridge.subprocess.Popen") as popen,
        ):
            opened = open_document_in_editor(self.paper, "wps")

        self.assertEqual(self.paper.resolve(), opened)
        command = popen.call_args.args[0]
        self.assertEqual([str(executable), str(self.paper.resolve())], command)
        self.assertNotIn("shell", popen.call_args.kwargs)

    def test_open_rejects_missing_or_non_docx_file(self) -> None:
        with self.assertRaises(FileNotFoundError):
            open_document_in_editor(self.work / "missing.docx", "word")
        text = self.work / "paper.txt"
        text.write_text("not docx", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "只接受 .docx"):
            open_document_in_editor(text, "word")

    def test_parses_quoted_and_unquoted_registered_servers(self) -> None:
        self.assertEqual(
            Path(r"C:\Program Files\Microsoft Office\WINWORD.EXE"),
            _server_executable(
                r"C:\Program Files\Microsoft Office\WINWORD.EXE /Automation"
            ),
        )
        self.assertEqual(
            Path(r"C:\Users\test\WPS Office\wps.exe"),
            _server_executable(
                r'"C:\Users\test\WPS Office\wps.exe" /wps /Automation'
            ),
        )


if __name__ == "__main__":
    unittest.main()
