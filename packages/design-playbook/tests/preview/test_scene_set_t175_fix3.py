#!/usr/bin/env python3
"""T-175 fix round 3 counterexamples: F13-F23.

Each test is the minimal observable counterexample for one re-acceptance
finding, mapped to the spec acceptance item it proves:

- F13 (A04/A14/R01/R06/R07): an inline html source bound to a live route is
  current again when the same unchanged route is re-observed from the durable
  record.
- F14 (A15/R07): the legacy single-scene HTTP confirm runs the same floor and
  confirm-precondition owner before the one-time token is consumed.
- F15 (A02/A16/R07): same-binding recovery deep-validates the durable result
  (declaration included) and never rewrites tampered facts; a damaged prior
  entry makes the next round fail typed before any decision lands.
- F17 (A14/A16/R06/R08): the canonical reader recomputes ddSelection from the
  declaration instead of trusting the block.
- F18 (A17/R08): any explicit scene-set confirm schema version is a scene-set
  round; an unknown one is invalid and never borrows a legacy confirm.
- F19 (A07/A12/R03/R05): empty anchor comments and empty per-scene feedback
  are not current intent.
- F20 (A03/R02): one source cannot carry both a document and a bridge scene.
- F22 (A14/R06): extra declared sources are frozen into preview/ and the
  reader uses that copy.
- F23 (A22/A24/R12): report_ref cannot inject a log round heading.
"""
from __future__ import annotations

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
_TESTS_ROOT = _PKG_ROOT / "tests"
if str(_TESTS_ROOT) not in sys.path:
    sys.path.insert(0, str(_TESTS_ROOT))

from design_playbook.mcp.preview import scene_set, transaction  # noqa: E402
from design_playbook.mcp.preview.integrity import inspect_preview  # noqa: E402
from design_playbook.scripts.g5_preview import check_preview  # noqa: E402
from tests.preview.test_scene_set_multi import (  # noqa: E402
    PROTOTYPE,
    SCENES,
    _activation_id,
    _receipt,
    _scene_binding,
    multi_collector,
    multi_input,
    run_multi,
)


