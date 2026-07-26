from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from docx import Document

from tt_agent.cli import build_parser, main
from tt_agent.desktop_controller import DesktopController
from tt_agent.docx_utils import document_text
from tt_agent.rules import load_rule_pack
from tt_agent.template_catalog import TemplateCatalog
from tt_agent.template_preview import generate_template_preview


class TemplateCatalogTests(unittest.TestCase):
    def test_builtin_tqe_entry_is_official_traceable_and_partial(self) -> None:
        catalog = TemplateCatalog()
        entry = catalog.get("ieee-tqe-v4")

        self.assertEqual("partial", entry.coverage)
        self.assertTrue(entry.unsupported_scope)
        self.assertTrue(all(source.official for source in entry.sources))
        self.assertTrue(all(source.url.startswith("https://") for source in entry.sources))
        rules = load_rule_pack(catalog.rule_pack_path(entry.id))
        table = next(rule for rule in rules.structures if rule.kind == "table_caption")
        self.assertEqual("continuous_roman_upper", table.numbering)

    def test_trans_search_returns_specific_journal_with_boundary_warning(self) -> None:
        matches = TemplateCatalog().search("trans")

        self.assertEqual(["ieee-tqe-v4"], [entry.id for entry in matches])
        self.assertIn("仅适用于", matches[0].warning)
        self.assertIn("通用模板", matches[0].warning)

    def test_template_preview_contains_ieee_structure_samples(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "preview.docx"
            catalog = TemplateCatalog()
            rules = load_rule_pack(catalog.rule_pack_path("ieee-tqe-v4"))

            generate_template_preview(rules, output)

            text = document_text(Document(output))
            self.assertIn("FIGURE 1.", text)
            self.assertIn("TABLE I.", text)
            self.assertIn("(1)", text)

    def test_catalog_rejects_rule_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "catalog"
            root.mkdir()
            payload = {
                "schema_version": "1.0",
                "templates": [
                    {
                        "id": "bad",
                        "name": "Bad",
                        "publisher": "Example",
                        "publication": "Bad Journal",
                        "version": "1",
                        "coverage": "partial",
                        "reviewed_on": "2026-07-15",
                        "rule_pack": "../outside.json",
                        "unsupported_scope": ["all"],
                        "sources": [
                            {
                                "title": "Official",
                                "url": "https://example.com/template",
                                "kind": "official_template",
                                "accessed_on": "2026-07-15",
                                "official": True,
                            }
                        ],
                    }
                ],
            }
            (root / "catalog.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )

            with self.assertRaisesRegex(ValueError, "越出目录"):
                TemplateCatalog(root)

    def test_cli_lists_searches_and_selects_template_for_agent(self) -> None:
        args = build_parser().parse_args(["templates", "search", "tqe"])
        self.assertEqual("search", args.template_command)
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            exit_code = main(["templates", "show", "ieee-tqe-v4"])
        self.assertEqual(0, exit_code)
        payload = json.loads(stdout.getvalue())
        self.assertEqual("ieee-tqe-v4", payload["id"])

        agent_args = build_parser().parse_args(
            [
                "agent",
                "start",
                "paper.docx",
                "--project",
                "project",
                "--template",
                "ieee-tqe-v4",
            ]
        )
        self.assertEqual("ieee-tqe-v4", agent_args.template)

    def test_desktop_controller_starts_from_catalog_template(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            paper = work / "paper.docx"
            project = work / "project"
            document = Document()
            document.add_paragraph("A local test paper")
            document.save(paper)

            controller = DesktopController()
            session = controller.create_project(
                paper,
                project,
                source_kind="template",
                source_path="ieee-tqe-v4",
            )

            self.assertEqual("awaiting_input", session.state)
            self.assertTrue(Path(session.template_preview).is_file())
            self.assertEqual(
                ("template", "ieee-tqe-v4"),
                controller.source_descriptor(session),
            )
            self.assertIn("confirm-rule-pack", [item.id for item in session.questions])


if __name__ == "__main__":
    unittest.main()
