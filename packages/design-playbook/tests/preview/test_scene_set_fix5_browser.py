#!/usr/bin/env python3
"""T-175 fix round 5 browser proofs: F50 and F52.

- F50 (A07/A12/R05): a blocked scene still accepts a context-only note, and
  the saved feedback carries a null binding/receipt instead of current credit.
- F52 (A11/A12/R05): after the submit receipt seals the current frame, the
  frame is destroyed before the frozen submission is posted (spec 187).
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
_TESTS_ROOT = _PKG_ROOT / "tests"
for _path in (_PKG_ROOT, _TESTS_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from tests.preview.test_scene_set_browser import (  # noqa: E402
    check_scene,
    wait_status,
)
from tests.preview.test_scene_set_edit_browser import (  # noqa: E402
    run_browser_scene,
)
from tests.preview.test_scene_set_fix3_browser import (  # noqa: E402
    _write_scene_feedback,
)

pytestmark = pytest.mark.browser


def _invalidate_current_scene(page) -> None:
    frame = next(
        frame for frame in page.frames if frame.url.endswith("/source/primary")
    )
    assert frame.evaluate(
        "() => window.DPBSceneBridge.invalidate('test-block')"
    ) is True
    wait_status(page, "blocked")


def test_blocked_scene_keeps_a_context_only_note() -> None:
    def script(page, observed) -> None:
        wait_status(page, "active")
        _invalidate_current_scene(page)
        feedback = page.locator("#dpb-scene-feedback")
        assert not feedback.is_disabled(), "blocked scene note must stay editable"
        _write_scene_feedback(page, "scene-common", "blocked: 这里再确认文案")
        observed["debug"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")
        with page.expect_response(lambda r: r.url.endswith("/decide")):
            page.click('button[value="需要修改"]')
        observed["submitted"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert observed["submitted"] is True
        assert result["confirmed"] is False
        scene = next(
            item for item in result["scene_set_result"]["scenes"]
            if item["sceneId"] == "scene-common"
        )
        feedback = scene["data"]["feedback"]
        assert len(feedback) == 1, feedback
        assert feedback[0]["binding"] is None
        assert feedback[0]["stateReceiptId"] is None
        assert feedback[0]["text"] == "blocked: 这里再确认文案"
        statuses = [
            item for item in scene["evidenceStatus"]
            if item["kind"] == "feedback"
        ]
        assert statuses and statuses[0]["status"] == "historical-only"
        assert observed["pageErrors"] == []


def test_confirm_destroys_the_frame_before_the_post() -> None:
    def script(page, observed) -> None:
        wait_status(page, "active")
        page.click('.dpb-scene-dir[data-direction-id="direction-a"]')
        _write_scene_feedback(page, "scene-common", "公共场景：状态正确")
        check_scene(page)
        page.click('.dpb-scene-btn[data-scene-id="scene-a-1"]')
        wait_status(page, "active")
        _write_scene_feedback(page, "scene-a-1", "A 第一步：信息层级清楚")
        check_scene(page)
        page.click('.dpb-scene-btn[data-scene-id="scene-a-2"]')
        wait_status(page, "active")
        _write_scene_feedback(page, "scene-a-2", "A 第二步：可以确认")
        check_scene(page)
        page.evaluate(
            "() => {"
            "  window.__dpbSubmitFrames = [];"
            "  document.addEventListener('submit', function () {"
            "    var frames = document.querySelectorAll('iframe.dpb-proto-frame').length;"
            "    window.__dpbSubmitFrames.push(frames);"
            "    try { sessionStorage.setItem('dpbSubmitFrames',"
            "      JSON.stringify(window.__dpbSubmitFrames)); } catch (e) {}"
            "  }, true);"
            "}"
        )
        with page.expect_navigation(url="**/decide", wait_until="load"):
            page.click("#dpb-btn-approve")
        observed["framesAtSubmit"] = page.evaluate(
            "() => sessionStorage.getItem('dpbSubmitFrames')"
        )

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert result["confirmed"] is True
        # The shell's first submit is intercepted (frame still present); the
        # final POST after the submit receipt must see no frame (spec 187/F52).
        frames = json.loads(observed["framesAtSubmit"])
        assert frames[0] == 1, frames
        assert frames[-1] == 0, frames
        assert observed["pageErrors"] == []