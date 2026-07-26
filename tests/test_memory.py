from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from docx import Document

from tt_agent.cli import main
from tt_agent.memory import LocalRuleMemory
from tt_agent.rules import load_rule_pack


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "examples" / "rules" / "basic-thesis.json"


class LocalRuleMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name)
        self.root = self.work / "memory"
        self.memory = LocalRuleMemory(self.root)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_remembered_revisions_are_searchable_and_hash_verified(self) -> None:
        rules = load_rule_pack(RULES)
        first_path = self.memory.remember(rules)
        first = self.memory.list()[0]

        self.assertEqual("basic-thesis", first.id)
        self.assertIn("basic-thesis", first.key)
        self.assertEqual(first_path, self.memory.rule_pack_path(first.key))
        self.assertEqual([first], self.memory.search("basic"))
        index = json.loads((self.root / "index.json").read_text(encoding="utf-8"))
        self.assertFalse(Path(index["rule_packs"][0]["path"]).is_absolute())

        revised = load_rule_pack(RULES)
        revised.name = "Basic Thesis Revised"
        second_path = self.memory.remember(revised)
        entries = self.memory.list()

        self.assertEqual(2, len(entries))
        self.assertNotEqual(first_path, second_path)
        self.assertEqual(second_path, self.memory.rule_pack_path("basic-thesis"))
        self.assertEqual(1, len(self.memory.search("revised")))

        second_path.write_text(
            second_path.read_text(encoding="utf-8").replace(
                "Basic Thesis Revised",
                "Tampered Rule",
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "完整性校验失败"):
            self.memory.rule_pack_path("basic-thesis")

    def test_index_cannot_point_outside_private_memory_root(self) -> None:
        path = self.memory.remember(load_rule_pack(RULES))
        entry = self.memory.list()[0].to_dict()
        outside = self.work / "outside.json"
        outside.write_bytes(path.read_bytes())
        entry["path"] = str(outside)
        (self.root / "index.json").write_text(
            json.dumps(
                {"schema_version": "1.0", "rule_packs": [entry]},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ValueError, "路径越出目录"):
            self.memory.rule_pack_path(entry["key"])

    def test_cli_can_start_a_new_agent_project_from_private_memory(self) -> None:
        self.memory.remember(load_rule_pack(RULES))
        selector = self.memory.list()[0].key
        memory_output = io.StringIO()
        with redirect_stdout(memory_output):
            memory_result = main(
                [
                    "memory",
                    "show",
                    selector,
                    "--root",
                    str(self.root),
                ]
            )
        self.assertEqual(0, memory_result)
        self.assertEqual(
            selector,
            json.loads(memory_output.getvalue())["key"],
        )
        paper = self.work / "paper.docx"
        document = Document()
        document.add_paragraph("本地规则复用测试")
        document.save(paper)
        project = self.work / "project"

        output = io.StringIO()
        with redirect_stdout(output):
            result = main(
                [
                    "agent",
                    "start",
                    str(paper),
                    "--project",
                    str(project),
                    "--memory",
                    str(self.root),
                    "--memory-rule",
                    selector,
                ]
            )

        self.assertEqual(0, result)
        summary = json.loads(output.getvalue())
        self.assertEqual("awaiting_input", summary["state"])
        self.assertTrue((project / "rules" / "active-rule-pack.json").is_file())
        self.assertEqual(
            "basic-thesis",
            load_rule_pack(project / "rules" / "active-rule-pack.json").id,
        )


if __name__ == "__main__":
    unittest.main()
