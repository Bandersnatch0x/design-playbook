"""Durable Preview decision authority and artifact transaction.

Browser collectors return authenticated submission data. This module owns one
Preview decision end to end: request preparation (criteria, prototype
resolution, the ADR-0008 floor self-check), binding, choice authority, commit,
recovery, projections, result construction, and the record IO those write.
The lock machinery lives in locking.py and the error vocabulary in
transaction_errors.py; both are imported into this namespace and re-exported
from here, so every current importer of `transaction` keeps working unchanged.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Protocol

from design_playbook.mcp.preview import ledger
from design_playbook.mcp.preview import scene_set
from design_playbook.mcp.preview.control import _format_feedback
from design_playbook.mcp.preview.i18n import CONFIRM_LABELS, SKIP_LABELS
from design_playbook.mcp.preview.live_route import (
    observe_route,
    observe_visual_source,
    validate_live_route_url,
)
from design_playbook.mcp.preview.visual_handoff import build_agent_handoff
from design_playbook.mcp.preview.visual_batch import (
    VisualBatchError,
    has_effective_visual_edits,
    normalize_visual_batch,
)
from design_playbook.mcp.preview.integrity import (
    _MISSING,
    binding_equivalent,
    compute_binding_digest,
    confirm_name,
    decision_name,
    evaluate_feedback_floor,
    prototype_html_digest,
    prototype_name,
)
from design_playbook.mcp.util import now_iso as _now_iso
from design_playbook.mcp.preview.report_ref import resolve_criteria
# Re-exports: the error vocabulary and the lock machinery. The importers below
# and the tests that patch these targets keep going through this module, so the
# names are bound here rather than reached through their modules.
from design_playbook.mcp.preview.transaction_errors import (  # noqa: F401
    ConfirmRecordError,
    DirectoryLockError,
    PreviewTransactionError,
    TransactionConflict,
)
from design_playbook.mcp.preview.locking import (  # noqa: F401
    _REPLACE_RETRY_ATTEMPTS,
    _REPLACE_RETRY_SECONDS,
    DIRECTORY_LOCK_HEARTBEAT_SECONDS,
    DIRECTORY_LOCK_POLL_SECONDS,
    DIRECTORY_LOCK_STALE_SECONDS,
    DIRECTORY_LOCK_TIMEOUT_SECONDS,
    LOCK_HEARTBEAT_SECONDS,
    LOCK_STALE_SECONDS,
    PROJECTION_LOCK_NAME,
    _claim_stale_lock,
    _directory_lock_is_stale,
    _lock_metadata,
    _lock_owner,
    _release_lock_guard,
    _round_lock,
    _try_acquire_directory_lease,
    _try_lock_guard,
    atomic_write,
    directory_lock,
)


ENTRY_SCHEMA_VERSION = 1


def json_text(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"

def load_entry(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise TransactionConflict(
            f"round decision metadata is unreadable; use next round: {path}",
            retryable=False, round_n=_round_from_path(path), decision_id="",
            artifact=str(path),
        ) from exc
    required = {
        "schema_version", "decision_id", "timestamp", "binding", "outcome"
    }
    round_n = _round_from_path(path)
    binding = entry.get("binding") if isinstance(entry, dict) else None
    outcome = entry.get("outcome") if isinstance(entry, dict) else None
    prototype_mode = entry.get("prototype_mode") if isinstance(entry, dict) else None
    prototype_path = entry.get("prototype_path") if isinstance(entry, dict) else None
    binding_valid = False
    if isinstance(binding, dict):
        try:
            # Rebuild against the same era the record was written in: a
            # missing route_url (pre-live-route record) stays absent from the
            # canonical bytes and from the strict equality check, while an
            # explicit value — including "" — is required to match exactly.
            expected = compute_binding_digest(
                round_n=round_n,
                prototype_html_hash=binding["prototype_html_hash"],
                report_ref=binding["report_ref"], summary=binding["summary"],
                options=binding["options"],
                route_url=binding.get("route_url", _MISSING),
            )
            binding_valid = binding == expected
        except (KeyError, TypeError):
            binding_valid = False
    if (
        not isinstance(entry, dict)
        or entry.get("schema_version") != ENTRY_SCHEMA_VERSION
        or not required.issubset(entry)
        or not isinstance(entry.get("decision_id"), str)
        or not entry["decision_id"]
        or not isinstance(entry.get("timestamp"), str)
        or not binding_valid
        or not isinstance(outcome, dict)
        or not isinstance(outcome.get("selected_options"), list)
        or not isinstance(outcome.get("anchors"), list)
        or not isinstance(outcome.get("feedback"), str)
        or not isinstance(outcome.get("confirmed"), bool)
        or not isinstance(outcome.get("user_confirmed"), bool)
        or not isinstance(outcome.get("floor_pass"), bool)
        or not isinstance(outcome.get("aborted"), bool)
        or prototype_mode not in (None, "html", "path")
        or prototype_mode == "path" and (
            not isinstance(prototype_path, str) or not prototype_path.strip()
        )
    ):
        raise TransactionConflict(
            f"round decision metadata is invalid; use next round: {path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(path),
        )
    return entry

def _round_from_path(path: Path) -> int:
    try:
        return int(path.stem.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return 0

def _confirm_record(entry: dict[str, Any]) -> dict[str, Any]:
    binding = entry["binding"]
    outcome = entry["outcome"]
    record: dict[str, Any] = {
        "round": binding["round"],
        "report_ref": binding["report_ref"],
        "confirmed": outcome["confirmed"],
        "floor_pass": outcome["floor_pass"],
        "selected_options": outcome["selected_options"],
        "feedback": outcome["feedback"],
        "timestamp": entry["timestamp"],
        "prototype_path": f"preview/{prototype_name(binding['round'])}",
        "prototype_html_hash": binding["prototype_html_hash"],
        "decision_id": entry["decision_id"],
    }
    if outcome.get("floor_failure"):
        record["floor_failure"] = outcome["floor_failure"]
    if outcome.get("criteria_review"):
        record["criteria_review"] = list(outcome["criteria_review"])
    if outcome.get("visual_edits"):
        record["visual_edits"] = dict(outcome["visual_edits"])
    if outcome.get("visual_edits_error"):
        record["visual_edits_error"] = str(outcome["visual_edits_error"])
    if outcome.get("visual_handoff"):
        record["visual_handoff"] = dict(outcome["visual_handoff"])
    return record

def load_confirm_for_entry(
    preview_dir: Path, entry: dict[str, Any], *, allow_legacy: bool = True,
) -> dict[str, Any] | None:
    binding = entry["binding"]
    outcome = entry["outcome"]
    round_n = int(binding["round"])
    path = preview_dir / confirm_name(round_n)
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConfirmRecordError(f"confirm record unreadable: {path}") from exc
    if not isinstance(record, dict):
        raise ConfirmRecordError(f"confirm record invalid: {path}")
    expected = _confirm_record(entry)
    if "decision_id" not in record:
        if not allow_legacy:
            raise ConfirmRecordError(f"legacy confirm record is invalid: {path}")
        del expected["decision_id"]
    elif not isinstance(record.get("decision_id"), str):
        raise ConfirmRecordError(f"confirm record invalid: {path}")
    elif record["decision_id"] != entry["decision_id"]:
        raise ConfirmRecordError(f"confirm decision mismatch: {path}")
    if not outcome.get("user_confirmed"):
        raise ConfirmRecordError(f"confirm record is unexpected: {path}")
    if record != expected:
        raise ConfirmRecordError(f"confirm record invalid: {path}")
    return record

SCENE_SET_ENTRY_SCHEMA_VERSION = 2
SCENE_SET_SNAPSHOT_SCHEMA_VERSION = 1


def scene_set_snapshot_name(round_n: int) -> str:
    return f"scene-set-round-{round_n}.json"


def load_scene_set_entry(path: Path) -> dict[str, Any] | None:
    """Read one schema-v2 scene-set decision entry.

    The frozen ``load_entry``/``valid_entries`` pair deliberately stays v1-only
    (ADR-0027): this reader exists only for transaction internals and the
    collection readers, never for the versions compatibility seam.
    """
    if not path.is_file():
        return None
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise TransactionConflict(
            f"round decision metadata is unreadable; use next round: {path}",
            retryable=False, round_n=_round_from_path(path), decision_id="",
            artifact=str(path),
        ) from exc
    round_n = _round_from_path(path)
    binding = entry.get("binding") if isinstance(entry, dict) else None
    scene = entry.get("scene_set") if isinstance(entry, dict) else None
    binding_valid = False
    if isinstance(binding, dict):
        try:
            expected = compute_binding_digest(
                round_n=round_n,
                prototype_html_hash=binding["prototype_html_hash"],
                report_ref=binding["report_ref"], summary=binding["summary"],
                options=binding["options"],
                route_url=binding.get("route_url", _MISSING),
                set_digest=binding.get("set_digest", _MISSING),
            )
            binding_valid = binding == expected
        except (KeyError, TypeError):
            binding_valid = False
    scene_valid = (
        isinstance(scene, dict)
        and scene.get("schemaVersion") == 1
        and isinstance(scene.get("snapshot"), dict)
        and isinstance(scene.get("submission"), dict)
        and isinstance(scene.get("result"), dict)
        and scene["result"].get("schemaVersion") == 1
    )
    outcome = entry.get("outcome") if isinstance(entry, dict) else None
    if (
        not isinstance(entry, dict)
        or entry.get("schema_version") != SCENE_SET_ENTRY_SCHEMA_VERSION
        or not isinstance(entry.get("decision_id"), str)
        or not entry["decision_id"]
        or not isinstance(entry.get("timestamp"), str)
        or not binding_valid
        or not scene_valid
        or not isinstance(outcome, dict)
        or not isinstance(outcome.get("selected_options"), list)
        or not isinstance(outcome.get("feedback"), str)
        or not isinstance(outcome.get("confirmed"), bool)
        or not isinstance(outcome.get("user_confirmed"), bool)
        or not isinstance(outcome.get("floor_pass"), bool)
        or not isinstance(outcome.get("aborted"), bool)
    ):
        raise TransactionConflict(
            f"round decision metadata is invalid; use next round: {path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(path),
        )
    result_binding = scene["result"].get("binding")
    if (
        not isinstance(result_binding, dict)
        or result_binding.get("round") != round_n
    ):
        raise TransactionConflict(
            f"round decision metadata is invalid; use next round: {path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(path),
        )
    try:
        # Deep, declaration-bound validation: the entry is a durable record
        # and recovery may rebuild projections from it, so a result whose
        # facts disagree with its own frozen snapshot must fail closed here
        # rather than be accepted or rewritten (F15/S-07).
        entry_snapshot = scene_set.validate_scene_set_snapshot(
            scene["snapshot"], expected_round=round_n
        )
        if entry_snapshot["setDigest"] != binding.get("set_digest"):
            raise TransactionConflict(
                f"round decision metadata is invalid; use next round: {path}",
                retryable=False, round_n=round_n, decision_id="",
                artifact=str(path),
            )
        scene_set.validate_scene_set_result(
            scene["result"], expected_round=round_n,
            declaration=entry_snapshot["declaration"],
            sources=entry_snapshot["sources"],
        )
    except scene_set.SceneSetReadError as exc:
        raise TransactionConflict(
            f"round decision metadata is invalid; use next round: {path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(path),
        ) from exc
    if scene.get("setDigest") != binding.get("set_digest"):
        raise TransactionConflict(
            f"round decision metadata is invalid; use next round: {path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(path),
        )
    _reconcile_entry_with_canonical_log(
        path, entry, round_n, entry_snapshot,
    )
    if outcome.get("user_confirmed"):
        # A confirmed round must still carry the sealing receipts its confirm
        # stands on: recovery may repair only a missing projection, never
        # reintroduce a confirm built from an unsealed result (F35/A02/A16).
        sealed = scene_set.sealed_scene_ids(
            scene_set.submission_from_result(scene["result"])
        )
        unsealed = [
            scene_id for scene_id in scene["result"]["scope"]["requiredSceneIds"]
            if scene_id not in sealed
        ]
        if scene["result"]["intent"] != "confirm" or unsealed:
            raise TransactionConflict(
                "round decision entry is missing its sealing receipts; "
                f"use next round: {', '.join(unsealed) or 'intent'}",
                retryable=False, round_n=round_n, decision_id="",
                artifact=str(path),
            )
    try:
        expected = _expected_scene_set_outcome(
            entry, scene["result"], entry_snapshot["declaration"],
        )
    except (scene_set.SceneSetError, KeyError, TypeError, ValueError) as exc:
        raise TransactionConflict(
            f"round decision metadata is invalid; use next round: {path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(path),
        ) from exc
    outcome_changed = [
        key for key, value in expected.items()
        if entry["outcome"].get(key) is not value
    ]
    if outcome_changed:
        # The outcome booleans are a derived projection of the canonical
        # result, never free-standing facts: a recovery/commit path must not
        # trust a flipped ``confirmed``/``user_confirmed``/``floor_pass``
        # (F26/S-01/A02/A16/R07).
        raise TransactionConflict(
            "round decision outcome disagrees with its canonical result; "
            f"use next round: {', '.join(outcome_changed)}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(path),
        )
    return entry


def _reconcile_entry_with_canonical_log(
    path: Path, entry: dict[str, Any], round_n: int,
    snapshot: dict[str, Any],
) -> None:
    """Fail closed when the entry disagrees with the round's canonical block.

    The log block is the read-side semantic authority (spec 260/261). A
    decision entry may be rebuilt internally and still differ from the block
    that was published — a recovery path that only validated the entry could
    then rewrite the canonical log from the tampered entry (F35). When this
    round has no block yet (a new commit, or a crash before the log write),
    the missing projection is legitimate; every other log defect is a
    conflict and the caller must use the next round.
    """
    log_path = path.parent / "log.md"
    if not log_path.is_file():
        return
    try:
        log_text = log_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise TransactionConflict(
            f"preview log is unreadable; use next round: {log_path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(log_path),
        ) from exc
    try:
        logged = scene_set.read_scene_set_log_result(
            log_text, round_n,
            declaration=snapshot["declaration"], sources=snapshot["sources"],
        )
    except scene_set.SceneSetReadError as exc:
        if getattr(exc, "details", {}).get("code") == "scene_set_log_missing":
            return
        raise TransactionConflict(
            f"preview log disagrees with the durable decision; use next round: "
            f"{log_path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(log_path),
        ) from exc
    if scene_set.canonical_json(logged) != scene_set.canonical_json(
        entry["scene_set"]["result"]
    ):
        raise TransactionConflict(
            "preview log block disagrees with the durable decision entry; "
            f"use next round: {log_path}",
            retryable=False, round_n=round_n, decision_id="",
            artifact=str(log_path),
        )


def _expected_scene_set_outcome(
    entry: dict[str, Any], result: dict[str, Any],
    declaration: dict[str, Any],
) -> dict[str, bool]:
    """Recompute the decision outcome from the canonical result (F26)."""
    submission = scene_set.submission_from_result(result)
    floor_inputs = scene_set.floor_inputs(declaration, submission)
    intent = result["intent"]
    # ``rejected`` is the collector's out-of-band signal; it is only accepted
    # as a constraint (it can force a failure, never a success), so flipping it
    # cannot manufacture a confirmation.
    rejected = entry["outcome"].get("rejected") is True
    timed_out = any(
        isinstance(error, dict) and error.get("code") == "timeout"
        for error in result["errors"]
    )
    floor_pass, _ = _floor_verdict(
        rejected=rejected,
        submission={},
        timed_out=timed_out,
        is_skip=intent == "skip",
        raw_feedback=scene_set.floor_feedback_text(submission, floor_inputs),
        anchors=floor_inputs["anchors"],
        has_visual_edits=floor_inputs["hasVisualEdits"],
    )
    coverage_pass = result["coverage"]["pass"] is True
    # A recorded stale/unknown round can never be user-confirmed: the
    # transaction cleared the flag before writing the outcome.
    user_confirmed = (
        intent == "confirm"
        and not rejected
        and not timed_out
        and result["currentValidity"] == "current"
    )
    return {
        "confirmed": bool(user_confirmed and floor_pass and coverage_pass),
        "user_confirmed": user_confirmed,
        "floor_pass": floor_pass,
        "aborted": intent == "abort" or rejected,
        "skipped": intent == "skip",
        "timeout": timed_out,
    }


def _scene_set_confirm_record(entry: dict[str, Any]) -> dict[str, Any]:
    binding = entry["binding"]
    outcome = entry["outcome"]
    result = entry["scene_set"]["result"]
    record: dict[str, Any] = {
        "round": binding["round"],
        "report_ref": binding["report_ref"],
        "confirmed": outcome["confirmed"],
        "floor_pass": outcome["floor_pass"],
        "selected_options": outcome["selected_options"],
        "feedback": outcome["feedback"],
        "timestamp": entry["timestamp"],
        "prototype_path": f"preview/{prototype_name(binding['round'])}",
        "prototype_html_hash": binding["prototype_html_hash"],
        "decision_id": entry["decision_id"],
        "scene_set_schema_version": 1,
        "scene_set_binding": {
            "setId": result["binding"]["setId"],
            "revision": result["binding"]["revision"],
            "setDigest": result["binding"]["setDigest"],
            "round": result["binding"]["round"],
        },
        "intent": result["intent"],
        "scope": result["scope"],
        "ddSelection": result["ddSelection"],
        "coverage_pass": result["coverage"]["pass"],
        "sceneInspections": [
            {
                "sceneId": scene["sceneId"],
                "inspection": scene["data"]["inspection"],
                "inspectionStatus": scene["inspectionStatus"],
            }
            for scene in result["scenes"]
        ],
        "sceneResultRef": scene_set.scene_result_ref(result),
    }
    if outcome.get("floor_failure"):
        record["floor_failure"] = outcome["floor_failure"]
    if outcome.get("criteria_review"):
        record["criteria_review"] = list(outcome["criteria_review"])
    return record


def load_scene_set_confirm(preview_dir: Path, round_n: int) -> dict[str, Any] | None:
    """Read one scene-set confirmation from the confirm file and log block.

    The canonical log block plus its frozen snapshot are the semantic
    authority (spec 260/261): a confirm is checked against the block's
    binding, scope, coverage, ddSelection, per-scene inspections and
    ``sceneResultRef`` digest. It is never reconstructed from the decision
    entry, so deleting that recovery-only file does not change what the
    confirm means (F49).
    """
    path = preview_dir / confirm_name(round_n)
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConfirmRecordError(f"confirm record unreadable: {path}") from exc
    if not isinstance(record, dict):
        raise ConfirmRecordError(f"confirm record invalid: {path}")
    if record.get("scene_set_schema_version") != 1:
        raise ConfirmRecordError(f"confirm record is not a scene-set record: {path}")
    if record.get("confirmed") is not True:
        raise ConfirmRecordError(f"confirm record is unexpected: {path}")
    try:
        logged = read_scene_set_result(preview_dir, round_n)["recordedResult"]
    except scene_set.SceneSetReadError as exc:
        raise ConfirmRecordError(f"confirm log summary mismatch: {path}") from exc
    if logged["intent"] != "confirm" or logged["coverage"]["pass"] is not True:
        # Only a complete confirm disposition can own a confirmation.
        raise ConfirmRecordError(f"confirm record is unexpected: {path}")
    try:
        expected = _scene_set_confirm_from_result(logged)
        log_text = (preview_dir / "log.md").read_text(encoding="utf-8")
        facts = scene_set.read_scene_set_round_facts(log_text, round_n)
    except (
        OSError, UnicodeError, KeyError, TypeError, ValueError,
        scene_set.SceneSetReadError,
    ) as exc:
        raise ConfirmRecordError(f"confirm record invalid: {path}") from exc
    for key, value in expected.items():
        if record.get(key) != value:
            raise ConfirmRecordError(f"confirm record invalid: {path}")
    # The block does not carry these confirmation facts; the round header does,
    # and it is written from the same decision (F49 preserves the forged
    # report_ref defence without consulting the decision entry).
    for fact_key, record_key in (
        ("report_ref", "report_ref"), ("timestamp", "timestamp"),
        ("decision_id", "decision_id"), ("feedback", "feedback"),
        ("selected_options", "selected_options"),
        ("floor_pass", "floor_pass"), ("coverage_pass", "coverage_pass"),
    ):
        if record.get(record_key) != facts.get(fact_key):
            raise ConfirmRecordError(f"confirm record invalid: {path}")
    return record


def _scene_set_confirm_from_result(result: dict[str, Any]) -> dict[str, Any]:
    """The confirm facts a canonical result can authenticate (F49)."""
    return {
        "round": result["binding"]["round"],
        "decision_id": result["decisionId"],
        "scene_set_schema_version": 1,
        "scene_set_binding": {
            "setId": result["binding"]["setId"],
            "revision": result["binding"]["revision"],
            "setDigest": result["binding"]["setDigest"],
            "round": result["binding"]["round"],
        },
        "intent": result["intent"],
        "scope": result["scope"],
        "ddSelection": result["ddSelection"],
        "coverage_pass": result["coverage"]["pass"],
        "sceneInspections": [
            {
                "sceneId": scene["sceneId"],
                "inspection": scene["data"]["inspection"],
                "inspectionStatus": scene["inspectionStatus"],
            }
            for scene in result["scenes"]
        ],
        "sceneResultRef": scene_set.scene_result_ref(result),
    }


def _recorded_source_path(
    preview_dir: Path, location: str,
) -> Path:
    """Resolve a recorded location; frozen copies are preview-relative."""
    path = Path(location)
    return path if path.is_absolute() else preview_dir / path


def _is_frozen_source(location: str) -> bool:
    path = Path(location)
    return not path.is_absolute() and path.name.startswith("frozen-source-")


def _observe_recorded_source(
    source: dict[str, Any], preview_dir: Path,
) -> tuple[str, str]:
    """Observe one recorded source now: (current|stale|unknown, reason).

    The read side is strictly offline (S-06/spec 267/318): a live route is
    never fetched or re-hosted here, so its current validity is ``unknown``
    even when the route happens to be reachable; re-reviewing a live host
    requires a new round that observes it on the write side. Local sources are
    compared against the durable frozen copy, and an extra source's recorded
    original location is compared too so a change outside Preview is visible
    (F30). Moving or deleting the caller's original is not drift because the
    frozen copy is the recorded artifact.
    """
    kind = source["kind"]
    location = source.get("location") or ""
    original_location = source.get("originalLocation") or ""
    if kind == "live-route":
        # The recorded hash folds in the live response bytes; it cannot be
        # re-derived offline, and this reader must not open a socket. A changed
        # *local* original is still observable without the network.
        if _is_frozen_source(location) and original_location:
            try:
                frozen_raw = _recorded_source_path(
                    preview_dir, location
                ).read_bytes()
                original_raw = _recorded_source_path(
                    preview_dir, original_location
                ).read_bytes()
            except OSError:
                pass
            else:
                if frozen_raw != original_raw:
                    return "stale", "declared original source changed"
        return "unknown", "live-route-not-observed"
    if kind == "html" and not location:
        # Inline html with no frozen copy has no external bytes to drift.
        return "current", ""
    try:
        raw = _recorded_source_path(preview_dir, location).read_bytes()
    except OSError as exc:
        return "stale", f"recorded source unreadable: {exc}"
    if prototype_html_digest(raw) != source["sourceHash"]:
        return "stale", "recorded source changed"
    if original_location and _is_frozen_source(location):
        # The caller's original still exists: a changed original is drift even
        # though the frozen copy is intact. An absent original is not drift
        # (F22: the frozen copy is the durable fact).
        try:
            original_raw = _recorded_source_path(
                preview_dir, original_location
            ).read_bytes()
        except OSError:
            return "current", ""
        if prototype_html_digest(original_raw) != source["sourceHash"]:
            return "stale", "declared original source changed"
    return "current", ""


def _set_identity(snapshot: dict[str, Any]) -> tuple[Any, ...]:
    """The set facts a later round must not change in place (F31/A13/R06).

    The frozen filename carries the round, so the raw setDigest cannot be
    compared across rounds; the declaration revision and source summaries are
    the stable identity.
    """
    return (
        snapshot.get("setId"),
        snapshot.get("revision"),
        # The declaration is part of the set identity: redefining members,
        # their order, activation or checks under the same setId/revision is a
        # different set, and the older round must turn stale (F33).
        scene_set.canonical_json(snapshot.get("declaration") or {}),
        tuple(sorted(
            (
                source.get("sourceId"),
                source.get("kind"),
                source.get("sourceHash"),
                source.get("routeUrl"),
            )
            for source in snapshot.get("sources", [])
            if isinstance(source, dict)
        )),
    )


def _later_round_changed_set(
    preview_dir: Path, round_n: int, snapshot: dict[str, Any],
) -> bool:
    """True when a later durable round redefined this round's set (F31)."""
    identity = _set_identity(snapshot)
    for path in preview_dir.glob("scene-set-round-*.json"):
        stem = path.stem
        try:
            later_n = int(stem[len("scene-set-round-"):])
        except ValueError:
            continue
        if later_n <= round_n:
            continue
        try:
            later = scene_set.validate_scene_set_snapshot(
                json.loads(path.read_text(encoding="utf-8")),
                expected_round=later_n,
            )
        except (
            OSError, UnicodeError, json.JSONDecodeError,
            scene_set.SceneSetReadError,
        ):
            continue
        if _set_identity(later) != identity:
            return True
    return False


