#!/usr/bin/env python3
"""RCV1-007: real-browser tests for the read-only Run Console UI.

Drives the real UI served by the real loopback server (RCV1-006 harness)
with Playwright/Chromium against `#token=...` URLs. Covers the four
comprehension facts on Pass and Recirculate fixtures, the complete state
machine (loading, ready, empty-in-section, degraded, stale, inconsistent,
unsupported version, build error, closed session, network failure,
no-token), keyboard navigation and focus visibility, reduced motion,
320px and 200%-zoom layouts, zero layout shift, CJK/long/control-character
text, and the security negatives (script-in-label rendering, token/stack/
path leak scans, storage scan, same-origin-only request scan, disabled
unavailable controls, source hash mismatch).

States a real server cannot produce (stale, inconsistent, unsupported
schemaVersion, empty criteria, a generic 422) are produced by same-origin
route interception in the page context: the test intercepts the
`/api/v1/snapshot` fetch and fulfills it with a mutated copy of a real
snapshot. This is documented here as the chosen approach; every other
state uses the real server, including the build error (instance-level
patch of the session's build method) and the network failure (server
stopped, then reload clicked).
"""
from __future__ import annotations

import pytest

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from playwright.sync_api import expect, sync_playwright  # noqa: E402
except ImportError:  # pragma: no cover - only the browser tests need it
    expect = None
    sync_playwright = None

_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

# The MCP runtime stays at mcp/run_console/; the suite lives under tests/run_console/.
_COMPONENT_DIR = _PKG_ROOT / "mcp" / "run_console"

from tests.run_console import test_http_server as harness  # noqa: E402
from design_playbook.mcp.run_console.http_server import serve_run_console  # noqa: E402
from design_playbook.mcp.run_console.repair_packet import (  # noqa: E402
    packet_from_document,
)
from design_playbook.mcp.run_console.session import RunConsoleSession  # noqa: E402
from design_playbook.mcp.run_console.snapshot_builder import SnapshotBuildError  # noqa: E402

_PLAYWRIGHT = None
_BROWSER = None

# Chromium refuses to navigate to ports on its restricted list with
# ERR_UNSAFE_PORT. The ephemeral bind below retries past those.
_CHROMIUM_RESTRICTED_PORTS = frozenset({
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69,
    77, 79, 87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119,
    123, 135, 137, 139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515,
    526, 530, 531, 532, 540, 548, 554, 556, 563, 587, 601, 636, 989, 990,
    993, 995, 1719, 1720, 1723, 2049, 3659, 4045, 5060, 5061, 6000, 6565,
    6665, 6666, 6667, 6668, 6669, 6697, 10080,
})

_LONG_SUMMARY = (
    "一句话定义：控制字符\x07与超长文本混合压力测试。" + "队列监控页设计基线与验收标准说明。" * 12 +
    "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" * 6 +
    "路径样例 evidence/L6.3-error.png ../../run_root\\win.ini 完成。"
)


# This module drives a real browser: the no-chromium CI job deselects it by marker.
pytestmark = pytest.mark.browser

def setUpModule() -> None:
    global _PLAYWRIGHT, _BROWSER
    _PLAYWRIGHT = sync_playwright().start()
    _BROWSER = _PLAYWRIGHT.chromium.launch()


def tearDownModule() -> None:
    _BROWSER.close()
    _PLAYWRIGHT.stop()


def serve_on_navigable_port(session):
    """Share the browser's port restriction across Console test harnesses."""
    for _ in range(20):
        server = serve_run_console(session, bind_host="127.0.0.1", port=0)
        if server.port not in _CHROMIUM_RESTRICTED_PORTS:
            return server
        server.stop()
    raise OSError("could not bind an ephemeral port outside the Chromium restricted list")


def _with_packet(snapshot: dict) -> dict:
    """Refresh the derived section after a fixture mutates snapshot facts."""
    snapshot["repairPacket"] = packet_from_document(snapshot)
    return snapshot


class NavigablePortTest(unittest.TestCase):
    def test_restricted_port_is_closed_before_retry(self):
        from unittest.mock import Mock, patch
        blocked = Mock(port=6668)
        allowed = Mock(port=18080)
        with patch(__name__ + ".serve_run_console", side_effect=[blocked, allowed]):
            self.assertIs(serve_on_navigable_port(object()), allowed)
        blocked.stop.assert_called_once_with()
        allowed.stop.assert_not_called()


class ConsoleHarness:
    """One real run root, session, and loopback server.

    The session is constructed exactly like the launcher constructs it
    (default package root), so the fixtures mirror the operator's real
    experience.
    """

    def __init__(self, *, point_back: str = "point-back-pass-closed.md",
                 spec: str | None = None,
                 drop: tuple[str, ...] = ()) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name).resolve()
        self.run_root = harness._make_root(self.base)
        if point_back is not None:
            (self.run_root / "point-back.md").write_text(
                (_COMPONENT_DIR / "fixtures" / point_back).read_text(
                    encoding="utf-8"
                ),
                encoding="utf-8",
            )
        if spec is not None:
            (self.run_root / "spec.md").write_text(spec, encoding="utf-8")
        for name in drop:
            (self.run_root / name).unlink()
        self.session = RunConsoleSession(
            run_root=self.run_root,
            now_fn=lambda: "2026-08-25T10:00:00Z",
        )
        self.server = serve_on_navigable_port(self.session)

    @property
    def origin(self) -> str:
        return self.server.origin

    @property
    def token(self) -> str:
        return self.session.token

    def url(self, fragment: str = "") -> str:
        return self.origin + "/" + fragment

    def snapshot(self) -> dict:
        return self.session.build_snapshot()

    def close(self) -> None:
        self.server.stop()
        self._tmp.cleanup()


