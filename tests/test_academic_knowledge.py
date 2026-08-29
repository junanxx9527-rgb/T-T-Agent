from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tt_agent.academic_knowledge import (
    DEFAULT_DATA_ROOT,
    AcademicKnowledgeBase,
    write_manifest,
)


class AcademicKnowledgeTests(unittest.TestCase):
    def test_snapshot_loads_with_sources_cards_and_frozen_evals(self) -> None:
        knowledge = AcademicKnowledgeBase()

        status = knowledge.status()

        self.assertEqual("ready", status["status"])
        self.assertGreaterEqual(status["source_count"], 15)
        self.assertGreaterEqual(status["card_count"], 30)
        self.assertGreaterEqual(status["capability_count"], 40)
        self.assertEqual(16, status["holdout_scenario_count"])
        self.assertFalse(status["stale_source_ids"])

    def test_guide_returns_traceable_supervisor_actions_without_network(self) -> None:
        knowledge = AcademicKnowledgeBase()

        packet = knowledge.build_guidance(
            "我的观察性数据有相关性，能否写成软件导致成绩提高？",
            limit=6,
        )

        card_ids = {item["card_id"] for item in packet["cards"]}
        self.assertIn("AK-DES-002", card_ids)
        self.assertTrue(packet["mentor_questions"])
        self.assertTrue(packet["checks"])
        self.assertTrue(packet["red_flags"])
        self.assertTrue(packet["limitations"])
        self.assertTrue(packet["sources"])
        self.assertTrue(all(item["url"].startswith("https://") for item in packet["sources"]))

    def test_frozen_retrieval_eval_covers_every_required_capability(self) -> None:
        report = AcademicKnowledgeBase().evaluate_retrieval(limit=8)

        self.assertEqual(16, report["summary"]["scenario_passed"])
        self.assertEqual(1.0, report["summary"]["capability_recall"])
        self.assertIn("不能证明", report["claim_boundary"])

    def test_hash_mismatch_blocks_loading_before_records_are_used(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "knowledge"
            shutil.copytree(DEFAULT_DATA_ROOT, root)
            cards = root / "cards" / "statistics.jsonl"
            cards.write_text(cards.read_text(encoding="utf-8") + "\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "哈希不匹配"):
                AcademicKnowledgeBase(root)

    def test_manifest_rebuild_binds_modified_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "knowledge"
            shutil.copytree(DEFAULT_DATA_ROOT, root)
            cards = root / "cards" / "statistics.jsonl"
            cards.write_text(cards.read_text(encoding="utf-8") + "\n", encoding="utf-8")

            manifest = write_manifest(root)
            knowledge = AcademicKnowledgeBase(root)

            payload = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(payload["snapshot_id"], knowledge.status()["snapshot_id"])


if __name__ == "__main__":
    unittest.main()
