#!/usr/bin/env python3
"""T-173: real browser proof of scene activation, isolation and coverage.

The adapter drives the actual review page served by ``collect_review``: the
real sandboxed iframe, the injected bridge, the shell's scene navigation and
the HTTP POST boundary. Assertions read the visible DOM/focus/status and the
durable records, not an internal JS Map.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

_PKG_ROOT = Path(__file__).resolve().parents[2]
for _path in (_PKG_ROOT, _PKG_ROOT / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from design_playbook.mcp.preview import review_session, transaction  # noqa: E402
from design_playbook.mcp.preview.pin_bridge import (  # noqa: E402
    build_visual_edit_bridge_script,
)

try:
    from playwright.sync_api import sync_playwright  # noqa: E402
except ImportError:  # pragma: no cover - only the browser tests need it
    sync_playwright = None

from preview_e2e_helpers import dismiss_onboarding  # noqa: E402

pytestmark = pytest.mark.browser


def multi_scene_html() -> str:
    """One HTML backing two directions, two steps each, plus a common scene.

    Every state builds the same ``#submit`` button through ``show()``, so A
    and B genuinely share one selector. ``a2`` exposes a user-triggered state
    change that does NOT call the bridge invalidation: the bridge's declared
    checks must catch it. ``a2`` also schedules an explicit invalidate-then-
    change host timer, proving the host-side contract.
    """
    return """<!doctype html><html><head><meta charset="utf-8">