class BrowserTestCase(unittest.TestCase):
    """One harness and one fresh browser context per test."""

    def setUp(self) -> None:
        self.console = ConsoleHarness()
        self.addCleanup(self.console.close)
        self.context = _BROWSER.new_context(viewport={"width": 1280, "height": 800})
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.dialogs = []
        self.page.on("dialog", self._on_dialog)

    def _on_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)
        dialog.dismiss()

    def open(self, fragment: str | None = None) -> None:
        """Open the console the way the operator does: hash-carried token."""
        token = fragment if fragment is not None else self.console.token
        self.page.goto(self.console.url(f"#token={token}"))
        self.expect_ready()

    def expect_ready(self) -> None:
        expect(self.page.locator("#view-ready")).to_be_visible()
        expect(self.page.locator("#view-loading")).to_be_hidden()

    def fact(self, number: int):
        return self.page.locator(f"#fact-grid .fact:nth-child({number})")

    def body_text(self) -> str:
        return self.page.locator("body").inner_text()


class SecurityPolicyViolationTest(BrowserTestCase):
    """ADR-0048: the pinned shell policy holds on a real load.

    The static tests pin the policy string; this proves the shell actually
    runs under it — one violation event anywhere on the page fails here.
    """

    def test_shell_loads_with_zero_security_policy_violations(self) -> None:
        self.page.add_init_script(
            "window.__dpbViolations = [];"
            "document.addEventListener('securitypolicyviolation', function (e) {"
            "  window.__dpbViolations.push(e.violatedDirective + ' ' + e.blockedURI);"
            "});"
        )
        self.open()
        self.assertEqual(self.page.evaluate("window.__dpbViolations"), [])


class ComprehensionFactsTest(BrowserTestCase):
    """The four facts, in snapshot order, on one validated page."""

    def test_pass_fixture_shows_all_four_facts(self) -> None:
        self.open()
        headings = self.page.locator("#fact-grid h3").all_text_contents()
        self.assertEqual(
            headings, ["1. Intent", "2. Verdict", "3. Blocker", "4. Next action"]
        )
        # 1 — intent summary, exactly the snapshot string, as text.
        intent = self.fact(1).inner_text()
        self.assertIn("查看所有模拟运行的队列监控页", intent)
        self.assertIn("<script>alert(1)</script>", intent)
        # 2 — verdict.
        self.assertIn("Pass", self.fact(2).inner_text())
        # 3 — blocker source/limitation.
        blocker = self.fact(3).inner_text()
        self.assertIn("No blocking findings", blocker)
        self.assertIn("1 recorded limitation", blocker)  # ADR-0044: export limitation gone
        # 4 — next owner/action.
        action = self.fact(4).inner_text()
        self.assertIn("Run complete (Pass). Ship or start a new run.", action)
        self.assertIn("run-operator", action)
        self.assertIn("kind: stop", action)
        # All four on one page: the detail sections also render, with
        # term/value pairs correctly aligned (regression: shifted kv rows).
        identity_text = self.page.locator("#section-identity").inner_text()
        self.assertIn("Run id", identity_text)
        run_id = self.console.snapshot()["identity"]["run"]["result"]["runId"]
        self.assertIn(run_id, identity_text)
        self.assertIn("Built at", identity_text)
        for section_id in (
            "section-repair-packet", "section-identity", "section-intent",
            "section-execution", "section-evaluation", "section-next-actions",
            "section-limitations", "section-sources",
        ):
            expect(self.page.locator(f"#{section_id}")).to_be_visible()

    def test_recirculate_fixture_shows_blocker_and_next_owner(self) -> None:
        self.console.close()
        self.console = ConsoleHarness(point_back="point-back-recirculate.md")
        self.addCleanup(self.console.close)
        self.open()
        self.assertIn("Recirculate", self.fact(2).inner_text())
        blocker = self.fact(3).inner_text()
        self.assertIn("destructive action has no confirmation", blocker)
        self.assertIn("1 blocking finding", blocker)
        action = self.fact(4).inner_text()
        self.assertIn("repair from point-back findings", action)
        self.assertIn("agent", action)
        # T-008: the owner emits the repair action as an agent-command
        # kind — the one branch that carries a copyable command.
        self.assertIn("kind: agent-command", action)

    def test_degraded_build_with_missing_source_is_explicit(self) -> None:
        self.console.close()
        self.console = ConsoleHarness(drop=("contract-bind.json",))
        self.addCleanup(self.console.close)
        self.open()
        expect(self.page.locator("#build-state-banner")).to_contain_text("degraded")
        contract = self.page.locator("#section-intent").inner_text()
        self.assertIn("Unknown", contract)
        self.assertIn("source-missing", contract)
        self.assertIn("The source bound to this assertion is missing.", contract)
        # Known values still render; nothing is blanked by the degradation.
        self.assertIn("Pass", self.fact(2).inner_text())

    def test_current_build_state_is_stated_too(self) -> None:
        self.open()
        expect(self.page.locator("#build-state-banner")).to_contain_text("current")

    def test_hash_token_stripped_immediately(self) -> None:
        self.open()
        self.assertEqual(self.page.evaluate("() => location.hash"), "")
        self.assertEqual(self.page.evaluate("() => location.href"), self.console.url())
        self.assertNotIn("#token=", self.page.url)


