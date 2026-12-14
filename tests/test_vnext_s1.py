#!/usr/bin/env python3
"""vNext S1 unit tests: registry, seven-column rows, run-profile, shaping
log, six-block report parsing, severity alias union, G9/G11/G1-deep gates.

Issue #34 exit criterion 3: these hang off the existing CI unit-test step.
Black-box where a CLI exists (validate_run.py); in-process for the parsers.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "packages" / "design-playbook"
SCRIPTS = PKG / "scripts"

if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import rules_registry  # noqa: E402
from tests.registry_fixtures import copy_current_run  # noqa: E402
from design_playbook.scripts import g11_coverage  # noqa: E402
from design_playbook.scripts._diagnostics import finding, render_text  # noqa: E402
from design_playbook.scripts.g1_spec import check_spec  # noqa: E402
from design_playbook.scripts.finding_syntax import (  # noqa: E402
    parse_findings as _findings,
    severity_axis,
)
from design_playbook.scripts.g2_g4_pointback import check_pointback  # noqa: E402
from design_playbook.scripts.g9_shaping import check_g9  # noqa: E402
from design_playbook.scripts.run_profile import (  # noqa: E402
    parse_run_profile,
    validate_run_profile,
)
from design_playbook.scripts.shaping_log import (  # noqa: E402
    derive_queue,
    parse_shaping_log,
)

REGISTRY_PATH = PKG / "skills" / "design-playbook" / "references" / "rules.md"
REGISTRY_TEXT = rules_registry.load_registry_text(REGISTRY_PATH)
FIXTURE_RUN = PKG / "examples" / "export-entry" / "run"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class RegistryTests(unittest.TestCase):
    def test_registry_parses_all_entries_in_order(self) -> None:
        entries = rules_registry.parse_registry(REGISTRY_TEXT)
        self.assertEqual(
            [entry.id for entry in entries],
            [f"CRAFT-{i:02d}" for i in range(1, 9)]
            + ["A11Y-01", "RESP-01", "I18N-01", "PERF-01", "SEC-01",
               # Issue #102 batch, one registration batch (not date order).
               "COPY-01", "COPY-02", "COPY-03", "A11Y-02", "CRAFT-09",
               "CRAFT-10", "DECIDE-01",
               # 2026-09-19 batch: state-completeness family.
               "STATE-01", "STATE-02", "STATE-03",
               # 2026-10-10 Stage S batch (ADR-0048).
               "A11Y-03", "A11Y-04", "A11Y-05", "A11Y-06", "SEC-02",
               "STATE-04",
               # 2026-12-08 batch: agent run-state vocabulary.
               "STATE-05", "STATE-06", "STATE-07", "STATE-08",
               # 2026-12-09 batch: streaming announcement cadence.
               "STATE-09",
               "CRAFT-11", "CRAFT-12", "ACT-01"],
        )
        self.assertEqual(
            rules_registry.validate_registry(entries), [])

    def test_registry_enums_and_placeholders(self) -> None:
        entries = rules_registry.parse_registry(REGISTRY_TEXT)
        by_id = {entry.id: entry for entry in entries}
        placeholders = {
            entry_id for entry_id, entry in by_id.items()
            if entry.provenance == "placeholder"
        }
        # PERF-01、SEC-01 在 v2 离开 placeholder；I18N-01 在 v2 补入真实信号后离开。
        self.assertEqual(placeholders, set())
        for entry_id in placeholders:
            for key in rules_registry.APPLICABILITY_KEYS:
                self.assertTrue(
                    by_id[entry_id].fields.get(key, "").strip(),
                    f"{entry_id} missing {key}",
                )
        self.assertEqual(by_id["A11Y-01"].fields["authority"], "hard-constraint")
        self.assertEqual(by_id["SEC-01"].fields["authority"], "hard-constraint")

    def test_registry_enum_drift_is_caught(self) -> None:
        text = REGISTRY_TEXT.replace("status: advisory", "status: suggested", 1)
        errors = rules_registry.validate_registry(
            rules_registry.parse_registry(text))
        self.assertTrue(any("status" in error for error in errors))

    def test_registry_unknown_reference_is_caught(self) -> None:
        text = REGISTRY_TEXT.replace(
            "related: CRAFT-06@1", "related: CRAFT-99@1", 1)
        errors = rules_registry.validate_registry(
            rules_registry.parse_registry(text))
        self.assertTrue(
            any("unknown id CRAFT-99" in error for error in errors))

    def test_registry_version_pin_drift_is_caught(self) -> None:
        text = REGISTRY_TEXT.replace(
            "related: CRAFT-06@1", "related: CRAFT-06@2", 1)
        errors = rules_registry.validate_registry(
            rules_registry.parse_registry(text))
        self.assertTrue(
            any("pins CRAFT-06@2" in error for error in errors))


class RegistryErrorStructureTests(unittest.TestCase):
    """Review advisory R4: registry errors carry the structured face
    (rule/expected/actual/repair) while staying str-compatible so the
    historical consumers (validate.py prefix filter, join, substring
    tests) are unchanged."""

    def test_enum_error_carries_structured_fields(self) -> None:
        text = REGISTRY_TEXT.replace("status: advisory", "status: suggested", 1)
        errors = rules_registry.validate_registry(
            rules_registry.parse_registry(text))
        match = next(
            error for error in errors
            if isinstance(error, rules_registry.RegistryError)
            and error.rule == "CRAFT-01")
        self.assertIsInstance(match, rules_registry.RegistryError)
        self.assertIsInstance(match, str)  # str face preserved
        self.assertTrue(str(match).startswith("CRAFT-01:"))
        self.assertIn("advisory", match.expected)
        self.assertEqual(match.actual, "suggested")
        self.assertTrue(match.repair)

    def test_reference_error_carries_structured_fields(self) -> None:
        text = REGISTRY_TEXT.replace(
            "related: CRAFT-06@1", "related: CRAFT-99@1", 1)
        errors = rules_registry.validate_registry(
            rules_registry.parse_registry(text))
        match = next(
            error for error in errors if "unknown id CRAFT-99" in error)
        self.assertEqual(match.rule, "CRAFT-01")
        self.assertIn("registry id", match.expected)
        self.assertEqual(match.actual, "CRAFT-99")
        self.assertTrue(match.repair)

    def test_craft_row_errors_are_structured(self) -> None:
        entries = rules_registry.parse_registry(REGISTRY_TEXT)
        broken = (
            "| CRAFT-01@9 | applicable | - | hit | rendered | source "
            "| exception | fix |\n"
        )
        errors = rules_registry.validate_craft_rows(
            rules_registry.parse_craft_rows(broken), entries)
        pin = next(e for e in errors if "pinned version" in e)
        self.assertIsInstance(pin, rules_registry.RegistryError)
        self.assertEqual(pin.rule, "CRAFT-01@9")
        self.assertEqual(pin.expected, "CRAFT-01@1")
        self.assertTrue(pin.repair)

    def test_structured_dict_projection(self) -> None:
        text = REGISTRY_TEXT.replace(
            "version: 1", "version: 0", 1)
        errors = rules_registry.validate_registry(
            rules_registry.parse_registry(text))
        match = next(e for e in errors if "positive integer" in e)
        payload = match.to_dict()
        self.assertEqual(payload["rule"], "CRAFT-01")
        self.assertEqual(payload["actual"], "0")
        self.assertTrue(payload["repair"])


class SevenColumnRowTests(unittest.TestCase):
    ROW = ("| CRAFT-01@1 | applicable | - | hit | three equal primaries "
           "| three primary variants | no exception | keep one primary |")

    def test_valid_row_parses(self) -> None:
        rows = rules_registry.parse_craft_rows(self.ROW + "\n")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.entry_id, "CRAFT-01")
        self.assertEqual(row.applicability, "applicable")
        self.assertEqual(row.result, "hit")
        entries = rules_registry.parse_registry(REGISTRY_TEXT)
        self.assertEqual(
            rules_registry.validate_craft_rows(rows, entries), [])

    def test_blank_not_applicable_reason_rejected(self) -> None:
        row = ("| CRAFT-08@2 | not-applicable | - | - | - | - | - | - |")
        entries = rules_registry.parse_registry(REGISTRY_TEXT)
        errors = rules_registry.validate_craft_rows(
            rules_registry.parse_craft_rows(row + "\n"), entries)
        self.assertTrue(any("observable reason" in e for e in errors))

    def test_result_present_only_when_applicable(self) -> None:
        row = ("| CRAFT-08@2 | blocked | motion source missing | clear "
               "| - | - | - | - |")
        entries = rules_registry.parse_registry(REGISTRY_TEXT)
        errors = rules_registry.validate_craft_rows(
            rules_registry.parse_craft_rows(row + "\n"), entries)
        self.assertTrue(any("Result must be '-'" in e for e in errors))

    def test_unknown_registry_id_rejected(self) -> None:
        row = ("| CRAFT-99@1 | applicable | - | clear | rendered | source "
               "| none | - |")
        entries = rules_registry.parse_registry(REGISTRY_TEXT)
        errors = rules_registry.validate_craft_rows(
            rules_registry.parse_craft_rows(row + "\n"), entries)
        self.assertTrue(any("unknown registry id" in e for e in errors))

    def test_case_column_rows_parse(self) -> None:
        row = ("| case-a | CRAFT-02@1 | applicable | - | hit | cards "
               "| wrappers | rows | fix it |")
        rows = rules_registry.parse_craft_rows(row + "\n", with_case_column=True)
        self.assertEqual(rows[0].entry_id, "CRAFT-02")
        self.assertEqual(rows[0].result, "hit")


class RunProfileTests(unittest.TestCase):
    PROFILE = """# plan
