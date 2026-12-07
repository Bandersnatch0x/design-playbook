#!/usr/bin/env python3
"""Console read-only projection for scene-set Preview records (T-172)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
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


def _scene_set_input() -> dict:
    return {
        "schemaVersion": 1,
        "setId": "set-console",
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
    }


def _collector(intent: str = "confirm"):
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
            "routeUrl": "",
            "activationId": ctx["activationId"],
        }
        inspection = {
            "activationId": ctx["activationId"],
            "stateReceiptId": "state-inspect-1",
            "reviewRevision": 1,
            "actor": "user",
            "inspectedAt": "2026-12-05T10:00:00+08:00",
        } if intent == "confirm" else None
        return {
            "scene_set_submission": {
                "schemaVersion": 1,
                "binding": {
                    "setId": ctx["setId"],
                    "revision": ctx["revision"],
                    "setDigest": ctx["setDigest"],
                    "round": ctx["round"],
                },
                "intent": intent,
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
                    "inspection": inspection,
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
                "pending": {"settledRequestIds": [], "unresolvedRequestIds": []},
                "errors": [],
            },
            "prototype_html_hash": ctx["sourceHash"],
            "choice": "确认通过" if intent == "confirm" else "需要修改",
        }
    return collect


class SceneSetConsoleProjectionTest(_BuilderTestCase):
    def _write_scene_preview(
        self, intent: str = "confirm", *, round_n: int = 1,
        revision: int | None = None,
    ) -> None:
        preview = self.run_root / "preview"
        prototype = preview / f"round-{round_n}.html"
        prototype.write_text(PROTOTYPE, encoding="utf-8")
        ledger_dir = Path(tempfile.mkdtemp(dir=self.base))
        scene_set = _scene_set_input()
        if revision is not None:
            scene_set["revision"] = revision
        with mock.patch.dict(
            os.environ, {"DESIGN_PLAYBOOK_PREVIEW_LEDGER_DIR": str(ledger_dir)}
        ):
            transaction.run_preview_transaction(
                path_arg=str(prototype),
                html=None,
                summary="scene console",
                round_n=round_n,
                report_ref="decision-report.md",
                options=["确认通过", "需要修改"],
                collect=_collector(intent),
                scene_set=scene_set,
            )

    def _preview_assertion(self) -> dict:
        document = self._rebuild()
        return _assertion(document, "execution.preview")

    def test_scene_set_confirm_is_visible_and_current(self) -> None:
        self._write_scene_preview("confirm")
        assertion = self._preview_assertion()
        self.assertEqual(assertion["availability"], "known")
        result = assertion["result"]
        self.assertEqual(result["state"], "confirmed")
        self.assertEqual(result["round"], 1)
        scene = result["sceneSet"]
        self.assertEqual(scene["setId"], "set-console")
        self.assertEqual(scene["requiredSceneIds"], ["scene-main"])
        self.assertEqual(scene["notSelectedSceneIds"], [])
        self.assertFalse(scene["selectionPending"])
        self.assertTrue(scene["recordedConfirmed"])
        self.assertEqual(scene["currentValidity"], "current")
        self.assertEqual(scene["recordedValidity"], "valid")
        self.assertEqual(scene["sourceVersions"][0]["sourceId"], "primary")

    def test_scene_set_revise_has_no_recorded_confirmation(self) -> None:
        self._write_scene_preview("revise")
        result = self._preview_assertion()["result"]
        self.assertEqual(result["state"], "open")
        self.assertFalse(result["sceneSet"]["recordedConfirmed"])

    def test_latest_unconfirmed_scene_round_does_not_reuse_old_confirm(self) -> None:
        self._write_scene_preview("confirm", round_n=1, revision=1)
        self.assertTrue(
            (self.run_root / "preview" / "confirm-round-1.json").is_file()
        )
        self._write_scene_preview("revise", round_n=2, revision=2)
        assertion = self._preview_assertion()
        self.assertEqual(assertion["availability"], "known")
        result = assertion["result"]
        # The latest round is open; the earlier confirmed round is history,
        # never the current confirmation.
        self.assertEqual(result["state"], "open")
        self.assertEqual(result["round"], 2)
        self.assertFalse(result["sceneSet"]["recordedConfirmed"])

    def test_changed_source_projects_stale_with_record_context(self) -> None:
        # A14/P-09: known drift keeps the verified record as state=invalid
        # context; only unknown/inconsistent force result=null.
        self._write_scene_preview("confirm")
        (self.run_root / "preview" / "round-1.html").write_text(
            "<html><body>changed after review</body></html>", encoding="utf-8"
        )
        assertion = self._preview_assertion()
        self.assertEqual(assertion["availability"], "stale")
        self.assertEqual(assertion["reason"]["code"], "preview-source-changed")
        result = assertion["result"]
        self.assertIsNotNone(result)
        self.assertEqual(result["state"], "invalid")
        self.assertEqual(result["round"], 1)
        scene = result["sceneSet"]
        self.assertEqual(scene["setId"], "set-console")
        self.assertEqual(scene["requiredSceneIds"], ["scene-main"])
        self.assertEqual(scene["currentValidity"], "stale")
        self.assertEqual(scene["sourceVersions"][0]["sourceId"], "primary")

    def test_corrupt_scene_record_projects_inconsistent_without_result(self) -> None:
        self._write_scene_preview("confirm")
        # The frozen snapshot is a semantic input of the canonical block, so
        # damaging it is still an inconsistent record.
        (self.run_root / "preview" / "scene-set-round-1.json").write_text(
            "{broken", encoding="utf-8"
        )
        assertion = self._preview_assertion()
        self.assertEqual(assertion["availability"], "inconsistent")
        self.assertIsNone(assertion["result"])

    def test_corrupt_decision_entry_is_recovery_only_for_the_console(self) -> None:
        # F49/spec 260/261: the decision entry is not a reader authority, so a
        # broken entry alone leaves the published snapshot+log+confirm chain
        # readable; the round is not downgraded to context.
        self._write_scene_preview("confirm")
        (self.run_root / "preview" / "decision-round-1.json").write_text(
            "{broken", encoding="utf-8"
        )
        assertion = self._preview_assertion()
        self.assertEqual(assertion["availability"], "known")
        self.assertIsNotNone(assertion["result"])
        self.assertTrue(assertion["result"]["sceneSet"]["recordedConfirmed"])

    def test_confirm_missing_scene_result_ref_is_not_projected_confirmed(self) -> None:
        # F-SEC-01: raw confirmed=true/floor_pass=true without the owner's
        # sceneResultRef must fail the authoritative reader and Console.
        import json

        self._write_scene_preview("confirm")
        confirm_path = self.run_root / "preview" / "confirm-round-1.json"
        record = json.loads(confirm_path.read_text(encoding="utf-8"))
        del record["sceneResultRef"]
        confirm_path.write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8"
        )
        assertion = self._preview_assertion()
        self.assertEqual(assertion["availability"], "inconsistent")
        self.assertIsNone(assertion["result"])


if __name__ == "__main__":
    unittest.main()