<title>multiscene</title>
<style>
html,body{margin:0;font:16px/1.5 system-ui,sans-serif;color:#0f172a;background:#fff}
section{padding:56px 64px;font-size:22px}
button{font-size:16px;padding:10px 18px;margin-left:18px;border:1px solid #c7d2fe;border-radius:8px;background:#eef2ff;color:#1e3a8a}
</style></head><body>
<div id="host"></div>
<script>
var T = {
  common: '<section id="s-common">公共状态</section>',
  a1: '<section id="s-a1">A 第一步 <button id="submit">提交</button></section>',
  a2: '<section id="s-a2">A 第二步 <button id="submit">提交</button><button id="swap">切换状态</button></section>',
  b1: '<section id="s-b1">B 第一步 <button id="submit">提交</button></section>',
  b2: '<section id="s-b2">B 第二步 <button id="submit">提交</button></section>'
};
function show(kind) {
  document.getElementById('host').innerHTML = T[kind] || '';
  var swap = document.getElementById('swap');
  if (swap) {
    swap.addEventListener('click', function () {
      // A host user event that changes the declared state without asking the
      // bridge first. The next declared check must fail and invalidate.
      show('b1');
    });
  }
}
window.DPB_SCENE_HANDLERS = {
  common: function () { show('common'); },
  a1: function () { show('a1'); },
  a2: function () { show('a2'); },
  b1: function () { show('b1'); },
  b2: function () { show('b2'); }
};
</script>
</body></html>"""


def scene_input() -> dict:
    return {
        "schemaVersion": 1,
        "setId": "set-browser",
        "revision": 1,
        "directions": [
            {"id": "direction-a", "label": "方向 A"},
            {"id": "direction-b", "label": "方向 B"},
        ],
        "sources": [],
        "scenes": [
            {
                "id": "scene-common", "label": "公共场景", "directionId": None,
                "stepId": "step-0", "stateId": "state-0", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "common",
                    "checks": [{"selector": "#s-common", "kind": "visible"}],
                },
            },
            {
                "id": "scene-a-1", "label": "A 第一步", "directionId": "direction-a",
                "stepId": "step-1", "stateId": "state-1", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "a1",
                    "checks": [{"selector": "#s-a1", "kind": "visible"}],
                },
            },
            {
                "id": "scene-a-2", "label": "A 第二步", "directionId": "direction-a",
                "stepId": "step-2", "stateId": "state-2", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "a2",
                    "checks": [{"selector": "#s-a2", "kind": "visible"}],
                },
            },
            {
                "id": "scene-b-1", "label": "B 第一步", "directionId": "direction-b",
                "stepId": "step-1", "stateId": "state-1", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "b1",
                    "checks": [{"selector": "#s-b1", "kind": "visible"}],
                },
            },
            {
                "id": "scene-b-2", "label": "B 第二步", "directionId": "direction-b",
                "stepId": "step-2", "stateId": "state-2", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "b2",
                    "checks": [{"selector": "#s-b2", "kind": "visible"}],
                },
            },
        ],
        "initialSceneId": "scene-common",
        "ddBinding": {
            "entryId": "DD-0001",
            "candidateByDirection": {
                "direction-a": "cand-a",
                "direction-b": "cand-b",
            },
        },
    }


def g10_report(decision_id: str, candidate: str) -> str:
    """A complete DD entry whose confirmation points at the preview round."""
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


def capture(page, name: str) -> None:
    """Save a real screenshot when the evidence run asks for artifacts."""
    root = os.environ.get("DPB_T173_EVIDENCE_DIR")
    if not root:
        return
    target = Path(root)
    target.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(target / f"{name}.png"), full_page=True)


def save_observed(name: str, observed: dict) -> None:
    root = os.environ.get("DPB_T173_EVIDENCE_DIR")
    if not root:
        return
    target = Path(root)
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{name}.json").write_text(
        json.dumps(observed, ensure_ascii=False, indent=2), encoding="utf-8"
    )


class SceneReviewBrowser:
    """Drive the real review page; ``script`` runs the scenario in-page."""

    def __init__(self, script, *, viewport: dict | None = None):
        self.script = script
        self.viewport = viewport or {"width": 1280, "height": 900}
        self.observed: dict = {}

    def open(self, url: str) -> None:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport=self.viewport)
                page.set_default_timeout(12000)
                page.add_init_script(
                    "window.DPB_SCENE_DEBUG_ENABLED = true;"
                    "window.__sceneMessages = [];"
                    "window.__policyViolations = [];"
                    "window.addEventListener('securitypolicyviolation', function (event) {"
                    "  window.__policyViolations.push({"
                    "    directive: event.violatedDirective,"
                    "    blocked: event.blockedURI"
                    "  });"
                    "});"
                    "window.addEventListener('message', function (event) {"
                    "  var data = event.data;"
                    "  if (!data) return;"
                    "  var keys = Object.keys(data);"
                    "  if (keys.indexOf('dpbSceneHello') >= 0 ||"
                    "      keys.indexOf('dpbScene') >= 0 ||"
                    "      keys.indexOf('dpbPinHello') >= 0) {"
                    "    window.__sceneMessages.push({keys: keys,"
                    "      sourceIsFrame: event.source ==="
                    "        (document.querySelector('iframe.dpb-proto-frame') || {}).contentWindow});"
                    "  }"
                    "});"
                )
                errors: list[str] = []
                page.on(
                    "pageerror",
                    lambda error: errors.append(
                        (str(error)[:300] + " | " + (error.stack or ""))[:900]
                    ),
                )
                page.goto(url, wait_until="networkidle")
                dismiss_onboarding(page)
                page.wait_for_selector("#dpb-scene-strip")
                try:
                    self.script(page, self.observed)
                except Exception:
                    self.observed["failureDump"] = page.evaluate(
                        """() => ({
                          phase: document.getElementById('dpb-scene-strip')?.getAttribute('data-phase'),
                          status: document.getElementById('dpb-scene-status')?.textContent,
                          coverage: document.getElementById('dpb-scene-coverage')?.textContent,
                          debug: window.DPB_SCENE_DEBUG ? window.DPB_SCENE_DEBUG() : null,
                          msgs: window.__sceneMessages,
                        })"""
                    )
                    raise
                self.observed["pageErrors"] = errors
                try:
                    page.wait_for_load_state("load", timeout=3000)
                except Exception:  # noqa: BLE001 - navigation may already be closed
                    pass
                try:
                    self.observed["policyViolations"] = page.evaluate(
                        "window.__policyViolations || []"
                    )
                except Exception:  # noqa: BLE001 - the done page may already be closed
                    self.observed["policyViolations"] = []
            finally:
                browser.close()

    def close(self, _handle: object) -> None:
        pass


def run_browser_scene(
    preview_dir: Path, script, *, scene_set_input: dict | None = None,
    html: str | None = None, viewport: dict | None = None,
) -> tuple[dict, dict]:
    prototype = preview_dir / "round-1.html"
    prototype.write_text(html or multi_scene_html(), encoding="utf-8")
    adapter = SceneReviewBrowser(script, viewport=viewport)
    result = transaction.run_preview_transaction(
        path_arg=str(prototype), html=None, summary="多场景浏览器闭环",
        round_n=1, report_ref="report.md", options=["确认通过", "需要修改"],
        collect=lambda *args, **kwargs: review_session.collect_review(
            *args, browser_adapter=adapter, **kwargs),
        scene_set=scene_set_input or scene_input(),
    )
    return result, adapter.observed


def scene_status(page) -> str:
    return page.locator("#dpb-scene-strip").get_attribute("data-phase") or ""


def wait_status(page, status: str) -> None:
    page.wait_for_function(
        "status => document.getElementById('dpb-scene-strip')"
        ".getAttribute('data-phase') === status",
        arg=status,
    )


def click_scene(page, scene_id: str) -> None:
    page.click(f'.dpb-scene-btn[data-scene-id="{scene_id}"]')
    wait_status(page, "active")


def check_scene(page) -> None:
    page.click("#dpb-scene-check")
    page.wait_for_function(
        "() => document.getElementById('dpb-scene-check')"
        ".getAttribute('aria-pressed') === 'true'"
    )


def test_multi_direction_activation_isolation_and_confirm() -> None:
    def script(page, observed) -> None:
        decide_requests: list[str] = []
        page.on(
            "request",
            lambda request: decide_requests.append(request.url)
            if request.url.endswith("/decide") else None,
        )
        observed["decideRequests"] = decide_requests
        frame = page.frame_locator("iframe.dpb-proto-frame")
        # Initial common scene activates automatically.
        wait_status(page, "active")
        visual_tab = page.locator("#dpb-tab-visual")
        # T-174 opens the scene visual editor; T-173's closed-editor assertion
        # is superseded by the edit settlement slice.
        assert not visual_tab.is_disabled()
        assert visual_tab.get_attribute("aria-disabled") is None
        assert page.locator("iframe.dpb-proto-frame").get_attribute(
            "sandbox"
        ) == "allow-scripts"
        assert frame.locator("#s-common").is_visible()
        assert page.locator("#dpb-scene-check").get_attribute("aria-pressed") == (
            "false"
        )
        assert "请选择方向" in page.locator("#dpb-scene-coverage").inner_text()
        observed["initial"] = {
            "status": scene_status(page),
            "coverage": page.locator("#dpb-scene-coverage").inner_text(),
        }
        capture(page, "01-initial-common-active")

        # Direction selection is explicit; unselected direction scenes hidden.
        page.click('.dpb-scene-dir[data-direction-id="direction-a"]')
        assert page.locator(
            '.dpb-scene-btn[data-scene-id="scene-a-1"]'
        ).is_visible()
        assert page.locator(
            '.dpb-scene-btn[data-scene-id="scene-b-1"]'
        ).is_hidden()
        observed["direction"] = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().selectedDirectionId"
        )
        # Selecting a direction is not the final confirmation: with coverage
        # missing the confirm CTA must refuse and no decision request may leave.
        page.click("#dpb-btn-approve")
        page.wait_for_timeout(250)
        assert decide_requests == []
        observed["selectionNotConfirm"] = page.locator(
            "#dpb-scene-status"
        ).inner_text()

        # Check the common scene, then every A scene.
        check_scene(page)
        click_scene(page, "scene-a-1")
        assert frame.locator("#s-a1").is_visible()
        check_scene(page)
        # Same selector #submit lives in every state; anchor it in A.
        frame.locator("#submit").click()
        page.wait_for_selector("#dpb-anno-popover")
        page.fill("#dpb-anno-input", "A 的提交按钮")
        page.keyboard.press("Enter")
        page.wait_for_selector("#dpb-anchors .dpb-anchor")
        a_selector = page.evaluate(
            "() => JSON.parse(document.getElementById('dpb-anchors-json')"
            ".value || '[]')[0].selector"
        )
        assert a_selector == "#submit"
        click_scene(page, "scene-a-2")
        assert frame.locator("#s-a2").is_visible()
        check_scene(page)
        # Revisit A1: a leave + a fresh activation, never a reused one.
        click_scene(page, "scene-a-1")
        wait_status(page, "active")
        a1_ids = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().scenes[1].activationIds"
        )
        assert len(a1_ids) >= 2 and len(set(a1_ids)) == len(a1_ids)
        observed["revisitActivationIds"] = a1_ids
        click_scene(page, "scene-a-2")
        wait_status(page, "active")
        observed["a1"] = {
            "status": scene_status(page),
            "coverage": page.locator("#dpb-scene-coverage").inner_text(),
        }

        # A host state change without a prior invalidate: the bridge's
        # declared checks must fail and revoke the epoch.
        frame.locator("body").evaluate("() => show('b1')")
        wait_status(page, "blocked")
        assert page.locator("#dpb-scene-check").is_disabled()
        assert page.locator("#dpb-scene-check").get_attribute("aria-pressed") == (
            "false"
        )
        observed["invalidated"] = {
            "status": scene_status(page),
            "statusText": page.locator("#dpb-scene-status").inner_text(),
            "coverage": page.locator("#dpb-scene-coverage").inner_text(),
            "debug": page.evaluate("() => window.DPB_SCENE_DEBUG()"),
        }
        capture(page, "02-directions-a-blocked-after-host-change")

        # Restoring the old DOM does not resurrect the dead epoch.
        frame.locator("body").evaluate("() => show('a2')")
        page.wait_for_timeout(300)
        assert scene_status(page) == "blocked"
        observed["restoredDom"] = scene_status(page)

        # Changing direction clears every inspection (including the common
        # scene checked under A) and switches out of the blocked scene.
        page.click('.dpb-scene-dir[data-direction-id="direction-b"]')
        wait_status(page, "active")
        assert page.locator("#dpb-scene-check").get_attribute("aria-pressed") == (
            "false"
        )
        checked = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().checkedSceneIds"
        )
        assert checked == []
        observed["direction_change_cleared"] = checked

        # Check B: common, B1 (anchor the same #submit), B2.
        check_scene(page)
        click_scene(page, "scene-b-1")
        assert frame.locator("#s-b1").is_visible()
        check_scene(page)
        frame.locator("#submit").click()
        page.wait_for_selector("#dpb-anno-popover")
        page.fill("#dpb-anno-input", "B 的提交按钮")
        page.keyboard.press("Enter")
        page.wait_for_selector("#dpb-anchors .dpb-anchor")
        # A new anchor is review content: the earlier check is stale and must
        # be repeated before the scene can count again (P-18/A11).
        check_scene(page)
        click_scene(page, "scene-b-2")
        assert frame.locator("#s-b2").is_visible()
        check_scene(page)
        observed["b_final"] = {
            "status": scene_status(page),
            "coverage": page.locator("#dpb-scene-coverage").inner_text(),
            "anchorList": page.evaluate(
                "() => JSON.parse(document.getElementById('dpb-anchors-json')"
                ".value || '[]').map(a => a.selector)"
            ),
        }
        capture(page, "03-direction-b-checked-ready-to-confirm")

        page.fill("#dpb-feedback", "方向 B 三个场景都已检查")
        with page.expect_response(lambda r: r.url.endswith("/decide")) as response:
            page.click("#dpb-btn-approve")
        response.value
        observed["submitted"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(preview_dir, script)
        assert observed["submitted"] is True
        assert observed["initial"]["status"] == "active"
        assert observed["direction"] == "direction-a"
        assert observed["invalidated"]["status"] == "blocked"
        assert observed["invalidated"]["debug"]["scenes"][2]["inspected"] is False
        assert result["confirmed"] is True
        scene_result = result["scene_set_result"]
        assert scene_result["scope"]["selectedDirectionId"] == "direction-b"
        assert scene_result["scope"]["requiredSceneIds"] == [
            "scene-common", "scene-b-1", "scene-b-2",
        ]
        assert scene_result["ddSelection"] == {
            "entryId": "DD-0001",
            "candidateId": "cand-b",
            "directionId": "direction-b",
        }
        a_scene = next(
            s for s in scene_result["scenes"] if s["sceneId"] == "scene-a-1"
        )
        b_scene = next(
            s for s in scene_result["scenes"] if s["sceneId"] == "scene-b-1"
        )
        assert a_scene["data"]["anchors"][0]["selector"] == "#submit"
        assert b_scene["data"]["anchors"][0]["selector"] == "#submit"
        assert a_scene["data"]["anchors"][0]["binding"]["sceneId"] == "scene-a-1"
        assert b_scene["data"]["anchors"][0]["binding"]["sceneId"] == "scene-b-1"
        assert a_scene["scopeStatus"] == "not-selected"
        assert all(
            item["status"] == "historical-only"
            for item in a_scene["evidenceStatus"]
        )
        confirm = transaction.load_scene_set_confirm(preview_dir, 1)
        assert confirm is not None
        assert confirm["ddSelection"]["candidateId"] == "cand-b"
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []
        # Close the service: the log reader keeps both same-selector anchors.
        reread = transaction.read_scene_set_result(preview_dir, 1)
        reread_a = next(
            s for s in reread["scenes"] if s["sceneId"] == "scene-a-1"
        )
        reread_b = next(
            s for s in reread["scenes"] if s["sceneId"] == "scene-b-1"
        )
        assert reread_a["data"]["anchors"][0]["comment"] == "A 的提交按钮"
        assert reread_b["data"]["anchors"][0]["comment"] == "B 的提交按钮"
        assert observed["selectionNotConfirm"]
        assert len(observed["decideRequests"]) == 1  # only the final confirm left

        # A06/A23: the user selected B and the confirm maps B. A DD entry that
        # writes A with the same decision_id must trip the existing G10 linkage
        # check; correcting it to B passes without any new gate.
        from design_playbook.scripts.g10_design_decisions import check_g10

        wrong = check_g10(
            g10_report(result["decision_id"], "cand-a"), preview_dir=preview_dir
        )
        assert any(item.rule_id == "G10.preview_link_broken" for item in wrong)
        assert any("cand-b" in item.message for item in wrong)
        right = check_g10(
            g10_report(result["decision_id"], "cand-b"), preview_dir=preview_dir
        )
        assert right == []
        observed["g10"] = {
            "wrongRules": [item.rule_id for item in wrong],
            "wrongMessages": [item.message for item in wrong],
            "rightFindings": len(right),
        }
        save_observed("01-multi-direction-observed", observed)

def activation_contract_html() -> str:
    """Document activation, async bridge startup, host timer and a missing key."""
    return """<!doctype html><html><head><meta charset="utf-8"></head><body>
<div id="host"><section id="s-doc">文档状态</section></div>
<script>
var TIMER_DONE = '<section id="timer-state">已完成</section>';
var TIMER_LIVE = '<section id="timer-state">处理中</section>';
var PROMISE_LIVE = '<section id="promise-state">加载中</section>';
window.DPB_SCENE_HANDLERS = {
  timer: function () {
    document.getElementById('host').innerHTML = TIMER_LIVE;
    setTimeout(function () {
      // The host contract: invalidate before replacing the declared state.
      window.DPBSceneBridge.invalidate('host-timer');
      document.getElementById('host').innerHTML = TIMER_DONE;
    }, 250);
  },
  promise: function () {
    document.getElementById('host').innerHTML = PROMISE_LIVE;
    return new Promise(function (resolve) {
      setTimeout(function () {
        document.getElementById('promise-state').textContent = '就绪';
        resolve();
      }, 120);
    });
  }
};
</script>
</body></html>"""


def activation_contract_input() -> dict:
    def scene(scene_id, activation, source_id="primary"):
        return {
            "id": scene_id, "label": scene_id, "directionId": None,
            "stepId": scene_id, "stateId": scene_id, "sourceId": source_id,
            "activation": activation,
        }
    # A source that carries several scenes must be bridge-only (F20), so the
    # document scene gets its own inline copy of the same prototype while the
    # bridge scenes stay on the primary source.
    return {
        "schemaVersion": 1, "setId": "set-activation", "revision": 1,
        "directions": [],
        "sources": [{
            "id": "doc-source", "html": activation_contract_html(),
        }],
        "scenes": [
            scene("doc", {"kind": "document"}, source_id="doc-source"),
            scene("timer", {"kind": "bridge", "key": "timer", "checks": [
                {"selector": "#timer-state", "kind": "text",
                 "equals": "处理中"}]}),
            scene("promise", {"kind": "bridge", "key": "promise", "checks": [
                {"selector": "#promise-state", "kind": "text",
                 "equals": "就绪"}]}),
            scene("missing", {"kind": "bridge", "key": "not-registered",
                              "checks": [{"selector": "#missing", "kind": "visible"}]}),
        ],
        "initialSceneId": "doc",
    }


def test_document_async_and_missing_bridge_are_distinct() -> None:
    def script(page, observed) -> None:
        frame = page.frame_locator("iframe.dpb-proto-frame")
        wait_status(page, "active")
        assert frame.locator("#s-doc").is_visible()
        observed["doc"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")

        page.click('.dpb-scene-btn[data-scene-id="missing"]')
        wait_status(page, "blocked")
        observed["missing"] = {
            "status": page.locator("#dpb-scene-status").inner_text(),
            "debug": page.evaluate("() => window.DPB_SCENE_DEBUG()"),
        }
        assert "handler-missing" in observed["missing"]["status"]
        assert observed["missing"]["debug"]["scenes"][3]["phase"] == "blocked"

        page.click('.dpb-scene-btn[data-scene-id="timer"]')
        wait_status(page, "active")
        assert frame.locator("#timer-state").inner_text() == "处理中"
        # The host timer invalidates before changing the text; the old epoch
        # must stop owning check credit.
        wait_status(page, "blocked")
        observed["timer"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")
        assert observed["timer"]["scenes"][1]["invalidations"] == 1
        assert page.locator("#dpb-scene-check").is_disabled()

        page.click('.dpb-scene-btn[data-scene-id="promise"]')
        wait_status(page, "active")
        assert frame.locator("#promise-state").inner_text() == "就绪"
        observed["promise"] = page.evaluate("() => window.DPB_SCENE_DEBUG()")

        page.evaluate(
            "() => {"
            " document.getElementById('dpb-skip-popover').hidden = false;"
            " document.getElementById('dpb-skip-confirm').click();"
            "}"
        )
        # The scene interceptor defers the resubmit one task past the shell's
        # busy guard; let the POST leave before the adapter closes.
        page.wait_for_timeout(700)
        observed["skipped"] = True

    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = Path(tmp)
        result, observed = run_browser_scene(
            preview_dir, script, html=activation_contract_html(),
            scene_set_input=activation_contract_input(),
        )
        assert observed["skipped"] is True
        assert result["confirmed"] is False
        assert observed["doc"]["scenes"][0]["phase"] == "active"
        assert observed["missing"]["debug"]["scenes"][3]["phase"] == "blocked"
        assert observed["promise"]["scenes"][2]["phase"] == "active"
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []


def live_route_html() -> str:
    body = """<!doctype html><html><head><meta charset="utf-8"></head><body>
<div id="live">加载中</div>
<script>
window.DPB_SCENE_HANDLERS = {
  loading: function () { document.getElementById('live').textContent = '加载中'; },
  success: function () { document.getElementById('live').textContent = '成功'; }
};
</script>
"""
    return body + build_visual_edit_bridge_script() + "\n</body></html>"


def test_live_route_activates_through_embedded_bridge_and_confirms() -> None:
    page_bytes = live_route_html().encode("utf-8")
    requests_seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            requests_seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(page_bytes)

        def log_message(self, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    route = f"http://127.0.0.1:{server.server_port}/"

    def script(page, observed) -> None:
        frame = page.frame_locator("iframe.dpb-proto-frame")
        wait_status(page, "active")
        assert frame.locator("#live").inner_text() == "加载中"
        check_scene(page)
        page.click('.dpb-scene-btn[data-scene-id="live-success"]')
        wait_status(page, "active")
        assert frame.locator("#live").inner_text() == "成功"
        check_scene(page)
        capture(page, "04-live-route-success")
        page.fill("#dpb-feedback", "live route 两个状态均通过")
        with page.expect_response(lambda r: r.url.endswith("/decide")) as response:
            page.click("#dpb-btn-approve")
        response.value
        observed["submitted"] = True

    try:
        with tempfile.TemporaryDirectory() as tmp:
            preview_dir = Path(tmp)
            snapshot = preview_dir / "live-snapshot.html"
            snapshot.write_text(live_route_html(), encoding="utf-8")
            scene_input = {
                "schemaVersion": 1, "setId": "set-live", "revision": 1,
                "directions": [],
                "sources": [{
                    "id": "live", "path": str(snapshot),
                    "liveRouteUrl": route,
                }],
                "scenes": [
                    {
                        "id": "live-loading", "label": "加载中",
                        "directionId": None, "stepId": "loading",
                        "stateId": "loading", "sourceId": "live",
                        "activation": {
                            "kind": "bridge", "key": "loading",
                            "checks": [{"selector": "#live", "kind": "text",
                                        "equals": "加载中"}],
                        },
                    },
                    {
                        "id": "live-success", "label": "成功",
                        "directionId": None, "stepId": "success",
                        "stateId": "success", "sourceId": "live",
                        "activation": {
                            "kind": "bridge", "key": "success",
                            "checks": [{"selector": "#live", "kind": "text",
                                        "equals": "成功"}],
                        },
                    },
                ],
                "initialSceneId": "live-loading",
            }
            result, observed = run_browser_scene(
                preview_dir, script, html=live_route_html(),
                scene_set_input=scene_input,
            )
        assert observed["submitted"] is True
        assert result["confirmed"] is True
        scene_result = result["scene_set_result"]
        live_scene = next(
            scene for scene in scene_result["scenes"]
            if scene["sceneId"] == "live-success"
        )
        assert live_scene["routeUrl"] == route
        assert scene_result["currentValidity"] == "current"
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []
        assert len(requests_seen) >= 2  # browser load + transaction observation
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def flat_scene_input() -> dict:
    """Three bridge scenes, no direction selection: the keyboard path."""
    return {
        "schemaVersion": 1, "setId": "set-flat", "revision": 1,
        "directions": [], "sources": [],
        "scenes": [
            {
                "id": "scene-common", "label": "公共场景", "directionId": None,
                "stepId": "step-0", "stateId": "state-0", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "common",
                    "checks": [{"selector": "#s-common", "kind": "visible"}],
                },
            },
            {
                "id": "scene-a-1", "label": "A 第一步", "directionId": None,
                "stepId": "step-1", "stateId": "state-1", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "a1",
                    "checks": [{"selector": "#s-a1", "kind": "visible"}],
                },
            },
            {
                "id": "scene-a-2", "label": "A 第二步", "directionId": None,
                "stepId": "step-2", "stateId": "state-2", "sourceId": "primary",
                "activation": {
                    "kind": "bridge", "key": "a2",
                    "checks": [{"selector": "#s-a2", "kind": "visible"}],
                },
            },
        ],
        "initialSceneId": "scene-common",
    }


def skip_review(page) -> None:
    page.evaluate(
        "() => {"
        " document.getElementById('dpb-skip-popover').hidden = false;"
        " document.getElementById('dpb-skip-confirm').click();"
        "}"
    )
    page.wait_for_timeout(700)


def test_keyboard_focus_and_language_switch() -> None:
    def script(page, observed) -> None:
        frame = page.frame_locator("iframe.dpb-proto-frame")
        wait_status(page, "active")
        page.locator('.dpb-scene-btn[data-scene-id="scene-common"]').focus()
        page.keyboard.press("ArrowRight")
        observed["focusAfterArrow"] = page.evaluate(
            "() => document.activeElement.getAttribute('data-scene-id')"
        )
        assert observed["focusAfterArrow"] == "scene-a-1"
        page.keyboard.press("Enter")
        wait_status(page, "active")
        assert frame.locator("#s-a1").is_visible()
        observed["langBefore"] = page.evaluate(
            "() => document.documentElement.lang"
        )
        checkBefore = page.locator("#dpb-scene-check").inner_text()
        page.click("#dpb-language-toggle")
        page.wait_for_function(
            "() => document.documentElement.lang === 'en'"
        )
        checkAfter = page.locator("#dpb-scene-check").inner_text()
        observed["locale"] = {
            "before": observed["langBefore"],
            "after": page.evaluate("() => document.documentElement.lang"),
            "checkBefore": checkBefore,
            "checkAfter": checkAfter,
        }
        assert checkBefore != checkAfter
        check_scene(page)
        skip_review(page)
        observed["skipped"] = True

    with tempfile.TemporaryDirectory() as tmp:
        result, observed = run_browser_scene(
            Path(tmp), script, scene_set_input=flat_scene_input(),
        )
        assert observed["skipped"] is True
        assert result["confirmed"] is False
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []


def test_narrow_viewport_scene_strip_has_no_horizontal_overflow() -> None:
    def script(page, observed) -> None:
        wait_status(page, "active")
        observed["narrow"] = page.evaluate(
            """() => {
              const strip = document.getElementById('dpb-scene-strip');
              const box = strip.getBoundingClientRect();
              return {
                innerWidth: window.innerWidth,
                scrollWidth: document.documentElement.scrollWidth,
                stripHeight: box.height,
                buttons: Array.from(document.querySelectorAll('.dpb-scene-btn'))
                  .map(b => ({id: b.getAttribute('data-scene-id'),
                              visible: !!(b.offsetWidth || b.offsetHeight)})),
              };
            }"""
        )
        assert observed["narrow"]["scrollWidth"] <= (
            observed["narrow"]["innerWidth"] + 1
        )
        assert observed["narrow"]["stripHeight"] > 40
        assert all(item["visible"] for item in observed["narrow"]["buttons"])
        capture(page, "05-narrow-480-scene-strip")
        skip_review(page)
        observed["skipped"] = True

    with tempfile.TemporaryDirectory() as tmp:
        result, observed = run_browser_scene(
            Path(tmp), script, scene_set_input=flat_scene_input(),
            viewport={"width": 480, "height": 800},
        )
        assert observed["skipped"] is True
        assert result["confirmed"] is False
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []


def tall_scene_html() -> str:
    return """<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0}#tall{position:relative;height:1800px}
#bottom{position:absolute;left:24px;bottom:24px;width:140px;height:40px}
</style></head><body><section id="tall"><button id="bottom">底部按钮</button></section>
<script>window.DPB_SCENE_HANDLERS = { tall: function () {} };</script>
</body></html>"""


def test_anchor_geometry_keeps_scroll_and_zoom() -> None:
    scene_input = {
        "schemaVersion": 1, "setId": "set-geometry", "revision": 1,
        "directions": [], "sources": [],
        "scenes": [{
            "id": "scene-tall", "label": "长页", "directionId": None,
            "stepId": "tall", "stateId": "tall", "sourceId": "primary",
            "activation": {
                "kind": "bridge", "key": "tall",
                "checks": [{"selector": "#tall", "kind": "visible"}],
            },
        }],
        "initialSceneId": "scene-tall",
    }

    def script(page, observed) -> None:
        frame = page.frame_locator("iframe.dpb-proto-frame")
        wait_status(page, "active")
        frame.locator("body").evaluate("() => window.scrollTo(0, 1300)")
        page.wait_for_timeout(150)
        page.click("#dpb-zoom-in")
        page.click("#dpb-zoom-in")
        observed["zoom"] = page.locator("#dpb-zoom-indicator").inner_text()
        frame.locator("#bottom").click()
        page.wait_for_selector("#dpb-anno-popover")
        page.fill("#dpb-anno-input", "滚动与缩放后的底部按钮")
        page.keyboard.press("Enter")
        page.wait_for_selector("#dpb-anchors .dpb-anchor")
        anchors = page.evaluate(
            "() => JSON.parse(document.getElementById('dpb-anchors-json')"
            ".value || '[]')"
        )
        observed["anchors"] = anchors
        capture(page, "06-anchor-after-zoom-scroll")
        # The visible anchor list omits geometry; read the submission payload
        # the interceptor writes synchronously before its deferred POST.
        observed["reviewPayload"] = page.evaluate(
            """() => {
              document.getElementById('dpb-skip-popover').hidden = false;
              document.getElementById('dpb-skip-confirm').click();
              return JSON.parse(
                document.getElementById('dpb-scene-review-json').value || '{}'
              );
            }"""
        )
        page.wait_for_timeout(700)
        observed["skipped"] = True

    with tempfile.TemporaryDirectory() as tmp:
        result, observed = run_browser_scene(
            Path(tmp), script, scene_set_input=scene_input,
            html=tall_scene_html(),
        )
        assert observed["skipped"] is True
        assert result["confirmed"] is False
        assert len(observed["anchors"]) == 1
        geometry = observed["reviewPayload"]["scenes"][0]["anchors"][0]["geometry"]
        assert geometry["scroll"]["y"] > 0
        expected_scale = int(observed["zoom"].replace("%", "")) / 100
        assert geometry["shellScale"] == expected_scale
        assert geometry["coordinateSpace"] == "frame-viewport-css-px"
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []


def test_anchor_capture_and_undo_bump_revision_and_clear_inspection() -> None:
    """A11/P-18: content changes revoke the old inspection credit.

    A mark-check binds to the scene reviewRevision. Adding an anchor and then
    undoing it are both content changes: the real page must bump the revision
    and clear the check, so a stale inspection can never ride into a confirm.
    """
    def script(page, observed) -> None:
        frame = page.frame_locator("iframe.dpb-proto-frame")
        wait_status(page, "active")
        check_scene(page)
        before = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().scenes.filter(function (s) {"
            "  return s.sceneId === 'scene-common'; })[0]"
        )
        assert before["inspected"] is True

        frame.locator("#s-common").click()
        page.wait_for_selector("#dpb-anno-popover")
        page.fill("#dpb-anno-input", "新增批注")
        page.keyboard.press("Enter")
        page.wait_for_selector("#dpb-anchors .dpb-anchor")
        after_capture = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().scenes.filter(function (s) {"
            "  return s.sceneId === 'scene-common'; })[0]"
        )
        observed["afterCapture"] = after_capture
        assert after_capture["reviewRevision"] == before["reviewRevision"] + 1
        assert after_capture["inspected"] is False

        check_scene(page)
        page.click("#dpb-undo-btn")
        page.wait_for_function(
            "() => document.querySelectorAll('#dpb-anchors .dpb-anchor').length"
            " === 0"
        )
        after_undo = page.evaluate(
            "() => window.DPB_SCENE_DEBUG().scenes.filter(function (s) {"
            "  return s.sceneId === 'scene-common'; })[0]"
        )
        observed["afterUndo"] = after_undo
        assert after_undo["reviewRevision"] == (
            after_capture["reviewRevision"] + 1
        )
        assert after_undo["inspected"] is False

        page.fill("#dpb-feedback", "撤销后重新保存")
        revise = page.locator('button[name="choice"][value="需要修改"]')
        with page.expect_response(lambda r: r.url.endswith("/decide")):
            revise.click()
        page.wait_for_load_state("domcontentloaded")
        observed["revised"] = True

    with tempfile.TemporaryDirectory() as tmp:
        result, observed = run_browser_scene(Path(tmp), script)
        assert observed["revised"] is True
        assert result["confirmed"] is False
        assert result["scene_set_result"]["intent"] == "revise"
        common = next(
            scene for scene in result["scene_set_result"]["scenes"]
            if scene["sceneId"] == "scene-common"
        )
        assert common["reviewRevision"] == observed["afterUndo"][
            "reviewRevision"
        ]
        assert common["inspectionStatus"] != "checked"
        assert observed["pageErrors"] == []
        assert observed["policyViolations"] == []
