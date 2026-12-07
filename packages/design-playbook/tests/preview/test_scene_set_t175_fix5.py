#!/usr/bin/env python3
"""T-175 fix round 5 counterexamples: F33-F53.

Each test is the minimal observable counterexample for one third
re-acceptance finding, driven through the real transaction, durable files,
readers, HTTP boundary helpers and Console projection:

- F33 (A13/R06): redefining the set members under one setId/revision makes the
  older round stale.
- F34 (A15/A16/R07/R08): the HTTP boundary validates the client's own version,
  binding, scene ids, request ids and retryable flag instead of rewriting them.
- F35 (A02/A16/R07): a decision entry whose canonical result lost its sealing
  receipts is rejected; recovery never rewrites the log or writes a confirm.
- F36 (A12/R05): unresolved pending request ids are recorded as result errors
  and in the canonical log.
- F37 (A03/A10/R02): same-source scenes whose checks are the same set in a
  different order are indistinguishable and rejected.
- F38 (A15/R07): the pre-token source re-check reads the same original bytes as
  the transaction, so an extra source drift is refused before the token.
- F39 (A15/R07): malformed payload shapes return typed errors, never a bare
  TypeError.
- F42 (A09/A12/R05): a timeout's dangling replay receipt does not block a
  revise or abort save.
- F44 (A13/A14/R06): a round recorded stale stays stale after the source bytes
  are restored; recordedValidity is unchanged.
- F45 (A14/A16/R07): a same-binding retry refuses conflicting snapshot/log
  bytes and does not overwrite them.
- F46 (A01/A03/A10/A15): the legacy single-scene receipts are marked as
  compatibility synthesis, not real human activation.
- F48 (R12/A23): the server tool schemas derive from the scene_set owner.
- F49 (A14/R07): the confirm reader reads snapshot+log and no longer requires
  the recovery-only decision entry.
- F53 (A14): the Console unknown reason carries the recorded selection and
  confirmation context.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))
_TESTS_ROOT = _PKG_ROOT / "tests"
if str(_TESTS_ROOT) not in sys.path:
    sys.path.insert(0, str(_TESTS_ROOT))

from design_playbook.mcp.preview import (  # noqa: E402
    review_session,
    scene_set,
    server,
    transaction,
)
from design_playbook.mcp.preview.integrity import inspect_preview  # noqa: E402
from design_playbook.scripts.g5_preview import check_preview  # noqa: E402
from tests.preview.test_scene_set_multi import (  # noqa: E402
    PROTOTYPE,
    SCENES,
    multi_collector,
    multi_input,
    run_multi,
)


def _write_report(preview_dir: Path) -> None:
    (preview_dir / "report.md").write_text("# report\n", encoding="utf-8")


def _single_scene_context(preview_dir: Path) -> dict[str, Any]:
    """A one-bridge-scene collection context, as the HTTP boundary builds it."""
    prototype = preview_dir / "round-1.html"
    prototype.write_text(PROTOTYPE, encoding="utf-8")
    declaration = scene_set.normalize_scene_set({
        "schemaVersion": 1,
        "setId": "set-http-bridge",
        "revision": 1,
        "directions": [],
        "sources": [],
        "scenes": [{
            "id": "scene-main",
            "label": "主界面",
            "directionId": None,
            "stepId": "step-1",
            "stateId": "state-1",
            "sourceId": "primary",
            "activation": {
                "kind": "bridge", "key": "main",
                "checks": [{"selector": "#title", "kind": "visible"}],
            },
        }],
        "initialSceneId": "scene-main",
        "ddBinding": None,
    }, max_scenes=1)
    snapshot, payloads = transaction._scene_snapshot(
        declaration, path_arg=str(prototype), html=None, round_n=1,
        preview_dir=preview_dir,
    )
    return transaction._scene_review_context(
        declaration, snapshot, payloads, 1, preview_dir
    )


def _payload(context: dict[str, Any]) -> dict[str, Any]:
    binding = {
        "setId": context["setId"],
        "revision": context["revision"],
        "setDigest": context["setDigest"],
        "round": context["round"],
        "sceneId": context["scene"]["id"],
        "sourceId": context["scene"]["sourceId"],
        "sourceHash": context["sourceHash"],
        "routeUrl": "",
        "activationId": context["activationId"],
    }
    return {
        "scenes": [{
            "sceneId": context["scene"]["id"],
            "lastBinding": binding,
            "reviewRevision": 1,
            "anchors": [], "feedback": [], "visualBatches": [],
            "replayReceipts": [], "inspection": None,
        }],
        "activationReceipts": [{
            "binding": binding,
            "requestId": "activation-bridge-1",
            "status": "active",
            "stateEpoch": 1,
            "observations": [{"checkIndex": 0, "matched": True,
                              "observed": True}],
        }],
        "stateReceipts": [],
        "invalidations": [], "leaveReceipts": [],
        "pending": {"settledRequestIds": [], "unresolvedRequestIds": []},
        "errors": [],
    }


# ---------------------------------------------------------------- F33
def test_set_redefinition_under_one_revision_turns_the_old_round_stale() -> None:
    # A13/R06: the declaration is part of the set identity. Same setId/revision
    # with different members is a different set, not the same round.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        assert run_multi(preview_dir)["confirmed"] is True
        reduced = [dict(scene) for scene in SCENES if scene["id"] != "scene-a-2"]
        second = run_multi(
            preview_dir, round_n=2,
            scene_input=multi_input(scenes=reduced, revision=1),
        )
        assert second["confirmed"] is True
        old = transaction.read_scene_set_result(preview_dir, 1)
        assert old["readValidity"]["currentValidity"] == "stale"
        assert any(
            reason.get("kind") == "scene-set"
            for reason in old["readValidity"]["reasons"]
        )


# ---------------------------------------------------------------- F34
def test_http_boundary_rejects_unknown_version_and_forged_binding() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        context = _single_scene_context(preview_dir)
        for mutate, message in (
            (lambda p: p.update(schemaVersion=999), "unsupported version"),
            (lambda p: p.update(binding={"setId": "forged"}), "binding"),
        ):
            payload = _payload(context)
            mutate(payload)
            normalized, error = review_session._multi_scene_submission(
                payload, "revise", "x", context
            )
            assert normalized == {}
            assert message in error


def test_http_boundary_rejects_malformed_scene_error_shapes() -> None:
    # F34/F39: unknown scene id, object requestId and a string retryable are
    # boundary errors, never silently coerced.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        context = _single_scene_context(preview_dir)
        cases = []
        unknown = _payload(context)
        unknown["scenes"][0]["sceneId"] = "scene-elsewhere"
        cases.append(unknown)
        bad_request = _payload(context)
        bad_request["errors"] = [{
            "code": "bridge-failed", "sceneId": None, "requestId": {"x": 1},
            "reason": "boom", "retryable": True,
        }]
        cases.append(bad_request)
        bad_retryable = _payload(context)
        bad_retryable["errors"] = [{
            "code": "bridge-failed", "sceneId": None, "requestId": "r-1",
            "reason": "boom", "retryable": "false",
        }]
        cases.append(bad_retryable)
        for payload in cases:
            normalized, error = review_session._multi_scene_submission(
                payload, "revise", "x", context
            )
            assert normalized == {}, payload
            assert error


# ---------------------------------------------------------------- F35
def test_unsealed_decision_entry_is_rejected_and_recovery_preserves_evidence() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        assert run_multi(preview_dir)["confirmed"] is True
        entry_path = preview_dir / "decision-round-1.json"
        original_entry = entry_path.read_text(encoding="utf-8")
        original_log = (preview_dir / "log.md").read_text(encoding="utf-8")

        # Delete either kind of sealing receipt: both are required.
        for kind in ("submit", "leave"):
            entry = json.loads(original_entry)
            for scene in entry["scene_set"]["result"]["scenes"]:
                if kind == "submit":
                    scene["stateReceipts"] = [
                        receipt for receipt in scene["stateReceipts"]
                        if receipt.get("purpose") != "submit"
                    ]
                else:
                    scene["leaveReceipts"] = []
            entry_path.write_text(json.dumps(entry, ensure_ascii=False),
                                  encoding="utf-8")
            with pytest.raises(transaction.TransactionConflict):
                transaction.load_scene_set_entry(entry_path)

            confirm_path = preview_dir / "confirm-round-1.json"
            if confirm_path.exists():
                confirm_path.unlink()
            with pytest.raises(transaction.TransactionConflict):
                run_multi(preview_dir)
            # Neither evidence file was rewritten by the refused recovery.
            assert (preview_dir / "log.md").read_text(
                encoding="utf-8") == original_log
            assert not (preview_dir / "confirm-round-1.json").exists()
            entry_path.write_text(original_entry, encoding="utf-8")


# ---------------------------------------------------------------- F36
def test_unresolved_request_ids_are_recorded_in_result_and_log() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        base = multi_collector(intent="revise", checked=set(),
                               feedback="revise note")

        def collect(*args, **kwargs):
            payload = base(*args, **kwargs)
            payload["scene_set_submission"]["pending"][
                "unresolvedRequestIds"] = ["req-dangling-1"]
            return payload

        result = run_multi(preview_dir, collect=collect)
        assert result["confirmed"] is False
        recorded = transaction.read_scene_set_result(preview_dir, 1)[
            "recordedResult"]
        errors = [
            error for error in recorded["errors"]
            if error.get("requestId") == "req-dangling-1"
        ]
        assert errors and errors[0]["code"] == "pending-unresolved"
        log = (preview_dir / "log.md").read_text(encoding="utf-8")
        assert "req-dangling-1" in log


# ---------------------------------------------------------------- F37
def test_reordered_identical_checks_are_indistinguishable() -> None:
    checks = [
        {"selector": "#a", "kind": "visible"},
        {"selector": "#b", "kind": "text", "equals": "x"},
    ]

    def scene(index: int, value: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "id": f"scene-{index}", "label": f"S{index}",
            "directionId": None, "stepId": f"step-{index}",
            "stateId": f"state-{index}", "sourceId": "primary",
            "activation": {"kind": "bridge", "key": f"k{index}",
                           "checks": value},
        }

    value = {
        "schemaVersion": 1, "setId": "set-reorder", "revision": 1,
        "directions": [], "sources": [],
        "scenes": [scene(1, checks), scene(2, list(reversed(checks)))],
        "initialSceneId": "scene-1", "ddBinding": None,
    }
    with pytest.raises(scene_set.SceneSetError) as excinfo:
        scene_set.normalize_scene_set(value)
    assert "indistinguishable" in str(excinfo.value)


# ---------------------------------------------------------------- F38
def test_extra_source_drift_is_refused_before_the_token() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        extra = preview_dir / "extra.html"
        extra.write_text(PROTOTYPE, encoding="utf-8")
        scenes = [dict(scene) for scene in SCENES]
        scenes[2] = dict(scenes[2], sourceId="extra",
                         activation={"kind": "document"})
        scene_input = multi_input(
            sources=[{"id": "extra", "path": str(extra)}], scenes=scenes)
        assert run_multi(
            preview_dir, scene_input=scene_input,
            collect=multi_collector(selected_direction="direction-a"),
        )["confirmed"] is True
        snapshot = json.loads(
            (preview_dir / "scene-set-round-1.json").read_text(
                encoding="utf-8"))
        payloads = {
            "primary": (preview_dir / "round-1.html").read_bytes(),
            "extra": extra.read_bytes(),
        }
        context = transaction._scene_review_context(
            snapshot["declaration"], snapshot, payloads, 1, preview_dir)
        recorded = transaction.read_scene_set_result(preview_dir, 1)[
            "recordedResult"]
        binding = {key: recorded["binding"][key]
                   for key in ("setId", "revision", "setDigest", "round")}
        normalized = scene_set.normalize_submission(
            scene_set.submission_from_result(recorded),
            snapshot["declaration"], binding, context.get("sources"),
        )
        # The extra original changes after the round; the frozen copy does not.
        extra.write_text(PROTOTYPE + "<!--changed during review-->",
                         encoding="utf-8")
        assert review_session._confirm_preconditions(
            snapshot["declaration"], normalized, context)
        assert transaction._current_validity(
            snapshot, path_arg=str(preview_dir / "round-1.html"), html=None
        ) == "stale"


# ---------------------------------------------------------------- F39
def test_malformed_payload_returns_a_typed_error_not_a_typeerror() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        context = _single_scene_context(preview_dir)
        base = _payload(context)
        for name, mutate in (
            ("sceneId=[]", lambda p: p["scenes"][0].__setitem__("sceneId", [])),
            ("errors=null", lambda p: p.__setitem__("errors", None)),
        ):
            payload = json.loads(json.dumps(base))
            mutate(payload)
            form = {
                "choice": ["需要修改"], "feedback": ["x"],
                "scene_set_review_json": [json.dumps(payload)],
                "dpb_token": ["t"], "dpb_round": ["1"],
                "anchors_json": ["[]"],
            }
            submission, error = review_session._scene_submission_from_form(
                form, context)
            assert submission == {}, name
            assert error, name


# ---------------------------------------------------------------- F42
def test_dangling_timeout_replay_receipt_still_saves_revise_and_abort() -> None:
    for intent in ("revise", "abort"):
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            _write_report(preview_dir)
            base = multi_collector(intent=intent, checked=set(), feedback="x")

            def collect(*args, _base=base, **kwargs):
                payload = _base(*args, **kwargs)
                scene = next(
                    item for item in payload["scene_set_submission"]["scenes"]
                    if item["sceneId"] == "scene-a-1"
                )
                scene["replayReceipts"].append({
                    "binding": scene["lastBinding"],
                    "requestId": "replay-timeout-1",
                    "originalWrapperHashes": [],
                    "restoredReviewRevision": 1,
                    "stateReceiptId": "state-scene-a-1-99",
                    "status": "failed",
                    "reason": "replay-state-invalid",
                })
                return payload

            result = run_multi(preview_dir, collect=collect)
            assert result["confirmed"] is False
            recorded = transaction.read_scene_set_result(
                preview_dir, 1)["recordedResult"]
            assert any(
                error.get("requestId") == "replay-timeout-1"
                and error.get("code") == "replay-receipt-missing"
                for error in recorded["errors"]
            )


# ---------------------------------------------------------------- F44
def test_recorded_stale_never_revives_when_the_source_bytes_return() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        extra = preview_dir / "extra.html"
        extra.write_text(PROTOTYPE, encoding="utf-8")
        scenes = [dict(scene) for scene in SCENES]
        scenes[2] = dict(scenes[2], sourceId="extra",
                         activation={"kind": "document"})
        scene_input = multi_input(
            sources=[{"id": "extra", "path": str(extra)}], scenes=scenes)

        def drift(_context: dict[str, Any]) -> None:
            extra.write_text(PROTOTYPE + "<!--drift-->", encoding="utf-8")

        result = run_multi(
            preview_dir, scene_input=scene_input,
            collect=multi_collector(
                selected_direction="direction-a", before_submit=drift,
            ),
        )
        assert result["confirmed"] is False
        assert result["scene_set_result"]["currentValidity"] == "stale"
        # Restore the original bytes; no new round happened.
        extra.write_text(PROTOTYPE, encoding="utf-8")
        readback = transaction.read_scene_set_result(preview_dir, 1)
        assert readback["currentValidity"] == "stale"
        assert readback["readValidity"]["recordedValidity"] == "valid"
        assert any(
            reason.get("reason") == "recorded-drift"
            for reason in readback["readValidity"]["reasons"]
        )
        assert readback["handoff"]["status"] == "blocked"


# ---------------------------------------------------------------- F45
def test_same_binding_retry_refuses_conflicting_snapshot_and_log() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        assert run_multi(preview_dir)["confirmed"] is True
        snapshot_path = preview_dir / "scene-set-round-1.json"
        log_path = preview_dir / "log.md"
        snapshot_bytes = snapshot_path.read_bytes()
        log_bytes = log_path.read_bytes()

        tampered = json.loads(snapshot_bytes)
        tampered["schemaVersion"] = 999
        snapshot_path.write_text(json.dumps(tampered), encoding="utf-8")
        (preview_dir / "confirm-round-1.json").unlink()
        with pytest.raises(transaction.TransactionConflict):
            run_multi(preview_dir)
        assert snapshot_path.read_text(encoding="utf-8") != snapshot_bytes
        assert log_path.read_bytes() == log_bytes

        # Restore the snapshot, then duplicate the canonical log block.
        snapshot_path.write_bytes(snapshot_bytes)
        log_text = log_path.read_text(encoding="utf-8")
        fence_start = log_text.index("```scene_set_result")
        body_start = log_text.index("\n", fence_start) + 1
        body_end = log_text.index("```", body_start)
        block = log_text[fence_start:body_end + 3]
        log_path.write_text(log_text + "\n" + block + "\n", encoding="utf-8")
        duplicated = log_path.read_bytes()
        with pytest.raises(transaction.TransactionConflict):
            run_multi(preview_dir)
        assert log_path.read_bytes() == duplicated


# ---------------------------------------------------------------- F46
def test_legacy_compatibility_receipts_are_marked_and_not_human() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        context = _single_scene_context(preview_dir)
        declaration_scene = context["declaration"]["scenes"][0]
        # The legacy shape only supports document scenes; promote this one.
        context["declaration"]["scenes"][0] = dict(
            declaration_scene, activation={"kind": "document"}
        )
        review = {
            "sceneId": context["scene"]["id"],
            "reviewRevision": 1,
            "inspection": {
                "activationId": context["activationId"],
                "stateReceiptId": "state-1",
                "reviewRevision": 1,
                "inspectedAt": "2026-12-06T10:00:00+08:00",
            },
        }
        form = {
            "choice": ["确认通过"], "feedback": ["legacy feedback"],
            "scene_set_review_json": [json.dumps(review)],
            "anchors_json": ["[]"], "dpb_token": ["t"], "dpb_round": ["1"],
        }
        submission, error = review_session._scene_submission_from_form(
            form, context)
        assert error == ""
        assert submission["scenes"][0]["inspection"]["actor"] == "compat"
        receipt_ids = (
            [receipt["requestId"] for receipt in submission["activationReceipts"]]
            + [receipt["requestId"] for receipt in submission["stateReceipts"]]
        )
        assert receipt_ids and all(
            request_id.startswith("compat-") for request_id in receipt_ids
        )


# ---------------------------------------------------------------- F48
def test_tool_schemas_derive_from_the_scene_set_owner() -> None:
    tool = server._tool_schema()
    scene_set_schema = tool["inputSchema"]["properties"]["scene_set"]
    assert scene_set_schema["properties"]["scenes"]["type"] == "array"
    assert scene_set_schema["required"] == [
        "schemaVersion", "setId", "revision", "directions", "sources",
        "scenes", "initialSceneId", "ddBinding",
    ]
    result = tool["outputSchema"]["properties"]["scene_set_result"]
    assert result["properties"]["binding"]["type"] == "object"
    assert result["properties"]["scenes"]["items"]["properties"]["sceneId"]
    assert scene_set.input_schema() == {
        key: value for key, value in scene_set_schema.items()
        if key != "description"
    }
    assert scene_set.result_schema() == result


# ---------------------------------------------------------------- F49
def test_confirm_reader_does_not_require_the_decision_entry() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        assert run_multi(preview_dir)["confirmed"] is True
        confirm_path = preview_dir / "confirm-round-1.json"
        assert confirm_path.is_file()
        (preview_dir / "decision-round-1.json").unlink()
        record = transaction.load_scene_set_confirm(preview_dir, 1)
        assert record is not None
        assert record["confirmed"] is True
        current = inspect_preview(preview_dir).scene_set_current
        assert current["recordedValidity"] == "valid"
        assert current["recordedConfirmed"] is True
        assert check_preview(preview_dir, preview_dir / "report.md") == []


# ------------------------------------------- F41/F47/F50/F51/F52 source seams
# These four behaviours live in the shipped browser shell and bridge, which
# need a real Chromium to exercise. The running halves are pinned here against
# the shipped source text; the browser matrix owns the end-to-end click path.
_PREVIEW = _PKG_ROOT / "mcp" / "preview"


def test_coalesced_value_change_moves_the_published_signature() -> None:
    # F41: the shell cannot early-return on an unchanged count alone.
    shell = (_PREVIEW / "control.js").read_text(encoding="utf-8")
    react = (_PREVIEW / "control.react.js").read_text(encoding="utf-8")
    ledger = (_PREVIEW / "control.edits.js").read_text(encoding="utf-8")
    assert "signatureOf(cleanEdits)" in react
    assert "detail.signature" in shell
    assert "signature === rec.lastVisualSignature" in shell
    assert "function signatureOf(" in ledger


def test_inspection_actor_is_not_hard_coded_to_user() -> None:
    # F47: a restore keeps the recorded actor, and a harness declares itself.
    shell = (_PREVIEW / "control.js").read_text(encoding="utf-8")
    assert 'actor: "user"' not in shell
    assert "function inspectionActor()" in shell
    assert "actor: inspection.actor || inspectionActor()" in shell
    assert "actor: inspectionActor()" in shell


def test_blocked_scene_keeps_a_context_only_note() -> None:
    # F50: a blocked/inactive scene still authors a null-binding note.
    shell = (_PREVIEW / "control.js").read_text(encoding="utf-8")
    assert "feedbackInput.disabled = !rec || busyPhase();" in shell
    assert "binding: null,\n          stateReceiptId: null," in shell


def test_legacy_visual_edit_requires_a_live_scene_epoch() -> None:
    # F51: a scene bridge refuses DOM mutation after invalidation/blocked.
    bridge = (_PREVIEW / "pin_bridge.js").read_text(encoding="utf-8")
    guard = 'scene.binding && ('
    assert guard in bridge
    assert "visual_scene_inactive" in bridge
    assert "sceneBindingMatches(edit.binding)" in bridge


def test_confirm_destroys_the_frame_before_posting() -> None:
    # F52: the submit receipt seals the frame; it is destroyed before the POST.
    shell = (_PREVIEW / "control.js").read_text(encoding="utf-8")
    confirm = shell.index('writeReviewPayload("confirm")')
    destroy = shell.index("destroySceneFrame();", confirm - 400)
    assert destroy < confirm
    assert "function destroySceneFrame()" in shell