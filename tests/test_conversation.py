from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from docx import Document

from tt_agent.workspace_service import WorkspaceService


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "examples" / "rules" / "basic-thesis.json"


class ConversationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.data = self.work / "data"
        self.service = WorkspaceService(self.data)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_home_chat_routes_task_intent_and_persists_locally(self) -> None:
        result = self.service.dispatch(
            "agent.chat_send", {"content": "帮我把论文格式改成期刊模板"}
        )

        messages = result["conversation"]["messages"]
        self.assertEqual(["user", "assistant"], [item["role"] for item in messages])
        self.assertEqual(
            {"type": "start_task", "kind": "format"},
            messages[-1]["action"],
        )
        self.assertFalse(result["conversation"]["network_used"])

        restarted = WorkspaceService(self.data)
        restored = restarted.dispatch("agent.chat_history")
        self.assertEqual(messages, restored["messages"])

    def test_home_chat_prefers_research_when_format_is_the_search_topic(self) -> None:
        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "请帮我检索论文格式规范相关文献"},
        )
        self.assertEqual(
            {"type": "start_task", "kind": "research"},
            result["conversation"]["messages"][-1]["action"],
        )

    def test_informational_format_question_is_not_misclassified_as_task(self) -> None:
        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "论文格式有哪些常见问题？"},
        )
        self.assertEqual(
            {"type": "configure_model"},
            result["conversation"]["messages"][-1]["action"],
        )

    def test_home_chat_routes_language_action(self) -> None:
        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "帮我检查这篇论文里的病句"},
        )
        self.assertEqual(
            {"type": "start_task", "kind": "language"},
            result["conversation"]["messages"][-1]["action"],
        )

    def test_attachment_paths_are_validated_without_reading_or_uploading(self) -> None:
        attachment = self.work / "paper.docx"
        attachment.write_bytes(b"local-test")
        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "这是论文", "attachments": [str(attachment)]},
        )
        self.assertEqual(
            [str(attachment.resolve())],
            result["conversation"]["messages"][0]["attachments"],
        )
        self.assertEqual(
            {"type": "choose_task", "kinds": ["format", "language"]},
            result["conversation"]["messages"][-1]["action"],
        )

    def test_vague_format_request_uses_attachment_types_without_model(self) -> None:
        paper = self.work / "paper.docx"
        requirement = self.work / "requirements.txt"
        paper.write_bytes(b"local-paper")
        requirement.write_text("local requirements", encoding="utf-8")

        result = self.service.dispatch(
            "agent.chat_send",
            {
                "content": "请按这个要求帮我处理一下",
                "attachments": [str(paper), str(requirement)],
            },
        )

        self.assertEqual(
            {"type": "start_task", "kind": "format"},
            result["conversation"]["messages"][-1]["action"],
        )
        self.assertFalse(result["conversation"]["network_used"])

    def test_local_task_clarification_can_be_answered_in_next_message(self) -> None:
        paper = self.work / "paper.docx"
        paper.write_bytes(b"local-paper")
        first = self.service.dispatch(
            "agent.chat_send",
            {"content": "帮我处理一下", "attachments": [str(paper)]},
        )
        self.assertEqual(
            {"type": "choose_task", "kinds": ["format", "language"]},
            first["conversation"]["messages"][-1]["action"],
        )

        second = self.service.dispatch(
            "agent.chat_send",
            {"content": "格式处理"},
        )
        self.assertEqual(
            {"type": "start_task", "kind": "format"},
            second["conversation"]["messages"][-1]["action"],
        )
        self.assertFalse(second["conversation"]["network_used"])

    def test_ris_attachment_can_start_research_from_vague_request(self) -> None:
        source = self.work / "results.ris"
        source.write_text("TY  - JOUR\nER  -\n", encoding="utf-8")
        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "请帮我导入并处理", "attachments": [str(source)]},
        )
        self.assertEqual(
            {"type": "start_task", "kind": "research"},
            result["conversation"]["messages"][-1]["action"],
        )

    def test_format_confirmation_can_be_answered_in_natural_language(self) -> None:
        paper = self.work / "format-paper.docx"
        document = Document()
        document.add_paragraph("需要格式检查的正文。")
        document.save(paper)
        project = self.work / "format-confirmation"
        created = self.service.dispatch(
            "format.create",
            {
                "document": str(paper),
                "project_dir": str(project),
                "source_kind": "rules",
                "source_path": str(RULES),
                "export_pdf": False,
            },
        )
        self.assertEqual("confirm-rule-pack", created["session"]["questions"][0]["id"])

        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "允许", "project_dir": str(project)},
        )

        answered = result["workspace"]["session"]["questions"][0]
        self.assertEqual("yes", answered["answer"])
        self.assertIn("已记录“允许”", result["conversation"]["messages"][-1]["content"])
        self.assertFalse(result["conversation"]["network_used"])

    def test_format_choice_answer_uses_unique_option_label(self) -> None:
        paper = self.work / "choice-paper.docx"
        Document().save(paper)
        requirements = self.work / "choice-requirements.txt"
        requirements.write_text("图题位于图下。\n图题位于图上。", encoding="utf-8")
        project = self.work / "format-choice"
        self.service.dispatch(
            "format.create",
            {
                "document": str(paper),
                "project_dir": str(project),
                "source_kind": "requirements",
                "source_path": str(requirements),
                "export_pdf": False,
            },
        )

        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "我选择对象上方", "project_dir": str(project)},
        )

        question = next(
            item
            for item in result["workspace"]["session"]["questions"]
            if item["id"] == "resolve-structure:figure_caption-position"
        )
        self.assertEqual("above", question["answer"])

    def test_format_number_answer_is_validated_and_ambiguous_values_are_not_guessed(self) -> None:
        paper = self.work / "number-paper.docx"
        document = Document()
        document.add_table(rows=2, cols=2)
        document.save(paper)
        requirements = self.work / "number-requirements.txt"
        requirements.write_text("所有表格采用三线表。", encoding="utf-8")
        project = self.work / "format-number"
        self.service.dispatch(
            "format.create",
            {
                "document": str(paper),
                "project_dir": str(project),
                "source_kind": "requirements",
                "source_path": str(requirements),
                "export_pdf": False,
            },
        )

        ambiguous = self.service.dispatch(
            "agent.chat_send",
            {"content": "可能是 1 行，也可能是 2 行", "project_dir": str(project)},
        )
        first = ambiguous["workspace"]["session"]["questions"][0]
        self.assertIsNone(first["answer"])
        self.assertIn("不能唯一确定", ambiguous["conversation"]["messages"][-1]["content"])

        answered = self.service.dispatch(
            "agent.chat_send",
            {"content": "表头是 1 行", "project_dir": str(project)},
        )
        first = answered["workspace"]["session"]["questions"][0]
        self.assertEqual(1, first["answer"])
        self.assertIn("下一项", answered["conversation"]["messages"][-1]["content"])

    def test_format_stage_acceptance_and_rejection_use_explicit_natural_phrases(self) -> None:
        paper = self.work / "stage-paper.docx"
        document = Document()
        document.add_paragraph("需要格式修复的正文。")
        document.save(paper)
        project = self.work / "format-stage"
        created = self.service.dispatch(
            "format.create",
            {
                "document": str(paper),
                "project_dir": str(project),
                "source_kind": "rules",
                "source_path": str(RULES),
                "export_pdf": False,
            },
        )
        for question in created["session"]["questions"]:
            self.service.dispatch(
                "format.answer",
                {
                    "project_dir": str(project),
                    "question_id": question["id"],
                    "value": True,
                },
            )

        staged = self.service.dispatch(
            "agent.chat_send",
            {"content": "开始下一阶段", "project_dir": str(project)},
        )
        self.assertEqual("stage_review", staged["workspace"]["session"]["state"])

        rejected = self.service.dispatch(
            "agent.chat_send",
            {"content": "退回这个阶段，字体仍然不对", "project_dir": str(project)},
        )
        rejected_stage = next(
            item
            for item in rejected["workspace"]["session"]["stages"]
            if item["review_note"] is not None
        )
        self.assertEqual("字体仍然不对", rejected_stage["review_note"])

        restaged = self.service.dispatch(
            "agent.chat_send",
            {"content": "继续处理下一阶段", "project_dir": str(project)},
        )
        self.assertEqual("stage_review", restaged["workspace"]["session"]["state"])

        accepted = self.service.dispatch(
            "agent.chat_send",
            {"content": "这个阶段没问题", "project_dir": str(project)},
        )
        self.assertNotEqual("stage_review", accepted["workspace"]["session"]["state"])

    def test_ambiguous_continue_never_approves_research_query(self) -> None:
        project = self.work / "research"
        created = self.service.dispatch(
            "research.create",
            {
                "idea": "量子纠错",
                "project_dir": str(project),
                "providers": ["crossref"],
            },
        )
        self.assertEqual("pending_approval", created["session"]["state"])

        ambiguous = self.service.dispatch(
            "agent.chat_send",
            {"content": "继续", "project_dir": str(project)},
        )
        self.assertEqual(
            "pending_approval", ambiguous["workspace"]["session"]["state"]
        )

        approved = self.service.dispatch(
            "agent.chat_send",
            {"content": "批准本次查询", "project_dir": str(project)},
        )
        self.assertEqual("approved", approved["workspace"]["session"]["state"])

    def test_research_natural_phrases_preserve_approve_then_execute_boundary(self) -> None:
        project = self.work / "research-natural"
        self.service.dispatch(
            "research.create",
            {
                "idea": "量子纠错",
                "project_dir": str(project),
                "providers": ["crossref"],
            },
        )
        approved = self.service.dispatch(
            "agent.chat_send",
            {"content": "我批准本次查询", "project_dir": str(project)},
        )
        self.assertEqual("approved", approved["workspace"]["session"]["state"])

        with patch.object(
            self.service,
            "run_research_query",
            return_value=approved["workspace"],
        ) as execute:
            result = self.service.dispatch(
                "agent.chat_send",
                {"content": "开始执行已批准检索", "project_dir": str(project)},
            )
        execute.assert_called_once_with(str(project.resolve()))
        self.assertIn("已执行获批", result["conversation"]["messages"][-1]["content"])

    def test_research_chat_imports_ris_and_reading_attachments_locally(self) -> None:
        project = self.work / "research-attachments"
        self.service.dispatch(
            "research.create",
            {
                "idea": "量子纠错",
                "project_dir": str(project),
                "providers": ["crossref"],
            },
        )
        ris = self.work / "results.ris"
        ris.write_text(
            "TY  - JOUR\n"
            "TI  - 对话导入测试论文\n"
            "AU  - 测试作者\n"
            "PY  - 2026\n"
            "ER  -\n",
            encoding="utf-8",
        )
        imported_ris = self.service.dispatch(
            "agent.chat_send",
            {
                "content": "导入这些 RIS",
                "project_dir": str(project),
                "attachments": [str(ris)],
            },
        )
        self.assertEqual(1, imported_ris["workspace"]["session"]["result_count"])
        self.assertFalse(imported_ris["conversation"]["network_used"])

        paper = self.work / "reading.docx"
        document = Document()
        document.add_paragraph("量子纠错的本地全文证据。")
        document.save(paper)
        imported_reading = self.service.dispatch(
            "agent.chat_send",
            {
                "content": "把这个文档加入本地全文库",
                "project_dir": str(project),
                "attachments": [str(paper)],
            },
        )
        self.assertEqual(1, len(imported_reading["workspace"]["documents"]))
        self.assertFalse(imported_reading["conversation"]["network_used"])
        self.assertIn(
            "没有把附件发送给模型",
            imported_reading["conversation"]["messages"][-1]["content"],
        )

    def test_research_chat_imports_epub_locally_from_the_real_attachment_entry(self) -> None:
        project = self.work / "research-epub-attachment"
        self.service.dispatch(
            "research.create",
            {
                "idea": "学术研究方法",
                "project_dir": str(project),
                "providers": ["crossref"],
            },
        )
        epub = self.work / "methods.epub"
        _create_epub(epub)

        imported = self.service.dispatch(
            "agent.chat_send",
            {
                "content": "把这本 EPUB 加入本地全文库",
                "project_dir": str(project),
                "attachments": [str(epub)],
            },
        )

        self.assertEqual(1, len(imported["workspace"]["documents"]))
        self.assertEqual("epub", imported["workspace"]["documents"][0]["kind"])
        self.assertFalse(imported["conversation"]["network_used"])
        self.assertIn("没有把附件发送给模型", imported["conversation"]["messages"][-1]["content"])

    def test_research_attachment_without_import_command_stays_local_and_unread(self) -> None:
        project = self.work / "research-attachment-guidance"
        self.service.dispatch(
            "research.create",
            {
                "idea": "量子纠错",
                "project_dir": str(project),
                "providers": ["crossref"],
            },
        )
        paper = self.work / "not-imported.docx"
        Document().save(paper)

        result = self.service.dispatch(
            "agent.chat_send",
            {
                "content": "这是一些材料",
                "project_dir": str(project),
                "attachments": [str(paper)],
            },
        )
        self.assertEqual([], result["workspace"]["documents"])
        self.assertFalse(result["conversation"]["network_used"])
        self.assertIsNone(result["conversation"]["messages"][-1]["action"])
        self.assertIn("尚未导入", result["conversation"]["messages"][-1]["content"])

    def test_research_mixed_unsupported_attachments_are_rejected_atomically(self) -> None:
        project = self.work / "research-mixed-attachments"
        self.service.dispatch(
            "research.create",
            {
                "idea": "量子纠错",
                "project_dir": str(project),
                "providers": ["crossref"],
            },
        )
        ris = self.work / "mixed.ris"
        ris.write_text("TY  - JOUR\nTI  - 不应导入\nER  -\n", encoding="utf-8")
        text_file = self.work / "notes.txt"
        text_file.write_text("unsupported research attachment", encoding="utf-8")

        result = self.service.dispatch(
            "agent.chat_send",
            {
                "content": "导入这些材料",
                "project_dir": str(project),
                "attachments": [str(ris), str(text_file)],
            },
        )
        self.assertEqual(0, result["workspace"]["session"]["result_count"])
        self.assertEqual([], result["workspace"]["documents"])
        self.assertIn(
            "本次没有导入任何文件",
            result["conversation"]["messages"][-1]["content"],
        )

    def test_language_candidates_can_be_decided_and_applied_by_chat(self) -> None:
        paper = self.work / "language-paper.docx"
        document = Document()
        document.add_paragraph("本实验因该继续开展。")
        document.save(paper)
        project = self.work / "language-natural"
        created = self.service.dispatch(
            "language.create",
            {"document": str(paper), "project_dir": str(project)},
        )
        self.assertEqual(1, len(created["session"]["candidates"]))

        decided = self.service.dispatch(
            "agent.chat_send",
            {"content": "接受当前项：修正错字", "project_dir": str(project)},
        )
        self.assertEqual("accepted", decided["workspace"]["session"]["candidates"][0]["decision"])
        self.assertEqual("修正错字", decided["workspace"]["session"]["candidates"][0]["decision_note"])

        completed = self.service.dispatch(
            "agent.chat_send",
            {"content": "应用已接受修改", "project_dir": str(project)},
        )
        self.assertEqual("completed", completed["workspace"]["session"]["state"])
        self.assertTrue(Path(completed["workspace"]["session"]["output_document"]).is_file())
        self.assertEqual("本实验因该继续开展。", Document(paper).paragraphs[0].text)

    def test_cross_run_language_candidate_is_not_auto_accepted_by_chat(self) -> None:
        paper = self.work / "language-cross-run.docx"
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run("需要再接")
        paragraph.add_run("再励完成。")
        document.save(paper)
        project = self.work / "language-cross-run"
        self.service.dispatch(
            "language.create",
            {"document": str(paper), "project_dir": str(project)},
        )

        result = self.service.dispatch(
            "agent.chat_send",
            {"content": "接受当前项", "project_dir": str(project)},
        )
        self.assertIsNone(result["workspace"]["session"]["candidates"][0]["decision"])
        self.assertIn("不能安全自动写入", result["conversation"]["messages"][-1]["content"])

    def test_unsupported_attachment_is_rejected(self) -> None:
        executable = self.work / "unsafe.exe"
        executable.write_bytes(b"no")
        with self.assertRaisesRegex(ValueError, "Unsupported conversation attachment"):
            self.service.dispatch(
                "agent.chat_send",
                {"content": "附件", "attachments": [str(executable)]},
            )

def _create_epub(path: Path) -> None:
    container = """<?xml version="1.0" encoding="UTF-8"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    package = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <manifest><item id="chapter" href="chapter.xhtml" media-type="application/xhtml+xml"/></manifest>
  <spine><itemref idref="chapter"/></spine>
</package>"""
    chapter = """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<h1>研究方法</h1><p>研究问题、证据与设计需要相互匹配。</p></body></html>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", package)
        archive.writestr("OEBPS/chapter.xhtml", chapter)


if __name__ == "__main__":
    unittest.main()
