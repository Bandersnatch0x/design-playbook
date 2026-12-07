#!/usr/bin/env python3
"""T-175 fix round 4: Console read-only projection for S-06/F32.

S-06 (spec 267/318): the Console's scene-set read never opens a network
request, so a live-route round reads as ``unknown``. F32 (spec 344): the
unknown/inconsistent ``reason.message`` carries the verified record context,
including a source summary. This test lives in run_console because the
assertion is the Console snapshot, not the preview reader.
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from design_playbook.mcp.preview import transaction  # noqa: E402
from tests.run_console.test_snapshot_builder import (  # noqa: E402
    _BuilderTestCase,
    _assertion,
)

PROTOTYPE = "<html><body><h1 id='title'>scene</h1></body></html>"


class _LiveRouteServer:
    def __init__(self) -> None:
        body = PROTOTYPE.encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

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


def _live_scene_input(source: Path, route: str) -> dict:
    return {
        "schemaVersion": 1,
        "setId": "set-live-console",
        "revision": 1,
        "directions": [],
        "sources": [{
            "id": "live", "path": str(source), "liveRouteUrl": route,
        }],
        "scenes": [{
            "id": "scene-live",
            "label": "live scene",
            "directionId": None,
            "stepId": "step-1",
            "stateId": "state-1",
            "sourceId": "live",
            "activation": {"kind": "document"},
        }],
        "initialSceneId": "scene-live",
        "ddBinding": None,
    }


def _live_collector():
    def collect(
        prototype: Path, summary: str, options: list[str], round_n: int, *,
        criteria: list[dict[str, str]], scene_set_context: dict | None = None,
        **kwargs: object,
    ) -> dict:
        assert scene_set_context is not None
        ctx = scene_set_context
        binding = {
            "setId": ctx["setId"],
            "revision": ctx["revision"],
            "setDigest": ctx["setDigest"],
            "round": ctx["round"],
            "sceneId": ctx["scene"]["id"],
            "sourceId": ctx["scene"]["sourceId"],
            "sourceHash": ctx["sourceHash"],
            "routeUrl": ctx["routeUrl"],
            "activationId": ctx["activationId"],
        }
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
                "globalFeedback": "ok",
                "scenes": [{
                    "sceneId": ctx["scene"]["id"],
                    "lastBinding": binding,
                    "reviewRevision": 1,
                    "anchors": [],
                    "feedback": [],
                    "visualBatches": [],
                    "replayReceipts": [],
                    "inspection": {
                        "activationId": ctx["activationId"],
                        "stateReceiptId": "state-inspect-1",
                        "reviewRevision": 1,
                        "actor": "user",
                        "inspectedAt": "2026-12-07T10:00:00+08:00",
                    },
                }],
                "activationReceipts": [{
                    "binding": binding,
                    "requestId": "activation-1",
                    "status": "active",
                    "stateEpoch": 1,
                    "observations": [],
                }],
                "stateReceipts": [{
                    "binding": binding,
                    "requestId": "state-inspect-1",
                    "stateEpoch": 1,
                    "purpose": "inspect",
                    "status": "valid",
                    "observations": [],
                }, {
                    "binding": binding,
                    "requestId": "state-submit-1",
                    "stateEpoch": 1,
                    "purpose": "submit",
                    "status": "valid",
                    "observations": [],
                }],
                "invalidations": [],
                "leaveReceipts": [],
                "pending": {
                    "settledRequestIds": [], "unresolvedRequestIds": [],
                },
                "errors": [],
            },
            "prototype_html_hash": ctx["sourceHash"],
            "choice": "确认通过",
        }
    return collect


class SceneSetConsoleOfflineTest(_BuilderTestCase):
    def _write_live_preview(self, route: str) -> None:
        preview = self.run_root / "preview"
        prototype = preview / "round-1.html"
        prototype.write_text(PROTOTYPE, encoding="utf-8")
        source = preview / "live.html"
        source.write_text(PROTOTYPE, encoding="utf-8")
        ledger_dir = Path(tempfile.mkdtemp(dir=self.base))
        with mock.patch.dict(
            os.environ, {"DESIGN_PLAYBOOK_PREVIEW_LEDGER_DIR": str(ledger_dir)}
        ):
            transaction.run_preview_transaction(
                path_arg=str(prototype),
                html=None,
                summary="live console",
                round_n=1,
                report_ref="decision-report.md",
                options=["确认通过", "需要修改"],
                collect=_live_collector(),
                scene_set=_live_scene_input(source, route),
                live_route_url=route,
            )

    def test_live_route_projects_unknown_with_source_summary(self) -> None:
        with _LiveRouteServer() as route:
            self._write_live_preview(route)
            assertion = _assertion(self._rebuild(), "execution.preview")
        self.assertEqual(assertion["availability"], "unknown")
        self.assertIsNone(assertion["result"])
        message = assertion["reason"]["message"]
        self.assertIn("live=", message)
        self.assertIn("recorded sources", message)