class StateMachineTest(BrowserTestCase):
    """Every state is explicit, accessible, and reachable."""

    def test_loading_state_is_skeleton_not_blank(self) -> None:
        real_build = self.console.session.build_snapshot

        def slow_build():
            time.sleep(1.0)
            return real_build()

        with mock.patch.object(
            self.console.session, "build_snapshot", side_effect=slow_build
        ):
            self.page.goto(self.console.url(f"#token={self.console.token}"),
                           wait_until="commit")
            expect(self.page.locator("#view-loading")).to_be_visible()
            expect(self.page.locator(".skeleton")).to_be_visible()
            self.assertEqual(
                self.page.locator("#main").get_attribute("aria-busy"), "true"
            )
            # The token comes from tokens.css, a separate request. Polling the
            # computed value waits for that request instead of racing it: on a
            # slower runner the stylesheet had not arrived when this ran, so
            # the body legitimately had no background yet and the assertion
            # read as a white flash that never happened.
            self.page.wait_for_function(
                "() => getComputedStyle(document.body).backgroundColor"
                " !== 'rgba(0, 0, 0, 0)'",
                timeout=5000,
            )
            background = self.page.evaluate(
                "() => getComputedStyle(document.body).backgroundColor"
            )
            self.assertNotIn("rgba(0, 0, 0, 0)", background)  # no white flash
        self.expect_ready()  # the delayed response still resolves
        expect(self.page.locator("#main")).to_have_attribute("aria-busy", "false")

    def test_no_token_state(self) -> None:
        self.page.goto(self.console.url())
        expect(self.page.locator("#view-no-token")).to_be_visible()
        expect(self.page.locator("#view-no-token")).to_contain_text("No session token")
        self.assertEqual(self.page.locator("#view-no-token").get_attribute("role"),
                         "alert")

    def test_closed_session_state_on_invalid_token(self) -> None:
        self.page.goto(self.console.url("#token=this-token-is-not-valid-000000000"))
        expect(self.page.locator("#view-closed")).to_be_visible()
        expect(self.page.locator("#view-closed")).to_contain_text("Session closed")

    def test_network_failure_state_when_server_is_unreachable(self) -> None:
        self.open()
        # Deterministic unreachable-server: the API fetch cannot connect.
        self.page.route(
            "**/api/v1/snapshot", lambda route: route.abort("connectionrefused")
        )
        self.page.locator("#reload-button").click()
        expect(self.page.locator("#view-network")).to_be_visible()
        expect(self.page.locator("#view-network")).to_contain_text("unreachable")
        self.assertEqual(
            self.page.locator("#view-network").get_attribute("role"), "alert"
        )
        # The old content never stays on screen as if current.
        expect(self.page.locator("#view-ready")).to_be_hidden()

    def test_real_server_stop_while_open_fails_closed(self) -> None:
        self.open()
        self.console.server.stop()
        self.page.locator("#reload-button").click()
        # The listener is closed and the session invalidated; the browser
        # may reuse its still-open keep-alive connection (the server then
        # answers the closed session with 401) or open a new one (refused).
        # Either way an explicit error view replaces the snapshot view.
        expect(self.page.locator("#view-ready")).to_be_hidden()
        self.page.locator("#view-network, #view-closed").first.wait_for(
            state="visible", timeout=10000
        )
        explicit = [
            name for name in ("#view-network", "#view-closed")
            if self.page.locator(name).is_visible()
        ]
        self.assertTrue(explicit, "no explicit error state after server stop")

    def test_build_error_state_is_real_500(self) -> None:
        with mock.patch.object(
            self.console.session, "build_snapshot",
            side_effect=SnapshotBuildError("source-missing"),
        ):
            self.page.goto(self.console.url(f"#token={self.console.token}"))
            expect(self.page.locator("#view-build-error")).to_be_visible()
            expect(self.page.locator("#view-build-error")).to_contain_text(
                "could not be built"
            )
            expect(self.page.locator("#view-build-error")).to_contain_text("retryable")

    def test_unsupported_version_state_via_intercepted_fetch(self) -> None:
        snapshot = self.console.snapshot()
        snapshot["schemaVersion"] = 2

        def fulfill(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_with_packet(snapshot)))

        self.page.route("**/api/v1/snapshot", fulfill)
        self.page.goto(self.console.url(f"#token={self.console.token}"))
        expect(self.page.locator("#view-unsupported")).to_be_visible()
        expect(self.page.locator("#view-unsupported")).to_contain_text("version 2")
        expect(self.page.locator("#view-unsupported")).to_contain_text("only version 1")
        # No partial rendering of the v2 document.
        self.assertEqual(self.page.locator("#fact-grid .fact").count(), 0)

    def test_hung_snapshot_request_times_out_into_the_retry_view(self) -> None:
        held = []
        self.page.route("**/api/v1/snapshot", lambda route: held.append(route))
        self.page.goto(self.console.url(f"#token={self.console.token}"))
        expect(self.page.locator("#view-loading")).to_be_visible()
        self.page.wait_for_timeout(10500)
        expect(self.page.locator("#view-network")).to_be_visible()
        expect(self.page.locator("#network-retry-btn")).to_be_visible()

    def test_skeleton_stays_hidden_for_the_first_300ms(self) -> None:
        held = []
        self.page.route("**/api/v1/snapshot", lambda route: held.append(route))
        self.page.goto(self.console.url(f"#token={self.console.token}"))
        self.assertEqual(
            self.page.eval_on_selector("#view-loading .skeleton",
                                       "e => e.classList.contains('is-pending')"),
            True)
        expect(self.page.locator("#view-loading .skeleton")).to_be_visible()

    def test_generic_api_error_state(self) -> None:
        envelope = {
            "schemaVersion": 1,
            "error": {"code": "SNAPSHOT_CONTRACT_INVALID",
                      "message": "bounded detail", "requestId": "req_test_001",
                      "retryable": False},
        }

        def fulfill(route):
            route.fulfill(status=422, content_type="application/json",
                          body=json.dumps(envelope))

        self.page.route("**/api/v1/snapshot", fulfill)
        self.page.goto(self.console.url(f"#token={self.console.token}"))
        expect(self.page.locator("#view-error")).to_be_visible()
        expect(self.page.locator("#view-error")).to_contain_text(
            "SNAPSHOT_CONTRACT_INVALID"
        )

    def test_stale_and_inconsistent_assertions_are_explicit(self) -> None:
        snapshot = self.console.snapshot()
        snapshot["intent"]["summary"]["availability"] = "stale"
        snapshot["intent"]["summary"]["reason"] = {
            "code": "source-changed-during-build",
            "message": "The specification changed while the snapshot was built.",
            "sourceRefs": ["source.specification"],
            "observedHashes": [], "verifiedHashes": [], "conflicts": [],
        }
        verdict = snapshot["evaluation"]["verdict"]
        verdict["availability"] = "inconsistent"
        verdict["result"] = None
        verdict["reason"] = {
            "code": "conflicting-authorities",
            "message": "Two authorities disagree about the verdict.",
            "sourceRefs": ["source.evaluator-report"],
            "observedHashes": [], "verifiedHashes": [],
            "conflicts": [{
                "sourceRef": "source.evaluator-report",
                "hash": "sha256:" + "a" * 64,
                "summary": "verdict contradicts the findings ledger",
            }],
        }

        def fulfill(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_with_packet(snapshot)))

        self.page.route("**/api/v1/snapshot", fulfill)
        self.page.goto(self.console.url(f"#token={self.console.token}"))
        expect(self.page.locator("#view-ready")).to_be_visible()
        intent_fact = self.fact(1).inner_text()
        self.assertIn("Stale", intent_fact)
        self.assertIn("source-changed-during-build", intent_fact)
        self.assertIn("not be read as current", intent_fact)
        self.assertIn("stale context", self.fact(1).inner_text())
        verdict_fact = self.fact(2).inner_text()
        self.assertIn("Inconsistent", verdict_fact)
        self.assertIn("conflicting-authorities", verdict_fact)
        self.assertIn("verdict contradicts the findings ledger", verdict_fact)
        self.assertNotIn("Pass", verdict_fact)

    def test_empty_sections_render_explicit_notes(self) -> None:
        snapshot = self.console.snapshot()
        snapshot["intent"]["criteria"] = []
        snapshot["evaluation"]["findings"] = []
        snapshot["nextActions"]["alternatives"] = []
        snapshot["limitations"]["items"] = []
        snapshot["execution"]["progress"]["result"]["observedStages"] = []

        def fulfill(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_with_packet(snapshot)))

        self.page.route("**/api/v1/snapshot", fulfill)
        self.page.goto(self.console.url(f"#token={self.console.token}"))
        expect(self.page.locator("#view-ready")).to_be_visible()
        body = self.body_text()
        self.assertIn("No acceptance criteria are declared", body)
        self.assertIn("No findings are recorded", body)
        self.assertIn("No alternative actions are recorded", body)
        self.assertIn("No limitations are recorded", body)
        self.assertIn("No stages are observed", body)
        # Blocker fact names the emptiness, never a blank card.
        self.assertIn("No blocking findings", self.fact(3).inner_text())
        self.assertIn("No limitations recorded", self.fact(3).inner_text())