<!-- run-profile: v1 -->

```yaml
tier: P2
criteria:
  - decided-fields: add-only
confirmed_by: user + 2026-08-14T09:30:00Z
skipped:
  - preview: adapter absent (G5 not triggered)
upgrades: []
```
"""

    def test_parses_tier_and_skips(self) -> None:
        profile = parse_run_profile(self.PROFILE)
        self.assertIsNotNone(profile)
        self.assertEqual(profile.version, 1)
        self.assertEqual(profile.tier, "P2")
        self.assertEqual(
            profile.skipped, (("preview", "adapter absent (G5 not triggered)"),))
        self.assertEqual(validate_run_profile(profile), [])

    def test_missing_block_is_reported(self) -> None:
        self.assertIsNone(parse_run_profile("# plan\nbody only\n"))
        self.assertTrue(validate_run_profile(None))

    def test_body_omission_stays_outside_profile_machine_validation(self) -> None:
        reason = "body omitted; inputs: spec.md sections L1/L2/L6 and handoff.md sections 1-3"
        text = self.PROFILE.replace("preview: adapter absent (G5 not triggered)", f"plan: {reason}")
        for tier in ("P1", "P2", "P3"):
            with self.subTest(tier=tier):
                profile = parse_run_profile(text.replace("tier: P2", f"tier: {tier}"))
                self.assertEqual(validate_run_profile(profile), [])
                self.assertEqual(profile.skipped, (("plan", reason),))
        self.assertIn("orchestrator's plan step", validate_run_profile(None)[0])

    def test_unversioned_marker_defaults_to_v1(self) -> None:
        profile = parse_run_profile(
            self.PROFILE.replace("run-profile: v1", "run-profile"))
        self.assertEqual(profile.version, 1)
        self.assertEqual(validate_run_profile(profile), [])

    def test_unsupported_marker_versions_are_rejected(self) -> None:
        for version in (2, 99):
            with self.subTest(version=version):
                profile = parse_run_profile(
                    self.PROFILE.replace("v1", f"v{version}", 1))
                errors = validate_run_profile(profile)
                self.assertTrue(any(
                    f"v{version}" in error and "unsupported" in error
                    for error in errors
                ))

    def test_invalid_tier_rejected(self) -> None:
        profile = parse_run_profile(
            self.PROFILE.replace("tier: P2", "tier: P9"))
        self.assertTrue(any("P1|P2|P3" in e for e in validate_run_profile(profile)))

    def test_skip_without_reason_rejected(self) -> None:
        profile = parse_run_profile(
            self.PROFILE.replace(
                "- preview: adapter absent (G5 not triggered)",
                "- preview:"))
        self.assertTrue(
            any("reason" in e for e in validate_run_profile(profile)))

    def test_fixture_plan_profile(self) -> None:
        profile = parse_run_profile(
            (FIXTURE_RUN / "plan.md").read_text(encoding="utf-8"))
        self.assertEqual(profile.tier, "P2")
        self.assertEqual(profile.skipped[0][0], "preview")
        self.assertEqual(validate_run_profile(profile), [])


class ShapingLogTests(unittest.TestCase):
    EVENTS = [
        {"event": "asked", "question_id": "Q1", "tier": "T1", "batch": 1,
         "text": "goal?", "impact": "l1.goal", "ts": "2026-08-14T09:00:00Z"},
        {"event": "assumption_staged", "field": "export.row_cap", "tier": "T1",
         "reason": "unanswered", "risk": "cap", "fallback": "50000",
         "ts": "2026-08-14T09:01:00Z"},
        {"event": "confirm_presented", "batch": "CP-C", "kind": "assumption",
         "items": ["export.row_cap"], "ts": "2026-08-14T09:02:00Z"},
    ]

    def test_closed_event_enum(self) -> None:
        text = "\n".join(json.dumps(e) for e in self.EVENTS) + "\n"
        self.assertEqual(len(parse_shaping_log(text)), 3)
        with self.assertRaises(Exception):
            parse_shaping_log('{"event": "exploded"}\n')

    def test_queue_derivation(self) -> None:
        queue = derive_queue(self.EVENTS)
        self.assertEqual(
            [q["question_id"] for q in queue["pending_questions"]], ["Q1"])
        self.assertEqual(
            [a["field"] for a in queue["staged_assumptions"]],
            ["export.row_cap"])
        self.assertEqual(len(queue["open_confirmations"]), 1)
        resolved = derive_queue(self.EVENTS + [
            {"event": "answered", "question_id": "Q1"},
            {"event": "item_confirmed", "batch": "CP-C",
             "field": "export.row_cap"},
        ])
        self.assertEqual(resolved["pending_questions"], [])
        self.assertEqual(resolved["staged_assumptions"], [])
        self.assertEqual(resolved["open_confirmations"], [])

    def test_partial_batch_confirmation_keeps_undecided_items(self) -> None:
        events = self.EVENTS + [
            {"event": "confirm_presented", "batch": "CP-D", "kind": "intent",
             "items": ["l1.goal", "l1.target_user", "l1.non_goals"]},
            {"event": "item_confirmed", "batch": "CP-D", "field": "l1.goal"},
        ]
        queue = derive_queue(events)
        self.assertEqual(len(queue["open_confirmations"]), 2)
        partial = queue["open_confirmations"][1]
        self.assertEqual(partial["batch"], "CP-D")
        self.assertEqual(partial["items"], ["l1.target_user", "l1.non_goals"])

    def test_batch_closes_only_after_every_item_decided(self) -> None:
        events = self.EVENTS + [
            {"event": "confirm_presented", "batch": "CP-D", "kind": "intent",
             "items": [{"field": "l1.goal", "value": "goal text"},
                       {"field": "l1.target_user", "value": "user text"},
                       {"field": "l1.non_goals", "value": "non-goal text"}]},
            {"event": "item_confirmed", "batch": "CP-D", "field": "l1.goal"},
            {"event": "item_rejected", "batch": "CP-D",
             "field": "l1.target_user"},
        ]
        queue = derive_queue(events)
        self.assertEqual(
            [b["items"] for b in queue["open_confirmations"] if
             b["batch"] == "CP-D"],
            [[{"field": "l1.non_goals", "value": "non-goal text"}]])
        closed = derive_queue(events + [
            {"event": "item_revised", "batch": "CP-D", "field": "l1.non_goals"},
        ])
        self.assertNotIn(
            "CP-D", [b["batch"] for b in closed["open_confirmations"]])

    def test_g9_rejects_unknown_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sd = Path(tmp) / "shaping"
            _write(sd / "shaping-log.jsonl", '{"event": "exploded"}\n')
            findings = check_g9(sd)
            self.assertTrue(
                any(f.rule_id == "G9.invalid_event" for f in findings))

    def test_g9_requires_projection_and_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sd = Path(tmp) / "shaping"
            log = "\n".join(
                json.dumps(e) for e in self.EVENTS
            ) + '\n{"event": "archived"}\n'
            _write(sd / "shaping-log.jsonl", log)
            findings = check_g9(sd)
            rules = {f.rule_id for f in findings}
            self.assertIn("G9.missing_projection", rules)
            self.assertIn("G9.missing_queue", rules)
            _write(sd / "queue.json", json.dumps(derive_queue(self.EVENTS)))
            rules = {f.rule_id for f in check_g9(sd)}
            self.assertNotIn("G9.missing_queue", rules)
            self.assertIn("G9.missing_projection", rules)

    def test_g9_accepts_fixture_session(self) -> None:
        findings = check_g9(
            FIXTURE_RUN / "shaping",
            project_dir=FIXTURE_RUN.parent / "project",
            run_dir=FIXTURE_RUN,
        )
        self.assertEqual(findings, [])


class SixBlockReportTests(unittest.TestCase):
    POINTBACK = """# pb

