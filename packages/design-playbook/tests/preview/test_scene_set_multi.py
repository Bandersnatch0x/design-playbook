#!/usr/bin/env python3
"""T-173: multi-scene activation, scope, isolation and coverage contracts.

These are behavioural tests for A03/A04/A05/A06/A07/A08/A10 driven through
the real ``run_preview_transaction`` and the real durable files. A collector
stands in for the browser shell: it produces the submission shape the shell
sends (per-scene activation/state receipts, inspections and anchors), so the
transaction's own derivation is what the assertions read. The browser proof
of the same protocol lives in ``test_scene_set_browser.py``.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from design_playbook.mcp.preview import scene_set, transaction  # noqa: E402

PROTOTYPE = """<!doctype html><html><body>
<h1 id="title">多场景评审</h1>
<section id="state-common" hidden>公共状态</section>
<section id="panel-a-1" hidden>方向 A 第一步</section>
<section id="panel-a-2" hidden>A2</section>
<section id="panel-b-1" hidden>方向 B 第一步</section>
<section id="panel-b-2" data-state="b2" hidden>方向 B 第二步</section>
<button id="submit">提交</button>
</body></html>"""

DIRECTIONS = [
    {"id": "direction-a", "label": "方向 A"},
    {"id": "direction-b", "label": "方向 B"},
]


def _scene(
    scene_id: str, label: str, direction_id: str | None,
    step_id: str, state_id: str, key: str, check: dict,
) -> dict[str, Any]:
    return {
        "id": scene_id,
        "label": label,
        "directionId": direction_id,
        "stepId": step_id,
        "stateId": state_id,
        "sourceId": "primary",
        "activation": {"kind": "bridge", "key": key, "checks": [check]},
    }


SCENES = [
    _scene("scene-common", "公共场景", None, "step-0", "state-0",
           "common", {"selector": "#state-common", "kind": "visible"}),
    _scene("scene-a-1", "A 第一步", "direction-a", "step-1", "state-1",
           "a-step-1", {"selector": "#panel-a-1", "kind": "visible"}),
    _scene("scene-a-2", "A 第二步", "direction-a", "step-2", "state-2",
           "a-step-2", {"selector": "#panel-a-2", "kind": "text",
                        "equals": "A2"}),
    _scene("scene-b-1", "B 第一步", "direction-b", "step-1", "state-1",
           "b-step-1", {"selector": "#panel-b-1", "kind": "visible"}),
    _scene("scene-b-2", "B 第二步", "direction-b", "step-2", "state-2",
           "b-step-2", {"selector": "#panel-b-2", "kind": "attribute",
                        "name": "data-state", "equals": "b2"}),
]


def multi_input(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "schemaVersion": 1,
        "setId": "set-multi",
        "revision": 1,
        "directions": list(DIRECTIONS),
        "sources": [],
        "scenes": [dict(scene) for scene in SCENES],
        "initialSceneId": "scene-common",
        "ddBinding": {
            "entryId": "DD-0001",
            "candidateByDirection": {
                "direction-a": "cand-a",
                "direction-b": "cand-b",
            },
        },
    }
    value.update(overrides)
    return value


def _scene_binding(
    ctx: dict[str, Any], scene_id: str, activation_id: str,
) -> dict[str, Any]:
    scene = next(item for item in ctx["scenes"] if item["id"] == scene_id)
    return {
        "setId": ctx["setId"],
        "revision": ctx["revision"],
        "setDigest": ctx["setDigest"],
        "round": ctx["round"],
        "sceneId": scene_id,
        "sourceId": scene["sourceId"],
        "sourceHash": scene["sourceHash"],
        "routeUrl": scene.get("routeUrl", ""),
        "activationId": activation_id,
    }


def _activation_id(scene_id: str, visit: int = 1) -> str:
    return hashlib.sha256(f"{scene_id}:{visit}".encode()).hexdigest()[:16]


def _observation(index: int) -> dict[str, Any]:
    return {"checkIndex": index, "matched": True, "observed": True}


def _receipt(
    binding: dict[str, Any], request_id: str, purpose: str, epoch: int = 1,
    *, status: str = "valid",
) -> dict[str, Any]:
    return {
        "binding": dict(binding),
        "requestId": request_id,
        "stateEpoch": epoch,
        "purpose": purpose,
        "status": status,
        "observations": [_observation(0)],
    }


def _geometry() -> dict[str, Any]:
    return {
        "rect": {"x": 10, "y": 20, "width": 120, "height": 32},
        "coordinateSpace": "frame-viewport-css-px",
        "viewport": {"width": 1024, "height": 768, "dpr": 1},
        "scroll": {"x": 0, "y": 0},
        "shellScale": 1,
    }


def _anchor(
    ctx: dict[str, Any], scene_id: str, selector: str, comment: str,
    *, visit: int = 1, anchor_index: int = 1,
) -> dict[str, Any]:
    binding = _scene_binding(ctx, scene_id, _activation_id(scene_id, visit))
    return {
        "anchorId": f"anchor-{scene_id}-{anchor_index}",
        "binding": binding,
        "stateReceiptId": f"capture-{scene_id}-{visit}-{anchor_index}",
        "selector": selector,
        "comment": comment,
        "label": "",
        "tag": "copy",
        "geometry": _geometry(),
    }


def multi_collector(
    *,
    intent: str = "confirm",
    selected_direction: str | None = "direction-a",
    visited: set[str] | None = None,
    checked: set[str] | None = None,
    left: set[str] | None = None,
    submit_scene: str | None = "scene-a-2",
    anchors: dict[str, list[dict[str, Any]]] | None = None,
    invalidate: dict[str, int] | None = None,
    extra_activations: dict[str, int] | None = None,
    inspection_visit: dict[str, int] | None = None,
    feedback: str = "方向 A 已完成全部场景检查",
    errors: list[dict[str, Any]] | None = None,
    before_submit=None,
):
    """Build a shell-shaped multi-scene submission for the current context.

    ``visited`` defaults to every scene; ``checked`` to the required set of
    the selected direction plus the common scenes. ``left`` defaults to every
    visited scene except the submit scene. Receipts are per scene and bind the
    exact activation that observed them, so a test can invalidate one epoch
    and prove the credit no longer counts.
    """

    def collect(
        prototype: Path,
        summary: str,
        options: list[str],
        round_n: int,
        *,
        criteria: list[dict[str, str]],
        scene_set_context: dict[str, Any] | None = None,
        **kwargs: object,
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
        submit_id = submit_scene
        left_ids = set(left) if left is not None else {
            scene_id for scene_id in visited_ids
            if scene_id != submit_id
        }
        invalidation_epochs = dict(invalidate or {})
        activations: dict[str, int] = dict(extra_activations or {})
        inspection_visits: dict[str, int] = dict(inspection_visit or {})

        activation_receipts: list[dict[str, Any]] = []
        state_receipts: list[dict[str, Any]] = []
        invalidations: list[dict[str, Any]] = []
        leave_receipts: list[dict[str, Any]] = []
        scene_entries: list[dict[str, Any]] = []
        anchor_map = anchors or {}

        for scene in declaration["scenes"]:
            scene_id = scene["id"]
            visits = max(1, activations.get(scene_id, 1))
            latest_binding: dict[str, Any] | None = None
            for visit in range(1, visits + 1):
                binding = _scene_binding(ctx, scene_id, _activation_id(scene_id, visit))
                latest_binding = binding
                activation_receipts.append({
                    "binding": dict(binding),
                    "requestId": f"activation-{scene_id}-{visit}",
                    "status": "active",
                    "stateEpoch": 1,
                    "observations": [_observation(0)],
                })
                if (
                    scene_id in invalidation_epochs
                    and invalidation_epochs[scene_id] == visit
                ):
                    invalidations.append({
                        "binding": dict(binding),
                        "stateEpoch": 1,
                        "reason": "host-changed-state",
                    })
            if latest_binding is None:
                latest_binding = _scene_binding(
                    ctx, scene_id, _activation_id(scene_id, 1)
                )
            scene_anchor_records = [
                _anchor(ctx, scene_id, anchor["selector"], anchor["comment"],
                        anchor_index=index)
                for index, anchor in enumerate(anchor_map.get(scene_id, []), 1)
            ]
            for anchor in scene_anchor_records:
                state_receipts.append(_receipt(
                    anchor["binding"], anchor["stateReceiptId"], "capture"
                ))
            inspection = None
            if scene_id in checked_ids:
                inspect_visit = inspection_visits.get(scene_id, visits)
                inspect_binding = _scene_binding(
                    ctx, scene_id, _activation_id(scene_id, inspect_visit)
                )
                state_receipts.append(_receipt(
                    inspect_binding, f"inspect-{scene_id}-{inspect_visit}",
                    "inspect",
                ))
                inspection = {
                    "activationId": inspect_binding["activationId"],
                    "stateReceiptId": f"inspect-{scene_id}-{inspect_visit}",
                    "reviewRevision": 1,
                    "actor": "user",
                    "inspectedAt": "2026-12-06T10:00:00+08:00",
                }
            if scene_id in left_ids:
                leave_receipts.append(_receipt(
                    latest_binding, f"leave-{scene_id}-{visits}", "leave"
                ))
            if scene_id == submit_id:
                state_receipts.append(_receipt(
                    latest_binding, f"submit-{scene_id}", "submit"
                ))
            scene_entries.append({
                "sceneId": scene_id,
                "lastBinding": dict(latest_binding) if scene_id in visited_ids else None,
                # The empty unvisited record is revision 0 (A14/P-13).
                "reviewRevision": 1 if scene_id in visited_ids else 0,
                "anchors": scene_anchor_records if scene_id in visited_ids else [],
                "feedback": [],
                "visualBatches": [],
                "replayReceipts": [],
                "inspection": inspection if scene_id in visited_ids else None,
            })

        if before_submit is not None:
            before_submit(ctx)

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
            "invalidations": invalidations,
            "leaveReceipts": leave_receipts,
            "pending": {"settledRequestIds": [], "unresolvedRequestIds": []},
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
            "prototype_html_hash": ctx["sourceHash"],
            "choice": choice,
        }

    return collect


def run_multi(
    preview_dir: Path,
    *,
    round_n: int = 1,
    scene_input: dict[str, Any] | None = None,
    collect=None,
    options: list[str] | None = None,
    summary: str = "multi summary",
    report_ref: str = "report.md",
    live_route_url: str = "",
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
        options=options or ["确认通过", "需要修改"],
        collect=collect or multi_collector(),
        scene_set=scene_input or multi_input(),
        live_route_url=live_route_url,
    )


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _scene_result(result: dict[str, Any], scene_id: str) -> dict[str, Any]:
    return next(
        scene for scene in result["scene_set_result"]["scenes"]
        if scene["sceneId"] == scene_id
    )


class TestMultiSceneActivationContract:
    """A03/A05/A10: real receipts, separate visit/inspection, scope projection."""

    def test_all_scenes_activate_and_required_set_follows_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(Path(tmp))
            scene_result = result["scene_set_result"]
            assert result["confirmed"] is True
            assert scene_result["binding"]["setId"] == "set-multi"
            assert scene_result["scope"]["selectedDirectionId"] == "direction-a"
            assert scene_result["scope"]["requiredSceneIds"] == [
                "scene-common", "scene-a-1", "scene-a-2",
            ]
            assert scene_result["scope"]["notSelectedSceneIds"] == [
                "scene-b-1", "scene-b-2",
            ]
            assert scene_result["scope"]["selectionPending"] is False
            assert scene_result["coverage"]["pass"] is True
            assert scene_result["coverage"]["missingSceneIds"] == []
            for scene_id in ("scene-common", "scene-a-1", "scene-a-2"):
                scene = _scene_result(result, scene_id)
                assert scene["scopeStatus"] == "required"
                assert scene["visited"] is True
                assert scene["inspectionStatus"] == "checked"
                assert scene["sourceHash"] == scene_result["scenes"][0]["sourceHash"]
                assert scene["activationReceipts"]
                assert scene["stateReceipts"]
            for scene_id in ("scene-b-1", "scene-b-2"):
                scene = _scene_result(result, scene_id)
                assert scene["scopeStatus"] == "not-selected"
                assert scene["inspectionStatus"] == "unchecked"
                assert all(
                    item["status"] == "historical-only"
                    for item in scene["evidenceStatus"]
                )
            assert scene_result["ddSelection"] == {
                "entryId": "DD-0001",
                "candidateId": "cand-a",
                "directionId": "direction-a",
            }

    def test_visit_alone_is_not_checked_and_confirm_needs_the_common_scene(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    intent="revise",
                    checked=set(),
                    feedback="只看过，没有标记检查",
                ),
            )
            scene_result = result["scene_set_result"]
            assert result["confirmed"] is False
            assert scene_result["intent"] == "revise"
            for scene_id in ("scene-common", "scene-a-1", "scene-a-2"):
                scene = _scene_result(result, scene_id)
                assert scene["visited"] is True
                assert scene["inspectionStatus"] == "unchecked"

    def test_confirm_without_the_common_scene_is_refused_without_a_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    preview_dir,
                    collect=multi_collector(
                        checked={"scene-a-1", "scene-a-2"},
                    ),
                )
            assert caught.value.details["code"] == "coverage_incomplete"
            assert "scene-common" in str(caught.value)
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_confirm_without_a_selected_direction_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    preview_dir,
                    collect=multi_collector(
                        selected_direction=None,
                        checked={"scene-common"},
                    ),
                )
            assert caught.value.details["code"] == "coverage_incomplete"
            assert "direction" in str(caught.value).lower() or "方向" in str(
                caught.value
            )

    def test_confirm_without_activation_receipts_cannot_claim_inspection(self) -> None:
        def drop_activations(submission: dict[str, Any]) -> dict[str, Any]:
            submission["activationReceipts"] = []
            return submission

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            base = multi_collector()

            def collect(*args: object, **kwargs: object) -> dict[str, Any]:
                payload = base(*args, **kwargs)
                payload["scene_set_submission"] = drop_activations(
                    payload["scene_set_submission"]
                )
                return payload

            with pytest.raises(scene_set.SceneSetError):
                run_multi(preview_dir, collect=collect)
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_wrong_activation_binding_is_rejected_at_the_submission_boundary(
        self,
    ) -> None:
        def corrupt_binding(submission: dict[str, Any]) -> dict[str, Any]:
            submission["activationReceipts"][0]["binding"]["activationId"] = "stale"
            return submission

        with tempfile.TemporaryDirectory() as tmp:
            base = multi_collector(anchors={})

            def collect(*args: object, **kwargs: object) -> dict[str, Any]:
                payload = base(*args, **kwargs)
                payload["scene_set_submission"] = corrupt_binding(
                    payload["scene_set_submission"]
                )
                return payload

            with pytest.raises(scene_set.SceneSetError):
                run_multi(Path(tmp), collect=collect)


class TestSceneActivationInvalidation:
    """A03/A05/A10: an invalidated epoch loses both inspection and data credit."""

    def test_invalidated_epoch_blocks_confirm_even_when_dom_matches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    preview_dir,
                    collect=multi_collector(
                        checked={"scene-common", "scene-a-1", "scene-a-2"},
                        invalidate={"scene-a-1": 1},
                    ),
                )
            assert caught.value.details["code"] == "coverage_incomplete"
            assert "scene-a-1" in str(caught.value)

    def test_revisit_after_invalidation_can_check_again_with_a_new_activation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(
                preview_dir,
                collect=multi_collector(
                    checked={"scene-common", "scene-a-1", "scene-a-2"},
                    invalidate={"scene-a-1": 1},
                    extra_activations={"scene-a-1": 2},
                ),
            )
            scene = _scene_result(result, "scene-a-1")
            assert result["confirmed"] is True
            assert scene["inspectionStatus"] == "checked"
            activation_ids = [
                receipt["binding"]["activationId"]
                for receipt in scene["activationReceipts"]
            ]
            assert len(set(activation_ids)) == 2

    def test_invalidated_anchor_is_historical_only_after_revisit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            base_anchors = {
                "scene-a-1": [
                    {"selector": "#submit", "comment": "旧 epoch 的批注"},
                ],
            }
            result = run_multi(
                preview_dir,
                collect=multi_collector(
                    intent="revise",
                    anchors=base_anchors,
                    invalidate={"scene-a-1": 1},
                    extra_activations={"scene-a-1": 2},
                    inspection_visit={"scene-a-1": 1},
                ),
            )
            scene = _scene_result(result, "scene-a-1")
            anchor = scene["data"]["anchors"][0]
            assert anchor["binding"]["activationId"] == _activation_id("scene-a-1", 1)
            assert scene["inspectionStatus"] in {"unchecked", "invalidated"}
            assert all(
                item["status"] == "historical-only"
                for item in scene["evidenceStatus"]
            )
            assert scene["data"]["anchors"], "history is kept, never deleted"

    def test_direction_change_invalidates_a_common_scene_check(self) -> None:
        # The shell clears every inspection on a direction change. The server
        # must not count an inspection whose activation was replaced by the
        # post-change reactivation.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    preview_dir,
                    collect=multi_collector(
                        selected_direction="direction-b",
                        checked={"scene-common", "scene-b-1", "scene-b-2"},
                        extra_activations={"scene-common": 2},
                        inspection_visit={"scene-common": 1},
                    ),
                )
            assert caught.value.details["code"] == "coverage_incomplete"
            assert "scene-common" in str(caught.value)


class TestSceneScopeAndDirection:
    """A05/A06: selection pending, not-selected projection and DD mapping."""

    def test_no_direction_selection_marks_others_pending_and_blocks_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    preview_dir,
                    collect=multi_collector(
                        selected_direction=None,
                        checked={"scene-common"},
                    ),
                )
            assert caught.value.details["code"] == "coverage_incomplete"
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_selected_b_is_not_a_pass_for_a(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    selected_direction="direction-b",
                    checked={"scene-common", "scene-b-1", "scene-b-2"},
                    submit_scene="scene-b-2",
                ),
            )
            scene_result = result["scene_set_result"]
            assert result["confirmed"] is True
            assert scene_result["scope"]["requiredSceneIds"] == [
                "scene-common", "scene-b-1", "scene-b-2",
            ]
            assert scene_result["scope"]["notSelectedSceneIds"] == [
                "scene-a-1", "scene-a-2",
            ]
            assert scene_result["ddSelection"] == {
                "entryId": "DD-0001",
                "candidateId": "cand-b",
                "directionId": "direction-b",
            }
            for scene_id in ("scene-a-1", "scene-a-2"):
                assert _scene_result(result, scene_id)["scopeStatus"] == (
                    "not-selected"
                )

    def test_confirm_is_refused_when_only_the_other_direction_is_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    preview_dir,
                    collect=multi_collector(
                        selected_direction="direction-b",
                        checked={"scene-common", "scene-a-1", "scene-a-2"},
                        submit_scene="scene-b-2",
                    ),
                )
            assert caught.value.details["code"] == "coverage_incomplete"
            assert "scene-b-1" in str(caught.value)

    def test_non_dd_collection_has_no_dd_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                scene_input=multi_input(ddBinding=None),
            )
            assert result["scene_set_result"]["ddSelection"] is None


class TestSceneIsolation:
    """A07/A08: same selector, different scene identity and geometry."""

    def test_same_submit_selector_keeps_scene_identity_in_result_and_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(
                preview_dir,
                collect=multi_collector(
                    anchors={
                        "scene-a-1": [
                            {"selector": "#submit", "comment": "A 的提交按钮"},
                        ],
                        "scene-b-1": [
                            {"selector": "#submit", "comment": "B 的提交按钮"},
                        ],
                    },
                ),
            )
            assert result["confirmed"] is True
            a_scene = _scene_result(result, "scene-a-1")
            b_scene = _scene_result(result, "scene-b-1")
            a_anchor = a_scene["data"]["anchors"][0]
            b_anchor = b_scene["data"]["anchors"][0]
            assert a_anchor["selector"] == b_anchor["selector"] == "#submit"
            assert a_anchor["binding"]["sceneId"] == "scene-a-1"
            assert b_anchor["binding"]["sceneId"] == "scene-b-1"
            assert a_anchor["binding"]["activationId"] != (
                b_anchor["binding"]["activationId"]
            )
            handoff_kinds = {
                (item["binding"]["sceneId"], item["kind"], item["disposition"])
                for item in result["scene_set_result"]["handoff"]["items"]
            }
            assert ("scene-a-1", "anchor", "current-intent") in handoff_kinds
            assert ("scene-b-1", "anchor", "context-only") in handoff_kinds

            # Close the service: the log/confirm reader must keep both scenes.
            reread = transaction.read_scene_set_result(preview_dir, 1)
            confirm = transaction.load_scene_set_confirm(preview_dir, 1)
            reread_a = _scene_result({"scene_set_result": reread}, "scene-a-1")
            reread_b = _scene_result({"scene_set_result": reread}, "scene-b-1")
            assert reread_a["data"]["anchors"][0]["comment"] == "A 的提交按钮"
            assert reread_b["data"]["anchors"][0]["comment"] == "B 的提交按钮"
            assert reread_a["data"]["anchors"][0]["binding"]["sceneId"] == (
                "scene-a-1"
            )
            assert confirm is not None
            assert confirm["decision_id"] == result["decision_id"]

    def test_invalid_geometry_is_rejected_before_the_token(self) -> None:
        def bad_geometry(submission: dict[str, Any]) -> dict[str, Any]:
            for scene in submission["scenes"]:
                if scene["anchors"]:
                    scene["anchors"][0]["geometry"]["rect"]["width"] = (
                        float("nan")
                    )
            return submission

        with tempfile.TemporaryDirectory() as tmp:
            base = multi_collector(
                anchors={"scene-a-1": [
                    {"selector": "#submit", "comment": "几何"},
                ]},
            )

            def collect(*args: object, **kwargs: object) -> dict[str, Any]:
                payload = base(*args, **kwargs)
                payload["scene_set_submission"] = bad_geometry(
                    payload["scene_set_submission"]
                )
                return payload

            with pytest.raises(scene_set.SceneSetError):
                run_multi(Path(tmp), collect=collect)

    def test_geometry_viewport_and_scroll_are_preserved_per_scene(self) -> None:
        def narrow(submission: dict[str, Any]) -> dict[str, Any]:
            for scene in submission["scenes"]:
                for anchor in scene["anchors"]:
                    anchor["geometry"]["viewport"] = {
                        "width": 480, "height": 720, "dpr": 2,
                    }
                    anchor["geometry"]["scroll"] = {"x": 0, "y": 120}
            return submission

        with tempfile.TemporaryDirectory() as tmp:
            base = multi_collector(
                anchors={
                    "scene-a-1": [{"selector": "#submit", "comment": "窄视口"}],
                },
            )

            def collect(*args: object, **kwargs: object) -> dict[str, Any]:
                payload = base(*args, **kwargs)
                payload["scene_set_submission"] = narrow(
                    payload["scene_set_submission"]
                )
                return payload

            result = run_multi(Path(tmp), collect=collect)
            geometry = _scene_result(result, "scene-a-1")["data"]["anchors"][0][
                "geometry"
            ]
            assert geometry["viewport"] == {
                "width": 480, "height": 720, "dpr": 2,
            }
            assert geometry["scroll"] == {"x": 0, "y": 120}


class TestSceneSetDeclarationBoundaries:
    """Multi-scene declaration rules stay closed at the contract boundary."""

    def test_two_document_scenes_on_one_source_are_rejected(self) -> None:
        scenes = [
            dict(SCENES[0], activation={"kind": "document"}),
            dict(SCENES[1], activation={"kind": "document"}),
        ]
        with pytest.raises(scene_set.SceneSetError):
            scene_set.normalize_scene_set(multi_input(scenes=scenes))

    def test_indistinguishable_bridge_states_are_rejected(self) -> None:
        same_check = {"selector": "#submit", "kind": "visible"}
        scenes = [
            _scene("scene-a-1", "A 一", "direction-a", "step-1", "state-1",
                   "a-step-1", same_check),
            _scene("scene-a-2", "A 二", "direction-a", "step-2", "state-2",
                   "a-step-2", same_check),
        ]
        with pytest.raises(scene_set.SceneSetError) as caught:
            scene_set.normalize_scene_set(
                multi_input(scenes=scenes, directions=[DIRECTIONS[0]])
            )
        assert "check" in str(caught.value).lower()

    def test_missing_direction_mapping_item_is_rejected(self) -> None:
        with pytest.raises(scene_set.SceneSetError):
            scene_set.normalize_scene_set(multi_input(ddBinding={
                "entryId": "DD-0001",
                "candidateByDirection": {"direction-a": "cand-a"},
            }))

    def test_duplicate_candidate_mapping_is_rejected(self) -> None:
        with pytest.raises(scene_set.SceneSetError):
            scene_set.normalize_scene_set(multi_input(ddBinding={
                "entryId": "DD-0001",
                "candidateByDirection": {
                    "direction-a": "cand-same",
                    "direction-b": "cand-same",
                },
            }))


class TestLiveRouteCollection:
    """A04: explicit live route activation is bound and re-observed."""

    @pytest.fixture
    def changing_host(self):
        state = {"body": "<html><body><h1 id='live'>loading</h1></body></html>"}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = state["body"].encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/", state
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def _live_input(self, route: str) -> dict[str, Any]:
        scenes = [
            dict(SCENES[0], activation={
                "kind": "bridge",
                "key": "loading",
                "checks": [{"selector": "#live", "kind": "text",
                            "equals": "loading"}],
            }),
        ]
        return multi_input(
            directions=[], scenes=scenes, initialSceneId="scene-common",
            ddBinding=None,
            sources=[{
                "id": "live", "path": "round-live.html",
                "liveRouteUrl": route,
            }],
        )

    def test_live_route_source_is_declared_and_observes_the_route(
        self, changing_host,
    ) -> None:
        route, state = changing_host
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            (preview_dir / "round-live.html").write_text(
                PROTOTYPE, encoding="utf-8"
            )
            scenes = [
                dict(SCENES[0], sourceId="live", activation={
                    "kind": "bridge",
                    "key": "loading",
                    "checks": [{"selector": "#live", "kind": "text",
                                "equals": "loading"}],
                }),
            ]
            scene_input = multi_input(
                directions=[], scenes=scenes, initialSceneId="scene-common",
                ddBinding=None,
                sources=[{
                    "id": "live", "path": str(preview_dir / "round-live.html"),
                    "liveRouteUrl": route,
                }],
            )
            result = run_multi(
                preview_dir, scene_input=scene_input,
                collect=self._live_collector(),
            )
            scene = _scene_result(result, "scene-common")
            assert result["confirmed"] is True
            assert scene["routeUrl"] == route
            assert scene["sourceHash"] == result["scene_set_result"]["scenes"][0][
                "sourceHash"
            ]

    def test_route_drift_between_binding_and_submission_is_stale_not_confirmed(
        self, changing_host,
    ) -> None:
        route, state = changing_host
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            (preview_dir / "round-live.html").write_text(
                PROTOTYPE, encoding="utf-8"
            )
            scenes = [
                dict(SCENES[0], sourceId="live", activation={
                    "kind": "bridge",
                    "key": "loading",
                    "checks": [{"selector": "#live", "kind": "text",
                                "equals": "loading"}],
                }),
            ]
            scene_input = multi_input(
                directions=[], scenes=scenes, initialSceneId="scene-common",
                ddBinding=None,
                sources=[{
                    "id": "live", "path": str(preview_dir / "round-live.html"),
                    "liveRouteUrl": route,
                }],
            )

            def change_route(ctx: dict[str, Any]) -> None:
                state["body"] = (
                    "<html><body><h1 id='live'>success</h1></body></html>"
                )

            result = run_multi(
                preview_dir, scene_input=scene_input,
                collect=self._live_collector(before_submit=change_route),
            )
            assert result["confirmed"] is False
            assert result["scene_set_result"]["currentValidity"] == "stale"
            assert not (preview_dir / "confirm-round-1.json").exists()

    @staticmethod
    def _live_collector(before_submit=None):
        def collect(
            prototype: Path, summary: str, options: list[str], round_n: int,
            *, criteria, scene_set_context=None, **kwargs,
        ) -> dict[str, Any]:
            ctx = scene_set_context
            scene = ctx["declaration"]["scenes"][0]
            binding = {
                "setId": ctx["setId"],
                "revision": ctx["revision"],
                "setDigest": ctx["setDigest"],
                "round": ctx["round"],
                "sceneId": scene["id"],
                "sourceId": scene["sourceId"],
                "sourceHash": ctx["scenes"][0]["sourceHash"],
                "routeUrl": ctx["scenes"][0]["routeUrl"],
                "activationId": "activation-live-1",
            }
            if before_submit is not None:
                before_submit(ctx)
            return {
                "scene_set_submission": {
                    "schemaVersion": 1,
                    "binding": {
                        "setId": ctx["setId"],
                        "revision": ctx["revision"],
                        "setDigest": ctx["setDigest"],
                        "round": ctx["round"],
                    },
                    "intent": "confirm",
                    "selectedDirectionId": None,
                    "globalFeedback": "live route ok",
                    "scenes": [{
                        "sceneId": scene["id"],
                        "lastBinding": dict(binding),
                        "reviewRevision": 1,
                        "anchors": [],
                        "feedback": [],
                        "visualBatches": [],
                        "replayReceipts": [],
                        "inspection": {
                            "activationId": binding["activationId"],
                            "stateReceiptId": "inspect-live",
                            "reviewRevision": 1,
                            "actor": "user",
                            "inspectedAt": "2026-12-06T10:00:00+08:00",
                        },
                    }],
                    "activationReceipts": [{
                        "binding": dict(binding),
                        "requestId": "activation-live-1",
                        "status": "active",
                        "stateEpoch": 1,
                        "observations": [_observation(0)],
                    }],
                    "stateReceipts": [{
                        "binding": dict(binding),
                        "requestId": "inspect-live",
                        "stateEpoch": 1,
                        "purpose": "inspect",
                        "status": "valid",
                        "observations": [_observation(0)],
                    }, {
                        "binding": dict(binding),
                        "requestId": "submit-live",
                        "stateEpoch": 1,
                        "purpose": "submit",
                        "status": "valid",
                        "observations": [_observation(0)],
                    }],
                    "invalidations": [],
                    "leaveReceipts": [],
                    "pending": {
                        "settledRequestIds": [],
                        "unresolvedRequestIds": [],
                    },
                    "errors": [],
                },
                "prototype_html_hash": ctx["sourceHash"],
                "choice": "确认通过",
            }
        return collect


class TestG10SceneSetLinkage:
    """A06/A23: a DD entry written from a real direction selection must match."""

    def _report(self, decision_id: str, candidate: str) -> str:
        return (
            "# Decision report\n\n"
            "scene: ops console\n"
            "density: console-tight\n"
            "template: single card\n"
            "## Regions\n- main\n"
            "## Components\n- Form\n\n"
            "## DD-0001 — 选择哪个设计方向\n\n"
            "```yaml\n"
            "id: DD-0001\n"
            "tier: explore\n"
            "question: 选择哪个设计方向\n"
            "status: confirmed-user\n"
            "constraints:\n"
            "  baseline: waived: no pre-existing product baseline\n"
            "  spec: [l1.scenes]\n"
            "candidates:\n"
            "  - {id: cand-a, source: agent, created_at: 2026-12-06T10:00:00+08:00, "
            "fidelity: description, summary: 方向 A, deviations: none, assets: []}\n"
            "  - {id: cand-b, source: agent, created_at: 2026-12-06T10:00:00+08:00, "
            "fidelity: description, summary: 方向 B, deviations: none, assets: []}\n"
            "comparison:\n"
            "  axes:\n"
            "    - {axis: 步骤密度 (spec L1), cand-a: 两步, cand-b: 两步聚焦}\n"
            "  tradeoffs: A 侧重完整；B 侧重新鲜\n"
            "selection:\n"
            f"  candidate: {candidate}\n"
            "  rationale: 以真实方向选择为准\n"
            "  rejected:\n"
            "    - {candidate: OTHER, reason: 未采用}\n"
            "confirmation:\n"
            "  kind: user\n"
            f"  via: preview-round-1 decision_id:{decision_id}\n"
            "  confirmed_at: 2026-12-06T10:00:00+08:00\n"
            "supersedes: null\n"
            "```\n"
        ).replace(
            "candidate: OTHER",
            "candidate: cand-b" if candidate == "cand-a" else "candidate: cand-a",
        )

    def test_dd_written_as_a_while_collection_selected_b_is_rejected(self) -> None:
        from design_playbook.scripts.g10_design_decisions import check_g10

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(
                preview_dir,
                collect=multi_collector(
                    selected_direction="direction-b",
                    checked={"scene-common", "scene-b-1", "scene-b-2"},
                    submit_scene="scene-b-2",
                ),
            )
            assert result["scene_set_result"]["ddSelection"] == {
                "entryId": "DD-0001",
                "candidateId": "cand-b",
                "directionId": "direction-b",
            }
            wrong = check_g10(
                self._report(result["decision_id"], "cand-a"),
                preview_dir=preview_dir,
            )
            assert any(item.rule_id == "G10.preview_link_broken" for item in wrong)
            assert any("cand-b" in item.message for item in wrong)
            right = check_g10(
                self._report(result["decision_id"], "cand-b"),
                preview_dir=preview_dir,
            )
            assert right == []

    def test_a_damaged_decision_entry_does_not_fall_back_to_legacy(self) -> None:
        # S-07: a confirm that declares a scene-set schema version still takes
        # the owner-validated path when its v2 entry is missing or damaged; it
        # cannot borrow the legacy linkage check.
        from design_playbook.scripts.g10_design_decisions import check_g10

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(
                preview_dir,
                collect=multi_collector(
                    selected_direction="direction-b",
                    checked={"scene-common", "scene-b-1", "scene-b-2"},
                    submit_scene="scene-b-2",
                ),
            )
            (preview_dir / "decision-round-1.json").write_text(
                "{broken", encoding="utf-8"
            )
            # F49/spec 260/261: the decision entry is recovery-only. The
            # confirm is read from snapshot+log, so a damaged entry alone no
            # longer breaks the linkage — and the scene-set reader, not the
            # legacy one, is still what decides it.
            record = transaction.load_scene_set_confirm(preview_dir, 1)
            assert record is not None
            assert record["scene_set_schema_version"] == 1
            assert check_g10(
                self._report(result["decision_id"], "cand-b"),
                preview_dir=preview_dir,
            ) == []
            # Break the canonical log block instead: the owner path must still
            # report a broken link rather than borrow the legacy check.
            log_path = preview_dir / "log.md"
            log = log_path.read_text(encoding="utf-8")
            start = log.index("```scene_set_result")
            body = log.index("\n", start) + 1
            end = log.index("```", body)
            tampered = json.loads(log[body:end])
            tampered["globalFeedback"] = "tampered"
            log_path.write_text(
                log[:body] + scene_set.canonical_json(tampered) + "\n"
                + log[end:],
                encoding="utf-8",
            )
            findings = check_g10(
                self._report(result["decision_id"], "cand-b"),
                preview_dir=preview_dir,
            )
            assert any(
                item.rule_id == "G10.preview_link_broken" for item in findings
            ), [item.rule_id for item in findings]

    def test_dd_written_for_a_when_a_was_selected_still_passes(self) -> None:
        from design_playbook.scripts.g10_design_decisions import check_g10

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(preview_dir)
            findings = check_g10(
                self._report(result["decision_id"], "cand-a"),
                preview_dir=preview_dir,
            )
            assert findings == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))