def _scene_set_read_validity(
    snapshot: dict[str, Any], preview_dir: Path, round_n: int,
) -> dict[str, Any]:
    """Re-observe every recorded source and aggregate read-time validity.

    ``stale`` wins over ``unknown``: a known drift must never be hidden by a
    later unobservable live route (source order is not meaningful). A later
    round that changed the set members or revision makes this round historical
    even when its own sources are untouched (F31).
    """
    observed: list[str] = []
    reasons: list[dict[str, Any]] = []
    for source in snapshot["sources"]:
        status, reason = _observe_recorded_source(source, preview_dir)
        observed.append(status)
        if status != "current":
            reasons.append({
                "sourceId": source["sourceId"],
                "kind": source["kind"],
                "status": status,
                "reason": reason,
            })
    if _later_round_changed_set(preview_dir, round_n, snapshot):
        observed.append("stale")
        reasons.append({
            "sourceId": None,
            "kind": "scene-set",
            "status": "stale",
            "reason": "the scene set changed in a later round",
        })
    if "stale" in observed:
        current = "stale"
    elif "unknown" in observed:
        current = "unknown"
    else:
        current = "current"
    return {
        "recordedValidity": "valid",
        "currentValidity": current,
        "reasons": reasons,
    }


def read_scene_set_result(preview_dir: Path, round_n: int) -> dict[str, Any]:
    """Read the canonical SceneSetResult and reproject read-time validity.

    Returns the recorded canonical block under ``recordedResult`` plus
    ``readValidity={recordedValidity,currentValidity,reasons}``. The top-level
    ``currentValidity`` and ``handoff`` mirror the read-time projection so an
    old record is never handed to the coding chain as still current.

    Missing log, missing/duplicate block, snapshot drift and any disagreement
    between the snapshot declaration and its recomputed setDigest fail closed.
    """
    log_path = preview_dir / "log.md"
    if not log_path.is_file():
        raise scene_set.SceneSetReadError(
            f"log.md is missing for round {round_n}; transaction recovery is required",
            code="scene_set_log_missing", round_n=round_n, artifact=str(log_path),
        )
    try:
        log_text = log_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise scene_set.SceneSetReadError(
            f"log.md is unreadable for round {round_n}: {exc}",
            code="scene_set_log_unreadable", round_n=round_n,
            artifact=str(log_path),
        ) from exc
    result = scene_set.read_scene_set_log_result(log_text, round_n)
    snapshot_path = preview_dir / scene_set_snapshot_name(round_n)
    if not snapshot_path.is_file():
        raise scene_set.SceneSetReadError(
            f"scene-set snapshot is missing for round {round_n}",
            code="scene_set_snapshot_missing", round_n=round_n,
            artifact=str(snapshot_path),
        )
    try:
        snapshot_raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise scene_set.SceneSetReadError(
            f"scene-set snapshot is unreadable for round {round_n}: {exc}",
            code="scene_set_snapshot_corrupt", round_n=round_n,
            artifact=str(snapshot_path),
        ) from exc
    snapshot = scene_set.validate_scene_set_snapshot(
        snapshot_raw, expected_round=round_n
    )
    if snapshot["setDigest"] != result["binding"].get("setDigest"):
        raise scene_set.SceneSetReadError(
            f"scene-set snapshot binding disagrees with the log block for round {round_n}",
            code="scene_set_binding_conflict", round_n=round_n,
            artifact=str(snapshot_path),
        )
    result = scene_set.validate_scene_set_result(
        result, expected_round=round_n,
        declaration=snapshot["declaration"], sources=snapshot["sources"],
    )
    read_validity = _scene_set_read_validity(snapshot, preview_dir, round_n)
    read_validity["recordedValidity"] = result["recordedValidity"]
    if result["currentValidity"] == "stale":
        # A round the write side recorded as stale stays stale: restoring the
        # source bytes afterwards does not re-review anything, so the old
        # evidence must not become current again without a new round (F44).
        read_validity["currentValidity"] = "stale"
        if not any(
            reason.get("status") == "stale"
            for reason in read_validity["reasons"]
        ):
            read_validity["reasons"].append({
                "sourceId": None,
                "kind": "scene-set",
                "status": "stale",
                "reason": "recorded-drift",
            })
    read_handoff = scene_set.reproject_handoff(
        result, snapshot["declaration"],
        current_validity=read_validity["currentValidity"],
    )
    readback = dict(result)
    readback["recordedResult"] = result
    readback["readValidity"] = read_validity
    readback["currentValidity"] = read_validity["currentValidity"]
    readback["handoff"] = read_handoff
    return readback