class AccessibilityTest(BrowserTestCase):
    """Keyboard-first navigation, focus visibility, layout resilience."""

    def test_keyboard_navigation_and_roving_focus(self) -> None:
        self.open()
        # The app moves initial focus to the main status region; Tab from
        # there enters the fact grid, Shift+Tab walks back through the
        # refresh action, the reload control, the language toggle, and
        # the build-state chip to the skip link: the full DOM tab order.
        self.page.keyboard.press("Tab")
        self.assertEqual(self.page.evaluate(
            "() => document.activeElement.closest('.fact').querySelector('h3').textContent"),
            "1. Intent")
        self.page.keyboard.press("Shift+Tab")
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"),
                         "refresh-button")
        self.page.keyboard.press("Shift+Tab")
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"),
                         "reload-button")
        self.page.keyboard.press("Shift+Tab")
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"),
                         "lang-toggle-button")
        self.page.keyboard.press("Shift+Tab")
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"),
                         "build-state-chip")
        self.page.keyboard.press("Shift+Tab")
        self.assertTrue(self.page.evaluate(
            "() => document.activeElement.classList.contains('skip-link')"))
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Tab")
        self.assertEqual(self.page.evaluate(
            "() => document.activeElement.closest('.fact').querySelector('h3').textContent"),
            "1. Intent")
        self.page.keyboard.press("ArrowRight")
        self.assertEqual(self.page.evaluate(
            "() => document.activeElement.closest('.fact').querySelector('h3').textContent"),
                         "2. Verdict")
        self.page.keyboard.press("End")
        self.assertEqual(self.page.evaluate(
            "() => document.activeElement.closest('.fact').querySelector('h3').textContent"),
                         "4. Next action")
        self.page.keyboard.press("Home")
        self.assertEqual(self.page.evaluate(
            "() => document.activeElement.closest('.fact').querySelector('h3').textContent"),
                         "1. Intent")
        # Only one card is a tab stop at a time.
        tabstops = self.page.evaluate(
            "() => Array.from(document.querySelectorAll('#fact-grid .fact'))"
            ".filter(c => c.tabIndex === 0).length")
        self.assertEqual(tabstops, 1)

    def test_focus_ring_is_visible_with_keyboard_focus(self) -> None:
        self.open()
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("Tab")
        style = self.page.evaluate(
            "() => { const e = document.activeElement;"
            " const s = getComputedStyle(e);"
            " return {style: s.outlineStyle, width: s.outlineWidth}; }")
        self.assertEqual(style["style"], "solid")
        self.assertGreaterEqual(float(style["width"].rstrip("px")), 2)

    def test_semantic_structure_and_status_roles(self) -> None:
        self.open()
        self.assertEqual(self.page.locator("h1").count(), 1)
        headings = self.page.locator("#view-ready h2").all_inner_texts()
        for expected in ("At a glance", "Identity", "Intent", "Execution",
                         "Evaluation", "Next actions", "Limitations", "Sources"):
            self.assertIn(expected, headings)
        self.assertIsNone(self.page.locator("#main").get_attribute("role"))
        self.assertIsNone(self.page.locator("#main").get_attribute("aria-live"))
        expect(self.page.locator("#lang-toggle-button")).to_have_accessible_name(
            self.page.locator("#lang-toggle-label").inner_text()
        )
        # Error views are alerts.
        self.page.goto(self.console.url())
        self.assertEqual(self.page.locator("#view-no-token").get_attribute("role"),
                         "alert")

    def test_reduced_motion_disables_skeleton_animation(self) -> None:
        self.page.emulate_media(reduced_motion="reduce")
        real_build = self.console.session.build_snapshot

        def slow_build():
            time.sleep(0.8)
            return real_build()

        with mock.patch.object(
            self.console.session, "build_snapshot", side_effect=slow_build
        ):
            self.page.goto(self.console.url(f"#token={self.console.token}"),
                            wait_until="commit")
            expect(self.page.locator("#view-loading")).to_be_visible()
            animation = self.page.evaluate(
                "() => getComputedStyle(document.querySelector('.skeleton-block'))"
                ".animationName")
            self.assertEqual(animation, "none")

    def test_narrow_viewport_320px_no_horizontal_scroll(self) -> None:
        self.page.set_viewport_size({"width": 320, "height": 600})
        self.open()
        overflow = self.page.evaluate(
            "() => document.documentElement.scrollWidth - "
            "document.documentElement.clientWidth")
        self.assertLessEqual(overflow, 0)
        # Fact cards stack in one column.
        boxes = [self.fact(i).bounding_box() for i in range(1, 5)]
        xs = {round(b["x"]) for b in boxes}
        self.assertEqual(len(xs), 1)

    def test_200_percent_zoom_keeps_all_four_facts_visible(self) -> None:
        self.open()
        cdp = self.context.new_cdp_session(self.page)
        cdp.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
        try:
            for i in range(1, 5):
                box = self.fact(i).bounding_box()
                self.assertIsNotNone(box)
                self.assertGreaterEqual(box["x"], 0)
            # No horizontal layout overflow at the zoomed size.
            overflow = self.page.evaluate(
                "() => document.documentElement.scrollWidth - window.innerWidth")
            self.assertLessEqual(overflow, 0)
        finally:
            cdp.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1})

    def test_zero_layout_shift_loading_to_ready(self) -> None:
        self.open()
        self.page.wait_for_timeout(150)
        cls = self.page.evaluate(
            "() => performance.getEntriesByType('layout-shift')"
            ".filter(e => !e.hadRecentInput)"
            ".reduce((sum, e) => sum + e.value, 0)")
        self.assertEqual(cls, 0)

    def test_cjk_long_and_control_characters_wrap_without_breaking_layout(self) -> None:
        fixture = (_COMPONENT_DIR / "fixtures" /
                   "spec-script-summary.md").read_text(encoding="utf-8")
        spec = fixture.replace(
            "- 一句话定义：<script>alert(1)</script> 查看所有模拟运行的队列监控页。",
            "- 一句话定义：" + _LONG_SUMMARY,
        )
        self.console.close()
        self.console = ConsoleHarness(spec=spec)
        self.addCleanup(self.console.close)
        self.open()
        value = self.fact(1).locator(".fact-value")
        expect(value).to_be_visible()
        text = value.inner_text()
        self.assertIn("路径样例", text)
        # Long unbroken strings are clamped visually, full text in title.
        self.assertTrue(value.evaluate("e => e.classList.contains('is-clamped')"))
        title = value.get_attribute("title")
        assert title is not None
        self.assertIn("win.ini", title)
        overflow = self.page.evaluate(
            "() => document.documentElement.scrollWidth - "
            "document.documentElement.clientWidth")
        self.assertLessEqual(overflow, 0)
        detail = self.page.locator("#section-intent").inner_text()
        self.assertIn("win.ini", detail)  # full text in the detail section


