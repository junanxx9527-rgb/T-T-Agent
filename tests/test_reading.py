from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from docx import Document
from reportlab.pdfgen import canvas

from tt_agent.cli import build_parser
from tt_agent.reading import ReadingLibraryManager
from tt_agent.research import ResearchManager


class ReadingLibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.work = Path(self.temp_dir.name)
        self.project = self.work / "research-project"
        ResearchManager().prepare(
            "quantum error correction",
            self.project,
            providers=["crossref"],
        )
        self.manager = ReadingLibraryManager()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_imports_two_page_pdf_locally_with_stable_page_evidence(self) -> None:
        source = self.work / "paper.pdf"
        _create_pdf(source)
        source_hash = _file_hash(source)

        imported = self.manager.add_document(
            self.project,
            source,
            title="Quantum Decoder Study",
            work_id="doi:10.1000/test",
        )

        self.assertEqual(source_hash, _file_hash(source))
        self.assertEqual("pdf", imported.kind)
        self.assertEqual(2, imported.page_count)
        self.assertEqual(2, imported.extracted_page_count)
        self.assertGreaterEqual(imported.chunk_count, 2)
        self.assertGreater(imported.text_character_count, 0)
        self.assertTrue(imported.warnings)
        chunks = json.loads(Path(imported.chunks_file).read_text(encoding="utf-8"))
        self.assertEqual({"1", "2"}, {item["locator_value"] for item in chunks})
        self.assertTrue(all(item["locator_type"] == "page" for item in chunks))
        self.assertTrue(all(item["id"].startswith(imported.id) for item in chunks))

        duplicate = self.manager.add_document(self.project, source)
        self.assertEqual(imported.id, duplicate.id)
        self.assertEqual(1, len(self.manager.list_documents(self.project)))

    def test_imports_docx_and_retrieves_chinese_paragraph_and_table_evidence(self) -> None:
        source = self.work / "paper.docx"
        document = Document()
        document.add_paragraph("本文提出一种用于量子纠错的神经网络译码器。")
        document.add_paragraph("实验表明该方法在噪声环境中提高了逻辑保真度。")
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "方法"
        table.cell(0, 1).text = "逻辑保真度"
        table.cell(1, 0).text = "神经网络"
        table.cell(1, 1).text = "0.98"
        document.save(source)

        imported = self.manager.add_document(self.project, source)
        result = self.manager.search_evidence(
            self.project, "神经网络如何提高逻辑保真度", limit=5
        )

        self.assertEqual("docx", imported.kind)
        self.assertGreater(result.candidate_count, 0)
        payload = json.loads(Path(result.candidates_file).read_text(encoding="utf-8"))
        self.assertFalse(payload["network_used"])
        self.assertEqual("local_lexical_retrieval", payload["mode"])
        self.assertTrue(
            any("逻辑保真度" in item["text"] for item in payload["candidates"])
        )
        self.assertTrue(
            all(item["text_sha256"] for item in payload["candidates"])
        )
        report = Path(result.report_file).read_text(encoding="utf-8")
        self.assertIn("证据 ID", report)
        self.assertIn("联网：否", report)
        self.assertIn("必须打开原文", report)
        listed = self.manager.list_evidence_searches(self.project)
        self.assertEqual([result.id], [item.id for item in listed])
        self.assertEqual(result.query, listed[0].query)

    def test_imports_epub_in_spine_order_and_retrieves_local_evidence(self) -> None:
        source = self.work / "methods.epub"
        _create_epub(source)

        imported = self.manager.add_document(self.project, source)
        result = self.manager.search_evidence(
            self.project, "竞争解释与因果识别", limit=5
        )

        self.assertEqual("epub", imported.kind)
        self.assertIsNone(imported.page_count)
        self.assertGreaterEqual(imported.chunk_count, 2)
        self.assertTrue(any("not stable print pages" in item for item in imported.warnings))
        chunks = json.loads(Path(imported.chunks_file).read_text(encoding="utf-8"))
        locators = [item["locator_value"] for item in chunks]
        self.assertTrue(locators[0].startswith("1:OEBPS/chapter-2.xhtml"))
        self.assertTrue(locators[-1].startswith("2:OEBPS/chapter-1.xhtml"))
        payload = json.loads(Path(result.candidates_file).read_text(encoding="utf-8"))
        self.assertTrue(any("因果识别" in item["text"] for item in payload["candidates"]))
        self.assertTrue(
            all(item["locator_type"] == "epub-spine" for item in payload["candidates"])
        )

    def test_rejects_epub_without_package_container(self) -> None:
        source = self.work / "broken.epub"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("mimetype", "application/epub+zip")
        with self.assertRaisesRegex(RuntimeError, "container.xml"):
            self.manager.add_document(self.project, source)

    def test_tampered_chunk_file_is_rejected_before_search(self) -> None:
        source = self.work / "paper.pdf"
        _create_pdf(source)
        imported = self.manager.add_document(self.project, source)
        Path(imported.chunks_file).write_text("[]\n", encoding="utf-8")

        with self.assertRaisesRegex(RuntimeError, "integrity check failed"):
            self.manager.search_evidence(self.project, "decoder")

    def test_image_only_pdf_is_not_silently_treated_as_readable(self) -> None:
        source = self.work / "scanned.pdf"
        pdf = canvas.Canvas(str(source))
        pdf.rect(50, 50, 200, 100, fill=1)
        pdf.showPage()
        pdf.save()

        with self.assertRaisesRegex(RuntimeError, "no extractable text"):
            self.manager.add_document(self.project, source)

        self.assertEqual([], self.manager.list_documents(self.project))

    def test_requires_research_project_and_cli_exposes_local_reading_commands(self) -> None:
        source = self.work / "paper.pdf"
        _create_pdf(source)
        with self.assertRaises(FileNotFoundError):
            self.manager.add_document(self.work / "not-a-project", source)

        parser = build_parser()
        add = parser.parse_args(
            [
                "research",
                "add-document",
                str(source),
                "--project",
                str(self.project),
                "--work-id",
                "doi:10.1000/test",
            ]
        )
        evidence = parser.parse_args(
            [
                "research",
                "search-evidence",
                "decoder performance",
                "--project",
                str(self.project),
                "--limit",
                "7",
            ]
        )
        self.assertEqual("add-document", add.research_command)
        self.assertEqual("doi:10.1000/test", add.work_id)
        self.assertEqual("search-evidence", evidence.research_command)
        self.assertEqual(7, evidence.limit)


def _create_pdf(path: Path) -> None:
    pdf = canvas.Canvas(str(path))
    pdf.drawString(72, 760, "Neural decoders improve quantum error correction performance.")
    pdf.drawString(72, 740, "The first experiment measures logical fidelity under noise.")
    pdf.showPage()
    pdf.drawString(72, 760, "A second experiment compares decoder latency and accuracy.")
    pdf.drawString(72, 740, "The neural decoder reaches higher logical fidelity.")
    pdf.showPage()
    pdf.save()


def _create_epub(path: Path) -> None:
    container = """<?xml version="1.0" encoding="UTF-8"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    package = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <manifest>
    <item id="c1" href="chapter-1.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="chapter-2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="c2"/><itemref idref="c1"/></spine>
</package>"""
    chapter_1 = """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<h1>第二章</h1><p>样本量应服务于具体推断目标与不确定性。</p></body></html>"""
    chapter_2 = """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<h1>第一章</h1><p>研究设计必须公开竞争解释与因果识别假设。</p>
<script>这段脚本不能进入证据。</script></body></html>"""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", package)
        archive.writestr("OEBPS/chapter-1.xhtml", chapter_1)
        archive.writestr("OEBPS/chapter-2.xhtml", chapter_2)


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    unittest.main()
