from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.shared import Pt

from tt_agent.language import LanguageReviewManager


class LanguageReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.source = self.work / "paper.docx"
        self.project = self.work / "language-project"
        self.glossary = self.work / "glossary.json"
        self._create_document()
        self.glossary.write_text(
            json.dumps(
                {
                    "schema_version": "1.0",
                    "terms": [
                        {
                            "preferred": "量子纠错",
                            "variants": ["量子纠正"],
                            "case_sensitive": True,
                        }
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self.manager = LanguageReviewManager()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_prepares_local_candidates_with_locations_and_safe_fix_flags(self) -> None:
        session = self.manager.prepare(
            self.source, self.project, glossary_path=self.glossary
        )

        self.assertEqual("reviewing", session.state)
        pairs = {(item.original, item.replacement) for item in session.candidates}
        self.assertIn(("因该", "应该"), pairs)
        self.assertIn(("按步就班", "按部就班"), pairs)
        self.assertIn(("，，", "，"), pairs)
        self.assertIn(("量子纠正", "量子纠错"), pairs)
        self.assertIn(("再接再励", "再接再厉"), pairs)
        self.assertIn(("严竣", "严峻"), pairs)
        split = next(item for item in session.candidates if item.original == "再接再励")
        self.assertFalse(split.autofix)
        self.assertIn("正文第 2 段", split.location)
        self.assertTrue(all(item.excerpt for item in session.candidates))
        self.assertTrue((self.project / "candidates.json").is_file())

    def test_applies_only_accepted_candidates_and_preserves_nontext_structure(self) -> None:
        source_hash = _hash(self.source)
        session = self.manager.prepare(
            self.source, self.project, glossary_path=self.glossary
        )
        for candidate in list(session.candidates):
            if not candidate.autofix:
                decision = "manual"
            elif candidate.original == "按步就班":
                decision = "rejected"
            else:
                decision = "accepted"
            session = self.manager.decide(
                self.project,
                candidate.id,
                decision,
                note=f"test-{decision}",
            )

        completed = self.manager.apply(self.project)

        self.assertEqual("completed", completed.state)
        self.assertEqual(source_hash, _hash(self.source))
        self.assertTrue(Path(completed.output_document).is_file())
        output = Document(completed.output_document)
        text = "\n".join(paragraph.text for paragraph in output.paragraphs)
        self.assertIn("应该按步就班开展，术语量子纠错", text)
        self.assertIn("再接再励", text)
        self.assertTrue(output.paragraphs[0].runs[0].bold)
        self.assertEqual(Pt(12), output.paragraphs[0].runs[0].font.size)
        self.assertEqual("严峻条件", output.tables[0].cell(0, 0).text)
        audit = json.loads(Path(completed.audit_file).read_text(encoding="utf-8"))
        self.assertTrue(audit["source"]["unchanged"])
        self.assertTrue(audit["checks"]["nontext_structure_preserved"])
        self.assertTrue(audit["checks"]["accepted_replacements_applied"])
        self.assertGreater(audit["summary"]["accepted_count"], 0)
        self.assertEqual(1, audit["summary"]["rejected_count"])
        self.assertEqual(1, audit["summary"]["manual_count"])

    def test_cross_run_candidate_cannot_be_accepted_automatically(self) -> None:
        session = self.manager.prepare(self.source, self.project)
        candidate = next(item for item in session.candidates if item.original == "再接再励")

        with self.assertRaisesRegex(RuntimeError, "run boundaries"):
            self.manager.decide(
                self.project, candidate.id, "accepted"
            )

        reloaded = self.manager.load(self.project)
        unchanged = next(item for item in reloaded.candidates if item.id == candidate.id)
        self.assertIsNone(unchanged.decision)

    def test_source_or_glossary_change_blocks_decisions(self) -> None:
        session = self.manager.prepare(
            self.source, self.project, glossary_path=self.glossary
        )
        candidate = session.candidates[0]
        self.glossary.write_text("{}\n", encoding="utf-8")

        with self.assertRaisesRegex(RuntimeError, "glossary changed"):
            self.manager.decide(self.project, candidate.id, "rejected")

    def test_no_candidate_document_can_complete_without_text_changes(self) -> None:
        clean = self.work / "clean.docx"
        document = Document()
        document.add_paragraph("本文按照既定流程开展实验。")
        document.save(clean)

        session = self.manager.prepare(clean, self.project)
        completed = self.manager.apply(self.project)

        self.assertEqual("ready", session.state)
        self.assertEqual("completed", completed.state)
        self.assertEqual(
            "本文按照既定流程开展实验。",
            Document(completed.output_document).paragraphs[0].text,
        )

    def _create_document(self) -> None:
        document = Document()
        paragraph = document.add_paragraph()
        run = paragraph.add_run("本实验因该按步就班开展，，术语量子纠正需要统一。")
        run.bold = True
        run.font.size = Pt(12)
        split = document.add_paragraph()
        split.add_run("团队需要再接")
        split.add_run("再励完成验证。")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "严竣条件"
        table.cell(0, 1).text = "对照组"
        document.save(self.source)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    unittest.main()
