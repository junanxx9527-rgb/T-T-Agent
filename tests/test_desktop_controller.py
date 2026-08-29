from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.shared import Cm

from tt_agent.desktop_controller import DesktopController
from tt_agent.editor_bridge import ActiveDocument
from tt_agent.cli import build_parser
from tt_agent.pdf_export import PdfExportAttempt, PdfExportError, PdfExportResult
from tt_agent.memory import LocalRuleMemory
from tt_agent.rules import load_rule_pack


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "examples" / "rules" / "basic-thesis.json"


class DesktopControllerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.paper = self.work / "paper.docx"
        self.project = self.work / "desktop-project"
        self.memory = self.work / "memory"
        document = Document()
        section = document.sections[0]
        section.page_width = Cm(18)
        document.add_paragraph("这是一段  需要格式化的正文。", style="Normal")
        document.save(self.paper)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_full_desktop_controller_workflow(self) -> None:
        controller = DesktopController()
        session = controller.create_project(
            self.paper,
            self.project,
            source_kind="rules",
            source_path=RULES,
            memory_dir=self.memory,
        )

        snapshot = controller.snapshot(session)
        self.assertEqual("等待确认", snapshot.state_label)
        self.assertGreater(snapshot.initial_issue_count, 0)
        self.assertGreater(snapshot.pending_question_count, 0)
        self.assertTrue(Path(snapshot.template_preview).is_file())
        self.assertEqual(
            ("rules", str(RULES.resolve())),
            controller.source_descriptor(session),
        )

        for question in session.pending_questions:
            session = controller.answer_question(
                self.project,
                question.id,
                allowed=question.id != "apply-character-changes",
            )
        self.assertEqual("ready", session.state)

        completed = controller.run_project(self.project)
        self.assertEqual("completed_with_pending_items", completed.state)
        self.assertTrue(Path(completed.final_document).is_file())
        loaded = controller.load_project(self.project)
        self.assertEqual(completed.id, loaded.id)

    def test_rejects_existing_agent_project(self) -> None:
        controller = DesktopController()
        controller.create_project(
            self.paper,
            self.project,
            source_kind="rules",
            source_path=RULES,
            memory_dir=self.memory,
        )
        with self.assertRaisesRegex(FileExistsError, "打开已有项目"):
            controller.create_project(
                self.paper,
                self.project,
                source_kind="rules",
                source_path=RULES,
                memory_dir=self.memory,
            )

    def test_rejects_nonempty_new_project_directory(self) -> None:
        self.project.mkdir()
        existing = self.project / "important.txt"
        existing.write_text("do not overwrite", encoding="utf-8")

        with self.assertRaisesRegex(FileExistsError, "必须为空"):
            DesktopController().create_project(
                self.paper,
                self.project,
                source_kind="rules",
                source_path=RULES,
                memory_dir=self.memory,
            )

        self.assertEqual("do not overwrite", existing.read_text(encoding="utf-8"))
        self.assertFalse((self.project / "session.json").exists())

    def test_reference_project_accepts_written_requirements_overlay(self) -> None:
        reference = self.work / "template.docx"
        requirements = self.work / "requirements.txt"
        template = Document()
        template.sections[0].top_margin = Cm(3.0)
        template.add_paragraph("1 正文")
        template.save(reference)
        requirements.write_text("上边距为2.5cm。", encoding="utf-8")

        controller = DesktopController()
        session = controller.create_project(
            self.paper,
            self.project,
            source_kind="reference",
            source_path=reference,
            requirements_path=requirements,
            memory_dir=self.memory,
        )

        self.assertEqual(("reference", str(reference.resolve())), controller.source_descriptor(session))
        self.assertTrue(Path(session.compilation_report).is_file())
        self.assertTrue(
            any(
                question.kind == "choice" and question.field == "top_margin_cm"
                for question in session.questions
            )
        )

    def test_invalid_rules_do_not_leave_a_half_project(self) -> None:
        self.project.mkdir()
        invalid_rules = self.work / "invalid-rules.json"
        invalid_rules.write_text("not-json", encoding="utf-8")

        with self.assertRaises(ValueError):
            DesktopController().create_project(
                self.paper,
                self.project,
                source_kind="rules",
                source_path=invalid_rules,
                memory_dir=self.memory,
            )

        self.assertEqual([], list(self.project.iterdir()))

    def test_retries_pdf_export_from_completed_project(self) -> None:
        controller = DesktopController()
        session = controller.create_project(
            self.paper,
            self.project,
            source_kind="rules",
            source_path=RULES,
            memory_dir=self.memory,
        )
        for question in session.pending_questions:
            session = controller.answer_question(self.project, question.id, allowed=True)
        completed = controller.run_project(self.project)

        def fake_export(_source, output, *, provider):
            path = Path(output)
            path.write_bytes(b"%PDF-1.7 test")
            attempt = PdfExportAttempt("wps", "Kwps.Application", True)
            return PdfExportResult(
                path=path,
                provider="wps",
                provider_label="WPS Writer",
                progid="Kwps.Application",
                page_count=1,
                size_bytes=path.stat().st_size,
                source_sha256="a" * 64,
                output_sha256="b" * 64,
                attempts=(attempt,),
            )

        with patch("tt_agent.agent.export_pdf", side_effect=fake_export):
            retried = controller.retry_pdf_export(self.project, provider="wps")

        self.assertTrue(Path(retried.final_pdf).is_file())
        self.assertTrue(retried.export_pdf)
        self.assertEqual("wps", retried.pdf_provider)
        self.assertEqual("wps", retried.pdf_provider_used)
        self.assertTrue(Path(retried.pdf_export_report).is_file())
        self.assertEqual("pdf_export_retried", retried.events[-1].action)

    def test_completed_project_records_requested_and_actual_pdf_provider(self) -> None:
        controller = DesktopController()
        session = controller.create_project(
            self.paper,
            self.project,
            source_kind="rules",
            source_path=RULES,
            export_pdf=True,
            pdf_provider="wps",
            memory_dir=self.memory,
        )
        for question in session.pending_questions:
            session = controller.answer_question(self.project, question.id, allowed=True)

        def fake_export(_source, output, *, provider):
            path = Path(output)
            path.write_bytes(b"%PDF-1.7 test")
            attempt = PdfExportAttempt("wps", "Kwps.Application", True)
            return PdfExportResult(
                path=path,
                provider="wps",
                provider_label="WPS Writer",
                progid="Kwps.Application",
                page_count=1,
                size_bytes=path.stat().st_size,
                source_sha256="a" * 64,
                output_sha256="b" * 64,
                attempts=(attempt,),
            )

        with patch("tt_agent.agent.export_pdf", side_effect=fake_export):
            completed = controller.run_project(self.project)

        self.assertEqual("wps", completed.pdf_provider)
        self.assertEqual("wps", completed.pdf_provider_used)
        self.assertTrue(Path(completed.final_pdf).is_file())
        export_report = json.loads(
            Path(completed.pdf_export_report).read_text(encoding="utf-8")
        )
        self.assertEqual("succeeded", export_report["status"])
        self.assertEqual("wps", export_report["result"]["provider"])
        self.assertTrue(any(event.action == "pdf_exported" for event in completed.events))

    def test_failed_pdf_retry_is_persisted_in_the_same_session(self) -> None:
        controller = DesktopController()
        session = controller.create_project(
            self.paper,
            self.project,
            source_kind="rules",
            source_path=RULES,
            memory_dir=self.memory,
        )
        for question in session.pending_questions:
            session = controller.answer_question(self.project, question.id, allowed=True)
        controller.run_project(self.project)
        failure = PdfExportError(
            "No local PDF provider succeeded",
            [
                PdfExportAttempt(
                    "wps",
                    "Kwps.Application",
                    False,
                    "WPS unavailable",
                )
            ],
        )

        with patch("tt_agent.agent.export_pdf", side_effect=failure):
            with self.assertRaises(PdfExportError):
                controller.retry_pdf_export(self.project, provider="wps")

        reloaded = controller.load_project(self.project)
        self.assertEqual("completed_with_warnings", reloaded.state)
        self.assertIsNone(reloaded.final_pdf)
        self.assertEqual("pdf_export_retry_failed", reloaded.events[-1].action)
        failed_report = json.loads(
            Path(reloaded.pdf_export_report).read_text(encoding="utf-8")
        )
        self.assertEqual("failed", failed_report["status"])
        self.assertEqual("wps", failed_report["requested_provider"])
        self.assertEqual(1, len(failed_report["attempts"]))

    def test_validates_source_kind_and_extension(self) -> None:
        controller = DesktopController()
        with self.assertRaisesRegex(ValueError, "不支持的规范来源"):
            controller.create_project(
                self.paper,
                self.project,
                source_kind="unknown",
                source_path=RULES,
            )
        with self.assertRaisesRegex(ValueError, "格式不支持"):
            controller.create_project(
                self.paper,
                self.project,
                source_kind="requirements",
                source_path=RULES,
            )

    def test_starts_from_hash_verified_private_memory_selector(self) -> None:
        memory = LocalRuleMemory(self.memory)
        memory.remember(load_rule_pack(RULES))
        selector = memory.list()[0].key

        session = DesktopController().create_project(
            self.paper,
            self.project,
            source_kind="memory",
            source_path=selector,
            memory_dir=self.memory,
        )

        self.assertEqual(
            ("memory", selector), DesktopController.source_descriptor(session)
        )
        self.assertTrue(Path(session.rule_pack_path).is_file())

    def test_cli_exposes_session_aware_pdf_retry(self) -> None:
        args = build_parser().parse_args(
            [
                "agent",
                "retry-pdf",
                "--project",
                str(self.project),
                "--provider",
                "wps",
            ]
        )

        self.assertEqual("retry-pdf", args.agent_command)
        self.assertEqual(self.project, args.project)
        self.assertEqual("wps", args.provider)

    def test_cli_exposes_interactive_stage_review_commands(self) -> None:
        parser = build_parser()
        next_stage = parser.parse_args(
            ["agent", "next-stage", "--project", str(self.project)]
        )
        review = parser.parse_args(
            [
                "agent",
                "review-stage",
                "--project",
                str(self.project),
                "--reject",
                "--note",
                "公式位置需要核对",
            ]
        )

        self.assertEqual("next-stage", next_stage.agent_command)
        self.assertTrue(review.reject)
        self.assertFalse(review.accept)
        self.assertEqual("公式位置需要核对", review.note)

    def test_cli_exposes_word_and_wps_active_document_bridge(self) -> None:
        for editor in ("word", "wps"):
            args = build_parser().parse_args(
                ["editor", "active", "--editor", editor]
            )

            self.assertEqual("editor", args.command)
            self.assertEqual("active", args.editor_command)
            self.assertEqual(editor, args.editor)

    def test_cli_exposes_explicit_editor_result_open(self) -> None:
        args = build_parser().parse_args(
            ["editor", "open", str(self.paper), "--editor", "wps"]
        )

        self.assertEqual("editor", args.command)
        self.assertEqual("open", args.editor_command)
        self.assertEqual("wps", args.editor)
        self.assertEqual(self.paper, args.document)

    def test_controller_returns_active_document_without_starting_agent(self) -> None:
        expected = ActiveDocument(
            editor="word",
            editor_label="Microsoft Word",
            progid="Word.Application",
            path=str(self.paper),
            name=self.paper.name,
            read_only=False,
            saved=True,
        )
        with patch(
            "tt_agent.desktop_controller.get_active_document", return_value=expected
        ) as bridge:
            actual = DesktopController().active_document("word")

        self.assertEqual(expected, actual)
        bridge.assert_called_once_with("word")

    def test_controller_opens_result_in_selected_editor(self) -> None:
        with patch(
            "tt_agent.desktop_controller.open_document_in_editor",
            return_value=self.paper,
        ) as bridge:
            actual = DesktopController().open_document_in_editor(self.paper, "wps")

        self.assertEqual(self.paper, actual)
        bridge.assert_called_once_with(self.paper, "wps")


if __name__ == "__main__":
    unittest.main()