def _log_line_value(value: object) -> str:
    """One-line log field: a newline must never become a log section."""
    return str(value).replace("\r", "\\r").replace("\n", "\\n")


def render_scene_set_round(entry: dict[str, Any]) -> str:
    """The log section for one scene-set decision plus its canonical block."""
    binding = entry["binding"]
    outcome = entry["outcome"]
    result = entry["scene_set"]["result"]
    lines = [
        "",
        f"## round {binding['round']}",
        f"- report_ref: {_log_line_value(binding['report_ref'])}",
        f"- timestamp: {entry['timestamp']}",
        f"- decision_id: {entry['decision_id']}",
        f"- intent: {result['intent']}",
        f"- set: {result['binding']['setId']} revision {result['binding']['revision']}",
        f"- set_digest: {result['binding']['setDigest']}",
        f"- selected_direction: {result['scope']['selectedDirectionId'] or ''}",
        f"- required_scenes: {', '.join(result['scope']['requiredSceneIds'])}",
        f"- not_selected_scenes: {', '.join(result['scope']['notSelectedSceneIds'])}",
        f"- feedback: {json.dumps(outcome.get('feedback') or '', ensure_ascii=False)}",
        f"- selected: {', '.join(outcome.get('selected_options') or [])}",
        f"- aborted: {str(bool(outcome.get('aborted'))).lower()}",
        f"- skipped: {str(bool(outcome.get('skipped'))).lower()}",
        f"- floor_pass: {str(bool(outcome.get('floor_pass'))).lower()}",
        f"- coverage_pass: {str(bool(result['coverage']['pass'])).lower()}",
    ]
    if outcome.get("timeout"):
        lines.append("- timeout: true")
    if outcome.get("floor_failure"):
        lines.append(f"- floor_failure: {outcome['floor_failure']}")
    for scene in result["scenes"]:
        lines.append(
            f"  - {scene['sceneId']} | {scene['inspectionStatus']} | "
            f"{scene['scopeStatus']} | revisions {scene['reviewRevision']}"
        )
    lines.append(scene_set.render_scene_set_log_block(result))
    return "\n".join(lines) + "\n"


