#!/usr/bin/env python3
"""T-174: real-browser proof of scene edit settlement, switch and replay.

The adapter drives the actual review page served by ``collect_review``: a real
sandboxed iframe, the injected bridge, the shell's scene navigation and the
React visual editor. Assertions read visible DOM/focus/status and durable
records, not an internal JavaScript Map.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
_TESTS_ROOT = _PKG_ROOT / "tests"
for _path in (_PKG_ROOT, _TESTS_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from design_playbook.mcp.preview import review_session, transaction  # noqa: E402
from tests.preview.test_scene_set_browser import (  # noqa: E402
    SceneReviewBrowser,
    check_scene,
    click_scene,
    multi_scene_html,
    scene_input,
    wait_status,
)

pytestmark = pytest.mark.browser


def capture(page, name: str) -> None:
    root = os.environ.get("DPB_T174_EVIDENCE_DIR")
    if not root:
        return
    target = Path(root)
    target.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(target / f"{name}.png"), full_page=True)


def save_observed(name: str, observed: dict) -> None:
    root = os.environ.get("DPB_T174_EVIDENCE_DIR")
    if not root:
        return
    target = Path(root)
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{name}.json").write_text(
        json.dumps(observed, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def run_browser_scene(
    preview_dir: Path, script, *, scene_set_input: dict | None = None,
    html: str | None = None, round_n: int = 1,
    source_path: Path | None = None,
) -> tuple[dict, dict]:
    prototype = source_path or preview_dir / f"round-{round_n}.html"
    if source_path is None and not prototype.is_file():
        prototype.write_text(html or multi_scene_html(), encoding="utf-8")
    before = hashlib.sha256(prototype.read_bytes()).hexdigest()
    adapter = SceneReviewBrowser(script)
    result = transaction.run_preview_transaction(
        path_arg=str(prototype), html=None, summary="场景编辑浏览器闭环",
        round_n=round_n, report_ref="report.md", options=["确认通过", "需要修改"],
        collect=lambda *args, **kwargs: review_session.collect_review(
            *args, browser_adapter=adapter, **kwargs),
        scene_set=scene_set_input or scene_input(),
    )
    adapter.observed["sourceHashBefore"] = before
    adapter.observed["sourceHashAfter"] = hashlib.sha256(
        prototype.read_bytes()
    ).hexdigest()
    return result, adapter.observed


def open_visual_editor(page) -> None:
    page.click("#dpb-tab-visual")
    page.wait_for_selector("#dpb-react-editor-root .dpb-react-empty, #dpb-react-editor-root .dpb-react-fields")


def select_for_visual_edit(page, selector: str) -> None:
    frame = page.frame_locator("iframe.dpb-proto-frame")
    frame.locator(selector).evaluate("el => el.click()")
    page.wait_for_function(
        "selector => {"
        "  var root = document.getElementById('dpb-react-editor-root');"
        "  if (!root) return false;"
        "  var el = root.querySelector('.dpb-react-selection');"
        "  return !!(el && el.textContent.indexOf(selector) >= 0);"
        "}",
        arg=selector,
    )


def set_background(page, value: str) -> None:
    field = page.locator(
        '#dpb-react-editor-root .dpb-react-field[data-property="background-color"] input'
    )
    field.fill(value)
    field.press("Enter")
    page.wait_for_function(
        "value => {"
        "  var batch = JSON.parse(document.getElementById('dpb-visual-edits-json').value || '{}');"
        "  return Array.isArray(batch.edits) && batch.edits.some(function (edit) {"
        "    return edit.property === 'background-color' && edit.newValue === value;"
        "  });"
        "}",
        arg=value,
    )


def frame_style(page, selector: str, prop: str) -> str:
    return page.frame_locator("iframe.dpb-proto-frame").locator(selector).evaluate(
        "(el, prop) => el.style.getPropertyValue(prop)", prop
    )


def test_scene_edit_immediate_confirm_switch_cancel_and_replay() -> None:
    def script(page, observed) -> None:
        decide_requests: list[str] = []
        page.on(
            "request",
            lambda request: decide_requests.append(request.url)
            if request.url.endswith("/decide") else None,
        )
        observed["decideRequests"] = decide_requests
        wait_status(page, "active")
        assert not page.locator("#dpb-tab-visual").is_disabled()
        page.click('.dpb-scene-dir[data-direction-id="direction-a"]')
        check_scene(page)
        click_scene(page, "scene-a-1")
        check_scene(page)

        # Real React edit through the real sandbox bridge.
        open_visual_editor(page)
        select_for_visual_edit(page, "#submit")
        set_background(page, "rgb(255, 0, 0)")
        assert frame_style(page, "#submit", "background-color") == "rgb(255, 0, 0)"
        observed["firstEdit"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")
        capture(page, "01-a1-first-edit")

        # Switching auto-drains instead of refusing: A1's segment is sealed
        # under its own activation and A2 activates.
        page.click('.dpb-scene-btn[data-scene-id="scene-a-2"]')
        wait_status(page, "active")
        page.wait_for_function(
            "() => window.dpbVisualEditorState "
            "&& window.dpbVisualEditorState().ready === true"
        )
        observed["editorReconnectAfterSwitch"] = page.evaluate(
            "() => window.dpbVisualEditorState()"
        )
        a1_after_switch = page.evaluate("() => window.DPB_SCENE_DEBUG().scenes[1]")
        assert a1_after_switch["visualBatches"][0]["live"] is True
        observed["a1AfterSwitch"] = a1_after_switch
        capture(page, "02-a2-after-drain-switch")

        # Revisit A1: a clean frame replays the sealed segment and records a
        # replay receipt that references the original wrapper.
        click_scene(page, "scene-a-1")
        page.wait_for_function(
            "() => { var scenes = window.DPB_SCENE_DEBUG().scenes;"
            " var scene = scenes.filter(function (item) {"
            "   return item.sceneId === 'scene-a-1'; })[0];"
            " return !!(scene && scene.replayReceipts.length === 1); }"
        )
        assert frame_style(page, "#submit", "background-color") == "rgb(255, 0, 0)"
        a1_revisit = page.evaluate("() => window.DPB_SCENE_DEBUG().scenes[1]")
        assert len(a1_revisit["replayReceipts"]) == 1
        assert a1_revisit["replayReceipts"][0]["status"] == "restored"
        assert a1_revisit["replayReceipts"][0]["hashes"] == [
            a1_after_switch["visualBatches"][0]["wrapperHash"]
        ]
        assert a1_revisit["activationIds"][-1] != a1_revisit["activationIds"][0]
        observed["a1Revisit"] = a1_revisit
        capture(page, "03-a1-replay-after-revisit")

        # 重访后编辑器没有待结算内容；固定 pending/drain，避免 settling 在下一帧前结束。
        restore_editor = page.evaluate_handle("""() => {
          var originalPending = window.dpbSceneEditorPending;
          var originalDrain = window.dpbDrainVisualEdits;
          var pending = function () { return true; };
          var drain = function () { return new Promise(function () {}); };
          window.dpbSceneEditorPending = pending;
          window.dpbDrainVisualEdits = drain;
          return function () {
            // 取消会重新挂载编辑器，不能用旧闭包覆盖新实例的钩子。
            if (window.dpbSceneEditorPending === pending) {
              window.dpbSceneEditorPending = originalPending;
            }
            if (window.dpbDrainVisualEdits === drain) {
              window.dpbDrainVisualEdits = originalDrain;
            }
          };
        }""")
        try:
            page.click('.dpb-scene-btn[data-scene-id="scene-a-2"]')
            page.wait_for_selector('#dpb-scene-cancel-nav:not([hidden])')
            # 已捕获的 drain 仍 pending；取消前恢复钩子，避免影响重新激活。
            restore_editor.evaluate("restore => restore()")
            page.click('#dpb-scene-cancel-nav')
        finally:
            # 只恢复钩子，不 resolve 被取消的 drain，以免旧批次在新激活上结算。
            restore_editor.evaluate("restore => restore()")
            restore_editor.dispose()

        wait_status(page, "active")
        page.wait_for_function(
            "() => { var el = document.activeElement;"
            " return !!(el && el.getAttribute('data-scene-id') === 'scene-a-1'); }"
        )
        observed["cancelledScene"] = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().currentSceneId"
        )
        observed["cancelledFocusScene"] = page.evaluate(
            "() => (document.activeElement || {}).getAttribute"
            " && document.activeElement.getAttribute('data-scene-id')"
        )
        assert observed["cancelledScene"] == "scene-a-1"
        capture(page, "04-cancelled-navigation")

        # Edit again on the revisited activation: a new segment, new values.
        select_for_visual_edit(page, "#submit")
        set_background(page, "rgb(0, 0, 255)")
        assert frame_style(page, "#submit", "background-color") == "rgb(0, 0, 255)"
        check_scene(page)

        # Finish A2 and its inspection, then make an edit and press Confirm
        # immediately. The block comes from the now-stale inspection, not from
        # submitting an empty old batch; no POST leaves.
        click_scene(page, "scene-a-2")
        check_scene(page)
        select_for_visual_edit(page, "#submit")
        set_background(page, "rgb(0, 128, 0)")
        page.click("#dpb-btn-approve")
        page.wait_for_function(
            "() => (document.getElementById('dpb-toasts').textContent || '')"
            ".trim().length > 0"
        )
        assert decide_requests == []
        observed["blockedBeforeCheck"] = page.locator("#dpb-scene-status").inner_text()
        capture(page, "05-confirm-blocked-needs-latest-check")
        check_scene(page)
        with page.expect_response(lambda r: r.url.endswith("/decide")) as response:
            page.click("#dpb-btn-approve")
        response.value
        observed["submitted"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert observed["submitted"] is True
        assert result["confirmed"] is True
        scene_result = result["scene_set_result"]
        a1 = next(s for s in scene_result["scenes"] if s["sceneId"] == "scene-a-1")
        a2 = next(s for s in scene_result["scenes"] if s["sceneId"] == "scene-a-2")
        assert len(a1["data"]["visualBatches"]) == 2
        assert len(a1["data"]["replayReceipts"]) >= 1
        assert all(
            receipt["status"] == "restored"
            for receipt in a1["data"]["replayReceipts"]
        )
        assert len(a2["data"]["visualBatches"]) == 1
        a1_items = [
            item for item in scene_result["handoff"]["items"]
            if item["kind"] == "visual-edit" and item["binding"]["sceneId"] == "scene-a-1"
        ]
        assert len(a1_items) == 1
        assert a1_items[0]["payload"]["oldValue"] == ""
        assert a1_items[0]["payload"]["newValue"] == "rgb(0, 0, 255)"
        assert len(a1_items[0]["contributingEdits"]) == 2
        assert result["anchors"] == []
        assert "visual_edits" not in result
        assert "visual_handoff" not in result
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []
        assert observed["sourceHashBefore"] == observed["sourceHashAfter"]
        reread = transaction.read_scene_set_result(preview_dir, 1)
        assert reread["handoff"]["items"] == scene_result["handoff"]["items"]
        save_observed("01-scene-edit-observed", observed)


def test_abort_after_edit_writes_no_confirm() -> None:
    def script(page, observed) -> None:
        wait_status(page, "active")
        page.click('.dpb-scene-dir[data-direction-id="direction-a"]')
        click_scene(page, "scene-a-1")
        open_visual_editor(page)
        select_for_visual_edit(page, "#submit")
        set_background(page, "rgb(10, 20, 30)")
        observed["debugBeforeAbort"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")
        page.click("#dpb-abort")
        page.wait_for_selector("#dpb-abort-popover:not([hidden])")
        with page.expect_response(lambda r: r.url.endswith("/decide")):
            page.click("#dpb-abort-confirm")
        observed["aborted"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert observed["aborted"] is True
        assert result["confirmed"] is False
        assert result["aborted"] is True
        assert result["confirm_record_path"] == ""
        assert not (preview_dir / "confirm-round-1.json").exists()
        reread = transaction.read_scene_set_result(preview_dir, 1)
        assert reread["intent"] == "abort"
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []
        save_observed("02-scene-abort-observed", observed)


def _confirm_scene_flow(page, observed, *, expect_text: str = "") -> None:
    wait_status(page, "active")
    if expect_text:
        assert page.frame_locator("iframe.dpb-proto-frame").locator(
            "#s-common"
        ).inner_text().find(expect_text) >= 0
    page.click('.dpb-scene-dir[data-direction-id="direction-a"]')
    check_scene(page)
    click_scene(page, "scene-a-1")
    check_scene(page)
    click_scene(page, "scene-a-2")
    check_scene(page)
    page.fill("#dpb-feedback", "真实浏览器确认")
    with page.expect_response(lambda r: r.url.endswith("/decide")):
        page.click("#dpb-btn-approve")
    observed["submitted"] = True


def test_source_change_then_new_round_reobserves() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        prototype = preview_dir / "round-1.html"
        original = multi_scene_html()
        prototype.write_text(original, encoding="utf-8")

        first_observed: dict = {}
        first, first_observed = run_browser_scene(
            preview_dir, lambda page, observed: _confirm_scene_flow(
                page, observed
            ),
        )
        assert first["confirmed"] is True
        confirm_one = preview_dir / "confirm-round-1.json"
        confirm_bytes = confirm_one.read_bytes()
        old_result = transaction.read_scene_set_result(preview_dir, 1)

        # External test action: change the business source after the Preview
        # round; the recorded round is then stale for current application.
        changed = original.replace("公共状态", "公共状态（源已修改）")
        prototype.write_text(changed, encoding="utf-8")
        from design_playbook.mcp.preview.integrity import inspect_preview

        stale = inspect_preview(preview_dir)
        assert stale.scene_set_current is not None
        assert stale.scene_set_current["currentValidity"] == "stale"
        assert stale.scene_set_current["recordedConfirmed"] is True

        second_input = scene_input()
        second_input["revision"] = 2
        second_observed: dict = {}

        def second_script(page, observed) -> None:
            _confirm_scene_flow(page, observed, expect_text="源已修改")
            capture(page, "06-source-changed-new-round")

        second, second_observed = run_browser_scene(
            preview_dir,
            second_script,
            round_n=2,
            scene_set_input=second_input,
            source_path=prototype,
        )
        assert second["confirmed"] is True
        assert second["scene_set_result"]["binding"]["revision"] == 2
        assert second["scene_set_result"]["binding"]["setDigest"] != (
            old_result["binding"]["setDigest"]
        )
        assert confirm_one.read_bytes() == confirm_bytes
        reread = transaction.read_scene_set_result(preview_dir, 1)
        assert reread["recordedResult"] == old_result["recordedResult"]
        assert reread["readValidity"]["currentValidity"] == "stale"
        assert first_observed["sourceHashBefore"] == first_observed["sourceHashAfter"]
        assert second_observed["sourceHashBefore"] == second_observed["sourceHashAfter"]
        assert second_observed["pageErrors"] == []
        assert second_observed["policyViolations"] == []
        save_observed("04-scene-source-change-observed", {
            "first": first_observed,
            "second": second_observed,
            "recordedOldResult": old_result,
        })


def test_revise_after_visual_edit_saves_partial_without_confirm() -> None:
    def script(page, observed) -> None:
        wait_status(page, "active")
        page.click('.dpb-scene-dir[data-direction-id="direction-a"]')
        click_scene(page, "scene-a-1")
        open_visual_editor(page)
        select_for_visual_edit(page, "#submit")
        set_background(page, "rgb(7, 8, 9)")
        observed["beforeRevise"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")
        revise = page.locator('button[name="choice"][value="需要修改"]')
        with page.expect_response(lambda r: r.url.endswith("/decide")):
            revise.click()
        page.wait_for_load_state("domcontentloaded")
        observed["revised"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert observed["revised"] is True
        assert result["confirmed"] is False
        assert result["confirm_record_path"] == ""
        assert result["scene_set_result"]["intent"] == "revise"
        assert not (preview_dir / "confirm-round-1.json").exists()
        reread = transaction.read_scene_set_result(preview_dir, 1)
        assert reread["intent"] == "revise"
        a1 = next(
            scene for scene in reread["scenes"] if scene["sceneId"] == "scene-a-1"
        )
        assert a1["data"]["visualBatches"]
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []
        save_observed("03-scene-revise-observed", observed)
