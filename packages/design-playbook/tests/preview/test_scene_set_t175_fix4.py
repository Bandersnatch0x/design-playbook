#!/usr/bin/env python3
"""T-175 fix round 4 counterexamples: F24-F32 and the S-06 ruling.

Each test is the minimal observable counterexample for one second
re-acceptance finding, driven through the real transaction, durable files,
reader, integrity projection and G5:

- F24 (A07/A12/R03/R05): an empty anchor comment kept on an unselected
  direction cannot be confirmed.
- F25 (A14/A16/R06/R07): a rejected same-round retry never rewrites the
  committed round's frozen source.
- F26 (A02/A16/R07): recovery recomputes the outcome from the canonical
  result and refuses flipped ``confirmed``/``user_confirmed``/``floor_pass``.
- F27 (A14/A16/R06/R08): the reader reconciles the set binding's
  setId/revision with the frozen declaration.
- F28 (A14): a legitimate empty ``requiredSceneIds`` is preserved, not
  replaced by every scene.
- F29 (A06/A07/A11/A12/R05): a superseded feedback record is historical-only
  and never feeds the floor or current intent.
- F30 (A13/A14/R06): an extra source's recorded original location makes a
  change outside Preview visible as drift.
- F31 (A13/R06): a later round that changes the set members or revision makes
  the older round stale.
- S-06 (spec 267/318): the read side (reader, Console, G5) sends no network
  request; a live route reads as ``live-route-not-observed`` and the recorded
  round still passes G5 as the fixed artifact.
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

from design_playbook.mcp.preview import scene_set, transaction  # noqa: E402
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


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _bump_binding_revision(value: object) -> None:
    if isinstance(value, dict):
        if {"setId", "setDigest", "round", "revision"} <= set(value):
            value["revision"] = 999
        for item in value.values():
            _bump_binding_revision(item)
    elif isinstance(value, list):
        for item in value:
            _bump_binding_revision(item)


def _replace_log_block(preview_dir: Path, result: dict[str, Any]) -> None:
    log = preview_dir / "log.md"
    text = log.read_text(encoding="utf-8")
    fence = "```scene_set_result\n"
    start = text.index("```scene_set_result")
    body = start + len(fence)
    end = text.index("```", body)
    log.write_text(
        text[:start] + fence + json.dumps(result, ensure_ascii=False) + "\n"
        + text[end:],
        encoding="utf-8",
    )


# ---------------------------------------------------------------- F24
def test_empty_anchor_on_unselected_direction_cannot_confirm() -> None:
    # A07/A12/R03/R05: every submitted anchor must be complete, including the
    # comments kept on a direction the floor does not evaluate.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        with pytest.raises(scene_set.SceneSetError) as excinfo:
            run_multi(
                preview_dir,
                collect=multi_collector(
                    selected_direction="direction-a",
                    anchors={"scene-b-1": [
                        {"selector": "#panel-b-1", "comment": ""},
                    ]},
                ),
            )
        assert excinfo.value.details.get("code") == "incomplete_anchor"
        assert not (preview_dir / "confirm-round-1.json").exists()


def test_complete_anchor_on_unselected_direction_still_confirms() -> None:
    # The rule is completeness, not a ban on notes kept for later.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result = run_multi(
            preview_dir,
            collect=multi_collector(
                selected_direction="direction-a",
                anchors={"scene-b-1": [
                    {"selector": "#panel-b-1", "comment": "keep for direction B"},
                ]},
            ),
        )
        assert result["confirmed"] is True
        handoff = result["scene_set_result"]["handoff"]
        kept = [
            item for item in handoff["items"]
            if item["kind"] == "anchor" and item["anchorId"].endswith("scene-b-1-1")
        ]
        assert kept and kept[0]["disposition"] == "context-only"


# ---------------------------------------------------------------- F25
def test_rejected_same_round_retry_does_not_rewrite_frozen_source() -> None:
    # A14/A16/R06/R07: the conflict is found before freezing, so rejected
    # bytes never land and the committed round stays current.
    import os

    with tempfile.TemporaryDirectory() as tmp:
        old = os.getcwd()
        os.chdir(Path(tmp))
        preview_dir = Path.cwd() / ".scratch" / "preview-adapter" / "preview"
        try:
            transaction.run_preview_transaction(
                path_arg=None, html=PROTOTYPE, summary="s", round_n=1,
                report_ref="report.md",
                options=["确认通过", "需要修改"],
                collect=multi_collector(), scene_set=multi_input(),
            )
            _write_report(preview_dir)
            frozen = sorted(preview_dir.glob("frozen-source-*"))
            before = {path.name: path.read_bytes() for path in frozen}
            assert before, "the round froze its inline source"
            assert transaction.read_scene_set_result(
                preview_dir, 1
            )["readValidity"]["currentValidity"] == "current"
            with pytest.raises(transaction.TransactionConflict):
                transaction.run_preview_transaction(
                    path_arg=None, html=PROTOTYPE + "<!--changed-->",
                    summary="s", round_n=1, report_ref="report.md",
                    options=["确认通过", "需要修改"],
                    collect=multi_collector(), scene_set=multi_input(),
                )
            after = {
                path.name: path.read_bytes()
                for path in sorted(preview_dir.glob("frozen-source-*"))
            }
            assert after == before
            assert transaction.read_scene_set_result(
                preview_dir, 1
            )["readValidity"]["currentValidity"] == "current"
            assert check_preview(preview_dir, preview_dir / "report.md") == []
        finally:
            os.chdir(old)


# ---------------------------------------------------------------- F26
def test_recovery_refuses_a_flipped_outcome() -> None:
    # A02/A16/R07: the outcome is derived from the canonical result, so a
    # tampered revise round cannot turn into a confirmation on recovery.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        first = run_multi(
            preview_dir,
            collect=multi_collector(intent="revise", feedback=""),
        )
        assert first["confirmed"] is False
        assert not (preview_dir / "confirm-round-1.json").exists()
        entry_path = preview_dir / "decision-round-1.json"
        entry = _read_json(entry_path)
        entry["outcome"]["confirmed"] = True
        entry["outcome"]["user_confirmed"] = True
        entry["outcome"]["floor_pass"] = True
        entry_path.write_text(
            json.dumps(entry, ensure_ascii=False), encoding="utf-8"
        )
        with pytest.raises(transaction.TransactionConflict) as excinfo:
            run_multi(
                preview_dir,
                collect=multi_collector(
                    intent="revise", checked=set(), feedback="",
                ),
            )
        assert excinfo.value.details["retryable"] is False
        assert not (preview_dir / "confirm-round-1.json").exists()
        current = inspect_preview(preview_dir).scene_set_current
        assert current is not None
        assert current["recordedConfirmed"] is False
        assert check_preview(preview_dir, preview_dir / "report.md")


# ---------------------------------------------------------------- F27
def test_reader_rejects_a_renumbered_set_binding() -> None:
    # A14/A16/R06/R08: the block cannot renumber its own set away from the
    # frozen declaration.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        run_multi(preview_dir)
        recorded = transaction.read_scene_set_result(
            preview_dir, 1
        )["recordedResult"]
        tampered = json.loads(json.dumps(recorded))
        _bump_binding_revision(tampered)
        _replace_log_block(preview_dir, tampered)
        with pytest.raises(scene_set.SceneSetReadError) as excinfo:
            transaction.read_scene_set_result(preview_dir, 1)
        assert excinfo.value.details.get("code") == "scene_set_record_mismatch"


# ---------------------------------------------------------------- F28
def test_empty_required_scene_ids_is_preserved_in_console() -> None:
    # A14: an empty required list is a legitimate fact for a direction with no
    # common scenes; it must not be replaced by every scene.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        scenes = [dict(SCENES[1]), dict(SCENES[3])]  # a-1, b-1
        result = run_multi(
            preview_dir,
            scene_input=multi_input(
                scenes=scenes, initialSceneId="scene-a-1", sources=[],
            ),
            collect=multi_collector(
                selected_direction=None, intent="revise", checked=set(),
            ),
        )
        scope = result["scene_set_result"]["scope"]
        assert scope["requiredSceneIds"] == []
        assert scope["selectionPending"] is True
        current = inspect_preview(preview_dir).scene_set_current
        assert current is not None
        assert current["requiredSceneIds"] == []
        assert current["notSelectedSceneIds"] == ["scene-a-1", "scene-b-1"]


# ---------------------------------------------------------------- F29
def _superseding_feedback_collector(
    *, intent: str = "confirm", feedback: str = "",
):
    """A scene-a-1 note replaced by an empty note that supersedes it."""
    base = multi_collector(
        selected_direction="direction-a", intent=intent, feedback=feedback,
    )

    def collect(prototype, summary, options, round_n, **kwargs):
        payload = base(prototype, summary, options, round_n, **kwargs)
        submission = payload["scene_set_submission"]
        scene = next(
            item for item in submission["scenes"]
            if item["sceneId"] == "scene-a-1"
        )
        binding = scene["lastBinding"]

        def capture(request_id: str) -> None:
            submission["stateReceipts"].append({
                "binding": dict(binding),
                "requestId": request_id,
                "stateEpoch": 1,
                "purpose": "capture",
                "status": "valid",
                "observations": [{"checkIndex": 0, "matched": True,
                                  "observed": True}],
            })

        capture("capture-scene-a-1-old")
        scene["feedback"].append({
            "feedbackId": "fb-old",
            "binding": dict(binding),
            "stateReceiptId": "capture-scene-a-1-old",
            "text": "substantive old feedback",
            "supersedesFeedbackId": None,
        })
        capture("capture-scene-a-1-clear")
        scene["feedback"].append({
            "feedbackId": "fb-clear",
            "binding": dict(binding),
            "stateReceiptId": "capture-scene-a-1-clear",
            "text": "",
            "supersedesFeedbackId": "fb-old",
        })
        return payload

    return collect


def test_superseded_feedback_is_historical_only() -> None:
    # A06/A07/A11/A12/R05: clearing a per-scene note replaces it; the old text
    # must not confirm the round or reach the coding chain as current intent.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        with pytest.raises(scene_set.SceneSetError) as excinfo:
            run_multi(
                preview_dir,
                collect=_superseding_feedback_collector(intent="confirm"),
            )
        assert excinfo.value.details.get("code") == "floor_failed"
        assert not (preview_dir / "confirm-round-1.json").exists()


def test_superseded_feedback_is_not_current_intent_in_a_revise_round() -> None:
    # A revise round records both records but only the live one is eligible.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result = run_multi(
            preview_dir,
            collect=_superseding_feedback_collector(
                intent="revise", feedback="revise with the live note",
            ),
        )
        scene = next(
            item for item in result["scene_set_result"]["scenes"]
            if item["sceneId"] == "scene-a-1"
        )
        evidence = {
            item["id"]: item for item in scene["evidenceStatus"]
            if item["kind"] == "feedback"
        }
        assert evidence["fb-old"]["status"] == "historical-only"
        assert evidence["fb-old"]["reason"] == "superseded"
        assert evidence["fb-clear"]["status"] == "historical-only"
        assert evidence["fb-clear"]["reason"] == "empty-text"
        handoff = [
            item for item in result["scene_set_result"]["handoff"]["items"]
            if item["kind"] == "feedback"
            and item["feedbackId"] in {"fb-old", "fb-clear"}
        ]
        assert {(item["feedbackId"], item["disposition"], item["reason"])
                for item in handoff} == {
            ("fb-old", "context-only", "superseded"),
            ("fb-clear", "context-only", "empty-text"),
        }


# ---------------------------------------------------------------- F30
def test_changed_original_extra_source_makes_round_stale() -> None:
    # A13/A14/R06: the frozen copy is intact but the recorded original moved
    # under it; that drift must be visible without any network.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        extra = preview_dir / "extra.html"
        extra.write_text(PROTOTYPE, encoding="utf-8")
        scenes = [dict(scene) for scene in SCENES]
        scenes[2] = dict(
            scenes[2], sourceId="extra",
            activation={"kind": "document"},
        )
        run_multi(
            preview_dir,
            scene_input=multi_input(
                sources=[{"id": "extra", "path": str(extra)}], scenes=scenes,
            ),
            collect=multi_collector(selected_direction="direction-a"),
        )
        snapshot = _read_json(preview_dir / "scene-set-round-1.json")
        extra_source = next(
            item for item in snapshot["sources"] if item["sourceId"] == "extra"
        )
        assert extra_source["originalLocation"] == str(extra.resolve())
        assert transaction.read_scene_set_result(
            preview_dir, 1
        )["readValidity"]["currentValidity"] == "current"
        extra.write_text(PROTOTYPE + "<!--original changed-->",
                         encoding="utf-8")
        assert transaction.read_scene_set_result(
            preview_dir, 1
        )["readValidity"]["currentValidity"] == "stale"
        assert any(
            finding.rule_id == "G5.scene_set_stale"
            for finding in check_preview(preview_dir, preview_dir / "report.md")
        )


def test_deleted_original_extra_source_stays_current() -> None:
    # F22 is preserved: the frozen copy is the durable fact, so deleting the
    # caller's file is not drift.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        extra = preview_dir / "extra.html"
        extra.write_text(PROTOTYPE, encoding="utf-8")
        scenes = [dict(scene) for scene in SCENES]
        scenes[2] = dict(
            scenes[2], sourceId="extra",
            activation={"kind": "document"},
        )
        run_multi(
            preview_dir,
            scene_input=multi_input(
                sources=[{"id": "extra", "path": str(extra)}], scenes=scenes,
            ),
            collect=multi_collector(selected_direction="direction-a"),
        )
        extra.unlink()
        assert transaction.read_scene_set_result(
            preview_dir, 1
        )["readValidity"]["currentValidity"] == "current"
        assert check_preview(preview_dir, preview_dir / "report.md") == []


# ---------------------------------------------------------------- S-06
def test_offline_reader_makes_no_live_route_call(monkeypatch) -> None:
    # Spec 267/318: the reader, integrity projection and G5 never observe the
    # live host. Any call into the route observer is a hard failure here.
    from tests.preview.test_scene_set_t175_fix3 import (
        _Body,
        _RouteServer,
        _run_inline_route,
    )

    with tempfile.TemporaryDirectory() as tmp:
        holder = _Body(PROTOTYPE)
        with _RouteServer(holder) as route:
            _run_inline_route(Path(tmp), route)
            preview_dir = Path(tmp) / ".scratch" / "preview-adapter" / "preview"
            _write_report(preview_dir)

            def boom(*args: object, **kwargs: object) -> str:
                raise AssertionError("read side observed the live route")

            monkeypatch.setattr(transaction, "observe_route", boom)
            monkeypatch.setattr(transaction, "observe_visual_source", boom)
            readback = transaction.read_scene_set_result(preview_dir, 1)
            assert readback["readValidity"]["currentValidity"] == "unknown"
            current = inspect_preview(preview_dir).scene_set_current
            assert current is not None
            assert current["currentValidity"] == "unknown"
            assert check_preview(preview_dir, preview_dir / "report.md") == []


# ---------------------------------------------------------------- F31
def test_later_round_that_changes_the_set_makes_the_old_round_stale() -> None:
    # A13/R06: membership/revision change starts a new set; the older round is
    # history even when its own sources are untouched.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        _write_report(preview_dir)
        run_multi(preview_dir)
        assert transaction.read_scene_set_result(
            preview_dir, 1
        )["readValidity"]["currentValidity"] == "current"
        reduced = [dict(scene) for scene in SCENES if scene["id"] != "scene-a-2"]
        run_multi(
            preview_dir, round_n=2,
            scene_input=multi_input(scenes=reduced, revision=2),
        )
        old = transaction.read_scene_set_result(preview_dir, 1)
        assert old["readValidity"]["currentValidity"] == "stale"
        assert any(
            reason["kind"] == "scene-set" and reason["status"] == "stale"
            for reason in old["readValidity"]["reasons"]
        )
        # The newest round is unaffected.
        assert transaction.read_scene_set_result(
            preview_dir, 2
        )["readValidity"]["currentValidity"] == "current"