## Evidence ledger

```text
criterion: L6.1
required: proof
observed: evidence/a.png
result: pass
```

## Findings

```text
issue:    toast has no accessible name
source:   components
fix:      add role=alert
severity: S3
track:    cross-cutting
confidence: high
disposition: blocking
evidence:  evidence/a11y.json
rule:      A11Y-01@1
```

## Positive findings

```text
issue:    export loop completes in limit
source:   spec L6.1
fix:      none - positive
severity: S0
disposition: info
```

## Coverage statement

必审: primary path 4/4 complete
未审: mobile viewport (undeclared)

## Limitations statement

- no user-test evidence this run

## Verdict

**Pass.**

- closes: toast has no accessible name -> recirculate -> fix -> re-eval -> 0 blocking
"""

    def test_findings_parse_additional_fields(self) -> None:
        parsed = _findings(self.POINTBACK)
        self.assertEqual(len(parsed), 2)
        first = parsed[0]
        self.assertEqual(first["track"], ["cross-cutting"])
        self.assertEqual(first["disposition"], ["blocking"])
        self.assertEqual(first["rule"], ["A11Y-01@1"])
        self.assertEqual(first["severity"], ["S3"])

    def test_extra_field_only_block_is_not_a_finding(self) -> None:
        parsed = _findings("## Notes\n\ntrack: product\n")
        self.assertEqual(parsed, [])

    def test_coverage_gate_passes_on_six_block_shape(self) -> None:
        self.assertEqual(g11_coverage.check_coverage(self.POINTBACK), [])

    def test_coverage_gate_fires_when_unreviewed_list_missing(self) -> None:
        broken = self.POINTBACK.replace(
            "未审: mobile viewport (undeclared)", "extra: nothing")
        rules = {f.rule_id for f in g11_coverage.check_coverage(broken)}
        self.assertIn("G11.missing_unreviewed_list", rules)

    # T-160: English coverage markers are case-insensitive. proof5 actually wrote
    # "Exhaustive completion:" / "Explicit unreviewed list:" and the old parser
    # only matched lowercase; CJK markers and every missing-marker failure stay.
    PROOF5_COVERAGE = """## Coverage statement

Coverage level: sampled. Exhaustive completion: not achieved — only two of the ten spec-declared five-state cells have any rendered text evidence, and no readable/bound interaction record covers P1-P3. Unreviewed cells produce no pass contribution.

采样矩阵:
- main-list/initial: 未审 — default last-week view not captured; the bound a11y tree is an unknown-state feed view.
- main-list/loading: evidence/L6.1-status-round2.a11y.json — status-item progressbar and "导出中…" present; no busy/disabled export control appears in the tree.
- main-list/success: evidence/L6.1-status-round2.a11y.json — done entry link "导出 08-07~08-13 — 完成，查看结果" present.
- main-list/failure: 未审 — no error-state item plus retry capture.
- main-list/empty: 未审 — no non-white empty state plus CTA capture.
- export-dialog/initial: 未审 — no export-dialog capture exists.
- export-dialog/loading: 未审 — no busy dialog capture.
- export-dialog/success: 未审 — no download-done notice capture.
- export-dialog/failure: 未审 — no cap role=alert or failure-plus-retry capture.
- export-dialog/empty: 未审 — no disabled-entry capture.

Explicit unreviewed list: main-list initial/failure/empty; export-dialog initial/loading/success/failure/empty; viewer permission degradation; cap toast and retry; keyboard traversal and focus; color contrast; 200% text zoom; toast timing/live region; Fill styling source and token usage; dialog component semantics; preview seam log (preview/log.md absent).
"""

    def test_coverage_gate_accepts_proof5_capitalized_markers(self) -> None:
        self.assertEqual(
            g11_coverage.check_coverage(self.PROOF5_COVERAGE, required=True), []
        )

    def test_coverage_gate_accepts_uppercase_and_hyphenated_markers(self) -> None:
        text = (
            "## Coverage statement\n\n"
            "EXHAUSTIVE completion: done.\n"
            "MUST-REVIEW items: all.\n"
            "UNREVIEWED: none.\n"
        )
        self.assertEqual(g11_coverage.check_coverage(text, required=True), [])

    def test_coverage_gate_fires_when_capitalized_status_missing(self) -> None:
        text = (
            "## Coverage statement\n\n"
            "Completion: done.\n"
            "Unreviewed: none.\n"
        )
        rules = {f.rule_id for f in g11_coverage.check_coverage(text, required=True)}
        self.assertEqual(rules, {"G11.missing_exhaustive_status"})

    def test_coverage_gate_fires_when_capitalized_unreviewed_missing(self) -> None:
        text = (
            "## Coverage statement\n\n"
            "Exhaustive completion: done.\n"
            "Cells are tracked elsewhere.\n"
        )
        rules = {f.rule_id for f in g11_coverage.check_coverage(text, required=True)}
        self.assertEqual(rules, {"G11.missing_unreviewed_list"})

    def test_coverage_gate_skips_legacy_reports(self) -> None:
        legacy = "# pb\n\n## Evidence ledger\n\n(ledger rows only)\n"
        self.assertEqual(g11_coverage.check_coverage(legacy), [])
        rules = {
            f.rule_id for f in g11_coverage.check_coverage(legacy, required=True)
        }
        self.assertIn("G11.missing_coverage_block", rules)


class TextProjectionFixLineTests(unittest.TestCase):
    """Review advisory R4: the default text projection appends a ``fix:``
    continuation line whenever a finding carries repair guidance, so the
    text face is as actionable as ``--format json``. Historical FAIL/WARN
    line formats are untouched."""

    def test_error_with_repair_appends_fix_line(self) -> None:
        out = render_text([finding(
            "G11.missing_coverage_block",
            "G11 coverage: report must contain a '## Coverage statement' block",
            owner="point-back.md",
            expected="a Coverage statement block",
            actual="missing",
            repair="Record exhaustive-review completion, sampling, and the "
                   "explicit unreviewed list",
        )], [])
        lines = out.splitlines()
        self.assertEqual(lines[0], "RUN INVALID:")
        self.assertEqual(
            lines[1],
            "  FAIL  G11 coverage: report must contain a "
            "'## Coverage statement' block")
        self.assertEqual(
            lines[2],
            "        fix:  Record exhaustive-review completion, sampling, "
            "and the explicit unreviewed list")

    def test_warning_with_repair_appends_fix_line(self) -> None:
        out = render_text([], [finding(
            "G6.method_unusable_quarantined",
            "G6 method: human-subject evidence lacks population/ethics",
            owner="evidence/manifest.jsonl",
            expected="population + ethics on human-subject entries",
            actual="unusable entry quarantined",
            repair="Capture population and ethics, or drop the claim to the "
                   "evidence basis",
            severity="warning",
        )])
        self.assertIn("RUN OK", out)
        self.assertIn("  WARN  G6 method:", out)
        self.assertIn(
            "        fix:  Capture population and ethics", out)

    def test_finding_without_repair_has_no_fix_line(self) -> None:
        out = render_text([finding(
            "G1.missing_l6",
            "G1 spec: no L6 criteria",
            owner="spec.md",
            expected="an L6 block",
            actual="missing",
            repair="",
        )], [])
        self.assertNotIn("fix:", out)
        self.assertIn("  FAIL  G1 spec: no L6 criteria", out)

    def test_g11_findings_render_their_repair_in_text(self) -> None:
        legacy = "# pb\n\n## Evidence ledger\n\n(ledger rows only)\n"
        findings = g11_coverage.check_coverage(legacy, required=True)
        self.assertTrue(findings)
        out = render_text(findings, [])
        for item in findings:
            self.assertIn(f"  FAIL  {item.message}", out)
            if item.repair:
                self.assertIn(f"        fix:  {item.repair}", out)


class SeverityAxisTests(unittest.TestCase):
    """vNext S5 rewrote the alias-period expectations: the legacy values are
    now structural errors (vnext-prototype Q5=B, two-stage migration)."""

    def test_axis_mapping(self) -> None:
        for value in ("S3", "S2", "S1", "S0"):
            self.assertEqual(severity_axis(value), value)
        self.assertIsNone(severity_axis("critical"))

    def _probe(self, severity: str, disposition: str = "") -> list:
        block = (
            "issue:    probe finding\n"
            "source:   components\n"
            "fix:      fix it\n"
            f"severity: {severity}\n"
        )
        if disposition:
            block += f"disposition: {disposition}\n"
        text = (
            "# pb\n\n## Findings\n\n```text\n" + block + "```\n\n"
            "## Verdict\n\n**Recirculate.**\n"
        )
        return [f.rule_id for f in check_pointback(text, 0)]

    def test_new_axis_values_are_legal(self) -> None:
        for severity in ("S3", "S2", "S1", "S0"):
            rules = self._probe(severity)
            self.assertNotIn("G2.finding_invalid_severity", rules,
                             f"{severity} must be legal")

    def test_legacy_alias_values_are_rejected(self) -> None:
        # vNext S5 (issue #40): the alias period ended — the legacy
        # spellings are structural errors, not silent aliases any more.
        for severity in ("high (blocking)", "high", "med", "low"):
            rules = self._probe(severity)
            self.assertIn("G2.finding_invalid_severity", rules,
                          f"{severity} must be rejected after alias removal")

    def test_invalid_severity_rejected(self) -> None:
        self.assertIn(
            "G2.finding_invalid_severity", self._probe("critical"))

    def test_new_axis_s3_requires_disposition(self) -> None:
        self.assertIn("G2.s3_needs_disposition", self._probe("S3"))
        self.assertNotIn(
            "G2.s3_needs_disposition", self._probe("S3", "blocking"))
        # no legacy spelling carries blocking meaning any more — a removed
        # alias must not resurrect the old G4 closure behaviour either
        rules = self._probe("high (blocking)")
        self.assertIn("G2.finding_invalid_severity", rules)
        self.assertNotIn("G4.missing_closure_trail", rules)

    def test_disposition_enum_validated(self) -> None:
        self.assertIn(
            "G2.finding_invalid_disposition", self._probe("S2", "urgent"))


class G1DeepeningTests(unittest.TestCase):
    LEGACY = (
        "# spec\n\n## L1\n- a\n\n## L2\n- b\n\n## L3\n- c\n\n## L4\n- d\n"
        "\n## L5\n- e\n\n## L6\n- Given a When b Then c\n"
    )
    DEEP = (
        "<!-- spec-schema: 2 -->\n\n# spec\n\n## L1\n- a\n\n"
        "## L2\n\n### Page duties\n\n| Page | Duty |\n| --- | --- |\n"
        "| main | duty one |\n\n"
        "## L3\n\n### Paths\n\n| Path | Steps |\n| --- | --- |\n"
        "| P1 | main -> done |\n\n## L4\n- d\n\n"
        "## L5\n\n### Five-state matrix\n\n"
        "| Page | initial | loading | success | failure | empty |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        "| main | yes | yes | yes | yes | yes |\n\n"
        "## L6\n- Given a When b Then c (path: P1)\n"
    )

    def test_legacy_spec_not_deepened(self) -> None:
        self.assertEqual(check_spec(self.LEGACY), [])

    def test_deepened_spec_passes(self) -> None:
        self.assertEqual(check_spec(self.DEEP), [])

    def test_deepened_missing_matrix_fails(self) -> None:
        text = self.DEEP.replace(
            "| Page | initial | loading | success | failure | empty |",
            "| Foo | Bar |")
        rules = {f.rule_id for f in check_spec(text)}
        self.assertIn("G1.deep_l5_matrix", rules)

    def test_deepened_blank_state_cell_fails(self) -> None:
        text = self.DEEP.replace(
            "| main | yes | yes | yes | yes | yes |",
            "| main | yes | yes | yes | yes |  |")
        rules = {f.rule_id for f in check_spec(text)}
        self.assertIn("G1.deep_l5_state", rules)

    def test_deepened_unknown_path_reference_fails(self) -> None:
        text = self.DEEP.replace("(path: P1)", "(path: P9)")
        rules = {f.rule_id for f in check_spec(text)}
        self.assertIn("G1.deep_l6_path_unknown", rules)

    def test_deepened_l6_without_path_reference_fails(self) -> None:
        text = self.DEEP.replace("(path: P1)", "")
        rules = {f.rule_id for f in check_spec(text)}
        self.assertIn("G1.deep_l6_path_ref", rules)

    def test_deepened_fullwidth_paren_path_reference_passes(self) -> None:
        text = self.DEEP.replace("(path: P1)", "（path: P1）")
        self.assertEqual(check_spec(text), [])

    def test_fixture_spec_passes_deepened(self) -> None:
        self.assertEqual(
            check_spec((FIXTURE_RUN / "spec.md").read_text(encoding="utf-8")),
            [])


class FixtureRunGateTests(unittest.TestCase):
    """Exit criterion 2: the fixture run clears the whole chain to Pass."""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        root = Path(self._temp.name)
        self.run_dir = copy_current_run(FIXTURE_RUN, root / "run")
        shutil.copytree(FIXTURE_RUN.parent / "project", root / "project")

    def _validate(self, *extra: str) -> subprocess.CompletedProcess[str]:
        run_dir = self.run_dir
        return subprocess.run(
            [
                sys.executable,
                str(PKG / "scripts" / "validate_run.py"),
                str(run_dir / "spec.md"),
                str(run_dir / "point-back.md"),
                "--evidence-dir", str(run_dir / "evidence"),
                "--run-root", str(run_dir),
                "--contract-project", str(run_dir.parent / "project"),
                "--contract-run", str(run_dir),
                "--shaping-dir", str(run_dir / "shaping"),
                *extra,
            ],
            capture_output=True, text=True, check=False,
            encoding="utf-8", errors="replace",
        )

    def test_unsupported_profile_version_fails_production_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run"
            shutil.copytree(FIXTURE_RUN, run)
            shutil.copytree(FIXTURE_RUN.parent / "project", Path(tmp) / "project")
            plan = run / "plan.md"
            plan.write_text(
                plan.read_text(encoding="utf-8").replace(
                    "run-profile: v1", "run-profile: v99", 1
                ),
                encoding="utf-8",
            )
            result = subprocess.run(
                [
                    sys.executable,
                    str(PKG / "scripts" / "validate_run.py"),
                    str(run / "spec.md"),
                    str(run / "point-back.md"),
                    "--evidence-dir", str(run / "evidence"),
                    "--run-root", str(run),
                    "--contract-project", str(Path(tmp) / "project"),
                    "--contract-run", str(run),
                    "--shaping-dir", str(run / "shaping"),
                ],
                capture_output=True, text=True, check=False,
            encoding="utf-8", errors="replace",
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("run-profile invalid", result.stdout)
            self.assertIn("v99", result.stdout)


    def test_strict_mode_also_passes(self) -> None:
        result = self._validate("--require-evidence", "--require-coverage")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_g9_breaks_when_queue_drifts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run"
            sd = run / "shaping"
            for name in ("shaping-log.jsonl", "queue.json"):
                _write(sd / name,
                       (FIXTURE_RUN / "shaping" / name).read_text(encoding="utf-8"))
            queue = json.loads((sd / "queue.json").read_text(encoding="utf-8"))
            queue["pending_questions"] = [{"question_id": "Q9"}]
            _write(sd / "queue.json", json.dumps(queue, ensure_ascii=False))
            result = subprocess.run(
                [sys.executable,
                 str(PKG / "scripts" / "validate_run.py"),
                 str(FIXTURE_RUN / "spec.md"),
                 str(FIXTURE_RUN / "point-back.md"),
                 "--shaping-dir", str(sd)],
                capture_output=True, text=True, check=False,
            encoding="utf-8", errors="replace",
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("G9", result.stdout)


if __name__ == "__main__":
    unittest.main()
