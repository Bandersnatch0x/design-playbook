"""G5 preview-confirm gate (ADR-0023).

Conditional: if preview occurred, require a confirmed record whose
``report_ref`` matches the current decision report (when provided). Rules
are projected from the bundled Preview integrity snapshot (C1 / ADR-0004);
this module owns G5 diagnostics, never integrity rules.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# One import seam (ADR-0022): package root on sys.path once, then absolute
# design_playbook.* imports below. No per-runtime sys.path adapters.
_PKG_ROOT = Path(__file__).resolve().parent.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from design_playbook.scripts._diagnostics import Finding, finding  # noqa: E402
from design_playbook.mcp.preview import ledger  # noqa: E402
from design_playbook.mcp.preview.integrity import (  # noqa: E402
    ConfirmRecord,
    PreviewSnapshot,
    confirm_name,
    inspect_preview,
    prototype_name,
)
# The resolution rule is shared with the preview transaction: the same run
# must resolve the same ref the same way in the gate and in the shell.
from design_playbook.mcp.preview.report_ref import resolve_report_path  # noqa: E402


def _g5_no_valid_reason(current: tuple[ConfirmRecord, ...]) -> list[Finding]:
    """Explain invalid current confirms without owning integrity rules."""
    confirmed = [
        record for record in current
        if isinstance(record.data, dict) and record.data.get("confirmed") is True
    ]
    if not confirmed:
        return [finding(
            "G5.no_confirmed",
            "G5 preview: preview occurred but no confirm-round-*.json with "
            "confirmed=true",
            owner="preview/",
            expected="confirm-round-*.json with confirmed=true",
            actual="no valid confirmed record in current round",
            repair="Complete preview* HITL and write a confirmed confirm-round",
        )]
    record = confirmed[0]
    data = record.data
    assert isinstance(data, dict)
    if data.get("floor_pass") is not True:
        reason = data.get("floor_failure") or "no floor_pass=true"
        return [finding(
            "G5.floor_fail",
            f"G5 preview: confirmed record {record.path.name} failed feedback floor: "
            f"{reason}",
            owner=f"preview/{record.path.name}",
            expected="floor_pass=true on confirmed record",
            actual=str(reason),
            repair="Revise with substantive feedback and re-confirm",
        )]
    if data.get("aborted") is True:
        return [finding(
            "G5.aborted",
            f"G5 preview: confirmed record {record.path.name} is aborted; an aborted "
            "round cannot satisfy the preview gate",
            owner=f"preview/{record.path.name}",
            expected="non-aborted confirmed record",
            actual="aborted=true",
            repair="Start a new preview round and confirm it",
        )]
    return [finding(
        "G5.invalid_confirm",
        f"G5 preview: confirmed record {record.path.name} is not a valid confirm",
        owner=f"preview/{record.path.name}",
        expected="confirmed=true and floor_pass=true",
        actual=record.path.name,
        repair="Rewrite confirm-round with a valid confirm payload",
    )]


def _g5_fact_findings(snapshot: PreviewSnapshot) -> list[Finding]:
    """Project host-neutral Preview integrity facts into G5 diagnostics."""
    for fact in snapshot.facts:
        owner = f"preview/{fact.path.name}" if fact.path is not None else "preview/"
        if fact.code == "preview_unreadable":
            return [finding(
                "G5.preview_unreadable",
                f"G5 preview: cannot read preview dir: {fact.detail}",
                owner="preview/",
                expected="readable preview directory",
                actual=fact.detail,
                repair="Fix preview directory permissions or path",
            )]
        if fact.code == "invalid_confirm_record":
            return [finding(
                "G5.invalid_confirm_record",
                f"G5 preview: {fact.detail}",
                owner=owner,
                expected="valid confirm-round JSON object",
                actual=fact.detail,
                repair="Rewrite the confirm record as valid JSON",
            )]
        if fact.code == "confirm_not_object":
            return [finding(
                "G5.confirm_not_object",
                f"G5 preview: {fact.detail}",
                owner=owner,
                expected="JSON object",
                actual=fact.actual,
                repair="Rewrite confirm-round as a JSON object",
            )]
        if fact.code == "missing_hash":
            return [finding(
                "G5.missing_hash",
                "G5 preview: confirmed record missing prototype_html_hash "
                "(pre-0.4.4 record or hand-written — re-run preview*)",
                owner="preview/",
                expected="prototype_html_hash on confirmed record",
                actual="missing",
                repair="Re-run preview* so the adapter writes the hash",
            )]
        if fact.code == "missing_prototype":
            return [finding(
                "G5.missing_prototype",
                "G5 preview: confirmed record carries prototype_html_hash but "
                "its prototype html is missing",
                owner="preview/",
                expected="preview/round-<n>.html on disk",
                actual="prototype html missing or outside preview/",
                repair="Restore the prototype html or re-run preview*",
            )]
        if fact.code == "hash_mismatch":
            round_name = (
                prototype_name(snapshot.current_round)
                if snapshot.current_round is not None else "preview/"
            )
            return [finding(
                "G5.hash_mismatch",
                "G5 preview: confirmed record prototype_html_hash mismatch "
                "(prototype altered after confirm)",
                owner=round_name,
                expected=fact.expected,
                actual=fact.actual,
                repair="Re-confirm after prototype changes, or restore the confirmed html",
            )]
    return []


def check_preview(
        preview_dir: Path | None,
        decision_report: Path | None,
        snapshot: PreviewSnapshot | None = None) -> list[Finding]:
    """G5 conditional gate projected from one Preview integrity snapshot."""
    if preview_dir is None:
        return []
    snapshot = snapshot or inspect_preview(preview_dir)
    ledger_rounds = ledger.rounds_for(preview_dir)
    if not snapshot.occurred and not ledger_rounds:
        return []
    # Union check: every registered round must still have on-disk artifacts. A
    # round registered in the run-external ledger but absent from preview/
    # means records were moved, renamed or deleted, an observable INVALID and
    # never a pass.
    orphans = [r for r in ledger_rounds if r not in snapshot.rounds]
    if orphans:
        return [finding(
            "G5.ledger_orphan_round",
            "G5 preview: round record(s) registered outside the run tree are "
            f"missing from preview/ (moved, renamed, or deleted): rounds "
            f"{', '.join(str(r) for r in orphans)}",
            owner="preview/",
            expected="preview/ round artifacts for every registered round",
            actual="run-external ledger has rounds with no preview/ artifacts",
            repair="Restore the moved/deleted preview records, or re-run the "
                   "affected rounds and confirm them; moving/renaming/deleting "
                   "preview records is a prohibited gate-bypass attempt",
        )]

    fact_findings = _g5_fact_findings(snapshot)
    scene_set_current = snapshot.scene_set_current
    if (
        scene_set_current is not None
        and scene_set_current.get("recordedValidity") != "valid"
    ):
        # F-SEC-01: a scene-set confirm is only valid when the owner's reader
        # accepts it. The integrity projection has already run
        # transaction.load_scene_set_confirm; do not let a raw confirm file
        # with confirmed=true/floor_pass=true stand in for it.
        return [finding(
            "G5.invalid_confirm_record",
            "G5 preview: the latest scene-set round's decision/confirm/log "
            "chain is invalid; the confirm record is missing, incomplete, or "
            "does not match the canonical log block",
            owner=f"preview/scene-set-round-{snapshot.current_round}.json",
            expected=(
                "valid scene-set decision entry, owner-recomputed confirm "
                "record and canonical log block"
            ),
            actual="scene-set record invalid",
            repair=(
                "Re-run the scene-set preview transaction round or restore "
                "its decision, confirm and log artifacts"
            ),
        )]
    if scene_set_current is not None:
        # ADR-0051: the scene-set increment adds "current scene binding
        # valid" and "inspection coverage complete". A known drift or an
        # unobservable live route is not a current confirmation (P-06b).
        current_validity = scene_set_current.get("currentValidity")
        owner = f"preview/scene-set-round-{snapshot.current_round}.json"
        if current_validity == "stale":
            return [finding(
                "G5.scene_set_stale",
                "G5 preview: a recorded scene-set source no longer matches "
                "the current source; the confirmation is not current",
                owner=owner,
                expected="every recorded source observable and unchanged",
                actual="a recorded source changed",
                repair=(
                    "Re-observe the sources in a new round and confirm that "
                    "round; do not present the old record as current"
                ),
            )]
        if current_validity == "unknown":
            # S-06: the closed-service gate validates the fixed artifacts and
            # never opens a network request or starts the live host. A live
            # route's current validity is therefore unknown by construction;
            # the recorded round still passes as the fixed artifact it is,
            # and only a known drift (stale) fails below.
            pass
        if scene_set_current.get("missingSceneIds"):
            return [finding(
                "G5.scene_set_coverage",
                "G5 preview: the confirmed scene-set record reports missing "
                "required scenes: "
                + ", ".join(scene_set_current["missingSceneIds"]),
                owner=owner,
                expected="every required scene checked",
                actual="missing: "
                + ", ".join(scene_set_current["missingSceneIds"]),
                repair="Re-run the round and mark every required scene checked",
            )]
        if scene_set_current.get("selectionPending"):
            return [finding(
                "G5.scene_set_selection",
                "G5 preview: the scene-set confirmation has no selected "
                "direction; a pending selection cannot satisfy G5",
                owner=owner,
                expected="selected direction with complete required coverage",
                actual="selectionPending=true",
                repair="Select a direction, check its scenes and confirm again",
            )]
    if fact_findings and fact_findings[0].rule_id in {
        "G5.preview_unreadable",
        "G5.invalid_confirm_record",
        "G5.confirm_not_object",
    }:
        return fact_findings

    current = snapshot.current_confirms
    latest = snapshot.current_round
    if not current:
        if latest is not None:
            return [finding(
                "G5.stale_round",
                f"G5 preview: latest round {latest} has no "
                f"{confirm_name(latest)} (stale confirmation; only an "
                f"older round may be confirmed)",
                owner="preview/",
                expected=confirm_name(latest),
                actual="stale older confirm only",
                repair=f"Confirm the latest round ({latest})",
            )]
        return [finding(
            "G5.no_confirmed",
            "G5 preview: preview occurred but no confirm-round-*.json with "
            "confirmed=true",
            owner="preview/",
            expected="confirm-round-*.json with confirmed=true",
            actual="none",
            repair="Complete preview* HITL and write a confirmed confirm-round",
        )]

    true_confirms = tuple(record for record in current if record.valid)
    if not true_confirms:
        return _g5_no_valid_reason(current)
    if fact_findings:
        return fact_findings

    wanted: Path | None = None
    if decision_report is not None:
        try:
            wanted = decision_report.resolve()
        except OSError as exc:
            return [finding(
                "G5.decision_report_unresolvable",
                f"G5 preview: cannot resolve --decision-report: {exc}",
                owner="--decision-report",
                expected="resolvable decision report path",
                actual=str(exc),
                repair="Pass a resolvable --decision-report path",
            )]
        if not wanted.is_file():
            return [finding(
                "G5.decision_report_missing",
                f"G5 preview: --decision-report does not exist: "
                f"{decision_report}",
                owner="--decision-report",
                expected="existing decision report file",
                actual=str(decision_report),
                repair="Create the decision report or fix the path",
            )]

    for record in true_confirms:
        data = record.data
        assert isinstance(data, dict)
        ref = data.get("report_ref")
        if not isinstance(ref, str) or not ref.strip():
            continue
        resolved = resolve_report_path(
            ref.strip(), preview_dir=preview_dir, decision_report=decision_report
        )
        if resolved is None:
            continue
        if wanted is None or resolved == wanted:
            return []

    if wanted is not None:
        return [finding(
            "G5.report_ref_mismatch",
            "G5 preview: no confirmed record whose report_ref matches "
            f"--decision-report ({wanted.name})",
            owner="preview/",
            expected=f"report_ref resolving to {wanted.name}",
            actual="no matching confirmed record",
            repair="Confirm against the current decision report",
        )]
    return [finding(
        "G5.report_ref_unresolved",
        "G5 preview: confirmed record report_ref does not resolve to an "
        "existing decision report",
        owner="preview/",
        expected="report_ref to an existing decision report",
        actual="unresolved report_ref",
        repair="Fix report_ref or restore the decision report file",
    )]


def main(argv: list[str]) -> int:
    """Single-gate CLI (left-shifted validation, spec 2026-09-22 D3)."""
    parser = argparse.ArgumentParser(
        prog="g5_preview.py",
        description="G5 preview-integrity gate: the latest preview round has "
                    "a confirmed record matching the current decision report "
                    "and prototype hash.",
    )
    parser.add_argument(
        "preview_dir",
        help="path to the run's preview directory "
             "`.scratch/<run>/preview/` (the one with confirm-round-*.json)",
    )
    parser.add_argument(
        "--decision-report",
        default=None,
        help="path to decision-report.md (default: sibling of preview/)",
    )
    args = parser.parse_args(argv[1:])
    preview_dir = Path(args.preview_dir)
    if not preview_dir.is_dir():
        print(
            f"G5 INVALID: {preview_dir} is not a directory — pass the run's "
            f"preview directory `.scratch/<run>/preview/`",
            file=sys.stderr,
        )
        return 2
    if not any(preview_dir.glob("round-*.html")) and not any(
        preview_dir.glob("confirm-round-*.json")
    ):
        print(
            f"G5 INVALID: {preview_dir} holds no round-*.html / "
            f"confirm-round-*.json — pass the run's preview directory "
            f"`.scratch/<run>/preview/`",
            file=sys.stderr,
        )
        return 2
    # An explicitly passed --decision-report goes through verbatim: a missing
    # file must surface as G5.decision_report_missing (matching validate_run),
    # never be swallowed to None. Only the default sibling may fall back.
    if args.decision_report:
        report: Path | None = Path(args.decision_report)
    else:
        sibling = preview_dir.parent / "decision-report.md"
        report = sibling if sibling.is_file() else None
    findings = check_preview(preview_dir, report)
    if not findings:
        print("G5 OK: preview confirmation satisfies the integrity gate")
        return 0
    print("G5 INVALID:")
    for item in findings:
        print(f"  FAIL  {item.message}")
    return 1


if __name__ == "__main__":
    for _candidate in Path(__file__).resolve().parents:
        if (_candidate / "design_playbook.py").is_file():
            sys.path.insert(0, str(_candidate))
            break
    from design_playbook.scripts.stdio_encoding import configure_piped_utf8

    configure_piped_utf8()
    sys.exit(main(sys.argv))