def render_all_decision_log(preview_dir: Path) -> str:
    """Render every durable decision round, v1 and scene-set v2 alike.

    The v1 block bytes come from the existing ``render_log`` owner; scene-set
    rounds append their canonical ``scene_set_result`` block. The versions
    section is still appended by ``compatibility.render_versions_log`` after
    this function returns.
    """
    entries: list[dict[str, Any]] = []
    for path in preview_dir.glob("decision-round-*.json"):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            # Keep the legacy fail-closed read: a corrupt decision file must
            # never silently disappear from the durable projection.
            entry = load_entry(path)
            if entry is not None:
                entries.append(entry)
            continue
        schema_version = raw.get("schema_version") if isinstance(raw, dict) else None
        if schema_version == SCENE_SET_ENTRY_SCHEMA_VERSION:
            entry = load_scene_set_entry(path)
        else:
            entry = load_entry(path)
        if entry is not None:
            entries.append(entry)
    entries.sort(key=lambda item: (str(item["timestamp"]), str(item["decision_id"])))
    chunks = ["# preview log\n"]
    for entry in entries:
        if entry.get("schema_version") == SCENE_SET_ENTRY_SCHEMA_VERSION:
            chunks.append(render_scene_set_round(entry))
        else:
            chunks.append(render_log([entry])[len("# preview log\n"):])
    return "".join(chunks)