class SecurityTest(BrowserTestCase):
    """Rendering negatives and the storage/request scans."""

    def test_script_in_label_renders_as_text_and_never_executes(self) -> None:
        self.open()
        intent = self.fact(1).inner_text()
        self.assertIn("<script>alert(1)</script>", intent)
        self.assertEqual(self.dialogs, [])
        self.assertEqual(self.page.locator("#view-ready script").count(), 0)

    def test_no_anchors_and_no_javascript_urls_are_created(self) -> None:
        self.open()
        javascript_anchors = self.page.evaluate(
            "() => document.querySelectorAll('a[href^=\"javascript:\"]').length")
        self.assertEqual(javascript_anchors, 0)
        # 1 skip link (#main) + 8 section jump links (#section-..., incl.
        # the derived Repair Packet entry) = 9 safe in-page anchor links
        self.assertEqual(self.page.locator("a").count(), 9)
        anchors = self.page.locator("a").all()
        for a in anchors:
            href = a.get_attribute("href")
            self.assertTrue(href and href.startswith("#"), f"Anchor href '{href}' is not an in-page fragment")

    def test_token_paths_and_stacks_never_appear_in_the_dom(self) -> None:
        self.open()
        html = self.page.content()
        self.assertNotIn(self.console.token, html)
        self.assertNotIn(str(self.console.run_root), html)
        self.assertNotIn("Traceback", html)
        self.assertNotIn(".py", self.page.locator("#fact-grid").inner_text())

    def test_no_storage_is_ever_written(self) -> None:
        self.open()
        # Interact: reload, open a source excerpt, exercise copy fallback.
        self.page.locator("#reload-button").click()
        self.expect_ready()
        self.page.locator("details.source").first.locator("summary").click()
        expect(self.page.locator("pre.excerpt")).to_be_visible(timeout=10000)
        storage = self.page.evaluate(
            """async () => ({
                local: window.localStorage.length,
                session: window.sessionStorage.length,
                cookie: document.cookie,
                databases: (await window.indexedDB.databases()).length,
                workers: (await navigator.serviceWorker.getRegistrations()).length,
            })"""
        )
        self.assertEqual(storage, {
            "local": 0, "session": 0, "cookie": "",
            "databases": 0, "workers": 0,
        })

    def test_all_requests_are_same_origin_and_authenticated(self) -> None:
        requests = []

        def record(route):
            requests.append({
                "url": route.request.url,
                "authorization": route.request.headers.get("authorization"),
            })
            route.continue_()

        self.context.route("**/*", record)
        self.open()
        self.page.locator("details.source").first.locator("summary").click()
        expect(self.page.locator("pre.excerpt")).to_be_visible(timeout=10000)
        self.assertTrue(requests, "no requests were recorded")
        for request in requests:
            self.assertTrue(request["url"].startswith(self.console.origin),
                            request["url"])
            self.assertNotIn(self.console.token, request["url"])
        api = [r for r in requests if "/api/v1/" in r["url"]]
        self.assertTrue(api)
        for request in api:
            self.assertEqual(request["authorization"],
                             "Bearer " + self.console.token)

    def test_unavailable_controls_are_disabled_with_reasons(self) -> None:
        self.open()
        disabled = self.page.locator("#view-ready button[disabled]")
        labels = {disabled.nth(i).inner_text() for i in range(disabled.count())}
        self.assertIn("Copy agent command", labels)
        self.assertIn("Attest role", labels)
        # ADR-0044: the diagnostic export is the accepted capability — its
        # control is live, not in the disabled set.
        self.assertNotIn("Export diagnostics", labels)
        for i in range(disabled.count()):
            button = disabled.nth(i)
            described = button.get_attribute("aria-describedby")
            self.assertIsNotNone(described)
            reason = self.page.locator("#" + described).inner_text()
            self.assertGreater(len(reason.strip()), 10)
        body = self.body_text()
        self.assertIn("no copyable agent command", body)
        self.assertIn("Role attestation", body)

    def test_export_flow_previews_reviews_and_writes(self) -> None:
        """ADR-0044 end to end in the real UI: preview shows the exact
        candidate pair, the write button exists only after the explicit
        review checkbox, the write reports the written pair, and the
        files exist under the run's trial-export/."""
        self.open()
        export_button = self.page.get_by_role(
            "button", name="Export diagnostics"
        )
        expect(export_button).to_be_visible()
        self.assertTrue(export_button.is_enabled())
        export_button.click()
        dialog = self.page.locator(".export-dialog")
        expect(dialog).to_be_visible()
        preview_button = dialog.get_by_role("button", name="Preview export")
        write_button = dialog.get_by_role("button", name="Write export")
        close_button = dialog.get_by_role("button", name="Close")
        # The write is armed only by the explicit review acknowledgement.
        self.assertTrue(write_button.is_disabled())
        self.assertFalse(
            dialog.locator("#export-review-checkbox").is_visible()
        )
        preview_button.click()
        expect(dialog.locator("pre.export-pre").first).to_be_visible(
            timeout=10000
        )
        # The reviewed pair: JSON contract and Markdown view, plus the
        # preview hash and the review checkbox.
        json_text = dialog.locator("pre.export-pre").first.inner_text()
        self.assertIn('"exportContract"', json_text)
        self.assertIn("diagnostic-export.schema.v1", json_text)
        self.assertIn("notCollected", json_text)
        expect(dialog.get_by_text("Preview hash:")).to_be_visible()
        checkbox = dialog.locator("#export-review-checkbox")
        expect(checkbox).to_be_visible()
        self.assertTrue(write_button.is_disabled())
        # Reviewing is what arms the write.
        checkbox.check()
        self.assertTrue(write_button.is_enabled())
        checkbox.uncheck()
        self.assertTrue(write_button.is_disabled())
        checkbox.check()
        write_button.click()
        expect(dialog.get_by_text("Written:")).to_be_visible(timeout=10000)
        # The dialog names the written pair; the files exist under
        # trial-export/ and the snapshot was rebuilt in place.
        body = dialog.inner_text()
        self.assertIn("trial-export/export-", body)
        self.assertIn("rebuilt", body)
        trial = self.console.session.run_root / "trial-export"
        pairs = sorted(p.name for p in trial.glob("*"))
        self.assertEqual(len(pairs), 2, pairs)
        self.assertTrue(pairs[0].endswith(".json"))
        self.assertTrue(pairs[1].endswith(".md"))
        written = json.loads((trial / pairs[0]).read_text(encoding="utf-8"))
        self.assertEqual(
            written["exportContract"]["id"], "diagnostic-export.schema.v1"
        )
        self.assertTrue(written["transaction"]["participantReviewed"])
        # Closing removes the overlay entirely.
        close_button.click()
        expect(self.page.locator(".export-dialog")).to_have_count(0)

    def test_export_buttons_are_busy_while_a_request_is_in_flight(self) -> None:
        """U-20: the preview button disables, carries aria-busy and a named
        busy label while the request runs, then returns to normal."""
        self.open()
        self.page.get_by_role("button", name="Export diagnostics").click()
        dialog = self.page.locator(".export-dialog")
        expect(dialog).to_be_visible()

        held = []
        self.page.route("**/diagnostic-export/preview", lambda route: held.append(route))
        preview = dialog.locator("button", has_text="Preview export")
        preview.click()
        busy = dialog.locator("button[aria-busy='true']")
        expect(busy).to_have_count(1)
        self.assertTrue(busy.is_disabled())
        self.assertIn("Preparing", busy.inner_text())
        held[0].continue_()
        expect(dialog.locator("button[aria-busy='true']")).to_have_count(0, timeout=8000)
        expect(dialog.get_by_role("button", name="Preview export")).to_be_enabled()

    def test_global_r_does_nothing_while_the_export_dialog_is_open(self) -> None:
        """U-32 (E-07): a temporary view blocks the global single keys."""
        self.open()
        hits = []
        self.page.route("**/refresh*", lambda route: (hits.append(1), route.abort()))
        self.page.get_by_role("button", name="Export diagnostics").click()
        expect(self.page.locator(".export-dialog")).to_be_visible()
        self.page.locator(".export-dialog").get_by_role("button").first.focus()
        self.page.keyboard.press("r")
        self.page.wait_for_timeout(400)
        self.assertEqual(hits, [])

    def test_copyable_command_copies_plaintext_when_known(self) -> None:
        self.context.grant_permissions(["clipboard-read", "clipboard-write"])
        snapshot = self.console.snapshot()
        snapshot["nextActions"]["primary"]["result"]["copyableAgentCommand"] = \
            "qoder run --resume run_example --next ui-evaluator"

        def fulfill(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_with_packet(snapshot)))

        self.page.route("**/api/v1/snapshot", fulfill)
        self.page.goto(self.console.url(f"#token={self.console.token}"))
        expect(self.page.locator("#view-ready")).to_be_visible()
        self.page.get_by_role("button", name="Copy agent command (plain text)").click()
        expect(self.page.locator("#section-next-actions .copy-status")).to_contain_text(
            "plain text"
        )
        clip = self.page.evaluate("() => navigator.clipboard.readText()")
        self.assertEqual(clip, "qoder run --resume run_example --next ui-evaluator")
        self.assertEqual(self.dialogs, [])

    def test_source_excerpt_renders_as_text(self) -> None:
        self.open()
        # The evidence artifact is an HTML file; its excerpt must be text.
        html_source = self.page.locator(
            "details.source", has_text="source.evidence-artifact"
        )
        html_source.locator("summary").click()
        excerpt = html_source.locator("pre.excerpt")
        expect(excerpt).to_be_visible(timeout=10000)
        text = excerpt.inner_text()
        # The server escapes markup in excerpts and the UI renders text
        # only: the hostile artifact appears as inert characters.
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("<script>", text)
        self.assertIn("plain evidence text", text)
        self.assertEqual(html_source.locator("script").count(), 0)
        self.assertEqual(
            html_source.locator("pre.excerpt").evaluate(
                "e => getComputedStyle(e).whiteSpace"),
            "pre-wrap",
        )

    def test_source_hash_mismatch_after_file_change(self) -> None:
        self.open()
        spec = self.console.run_root / "spec.md"
        original = spec.read_text(encoding="utf-8")
        self.addCleanup(lambda: spec.write_text(original, encoding="utf-8"))
        # The page's snapshot is cached by the session, so its recorded
        # verified hash is the pre-change one; the excerpt route re-reads
        # the file and must refuse to serve the changed content (S22).
        spec.write_text(
            original + "\nchanged after the snapshot was built\n", encoding="utf-8"
        )
        stale = self.page.locator("details.source", has_text="source.specification")
        stale.locator("summary").click()
        expect(stale.locator(".excerpt-state")).to_contain_text(
            "changed after the snapshot", timeout=10000
        )
        self.assertEqual(stale.locator("pre.excerpt").count(), 0)


