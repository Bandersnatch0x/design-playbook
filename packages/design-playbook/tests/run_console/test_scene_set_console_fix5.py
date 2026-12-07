#!/usr/bin/env python3
"""T-175 fix round 5: Console unknown reason carries the recorded context (F53).

Spec 339-344 requires the read-only Console to expose the verified record's
selection scope, gap and confirmation facts even when the record is only
context (unknown). The live-route fixture already produces that unknown
projection; this pins the four fields the third re-acceptance found missing.
"""
from __future__ import annotations

import sys
from pathlib import Path

_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from tests.run_console.test_scene_set_console_fix4 import (  # noqa: E402
    _LiveRouteServer,
    SceneSetConsoleOfflineTest,
)
from tests.run_console.test_snapshot_builder import _assertion  # noqa: E402


class SceneSetConsoleContextTest(SceneSetConsoleOfflineTest):
    def test_unknown_reason_names_selectors_pending_gaps_and_confirmation(self) -> None:
        with _LiveRouteServer() as route:
            self._write_live_preview(route)
            assertion = _assertion(self._rebuild(), "execution.preview")
        self.assertEqual(assertion["availability"], "unknown")
        message = assertion["reason"]["message"]
        self.assertIn("selected direction:", message)
        self.assertIn("selection pending:", message)
        self.assertIn("missing scenes:", message)
        self.assertIn("recorded confirmed:", message)