def _commit_scene_set_projections_unlocked(
    preview_dir: Path, entry: dict[str, Any], *, strict: bool = False,
) -> str:
    binding = entry["binding"]
    outcome = entry["outcome"]
    round_n = int(binding["round"])
    confirm_path = preview_dir / confirm_name(round_n)
    expected_confirm = _scene_set_confirm_record(entry)
    if confirm_path.is_file():
        try:
            existing = json.loads(confirm_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise TransactionConflict(
                f"confirm record unreadable; use next round: {confirm_path}",
                retryable=False, round_n=round_n,
                decision_id=str(entry["decision_id"]), artifact=str(confirm_path),
            ) from exc
        if not outcome.get("user_confirmed") or existing != expected_confirm:
            raise TransactionConflict(
                f"confirm record is unexpected or invalid; use next round: {confirm_path}",
                retryable=False, round_n=round_n,
                decision_id=str(entry["decision_id"]), artifact=str(confirm_path),
            )
    elif outcome.get("user_confirmed"):
        atomic_write(confirm_path, json_text(expected_confirm))
    confirm_result = str(confirm_path) if outcome.get("user_confirmed") else ""
    from design_playbook.mcp.preview.compatibility import render_versions_log

    decision_log = render_all_decision_log(preview_dir)
    expected_log = render_versions_log(preview_dir, decision_log)
    log_path = preview_dir / "log.md"
    if strict and log_path.is_file():
        # Recovery repairs only a missing projection. A log that still has no
        # section for this round (a crash before the log write) is that
        # missing projection and may be rebuilt; a log that does carry the
        # round must match the durable decision byte for byte, and a
        # duplicated/edited block is a conflict that must not be overwritten
        # (F35/F45).
        try:
            current_log = log_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise TransactionConflict(
                f"preview log is unreadable; use next round: {log_path}",
                retryable=False, round_n=int(binding["round"]),
                decision_id=str(entry["decision_id"]), artifact=str(log_path),
            ) from exc
        try:
            scene_set.read_scene_set_log_result(
                current_log, int(binding["round"]),
                declaration=entry["scene_set"]["snapshot"]["declaration"],
                sources=entry["scene_set"]["snapshot"]["sources"],
            )
        except scene_set.SceneSetReadError as exc:
            if getattr(exc, "details", {}).get("code") != "scene_set_log_missing":
                raise TransactionConflict(
                    "preview log disagrees with the durable decisions; "
                    f"refusing to rewrite it: {log_path}",
                    retryable=False, round_n=int(binding["round"]),
                    decision_id=str(entry["decision_id"]),
                    artifact=str(log_path),
                ) from exc
            atomic_write(log_path, expected_log)
        else:
            if current_log != expected_log:
                raise TransactionConflict(
                    "preview log disagrees with the durable decisions; "
                    f"refusing to rewrite it: {log_path}",
                    retryable=False, round_n=int(binding["round"]),
                    decision_id=str(entry["decision_id"]),
                    artifact=str(log_path),
                )
    else:
        atomic_write(log_path, expected_log)
    return confirm_result


def _commit_scene_set_projections(
    preview_dir: Path, entry: dict[str, Any], *, strict: bool = False,
) -> str:
    binding = entry["binding"]
    try:
        with directory_lock(preview_dir, PROJECTION_LOCK_NAME):
            return _commit_scene_set_projections_unlocked(
                preview_dir, entry, strict=strict
            )
    except DirectoryLockError as exc:
        raise PreviewTransactionError(
            f"Preview projection lock failed: {exc}",
            retryable=True,
            round_n=int(binding["round"]),
            decision_id=str(entry["decision_id"]),
            artifact=str(preview_dir / PROJECTION_LOCK_NAME),
        ) from exc


def _result_scene_set(entry: dict[str, Any], confirm_path: str) -> dict[str, Any]:
    binding = entry["binding"]
    outcome = entry["outcome"]
    result = {
        "confirmed": outcome["confirmed"],
        "floor_pass": outcome["floor_pass"],
        "selected_options": list(outcome["selected_options"]),
        "feedback": outcome["feedback"],
        "anchors": [],
        "round": binding["round"],
        "confirm_record_path": confirm_path,
        "aborted": outcome["aborted"],
        "skipped": bool(outcome.get("skipped")),
        "timeout": bool(outcome.get("timeout")),
        "decision_id": entry["decision_id"],
        "scene_set_result": entry["scene_set"]["result"],
    }
    if outcome.get("criteria_review"):
        result["criteria_review"] = list(outcome["criteria_review"])
    return result


def _scene_source_bytes(
    source_id: str, declaration: dict[str, Any], path_arg: str | None,
    html: str | None,
) -> tuple[bytes, str, str]:
    """Resolve one declared source into (bytes, kind, stored location)."""
    if source_id == "primary":
        if path_arg:
            path = Path(path_arg)
            if not path.is_file():
                raise scene_set.SceneSetError(
                    f"primary source path does not exist: {path_arg}",
                    code="source_unreadable", field="path",
                )
            return path.read_bytes(), "path", str(path)
        if html is None:
            raise scene_set.SceneSetError(
                "collection requires exactly one of path or html",
                code="source_missing", field="path",
            )
        return html.encode("utf-8"), "html", ""
    source = next(
        item for item in declaration["sources"] if item["id"] == source_id
    )
    if "path" in source:
        path = Path(source["path"])
        if not path.is_file():
            raise scene_set.SceneSetError(
                f"source path does not exist: {source['path']}",
                code="source_unreadable", field=f"sources.{source_id}.path",
            )
        return path.read_bytes(), "path", str(path)
    return source["html"].encode("utf-8"), "html", ""


def _scene_source_route(
    source_id: str, declaration: dict[str, Any], live_route_url: str,
) -> str:
    if source_id == "primary":
        return live_route_url
    source = next(
        item for item in declaration["sources"] if item["id"] == source_id
    )
    return source.get("liveRouteUrl", "")


def _observe_source_hash(
    source_id: str, raw: bytes, kind: str, location: str,
    declaration: dict[str, Any], live_route_url: str,
) -> tuple[str, str]:
    """Return (sourceHash, routeUrl) with a live route observed for real."""
    route = _scene_source_route(source_id, declaration, live_route_url)
    if not route:
        return prototype_html_digest(raw), ""
    route = validate_live_route_url(route)
    try:
        # Only the primary path source keeps a sidecar-capable original
        # location. Frozen sources are read back by digest, so their write
        # hash must use the same artifact-bytes formula.
        if kind == "path" and source_id == "primary":
            source_hash = observe_visual_source(Path(location), route)
        else:
            source_hash = observe_route(route, prototype_html_digest(raw))
    except (VisualBatchError, OSError, ValueError) as exc:
        raise scene_set.SceneSetError(
            f"live route source {source_id} cannot be observed: {exc}",
            code="source_unreadable",
            field=f"sources.{source_id}.liveRouteUrl",
        ) from exc
    return source_hash, route


def _preview_relative_location(preview_dir: Path, location: str) -> str:
    """A location inside ``preview/`` is stored relative to it."""
    if not location:
        return ""
    path = Path(location)
    try:
        return path.resolve().relative_to(preview_dir.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def _frozen_source_name(source_id: str, round_n: int) -> str:
    return f"frozen-source-r{round_n}-{source_id}.html"


def _freeze_sources(
    preview_dir: Path, snapshot: dict[str, Any], payloads: dict[str, bytes],
    *, decision_id: str = "",
) -> None:
    """Write every frozen copy once; never overwrite durable evidence (F25).

    A second request for the same round either carries the same bytes (the
    freeze is a no-op) or different bytes (a conflict that must use the next
    round). Overwriting the committed copy would silently turn the round the
    user confirmed from current into stale.
    """
    round_n = int(snapshot["round"])
    for summary in snapshot["sources"]:
        location = summary.get("location") or ""
        if not _is_frozen_source(location):
            continue
        name = Path(location).name
        path = preview_dir / name
        raw = payloads[summary["sourceId"]]
        if path.is_file():
            try:
                existing = path.read_bytes()
            except OSError as exc:
                raise TransactionConflict(
                    f"frozen source is unreadable; use next round: {path}",
                    retryable=False, round_n=round_n,
                    decision_id=decision_id, artifact=str(path),
                ) from exc
            if existing != raw:
                raise TransactionConflict(
                    "frozen source already carries different bytes; use the "
                    f"next round: {path}",
                    retryable=False, round_n=round_n,
                    decision_id=decision_id, artifact=str(path),
                )
            continue
        preview_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)


def _scene_snapshot(
    declaration: dict[str, Any], *, path_arg: str | None, html: str | None,
    round_n: int, live_route_url: str = "", preview_dir: Path | None = None,
) -> tuple[dict[str, Any], dict[str, bytes]]:
    summaries: list[dict[str, Any]] = []
    payloads: dict[str, bytes] = {}
    source_ids = ["primary"] + [item["id"] for item in declaration["sources"]]
    for source_id in source_ids:
        # Declared but unused sources still bind into the set digest: a later
        # declaration change needs a new revision/round.
        raw, kind, location = _scene_source_bytes(
            source_id, declaration, path_arg, html
        )
        payloads[source_id] = raw
        original_location = str(Path(location).resolve()) if location else ""
        original_kind = kind
        source_hash, route = _observe_source_hash(
            source_id, raw, kind, original_location, declaration,
            live_route_url,
        )
        if route:
            kind = "live-route"
        if kind != "live-route":
            # The review server serves declared local documents as UTF-8
            # HTML. A binary source is rejected at the input boundary, before
            # the window opens and before any snapshot exists (S-11).
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise scene_set.SceneSetError(
                    f"declared source {source_id} is not UTF-8 HTML",
                    code="source_unreadable",
                    field=f"sources.{source_id}",
                ) from exc
        # Inline html and every extra declared source are frozen into
        # preview/: the durable record is self-contained and a later move or
        # deletion of the caller's file cannot change the read (F22/F13). The
        # primary path source keeps its own location so a change after the
        # round is still observable as drift.
        if preview_dir is not None:
            if source_id == "primary" and original_kind == "path":
                location = _preview_relative_location(preview_dir, location)
                # For the primary path the recorded location is the original
                # file itself; the read side compares it for drift.
                original_location = location
            else:
                # Only the frozen filename is predicted here; the bytes are
                # written later, after the conflict checks (F25).
                location = _frozen_source_name(source_id, round_n)
        summary: dict[str, Any] = {
            "sourceId": source_id,
            "kind": kind,
            "sourceHash": source_hash,
            "routeUrl": route,
            "location": location,
            "originalLocation": original_location,
        }
        summaries.append(summary)
    set_digest = scene_set.compute_set_digest(declaration, summaries)
    snapshot = {
        "schemaVersion": SCENE_SET_SNAPSHOT_SCHEMA_VERSION,
        "round": round_n,
        "setId": declaration["setId"],
        "revision": declaration["revision"],
        "setDigest": set_digest,
        "declaration": declaration,
        "sources": sorted(summaries, key=lambda item: item["sourceId"]),
    }
    return snapshot, payloads


def _current_validity(
    snapshot: dict[str, Any], *,
    path_arg: str | None, html: str | None,
    live_route_url: str = "",
) -> str:
    """Observe every declared source again; any drift makes the round stale.

    Path/html sources compare their current bytes with the recorded digest (an
    inline html source has no external bytes to drift). Live routes are
    re-fetched: a differing response is stale, an unreachable route is unknown.
    """
    for source in snapshot["sources"]:
        source_id = source["sourceId"]
        # Compare the *current* source bytes, never the frozen copy: a file
        # that changed while the review was open must be stale even though
        # the durable record still holds the round-start bytes (F3/F4).
        try:
            raw, kind, origin = _scene_source_bytes(
                source_id, snapshot["declaration"], path_arg, html
            )
        except scene_set.SceneSetError:
            return "stale"
        if source.get("kind") == "live-route":
            route = source.get("routeUrl") or ""
            if not route:
                return "unknown"
            try:
                if kind == "path" and source_id == "primary":
                    observed = observe_visual_source(Path(origin), route)
                else:
                    observed = observe_route(
                        route, prototype_html_digest(raw)
                    )
            except (VisualBatchError, OSError, ValueError):
                return "unknown"
            if observed != source["sourceHash"]:
                return "stale"
            continue
        if prototype_html_digest(raw) != source["sourceHash"]:
            return "stale"
    return "current"


def _run_scene_set_transaction(
    *, path_arg: str | None, html: str | None, summary: str, round_n: int,
    report_ref: str, options: list[str], collect: BrowserCollector,
    scene_set_input: dict[str, Any], live_route_url: str = "",
) -> dict[str, Any]:
    if bool(path_arg) == bool(html):
        raise scene_set.SceneSetError(
            "collection requires exactly one of path or html",
            code="source_ambiguous", field="path",
        )
    if live_route_url:
        try:
            live_route_url = validate_live_route_url(live_route_url)
        except ValueError as exc:
            raise scene_set.SceneSetError(
                f"live_route_url is invalid: {exc}",
                code="invalid_live_route", field="live_route_url",
            ) from exc
    declaration = scene_set.normalize_scene_set(scene_set_input)
    summary = summary.strip()
    report_ref = report_ref.strip()
    preview_dir = _preview_dir_for(Path(path_arg) if path_arg else None)
    resolution = resolve_criteria(report_ref, preview_dir=preview_dir)
    snapshot, _payloads = _scene_snapshot(
        declaration, path_arg=path_arg, html=html, round_n=round_n,
        live_route_url=live_route_url, preview_dir=preview_dir,
    )
    set_digest = snapshot["setDigest"]
    _prototype, prototype_hash = _resolve_prototype(
        path_arg, html, round_n, preview_dir,
    )
    binding = compute_binding_digest(
        round_n=round_n, prototype_html_hash=prototype_hash,
        report_ref=report_ref, summary=summary, options=options,
        route_url=live_route_url, set_digest=set_digest,
    )
    entry_path = preview_dir / decision_name(round_n)
    existing = load_scene_set_entry(entry_path) if entry_path.is_file() else None
    decision_id = str(existing.get("decision_id") if existing else uuid.uuid4().hex)
    try:
        with _round_lock(
            preview_dir, round_n=round_n,
            binding_digest=binding["digest"], decision_id=decision_id,
        ):
            return _run_scene_set_locked(
                path_arg=path_arg, html=html, summary=summary, round_n=round_n,
                report_ref=report_ref, options=options, collect=collect,
                criteria=resolution.criteria,
                criteria_reason=resolution.reason,
                preview_dir=preview_dir, prototype_hash=prototype_hash,
                binding=binding, decision_id=decision_id,
                declaration=declaration, snapshot=snapshot,
                live_route_url=live_route_url,
            )
    except PreviewTransactionError:
        raise
    except scene_set.SceneSetError:
        raise
    except OSError as exc:
        confirm_path = preview_dir / confirm_name(round_n)
        log_path = preview_dir / "log.md"
        if not entry_path.is_file():
            artifact = entry_path
        else:
            entry = load_scene_set_entry(entry_path)
            needs_confirm = bool(
                entry and entry["outcome"].get("user_confirmed")
            )
            if needs_confirm and not confirm_path.is_file():
                artifact = confirm_path
            else:
                artifact = log_path
        raise PreviewTransactionError(
            f"Preview persistence incomplete: {exc}", retryable=True,
            round_n=round_n, decision_id=decision_id, artifact=str(artifact),
        ) from exc


def _scene_review_context(
    declaration: dict[str, Any], snapshot: dict[str, Any],
    payloads: dict[str, bytes], round_n: int, preview_dir: Path,
) -> dict[str, Any]:
    """The collection context shared by the shell and the HTTP boundary.

    ``sourcePayloads`` are the already-observed source bytes the review server
    can serve; they never enter the page's JSON config. ``scenes`` carries the
    per-scene source facts the shell binds into activation messages. The
    single-scene keys stay for the T-172 collector seam.
    """
    facts_by_source = {
        item["sourceId"]: item for item in snapshot["sources"]
    }
    scenes = []
    for scene in declaration["scenes"]:
        facts = facts_by_source[scene["sourceId"]]
        scenes.append({
            "id": scene["id"],
            "label": scene["label"],
            "directionId": scene["directionId"],
            "stepId": scene["stepId"],
            "stateId": scene["stateId"],
            "sourceId": scene["sourceId"],
            "activation": dict(scene["activation"]),
            "sourceHash": facts["sourceHash"],
            "routeUrl": facts.get("routeUrl", ""),
        })
    sources = []
    for facts in snapshot["sources"]:
        source_id = facts["sourceId"]
        sources.append({
            "sourceId": source_id,
            "kind": facts["kind"],
            "sourceHash": facts["sourceHash"],
            "routeUrl": facts.get("routeUrl", ""),
            "location": facts.get("location", ""),
            "frameUrl": (
                facts.get("routeUrl", "") if facts["kind"] == "live-route"
                else f"/source/{source_id}"
            ),
        })
    initial = next(
        scene for scene in scenes if scene["id"] == declaration["initialSceneId"]
    )
    return {
        "schemaVersion": 1,
        "setId": declaration["setId"],
        "revision": declaration["revision"],
        "setDigest": snapshot["setDigest"],
        "round": round_n,
        # Recorded source locations are relative to preview/; the HTTP
        # boundary resolves them against this same directory (F14).
        "previewDir": str(preview_dir),
        "declaration": declaration,
        "scenes": scenes,
        "sources": sources,
        "initialSceneId": declaration["initialSceneId"],
        "ddBinding": declaration["ddBinding"],
        "sourcePayloads": payloads,
        # T-172's collector seam: one initial scene and its source facts.
        "scene": {
            "id": initial["id"],
            "label": initial["label"],
            "stepId": initial["stepId"],
            "stateId": initial["stateId"],
            "sourceId": initial["sourceId"],
        },
        "sourceHash": initial["sourceHash"],
        "routeUrl": initial["routeUrl"],
        "activationId": uuid.uuid4().hex,
    }


def _restore_scene_set_snapshot(
    preview_dir: Path, entry: dict[str, Any]
) -> None:
    """Repair the derived scene-set snapshot from a durable decision entry."""
    round_n = int(entry["binding"]["round"])
    path = preview_dir / scene_set_snapshot_name(round_n)
    try:
        trusted = scene_set.validate_scene_set_snapshot(
            entry["scene_set"]["snapshot"], expected_round=round_n
        )
    except scene_set.SceneSetReadError as exc:
        raise TransactionConflict(
            "scene-set decision entry carries an invalid input snapshot; "
            "use the next round",
            retryable=False, round_n=round_n,
            decision_id=str(entry["decision_id"]), artifact=str(path),
        ) from exc
    if path.is_file():
        try:
            current = scene_set.validate_scene_set_snapshot(
                json.loads(path.read_text(encoding="utf-8")),
                expected_round=round_n,
            )
        except (
            OSError, UnicodeError, json.JSONDecodeError,
            scene_set.SceneSetReadError,
        ):
            current = None
        if current == trusted:
            return
        # The snapshot is a derived projection, but an existing file carrying
        # different bytes is conflicting evidence, not a missing projection:
        # rewriting it would silently replace what the round published (F45).
        raise TransactionConflict(
            "scene-set snapshot disagrees with the durable decision; "
            f"use the next round: {path}",
            retryable=False, round_n=round_n,
            decision_id=str(entry["decision_id"]), artifact=str(path),
        )
    atomic_write(path, json_text(trusted))


def _run_scene_set_locked(
    *, path_arg: str | None, html: str | None, summary: str, round_n: int,
    report_ref: str, options: list[str], collect: BrowserCollector,
    criteria: list[dict[str, str]], preview_dir: Path, prototype_hash: str,
    binding: dict[str, Any], decision_id: str,
    declaration: dict[str, Any], snapshot: dict[str, Any],
    criteria_reason: str = "", live_route_url: str = "",
) -> dict[str, Any]:
    entry_path = preview_dir / decision_name(round_n)
    # Re-observe inside the lock: a source changed after the pre-binding
    # snapshot cannot enter a round with stale bytes.
    locked_snapshot, payloads = _scene_snapshot(
        declaration, path_arg=path_arg, html=html, round_n=round_n,
        live_route_url=live_route_url, preview_dir=preview_dir,
    )
    if locked_snapshot["setDigest"] != snapshot["setDigest"]:
        raise TransactionConflict(
            "scene set sources changed between binding and lock acquisition",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(preview_dir / scene_set_snapshot_name(round_n)),
        )
    snapshot = locked_snapshot
    existing = load_scene_set_entry(entry_path) if entry_path.is_file() else None
    if existing is not None:
        if not binding_equivalent(existing["binding"], binding):
            raise TransactionConflict(
                f"round binding differs from durable decision; use next round: {round_n}",
                retryable=False, round_n=round_n,
                decision_id=str(existing["decision_id"]), artifact=str(entry_path),
            )
        # Same binding proves the bytes are identical, so repairing a missing
        # frozen copy here cannot rewrite evidence; a tampered copy still
        # refuses (F25).
        _freeze_sources(
            preview_dir, snapshot, payloads,
            decision_id=str(existing["decision_id"]),
        )
        # The snapshot is a derived projection: a same-binding retry repairs
        # a missing or damaged copy from the durable decision entry (P-19).
        _restore_scene_set_snapshot(preview_dir, existing)
        ledger.append_record(preview_dir, _ledger_record(existing))
        confirm_path = _commit_scene_set_projections(
            preview_dir, existing, strict=True
        )
        return _result_scene_set(existing, confirm_path)

    legacy_confirm = preview_dir / confirm_name(round_n)
    if legacy_confirm.is_file():
        raise TransactionConflict(
            f"legacy confirm cannot be overwritten; use next round: {legacy_confirm}",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(legacy_confirm),
        )

    # Freeze only after every same-round conflict check above: a rejected
    # retry must never rewrite the committed round's evidence (F25).
    _freeze_sources(
        preview_dir, snapshot, payloads, decision_id=decision_id
    )

    prototype = _ensure_prototype(path_arg, html, round_n, preview_dir)
    context = _scene_review_context(
        declaration, snapshot, payloads, round_n, preview_dir
    )
    collect_options: dict[str, Any] = {
        "criteria": criteria,
        "scene_set_context": context,
    }
    if criteria_reason:
        collect_options["criteria_reason"] = criteria_reason
    submission_raw = collect(
        prototype, summary, options, round_n, **collect_options
    )
    raw_submission = submission_raw.get("scene_set_submission")
    if raw_submission is None:
        raise scene_set.SceneSetError(
            "collector did not return a scene_set_submission",
            code="collection_submission_missing",
        )
    set_binding = {
        "setId": declaration["setId"],
        "revision": declaration["revision"],
        "setDigest": snapshot["setDigest"],
        "round": round_n,
    }
    submission = scene_set.normalize_submission(
        raw_submission, declaration, set_binding, snapshot["sources"]
    )
    intent = submission["intent"]
    rejected = bool(submission_raw.get("rejected"))
    timed_out = bool(submission_raw.get("timeout")) or any(
        error.get("code") == "timeout" for error in submission["errors"]
    )
    aborted = intent == "abort" or rejected
    is_skip = intent == "skip"
    user_confirmed = intent == "confirm" and not rejected and not timed_out
    scope = scene_set.scope_for(declaration, submission["selectedDirectionId"])
    required = list(scope["requiredSceneIds"])
    checked = scene_set.checked_scene_ids(declaration, submission)
    missing_scene_ids = [
        scene_id for scene_id in required if scene_id not in checked
    ]
    coverage_pass = bool(required) and not missing_scene_ids and not scope[
        "selectionPending"
    ]
    floor_inputs = scene_set.floor_inputs(declaration, submission)
    floor_pass, floor_failure = _floor_verdict(
        rejected=rejected,
        submission={"floor_failure": ""},
        timed_out=timed_out,
        is_skip=is_skip,
        raw_feedback=scene_set.floor_feedback_text(
            submission, floor_inputs
        ),
        anchors=floor_inputs["anchors"],
        has_visual_edits=floor_inputs["hasVisualEdits"],
    )
    if intent == "confirm":
        # One shared owner for the confirm row of the intent table (S-12);
        # the HTTP boundary checks the same function before the token.
        blockers = scene_set.confirm_blockers(
            declaration, submission,
            floor_pass=floor_pass, floor_failure=floor_failure,
        )
        if blockers:
            first = blockers[0]
            raise scene_set.SceneSetError(
                first["message"], code=first["code"], field=first["field"],
            )
    current_validity = _current_validity(
        snapshot, path_arg=path_arg, html=html,
        live_route_url=live_route_url,
    )
    if intent == "confirm" and current_validity != "current":
        # A stale/unknown round can never turn into a confirmation; the
        # canonical result records the actual validity and no confirm is written.
        user_confirmed = False
    confirmed = user_confirmed and floor_pass and coverage_pass
    # The final disposition is the label the user chose; review_session passes
    # it through, and the top-level result mirrors that same option.
    chosen_option = str(submission_raw.get("choice") or "")
    selected: list[str] = []
    if chosen_option and intent != "abort":
        selected = [chosen_option]
    elif intent == "confirm":
        selected = [next(
            (option for option in options if option.casefold() in {
                label.casefold() for label in CONFIRM_LABELS
            }),
            options[0] if options else "",
        )]
    elif intent == "revise":
        selected = [next(
            (option for option in options if option not in (
                *CONFIRM_LABELS, *SKIP_LABELS
            )),
            options[-1] if options else "",
        )]
    elif intent == "skip":
        selected = [next(
            (option for option in options if option.casefold() in {
                label.casefold() for label in SKIP_LABELS
            }),
            "skip",
        )]
    if selected == [""]:
        selected = []
    dd_selection = scene_set.dd_selection_for(
        declaration, submission["selectedDirectionId"]
    )
    result = scene_set.build_scene_set_result(
        declaration=declaration,
        binding=set_binding,
        decision_id=decision_id,
        intent=intent,
        submission=submission,
        coverage_pass=coverage_pass,
        missing_scene_ids=missing_scene_ids,
        recorded_validity="valid",
        current_validity=current_validity,
        dd_selection=dd_selection,
        sources=snapshot["sources"],
    )
    outcome = {
        "confirmed": confirmed,
        "user_confirmed": user_confirmed,
        "floor_pass": floor_pass,
        "floor_failure": floor_failure,
        "selected_options": selected,
        "feedback": submission["globalFeedback"],
        "anchors": [],
        "aborted": aborted,
        "rejected": rejected,
        "rejection": str(submission_raw.get("rejection") or ""),
        "skipped": is_skip,
        "timeout": timed_out,
    }
    entry = {
        "schema_version": SCENE_SET_ENTRY_SCHEMA_VERSION,
        "decision_id": decision_id,
        "timestamp": _now_iso(),
        "prototype_mode": "path" if path_arg else "html",
        "prototype_path": str(prototype),
        "binding": binding,
        "scene_set": {
            "schemaVersion": 1,
            "snapshot": snapshot,
            "snapshotPath": scene_set_snapshot_name(round_n),
            "setDigest": snapshot["setDigest"],
            "submission": submission,
            "result": result,
        },
        "outcome": outcome,
    }
    # Every durable round must render before a new decision lands: a damaged
    # prior entry (or one this round could not render) is a typed failure and
    # the next round leaves no half-written decision behind (F15).
    try:
        render_all_decision_log(preview_dir)
        render_scene_set_round(entry)
    except TransactionConflict:
        raise
    except scene_set.SceneSetReadError as exc:
        raise TransactionConflict(
            f"a preview decision round cannot be rendered; use next round: {exc}",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(preview_dir / "log.md"),
        ) from exc
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise TransactionConflict(
            "a preview decision round is damaged and cannot be rendered; "
            f"use next round: {exc}",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(preview_dir / "log.md"),
        ) from exc
    atomic_write(entry_path, json_text(entry))
    # Publish the input snapshot only after the decision entry exists: a
    # failed collector must leave no scene-set artifact behind (S-06), and a
    # crash between the two writes is repaired by the same-binding retry.
    atomic_write(
        preview_dir / scene_set_snapshot_name(round_n), json_text(snapshot)
    )
    ledger.append_record(preview_dir, _ledger_record(entry))
    confirm_path = _commit_scene_set_projections(preview_dir, entry)
    return _result_scene_set(entry, confirm_path)


def render_log(entries: list[dict[str, Any]]) -> str:
    blocks = ["# preview log\n"]
    for entry in sorted(
        entries, key=lambda item: (str(item["timestamp"]), str(item["decision_id"]))
    ):
        binding = entry["binding"]
        outcome = entry["outcome"]
        anchors = list(outcome.get("anchors") or [])
        lines = [
            "",
            f"## round {binding['round']}",
            f"- report_ref: {_log_line_value(binding['report_ref'])}",
            f"- timestamp: {entry['timestamp']}",
            f"- decision_id: {entry['decision_id']}",
            f"- feedback: {outcome.get('feedback') or ''}",
            f"- selected: {', '.join(outcome.get('selected_options') or [])}",
            f"- aborted: {str(bool(outcome.get('aborted'))).lower()}",
            f"- anchors: {len(anchors)}",
            f"- floor_pass: {str(bool(outcome.get('floor_pass'))).lower()}",
        ]
        if outcome.get("timeout"):
            lines.append("- timeout: true")
        if outcome.get("floor_failure"):
            lines.append(f"- floor_failure: {outcome['floor_failure']}")
        if outcome.get("rejected"):
            lines.append("- rejected: true")
            if outcome.get("rejection"):
                lines.append(f"- rejection: {outcome['rejection']}")
        for index, anchor in enumerate(anchors, 1):
            lines.append(
                f"  - [{index}] {anchor.get('selector') or ''} | "
                f"{anchor.get('label') or ''} | {anchor.get('comment') or ''}"
            )
        blocks.append("\n".join(lines) + "\n")
    return "".join(blocks)

def valid_entries(preview_dir: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in preview_dir.glob("decision-round-*.json"):
        entry = load_entry(path)
        if entry is not None:
            entries.append(entry)
    return entries

def _ledger_record(entry: dict[str, Any]) -> dict[str, Any]:
    """T-086: the run-external registration for one committed round."""
    binding = entry["binding"]
    outcome = entry["outcome"]
    return {
        "round": int(binding["round"]),
        "decision_id": entry["decision_id"],
        "timestamp": entry["timestamp"],
        "confirmed": outcome["confirmed"],
        "floor_pass": outcome["floor_pass"],
        "aborted": outcome["aborted"],
        "binding_digest": binding["digest"],
    }


def _preview_dir_for(path: Path | None) -> Path:
    if path is not None:
        return path.parent
    scratch = Path.cwd() / ".scratch" / "preview-adapter" / "preview"
    scratch.mkdir(parents=True, exist_ok=True)
    return scratch


def _criteria_review_from_submission(
    submission: dict[str, Any], criteria: list[dict[str, str]]
) -> list[dict[str, Any]]:
    if not criteria:
        return []
    raw = submission.get("criteria_review")
    posted: dict[str, bool] = {}
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            criterion_id = str(item.get("id") or "").strip()
            if criterion_id:
                posted[criterion_id] = item.get("checked") is True
    return [
        {"id": item["id"], "title": item["title"], "checked": posted.get(item["id"], False)}
        for item in criteria
    ]


def _resolve_prototype(
    path_arg: str | None, html: str | None, round_n: int,
    preview_dir: Path,
) -> tuple[Path, str]:
    """Resolve prototype source to a path and compute its digest.

    Single source for prototype resolution: path mode reads the file, html
    mode computes from inline bytes. Returns (prototype_path, digest) so
    callers can build the binding without re-reading. Does NOT write the
    html file — that is _ensure_prototype's job.
    """
    if path_arg:
        prototype = Path(path_arg)
        if not prototype.is_file():
            raise ValueError(f"prototype path does not exist: {path_arg}")
        return prototype, prototype_html_digest(prototype.read_bytes())
    if not html:
        raise ValueError("path or html is required")
    return (
        preview_dir / prototype_name(round_n),
        prototype_html_digest(html.encode("utf-8")),
    )


def _ensure_prototype(path_arg: str | None, html: str | None, round_n: int,
                      preview_dir: Path) -> Path:
    """Resolve and materialize the prototype file on disk."""
    prototype, _ = _resolve_prototype(path_arg, html, round_n, preview_dir)
    if not path_arg:
        preview_dir.mkdir(parents=True, exist_ok=True)
        prototype.write_text(html, encoding="utf-8")
    return prototype


def _self_check(condition: bool, message: str) -> None:
    """Self-check assertion that still fires under `python -O`.

    A bare `assert` is compiled out under -O, so a self-check built from one
    reports success on a broken floor without ever running the comparison.
    """
    if not condition:
        raise AssertionError(message)


def self_check_floor() -> None:
    """ADR-0008 floor branch logic self-check (ponytail: one runnable check)."""
    cases = [
        ("empty + no anchors", "", [], False),
        ("whitespace-only feedback", "   \n  ", [], False),
        ("short feedback passes (structural floor)", "ok", [], True),
        ("short CJK feedback passes ('太挤了' is substantive)", "太挤了", [], True),
        ("'安师大' passes floor; semantic junk is G6's job (ADR-0008)", "安师大", [], True),
        ("longer feedback passes", "fix it", [], True),
        ("anchor with comment", "", [{"selector": "h2", "comment": "x"}], True),
        ("anchor no comment (0015 garbage)", "",
         [{"selector": "h2", "comment": ""}], False),
        ("anchor empty selector", "",
         [{"selector": "", "comment": "x"}], False),
        ("non-dict anchor", "", ["not-a-dict"], False),
        ("feedback + incomplete anchor still fails", "ok",
         [{"selector": "h2", "comment": ""}], False),
        ("two anchors one incomplete fails", "",
         [{"selector": "h2", "comment": "x"}, {"selector": "p", "comment": ""}], False),
        ("two anchors both complete passes", "",
         [{"selector": "h2", "comment": "x"}, {"selector": "p", "comment": "y"}], True),
        ("short feedback + good anchor passes", "hi",
         [{"selector": "h2", "comment": "x"}], True),
    ]
    for label, fb, anc, want in cases:
        got = evaluate_feedback_floor(fb, anc).passed
        _self_check(got == want, f"{label}: want {want}, got {got}")
    # The 2026-10-08 amendment added a third trigger, a validated visual batch
    # whose net effect changes a value. Every case above calls the floor with
    # has_visual_edits defaulted to False, so the branch the amendment added was
    # not covered by this check at all.
    #
    # Only one case below is sensitive to the flag. The floor returns before it
    # consults the flag whenever an anchor is incomplete or absent, so a case that
    # pairs the flag with an incomplete anchor asserts the anchor rule again and
    # covers nothing new; those live in the list above instead.
    edit_cases = [
        ("validated edits alone pass", "", [], True),
    ]
    for label, fb, anc, want in edit_cases:
        got = evaluate_feedback_floor(fb, anc, has_visual_edits=True).passed
        _self_check(got == want, f"{label} (with edits): want {want}, got {got}")
    # The flag itself is decided elsewhere, so the substance of the amendment is
    # only checked if that decision is checked. It is passed as a literal above.
    for label, edits, want in [
        ("a real change counts",
         [{"locator": "#a", "property": "color", "oldValue": "", "newValue": "red"}], True),
        ("a no-op does not count",
         [{"locator": "#a", "property": "color", "oldValue": "red", "newValue": "red"}], False),
        ("a chain undone to its baseline does not count", [
            {"locator": "#a", "property": "color", "oldValue": "", "newValue": "red"},
            {"locator": "#a", "property": "color", "oldValue": "red", "newValue": ""},
        ], False),
        ("a change and its reversal under two viewport labels do not count", [
            {"kind": "style", "viewport": "desktop", "locator": "#a",
             "property": "color", "oldValue": "", "newValue": "red"},
            {"kind": "style", "viewport": "mobile", "locator": "#a",
             "property": "color", "oldValue": "red", "newValue": ""},
        ], False),
        ("one surviving change beside an undone chain counts", [
            {"locator": "#a", "property": "color", "oldValue": "", "newValue": "red"},
            {"locator": "#a", "property": "color", "oldValue": "red", "newValue": ""},
            {"locator": "#a", "property": "padding", "oldValue": "8px", "newValue": "16px"},
        ], True),
        # 2026-10-09: only the parent shell's own edit is evidence. The
        # prototype shares the bridge window, so what it reports is not proof a
        # human reviewed anything, and neither is an agent's own tool call.
        ("a frame gesture alone does not count",
         [{"source": "frame", "locator": "#a", "property": "color",
           "oldValue": "", "newValue": "red"}], False),
        ("an agent tool edit alone does not count",
         [{"source": "agent", "locator": "#a", "property": "color",
           "oldValue": "", "newValue": "red"}], False),
        ("a case-only CSS value does not count",
         [{"kind": "style", "locator": "#a", "property": "color",
           "oldValue": "red", "newValue": "RED"}], False),
        ("a kind-only round trip does not count", [
            {"kind": "style", "locator": "#a", "property": "padding",
             "oldValue": "8px", "newValue": "16px"},
            {"kind": "layout", "locator": "#a", "property": "padding",
             "oldValue": "16px", "newValue": "8px"},
        ], False),
    ]:
        # These cases are about the net effect; the provenance cases declare
        # their own source, so the rest default to the reviewer's own shell.
        edits = [{"source": "shell", **edit} for edit in edits]
        batch = normalize_visual_batch({"edits": edits}, source_hash="self-check")
        got = has_effective_visual_edits(batch)
        _self_check(got == want, f"{label}: want {want}, got {got}")
    # An edit with no declared provenance is not attributable, and the shell
    # always declares one, so it cannot be evidence either. Asserted outside the
    # loop because that loop defaults a missing source to the shell.
    unattributed = normalize_visual_batch(
        {"edits": [{"kind": "style", "locator": "#a", "property": "color",
                    "oldValue": "", "newValue": "red"}]}, source_hash="self-check")
    _self_check(not has_effective_visual_edits(unattributed),
                "an edit with no declared source must not count")
    print("FLOOR SELF-CHECK PASSED")


class BrowserCollector(Protocol):
    def __call__(
        self,
        prototype: Path,
        summary: str,
        options: list[str],
        round_n: int,
        *,
        criteria: list[dict[str, str]],
    ) -> dict[str, Any]:
        ...

def _commit_projections_unlocked(preview_dir: Path, entry: dict[str, Any]) -> str:
    binding = entry["binding"]
    outcome = entry["outcome"]
    confirm_path = preview_dir / confirm_name(binding["round"])
    if confirm_path.is_file():
        try:
            load_confirm_for_entry(preview_dir, entry, allow_legacy=False)
        except ConfirmRecordError as exc:
            raise TransactionConflict(
                f"{exc}; use next round: {confirm_path}",
                retryable=False, round_n=int(binding["round"]),
                decision_id=str(entry["decision_id"]), artifact=str(confirm_path),
            ) from exc
    elif outcome["user_confirmed"]:
        atomic_write(confirm_path, json_text(_confirm_record(entry)))
    if outcome["user_confirmed"]:
        confirm_result = str(confirm_path)
    else:
        confirm_result = ""
    # Historical version files remain visible in log.md through the dedicated
    # compatibility owner (ADR-0027).
    from design_playbook.mcp.preview.compatibility import render_versions_log
    decision_log = render_all_decision_log(preview_dir)
    atomic_write(
        preview_dir / "log.md",
        render_versions_log(preview_dir, decision_log),
    )
    return confirm_result

def _commit_projections(preview_dir: Path, entry: dict[str, Any]) -> str:
    binding = entry["binding"]
    try:
        with directory_lock(preview_dir, PROJECTION_LOCK_NAME):
            return _commit_projections_unlocked(preview_dir, entry)
    except DirectoryLockError as exc:
        raise PreviewTransactionError(
            f"Preview projection lock failed: {exc}",
            retryable=True,
            round_n=int(binding["round"]),
            decision_id=str(entry["decision_id"]),
            artifact=str(preview_dir / PROJECTION_LOCK_NAME),
        ) from exc

def _result(entry: dict[str, Any], confirm_path: str) -> dict[str, Any]:
    binding = entry["binding"]
    outcome = entry["outcome"]
    result = {
        "confirmed": outcome["confirmed"],
        "floor_pass": outcome["floor_pass"],
        "selected_options": list(outcome["selected_options"]),
        "feedback": outcome["feedback"],
        "anchors": list(outcome["anchors"]),
        "round": binding["round"],
        "confirm_record_path": confirm_path,
        "aborted": outcome["aborted"],
        "skipped": bool(outcome.get("skipped")),
        "timeout": bool(outcome.get("timeout")),
        "decision_id": entry["decision_id"],
    }
    if outcome.get("criteria_review"):
        result["criteria_review"] = list(outcome["criteria_review"])
    if outcome.get("visual_edits"):
        result["visual_edits"] = dict(outcome["visual_edits"])
    if outcome.get("visual_edits_error"):
        result["visual_edits_error"] = str(outcome["visual_edits_error"])
    if outcome.get("visual_handoff"):
        result["visual_handoff"] = dict(outcome["visual_handoff"])
    return result

def run_preview_transaction(
    *,
    path_arg: str | None,
    html: str | None,
    summary: str,
    round_n: int,
    report_ref: str,
    options: list[str],
    collect: BrowserCollector,
    live_route_url: str = "",
    scene_set: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize, collect once, or repair one bound Preview decision."""
    if scene_set is not None:
        return _run_scene_set_transaction(
            path_arg=path_arg, html=html, summary=summary, round_n=round_n,
            report_ref=report_ref, options=options, collect=collect,
            scene_set_input=scene_set, live_route_url=live_route_url,
        )
    live_route_url = validate_live_route_url(live_route_url) if live_route_url else ""
    summary = summary.strip()
    report_ref = report_ref.strip()
    preview_dir = _preview_dir_for(Path(path_arg) if path_arg else None)
    resolution = resolve_criteria(report_ref, preview_dir=preview_dir)
    _prototype, prototype_hash = _resolve_prototype(
        path_arg, html, round_n, preview_dir,
    )
    binding = compute_binding_digest(
        round_n=round_n, prototype_html_hash=prototype_hash,
        report_ref=report_ref, summary=summary, options=options,
        route_url=live_route_url,
    )
    entry_path = preview_dir / decision_name(round_n)
    existing = load_entry(entry_path)
    decision_id = str(existing.get("decision_id") if existing else uuid.uuid4().hex)
    try:
        with _round_lock(
            preview_dir, round_n=round_n,
            binding_digest=binding["digest"], decision_id=decision_id,
        ):
            return _run_locked(
                path_arg=path_arg, html=html, summary=summary, round_n=round_n,
                report_ref=report_ref, options=options, collect=collect,
                criteria=resolution.criteria,
                criteria_reason=resolution.reason,
                preview_dir=preview_dir, prototype_hash=prototype_hash,
                binding=binding, decision_id=decision_id, live_route_url=live_route_url,
            )
    except PreviewTransactionError:
        raise
    except OSError as exc:
        confirm_path = preview_dir / confirm_name(round_n)
        log_path = preview_dir / "log.md"
        if not entry_path.is_file():
            artifact = entry_path
        else:
            entry = load_entry(entry_path)
            needs_confirm = bool(entry and entry["outcome"].get("user_confirmed"))
            if needs_confirm and not confirm_path.is_file():
                artifact = confirm_path
            else:
                artifact = log_path
        raise PreviewTransactionError(
            f"Preview persistence incomplete: {exc}", retryable=True,
            round_n=round_n, decision_id=decision_id, artifact=str(artifact),
        ) from exc

def _floor_verdict(
    *, rejected: bool, submission: dict[str, Any], timed_out: bool, is_skip: bool,
    raw_feedback: str, anchors: list[dict[str, Any]], has_visual_edits: bool,
) -> tuple[bool, str]:
    """The ADR-0008 floor decision for one submission: (floor_pass, floor_failure).

    Rejected and timed-out submissions never pass; a skip is an explicit exempt
    pass; anything else goes through the authoritative floor, where a validated
    visual batch that really changes a value can stand in for notes.
    """
    if rejected:
        return False, str(submission.get("floor_failure") or "")
    if timed_out:
        return False, "preview timed out waiting for user input"
    if is_skip:
        return True, ""
    floor = evaluate_feedback_floor(
        raw_feedback, anchors, has_visual_edits=has_visual_edits
    )
    return floor.passed, floor.reason

def _run_locked(
    *, path_arg: str | None, html: str | None, summary: str, round_n: int,
    report_ref: str, options: list[str], collect: BrowserCollector,
    criteria: list[dict[str, str]],
    preview_dir: Path, prototype_hash: str, binding: dict[str, Any],
    decision_id: str, criteria_reason: str = "", live_route_url: str = "",
) -> dict[str, Any]:
    entry_path = preview_dir / decision_name(round_n)
    # Re-resolve inside the lock to detect TOCTOU: if the path-mode file
    # changed between run_preview_transaction and lock acquisition, the
    # recomputed hash will not match binding["digest"].
    _prototype, locked_hash = _resolve_prototype(
        path_arg, html, round_n, preview_dir,
    )
    if locked_hash != prototype_hash:
        raise TransactionConflict(
            "prototype changed between binding and lock acquisition",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(_prototype),
        )

    existing = load_entry(entry_path)
    if existing is not None:
        # The bound live-route URL is inside the digest, so a replay of a
        # committed round does not touch the network: an unchanged request
        # returns the record and a changed one is a binding conflict.
        # A pre-live-route record and a static replay are the same request
        # (both mean "no live route") and repair from the record instead.
        if not binding_equivalent(existing["binding"], binding):
            raise TransactionConflict(
                f"round binding differs from durable decision; use next round: {round_n}",
                retryable=False, round_n=round_n,
                decision_id=str(existing["decision_id"]), artifact=str(entry_path),
            )
        # T-086: repair the run-external registration if a crash landed
        # between the entry write and the ledger append (append-only, idempotent).
        ledger.append_record(preview_dir, _ledger_record(existing))
        confirm_path = _commit_projections(preview_dir, existing)
        return _result(existing, confirm_path)

    legacy_confirm = preview_dir / confirm_name(round_n)
    if legacy_confirm.is_file():
        raise TransactionConflict(
            f"legacy confirm cannot be overwritten; use next round: {legacy_confirm}",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(legacy_confirm),
        )

    prototype = _ensure_prototype(path_arg, html, round_n, preview_dir)
    collect_options: dict[str, Any] = {"criteria": criteria}
    if criteria_reason:
        collect_options["criteria_reason"] = criteria_reason
    if live_route_url:
        collect_options["live_route_url"] = live_route_url
    submission = collect(prototype, summary, options, round_n, **collect_options)
    anchors = list(submission.get("anchors") or [])
    raw_feedback = str(submission.get("feedback") or "")
    feedback = _format_feedback(raw_feedback, anchors)
    criteria_review = _criteria_review_from_submission(submission, criteria)
    visual_edits = submission.get("visual_edits")
    if not isinstance(visual_edits, dict):
        visual_edits = {}
    visual_edits_error = str(submission.get("visual_edits_error") or "")
    visual_handoff: dict[str, Any] = {}
    if visual_edits.get("edits") and not visual_edits_error:
        try:
            visual_handoff = build_agent_handoff(
                visual_edits,
                # The browser collector validated the batch against a source
                # it observed live; re-observing here would be a second fetch
                # inside the same round and could only race itself.
                current_source_hash=(
                    str(submission.get("visual_source_hash") or "")
                    or observe_visual_source(prototype, live_route_url)
                ),
                route_url=live_route_url,
            )
        except (ValueError, OSError) as exc:
            visual_edits_error = str(exc)
    # ADR-0008 amendment (2026-10-08): only a batch that validated against the
    # current source/route and whose net effect actually changes a value can
    # stand in for notes. A no-op or fully undone chain must not confirm.
    visual_edits_effective = bool(visual_handoff) and has_effective_visual_edits(visual_edits)
    rejected = bool(submission.get("rejected"))
    aborted = bool(submission.get("aborted"))
    # T-086: a collect timeout is a system state, never user feedback —
    # it must not be fed to the ADR-0008 floor (the "timeout waiting for
    # user" text previously passed the floor as if the user wrote it).
    timed_out = bool(submission.get("timeout"))
    choice = str(submission.get("choice") or "")
    selected = [] if aborted or rejected or not choice else [choice]

    confirm_labels = {label.casefold() for label in CONFIRM_LABELS}
    skip_labels = {label.casefold() for label in SKIP_LABELS}
    # A skip is an explicit exempt pass (ADR-0008 amendment): never a
    # confirm, the floor is not evaluated against it, and it never
    # satisfies G5 on its own - no confirm record is written.
    is_skip = choice.casefold() in skip_labels
    user_confirmed = (
        not aborted and not rejected and choice.casefold() in confirm_labels
    )
    floor_pass, floor_failure = _floor_verdict(
        rejected=rejected,
        submission=submission,
        timed_out=timed_out,
        is_skip=is_skip,
        raw_feedback=raw_feedback,
        anchors=anchors,
        has_visual_edits=visual_edits_effective,
    )
    confirmed = user_confirmed and floor_pass

    served_hash = str(submission.get("prototype_html_hash") or prototype_hash)
    if served_hash != prototype_hash:
        raise TransactionConflict(
            "served prototype hash differs from request binding",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(prototype),
        )
    entry = {
        "schema_version": ENTRY_SCHEMA_VERSION,
        "decision_id": decision_id,
        "timestamp": _now_iso(),
        "prototype_mode": "path" if path_arg else "html",
        "prototype_path": str(prototype),
        "binding": binding,
        "outcome": {
            "confirmed": confirmed,
            "user_confirmed": user_confirmed,
            "floor_pass": floor_pass,
            "floor_failure": floor_failure,
            "selected_options": selected,
            "feedback": feedback,
            "anchors": anchors,
            "aborted": aborted,
            "rejected": rejected,
            "rejection": str(submission.get("rejection") or ""),
            "skipped": is_skip,
            "timeout": timed_out,
            "visual_edits": visual_edits,
            "visual_edits_error": visual_edits_error,
        },
    }
    # Only a real handoff is recorded: an absent batch must not add an empty
    # `visual_handoff` key to every decision entry (artifact parity).
    if visual_handoff:
        entry["outcome"]["visual_handoff"] = visual_handoff
    if criteria_review:
        entry["outcome"]["criteria_review"] = criteria_review
    # A damaged prior round must fail typed before this decision lands,
    # whatever kind the new round is (F15). Rendering every existing entry is
    # the same projection the commit will write.
    try:
        render_all_decision_log(preview_dir)
    except TransactionConflict:
        raise
    except scene_set.SceneSetReadError as exc:
        raise TransactionConflict(
            f"a preview decision round cannot be rendered; use next round: {exc}",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(preview_dir / "log.md"),
        ) from exc
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise TransactionConflict(
            "a preview decision round is damaged and cannot be rendered; "
            f"use next round: {exc}",
            retryable=False, round_n=round_n, decision_id=decision_id,
            artifact=str(preview_dir / "log.md"),
        ) from exc
    atomic_write(entry_path, json_text(entry))
    # T-086: register the committed round outside the run tree so the
    # G5 gate survives records being moved/renamed/deleted from preview/.
    ledger.append_record(preview_dir, _ledger_record(entry))
    confirm_path = _commit_projections(preview_dir, entry)
    return _result(entry, confirm_path)