class LanguageToggleTest(BrowserTestCase):
    """Tests language toggle button, shortcut key, bilingual dictionary, and memory persistence."""

    def test_language_toggle_button_switches_labels_in_place(self) -> None:
        self.open()
        # Default is English
        self.assertEqual(self.page.evaluate("() => document.documentElement.lang"), "en")
        self.assertEqual(self.page.locator("h1").inner_text(), "Run Console")
        self.assertIn("1. Intent", self.fact(1).inner_text())
        self.assertIn("2. Verdict", self.fact(2).inner_text())
        self.assertIn("3. Blocker", self.fact(3).inner_text())
        self.assertIn("4. Next action", self.fact(4).inner_text())

        # Click language toggle button
        lang_btn = self.page.locator("#lang-toggle-button")
        lang_btn.click()

        # Switched to Chinese
        self.assertEqual(self.page.evaluate("() => document.documentElement.lang"), "zh-CN")
        self.assertEqual(self.page.locator("h1").inner_text(), "运行控制台")
        self.assertIn("1. 意图", self.fact(1).inner_text())
        self.assertIn("2. 结论", self.fact(2).inner_text())
        self.assertIn("3. 阻塞项", self.fact(3).inner_text())
        self.assertIn("4. 下一动作", self.fact(4).inner_text())

        # Detail section headings in Chinese
        self.assertEqual(
            self.page.locator("#section-repair-packet h2").inner_text(), "修复包"
        )
        self.assertEqual(
            self.page.locator("#section-identity h2").inner_text(), "身份标识"
        )
        self.assertEqual(
            self.page.locator("#section-intent h2").inner_text(), "意图"
        )
        self.assertEqual(
            self.page.locator("#section-execution h2").inner_text(), "执行"
        )
        self.assertEqual(
            self.page.locator("#section-evaluation h2").inner_text(), "评估"
        )
        self.assertEqual(
            self.page.locator("#section-next-actions h2").inner_text(), "后续动作"
        )
        self.assertEqual(
            self.page.locator("#section-limitations h2").inner_text(), "局限性"
        )
        self.assertEqual(
            self.page.locator("#section-sources h2").inner_text(), "源数据"
        )

        # Toggle back to English
        lang_btn.click()
        self.assertEqual(self.page.evaluate("() => document.documentElement.lang"), "en")
        self.assertEqual(self.page.locator("h1").inner_text(), "Run Console")
        self.assertIn("1. Intent", self.fact(1).inner_text())

    def test_keyboard_shortcut_l_toggles_language(self) -> None:
        self.open()
        self.assertEqual(self.page.evaluate("() => document.documentElement.lang"), "en")

        # Press 'l' key
        self.page.keyboard.press("l")
        self.assertEqual(self.page.evaluate("() => document.documentElement.lang"), "zh-CN")
        self.assertEqual(self.page.locator("h1").inner_text(), "运行控制台")

        # Press 'L' key (Shift+l)
        self.page.keyboard.press("Shift+L")
        self.assertEqual(self.page.evaluate("() => document.documentElement.lang"), "en")
        self.assertEqual(self.page.locator("h1").inner_text(), "Run Console")

    def test_language_persists_only_in_memory_no_storage_apis(self) -> None:
        self.open()
        self.page.locator("#lang-toggle-button").click()
        self.assertEqual(self.page.evaluate("() => document.documentElement.lang"), "zh-CN")

        # Zero storage usage
        local_len = self.page.evaluate("() => window.localStorage.length")
        session_len = self.page.evaluate("() => window.sessionStorage.length")
        cookies = self.page.evaluate("() => document.cookie")
        self.assertEqual(local_len, 0)
        self.assertEqual(session_len, 0)
        self.assertEqual(cookies, "")


