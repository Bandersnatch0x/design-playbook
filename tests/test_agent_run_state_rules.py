"""The agent run-state rules (STATE-05…09) load, stay unique, and are indexed.

One small guard for the 2026-12-08 and 2026-12-09 batches: the registry must parse, ids stay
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
RUN_STATE_IDS = ("STATE-05", "STATE-06", "STATE-07", "STATE-08", "STATE-09")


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

    def test_i18n_entry_left_placeholder(self) -> None:
        entry = self.by_id["I18N-01"]
        self.assertEqual(entry.fields["provenance"], "benchmark-input-only")
        self.assertEqual(entry.version, 2)
        terms, problems = rules_registry.parse_threshold(entry.fields["threshold"])
        self.assertEqual(problems, [])
        self.assertEqual(terms["copy-expansion-max"].op, "=")
        self.assertEqual(terms["copy-expansion-max"].value, 300.0)
        self.assertEqual(terms["copy-expansion-max"].unit, "%")
        self.assertEqual(terms["copy-expansion-long"].op, "=")
        self.assertEqual(terms["copy-expansion-long"].value, 130.0)
        self.assertEqual(terms["copy-expansion-long"].unit, "%")

    def test_state09_names_the_streaming_gap(self) -> None:
        entry = self.by_id["STATE-09"]
        rendered = entry.fields["signals-rendered"].lower()
        self.assertIn("live region", rendered)
        self.assertIn("scroll", rendered)
        self.assertIn("reduced motion", rendered)
        refs = rules_registry._parse_refs(entry.fields["related"])
        self.assertIn(("CRAFT-08", "2"), refs)

    def test_state09_records_the_lifecycle_evidence_face(self) -> None:
        entry = self.by_id["STATE-09"]
        self.assertEqual(entry.version, 2)
        check_inputs = entry.fields["check-inputs"].lower()
        self.assertIn("controlled fixture", check_inputs)
        for condition in (
            "normal completion", "interruption", "incomplete", "error", "retry",
        ):
            with self.subTest(condition):
                self.assertIn(condition, check_inputs)
        self.assertIn("announcements and their text", check_inputs)
        rendered = entry.fields["signals-rendered"].lower()
        self.assertIn("announces the complete answer", rendered)
        self.assertIn("no announcement at all", rendered)
        self.assertIn("per-condition announcement count", rendered)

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
