#!/usr/bin/env python3
"""T-174: edit settlement, replay, net effects and modify-then-rereview.

Behavioural tests for A07/A09/A11/A12/A13/A14 driven through the real
``run_preview_transaction``, the real durable files and the closed-service
readers. A collector stands in for the browser shell: it emits the per-scene
receipts, sealed visual-batch wrappers and replay receipts the shell produces.
The real browser proof of the same flow lives in
``test_scene_set_edit_browser.py``.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
_TESTS_ROOT = _PKG_ROOT / "tests"
for _path in (_PKG_ROOT, _TESTS_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from design_playbook.mcp.preview import scene_set, transaction  # noqa: E402
from design_playbook.mcp.preview import ledger  # noqa: E402
from design_playbook.mcp.preview.integrity import inspect_preview  # noqa: E402
from tests.preview.test_scene_set_multi import (  # noqa: E402
    PROTOTYPE,
    _activation_id,
    _observation,
    _scene_binding,
    multi_input,
)


def _edit(
    locator: str, prop: str, old: str, new: str, *,
    kind: str = "style", viewport: str = "desktop", source: str = "shell",
) -> dict[str, Any]:
    return {
        "kind": kind,
        "viewport": viewport,
        "locator": locator,
        "property": prop,
        "oldValue": old,
        "newValue": new,
        "source": source,
    }


def _batch(
    ctx: dict[str, Any], scene_id: str, visit: int, edits: list[dict[str, Any]],
    *, source_hash: str | None = None, status: str = "pending",
    batch_hash: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    binding = _scene_binding(ctx, scene_id, _activation_id(scene_id, visit))
    batch: dict[str, Any] = {
        "schemaVersion": 1,
        "status": status,
        "sourceHash": source_hash if source_hash is not None else binding["sourceHash"],
        "routeUrl": binding["routeUrl"],
        "edits": edits,
    }
    if batch_hash is not None:
        batch["batchHash"] = batch_hash
    return binding, batch


def _wrapper(
    binding: dict[str, Any], request_id: str, batch: dict[str, Any],
    wrapper_hash: str,
) -> dict[str, Any]:
    return {
        "binding": binding,
        "stateReceiptId": request_id,
        "batch": batch,
        "wrapperHash": wrapper_hash,
    }


def _receipt(
    binding: dict[str, Any], request_id: str, purpose: str, epoch: int = 1,
    *, status: str = "valid",
) -> dict[str, Any]:
    return {
        "binding": binding,
        "requestId": request_id,
        "stateEpoch": epoch,
        "purpose": purpose,
        "status": status,
        "observations": [_observation(0)],
    }


def edit_collector(
    *,
    intent: str = "confirm",
    selected_direction: str | None = "direction-b",
    visited: set[str] | None = None,
    checked: set[str] | None = None,
    left: set[str] | None = None,
    submit_scene: str | None = "scene-b-2",
    visuals: dict[str, list[dict[str, Any]]] | None = None,
    replays: dict[str, list[dict[str, Any]]] | None = None,
    extra_activations: dict[str, int] | None = None,
    review_revisions: dict[str, int] | None = None,
    failed_scenes: set[str] | None = None,
    errors: list[dict[str, Any]] | None = None,
    pending_unresolved: list[str] | None = None,
    feedback: str = "",
    anchors: dict[str, list[dict[str, Any]]] | None = None,
):
    """Build a shell-shaped collection submission with sealed edit segments.

    ``visuals[scene]`` entries are ``{"visit", "edits", "request_id"?,
    "wrapper_hash"?, "status"?}``; each becomes one wrapper and one purpose
    ``edit`` state receipt on that visit. ``replays[scene]`` entries are
    ``{"visit", "originalWrapperHashes", "status", "reason"?}``.
    """
    visuals = visuals or {}
    replays = replays or {}
    extra_anchors = anchors or {}

    def collect(
        prototype: Path, summary: str, options: list[str], round_n: int,
        *, criteria: list[dict[str, str]],
        scene_set_context: dict[str, Any] | None = None, **kwargs: object,
    ) -> dict[str, Any]:
        assert scene_set_context is not None
        ctx = scene_set_context
        declaration = ctx["declaration"]
        required = set(
            scene_set.required_scene_ids(declaration, selected_direction)
        )
        visited_ids = set(visited) if visited is not None else {
            scene["id"] for scene in declaration["scenes"]
        }
        checked_ids = set(checked) if checked is not None else (
            required if intent in ("confirm", "revise") else set()
        )
        failed = set(failed_scenes or ())
        activations: dict[str, int] = dict(extra_activations or {})
        for scene_id, segments in visuals.items():
            for segment in segments:
                activations[scene_id] = max(
                    activations.get(scene_id, 1), int(segment.get("visit", 1))
                )
        for scene_id, receipts in replays.items():
            for receipt in receipts:
                activations[scene_id] = max(
                    activations.get(scene_id, 1), int(receipt.get("visit", 1))
                )
        revisions = dict(review_revisions or {})

        activation_receipts: list[dict[str, Any]] = []
        state_receipts: list[dict[str, Any]] = []
        leave_receipts: list[dict[str, Any]] = []
        scene_entries: list[dict[str, Any]] = []

        for scene in declaration["scenes"]:
            scene_id = scene["id"]
            is_visited = (
                scene_id in visited_ids
                or scene_id in visuals
                or scene_id in replays
            )
            visits = max(1, activations.get(scene_id, 1)) if is_visited else 0
            latest_binding = None
            for visit in range(1, visits + 1):
                binding = _scene_binding(
                    ctx, scene_id, _activation_id(scene_id, visit)
                )
                latest_binding = binding
                failed_visit = scene_id in failed and visit == visits
                activation_receipts.append({
                    "binding": dict(binding),
                    "requestId": f"activation-{scene_id}-{visit}",
                    "status": "failed" if failed_visit else "active",
                    "stateEpoch": 1,
                    "observations": [] if failed_visit else [_observation(0)],
                    "reason": "check-failed" if failed_visit else "",
                })
            if latest_binding is None:
                latest_binding = _scene_binding(
                    ctx, scene_id, _activation_id(scene_id, 1)
                )
            wrappers: list[dict[str, Any]] = []
            for index, segment in enumerate(visuals.get(scene_id, [])):
                visit = int(segment.get("visit", 1))
                request_id = str(
                    segment.get("request_id")
                    or f"edit-{scene_id}-{visit}-{index + 1}"
                )
                binding, batch = _batch(
                    ctx, scene_id, visit, segment.get("edits") or [],
                    source_hash=segment.get("source_hash"),
                    status=segment.get("status", "pending"),
                    batch_hash=segment.get("batch_hash"),
                )
                if segment.get("batch_override") is not None:
                    batch = segment["batch_override"]
                    binding = _scene_binding(
                        ctx, scene_id, _activation_id(scene_id, visit)
                    )
                state_receipts.append(_receipt(
                    binding, request_id, segment.get("purpose", "edit"),
                    status=segment.get("receipt_status", "valid"),
                ))
                wrappers.append(_wrapper(
                    binding, request_id, batch,
                    str(segment.get("wrapper_hash") or f"w-{scene_id}-{index + 1}"),
                ))
            replay_receipts: list[dict[str, Any]] = []
            for index, replay in enumerate(replays.get(scene_id, [])):
                visit = int(replay.get("visit", 2))
                binding = _scene_binding(
                    ctx, scene_id, _activation_id(scene_id, visit)
                )
                request_id = str(
                    replay.get("request_id")
                    or f"replay-{scene_id}-{visit}-{index + 1}"
                )
                state_receipts.append(_receipt(binding, request_id, "replay"))
                record: dict[str, Any] = {
                    "binding": binding,
                    "requestId": request_id,
                    "originalWrapperHashes": list(
                        replay.get("originalWrapperHashes") or []
                    ),
                    "restoredReviewRevision": int(
                        replay.get("restoredReviewRevision", 1)
                    ),
                    "stateReceiptId": request_id,
                    "status": replay.get("status", "restored"),
                }
                if record["status"] == "failed":
                    record["reason"] = replay.get("reason", "replay-failed")
                replay_receipts.append(record)
            anchor_records = []
            for index, anchor in enumerate(
                (extra_anchors or kwargs.get("anchors") or {}).get(scene_id, []), 1
            ):
                binding = _scene_binding(
                    ctx, scene_id, _activation_id(scene_id, visits)
                )
                receipt_id = f"capture-{scene_id}-{index}"
                state_receipts.append(_receipt(binding, receipt_id, "capture"))
                anchor_records.append({
                    "anchorId": f"anchor-{scene_id}-{index}",
                    "binding": binding,
                    "stateReceiptId": receipt_id,
                    "selector": anchor["selector"],
                    "comment": anchor["comment"],
                    "label": "",
                    "tag": "copy",
                    "geometry": {
                        "rect": {"x": 8, "y": 8, "width": 24, "height": 24},
                        "coordinateSpace": "frame-viewport-css-px",
                        "viewport": {"width": 1024, "height": 768, "dpr": 1},
                        "scroll": {"x": 0, "y": 0},
                        "shellScale": 1,
                    },
                })
            inspection = None
            if scene_id in checked_ids and scene_id not in failed and is_visited:
                inspect_binding = latest_binding
                state_receipts.append(_receipt(
                    inspect_binding, f"inspect-{scene_id}", "inspect"
                ))
                inspection = {
                    "activationId": inspect_binding["activationId"],
                    "stateReceiptId": f"inspect-{scene_id}",
                    "reviewRevision": int(
                    revisions.get(scene_id, 1 if is_visited else 0)
                ),
                    "actor": "user",
                    "inspectedAt": "2026-12-06T10:00:00+08:00",
                }
            if scene_id in set(left if left is not None else (
                visited_ids - ({submit_scene} if submit_scene else set())
            )):
                leave_receipts.append(_receipt(
                    latest_binding, f"leave-{scene_id}", "leave"
                ))
            if submit_scene == scene_id:
                state_receipts.append(_receipt(
                    latest_binding, f"submit-{scene_id}", "submit"
                ))
            scene_entries.append({
                "sceneId": scene_id,
                "lastBinding": (
                    dict(latest_binding) if is_visited and latest_binding else None
                ),
                "reviewRevision": int(
                    revisions.get(scene_id, 1 if is_visited else 0)
                ),
                "anchors": anchor_records if is_visited else [],
                "feedback": [],
                "visualBatches": wrappers if is_visited else [],
                "replayReceipts": (
                    replay_receipts if is_visited else []
                ),
                "inspection": inspection if is_visited else None,
            })

        submission = {
            "schemaVersion": 1,
            "binding": {
                "setId": ctx["setId"],
                "revision": ctx["revision"],
                "setDigest": ctx["setDigest"],
                "round": ctx["round"],
            },
            "intent": intent,
            "selectedDirectionId": selected_direction,
            "globalFeedback": feedback,
            "scenes": scene_entries,
            "activationReceipts": activation_receipts,
            "stateReceipts": state_receipts,
            "invalidations": [],
            "leaveReceipts": leave_receipts,
            "pending": {
                "settledRequestIds": [],
                "unresolvedRequestIds": list(pending_unresolved or []),
            },
            "errors": list(errors or []),
        }
        choice = {
            "confirm": next(
                option for option in options
                if option.casefold() in {"确认通过", "pass", "approve"}
            ),
            "revise": next(
                option for option in options
                if option.casefold() in {"需要修改", "revise"}
            ),
            "skip": "跳过",
            "abort": "__abort__",
        }[intent]
        return {
            "scene_set_submission": submission,
            "prototype_html_hash": ctx.get("sourceHash", ""),
            "choice": choice,
        }

    return collect


def run_edit(
    preview_dir: Path,
    *,
    round_n: int = 1,
    scene_input: dict[str, Any] | None = None,
    collect=None,
    summary: str = "edit settlement",
    report_ref: str = "report.md",
) -> dict[str, Any]:
    prototype = preview_dir / f"round-{round_n}.html"
    if not prototype.is_file():
        prototype.write_text(PROTOTYPE, encoding="utf-8")
    return transaction.run_preview_transaction(
        path_arg=str(prototype),
        html=None,
        summary=summary,
        round_n=round_n,
        report_ref=report_ref,
        options=["确认通过", "需要修改"],
        collect=collect or edit_collector(),
        scene_set=scene_input or multi_input(),
        live_route_url="",
    )


def _scene(result: dict[str, Any], scene_id: str) -> dict[str, Any]:
    return next(
        item for item in result["scene_set_result"]["scenes"]
        if item["sceneId"] == scene_id
    )


def _visual_items(result: dict[str, Any], scene_id: str) -> list[dict[str, Any]]:
    return [
        item for item in result["scene_set_result"]["handoff"]["items"]
        if item["kind"] == "visual-edit"
        and item["binding"]["sceneId"] == scene_id
    ]


class TestSceneEditNetEffect:
    """A07/A09: per-scene folding, replay identity and cross-scene isolation."""

    def test_same_scene_segments_fold_into_one_net_edit_with_sources(self) -> None:
        first = [_edit("#submit", "background-color", "rgb(0, 0, 0)", "red")]
        second = [_edit("#submit", "background-color", "red", "blue")]
        collect = edit_collector(
            visuals={
                "scene-b-1": [
                    {"visit": 1, "edits": first, "wrapper_hash": "wrap-b1-1"},
                    {"visit": 2, "edits": second, "wrapper_hash": "wrap-b1-2"},
                ],
            },
            replays={
                "scene-b-1": [{
                    "visit": 2,
                    "originalWrapperHashes": ["wrap-b1-1"],
                    "restoredReviewRevision": 1,
                }],
            },
            extra_activations={"scene-b-1": 2},
            review_revisions={"scene-b-1": 1},
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = run_edit(Path(tmp), collect=collect)
            assert result["confirmed"] is True
            b1 = _scene(result, "scene-b-1")
            assert [batch["binding"]["activationId"] for batch in
                    b1["data"]["visualBatches"]] == [
                _activation_id("scene-b-1", 1),
                _activation_id("scene-b-1", 2),
            ]
            items = _visual_items(result, "scene-b-1")
            assert len(items) == 1
            item = items[0]
            assert item["payload"]["oldValue"] == "rgb(0, 0, 0)"
            assert item["payload"]["newValue"] == "blue"
            assert item["contributingEdits"] == [
                {"wrapperHash": "wrap-b1-1", "editIndex": 0},
                {"wrapperHash": "wrap-b1-2", "editIndex": 0},
            ]
            assert item["wrapperHash"] == "wrap-b1-2"
            assert item["disposition"] == "current-intent"
            # MCP top level never flattens scene edits into legacy fields.
            assert result["anchors"] == []
            assert "visual_edits" not in result
            assert "visual_handoff" not in result
            # Closed service: the same folded item is read from the log block.
            reread = transaction.read_scene_set_result(Path(tmp), 1)
            assert reread["handoff"]["items"] == result["scene_set_result"]["handoff"]["items"]

    def test_restoring_the_original_baseline_is_zero_net_edit(self) -> None:
        segments = [
            [_edit("#submit", "background-color", "rgb(0, 0, 0)", "red")],
            [_edit("#submit", "background-color", "red", "rgb(0, 0, 0)")],
        ]
        collect = edit_collector(
            visuals={"scene-b-1": [
                {"visit": 1, "edits": segments[0]},
                {"visit": 2, "edits": segments[1]},
            ]},
            # A revisit restores the sealed segment before new editing; the
            # point of this case is the zero net edit, not a missing replay.
            replays={"scene-b-1": [{
                "visit": 2,
                "originalWrapperHashes": ["w-scene-b-1-1"],
                "restoredReviewRevision": 1,
            }]},
            extra_activations={"scene-b-1": 2},
            feedback="",
        )
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_edit(preview_dir, collect=collect)
            assert caught.value.details["code"] == "floor_failed"
            assert not (preview_dir / "decision-round-1.json").exists()
            assert not (preview_dir / "confirm-round-1.json").exists()

    def test_cross_scene_edits_do_not_cancel_each_other(self) -> None:
        collect = edit_collector(
            visuals={
                "scene-a-1": [
                    {"visit": 1, "edits": [
                        _edit("#submit", "background-color", "rgb(0, 0, 0)", "red"),
                    ]},
                    {"visit": 2, "edits": [
                        _edit("#submit", "background-color", "red", "rgb(0, 0, 0)"),
                    ]},
                ],
                "scene-b-1": [
                    {"visit": 1, "edits": [
                        _edit("#submit", "background-color", "rgb(0, 0, 0)", "orange"),
                    ]},
                ],
            },
            extra_activations={"scene-a-1": 2},
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = run_edit(Path(tmp), collect=collect)
            assert _visual_items(result, "scene-a-1") == []
            b_items = _visual_items(result, "scene-b-1")
            assert len(b_items) == 1
            assert b_items[0]["payload"]["newValue"] == "orange"
            assert b_items[0]["disposition"] == "current-intent"
            # Unselected direction A keeps no current-intent credit.
            a_items = [
                item for item in result["scene_set_result"]["handoff"]["items"]
                if item["binding"]["sceneId"] == "scene-a-1"
            ]
            assert a_items == []

    def test_value_conflict_blocks_scene_and_clears_inspection_credit(self) -> None:
        collect = edit_collector(
            visuals={"scene-b-1": [
                {"visit": 1, "edits": [
                    _edit("#submit", "background-color", "rgb(0, 0, 0)", "red"),
                ]},
                {"visit": 2, "edits": [
                    _edit("#submit", "background-color", "green", "blue"),
                ]},
            ]},
            extra_activations={"scene-b-1": 2},
        )
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_edit(preview_dir, collect=collect)
            assert caught.value.details["code"] == "visual_conflict"
            assert "scene-b-1" in str(caught.value)
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_replay_failure_invalidates_inspection_credit(self) -> None:
        collect = edit_collector(
            visuals={"scene-b-1": [
                {"visit": 1, "edits": [
                    _edit("#submit", "background-color", "rgb(0, 0, 0)", "red"),
                ]},
            ]},
            replays={"scene-b-1": [{
                "visit": 2,
                "originalWrapperHashes": ["w-scene-b-1-1"],
                "status": "failed",
                "reason": "target-missing",
            }]},
            extra_activations={"scene-b-1": 2},
        )
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_edit(preview_dir, collect=collect)
            assert caught.value.details["code"] == "replay_failed"
            assert "scene-b-1" in str(caught.value)

    def test_replay_receipt_must_reference_existing_original_wrappers(self) -> None:
        collect = edit_collector(
            visuals={"scene-b-1": [
                {"visit": 1, "edits": [
                    _edit("#submit", "background-color", "rgb(0, 0, 0)", "red"),
                ]},
            ]},
            replays={"scene-b-1": [{
                "visit": 2,
                "originalWrapperHashes": ["missing-wrapper"],
            }]},
            extra_activations={"scene-b-1": 2},
        )
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_edit(preview_dir, collect=collect)
            assert caught.value.details["code"] == "invalid_scene_set"
            assert "originalWrapperHashes" in str(caught.value)
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_visual_batch_must_match_binding_source_and_purpose_edit(self) -> None:
        def run(case: str) -> None:
            segment: dict[str, Any] = {
                "visit": 1,
                "edits": [_edit("#submit", "background-color", "black", "red")],
            }
            if case == "source":
                segment["source_hash"] = "0" * 64
            elif case == "purpose":
                segment["purpose"] = "capture"
            elif case == "empty":
                segment["edits"] = []
            collect = edit_collector(
                visuals={"scene-b-1": [segment]},
                checked={"scene-common", "scene-b-1", "scene-b-2"},
                left={"scene-common", "scene-b-2"},
            )
            with tempfile.TemporaryDirectory() as tmp:
                preview_dir = Path(tmp)
                with pytest.raises(scene_set.SceneSetError):
                    run_edit(preview_dir, collect=collect)
                assert not (preview_dir / "decision-round-1.json").exists()

        for case in ("source", "purpose", "empty"):
            run(case)

    def test_visual_batch_hash_mismatch_is_rejected(self) -> None:
        collect = edit_collector(
            visuals={"scene-b-1": [{
                "visit": 1,
                "edits": [_edit("#submit", "background-color", "black", "red")],
                "batch_hash": "f" * 64,
            }]},
        )
        with tempfile.TemporaryDirectory() as tmp:
            with pytest.raises(scene_set.SceneSetError):
                run_edit(Path(tmp), collect=collect)


class TestSceneIntentTable:
    """A12: revise/skip/abort save partial data without a confirm record."""

    def _revise_partial(self) -> dict[str, Any]:
        return edit_collector(
            intent="revise",
            selected_direction=None,
            checked=set(),
            visited={"scene-common", "scene-a-1"},
            submit_scene=None,
            visuals={"scene-a-1": [{
                "visit": 1,
                "edits": [_edit("#submit", "color", "black", "red")],
            }]},
            failed_scenes={"scene-common"},
            errors=[{
                "code": "bridge-failed",
                "sceneId": "scene-common",
                "requestId": "activation-scene-common-1",
                "reason": "bridge missing",
                "retryable": True,
            }],
            pending_unresolved=["edit-scene-a-1-2"],
            feedback="部分评审",
        )

    def test_revise_with_missing_coverage_saves_partial_and_writes_no_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_edit(preview_dir, collect=self._revise_partial())
            assert result["confirmed"] is False
            assert result["confirm_record_path"] == ""
            assert result["scene_set_result"]["intent"] == "revise"
            assert not (preview_dir / "confirm-round-1.json").exists()
            assert any(
                error["code"] == "bridge-failed"
                for error in result["scene_set_result"]["errors"]
            )
            reread = transaction.read_scene_set_result(preview_dir, 1)
            assert reread["intent"] == "revise"
            assert reread["decisionId"] == result["decision_id"]
            assert reread["handoff"]["status"] == "blocked"
            # Same-binding retry repairs/returns the same durable decision.
            retry = run_edit(preview_dir, collect=self._revise_partial())
            assert retry["decision_id"] == result["decision_id"]
            assert retry["confirm_record_path"] == ""
            assert not (preview_dir / "confirm-round-1.json").exists()
            entries = [
                path for path in preview_dir.glob("decision-round-*.json")
            ]
            assert len(entries) == 1
            # The run-external ledger is one JSONL file keyed by the preview
            # directory, not a ``rounds/`` tree. Read it through the owner and
            # assert the retry registered the round exactly once (F40: the
            # earlier empty-glob assertion was vacuously true).
            ledger_file = ledger.ledger_path(preview_dir)
            assert ledger_file.is_file()
            lines = [
                json.loads(line)
                for line in ledger_file.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            assert [record["round"] for record in lines] == [1]
            assert ledger.rounds_for(preview_dir) == (1,)

    def test_confirm_rejected_before_token_when_direction_missing_or_unchecked(self) -> None:
        # Transaction-level guard: a confirm with no selection cannot enter a round.
        collect = edit_collector(
            selected_direction=None,
            checked={"scene-common"},
            submit_scene="scene-common",
        )
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_edit(preview_dir, collect=collect)
            assert caught.value.details["code"] == "coverage_incomplete"
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_skip_and_abort_write_canonical_log_only(self) -> None:
        for intent, flag in (("skip", "skipped"), ("abort", "aborted")):
            collect = edit_collector(
                intent=intent,
                selected_direction=None,
                checked=set(),
                visited={"scene-common"},
                submit_scene=None,
                feedback="" if intent == "skip" else "用户终止",
                pending_unresolved=["edit-late-1"],
            )
            with tempfile.TemporaryDirectory() as tmp:
                preview_dir = Path(tmp)
                result = run_edit(preview_dir, collect=collect)
                assert result["confirmed"] is False
                assert result["confirm_record_path"] == ""
                assert result[flag] is True
                assert not (preview_dir / "confirm-round-1.json").exists()
                reread = transaction.read_scene_set_result(preview_dir, 1)
                assert reread["intent"] == intent
                assert reread["binding"]["round"] == 1

    def test_reader_fails_closed_when_non_confirm_log_block_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_edit(preview_dir, collect=edit_collector(
                intent="revise",
                selected_direction=None,
                checked=set(),
                visited={"scene-common"},
                submit_scene=None,
            ))
            log_path = preview_dir / "log.md"
            text = log_path.read_text(encoding="utf-8")
            assert "```scene_set_result" in text
            log_path.write_text(
                text.replace("```scene_set_result", "```renamed_block"),
                encoding="utf-8",
            )
            with pytest.raises(scene_set.SceneSetReadError):
                transaction.read_scene_set_result(preview_dir, 1)


class TestSourceDriftAndNewRound:
    """A13/A14: whole-round staleness, history and Console facts."""

    def test_source_change_makes_current_round_stale_and_new_round_reobserves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            first = run_edit(
                preview_dir,
                collect=edit_collector(feedback="首轮完成"),
            )
            confirm_path = preview_dir / "confirm-round-1.json"
            assert confirm_path.is_file()
            original_confirm = confirm_path.read_bytes()
            old_result = transaction.read_scene_set_result(preview_dir, 1)
            assert old_result["binding"]["setDigest"] == (
                first["scene_set_result"]["binding"]["setDigest"]
            )

            # External test action: edit the business source outside Preview.
            prototype = preview_dir / "round-1.html"
            prototype.write_text(
                PROTOTYPE.replace("多场景评审", "多场景评审（外部修改）"),
                encoding="utf-8",
            )
            snapshot = inspect_preview(preview_dir)
            assert snapshot.scene_set_current is not None
            assert snapshot.scene_set_current["currentValidity"] == "stale"
            assert snapshot.scene_set_current["recordedConfirmed"] is True

            second = run_edit(
                preview_dir,
                round_n=2,
                scene_input=multi_input(revision=2),
                collect=edit_collector(feedback="新轮完成"),
            )
            assert second["confirmed"] is True
            assert second["scene_set_result"]["binding"]["revision"] == 2
            assert second["scene_set_result"]["binding"]["setDigest"] != (
                old_result["binding"]["setDigest"]
            )
            # History is not deleted or rewritten.
            assert confirm_path.read_bytes() == original_confirm
            reread = transaction.read_scene_set_result(preview_dir, 1)
            assert reread["recordedResult"] == old_result["recordedResult"]
            assert reread["readValidity"]["currentValidity"] == "stale"
            # New round starts with fresh inspections, not the old ones.
            for scene in second["scene_set_result"]["scenes"]:
                assert scene["data"]["inspection"] is None or (
                    scene["data"]["inspection"]["activationId"]
                    in {
                        receipt["binding"]["activationId"]
                        for receipt in scene["activationReceipts"]
                    }
                )

    def test_unselected_source_drift_also_stales_the_round(self) -> None:
        extra = tempfile.TemporaryDirectory()
        try:
            extra_dir = Path(extra.name)
            extra_path = extra_dir / "secondary.html"
            extra_path.write_text("<html><body><div id='b'>B</div></body></html>",
                                  encoding="utf-8")
            scene_input = multi_input(sources=[{
                "id": "secondary", "path": str(extra_path),
            }])
            with tempfile.TemporaryDirectory() as tmp:
                preview_dir = Path(tmp)
                run_edit(preview_dir, scene_input=scene_input,
                         collect=edit_collector(feedback="检查未选源"))
                # The declared source is frozen into preview/ (F22); that
                # frozen copy is the recorded source the reader re-observes.
                # Changing the caller's original no longer changes the
                # durable fact, so drift is proven on the recorded copy.
                recorded = json.loads(
                    (preview_dir / "scene-set-round-1.json").read_text(
                        encoding="utf-8"
                    )
                )
                location = next(
                    item["location"] for item in recorded["sources"]
                    if item["sourceId"] == "secondary"
                )
                (preview_dir / location).write_text(
                    "<html><body><div id='b'>B changed</div></body></html>",
                    encoding="utf-8",
                )
                snapshot = inspect_preview(preview_dir)
                assert snapshot.scene_set_current is not None
                assert snapshot.scene_set_current["currentValidity"] == "stale"
        finally:
            extra.cleanup()

    def test_console_projection_reads_non_confirm_round_from_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_edit(preview_dir, collect=edit_collector(
                intent="revise",
                selected_direction=None,
                checked=set(),
                visited={"scene-common"},
                submit_scene=None,
                feedback="先保存",
            ))
            # S-05: the decision entry is not a second semantic authority.
            # Tampering its recorded result must not leak into Console.
            entry_path = preview_dir / "decision-round-1.json"
            entry = json.loads(entry_path.read_text(encoding="utf-8"))
            entry["scene_set"]["result"]["scope"]["requiredSceneIds"] = [
                "injected-scene"
            ]
            entry_path.write_text(
                json.dumps(entry, ensure_ascii=False), encoding="utf-8"
            )
            snapshot = inspect_preview(preview_dir)
            current = snapshot.scene_set_current
            assert current is not None
            assert current["requiredSceneIds"] == (
                result["scene_set_result"]["scope"]["requiredSceneIds"]
            )
            assert current["setId"] == "set-multi"
            assert current["revision"] == 1
            assert current["recordedValidity"] == "valid"
            assert current["recordedConfirmed"] is False
            assert current["currentValidity"] == "current"
            assert current["selectedDirectionId"] is None
            assert current["selectionPending"] is True
            assert result["confirm_record_path"] == ""
