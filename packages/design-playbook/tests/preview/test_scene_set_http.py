#!/usr/bin/env python3
"""T-172: scene-set HTTP collection boundary (A15 and malformed input)."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))
_TESTS_ROOT = _PKG_ROOT / "tests"
if str(_TESTS_ROOT) not in sys.path:
    sys.path.insert(0, str(_TESTS_ROOT))

from design_playbook.mcp.preview import review_session, scene_set  # noqa: E402
from tests.preview.test_browser_control import (  # noqa: E402
    _FakeBrowserAdapter,
    _extract_token,
    _get_page,
    _post_form,
)

PROTOTYPE = "<html><body><h1 id='title'>场景</h1></body></html>"


def _context(tmp: Path) -> tuple[Path, dict]:
    prototype = tmp / "round-1.html"
    prototype.write_text(PROTOTYPE, encoding="utf-8")
    declaration = scene_set.normalize_scene_set(
        {
            "schemaVersion": 1,
            "setId": "set-http",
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
                "activation": {"kind": "document"},
            }],
            "initialSceneId": "scene-main",
            "ddBinding": None,
        },
        max_scenes=1,
    )
    scene = declaration["scenes"][0]
    source_hash = hashlib.sha256(prototype.read_bytes()).hexdigest()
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
        "sourceHash": source_hash,
        "routeUrl": "",
        "activationId": "activation-http",
    }
    return prototype, context


def _review_payload(context: dict, checked: bool = True) -> str:
    scene_binding = {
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
    return json.dumps({
        "sceneId": context["scene"]["id"],
        "lastBinding": scene_binding,
        "reviewRevision": 1,
        "inspection": ({
            "activationId": context["activationId"],
            "stateReceiptId": "state-1",
            "reviewRevision": 1,
            "actor": "user",
            "inspectedAt": "2026-12-05T10:00:00+08:00",
        } if checked else None),
    })


class SceneSetHttpBoundaryTest(unittest.TestCase):
    def test_malformed_payload_does_not_consume_the_token_then_valid_wins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prototype, context = _context(Path(tmp))
            seen: list[str] = []

            def client(port: int) -> None:
                page = _get_page(port)
                token = _extract_token(page) or ""
                _post_form(port, {
                    "choice": "确认通过",
                    "feedback": "first malformed",
                    "anchors_json": "[]",
                    "scene_set_review_json": "{not json",
                    "dpb_token": token,
                    "dpb_round": "1",
                })
                seen.append("malformed-posted")
                _post_form(port, {
                    "choice": "确认通过",
                    "feedback": "second valid",
                    "anchors_json": "[]",
                    "scene_set_review_json": _review_payload(context),
                    "dpb_token": token,
                    "dpb_round": "1",
                })
                seen.append("valid-posted")

            adapter = _FakeBrowserAdapter(client)
            result = review_session.collect_review(
                prototype, "summary", ["确认通过", "需要修改"], 1, adapter,
                scene_set_context=context,
            )
            self.assertEqual(seen, ["malformed-posted", "valid-posted"])
            self.assertIsNone(adapter.client_error)
            submission = result["scene_set_submission"]
            self.assertEqual(submission["intent"], "confirm")
            self.assertEqual(submission["globalFeedback"], "second valid")

    def test_wrong_token_cannot_write_and_real_token_still_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prototype, context = _context(Path(tmp))

            def client(port: int) -> None:
                page = _get_page(port)
                token = _extract_token(page) or ""
                _post_form(port, {
                    "choice": "确认通过",
                    "feedback": "forged",
                    "anchors_json": "[]",
                    "scene_set_review_json": _review_payload(context),
                    "dpb_token": "wrong-token",
                    "dpb_round": "1",
                })
                _post_form(port, {
                    "choice": "确认通过",
                    "feedback": "real",
                    "anchors_json": "[]",
                    "scene_set_review_json": _review_payload(context),
                    "dpb_token": token,
                    "dpb_round": "1",
                })

            adapter = _FakeBrowserAdapter(client)
            result = review_session.collect_review(
                prototype, "summary", ["确认通过", "需要修改"], 1, adapter,
                scene_set_context=context,
            )
            self.assertIsNone(adapter.client_error)
            self.assertEqual(
                result["scene_set_submission"]["globalFeedback"], "real"
            )

    def test_confirm_without_marked_inspection_is_refused_before_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prototype, context = _context(Path(tmp))

            def client(port: int) -> None:
                page = _get_page(port)
                token = _extract_token(page) or ""
                _post_form(port, {
                    "choice": "确认通过",
                    "feedback": "no inspection",
                    "anchors_json": "[]",
                    "scene_set_review_json": _review_payload(context, checked=False),
                    "dpb_token": token,
                    "dpb_round": "1",
                })
                _post_form(port, {
                    "choice": "需要修改",
                    "feedback": "revise instead",
                    "anchors_json": "[]",
                    "scene_set_review_json": _review_payload(context, checked=False),
                    "dpb_token": token,
                    "dpb_round": "1",
                })

            adapter = _FakeBrowserAdapter(client)
            result = review_session.collect_review(
                prototype, "summary", ["确认通过", "需要修改"], 1, adapter,
                scene_set_context=context,
            )
            self.assertIsNone(adapter.client_error)
            self.assertEqual(result["scene_set_submission"]["intent"], "revise")


if __name__ == "__main__":
    unittest.main()
