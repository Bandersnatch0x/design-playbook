#!/usr/bin/env python3
"""T-175 fix round 2 counterexamples: F4-F12.

Each test is the minimal observable counterexample for one remaining finding,
mapped to the spec acceptance item it proves:

- F4 (A02/A13/A14/A16/R06/R07/R08): G5 consumes read-time validity, a deleted
  snapshot cannot degrade to a legacy confirm, a same-binding retry repairs a
  missing snapshot, a failed collector leaves no snapshot, and a forged
  coverage=false confirm is rejected on the read side.
- F5 (A07/A09/R04/R05): an anchor handoff item carries the anchor's own
  binding, and a revisit without a restored replay receipt cannot keep old
  anchor/inspection credit.
- F6 (A13/A14/R06): an extra inline html source is current, known stale wins
  over unknown, and a stale Console projection keeps the recorded context.
- F7 (A10/A15/A18/R02/R09): the legacy single-scene HTTP shape cannot drive a
  bridge scene, and a wrong token never triggers local source reads while a
  live-route precheck runs before the token is consumed.
- F8 (A05/A11/A14/R03/R11): an unvisited scene carries reviewRevision 0.
- F9 (A06/A11/R05): live per-scene feedback counts toward the floor.
- F10 (A06/A23/R12): G10 reads the effective scene-set confirm and never lets
  a non-DD confirm stand in for a DD direction confirmation.
- F11 (A04/A15/A16/R07): damaged snapshot/entry shapes are typed invalid, a
  non-UTF-8 source is rejected before the window opens, and the confirm
  preconditions have one owner.
- F12 (A23/A24/R12): the preview-ops example normalizes, public docs carry no
  private ticket ids, dead i18n keys are gone, and the scene debug hook is
  opt-in.
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
for _path in (_PKG_ROOT, _PKG_ROOT / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from design_playbook.mcp.preview import review_session, scene_set, transaction  # noqa: E402
from design_playbook.mcp.preview.integrity import inspect_preview  # noqa: E402
from tests.preview.test_browser_control import (  # noqa: E402
    _FakeBrowserAdapter,
    _extract_token,
    _get_page,
    _post_form,
)
from tests.preview.test_scene_set_edits import (  # noqa: E402
    edit_collector,
    run_edit,
)
from tests.preview.test_scene_set_multi import (  # noqa: E402
    PROTOTYPE,
    SCENES,
    _activation_id,
    _observation,
    multi_collector,
    multi_input,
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


def _scene_set_g5(preview_dir: Path):
    from design_playbook.scripts.g5_preview import check_preview

    report = preview_dir / "report.md"
    if not report.is_file():
        report.write_text("# Report\n", encoding="utf-8")
    return check_preview(preview_dir, report)


def _replace_canonical_block(preview_dir: Path, result: dict[str, Any]) -> None:
    log_path = preview_dir / "log.md"
    text = log_path.read_text(encoding="utf-8")
    fence = "```scene_set_result\n"
    start = text.index("```scene_set_result")
    body_start = start + len(fence)
    end = text.index("```", body_start)
    log_path.write_text(
        text[:start]
        + fence
        + scene_set.canonical_json(result)
        + "\n```"
        + text[end + 3:],
        encoding="utf-8",
    )


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


class TestG5AndRecoveryF4:
    """F4: read-time validity, recovery and the coverage invariant."""

    def test_g5_fails_when_an_extra_declared_source_drifts(self) -> None:
        # A13/A14/R06/P-06b: an extra declared source is a business source; a
        # known drift must fail G5, not only the Console projection.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            extra = preview_dir / "extra.html"
            extra.write_text(PROTOTYPE, encoding="utf-8")
            scenes = [dict(scene) for scene in SCENES]
            scenes[2] = dict(scenes[2], sourceId="extra")
            scene_input = multi_input(
                sources=[{"id": "extra", "path": str(extra)}],
                scenes=scenes,
            )
            run_multi(preview_dir, scene_input=scene_input)
            assert inspect_preview(preview_dir).scene_set_current[
                "currentValidity"
            ] == "current"
            assert _scene_set_g5(preview_dir) == []
            # The declared source is frozen into preview/ (F22); the frozen
            # copy is the recorded source, so drift is proven there. Changing
            # the caller's original no longer changes the durable record.
            recorded = _read_json(preview_dir / "scene-set-round-1.json")
            location = next(
                item["location"] for item in recorded["sources"]
                if item["sourceId"] == "extra"
            )
            (preview_dir / location).write_text(
                "<!doctype html><html><body>changed after confirm</body></html>",
                encoding="utf-8",
            )
            assert inspect_preview(preview_dir).scene_set_current[
                "currentValidity"
            ] == "stale"
            findings = _scene_set_g5(preview_dir)
            assert findings, "G5 must fail when a declared source drifted"

    def test_g5_passes_a_recorded_live_route_offline(self) -> None:
        # S-06 (spec 267/318): the closed-service gate validates the fixed
        # artifacts and opens no network request. A live route therefore reads
        # as unknown, not stale, and the recorded round still passes G5; a
        # known drift of a local source still fails (test above). Re-reviewing
        # the live host must start a new round that observes it on the write
        # side (test_scene_set_multi: route drift between binding and submit).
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
        route = f"http://127.0.0.1:{server.server_port}/"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                preview_dir = Path(tmp)
                live_source = preview_dir / "live.html"
                live_source.write_text(PROTOTYPE, encoding="utf-8")
                scene = dict(SCENES[0], sourceId="live", activation={
                    "kind": "bridge",
                    "key": "loading",
                    "checks": [{"selector": "#live", "kind": "text",
                                "equals": "loading"}],
                })
                scene_input = multi_input(
                    directions=[], scenes=[scene],
                    initialSceneId="scene-common", ddBinding=None,
                    sources=[{
                        "id": "live", "path": str(live_source),
                        "liveRouteUrl": route,
                    }],
                )
                result = run_multi(
                    preview_dir, scene_input=scene_input,
                    collect=TestG5AndRecoveryF4._live_collector(),
                )
                assert result["confirmed"] is True
                state["body"] = (
                    "<html><body><h1 id='live'>success</h1></body></html>"
                )
                current = inspect_preview(preview_dir).scene_set_current
                assert current["currentValidity"] == "unknown"
                assert current["recordedConfirmed"] is True
                assert _scene_set_g5(preview_dir) == []
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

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

    def test_deleted_snapshot_never_degrades_to_a_legacy_confirm(self) -> None:
        # R08/A14/P-08: a v2 decision without its snapshot is not a v1 round.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(preview_dir)
            (preview_dir / "scene-set-round-1.json").unlink()
            snapshot = inspect_preview(preview_dir)
            assert snapshot.scene_set_current is not None, (
                "a scene-set decision entry still identifies a scene-set round"
            )
            assert snapshot.scene_set_current["recordedValidity"] == "invalid"
            assert snapshot.scene_set_current["recordedConfirmed"] is False
            assert snapshot.canonical_current_confirm is None
            assert _scene_set_g5(preview_dir)
            with pytest.raises(transaction.ConfirmRecordError):
                transaction.load_scene_set_confirm(preview_dir, 1)

    def test_same_binding_retry_restores_a_missing_snapshot(self) -> None:
        # R07/A02/P-19: the snapshot is a derived projection the transaction
        # repairs on a same-binding retry.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            first = run_multi(preview_dir)
            (preview_dir / "scene-set-round-1.json").unlink()
            retry = run_multi(preview_dir)
            assert retry["decision_id"] == first["decision_id"]
            assert (preview_dir / "scene-set-round-1.json").is_file()
            reread = transaction.read_scene_set_result(preview_dir, 1)
            assert reread["recordedResult"]["decisionId"] == first["decision_id"]

    def test_a_failed_collector_leaves_no_snapshot_or_decision(self) -> None:
        # A16/R07/S-06: a failed attempt is not a durable semantic artifact,
        # and the same round stays usable for a legacy confirm.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            called: list[bool] = []

            def boom(*args: object, **kwargs: object) -> dict[str, Any]:
                called.append(True)
                raise RuntimeError("collector adapter failed")

            with pytest.raises(RuntimeError):
                run_multi(preview_dir, collect=boom)
            assert called == [True]
            assert not (preview_dir / "scene-set-round-1.json").exists()
            assert not (preview_dir / "decision-round-1.json").exists()

            prototype = preview_dir / "round-1.html"
            prototype.write_text(PROTOTYPE, encoding="utf-8")
            transaction.run_preview_transaction(
                path_arg=str(prototype), html=None, summary="legacy",
                round_n=1, report_ref="report.md",
                options=["确认通过", "需要修改"],
                collect=lambda *args, **kwargs: {
                    "choice": "确认通过", "feedback": "legacy ok",
                    "anchors": [], "aborted": False,
                },
            )
            assert _scene_set_g5(preview_dir) == []

    def test_forged_confirm_with_false_coverage_is_rejected_read_side(self) -> None:
        # A14/A16/S-04: coverage is derived, so a consistent forgery that
        # claims pass=false on a checked confirm is still invalid.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(preview_dir)
            entry_path = preview_dir / "decision-round-1.json"
            entry = _read_json(entry_path)
            result = entry["scene_set"]["result"]
            result["coverage"] = {
                "pass": False,
                "missingSceneIds": ["scene-common"],
                "reasons": [],
            }
            _write_json(entry_path, entry)
            _replace_canonical_block(preview_dir, result)
            confirm_path = preview_dir / "confirm-round-1.json"
            record = _read_json(confirm_path)
            record["coverage_pass"] = False
            record["sceneResultRef"] = scene_set.scene_result_ref(result)
            _write_json(confirm_path, record)

            with pytest.raises(scene_set.SceneSetReadError):
                transaction.read_scene_set_result(preview_dir, 1)
            current = inspect_preview(preview_dir).scene_set_current
            assert current["recordedValidity"] == "invalid"
            assert current["recordedConfirmed"] is False
            assert _scene_set_g5(preview_dir)


class TestRevisitAndBindingF5:
    """F5: original anchor binding and replay-gated revisit credit."""

    def test_anchor_handoff_item_keeps_the_anchor_activation_binding(self) -> None:
        # A07/A09/P-04: the item identity is the anchor's own capture binding,
        # not the scene's latest activation.
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    intent="revise",
                    selected_direction="direction-b",
                    checked=set(),
                    extra_activations={"scene-b-1": 2},
                    anchors={"scene-b-1": [
                        {"selector": "#submit", "comment": "旧 activation 的批注"},
                    ]},
                ),
            )
            item = next(
                item for item in result["scene_set_result"]["handoff"]["items"]
                if item["kind"] == "anchor"
                and item["binding"]["sceneId"] == "scene-b-1"
            )
            anchor = _scene(result, "scene-b-1")["data"]["anchors"][0]
            assert item["binding"] == anchor["binding"]
            assert item["binding"]["activationId"] == _activation_id(
                "scene-b-1", 1
            )
            assert item["stateReceiptId"] == anchor["stateReceiptId"]

    def test_revisit_without_replay_keeps_old_anchor_context_only(self) -> None:
        # A09/A11/P-05: old evidence is only current-intent after the new
        # activation restored it in a clean frame.
        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=multi_collector(
                    intent="revise",
                    selected_direction="direction-b",
                    checked={"scene-common", "scene-b-1", "scene-b-2"},
                    extra_activations={"scene-b-1": 2},
                    anchors={"scene-b-1": [
                        {"selector": "#submit", "comment": "未重放的旧批注"},
                    ]},
                ),
            )
            item = next(
                item for item in result["scene_set_result"]["handoff"]["items"]
                if item["kind"] == "anchor"
                and item["binding"]["sceneId"] == "scene-b-1"
            )
            assert item["disposition"] == "context-only"
            assert item["reason"] == "replay-required"
            assert _scene(result, "scene-b-1")["inspectionStatus"] != "checked"
            assert result["scene_set_result"]["handoff"]["status"] == "blocked"

    def test_revisit_with_a_restored_replay_keeps_old_anchor_credit(self) -> None:
        # A09/A11/P-05: a successful replay receipt on the latest activation
        # is what makes the old anchor usable again.
        def add_replay(submission: dict[str, Any]) -> None:
            scene_entry = next(
                scene for scene in submission["scenes"]
                if scene["sceneId"] == "scene-b-1"
            )
            binding = scene_entry["lastBinding"]
            assert binding is not None
            request_id = "replay-scene-b-1-2"
            submission["stateReceipts"].append({
                "binding": dict(binding),
                "requestId": request_id,
                "stateEpoch": 1,
                "purpose": "replay",
                "status": "valid",
                "observations": [_observation(0)],
            })
            scene_entry["replayReceipts"].append({
                "binding": dict(binding),
                "requestId": request_id,
                "originalWrapperHashes": [],
                "restoredReviewRevision": scene_entry["reviewRevision"],
                "stateReceiptId": request_id,
                "status": "restored",
            })

        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=_mutate(
                    multi_collector(
                        intent="revise",
                        selected_direction="direction-b",
                        checked={"scene-common", "scene-b-1", "scene-b-2"},
                        extra_activations={"scene-b-1": 2},
                        anchors={"scene-b-1": [
                            {"selector": "#submit", "comment": "已重放的批注"},
                        ]},
                    ),
                    add_replay,
                ),
            )
            item = next(
                item for item in result["scene_set_result"]["handoff"]["items"]
                if item["kind"] == "anchor"
                and item["binding"]["sceneId"] == "scene-b-1"
            )
            assert item["disposition"] == "current-intent"
            assert _scene(result, "scene-b-1")["inspectionStatus"] == "checked"


class TestConsoleProjectionF6:
    """F6: Console read-only projection of an extra inline source and stale."""

    def _inline_input(self) -> dict[str, Any]:
        inline = "<!doctype html><html><body><h1 id='title'>内联</h1></body></html>"
        scenes = [dict(scene) for scene in SCENES]
        scenes[2] = dict(scenes[2], sourceId="inline", activation={
            "kind": "document",
        })
        return multi_input(
            sources=[{"id": "inline", "html": inline}],
            scenes=scenes,
        )

    def test_extra_inline_html_source_projects_current(self) -> None:
        # A13/A14/S-08/P-10: inline bytes cannot drift; they are not stale.
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(preview_dir, scene_input=self._inline_input())
            scene = inspect_preview(preview_dir).scene_set_current
            assert scene["currentValidity"] == "current"
            assert scene["recordedValidity"] == "valid"

    def test_stale_projection_keeps_the_recorded_context(self) -> None:
        # A14/P-09: stale keeps state=invalid record context, unlike unknown.
        from tests.run_console.test_scene_set_console import (
            SceneSetConsoleProjectionTest,
        )

        case = SceneSetConsoleProjectionTest()
        case.setUp()
        try:
            case._write_scene_preview("confirm")
            (case.run_root / "preview" / "round-1.html").write_text(
                "<html><body>changed after review</body></html>",
                encoding="utf-8",
            )
            assertion = case._preview_assertion()
        finally:
            case.tearDown()
        assert assertion["availability"] == "stale"
        assert assertion["reason"]["code"] == "preview-source-changed"
        result = assertion["result"]
        assert result is not None, "stale keeps the recorded context"
        assert result["state"] == "invalid"
        assert result["round"] == 1
        scene = result["sceneSet"]
        assert scene["setId"] == "set-console"
        assert scene["revision"] == 1
        assert scene["requiredSceneIds"] == ["scene-main"]
        assert scene["sourceVersions"]


class TestHttpBoundaryF7:
    """F7: legacy shape cannot fake a bridge; token order and route precheck."""

    def test_legacy_single_scene_shape_cannot_drive_a_bridge_scene(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prototype = Path(tmp) / "round-1.html"
            prototype.write_text(PROTOTYPE, encoding="utf-8")
            declaration = scene_set.normalize_scene_set(
                {
                    "schemaVersion": 1,
                    "setId": "set-bridge-http",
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
                            "kind": "bridge",
                            "key": "main",
                            "checks": [{
                                "selector": "#title", "kind": "visible",
                            }],
                        },
                    }],
                    "initialSceneId": "scene-main",
                    "ddBinding": None,
                },
            )
            scene = declaration["scenes"][0]
            context = {
                "schemaVersion": 1,
                "setId": declaration["setId"],
                "revision": declaration["revision"],
                "setDigest": "d" * 64,
                "round": 1,
                "declaration": declaration,
                "scene": {
                    "id": scene["id"],
                    "label": scene["label"],
                    "stepId": scene["stepId"],
                    "stateId": scene["stateId"],
                    "sourceId": scene["sourceId"],
                },
                "sourceHash": "a" * 64,
                "routeUrl": "",
                "activationId": "activation-http",
            }
            review = json.dumps({
                "sceneId": scene["id"],
                "lastBinding": {
                    "setId": context["setId"],
                    "revision": context["revision"],
                    "setDigest": context["setDigest"],
                    "round": context["round"],
                    "sceneId": scene["id"],
                    "sourceId": scene["sourceId"],
                    "sourceHash": context["sourceHash"],
                    "routeUrl": "",
                    "activationId": context["activationId"],
                },
                "reviewRevision": 1,
                "inspection": {
                    "activationId": context["activationId"],
                    "stateReceiptId": "state-1",
                    "reviewRevision": 1,
                    "actor": "user",
                    "inspectedAt": "2026-12-06T10:00:00+08:00",
                },
            })
            submission, error = review_session._scene_submission_from_form(
                {
                    "scene_set_review_json": [review],
                    "choice": ["确认通过"],
                    "feedback": ["bridge confirm"],
                    "anchors_json": ["[]"],
                },
                context,
            )
            assert submission == {}
            assert "bridge" in error.lower(), (
                "the legacy shape must name the bridge activation it cannot fake"
            )

    def test_wrong_token_does_not_read_declared_sources(self, monkeypatch) -> None:
        reads: list[str] = []
        real_read_bytes = Path.read_bytes

        def spy_read_bytes(self: Path) -> bytes:
            if self.name == "missing.html":
                reads.append(str(self))
            return real_read_bytes(self)

        monkeypatch.setattr(Path, "read_bytes", spy_read_bytes)

        captured: dict[str, Any] = {}

        def capture_context(ctx: dict[str, Any]) -> None:
            captured.setdefault("ctx", ctx)

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(
                preview_dir,
                collect=multi_collector(before_submit=capture_context),
            )
            prototype = preview_dir / "round-1.html"
            context = dict(captured["ctx"])
            context["sources"] = [
                dict(source, location=str(preview_dir / "missing.html"))
                for source in context["sources"]
            ]
            builder = multi_collector()
            payload = builder(
                prototype, "summary", ["确认通过", "需要修改"], 1,
                criteria=[], scene_set_context=context,
            )["scene_set_submission"]

            wrong_token_reads: list[str] = []

            def client(port: int) -> None:
                page = _get_page(port)
                token = _extract_token(page) or ""
                _post_form(port, {
                    "choice": "确认通过",
                    "feedback": "forged",
                    "anchors_json": "[]",
                    "scene_set_review_json": json.dumps(
                        payload, ensure_ascii=False
                    ),
                    "dpb_token": "wrong-token",
                    "dpb_round": "1",
                })
                wrong_token_reads.extend(reads)
                reads.clear()
                _post_form(port, {
                    "choice": "需要修改",
                    "feedback": "save partial",
                    "anchors_json": "[]",
                    "scene_set_review_json": json.dumps(
                        # F34 checks that the payload's own intent agrees with
                        # the chosen disposition; this POST saves a revise.
                        dict(payload, intent="revise"), ensure_ascii=False
                    ),
                    "dpb_token": token,
                    "dpb_round": "1",
                })

            adapter = _FakeBrowserAdapter(client)
            result = review_session.collect_review(
                prototype, "summary", ["确认通过", "需要修改"], 1, adapter,
                scene_set_context=context,
            )
            assert adapter.client_error is None
            assert wrong_token_reads == [], (
                "a wrong token must not trigger a declared source read"
            )
            assert result["scene_set_submission"] is not None
            assert result["scene_set_submission"]["intent"] == "revise"

    def test_live_route_drift_is_rejected_before_the_token_is_consumed(self) -> None:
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
        route = f"http://127.0.0.1:{server.server_port}/"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                preview_dir = Path(tmp)
                live_source = preview_dir / "live.html"
                live_source.write_text(PROTOTYPE, encoding="utf-8")
                scene = dict(SCENES[0], sourceId="live", activation={
                    "kind": "bridge",
                    "key": "loading",
                    "checks": [{"selector": "#live", "kind": "text",
                                "equals": "loading"}],
                })
                scene_input = multi_input(
                    directions=[], scenes=[scene],
                    initialSceneId="scene-common", ddBinding=None,
                    sources=[{
                        "id": "live", "path": str(live_source),
                        "liveRouteUrl": route,
                    }],
                )
                captured: dict[str, Any] = {}
                builder = TestG5AndRecoveryF4._live_collector(
                    before_submit=lambda ctx: captured.setdefault("ctx", ctx)
                )
                run_multi(
                    preview_dir, scene_input=scene_input, collect=builder,
                )
                state["body"] = (
                    "<html><body><h1 id='live'>success</h1></body></html>"
                )
                payload = builder(
                    preview_dir / "round-1.html", "summary",
                    ["确认通过", "需要修改"], 1,
                    criteria=[], scene_set_context=captured["ctx"],
                )["scene_set_submission"]

                def client(port: int) -> None:
                    page = _get_page(port)
                    token = _extract_token(page) or ""
                    _post_form(port, {
                        "choice": "确认通过",
                        "feedback": "stale live route",
                        "anchors_json": "[]",
                        "scene_set_review_json": json.dumps(
                            payload, ensure_ascii=False
                        ),
                        "dpb_token": token,
                        "dpb_round": "1",
                    })
                    _post_form(port, {
                        "choice": "需要修改",
                        "feedback": "save partial instead",
                        "anchors_json": "[]",
                        "scene_set_review_json": json.dumps(
                            # F34: the payload's own intent must agree with
                            # this POST's chosen disposition.
                            dict(payload, intent="revise"), ensure_ascii=False
                        ),
                        "dpb_token": token,
                        "dpb_round": "1",
                    })

                adapter = _FakeBrowserAdapter(client)
                result = review_session.collect_review(
                    preview_dir / "round-1.html", "summary",
                    ["确认通过", "需要修改"], 1, adapter,
                    scene_set_context=captured["ctx"],
                )
                assert result["scene_set_submission"] is not None
                assert result["scene_set_submission"]["intent"] == "revise", (
                    "the rejected confirm must not consume the one-time token"
                )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


class TestSessionFactsF8:
    """F8: an unvisited scene carries reviewRevision 0."""

    def test_unvisited_scene_with_content_keeps_its_revision(self) -> None:
        # A05/A14: only the empty unvisited record is pinned to revision 0.
        def bump_unvisited(submission: dict[str, Any]) -> None:
            for scene in submission["scenes"]:
                if scene["sceneId"] == "scene-b-1":
                    scene["feedback"].append({
                        "feedbackId": "fb-context-1",
                        "binding": None,
                        "stateReceiptId": None,
                        "text": "未访问但保留了说明",
                        "supersedesFeedbackId": None,
                    })
                    scene["reviewRevision"] = 1

        with tempfile.TemporaryDirectory() as tmp:
            result = run_edit(
                Path(tmp),
                collect=_mutate(
                    edit_collector(
                        intent="revise",
                        selected_direction="direction-b",
                        checked=set(),
                        visited={"scene-common"},
                        submit_scene=None,
                        feedback="修改",
                    ),
                    bump_unvisited,
                ),
            )
            assert _scene(result, "scene-b-1")["reviewRevision"] == 1

    def test_empty_unvisited_scene_must_report_review_revision_zero(self) -> None:
        # A05/A14/P-13: the empty record spec is lastBinding=null and revision
        # 0; a shell that says 1 is rejected, never silently accepted.
        def bump_unvisited(submission: dict[str, Any]) -> None:
            for scene in submission["scenes"]:
                if scene["sceneId"] == "scene-b-1":
                    scene["reviewRevision"] = 1

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            with pytest.raises(scene_set.SceneSetError) as caught:
                run_edit(
                    preview_dir,
                    collect=_mutate(
                        edit_collector(
                            intent="revise",
                            selected_direction="direction-b",
                            checked=set(),
                            visited={"scene-common"},
                            submit_scene=None,
                            feedback="修改",
                        ),
                        bump_unvisited,
                    ),
                )
            assert caught.value.details["code"] == "invalid_scene_set"
            assert "reviewRevision" in str(caught.value)
            assert not (preview_dir / "decision-round-1.json").exists()


class TestFloorFeedbackF9:
    """F9: per-scene feedback is floor input."""

    def test_live_required_scene_feedback_satisfies_the_floor(self) -> None:
        # A06/A11/R05/P-17: a required scene's bound feedback is substantive.
        def add_feedback(submission: dict[str, Any]) -> None:
            scene = next(
                item for item in submission["scenes"]
                if item["sceneId"] == "scene-a-1"
            )
            binding = scene["lastBinding"]
            assert binding is not None
            request_id = "capture-scene-a-1-1"
            submission["stateReceipts"].append({
                "binding": dict(binding),
                "requestId": request_id,
                "stateEpoch": 1,
                "purpose": "capture",
                "status": "valid",
                "observations": [_observation(0)],
            })
            scene["feedback"].append({
                "feedbackId": "fb-scene-a-1-1",
                "binding": dict(binding),
                "stateReceiptId": request_id,
                "text": "A1 的逐场景反馈",
                "supersedesFeedbackId": None,
            })

        with tempfile.TemporaryDirectory() as tmp:
            result = run_multi(
                Path(tmp),
                collect=_mutate(
                    multi_collector(feedback=""), add_feedback
                ),
            )
            assert result["confirmed"] is True
            assert result["floor_pass"] is True

    def test_shell_writes_the_record_feedback_instead_of_a_constant_empty_list(
        self,
    ) -> None:
        source = (_PKG_ROOT / "mcp" / "preview" / "control.js").read_text(
            encoding="utf-8"
        )
        assert "feedback: (rec.feedback || []).slice()" in source


class TestG10LinkageF10:
    """F10: G10 reads the effective confirm, not a raw file."""

    @staticmethod
    def _report(decision_id: str, candidate: str) -> str:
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

    def test_a_non_dd_scene_confirm_cannot_satisfy_a_dd_preview_link(self) -> None:
        from design_playbook.scripts.g10_design_decisions import check_g10

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(
                preview_dir, scene_input=multi_input(ddBinding=None)
            )
            assert result["scene_set_result"]["ddSelection"] is None
            findings = check_g10(
                self._report(result["decision_id"], "cand-a"),
                preview_dir=preview_dir,
            )
            assert any(
                item.rule_id == "G10.preview_link_broken" for item in findings
            )

    def test_a_forged_confirm_report_ref_is_rejected(self) -> None:
        from design_playbook.scripts.g10_design_decisions import check_g10

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            result = run_multi(preview_dir)
            confirm_path = preview_dir / "confirm-round-1.json"
            record = _read_json(confirm_path)
            record["report_ref"] = "forged-report.md"
            _write_json(confirm_path, record)
            findings = check_g10(
                self._report(result["decision_id"], "cand-a"),
                preview_dir=preview_dir,
            )
            assert any(
                item.rule_id == "G10.preview_link_broken" for item in findings
            )


class TestRobustnessF11:
    """F11: typed failures instead of crashes and early input rejection."""

    def test_malformed_snapshot_shape_is_a_typed_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(preview_dir)
            snapshot_path = preview_dir / "scene-set-round-1.json"
            snapshot = _read_json(snapshot_path)
            snapshot["sources"] = ["not-a-dict"]
            _write_json(snapshot_path, snapshot)
            current = inspect_preview(preview_dir).scene_set_current
            assert current is not None
            assert current["recordedValidity"] == "invalid"
            assert current["recordedConfirmed"] is False
            assert _scene_set_g5(preview_dir)

    def test_malformed_decision_entry_is_a_typed_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(preview_dir)
            entry_path = preview_dir / "decision-round-1.json"
            entry = _read_json(entry_path)
            del entry["scene_set"]["result"]["scope"]
            _write_json(entry_path, entry)
            # The entry reader is still a typed failure — a damaged recovery
            # record never crashes nor gets repaired in place. Since F49 the
            # confirm reader is log+snapshot based, so that typed entry failure
            # does not make the published confirm unreadable.
            with pytest.raises(transaction.TransactionConflict):
                transaction.load_scene_set_entry(entry_path)
            record = transaction.load_scene_set_confirm(preview_dir, 1)
            assert record is not None
            assert record["scene_set_schema_version"] == 1
            current = inspect_preview(preview_dir).scene_set_current
            assert current["recordedValidity"] == "valid"
            assert current["recordedConfirmed"] is True

    def test_non_utf8_source_is_rejected_before_the_window_opens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            binary = preview_dir / "binary.html"
            binary.write_bytes(b"\xff\xfe\x00binary")
            scenes = [dict(scene) for scene in SCENES]
            scenes[2] = dict(scenes[2], sourceId="binary")
            scene_input = multi_input(
                sources=[{"id": "binary", "path": str(binary)}],
                scenes=scenes,
            )
            called: list[bool] = []

            def collect(*args: object, **kwargs: object) -> dict[str, Any]:
                called.append(True)
                return multi_collector()(*args, **kwargs)

            with pytest.raises(scene_set.SceneSetError) as caught:
                run_multi(preview_dir, scene_input=scene_input, collect=collect)
            assert caught.value.details["code"] == "source_unreadable"
            assert called == []
            assert not (preview_dir / "scene-set-round-1.json").exists()
            assert not (preview_dir / "decision-round-1.json").exists()

    def test_confirm_preconditions_have_one_shared_owner(self, monkeypatch) -> None:
        calls: list[str] = []
        real = scene_set.confirm_blockers

        def spy(*args: object, **kwargs: object):
            calls.append("called")
            return real(*args, **kwargs)

        monkeypatch.setattr(scene_set, "confirm_blockers", spy)

        captured: dict[str, Any] = {}

        def capture_context(ctx: dict[str, Any]) -> None:
            captured.setdefault("ctx", ctx)

        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            run_multi(
                preview_dir,
                collect=multi_collector(before_submit=capture_context),
            )
            assert calls, "the transaction must use the shared precondition owner"

            calls.clear()
            builder = multi_collector()
            payload = builder(
                preview_dir / "round-1.html", "summary",
                ["确认通过", "需要修改"], 1,
                criteria=[], scene_set_context=captured["ctx"],
            )["scene_set_submission"]
            submission, error = review_session._multi_scene_submission(
                payload, "confirm", payload["globalFeedback"], captured["ctx"],
            )
            assert error == ""
            assert calls, (
                "the HTTP boundary must use the shared precondition owner"
            )


class TestDocsAndCleanupF12:
    """F12: executable documentation/cleanup items only."""

    def test_preview_ops_example_is_accepted_by_the_normalizer(self) -> None:
        text = (
            _PKG_ROOT / "skills" / "design-playbook" / "references"
            / "preview-ops.md"
        ).read_text(encoding="utf-8")
        match = re.search(r"```json\n(.*?)\n```", text, re.DOTALL)
        assert match is not None
        example = json.loads(match.group(1))
        normalized = scene_set.normalize_scene_set(example)
        assert normalized["setId"] == example["setId"]

    def test_public_docs_carry_no_private_ticket_ids(self) -> None:
        root = _PKG_ROOT.parents[1]
        for relative in (
            "docs/adr/0051-multiscene-preview.md",
            "docs/subsystems/runtime.zh.md",
        ):
            text = (root / relative).read_text(encoding="utf-8")
            assert not re.search(r"\bT-17[0-9]\b", text), relative

    def test_dead_scene_i18n_keys_are_removed(self) -> None:
        from design_playbook.mcp.preview import i18n

        dead = {
            "scene_strip_label", "scene_checked", "scene_not_selected",
            "scene_unsettled_edits", "scene_edit_deferred",
            "scene_edit_synced",
        }
        for language in ("zh", "en"):
            strings = i18n._STRINGS[{"zh": i18n.ZH, "en": i18n.EN}[language]]
            assert not (dead & set(strings)), language

    def test_the_scene_debug_hook_is_opt_in(self) -> None:
        source = (_PKG_ROOT / "mcp" / "preview" / "control.js").read_text(
            encoding="utf-8"
        )
        assert "window.DPB_SCENE_DEBUG = function" in source
        marker = source.index("window.DPB_SCENE_DEBUG = function")
        window = source[max(0, marker - 400):marker]
        assert "DPB_SCENE_DEBUG_ENABLED" in window
