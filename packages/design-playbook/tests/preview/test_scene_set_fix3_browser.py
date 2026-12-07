#!/usr/bin/env python3
"""T-175 fix round 3 browser proofs: F16 and F21.

F21 (A06/A11/A12/R05): the real shell must be able to author per-scene
feedback, and the server floor must pass on that evidence with an empty
global feedback field. F16 (A09/R04): a replay segment carries its recorded
oldValue and the bridge refuses to apply it when the live frame no longer
matches that value.
"""
from __future__ import annotations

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
    click_scene,
    wait_status,
)
from tests.preview.test_scene_set_edit_browser import (  # noqa: E402
    run_browser_scene,
)

pytestmark = pytest.mark.browser


def _write_scene_feedback(page, scene_id: str, text: str) -> None:
    page.fill("#dpb-scene-feedback", text)
    page.press("#dpb-scene-feedback", "Tab")
    page.wait_for_function(
        "sceneId => {"
        "  var scene = window.DPB_SCENE_DEBUG().scenes.filter(function (s) {"
        "    return s.sceneId === sceneId; })[0];"
        "  return !!(scene && scene.feedbackCount > 0 && !scene.feedbackDirty);"
        "}",
        arg=scene_id,
    )


def test_real_shell_authors_per_scene_feedback_for_the_floor() -> None:
    def script(page, observed) -> None:
        wait_status(page, "active")
        page.click('.dpb-scene-dir[data-direction-id="direction-a"]')
        _write_scene_feedback(page, "scene-common", "公共场景：状态正确")
        check_scene(page)
        click_scene(page, "scene-a-1")
        _write_scene_feedback(page, "scene-a-1", "A 第一步：信息层级清楚")
        check_scene(page)
        click_scene(page, "scene-a-2")
        _write_scene_feedback(page, "scene-a-2", "A 第二步：可以确认")
        check_scene(page)
        observed["debug"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")
        # The global feedback field stays empty: the floor is satisfied by
        # the real per-scene records the shell just wrote.
        assert page.locator("#dpb-feedback").input_value() == ""
        with page.expect_response(
            lambda r: r.url.endswith("/decide")
        ) as response:
            page.click("#dpb-btn-approve")
        response.value
        observed["submitted"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert observed["submitted"] is True
        assert result["confirmed"] is True
        scene_result = result["scene_set_result"]
        assert scene_result["globalFeedback"] == ""
        assert result["floor_pass"] is True
        expected = {
            "scene-common": "公共场景：状态正确",
            "scene-a-1": "A 第一步：信息层级清楚",
            "scene-a-2": "A 第二步：可以确认",
        }
        for scene_id, text in expected.items():
            scene = next(
                item for item in scene_result["scenes"]
                if item["sceneId"] == scene_id
            )
            assert [item["text"] for item in scene["data"]["feedback"]] == [
                text
            ], scene["data"]["feedback"]
            items = [
                item for item in scene_result["handoff"]["items"]
                if item["kind"] == "feedback" and item["feedbackId"].startswith(
                    f"feedback-{scene_id}-"
                )
            ]
            assert items and items[0]["disposition"] == "current-intent", items
        assert observed["pageErrors"] == []


def test_replay_rejects_a_mismatched_old_value() -> None:
    def script(page, observed) -> None:
        wait_status(page, "active")
        binding = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().scenes.filter(function (s) {"
            "  return s.sceneId === 'scene-common'; })[0].binding"
        )
        bad = page.evaluate(
            """binding => new Promise(function (resolve, reject) {
              var frame = document.querySelector('iframe.dpb-proto-frame');
              var requestId = 'probe-replay-bad';
              var settled = false;
              function onMessage(event) {
                var data = event.data;
                if (!data || !data.dpbSceneReplayResult) return;
                if (data.dpbSceneReplayResult.requestId !== requestId) return;
                settled = true;
                window.removeEventListener('message', onMessage);
                resolve(data.dpbSceneReplayResult);
              }
              window.addEventListener('message', onMessage);
              setTimeout(function () {
                if (!settled) reject(new Error('replay reply timeout'));
              }, 3000);
              frame.contentWindow.postMessage({ dpbScene: {
                protocolVersion: 1,
                type: 'replay',
                requestId: requestId,
                binding: binding,
                segments: [{
                  wrapperHash: 'probe-wrapper',
                  edits: [{
                    locator: '#s-common',
                    property: 'background-color',
                    oldValue: 'rgb(1, 2, 3)',
                    value: 'rgb(4, 5, 6)'
                  }]
                }]
              } }, '*');
            })""",
            binding,
        )
        observed["badReplay"] = bad
        assert bad["status"] == "failed", bad
        assert "old-value-mismatch" in bad["reason"], bad

        good = page.evaluate(
            """binding => new Promise(function (resolve, reject) {
              var frame = document.querySelector('iframe.dpb-proto-frame');
              var requestId = 'probe-replay-good';
              var settled = false;
              function onMessage(event) {
                var data = event.data;
                if (!data || !data.dpbSceneReplayResult) return;
                if (data.dpbSceneReplayResult.requestId !== requestId) return;
                settled = true;
                window.removeEventListener('message', onMessage);
                resolve(data.dpbSceneReplayResult);
              }
              window.addEventListener('message', onMessage);
              setTimeout(function () {
                if (!settled) reject(new Error('replay reply timeout'));
              }, 3000);
              frame.contentWindow.postMessage({ dpbScene: {
                protocolVersion: 1,
                type: 'replay',
                requestId: requestId,
                binding: binding,
                segments: [{
                  wrapperHash: 'probe-wrapper',
                  edits: [{
                    locator: '#s-common',
                    property: 'background-color',
                    oldValue: '',
                    value: 'rgb(4, 5, 6)'
                  }]
                }]
              } }, '*');
            })""",
            binding,
        )
        observed["goodReplay"] = good
        assert good["status"] == "restored", good
        assert page.frame_locator("iframe.dpb-proto-frame").locator(
            "#s-common"
        ).evaluate(
            "el => el.style.getPropertyValue('background-color')"
        ) == "rgb(4, 5, 6)"
        page.click("#dpb-abort")
        page.wait_for_selector("#dpb-abort-popover:not([hidden])")
        with page.expect_response(lambda r: r.url.endswith("/decide")):
            page.click("#dpb-abort-confirm")
        observed["aborted"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert observed["aborted"] is True
        assert result["aborted"] is True
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []
