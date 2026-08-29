from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from tt_agent.agent import AcademicFormatAgent
from tt_agent.docx_utils import document_text
from tt_agent.models import (
    FigureRule,
    FigureSelector,
    FormatRulePack,
    SectionRule,
    SectionSelector,
    StructuralRule,
    TableRule,
)
from tt_agent.rules import save_rule_pack
from tt_agent.template_preview import _sample_png


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "examples" / "rules" / "basic-thesis.json"


class AgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "paper.docx"
        self.project = self.work / "agent-project"
        self.memory = self.work / "memory"
        self._create_broken_document(self.source)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_agent_pauses_for_answers_then_runs_staged_plan(self) -> None:
        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            rules_path=RULES,
            memory_dir=self.memory,
        )

        self.assertEqual("awaiting_input", session.state)
        self.assertTrue(Path(session.template_preview).exists())
        self.assertEqual(
            {"confirm-rule-pack", "apply-formatting", "apply-character-changes"},
            {question.id for question in session.pending_questions},
        )
        with self.assertRaises(RuntimeError):
            agent.run(self.project)

        agent.answer(self.project, "confirm-rule-pack", "yes")
        agent.answer(self.project, "apply-formatting", "yes")
        agent.answer(self.project, "apply-character-changes", "no")
        completed = agent.run(self.project)

        self.assertEqual("completed_with_pending_items", completed.state)
        self.assertTrue(Path(completed.final_document).exists())
        self.assertTrue(Path(completed.final_report).exists())
        self.assertEqual("skipped", next(s for s in completed.stages if s.category == "character").status)
        self.assertTrue(
            all(
                stage.status == "completed"
                for stage in completed.stages
                if stage.category != "character"
            )
        )
        completed_stages = [
            stage for stage in completed.stages if stage.status == "completed"
        ]
        self.assertTrue(completed_stages)
        for stage in completed_stages:
            self.assertTrue(Path(stage.audit_report).is_file())
            stage_audit = json.loads(
                Path(stage.audit_report).read_text(encoding="utf-8")
            )
            self.assertEqual("batch", stage_audit["stage"]["mode"])
            self.assertTrue(stage_audit["checks"]["input_file_unchanged"])
            self.assertTrue(stage_audit["checks"]["output_exists"])
        final_audit = json.loads(Path(completed.final_report).read_text(encoding="utf-8"))
        self.assertEqual(2, final_audit["summary"]["issue_count"])
        self.assertEqual(document_text(Document(self.source)), document_text(Document(completed.final_document)))
        self.assertTrue((self.memory / "basic-thesis" / "1.0.0.json").exists())
        event_count = len(completed.events)
        resumed = agent.run(self.project)
        self.assertEqual(event_count, len(resumed.events))

    def test_agent_can_apply_explicit_character_changes(self) -> None:
        agent = AcademicFormatAgent()
        agent.start(
            self.source,
            self.project,
            rules_path=RULES,
            memory_dir=self.memory,
        )
        for question_id in (
            "confirm-rule-pack",
            "apply-formatting",
            "apply-character-changes",
        ):
            agent.answer(self.project, question_id, "yes")

        completed = agent.run(self.project)

        final_audit = json.loads(Path(completed.final_report).read_text(encoding="utf-8"))
        self.assertEqual(0, final_audit["summary"]["issue_count"])
        self.assertIn(
            "这是一段 带有错误空格的正文，用于 Agent 测试。",
            document_text(Document(completed.final_document)),
        )
        self.assertEqual("completed", completed.state)

    def test_reference_run_writes_template_fidelity_gate(self) -> None:
        reference = self.work / "controlling-template.docx"
        template = Document()
        paragraph = template.add_paragraph("Template-shaped content", style="Normal")
        paragraph.runs[0].font.size = Pt(16)
        template.save(reference)
        paper = Document(reference)
        paper.paragraphs[0].runs[0].font.size = Pt(10)
        paper.save(self.source)

        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            reference_path=reference,
            memory_dir=self.memory,
        )
        for question in session.pending_questions:
            answer = "no" if question.id == "apply-character-changes" else "yes"
            agent.answer(self.project, question.id, answer)

        completed = agent.run(self.project)

        self.assertTrue(Path(completed.template_fidelity_report).is_file())
        fidelity = json.loads(
            Path(completed.template_fidelity_report).read_text(encoding="utf-8")
        )
        self.assertEqual("PASS", fidelity["status"])
        self.assertFalse(fidelity["checks"]["pixel_or_render_equivalence"])
        self.assertTrue(
            any(event.action == "template_fidelity_checked" for event in completed.events)
        )
        self.assertEqual("final_review", completed.state)
        self.assertEqual("pending", completed.final_review_status)
        acceptance = json.loads(
            Path(completed.final_acceptance_report).read_text(encoding="utf-8")
        )
        self.assertTrue(acceptance["visual_review_required"])
        self.assertFalse(acceptance["visual_review_completed"])
        self.assertEqual([], list(self.memory.glob("*.json")))

        accepted = agent.review_final_delivery(
            self.project,
            accepted=True,
            note="已在 Word 中检查封面和分页。",
        )
        self.assertEqual("completed", accepted.state)
        self.assertEqual("accepted", accepted.final_review_status)
        self.assertTrue(list(self.memory.glob("*.json")))
        acceptance = json.loads(
            Path(accepted.final_acceptance_report).read_text(encoding="utf-8")
        )
        self.assertTrue(acceptance["accepted"])
        self.assertEqual(
            hashlib.sha256(Path(accepted.final_document).read_bytes()).hexdigest(),
            acceptance["final_document_sha256"],
        )

    def test_reference_and_written_requirements_conflict_only_in_body_region(self) -> None:
        reference = self.work / "course-template.docx"
        requirements = self.work / "course-requirements.txt"
        template = Document()
        cover = template.add_paragraph("《人工智能市场调研》课程设计报告", style="Normal")
        cover.runs[0].font.size = Pt(18)
        boundary = template.add_paragraph()
        boundary.add_run().add_break(WD_BREAK.PAGE)
        body = template.add_paragraph("1 调研背景", style="Normal")
        body.runs[0].font.size = Pt(12)
        template.save(reference)
        requirements.write_text("正文使用四号。", encoding="utf-8")
        paper = Document(reference)
        paper.paragraphs[0].runs[0].font.size = Pt(9)
        paper.paragraphs[-1].runs[0].font.size = Pt(9)
        paper.save(self.source)

        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            reference_path=reference,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        conflicts = [
            question
            for question in session.questions
            if question.kind == "choice" and question.field == "font_size_pt"
        ]
        self.assertEqual(1, len(conflicts))
        self.assertIn("body", conflicts[0].scope)
        rules = json.loads(Path(session.rule_pack_path).read_text(encoding="utf-8"))
        cover_rule = next(
            item for item in rules["paragraphs"] if item["selector"]["region_names"] == ["cover"]
        )
        self.assertEqual(18.0, cover_rule["font_size_pt"])

        for question in session.pending_questions:
            if question.id == conflicts[0].id:
                answer = "14 磅（四号）"
            elif question.kind == "confirmation":
                answer = "yes"
            else:
                continue
            agent.answer(self.project, question.id, answer)
        completed = agent.run(self.project)

        repaired = Document(completed.final_document)
        self.assertAlmostEqual(18.0, repaired.paragraphs[0].runs[0].font.size.pt, places=1)
        self.assertAlmostEqual(14.0, repaired.paragraphs[-1].runs[0].font.size.pt, places=1)
        report = json.loads(Path(completed.compilation_report).read_text(encoding="utf-8"))
        self.assertEqual(1, report["summary"]["conflict_count"])

    def test_authorized_written_margin_override_is_not_template_blocker(self) -> None:
        reference = self.work / "margin-template.docx"
        requirements = self.work / "margin-requirements.txt"
        template = Document()
        template.sections[0].top_margin = Cm(3.0)
        template.add_paragraph("1 正文", style="Normal")
        template.save(reference)
        requirements.write_text("上边距为2.5cm。", encoding="utf-8")
        Document(reference).save(self.source)

        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            reference_path=reference,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        conflict = next(
            question
            for question in session.questions
            if question.kind == "choice" and question.field == "top_margin_cm"
        )
        answered: set[str] = set()
        while True:
            session = agent.load(self.project)
            pending = [item for item in session.pending_questions if item.id not in answered]
            if not pending:
                break
            for question in pending:
                if question.id == conflict.id:
                    agent.answer(self.project, question.id, "2.5 厘米")
                elif question.kind == "confirmation":
                    agent.answer(self.project, question.id, "yes")
                else:
                    self.fail(f"Unexpected unresolved question: {question.id}")
                answered.add(question.id)
        replanned = agent.load(self.project)
        self.assertIn("page", {stage.category for stage in replanned.stages})
        self.assertTrue(
            any(
                event.action == "plan_refreshed_after_rule_resolution"
                for event in replanned.events
            )
        )
        completed = agent.run(self.project)

        self.assertAlmostEqual(
            2.5,
            Document(completed.final_document).sections[0].top_margin.cm,
            places=1,
        )
        fidelity = json.loads(
            Path(completed.template_fidelity_report).read_text(encoding="utf-8")
        )
        self.assertEqual("PASS", fidelity["status"])
        self.assertEqual(1, fidelity["summary"]["authorized_difference_count"])

    def test_rejected_rule_pack_cancels_without_modifying_document(self) -> None:
        agent = AcademicFormatAgent()
        agent.start(
            self.source,
            self.project,
            rules_path=RULES,
            memory_dir=self.memory,
        )
        agent.answer(self.project, "confirm-rule-pack", "no")
        agent.answer(self.project, "apply-formatting", "yes")
        agent.answer(self.project, "apply-character-changes", "no")

        cancelled = agent.run(self.project)

        self.assertEqual("cancelled", cancelled.state)
        self.assertIsNone(cancelled.final_document)
        self.assertFalse((self.project / "stages").exists())

    def test_agent_pauses_after_each_interactive_stage_for_explicit_review(self) -> None:
        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            rules_path=RULES,
            memory_dir=self.memory,
        )
        for question in session.pending_questions:
            agent.answer(
                self.project,
                question.id,
                "no" if question.id == "apply-character-changes" else "yes",
            )

        source_bytes = self.source.read_bytes()
        first = agent.run_next_stage(self.project)
        self.assertEqual("stage_review", first.state)
        pending_review = next(
            stage for stage in first.stages if stage.status == "awaiting_review"
        )
        self.assertTrue(Path(pending_review.output_document).is_file())
        self.assertTrue(Path(pending_review.audit_report).is_file())
        self.assertEqual(first.current_document, pending_review.output_document)
        first_audit = json.loads(
            Path(pending_review.audit_report).read_text(encoding="utf-8")
        )
        self.assertEqual("interactive", first_audit["stage"]["mode"])
        self.assertEqual("must_preserve", first_audit["content_policy"]["mode"])
        self.assertTrue(first_audit["content_policy"]["text_preserved"])
        self.assertTrue(
            first_audit["content_policy"]["content_fingerprint_preserved"]
        )
        self.assertEqual(
            pending_review.issue_count,
            first_audit["summary"]["before_issue_count"],
        )
        with self.assertRaisesRegex(RuntimeError, "explicit review"):
            agent.run(self.project)
        with self.assertRaisesRegex(RuntimeError, "must be reviewed"):
            agent.run_next_stage(self.project)

        rejected = agent.review_stage(
            self.project,
            accepted=False,
            note="先检查本阶段",
        )
        self.assertEqual("needs_attention", rejected.state)
        rejected_stage = next(
            stage for stage in rejected.stages if stage.id == pending_review.id
        )
        self.assertEqual("pending", rejected_stage.status)
        self.assertEqual(pending_review.input_document, rejected.current_document)
        self.assertTrue(Path(pending_review.output_document).is_file())
        rejected_audit = json.loads(
            Path(pending_review.audit_report).read_text(encoding="utf-8")
        )
        self.assertEqual("rejected", rejected_audit["review"]["decision"])
        self.assertEqual("先检查本阶段", rejected_audit["review"]["note"])

        retried = agent.run_next_stage(self.project)
        self.assertEqual("stage_review", retried.state)
        retried_stage = next(
            stage for stage in retried.stages if stage.status == "awaiting_review"
        )
        self.assertEqual(2, retried_stage.attempt_count)
        self.assertNotEqual(
            pending_review.output_document,
            retried_stage.output_document,
        )
        self.assertNotEqual(pending_review.audit_report, retried_stage.audit_report)
        reviewed_document = Document(retried_stage.output_document)
        reviewed_document.core_properties.title = "用户已复核"
        reviewed_document.save(retried_stage.output_document)
        accepted = agent.review_stage(self.project, accepted=True)
        self.assertEqual("ready", accepted.state)
        accepted_stage = next(
            stage for stage in accepted.stages if stage.id == pending_review.id
        )
        self.assertNotEqual(
            accepted_stage.generated_sha256,
            accepted_stage.reviewed_sha256,
        )
        self.assertEqual(
            "completed",
            accepted_stage.status,
        )
        self.assertTrue(
            any(
                event.action == "stage_reviewed"
                and event.detail.get("accepted") is True
                and event.detail.get("user_modified") is True
                for event in accepted.events
            )
        )
        accepted_audit = json.loads(
            Path(accepted_stage.audit_report).read_text(encoding="utf-8")
        )
        self.assertEqual("accepted", accepted_audit["review"]["decision"])
        self.assertTrue(accepted_audit["review"]["user_modified"])

        session = accepted
        while not session.state.startswith("completed"):
            session = agent.run_next_stage(self.project)
            if session.state == "stage_review":
                review = agent.summary(session)["stage_review"]
                self.assertTrue(Path(review["output_document"]).is_file())
                session = agent.review_stage(self.project, accepted=True)

        self.assertEqual("completed_with_pending_items", session.state)
        self.assertTrue(Path(session.final_document).is_file())
        self.assertEqual(source_bytes, self.source.read_bytes())
        self.assertFalse(
            any(stage.status == "awaiting_review" for stage in session.stages)
        )
        self.assertTrue(
            any(
                event.action == "stage_reviewed"
                and event.detail.get("accepted") is False
                for event in session.events
            )
        )

    def test_agent_revalidates_a_modified_stage_before_accepting_it(self) -> None:
        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            rules_path=RULES,
            memory_dir=self.memory,
        )
        for question in session.pending_questions:
            agent.answer(
                self.project,
                question.id,
                "no" if question.id == "apply-character-changes" else "yes",
            )

        review = agent.run_next_stage(self.project)
        stage = next(item for item in review.stages if item.status == "awaiting_review")
        self.assertEqual("page", stage.category)
        modified = Document(stage.output_document)
        modified.sections[0].page_width = Cm(10)
        modified.save(stage.output_document)

        rejected = agent.review_stage(
            self.project,
            accepted=True,
            note="人工修改后尝试接受",
        )

        rejected_stage = next(item for item in rejected.stages if item.id == stage.id)
        self.assertEqual("needs_attention", rejected.state)
        self.assertEqual("pending", rejected_stage.status)
        self.assertEqual(stage.input_document, rejected.current_document)
        self.assertGreater(rejected_stage.remaining_issue_count, 0)
        self.assertTrue(Path(stage.output_document).is_file())
        failed_audit = json.loads(
            Path(rejected_stage.audit_report).read_text(encoding="utf-8")
        )
        self.assertEqual(
            "validation_failed",
            failed_audit["review"]["decision"],
        )
        self.assertGreater(
            failed_audit["review"]["blocking_remaining_count"],
            0,
        )
        self.assertTrue(
            any(
                event.action == "stage_review_validation_failed"
                and event.detail.get("user_modified") is True
                for event in rejected.events
            )
        )

    def test_agent_starts_from_text_requirements_with_compilation_report(self) -> None:
        requirements = self.work / "requirements.txt"
        requirements.write_text(
            "A4纸。正文：中文宋体，英文 Times New Roman，小四，1.5倍行距，"
            "首行缩进2字符，两端对齐。",
            encoding="utf-8",
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )

        self.assertEqual("awaiting_input", session.state)
        self.assertTrue(Path(session.compilation_report).exists())
        self.assertIn("confirm-rule-pack", {question.id for question in session.questions})
        compiled = json.loads(Path(session.compilation_report).read_text(encoding="utf-8"))
        self.assertGreater(compiled["summary"]["evidence_count"], 0)

    def test_agent_resolves_compiler_conflict_and_generates_preview(self) -> None:
        requirements = self.work / "conflicting.txt"
        requirements.write_text(
            "正文使用小四。\n正文另有要求使用四号。", encoding="utf-8"
        )
        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        question_ids = {question.id for question in session.pending_questions}
        self.assertIn("resolve-body-font_size_pt", question_ids)
        self.assertNotIn("accept-unresolved", question_ids)
        self.assertIn("accept-compiler-warnings", question_ids)
        conflict = next(
            question
            for question in session.questions
            if question.id == "resolve-body-font_size_pt"
        )
        self.assertEqual("choice", conflict.kind)
        self.assertEqual(
            ["12 磅（小四）", "14 磅（四号）"],
            [option["label"] for option in conflict.options],
        )
        self.assertIsNone(session.template_preview)

        resolved = agent.answer(
            self.project,
            "resolve-body-font_size_pt",
            "12 磅（小四）",
        )

        rules = json.loads(Path(resolved.rule_pack_path).read_text(encoding="utf-8"))
        body = next(item for item in rules["paragraphs"] if item["id"] == "body")
        self.assertEqual(12.0, body["font_size_pt"])
        self.assertEqual(0, rules["source"]["conflict_count"])
        self.assertTrue(Path(resolved.template_preview).is_file())
        preview_text = document_text(Document(resolved.template_preview))
        self.assertIn("正文格式预览文本", preview_text)
        self.assertNotIn("Agent 测试论文", preview_text)

    def test_agent_requires_separate_structure_numbering_permission(self) -> None:
        source = self.work / "table-paper.docx"
        document = Document()
        document.add_paragraph("表 4 测试数据")
        document.add_table(rows=1, cols=2)
        document.save(source)
        rules_path = self.work / "structure-rules.json"
        save_rule_pack(
            FormatRulePack(
                schema_version="1.0",
                id="structure-rules",
                name="结构规则",
                version="1.0.0",
                source={"status": "verified"},
                structures=[
                    StructuralRule(
                        id="table-captions",
                        label="表题",
                        kind="table_caption",
                        position="above",
                        numbering="continuous_arabic",
                    )
                ],
            ),
            rules_path,
        )
        agent = AcademicFormatAgent()
        session = agent.start(
            source,
            self.project,
            rules_path=rules_path,
            memory_dir=self.memory,
        )

        self.assertEqual(
            ["apply-structure-changes"],
            [question.id for question in session.pending_questions],
        )
        self.assertEqual("structure", session.stages[0].category)
        agent.answer(self.project, "apply-structure-changes", "yes")
        completed = agent.run(self.project)

        self.assertEqual("completed", completed.state)
        self.assertIn("表 1 测试数据", document_text(Document(completed.final_document)))

    def test_agent_requires_separate_equation_layout_permission(self) -> None:
        source = self.work / "equation-paper.docx"
        document = Document()
        paragraph = document.add_paragraph()
        math = OxmlElement("m:oMath")
        math_run = OxmlElement("m:r")
        math_text = OxmlElement("m:t")
        math_text.text = "F = ma"
        math_run.append(math_text)
        math.append(math_run)
        paragraph._p.append(math)
        paragraph.add_run("    (1)")
        document.save(source)
        rules_path = self.work / "equation-layout-rules.json"
        save_rule_pack(
            FormatRulePack(
                schema_version="1.0",
                id="equation-layout",
                name="公式布局规则",
                version="1.0.0",
                source={"status": "verified"},
                structures=[
                    StructuralRule(
                        id="equation-numbers",
                        label="公式编号",
                        kind="equation_number",
                        position="right",
                    )
                ],
            ),
            rules_path,
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            source,
            self.project,
            rules_path=rules_path,
            memory_dir=self.memory,
        )

        self.assertEqual(
            ["apply-equation-layout-changes"],
            [question.id for question in session.pending_questions],
        )
        self.assertEqual("equation_layout", session.stages[0].category)
        preview_text = document_text(Document(session.template_preview))
        self.assertIn("当前规则包的学术结构格式预览", preview_text)
        self.assertNotIn("只包含页面规则", preview_text)
        agent.answer(self.project, "apply-equation-layout-changes", "yes")
        completed = agent.run(self.project)

        self.assertEqual("completed", completed.state)
        final = Document(completed.final_document)
        equation = next(p for p in final.paragraphs if p._p.xpath(".//m:oMath"))
        self.assertEqual("\t\t(1)", equation.text)
        self.assertEqual("F = ma", equation._p.xpath(".//m:t")[0].text)

    def test_agent_writes_structure_choice_back_to_rules(self) -> None:
        requirements = self.work / "structure-conflict.txt"
        requirements.write_text("图题位于图下。\n图题位于图上。", encoding="utf-8")
        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        question = next(
            item for item in session.questions if item.id == "resolve-structure:figure_caption-position"
        )
        self.assertEqual(["对象下方", "对象上方"], [item["label"] for item in question.options])

        resolved = agent.answer(self.project, question.id, "对象上方")

        rules = json.loads(Path(resolved.rule_pack_path).read_text(encoding="utf-8"))
        figure = next(item for item in rules["structures"] if item["kind"] == "figure_caption")
        self.assertEqual("above", figure["position"])
        self.assertEqual(0, rules["source"]["conflict_count"])

    def test_agent_explains_numbering_scheme_conflict(self) -> None:
        requirements = self.work / "numbering-conflict.txt"
        requirements.write_text("图连续编号。\n图按章编号，格式为图2-1。", encoding="utf-8")
        agent = AcademicFormatAgent()
        session = agent.start(
            self.source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        question = next(
            item
            for item in session.questions
            if item.id == "resolve-structure:figure_caption-numbering"
        )
        self.assertEqual(
            ["连续阿拉伯数字", "按章编号（章-序号）"],
            [item["label"] for item in question.options],
        )

        resolved = agent.answer(self.project, question.id, "按章编号（章-序号）")
        rules = json.loads(Path(resolved.rule_pack_path).read_text(encoding="utf-8"))
        figure = next(item for item in rules["structures"] if item["kind"] == "figure_caption")
        self.assertEqual("chapter_hyphen", figure["numbering"])

    def test_agent_requires_exact_three_line_table_widths(self) -> None:
        source = self.work / "table-paper.docx"
        document = Document()
        document.add_table(rows=2, cols=2)
        document.save(source)
        requirements = self.work / "table-requirements.txt"
        requirements.write_text("所有表格采用三线表。", encoding="utf-8")
        agent = AcademicFormatAgent()

        session = agent.start(
            source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )

        number_questions = [item for item in session.questions if item.kind == "number"]
        self.assertEqual(4, len(number_questions))
        self.assertIn("table", [stage.category for stage in session.stages])
        with self.assertRaises(ValueError):
            agent.answer(self.project, number_questions[0].id, "常用值")
        with self.assertRaises(ValueError):
            agent.answer(self.project, number_questions[0].id, "0.7 磅")

        values = {
            "header_rows": "1 行",
            "top_border_pt": "1.5 磅",
            "header_bottom_border_pt": "0.75",
            "bottom_border_pt": "1.5 pt",
        }
        for question in number_questions:
            session = agent.answer(self.project, question.id, values[question.field])

        saved = json.loads(Path(session.rule_pack_path).read_text(encoding="utf-8"))
        table = saved["tables"][0]
        self.assertEqual(1, table["header_rows"])
        self.assertEqual(1.5, table["top_border_pt"])
        self.assertEqual(0.75, table["header_bottom_border_pt"])
        self.assertEqual(1.5, table["bottom_border_pt"])
        self.assertEqual(0, saved["source"]["gap_count"])
        self.assertTrue(Path(session.template_preview).is_file())
        for question in session.pending_questions:
            session = agent.answer(self.project, question.id, "yes")

        completed = agent.run(self.project)

        self.assertEqual("completed", completed.state)
        final_report = json.loads(Path(completed.final_report).read_text(encoding="utf-8"))
        self.assertEqual(0, final_report["summary"]["issue_count"])

    def test_agent_clarifies_repeat_header_count_and_runs_pagination_stage(self) -> None:
        source = self.work / "pagination-paper.docx"
        document = Document()
        document.add_paragraph("表 1 长表")
        document.add_table(rows=4, cols=2)
        document.save(source)
        requirements = self.work / "pagination-requirements.txt"
        requirements.write_text(
            "表格跨页时重复表头。表格各行不得跨页断行。表题与表格保持同页。",
            encoding="utf-8",
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )

        header_question = next(
            item for item in session.questions if item.field == "header_rows"
        )
        self.assertTrue(header_question.integer_only)
        self.assertEqual(1, header_question.step_value)
        self.assertIn("table_pagination", [stage.category for stage in session.stages])
        with self.assertRaises(ValueError):
            agent.answer(self.project, header_question.id, "1.5 行")
        session = agent.answer(self.project, header_question.id, "1 行")
        saved = json.loads(Path(session.rule_pack_path).read_text(encoding="utf-8"))
        self.assertEqual(1, saved["tables"][0]["header_rows"])
        for question in session.pending_questions:
            session = agent.answer(self.project, question.id, "yes")

        completed = agent.run(self.project)

        self.assertEqual("completed", completed.state)
        stage = next(item for item in completed.stages if item.category == "table_pagination")
        self.assertEqual("completed", stage.status)
        self.assertEqual(0, stage.remaining_issue_count)

    def test_agent_keeps_missing_page_field_as_manual_pending_item(self) -> None:
        source = self.work / "page-number-missing.docx"
        document = Document()
        document.add_paragraph("正文中没有页码字段。")
        document.save(source)
        rules_path = self.work / "page-number-rules.json"
        save_rule_pack(
            FormatRulePack(
                schema_version="1.0",
                id="page-number",
                name="页码规则",
                version="1.0.0",
                source={"status": "verified"},
                sections=[
                    SectionRule(
                        id="all-sections",
                        label="全部节",
                        selector=SectionSelector(all_sections=True),
                        page_number_required=True,
                        page_number_position="footer_center",
                    )
                ],
            ),
            rules_path,
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            source,
            self.project,
            rules_path=rules_path,
            memory_dir=self.memory,
        )
        self.assertIn("header_footer", [stage.category for stage in session.stages])
        session = agent.answer(self.project, "apply-formatting", "yes")

        completed = agent.run(self.project)

        self.assertEqual("completed_with_pending_items", completed.state)
        stage = next(item for item in completed.stages if item.category == "header_footer")
        self.assertEqual("completed", stage.status)
        self.assertEqual(1, stage.remaining_issue_count)
        final = Document(completed.final_document)
        self.assertFalse(final.sections[0]._sectPr.findall(qn("w:footerReference")))

    def test_agent_clarifies_invalid_page_number_start_as_integer(self) -> None:
        source = self.work / "page-number-start.docx"
        document = Document()
        document.add_paragraph("页码起始值测试。")
        footer = document.sections[0].footer.paragraphs[0]
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr"), "PAGE")
        footer._p.append(field)
        document.save(source)
        requirements = self.work / "page-number-requirements.txt"
        requirements.write_text(
            "页码从0开始，位于页脚居中。",
            encoding="utf-8",
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        question = next(item for item in session.questions if item.field == "page_number_start")
        self.assertTrue(question.integer_only)
        with self.assertRaises(ValueError):
            agent.answer(self.project, question.id, "1.5")

        session = agent.answer(self.project, question.id, "1")

        saved = json.loads(Path(session.rule_pack_path).read_text(encoding="utf-8"))
        self.assertEqual(1, saved["sections"][0]["page_number_start"])

    def test_agent_keeps_floating_figure_as_manual_pending_item(self) -> None:
        document = Document()
        paragraph = document.add_paragraph()
        paragraph.add_run().add_picture(BytesIO(_sample_png()), width=Cm(15))
        paragraph._p.xpath(".//wp:inline")[0].tag = qn("wp:anchor")
        document.save(self.source)
        rules_path = self.work / "figure-rules.json"
        save_rule_pack(
            FormatRulePack(
                schema_version="1.0",
                id="figure-layout",
                name="图片规则",
                version="1.0.0",
                source={"status": "verified"},
                figures=[
                    FigureRule(
                        id="all-figures",
                        label="全部图片",
                        selector=FigureSelector(all_figures=True),
                        width_cm=12,
                        alignment="center",
                    )
                ],
            ),
            rules_path,
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            rules_path=rules_path,
            memory_dir=self.memory,
        )
        self.assertIn("figure_layout", [stage.category for stage in session.stages])
        agent.answer(self.project, "apply-formatting", "yes")

        completed = agent.run(self.project)

        self.assertEqual("completed_with_pending_items", completed.state)
        stage = next(item for item in completed.stages if item.category == "figure_layout")
        self.assertEqual("completed", stage.status)
        self.assertEqual(1, stage.remaining_issue_count)

    def test_agent_runs_table_content_as_dedicated_formatting_stage(self) -> None:
        document = Document()
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "指标"
        table.cell(0, 1).text = "数值"
        table.cell(1, 0).text = "样本"
        table.cell(1, 1).text = "12.4"
        document.save(self.source)
        rules_path = self.work / "table-content-rules.json"
        save_rule_pack(
            FormatRulePack(
                schema_version="1.0",
                id="table-content",
                name="表格内容规则",
                version="1.0.0",
                source={"status": "verified"},
                tables=[
                    TableRule(
                        id="content",
                        label="表格内容",
                        kind="content",
                        header_rows=1,
                        table_alignment="center",
                        cell_vertical_alignment="center",
                        font_east_asia="宋体",
                        font_size_pt=10.5,
                        header_alignment="center",
                        body_alignment="left",
                        header_bold=True,
                        body_bold=False,
                    )
                ],
            ),
            rules_path,
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            rules_path=rules_path,
            memory_dir=self.memory,
        )
        self.assertIn("table_content", [stage.category for stage in session.stages])
        agent.answer(self.project, "apply-formatting", "yes")

        completed = agent.run(self.project)

        self.assertEqual("completed", completed.state)
        stage = next(item for item in completed.stages if item.category == "table_content")
        self.assertEqual("completed", stage.status)
        self.assertEqual(0, stage.remaining_issue_count)

    def test_agent_asks_for_table_content_header_rows(self) -> None:
        requirements = self.work / "table-content-requirements.txt"
        requirements.write_text("表头文字居中并加粗。", encoding="utf-8")
        document = Document()
        document.add_table(rows=2, cols=2).cell(0, 0).text = "表头"
        document.save(self.source)
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )

        question = next(item for item in session.questions if item.field == "header_rows")
        self.assertTrue(question.integer_only)
        self.assertEqual("table:all", question.scope)

    def test_agent_clarifies_unrepresentable_table_font_size(self) -> None:
        requirements = self.work / "table-font-size-requirements.txt"
        requirements.write_text("表内文字字号为10.3磅。", encoding="utf-8")
        document = Document()
        document.add_table(rows=1, cols=1).cell(0, 0).text = "内容"
        document.save(self.source)
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        question = next(item for item in session.questions if item.field == "font_size_pt")
        self.assertEqual(0.5, question.step_value)
        with self.assertRaises(ValueError):
            agent.answer(self.project, question.id, "10.3")

        session = agent.answer(self.project, question.id, "10.5")

        saved = json.loads(Path(session.rule_pack_path).read_text(encoding="utf-8"))
        content = next(item for item in saved["tables"] if item["kind"] == "content")
        self.assertEqual(10.5, content["font_size_pt"])

    def test_agent_runs_table_geometry_as_dedicated_stage(self) -> None:
        document = Document()
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "指标"
        table.cell(0, 1).text = "数值"
        document.save(self.source)
        rules_path = self.work / "table-geometry-rules.json"
        save_rule_pack(
            FormatRulePack(
                schema_version="1.0",
                id="table-geometry",
                name="表格几何规则",
                version="1.0.0",
                source={"status": "verified"},
                tables=[
                    TableRule(
                        id="geometry",
                        label="表格几何",
                        kind="geometry",
                        table_width_cm=10,
                        column_widths_cm=[4, 6],
                        cell_margin_left_cm=0.2,
                        cell_margin_right_cm=0.2,
                    )
                ],
            ),
            rules_path,
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            rules_path=rules_path,
            memory_dir=self.memory,
        )
        self.assertIn("table_geometry", [stage.category for stage in session.stages])
        agent.answer(self.project, "apply-formatting", "yes")

        completed = agent.run(self.project)

        self.assertEqual("completed", completed.state)
        stage = next(item for item in completed.stages if item.category == "table_geometry")
        self.assertEqual("completed", stage.status)
        self.assertEqual(0, stage.remaining_issue_count)

    def test_agent_clarifies_invalid_table_width(self) -> None:
        requirements = self.work / "invalid-table-width.txt"
        requirements.write_text("所有表格宽度为0cm。", encoding="utf-8")
        document = Document()
        document.add_table(rows=1, cols=1).cell(0, 0).text = "内容"
        document.save(self.source)
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            requirements_path=requirements,
            memory_dir=self.memory,
        )
        question = next(item for item in session.questions if item.field == "table_width_cm")
        self.assertEqual("厘米", question.unit)
        with self.assertRaises(ValueError):
            agent.answer(self.project, question.id, "0")

        session = agent.answer(self.project, question.id, "12")

        saved = json.loads(Path(session.rule_pack_path).read_text(encoding="utf-8"))
        geometry = next(item for item in saved["tables"] if item["kind"] == "geometry")
        self.assertEqual(12, geometry["table_width_cm"])

    def test_agent_keeps_column_count_mismatch_as_manual_pending_item(self) -> None:
        document = Document()
        document.add_table(rows=2, cols=2)
        document.save(self.source)
        rules_path = self.work / "mismatch-geometry-rules.json"
        save_rule_pack(
            FormatRulePack(
                schema_version="1.0",
                id="mismatch",
                name="列数不匹配",
                version="1.0.0",
                source={"status": "verified"},
                tables=[
                    TableRule(
                        id="geometry",
                        label="表格几何",
                        kind="geometry",
                        column_widths_cm=[3, 4, 5],
                    )
                ],
            ),
            rules_path,
        )
        agent = AcademicFormatAgent()

        session = agent.start(
            self.source,
            self.project,
            rules_path=rules_path,
            memory_dir=self.memory,
        )
        agent.answer(self.project, "apply-formatting", "yes")
        completed = agent.run(self.project)

        self.assertEqual("completed_with_pending_items", completed.state)
        stage = next(item for item in completed.stages if item.category == "table_geometry")
        self.assertEqual("completed", stage.status)
        self.assertGreater(stage.remaining_issue_count, 0)

    @staticmethod
    def _create_broken_document(path: Path) -> None:
        document = Document()
        section = document.sections[0]
        section.page_width = Cm(18)
        section.page_height = Cm(24)
        section.top_margin = Cm(1)
        section.bottom_margin = Cm(1)
        section.left_margin = Cm(1)
        section.right_margin = Cm(1)

        title = document.add_paragraph(style="Title")
        title.alignment = WD_ALIGN_PARAGRAPH.LEFT
        title.paragraph_format.line_spacing = 2.0
        title_run = title.add_run("Agent 测试论文")
        title_run.font.size = Pt(10)
        title_run.font.color.rgb = RGBColor(255, 0, 0)

        heading = document.add_paragraph(style="Heading 1")
        heading.add_run("1 绪论").font.size = Pt(10)

        body = document.add_paragraph(style="Normal")
        body.alignment = WD_ALIGN_PARAGRAPH.LEFT
        body.paragraph_format.line_spacing = 1.0
        body.add_run("这是一段  带有错误空格的正文 ，用于 Agent 测试。")
        document.save(path)


if __name__ == "__main__":
    unittest.main()