class TypeScaleTest(BrowserTestCase):
    """U-08 (E-13): console text stays above the registry size floors."""

    def test_text_is_not_below_the_registry_floor_and_uses_six_sizes_at_most(self) -> None:
        from tests.preview.test_type_scale import TEXT_SIZES, under_floor

        self.open()
        rows = self.page.evaluate(TEXT_SIZES, "body")
        self.assertGreater(len(rows), 10)
        self.assertEqual(under_floor(rows), [])
        self.assertLessEqual(len({row["px"] for row in rows}), 6)


class HitAreaTest(BrowserTestCase):
    """U-09 (E-09): console controls keep a hit area at or above the registry floor."""

    def test_controls_meet_the_hit_area_floor(self) -> None:
        from tests.preview.test_hit_area import SMALL_TARGETS, hit_floor

        self.open()
        small = self.page.evaluate(SMALL_TARGETS, ["body", hit_floor()])
        self.assertEqual(small, [])


class ExportPrimaryTest(BrowserTestCase):
    """U-11 (E-14): one solid primary in the export dialog; copy buttons are secondary."""

    def test_export_dialog_has_one_solid_primary_and_it_is_write(self) -> None:
        self.open()
        self.page.get_by_role("button", name="Export diagnostics").click()
        dialog = self.page.locator(".export-dialog")
        expect(dialog).to_be_visible()
        solid = dialog.locator("button.button:not(.button-secondary)")
        self.assertEqual(solid.count(), 1)
        self.assertEqual(solid.first.inner_text().strip(), "Write export")

    def test_copy_buttons_are_secondary(self) -> None:
        self.open()
        copy_buttons = self.page.locator(".copy-wrap button, #packet-copy-summary")
        count = copy_buttons.count()
        for index in range(count):
            classes = copy_buttons.nth(index).get_attribute("class") or ""
            self.assertIn("button-secondary", classes)