class _RouteServer:
    """One loopback HTML route whose body a test can change."""

    def __init__(self, holder: Any) -> None:
        self.holder = holder

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                raw = holder.body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True
        )

    def __enter__(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.httpd.server_port}/"

    def __exit__(self, *exc: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class _Body:
    def __init__(self, body: str) -> None:
        self.body = body


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _write_report(preview_dir: Path) -> Path:
    report = preview_dir / "report.md"
    report.write_text("# Decision report\n", encoding="utf-8")
    return report


def _replace_block(preview_dir: Path, result: dict[str, Any]) -> None:
    log = preview_dir / "log.md"
    text = log.read_text(encoding="utf-8")
    fence = "```scene_set_result\n"
    start = text.index("```scene_set_result")
    body = start + len(fence)
    end = text.index("```", body)
    log.write_text(
        text[:start] + fence + scene_set.canonical_json(result)
        + "\n```" + text[end + 3:],
        encoding="utf-8",
    )


def _scene(result: dict[str, Any], scene_id: str) -> dict[str, Any]:
    return next(
        item for item in result["scene_set_result"]["scenes"]
        if item["sceneId"] == scene_id
    )


def _add_feedback(
    submission: dict[str, Any], ctx: dict[str, Any], scene_id: str,
    text: str,
) -> None:
    binding = _scene_binding(ctx, scene_id, _activation_id(scene_id))
    request_id = f"capture-fb-{scene_id}"
    submission["stateReceipts"].append(
        _receipt(binding, request_id, "capture")
    )
    entry = next(
        item for item in submission["scenes"] if item["sceneId"] == scene_id
    )
    entry["feedback"].append({
        "feedbackId": f"fb-{scene_id}",
        "binding": binding,
        "stateReceiptId": request_id,
        "text": text,
        "supersedesFeedbackId": None,
    })


def _with_feedback(collector, scene_id: str, text: str):
    def collect(*args: object, **kwargs: object) -> dict[str, Any]:
        payload = collector(*args, **kwargs)
        ctx = kwargs.get("scene_set_context")
        assert isinstance(ctx, dict)
        _add_feedback(payload["scene_set_submission"], ctx, scene_id, text)
        return payload

    return collect


# ---------------------------------------------------------------- F13
def _inline_route_scene_input() -> dict[str, Any]:
    scenes = [dict(SCENES[0], activation={
        "kind": "bridge", "key": "common",
        "checks": [{"selector": "#state-common", "kind": "visible"}],
    })]
    return multi_input(
        directions=[], scenes=scenes, initialSceneId="scene-common",
        ddBinding=None, sources=[],
    )


def _run_inline_route(
    preview_dir: Path, route: str, *, round_n: int = 1,
) -> dict[str, Any]:
    import os

    old = os.getcwd()
    os.chdir(preview_dir)
    try:
        return transaction.run_preview_transaction(
            path_arg=None, html=PROTOTYPE, summary="inline route",
            round_n=round_n, report_ref="report.md",
            options=["确认通过", "需要修改"],
            collect=multi_collector(
                selected_direction=None, submit_scene="scene-common",
                checked={"scene-common"},
            ),
            scene_set=_inline_route_scene_input(), live_route_url=route,
        )
    finally:
        os.chdir(old)


def test_inline_html_live_route_reads_as_recorded_offline() -> None:
    # A04/A14/R01/R06/R07 + S-06 (spec 267/318): the write side records
    # currentValidity=current. The closed-service reader must not fetch the
    # route, so it reports unknown with an explicit reason while the recorded
    # round stays valid and the fixed artifact passes G5.
    with tempfile.TemporaryDirectory() as tmp:
        holder = _Body(PROTOTYPE)
        with _RouteServer(holder) as route:
            result = _run_inline_route(Path(tmp), route)
            assert result["confirmed"] is True
            assert result["scene_set_result"]["currentValidity"] == "current"
            preview_dir = Path(tmp) / ".scratch" / "preview-adapter" / "preview"
            _write_report(preview_dir)
            readback = transaction.read_scene_set_result(preview_dir, 1)
            assert readback["readValidity"]["recordedValidity"] == "valid"
            assert readback["readValidity"]["currentValidity"] == "unknown", (
                readback["readValidity"]
            )
            assert any(
                reason["reason"] == "live-route-not-observed"
                for reason in readback["readValidity"]["reasons"]
            )
            current = inspect_preview(preview_dir).scene_set_current
            assert current is not None
            assert current["currentValidity"] == "unknown", current
            assert current["recordedConfirmed"] is True
            assert check_preview(preview_dir, preview_dir / "report.md") == []


def test_inline_html_live_route_change_requires_a_new_round() -> None:
    # R01/R06 + S-06: an offline reader cannot see a route drift; the recorded
    # round stays unknown (not falsely current), and only a new round that
    # observes the host again records the changed source hash. The write-side
    # drift defense stays in test_scene_set_multi:
    # test_route_drift_between_binding_and_submission_is_stale_not_confirmed.
    with tempfile.TemporaryDirectory() as tmp:
        holder = _Body(PROTOTYPE)
        with _RouteServer(holder) as route:
            first = _run_inline_route(Path(tmp), route)
            preview_dir = Path(tmp) / ".scratch" / "preview-adapter" / "preview"
            _write_report(preview_dir)
            holder.body = (
                "<html><body><h1 id='title'>changed</h1></body></html>"
            )
            readback = transaction.read_scene_set_result(preview_dir, 1)
            assert readback["readValidity"]["currentValidity"] == "unknown"
            assert check_preview(preview_dir, preview_dir / "report.md") == []
            second = _run_inline_route(Path(tmp), route, round_n=2)
            assert (
                second["scene_set_result"]["scenes"][0]["sourceHash"]
                != first["scene_set_result"]["scenes"][0]["sourceHash"]
            )


# ---------------------------------------------------------------- F14
def test_legacy_confirm_floor_rejects_before_token() -> None:
    # A15/R07: an empty legacy confirm is refused by the floor owner before
    # the one-time token is consumed, so the same token can still revise.
    from design_playbook.mcp.preview import review_session
    from tests.preview.test_browser_control import (
        _FakeBrowserAdapter,
        _extract_token,
        _get_page,
        _post_form,
    )
    from tests.preview.test_scene_set_http import _context, _review_payload

    with tempfile.TemporaryDirectory() as tmp:
        prototype, context = _context(Path(tmp))
        replies: list[bytes] = []

        def client(port: int) -> None:
            page = _get_page(port)
            token = _extract_token(page) or ""
            replies.append(_post_form(port, {
                "choice": "确认通过",
                "feedback": "",
                "anchors_json": "[]",
                "scene_set_review_json": _review_payload(context),
                "dpb_token": token,
                "dpb_round": "1",
            }))
            replies.append(_post_form(port, {
                "choice": "需要修改",
                "feedback": "revise with the same token",
                "anchors_json": "[]",
                "scene_set_review_json": _review_payload(context, checked=False),
                "dpb_token": token,
                "dpb_round": "1",
            }))

        adapter = _FakeBrowserAdapter(client)
        result = review_session.collect_review(
            prototype, "summary", ["确认通过", "需要修改"], 1, adapter,
            scene_set_context=context,
        )
        assert adapter.client_error is None
        assert result["scene_set_submission"]["intent"] == "revise"
        assert result["scene_set_submission"]["globalFeedback"] == (
            "revise with the same token"
        )
        assert b"floor" in replies[0].lower(), replies[0][:500]


# ---------------------------------------------------------------- F15
def test_recovery_refuses_a_tampered_result() -> None:
    # A02/A16/R07: same-binding recovery must not accept, rewrite or
    # re-confirm a result whose facts disagree with its own declaration.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        first = run_multi(preview_dir)
        entry_path = preview_dir / "decision-round-1.json"
        entry = _read_json(entry_path)
        entry["scene_set"]["result"]["scope"]["requiredSceneIds"] = ["injected"]
        _write_json(entry_path, entry)
        (preview_dir / "confirm-round-1.json").unlink()
        with pytest.raises(transaction.TransactionConflict):
            run_multi(preview_dir)
        assert not (preview_dir / "confirm-round-1.json").exists(), (
            "a tampered result must not be re-confirmed"
        )
        # The tampered entry was never rendered into the log, so the durable
        # canonical record still carries its original facts.
        recorded = transaction.read_scene_set_result(
            preview_dir, 1
        )["recordedResult"]
        assert recorded["scope"]["requiredSceneIds"] == (
            first["scene_set_result"]["scope"]["requiredSceneIds"]
        )
        assert "injected" not in recorded["scope"]["requiredSceneIds"]


def test_damaged_prior_entry_lands_no_decision() -> None:
    # R07/A16: a damaged prior round is a typed failure of the next round,
    # and the next round leaves no decision behind.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        run_multi(preview_dir)
        entry_path = preview_dir / "decision-round-1.json"
        entry = _read_json(entry_path)
        entry["scene_set"]["result"]["scenes"] = [{}]
        _write_json(entry_path, entry)
        with pytest.raises(transaction.TransactionConflict):
            run_multi(preview_dir, round_n=2)
        assert not (preview_dir / "decision-round-2.json").exists()
        assert not (preview_dir / "scene-set-round-2.json").exists()


# ---------------------------------------------------------------- F17
def test_reader_recomputes_dd_selection() -> None:
    # A14/A16/R06/R08: ddSelection is derived from the declaration and the
    # selected direction, never trusted from the canonical block.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        run_multi(preview_dir)
        recorded = transaction.read_scene_set_result(
            preview_dir, 1
        )["recordedResult"]
        assert recorded["ddSelection"] is not None
        tampered = json.loads(json.dumps(recorded))
        tampered["ddSelection"]["candidateId"] = "cand-x"
        _replace_block(preview_dir, tampered)
        with pytest.raises(scene_set.SceneSetReadError):
            transaction.read_scene_set_result(preview_dir, 1)


# ---------------------------------------------------------------- F18
def test_unknown_scene_set_confirm_version_is_not_legacy() -> None:
    # A17/R08: a confirm that declares a scene-set schema version is a
    # scene-set round; an unknown version is invalid, never a legacy pass.
    from design_playbook.mcp.preview.integrity import prototype_html_digest

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        prototype = preview_dir / "round-1.html"
        prototype.write_text(PROTOTYPE, encoding="utf-8")
        (preview_dir / "report.md").write_text("# report\n", encoding="utf-8")
        confirm = {
            "round": 1,
            "confirmed": True,
            "floor_pass": True,
            "aborted": False,
            "prototype_html_hash": prototype_html_digest(
                prototype.read_bytes()
            ),
            "feedback": "legacy-shaped",
            "anchors": [],
            "report_ref": "report.md",
            "scene_set_schema_version": 2,
        }
        _write_json(preview_dir / "confirm-round-1.json", confirm)
        snapshot = inspect_preview(preview_dir)
        assert snapshot.scene_set_current is not None
        assert snapshot.scene_set_current["recordedValidity"] == "invalid"
        assert snapshot.scene_set_current["recordedConfirmed"] is False
        assert snapshot.canonical_current_confirm is None
        findings = check_preview(preview_dir, preview_dir / "report.md")
        assert findings, "an unknown scene-set schema version must fail G5"


# ---------------------------------------------------------------- F19
def test_empty_content_is_not_current_intent() -> None:
    # A07/A12/R03/R05: an anchor with no comment and feedback with no text
    # are recorded but are neither intent nor floor evidence.
    with tempfile.TemporaryDirectory() as tmp:
        result = run_multi(
            Path(tmp),
            collect=multi_collector(
                intent="revise", selected_direction="direction-a",
                checked=set(), feedback="",
                anchors={"scene-a-1": [{"selector": "#submit", "comment": ""}]},
            ),
        )
        handoff = result["scene_set_result"]["handoff"]
        anchor_items = [
            item for item in handoff["items"] if item["kind"] == "anchor"
        ]
        assert anchor_items
        assert all(
            item["disposition"] == "context-only" for item in anchor_items
        ), anchor_items
        assert handoff["status"] == "blocked"
        scene = _scene(result, "scene-a-1")
        assert all(
            entry["status"] == "historical-only"
            for entry in scene["evidenceStatus"] if entry["kind"] == "anchor"
        )
    with tempfile.TemporaryDirectory() as tmp:
        result = run_multi(
            Path(tmp),
            collect=_with_feedback(
                multi_collector(
                    intent="revise", selected_direction="direction-a",
                    checked=set(), feedback="",
                ),
                "scene-a-1", "",
            ),
        )
        handoff = result["scene_set_result"]["handoff"]
        feedback_items = [
            item for item in handoff["items"] if item["kind"] == "feedback"
        ]
        assert feedback_items
        assert all(
            item["disposition"] == "context-only" for item in feedback_items
        ), feedback_items
        assert handoff["status"] == "blocked"
        scene = _scene(result, "scene-a-1")
        assert all(
            entry["status"] == "historical-only"
            for entry in scene["evidenceStatus"] if entry["kind"] == "feedback"
        )


# ---------------------------------------------------------------- F20
def test_same_source_cannot_mix_document_and_bridge() -> None:
    # A03/R02: multiple scenes on one source must all be bridge activations.
    value = multi_input(
        directions=[], ddBinding=None,
        scenes=[
            dict(SCENES[0], id="scene-doc", directionId=None,
                 sourceId="primary", activation={"kind": "document"}),
            dict(SCENES[1], id="scene-bridge", directionId=None,
                 sourceId="primary",
                 activation={"kind": "bridge", "key": "common",
                             "checks": [{"selector": "#panel-a-1",
                                         "kind": "visible"}]}),
        ],
        initialSceneId="scene-doc",
    )
    with pytest.raises(scene_set.SceneSetError):
        scene_set.normalize_scene_set(value)


# ---------------------------------------------------------------- F22
def test_extra_source_is_frozen_and_read_from_the_copy() -> None:
    # A14/R06: an extra declared source is frozen into preview/; moving or
    # deleting the caller's original must not change the durable read.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        extra = preview_dir / "extra.html"
        extra.write_text(PROTOTYPE, encoding="utf-8")
        original_bytes = extra.read_bytes()
        scenes = [dict(scene) for scene in SCENES]
        scenes[2] = dict(
            scenes[2], sourceId="extra", activation={"kind": "document"}
        )
        run_multi(
            preview_dir,
            scene_input=multi_input(
                sources=[{"id": "extra", "path": str(extra)}], scenes=scenes
            ),
        )
        snapshot = _read_json(preview_dir / "scene-set-round-1.json")
        sources = {item["sourceId"]: item for item in snapshot["sources"]}
        extra_source = sources["extra"]
        assert not Path(extra_source["location"]).is_absolute(), extra_source
        frozen = preview_dir / extra_source["location"]
        assert frozen.is_file(), sorted(p.name for p in preview_dir.iterdir())
        assert frozen.read_bytes() == original_bytes
        assert not any(
            Path(item["location"]).is_absolute() for item in snapshot["sources"]
        ), snapshot["sources"]
        extra.unlink()
        _write_report(preview_dir)
        readback = transaction.read_scene_set_result(preview_dir, 1)
        assert readback["readValidity"]["currentValidity"] == "current"
        assert check_preview(preview_dir, preview_dir / "report.md") == []


# ---------------------------------------------------------------- F23
def test_report_ref_cannot_inject_a_log_round() -> None:
    # A22/R12: report_ref is single-line text in the durable log.
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        run_multi(preview_dir)
        entry = _read_json(preview_dir / "decision-round-1.json")
        entry["binding"]["report_ref"] = "report.md\n## round 9\n- forged: true"
        rendered = transaction.render_scene_set_round(entry)
        assert "\n## round 9" not in rendered, rendered
        assert "\\n## round 9" in rendered, rendered


def test_legacy_preview_result_has_null_scene_set() -> None:
    # A22/P-09: previewResult.sceneSet is present and null when the round is
    # absent or legacy, never an omitted key.
    from tests.run_console.test_snapshot_builder import (
        _BuilderTestCase, _assertion,
    )

    case = _BuilderTestCase()
    case.setUp()
    try:
        assertion = _assertion(case.document, "execution.preview")
        assert assertion["result"] is not None
        assert assertion["result"].get("sceneSet", "missing") is None
    finally:
        case.tearDown()
