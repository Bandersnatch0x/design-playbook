"""The agent run-state rules (STATE-05…08) load, stay unique, and are indexed.

One small guard for the 2026-12-08 batch: the registry must parse, ids stay
unique, the index order line matches the entries the parts carry, and every
run-state entry carries the protocol fields a reviewer needs.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "packages" / "design-playbook"
if str(PKG / "scripts") not in sys.path:
    sys.path.insert(0, str(PKG / "scripts"))

import rules_registry  # noqa: E402

REGISTRY_PATH = (PKG / "skills" / "design-playbook" / "references"
                 / "rules.md")
RUN_STATE_IDS = ("STATE-05", "STATE-06", "STATE-07", "STATE-08")


class AgentRunStateRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.entries = rules_registry.load_registry(REGISTRY_PATH)
        self.by_id = {entry.id: entry for entry in self.entries}

    def test_registry_parses_and_ids_are_unique(self) -> None:
        ids = [entry.id for entry in self.entries]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(rules_registry.validate_registry(self.entries), [])

    def test_run_state_entries_exist(self) -> None:
        self.assertTrue(set(RUN_STATE_IDS) <= self.by_id.keys())

    def test_order_line_matches_the_loaded_entries(self) -> None:
        text = REGISTRY_PATH.read_text(encoding="utf-8")
        order_line = re.search(r"^order:[ \t]*(.+)$", text, re.M)
        self.assertIsNotNone(order_line)
        order = order_line.group(1).split()
        self.assertEqual(order, [entry.id for entry in self.entries])
        self.assertEqual(
            [entry_id for entry_id in order if entry_id in RUN_STATE_IDS],
            list(RUN_STATE_IDS),
        )

    def test_run_state_entries_carry_statement_fix_and_interaction(self) -> None:
        for entry_id in RUN_STATE_IDS:
            with self.subTest(entry_id):
                entry = self.by_id[entry_id]
                self.assertTrue(entry.fields["statement"].strip())
                self.assertTrue(entry.fields["fix"].strip())
                self.assertIn("interaction>=1", entry.fields["evidence-layers"])


if __name__ == "__main__":
    unittest.main()
