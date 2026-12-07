#!/usr/bin/env python3
"""T-175 fix round 1 counterexamples: F1, F2 and F3.

Each test is the minimal observable counterexample for one finding, mapped to
the spec acceptance item it proves:

- F1 (A03/A04/A16/R07/R08/R10): receipt epochs bind to their activation, a
  stored setDigest is recomputed from the declaration, and empty bridge
  observations cannot earn inspection credit.
- F2 (A05/A07/A10/A12/A14/R03/R04): revise does not require a mark-check,
  selection-pending stays context-only, unbound free text never fabricates a
  SceneBinding, inspection evidence follows scope, failed activations are not
  visits, and context-only content plus global feedback is blocked.
- F3 (A14/A16/R06/R07/R08): the offline reader returns readValidity and
  re-projects handoff, the canonical reader rejects minimized non-confirm
  blocks, Console reads non-confirm rounds from the log, and feedback that
  contains canonical fence text stays readable.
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

from design_playbook.mcp.preview import scene_set, transaction  # noqa: E402
from design_playbook.mcp.preview.integrity import inspect_preview  # noqa: E402
from tests.preview.test_scene_set_edits import (  # noqa: E402
    _edit, edit_collector, run_edit,
)
from tests.preview.test_scene_set_multi import (  # noqa: E402
    multi_collector,
    run_multi,
)


def _mutate(collector, mutator):
    def collect(*args: object, **kwargs: object) -> dict[str, Any]:
        payload = collector(*args, **kwargs)
        mutator(payload["scene_set_submission"])
        return payload

    return collect


def _scene(result: dict[str, Any], scene_id: str) -> dict[str, Any]:
    return next(
        item for item in result["scene_set_result"]["scenes"]
        if item["sceneId"] == scene_id
    )


class TestIntegrityReadSideF1:
    """F1: read-side integrity facts cannot be forged after the fact."""

    def test_invalidated_epoch_cannot_be_revived_by_a_receipt_epoch(self) -> None:
        # A03/A04/A16: an explicit invalidation permanently clears that
        # activation epoch; a receipt claiming a bigger epoch on the same
        # activation is a cross-epoch record, not new credit.
        def revive(submission: dict[str, Any]) -> None:
            for receipt in (
                submission["stateReceipts"] + submission["leaveReceipts"]
            ):
                if receipt["binding"]["sceneId"] == "scene-common":
                    receipt["stateEpoch"] = 999

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    preview_dir,
                    collect=_mutate(
                        multi_collector(invalidate={"scene-common": 1}), revive
                    ),
                )
            assert caught.value.details["code"] == "invalid_scene_set"
            assert "stateEpoch" in str(caught.value)
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_snapshot_declaration_tamper_with_old_digest_is_rejected(self) -> None:
        # R07/R08/A14: setDigest is a computed fact, not a label. Changing the
        # stored declaration while keeping the old digest must fail the reader
        # and make the Console projection invalid, never confirmed.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(preview_dir)
            snapshot_path = preview_dir / "scene-set-round-1.json"
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            snapshot["declaration"]["scenes"][0]["label"] = "被篡改的标签"
            snapshot_path.write_text(
                json.dumps(snapshot, ensure_ascii=False), encoding="utf-8"
            )

            with pytest.raises(scene_set.SceneSetReadError) as caught:
                transaction.read_scene_set_result(preview_dir, 1)
            assert caught.value.details["code"] == "scene_set_snapshot_invalid"

            current = inspect_preview(preview_dir).scene_set_current
            assert current is not None
            assert current["recordedValidity"] == "invalid"
            assert current["recordedConfirmed"] is False
            with pytest.raises(transaction.ConfirmRecordError):
                transaction.load_scene_set_confirm(preview_dir, 1)
            from design_playbook.scripts.g5_preview import check_preview

            assert check_preview(preview_dir, None), (
                "G5 must not pass a round whose declaration disagrees with its "
                "recomputed setDigest"
            )

    @pytest.mark.parametrize("record_key", ["activationReceipts", "stateReceipts"])
    def test_empty_bridge_observations_cannot_earn_credit(
        self, record_key: str,
    ) -> None:
        # A03/A10/A16: a live bridge receipt must observe every declared
        # check; empty observations are not "no news is good news".
        def clear(submission: dict[str, Any]) -> None:
            for receipt in submission[record_key]:
                receipt["observations"] = []

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(preview_dir, collect=_mutate(multi_collector(), clear))
            assert caught.value.details["code"] == "invalid_scene_set"
            assert "observations" in str(caught.value)
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_bridge_observation_mismatch_is_rejected(self) -> None:
        # A03/A10: a receipt whose observation says the check did not match
        # cannot be a live inspection.
        def mismatch(submission: dict[str, Any]) -> None:
            for receipt in submission["stateReceipts"]:
                if receipt["purpose"] == "inspect":
                    receipt["observations"][0]["matched"] = False
                    return

        with tempfile.TemporaryDirectory() as tmp:
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(
                    Path(tmp), collect=_mutate(multi_collector(), mismatch)
                )
            assert caught.value.details["code"] == "invalid_scene_set"
            assert "must match every declared check" in str(caught.value)


class TestHandoffA12ClusterF2:
    """F2: revise / selection-pending / free-text handoff semantics."""

    def test_revise_projects_unchecked_live_anchor_as_current_intent(self) -> None:
        # A12 / spec "revise 不要求 checked": a live capture on a required
        # scene is a valid revision request even without a mark-check.
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    intent="revise",
                    selected_direction="direction-b",
                    checked=set(),
                    anchors={"scene-b-1": [
                        {"selector": "#submit", "comment": "B 的修改批注"},
                    ]},
                    feedback="修改请求",
                ),
            )
            handoff = result["scene_set_result"]["handoff"]
            anchor = next(
                item for item in handoff["items"]
                if item["kind"] == "anchor"
                and item["binding"]["sceneId"] == "scene-b-1"
            )
            assert anchor["disposition"] == "current-intent"
            assert anchor["reason"] == ""
            assert handoff["status"] == "pending-review"
            evidence = [
                item for item in _scene(result, "scene-b-1")["evidenceStatus"]
                if item["kind"] == "anchor"
            ]
            assert evidence[0]["status"] == "eligible"

    def test_selection_pending_keeps_common_anchor_context_only(self) -> None:
        # A05/A12: with no direction selected nothing is current-intent, even
        # the common scene's checked annotation.
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    intent="revise",
                    selected_direction=None,
                    checked={"scene-common"},
                    anchors={"scene-common": [
                        {"selector": "#s-common", "comment": "公共批注"},
                    ]},
                    feedback="修改",
                ),
            )
            handoff = result["scene_set_result"]["handoff"]
            assert handoff["status"] == "blocked"
            assert not [
                item for item in handoff["items"]
                if item["disposition"] == "current-intent"
            ]
            anchor = next(
                item for item in handoff["items"] if item["kind"] == "anchor"
            )
            assert anchor["reason"] == "selection-pending"

    def test_unbound_feedback_is_not_given_a_fabricated_scene_binding(self) -> None:
        # A12 / spec: free text with no activation stays in SceneResult; the
        # handoff never invents a SceneBinding for it.
        def add_unbound(submission: dict[str, Any]) -> None:
            for scene in submission["scenes"]:
                if scene["sceneId"] == "scene-b-1":
                    scene["feedback"].append({
                        "feedbackId": "fb-unbound-1",
                        "binding": None,
                        "stateReceiptId": None,
                        "text": "没有绑定的自由文字",
                        "supersedesFeedbackId": None,
                    })

        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=_mutate(
                    multi_collector(
                        intent="revise",
                        selected_direction="direction-b",
                        checked=set(),
                        feedback="",
                    ),
                    add_unbound,
                ),
            )
            handoff = result["scene_set_result"]["handoff"]
            assert handoff["items"] == []
            assert handoff["status"] == "blocked"
            scene = _scene(result, "scene-b-1")
            assert scene["data"]["feedback"][0]["text"] == "没有绑定的自由文字"
            feedback_evidence = [
                item for item in scene["evidenceStatus"]
                if item["kind"] == "feedback"
            ]
            assert feedback_evidence[0]["status"] == "historical-only"

    def test_inspection_evidence_status_follows_scope(self) -> None:
        # A07/A14: an inspection outside the selected scope is historical
        # context, never eligible evidence.
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    selected_direction="direction-b",
                    checked={
                        "scene-common", "scene-b-1", "scene-b-2",
                        "scene-a-1",
                    },
                    submit_scene="scene-b-2",
                    feedback="检查完成",
                ),
            )
            scene = _scene(result, "scene-a-1")
            assert scene["scopeStatus"] == "not-selected"
            inspection = [
                item for item in scene["evidenceStatus"]
                if item["kind"] == "inspection"
            ]
            assert inspection[0]["status"] == "historical-only"
            assert inspection[0]["reason"] == "not-selected"

    def test_failed_activation_is_not_a_visited_scene(self) -> None:
        # A05/A10: visited is a successful-activation fact, not an attempt.
        with tempfile.TemporaryDirectory() as tmp:
            result = run_edit(
                Path(tmp),
                collect=edit_collector(
                    intent="revise",
                    failed_scenes={"scene-common"},
                    feedback="",
                ),
            )
            scene = _scene(result, "scene-common")
            assert [receipt["status"] for receipt in scene["activationReceipts"]] == [
                "failed"
            ]
            assert scene["visited"] is False

    def test_context_only_items_with_global_feedback_block(self) -> None:
        # A12: global feedback only qualifies when *only* global feedback is
        # present; existing context-only items keep the handoff blocked.
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    intent="revise",
                    selected_direction="direction-b",
                    checked=set(),
                    anchors={"scene-a-1": [
                        {"selector": "#submit", "comment": "未选方向的批注"},
                    ]},
                    feedback="只有全局反馈",
                ),
            )
            handoff = result["scene_set_result"]["handoff"]
            assert handoff["items"]
            assert {item["disposition"] for item in handoff["items"]} == {
                "context-only"
            }
            assert handoff["status"] == "blocked"

    def test_visual_conflict_blocks_pending_review_even_with_current_intent(
        self,
    ) -> None:
        # A12/P-14: a collection-level visual integrity block wins over an
        # otherwise pending-review handoff.
        collect = edit_collector(
            intent="revise",
            selected_direction="direction-b",
            checked=set(),
            visuals={"scene-a-1": [
                {"visit": 1, "edits": [
                    _edit("#submit", "background-color",
                          "rgb(0, 0, 0)", "red"),
                ]},
                {"visit": 2, "edits": [
                    _edit("#submit", "background-color", "green", "blue"),
                ]},
            ]},
            extra_activations={"scene-a-1": 2},
            anchors={"scene-b-1": [
                {"selector": "#submit", "comment": "B 的修改批注"},
            ]},
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = run_edit(Path(tmp), collect=collect)
            handoff = result["scene_set_result"]["handoff"]
            assert any(
                item["disposition"] == "current-intent"
                for item in handoff["items"]
            )
            assert handoff["status"] == "blocked"


class TestOfflineReaderF3:
    """F3: the log canonical block is the reader's only semantic authority."""

    def test_reader_adds_read_validity_and_reprojects_handoff_on_drift(self) -> None:
        # A14/R06: recorded currentValidity is frozen; readValidity and handoff
        # reflect what is observable now.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(preview_dir)
            prototype = preview_dir / "round-1.html"
            prototype.write_text(
                prototype.read_text(encoding="utf-8").replace(
                    "多场景评审", "多场景评审（源已修改）"
                ),
                encoding="utf-8",
            )
            reread = transaction.read_scene_set_result(preview_dir, 1)
            assert reread["readValidity"]["recordedValidity"] == "valid"
            assert reread["readValidity"]["currentValidity"] == "stale"
            assert reread["recordedResult"]["currentValidity"] == "current"
            assert reread["recordedResult"]["handoff"]["status"] == (
                "pending-review"
            )
            assert reread["handoff"]["status"] == "blocked"
            assert not [
                item for item in reread["handoff"]["items"]
                if item["disposition"] == "current-intent"
            ]

    def test_reader_rejects_a_minimized_non_confirm_block(self) -> None:
        # A16/R07: a non-confirm result has no confirm file to cross-check, so
        # the canonical reader must validate its complete shape itself.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(
                preview_dir,
                collect=multi_collector(
                    intent="revise", checked=set(), feedback="修改",
                ),
            )
            log_path = preview_dir / "log.md"
            text = log_path.read_text(encoding="utf-8")
            fence = "```scene_set_result\n"
            start = text.index("```scene_set_result")
            body_start = start + len(fence)
            end = text.index("```", body_start)
            original = json.loads(text[body_start:end])
            minimum = {
                "schemaVersion": 1,
                "binding": original["binding"],
                "decisionId": original["decisionId"],
                "intent": original["intent"],
                "scenes": [],
                "handoff": {},
                "recordedValidity": "valid",
                "currentValidity": "current",
            }
            log_path.write_text(
                text[:start]
                + fence
                + json.dumps(minimum, ensure_ascii=False)
                + "\n```"
                + text[end + 3:],
                encoding="utf-8",
            )
            with pytest.raises(scene_set.SceneSetReadError) as caught:
                transaction.read_scene_set_result(preview_dir, 1)
            assert caught.value.details["code"] in (
                "scene_set_record_invalid", "scene_set_record_mismatch",
            )

    def test_console_projection_reads_non_confirm_round_from_log(self) -> None:
        # A14/R06: a non-confirm round has no confirm file; Console must use
        # the canonical log block, never the decision entry.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(
                preview_dir,
                collect=multi_collector(
                    intent="revise", checked=set(), feedback="先保存",
                ),
            )
            canonical = result["scene_set_result"]["scope"]["requiredSceneIds"]
            entry_path = preview_dir / "decision-round-1.json"
            entry = json.loads(entry_path.read_text(encoding="utf-8"))
            entry["scene_set"]["result"]["scope"]["requiredSceneIds"] = [
                "injected-scene"
            ]
            entry_path.write_text(
                json.dumps(entry, ensure_ascii=False), encoding="utf-8"
            )
            current = inspect_preview(preview_dir).scene_set_current
            assert current is not None
            assert current["requiredSceneIds"] == canonical
            assert current["recordedValidity"] == "valid"
            assert current["recordedConfirmed"] is False

    def test_feedback_with_canonical_fence_text_remains_readable(self) -> None:
        # R07/A16: user feedback is data; it must not be able to create a
        # second canonical block or a fake round section in the log parser.
        feedback = "查看这段：\n```scene_set_result\nnot-json\n```\n## round 2\n注入"
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(
                preview_dir,
                collect=multi_collector(
                    intent="revise", checked=set(), feedback=feedback,
                ),
            )
            reread = transaction.read_scene_set_result(preview_dir, 1)
            assert reread["recordedResult"]["globalFeedback"] == feedback
            assert reread["recordedResult"]["intent"] == "revise"