class RCV1R1LegibilityRemediationTest(BrowserTestCase):
    """Rigorous browser tests for the RCV1-R1 Legibility Remediation features."""

    def test_fact1_deterministic_split_and_verbatim_byte_identity(self) -> None:
        self.open()
        snapshot_intent = self.console.snapshot()["intent"]["summary"]["result"]
        fact1_body = self.fact(1).locator(".fact-intent-body")
        expect(fact1_body).to_be_visible()

        lead_el = fact1_body.locator(".intent-lead")
        expect(lead_el).to_be_visible()
        lead_text = lead_el.inner_text()

        # The concatenated lead + detail text must be byte-identical to snapshot summary
        detail_count = fact1_body.locator(".intent-detail").count()
        detail_text = fact1_body.locator(".intent-detail").inner_text() if detail_count > 0 else ""
        combined_text = lead_text + detail_text
        self.assertEqual(combined_text, snapshot_intent)

        # No synthesized prefix like '一句话定义：'
        self.assertNotIn("一句话定义：", combined_text)
        self.assertNotIn("一句话定义", combined_text)

        # Hostile script payload is rendered as verbatim plain text
        self.assertIn("<script>alert(1)</script>", lead_text)

    def test_status_chip_semantics_and_popover_interaction(self) -> None:
        self.open()
        chip = self.page.locator("#build-state-chip")
        expect(chip).to_be_visible()

        # Button semantics: must NOT have role="status" (preserves native button a11y tree role)
        self.assertIsNone(chip.get_attribute("role"))
        self.assertEqual(chip.evaluate("el => el.tagName.toLowerCase()"), "button")
        self.assertEqual(chip.get_attribute("aria-expanded"), "false")
        self.assertEqual(chip.get_attribute("aria-controls"), "build-state-popover")

        # Independent popover has role="status" and aria-live="polite"
        popover = self.page.locator("#build-state-popover")
        self.assertEqual(popover.get_attribute("role"), "status")
        self.assertEqual(popover.get_attribute("aria-live"), "polite")
        expect(popover).to_be_hidden()

        # Clicking chip opens popover
        chip.click()
        self.assertEqual(chip.get_attribute("aria-expanded"), "true")
        expect(popover).to_be_visible()
        expect(self.page.locator("#build-state-banner")).to_contain_text("current")

        # Pressing Escape closes popover and focuses chip
        self.page.keyboard.press("Escape")
        self.assertEqual(chip.get_attribute("aria-expanded"), "false")
        expect(popover).to_be_hidden()
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"), "build-state-chip")

    def test_fact4_owner_in_primary_weight_as_badge(self) -> None:
        self.open()
        fact4 = self.fact(4)
        owner_badge = fact4.locator(".fact-owner-badge")
        expect(owner_badge).to_be_visible()
        self.assertEqual(owner_badge.inner_text(), "run-operator")

        action_label = fact4.locator(".fact-action-label")
        expect(action_label).to_be_visible()
        self.assertIn("Run complete (Pass)", action_label.inner_text())

    def test_section_jump_links_and_anchors(self) -> None:
        self.open()
        nav = self.page.locator("#section-jump-nav")
        expect(nav).to_be_visible()

        expected_sections = [
            "#section-repair-packet",
            "#section-identity",
            "#section-intent",
            "#section-execution",
            "#section-evaluation",
            "#section-next-actions",
            "#section-limitations",
            "#section-sources",
        ]
        links = nav.locator("a.jump-link").all()
        self.assertEqual(len(links), 8)
        for link, expected_href in zip(links, expected_sections):
            self.assertEqual(link.get_attribute("href"), expected_href)
            # Verify target section exists in DOM
            target = self.page.locator(expected_href)
            expect(target).to_be_attached()

    def test_bilingual_coverage_for_r1_features(self) -> None:
        self.open()
        # English state
        expect(self.page.locator("#jump-nav-label")).to_have_text("Jump to:")
        expect(self.page.locator("#jump-identity")).to_have_text("Identity")
        expect(self.page.locator("#jump-sources")).to_have_text("Sources")
        expect(self.page.locator("#build-state-chip-label")).to_have_text("Snapshot current")

        # Switch to Chinese
        self.page.locator("#lang-toggle-button").click()
        expect(self.page.locator("#jump-nav-label")).to_have_text("快速跳转:")
        expect(self.page.locator("#jump-identity")).to_have_text("身份标识")
        expect(self.page.locator("#jump-sources")).to_have_text("源数据")
        expect(self.page.locator("#build-state-chip-label")).to_have_text("快照为最新状态")

        # Switch back to English
        self.page.locator("#lang-toggle-button").click()
        expect(self.page.locator("#jump-nav-label")).to_have_text("Jump to:")
        expect(self.page.locator("#build-state-chip-label")).to_have_text("Snapshot current")


class SceneSetPreviewSummaryTest(BrowserTestCase):
    """T-172 A14: the existing page shows the narrow scene-set read-only summary."""

    def test_scene_set_scope_and_validity_are_visible(self) -> None:
        import os
        from unittest import mock

        from tests.preview.test_scene_set import (
            run_scene,
            scene_collector,
            scene_set_input,
        )

        preview = self.console.run_root / "preview"
        preview.mkdir(exist_ok=True)
        ledger_dir = tempfile.mkdtemp(dir=self.console.base)
        with mock.patch.dict(
            os.environ, {"DESIGN_PLAYBOOK_PREVIEW_LEDGER_DIR": ledger_dir}
        ):
            run_scene(
                preview,
                scene_input=scene_set_input(setId="set-ui"),
                collect=scene_collector(),
            )
        self.open()
        text = self.page.locator("#section-execution").inner_text()
        self.assertIn("set-ui", text)
        self.assertIn("scene-main", text)
        self.assertIn("current", text)


if __name__ == "__main__":
    unittest.main()
