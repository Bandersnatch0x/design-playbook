#!/usr/bin/env python3
"""T-172: single-scene collection contract, persistence and read-back tests.

These are behavioural acceptance tests for A01/A02/A14/A15/A16/A17 plus the
collection boundaries named by the ticket (empty scenes, single-scene limit,
empty feedback preservation, Preview-occurred and legacy non-regression).
They drive the real transaction and real files; no internal reducer is asserted.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from design_playbook.mcp.preview import scene_set, transaction, versions  # noqa: E402
from design_playbook.mcp.preview import ledger  # noqa: E402
from design_playbook.mcp.preview.integrity import (  # noqa: E402
    inspect_preview, prototype_html_digest,
)
from design_playbook.mcp.preview.transaction_errors import TransactionConflict  # noqa: E402

PROTOTYPE = "<html><body><h1 id='title'>单场景评审</h1><button id='cta'>提交</button></body></html>"


def scene_set_input(**overrides: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "schemaVersion": 1,
        "setId": "set-alpha",
        "revision": 1,
        "directions": [],
        "sources": [],
        "scenes": [
            {
                "id": "scene-main",
                "label": "主界面",
                "directionId": None,
                "stepId": "step-1",
                "stateId": "state-1",
                "sourceId": "primary",
                "activation": {"kind": "document"},
            }
        ],
        "initialSceneId": "scene-main",
        "ddBinding": None,
    }
    value.update(overrides)
    return value


def _scene_binding(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "setId": context["setId"],
        "revision": context["revision"],
        "setDigest": context["setDigest"],
        "round": context["round"],
        "sceneId": context["scene"]["id"],
        "sourceId": context["scene"]["sourceId"],
        "sourceHash": context["sourceHash"],
        "routeUrl": context.get("routeUrl", ""),
        "activationId": context["activationId"],
    }


def scene_collector(
    intent: str = "confirm",
    *,
    feedback: str = "层级清晰，标题与按钮可见",
    anchors: list[dict[str, str]] | None = None,
    inspect: bool = True,
    errors: list[dict[str, Any]] | None = None,
    timeout: bool = False,
    calls: list[int] | None = None,
):
    """Build a collector that returns one scene-set submission for the context."""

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
        assert scene_set_context is not None, "scene_set collect requires context"
        if calls is not None:
            calls.append(round_n)
        ctx = scene_set_context
        binding = _scene_binding(ctx)
        anchor_records: list[dict[str, Any]] = []
        state_receipts: list[dict[str, Any]] = []
        for index, anchor in enumerate(anchors or []):
            capture_id = f"capture-{index + 1}"
            state_receipts.append({
                "binding": dict(binding),
                "requestId": capture_id,
                "stateEpoch": 1,
                "purpose": "capture",
                "status": "valid",
                "observations": [],
            })
            anchor_records.append(
                {
                    "anchorId": f"anchor-{index + 1}",
                    "binding": dict(binding),
                    "stateReceiptId": capture_id,
                    "selector": anchor["selector"],
                    "comment": anchor["comment"],
                    "label": anchor.get("label", ""),
                    "tag": anchor.get("tag", ""),
                    "geometry": {
                        "rect": {"x": 0, "y": 0, "width": 120, "height": 32},
                        "coordinateSpace": "frame-viewport-css-px",
                        "viewport": {"width": 1024, "height": 768, "dpr": 1},
                        "scroll": {"x": 0, "y": 0},
                        "shellScale": 1,
                    },
                }
            )
        inspection = (
            {
                "activationId": ctx["activationId"],
                "stateReceiptId": "state-inspect-1",
                "reviewRevision": 1,
                "actor": "user",
                "inspectedAt": "2026-12-05T10:00:00+08:00",
            }
            if inspect
            else None
        )
        state_receipts.extend([
            {
                "binding": dict(binding),
                "requestId": "state-inspect-1",
                "stateEpoch": 1,
                "purpose": "inspect",
                "status": "valid",
                "observations": [],
            },
            {
                "binding": dict(binding),
                "requestId": "state-submit-1",
                "stateEpoch": 1,
                "purpose": "submit",
                "status": "valid",
                "observations": [],
            },
        ])
        submission: dict[str, Any] = {
            "schemaVersion": 1,
            "binding": {
                "setId": ctx["setId"],
                "revision": ctx["revision"],
                "setDigest": ctx["setDigest"],
                "round": ctx["round"],
            },
            "intent": intent,
            "selectedDirectionId": None,
            "globalFeedback": feedback,
            "scenes": [
                {
                    "sceneId": ctx["scene"]["id"],
                    "lastBinding": dict(binding),
                    "reviewRevision": 1,
                    "anchors": anchor_records,
                    "feedback": [],
                    "visualBatches": [],
                    "replayReceipts": [],
                    "inspection": inspection,
                }
            ],
            "activationReceipts": [
                {
                    "binding": dict(binding),
                    "requestId": "activation-1",
                    "status": "active",
                    "stateEpoch": 1,
                    "observations": [],
                }
            ],
            "stateReceipts": state_receipts,
            "invalidations": [],
            "leaveReceipts": [],
            "pending": {"settledRequestIds": [], "unresolvedRequestIds": []},
            "errors": list(errors or []),
        }
        if timeout:
            submission["errors"] = [
                {
                    "code": "timeout",
                    "sceneId": ctx["scene"]["id"],
                    "requestId": "activation-1",
                    "reason": "等待浏览器回执超时",
                    "retryable": True,
                }
            ]
        return {
            "scene_set_submission": submission,
            "prototype_html_hash": ctx["sourceHash"],
            "timeout": timeout,
            "choice": {
                "confirm": next(
                    (option for option in options
                     if option.casefold() in {"确认通过", "pass", "approve"}),
                    options[0] if options else "确认通过",
                ),
                "revise": next(
                    (option for option in options
                     if option.casefold() in {"需要修改", "revise"}),
                    options[-1] if options else "需要修改",
                ),
                "skip": "跳过",
                "abort": "__abort__",
            }[intent],
        }

    return collect


def run_scene(
    preview_dir: Path,
    *,
    round_n: int = 1,
    scene_input: dict[str, Any] | None = None,
    collect=None,
    options: list[str] | None = None,
    summary: str = "summary",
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
        options=options or ["确认通过", "需要修改"],
        collect=collect or scene_collector(),
        scene_set=scene_input or scene_set_input(),
    )


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class TestSceneSetConfirm:
    """A01/A16: user_confirmed writes one confirm and re-reads the same scope."""

    def test_confirm_persists_snapshot_binding_and_rereads_same_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            source_before = prototype_html_digest(PROTOTYPE.encode("utf-8"))
            result = run_scene(
                preview_dir,
                collect=scene_collector(anchors=[{"selector": "#title", "comment": "标题需要更大"}]),
            )
            source_after = prototype_html_digest(
                (preview_dir / "round-1.html").read_bytes()
            )
            confirm_data = _read_json(preview_dir / "confirm-round-1.json")
            entry_data = _read_json(preview_dir / "decision-round-1.json")
            reread_data = transaction.read_scene_set_result(preview_dir, 1)
            loaded_confirm_data = transaction.load_scene_set_confirm(preview_dir, 1)
            occurred = inspect_preview(preview_dir).occurred
            snapshot_present = (preview_dir / "scene-set-round-1.json").is_file()
        assert result["confirmed"] is True
        assert result["floor_pass"] is True
        assert result["confirm_record_path"] == str(preview_dir / "confirm-round-1.json")
        assert source_before == source_after, "A18: the host source must not change"

        scene_result = result["scene_set_result"]
        assert scene_result["schemaVersion"] == 1
        assert scene_result["intent"] == "confirm"
        assert scene_result["binding"]["setId"] == "set-alpha"
        assert scene_result["binding"]["round"] == 1
        assert scene_result["scope"]["requiredSceneIds"] == ["scene-main"]
        assert scene_result["scenes"][0]["sceneId"] == "scene-main"
        assert scene_result["scenes"][0]["inspectionStatus"] == "checked"
        assert scene_result["handoff"]["kind"] == "preview-scene-set-handoff"

        # Top-level legacy fields keep the collection projection rules.
        assert result["anchors"] == []
        assert result["feedback"] == "层级清晰，标题与按钮可见"
        assert result["selected_options"] == ["确认通过"]
        assert "visual_edits" not in result
        assert "visual_handoff" not in result

        confirm = confirm_data
        assert confirm["confirmed"] is True
        assert confirm["scene_set_schema_version"] == 1
        assert confirm["intent"] == "confirm"
        assert confirm["scene_set_binding"] == scene_result["binding"]
        assert confirm["sceneResultRef"]["sha256"] == scene_set.scene_result_digest(
            scene_result
        )
        assert confirm["sceneInspections"][0]["sceneId"] == "scene-main"
        assert confirm["ddSelection"] is None

        entry = entry_data
        assert entry["schema_version"] == 2
        assert entry["scene_set"]["setDigest"] == scene_result["binding"]["setDigest"]
        assert entry["scene_set"]["result"]["decisionId"] == result["decision_id"]
        assert (
            entry["scene_set"]["submission"]["activationReceipts"][0]["requestId"]
            == "activation-1"
        )
        assert (
            entry["scene_set"]["submission"]["scenes"][0]["lastBinding"][
                "activationId"
            ]
            == scene_result["scenes"][0]["data"]["lastBinding"]["activationId"]
        )
        assert entry["scene_set"]["submission"]["scenes"][0]["replayReceipts"] == []
        assert snapshot_present

        # Closing the service: the reader reconstructs the same result from log only.
        reread = reread_data
        assert reread["recordedResult"] == scene_result
        assert reread["readValidity"]["currentValidity"] == "current"
        assert reread["handoff"] == scene_result["handoff"]
        loaded_confirm = loaded_confirm_data
        assert loaded_confirm is not None
        assert loaded_confirm["decision_id"] == result["decision_id"]
        assert occurred is True

    def test_confirm_reader_rejects_a_log_summary_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_scene(preview_dir)
            log_path = preview_dir / "log.md"
            log = log_path.read_text(encoding="utf-8")
            result = transaction.read_scene_set_result(preview_dir, 1)
            tampered = json.loads(json.dumps(result["recordedResult"]))
            tampered["globalFeedback"] = "tampered after confirm"
            block_start = log.index("```scene_set_result")
            block_end = log.index("```", block_start + 3) + 3
            log_path.write_text(
                log[:block_start]
                + "```scene_set_result\n"
                + scene_set.canonical_json(tampered)
                + "\n```"
                + log[block_end:],
                encoding="utf-8",
            )
            with pytest.raises(transaction.ConfirmRecordError):
                transaction.load_scene_set_confirm(preview_dir, 1)


class TestSceneSetRetry:
    """A02/A16: same-binding retry repairs projections without a second decision."""

    def test_retry_repairs_missing_confirm_and_log_without_collecting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            calls: list[int] = []
            first = run_scene(preview_dir, collect=scene_collector(calls=calls))
            (preview_dir / "confirm-round-1.json").unlink()
            (preview_dir / "log.md").write_text("corrupt projection", encoding="utf-8")

            def forbidden(*args: object, **kwargs: object) -> dict:
                raise AssertionError("same-binding retry must not collect again")

            calls.clear()
            repaired = run_scene(preview_dir, collect=forbidden)
            log = (preview_dir / "log.md").read_text(encoding="utf-8")
            ledger_lines = ledger.ledger_path(preview_dir).read_text(
                encoding="utf-8"
            ).splitlines()
            confirm_present = (preview_dir / "confirm-round-1.json").is_file()
        assert calls == []
        assert repaired["decision_id"] == first["decision_id"]
        assert repaired["scene_set_result"] == first["scene_set_result"]
        assert confirm_present
        assert "corrupt projection" not in log
        assert log.count("- decision_id: ") == 1
        assert len(ledger_lines) == 1

    def test_projection_failures_at_each_boundary_repair_from_entry(self) -> None:
        for failed_name in ("confirm-round-1.json", "log.md"):
            with tempfile.TemporaryDirectory() as tmp:
                preview_dir = Path(tmp)
                calls: list[int] = []
                real_write = transaction.atomic_write
                failed = False

                def flaky_write(path: Path, content: str) -> None:
                    nonlocal failed
                    if path.name == failed_name and not failed:
                        failed = True
                        raise OSError(f"injected {failed_name} failure")
                    real_write(path, content)

                from unittest import mock

                with mock.patch.object(transaction, "atomic_write", side_effect=flaky_write):
                    with pytest.raises(transaction.PreviewTransactionError) as caught:
                        run_scene(preview_dir, collect=scene_collector(calls=calls))
                assert caught.value.details["retryable"] is True
                assert Path(caught.value.details["artifact"]).name == failed_name

                result = run_scene(preview_dir, collect=scene_collector(calls=calls))
                assert len(calls) == 1
                assert result["confirmed"] is True
                assert (preview_dir / "confirm-round-1.json").is_file()
                assert transaction.read_scene_set_result(preview_dir, 1)[
                    "recordedResult"
                ] == result["scene_set_result"]

    def test_decision_write_failure_leaves_no_authority(self) -> None:
        # A17/A16: a new-format failure must not fall back to legacy records.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            real_write = transaction.atomic_write

            def fail_entry(path: Path, content: str) -> None:
                if path.name == "decision-round-1.json":
                    raise OSError("injected decision failure")
                real_write(path, content)

            from unittest import mock

            with mock.patch.object(transaction, "atomic_write", side_effect=fail_entry):
                with pytest.raises(transaction.PreviewTransactionError):
                    run_scene(preview_dir)
            assert not (preview_dir / "decision-round-1.json").exists()
            assert not (preview_dir / "confirm-round-1.json").exists()
            assert not (preview_dir / "log.md").exists()


class TestSceneSetNonConfirm:
    """A14/A16: skip/revise/abort write only the log canonical block."""

    @pytest.mark.parametrize(
        ("intent", "expected_skipped", "expected_aborted", "expected_choice"),
        [
            ("skip", True, False, "跳过"),
            ("revise", False, False, "需要修改"),
            ("abort", False, True, []),
        ],
    )
    def test_non_confirm_has_no_confirm_file_and_log_reader_returns_semantics(
        self, intent: str, expected_skipped: bool, expected_aborted: bool,
        expected_choice: str,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_scene(
                preview_dir,
                collect=scene_collector(
                    intent,
                    feedback="需要再调整" if intent == "revise" else "",
                    errors=(
                        [{"code": "bridge-timeout", "sceneId": "scene-main",
                          "requestId": "r-1", "reason": "激活超时", "retryable": True}]
                        if intent == "revise" else []
                    ),
                ),
            )
            assert not (preview_dir / "confirm-round-1.json").exists()
            assert result["confirm_record_path"] == ""
            assert result["confirmed"] is False
            assert result["skipped"] is expected_skipped
            assert result["aborted"] is expected_aborted
            assert result["selected_options"] == (
                expected_choice if isinstance(expected_choice, list)
                else [expected_choice]
            )
            assert result["scene_set_result"]["intent"] == intent

            # Service closed: read only the log canonical block.
            reread = transaction.read_scene_set_result(preview_dir, 1)
            assert reread["recordedResult"] == result["scene_set_result"]
            assert reread["intent"] == intent
            assert reread["globalFeedback"] == (
                "需要再调整" if intent == "revise" else ""
            )
            if intent == "revise":
                assert reread["errors"][0]["code"] == "bridge-timeout"
            for scene in reread["scenes"]:
                if intent in {"skip", "abort"}:
                    assert all(
                        item["status"] == "historical-only"
                        for item in scene["evidenceStatus"]
                    )
                else:
                    assert all(
                        item["status"] in {"eligible", "historical-only"}
                        for item in scene["evidenceStatus"]
                    )
            expected_handoff = (
                {"pending-review"} if intent == "revise" else {"empty", "blocked"}
            )
            assert reread["handoff"]["status"] in expected_handoff

            # Same-binding recovery keeps the same decision and never creates a confirm.
            first_decision = result["decision_id"]
            recovered = run_scene(
                preview_dir,
                collect=scene_collector(intent, feedback="ignored recovery"),
            )
            assert recovered["decision_id"] == first_decision
            assert recovered["scene_set_result"] == reread["recordedResult"]
            assert not (preview_dir / "confirm-round-1.json").exists()
            assert recovered["confirm_record_path"] == ""

    def test_timeout_is_a_system_error_not_human_abort(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_scene(
                preview_dir,
                collect=scene_collector(
                    "abort", timeout=True, feedback="", inspect=False
                ),
            )
            assert result["confirmed"] is False
            assert result["aborted"] is True
            assert result["timeout"] is True
            assert result["scene_set_result"]["errors"][0]["code"] == "timeout"
            assert not (preview_dir / "confirm-round-1.json").exists()
            reread = transaction.read_scene_set_result(preview_dir, 1)
            assert reread["intent"] == "abort"
            assert reread["errors"][0]["code"] == "timeout"
            # It is not a user confirmation and must not fabricate a human token.
            assert reread["scenes"][0]["inspectionStatus"] != "checked"

    def test_missing_log_fails_closed_until_transaction_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_scene(preview_dir, collect=scene_collector("revise"))
            (preview_dir / "log.md").unlink()
            with pytest.raises(scene_set.SceneSetReadError) as caught:
                transaction.read_scene_set_result(preview_dir, 1)
            assert "log" in str(caught.value).lower()

            recovered = run_scene(preview_dir)
            assert recovered["decision_id"] == result["decision_id"]
            assert transaction.read_scene_set_result(preview_dir, 1)[
                "recordedResult"
            ] == result["scene_set_result"]
            assert not (preview_dir / "confirm-round-1.json").exists()


class TestSceneSetVersionFreeze:
    """A17: mixed old version artifacts and a scene round keep the frozen boundary."""

    def test_state_at_and_timeline_reject_scene_round_with_existing_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            legacy_proto = preview_dir / "round-1.html"
            legacy_proto.write_text(PROTOTYPE, encoding="utf-8")

            def legacy_collect(*args: object, **kwargs: object) -> dict[str, Any]:
                return {
                    "choice": "确认通过",
                    "feedback": "legacy ok",
                    "anchors": [],
                    "aborted": False,
                }

            transaction.run_preview_transaction(
                path_arg=str(legacy_proto),
                html=None,
                summary="legacy",
                round_n=1,
                report_ref="report.md",
                options=["确认通过", "需要修改"],
                collect=legacy_collect,
            )
            versions.create_named_version(
                preview_dir, round_n=1, name="baseline", kind="custom"
            )
            old_state = versions.state_at(preview_dir, 1)
            old_timeline = versions.timeline(preview_dir)

            run_scene(preview_dir, round_n=2, summary="scene")

            assert versions.state_at(preview_dir, 1) == old_state
            for callable_ in (lambda: versions.state_at(preview_dir, 2),
                              lambda: versions.timeline(preview_dir)):
                with pytest.raises(TransactionConflict) as caught:
                    callable_()
                details = caught.value.details
                assert details["error"] == "preview_transaction"
                assert details["retryable"] is False
                assert details["round"] == 2
                assert details["artifact"].endswith("decision-round-2.json")

            log = (preview_dir / "log.md").read_text(encoding="utf-8")
            assert "scene_set_result" in log
            assert "## versions" in log
            assert "baseline" in log
            assert versions.VERSION_SCHEMA_VERSION == 1

            # list_versions still sees only the old version artifact.
            assert [v["name"] for v in versions.list_versions(preview_dir)] == [
                "baseline"
            ]
            # Only old artifacts keep the original timeline events.
            assert any(event["event_type"] == "version" for event in old_timeline)
            assert any(event["event_type"] == "decision" for event in old_timeline)


class TestSceneSetInputBoundary:
    def test_empty_scenes_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with pytest.raises(scene_set.SceneSetError):
                run_scene(Path(tmp), scene_input=scene_set_input(scenes=[]))
            assert not (Path(tmp) / "scene-set-round-1.json").exists()

    def test_multiple_scenes_are_accepted_in_t173(self) -> None:
        base = dict(
            scene_set_input()["scenes"][0],
            activation={
                "kind": "bridge",
                "key": "one",
                "checks": [{"selector": "#title", "kind": "visible"}],
            },
        )
        second = dict(
            base,
            id="scene-second",
            label="第二场景",
            activation={
                "kind": "bridge",
                "key": "two",
                "checks": [{"selector": "#cta", "kind": "visible"}],
            },
        )
        normalized = scene_set.normalize_scene_set(
            scene_set_input(scenes=[base, second])
        )
        assert [scene["id"] for scene in normalized["scenes"]] == [
            "scene-main", "scene-second",
        ]

    def test_empty_feedback_anchors_and_edits_keep_empty_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_scene(
                preview_dir,
                collect=scene_collector("revise", feedback="", anchors=[]),
            )
            scene = result["scene_set_result"]["scenes"][0]
            assert result["feedback"] == ""
            assert result["anchors"] == []
            assert scene["data"]["anchors"] == []
            assert scene["data"]["visualBatches"] == []
            assert scene["data"]["feedback"] == []
            assert result["scene_set_result"]["handoff"]["items"] == []

    def test_scene_set_input_counts_as_preview_occurred(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_scene(preview_dir)
            (preview_dir / "decision-round-1.json").unlink()
            (preview_dir / "confirm-round-1.json").unlink()
            (preview_dir / "log.md").unlink()
            snapshot = inspect_preview(preview_dir)
            assert snapshot.occurred is True
            assert snapshot.current_round == 1

    def test_corrupt_new_format_does_not_fall_back_to_legacy_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            legacy_proto = preview_dir / "round-1.html"
            legacy_proto.write_text(PROTOTYPE, encoding="utf-8")

            def legacy_collect(*args: object, **kwargs: object) -> dict[str, Any]:
                return {
                    "choice": "确认通过", "feedback": "legacy ok",
                    "anchors": [], "aborted": False,
                }

            transaction.run_preview_transaction(
                path_arg=str(legacy_proto), html=None, summary="legacy",
                round_n=1, report_ref="report.md",
                options=["确认通过", "需要修改"], collect=legacy_collect,
            )
            # A new round exists as a corrupt v2 decision plus its snapshot.
            run_scene(preview_dir, round_n=2)
            decision = preview_dir / "decision-round-2.json"
            decision.write_text("{broken", encoding="utf-8")
            snapshot = inspect_preview(preview_dir)
            assert snapshot.current_round == 2
            # The original defence was "a corrupt v2 decision must not fall
            # back to the legacy v1 confirm". Since F49 the decision entry is
            # recovery-only (spec 260/261), so the scene-set confirm is still
            # read from snapshot+log — but it must stay the scene-set record,
            # never the legacy shape, and must be owner-validated.
            assert snapshot.canonical_current_confirm is not None
            assert (
                snapshot.canonical_current_confirm.data["scene_set_schema_version"]
                == 1
            )
            assert snapshot.scene_set_current["recordedValidity"] == "valid"
            assert snapshot.scene_set_current["recordedConfirmed"] is True


class TestSceneSetConcurrency:
    def test_second_same_round_call_fails_before_collecting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            entered = threading.Event()
            release = threading.Event()
            errors: list[BaseException] = []

            def blocking_collect(*args: object, **kwargs: object) -> dict[str, Any]:
                entered.set()
                release.wait(3)
                return scene_collector()(*args, **kwargs)

            def first() -> None:
                try:
                    run_scene(preview_dir, collect=blocking_collect)
                except BaseException as exc:  # noqa: BLE001
                    errors.append(exc)

            thread = threading.Thread(target=first)
            thread.start()
            assert entered.wait(2)
            second_calls: list[int] = []
            with pytest.raises(transaction.PreviewTransactionError) as caught:
                run_scene(preview_dir, collect=scene_collector(calls=second_calls))
            assert caught.value.details["retryable"] is True
            assert second_calls == []
            release.set()
            thread.join(3)
            assert errors == []
            assert len(ledger.ledger_path(preview_dir).read_text(encoding="utf-8").splitlines()) == 1


class TestSceneSetG5:
    """A14: G5 reads the scene-set confirm/log chain, never an older round."""

    def test_confirmed_scene_round_satisfies_g5(self) -> None:
        from design_playbook.scripts.g5_preview import check_preview

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            (preview_dir / "report.md").write_text("# Report\n", encoding="utf-8")
            run_scene(preview_dir)
            assert check_preview(preview_dir, preview_dir / "report.md") == []

    def test_non_confirm_scene_round_never_satisfies_g5(self) -> None:
        from design_playbook.scripts.g5_preview import check_preview

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_scene(preview_dir, collect=scene_collector("revise"))
            findings = check_preview(preview_dir, None)
            assert findings
            assert not (preview_dir / "confirm-round-1.json").exists()

    def test_scene_round_cannot_borrow_an_older_legacy_confirm(self) -> None:
        from design_playbook.scripts.g5_preview import check_preview

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            legacy_proto = preview_dir / "round-1.html"
            legacy_proto.write_text(PROTOTYPE, encoding="utf-8")

            def legacy_collect(*args: object, **kwargs: object) -> dict[str, Any]:
                return {
                    "choice": "确认通过", "feedback": "legacy ok",
                    "anchors": [], "aborted": False,
                }

            transaction.run_preview_transaction(
                path_arg=str(legacy_proto), html=None, summary="legacy",
                round_n=1, report_ref="report.md",
                options=["确认通过", "需要修改"], collect=legacy_collect,
            )
            run_scene(preview_dir, round_n=2, collect=scene_collector("revise"))
            findings = check_preview(preview_dir, None)
            assert findings
            assert any("round 2" in finding.message for finding in findings)


class TestSceneSetConfirmIntegrityFailClosed:
    """F-SEC-01: a confirm the authoritative reader rejects cannot pass G5.

    The authoritative contract is ``transaction.load_scene_set_confirm``: the
    scene-set decision entry must exist, the confirm record must equal the
    owner-recomputed record field for field, and its ``sceneResultRef`` must
    match the canonical log block digest. Anything less is invalid, even when
    the raw confirm JSON still carries ``confirmed=true``/``floor_pass=true``.
    """

    def _assert_fail_closed(self, preview_dir: Path) -> None:
        from design_playbook.scripts.g5_preview import check_preview

        snapshot = inspect_preview(preview_dir)
        scene = snapshot.scene_set_current
        assert scene is not None
        assert scene["recordedValidity"] == "invalid"
        assert scene["recordedConfirmed"] is False
        findings = check_preview(preview_dir, None)
        assert findings, "G5 must not pass a confirmation integrity rejects"
        with pytest.raises(transaction.ConfirmRecordError):
            transaction.load_scene_set_confirm(preview_dir, 1)

    def test_valid_confirm_still_passes_g5_and_projects_confirmed(self) -> None:
        from design_playbook.scripts.g5_preview import check_preview

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            (preview_dir / "report.md").write_text("# Report\n", encoding="utf-8")
            run_scene(preview_dir)
            scene = inspect_preview(preview_dir).scene_set_current
            assert scene is not None
            assert scene["recordedValidity"] == "valid"
            assert scene["recordedConfirmed"] is True
            assert check_preview(preview_dir, preview_dir / "report.md") == []

    def test_missing_scene_result_ref_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_scene(preview_dir)
            confirm_path = preview_dir / "confirm-round-1.json"
            record = _read_json(confirm_path)
            del record["sceneResultRef"]
            confirm_path.write_text(json.dumps(record, ensure_ascii=False),
                                    encoding="utf-8")
            self._assert_fail_closed(preview_dir)

    def test_tampered_log_canonical_block_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_scene(preview_dir)
            log_path = preview_dir / "log.md"
            log = log_path.read_text(encoding="utf-8")
            result = transaction.read_scene_set_result(preview_dir, 1)
            tampered = json.loads(json.dumps(result["recordedResult"]))
            tampered["globalFeedback"] = "tampered canonical block"
            block_start = log.index("```scene_set_result")
            block_end = log.index("```", block_start + 3) + 3
            log_path.write_text(
                log[:block_start]
                + "```scene_set_result\n"
                + scene_set.canonical_json(tampered)
                + "\n```"
                + log[block_end:],
                encoding="utf-8",
            )
            self._assert_fail_closed(preview_dir)


class TestSceneSetServerBoundary:
    def _server(self):
        import importlib.util

        server_path = _PKG_ROOT / "mcp" / "preview" / "server.py"
        spec = importlib.util.spec_from_file_location("dpb_scene_server", server_path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_collection_rejects_both_path_and_html_before_running(self) -> None:
        server = self._server()
        with pytest.raises(ValueError, match="exactly one"):
            server._validate_scene_set_args({
                "scene_set": scene_set_input(),
                "path": "prototype.html",
                "html": "<html></html>",
            })

    def test_collection_rejects_empty_scenes_before_running(self) -> None:
        server = self._server()
        with pytest.raises(scene_set.SceneSetError):
            server._validate_scene_set_args({
                "scene_set": scene_set_input(scenes=[]),
                "html": "<html></html>",
            })

    def test_collection_rejects_direction_labels_in_options(self) -> None:
        server = self._server()
        with pytest.raises(ValueError, match="final-disposition"):
            server._validate_scene_set_args({
                "scene_set": scene_set_input(),
                "html": "<html></html>",
                "options": ["方向一", "确认通过"],
            })


class TestSceneSetLifecycleEdges:
    def test_system_close_without_submission_writes_no_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)

            def no_submission(*args: object, **kwargs: object) -> dict:
                return {"scene_set_submission": None, "prototype_html_hash": ""}

            with pytest.raises(scene_set.SceneSetError):
                run_scene(preview_dir, collect=no_submission)
            assert not (preview_dir / "decision-round-1.json").exists()
            assert not (preview_dir / "confirm-round-1.json").exists()
            assert not (preview_dir / "log.md").exists()

    def test_ledger_failure_recovers_without_duplicate_decision(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            real_append = ledger.append_record
            failed = False

            def flaky_append(*args: object, **kwargs: object) -> None:
                nonlocal failed
                if not failed:
                    failed = True
                    raise OSError("injected ledger failure")
                real_append(*args, **kwargs)

            with mock.patch.object(ledger, "append_record", side_effect=flaky_append):
                with pytest.raises(transaction.PreviewTransactionError) as caught:
                    run_scene(preview_dir)
            assert caught.value.details["retryable"] is True
            result = run_scene(preview_dir)
            assert result["confirmed"] is True
            lines = ledger.ledger_path(preview_dir).read_text(
                encoding="utf-8"
            ).splitlines()
            assert len(lines) == 1
            assert len(list(preview_dir.glob("decision-round-1.json"))) == 1


class TestSceneSetSliceBoundariesLiftedByT173:
    def test_confirm_without_checked_scene_is_refused_without_a_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_scene(
                    preview_dir,
                    collect=scene_collector("confirm", inspect=False),
                )
            assert caught.value.details["code"] == "coverage_incomplete"
            assert not (preview_dir / "decision-round-1.json").exists()
            assert not (preview_dir / "confirm-round-1.json").exists()

    def test_declared_extra_source_is_accepted(self) -> None:
        normalized = scene_set.normalize_scene_set(
            scene_set_input(
                sources=[{"id": "extra", "html": "<html></html>"}]
            )
        )
        assert normalized["sources"][0]["id"] == "extra"

    def test_bridge_activation_is_accepted(self) -> None:
        scene = dict(
            scene_set_input()["scenes"][0],
            activation={
                "kind": "bridge",
                "key": "dashboard",
                "checks": [{"selector": "#title", "kind": "visible"}],
            },
        )
        normalized = scene_set.normalize_scene_set(
            scene_set_input(scenes=[scene])
        )
        assert normalized["scenes"][0]["activation"]["kind"] == "bridge"
