#!/usr/bin/env python3
"""A01/A02 (browser half): the real project-entry journey in Chromium.

Drives the served shell against the real loopback service: the one-time
bootstrap exchange and fragment clearing, adding a folder through probe
and confirmation, keyboard reachability, renaming, granting, the
disconnected state after the folder disappears, rebinding, removal, and
the security negatives a browser can actually demonstrate -- no storage
of the credential, no project data in the unauthenticated shell, a
replayed bootstrap refused, and no path echoed in a rejection.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import unittest
from pathlib import Path

from playwright.sync_api import Route, expect, sync_playwright

from tests.harness import WorkbenchHarness, http_request, launch_browser

_PLAYWRIGHT = None
_BROWSER = None


def row_action(scope, name):
    """Open the row menu when needed and return the action's locator."""
    root = scope.locator("#project-rows tr").first if hasattr(scope, "goto") else scope
    button = root.locator(f".{name}-button").first
    if not button.is_visible():
        root.locator(".more-button").click()
    return button


def setUpModule() -> None:
    global _PLAYWRIGHT, _BROWSER
    _PLAYWRIGHT = sync_playwright().start()
    _BROWSER = launch_browser(_PLAYWRIGHT)
    # Every journey starts its own real service and browser context, and the
    # whole file runs on one loaded CI host. Playwright's 5 s default is not
    # enough there: a slow round-trip reads as a product defect when it is
    # only a busy machine. The assertions are unchanged -- a wrong result
    # still fails, just after a longer wait.
    expect.set_options(timeout=20_000)


def tearDownModule() -> None:
    _BROWSER.close()
    _PLAYWRIGHT.stop()


def answer_dialog(page, value=None):
    """Answer the in-page dialog: fill its input when given, then confirm."""
    dialog = page.locator("#dpb-dialog")
    expect(dialog).to_be_visible()
    if value is not None:
        dialog.locator("input").fill(value)
    backdrop = dialog.element_handle()
    dialog.locator(".dialog-ok").click()
    # Wait for this dialog node to detach, not for the selector to stop
    # matching: the next step may open its own dialog before the selector
    # goes empty, and a re-resolving count check would miss that window.
    page.wait_for_function("(el) => !el.isConnected", arg=backdrop)


class ProjectEntryJourneyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page()
        self.addCleanup(self.page.close)
        self.origin = self.h.runtime.origin

    def _open_session(self) -> None:
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def test_shell_loads_with_zero_security_policy_violations(self) -> None:
        # ADR-0048: the pinned shell policy holds on a real load — one
        # violation event anywhere on the page fails here.
        self.page.add_init_script(
            "window.__dpbViolations = [];"
            "document.addEventListener('securitypolicyviolation', function (e) {"
            "  window.__dpbViolations.push(e.violatedDirective + ' ' + e.blockedURI);"
            "});"
        )
        self._open_session()
        self.assertEqual(self.page.evaluate("window.__dpbViolations"), [])

    def _add_project(self, path: Path, name: str = "") -> None:
        self.page.fill("#project-path", str(path))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        if name:
            self.page.fill("#project-name", name)
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(1)

    def test_panels_survive_the_first_load_window(self) -> None:
        # The session-ready signal fires before the first loadProjects()
        # completes, so a panel opened in that window used to be discarded by
        # the late renderProjects() as if no project held it. Register a
        # project over the API, hold the page's projects response, and only
        # then open the page: the boot reaches the ready state while
        # renderProjects() has not run yet — the exact window in which the
        # late render used to discard an open panel.
        directory = self.h.make_directory("first-load-window")
        (directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(directory, name="Window")
        assert registered.status == 200, registered.text
        held = []
        self.page.route(
            "**/api/v1/projects", lambda route: held.append(route)
        )
        try:
            self.page.goto(self.h.runtime.bootstrap_url)
            expect(self.page.locator("#session-state")).to_contain_text(
                "会话有效"
            )
            self.page.locator("#settings-open").focus()
            self.page.locator("#settings-open").press("Enter")
            expect(self.page.locator("#settings-panel")).to_be_focused()
            # A renderProjects() running in this window must not discard the
            # open panel: before the projectsLoaded guard it read as orphaned.
            self.page.wait_for_timeout(300)
            expect(self.page.locator("#settings-panel")).to_be_focused()
        finally:
            for route in held:
                route.continue_()
        # The delayed render finally ran: the project row exists and the
        # settings panel is still standing, not discarded as orphaned.
        expect(self.page.locator("#project-rows tr")).to_have_count(1)
        expect(self.page.locator("#settings-panel")).to_be_focused()

    def test_bootstrap_is_exchanged_once_and_cleared_from_the_url(self) -> None:
        self._open_session()
        # The one-time secret is gone from the address bar as soon as the
        # exchange starts, so it cannot be bookmarked or replayed by reload.
        expect(self.page).to_have_url(self.origin + "/")
        self.page.reload()
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#session-state")).to_contain_text("会话不可用")
        expect(self.page.locator("#workspace-welcome")).to_be_hidden()

    def test_shell_without_bootstrap_shows_no_project_data_or_credential(self) -> None:
        self.page.goto(self.origin + "/")
        expect(self.page.locator("#session-error")).to_be_visible()
        body = self.page.inner_text("body")
        self.assertNotIn(self.h.workspace.name, body)
        self.assertNotIn("bootstrap=", body)

    def test_add_project_confirm_switch_and_rename_with_the_keyboard(self) -> None:
        self._open_session()
        directory = self.h.make_directory("设计 项目 alpha")

        # Both steps of registration are completable from the keyboard:
        # Enter submits the path, and focus moves to the confirm control so
        # Enter registers without a pointer.
        self.page.fill("#project-path", str(directory))
        self.page.press("#project-path", "Enter")
        expect(self.page.locator("#candidate")).to_be_visible()
        expect(self.page.locator("#candidate-path")).to_have_text(
            str(directory.resolve())
        )
        expect(self.page.locator("#candidate-identity")).not_to_be_empty()
        expect(self.page.locator("#candidate-scope")).to_contain_text("只读")
        expect(self.page.locator("#register-button")).to_be_focused()

        self.page.keyboard.press("Enter")
        row = self.page.locator("#project-rows tr").first
        expect(row).to_be_visible()
        expect(row.locator(".project-name")).to_have_text("设计 项目 alpha")
        expect(row.locator(".state-badge")).to_have_text("已连接")
        expect(row.locator(".grant-list")).to_have_text("只读")
        expect(self.page.locator("#list-empty")).to_be_hidden()
        # The candidate is hidden before the list rebuild, so registration
        # must still land focus inside the rebuilt list.
        expect(self.page.locator("#list-heading")).to_be_focused()

        row.locator(".open-button").click()
        expect(row.locator(".current-flag")).to_be_visible()

        row_action(row, "rename").click()
        answer_dialog(self.page, "重命名后的项目")
        expect(row.locator(".project-name")).to_have_text("重命名后的项目")

        row_action(row, "grants").click()
        answer_dialog(self.page, "read, write")
        expect(row.locator(".grant-list")).to_contain_text("写入")

    def test_the_asset_flow_is_completable_from_the_keyboard(self) -> None:
        """R15: the core flow stays completable without a pointer."""
        self._open_session()
        directory = self.h.make_directory("keyboard-flow")
        (directory / "brand.md").write_text("# Brand\n", encoding="utf-8")

        # Registration from the keyboard: Enter submits the path and lands on
        # the confirm control, so a second Enter registers.
        self.page.fill("#project-path", str(directory))
        self.page.press("#project-path", "Enter")
        expect(self.page.locator("#register-button")).to_be_focused()
        self.page.keyboard.press("Enter")
        row = self.page.locator("#project-rows tr").first
        expect(row).to_be_visible()

        project_id = next(
            entry["projectId"]
            for entry in self.h.projects()["projects"]
            if entry["canonicalPath"] == str(directory.resolve())
        )
        imported = self.h.import_assets(project_id, ["brand.md"])
        assert imported.status == 200, imported.text

        # Reach the assets panel through the row menu, arrow keys only.
        more = row.locator(".more-button")
        more.focus()
        self.page.keyboard.press("ArrowDown")
        for _ in range(12):
            focused = self.page.evaluate(
                "() => (document.activeElement || {}).className || ''"
            )
            if focused.startswith("assets-button"):
                break
            self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#assets-panel")).to_be_visible()

        # Search and select, still without a pointer.
        self.page.fill("#assets-query", "brand")
        self.page.press("#assets-query", "Enter")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        self.page.locator(".asset-item .asset-select").first.focus()
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#asset-detail")).to_be_visible()
        expect(self.page.locator("#asset-detail-heading")).to_have_text("brand.md")

    def test_workspace_header_and_rail_open_the_panels(self) -> None:
        self._open_session()
        expect(self.page.locator("#workspace-welcome")).to_be_visible()
        expect(self.page.locator("#workspace-header")).to_be_hidden()
        directory = self.h.make_directory("workspace-rail")
        self._add_project(directory, name="Rail")
        row = self.page.locator("#project-rows tr").first
        expect(self.page.locator("#workspace-header")).to_be_hidden()
        row.locator(".open-button").click()
        expect(self.page.locator("#workspace-header")).to_be_visible()
        expect(self.page.locator("#workspace-welcome")).to_be_hidden()
        expect(self.page.locator("#workspace-title")).to_have_text("Rail")
        self.page.click("#ws-assets")
        expect(self.page.locator("#assets-panel")).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#assets-panel")).to_be_hidden()
        expect(self.page.locator("#workspace-overview")).to_be_visible()
        expect(self.page.locator("#ws-assets")).to_be_focused()
        self.page.click("#ws-canvas")
        expect(self.page.locator("#canvas-panel")).to_be_visible()

    def test_workspace_overview_opens_a_panel_and_returns(self) -> None:
        self._open_session()
        directory = self.h.make_directory("workspace-overview")
        self._add_project(directory, name="Overview")
        row = self.page.locator("#project-rows tr").first
        row.locator(".open-button").click()
        expect(self.page.locator("#workspace-overview")).to_be_visible()
        self.page.click("#ov-assets")
        expect(self.page.locator("#assets-panel")).to_be_visible()
        expect(self.page.locator("#workspace-overview")).to_be_hidden()
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#workspace-overview")).to_be_visible()
        expect(self.page.locator("#ov-assets")).to_be_focused()

    def test_capability_from_another_row_follows_that_project(self) -> None:
        # The workspace makes one project current and the header names it:
        # a panel opened from a row must not leave the header on another one.
        self._open_session()
        first = self.h.make_directory("alpha-row")
        second = self.h.make_directory("beta-row")
        self._add_project(first, name="First")
        self.page.fill("#project-path", str(second))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Second")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)

        first_row = self.page.locator("#project-rows tr", has_text="First")
        second_row = self.page.locator("#project-rows tr", has_text="Second")
        first_row.locator(".more-button").click()
        first_row.locator(".assets-button").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()
        expect(self.page.locator("#workspace-title")).to_have_text("First")
        expect(first_row.locator(".current-flag")).to_be_visible()
        expect(first_row.locator(".open-button")).to_be_hidden()

        # Switching the current project closes the open panel, so the header
        # can never describe a different project than the panel below it.
        second_row.locator(".open-button").click()
        expect(self.page.locator("#assets-panel")).to_be_hidden()
        expect(self.page.locator("#workspace-title")).to_have_text("Second")
        expect(second_row.locator(".current-flag")).to_be_visible()
        expect(self.page.locator("#workspace-overview")).to_be_visible()

    def test_activating_the_current_row_hands_focus_to_the_header(self) -> None:
        # "设为当前" hides itself once its row is current, which would drop
        # focus to the document body and send the next Tab back to the top.
        self._open_session()
        self._add_project(self.h.make_directory("focus-handoff"), name="Focus")
        self.page.focus("#project-rows tr .open-button")
        self.page.keyboard.press("Enter")
        expect(self.page.locator("#workspace-header")).to_be_visible()
        expect(self.page.locator("#workspace-title")).to_be_focused()
        expect(self.page.locator("#workspace-title")).to_have_text("Focus")

    def test_welcome_asks_to_choose_once_a_project_exists(self) -> None:
        # Registration does not make a project current, so "no projects" and
        # "projects but none chosen" must not share registration copy.
        self._open_session()
        expect(self.page.locator("#workspace-welcome-title")).to_have_text(
            "从一个本机项目开始"
        )
        self._add_project(self.h.make_directory("welcome-copy"), name="Welcome")
        expect(self.page.locator("#workspace-welcome")).to_be_visible()
        expect(self.page.locator("#workspace-welcome-title")).to_have_text(
            "选择一个项目"
        )
        self.page.locator("#project-rows tr .open-button").click()
        expect(self.page.locator("#workspace-welcome")).to_be_hidden()

    def test_removing_the_current_project_closes_its_open_panel(self) -> None:
        # The header and a panel both describe the current project, so a
        # removal that takes the project away must take the panel with it.
        self._open_session()
        self._add_project(self.h.make_directory("panel-outlives"), name="Doomed")
        self.page.locator("#project-rows tr .open-button").first.click()
        self.page.click("#ws-assets")
        expect(self.page.locator("#assets-panel")).to_be_visible()
        row_action(self.page.locator("#project-rows tr").first, "remove").click()
        answer_dialog(self.page)
        expect(self.page.locator("#project-rows tr")).to_have_count(0)
        expect(self.page.locator("#assets-panel")).to_be_hidden()
        expect(self.page.locator("#workspace-welcome")).to_be_visible()
        # Removing a row rebuilds the list, so the control that started the
        # removal is gone. Focus must land in the list, not on the body.
        expect(self.page.locator("#list-heading")).to_be_focused()

    def test_removing_another_project_keeps_the_open_panel(self) -> None:
        # A panel belongs to the current project. Removing a different row
        # must not close it, and focus still has to survive the rebuild.
        self._open_session()
        self._add_project(self.h.make_directory("kept"), name="Kept")
        self.page.locator("#project-rows tr .open-button").first.click()
        self.page.fill("#project-path", str(self.h.make_directory("elsewhere")))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Elsewhere")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)

        kept = self.page.locator("#project-rows tr", has_text="Kept")
        row_action(kept, "assets").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()

        elsewhere = self.page.locator("#project-rows tr", has_text="Elsewhere")
        row_action(elsewhere, "remove").click()
        answer_dialog(self.page)
        expect(self.page.locator("#project-rows tr")).to_have_count(1)
        expect(self.page.locator("#assets-panel")).to_be_visible()
        expect(self.page.locator("#workspace-title")).to_have_text("Kept")
        expect(self.page.locator("#list-heading")).to_be_focused()

    def test_settings_panel_survives_a_refresh_without_a_current_project(
        self,
    ) -> None:
        # The settings panel is not tied to a project. With a project
        # registered but none current, refreshing the list must not take it
        # down as if an orphaned project panel had outlived its project.
        self._open_session()
        self._add_project(self.h.make_directory("settings-survives"), name="Idle")
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-panel")).to_be_visible()
        # loadProjects() always rebuilds the rows, so the old row node leaving
        # the document is the refresh-complete signal. The row count alone is
        # already satisfied before the refresh runs.
        stale = self.page.locator("#project-rows tr").first.element_handle()
        self.page.click("#refresh-button")
        self.page.wait_for_function("(el) => !el.isConnected", arg=stale)
        expect(self.page.locator("#settings-panel")).to_be_visible()
        # Switching the current project is also a project-scope cleanup, and
        # the settings panel still describes no project of its own.
        self.page.locator("#project-rows tr .open-button").first.click()
        expect(
            self.page.locator("#project-rows tr", has_text="Idle").locator(
                ".current-flag"
            )
        ).to_be_visible()
        expect(self.page.locator("#settings-panel")).to_be_visible()

    def test_failed_session_closes_the_open_project_panel(self) -> None:
        # The header and the panel both describe the current project. When the
        # session dies the panel leaves with the header instead of showing a
        # project nothing on the page names any more.
        self._open_session()
        self._add_project(self.h.make_directory("session-panel"), name="Stale")
        self.page.locator("#project-rows tr .open-button").first.click()
        self.page.click("#ws-assets")
        expect(self.page.locator("#assets-panel")).to_be_visible()
        # A 401 on the list read is the session-expiry path loadProjects()
        # already handles; the route makes it deterministic.
        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            ),
        )
        self.page.click("#refresh-button")
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#workspace-header")).to_be_hidden()
        expect(self.page.locator("#assets-panel")).to_be_hidden()
        # The panel that held focus is gone, so the explanation is where
        # focus lands instead of the document body.
        expect(self.page.locator("#session-error")).to_be_focused()

    def test_failed_session_closes_the_settings_panel(self) -> None:
        # The settings panel's backup calls need the same session, so a
        # failed list read takes it down with the rest of the authenticated
        # surface rather than leaving it open behind a dead session.
        self._open_session()
        self._add_project(self.h.make_directory("session-settings"), name="Idle")
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-panel")).to_be_visible()
        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            ),
        )
        self.page.click("#refresh-button")
        expect(self.page.locator("#settings-panel")).to_be_hidden()
        expect(self.page.locator("#session-error")).to_be_focused()

    def test_failed_session_closes_an_open_dialog(self) -> None:
        # A list read that fails with 401 while a dialog is open must not
        # leave the dialog behind its backdrop with focus moved under it.
        self._open_session()
        self._add_project(self.h.make_directory("session-dialog"), name="Idle")
        held = []
        self.page.route("**/api/v1/projects", lambda route: held.append(route))
        try:
            self.page.click("#refresh-button")
            # Open a rename dialog and leave it open; the held read fails
            # while it is showing.
            row_action(self.page.locator("#project-rows tr").first, "rename").click()
            expect(self.page.locator("#dpb-dialog")).to_be_visible()
            held[0].fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            )
            expect(self.page.locator("#dpb-dialog")).to_have_count(0)
            expect(self.page.locator("#session-error")).to_be_focused()
        finally:
            for route in held[1:]:
                route.continue_()

    def test_a_successful_switch_clears_the_list_error(self) -> None:
        # A failed action leaves an error above the list. A switch that
        # succeeds must not leave it there reading as if the switch failed.
        self._open_session()
        self._add_project(self.h.make_directory("error-first"), name="First")
        self.page.fill(
            "#project-path", str(self.h.make_directory("error-second"))
        )
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Second")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)
        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        self.page.click("#refresh-button")
        expect(self.page.locator("#list-error")).to_be_visible()
        self.page.unroute("**/api/v1/projects")
        self.page.locator("#project-rows tr", has_text="First").locator(
            ".open-button"
        ).click()
        expect(self.page.locator("#workspace-title")).to_have_text("First")
        expect(self.page.locator("#list-error")).to_be_hidden()

    def test_disconnected_rebind_and_removal_journey(self) -> None:
        self._open_session()
        directory = self.h.make_directory("vanish")
        self._add_project(directory, name="Vanish")
        row = self.page.locator("#project-rows tr").first

        # The folder disappears: the UI must say disconnected on the next
        # probe instead of pretending the project is still usable.
        directory.rmdir()
        self.page.click("#refresh-button")
        expect(row.locator(".state-badge")).to_have_text("已断开")
        row.locator(".more-button").click()
        expect(row.locator(".rebind-button")).to_be_visible()
        self.page.keyboard.press("Escape")

        replacement = self.h.make_directory("vanish-moved")
        row_action(row, "rebind").click()
        answer_dialog(self.page, str(replacement))
        answer_dialog(self.page)
        expect(row.locator(".state-badge")).to_have_text("已连接")
        expect(row.locator(".cell-path code")).to_have_text(
            str(replacement.resolve())
        )

        # Removal unregisters only; the folder itself stays on disk.
        row_action(row, "remove").click()
        answer_dialog(self.page)
        expect(self.page.locator("#project-rows tr")).to_have_count(0)
        expect(self.page.locator("#list-empty")).to_be_visible()
        self.assertTrue(replacement.exists())

    def test_credential_is_never_persisted_in_the_browser(self) -> None:
        self._open_session()
        self._add_project(self.h.make_directory("storage"), name="Storage")
        self.assertEqual(self.page.evaluate("() => localStorage.length"), 0)
        self.assertEqual(self.page.evaluate("() => sessionStorage.length"), 0)
        self.assertEqual(self.page.evaluate("() => document.cookie"), "")
        # The live session token never appears in the served document either.
        self.assertNotIn(self.h.runtime.session.token, self.page.content())

    def test_rejections_shown_to_the_maintainer_do_not_leak_paths(self) -> None:
        self._open_session()
        secret = self.h.workspace / "confidential-plans"
        self.page.fill("#project-path", str(secret))
        self.page.click("#probe-button")
        error = self.page.locator("#list-error")
        expect(error).to_be_visible()
        self.assertNotIn("confidential-plans", error.inner_text())

    def test_credential_record_is_not_reachable_over_http(self) -> None:
        self._open_session()
        result = self.page.evaluate(
            "async () => { const r = await fetch('/session/session.json');"
            " return { status: r.status, body: await r.text() }; }"
        )
        # Unauthenticated, so the file is not a route at all: never 200.
        self.assertIn(result["status"], (401, 404))
        self.assertNotIn("bootId", result["body"])
        self.assertNotIn("bootstrap", result["body"])

    def test_static_shell_is_reachable_without_a_session(self) -> None:
        # A second page with no credential can load the shell (browser
        # navigation cannot carry a header), and it shows the error state
        # rather than any project data.
        other = _BROWSER.new_page()
        self.addCleanup(other.close)
        other.goto(self.origin + "/app.html")
        expect(other.locator("#session-error")).to_be_visible()
        self.assertEqual(
            other.evaluate("() => document.querySelectorAll('#project-rows tr').length"),
            0,
        )


class AssetsPanelJourneyTest(unittest.TestCase):
    """WB-03 in the browser: find, inspect, and preview an imported asset."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.token = self.h.runtime.session.token
        self.page = _BROWSER.new_page()
        self.addCleanup(self.page.close)
        self.origin = self.h.runtime.origin
        self.directory = self.h.make_directory("assets-ui")
        (self.directory / "site").mkdir()
        (self.directory / "site" / "index.html").write_text(
            "<!doctype html><h1>Imported page</h1>"
            "<img src=\"https://cdn.example.com/logo.png\" alt=\"\">"
            "<script>document.title='ran'</script>",
            encoding="utf-8",
        )
        (self.directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Assets")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        granted = self.h.grant(self.project_id, ["read", "write"], expected_counter=0)
        assert granted.status == 200, granted.text
        self.page_asset = self.h.import_assets(self.project_id, ["site"]).json["result"]["asset"]
        self.markdown_asset = self.h.import_assets(self.project_id, ["brand.md"]).json["result"]["asset"]
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def _open_panel(self) -> None:
        row_action(self.page, "assets").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()
        expect(self.page.locator(".asset-item")).to_have_count(2)

    def test_search_detail_and_capabilities_are_visible(self) -> None:
        self._open_panel()
        # Search narrows the list and says why an item matched.
        self.page.fill("#assets-query", "brand")
        self.page.click("#assets-search-button")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        expect(self.page.locator(".asset-name").first).to_have_text("brand.md")
        self.page.fill("#assets-query", "")
        self.page.select_option("#assets-kind", "static-package")
        self.page.click("#assets-search-button")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        row = self.page.locator(".asset-item").first
        expect(row.locator(".asset-meta")).to_contain_text("静态预览")

        row.locator(".asset-select").click()
        expect(self.page.locator("#asset-detail")).to_be_visible()
        expect(self.page.locator("#asset-detail-heading")).to_have_text("site")
        expect(self.page.locator("#asset-detail-capabilities")).to_contain_text("参考")
        expect(self.page.locator("#asset-detail-capabilities")).to_contain_text(
            "静态预览"
        )
        expect(self.page.locator("#asset-detail-lifecycle")).to_have_text("草稿")
        expect(self.page.locator("#asset-manifest li")).to_have_count(1)
        expect(self.page.locator("#asset-locators li").first).to_contain_text(
            "site/index.html"
        )

    def _wait_for_preview_frame(self, timeout_ms: int = 25000):
        """The loaded preview frame, located by origin (it loads asynchronously).

        Twenty-five seconds, not ten: these poll for a cross-origin frame and
        the whole file runs on one loaded CI host.
        """
        deadline = timeout_ms
        waited = 0
        while waited < deadline:
            for candidate in self.page.frames:
                if candidate.url.startswith(self.h.preview_origin):
                    return candidate
            self.page.wait_for_timeout(100)
            waited += 100
        raise AssertionError("the preview frame did not load")

    def _open_static_package(self) -> None:
        """Filter to the static package before selecting it.

        Both assets are imported within the same second, so the list order
        inside one match rank is the stable-id tie-break, not import order:
        the test must name what it wants instead of assuming position.
        """
        self._open_panel()
        self.page.select_option("#assets-kind", "static-package")
        self.page.click("#assets-search-button")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        self.page.locator(".asset-item").first.locator(".asset-select").click()
        expect(self.page.locator("#asset-detail-kind")).to_have_text("静态页面包")

    def test_static_preview_blocks_the_page_script(self) -> None:
        self._open_static_package()
        self.page.click("#asset-preview-static")
        frame = self.page.frame_locator("#asset-preview-frame")
        expect(frame.locator("h1")).to_have_text("Imported page")
        handle = self._wait_for_preview_frame()
        self.assertNotEqual(handle.evaluate("() => document.title"), "ran")
        note = self.page.locator("#asset-preview-note")
        expect(note).to_contain_text("脚本已被禁止")

    def test_dynamic_preview_is_explicit_and_stays_isolated(self) -> None:
        self._open_static_package()
        self.page.click("#asset-preview-static")
        expect(self.page.locator("#asset-preview-enable")).to_be_visible()
        self.page.click("#asset-preview-enable")
        answer_dialog(self.page)
        expect(self.page.locator("#asset-preview-enable")).to_be_hidden()
        self.page.click("#asset-preview-dynamic")
        expect(self.page.locator("#asset-preview-frame")).to_have_attribute(
            "sandbox", "allow-scripts"
        )
        expect(self.page.locator("#asset-preview-note")).to_contain_text("无凭证")
        handle = self._wait_for_preview_frame()
        # Enabling already switched to dynamic, so the click above re-selects
        # the same mode and may reload the frame once more. Wait for the title
        # instead of reading it back, so the check does not race that reload.
        handle.wait_for_function("() => document.title === 'ran'", timeout=10000)

    def test_a_carrier_without_preview_capability_shows_no_dynamic_button(self) -> None:
        self._open_panel()
        self.page.select_option("#assets-kind", "markdown")
        self.page.click("#assets-search-button")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        self.page.locator(".asset-item").first.locator(".asset-select").click()
        self.page.click("#asset-preview-static")
        expect(self.page.locator("#asset-preview-enable")).to_be_hidden()

    def test_the_preview_names_the_external_resources_it_blocks(self) -> None:
        """R03: an off-machine resource is marked, never silently dropped."""
        self._open_static_package()
        self.page.click("#asset-preview-static")
        external = self.page.locator("#asset-preview-external")
        expect(external).to_be_visible()
        expect(external).to_contain_text("https://cdn.example.com/logo.png")
        expect(external).to_contain_text("不会自动放宽策略")



class DesignSystemJourneyTest(unittest.TestCase):
    """WB-05 in the browser: edit tokens, see real errors, publish, preview."""

    TOKENS = {
        "color": {"brand": "#1f4fd8", "ink": "#16181d"},
        "space": {"gap": "8px"},
        "theme": {"dark": {"color": {"ink": "#eceff4"}}},
    }

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page()
        self.addCleanup(self.page.close)
        self.origin = self.h.runtime.origin
        self.directory = self.h.make_directory("design-system-ui")
        (self.directory / "tokens").mkdir()
        self.baseline = self.directory / "tokens" / "brand.json"
        self.baseline.write_text(
            json.dumps(self.TOKENS, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (self.directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status == 200
        self.markdown = self.h.import_assets(self.project_id, ["brand.md"]).json["result"][
            "asset"
        ]
        imported = self.h.import_assets(self.project_id, ["tokens/brand.json"])
        assert imported.status == 200, imported.text
        self.tokens = imported.json["result"]["asset"]
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def _open_asset(self, kind: str) -> None:
        row_action(self.page, "assets").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()
        self.page.select_option("#assets-kind", kind)
        self.page.click("#assets-search-button")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        self.page.locator(".asset-item").first.locator(".asset-select").click()
        expect(self.page.locator("#asset-detail")).to_be_visible()

    def _open_design_system(self) -> None:
        self._open_asset("tokens")
        expect(self.page.locator("#asset-design-system-controls")).to_be_visible()
        self.page.click("#asset-design-system")
        expect(self.page.locator("#tokens-panel")).to_be_visible()
        expect(self.page.locator("#tokens-heading")).to_contain_text(self.tokens["name"])

    def _preview_frame(self, timeout_ms: int = 25000):
        waited = 0
        while waited < timeout_ms:
            for candidate in self.page.frames:
                if candidate.url.startswith(self.h.preview_origin):
                    return candidate
            self.page.wait_for_timeout(100)
            waited += 100
        raise AssertionError("the design-system sample frame did not load")

    def _edit(self, document: dict) -> None:
        self.page.fill(
            "#tokens-document", json.dumps(document, ensure_ascii=False, indent=2)
        )

    def _save(self) -> None:
        self.page.click("#tokens-save")
        # Wait for the real outcome instead of racing the next request.
        expect(self.page.locator("#tokens-status")).to_contain_text("草稿已保存")

    def _publish(self, number: int) -> None:
        self.page.click("#tokens-publish")
        expect(self.page.locator("#tokens-status")).to_contain_text(
            f"已发布第 {number} 次修订"
        )

    def test_a_double_click_on_a_mutating_button_sends_one_request(self) -> None:
        self._open_design_system()
        self._edit(self.TOKENS)
        self._save()
        seen = []
        held = []

        def hold(route):
            seen.append(route.request.url)
            held.append(route)

        self.page.route("**/tokens-publish", hold)
        button = self.page.locator("#tokens-publish")
        button.dblclick(force=True)
        deadline = time.monotonic() + 5
        while not held and time.monotonic() < deadline:
            self.page.wait_for_timeout(10)
        self.assertTrue(held, "the publish request was not intercepted")
        expect(button).to_be_disabled()
        expect(button).to_have_attribute("aria-busy", "true")
        expect(button).to_contain_text("发布中")
        held[0].continue_()
        expect(self.page.locator("#tokens-status")).to_contain_text("已发布第 1 次修订")
        self.assertEqual(len(seen), 1)
        expect(button).to_be_enabled()
        expect(button).not_to_have_attribute("aria-busy", "true")
        expect(button).to_have_text("发布新版本")

    def test_a_hung_request_times_out_with_a_retryable_message(self) -> None:
        self._open_design_system()
        self._edit(self.TOKENS)
        self._save()
        # Simulate a request that never answers at the fetch boundary. A
        # Playwright route would leave a paused route task behind after the
        # product's AbortController cancels the request; the fetch stub keeps
        # the timeout real (the signal is the product's own) without leaking
        # a Page._on_route task into the next test.
        self.page.evaluate(
            """() => {
              const original = window.fetch;
              let hung = true;
              window.fetch = (input, init) => {
                const url = typeof input === "string" ? input : input.url;
                if (hung && url.includes("/tokens-publish")) {
                  hung = false;
                  return new Promise((resolve, reject) => {
                    const signal = init && init.signal;
                    if (signal) {
                      signal.addEventListener("abort", () => {
                        const error = new Error("aborted");
                        error.name = "AbortError";
                        reject(error);
                      });
                    }
                  });
                }
                return original(input, init);
              };
            }"""
        )
        button = self.page.locator("#tokens-publish")
        button.click()
        expect(button).to_be_disabled()
        self.page.wait_for_timeout(10500)
        expect(self.page.locator("#tokens-error")).to_contain_text("timeout")
        expect(self.page.locator("#tokens-error")).to_contain_text("重试")
        expect(button).to_be_enabled()
        self._publish(1)

    def test_a_non_token_asset_has_no_design_system_entry(self) -> None:
        self._open_asset("markdown")
        expect(self.page.locator("#asset-design-system-controls")).to_be_hidden()
        expect(self.page.locator("#asset-design-system-hint")).to_be_hidden()

    def test_edit_publish_diff_preview_and_baseline_proposal(self) -> None:
        self._open_design_system()
        expect(self.page.locator("#tokens-validation")).to_contain_text("校验通过")
        expect(self.page.locator("#tokens-document")).to_have_value(
            re.compile(r"#1f4fd8")
        )
        expect(self.page.locator("#tokens-status")).to_contain_text("草稿")

        # A broken document is refused with the real reason, and no revision
        # appears: the refusal is not a UI decoration.
        self._edit({"color": {"a": {"$ref": "color.b"}, "b": {"$ref": "color.a"}}})
        self.page.click("#tokens-save")
        expect(self.page.locator("#tokens-error")).to_be_visible()
        expect(self.page.locator("#tokens-error")).to_contain_text("invalid-input")
        self.assertEqual(self.h.runtime.store.asset_revisions(self.tokens["assetId"]), [])

        # A valid edit saves as a draft and then publishes a fixed revision.
        first = {
            "color": {"brand": "#1f4fd8", "ink": "#16181d"},
            "space": {"gap": "8px"},
            "theme": {"dark": {"color": {"ink": "#eceff4"}}},
        }
        self._edit(first)
        self._save()
        self._publish(1)
        self.assertEqual(
            len(self.h.runtime.store.asset_revisions(self.tokens["assetId"])), 1
        )

        second = {
            "color": {"brand": "#0b5fce", "ink": "#16181d"},
            "space": {"gap": "12px"},
            "theme": {"dark": {"color": {"ink": "#eceff4"}}},
        }
        self._edit(second)
        self._save()
        self._publish(2)
        self.page.click("#tokens-diff-button")
        expect(self.page.locator("#tokens-diff-counts")).to_contain_text("变更 2")
        expect(self.page.locator("#tokens-diff")).to_contain_text("color.brand")
        expect(self.page.locator("#tokens-diff")).to_contain_text("#0b5fce")

        # The theme switch is a real render from the stored values.
        expect(self.page.locator("#tokens-theme")).to_contain_text("dark")
        self.page.select_option("#tokens-theme", "dark")
        self.page.click("#tokens-preview-refresh")
        expect(self.page.locator("#tokens-preview-note")).to_contain_text("主题：dark")
        frame = self._preview_frame()
        frame.wait_for_selector("h1", timeout=10000)
        self.assertIn("#eceff4", frame.inner_text("body"))

        # Replacing the project baseline stays a maintainer decision.
        before = self.baseline.read_bytes()
        expect(self.page.locator("#tokens-baseline-path")).to_have_value(
            "tokens/brand.json"
        )
        self.page.click("#tokens-baseline-button")
        expect(self.page.locator("#tokens-baseline-result")).to_contain_text(
            "等待授权"
        )
        expect(self.page.locator("#tokens-baseline-result")).to_contain_text(
            "本操作没有写入项目文件"
        )
        self.assertEqual(self.baseline.read_bytes(), before)

        # The proposal is the ordinary R06 proposal, reviewed elsewhere.
        row_action(self.page, "proposals").click()
        expect(self.page.locator("#proposals-panel")).to_be_visible()
        expect(self.page.locator(".proposal-item")).to_have_count(1)
        expect(self.page.locator(".proposal-summary").first).to_contain_text(
            "设计系统基线替换"
        )

    def test_the_affected_list_names_real_dependent_components(self) -> None:
        self._open_design_system()
        self._publish(1)
        # A component published against this revision is a real dependent.
        revision = self.h.runtime.store.latest_revision(self.tokens["assetId"])
        (self.directory / "button.md").write_text("# Button\n", encoding="utf-8")
        component = self.h.import_assets(self.project_id, ["button.md"]).json["result"][
            "asset"
        ]
        published = self.h.asset_action(
            self.project_id,
            component["assetId"],
            "publish-with-deps",
            payload={
                "dependencies": [
                    {
                        "assetId": self.tokens["assetId"],
                        "revisionId": revision["revision_id"],
                    }
                ]
            },
        )
        self.assertEqual(published.status, 200, published.text)
        self.page.click("#tokens-close")
        self._open_design_system()
        expect(self.page.locator("#tokens-affected")).to_contain_text("button.md")
        expect(self.page.locator("#tokens-affected-note")).to_contain_text("不会自动升级")


class ComponentDocumentJourneyTest(unittest.TestCase):
    """WB-06 in the browser: define, publish, instantiate, distill."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page()
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("documents-ui")
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        row_action(self.page, "assets").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()

    def _assets(self, kind: str | None = None) -> list[dict]:
        rows = self.h.runtime.store.project_assets(self.project_id)
        return [row for row in rows if kind is None or row["kind"] == kind]

    def _instance_frame(self, timeout_ms: int = 25000):
        waited = 0
        while waited < timeout_ms:
            for candidate in self.page.frames:
                if candidate.url.startswith(self.h.preview_origin):
                    return candidate
            self.page.wait_for_timeout(100)
            waited += 100
        raise AssertionError("the component sample frame did not load")

    def test_create_edit_publish_and_instantiate_a_component(self) -> None:
        self.page.click("#create-component")
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#document-heading")).to_contain_text("组件")
        expect(self.page.locator("#document-validation")).to_contain_text("校验通过")
        expect(self.page.locator("#document-text")).to_have_value(
            re.compile(r'"label"')
        )
        # Creating a workbench document writes no project file.
        self.assertEqual(list(self.directory.iterdir()), [])
        component = self._assets("component")[0]
        component_id = component["asset_id"]

        definition = {
            "name": "按钮",
            "description": "主要操作",
            "props": [
                {"name": "label", "type": "string", "default": "确定"},
                {"name": "tone", "type": "enum", "values": ["primary", "ghost"],
                 "default": "primary"},
            ],
            "variants": [{"name": "size", "values": ["s", "m"]}],
            "states": ["default", "hover"],
            "slots": [{"name": "icon"}],
            "constraints": {"minWidth": "4rem"},
            "dependencies": {"tokens": [], "components": []},
        }
        self.page.fill("#document-text", json.dumps(definition, ensure_ascii=False))
        self.page.click("#document-save")
        expect(self.page.locator("#document-status")).to_contain_text("草稿已保存")

        # The instance sample renders the declared surface with real values.
        self.page.fill("#instance-params", json.dumps({"label": "保存"}, ensure_ascii=False))
        self.page.click("#instance-render")
        expect(self.page.locator("#instance-slots")).to_have_text("icon")
        expect(self.page.locator("#instance-note")).to_contain_text("组件源码未执行")
        frame = self._instance_frame()
        frame.wait_for_selector("h1", timeout=10000)
        body = frame.inner_text("body")
        self.assertIn("保存", body)
        self.assertIn("primary", body)

        # An unknown property type is refused with the real reason and
        # produces no revision.
        broken = dict(definition, props=[{"name": "tone", "type": "colour"}])
        self.page.fill("#document-text", json.dumps(broken, ensure_ascii=False))
        self.page.click("#document-save")
        expect(self.page.locator("#document-error")).to_be_visible()
        self.assertEqual(
            self.h.runtime.store.asset_revisions(component_id), []
        )

        self.page.fill("#document-text", json.dumps(definition, ensure_ascii=False))
        self.page.click("#document-save")
        expect(self.page.locator("#document-status")).to_contain_text("草稿已保存")
        self.page.click("#document-publish")
        expect(self.page.locator("#document-status")).to_contain_text("已发布第 1 次修订")
        self.assertEqual(
            len(self.h.runtime.store.asset_revisions(component_id)), 1
        )
        expect(self.page.locator("#document-validation-errors")).to_be_empty()

        # R04: the publish advanced the counter, so the very next write from
        # this panel must carry the new one. A panel that kept the counter it
        # had before the publish would be refused here as a stale conflict.
        self.page.click("#document-save")
        expect(self.page.locator("#document-status")).to_contain_text("草稿已保存")
        expect(self.page.locator("#document-error")).to_be_hidden()
        self.page.click("#document-publish")
        expect(self.page.locator("#document-status")).to_contain_text("已发布第 2 次修订")
        self.assertEqual(
            len(self.h.runtime.store.asset_revisions(component_id)), 2
        )

    def test_create_a_page_and_distill_a_candidate_without_touching_it(self) -> None:
        self.page.click("#create-page")
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#page-distill")).to_be_visible()
        expect(self.page.locator("#component-instance")).to_be_hidden()
        self.page.click("#document-publish")
        expect(self.page.locator("#document-status")).to_contain_text("已发布第 1 次修订")
        page_asset = self._assets("page")[0]
        page_id = page_asset["asset_id"]
        before = self.page.input_value("#document-text")

        self.page.fill("#distill-nodes", "title")
        self.page.click("#distill-button")
        expect(self.page.locator("#distill-result")).to_contain_text("候选")
        expect(self.page.locator("#distill-result")).to_contain_text("complete=false")
        candidates = [
            row for row in self._assets("component") if "区块" in row["name"] or "新页面" in row["name"]
        ]
        self.assertEqual(len(candidates), 1)
        # The source page keeps its layout and its single revision.
        self.assertEqual(
            len(self.h.runtime.store.asset_revisions(page_id)), 1
        )
        self.page.click("#document-reload")
        expect(self.page.locator("#document-text")).to_have_value(before)


class CanvasJourneyTest(unittest.TestCase):
    """WB-07 in the browser: boards, gestures, saves, undo, snapshot."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        # The canvas panel is tall: a taller window keeps the board and the
        # asset list reachable by real pointer coordinates.
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("canvas-ui")
        (self.directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        imported = self.h.import_assets(self.project_id, ["brand.md"])
        self.asset = imported.json["result"]["asset"]
        published = self.h.asset_action(self.project_id, self.asset["assetId"], "publish")
        assert published.status == 200, published.text
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        row_action(self.page, "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()

    # -- helpers ---------------------------------------------------------

    def reload_canvases(self, timeout: float = 60.0) -> None:
        """Click reload and refuse to go on if the panel reported a failure.

        Without this a failed list read looks like an empty `<select>` and the
        next step times out with no reason; the panel already holds the real
        one in #canvas-error.
        """
        # openCanvas sets the scope text before it awaits its two loads, so a
        # click here before the scope is filled lands while the panel is still
        # opening: loadCanvases sees no project and returns without a list.
        expect(self.page.locator("#canvas-scope")).not_to_be_empty()
        self.page.click("#canvas-reload")
        error = self.page.locator("#canvas-error")
        # The 200-node and 201-instance journeys reload a large document; on a
        # loaded CI host the list read alone can take well past 25 s.
        deadline = time.time() + timeout
        while time.time() < deadline:
            if error.is_visible():
                raise AssertionError(f"canvas reload failed: {error.inner_text()}")
            if self.page.locator("#canvas-select option").count() > 0:
                return
            self.page.wait_for_timeout(120)
        state = self.page.evaluate(
            "() => ({save: document.querySelector('#canvas-save-state')?.textContent ?? null,"
            "  options: document.querySelectorAll('#canvas-select option').length,"
            "  panelHidden: document.querySelector('#canvas-panel')?.hidden ?? null,"
            "  error: document.querySelector('#canvas-error')?.textContent ?? null,"
            "  scope: document.querySelector('#canvas-scope')?.textContent ?? null,"
            "  nodes: document.querySelectorAll('.canvas-node').length,"
            "  buttonDisabled: document.querySelector('#canvas-reload')?.disabled ?? null,"
            "  zoomLabel: document.querySelector('#canvas-zoom-label')?.textContent ?? null,"
            "  boardOptions: document.querySelectorAll('#canvas-board option').length,"
            "  buttonBusy: document.querySelector('#canvas-reload')?.getAttribute('aria-busy') });")
        raise AssertionError(
            f"canvas reload produced neither a list nor an error in {timeout} s;"
            f" state={state}"
        )

    def create_canvas(self, name: str = "首页方案") -> None:
        self.page.fill("#canvas-name", name)
        self.page.click("#canvas-create")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        expect(self.page.locator(".canvas-node")).to_have_count(1)

    def test_switching_project_settles_a_canvas_draft(self) -> None:
        # The canvas draft is queued for the project its panel is open for.
        # A switch closes that panel and the next canvas load clears the
        # queue, so the draft is settled before the switch instead of being
        # dropped with the panel.
        other = self.h.make_directory("canvas-other")
        (other / "brand.md").write_text("# Other\n", encoding="utf-8")
        self.page.fill("#project-path", str(other))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Other")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)

        self.create_canvas("Alpha board")

        # Refuse every command submission, so the queued edit stays a draft.
        self.page.route(
            "**/api/v1/projects/*/actions/canvases/*/commands",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        # A queued board edit that cannot be submitted leaves the retry
        # button: the draft is real and cannot be committed right now.
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-retry")).to_be_visible()

        other_row = self.page.locator("#project-rows tr", has_text="Other")
        other_row.locator(".open-button").click()
        # The draft blocks the switch the same way the canvas close button
        # asks before dropping it.
        expect(self.page.locator("#dpb-dialog")).to_contain_text("切换项目")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        # The switch was refused: the header and the canvas panel still name
        # the same project, and the other row still offers 设为当前.
        expect(self.page.locator("#workspace-title")).to_have_text("Design")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(other_row.locator(".open-button")).to_be_visible()
        expect(self.page.locator("#list-error")).to_contain_text("未切换项目")

    def test_confirmed_discard_switches_and_leaves_a_usable_switch(self) -> None:
        # Confirming the discard closes the canvas panel with the old project,
        # but the orphaned draft must not break the next switch: the settle
        # step needs the panel context it no longer has.
        other = self.h.make_directory("canvas-confirm")
        (other / "brand.md").write_text("# Other\n", encoding="utf-8")
        self.page.fill("#project-path", str(other))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Other")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)

        self.create_canvas("Alpha board")

        self.page.route(
            "**/api/v1/projects/*/actions/canvases/*/commands",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-retry")).to_be_visible()

        # Confirm the discard: the switch proceeds and the canvas panel leaves
        # with the old project.
        other_row = self.page.locator("#project-rows tr", has_text="Other")
        other_row.locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("切换项目")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#workspace-title")).to_have_text("Other")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()

        # The orphaned draft must not break the next switch.
        third = self.h.make_directory("canvas-third")
        (third / "brand.md").write_text("# Third\n", encoding="utf-8")
        self.page.fill("#project-path", str(third))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Third")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(3)
        third_row = self.page.locator("#project-rows tr", has_text="Third")
        third_row.locator(".open-button").click()
        expect(self.page.locator("#workspace-title")).to_have_text("Third")
        expect(self.page.locator("#list-error")).to_be_hidden()

    def test_switching_with_a_saved_canvas_does_not_ask(self) -> None:
        # A canvas whose edits were committed holds no draft, so the settle
        # step is skipped and the switch goes straight through.
        other = self.h.make_directory("canvas-saved")
        (other / "brand.md").write_text("# Other\n", encoding="utf-8")
        self.page.fill("#project-path", str(other))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Other")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)

        self.create_canvas("Alpha board")
        # A board edit commits against the real server, so the canvas is
        # saved and holds no draft when the switch happens.
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")

        other_row = self.page.locator("#project-rows tr", has_text="Other")
        other_row.locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#workspace-title")).to_have_text("Other")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()

    def test_a_pending_draft_is_committed_before_the_switch(self) -> None:
        # The settle step commits what it can before it can ask. An edit still
        # inside the debounce window must reach the service, so the switch
        # asks nothing and the committed board outlives the closed panel.
        other = self.h.make_directory("canvas-flush")
        (other / "brand.md").write_text("# Other\n", encoding="utf-8")
        self.page.fill("#project-path", str(other))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        self.page.fill("#project-name", "Other")
        self.page.click("#register-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)

        self.create_canvas("Alpha board")
        canvas_id = self.canvas_id()
        node_id = self.only_node_id()
        start_x = self.node(node_id)["layout"]["x"]
        self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').click()
        self.page.locator("#canvas-viewport").press("ArrowRight")

        # Switch straight after the edit, while the move is still a draft: it
        # must reach the service before the panel closes, and no confirm may
        # stand in the way. Whether the settle step or the debounce timer
        # commits it, the switch owns the outcome.
        other_row = self.page.locator("#project-rows tr", has_text="Other")
        other_row.locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#workspace-title")).to_have_text("Other")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()

        # The service holds the move the panel no longer shows.
        listing = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{canvas_id}",
            token=self.h.token,
        )
        assert listing.status == 200, listing.text
        nodes = listing.json["document"]["boards"][0]["nodes"]
        moved = next(node for node in nodes if node["id"] == node_id)
        self.assertEqual(moved["layout"]["x"], start_x + 1)

    def test_round3_canvas_dark_theme(self) -> None:
        self.create_canvas()
        self.page.emulate_media(color_scheme="dark")
        node = self.page.locator(".canvas-node").first
        self.assertNotEqual(node.evaluate("el => getComputedStyle(el).backgroundColor"),
                            "rgb(247, 249, 252)")
        for token in ("--canvas-grid-1", "--canvas-grid-2", "--canvas-node-bg",
                      "--canvas-node-text-bg", "--canvas-node-instance-bg"):
            self.assertTrue(self.page.locator("html").evaluate(
                "(el, token) => getComputedStyle(el).getPropertyValue(token).trim()", token))
        expect(node).to_have_css("background-color", "rgb(43, 49, 61)")
        expect(self.page.locator("#canvas-stage")).to_have_css(
            "background-color", "rgb(28, 31, 37)")
        self.page.emulate_media(color_scheme="light")
        expect(node).to_have_css("background-color", "rgb(255, 255, 255)")
        css = (Path(__file__).parents[1] / "design_playbook_workbench" /
               "web" / "app.css").read_text(encoding="utf-8")
        for selector in (".canvas-node", ".canvas-node-text", ".canvas-node-instance"):
            body = re.search(re.escape(selector) + r"\s*\{([^}]+)", css)[1]
            self.assertNotRegex(body, r"background:\s*#")

    def test_round3_scheme_fields_are_grouped_and_compact(self) -> None:
        for selector in ("#scheme-rules", "#scheme-acceptance"):
            expect(self.page.locator(selector)).to_have_css("min-height", "80px")
        self.assertEqual(self.page.locator("#scheme-regions").evaluate(
            "el => el.parentElement.querySelector('label').htmlFor"), "scheme-regions")

    def test_a_container_node_edits_its_spacing_from_the_panel(self) -> None:
        """R09: spacing is editable in the property panel, not only in JSON."""
        # The UI's new-canvas template holds one text node, so the container
        # this test needs is created through the API and then loaded.
        created = self.h.action(
            self.project_id,
            "canvases",
            payload={
                "name": "间距画布",
                "document": {
                    "name": "间距画布",
                    "boards": [
                        {
                            "id": "b1",
                            "name": "画板 1",
                            "width": 1200,
                            "height": 800,
                            "nodes": [
                                {
                                    "id": "root",
                                    "type": "stack",
                                    "children": ["title"],
                                    "props": {"direction": "vertical"},
                                    "layout": {"x": 40, "y": 40, "width": 400,
                                               "height": 300, "z": 0},
                                },
                                {
                                    "id": "title",
                                    "type": "text",
                                    "children": [],
                                    "props": {"text": "标题"},
                                    "layout": {"x": 60, "y": 60, "width": 240,
                                               "height": 40, "z": 1},
                                },
                            ],
                            "flowEdges": [],
                        }
                    ],
                },
            },
        )
        self.assertEqual(created.status, 200, created.text)
        self.reload_canvases()
        expect(self.page.locator(".canvas-node")).to_have_count(2)

        root = self.page.locator(".canvas-node").first
        root.click()
        root_id = root.get_attribute("data-node-id")
        self.assertEqual(root_id, "root")
        expect(self.page.locator("#prop-gap")).to_be_enabled()
        self.page.fill("#prop-gap", "16px")
        self.page.fill("#prop-padding", "4px 8px")
        self.page.click("#prop-spacing-apply")
        self.wait_for(
            lambda: self.node("root")["props"].get("gap") == "16px",
            "the edited gap",
        )
        self.wait_saved()
        self.assertEqual(self.node("root")["props"].get("padding"), "4px 8px")

        # A leaf node has no children to space, so the panel says so by
        # disabling the fields rather than accepting a write that does nothing.
        self.page.locator(".canvas-node").last.click()
        expect(self.page.locator("#prop-gap")).to_be_disabled()

    def test_round3_canvas_node_selection_focuses_shortcut_scope(self) -> None:
        self.create_canvas()
        node = self.page.locator(".canvas-node").first
        node.click()
        expect(self.page.locator("#canvas-viewport")).to_be_focused()
        x = float(self.page.locator("#prop-x").input_value())
        self.page.keyboard.press("ArrowRight")
        expect(self.page.locator("#prop-x")).to_have_value(str(int(x + 1)))
        self.page.locator("#canvas-heading").focus()
        self.page.keyboard.press("ArrowRight")
        expect(self.page.locator("#prop-x")).to_have_value(str(int(x + 2)))
        self.page.locator("#prop-content").focus()
        self.page.keyboard.press("ArrowRight")
        expect(self.page.locator("#prop-x")).to_have_value(str(int(x + 2)))

        self.page.locator("#canvas-board").focus()
        self.page.keyboard.press("ArrowRight")
        expect(self.page.locator("#prop-x")).to_have_value(str(int(x + 2)))

    def canvas_id(self) -> str:
        return self.page.evaluate(
            "() => document.querySelector('#canvas-select').value"
        )

    def server_document(self) -> dict:
        listing = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{self.canvas_id()}",
            token=self.h.token,
        )
        assert listing.status == 200, listing.text
        return listing.json["document"]

    def server_nodes(self) -> list[dict]:
        return self.server_document()["boards"][0]["nodes"]

    def node(self, node_id: str) -> dict:
        return next(node for node in self.server_nodes() if node["id"] == node_id)

    def wait_saved(self) -> None:
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")

    def wait_for(self, check, label: str, timeout: float = 25.0):
        """Poll the service until the confirmed state satisfies ``check``.

        The save label alone is not a barrier (it also reads "saved" right
        after loading), so the assertions wait on the stored result.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = check()
            except (AssertionError, StopIteration):
                value = None
            if value:
                return value
            self.page.wait_for_timeout(120)
        raise AssertionError(f"timed out waiting for {label}")

    def wait_node_layout(self, node_id: str, predicate, label: str):
        return self.wait_for(
            lambda: predicate(self.node(node_id)["layout"]) and True, label
        )

    def wait_node_count(self, count: int):
        self.wait_for(lambda: len(self.server_nodes()) == count, f"{count} nodes")
        self.assertEqual(len(self.server_nodes()), count)
        # 服务端确认早于渲染它的响应回到页面。键盘操作读的是内存中的画布
        # （Ctrl+A 全选、Ctrl+D 复制），此刻继续会作用在过期的节点集合上——
        # 慢 I/O 下这正好让随后的对齐落空。
        self.page.wait_for_function(
            "n => document.querySelectorAll('.canvas-node').length === n", arg=count
        )

    def canvas_scale(self) -> float:
        return int(self.page.inner_text("#canvas-zoom-label").rstrip("%")) / 100

    def drag_node(self, node_id: str, dx: int, dy: int) -> None:
        """Drag a node by board units, not by screen pixels."""
        self.page.locator("#canvas-viewport").scroll_into_view_if_needed()
        scale = self.canvas_scale()
        box = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').bounding_box()
        assert box is not None
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 12)
        self.page.mouse.down()
        self.page.mouse.move(
            box["x"] + box["width"] / 2 + dx * scale,
            box["y"] + 12 + dy * scale,
            steps=6,
        )
        self.page.mouse.up()

    def only_node_id(self) -> str:
        return self.page.locator(".canvas-node").first.get_attribute("data-node-id")

    def canvas_action(self, verb: str, *, payload=None, expected=0):
        return http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/canvases/"
            f"{self.canvas_id()}/{verb}",
            method="POST",
            body={
                "operation": {
                    "operationId": f"op_ui_{verb}_{expected}",
                    "payload": {"action": verb, **(payload or {})},
                    "expectedCounter": expected,
                },
                **(payload or {}),
            },
            token=self.h.token,
            origin=self.h.runtime.origin,
        )

    # -- journeys --------------------------------------------------------

    def test_mouse_and_keyboard_editing_saves_confirmed_state(self) -> None:
        self.create_canvas()
        node_id = self.only_node_id()
        start = self.node(node_id)["layout"]

        # One drag gesture is one transaction, confirmed by the service. The
        # exact landing point depends on the fitted zoom, so the assertion is
        # about the acknowledged movement, not a pixel count.
        self.drag_node(node_id, 60, 40)
        self.wait_node_layout(
            node_id, lambda layout: layout["x"] > start["x"] + 50, "the dragged position"
        )
        self.wait_saved()
        dragged = self.node(node_id)["layout"]
        self.assertAlmostEqual(dragged["x"] - start["x"], 60, delta=2)
        self.assertAlmostEqual(dragged["y"] - start["y"], 40, delta=2)

        # Keyboard alternatives move the same selection.
        self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').click()
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self.wait_node_layout(
            node_id, lambda layout: layout["x"] > dragged["x"] + 0.5, "the keyboard move"
        )
        self.page.locator("#canvas-viewport").press("ArrowDown")
        self.wait_node_layout(
            node_id,
            lambda layout: layout["y"] > dragged["y"] + 0.5,
            "the keyboard move down",
        )
        self.wait_saved()
        after_keys = self.node(node_id)["layout"]
        self.assertAlmostEqual(after_keys["x"] - dragged["x"], 1, delta=0.5)
        self.assertAlmostEqual(after_keys["y"] - dragged["y"], 1, delta=0.5)
        self.page.locator("#canvas-viewport").press("Shift+ArrowRight")
        self.wait_node_layout(
            node_id,
            lambda layout: layout["x"] > after_keys["x"] + 9,
            "the shifted keyboard move",
        )
        self.wait_saved()
        self.assertAlmostEqual(
            self.node(node_id)["layout"]["x"] - after_keys["x"], 10, delta=0.5
        )

        # Duplicate, undo, redo, and delete round-trip through the server.
        self.page.locator("#canvas-viewport").press("Control+d")
        self.wait_node_count(2)
        self.page.locator("#canvas-viewport").press("Control+z")
        self.wait_node_count(1)
        self.page.locator("#canvas-viewport").press("Control+Shift+z")
        self.wait_node_count(2)
        self.wait_saved()

        # Align is a real command, not a preview.
        self.page.locator("#canvas-viewport").press("Control+a")
        self.page.locator('.canvas-align[data-align="left"]').click()
        self.wait_for(
            lambda: len({node["layout"]["x"] for node in self.server_nodes()}) == 1,
            "the aligned column",
        )

        # A resize handle drag is one gesture too.
        self.page.locator("#canvas-viewport").press("Escape")
        self.page.locator(".canvas-node").last.click()
        target = self.page.locator(".canvas-node[data-selected='true']").first
        resized_id = target.get_attribute("data-node-id")
        before_width = self.node(resized_id)["layout"]["width"]
        target.scroll_into_view_if_needed()
        scale = self.canvas_scale()
        handle = target.locator(".canvas-resize-handle")
        box = handle.bounding_box()
        assert box is not None
        self.page.mouse.move(box["x"] + 4, box["y"] + 4)
        self.page.mouse.down()
        self.page.mouse.move(
            box["x"] + 4 + 40 * scale, box["y"] + 4 + 24 * scale, steps=5
        )
        self.page.mouse.up()
        self.wait_for(
            lambda: self.node(resized_id)["layout"]["width"] > before_width + 30,
            "the resized node",
        )
        self.wait_saved()

        # Node content and token references are real properties too.
        self.page.fill("#prop-content", "新的标题")
        self.page.click("#prop-content-apply")
        self.wait_for(
            lambda: self.node(resized_id)["props"].get("text") == "新的标题",
            "the edited text",
        )
        self.page.fill("#prop-token", "color.brand")
        self.page.click("#prop-token-apply")
        self.wait_for(
            lambda: self.node(resized_id)["props"].get("tokenRef") == "color.brand",
            "the token reference",
        )
        self.wait_saved()

        # A second board is a real board, and the snapshot renders layout.
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-board option")).to_have_count(2)
        self.wait_for(
            lambda: len(self.server_document()["boards"]) == 2, "the second board"
        )
        self.wait_saved()
        self.page.click("#canvas-snapshot")
        expect(self.page.locator("#canvas-snapshot-note")).to_contain_text(
            "静态布局快照"
        )
        expect(self.page.locator("#canvas-snapshot-frame")).to_be_visible()
        frame_url = self.page.locator("#canvas-snapshot-frame").get_attribute("src")
        self.assertTrue(frame_url.startswith(self.h.preview_origin))

        # Reopening the panel reads the persisted state, not a UI guess.
        boards_before = len(self.server_document()["boards"])
        self.page.click("#canvas-close")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        row_action(self.page, "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-board option")).to_have_count(boards_before)
        self.page.locator("#canvas-undo").click()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")

    def test_placing_an_asset_creates_a_fixed_revision_instance(self) -> None:
        self.create_canvas()
        row_action(self.page, "assets").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()
        self.page.select_option("#assets-kind", "markdown")
        self.page.click("#assets-search-button")
        self.page.locator(".asset-item").first.locator(".asset-select").click()
        expect(self.page.locator("#asset-detail")).to_be_visible()
        self.page.click("#asset-into-canvas")
        self.wait_for(
            lambda: len([n for n in self.server_nodes() if n["type"] == "instance"])
            == 1,
            "the instance node",
        )
        self.wait_saved()
        expect(self.page.locator(".canvas-node-instance")).to_have_count(1)
        instances = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/instances",
            token=self.h.token,
        ).json["instances"]
        self.assertEqual(len(instances), 1)
        nodes = self.server_nodes()
        instance_node = next(node for node in nodes if node["type"] == "instance")
        self.assertEqual(
            instance_node["props"]["instanceId"], instances[0]["instanceId"]
        )
        self.assertIn("实例", self.page.locator(".canvas-node-instance").inner_text())

        # The canvas names the instance; the revision move stays WB-04's.
        (self.directory / "brand.md").write_text("# Brand v2\n", encoding="utf-8")
        assert (
            self.h.asset_action(self.project_id, self.asset["assetId"], "refresh-draft").status
            == 200
        )
        published = self.h.asset_action(self.project_id, self.asset["assetId"], "publish")
        self.assertEqual(published.status, 200, published.text)
        self.page.locator(".canvas-node-instance").click()
        expect(self.page.locator("#canvas-instance-props")).to_be_visible()
        self.page.click("#canvas-instance-upgrade")
        expect(self.page.locator("#canvas-instance-info")).to_contain_text(
            "第 2 次修订"
        )
        upgraded = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/instances",
            token=self.h.token,
        ).json["instances"]
        self.assertEqual(upgraded[0]["revisionNumber"], 2)
        # Upgrading an instance never rewrites the canvas document itself.
        self.assertEqual(len(self.server_nodes()), 2)

    def test_a_failed_flush_keeps_the_draft_and_never_claims_saved(self) -> None:
        self.create_canvas()
        node_id = self.only_node_id()
        self.page.route(
            "**/actions/canvases/**",
            lambda route: route.abort("failed"),
        )
        self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').click()
        self.page.locator("#canvas-viewport").press("ArrowRight")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-dirty-note")).to_be_visible()
        self.page.unroute("**/actions/canvases/**")
        self.page.click("#canvas-retry")
        self.wait_node_layout(
            node_id, lambda layout: layout["x"] == 49, "the retried draft"
        )
        self.wait_saved()

    def test_a_conflicting_write_is_offered_as_a_branch(self) -> None:
        self.create_canvas()
        node_id = self.only_node_id()
        original_id = self.canvas_id()
        # Another writer (window or Agent) commits first.
        other = self.canvas_action(
            "commands",
            payload={
                "commands": [
                    {
                        "kind": "node-move",
                        "boardId": self.server_document()["boards"][0]["id"],
                        "nodeIds": [node_id],
                        "dx": 200,
                        "dy": 0,
                    }
                ]
            },
            expected=0,
        )
        self.assertEqual(other.status, 200, other.text)
        self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').click()
        self.page.locator("#canvas-viewport").press("ArrowDown")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        self.page.click("#canvas-fork")
        answer_dialog(self.page, "本页草稿")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        names = self.page.locator("#canvas-select option")
        expect(names).to_have_count(2)
        branch_id = self.canvas_id()
        self.assertNotEqual(branch_id, original_id)
        # The other writer's state is intact; the draft is a separate canvas.
        original = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{original_id}",
            token=self.h.token,
        ).json["document"]
        self.assertEqual(original["boards"][0]["nodes"][0]["layout"]["x"], 248)
        branch = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{branch_id}",
            token=self.h.token,
        ).json["document"]
        branch_node = branch["boards"][0]["nodes"][0]
        self.assertEqual(branch_node["layout"]["y"], 49)
        canvases = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases",
            token=self.h.token,
        ).json["canvases"]
        self.assertEqual(len(canvases), 2)

    def test_the_201st_instance_is_refused_in_the_ui(self) -> None:
        created = self.h.action(
            self.project_id,
            "instances",
            payload={"assetId": self.asset["assetId"]},
        )
        self.assertEqual(created.status, 200, created.text)
        instance_id = created.json["result"]["instanceId"]
        nodes = [
            {
                "id": f"i{index}",
                "type": "instance",
                "children": [],
                "props": {"instanceId": instance_id, "params": {}},
                "layout": {"x": (index % 20) * 30, "y": (index // 20) * 30,
                           "width": 20, "height": 20, "z": index},
            }
            for index in range(200)
        ]
        document = {
            "name": "满画布",
            "boards": [
                {"id": "b_full", "name": "满", "width": 1200, "height": 800,
                 "nodes": nodes, "flowEdges": []}
            ],
        }
        created_canvas = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/canvases",
            method="POST",
            body={
                "operation": {
                    "operationId": "op_ui_full_canvas",
                    "payload": {"action": "canvases"},
                },
                "name": "满画布",
                "document": document,
            },
            token=self.h.token,
            origin=self.h.runtime.origin,
        )
        self.assertEqual(created_canvas.status, 200, created_canvas.text)
        new_canvas_id = created_canvas.json["result"]["canvas"]["canvasId"]
        self.reload_canvases()
        expect(self.page.locator("#canvas-select option")).to_have_count(1)
        self.page.select_option("#canvas-select", new_canvas_id)
        expect(self.page.locator(".canvas-node")).to_have_count(200)

        row_action(self.page, "assets").click()
        self.page.select_option("#assets-kind", "markdown")
        self.page.click("#assets-search-button")
        self.page.locator(".asset-item").first.locator(".asset-select").click()
        self.page.click("#asset-into-canvas")
        expect(self.page.locator("#canvas-error")).to_contain_text("limit-exceeded")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        # The whole operation was refused: the stored document still has 200.
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{new_canvas_id}",
            token=self.h.token,
        ).json
        self.assertEqual(stored["validation"]["instanceCount"], 200)
        self.assertEqual(len(stored["document"]["boards"][0]["nodes"]), 200)

    def test_a_stale_canvas_list_cannot_clear_a_newer_reload(self) -> None:
        """An older list read must not wipe the select a newer load filled.

        The panel reads the canvas list on open and again on reload. On a
        loaded CI host the first (empty) read landed after the reload had
        filled the select and before its detail arrived: the stale response
        cleared the options and nulled the state, then the detail painted 200
        nodes next to an empty select -- options 0, nodes 200, save
        "已保存（已载入服务端状态）". Reproduced by holding the old list
        response until the new list is applied and releasing it before the new
        detail, so the ordering no longer depends on machine speed.
        """
        created = self.h.action(
            self.project_id,
            "instances",
            payload={"assetId": self.asset["assetId"]},
        )
        self.assertEqual(created.status, 200, created.text)
        instance_id = created.json["result"]["instanceId"]
        nodes = [
            {
                "id": f"i{index}",
                "type": "instance",
                "children": [],
                "props": {"instanceId": instance_id, "params": {}},
                "layout": {"x": (index % 20) * 30, "y": (index // 20) * 30,
                           "width": 20, "height": 20, "z": index},
            }
            for index in range(200)
        ]
        document = {
            "name": "满画布",
            "boards": [
                {"id": "b_full", "name": "满", "width": 1200, "height": 800,
                 "nodes": nodes, "flowEdges": []}
            ],
        }
        created_canvas = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/canvases",
            method="POST",
            body={
                "operation": {
                    "operationId": "op_ui_stale_list",
                    "payload": {"action": "canvases"},
                },
                "name": "满画布",
                "document": document,
            },
            token=self.h.token,
            origin=self.h.runtime.origin,
        )
        self.assertEqual(created_canvas.status, 200, created_canvas.text)

        stale: list = []
        detail: list = []

        def hold_stale(route):
            if not stale:
                stale.append(route)
                return
            route.continue_()

        def hold_detail(route):
            if not detail:
                detail.append(route)
                return
            route.continue_()

        self.page.route("**/api/v1/projects/*/canvases", hold_stale)
        self.page.route("**/api/v1/projects/*/canvases/*", hold_detail)

        # 1. Reopening the panel starts a list read against the old (empty)
        #    state; it stays in flight.
        row_action(self.page, "canvas").click()
        deadline = time.time() + 10
        while not stale and time.time() < deadline:
            self.page.wait_for_timeout(50)
        self.assertEqual(len(stale), 1, "the panel's list read was not intercepted")

        # 2. A newer reload passes: its list fills the select, its detail is
        #    held so the stale list can land first.
        self.page.click("#canvas-reload")
        expect(self.page.locator("#canvas-select option")).to_have_count(1)
        deadline = time.time() + 10
        while not detail and time.time() < deadline:
            self.page.wait_for_timeout(50)
        self.assertEqual(len(detail), 1, "the reload's detail read was not intercepted")

        # 3. The stale empty list answers, then the new detail.
        stale[0].fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"canvases": []}),
        )
        detail[0].continue_()
        expect(self.page.locator(".canvas-node")).to_have_count(200)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")

        # The newer load owns the panel; the older response must not have
        # cleared the select it filled.
        expect(self.page.locator("#canvas-select option")).to_have_count(1)

    def test_a_drag_reconciles_the_stage_instead_of_rebuilding_it(self) -> None:
        """R15 selection/drag response: one moved node must not recreate the rest.

        Rebuilding all 200 node elements on pointerdown and again on every
        pointermove is what put the drag response over the R15 budget, and
        repainting the two 200-option flow dropdowns on the same renders carried
        the rest. Both are reconciled in place now, so an element survives the
        whole gesture; a rebuilt one loses the mark this test puts on it.
        """
        document = {
            "name": "满画布",
            "boards": [
                {
                    "id": "b_full",
                    "name": "满",
                    "width": 1600,
                    "height": 1200,
                    "background": "",
                    "nodes": [
                        {
                            "id": f"n{index + 1}",
                            "type": "text",
                            "children": [],
                            "props": {"text": f"node {index + 1}"},
                            "layout": {
                                "x": 40 + (index % 10) * 110,
                                "y": 40 + (index // 10) * 70,
                                "width": 100,
                                "height": 40,
                                "z": index,
                            },
                        }
                        for index in range(200)
                    ],
                    "flowEdges": [],
                }
            ],
        }
        created = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/canvases",
            method="POST",
            body={
                "operation": {
                    "operationId": "op_ui_drag_reconcile",
                    "payload": {"action": "canvases"},
                },
                "name": "满画布",
                "document": document,
            },
            token=self.h.token,
            origin=self.h.runtime.origin,
        )
        self.assertEqual(created.status, 200, created.text)
        self.reload_canvases()
        self.page.select_option(
            "#canvas-select", created.json["result"]["canvas"]["canvasId"]
        )
        expect(self.page.locator(".canvas-node")).to_have_count(200)
        # Both the stage and the flow endpoint lists are rebuilt by a render, so
        # both carry a mark. The endpoint options are what repainted the two
        # visible dropdowns on every pointer event.
        marked_nodes = self.mark(".canvas-node")
        marked_options = self.mark("#flow-from option")
        self.assertEqual((marked_nodes, marked_options), (200, 200))

        node_id = self.page.locator(".canvas-node").first.get_attribute("data-node-id")
        self.page.locator("#canvas-viewport").scroll_into_view_if_needed()
        box = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 30, y + 20)
        # Mid-gesture is the path that has to stay cheap.
        self.assert_survived(marked_nodes, marked_options)
        self.page.mouse.up()
        self.assert_survived(marked_nodes, marked_options)
        self.wait_saved()
        self.assert_survived(marked_nodes, marked_options)
        # The drag still lands where the pointer went, in screen pixels.
        moved = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').bounding_box()
        assert moved is not None
        delta = moved["x"] - box["x"]
        if abs(delta - 30) > 3:
            # A zero delta means the gesture never reached the node: either the
            # grab point missed it, or pointerdown re-rendered the nodes and the
            # capture bound to a replaced element. Report which, so the next
            # red is diagnosable instead of another round of guessing.
            self.fail(
                "drag did not land: "
                + json.dumps(self._drag_diagnostics(node_id, box, x, y, moved),
                             ensure_ascii=False)
            )

    def mark(self, selector: str) -> int:
        """Tag every element the selector matches, so a rebuild is detectable."""
        return self.page.evaluate(
            "(selector) => { const all = document.querySelectorAll(selector);"
            " for (const el of all) { el.__reused = true; } return all.length; }",
            selector,
        )

    def marked(self, selector: str) -> int:
        """How many elements still carry the mark this test set on them."""
        return self.page.evaluate(
            "(selector) => Array.from(document.querySelectorAll(selector))"
            ".filter((el) => el.__reused === true).length",
            selector,
        )

    def assert_survived(self, nodes: int, options: int) -> None:
        self.assertEqual(self.marked(".canvas-node"), nodes)
        self.assertEqual(self.marked("#flow-from option"), options)

    def _drag_diagnostics(self, node_id, before, x, y, after) -> dict:
        """What the page looked like when a drag failed to move the node.

        Read-only. The point is to distinguish the two ways a move gesture can
        be lost: the grab point was not over the node, or the node element was
        replaced after the press so the pointer capture went with it.
        """
        probe = self.page.evaluate(
            """([nodeId, px, py]) => {
              const hit = document.elementFromPoint(px, py);
              const node = document.querySelector(
                '.canvas-node[data-node-id="' + nodeId + '"]');
              const viewport = document.querySelector('#canvas-viewport');
              const saveState = document.querySelector('#canvas-save-state');
              return {
                hitTag: hit ? hit.tagName : null,
                hitClass: hit ? String(hit.className) : null,
                hitInsideNode: hit ? !!hit.closest('.canvas-node') : false,
                nodePresent: !!node,
                nodeMarked: node ? node.__reused === true : null,
                viewportScroll: viewport
                  ? [viewport.scrollLeft, viewport.scrollTop] : null,
                saveState: saveState ? saveState.textContent : null,
                selectedNodes: document.querySelectorAll(
                  '.canvas-node[data-selected="true"]').length,
              };
            }""",
            [node_id, x, y],
        )
        return {
            "nodeId": node_id,
            "grab": [round(x, 1), round(y, 1)],
            "before": {k: round(v, 1) for k, v in before.items()},
            "after": {k: round(v, 1) for k, v in after.items()},
            **probe,
        }


class CanvasDragDetailRaceTest(unittest.TestCase):
    """A same-canvas detail or save reply landing mid-drag must not reset it.

    reload_canvases() loads the selected canvas once, then select_option()
    asks for it a second time. When that second reply arrives after a
    pointermove has already changed the document, adopting it restores the
    server layout under the open gesture, so pointerup sees zero movement.
    The fetch wrapper holds exactly that second reply until the pointer has
    moved, then releases it before pointerup.

    The commands reply has the same shape: a save started by an earlier
    edit can land while a drag is open. The second gate holds that POST,
    releases it between pointerdown and pointerup, and asserts the drag
    still lands exactly once and later saves do not conflict.
    """

    DETAIL_GATE_JS = r"""
    (() => {
      const originalFetch = window.fetch;
      const gate = { armed: false, held: 0, released: 0, parsed: 0, release: null };
      window.__detailGate = gate;
      window.fetch = function (input, init) {
        const url = typeof input === "string" ? input : (input && input.url) || "";
        const method = (init && init.method) || (input && input.method) || "GET";
        const isDetail = method.toUpperCase() === "GET" &&
          /\/canvases\/[^/?#]+$/.test(url);
        if (gate.armed && isDetail) {
          gate.armed = false;
          gate.held += 1;
          const args = arguments;
          const receiver = this;
          return new Promise((resolve, reject) => {
            gate.release = () => {
              gate.release = null;
              gate.released += 1;
              Promise.resolve(originalFetch.apply(receiver, args)).then(
                (response) => {
                  const readJson = response.json.bind(response);
                  response.json = () => readJson().then((payload) => {
                    gate.parsed += 1;
                    return payload;
                  });
                  resolve(response);
                },
                reject
              );
            };
          });
        }
        return originalFetch.apply(this, arguments);
      };
    })();
    """

    SAVE_GATE_JS = r"""
    (() => {
      const originalFetch = window.fetch;
      const gate = { armed: false, held: 0, released: 0, parsed: 0, release: null };
      window.__saveGate = gate;
      window.fetch = function (input, init) {
        const url = typeof input === "string" ? input : (input && input.url) || "";
        const method = (init && init.method) || (input && input.method) || "GET";
        const isSave = method.toUpperCase() === "POST" &&
          /\/actions\/canvases\/[^/?#]+\/commands$/.test(url);
        if (gate.armed && isSave) {
          gate.armed = false;
          gate.held += 1;
          const args = arguments;
          const receiver = this;
          return new Promise((resolve, reject) => {
            gate.release = () => {
              gate.release = null;
              gate.released += 1;
              Promise.resolve(originalFetch.apply(receiver, args)).then(
                (response) => {
                  const readJson = response.json.bind(response);
                  response.json = () => readJson().then((payload) => {
                    gate.parsed += 1;
                    return payload;
                  });
                  resolve(response);
                },
                reject
              );
            };
          });
        }
        return originalFetch.apply(this, arguments);
      };
    })();
    """

    UNDO_GATE_JS = r"""
    (() => {
      const originalFetch = window.fetch;
      const gate = {
        armed: false, held: 0, released: 0, parsed: 0, release: null,
        starts: 0, active: 0, maxActive: 0, trace: [],
      };
      window.__undoGate = gate;
      window.fetch = function (input, init) {
        const url = typeof input === "string" ? input : (input && input.url) || "";
        const method = (init && init.method) || (input && input.method) || "GET";
        const isUndo = method.toUpperCase() === "POST" &&
          /\/actions\/canvases\/[^/?#]+\/undo$/.test(url);
        if (isUndo) {
          gate.starts += 1;
          gate.active += 1;
          if (gate.active > gate.maxActive) gate.maxActive = gate.active;
          const target = window.__undoGateTraceNode
            ? document.querySelector(
                '.canvas-node[data-node-id="' + window.__undoGateTraceNode + '"]'
              )
            : null;
          gate.trace.push({
            order: gate.starts,
            left: target ? target.style.left : null,
          });
        }
        const track = (promise) => {
          if (!isUndo) return promise;
          return promise.then(
            (response) => {
              gate.active -= 1;
              return response;
            },
            (error) => {
              gate.active -= 1;
              throw error;
            }
          );
        };
        if (gate.armed && isUndo) {
          gate.armed = false;
          gate.held += 1;
          const args = arguments;
          const receiver = this;
          return new Promise((resolve, reject) => {
            gate.release = () => {
              gate.release = null;
              gate.released += 1;
              Promise.resolve(originalFetch.apply(receiver, args)).then(
                (response) => {
                  const readJson = response.json.bind(response);
                  response.json = () => readJson().then((payload) => {
                    gate.parsed += 1;
                    return payload;
                  });
                  gate.active -= 1;
                  resolve(response);
                },
                (error) => {
                  gate.active -= 1;
                  reject(error);
                }
              );
            };
          });
        }
        return track(originalFetch.apply(this, arguments));
      };
    })();
    """

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.page.add_init_script(self.DETAIL_GATE_JS)
        directory = self.h.make_directory("canvas-drag-race")
        (directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        imported = self.h.import_assets(self.project_id, ["brand.md"])
        published = self.h.asset_action(
            self.project_id, imported.json["result"]["asset"]["assetId"], "publish"
        )
        assert published.status == 200, published.text
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        row_action(self.page, "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()

    def _reload_canvases(self, timeout: float = 60.0) -> None:
        expect(self.page.locator("#canvas-scope")).not_to_be_empty()
        self.page.click("#canvas-reload")
        error = self.page.locator("#canvas-error")
        deadline = time.time() + timeout
        while time.time() < deadline:
            if error.is_visible():
                raise AssertionError(f"canvas reload failed: {error.inner_text()}")
            if self.page.locator("#canvas-select option").count() > 0:
                return
            self.page.wait_for_timeout(120)
        raise AssertionError(
            f"canvas reload produced neither a list nor an error in {timeout} s"
        )

    def _server_document(self, canvas_id: str) -> dict:
        response = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{canvas_id}",
            token=self.h.token,
        )
        assert response.status == 200, response.text
        return response.json["document"]

    def _server_layout(self, canvas_id: str, node_id: str) -> dict:
        for board in self._server_document(canvas_id)["boards"]:
            for node in board["nodes"]:
                if node["id"] == node_id:
                    return node["layout"]
        raise AssertionError(f"node {node_id} is absent from the server document")

    def _wait_server_layout(self, canvas_id, node_id, predicate, label, timeout=30.0):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = self._server_layout(canvas_id, node_id)
            if predicate(last):
                return last
            self.page.wait_for_timeout(120)
        self.fail(
            f"timed out waiting for {label}: "
            + json.dumps(last, ensure_ascii=False)
        )

    def _canvas_scale(self) -> float:
        return self.page.evaluate(
            """() => {
              const value = getComputedStyle(
                document.getElementById('canvas-stage')).transform;
              return !value || value === 'none' ? 1 : new DOMMatrix(value).a;
            }"""
        )

    def _create_save_race_canvas(self) -> tuple[str, str]:
        document = {
            "name": "保存竞态画布",
            "boards": [
                {
                    "id": "b_save_race",
                    "name": "竞态",
                    "width": 1200,
                    "height": 800,
                    "background": "",
                    "nodes": [
                        {
                            "id": "n_save_race",
                            "type": "text",
                            "children": [],
                            "props": {"text": "拖动我"},
                            "layout": {
                                "x": 120,
                                "y": 140,
                                "width": 140,
                                "height": 60,
                                "z": 0,
                            },
                        },
                        {
                            "id": "n_save_race_peer",
                            "type": "text",
                            "children": [],
                            "props": {"text": "邻居"},
                            "layout": {
                                "x": 520,
                                "y": 140,
                                "width": 140,
                                "height": 60,
                                "z": 1,
                            },
                        },
                    ],
                    "flowEdges": [],
                }
            ],
        }
        created = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/canvases",
            method="POST",
            body={
                "operation": {
                    "operationId": "op_ui_save_response_race",
                    "payload": {"action": "canvases"},
                },
                "name": "保存竞态画布",
                "document": document,
            },
            token=self.h.token,
            origin=self.h.runtime.origin,
        )
        self.assertEqual(created.status, 200, created.text)
        canvas_id = created.json["result"]["canvas"]["canvasId"]
        self._reload_canvases()
        expect(self.page.locator(".canvas-node")).to_have_count(2)
        return canvas_id, "n_save_race"

    def _expect_saved(self) -> None:
        self.page.wait_for_function(
            "() => (document.querySelector('#canvas-save-state')?.textContent || '')"
            " === '已保存（服务已确认）'",
            timeout=15_000,
        )
        self.assertNotIn("冲突", self.page.locator("#canvas-error").inner_text())

    def test_a_detail_landing_mid_drag_does_not_reset_the_move(self) -> None:
        document = {
            "name": "满画布",
            "boards": [
                {
                    "id": "b_full",
                    "name": "满",
                    "width": 1600,
                    "height": 1200,
                    "background": "",
                    "nodes": [
                        {
                            "id": f"n{index + 1}",
                            "type": "text",
                            "children": [],
                            "props": {"text": f"node {index + 1}"},
                            "layout": {
                                "x": 40 + (index % 10) * 110,
                                "y": 40 + (index // 10) * 70,
                                "width": 100,
                                "height": 40,
                                "z": index,
                            },
                        }
                        for index in range(200)
                    ],
                    "flowEdges": [],
                }
            ],
        }
        created = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/canvases",
            method="POST",
            body={
                "operation": {
                    "operationId": "op_ui_drag_detail_race",
                    "payload": {"action": "canvases"},
                },
                "name": "满画布",
                "document": document,
            },
            token=self.h.token,
            origin=self.h.runtime.origin,
        )
        self.assertEqual(created.status, 200, created.text)
        canvas_id = created.json["result"]["canvas"]["canvasId"]
        self._reload_canvases()
        # The list reply's own loadCanvas painted the board; the select_option
        # below issues the duplicate same-canvas detail read.
        expect(self.page.locator(".canvas-node")).to_have_count(200)
        self.page.evaluate("() => { window.__detailGate.armed = true; }")
        self.page.select_option("#canvas-select", canvas_id)
        self.page.wait_for_function("() => window.__detailGate.held >= 1", timeout=10_000)
        marked = self.page.evaluate(
            "() => { const all = document.querySelectorAll('.canvas-node');"
            " for (const el of all) { el.__reused = true; } return all.length; }"
        )
        self.assertEqual(marked, 200)
        node_id = self.page.locator(".canvas-node").first.get_attribute("data-node-id")
        self.page.locator("#canvas-viewport").scroll_into_view_if_needed()
        box = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 30, y + 20)
        # The held detail lands now, between pointermove and pointerup, while
        # the document already carries the dragged layout.
        self.page.evaluate("() => window.__detailGate.release()")
        self.page.wait_for_function(
            "() => window.__detailGate.parsed >= 1", timeout=10_000
        )
        self.page.mouse.up()
        # Let the debounced save settle first: the local mirror applies the
        # gesture's delta once on pointerup and the saved reply reconciles it.
        self.page.wait_for_function(
            "() => { const text = document.querySelector('#canvas-save-state')?.textContent || '';"
            " return text !== '' && !text.includes('有未保存编辑') && !text.includes('保存中'); }",
            timeout=15_000,
        )
        moved = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').bounding_box()
        assert moved is not None
        selected = self.page.evaluate(
            "() => document.querySelectorAll('.canvas-node[data-selected=\"true\"]').length"
        )
        save_state = self.page.locator("#canvas-save-state").inner_text()
        delta = moved["x"] - box["x"]
        if abs(delta - 30) > 3 or selected != 1:
            self.fail(
                "drag did not land after the detail reply: "
                + json.dumps(
                    {
                        "delta_x": round(delta, 1),
                        "selected": selected,
                        "saveState": save_state,
                        "gate": self.page.evaluate(
                            "() => ({held: window.__detailGate.held,"
                            " released: window.__detailGate.released,"
                            " parsed: window.__detailGate.parsed})"
                        ),
                    },
                    ensure_ascii=False,
                )
            )
        expect(self.page.locator("#canvas-save-state")).to_have_text("已保存（服务已确认）")
        survived = self.page.evaluate(
            "() => Array.from(document.querySelectorAll('.canvas-node'))"
            ".filter((el) => el.__reused === true).length"
        )
        self.assertEqual(survived, 200)

    def test_a_save_reply_landing_mid_drag_does_not_reset_the_move(self) -> None:
        self.page.evaluate(self.SAVE_GATE_JS)
        canvas_id, node_id = self._create_save_race_canvas()
        start = self._server_layout(canvas_id, node_id)
        scale = self._canvas_scale()
        node = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]')
        node.scroll_into_view_if_needed()
        node.click()
        # An earlier edit starts a save; its reply is held across the drag.
        self.page.evaluate("() => { window.__saveGate.armed = true; }")
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self.page.wait_for_function(
            "() => window.__saveGate.held >= 1", timeout=10_000
        )
        box = node.bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 30, y + 20)
        # The held reply lands now, between pointerdown and pointerup, while
        # the document already carries the dragged layout.
        self.page.evaluate("() => window.__saveGate.release()")
        self.page.wait_for_function(
            "() => window.__saveGate.parsed >= 1", timeout=10_000
        )
        self.page.mouse.up()
        expected_x = start["x"] + 1 + 30 / scale
        expected_y = start["y"] + 20 / scale
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - expected_x) < 0.6
            and abs(layout["y"] - expected_y) < 0.6,
            "the drag landing exactly once after the save reply",
        )
        self._expect_saved()
        moved = node.bounding_box()
        assert moved is not None
        self.assertAlmostEqual(moved["x"] - box["x"], 30, delta=3)
        self.assertAlmostEqual(moved["y"] - box["y"], 20, delta=3)

        # The adopted counter is fresh: the next drag saves instead of 409ing.
        box = node.bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x - 15, y)
        self.page.mouse.up()
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (expected_x - 15 / scale)) < 0.6,
            "the follow-up drag",
        )
        self._expect_saved()

    def test_a_save_reply_landing_during_a_zero_move_gesture_still_adopts(self) -> None:
        self.page.evaluate(self.SAVE_GATE_JS)
        canvas_id, node_id = self._create_save_race_canvas()
        start = self._server_layout(canvas_id, node_id)
        node = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]')
        node.scroll_into_view_if_needed()
        node.click()
        self.page.evaluate("() => { window.__saveGate.armed = true; }")
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self.page.wait_for_function(
            "() => window.__saveGate.held >= 1", timeout=10_000
        )
        box = node.bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.evaluate("() => window.__saveGate.release()")
        self.page.wait_for_function(
            "() => window.__saveGate.parsed >= 1", timeout=10_000
        )
        # No movement: the gesture queues no command, and the held reply must
        # still be adopted once the pointer is released.
        self.page.mouse.up()
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 1)) < 0.2
            and abs(layout["y"] - start["y"]) < 0.2,
            "the confirmed keyboard move",
        )
        self._expect_saved()
        # The adopted counter allows the next edit to save normally.
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 2)) < 0.2,
            "the follow-up keyboard move",
        )
        self._expect_saved()

    def test_an_undo_reply_landing_mid_drag_does_not_reset_the_move(self) -> None:
        self.page.evaluate(self.UNDO_GATE_JS)
        canvas_id, node_id = self._create_save_race_canvas()
        start = self._server_layout(canvas_id, node_id)
        scale = self._canvas_scale()
        node = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]')
        node.scroll_into_view_if_needed()
        node.click()
        # An earlier keyboard move is saved so there is a step to undo.
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 1)) < 0.2,
            "the keyboard move before undo",
        )
        self._expect_saved()
        # The undo request is sent first; its reply is held across the drag.
        self.page.evaluate("() => { window.__undoGate.armed = true; }")
        self.page.locator("#canvas-undo").click()
        self.page.wait_for_function(
            "() => window.__undoGate.held >= 1", timeout=10_000
        )
        box = node.bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 30, y + 20)
        # The held undo reply lands now, before pointerup, while the document
        # already carries the dragged layout.
        self.page.evaluate("() => window.__undoGate.release()")
        self.page.wait_for_function(
            "() => window.__undoGate.parsed >= 1", timeout=10_000
        )
        self.page.mouse.up()
        expected_x = start["x"] + 30 / scale
        expected_y = start["y"] + 20 / scale
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - expected_x) < 0.6
            and abs(layout["y"] - expected_y) < 0.6,
            "the undo and the drag each applied once after the undo reply",
        )
        self._expect_saved()
        moved = node.bounding_box()
        assert moved is not None
        self.assertAlmostEqual(moved["x"] - box["x"], 30, delta=3)
        self.assertAlmostEqual(moved["y"] - box["y"], 20, delta=3)

        # The adopted counter and history are fresh: a later undo reverts the
        # drag and a follow-up move saves instead of conflicting.
        self.page.locator("#canvas-undo").click()
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - start["x"]) < 0.6
            and abs(layout["y"] - start["y"]) < 0.6,
            "undo after the drag",
        )
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 1)) < 0.6
            and abs(layout["y"] - start["y"]) < 0.6,
            "the follow-up move after undo",
        )
        self._expect_saved()

    def test_reentrant_undo_clicks_serialize_behind_an_inflight_undo(self) -> None:
        self.page.evaluate(self.UNDO_GATE_JS)
        canvas_id, node_id = self._create_save_race_canvas()
        start = self._server_layout(canvas_id, node_id)
        self.page.evaluate(
            "(nodeId) => { window.__undoGateTraceNode = nodeId; }", node_id
        )
        node = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]')
        node.scroll_into_view_if_needed()
        node.click()
        for step in range(1, 4):
            self.page.locator("#canvas-viewport").press("ArrowRight")
            self._wait_server_layout(
                canvas_id,
                node_id,
                lambda layout, step=step: abs(
                    layout["x"] - (start["x"] + step)
                ) < 0.2,
                f"the keyboard move {step} before undo",
            )
            self._expect_saved()

        self.page.evaluate("() => { window.__undoGate.armed = true; }")
        # First undo starts from the keyboard, so the button is not marked
        # busy and remains clickable while the reply is held.
        self.page.locator("#canvas-viewport").press("Control+z")
        self.page.wait_for_function(
            "() => window.__undoGate.held >= 1", timeout=10_000
        )
        # While the first undo reply is held, a second button click and a
        # Ctrl+Z both arrive: neither may issue a concurrent undo request.
        self.page.click("#canvas-undo")
        self.page.locator("#canvas-viewport").press("Control+z")
        self.page.wait_for_timeout(300)
        while_held = self.page.evaluate(
            """() => ({
              starts: window.__undoGate.starts,
              maxActive: window.__undoGate.maxActive,
              held: window.__undoGate.held,
              trace: window.__undoGate.trace,
            })"""
        )
        self.assertEqual(while_held["starts"], 1, while_held)
        self.assertEqual(while_held["maxActive"], 1, while_held)

        self.page.evaluate("() => window.__undoGate.release()")
        self.page.wait_for_function(
            "() => window.__undoGate.parsed >= 1", timeout=10_000
        )
        self.page.wait_for_function(
            """([nodeId, x]) => {
              const el = document.querySelector(
                '.canvas-node[data-node-id="' + nodeId + '"]'
              );
              return el && Math.abs(parseFloat(el.style.left) - x) < 0.2 &&
                (document.querySelector('#canvas-save-state')?.textContent || '')
                  === '已保存（服务已确认）';
            }""",
            arg=[node_id, start["x"]],
            timeout=15_000,
        )
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - start["x"]) < 0.2
            and abs(layout["y"] - start["y"]) < 0.2,
            "all three serialized undos",
        )
        self._expect_saved()
        final = self.page.evaluate(
            """() => ({
              starts: window.__undoGate.starts,
              maxActive: window.__undoGate.maxActive,
              trace: window.__undoGate.trace,
            })"""
        )
        self.assertEqual(final["starts"], 3, final)
        self.assertEqual(final["maxActive"], 1, final)
        # Each follow-up request started only after the previous reply was
        # adopted: the local node already shows the adopted earlier undo.
        lefts = [
            float(entry["left"].removesuffix("px"))
            for entry in final["trace"]
        ]
        self.assertEqual(
            lefts,
            [start["x"] + 3, start["x"] + 2, start["x"] + 1],
        )
        self.assertNotIn("冲突", self.page.locator("#canvas-error").inner_text())

    def test_an_undo_button_clicked_during_a_drag_waits_and_lands(self) -> None:
        self.page.evaluate(self.UNDO_GATE_JS)
        canvas_id, node_id = self._create_save_race_canvas()
        start = self._server_layout(canvas_id, node_id)
        scale = self._canvas_scale()
        node = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]')
        node.scroll_into_view_if_needed()
        node.click()
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 1)) < 0.2,
            "the keyboard move before undo",
        )
        self._expect_saved()

        self.page.evaluate("() => { window.__undoGate.armed = true; }")
        box = node.bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 30, y + 20)
        # The undo button is pressed while the pointer still holds the drag.
        self.page.locator("#canvas-undo").dispatch_event("click")
        self.page.wait_for_function(
            "() => window.__undoGate.held >= 1", timeout=10_000
        )
        self.page.evaluate("() => window.__undoGate.release()")
        self.page.wait_for_function(
            "() => window.__undoGate.parsed >= 1", timeout=10_000
        )
        self.page.mouse.up()

        expected_x = start["x"] + 30 / scale
        expected_y = start["y"] + 20 / scale
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - expected_x) < 0.6
            and abs(layout["y"] - expected_y) < 0.6,
            "the undo and the drag each applied once after the button undo",
        )
        self._expect_saved()
        moved = node.bounding_box()
        assert moved is not None
        self.assertAlmostEqual(moved["x"] - box["x"], 30, delta=3)
        self.assertAlmostEqual(moved["y"] - box["y"], 20, delta=3)

        # The adopted counter and history are fresh: a follow-up undo and move
        # save instead of conflicting.
        self.page.click("#canvas-undo")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - start["x"]) < 0.6
            and abs(layout["y"] - start["y"]) < 0.6,
            "undo after the drag",
        )
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 1)) < 0.6
            and abs(layout["y"] - start["y"]) < 0.6,
            "the follow-up move after undo",
        )
        self._expect_saved()
        self.assertNotIn("冲突", self.page.locator("#canvas-error").inner_text())

    def test_a_resize_handle_without_a_selected_node_releases_gesture_waiters(
        self,
    ) -> None:
        self.page.evaluate(self.UNDO_GATE_JS)
        canvas_id, node_id = self._create_save_race_canvas()
        start = self._server_layout(canvas_id, node_id)
        node = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]')
        node.scroll_into_view_if_needed()
        node.click()
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 1)) < 0.2,
            "the keyboard move before the gesture",
        )
        self._expect_saved()

        self.page.evaluate("() => { window.__undoGate.armed = true; }")
        box = node.bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 30, y + 20)
        self.page.locator("#canvas-undo").dispatch_event("click")
        self.page.wait_for_function(
            "() => window.__undoGate.held >= 1", timeout=10_000
        )
        self.page.evaluate("() => window.__undoGate.release()")
        self.page.wait_for_function(
            "() => window.__undoGate.parsed >= 1", timeout=10_000
        )
        # The undo reply waits for the open drag; the dragged layout stays local.
        self.page.wait_for_timeout(150)
        dragged_left = float(
            node.evaluate("(el) => el.style.left").removesuffix("px")
        )
        self.assertGreater(dragged_left, start["x"] + 1)

        # A resize handle whose node is not in the board selects nothing and
        # must not leave the pending undo waiter hanging.
        self.page.evaluate(
            """() => {
              const viewport = document.getElementById('canvas-viewport');
              const ghost = document.createElement('div');
              ghost.className = 'canvas-node';
              ghost.dataset.nodeId = '__ghost__';
              const handle = document.createElement('span');
              handle.className = 'canvas-resize-handle';
              ghost.appendChild(handle);
              viewport.appendChild(ghost);
              const init = { button: 0, bubbles: true, cancelable: true,
                pointerId: 99, clientX: 5, clientY: 5 };
              handle.dispatchEvent(new PointerEvent('pointerdown', init));
              viewport.dispatchEvent(new PointerEvent('pointerup', init));
              ghost.remove();
            }"""
        )
        self.page.wait_for_function(
            """([nodeId, x]) => {
              const el = document.querySelector(
                '.canvas-node[data-node-id="' + nodeId + '"]'
              );
              return el && Math.abs(parseFloat(el.style.left) - x) < 0.2 &&
                (document.querySelector('#canvas-save-state')?.textContent || '')
                  === '已保存（服务已确认）';
            }""",
            arg=[node_id, start["x"]],
            timeout=15_000,
        )
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - start["x"]) < 0.2
            and abs(layout["y"] - start["y"]) < 0.2,
            "the undo reply adopted after the waiter was released",
        )
        self.page.mouse.up()
        self._expect_saved()

        # The page is not stuck: a fresh edit still saves normally.
        node.click()
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self._wait_server_layout(
            canvas_id,
            node_id,
            lambda layout: abs(layout["x"] - (start["x"] + 1)) < 0.2
            and abs(layout["y"] - start["y"]) < 0.2,
            "the edit after the released waiter",
        )
        self._expect_saved()

    def test_session_failure_cancels_an_open_drag_without_queueing_it(
        self,
    ) -> None:
        canvas_id, node_id = self._create_save_race_canvas()
        start = self._server_layout(canvas_id, node_id)
        node = self.page.locator(f'.canvas-node[data-node-id="{node_id}"]')
        node.scroll_into_view_if_needed()
        node.click()
        box = node.bounding_box()
        assert box is not None
        x = box["x"] + box["width"] / 3
        y = box["y"] + box["height"] / 3
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.move(x + 30, y + 20)
        dragged_left = float(
            node.evaluate("(el) => el.style.left").removesuffix("px")
        )
        self.assertGreater(dragged_left, start["x"])

        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            ),
        )
        self.page.evaluate(
            "() => document.querySelector('#refresh-button').click()"
        )
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.page.mouse.up()
        self.page.wait_for_timeout(700)
        # The half-drag was cancelled with the panel: no command reached the
        # server and no retained draft warns on leave.
        after = self._server_layout(canvas_id, node_id)
        self.assertAlmostEqual(after["x"], start["x"], delta=0.05)
        self.assertAlmostEqual(after["y"], start["y"], delta=0.05)
        blocked = self.page.evaluate(
            """() => {
              const event = new Event('beforeunload', { cancelable: true });
              window.dispatchEvent(event);
              return event.defaultPrevented;
            }"""
        )
        self.assertFalse(blocked)


class OrchestrationJourneyTest(unittest.TestCase):
    """WB-08 in the browser: flows, schemes, snapshots, context consent."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("orchestration-ui")
        (self.directory / "notes.md").write_text("notes\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        row_action(self.page, "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        self.page.fill("#canvas-name", "编排方案")
        self.page.click("#canvas-create")
        expect(self.page.locator(".canvas-node")).to_have_count(1)

    def canvas_id(self) -> str:
        return self.page.evaluate(
            "() => document.querySelector('#canvas-select').value"
        )

    def server_document(self) -> dict:
        response = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{self.canvas_id()}",
            token=self.h.token,
        )
        assert response.status == 200, response.text
        return response.json["document"]

    def wait_for(self, check, label: str, timeout: float = 25.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = check()
            except (AssertionError, StopIteration):
                value = None
            if value:
                return value
            self.page.wait_for_timeout(120)
        raise AssertionError(f"timed out waiting for {label}")

    def select_node(self, node_id: str) -> None:
        """Select a specific node by clicking a corner the duplicate cannot cover."""
        self.page.locator(f'.canvas-node[data-node-id="{node_id}"]').click(
            position={"x": 4, "y": 4}
        )

    def add_second_node(self) -> None:
        """A second node makes flow endpoints and multi-select meaningful."""
        self.page.locator("#canvas-viewport").press("Control+a")
        self.page.locator("#canvas-viewport").press("Control+d")
        self.wait_for(
            lambda: len(self.server_document()["boards"][0]["nodes"]) == 2,
            "the duplicated node",
        )

    def test_flows_scheme_snapshots_and_context_consent(self) -> None:
        self.add_second_node()
        board = self.server_document()["boards"][0]
        node_ids = [node["id"] for node in board["nodes"]]

        # Flow edges: a loop between two nodes is a normal user flow.
        self.page.select_option("#flow-from", node_ids[0])
        self.page.select_option("#flow-to", node_ids[1])
        self.page.click("#flow-add")
        self.wait_for(
            lambda: len(self.server_document()["boards"][0]["flowEdges"]) == 1,
            "the first flow edge",
        )
        self.page.select_option("#flow-from", node_ids[1])
        self.page.select_option("#flow-to", node_ids[0])
        self.page.select_option("#flow-kind", "back")
        self.page.fill("#flow-label", "返回")
        self.page.click("#flow-add")
        self.wait_for(
            lambda: len(self.server_document()["boards"][0]["flowEdges"]) == 2,
            "the looping flow edge",
        )
        expect(self.page.locator("#flow-list li")).to_have_count(2)
        # Navigation is not lineage: adding flow edges created no asset and
        # wrote no derived-from relation (canvas nodes are not assets).
        self.assertEqual(self.h.runtime.store.project_assets(self.project_id), [])

        # Scheme constraints describe the scheme.
        self.page.fill("#scheme-width", "1440")
        self.page.fill("#scheme-height", "900")
        self.page.fill("#scheme-device", "desktop")
        self.page.fill("#scheme-rules", "使用 8pt 间距\n主色仅用于主操作")
        self.page.fill("#scheme-regions", node_ids[1])
        self.page.fill("#scheme-acceptance", "首屏一次点击到达详情")
        self.page.click("#scheme-save")
        self.wait_for(
            lambda: (self.server_document()["boards"][0]["scheme"] or {}).get(
                "viewport", {}
            ).get("width")
            == 1440,
            "the saved scheme",
        )
        expect(self.page.locator("#scheme-note")).to_contain_text("已声明方案约束")

        # A derived scheme is a separate board with recorded lineage.
        self.page.click("#scheme-derive")
        answer_dialog(self.page, "方案 B")
        self.wait_for(
            lambda: len(self.server_document()["boards"]) == 2,
            "the derived board",
        )
        derived = self.server_document()["boards"][1]
        self.assertEqual(derived["scheme"]["derivedFrom"]["boardId"], board["id"])
        expect(self.page.locator("#canvas-board option")).to_have_count(2)
        expect(self.page.locator("#scheme-note")).to_contain_text("派生自画板")
        # The panel switched to the derived board: later steps select from it.
        node_ids = [node["id"] for node in derived["nodes"]]

        # Fixed snapshot, then a later edit must not move it.
        self.page.click("#snapshot-create")
        snapshot = self.wait_for(
            lambda: self.h.runtime.store.canvas_scheme_snapshots(self.canvas_id()) or None,
            "the frozen snapshot",
        )[0]
        frozen_hash = snapshot["content_hash"]
        self.select_node(node_ids[0])
        self.page.locator("#canvas-viewport").press("ArrowRight")
        self.wait_for(
            lambda: self.h.runtime.store.canvas(
                self.canvas_id()
            )["counter"]
            > snapshot["counter"],
            "the canvas edit",
        )
        again = self.h.runtime.store.scheme_snapshot(snapshot["snapshot_id"])
        self.assertEqual(again["content_hash"], frozen_hash)

        # Compare two snapshots side by side without crowning a winner.
        self.page.click("#canvas-board-add")
        self.wait_for(
            lambda: len(self.server_document()["boards"]) == 3, "the third board"
        )
        self.page.click("#snapshot-create")
        self.wait_for(
            lambda: len(self.h.runtime.store.canvas_scheme_snapshots(self.canvas_id())) == 2,
            "the second snapshot",
        )
        options = self.page.locator("#compare-left option")
        expect(options).to_have_count(2)
        self.page.click("#compare-run")
        expect(self.page.locator("#compare-grid")).to_be_visible()
        note = self.page.locator("#compare-note")
        expect(note).to_contain_text("不选择赢家")
        left_src = self.page.locator("#compare-left-frame").get_attribute("src")
        right_src = self.page.locator("#compare-right-frame").get_attribute("src")
        self.assertTrue(left_src.startswith(self.h.preview_origin))
        self.assertTrue(right_src.startswith(self.h.preview_origin))

        # Context: only the selected node and the named file are included.
        # Switch back to the derived board (adding a board selected the new one).
        self.page.select_option("#canvas-board", derived["id"])
        expect(self.page.locator(".canvas-node")).to_have_count(2)
        self.select_node(node_ids[1])
        self.page.fill("#context-files", "notes.md")
        self.page.click("#context-build")
        expect(self.page.locator("#context-content")).to_contain_text("合计")
        expect(self.page.locator("#context-content")).to_contain_text("notes.md")
        expect(self.page.locator("#context-exclusions")).to_contain_text("credentials")
        expect(self.page.locator("#context-exclusions")).to_contain_text("run-and-evidence-logs")
        expect(self.page.locator("#context-state")).to_contain_text("草稿")
        first_digest = self.page.evaluate(
            "() => document.querySelector('#context-state').textContent"
        )
        self.page.click("#context-confirm")
        expect(self.page.locator("#context-state")).to_contain_text("已确认")
        expect(self.page.locator("#context-stale")).to_be_hidden()

        # Changing the selection invalidates the confirmation.
        self.page.locator("#canvas-viewport").press("Control+a")
        self.page.click("#context-build")
        expect(self.page.locator("#context-stale")).to_be_visible()
        expect(self.page.locator("#context-state")).to_contain_text("草稿")
        self.assertNotEqual(
            first_digest,
            self.page.evaluate(
                "() => document.querySelector('#context-state').textContent"
            ),
        )
        selections = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/canvases/{self.canvas_id()}/contexts",
            token=self.h.token,
        ).json["selections"]
        self.assertEqual(len(selections), 1)
        stale = selections[0]
        self.assertTrue(stale["staleConfirmation"])
        refused = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/canvases/"
            f"{self.canvas_id()}/confirm",
            method="POST",
            body={
                "operation": {
                    "operationId": "op_ui_stale_confirm",
                    "payload": {"action": "confirm"},
                },
                "selectionId": stale["selectionId"],
                "digest": stale["confirmed"]["digest"],
            },
            token=self.h.token,
            origin=self.h.runtime.origin,
        )
        self.assertEqual(refused.status, 409)
        # The fresh digest still confirms.
        self.page.click("#context-confirm")
        expect(self.page.locator("#context-state")).to_contain_text("已确认")
        expect(self.page.locator("#context-stale")).to_be_hidden()


class WorkRequestJourneyTest(unittest.TestCase):
    """WB-10 in the browser: consent, real agent traffic, cancel honesty."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("work-ui")
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    # -- helpers ---------------------------------------------------------

    def canvas_id(self) -> str:
        return self.page.evaluate(
            "() => document.querySelector('#canvas-select').value"
        )

    def request_id(self) -> str:
        return self.page.evaluate(
            """() => {
              const button = document.querySelector('#work-list button');
              return button ? button.dataset.requestId : '';
            }"""
        )

    def wait_for(self, check, label: str, timeout: float = 25.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = check()
            except (AssertionError, StopIteration):
                value = None
            if value:
                return value
            self.page.wait_for_timeout(120)
        raise AssertionError(f"timed out waiting for {label}")

    def confirmed_context(self) -> str:
        """Build and confirm a context through the canvas panel."""
        row_action(self.page, "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        self.page.fill("#canvas-name", "任务画布")
        self.page.click("#canvas-create")
        expect(self.page.locator(".canvas-node")).to_have_count(1)
        self.page.locator(".canvas-node").first.click()
        self.page.click("#context-build")
        expect(self.page.locator("#context-state")).to_contain_text("草稿")
        self.page.click("#context-confirm")
        expect(self.page.locator("#context-state")).to_contain_text("已确认")
        return self.page.evaluate(
            "() => document.querySelector('#context-state').textContent"
        )

    def agent_call(self, verb: str, request_id: str, payload: dict):
        record = json.loads(
            (
                self.h.runtime.data_dir.session_dir / f"claim-{request_id}.json"
            ).read_text(encoding="utf-8")
        )
        detail = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/requests/{request_id}",
            token=self.h.token,
        )
        return http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/actions/requests/{request_id}/{verb}",
            method="POST",
            body={
                "operation": {
                    "operationId": f"op_ui_agent_{verb}_{request_id[:8]}",
                    "payload": {"action": verb},
                    # T-127: every work write compares the request's counter.
                    "expectedCounter": int(detail.json["request"]["counter"]),
                },
                **payload,
            },
            capability=record["token"],
        )

    # -- journeys --------------------------------------------------------

    def test_consent_handoff_and_real_agent_events(self) -> None:
        self.confirmed_context()
        row_action(self.page, "work").click()
        expect(self.page.locator("#work-panel")).to_be_visible()
        expect(self.page.locator("#work-context-note")).to_contain_text("已确认")

        self.page.fill("#work-title", "首页静态改版")
        self.page.fill("#work-goal", "改写首页标题并保持既有布局")
        self.page.fill("#work-reuse", "首页布局")
        self.page.fill("#work-new", "标题文案")
        # The result below reports a dependency change; the request must grant
        # add-dependency or the agent's submit is refused (work.py gate).
        self.page.check('input.work-action[value="add-dependency"]')
        self.page.click("#work-create")
        expect(self.page.locator("#work-detail-state")).to_contain_text("等待确认发送范围")
        # Nothing is sent and no credential exists before consent.
        expect(self.page.locator("#work-detail-capability")).to_have_text("尚未生成")
        expect(self.page.locator("#work-attempt")).to_contain_text("不推测进度")
        request_id = self.request_id()
        self.assertTrue(request_id)

        self.page.click("#work-consent")
        expect(self.page.locator("#work-detail-state")).to_contain_text("等待智能体接手")
        handoff = self.page.locator("#work-handoff")
        expect(handoff).to_contain_text("/design-playbook:run-handoff")
        expect(handoff).to_contain_text(request_id)
        # The credential never appears on screen or in a response.
        token = json.loads(
            (
                self.h.runtime.data_dir.session_dir / f"claim-{request_id}.json"
            ).read_text(encoding="utf-8")
        )["token"]
        self.assertNotIn(token, self.page.content())
        # No fake progress while nobody has claimed the task.
        expect(self.page.locator("#work-attempt")).to_contain_text("不推测进度")

        claimed = self.agent_call("claim", request_id, {})
        self.assertEqual(claimed.status, 200, claimed.text)
        lease = claimed.json["result"]["lease"]
        self.page.click("#work-reload")
        expect(self.page.locator("#work-detail-state")).to_contain_text("执行中")
        expect(self.page.locator("#work-attempt")).to_contain_text(
            f"attempt #{lease['sequence']}"
        )

        beat = self.agent_call(
            "heartbeat",
            request_id,
            {
                "attemptId": lease["attemptId"],
                "leaseId": lease["leaseId"],
                "sequence": lease["sequence"],
                "progress": {"phase": "editing", "files": 1},
            },
        )
        self.assertEqual(beat.status, 200, beat.text)
        self.page.click("#work-reload")
        expect(self.page.locator("#work-attempt")).to_contain_text("editing")

        submitted = self.agent_call(
            "result",
            request_id,
            {
                "attemptId": lease["attemptId"],
                "leaseId": lease["leaseId"],
                "sequence": lease["sequence"],
                "result": {
                    "summary": "改写标题",
                    "targetStack": "static-html",
                    "changes": [
                        {"path": "index.html", "operation": "create",
                         "content": "<h1>新标题</h1>\n"}
                    ],
                    "dependencies": [{"name": "none", "path": "package.json"}],
                    "entrypoints": {"preview": "index.html", "build": None, "test": None},
                    "artifacts": [{"path": "index.html", "hash": "sha256:" + "b" * 64}],
                    "runReceipt": {"command": "python -m http.server", "exitCode": 0},
                },
            },
        )
        self.assertEqual(submitted.status, 200, submitted.text)
        self.page.click("#work-reload")
        expect(self.page.locator("#work-detail-state")).to_contain_text("已收到结果提案")
        expect(self.page.locator("#work-detail-state")).to_contain_text("未验证")
        expect(self.page.locator("#work-result-list")).to_contain_text("index.html")
        expect(self.page.locator("#work-result-list")).to_contain_text("退出码 0")
        expect(self.page.locator("#work-attempts")).to_contain_text("result-submitted")
        # The result is a proposal: approving it is not this panel's action.
        expect(self.page.locator("#work-result-list")).to_contain_text("需维护者批准")
        self.assertNotIn("已验证", self.page.locator("#work-detail-state").inner_text())

    def test_cancel_is_not_a_fake_stop_and_a_late_result_is_refused(self) -> None:
        self.confirmed_context()
        row_action(self.page, "work").click()
        self.page.fill("#work-title", "取消演示")
        self.page.fill("#work-goal", "演示取消语义")
        self.page.click("#work-create")
        expect(self.page.locator("#work-detail-state")).to_contain_text("等待确认发送范围")
        self.page.click("#work-consent")
        expect(self.page.locator("#work-detail-state")).to_contain_text("等待智能体接手")
        request_id = self.request_id()
        claimed = self.agent_call("claim", request_id, {})
        self.assertEqual(claimed.status, 200, claimed.text)
        lease = claimed.json["result"]["lease"]

        self.page.click("#work-cancel")
        expect(self.page.locator("#work-detail-state")).to_contain_text("已请求取消")
        # The UI does not claim the Agent stopped.
        self.assertNotIn(
            "已取消（宿主确认）",
            self.page.locator("#work-detail-state").inner_text(),
        )
        late = self.agent_call(
            "result",
            request_id,
            {
                "attemptId": lease["attemptId"],
                "leaseId": lease["leaseId"],
                "sequence": lease["sequence"],
                "result": {"summary": "太晚了", "targetStack": "static-html",
                           "changes": []},
            },
        )
        self.assertEqual(late.status, 409, late.text)

        self.page.click("#work-confirm-cancel")
        expect(self.page.locator("#work-detail-state")).to_contain_text("已取消（宿主确认）")
        # The retired credential and its record are gone.
        self.assertFalse(
            (
                self.h.runtime.data_dir.session_dir / f"claim-{request_id}.json"
            ).exists()
        )
        expect(self.page.locator("#work-detail-capability")).not_to_have_text("尚未生成")


class OwnerBackflowJourneyTest(unittest.TestCase):
    """WB-11 in the browser: owner facts shown, confirmed, backflowed."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("owner-ui")
        self.publish_projection(
            "run-1",
            {
                "version": "owner-projection/v1",
                "runId": "run-1",
                "owner": "run-console",
                "runner": "design-playbook run-console",
                "generatedAt": "2026-09-26T12:00:00Z",
                "criteria": [
                    {"criterionId": "c-1", "role": "owner-verified", "verdict": "fail",
                     "sourceHash": "sha256:" + "1" * 64,
                     "evidenceHashes": ["sha256:" + "a" * 64]},
                ],
                "evidence": [
                    {"evidenceId": "e-1", "kind": "screenshot",
                     "hash": "sha256:" + "a" * 64, "criterionId": "c-1"},
                ],
                "findings": [
                    {"findingId": "f-1", "severity": "blocker",
                     "summary": "主操作不可键盘到达",
                     "sourceHash": "sha256:" + "2" * 64,
                     "pointBack": {"kind": "source", "path": "index.html",
                                   "repairOwner": "craft-guard"}},
                ],
            },
        )
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def publish_projection(self, run_id: str, document: dict) -> None:
        path = self.directory / ".design-playbook" / "runs" / run_id
        path.mkdir(parents=True, exist_ok=True)
        (path / "projection.json").write_text(
            json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def test_facts_shown_confirmed_and_backflowed_without_a_second_verdict(self) -> None:
        expect(self.page.locator("#project-rows tr")).to_have_count(1)
        row_action(self.page, "owner").click()
        expect(self.page.locator("#owner-panel")).to_be_visible()
        expect(self.page.locator("#owner-run-note")).to_contain_text("run-console")
        expect(self.page.locator("#owner-run-note")).to_contain_text("不重新裁决")
        # The owner's own verdicts are shown, not re-decided.
        expect(self.page.locator("#owner-criteria")).to_contain_text("c-1 · fail")
        expect(self.page.locator("#owner-evidence")).to_contain_text("screenshot")
        expect(self.page.locator("#owner-findings")).to_contain_text("craft-guard")

        # Confirming binds the object hash; the record shows it.
        self.page.locator("#owner-criteria button").first.click()
        answer_dialog(self.page, "人工核对后确认")
        expect(self.page.locator("#owner-confirmations")).to_contain_text("owner-verified")
        expect(self.page.locator("#owner-criteria")).to_contain_text("已确认")
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/confirmations",
            token=self.h.token,
        ).json["confirmations"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["role"], "owner-verified")
        self.assertEqual(stored[0]["objectId"], "c-1")

        # A finding backflows into a draft candidate; the run is untouched.
        self.page.locator("#owner-findings button").first.click()
        answer_dialog(self.page, "键盘可达候选")
        self.page.wait_for_timeout(400)
        components = [
            row
            for row in self.h.runtime.store.project_assets(self.project_id)
            if row["kind"] == "component"
        ]
        self.assertEqual(len(components), 1)
        detail = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/runs/run-1",
            token=self.h.token,
        ).json
        # The run's own facts did not change because a candidate was made.
        self.assertEqual(detail["criteria"][0]["verdict"], "fail")
        self.assertEqual(detail["findings"][0]["summary"], "主操作不可键盘到达")

    def test_a_changed_object_shows_stale_and_the_old_confirmation_lapses(self) -> None:
        expect(self.page.locator("#project-rows tr")).to_have_count(1)
        row_action(self.page, "owner").click()
        expect(self.page.locator("#owner-panel")).to_be_visible()
        self.page.locator("#owner-criteria button").first.click()
        answer_dialog(self.page, "")
        expect(self.page.locator("#owner-criteria")).to_contain_text("已确认")

        # The owner re-runs and the criterion changes.
        self.publish_projection(
            "run-1",
            {
                "version": "owner-projection/v1",
                "runId": "run-1",
                "owner": "run-console",
                "criteria": [
                    {"criterionId": "c-1", "role": "owner-verified", "verdict": "pass",
                     "sourceHash": "sha256:" + "9" * 64},
                ],
                "evidence": [],
                "findings": [],
            },
        )
        self.page.click("#owner-reload")
        # The verdict is now the owner's new one, and the old confirmation no
        # longer applies to the changed object.
        expect(self.page.locator("#owner-criteria")).to_contain_text("c-1 · pass")
        criteria_text = self.page.locator("#owner-criteria").inner_text()
        self.assertNotIn("已确认", criteria_text)
        freshness = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.project_id}/runs/run-1/freshness"
            f"?objectType=criterion&objectId=c-1&sourceHash=sha256:{'1' * 64}",
            token=self.h.token,
        ).json
        self.assertEqual(freshness["state"], "stale")


class LifecycleJourneyTest(unittest.TestCase):
    """WB-12 in the browser: archive, recycle bin, reference-safe delete."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("lifecycle-ui")
        (self.directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        self.asset = self.h.import_assets(self.project_id, ["brand.md"]).json["result"]["asset"]
        published = self.h.asset_action(self.project_id, self.asset["assetId"], "publish")
        assert published.status == 200, published.text
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        row_action(self.page, "life").click()
        expect(self.page.locator("#life-panel")).to_be_visible()

    def wait_for(self, check, label, timeout=25.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = check()
            except (AssertionError, StopIteration):
                value = None
            if value:
                return value
            self.page.wait_for_timeout(120)
        raise AssertionError(f"timed out waiting for {label}")

    def select_asset(self) -> None:
        self.page.locator("#life-list button").first.click()
        expect(self.page.locator("#life-detail")).to_be_visible()

    def test_the_archive_overview_names_pages_and_schemes_together(self) -> None:
        """R13: one browse across the project, its pages, and its runs."""
        page = self.h.action(
            self.project_id,
            "pages",
            payload={
                "action": "pages",
                "name": "Landing",
                "layout": {
                    "name": "Landing",
                    "nodes": [
                        {"id": "root", "type": "stack", "children": [], "props": {}}
                    ],
                },
            },
        )
        self.assertEqual(page.status, 200, page.text)
        self.page.click("#life-overview-load")
        note = self.page.locator("#life-overview-note")
        expect(note).to_contain_text("项目：Design")
        expect(note).to_contain_text("页面 1")
        expect(self.page.locator("#life-overview-list")).to_contain_text(
            "[页面] Landing"
        )

    def test_round3_lifecycle_actions_match_state(self) -> None:
        for lifecycle, action, visible in (
            ("published", None, {"archive", "trash", "references", "delete"}),
            ("archived", "archive", {"unarchive", "trash", "references", "delete"}),
            ("trashed", "trash", {"restore", "references", "delete"}),
            ("published", "restore", {"archive", "trash", "references", "delete"}),
        ):
            if action:
                self.page.click("#life-" + action)
                self.wait_for(lambda: self.h.runtime.store.asset(self.asset["assetId"])
                              ["lifecycle"] == lifecycle, lifecycle)
            self.select_asset()
            for verb in ("archive", "unarchive", "trash", "restore", "references", "delete"):
                button = self.page.locator("#life-" + verb)
                if verb in visible:
                    expect(button).to_be_visible()
                    expect(button).to_be_enabled()
                else:
                    expect(button).to_be_hidden()
                    expect(button).to_be_disabled()

    def test_archive_trash_restore_and_reference_safe_delete(self) -> None:
        # Archive then unarchive: discovery state only.
        self.select_asset()
        self.page.click("#life-archive")
        expect(self.page.locator("#life-project-note")).to_contain_text("归档 1")
        self.assertEqual(
            self.h.runtime.store.asset(self.asset["assetId"])["lifecycle"], "archived"
        )
        # The published revision is still readable while archived.
        self.assertIsNotNone(self.h.runtime.store.latest_revision(self.asset["assetId"]))
        self.select_asset()
        self.page.click("#life-unarchive")
        self.wait_for(
            lambda: self.h.runtime.store.asset(self.asset["assetId"])["lifecycle"]
            == "published",
            "unarchived",
        )

        # Trash then restore keeps the id.
        self.select_asset()
        self.page.click("#life-trash")
        self.wait_for(
            lambda: self.h.runtime.store.asset(self.asset["assetId"])["lifecycle"]
            == "trashed",
            "trashed",
        )
        self.page.select_option("#life-filter", "trashed")
        self.select_asset()
        self.page.click("#life-restore")
        self.wait_for(
            lambda: self.h.runtime.store.asset(self.asset["assetId"])["lifecycle"]
            == "published",
            "restored",
        )

        # A reference blocks deletion; the report is shown.
        instance = self.h.action(
            self.project_id, "instances", payload={"assetId": self.asset["assetId"]}
        )
        self.assertEqual(instance.status, 200, instance.text)
        self.page.select_option("#life-filter", "all")
        self.select_asset()
        self.page.click("#life-references")
        expect(self.page.locator("#life-refs-note")).to_contain_text("可删除：否")
        # Attempting delete does not remove it while referenced.
        self.page.click("#life-delete")
        self.page.wait_for_timeout(400)
        self.assertIsNotNone(self.h.runtime.store.asset(self.asset["assetId"]))

        # Detach, then permanent delete succeeds through the in-surface
        # confirmation: revealing it deletes nothing by itself, and only
        # the explicit second step removes the record.
        self.h.runtime.store.delete_instance(instance.json["result"]["instanceId"])
        self.select_asset()
        self.page.click("#life-delete")
        confirm = self.page.locator("#life-delete-confirm")
        expect(confirm).to_be_visible()
        # The impact report the maintainer just loaded is carried in.
        expect(self.page.locator("#life-delete-confirm-body")).to_contain_text(
            self.asset["name"]
        )
        self.assertIsNotNone(
            self.h.runtime.store.asset(self.asset["assetId"]),
            "revealing the confirmation must not delete anything",
        )
        # Escape cancels, and the asset survives.
        self.page.locator("#life-panel").press("Escape")
        expect(confirm).to_be_hidden()
        self.assertIsNotNone(self.h.runtime.store.asset(self.asset["assetId"]))
        self.page.click("#life-delete")
        self.page.click("#life-delete-confirm-button")
        self.wait_for(
            lambda: self.h.runtime.store.asset(self.asset["assetId"]) is None,
            "deleted",
        )
        self.assertTrue((self.directory / "brand.md").exists())


class BackupSettingsJourneyTest(unittest.TestCase):
    """WB-13 in the browser: create, verify, and restore a backup."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("backup-ui")
        (self.directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Design")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        asset = self.h.import_assets(self.project_id, ["brand.md"]).json["result"]["asset"]
        assert self.h.asset_action(self.project_id, asset["assetId"], "publish").status == 200
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def test_create_verify_and_restore_from_the_settings_panel(self) -> None:
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-panel")).to_be_visible()
        # R14: the startup check's result is visible to the maintainer, not
        # only to an API client.
        expect(self.page.locator("#settings-diagnostics")).to_contain_text(
            "内容完整性"
        )
        dest = str(self.h.base / "ui-backup.dpwb.zip")
        self.page.fill("#backup-dest", dest)
        self.page.click("#backup-create")
        expect(self.page.locator("#backup-note")).to_contain_text("已创建备份")
        expect(self.page.locator("#backup-note")).to_contain_text("含凭证：否")
        self.assertTrue(Path(dest).is_file())

        # Verify auto-filled the path; run it.
        self.page.click("#backup-verify")
        expect(self.page.locator("#backup-verify-note")).to_contain_text("校验通过")

        # Restore to a new empty directory; the original stays active.
        restore_dir = str(self.h.base / "ui-restored")
        self.page.fill("#restore-target", restore_dir)
        self.page.click("#restore-run")
        expect(self.page.locator("#restore-note")).to_contain_text("已恢复到")
        expect(self.page.locator("#restore-note")).to_contain_text("需重新授权：是")
        self.assertTrue((Path(restore_dir) / "workbench.db").is_file())
        # The active data directory is untouched.
        self.assertTrue(self.h.runtime.data_dir.database_path.is_file())


class ProposalJourneyTest(unittest.TestCase):
    """WB-09 in the browser: review a diff, authorize, revert, recover."""

    def setUp(self) -> None:
        # The page needs the pristine bootstrap, so the harness must not
        # consume it; maintainer-side API calls go through session.token.
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.token = self.h.runtime.session.token
        self.page = _BROWSER.new_page()
        self.addCleanup(self.page.close)
        self.origin = self.h.runtime.origin
        self.directory = self.h.make_directory("proposal-ui")
        self.file = self.directory / "index.html"
        self.file.write_bytes(b"<h1>hello</h1>\n")
        registered = self.h.register(self.directory, name="Proposals")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        granted = self.h.grant(
            self.project_id, ["read", "write"], expected_counter=0
        )
        assert granted.status == 200, granted.text
        self.counter = granted.json["counter"]
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def _propose(self, content: str, path: str = "index.html") -> dict:
        import hashlib

        changes = [
            {
                "path": path,
                "operation": "update" if path == "index.html" else "create",
                "content": content,
            }
        ]
        if path == "index.html":
            changes[0]["baseHash"] = (
                "sha256:" + hashlib.sha256(self.file.read_bytes()).hexdigest()
            )
        response = self.h.create_proposal(self.project_id, changes)
        assert response.status == 200, response.text
        return response.json["result"]

    def _open_panel(self) -> None:
        row_action(self.page, "proposals").click()
        expect(self.page.locator("#proposals-panel")).to_be_visible()

    def test_review_diff_apply_and_revert(self) -> None:
        self._propose("<h1>from proposal</h1>\n")
        self._open_panel()
        item = self.page.locator(".proposal-item").first
        expect(item).to_be_visible()
        expect(item.locator(".proposal-state")).to_have_text("等待授权")

        # The diff is on demand, and it shows both sides of the change.
        item.locator(".diff-button").click()
        diff = item.locator(".proposal-diff")
        expect(diff).to_be_visible()
        self.assertIn("-<h1>hello</h1>", diff.inner_text())
        self.assertIn("+<h1>from proposal</h1>", diff.inner_text())

        # Nothing is written until the maintainer authorizes the digest.
        self.assertEqual(self.file.read_bytes(), b"<h1>hello</h1>\n")
        item.locator(".apply-button").click()
        answer_dialog(self.page)
        expect(self.page.locator(".proposal-item").first.locator(".proposal-state")).to_have_text(
            "已应用"
        )
        self.assertEqual(self.file.read_bytes(), b"<h1>from proposal</h1>\n")

        # Reverting produces a new proposal, listed first, that still needs
        # the maintainer's authorization.
        self.page.locator(".proposal-item").first.locator(".revert-button").click()
        expect(self.page.locator(".proposal-item")).to_have_count(2)
        newest = self.page.locator(".proposal-item").nth(0)
        expect(newest.locator(".proposal-state")).to_have_text("等待授权")
        self.assertEqual(self.file.read_bytes(), b"<h1>from proposal</h1>\n")
        newest.locator(".apply-button").click()
        answer_dialog(self.page)
        expect(newest.locator(".proposal-state")).to_have_text("已应用")
        self.assertEqual(self.file.read_bytes(), b"<h1>hello</h1>\n")
        # The original proposal is still visible as applied history.
        expect(
            self.page.locator(".proposal-item").nth(1).locator(".proposal-state")
        ).to_have_text("已应用")

    def test_reject_has_no_confirm_dialog_and_waits_five_seconds_for_undo(self) -> None:
        self._propose("<h1>never applied</h1>\n")
        self._open_panel()
        item = self.page.locator(".proposal-item").first
        item.locator(".reject-button").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        undo = self.page.locator("#proposals-undo")
        expect(undo).to_be_visible()
        expect(undo.locator("button")).to_have_text("撤销")
        expect(item.locator(".proposal-state")).to_have_text("等待授权")
        undo.locator("button").click()
        expect(undo).to_be_hidden()
        self.page.wait_for_timeout(5600)
        expect(item.locator(".proposal-state")).to_have_text("等待授权")

    def test_reject_leaves_the_source_untouched(self) -> None:
        self._propose("<h1>never applied</h1>\n")
        self._open_panel()
        item = self.page.locator(".proposal-item").first
        item.locator(".reject-button").click()
        expect(item.locator(".proposal-state")).to_have_text("已拒绝", timeout=9000)
        expect(self.page.locator("#proposals-undo")).to_be_hidden()
        self.assertEqual(self.file.read_bytes(), b"<h1>hello</h1>\n")
        expect(item.locator(".apply-button")).to_be_hidden()

    def test_recovery_required_is_shown_and_rollback_restores(self) -> None:
        from unittest import mock

        from design_playbook_workbench import proposals as module

        proposal = self._propose("<h1>partial</h1>\n")
        with mock.patch.object(
            module, "_atomic_replace", side_effect=OSError("injected")
        ):
            failed = self.h.proposal_action(
                self.project_id,
                proposal["proposalId"],
                "apply",
                digest=proposal["digest"],
            )
        self.assertEqual(failed.status, 503, failed.text)
        self.assertEqual(failed.error_code, "recovery-required")

        self._open_panel()
        item = self.page.locator(".proposal-item").first
        expect(item.locator(".proposal-state")).to_have_text("需要恢复")
        expect(item.locator(".proposal-recovery")).to_be_visible()
        expect(item.locator(".apply-button")).to_be_hidden()

        item.locator(".recover-rollback-button").click()
        answer_dialog(self.page)
        expect(item.locator(".proposal-state")).to_have_text("已回滚")
        self.assertEqual(self.file.read_bytes(), b"<h1>hello</h1>\n")

    def test_apply_button_is_absent_when_the_project_only_has_read_scope(self) -> None:
        # Without the write scope the API refuses the proposal outright, so
        # the panel reports the real reason instead of offering a dead button.
        self.h.grant(self.project_id, ["read"], expected_counter=self.counter)
        self._open_panel()
        expect(self.page.locator("#proposals-empty")).to_be_visible()
        response = self.h.create_proposal(
            self.project_id,
            [{"path": "new.txt", "operation": "create", "content": "x"}],
        )
        self.assertEqual(response.status, 401)
        self.assertEqual(response.error_code, "unauthorized")


class UiReviewRegressionTest(unittest.TestCase):
    """Regressions for the UI/UX review findings, locked in the browser suite.

    Each test names the finding it holds: an accessible name for every control,
    icon-position actions that still announce themselves, a localized session
    clock, the authored font on native selects, and an actionable empty state.
    """

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("review-ui")
        (self.directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Review")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        assert (
            self.h.grant(self.project_id, ["read", "write"], expected_counter=0).status
            == 200
        )
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def test_controls_meet_the_hit_area_floor(self) -> None:
        """U-09 (E-09): every visible control keeps the registry hit-area floor."""
        import importlib.util
        import sys
        pkg = Path(__file__).resolve().parents[2] / "design-playbook"
        sys.path.insert(0, str(pkg / "scripts"))
        spec = importlib.util.spec_from_file_location(
            "dpb_hit_area", pkg / "tests" / "preview" / "test_hit_area.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        SMALL_TARGETS, hit_floor = mod.SMALL_TARGETS, mod.hit_floor

        small = self.page.evaluate(SMALL_TARGETS, ["body", hit_floor()])
        self.assertEqual(small, [])

    def test_round3_mobile_project_labels_and_no_overflow(self) -> None:
        self.page.set_viewport_size({"width": 320, "height": 800})
        # Resizing re-renders the table, so the row is briefly absent. Wait
        # for it back before measuring, or a loaded CI host reads the empty
        # frame and sees zero cells.
        expect(self.page.locator("#project-rows tr").first).to_be_visible()
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 320)
        headers = self.page.locator(".project-table th").all_text_contents()
        cells = self.page.locator("#project-rows tr").first.locator("td")
        self.assertEqual(cells.count(), len(headers))
        for cell, label in zip(cells.all(), headers):
            expect(cell).to_have_attribute("data-label", label)
            self.assertIn(label, cell.evaluate("el => getComputedStyle(el, '::before').content"))

    def test_round3_panel_siblings_close_and_nested_focus_returns(self) -> None:
        row_action(self.page, "assets").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()
        self.page.locator("#create-component").click()
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#assets-panel")).to_be_hidden()
        self.page.locator("#document-close").click()
        expect(self.page.locator("#assets-panel")).to_be_visible()
        expect(self.page.locator("#create-component")).to_be_focused()
        self.page.locator("#assets-close").click()
        expect(self.page.locator(".more-button").first).to_be_focused()
        row_action(self.page, "assets").click()
        row_action(self.page, "life").click()
        expect(self.page.locator("#assets-panel")).to_be_hidden()
        expect(self.page.locator("#life-panel")).to_be_visible()
        self.page.locator("#life-close").click()
        expect(self.page.locator(".more-button").first).to_be_focused()
        expect(self.page.locator("#assets-panel")).to_be_hidden()

    def test_the_skip_link_moves_focus_past_the_header(self) -> None:
        """R15: a skip link that leaves focus where it was is decoration."""
        self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        self.page.keyboard.press("Tab")
        expect(self.page.locator(".skip-link")).to_be_focused()
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(200)
        focused = self.page.evaluate(
            "() => { const a = document.activeElement;"
            " return a ? (a.id || a.tagName.toLowerCase()) : null; }")
        self.assertEqual(focused, "main",
                         "the skip link must move focus to the main region")

    def test_tab_order_follows_the_reading_order(self) -> None:
        """R15: the first flow a maintainer meets comes first, in its own order."""
        # The row's controls only enter the tab order once the list has
        # rendered; tabbing before that walks the shell alone.
        expect(self.page.locator("#project-rows tr")).to_have_count(1)
        self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        seen: list[str] = []
        for _ in range(8):
            self.page.keyboard.press("Tab")
            seen.append(self.page.evaluate(
                "() => { const a = document.activeElement;"
                " return a ? (a.id || a.className || a.tagName.toLowerCase()) : ''; }"))
        for expected, actual in (
            ("project-path", seen[2]), ("probe-button", seen[3]),
            ("refresh-button", seen[4]), ("open-button", seen[5]),
        ):
            self.assertEqual(actual, expected,
                             f"tab order drifted: {seen}")
        self.assertTrue(seen[6].startswith("more-button"), seen)

    PANELS = (
        ("assets", "#assets-panel", "#assets-close", None),
        ("proposals", "#proposals-panel", "#proposals-close", None),
        ("work", "#work-panel", "#work-close", None),
        ("owner", "#owner-panel", "#owner-close", None),
        ("life", "#life-panel", "#life-close", None),
        # Settings has its own toolbar entry, not a row-menu action, so focus
        # returns there instead of to the row's menu button.
        ("settings", "#settings-panel", "#settings-close", "#settings-open"),
    )

    def _closes_from_the_keyboard(self, opener, panel, close, return_to) -> None:
        """Opening runs its own load, then moves focus to the heading."""
        if return_to is None:
            row_action(self.page, opener).click()
        else:
            self.page.click(return_to)
        expect(self.page.locator(panel)).to_be_visible()
        # Each opener focuses either the panel heading or the panel itself, and
        # some keep loading afterwards. Wait until focus has actually landed
        # inside this panel and stayed there, instead of assuming which node
        # receives it.
        self.page.wait_for_function(
            "(sel) => { const p = document.querySelector(sel);"
            " const a = document.activeElement;"
            " return !!p && !!a && p.contains(a); }",
            arg=panel,
            timeout=20000,
        )
        self.page.wait_for_timeout(150)
        self.page.locator(close).focus()
        expect(self.page.locator(close)).to_be_focused()
        self.page.keyboard.press("Escape")
        expect(self.page.locator(panel)).to_be_hidden()
        expect(self.page.locator(return_to or ".more-button").first).to_be_focused()

    def test_each_panel_closes_from_the_keyboard(self) -> None:
        """R15: Escape closes a panel without reaching for the mouse.

        One panel per test instance: opening a panel rewires the trigger stack,
        so reusing one page across all six would carry that state forward and
        hide which panel actually failed.
        """
        for opener, panel, close, return_to in self.PANELS:
            with self.subTest(panel=panel):
                self._closes_from_the_keyboard(opener, panel, close, return_to)

    def test_the_flow_edge_note_has_an_accessible_name(self) -> None:
        # F1: every control in the flow row announces what it is; the note was
        # the only one relying on a placeholder, which is not a name.
        row_action(self.page, "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        # exact=True: the canvas viewport's own aria-label mentions these
        # words, so a substring lookup would match it too.
        expect(
            self.page.get_by_label("流程边说明（可选）", exact=True)
        ).to_have_count(1)
        for label in ("当前画板", "流程边类型"):
            with self.subTest(label=label):
                expect(self.page.get_by_label(label, exact=True)).to_have_count(1)

    def test_icon_position_actions_keep_an_accessible_name(self) -> None:
        # F5: undo/redo/zoom use glyphs, so their name must come from aria-label
        # rather than the glyph itself.
        row_action(self.page, "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        for button_id, label in (
            ("#canvas-undo", "撤销"),
            ("#canvas-redo", "重做"),
            ("#canvas-zoom-in", "放大"),
            ("#canvas-zoom-out", "缩小"),
        ):
            with self.subTest(button_id=button_id):
                button = self.page.locator(button_id)
                self.assertEqual(button.get_attribute("aria-label"), label)
                self.assertNotEqual(button.get_attribute("title"), None)
                expect(self.page.get_by_label(label, exact=True)).to_have_count(1)

    def test_session_state_shows_a_local_clock_and_keeps_the_raw_stamp(self) -> None:
        # F4: a Chinese console must not show a bare ISO stamp as its label, but
        # the exact server time stays available for audit.
        state = self.page.locator("#session-state")
        expect(state).to_contain_text("会话有效 · 至")
        text = state.inner_text()
        self.assertNotRegex(text, r"\d{4}-\d{2}-\d{2}T")
        title = state.get_attribute("title") or ""
        self.assertRegex(title, r"\d{4}-\d{2}-\d{2}T")

    def test_native_selects_use_the_authored_font(self) -> None:
        # F7: selects were the only controls on the UA default (13.3333px/Arial).
        measured = self.page.evaluate(
            "() => { const s = document.querySelector('select');"
            " const cs = getComputedStyle(s);"
            " return {size: cs.fontSize, family: cs.fontFamily}; }"
        )
        self.assertNotIn("13.3333", measured["size"])
        self.assertNotIn("Arial", measured["family"])
        self.assertIn("system-ui", measured["family"])

    def test_a_filtered_empty_lifecycle_list_offers_the_next_action(self) -> None:
        # F2 (downgraded): the empty branch existed but lacked the next action
        # every sibling collection surface provides.
        row_action(self.page, "life").click()
        expect(self.page.locator("#life-panel")).to_be_visible()
        self.page.select_option("#life-filter", "trashed")
        empty = self.page.locator("#life-list li").first
        expect(empty).to_contain_text("没有资产")
        expect(empty).to_contain_text("全部")


class IndependentReviewRegressionTest(unittest.TestCase):
    """Regressions for the independent (agy) review findings C-01, H-01, H-02."""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.directories = []
        for name in ("alpha", "beta"):
            directory = self.h.make_directory(name)
            (directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
            registered = self.h.register(directory, name=name)
            assert registered.status == 200, registered.text
            project_id = registered.json["result"]["projectId"]
            self.h.grant(project_id, ["read", "write"], expected_counter=0)
            self.directories.append(directory)
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")

    def test_only_the_current_project_shows_the_current_badge(self) -> None:
        # C-01: an author `display` rule outranked `[hidden]`, so every row
        # rendered the badge and the state was unreadable.
        expect(self.page.locator("#project-rows tr")).to_have_count(2)
        # Nothing is current until the maintainer picks one: zero visible.
        # Before the [hidden] fix every row rendered the badge instead.
        self.assertEqual(
            self.page.evaluate(
                "() => Array.from(document.querySelectorAll('#project-rows .current-flag'))"
                ".filter((el) => el.offsetParent !== null).length"
            ),
            0,
        )
        # 设为当前 really opens the project now: `open` is a setting write whose
        # guard counter is 0, not the project's own counter. The chosen row's
        # badge must appear and no other row may claim to be current.
        self.page.locator("#project-rows tr").last.locator(
            ".open-button"
        ).click()
        expect(
            self.page.locator("#project-rows tr").last.locator(".current-flag")
        ).to_be_visible()
        # The chosen row no longer offers "设为当前"; the other row still does.
        expect(
            self.page.locator("#project-rows tr").last.locator(".open-button")
        ).to_be_hidden()
        expect(
            self.page.locator("#project-rows tr").first.locator(".open-button")
        ).to_be_visible()
        per_row = self.page.evaluate(
            "() => Array.from(document.querySelectorAll('#project-rows tr')).map("
            "(row) => Array.from(row.querySelectorAll('.current-flag'))"
            ".filter((el) => el.offsetParent !== null).length)"
        )
        self.assertEqual(per_row, [0, 1], "only the chosen row may be current")

    def test_row_more_menu_opens_and_closes_from_the_keyboard(self) -> None:
        # U-13 / E-15: at most two visible buttons per row, rest in a menu.
        row = self.page.locator("#project-rows tr").first
        visible = row.evaluate(
            "r => Array.from(r.querySelectorAll('button'))"
            ".filter((b) => b.offsetParent !== null).length"
        )
        self.assertLessEqual(visible, 2)
        more = row.locator(".more-button")
        expect(more).to_have_attribute("aria-haspopup", "menu")
        expect(more).to_have_attribute("aria-expanded", "false")
        more.focus()
        self.page.keyboard.press("ArrowDown")
        expect(more).to_have_attribute("aria-expanded", "true")
        expect(row.locator('[role="menuitem"]:visible').first).to_be_focused()
        self.page.keyboard.press("Escape")
        expect(more).to_have_attribute("aria-expanded", "false")
        expect(more).to_be_focused()
        expect(row.locator(".row-menu")).to_be_hidden()

    def test_clicking_outside_a_row_menu_closes_it(self) -> None:
        # One delegated document listener replaced the per-row (and per
        # rebuild) listener; outside clicks still dismiss the menu and reset
        # the trigger's state.
        row = self.page.locator("#project-rows tr").first
        row.locator(".more-button").click()
        expect(row.locator(".row-menu")).to_be_visible()
        self.page.click("#add-heading")
        expect(row.locator(".row-menu")).to_be_hidden()
        expect(row.locator(".more-button")).to_have_attribute(
            "aria-expanded", "false"
        )

    def test_each_project_row_offers_a_single_primary_action(self) -> None:
        # H-01: the row had two filled primaries (设为当前 plus 画布).
        # `danger` is its own role, not a competing primary, so only the
        # filled-accent (neither secondary nor danger) buttons count.
        expect(self.page.locator("#project-rows tr")).to_have_count(2)
        primaries = self.page.evaluate(
            "() => { const row = document.querySelector('#project-rows tr');"
            " return Array.from(row.querySelectorAll('button'))"
            ".filter((b) => !b.classList.contains('secondary')"
            " && !b.classList.contains('danger'))"
            ".map((b) => (b.textContent || '').trim()); }"
        )
        self.assertEqual(primaries, ["设为当前"], primaries)

    def test_opening_a_panel_moves_focus_in_and_closing_hands_it_back(self) -> None:
        # H-02: five panels never received focus, and no close returned it.
        self.page.locator("#project-rows tr .more-button").first.click()
        self.page.locator("#project-rows tr .canvas-button").first.press("Enter")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        focused = self.page.evaluate(
            "() => document.activeElement ? document.activeElement.id : null"
        )
        self.assertEqual(focused, "canvas-heading", "focus must enter the panel")

        self.page.locator("#canvas-close").click()
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        returned = self.page.evaluate(
            "() => { const a = document.activeElement;"
            " return a ? (a.className || a.tagName) : null; }"
        )
        self.assertIn("more-button", returned, "focus must return to the opener")

    def test_settings_panel_also_receives_focus(self) -> None:
        # H-02 covered settings too; it has no heading reference, so the panel
        # itself is the labelled focus target.
        trigger = self.page.locator("#settings-open")
        trigger.focus()
        trigger.press("Enter")
        expect(self.page.locator("#settings-panel")).to_be_visible()
        self.assertEqual(
            self.page.evaluate(
                "() => document.activeElement ? document.activeElement.id : null"
            ),
            "settings-panel",
        )
        self.page.locator("#settings-close").click()
        expect(self.page.locator("#settings-panel")).to_be_hidden()
        self.assertEqual(
            self.page.evaluate(
                "() => document.activeElement ? document.activeElement.id : null"
            ),
            "settings-open",
        )


_OCCLUSION_JS = """(sels) => sels.map((sel) => {
  const el = document.querySelector(sel);
  if (!el) return {sel, present: false};
  const r = el.getBoundingClientRect();
  const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {sel, present: true,
          inViewport: r.top >= 0 && r.left >= 0
            && r.bottom <= innerHeight + 1 && r.right <= innerWidth + 1,
          occludedBy: top && !el.contains(top) && top !== el
            ? (top.id || top.className || top.tagName) : null};
})"""

# A focus indicator is any computed change on focus: an outline, a box
# shadow, or a border/background shift. Asserting a literal outline would
# fail the elements this shell styles with a shadow instead.
_FOCUS_INDICATOR_JS = """() => {
  const sel = 'button, input, select, textarea, a[href], [role=button],'
    + ' [tabindex]:not([tabindex="-1"])';
  const snap = (el) => { const cs = getComputedStyle(el);
    return [cs.outlineStyle, cs.outlineWidth, cs.outlineColor, cs.boxShadow,
            cs.borderColor, cs.backgroundColor, cs.textDecorationLine].join('|'); };
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const before = snap(el);
    const previous = document.activeElement;
    el.focus();
    const after = snap(el);
    const focusable = document.activeElement === el;
    if (previous && previous.focus) previous.focus();
    out.push({id: el.id || el.tagName.toLowerCase(), focusable,
              indicatorChanged: before !== after});
  }
  return out;
}"""


class DesktopViewportAndZoomJourneyTest(unittest.TestCase):
    """R15: both desktop viewports and 200% zoom keep the main flow usable.

    The acceptance asks for 1366x768 and 1920x1080 with no key control
    occluded, and for the main flow to stay completable at 200% zoom. The
    review measured this by hand; these are the same criteria, committed so
    a regression fails the matrix instead of a screenshot.
    """

    VIEWS = (
        ("1920x1080", 1920, 1080, 1),
        ("1366x768", 1366, 768, 1),
        ("zoom200", 683, 384, 2),
    )

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1920, "height": 1080})
        self.addCleanup(self.page.close)
        self.directory = self.h.make_directory("viewport-target")
        (self.directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(self.directory, name="Viewport")
        assert registered.status == 200, registered.text
        self.project_id = registered.json["result"]["projectId"]
        granted = self.h.grant(self.project_id, ["read", "write"], expected_counter=0)
        assert granted.status == 200, granted.text
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        self.cdp = self.page.context.new_cdp_session(self.page)

    def _view(self, width: int, height: int, scale: int) -> None:
        self.cdp.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": scale,
             "mobile": False},
        )
        self.page.wait_for_timeout(200)

    def test_neither_desktop_viewport_overflows(self) -> None:
        for label, width, height, scale in self.VIEWS:
            self._view(width, height, scale)
            overflow = self.page.evaluate(
                "() => document.documentElement.scrollWidth"
                " > document.documentElement.clientWidth + 1"
            )
            self.assertFalse(overflow, f"{label} overflows horizontally")

    def test_key_controls_stay_reachable_at_every_view(self) -> None:
        # The register button lives in the candidate panel, which is hidden
        # until a probe succeeds; reveal it so the check covers the flow the
        # maintainer actually walks.
        second = self.h.make_directory("viewport-target-second")
        self.page.fill("#project-path", str(second))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        controls = ["#project-path", "#probe-button", "#register-button"]
        for label, width, height, scale in self.VIEWS:
            self._view(width, height, scale)
            for selector in controls:
                # At 200% zoom the viewport is only 384 CSS px tall, so
                # reachable means "scrolls into view and is not occluded
                # there", not "visible without scrolling".
                self.page.locator(selector).scroll_into_view_if_needed()
                row = self.page.evaluate(_OCCLUSION_JS, [selector])[0]
                self.assertTrue(row["present"], f"{label}: {selector} missing")
                self.assertTrue(
                    row["inViewport"], f"{label}: {selector} off-screen after scroll"
                )
                self.assertIsNone(
                    row["occludedBy"], f"{label}: {selector} is occluded"
                )

    def test_every_focusable_control_shows_a_focus_indicator(self) -> None:
        self._view(1366, 768, 1)
        stops = self.page.evaluate(_FOCUS_INDICATOR_JS)
        self.assertTrue(stops, "the shell exposed no focusable control")
        missing = [
            row["id"] for row in stops
            if row["focusable"] and not row["indicatorChanged"]
        ]
        self.assertEqual(missing, [], "focusable controls without a focus indicator")

    def test_a_failed_session_keeps_the_error_at_the_top(self) -> None:
        # The error panel is the only full-width auto-placed item. The form
        # and list leave the grid with the session so the error stays in the
        # first row instead of below two panels that cannot work anyway.
        self._view(1920, 1080, 1)
        self.page.reload()
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#add-panel")).to_be_hidden()
        expect(self.page.locator("#project-panel")).to_be_hidden()
        error = self.page.locator("#session-error").bounding_box()
        main = self.page.locator("#main").bounding_box()
        self.assertIsNotNone(error)
        self.assertIsNotNone(main)
        self.assertLess(error["y"] - main["y"], 60)

    def test_wide_layout_puts_the_workspace_in_the_right_column(self) -> None:
        # >=1600px is the operator layout: add/project panels on the left,
        # the current project and its panels on the right, canvas across both.
        self._view(1920, 1080, 1)
        self.page.locator("#project-rows tr .open-button").first.click()
        expect(self.page.locator("#workspace-header")).to_be_visible()
        expect(self.page.locator("#workspace-overview")).to_be_visible()

        # Card rows carry list semantics; the off-screen headers leave the
        # accessibility tree instead of describing a table that is not drawn.
        expect(self.page.locator("#project-table")).to_have_attribute("role", "list")
        expect(
            self.page.locator("#project-rows tr").first
        ).to_have_attribute("role", "listitem")
        expect(
            self.page.locator("#project-table thead")
        ).to_have_attribute("aria-hidden", "true")

        add = self.page.locator("#add-panel").bounding_box()
        header = self.page.locator("#workspace-header").bounding_box()
        overview = self.page.locator("#workspace-overview").bounding_box()
        projects = self.page.locator("#project-panel").bounding_box()
        main = self.page.locator("#main").bounding_box()
        self.assertIsNotNone(add)
        self.assertIsNotNone(header)
        self.assertIsNotNone(overview)
        self.assertIsNotNone(projects)
        self.assertIsNotNone(main)
        self.assertGreater(header["x"], add["x"] + add["width"])
        self.assertAlmostEqual(header["y"], add["y"], delta=2)
        self.assertAlmostEqual(overview["x"], header["x"], delta=2)
        self.assertAlmostEqual(overview["y"], projects["y"], delta=2)

        # The canvas spans both columns, so it needs a row of its own: sharing
        # row 2 would push the project list below a canvas thousands of pixels
        # tall and take the way back to other projects with it.
        self.page.click("#ws-canvas")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        canvas = self.page.locator("#canvas-panel").bounding_box()
        still_listed = self.page.locator("#project-panel").bounding_box()
        self.assertIsNotNone(canvas)
        self.assertIsNotNone(still_listed)
        self.assertAlmostEqual(canvas["x"], add["x"], delta=2)
        self.assertAlmostEqual(canvas["width"], main["width"], delta=3)
        self.assertAlmostEqual(still_listed["x"], add["x"], delta=2)
        self.assertAlmostEqual(still_listed["y"], projects["y"], delta=2)
        self.assertGreaterEqual(canvas["y"], still_listed["y"] + still_listed["height"])

        # A registration candidate shares the left column. It must move the
        # list down, not below the canvas: the way back to other projects has
        # to stay above a canvas that is thousands of pixels tall.
        self.page.fill(
            "#project-path", str(self.h.make_directory("viewport-candidate"))
        )
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        candidate = self.page.locator("#candidate").bounding_box()
        listed_with_candidate = self.page.locator("#project-panel").bounding_box()
        canvas_with_candidate = self.page.locator("#canvas-panel").bounding_box()
        self.assertIsNotNone(candidate)
        self.assertIsNotNone(listed_with_candidate)
        self.assertIsNotNone(canvas_with_candidate)
        self.assertGreaterEqual(
            listed_with_candidate["y"], candidate["y"] + candidate["height"] - 2
        )
        self.assertGreaterEqual(
            canvas_with_candidate["y"],
            listed_with_candidate["y"] + listed_with_candidate["height"] - 2,
        )

        # Narrowing restores the real table.
        self._view(1366, 768, 1)
        expect(self.page.locator("#project-table")).not_to_have_attribute(
            "role", "list"
        )
        expect(
            self.page.locator("#project-rows tr").first
        ).not_to_have_attribute("role", "listitem")

        # The single-column layout draws the same cards, so it carries the same
        # semantics as the wide one instead of announcing a table. 760 is the
        # boundary itself, where the CSS and the media query must agree.
        self._view(760, 900, 1)
        expect(self.page.locator("#project-table")).to_have_attribute("role", "list")
        self._view(700, 900, 1)
        expect(self.page.locator("#project-table")).to_have_attribute("role", "list")
        expect(
            self.page.locator("#project-rows tr").first
        ).to_have_attribute("role", "listitem")


class WorkspaceNavigationOwnershipTest(unittest.TestCase):
    """T-169：浏览器里看到的项目过渡与读取有效性规则。

    这些旅程只从维护者可观察的结果进入：项目标题、面板内容、失败说明、
    焦点、离页保护，以及服务端当前项目。它们不读页面私有对象，也不依赖
    实现文件名或函数数量；新行为在缺少对应修复时应当失败。
    """

    COMMANDS = "**/api/v1/projects/*/actions/canvases/*/commands"

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.origin = self.h.runtime.origin
        self.projects: dict[str, str] = {}
        self.directories: dict[str, Path] = {}
        self._page_open = False
        self.command_requests: list = []
        self.page.on("request", self._record_command_request)

    # -- 辅助 -------------------------------------------------------------

    def _record_command_request(self, request) -> None:
        """记录本页实际发出的每一条画布命令写入。"""
        if request.method == "POST" and request.url.endswith("/commands"):
            self.command_requests.append(request)

    def _register(self, name: str, scopes: tuple[str, ...] = ("read", "write")) -> str:
        directory = self.h.make_directory("t169-" + name.lower())
        registered = self.h.register(directory, name=name)
        assert registered.status == 200, registered.text
        project_id = registered.json["result"]["projectId"]
        granted = self.h.grant(project_id, list(scopes), expected_counter=0)
        assert granted.status == 200, granted.text
        self.projects[name] = project_id
        self.directories[name] = directory
        return project_id

    def _open_page(self) -> None:
        if self._page_open:
            return
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        self._page_open = True

    def _row(self, name: str):
        return self.page.locator("#project-rows tr", has_text=name)

    def _open_project(self, name: str) -> None:
        row = self._row(name)
        row.locator(".open-button").click()
        expect(self.page.locator("#workspace-title")).to_have_text(name)

    def _open_capability(self, name: str, capability: str) -> None:
        panel_ids = {
            "assets": "#assets-panel",
            "canvas": "#canvas-panel",
            "work": "#work-panel",
            "owner": "#owner-panel",
            "life": "#life-panel",
            "proposals": "#proposals-panel",
        }
        row_action(self._row(name), capability).click()
        expect(self.page.locator("#workspace-title")).to_have_text(name)
        expect(self.page.locator(panel_ids[capability])).to_be_visible()

    def _create_canvas(self, name: str = "Board") -> str:
        expect(self.page.locator("#canvas-scope")).not_to_be_empty()
        self.page.fill("#canvas-name", name)
        self.page.click("#canvas-create")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        expect(self.page.locator(".canvas-node")).to_have_count(1)
        return self.page.evaluate(
            "() => document.querySelector('#canvas-select').value"
        )

    def _create_second_canvas(self, first_id: str, name: str = "Y 画布") -> str:
        """再建一张画布，并等到列表与选中值都真的换到它。"""
        self.page.fill("#canvas-name", name)
        self.page.click("#canvas-create")
        expect(self.page.locator("#canvas-select option")).to_have_count(2)
        self.page.wait_for_function(
            "(value) => document.querySelector('#canvas-select').value !== value",
            arg=first_id,
        )
        second = self.page.evaluate(
            "() => document.querySelector('#canvas-select').value"
        )
        self.assertNotEqual(first_id, second)
        return second

    def _refuse_canvas_commands(self) -> None:
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )

    def _make_a_dirty_draft(self) -> None:
        """让服务拒绝一次已排队的画板编辑，草稿因此仍是真实草稿。"""
        self._refuse_canvas_commands()
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")

    def _import(self, name: str, filename: str, text: str) -> dict:
        path = self.directories[name] / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        imported = self.h.import_assets(self.projects[name], [filename])
        assert imported.status == 200, imported.text
        return imported.json["result"]["asset"]

    def _server_current(self) -> str | None:
        return self.h.projects()["currentProjectId"]

    def _refresh_and_wait(self) -> None:
        """点击刷新，并等到 loadProjects() 重建了项目行。

        每次列表读取都会重建行元素，因此旧句柄离开文档就是“这次读取已经
        应用”的可观察信号；没有它，阻塞状态可能在响应落地前就被断言。
        """
        stale = self.page.locator("#project-rows tr").first.element_handle()
        self.page.click("#refresh-button")
        self.page.wait_for_function("(el) => !el.isConnected", arg=stale)

    def _wait_for(self, condition, label: str, timeout: float = 10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                value = condition()
            except (AssertionError, StopIteration):
                value = None
            if value:
                return value
            self.page.wait_for_timeout(50)
        raise AssertionError(f"timed out waiting for {label}")

    def _watch_responses(self, needle: str) -> list:
        seen: list = []
        self.page.on(
            "response",
            lambda response: seen.append(response)
            if needle in response.url
            else None,
        )
        return seen

    def _settle(self) -> None:
        """让浏览器把已到达的响应和排队的微任务/渲染走完。

        负断言不能靠固定时长的盲等：这里只等到两帧渲染加一个宏任务，
        读取与丢弃都在这些任务里完成；时间敏感的动作（防抖、5 秒拒绝）
        另有确定的公开时限。
        """
        self.page.evaluate(
            """() => new Promise((resolve) => {
              requestAnimationFrame(() => requestAnimationFrame(
                () => setTimeout(resolve, 0)
              ));
            })"""
        )

    def _settle_response(self, seen: list, label: str):
        response = self._wait_for(lambda: seen or None, label)
        response[0].finished()
        self._settle()
        return response[0]

    def _leave_page_is_blocked(self) -> bool:
        """派发真实的 beforeunload 事件，并报告它是否被拦下。"""
        return self.page.evaluate(
            """() => {
              const event = new Event('beforeunload', { cancelable: true });
              window.dispatchEvent(event);
              return event.defaultPrevented;
            }"""
        )

    def test_a_delayed_canvas_open_cannot_clear_a_new_context(self) -> None:
        self._register("Alpha")
        self._open_page()
        held: list = []
        self.page.route(
            "**/api/v1/projects/*/instances",
            lambda route: held.append((route, route.fetch())),
        )
        self._open_capability("Alpha", "canvas")
        self._wait_for(lambda: held, "opening canvas instances")
        self._create_canvas("Alpha board")
        self.page.locator(".canvas-node").first.click()
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")
        self.page.click("#context-build")
        expect(self.page.locator("#context-state")).to_contain_text("草稿")
        self.page.click("#context-confirm")
        context = self.page.locator("#context-state")
        expect(context).to_contain_text("已确认")
        confirmed = context.inner_text()

        held[0][0].fulfill(response=held[0][1])
        expect(self.page.locator("#live")).to_have_text("已打开画布。")
        expect(context).to_have_text(confirmed)
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")

    def test_a_delayed_canvas_open_cannot_clear_a_conflicting_draft(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        held: list = []
        self.page.route(
            "**/api/v1/projects/*/instances",
            lambda route: held.append((route, route.fetch())),
        )
        self._open_capability("Alpha", "canvas")
        self._wait_for(lambda: held, "opening canvas instances")
        self._create_canvas("Alpha board")
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=409,
                json={"error": {"message": "conflict", "code": "conflict"}},
            ),
        )
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())

        held[0][0].fulfill(response=held[0][1])
        expect(self.page.locator("#live")).to_have_text("已打开画布。")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        self.assertTrue(self._leave_page_is_blocked())
        opened = self.h.action(beta, "open", expected_counter=0)
        self.assertEqual(opened.status, 200, opened.text)
        self._refresh_and_wait()
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#list-error")).to_contain_text("未收敛")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        self.assertEqual(self._server_current(), beta)

    def test_a_delayed_creation_refresh_cannot_clear_a_new_context(self) -> None:
        self._register("Alpha")
        self._open_page()
        opening: list = []
        creating: list = []
        refreshing: list = []
        self.page.route(
            "**/api/v1/projects/*/instances",
            lambda route: opening.append((route, route.fetch())),
        )
        self.page.route(
            "**/api/v1/projects/*/actions/canvases",
            lambda route: creating.append((route, route.fetch())),
        )
        self._open_capability("Alpha", "canvas")
        self._wait_for(lambda: opening, "opening canvas instances")
        self.page.fill("#canvas-name", "Alpha board")
        self.page.click("#canvas-create")
        self._wait_for(lambda: creating, "created canvas response")
        opening[0][0].fulfill(response=opening[0][1])
        expect(self.page.locator("#live")).to_have_text("已打开画布。")
        expect(self.page.locator(".canvas-node")).to_have_count(1)

        self.page.route(
            "**/api/v1/projects/*/canvases",
            lambda route: refreshing.append((route, route.fetch())),
        )
        creating[0][0].fulfill(response=creating[0][1])
        self._wait_for(lambda: refreshing, "creation canvas list refresh")
        self.page.locator(".canvas-node").first.click()
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")
        self.page.click("#context-build")
        context = self.page.locator("#context-state")
        expect(context).to_contain_text("草稿")
        self.page.click("#context-confirm")
        expect(context).to_contain_text("已确认")
        confirmed = context.inner_text()

        refreshing[0][0].fulfill(response=refreshing[0][1])
        expect(self.page.locator("#live")).to_have_text("已新建画布。")
        expect(context).to_have_text(confirmed)
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")

    def test_a_delayed_open_detail_cannot_clear_the_created_canvas_context(self) -> None:
        self._register("Alpha")
        self._open_page()
        opening: list = []
        creating: list = []
        details: list = []
        self.page.route(
            "**/api/v1/projects/*/instances",
            lambda route: opening.append((route, route.fetch())),
        )
        self.page.route(
            "**/api/v1/projects/*/actions/canvases",
            lambda route: creating.append((route, route.fetch())),
        )

        def hold_first_detail(route) -> None:
            response = route.fetch()
            if not details:
                details.append((route, response))
            else:
                route.fulfill(response=response)

        self.page.route("**/api/v1/projects/*/canvases/*", hold_first_detail)
        self._open_capability("Alpha", "canvas")
        self._wait_for(lambda: opening, "opening canvas instances")
        self.page.fill("#canvas-name", "Alpha board")
        self.page.click("#canvas-create")
        self._wait_for(lambda: creating, "created canvas response")
        opening[0][0].fulfill(response=opening[0][1])
        self._wait_for(lambda: details, "opening canvas detail")
        creating[0][0].fulfill(response=creating[0][1])
        expect(self.page.locator("#live")).to_have_text("已新建画布。")
        expect(self.page.locator(".canvas-node")).to_have_count(1)
        self.page.locator(".canvas-node").first.click()
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")
        self.page.click("#context-build")
        context = self.page.locator("#context-state")
        expect(context).to_contain_text("草稿")
        self.page.click("#context-confirm")
        expect(context).to_contain_text("已确认")
        confirmed = context.inner_text()

        details[0][0].fulfill(response=details[0][1])
        expect(self.page.locator("#live")).to_have_text("已打开画布。")
        expect(context).to_have_text(confirmed)
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")

    def test_a_delayed_creation_response_keeps_an_already_loaded_context(self) -> None:
        self._register("Alpha")
        self._open_page()
        opening: list = []
        creating: list = []
        self.page.route(
            "**/api/v1/projects/*/instances",
            lambda route: opening.append((route, route.fetch())),
        )
        self.page.route(
            "**/api/v1/projects/*/actions/canvases",
            lambda route: creating.append((route, route.fetch())),
        )
        self._open_capability("Alpha", "canvas")
        self._wait_for(lambda: opening, "opening canvas instances")
        self.page.fill("#canvas-name", "Alpha board")
        self.page.click("#canvas-create")
        self._wait_for(lambda: creating, "created canvas response")
        opening[0][0].fulfill(response=opening[0][1])
        expect(self.page.locator("#live")).to_have_text("已打开画布。")
        self.page.locator(".canvas-node").first.click()
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")
        self.page.click("#context-build")
        context = self.page.locator("#context-state")
        expect(context).to_contain_text("草稿")
        self.page.click("#context-confirm")
        expect(context).to_contain_text("已确认")
        confirmed = context.inner_text()

        creating[0][0].fulfill(response=creating[0][1])
        expect(self.page.locator("#live")).to_have_text("已新建画布。")
        expect(context).to_have_text(confirmed)
        expect(self.page.locator("#canvas-selection")).to_contain_text("已选择")

    # -- A2：列表读取发现另一个服务端项目 --------------------------------

    def test_a_list_refresh_keeps_a_dirty_draft_when_the_server_project_moved(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        # 服务端在本页未操作时移到 Beta；下一次列表读取必须保护本地草稿，
        # 而不是直接接受这次移动。
        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self._refresh_and_wait()

        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        error = self.page.locator("#list-error")
        expect(error).to_be_visible()
        expect(error).to_contain_text("未收敛")
        expect(error).to_contain_text("Beta")
        expect(error).to_contain_text("Alpha")
        # 服务端仍是它自己当前项目的权威。
        self.assertEqual(self._server_current(), beta)

        # 第二次刷新只重新读取事实，不再叠一个对话框，也不把服务端强制
        # 改回 Alpha。
        self._refresh_and_wait()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        self.assertEqual(self._server_current(), beta)

        # 拒绝丢弃仍须点名两边的未收敛事实，不能被一句通用失败覆盖。
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        error = self.page.locator("#list-error")
        expect(error).to_contain_text("未收敛")
        expect(error).to_contain_text("Beta")
        expect(error).to_contain_text("Alpha")
        expect(error).not_to_contain_text("未切换项目")

        # 通过既有画布重试入口保存：排队的画板落到 Alpha，然后本页收敛到
        # 服务端的 Beta。
        self.page.unroute(self.COMMANDS)
        self.page.click("#canvas-retry")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/canvases/{canvas_id}",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertEqual(len(stored.json["document"]["boards"]), 2)
        self.assertEqual(self._server_current(), beta)

    # -- R2-N1：普通重试先重读服务端项目事实 ------------------------------

    def _retry_draft(self) -> tuple[str, str]:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        self._make_a_dirty_draft()
        return alpha, canvas_id

    def _change_alpha_grants(self, scopes: list[str]) -> None:
        alpha = self.projects["Alpha"]
        target = self.h.project_target(alpha)
        changed = self.h.grant(alpha, scopes, expected_counter=target["counter"])
        self.assertEqual(changed.status, 200, changed.text)

    def _blocked_readonly_retry_draft(self) -> tuple[str, str, str]:
        alpha, canvas_id = self._retry_draft()
        beta = self._register("Beta")
        self._change_alpha_grants(["read"])
        opened = self.h.action(beta, "open", expected_counter=0)
        self.assertEqual(opened.status, 200, opened.text)
        self._refresh_and_wait()
        expect(self.page.locator("#list-error")).to_contain_text("不可写")
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#workspace-grants")).to_have_text("授权 只读")
        self.command_requests.clear()
        self.page.unroute(self.COMMANDS)
        return alpha, beta, canvas_id

    def _hold_retry_project_read(self) -> list:
        held: list = []

        def hold_first(route: Route) -> None:
            if not held:
                held.append((route, route.fetch()))
            else:
                route.continue_()

        self.page.route("**/api/v1/projects", hold_first)
        self.page.click("#canvas-retry")
        self._wait_for(lambda: held, "ordinary retry's project-list GET")
        return held

    def test_ordinary_retry_recovers_write_and_converges_without_opening_alpha(
        self,
    ) -> None:
        alpha, beta, canvas_id = self._blocked_readonly_retry_draft()
        self._change_alpha_grants(["read", "write"])
        opens: list = []
        self.page.on(
            "request",
            lambda request: opens.append(request.url)
            if request.method == "POST" and request.url.endswith("/actions/open")
            else None,
        )

        self.page.click("#canvas-retry")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 2)
        self.assertEqual(self._server_current(), beta)
        self.assertEqual(opens, [])
        self.assertEqual(len(self.command_requests), 1)
        self.assertIn(f"/projects/{alpha}/", self.command_requests[0].url)
        self.assertFalse(self._leave_page_is_blocked())

    def test_retry_success_moves_focus_to_workspace_title(self) -> None:
        alpha, beta, canvas_id = self._blocked_readonly_retry_draft()
        self._change_alpha_grants(["read", "write"])

        self.page.click("#canvas-retry")
        title = self.page.locator("#workspace-title")
        expect(title).to_have_text("Beta")
        expect(title).to_have_accessible_name("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 2)
        self.assertEqual(self._server_current(), beta)
        self._settle()
        self.assertEqual(
            self.page.evaluate("document.activeElement.id || document.activeElement.tagName"),
            "workspace-title",
        )

    def test_retry_convergence_keeps_focus_on_another_visible_control(self) -> None:
        self._blocked_readonly_retry_draft()
        self._change_alpha_grants(["read", "write"])
        reads: list = []

        def hold_convergence(route: Route) -> None:
            reads.append((route, route.fetch()))
            if len(reads) != 2:
                route.fulfill(response=reads[-1][1])

        self.page.route("**/api/v1/projects", hold_convergence)
        self.page.click("#canvas-retry")
        self._wait_for(lambda: len(reads) == 2, "retry's convergence GET")
        self.page.click("#project-path")
        reads[1][0].fulfill(response=reads[1][1])

        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self._settle()
        expect(self.page.locator("#project-path")).to_be_focused()

    def test_retry_keeps_same_canvas_edits_during_project_read(self) -> None:
        alpha, beta, canvas_id = self._blocked_readonly_retry_draft()
        self._change_alpha_grants(["read", "write"])
        held = self._hold_retry_project_read()

        # 同一画布上的新增编辑不改变 retry 的目标，仍应在恢复写权限后收敛。
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("项目当前不可写")
        seen = self._watch_responses("/api/v1/projects")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "retry's delayed project-read success")

        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 3)
        self.assertEqual(self._server_current(), beta)
        self.assertEqual(len(self.command_requests), 1)
        self.assertFalse(self._leave_page_is_blocked())

    def test_ordinary_retry_reads_still_readonly_facts_without_sending_commands(
        self,
    ) -> None:
        alpha, beta, canvas_id = self._blocked_readonly_retry_draft()
        list_reads: list = []
        self.page.on(
            "request",
            lambda request: list_reads.append(request)
            if request.method == "GET" and request.url == self.origin + "/api/v1/projects"
            else None,
        )
        self.page.click("#canvas-retry")
        self._wait_for(lambda: list_reads, "ordinary retry's project-list request")
        response = list_reads[0].response()
        self.assertEqual(response.status, 200)
        response.finished()
        self._settle()
        self.assertEqual(len(list_reads), 1)

        self.assertEqual(self.command_requests, [])
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#list-error")).to_contain_text("不可写")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("项目当前不可写，编辑保留在内存中。")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 1)
        self.assertEqual(self._server_current(), beta)

    def test_ordinary_retry_cannot_save_using_old_write_facts_after_a_failed_get(
        self,
    ) -> None:
        alpha, canvas_id = self._retry_draft()
        expect(self.page.locator("#workspace-grants")).to_have_text("授权 只读、写入")
        self.page.unroute(self.COMMANDS)
        self.command_requests.clear()
        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"code": "internal", "message": "retry-list-unavailable"}},
            ),
        )

        seen = self._watch_responses("/api/v1/projects")
        self.page.click("#canvas-retry")
        self._settle_response(seen, "retry's project read or canvas save")
        self.assertEqual(self.command_requests, [])
        expect(self.page.locator("#list-error")).to_contain_text("读取项目列表失败")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 1)

    def test_ordinary_retry_does_not_dispatch_a_failed_batch_twice(self) -> None:
        alpha, canvas_id = self._retry_draft()
        beta = self._register("Beta")
        opened = self.h.action(beta, "open", expected_counter=0)
        self.assertEqual(opened.status, 200, opened.text)
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.command_requests.clear()
        seen = self._watch_responses("/commands")

        self.page.click("#canvas-retry")
        self._settle_response(seen, "ordinary retry's failed commands response")
        expect(self.page.locator("#list-error")).to_contain_text("未收敛")
        self._settle()

        self.assertEqual(len(self.command_requests), 1)
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 1)
        self.assertEqual(self._server_current(), beta)

    def test_ordinary_retry_old_get_failure_cannot_replace_newer_success(
        self,
    ) -> None:
        alpha, canvas_id = self._retry_draft()
        held = self._hold_retry_project_read()
        self._refresh_and_wait()
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.command_requests.clear()
        seen = self._watch_responses("/api/v1/projects")

        held[0][0].fulfill(
            status=500,
            json={"error": {"code": "internal", "message": "old-retry-list-failure"}},
        )
        self._settle_response(seen, "ordinary retry's delayed project-read failure")

        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(self.command_requests, [])
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 1)

    def test_ordinary_retry_cannot_use_a_get_superseded_by_a_failed_refresh(
        self,
    ) -> None:
        alpha, canvas_id = self._retry_draft()
        held = self._hold_retry_project_read()
        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"code": "internal", "message": "newer-list-unavailable"}},
            ),
        )
        self.page.click("#refresh-button")
        expect(self.page.locator("#list-error")).to_contain_text("读取项目列表失败")
        self.page.unroute(self.COMMANDS)
        self.command_requests.clear()
        seen = self._watch_responses("/api/v1/projects")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "superseded retry project-list response")

        self.assertEqual(self.command_requests, [])
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 1)

    def test_ordinary_retry_cannot_save_a_reopened_canvas_draft(self) -> None:
        alpha, canvas_id = self._retry_draft()
        held = self._hold_retry_project_read()
        self.page.click("#canvas-close")
        answer_dialog(self.page)
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.assertFalse(self._leave_page_is_blocked())
        self._open_capability("Alpha", "canvas")
        expect(self.page.locator("#canvas-select")).to_have_value(canvas_id)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self._make_a_dirty_draft()
        self.command_requests.clear()
        self.page.unroute(self.COMMANDS)
        seen = self._watch_responses("/api/v1/projects")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "retry response after closing and reopening")

        self.assertEqual(self.command_requests, [])
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 1)

    def test_ordinary_retry_cannot_save_the_canvas_selected_after_discard(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("X board")
        second = self._create_second_canvas(first)
        seen_first = self._watch_responses(f"/canvases/{first}")
        self.page.select_option("#canvas-select", first)
        self._settle_response(seen_first, "the first canvas")
        self._make_a_dirty_draft()
        held = self._hold_retry_project_read()

        self.page.select_option("#canvas-select", second)
        answer_dialog(self.page)
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self._make_a_dirty_draft()
        self.page.unroute(self.COMMANDS)
        self.command_requests.clear()
        seen = self._watch_responses("/api/v1/projects")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "retry response after discarding the first canvas draft")

        self.assertEqual(self.command_requests, [])
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, first)["boards"]), 1)
        self.assertEqual(len(self._canvas_document(alpha, second)["boards"]), 1)

    def test_ordinary_retry_does_not_save_edits_to_a_new_canvas_during_navigation(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("X board")
        second = self._create_second_canvas(first)
        second_board_id = self._canvas_document(alpha, second)["boards"][0]["id"]
        seen_first = self._watch_responses(f"/canvases/{first}")
        self.page.select_option("#canvas-select", first)
        self._settle_response(seen_first, "the first canvas")
        self._make_a_dirty_draft()
        moved = self.h.action(beta, "open", expected_counter=0)
        self.assertEqual(moved.status, 200, moved.text)
        self.page.unroute(self.COMMANDS)
        held = self._hold_retry_project_read()

        self.page.select_option("#canvas-select", second)
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        expect(self.page.locator("#canvas-board")).to_have_value(second_board_id)
        self._make_a_dirty_draft()
        self.page.unroute(self.COMMANDS)
        self.command_requests.clear()
        seen = self._watch_responses("/api/v1/projects")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "retry response while the next canvas is dirty")

        self.assertEqual(self.command_requests, [])
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertEqual(self._server_current(), beta)
        self.assertEqual(len(self._canvas_document(alpha, first)["boards"]), 2)
        self.assertEqual(len(self._canvas_document(alpha, second)["boards"]), 1)

    def test_ordinary_retry_cannot_write_after_session_failure_during_its_get(
        self,
    ) -> None:
        self._retry_draft()
        held = self._hold_retry_project_read()
        self.h.runtime.session.close()
        self.page.click("#refresh-button")
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#session-error")).to_be_focused()
        self.page.unroute(self.COMMANDS)
        self.command_requests.clear()
        seen = self._watch_responses("/api/v1/projects")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "retry response after session failure")

        self.assertEqual(self.command_requests, [])
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#session-error")).to_be_focused()
        self.assertTrue(self._leave_page_is_blocked())

    # -- A3：不可写或被移除的源项目 --------------------------------------

    def test_a_removed_source_project_keeps_its_draft_until_explicit_discard(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        target = self.h.project_target(alpha)
        removed = self.h.action(
            alpha, "remove", expected_counter=target["counter"]
        )
        assert removed.status == 200, removed.text
        self.command_requests.clear()
        self._refresh_and_wait()

        # 项目列表消失不等于同意丢弃草稿。
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-heading")).to_contain_text("Alpha")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        error = self.page.locator("#list-error")
        expect(error).to_be_visible()
        expect(error).to_contain_text("未收敛")
        expect(error).to_contain_text("Alpha")
        expect(error).to_contain_text("不可写")
        self.assertEqual(self.command_requests, [])
        self.assertTrue(self._leave_page_is_blocked())

        # 拒绝丢弃会继续阻塞本页，并且不写入任何东西；说明仍点名服务端
        # 已清除与本地 Alpha 草稿两边的未收敛事实。
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        error = self.page.locator("#list-error")
        expect(error).to_contain_text("未收敛")
        expect(error).to_contain_text("Alpha")
        expect(error).to_contain_text("已被清除")
        expect(error).not_to_contain_text("未切换项目")
        self.assertEqual(self.command_requests, [])
        self.assertTrue(self._leave_page_is_blocked())

        # 明确丢弃才释放草稿，并收敛到 Beta。
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(self.command_requests, [])
        self.assertFalse(self._leave_page_is_blocked())

    def test_a_disconnected_source_project_receives_no_canvas_write(
        self,
    ) -> None:
        self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        # 画布载入后文件夹消失。列表读取会报告项目已断开；离开它仍被阻塞。
        self.directories["Alpha"].rmdir()
        self._refresh_and_wait()
        expect(self._row("Alpha").locator(".state-badge")).to_have_text("已断开")

        self.command_requests.clear()
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.assertEqual(self.command_requests, [])
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#list-error")).to_contain_text("未切换项目")
        self.assertTrue(self._leave_page_is_blocked())

        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.assertEqual(self.command_requests, [])

    # -- A4：会话失效保留页内存草稿 ----------------------------------------

    def test_a_failed_session_keeps_the_draft_and_stops_new_writes(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        # 会话失效时已有一次编辑在途。真实服务照常收到请求，但应答被扣住，
        # 直到失效发生之后才释放。
        self.page.unroute(self.COMMANDS)
        held: list = []

        def hold_command(route):
            response = route.fetch()
            held.append((route, response))

        self.page.route(self.COMMANDS, hold_command)
        self.page.click("#canvas-retry")
        self._wait_for(lambda: held, "the in-flight canvas save")

        # 会话失效时有一个对话框开着；它必须和其余认证表面一起离场。
        self.page.click("#canvas-close")
        expect(self.page.locator("#dpb-dialog")).to_be_visible()
        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            ),
        )
        self.page.evaluate(
            "() => document.querySelector('#refresh-button').click()"
        )
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#session-error")).to_be_focused()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-panel")).to_be_hidden()

        # 迟到的成功属于一个已不存在的会话：它既不能复活面板，也不能把
        # 草稿变成“已保存”。
        route, response = held[0]
        seen = self._watch_responses("/commands")
        route.fulfill(response=response)
        self._settle_response(seen, "the late canvas save response")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#session-error")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())

        # 死掉的页面不能再写入，包括隐藏的重试按钮。
        before = len(self.command_requests)
        self.page.evaluate(
            "() => document.querySelector('#canvas-retry').click()"
        )
        self._settle()
        self.assertEqual(len(self.command_requests), before)

        # 新页面不会恢复旧草稿。
        other = _BROWSER.new_page()
        self.addCleanup(other.close)
        other.goto(self.origin + "/app.html")
        expect(other.locator("#session-error")).to_be_visible()
        expect(other.locator("#canvas-panel")).to_be_hidden()
        self.assertFalse(
            other.evaluate(
                """() => {
                  const event = new Event('beforeunload', { cancelable: true });
                  window.dispatchEvent(event);
                  return event.defaultPrevented;
                }"""
            )
        )

    # -- A5：迟到读取只属于原项目、原面板和原选中对象 ----------------------

    def test_a_late_asset_read_cannot_paint_over_the_new_project(self) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._import("Alpha", "alpha-only.md", "# Alpha\n")
        self._import("Beta", "beta-only.md", "# Beta\n")
        self._open_page()
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(1)

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets",
            lambda route: held.append(route) if not held else route.continue_(),
        )
        self.page.click("#assets-search-button")
        self._wait_for(lambda: held, "the held Alpha asset list")

        # 现在当前可见并拥有面板的是 Beta 项目。
        self._open_capability("Beta", "assets")
        expect(self.page.locator(".asset-name")).to_have_text("beta-only.md")

        # Alpha 的迟到成功不能替换 Beta 的列表。
        seen = self._watch_responses(f"/projects/{alpha}/assets")
        held[0].continue_()
        self._settle_response(seen, "the late Alpha list response")
        expect(self.page.locator("#assets-heading")).to_contain_text("Beta")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        expect(self.page.locator(".asset-name")).to_have_text("beta-only.md")
        expect(self.page.locator("#assets-error")).to_be_hidden()

        # 迟到的失败也不能把错误画进 Beta 的面板。Alpha 必须先在自己可见时
        # 发起读取，然后在被扣住的应答拒绝之前把面板移到 Beta。
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-name")).to_have_text("alpha-only.md")
        held.clear()
        self.page.click("#assets-search-button")
        self._wait_for(lambda: held, "the second held Alpha list")
        self._open_capability("Beta", "assets")
        expect(self.page.locator(".asset-name")).to_have_text("beta-only.md")
        seen_failure = self._watch_responses(f"/projects/{alpha}/assets")
        held[0].fulfill(
            status=500,
            json={"error": {"message": "boom", "code": "internal"}},
        )
        self._settle_response(seen_failure, "the late Alpha failure")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        expect(self.page.locator(".asset-name")).to_have_text("beta-only.md")
        expect(self.page.locator("#assets-error")).to_be_hidden()

    def test_reopening_a_project_ignores_a_read_from_the_earlier_open(self) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._import("Alpha", "alpha-only.md", "# Alpha\n")
        self._open_page()
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(1)

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets",
            lambda route: held.append(route) if not held else route.continue_(),
        )
        self.page.click("#assets-search-button")
        self._wait_for(lambda: held, "the first held Alpha list")

        # A → B → A：重新打开的项目读取属于自己的真实列表。
        self._open_project("Beta")
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        seen = self._watch_responses(f"/projects/{alpha}/assets")
        held[0].fulfill(
            status=200, content_type="application/json", body=json.dumps({"assets": []})
        )
        self._settle_response(seen, "the stale empty Alpha list")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        expect(self.page.locator(".asset-name")).to_have_text("alpha-only.md")

        # 关闭再打开同一个面板遵循同一条规则。
        held.clear()
        self.page.click("#assets-search-button")
        self._wait_for(lambda: held, "the held list before close")
        self.page.click("#assets-close")
        expect(self.page.locator("#assets-panel")).to_be_hidden()
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        seen_close = self._watch_responses(f"/projects/{alpha}/assets")
        held[0].fulfill(
            status=200, content_type="application/json", body=json.dumps({"assets": []})
        )
        self._settle_response(seen_close, "the stale list after reopen")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        expect(self.page.locator(".asset-name")).to_have_text("alpha-only.md")

    def test_reselecting_an_asset_ignores_its_earlier_detail(self) -> None:
        alpha = self._register("Alpha")
        self._import("Alpha", "first.md", "# First\n")
        self._import("Alpha", "second.md", "# Second\n")
        self._open_page()
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(2)
        first = self.page.locator(".asset-item").nth(0)
        second = self.page.locator(".asset-item").nth(1)
        first_id = first.get_attribute("data-asset-id")
        second_id = second.get_attribute("data-asset-id")
        second_name = second.locator(".asset-name").inner_text()

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/{first_id}",
            lambda route: held.append(route),
        )
        first.locator(".asset-select").click()
        self._wait_for(lambda: held, "the held first asset detail")
        second.locator(".asset-select").click()
        expect(self.page.locator("#asset-detail-heading")).to_have_text(second_name)

        seen = self._watch_responses(f"/assets/{first_id}")
        held[0].continue_()
        self._settle_response(seen, "the late first asset detail")
        expect(self.page.locator("#asset-detail-heading")).to_have_text(second_name)

        # 同项目从 rail 重开资产面板会清空选中；更早的详情应答也不能把
        # 旧对象重新画回来。
        held.clear()
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/{second_id}",
            lambda route: held.append(route),
        )
        second.locator(".asset-select").click()
        self._wait_for(lambda: held, "the held second asset detail")
        self.page.click("#ws-assets")
        expect(self.page.locator(".asset-item")).to_have_count(2)
        expect(self.page.locator("#asset-detail")).to_be_hidden()
        seen = self._watch_responses(f"/assets/{second_id}")
        held[0].continue_()
        self._settle_response(seen, "the stale detail after rail reopen")
        expect(self.page.locator("#asset-detail")).to_be_hidden()

    def test_independent_panel_reads_still_finish(self) -> None:
        self._register("Alpha")
        imported = self._import(
            "Alpha",
            "tokens/brand.json",
            json.dumps({"color": {"brand": "#1f4fd8"}}, ensure_ascii=False),
        )
        asset_id = imported["assetId"]
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.select_option("#assets-kind", "tokens")
        self.page.click("#assets-search-button")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        self.page.locator(".asset-item .asset-select").click()
        expect(self.page.locator("#asset-detail")).to_be_visible()

        # 扣住令牌文件读取；同一面板的预览读取必须能独立完成，不被这个
        # 尚未完成的读取用一个全局序号误杀。
        held: list = []
        self.page.route(
            f"**/api/v1/projects/{self.projects['Alpha']}/assets/{asset_id}/tokens/document",
            lambda route: held.append(route),
        )
        self.page.click("#asset-design-system")
        expect(self.page.locator("#tokens-panel")).to_be_visible()
        self._wait_for(lambda: held, "the held tokens document")
        seen_preview = self._watch_responses("/tokens/preview")
        self.page.click("#tokens-preview-refresh")
        self._settle_response(seen_preview, "the tokens preview")
        expect(self.page.locator("#tokens-preview-note")).to_contain_text(
            "样例由同一份 token 解析结果渲染"
        )

        # 释放被扣住的文档读取：它也应成立，前一个族的完成不作废它。
        seen_document = self._watch_responses("/tokens/document")
        held[0].continue_()
        self._settle_response(seen_document, "the tokens document")
        expect(self.page.locator("#tokens-document")).not_to_have_value("")
        expect(self.page.locator("#tokens-validation")).to_contain_text("校验通过")
        expect(self.page.locator("#tokens-affected")).not_to_be_empty()
        expect(self.page.locator("#tokens-preview-note")).to_contain_text(
            "样例由同一份 token 解析结果渲染"
        )

    # -- A6：在途写入保留原目标 --------------------------------------------

    def test_an_in_flight_document_save_does_not_write_into_the_new_project(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.click("#create-component")
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#document-validation")).to_contain_text("校验通过")
        alpha_component = next(
            row
            for row in self.h.runtime.store.project_assets(alpha)
            if row["kind"] == "component"
        )["asset_id"]
        definition = json.loads(self.page.input_value("#document-text"))
        definition["description"] = "Alpha 已保存"
        self.page.fill("#document-text", json.dumps(definition, ensure_ascii=False))

        held: list = []

        def hold_update(route):
            response = route.fetch()
            held.append((route, response))

        self.page.route(
            f"**/api/v1/projects/{alpha}/actions/assets/*/component-update",
            hold_update,
        )
        self.page.click("#document-save")
        self._wait_for(lambda: held, "the in-flight Alpha document save")

        # Alpha 的应答仍被扣住时切到 Beta，并打开 Beta 自己的组件文档。
        self._open_project("Beta")
        expect(self.page.locator("#document-panel")).to_be_hidden()
        self._open_capability("Beta", "assets")
        self.page.click("#create-component")
        expect(self.page.locator("#document-validation")).to_contain_text("校验通过")
        # 先等 Beta 自己的文档读取落地再取值；编辑器文本由 loadDocument 写成
        # 格式化 JSON，而仍在途的编辑是本页输入给 Alpha 的紧凑文本。
        expect(self.page.locator("#document-text")).to_have_value(
            re.compile(r"^\{\n")
        )
        expect(self.page.locator("#document-status")).to_contain_text("文档来自草稿")
        beta_text = self.page.input_value("#document-text")
        beta_status = self.page.inner_text("#document-status")

        route, response = held[0]
        seen = self._watch_responses("/component-update")
        route.fulfill(response=response)
        self._settle_response(seen, "the late Alpha save response")
        # Alpha 的结果属于 Alpha：Beta 的文档保持不变。
        expect(self.page.locator("#document-panel")).to_be_visible()
        self.assertEqual(self.page.input_value("#document-text"), beta_text)
        self.assertEqual(self.page.inner_text("#document-status"), beta_status)
        expect(self.page.locator("#document-error")).to_be_hidden()

        # 写入确实在服务端完成，重新打开 Alpha 能看到；本页从未声称它被取消。
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/assets/{alpha_component}/document/component",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertEqual(stored.json["definition"]["description"], "Alpha 已保存")

        self._open_project("Alpha")
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        self.page.locator(".asset-item .asset-select").click()
        self.page.click("#asset-open-document")
        expect(self.page.locator("#document-text")).to_have_value(
            re.compile("Alpha 已保存")
        )

    # -- A7：Alpha 的上下文不会变成 Beta 的上下文 --------------------------

    def test_a_context_from_another_project_is_not_shown_or_submitted(
        self,
    ) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.locator(".canvas-node").first.click()
        self.page.click("#context-build")
        expect(self.page.locator("#context-state")).to_contain_text("草稿")
        self.page.click("#context-confirm")
        expect(self.page.locator("#context-state")).to_contain_text("已确认")
        selection_id = self.page.inner_text("#context-state").split(" ")[1]
        self.assertTrue(selection_id)

        # 设置面板先遮住画布，使上下文的所有者不再可见；切到 Beta 后它仍
        # 不能变成 Beta 的当前上下文。这里证明拦截不是靠“画布面板可见时
        # 顺手清理”。
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-panel")).to_be_visible()
        self._open_project("Beta")
        expect(self.page.locator("#settings-panel")).to_be_visible()
        self._open_capability("Beta", "work")
        note = self.page.locator("#work-context-note")
        expect(note).to_contain_text("还没有上下文选择")
        self.assertNotIn(selection_id, note.inner_text())

        sent: list = []
        self.page.on(
            "request",
            lambda request: sent.append(request)
            if request.method == "POST"
            and f"/projects/{beta}/actions/requests" in request.url
            else None,
        )
        self.page.fill("#work-title", "Beta 任务")
        self.page.fill("#work-goal", "不携带 Alpha 的上下文")
        self.page.click("#work-create")
        expect(self.page.locator("#work-error")).to_be_visible()
        expect(self.page.locator("#work-error")).to_contain_text("上下文")
        self.assertEqual(sent, [])

    # -- 预检修复：会话与项目权限的区分 ------------------------------------

    def test_a_project_scope_denial_keeps_the_session_and_a_local_error(
        self,
    ) -> None:
        self._register("Alpha", scopes=("read",))
        self._open_page()
        self._open_capability("Alpha", "assets")
        # 只读项目的写入拒绝也是 401；它不是会话离开。
        self.page.click("#create-page")
        expect(self.page.locator("#assets-error")).to_be_visible()
        expect(self.page.locator("#assets-error")).to_contain_text("unauthorized")
        expect(self.page.locator("#session-error")).to_be_hidden()
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#document-panel")).to_be_hidden()

    def test_an_invalidated_session_from_a_project_action_closes_the_page(
        self,
    ) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self._make_a_dirty_draft()
        self.page.unroute(self.COMMANDS)

        # 服务端撤销仍未到期的真实会话；项目级 401 不是权限拒绝。
        self.h.runtime.session.close()
        self.page.click("#canvas-retry")
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#session-error")).to_be_focused()
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#project-panel")).to_be_hidden()
        self.assertTrue(self._leave_page_is_blocked())

        # 已判定失效的页面不会再用旧 token 提交隐藏的重试入口。
        before = len(self.command_requests)
        self.page.evaluate("() => document.querySelector('#canvas-retry').click()")
        self._settle()
        self.assertEqual(len(self.command_requests), before)

    # -- A1/R2：确认丢弃后 open 失败仍保留可重试草稿 ------------------------

    def test_a_failed_open_keeps_the_discarded_draft_retryable(self) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        self.page.route(
            f"**/api/v1/projects/{beta}/actions/open",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)

        # open 失败：本页仍停在 Alpha，草稿还在内存里并可重试；没有谎称
        # 已保存或已丢弃。
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#list-error")).to_contain_text("切换项目失败")
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(self._server_current(), alpha)

        # 失败不消耗草稿：下一次切换会先真正提交它，然后才切到 Beta。
        self.page.unroute(f"**/api/v1/projects/{beta}/actions/open")
        self.page.unroute(self.COMMANDS)
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.assertFalse(self._leave_page_is_blocked())
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/canvases/{canvas_id}",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertEqual(len(stored.json["document"]["boards"]), 2)

    # -- R2：画布 reload/select 不能绕过草稿结算 ---------------------------

    def test_canvas_reload_and_select_ask_before_dropping_the_draft(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("X 画布")
        second = self._create_second_canvas(first)
        seen_first = self._watch_responses(f"/canvases/{first}")
        self.page.select_option("#canvas-select", first)
        self._settle_response(seen_first, "the first canvas reload")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self._make_a_dirty_draft()

        # 重新载入会丢弃尚未提交的编辑，必须先确认。
        self.page.click("#canvas-reload")
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-select")).to_have_value(first)

        # 同一项目的换画布入口遵循同一条规则；取消后选择回到当前画布。
        self.page.select_option("#canvas-select", second)
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-select")).to_have_value(first)
        self.assertTrue(self._leave_page_is_blocked())

        # 明确丢弃后才释放草稿；服务端列表重新读取后画布仍可用。
        self.page.select_option("#canvas-select", second)
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        expect(self.page.locator("#canvas-retry")).to_be_hidden()
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        self.assertFalse(self._leave_page_is_blocked())

        # 从 rail 重开同一项目的画布也是重新载入，不能绕过确认。
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.page.click("#ws-canvas")
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.page.click("#ws-canvas")
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        expect(self.page.locator("#canvas-retry")).to_be_hidden()

    # -- R5/A6：旧编辑器缓冲不能写给新目标 --------------------------------

    def test_a_document_target_switch_cannot_save_the_old_buffer(self) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.click("#create-page")
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#document-text")).not_to_have_value("")
        marker = self.page.input_value("#document-text").replace(
            '"标题"', '"Alpha 标记"', 1
        )
        self.assertIn("Alpha 标记", marker)
        self.page.fill("#document-text", marker)
        self.page.click("#document-close")
        expect(self.page.locator("#assets-panel")).to_be_visible()

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/*/document/page",
            lambda route: held.append(route),
        )
        updates: list = []
        self.page.on(
            "request",
            lambda request: updates.append(request.url)
            if request.method == "POST" and "-update" in request.url
            else None,
        )
        self.page.click("#create-page")
        self._wait_for(lambda: held, "the held second page document")
        # 新目标读取完成前，旧文本不得留在可保存的编辑器里。
        expect(self.page.locator("#document-text")).to_have_value("")
        expect(self.page.locator("#document-save")).to_be_disabled()
        self.page.evaluate(
            "() => document.querySelector('#document-save').click()"
        )
        self._settle()
        self.assertEqual(updates, [])

        page_id = held[0].request.url.split("/assets/")[1].split("/")[0]
        seen = self._watch_responses("/document/page")
        held[0].continue_()
        self._settle_response(seen, "the second page document")
        expect(self.page.locator("#document-save")).to_be_enabled()
        expect(self.page.locator("#document-text")).not_to_have_value("")
        self.assertNotIn(
            "Alpha 标记", self.page.input_value("#document-text")
        )
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/assets/{page_id}/document/page",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertNotIn("Alpha 标记", json.dumps(stored.json, ensure_ascii=False))

    def test_a_tokens_target_switch_cannot_save_the_old_buffer(self) -> None:
        alpha = self._register("Alpha")
        first = self._import(
            "Alpha",
            "tokens/first.json",
            json.dumps({"color": {"brand": "#111111"}}, ensure_ascii=False),
        )
        second = self._import(
            "Alpha",
            "tokens/second.json",
            json.dumps({"color": {"brand": "#222222"}}, ensure_ascii=False),
        )
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.select_option("#assets-kind", "tokens")
        self.page.click("#assets-search-button")
        expect(self.page.locator(".asset-item")).to_have_count(2)
        self.page.locator(
            ".asset-item", has_text=first["name"]
        ).locator(".asset-select").click()
        expect(self.page.locator("#asset-detail-heading")).to_have_text(first["name"])
        self.page.click("#asset-design-system")
        expect(self.page.locator("#tokens-document")).to_have_value(
            re.compile("#111111")
        )
        self.page.click("#tokens-close")
        expect(self.page.locator("#assets-panel")).to_be_visible()

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/{second['assetId']}/tokens/document",
            lambda route: held.append(route),
        )
        updates: list = []
        self.page.on(
            "request",
            lambda request: updates.append(request.url)
            if request.method == "POST" and "tokens-update" in request.url
            else None,
        )
        self.page.locator(
            ".asset-item", has_text=second["name"]
        ).locator(".asset-select").click()
        expect(self.page.locator("#asset-detail-heading")).to_have_text(
            second["name"]
        )
        self.page.click("#asset-design-system")
        self._wait_for(lambda: held, "the held second tokens document")
        expect(self.page.locator("#tokens-document")).to_have_value("")
        expect(self.page.locator("#tokens-save")).to_be_disabled()
        self.page.evaluate(
            "() => document.querySelector('#tokens-save').click()"
        )
        self._settle()
        self.assertEqual(updates, [])

        seen = self._watch_responses("/tokens/document")
        held[0].continue_()
        self._settle_response(seen, "the second tokens document")
        expect(self.page.locator("#tokens-save")).to_be_enabled()
        expect(self.page.locator("#tokens-document")).to_have_value(
            re.compile("#222222")
        )
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/assets/{second['assetId']}/tokens/document",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertIn("#222222", stored.json["text"])

    # -- 回归：非 401 的实例渲染失败要显示局部错误 ------------------------

    def test_a_failed_instance_render_shows_the_local_error(self) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.click("#create-component")
        expect(self.page.locator("#document-validation")).to_contain_text("校验通过")
        errors: list = []
        self.page.on("pageerror", lambda error: errors.append(str(error)))
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/*/document/instance*",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        self.page.click("#instance-render")
        expect(self.page.locator("#document-error")).to_be_visible()
        expect(self.page.locator("#document-error")).to_contain_text(
            "渲染组件样例失败"
        )
        self._settle()
        self.assertEqual(errors, [])

    # -- R3/R4：被文档遮住的父资产面板仍能完成合法刷新 --------------------

    def test_closing_a_document_returns_to_a_refreshed_assets_parent(self) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.click("#create-page")
        expect(self.page.locator("#document-panel")).to_be_visible()
        seen = self._watch_responses(f"/projects/{alpha}/assets")
        self.page.click("#document-publish")
        expect(self.page.locator("#document-status")).to_contain_text(
            "已发布第 1 次修订"
        )
        self._settle_response(seen, "the post-publish asset refresh")
        seen.clear()
        self.page.fill("#distill-nodes", "title")
        self.page.click("#distill-button")
        expect(self.page.locator("#distill-result")).to_contain_text("候选")
        self._settle_response(seen, "the hidden parent asset refresh")

        # 关闭文档回到父面板：列表已经是最新事实，不需要维护者再次检索。
        self.page.click("#document-close")
        expect(self.page.locator("#assets-panel")).to_be_visible()
        expect(self.page.locator(".asset-item")).to_have_count(2)

    def test_an_asset_preview_cannot_paint_over_a_new_selection(self) -> None:
        alpha = self._register("Alpha")
        self._import("Alpha", "first.md", "# First\n")
        self._import("Alpha", "second.md", "# Second\n")
        self._open_page()
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(2)
        first = self.page.locator(".asset-item").nth(0)
        second = self.page.locator(".asset-item").nth(1)
        first_id = first.get_attribute("data-asset-id")
        second_name = second.locator(".asset-name").inner_text()
        first.locator(".asset-select").click()
        expect(self.page.locator("#asset-detail")).to_be_visible()

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/{first_id}/preview",
            lambda route: held.append(route),
        )
        self.page.click("#asset-preview-static")
        self._wait_for(lambda: held, "the held first preview")
        second.locator(".asset-select").click()
        expect(self.page.locator("#asset-detail-heading")).to_have_text(second_name)

        seen = self._watch_responses(f"/assets/{first_id}/preview")
        held[0].continue_()
        self._settle_response(seen, "the late first preview")
        expect(self.page.locator("#asset-detail-heading")).to_have_text(second_name)
        expect(self.page.locator("#asset-preview-note")).to_have_text(
            "预览在独立回环来源运行：不带会话凭证、不能访问管理 API 或外网。"
        )
        expect(self.page.locator("#asset-preview-frame")).to_be_hidden()

    def test_a_lifecycle_reference_report_cannot_paint_over_a_new_selection(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        first = self._import("Alpha", "first.md", "# First\n")
        second = self._import("Alpha", "second.md", "# Second\n")
        self._open_page()
        self._open_capability("Alpha", "life")
        expect(self.page.locator("#life-list button")).to_have_count(2)
        self.page.locator(
            "#life-list button", has_text=first["name"]
        ).click()
        expect(self.page.locator("#life-detail")).to_be_visible()

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/{first['assetId']}/references",
            lambda route: held.append(route),
        )
        self.page.click("#life-references")
        self._wait_for(lambda: held, "the held first references")
        self.page.locator(
            "#life-list button", has_text=second["name"]
        ).click()
        expect(self.page.locator("#life-detail-name")).to_have_text(second["name"])
        expect(self.page.locator("#life-refs-note")).to_have_text("")

        seen = self._watch_responses("/references")
        held[0].continue_()
        self._settle_response(seen, "the late first references")
        expect(self.page.locator("#life-detail-name")).to_have_text(second["name"])
        expect(self.page.locator("#life-refs-note")).to_have_text("")
        expect(self.page.locator("#life-refs")).to_be_empty()

    # -- R1/R2：open 已成功但草稿尚未收敛时不得打开目标面板 ----------------

    def test_a_blocked_open_does_not_open_the_target_panel(self) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")

        held: list = []

        def hold_open(route):
            response = route.fetch()
            held.append((route, response))

        self.page.route(
            f"**/api/v1/projects/{beta}/actions/open", hold_open
        )
        self._refuse_canvas_commands()
        row_action(self._row("Beta"), "canvas").click()
        self._wait_for(lambda: held, "the in-flight open")
        # open 在途时 Alpha 新增编辑；open 成功后草稿仍无法提交。
        self.page.click("#canvas-board-add")

        route, response = held[0]
        seen = self._watch_responses(f"/projects/{beta}/actions/open")
        route.fulfill(response=response)
        self._settle_response(seen, "the open reply")
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-heading")).to_contain_text("Alpha")
        expect(self.page.locator("#list-error")).to_contain_text("未收敛")
        expect(self.page.locator("#list-error")).to_contain_text("Beta")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertEqual(self._server_current(), beta)

        # 重试保存后本页才收敛到 Beta；草稿确实落在 Alpha。
        self.page.unroute(self.COMMANDS)
        self.page.click("#canvas-retry")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/canvases/{canvas_id}",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertEqual(len(stored.json["document"]["boards"]), 2)

    # -- R5：同项目换画布后，后续节点命令不能落到新画布 -------------------

    def test_a_canvas_change_does_not_place_the_old_board_into_the_new_canvas(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        asset = self._import("Alpha", "asset.md", "# Asset\n")
        published = self.h.asset_action(alpha, asset["assetId"], "publish")
        assert published.status == 200, published.text
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("X 画布")
        second = self._create_second_canvas(first)
        seen_first = self._watch_responses(f"/canvases/{first}")
        self.page.select_option("#canvas-select", first)
        self._settle_response(seen_first, "the first canvas reload")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self.page.click("#ws-assets")
        expect(self.page.locator("#assets-panel")).to_be_visible()
        self.page.locator(".asset-item .asset-select").first.click()
        expect(self.page.locator("#asset-detail")).to_be_visible()

        held: list = []

        def hold_instance(route):
            response = route.fetch()
            held.append((route, response))

        self.page.route(
            f"**/api/v1/projects/{alpha}/actions/instances", hold_instance
        )
        self.command_requests.clear()
        self.page.click("#asset-into-canvas")
        self._wait_for(lambda: held, "the in-flight instance creation")
        assert held[0][1].status == 200, held[0][1].text
        seen_canvas = self._watch_responses(f"/canvases/{second}")
        self.page.select_option("#canvas-select", second)
        self._settle_response(seen_canvas, "the second canvas load")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")

        route, response = held[0]
        seen = self._watch_responses("/actions/instances")
        route.fulfill(response=response)
        self._settle_response(seen, "the instance reply")
        # 防抖若把 X 的 boardId 排进 Y，这里会看到命令请求；给足 500 ms
        # 防抖加余量，而不是用 150/200 ms 猜。
        self.page.wait_for_timeout(1200)
        self.assertEqual(
            self.command_requests,
            [],
            msg={"first": first, "second": second,
                 "urls": [request.url for request in self.command_requests]},
        )
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/canvases/{second}",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertEqual(len(stored.json["document"]["boards"]), 1)
        self.assertEqual(len(stored.json["document"]["boards"][0]["nodes"]), 1)
        instances = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/instances",
            token=self.h.token,
        ).json["instances"]
        self.assertEqual(len(instances), 1)
        expect(self.page.locator("#canvas-select")).to_have_value(second)

    # -- R1：慢列表快照不能回退一次显式切换 --------------------------------

    def test_a_slow_project_list_cannot_undo_an_explicit_switch(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        expect(self.page.locator("#project-rows tr")).to_have_count(2)
        held: list = []

        def hold_snapshot(route):
            response = route.fetch()
            held.append((route, response))

        self.page.route("**/api/v1/projects", hold_snapshot)
        self.page.click("#refresh-button")
        self._wait_for(lambda: held, "the held project list")
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")

        # 这次列表读取在切换之前取快照；它迟到不能把当前项目退回快照里的值。
        seen = self._watch_responses("/api/v1/projects")
        route, response = held[0]
        route.fulfill(response=response)
        self._settle_response(seen, "the stale project list")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(
            self._row("Beta").locator(".current-flag")
        ).to_be_visible()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(self._server_current(), beta)

    # -- R7：会话终态禁止重开设置与迟到拒绝 --------------------------------

    def _fail_the_session(self) -> None:
        self.page.route(
            "**/api/v1/projects",
            lambda route: route.fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            ),
        )
        seen = self._watch_responses("/api/v1/projects")
        self.page.click("#refresh-button")
        self._settle_response(seen, "the session failure")
        expect(self.page.locator("#session-error")).to_be_visible()

    def test_a_failed_session_cannot_reopen_settings(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._fail_the_session()
        statuses: list = []
        self.page.on(
            "request",
            lambda request: statuses.append(request.url)
            if "/api/v1/status" in request.url
            else None,
        )

        # 设置入口不再用旧 token 打开认证表面，也不发状态读取。
        self.page.click("#settings-open")
        self._settle()
        expect(self.page.locator("#settings-panel")).to_be_hidden()
        expect(self.page.locator("#session-error")).to_be_focused()
        self.assertEqual(statuses, [])

    def test_a_failed_session_cancels_a_scheduled_reject(self) -> None:
        alpha = self._register("Alpha")
        file = self.directories["Alpha"] / "index.html"
        file.write_text("<h1>hello</h1>\n", encoding="utf-8")
        proposal = self.h.create_proposal(
            alpha,
            [
                {
                    "path": "index.html",
                    "operation": "update",
                    "content": "<h1>changed</h1>\n",
                    "baseHash": "sha256:"
                    + hashlib.sha256(file.read_bytes()).hexdigest(),
                }
            ],
        )
        assert proposal.status == 200, proposal.text
        self._open_page()
        self._open_capability("Alpha", "proposals")
        expect(self.page.locator(".proposal-item")).to_have_count(1)
        self.page.locator(".proposal-item .reject-button").click()
        expect(self.page.locator("#proposals-undo")).to_be_visible()
        rejects: list = []
        self.page.on(
            "request",
            lambda request: rejects.append(request.url)
            if request.method == "POST" and "/reject" in request.url
            else None,
        )

        self._fail_the_session()
        expect(self.page.locator("#proposals-panel")).to_be_hidden()
        expect(self.page.locator("#proposals-undo")).to_be_hidden()

        # 已排程的 5 秒拒绝属于死掉的会话，不能迟到发出。
        self.page.wait_for_timeout(5400)
        self.assertEqual(rejects, [])

    def test_a_blocked_conflict_points_at_the_fork_not_a_missing_retry(
        self,
    ) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=409,
                json={"error": {"message": "conflict", "code": "conflict"}},
            ),
        )
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        expect(self.page.locator("#canvas-retry")).to_be_hidden()

        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self._refresh_and_wait()
        error = self.page.locator("#list-error")
        expect(error).to_contain_text("未收敛")
        expect(error).to_contain_text("另存分支")
        expect(error).not_to_contain_text("重试保存")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        expect(self.page.locator("#canvas-retry")).to_be_hidden()
        self.assertEqual(self._server_current(), beta)

    # -- 新建画布同样不能绕过草稿结算 --------------------------------------

    def test_creating_a_canvas_settles_the_draft_before_replacing_the_view(
        self,
    ) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("X 画布")
        self._make_a_dirty_draft()

        # 拒绝丢弃时仍停在原画布，草稿可重试，也没有第二张画布。
        self.page.fill("#canvas-name", "Y 画布")
        self.page.click("#canvas-create")
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-select")).to_have_value(first)
        expect(self.page.locator("#canvas-select option")).to_have_count(1)

        # 接受丢弃后才新建；旧队列与离页警告一起释放。
        self.page.click("#canvas-create")
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#canvas-select option")).to_have_count(2)
        expect(self.page.locator("#canvas-retry")).to_be_hidden()
        self.assertFalse(self._leave_page_is_blocked())

    def test_forking_a_conflicting_draft_clears_the_old_queue(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("X 画布")
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=409,
                json={"error": {"message": "conflict", "code": "conflict"}},
            ),
        )
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")

        self.page.click("#canvas-fork")
        answer_dialog(self.page, "Y 分支")
        expect(self.page.locator("#canvas-select option")).to_have_count(2)
        # 冲突草稿已随另存落地：旧队列不能再借重试入口发出去。
        self.assertFalse(self._leave_page_is_blocked())
        before = len(self.command_requests)
        self.page.evaluate("() => document.querySelector('#canvas-retry').click()")
        self._settle()
        self.assertEqual(len(self.command_requests), before)

    def test_a_snapshot_refuses_to_skip_unsaved_canvas_edits(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("X 画布")
        self._make_a_dirty_draft()

        snapshots = self._watch_responses("/snapshots")
        self.page.click("#snapshot-create")
        expect(self.page.locator("#canvas-error")).to_contain_text("尚未保存")
        self._settle()
        # 固定快照没有绕过草稿去拍一张缺了编辑的画布。
        self.assertEqual(snapshots, [])
        expect(self.page.locator("#canvas-retry")).to_be_visible()

    # -- 同目标重载失败仍保留可保存的编辑 --------------------------------

    def test_a_failed_document_reload_keeps_the_editable_buffer(self) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.click("#create-page")
        expect(self.page.locator("#document-text")).not_to_have_value("")
        marker = self.page.input_value("#document-text").replace(
            '"标题"', '"Alpha 标记"', 1
        )
        self.assertIn("Alpha 标记", marker)
        self.page.fill("#document-text", marker)

        self.page.route(
            f"**/api/v1/projects/{alpha}/assets/*/document/page",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        self.page.click("#document-reload")
        expect(self.page.locator("#document-error")).to_be_visible()
        # 读取失败不是丢弃：同一目标的编辑器仍可编辑并提交。
        expect(self.page.locator("#document-text")).to_have_value(marker)
        expect(self.page.locator("#document-save")).to_be_enabled()
        expect(self.page.locator("#document-status")).to_have_text("")

        self.page.unroute(f"**/api/v1/projects/{alpha}/assets/*/document/page")
        self.page.click("#document-save")
        expect(self.page.locator("#document-status")).to_contain_text("草稿已保存")
        listed = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/assets",
            token=self.h.token,
        )
        asset_id = listed.json["assets"][0]["assetId"]
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/assets/{asset_id}/document/page",
            token=self.h.token,
        )
        self.assertIn("Alpha 标记", json.dumps(stored.json, ensure_ascii=False))

    # -- S01/S02：并发显式打开与服务端收敛结果 -----------------------------

    def _hold_open_replies(self) -> list:
        """扣住每一次显式打开的回包；服务端请求已真实执行。"""
        held: list = []

        def hold_open(route) -> None:
            response = route.fetch()
            held.append((route, response))

        self.page.route("**/api/v1/projects/*/actions/open", hold_open)
        return held

    def test_a_late_open_reply_cannot_undo_a_newer_open(self) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        expect(self.page.locator("#project-rows tr")).to_have_count(2)
        held = self._hold_open_replies()

        # 先发 Alpha、后发 Beta；服务端依次处理，Beta 的应答先被应用。
        self._row("Alpha").locator(".open-button").click()
        self._wait_for(lambda: len(held) == 1, "the held Alpha open")
        self._row("Beta").locator(".open-button").click()
        self._wait_for(lambda: len(held) == 2, "the held Beta open")
        held[1][0].fulfill(response=held[1][1])
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")

        # Alpha 的回包携带它处理时刻的旧总览。它迟到后，本页不能退回 Alpha；
        # 服务端仍是权威，页面重新读取它现在的当前项目。
        overview_reads: list = []
        self.page.on(
            "response",
            lambda response: overview_reads.append(response)
            if response.request.method == "GET"
            and response.url == self.origin + "/api/v1/projects"
            else None,
        )
        seen = self._watch_responses(f"/projects/{alpha}/actions/open")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale Alpha open reply")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        self._wait_for(
            lambda: overview_reads, "the server overview re-read after the stale open"
        )
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#live")).to_have_text("当前项目已切换到 Beta。")
        expect(self.page.locator("#workspace-welcome")).to_be_hidden()
        self.assertEqual(self._server_current(), beta)

    def test_a_late_open_reply_cannot_undo_a_newer_project_refresh(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        gamma = self._register("Gamma")
        self._open_page()
        expect(self.page.locator("#project-rows tr")).to_have_count(3)
        self._open_project("Alpha")
        held = self._hold_open_replies()
        open_requests: list = []
        self.page.on(
            "request",
            lambda request: open_requests.append(request)
            if request.method == "POST" and request.url.endswith("/actions/open")
            else None,
        )

        row_action(self._row("Beta"), "canvas").click()
        self._wait_for(lambda: held, "the held Beta open")
        self.assertEqual(held[0][1].json()["result"]["currentProjectId"], beta)
        self.assertEqual(self._server_current(), beta)
        opened = self.h.action(gamma, "open", expected_counter=0)
        self.assertEqual(opened.status, 200)
        self._refresh_and_wait()
        expect(self.page.locator("#workspace-title")).to_have_text("Gamma")
        self.assertEqual(self._server_current(), gamma)

        overview_reads: list = []
        self.page.on(
            "response",
            lambda response: overview_reads.append(response)
            if response.request.method == "GET"
            and response.url == self.origin + "/api/v1/projects"
            else None,
        )
        seen = self._watch_responses(f"/projects/{beta}/actions/open")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the late Beta open after the Gamma refresh")
        expect(self.page.locator("#workspace-title")).to_have_text("Gamma")
        self._settle_response(overview_reads, "the overview re-read after the late open")
        expect(self.page.locator("#workspace-title")).to_have_text("Gamma")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(self._server_current(), gamma)
        self.assertEqual(len(open_requests), 1)

    def test_refreshing_to_the_open_target_keeps_its_panel_entry(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        expect(self.page.locator("#project-rows tr")).to_have_count(2)
        self._open_project("Alpha")
        held = self._hold_open_replies()

        row_action(self._row("Beta"), "canvas").click()
        self._wait_for(lambda: held, "the held Beta open")
        self.assertEqual(self._server_current(), beta)
        self._refresh_and_wait()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()

        seen = self._watch_responses(f"/projects/{beta}/actions/open")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the Beta open after its own project refresh")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-heading")).to_have_text("画布 · Beta")
        expect(self.page.locator("#live")).to_have_text("已打开画布。")
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(self._server_current(), beta)

    def test_a_late_failed_open_cannot_paint_the_newer_switch(self) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        held = self._hold_open_replies()
        self._row("Alpha").locator(".open-button").click()
        self._wait_for(lambda: len(held) == 1, "the held Alpha open")
        self._row("Beta").locator(".open-button").click()
        self._wait_for(lambda: len(held) == 2, "the held Beta open")
        held[1][0].fulfill(response=held[1][1])
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")

        # 旧打开的失败也属于旧导航：它不能把错误画到已经切到 Beta 的页面。
        seen = self._watch_responses(f"/projects/{alpha}/actions/open")
        held[0][0].fulfill(
            status=500,
            json={"error": {"message": "boom", "code": "internal"}},
        )
        self._settle_response(seen, "the stale Alpha open failure")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#live")).to_have_text("当前项目已切换到 Beta。")
        self.assertEqual(self._server_current(), beta)

    def test_an_open_that_converges_to_no_project_opens_no_panel(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        held: list = []

        def hold_open(route) -> None:
            response = route.fetch()
            held.append((route, response))

        self.page.route(f"**/api/v1/projects/{beta}/actions/open", hold_open)
        row_action(self._row("Beta"), "canvas").click()
        self._wait_for(lambda: held, "the in-flight open")

        # 目标项目在回包应用前被移除；服务端自己的总览现在没有当前项目。
        # 这里把回包主体换成移除后的真实总览，正是并发移除时服务端会
        # 读到的事实（打开处理与总览读取都不是长期事务）。
        target = self.h.project_target(beta)
        removed = self.h.action(beta, "remove", expected_counter=target["counter"])
        assert removed.status == 200, removed.text
        overview = self.h.projects()
        self.assertIsNone(overview["currentProjectId"])
        body = {
            "result": {
                "projects": overview["projects"],
                "currentProjectId": overview["currentProjectId"],
                "removedProjects": overview["removedProjects"],
            },
            "counter": 0,
            "replayed": False,
        }
        seen = self._watch_responses(f"/projects/{beta}/actions/open")
        held[0][0].fulfill(status=200, json=body)
        self._settle_response(seen, "the open reply with no current project")

        # 本页收敛到“没有当前项目”，不再为请求时的项目开一个幽灵面板。
        expect(self.page.locator("#workspace-header")).to_be_hidden()
        expect(self.page.locator("#workspace-overview")).to_be_hidden()
        expect(self.page.locator("#workspace-welcome")).to_be_visible()
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self._settle()
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.assertIsNone(self._server_current())

    # -- S03/S04/S05：刷新期间的保存确认与阻塞出口 -------------------------

    def test_a_refresh_waits_for_the_in_flight_save_and_edits_after_it(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        # 让一次真实保存留在途：服务端已收到命令，队列因此暂时为空。
        # 只有第一份命令被扣住；其后排入的编辑照常提交。
        self.page.unroute(self.COMMANDS)
        held: list = []

        def hold_first_command(route) -> None:
            if held:
                route.continue_()
                return
            response = route.fetch()
            held.append((route, response))

        self.page.route(self.COMMANDS, hold_first_command)
        self.page.click("#canvas-retry")
        self._wait_for(lambda: held, "the in-flight save")

        # 保存未确认时服务端移到 Beta，本页刷新。旧实现会在队列为空的
        # 一刻进入假阻塞，并在保存成功后仍停在原项目。
        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        list_replies: list = []
        self.page.on(
            "response",
            lambda response: list_replies.append(response)
            if response.request.method == "GET"
            and response.url == self.origin + "/api/v1/projects"
            else None,
        )
        self.page.click("#refresh-button")
        self._wait_for(lambda: list_replies, "the project list reply")
        list_replies[0].finished()
        self._settle()

        # 刷新等待期间排入的新编辑也必须一起确认，不能被漏掉。
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存中")

        # 第一次保存确认后，本页继续提交期间的编辑，然后才收敛到 Beta。
        held[0][0].fulfill(response=held[0][1])
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#canvas-retry")).to_be_hidden()
        self.assertFalse(self._leave_page_is_blocked())
        self.assertEqual(self._server_current(), beta)
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.projects['Alpha']}/canvases/{canvas_id}",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertEqual(len(stored.json["document"]["boards"]), 3)

    def test_refresh_settles_a_same_length_queue_of_new_edits(self) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        self._make_a_dirty_draft()
        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self.page.unroute(self.COMMANDS)
        held: list = []

        def hold_first_save(route) -> None:
            if held:
                route.continue_()
                return
            response = route.fetch()
            held.append((route, response))

        self.page.route(self.COMMANDS, hold_first_save)
        self.page.click("#refresh-button")
        self._wait_for(lambda: held, "the save started by refresh")
        self.page.fill("#board-width", "1201")
        self.page.click("#board-resize")
        expect(self.page.locator("#board-width")).to_have_value("1201")
        held[0][0].fulfill(response=held[0][1])

        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.assertFalse(self._leave_page_is_blocked())
        self.assertEqual(self._server_current(), beta)
        stored = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/canvases/{canvas_id}",
            token=self.h.token,
        )
        assert stored.status == 200, stored.text
        self.assertEqual(stored.json["document"]["boards"][-1]["width"], 1201)

    def test_closing_a_blocked_draft_discards_and_reconverges(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self._refresh_and_wait()
        expect(self.page.locator("#list-error")).to_contain_text("未收敛")

        # 关闭会先尝试保存；保存仍失败，确认后就是明确丢弃。丢弃后必须
        # 重新读取服务端事实，而不是把旧的“未收敛”说明留在屏幕上。
        self.page.click("#canvas-close")
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertFalse(self._leave_page_is_blocked())
        self.assertEqual(self._server_current(), beta)

    def test_forking_a_blocked_conflict_reconverges(self) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=409,
                json={"error": {"message": "conflict", "code": "conflict"}},
            ),
        )
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")

        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self._refresh_and_wait()
        expect(self.page.locator("#list-error")).to_contain_text("未收敛")
        expect(self.page.locator("#canvas-fork")).to_be_visible()

        # 另存成功后草稿已经在服务端落地；本页必须重新读取真实当前项目，
        # 而不是继续展示已经失效的未收敛说明。
        self.page.click("#canvas-fork")
        answer_dialog(self.page, "Y 分支")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertEqual(self._server_current(), beta)
        canvases = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/canvases",
            token=self.h.token,
        )
        assert canvases.status == 200, canvases.text
        self.assertIn("Y 分支", [row["name"] for row in canvases.json["canvases"]])

    def test_an_unwritable_conflict_is_not_offered_or_sent_as_a_fork(self) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=409,
                json={"error": {"message": "conflict", "code": "conflict"}},
            ),
        )
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")

        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self._refresh_and_wait()
        # 项目仍可写时，另存分支是有效建议（正常对照）。
        expect(self.page.locator("#list-error")).to_contain_text("另存分支")

        # 源项目随后断开：已知不可写时，说明不再引导另存，点击也不发请求。
        self.directories["Alpha"].rmdir()
        self._refresh_and_wait()
        expect(self._row("Alpha").locator(".state-badge")).to_have_text("已断开")
        error = self.page.locator("#list-error")
        expect(error).to_contain_text("未收敛")
        expect(error).to_contain_text("不可写")
        expect(error).not_to_contain_text("另存分支")

        forks: list = []
        self.page.on(
            "request",
            lambda request: forks.append(request.url)
            if request.method == "POST" and request.url.endswith("/fork")
            else None,
        )
        self.page.click("#canvas-fork")
        self._settle()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#canvas-error")).to_contain_text("不可写")
        self.assertEqual(forks, [])
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())

    # -- S06：工作面板不显示旧项目详情 --------------------------------------

    def _create_work_request(self, name: str, title: str) -> str:
        """通过真实 API 建一个带已确认上下文的项目任务。"""
        project = self.projects[name]
        document = {
            "name": "任务画布",
            "boards": [
                {
                    "id": "b1",
                    "name": "首页",
                    "width": 1200,
                    "height": 800,
                    "nodes": [
                        {
                            "id": "n1",
                            "type": "text",
                            "children": [],
                            "props": {"text": "标题"},
                            "layout": {"x": 40, "y": 40, "width": 240, "height": 40, "z": 0},
                        }
                    ],
                    "flowEdges": [],
                    "scheme": None,
                }
            ],
        }
        created = http_request(
            self.h.runtime,
            f"/api/v1/projects/{project}/actions/canvases",
            method="POST",
            body={
                "operation": {
                    "operationId": f"op_t169_canvas_{name.lower()}",
                    "payload": {"action": "canvases"},
                },
                "name": "任务画布",
                "document": document,
            },
            token=self.h.token,
            origin=self.origin,
        )
        assert created.status == 200, created.text
        canvas_id = created.json["result"]["canvas"]["canvasId"]
        built = http_request(
            self.h.runtime,
            f"/api/v1/projects/{project}/actions/canvases/{canvas_id}/contexts",
            method="POST",
            body={
                "operation": {
                    "operationId": f"op_t169_context_{name.lower()}",
                    "payload": {"action": "contexts"},
                },
                "boardId": "b1",
                "nodeIds": ["n1"],
            },
            token=self.h.token,
            origin=self.origin,
        )
        assert built.status == 200, built.text
        selection = built.json["result"]
        confirmed = http_request(
            self.h.runtime,
            f"/api/v1/projects/{project}/actions/canvases/{canvas_id}/confirm",
            method="POST",
            body={
                "operation": {
                    "operationId": f"op_t169_confirm_{name.lower()}",
                    "payload": {"action": "confirm"},
                },
                "selectionId": selection["selectionId"],
                "digest": selection["digest"],
            },
            token=self.h.token,
            origin=self.origin,
        )
        assert confirmed.status == 200, confirmed.text
        request = http_request(
            self.h.runtime,
            f"/api/v1/projects/{project}/actions/requests",
            method="POST",
            body={
                "operation": {
                    "operationId": f"op_t169_request_{name.lower()}",
                    "payload": {"action": "requests", "title": title},
                },
                "title": title,
                "goal": "验证旧项目详情不会留在新项目面板",
                "targetStack": "static-html",
                "contextSelectionId": selection["selectionId"],
                "plan": {"reuse": [], "adapt": [], "new": []},
                "allowedActions": ["read-context", "propose-source"],
            },
            token=self.h.token,
            origin=self.origin,
        )
        assert request.status == 200, request.text
        return request.json["result"]["requestId"]

    def test_a_new_projects_work_panel_does_not_show_the_old_detail(self) -> None:
        self._register("Alpha")
        self._register("Beta")
        title = "Alpha 任务详情"
        self._create_work_request("Alpha", title)
        self._open_page()
        self._open_capability("Alpha", "work")
        expect(self.page.locator("#work-list button")).to_have_count(1)
        self.page.locator("#work-list button").first.click()
        expect(self.page.locator("#work-detail")).to_be_visible()
        expect(self.page.locator("#work-detail-heading")).to_have_text(title)

        # 切到 Beta 后重开任务面板：Beta 还没有任务，旧详情不能残留。
        self._open_project("Beta")
        self._open_capability("Beta", "work")
        expect(self.page.locator("#work-list")).to_contain_text("还没有任务请求")
        expect(self.page.locator("#work-detail")).to_be_hidden()

        # 正常对照：返回 Alpha 并选中任务，详情仍照常显示。
        self._open_project("Alpha")
        self._open_capability("Alpha", "work")
        self.page.locator("#work-list button").first.click()
        expect(self.page.locator("#work-detail")).to_be_visible()
        expect(self.page.locator("#work-detail-heading")).to_have_text(title)

    # -- S07：同画布改选/换画板/重开后的上下文代次 -------------------------

    def _api_canvas_with_two_nodes(self, name: str = "Alpha") -> str:
        """真实 API 建一张两个分离节点的画布，避免拖动/重叠干扰点选。"""
        project = self.projects[name]
        document = {
            "name": "双节点画布",
            "boards": [
                {
                    "id": "b1",
                    "name": "首页",
                    "width": 1200,
                    "height": 800,
                    "nodes": [
                        {
                            "id": "n_left",
                            "type": "text",
                            "children": [],
                            "props": {"text": "左"},
                            "layout": {"x": 40, "y": 40, "width": 200, "height": 40, "z": 0},
                        },
                        {
                            "id": "n_right",
                            "type": "text",
                            "children": [],
                            "props": {"text": "右"},
                            "layout": {"x": 400, "y": 40, "width": 200, "height": 40, "z": 1},
                        },
                    ],
                    "flowEdges": [],
                    "scheme": None,
                }
            ],
        }
        created = http_request(
            self.h.runtime,
            f"/api/v1/projects/{project}/actions/canvases",
            method="POST",
            body={
                "operation": {
                    "operationId": "op_t169_two_nodes_canvas",
                    "payload": {"action": "canvases"},
                },
                "name": document["name"],
                "document": document,
            },
            token=self.h.token,
            origin=self.origin,
        )
        assert created.status == 200, created.text
        return created.json["result"]["canvas"]["canvasId"]

    def _open_two_node_canvas(self) -> None:
        self._open_capability("Alpha", "canvas")
        expect(self.page.locator(".canvas-node")).to_have_count(2)

    def _add_board_and_wait(self) -> str:
        before = self.page.evaluate(
            "() => document.querySelector('#canvas-board').value"
        )
        self.page.click("#canvas-board-add")
        self.page.wait_for_function(
            """(value) => {
              const select = document.querySelector('#canvas-board');
              return select && select.options.length === 2 && select.value !== value;
            }""",
            arg=before,
        )
        return self.page.evaluate(
            "() => document.querySelector('#canvas-board').value"
        )

    def _hold_first(self, pattern: str) -> list:
        held: list = []

        def hold(route) -> None:
            if held:
                route.continue_()
                return
            response = route.fetch()
            held.append((route, response))

        self.page.route(pattern, hold)
        return held

    def test_a_late_context_build_cannot_replace_a_newer_selection(self) -> None:
        self._register("Alpha")
        self._api_canvas_with_two_nodes()
        self._open_page()
        self._open_two_node_canvas()
        self.page.locator('[data-node-id="n_left"]').click()
        held = self._hold_first("**/actions/canvases/*/contexts")
        self.page.click("#context-build")
        self._wait_for(lambda: held, "the held first context build")

        # 用户改选另一个对象：旧选择的应答到达时，操作上下文已经不是它。
        self.page.locator('[data-node-id="n_right"]').click()
        context = self.page.locator("#context-state")
        expect(context).to_have_text("还没有上下文选择。")
        seen = self._watch_responses("/contexts")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale context build after reselecting")
        expect(context).to_have_text("还没有上下文选择。")
        expect(self.page.locator("#context-error")).to_be_hidden()

        # 正常对照：光标下的新选择可以重新建立并确认。
        self.page.click("#context-build")
        expect(context).to_contain_text("草稿")
        self.page.click("#context-confirm")
        expect(context).to_contain_text("已确认")

    def test_a_late_context_build_cannot_replace_a_new_board(self) -> None:
        self._register("Alpha")
        self._api_canvas_with_two_nodes()
        self._open_page()
        self._open_two_node_canvas()
        self.page.locator('[data-node-id="n_left"]').click()
        held = self._hold_first("**/actions/canvases/*/contexts")
        self.page.click("#context-build")
        self._wait_for(lambda: held, "the held first context build")

        # 同一画布换到另一个画板就是另一个操作上下文。
        self._add_board_and_wait()
        context = self.page.locator("#context-state")
        expected = context.inner_text()
        seen = self._watch_responses("/contexts")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale context build after a board change")
        expect(context).to_have_text(expected)

    def test_a_late_context_build_cannot_reopen_into_a_closed_panel(self) -> None:
        self._register("Alpha")
        self._api_canvas_with_two_nodes()
        self._open_page()
        self._open_two_node_canvas()
        self.page.locator('[data-node-id="n_left"]').click()
        held = self._hold_first("**/actions/canvases/*/contexts")
        self.page.click("#context-build")
        self._wait_for(lambda: held, "the held context build")

        # 关闭再打开画布面板：旧面板代次的应答不能再写进新面板。
        self.page.click("#canvas-close")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self._open_capability("Alpha", "canvas")
        expect(self.page.locator("#canvas-save-state")).to_contain_text(
            "已载入服务端状态"
        )
        expect(self.page.locator(".canvas-node")).to_have_count(2)
        context = self.page.locator("#context-state")
        expect(context).to_have_text("还没有上下文选择。")
        seen = self._watch_responses("/contexts")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale context build after reopen")
        expect(context).to_have_text("还没有上下文选择。")

    def test_a_late_context_confirmation_cannot_replace_a_newer_selection(self) -> None:
        self._register("Alpha")
        self._api_canvas_with_two_nodes()
        self._open_page()
        self._open_two_node_canvas()
        self.page.locator('[data-node-id="n_left"]').click()
        self.page.click("#context-build")
        context = self.page.locator("#context-state")
        expect(context).to_contain_text("草稿")
        held = self._hold_first("**/actions/canvases/*/confirm")
        self.page.click("#context-confirm")
        self._wait_for(lambda: held, "the held first confirmation")

        # 确认在途时用户改选并建立新选择；旧确认不能把界面退回旧选择。
        self.page.locator('[data-node-id="n_right"]').click()
        built = self._watch_responses("/contexts")
        self.page.click("#context-build")
        self._settle_response(built, "the newer context build")
        expect(context).to_contain_text("草稿")
        newer = context.inner_text()
        seen = self._watch_responses("/confirm")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale context confirmation")
        expect(context).to_have_text(newer)
        expect(context).to_contain_text("草稿")

        # 新选择仍可正常确认。
        self.page.click("#context-confirm")
        expect(context).to_contain_text("已确认")
        self.assertIn(re.search(r"选择 (\S+)", newer).group(1), context.inner_text())

    # -- S08：画布快照预览的读取代次 ----------------------------------------

    SNAPSHOT_PREVIEW = re.compile(
        r"/api/v1/projects/[^/]+/canvases/[^/]+/snapshot\?"
    )

    def _canvas_with_two_boards(self) -> tuple[str, str, str]:
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        first_board = self.page.locator("#canvas-board option").nth(0).get_attribute(
            "value"
        )
        second_board = self._add_board_and_wait()
        self.assertNotEqual(first_board, second_board)
        self.page.select_option("#canvas-board", first_board)
        return canvas_id, first_board, second_board

    def test_a_late_snapshot_preview_cannot_paint_over_a_new_board(self) -> None:
        self._register("Alpha")
        self._open_page()
        _canvas_id, first_board, second_board = self._canvas_with_two_boards()
        self.page.select_option("#canvas-board", first_board)
        held = self._hold_first(self.SNAPSHOT_PREVIEW)
        self.page.click("#canvas-snapshot")
        self._wait_for(lambda: held, "the held snapshot preview")

        # 预览在途时换画板；旧画板的迟到成功不能写回新画板的预览区。
        self.page.select_option("#canvas-board", second_board)
        seen = self._watch_responses("/snapshot?")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale preview after a board change")
        expect(self.page.locator("#canvas-snapshot-frame")).to_be_hidden()
        expect(self.page.locator("#canvas-snapshot-note")).to_have_text("")
        expect(self.page.locator("#canvas-error")).to_be_hidden()

    def test_a_late_snapshot_preview_cannot_paint_over_a_newer_request(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._canvas_with_two_boards()
        first = self.page.evaluate(
            "() => document.querySelector('#canvas-board').value"
        )
        held = self._hold_first(self.SNAPSHOT_PREVIEW)
        self.page.click("#canvas-snapshot")
        self._wait_for(lambda: held, "the held first preview")

        # 画布内容变化后发起新的预览请求；旧请求的迟到成功与失败都不能
        # 改写更新请求已经显示的结果。
        self.page.locator(".canvas-node").first.click()
        self.page.click("#canvas-duplicate")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self.page.click("#canvas-snapshot")
        note = self.page.locator("#canvas-snapshot-note")
        expect(self.page.locator("#canvas-snapshot-frame")).to_be_visible()
        newer = note.inner_text()
        self.assertIn("画板", newer)
        self.assertEqual(
            self.page.evaluate("() => document.querySelector('#canvas-board').value"),
            first,
        )

        seen = self._watch_responses("/snapshot?")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale preview success")
        expect(note).to_have_text(newer)

        # 再来一次：更新的请求成功后，旧请求的迟到失败也不画错误。
        held2 = self._hold_first(self.SNAPSHOT_PREVIEW)
        self.page.click("#canvas-snapshot")
        self._wait_for(lambda: held2, "the held third preview")
        # 复制后的节点仍处于选中状态；再复制一次就产生新的画布内容。
        self.page.click("#canvas-duplicate")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        before = note.inner_text()
        self.page.click("#canvas-snapshot")
        expect(note).not_to_have_text(before)
        expect(self.page.locator("#canvas-snapshot-frame")).to_be_visible()
        newest = note.inner_text()
        seen_failure = self._watch_responses("/snapshot?")
        held2[0][0].fulfill(
            status=500,
            json={"error": {"message": "boom", "code": "internal"}},
        )
        self._settle_response(seen_failure, "the stale preview failure")
        expect(note).to_have_text(newest)
        expect(self.page.locator("#canvas-error")).to_be_hidden()

    def test_a_late_snapshot_preview_cannot_reopen_into_a_closed_panel(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._canvas_with_two_boards()
        held = self._hold_first(self.SNAPSHOT_PREVIEW)
        self.page.click("#canvas-snapshot")
        self._wait_for(lambda: held, "the held preview before close")
        self.page.click("#canvas-close")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()

        # 重新打开同一个项目同一个画布：旧面板代次的预览不能写回。
        self._open_capability("Alpha", "canvas")
        expect(self.page.locator("#canvas-snapshot-note")).to_have_text("")
        seen = self._watch_responses("/snapshot?")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the stale preview after close and reopen")
        expect(self.page.locator("#canvas-snapshot-frame")).to_be_hidden()
        expect(self.page.locator("#canvas-snapshot-note")).to_have_text("")

    def test_unrelated_reads_still_finish_while_a_preview_is_held(self) -> None:
        self._register("Alpha")
        self._open_page()
        self._canvas_with_two_boards()
        held = self._hold_first(self.SNAPSHOT_PREVIEW)
        self.page.click("#canvas-snapshot")
        self._wait_for(lambda: held, "the held preview")

        # 预览是独立读取族：画布重载不能被它拖住或误杀。
        self.page.click("#canvas-reload")
        expect(self.page.locator("#canvas-save-state")).to_contain_text(
            "已载入服务端状态"
        )
        seen = self._watch_responses("/snapshot?")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the preview after an unrelated reload")
        expect(self.page.locator("#canvas-snapshot-frame")).to_be_visible()
        expect(self.page.locator("#canvas-snapshot-note")).to_contain_text("画板")

    # -- S09：迟到的永久删除不清另一个项目的生命周期选择 -------------------

    def test_a_late_hard_delete_keeps_the_other_projects_lifecycle_selection(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        first = self._import("Alpha", "alpha.md", "# Alpha\n")
        second = self._import("Beta", "beta.md", "# Beta\n")
        self._open_page()
        self._open_capability("Alpha", "life")
        self.page.locator("#life-list button", has_text=first["name"]).click()
        expect(self.page.locator("#life-detail")).to_be_visible()
        self.page.click("#life-delete")
        expect(self.page.locator("#life-delete-confirm")).to_be_visible()

        # 删除已真实完成；应答仍在路上。
        held: list = []

        def hold_delete(route) -> None:
            response = route.fetch()
            held.append((route, response))

        self.page.route(
            f"**/api/v1/projects/{alpha}/actions/assets/{first['assetId']}/hard-delete",
            hold_delete,
        )
        self.page.click("#life-delete-confirm-button")
        self._wait_for(lambda: held, "the in-flight hard delete")
        self.assertIsNone(self.h.runtime.store.asset(first["assetId"]))

        # 用户已经在 Beta 选中另一个生命周期项。
        self._open_project("Beta")
        self._open_capability("Beta", "life")
        self.page.locator("#life-list button", has_text=second["name"]).click()
        expect(self.page.locator("#life-detail")).to_be_visible()
        expect(self.page.locator("#life-detail-name")).to_have_text(second["name"])

        # A 的旧完成链恢复执行，不能清掉 B 的详情与选择。
        seen = self._watch_responses("/hard-delete")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the late hard-delete reply")
        expect(self.page.locator("#life-detail")).to_be_visible()
        expect(self.page.locator("#life-detail-name")).to_have_text(second["name"])
        expect(self.page.locator("#life-archive")).to_be_visible()
        self.assertIsNotNone(self.h.runtime.store.asset(second["assetId"]))

        # 正常对照：同一项目里真正完成的删除仍清掉刚删除的详情。
        self.page.click("#life-delete")
        expect(self.page.locator("#life-delete-confirm")).to_be_visible()
        self.page.click("#life-delete-confirm-button")
        expect(self.page.locator("#life-detail")).to_be_hidden()
        self._wait_for(
            lambda: self.h.runtime.store.asset(second["assetId"]) is None,
            "the Beta asset deletion",
        )

    # -- S10：迟到的创建应答不替换已选画布与其草稿 -------------------------

    def test_a_late_canvas_creation_keeps_the_selected_canvas_and_its_draft(
        self,
    ) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("W 画布")
        second = self._create_second_canvas(first, "Y 画布")
        # 两段详情都以同一句“已载入服务端状态”收尾，选择控件的值也早于详情
        # 落地；用服务端真实的 board 身份确认目标画布已经呈现。
        boards = {}
        for canvas in (first, second):
            document = http_request(
                self.h.runtime,
                f"/api/v1/projects/{self.projects['Alpha']}/canvases/{canvas}",
                token=self.h.token,
            )
            assert document.status == 200, document.text
            boards[canvas] = document.json["document"]["boards"][0]["id"]

        # 回到 W，在 W 的视图上发起新建 X。
        self.page.select_option("#canvas-select", first)
        expect(self.page.locator("#canvas-board")).to_have_value(boards[first])
        expect(self.page.locator("#canvas-save-state")).to_contain_text(
            "已载入服务端状态"
        )
        held: list = []

        def hold_create(route) -> None:
            response = route.fetch()
            held.append((route, response))

        self.page.route(
            "**/api/v1/projects/*/actions/canvases", hold_create
        )
        self.page.fill("#canvas-name", "X 画布")
        self.page.click("#canvas-create")
        self._wait_for(lambda: held, "the in-flight canvas creation")
        self.assert_is_new_canvas_on_server("Alpha", "X 画布")

        # 创建在途时用户已切到 Y，并在 Y 上留下未确认的草稿。必须等 Y 的
        # 详情落地：公开画板仍是 W 时点击新建画板，命令会落向 W，随后被
        # Y 的载入清掉，草稿与重试入口都不再出现。
        self.page.select_option("#canvas-select", second)
        expect(self.page.locator("#canvas-board")).to_have_value(boards[second])
        expect(self.page.locator("#canvas-save-state")).to_contain_text(
            "已载入服务端状态"
        )
        self._make_a_dirty_draft()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")

        # X 的应答迟到：不能替换 Y，也不能清掉 Y 的草稿或改变选择。
        seen = self._watch_responses("/actions/canvases")
        held[0][0].fulfill(response=held[0][1])
        self._settle_response(seen, "the late canvas creation reply")
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())

        # 回到 X 时读取的是服务端真实创建结果。
        self.page.unroute(self.COMMANDS)
        self.page.click("#canvas-retry")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        expect(self.page.locator("#canvas-select option")).to_have_count(3)
        created = self.page.evaluate(
            """() => {
              const option = Array.from(
                document.querySelectorAll('#canvas-select option')
              ).find((row) => row.textContent.includes('X 画布'));
              return option ? option.value : '';
            }"""
        )
        self.assertTrue(created)
        self.page.select_option("#canvas-select", created)
        expect(self.page.locator("#canvas-select")).to_have_value(created)
        expect(self.page.locator(".canvas-node")).to_have_count(1)

    def assert_is_new_canvas_on_server(self, name: str, canvas_name: str) -> None:
        canvases = http_request(
            self.h.runtime,
            f"/api/v1/projects/{self.projects[name]}/canvases",
            token=self.h.token,
        )
        assert canvases.status == 200, canvases.text
        self.assertIn(canvas_name, [row["name"] for row in canvases.json["canvases"]])

    # -- S11：关闭等待期间会话失效，终态页面不再恢复入口 -------------------

    def test_a_session_failure_during_close_keeps_the_terminal_page_closed(
        self,
    ) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self._make_a_dirty_draft()

        # 关闭会先尝试保存；真实服务端判定会话失效，探活同样 401。
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            ),
        )
        self.page.route(
            "**/api/v1/status",
            lambda route: route.fulfill(
                status=401,
                json={"error": {"message": "expired", "code": "unauthorized"}},
            ),
        )
        self.page.click("#canvas-close")
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#session-error")).to_be_focused()

        # 旧关闭链恢复执行时不能重新显示任何认证入口。
        expect(self.page.locator("#workspace-header")).to_be_hidden()
        expect(self.page.locator("#workspace-overview")).to_be_hidden()
        expect(self.page.locator("#workspace-welcome")).to_be_hidden()
        expect(self.page.locator("#project-panel")).to_be_hidden()
        expect(self.page.locator("#add-panel")).to_be_hidden()
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self._settle()
        expect(self.page.locator("#workspace-header")).to_be_hidden()
        expect(self.page.locator("#workspace-overview")).to_be_hidden()
        expect(self.page.locator("#session-error")).to_be_focused()

        # 失效会话的清理不是用户确认丢弃：页内草稿仍保留离页保护，
        # 页面也不能再发出写入。
        self.assertTrue(self._leave_page_is_blocked())
        before = len(self.command_requests)
        self.page.evaluate("() => document.querySelector('#canvas-retry').click()")
        self._settle()
        self.assertEqual(len(self.command_requests), before)

        # 新页面不恢复旧草稿。
        other = _BROWSER.new_page()
        self.addCleanup(other.close)
        other.goto(self.origin + "/app.html")
        expect(other.locator("#session-error")).to_be_visible()
        expect(other.locator("#canvas-panel")).to_be_hidden()
        self.assertFalse(
            other.evaluate(
                """() => {
                  const event = new Event('beforeunload', { cancelable: true });
                  window.dispatchEvent(event);
                  return event.defaultPrevented;
                }"""
            )
        )

    # -- 2026-11-30 剩余问题 C1：跨项目旧载荷 ------------------------------

    def test_switching_to_an_empty_canvas_project_clears_the_previous_stage(
        self,
    ) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        expect(self.page.locator(".canvas-node")).to_have_count(1)
        alpha_stage = self.page.locator("#canvas-stage").inner_text()
        self.assertNotEqual(alpha_stage, "")

        # 服务端对 Beta 的真实回答是空画布列表，不是被扣住或失败的读取。
        listing = http_request(
            self.h.runtime,
            f"/api/v1/projects/{beta}/canvases",
            token=self.h.token,
        )
        self.assertEqual(listing.status, 200, listing.text)
        self.assertEqual(listing.json["canvases"], [])

        self._open_capability("Beta", "canvas")
        expect(self.page.locator("#canvas-save-state")).to_contain_text(
            "还没有画布"
        )
        expect(self.page.locator("#canvas-select option")).to_have_count(0)
        expect(self.page.locator(".canvas-node")).to_have_count(0)
        expect(self.page.locator("#canvas-stage")).to_have_text("")
        expect(self.page.locator("#canvas-heading")).to_contain_text("Beta")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")

    def test_opening_another_project_does_not_show_the_previous_asset_list(
        self,
    ) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        self._import("Alpha", "alpha-only.md", "# Alpha\n")
        self._open_page()
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-name")).to_have_text("alpha-only.md")

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{beta}/assets",
            lambda route: held.append(route),
        )
        self._open_capability("Beta", "assets")
        self._wait_for(lambda: held, "the held Beta asset list")
        expect(self.page.locator("#assets-heading")).to_contain_text("Beta")

        # Beta 的列表仍在途：上一个项目的行不能以 Beta 的名义显示。
        expect(self.page.locator(".asset-item")).to_have_count(0)
        expect(self.page.locator("#asset-detail")).to_be_hidden()

        held[0].continue_()
        expect(self.page.locator("#assets-empty")).to_be_visible()
        expect(self.page.locator(".asset-item")).to_have_count(0)
        expect(self.page.locator("#assets-error")).to_be_hidden()

    def test_a_settings_only_switch_does_not_leave_the_old_work_or_context(
        self,
    ) -> None:
        self._register("Alpha")
        beta = self._register("Beta")
        title = "Alpha 任务详情"
        self._create_work_request("Alpha", title)
        self._open_page()

        # Alpha 的任务详情与真实上下文可见。
        self._open_capability("Alpha", "work")
        self.page.locator("#work-list button").first.click()
        expect(self.page.locator("#work-detail-heading")).to_have_text(title)
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.locator(".canvas-node").first.click()
        self.page.click("#context-build")
        context = self.page.locator("#context-state")
        expect(context).to_contain_text("草稿")
        selection_id = re.search(r"选择 (\S+)", context.inner_text()).group(1)

        # 设置面板遮住画布；它不是项目面板，切换时不能关闭。
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-panel")).to_be_visible()
        self._open_project("Beta")
        expect(self.page.locator("#settings-panel")).to_be_visible()

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{beta}/requests",
            lambda route: held.append(route),
        )
        self._open_capability("Beta", "work")
        self._wait_for(lambda: held, "the held Beta work list")

        # Beta 的读取仍在途：旧详情、旧列表和旧选择都不能暂时露出来，
        # 因此用户也无法从这个界面组成以 Beta 为目标的旧请求。
        expect(self.page.locator("#work-detail")).to_be_hidden()
        expect(self.page.locator("#work-list button")).to_have_count(0)
        self.assertNotIn(title, self.page.locator("#work-list").inner_text())
        expect(self.page.locator("#work-consent")).to_be_hidden()

        sent: list = []
        self.page.on(
            "request",
            lambda request: sent.append(request.url)
            if "/actions/requests/" in request.url
            else None,
        )
        self.page.evaluate("() => document.querySelector('#work-consent').click()")
        self._settle()

        held[0].continue_()
        expect(self.page.locator("#work-list")).to_contain_text("还没有任务请求")

        # 被设置面板遮住的上下文也不能以 Beta 画布的名义显示。
        self._open_capability("Beta", "canvas")
        expect(self.page.locator("#canvas-save-state")).to_contain_text(
            "还没有画布"
        )
        expect(self.page.locator("#context-state")).to_have_text(
            "还没有上下文选择。"
        )
        expect(self.page.locator("#context-content li")).to_have_count(0)
        self.assertNotIn(selection_id, self.page.locator("#context-state").inner_text())
        self.assertEqual(sent, [])
        self.assertEqual(self._server_current(), beta)

    # -- 2026-11-30 剩余问题 C5：会话终态后的迟到探活 -----------------------

    def test_a_late_probe_cannot_reopen_registration_after_a_failed_session(
        self,
    ) -> None:
        self._open_page()
        probe_dir = self.h.make_directory("probe-c5")
        held: list = []

        def hold_probe(route) -> None:
            if held:
                route.continue_()
                return
            held.append((route, route.fetch()))

        self.page.route("**/api/v1/projects/probe", hold_probe)
        self.page.fill("#project-path", str(probe_dir))
        self.page.click("#probe-button")
        self._wait_for(lambda: held, "the held directory probe")
        expect(self.page.locator("#candidate")).to_be_hidden()

        # 另一个请求让页面进入终态；probe 的应答仍在路上。
        self._fail_the_session()
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#session-error")).to_be_focused()

        held[0][0].fulfill(response=held[0][1])
        self._settle()
        expect(self.page.locator("#candidate")).to_be_hidden()
        expect(self.page.locator("#add-panel")).to_be_hidden()
        expect(self.page.locator("#session-error")).to_be_focused()
        expect(self.page.locator("#register-button")).not_to_be_focused()
        self.assertNotIn("目录已检查", self.page.locator("#live").inner_text())

    def test_a_late_rebind_probe_cannot_open_a_dialog_after_a_failed_session(
        self,
    ) -> None:
        self._register("Alpha")
        self._open_page()
        self.directories["Alpha"].rmdir()
        self._refresh_and_wait()
        expect(self._row("Alpha").locator(".state-badge")).to_have_text("已断开")

        replacement = self.h.make_directory("moved-alpha")
        held: list = []

        def hold_probe(route) -> None:
            if held:
                route.continue_()
                return
            held.append((route, route.fetch()))

        self.page.route("**/api/v1/projects/probe", hold_probe)
        row_action(self._row("Alpha"), "rebind").click()
        answer_dialog(self.page, str(replacement))
        self._wait_for(lambda: held, "the held rebind probe")

        self._fail_the_session()
        expect(self.page.locator("#session-error")).to_be_visible()

        rebinds: list = []
        self.page.on(
            "request",
            lambda request: rebinds.append(request.url)
            if request.method == "POST" and "/actions/rebind" in request.url
            else None,
        )
        held[0][0].fulfill(response=held[0][1])
        self._settle()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#session-error")).to_be_focused()
        self.assertEqual(rebinds, [])

    # -- 2026-11-30 剩余问题 C2/C6：确认范围与 fork 快照 -------------------

    def _canvas_document(self, project_id: str, canvas_id: str) -> dict:
        response = http_request(
            self.h.runtime,
            f"/api/v1/projects/{project_id}/canvases/{canvas_id}",
            token=self.h.token,
        )
        self.assertEqual(response.status, 200, response.text)
        return response.json["document"]

    def test_a_confirmed_discard_does_not_release_edits_made_before_the_open_reply(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")

        # 确认时存在的旧编辑：只拒绝含 board-resize 的命令批次，使“是否
        # 在确认后又被自动提交”不再依赖防抖与回包谁先到。
        def refuse_the_confirmed_batch(route) -> None:
            if "board-resize" in (route.request.post_data or ""):
                route.fulfill(
                    status=500,
                    json={"error": {"message": "boom", "code": "internal"}},
                )
            else:
                route.continue_()

        self.page.route(self.COMMANDS, refuse_the_confirmed_batch)
        expect(self.page.locator("#board-width")).to_have_value("1200")
        self.page.fill("#board-width", "1300")
        self.page.click("#board-resize")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")

        held = self._hold_open_replies()
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        self._wait_for(lambda: held, "the held Beta open")

        # 确认之后的新编辑不属于这次丢弃。
        self.page.locator(".canvas-node").first.click()
        expect(self.page.locator("#prop-x")).to_have_value("48")
        self.page.fill("#prop-x", "68")
        self.page.dispatch_event("#prop-x", "change")

        held[0][0].fulfill(response=held[0][1])
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#list-error")).to_be_hidden()
        self.assertFalse(self._leave_page_is_blocked())
        self.assertEqual(self._server_current(), beta)

        document = self._canvas_document(alpha, canvas_id)
        board = document["boards"][0]
        self.assertEqual(board["width"], 1200)
        self.assertEqual(board["nodes"][0]["layout"]["x"], 68)
        bodies = [request.post_data or "" for request in self.command_requests]
        self.assertTrue(any("node-move" in body for body in bodies), bodies)

    def test_a_confirmed_discard_keeps_later_edits_when_they_cannot_save(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        self._refuse_canvas_commands()
        expect(self.page.locator("#board-width")).to_have_value("1200")
        self.page.fill("#board-width", "1300")
        self.page.click("#board-resize")
        expect(self.page.locator("#canvas-retry")).to_be_visible()

        held = self._hold_open_replies()
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        self._wait_for(lambda: held, "the held Beta open")

        self.page.locator(".canvas-node").first.click()
        self.page.fill("#prop-x", "68")
        self.page.dispatch_event("#prop-x", "change")

        held[0][0].fulfill(response=held[0][1])
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#list-error")).to_contain_text("未收敛")
        expect(self.page.locator("#list-error")).to_contain_text("Beta")
        expect(self.page.locator("#list-error")).to_contain_text("Alpha")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        document = self._canvas_document(alpha, canvas_id)
        self.assertEqual(document["boards"][0]["width"], 1200)
        self.assertEqual(document["boards"][0]["nodes"][0]["layout"]["x"], 48)

        # 丢弃后的失败回包没有复活旧命令；重试只提交确认之后的新命令。
        self.page.unroute(self.COMMANDS)
        before = len(self.command_requests)
        self.page.click("#canvas-retry")
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        self.assertFalse(self._leave_page_is_blocked())
        document = self._canvas_document(alpha, canvas_id)
        self.assertEqual(document["boards"][0]["width"], 1200)
        self.assertEqual(document["boards"][0]["nodes"][0]["layout"]["x"], 68)
        retried = [request.post_data or "" for request in self.command_requests[before:]]
        self.assertTrue(any("node-move" in body for body in retried), retried)
        self.assertFalse(any("board-width" in body for body in retried), retried)

    def test_a_failed_open_keeps_the_confirmed_discard_and_later_edits_retryable(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")

        # 确认时的旧编辑与确认后的新编辑都真实失败，确保“是否被静默消耗”
        # 不依赖防抖与回包谁先到。
        self._refuse_canvas_commands()
        expect(self.page.locator("#board-width")).to_have_value("1200")
        self.page.fill("#board-width", "1300")
        self.page.click("#board-resize")
        expect(self.page.locator("#canvas-retry")).to_be_visible()

        held = self._hold_open_replies()
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        self._wait_for(lambda: held, "the held Beta open")

        # 确认之后的新编辑不属于这次丢弃。
        self.page.locator(".canvas-node").first.click()
        expect(self.page.locator("#prop-x")).to_have_value("48")
        self.page.fill("#prop-x", "68")
        self.page.dispatch_event("#prop-x", "change")

        # open 回包失败：本页仍停在 Alpha；确认时的旧命令必须恢复可重试，
        # 确认后的新编辑也一并保留。
        held[0][0].fulfill(
            status=500,
            json={"error": {"message": "boom", "code": "internal"}},
        )
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#list-error")).to_contain_text("切换项目失败")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())

        # 失败不消耗任何编辑：下一次切换先真正提交旧命令与新编辑。
        self.page.unroute("**/api/v1/projects/*/actions/open")
        self.page.unroute(self.COMMANDS)
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        self.assertFalse(self._leave_page_is_blocked())
        document = self._canvas_document(alpha, canvas_id)
        board = document["boards"][0]
        self.assertEqual(board["width"], 1300)
        self.assertEqual(board["nodes"][0]["layout"]["x"], 68)

    def test_a_fork_reply_cannot_overwrite_edits_made_while_it_was_pending(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        original = self._create_canvas("X board")

        # 既有 409 夹具：一条真实的草稿命令被拒绝，页面进入冲突。
        self.page.route(
            self.COMMANDS,
            lambda route: route.fulfill(
                status=409,
                json={"error": {"message": "conflict", "code": "conflict"}},
            ),
        )
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        expect(self.page.locator("#canvas-board option")).to_have_count(2)

        held: list = []
        self.page.route(
            "**/api/v1/projects/*/actions/canvases/*/fork",
            lambda route: held.append((route, route.fetch())),
        )
        forks: list = []
        self.page.on(
            "request",
            lambda request: forks.append(request.url)
            if request.method == "POST" and request.url.endswith("/fork")
            else None,
        )
        self.page.click("#canvas-fork")
        answer_dialog(self.page, "Y 分支")
        self._wait_for(lambda: held, "the held fork reply")
        self.assertEqual(len(forks), 1)

        # fork 在途时新增第三个画板；它的保存仍被拒绝，只存在于本页草稿。
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-board option")).to_have_count(3)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        self.assertTrue(self._leave_page_is_blocked())

        route, response = held[0]
        fork_canvas = response.json()["result"]["canvas"]["canvasId"]
        route.fulfill(response=response)
        self._settle()

        # 发出时的快照不能接管新视图：画板、冲突状态与离页保护都还在。
        expect(self.page.locator("#canvas-board option")).to_have_count(3)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
        expect(self.page.locator("#canvas-fork")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        expect(self.page.locator("#canvas-select")).to_have_value(original)
        expect(self.page.locator("#canvas-select option")).to_have_count(2)
        expect(self.page.locator("#live")).to_contain_text("仍保留")
        self.assertEqual(len(forks), 1)

        created = self._canvas_document(alpha, fork_canvas)
        self.assertEqual(len(created["boards"]), 2)
        self.assertNotIn("画板 3", json.dumps(created, ensure_ascii=False))
        before = self._canvas_document(alpha, original)
        self.assertEqual(len(before["boards"]), 1)

        # 草稿仍在：冲突态只有另存入口，第二次另存携带本页三个画板。
        self.page.unroute("**/api/v1/projects/*/actions/canvases/*/fork")
        self.page.click("#canvas-fork")
        answer_dialog(self.page, "Z 分支")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self.assertFalse(self._leave_page_is_blocked())
        resumed = self._canvas_document(alpha, original)
        self.assertEqual(len(resumed["boards"]), 1)
        canvases = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/canvases",
            token=self.h.token,
        )
        self.assertEqual(canvases.status, 200, canvases.text)
        z_canvas = next(
            row["canvasId"]
            for row in canvases.json["canvases"]
            if row["name"] == "Z 分支"
        )
        forked_again = self._canvas_document(alpha, z_canvas)
        self.assertEqual(len(forked_again["boards"]), 3)

    # -- 2026-11-30 剩余问题 C7：createDocument 后续的目标上下文 -------------

    def test_a_create_continuation_cannot_open_beta_with_an_alpha_asset(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "assets")
        expect(self.page.locator("#assets-heading")).to_contain_text("Alpha")

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/assets",
            lambda route: held.append((route, route.fetch())),
        )
        self.page.click("#create-page")
        self._wait_for(lambda: held, "the post-create Alpha asset list")
        assets = held[0][1].json()["assets"]
        pages = [asset for asset in assets if asset["kind"] == "page"]
        self.assertTrue(pages, assets)
        page_asset = pages[0]

        document_requests: list = []
        document_responses: list = []

        def record_request(request) -> None:
            if "/document/page" in request.url:
                document_requests.append(request)

        def record_response(response) -> None:
            if "/document/page" in response.url:
                document_responses.append(response)

        self.page.on("request", record_request)
        self.page.on("response", record_response)

        # create 链仍在等自己的列表时，页面移到 Beta 并载入 Beta 的资产。
        self._open_capability("Beta", "assets")
        expect(self.page.locator("#assets-heading")).to_contain_text("Beta")
        expect(self.page.locator("#assets-empty")).to_be_visible()

        held[0][0].fulfill(response=held[0][1])
        self._settle()

        # 旧创建链不能把 Alpha 的资产拼到 Beta 路径上，也不能在 Beta 下
        # 打开文档面板。
        self.assertEqual(document_requests, [])
        expect(self.page.locator("#document-panel")).to_be_hidden()
        expect(self.page.locator("#assets-heading")).to_contain_text("Beta")
        expect(self.page.locator("#assets-empty")).to_be_visible()
        expect(self.page.locator("#assets-error")).to_be_hidden()

        # 返回 Alpha 重读可见实际创建结果，并在原项目成功打开。
        self.page.unroute(f"**/api/v1/projects/{alpha}/assets")
        self._open_capability("Alpha", "assets")
        expect(self.page.locator(".asset-item")).to_have_count(1)
        expect(self.page.locator(".asset-name")).to_have_text(page_asset["name"])
        self.page.locator(".asset-item .asset-select").click()
        expect(self.page.locator("#asset-detail")).to_be_visible()
        self.page.click("#asset-open-document")
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#document-scope")).to_contain_text("Alpha")
        expect(self.page.locator("#document-error")).to_be_hidden()
        expect(self.page.locator("#document-status")).to_contain_text("文档来自草稿")
        self.assertEqual(len(document_requests), 1)
        self.assertIn(
            f"/projects/{alpha}/assets/{page_asset['assetId']}/document/",
            document_requests[0].url,
        )
        self.assertEqual(document_responses[0].status, 200)
        source = http_request(
            self.h.runtime,
            f"/api/v1/projects/{alpha}/assets/{page_asset['assetId']}"
            "/document/page",
            token=self.h.token,
        )
        self.assertEqual(source.status, 200, source.text)

    def test_a_create_reply_does_not_replace_a_document_opened_meanwhile(
        self,
    ) -> None:
        self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "assets")
        self.page.click("#create-page")
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#document-status")).to_contain_text("文档来自草稿")
        first_name = self.page.inner_text("#document-heading")
        self.page.click("#document-close")
        expect(self.page.locator("#document-panel")).to_be_hidden()
        expect(self.page.locator(".asset-item")).to_have_count(1)

        held: list = []
        self.page.route(
            "**/api/v1/projects/*/actions/pages",
            lambda route: held.append((route, route.fetch())),
        )
        self.page.click("#create-page")
        self._wait_for(lambda: held, "the in-flight page creation")

        # 同一项目里另开已有文档并输入；旧 create 的应答还没回来。
        self.page.locator(".asset-item .asset-select").first.click()
        expect(self.page.locator("#asset-detail")).to_be_visible()
        self.page.click("#asset-open-document")
        expect(self.page.locator("#document-panel")).to_be_visible()
        expect(self.page.locator("#document-status")).to_contain_text("文档来自草稿")
        manual = json.dumps({"name": "手工编辑", "nodes": []}, ensure_ascii=False)
        self.page.fill("#document-text", manual)
        expect(self.page.locator("#document-heading")).to_have_text(first_name)

        held[0][0].fulfill(response=held[0][1])
        self._settle()

        # 旧 create 只更新列表并播报，不能清掉已打开的文档缓冲。
        expect(self.page.locator("#document-heading")).to_have_text(first_name)
        expect(self.page.locator("#document-text")).to_have_value(manual)
        self.assertFalse(self.page.locator("#document-text").is_disabled())
        expect(self.page.locator("#document-status")).to_contain_text("文档来自草稿")
        expect(self.page.locator("#live")).to_contain_text("已创建")
        expect(self.page.locator("#live")).to_contain_text("未被替换")

        self.page.click("#document-close")
        expect(self.page.locator(".asset-item")).to_have_count(2)
        self.assertIn("新页面 2", self.page.locator(".asset-name").all_inner_texts())

    # -- 2026-11-30 剩余问题 C4：旧列表应用跨 await 的时效 -----------------

    def _start_two_list_reads_around_a_held_save(self) -> tuple[list, str]:
        """真实服务端先后 open Beta/Alpha，让 L1 等在保存上、L2 读回 Alpha。"""
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")
        self._make_a_dirty_draft()
        self.page.unroute(self.COMMANDS)
        held: list = []

        def hold_first_save(route) -> None:
            if held:
                route.continue_()
                return
            held.append((route, route.fetch()))

        self.page.route(self.COMMANDS, hold_first_save)
        opened = self.h.action(beta, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self.page.click("#refresh-button")
        self._wait_for(lambda: held, "the save started by the older list apply")

        opened = self.h.action(alpha, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        self._refresh_and_wait()
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        return held, canvas_id

    def test_a_stale_list_snapshot_cannot_commit_after_a_newer_read(self) -> None:
        held, _canvas_id = self._start_two_list_reads_around_a_held_save()
        alpha = self.projects["Alpha"]
        self.assertEqual(self._server_current(), alpha)

        # L1 的保存成功；它的旧总览仍点名 Beta，不能覆盖 L2 已读回的 Alpha。
        held[0][0].fulfill(response=held[0][1])
        self._settle()
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self.assertFalse(self._leave_page_is_blocked())
        self.assertEqual(self._server_current(), alpha)

    def test_a_stale_list_snapshot_cannot_block_after_a_newer_read(self) -> None:
        held, _canvas_id = self._start_two_list_reads_around_a_held_save()
        alpha = self.projects["Alpha"]
        self.assertEqual(self._server_current(), alpha)

        # L1 的保存失败是真实的本地失败；但它的旧总览不能把本页阻塞到
        # Beta，L2 已读回 Alpha 且本页与它一致。
        held[0][0].fulfill(
            status=500,
            json={"error": {"message": "boom", "code": "internal"}},
        )
        self._settle()
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#list-error")).to_be_hidden()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(self._server_current(), alpha)

    # -- 复审回归：丢弃确认、载入窗口与跨项目残影 ---------------------------

    def test_a_confirmed_discard_cannot_be_sent_by_a_later_save_during_the_open(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("Alpha board")

        # 只拒绝含 board-resize 的批次：草稿仍真实可重试，但画板上的节点
        # 保持在当前视图里，后续编辑才有对象可点。
        def refuse_the_confirmed_batch(route) -> None:
            if "board-resize" in (route.request.post_data or ""):
                route.fulfill(
                    status=500,
                    json={"error": {"message": "boom", "code": "internal"}},
                )
            else:
                route.continue_()

        self.page.route(self.COMMANDS, refuse_the_confirmed_batch)
        expect(self.page.locator("#board-width")).to_have_value("1200")
        self.page.fill("#board-width", "1300")
        self.page.click("#board-resize")
        expect(self.page.locator("#canvas-retry")).to_be_visible()

        held = self._hold_open_replies()
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-ok").click()
        self._wait_for(lambda: held, "the held Beta open")
        before = len(self.command_requests)

        # 确认后的新编辑会触发真实保存；被确认丢弃的 board-resize 不能搭车。
        self.page.unroute(self.COMMANDS)
        self.page.locator(".canvas-node").first.click()
        self.page.fill("#prop-x", "68")
        self.page.dispatch_event("#prop-x", "change")
        self._wait_for(
            lambda: len(self.command_requests) > before, "the post-confirm save"
        )
        bodies = [
            request.post_data or "" for request in self.command_requests[before:]
        ]
        self.assertTrue(any("node-move" in body for body in bodies), bodies)
        self.assertFalse(any("board-resize" in body for body in bodies), bodies)

        held[0][0].fulfill(response=held[0][1])
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        document = self._canvas_document(alpha, canvas_id)
        self.assertEqual(document["boards"][0]["width"], 1200)
        self.assertEqual(document["boards"][0]["nodes"][0]["layout"]["x"], 68)

    def test_a_canvas_switch_saves_edits_made_while_the_target_loads(self) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("W 画布")
        second = self._create_second_canvas(first, "Y 画布")
        first_board = self._canvas_document(alpha, first)["boards"][0]["id"]
        second_board = self._canvas_document(alpha, second)["boards"][0]["id"]
        self.page.select_option("#canvas-select", first)
        expect(self.page.locator("#canvas-board")).to_have_value(first_board)

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/canvases/{second}",
            lambda route: held.append(route),
        )
        self.page.select_option("#canvas-select", second)
        self._wait_for(lambda: held, "the held target detail")

        # 目标载入期间旧画布仍可编辑；这条编辑属于旧画布，必须先保存。
        self.page.locator(".canvas-node").first.click()
        self.page.fill("#prop-x", "68")
        self.page.dispatch_event("#prop-x", "change")
        held[0].continue_()

        expect(self.page.locator("#canvas-board")).to_have_value(second_board)
        self._wait_for(
            lambda: any(
                request.url.endswith(f"/canvases/{first}/commands")
                for request in self.command_requests
            ),
            "the source canvas save",
        )
        self._wait_for(
            lambda: self._canvas_document(alpha, first)["boards"][0]["nodes"][0][
                "layout"
            ]["x"]
            == 68,
            "the source edit saved",
        )

    def test_a_canvas_switch_keeps_the_source_when_a_load_window_edit_cannot_save(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("W 画布")
        second = self._create_second_canvas(first, "Y 画布")
        first_board = self._canvas_document(alpha, first)["boards"][0]["id"]
        self.page.select_option("#canvas-select", first)
        expect(self.page.locator("#canvas-board")).to_have_value(first_board)

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/canvases/{second}",
            lambda route: held.append(route),
        )
        self.page.select_option("#canvas-select", second)
        self._wait_for(lambda: held, "the held target detail")
        self._refuse_canvas_commands()
        self.page.locator(".canvas-node").first.click()
        self.page.fill("#prop-x", "68")
        self.page.dispatch_event("#prop-x", "change")
        held[0].continue_()

        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-select")).to_have_value(first)
        expect(self.page.locator("#canvas-board")).to_have_value(first_board)
        expect(self.page.locator("#live")).to_contain_text("已保留在原画布")
        document = self._canvas_document(alpha, first)
        self.assertEqual(document["boards"][0]["nodes"][0]["layout"]["x"], 48)

    # -- 旧列表/同画布重载不能接管在途期间的新详情或草稿 ---------------------

    def _hold_canvas_list(self) -> list:
        """扣住下一次画布列表读取的应答；服务端请求此刻已经真实执行。"""
        held: list = []

        def hold_list(route: Route) -> None:
            held.append((route, route.fetch()))

        self.page.route("**/api/v1/projects/*/canvases", hold_list)
        return held

    def _release_held_list(self, held: list, detail: list, needle: str) -> None:
        """放行旧列表，并让（若仍会发起的）当前画布详情重载落地。

        正确的实现不会再载入当前画布，所以这里只在很短窗口内确认没有这
        次详情读取；这是对“没有发生”的检查，不是盲等页面稳定。
        """
        held[0][0].fulfill(response=held[0][1])
        try:
            route = self._wait_for(
                lambda: detail[0] if detail else None,
                "the stale reload's detail read",
                timeout=2.0,
            )
        except AssertionError:
            return
        seen = self._watch_responses(needle)
        route.continue_()
        self._settle_response(seen, "the stale reload's detail")

    def test_a_late_canvas_list_cannot_take_over_a_newer_draft(self) -> None:
        # 在 X 上重新载入，列表应答挂起；期间切到 Y 并编辑。旧列表回来时
        # 只能更新列表，不能再次载入 Y（同 id 会绕过草稿结算）并清掉队列。
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        first = self._create_canvas("X 画布")
        second = self._create_second_canvas(first, "Y 画布")

        seen_first = self._watch_responses(f"/canvases/{first}")
        self.page.select_option("#canvas-select", first)
        self._settle_response(seen_first, "the X detail")

        held = self._hold_canvas_list()
        self.page.click("#canvas-reload")
        self._wait_for(lambda: held, "the held canvas list")

        seen_second = self._watch_responses(f"/canvases/{second}")
        self.page.select_option("#canvas-select", second)
        self._settle_response(seen_second, "the newer Y detail")
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        self._make_a_dirty_draft()
        expect(self.page.locator("#canvas-board option")).to_have_count(2)

        detail: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/canvases/{second}",
            lambda route: detail.append(route),
        )
        self._release_held_list(held, detail, f"/canvases/{second}")

        # 新草稿、队列、重试入口与离页保护都还在。
        expect(self.page.locator("#canvas-select")).to_have_value(second)
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-dirty-note")).to_be_visible()
        expect(self.page.locator("#canvas-board option")).to_have_count(2)
        self.assertTrue(self._leave_page_is_blocked())
        # 草稿只在本页：被拒的编辑没有写进服务端。
        self.assertEqual(len(self._canvas_document(alpha, second)["boards"]), 1)

    def test_a_late_same_canvas_reload_cannot_clear_a_draft(self) -> None:
        # 重载请求在途期间继续编辑同一画布；保存失败后旧应答不能覆盖文档、
        # 清空队列或显示“已保存”。
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        canvas_id = self._create_canvas("X 画布")

        held = self._hold_canvas_list()
        self.page.click("#canvas-reload")
        self._wait_for(lambda: held, "the held canvas list")

        self._make_a_dirty_draft()
        expect(self.page.locator("#canvas-board option")).to_have_count(2)

        detail: list = []
        self.page.route(
            f"**/api/v1/projects/{alpha}/canvases/{canvas_id}",
            lambda route: detail.append(route),
        )
        self._release_held_list(held, detail, f"/canvases/{canvas_id}")

        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        expect(self.page.locator("#canvas-dirty-note")).to_be_visible()
        expect(self.page.locator("#canvas-board option")).to_have_count(2)
        self.assertTrue(self._leave_page_is_blocked())
        self.assertEqual(len(self._canvas_document(alpha, canvas_id)["boards"]), 1)

    def test_a_project_switch_clears_the_previous_canvas_context_surface(self) -> None:
        self._register("Alpha")
        self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.locator(".canvas-node").first.click()
        self.page.fill("#context-files", "notes.md")
        self.page.route(
            "**/actions/canvases/*/contexts",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        self.page.click("#context-build")
        expect(self.page.locator("#context-error")).to_be_visible()

        self._open_capability("Beta", "canvas")
        expect(self.page.locator("#context-files")).to_have_value("")
        expect(self.page.locator("#context-error")).to_be_hidden()

    def test_a_project_switch_does_not_show_the_previous_proposal_list_while_loading(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        file = self.directories["Alpha"] / "index.html"
        file.write_text("<h1>hello</h1>\n", encoding="utf-8")
        proposal = self.h.create_proposal(
            alpha,
            [
                {
                    "path": "index.html",
                    "operation": "update",
                    "content": "<h1>changed</h1>\n",
                    "baseHash": "sha256:"
                    + hashlib.sha256(file.read_bytes()).hexdigest(),
                }
            ],
        )
        assert proposal.status == 200, proposal.text
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "proposals")
        expect(self.page.locator(".proposal-item")).to_have_count(1)

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{beta}/proposals",
            lambda route: held.append(route),
        )
        self._open_capability("Beta", "proposals")
        expect(self.page.locator(".proposal-item")).to_have_count(0)
        held[0].continue_()
        self._settle()
        expect(self.page.locator(".proposal-item")).to_have_count(0)
        expect(self.page.locator("#proposals-empty")).to_be_visible()

    def test_a_project_switch_does_not_show_the_previous_lifecycle_list_while_loading(
        self,
    ) -> None:
        self._register("Alpha")
        self._import("Alpha", "first.md", "# First\n")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "life")
        expect(self.page.locator("#life-list button")).to_have_count(1)

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{beta}/lifecycle*",
            lambda route: held.append(route),
        )
        self._open_capability("Beta", "life")
        expect(self.page.locator("#life-list button")).to_have_count(0)
        held[0].continue_()
        self._settle()
        expect(self.page.locator("#life-list button")).to_have_count(0)

    def _publish_owner_projection(self, name: str, run_id: str = "run-1") -> None:
        path = self.directories[name] / ".design-playbook" / "runs" / run_id
        path.mkdir(parents=True, exist_ok=True)
        (path / "projection.json").write_text(
            json.dumps(
                {
                    "version": "owner-projection/v1",
                    "runId": run_id,
                    "owner": "run-console",
                    "runner": "design-playbook run-console",
                    "generatedAt": "2026-11-30T12:00:00Z",
                    "criteria": [
                        {
                            "criterionId": "c-1",
                            "role": "owner-verified",
                            "verdict": "fail",
                            "sourceHash": "sha256:" + "1" * 64,
                            "evidenceHashes": ["sha256:" + "a" * 64],
                        }
                    ],
                    "evidence": [
                        {
                            "evidenceId": "e-1",
                            "kind": "screenshot",
                            "hash": "sha256:" + "a" * 64,
                            "criterionId": "c-1",
                        }
                    ],
                    "findings": [
                        {
                            "findingId": "f-1",
                            "severity": "blocker",
                            "summary": "主操作不可键盘到达",
                            "sourceHash": "sha256:" + "2" * 64,
                            "pointBack": {
                                "kind": "source",
                                "path": "index.html",
                                "repairOwner": "craft-guard",
                            },
                        }
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    def test_a_project_switch_does_not_show_the_previous_owner_facts_while_loading(
        self,
    ) -> None:
        self._register("Alpha")
        self._publish_owner_projection("Alpha")
        beta = self._register("Beta")
        self._open_page()
        self._open_capability("Alpha", "owner")
        expect(self.page.locator("#owner-criteria")).to_contain_text("c-1")

        held: list = []
        self.page.route(
            f"**/api/v1/projects/{beta}/runs",
            lambda route: held.append(route),
        )
        self._open_capability("Beta", "owner")
        expect(self.page.locator("#owner-run option")).to_have_count(0)
        expect(self.page.locator("#owner-criteria")).to_have_text("")
        held[0].continue_()
        self._settle()
        expect(self.page.locator("#owner-criteria")).to_have_text("")

    def test_an_open_that_converges_to_another_project_announces_the_result(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        beta = self._register("Beta")
        self._open_page()
        held: list = []
        self.page.route(
            f"**/api/v1/projects/{beta}/actions/open",
            lambda route: held.append((route, route.fetch())),
        )
        row_action(self._row("Beta"), "canvas").click()
        self._wait_for(lambda: held, "the held Beta open")

        opened = self.h.action(alpha, "open", expected_counter=0)
        assert opened.status == 200, opened.text
        overview = self.h.projects()
        body = {
            "result": {
                "projects": overview["projects"],
                "currentProjectId": overview["currentProjectId"],
                "removedProjects": overview["removedProjects"],
            },
            "counter": 0,
            "replayed": False,
        }
        seen = self._watch_responses(f"/projects/{beta}/actions/open")
        held[0][0].fulfill(status=200, json=body)
        self._settle_response(seen, "the open reply converging to Alpha")

        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        expect(self.page.locator("#live")).to_contain_text(
            "服务端当前项目已变为 Alpha"
        )
        expect(self.page.locator("#live")).to_contain_text("未打开 Beta")
        self.assertEqual(self._server_current(), alpha)

    def test_a_same_project_work_reopen_hides_the_closed_detail(self) -> None:
        alpha = self._register("Alpha")
        title = "Alpha 任务详情"
        self._create_work_request("Alpha", title)
        self._open_page()
        self._open_capability("Alpha", "work")
        self.page.locator("#work-list button").first.click()
        detail = self.page.locator("#work-detail")
        expect(detail).to_be_visible()
        expect(self.page.locator("#work-detail-heading")).to_have_text(title)

        self.page.click("#work-close")
        expect(self.page.locator("#work-panel")).to_be_hidden()
        seen = self._watch_responses(f"/projects/{alpha}/requests")
        self._open_capability("Alpha", "work")
        self._settle_response(seen, "重新打开后的任务列表")
        expect(self.page.locator("#work-list button")).to_have_count(1)
        expect(detail).to_be_hidden()

        self.page.locator("#work-list button").first.click()
        expect(detail).to_be_visible()
        expect(self.page.locator("#work-detail-heading")).to_have_text(title)

    def test_a_failed_canvas_reopen_does_not_show_the_closed_context(self) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.locator(".canvas-node").first.click()
        self.page.click("#context-build")
        expect(self.page.locator("#context-state")).to_contain_text("草稿")
        self.page.click("#context-confirm")
        expect(self.page.locator("#context-state")).to_contain_text("已确认")
        expect(self.page.locator("#context-content li")).not_to_have_count(0)

        self.page.click("#canvas-close")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()
        self.page.route(
            f"**/api/v1/projects/{alpha}/canvases",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        self._open_capability("Alpha", "canvas")
        expect(self.page.locator("#canvas-error")).to_contain_text("boom")
        expect(self.page.locator("#context-state")).to_have_text(
            "还没有上下文选择。"
        )
        expect(self.page.locator("#context-content li")).to_have_count(0)
        expect(self.page.locator("#context-exclusions li")).to_have_count(0)
        expect(self.page.locator("#context-stale")).to_be_hidden()

    def test_a_closed_canvas_keeps_confirmed_context_for_same_project_work(
        self,
    ) -> None:
        alpha = self._register("Alpha")
        self._open_page()
        self._open_capability("Alpha", "canvas")
        self._create_canvas("Alpha board")
        self.page.locator(".canvas-node").first.click()
        self.page.click("#context-build")
        expect(self.page.locator("#context-state")).to_contain_text("草稿")
        self.page.click("#context-confirm")
        context = self.page.locator("#context-state")
        expect(context).to_contain_text("已确认")
        selection_id = re.search(r"选择 (\S+)", context.inner_text()).group(1)
        self.page.click("#canvas-close")
        expect(self.page.locator("#canvas-panel")).to_be_hidden()

        self._open_capability("Alpha", "work")
        expect(self.page.locator("#work-context-note")).to_contain_text(selection_id)
        expect(self.page.locator("#work-context-note")).to_contain_text("已确认")
        self.page.fill("#work-title", "使用已确认的 Alpha 范围")
        self.page.fill("#work-goal", "关闭画布后仍可在同项目创建任务")
        with self.page.expect_request(
            lambda request: request.method == "POST"
            and request.url.endswith(f"/projects/{alpha}/actions/requests")
        ) as sent:
            self.page.click("#work-create")
        self.assertEqual(sent.value.post_data_json["contextSelectionId"], selection_id)
        expect(self.page.locator("#work-detail")).to_be_visible()
        expect(self.page.locator("#work-detail-state")).to_contain_text("等待确认发送范围")
        expect(self.page.locator("#work-detail-context")).to_contain_text(selection_id)
        expect(self.page.locator("#work-error")).to_be_hidden()



class FailureExplanationJourneyTest(unittest.TestCase):
    """T-170：从真实入口验证失败说明的归属、时效与页面内存生命周期。"""

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page(viewport={"width": 1440, "height": 1200})
        self.addCleanup(self.page.close)
        self.projects = {}
        for name in ("Alpha", "Beta"):
            directory = self.h.make_directory("t170-" + name.lower())
            (directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
            registered = self.h.register(directory, name=name)
            assert registered.status == 200, registered.text
            project_id = registered.json["result"]["projectId"]
            assert self.h.grant(project_id, ["read", "write"], expected_counter=0).status == 200
            assert self.h.import_assets(project_id, ["brand.md"]).status == 200
            self.projects[name] = project_id
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        expect(self.page.locator("#project-rows tr")).to_have_count(2)
        self._open_assets("Alpha")

    def _row(self, name: str):
        return self.page.locator("#project-rows tr", has_text=name)

    def _open_assets(self, name: str) -> None:
        row_action(self._row(name), "assets").click()
        expect(self.page.locator("#workspace-title")).to_have_text(name)
        expect(self.page.locator("#asset-items .asset-select")).to_have_count(1)

    def _refuse(self, pattern: str, message: str) -> None:
        self.page.route(pattern, lambda route: route.fulfill(
            status=500, json={"error": {"code": "internal", "message": message}},
        ))

    def _preview_failure(self, message: str = "preview-failed") -> str:
        self.page.locator("#asset-items .asset-select").first.click()
        expect(self.page.locator("#asset-detail")).to_be_visible()
        pattern = "**/api/v1/projects/*/assets/*/preview"
        self._refuse(pattern, message)
        self.page.click("#asset-preview-static")
        expect(self.page.locator("#assets-error")).to_contain_text(message)
        return pattern

    def _settle(self) -> None:
        self.page.evaluate("""() => new Promise(resolve => {
          requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 0)));
        })""")

    def test_new_same_operation_failure_replaces_the_old_one(self) -> None:
        pattern = self._preview_failure("first-preview")
        self.page.unroute(pattern)
        self._refuse(pattern, "second-preview")
        self.page.click("#asset-preview-static")
        error = self.page.locator("#assets-error")
        expect(error).to_contain_text("second-preview")
        expect(error).not_to_contain_text("first-preview")
        expect(self.page.locator("#assets-panel .error-text:visible")).to_have_count(1)
        self.page.unroute(pattern)
        self.page.click("#asset-preview-static")
        expect(self.page.locator("#asset-preview-frame")).to_be_visible()
        expect(error).to_be_hidden()

    def test_unrelated_asset_read_does_not_clear_preview_failure(self) -> None:
        self._preview_failure()
        with self.page.expect_response(lambda r: "/assets" in r.url and r.request.method == "GET"):
            self.page.click("#assets-search-button")
        self._settle()
        expect(self.page.locator("#assets-error")).to_contain_text("preview-failed")
        expect(self.page.locator("#assets-error")).to_be_visible()

    def test_automatic_navigation_hides_and_restores_the_project_failure(self) -> None:
        self._preview_failure()
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#assets-error")).to_be_hidden()
        self._open_assets("Beta")
        expect(self.page.locator("#assets-error")).to_be_hidden()
        self._open_assets("Alpha")
        expect(self.page.locator("#assets-error")).to_contain_text("preview-failed")
        expect(self.page.locator("#assets-error")).to_be_visible()

    def test_explicit_panel_close_clears_only_its_failure(self) -> None:
        self._preview_failure()
        self.page.click("#settings-open")
        self._refuse("**/api/v1/backup?*", "verify-kept")
        self.page.fill("#backup-verify-path", "missing.zip")
        self.page.click("#backup-verify")
        expect(self.page.locator("#settings-error")).to_contain_text("verify-kept")
        self.page.click("#ws-assets")
        expect(self.page.locator("#assets-error")).to_be_visible()
        self.page.click("#assets-close")
        self._open_assets("Alpha")
        expect(self.page.locator("#assets-error")).to_be_hidden()
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-error")).to_contain_text("verify-kept")
        expect(self.page.locator("#settings-error")).to_be_visible()
        self.page.click("#settings-close")
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-error")).to_be_hidden()

    def test_global_setting_failure_survives_a_project_change(self) -> None:
        self.page.click("#settings-open")
        self._refuse("**/api/v1/backup?*", "global-verify")
        self.page.fill("#backup-verify-path", "missing.zip")
        self.page.click("#backup-verify")
        expect(self.page.locator("#settings-error")).to_contain_text("global-verify")
        self._open_assets("Beta")
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-error")).to_be_visible()
        expect(self.page.locator("#settings-error")).to_contain_text("global-verify")

    def test_unrelated_backup_success_does_not_clear_verify_failure(self) -> None:
        self.page.click("#settings-open")
        self.page.fill("#backup-verify-path", str(self.h.base / "missing.zip"))
        self.page.click("#backup-verify")
        error = self.page.locator("#settings-error")
        expect(error).to_be_visible()
        expect(error).to_contain_text("校验备份失败")
        original = error.inner_text()
        destination = self.h.base / "real-backup.zip"
        self.page.fill("#backup-dest", str(destination))
        self.page.click("#backup-create")
        expect(self.page.locator("#backup-note")).to_contain_text("已创建备份")
        self.assertTrue(destination.is_file())
        expect(error).to_be_visible()
        expect(error).to_have_text(original)
        self.page.click("#backup-verify")
        expect(self.page.locator("#backup-verify-note")).to_contain_text("校验通过")
        expect(error).to_be_hidden()

    def test_newest_panel_failure_wins_and_success_restores_the_other_record(self) -> None:
        self.page.click("#settings-open")
        destination = self.h.base / "good.zip"
        self.page.fill("#backup-dest", str(destination))
        self.page.click("#backup-create")
        expect(self.page.locator("#backup-note")).to_contain_text("已创建备份")
        self._refuse("**/api/v1/backup?*", "verify-older")
        self.page.click("#backup-verify")
        expect(self.page.locator("#settings-error")).to_contain_text("verify-older")
        self._refuse("**/api/v1/backup", "create-newer")
        self.page.click("#backup-create")
        error = self.page.locator("#settings-error")
        expect(error).to_contain_text("create-newer")
        expect(error).not_to_contain_text("verify-older")
        expect(self.page.locator("#settings-panel .error-text:visible")).to_have_count(1)
        self.page.unroute("**/api/v1/backup")
        self.page.fill("#backup-dest", str(self.h.base / "second.zip"))
        self.page.click("#backup-create")
        expect(self.page.locator("#backup-note")).to_contain_text("second.zip")
        expect(error).to_contain_text("verify-older")
        expect(error).to_be_visible()

    def test_late_read_success_and_failure_cannot_replace_a_newer_failure(self) -> None:
        alpha = self.projects["Alpha"]
        pattern = f"**/api/v1/projects/{alpha}/assets*"
        for late_failure in (False, True):
            with self.subTest(late_failure=late_failure):
                held = []
                def respond(route: Route) -> None:
                    if not held:
                        held.append((route, route.fetch()))
                    else:
                        route.fulfill(status=500, json={"error": {
                            "code": "internal", "message": "newer-list-failure",
                        }})
                self.page.route(pattern, respond)
                with self.page.expect_request(lambda r: "/assets" in r.url and r.method == "GET"):
                    self.page.click("#assets-search-button")
                self.page.wait_for_function("() => document.querySelector('#assets-panel').hidden === false")
                # 第二次 UI 检索发出后才交付旧响应，不靠固定等待制造次序。
                self.page.click("#assets-search-button")
                expect(self.page.locator("#assets-error")).to_contain_text("newer-list-failure")
                self.assertEqual(len(held), 1)
                with self.page.expect_response(lambda r: "/assets" in r.url):
                    if late_failure:
                        held[0][0].fulfill(status=500, json={"error": {
                            "code": "internal", "message": "obsolete-list-failure",
                        }})
                    else:
                        held[0][0].fulfill(response=held[0][1])
                self._settle()
                expect(self.page.locator("#assets-error")).to_contain_text("newer-list-failure")
                expect(self.page.locator("#assets-error")).not_to_contain_text("obsolete-list-failure")
                self.page.unroute(pattern)

    def test_diagnostic_failure_uses_the_same_settings_display_owner(self) -> None:
        self._refuse("**/api/v1/status", "integrity-older")
        self.page.click("#settings-open")
        error = self.page.locator("#settings-error")
        expect(error).to_contain_text("读取内容完整性失败")
        self.page.fill("#backup-verify-path", str(self.h.base / "missing.zip"))
        self.page.click("#backup-verify")
        expect(error).to_contain_text("校验备份失败")
        self.assertNotIn("integrity-older", self.page.locator("#settings-panel").inner_text())
        self.page.fill("#backup-dest", str(self.h.base / "diagnostic.zip"))
        self.page.click("#backup-create")
        expect(self.page.locator("#backup-note")).to_contain_text("已创建备份")
        self.page.click("#backup-verify")
        expect(self.page.locator("#backup-verify-note")).to_contain_text("校验通过")
        expect(error).to_contain_text("integrity-older")
        expect(self.page.locator("#settings-panel .error-text:visible")).to_have_count(1)

    def test_document_save_failure_survives_a_successful_instance_render(self) -> None:
        self.page.click("#create-component")
        expect(self.page.locator("#document-validation")).to_contain_text("校验通过")
        definition = json.loads(self.page.input_value("#document-text"))
        definition["props"] = [{"name": "tone", "type": "colour"}]
        self.page.fill("#document-text", json.dumps(definition))
        self.page.click("#document-save")
        error = self.page.locator("#document-error")
        expect(error).to_contain_text("保存文档草稿失败")
        original = error.inner_text()
        self.page.click("#instance-render")
        expect(self.page.locator("#instance-note")).to_contain_text("组件源码未执行")
        expect(error).to_be_visible()
        expect(error).to_have_text(original)
        # 失败后的既有重读已经恢复合法定义，只有同一保存再次成功才清说明。
        self.page.click("#document-save")
        expect(self.page.locator("#document-status")).to_contain_text("草稿已保存")
        expect(error).to_be_hidden()

    def test_another_projects_success_does_not_clear_a_project_action_failure(self) -> None:
        alpha = self.projects["Alpha"]
        self._refuse(f"**/api/v1/projects/{alpha}/actions/rename", "alpha-rename-failed")
        row_action(self._row("Alpha"), "rename").click()
        answer_dialog(self.page, "Alpha refused")
        expect(self.page.locator("#list-error")).to_contain_text("alpha-rename-failed")
        row_action(self._row("Beta"), "rename").click()
        answer_dialog(self.page, "Beta renamed")
        expect(self._row("Beta renamed").locator(".project-name")).to_have_text("Beta renamed")
        expect(self.page.locator("#list-error")).to_contain_text("alpha-rename-failed")
        expect(self.page.locator("#list-error")).to_be_visible()

    def test_late_setting_results_do_not_clear_or_revive_newer_records(self) -> None:
        self.page.click("#settings-open")
        self.page.fill("#backup-dest", str(self.h.base / "valid.zip"))
        self.page.click("#backup-create")
        expect(self.page.locator("#backup-note")).to_contain_text("已创建备份")
        pattern = "**/api/v1/backup?*"
        for old_fails, new_fails in ((False, True), (True, True), (True, False)):
            with self.subTest(old_fails=old_fails, new_fails=new_fails):
                held = []
                def respond(route: Route) -> None:
                    if not held:
                        held.append(route)
                    elif new_fails:
                        route.fulfill(status=500, json={"error": {
                            "code": "internal", "message": "current-verify-failure",
                        }})
                    else:
                        route.continue_()
                self.page.route(pattern, respond)
                with self.page.expect_request(lambda r: "/backup?" in r.url):
                    self.page.click("#backup-verify")
                with self.page.expect_response(lambda r: "/backup?" in r.url):
                    self.page.click("#backup-verify")
                self._settle()
                error = self.page.locator("#settings-error")
                if new_fails:
                    expect(error).to_contain_text("current-verify-failure")
                else:
                    expect(self.page.locator("#backup-verify-note")).to_contain_text("校验通过")
                    expect(error).to_be_hidden()
                self.assertEqual(len(held), 1)
                with self.page.expect_response(lambda r: "/backup?" in r.url):
                    if old_fails:
                        held[0].fulfill(status=500, json={"error": {
                            "code": "internal", "message": "obsolete-verify-failure",
                        }})
                    else:
                        held[0].fulfill(response=held[0].fetch())
                self._settle()
                if new_fails:
                    expect(error).to_contain_text("current-verify-failure")
                    expect(error).to_be_visible()
                else:
                    expect(error).to_be_hidden()
                expect(error).not_to_contain_text("obsolete-verify-failure")
                self.page.unroute(pattern)

    def _session_failure_before_late_result(self, late_failure: bool) -> None:
        self._preview_failure()
        self.page.click("#settings-open")
        self.page.fill("#backup-verify-path", str(self.h.base / "missing.zip"))
        self.page.click("#backup-verify")
        expect(self.page.locator("#settings-error")).to_be_visible()
        held = []
        self.page.route("**/api/v1/backup?*", lambda route: held.append(route))
        with self.page.expect_request(lambda r: "/backup?" in r.url):
            self.page.click("#backup-verify")
        self.h.runtime.session.close()
        self.page.click("#refresh-button")
        expect(self.page.locator("#session-error")).to_be_focused()
        expect(self.page.locator("#settings-panel")).to_be_hidden()
        expect(self.page.locator("#assets-error")).to_be_empty()
        expect(self.page.locator("#settings-error")).to_be_empty()
        self.assertEqual(len(held), 1)
        with self.page.expect_response(lambda r: "/backup?" in r.url):
            if late_failure:
                held[0].fulfill(status=500, json={"error": {
                    "code": "internal", "message": "late-dead-session",
                }})
            else:
                held[0].fulfill(status=200, json={
                    "schemaVersion": 9, "blobCount": 0, "containsCredentials": False,
                })
        self._settle()
        expect(self.page.locator("#settings-error")).to_be_empty()
        expect(self.page.locator("#session-error")).to_be_focused()
        self.page.reload()
        expect(self.page.locator("#session-error")).to_be_visible()
        expect(self.page.locator("#assets-error")).to_be_empty()
        expect(self.page.locator("#settings-error")).to_be_empty()

    def test_session_failure_clears_records_before_a_late_failure(self) -> None:
        self._session_failure_before_late_result(True)

    def test_session_failure_clears_records_before_a_late_success(self) -> None:
        self._session_failure_before_late_result(False)

    def test_effective_navigation_failure_survives_an_unrelated_probe(self) -> None:
        beta = self.projects["Beta"]
        self._refuse(f"**/api/v1/projects/{beta}/actions/open", "open-failed")
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#list-error")).to_contain_text("open-failed")
        self.page.fill("#project-path", str(self.h.make_directory("probe-ok")))
        self.page.click("#probe-button")
        expect(self.page.locator("#candidate")).to_be_visible()
        expect(self.page.locator("#list-error")).to_contain_text("open-failed")
        self.page.unroute(f"**/api/v1/projects/{beta}/actions/open")
        self._row("Beta").locator(".open-button").click()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(self.page.locator("#list-error")).to_be_hidden()

    def test_cancelled_navigation_keeps_the_accepted_open_failure(self) -> None:
        registered = self.h.register(self.h.make_directory("t170-gamma"), name="Gamma")
        self.assertEqual(registered.status, 200, registered.text)
        gamma = registered.json["result"]["projectId"]
        self.page.click("#refresh-button")
        expect(self.page.locator("#project-rows tr")).to_have_count(3)
        row_action(self._row("Alpha"), "canvas").click()
        self.page.fill("#canvas-name", "Unsaved Alpha")
        self.page.click("#canvas-create")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
        self._refuse("**/api/v1/projects/*/actions/canvases/*/commands", "save-refused")
        self.page.click("#canvas-board-add")
        expect(self.page.locator("#canvas-save-state")).to_contain_text("保存失败")
        beta = self.projects["Beta"]
        held = []
        self.page.route(f"**/api/v1/projects/{beta}/actions/open", lambda route: held.append(route))
        gamma_opens = []
        self.page.on("request", lambda request: gamma_opens.append(request)
                     if request.url.endswith(f"/projects/{gamma}/actions/open") else None)
        with self.page.expect_request(lambda r: r.url.endswith(f"/projects/{beta}/actions/open")):
            self._row("Beta").locator(".open-button").click()
            answer_dialog(self.page)
        self.assertEqual(len(held), 1)
        self._row("Gamma").locator(".open-button").click()
        expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
        self.page.locator("#dpb-dialog .dialog-cancel").click()
        expect(self.page.locator("#dpb-dialog")).to_have_count(0)
        self._settle()
        self.assertEqual(gamma_opens, [])
        with self.page.expect_response(lambda r: r.url.endswith(f"/projects/{beta}/actions/open")):
            held[0].fulfill(status=500, json={"error": {
                "code": "internal", "message": "beta-open-kept",
            }})
        expect(self.page.locator("#list-error")).to_contain_text("beta-open-kept")
        expect(self.page.locator("#list-error")).to_be_visible()
        expect(self.page.locator("#workspace-title")).to_have_text("Alpha")
        expect(self.page.locator("#canvas-retry")).to_be_visible()
        self.assertEqual(gamma_opens, [])

    def test_delayed_reject_success_keeps_another_projects_failure(self) -> None:
        for name, project_id in self.projects.items():
            proposal = self.h.create_proposal(project_id, [{
                "path": "rejected.txt", "operation": "create", "content": name,
            }])
            self.assertEqual(proposal.status, 200, proposal.text)
        beta = self.projects["Beta"]
        self._refuse(f"**/api/v1/projects/{beta}/actions/proposals/*/reject", "beta-reject-failed")
        row_action(self._row("Beta"), "proposals").click()
        # Switching projects is an accepted navigation, so the panel keeps the
        # previous project's rows until the open round-trip commits. The heading
        # names the project the reject below is bound to; an item count alone
        # would accept a stale row from the other project on a slow host.
        expect(self.page.locator("#proposals-heading")).to_contain_text("Beta")
        expect(self.page.locator(".proposal-item")).to_have_count(1)
        with self.page.expect_response(lambda r: r.url.endswith("/reject"), timeout=15000):
            self.page.locator(".reject-button").click()
        error = self.page.locator("#proposals-error")
        expect(error).to_contain_text("beta-reject-failed")

        row_action(self._row("Alpha"), "proposals").click()
        expect(self.page.locator("#proposals-heading")).to_contain_text("Alpha")
        expect(self.page.locator(".proposal-item")).to_have_count(1)
        alpha = self.projects["Alpha"]
        with self.page.expect_response(
            lambda r: f"/projects/{alpha}/actions/proposals/" in r.url and r.url.endswith("/reject"),
            timeout=15000,
        ) as rejected:
            self.page.locator(".reject-button").click()
            expect(self.page.locator("#proposals-undo")).to_be_visible()
            row_action(self._row("Beta"), "proposals").click()
            expect(self.page.locator("#proposals-heading")).to_contain_text("Beta")
            expect(self.page.locator(".proposal-item")).to_have_count(1)
            expect(error).to_contain_text("beta-reject-failed")
            # A second reject flushes the pending Alpha reject while Beta is the
            # current proposals panel: this is the project-binding seam.
            self.page.locator(".reject-button").click()
        self.assertEqual(rejected.value.status, 200)
        # The second Beta reject is only there to flush Alpha's; cancel its
        # undo window when it is still open so the test leaves no timer behind.
        # A loaded host can let that window expire on its own first.
        undo_button = self.page.locator("#proposals-undo-button")
        if undo_button.is_visible():
            undo_button.click()
        self._settle()
        expect(self.page.locator("#workspace-title")).to_have_text("Beta")
        expect(error).to_contain_text("beta-reject-failed")
        expect(error).to_be_visible()
        expect(self.page.locator(".proposal-state")).to_have_text("等待授权")

    def test_fork_clears_settled_draft_failures_but_keeps_unrelated_failure(self) -> None:
        row_action(self._row("Alpha"), "canvas").click()
        expect(self.page.locator("#canvas-panel")).to_be_visible()
        self._refuse("**/api/v1/projects/*/canvases/*/snapshot?*", "snapshot-kept")
        self.page.route("**/api/v1/projects/*/actions/canvases/*/commands", lambda route: route.fulfill(
            status=409, json={"error": {"code": "conflict", "message": "save-conflict"}},
        ))
        for refuse_leave in (False, True):
            with self.subTest(refuse_leave=refuse_leave):
                self.page.fill("#canvas-name", f"Original {refuse_leave}")
                self.page.click("#canvas-create")
                expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
                self.page.click("#canvas-snapshot")
                error = self.page.locator("#canvas-error")
                expect(error).to_contain_text("snapshot-kept")
                self.page.click("#canvas-board-add")
                expect(self.page.locator("#canvas-save-state")).to_contain_text("保存冲突")
                expect(error).to_contain_text("保存冲突")
                if refuse_leave:
                    self.page.click("#canvas-reload")
                    expect(self.page.locator("#dpb-dialog")).to_contain_text("丢弃")
                    self.page.locator("#dpb-dialog .dialog-cancel").click()
                    expect(error).to_contain_text("画布编辑未保存")
                self.page.click("#canvas-fork")
                answer_dialog(self.page, f"Saved branch {refuse_leave}")
                expect(self.page.locator("#canvas-select option:checked")).to_have_text(
                    f"Saved branch {refuse_leave}（2 画板）"
                )
                expect(self.page.locator("#canvas-save-state")).to_contain_text("已保存")
                expect(error).to_contain_text("snapshot-kept")
                expect(error).not_to_contain_text("保存冲突")
                expect(error).not_to_contain_text("画布编辑未保存")
                expect(self.page.locator("#canvas-panel .error-text:visible")).to_have_count(1)

    def test_permanent_project_deletion_clears_only_that_projects_failures(self) -> None:
        self._preview_failure("deleted-project-preview")
        self.page.click("#settings-open")
        self._refuse("**/api/v1/backup?*", "global-setting-kept")
        self.page.fill("#backup-verify-path", "missing.zip")
        self.page.click("#backup-verify")
        expect(self.page.locator("#settings-error")).to_contain_text("global-setting-kept")
        for name in ("Beta", "Alpha"):
            project_id = self.projects[name]
            self._refuse(f"**/api/v1/projects/{project_id}/actions/rename", f"{name}-rename-failed")
            row_action(self._row(name), "rename").click()
            answer_dialog(self.page, name + " refused")
            expect(self.page.locator("#list-error")).to_contain_text(f"{name}-rename-failed")
        row_action(self._row("Alpha"), "remove").click()
        answer_dialog(self.page)
        expect(self._row("Alpha")).to_have_count(0)
        removed = self.page.locator("#removed-project-list li", has_text="Alpha")
        expect(removed).to_be_visible()
        removed.get_by_role("button", name="删除工作台项目数据").click()
        answer_dialog(self.page)
        expect(removed).to_have_count(0)
        error = self.page.locator("#list-error")
        expect(error).to_contain_text("Beta-rename-failed")
        expect(error).not_to_contain_text("Alpha-rename-failed")
        self.page.unroute(f"**/api/v1/projects/{self.projects['Beta']}/actions/rename")
        row_action(self._row("Beta"), "rename").click()
        answer_dialog(self.page, "Beta renamed")
        expect(self._row("Beta renamed")).to_have_count(1)
        expect(error).to_be_hidden()
        self.page.click("#settings-open")
        expect(self.page.locator("#settings-error")).to_contain_text("global-setting-kept")
        expect(self.page.locator("#settings-error")).to_be_visible()


class _ModuleInternalsCase(unittest.TestCase):
    """在浏览器中运行 internal unit 与 component behavior，不冒充用户旅程。

    仅改写内存中的响应副本，去掉启动调用并导出测试入口；不改产品源码。
    子类直接设置状态，故无论是否使用真实服务都不属于 browser journey。
    断言覆盖返回状态、请求副作用或 DOM；不能仅靠“未抛异常”达标。
    """

    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page()
        self.addCleanup(self.page.close)
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        source = self.page.evaluate("() => fetch('/app.js').then(r => r.text())")
        marker = "\nstartSession();"
        self.assertIn(marker, source)
        source = source[: source.rfind(marker)]
        names = sorted(set(re.findall(
            r"^(?:async )?function ([A-Za-z_$][\w$]*)\s*\(", source, re.M
        )))
        source += "\nexport { state, elements, " + ", ".join(names) + " };\n"
        self.page.route(
            "**/app-module-internals.js",
            lambda route: route.fulfill(
                status=200, body=source,
                content_type="text/javascript; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            ),
        )
        self.page.evaluate(
            "async () => { window.__dpb = await import('/app-module-internals.js'); }"
        )


class DraftMirrorTests(_ModuleInternalsCase):
    def test_apply_local_command_handles_every_kind(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              d.state.canvasDocument = { name: "画布", boards: [{
                id: "b1", name: "首页", width: 1200, height: 800,
                nodes: [
                  { id: "n1", type: "text", props: { text: "A" },
                    layout: { x: 0, y: 0, width: 10, height: 10, z: 0 }, children: [] },
                  { id: "n2", type: "instance", props: { instanceId: "i1" },
                    layout: { x: 5, y: 5, width: 20, height: 20, z: 1 }, children: [] },
                ],
                flowEdges: [],
              }] };
              const doc = d.state.canvasDocument;
              d.applyLocalCommand({ kind: "board-add", boardId: "b2", name: "详情" });
              d.applyLocalCommand({ kind: "board-rename", boardId: "b1", name: "首页2" });
              d.applyLocalCommand({ kind: "board-rename", boardId: "missing", name: "x" });
              d.applyLocalCommand({ kind: "board-resize", boardId: "b1", width: 640, height: 480 });
              d.applyLocalCommand({ kind: "board-resize", boardId: "missing", width: 1, height: 1 });
              d.applyLocalCommand({ kind: "node-add", boardId: "b1",
                node: { id: "n3", type: "button", props: { label: "B" },
                        layout: { x: 0, y: 0, width: 1, height: 1, z: 2 }, children: [] } });
              d.applyLocalCommand({ kind: "node-move", boardId: "b1", nodeIds: ["n1", "missing"], dx: 1.2345, dy: 2 });
              d.applyLocalCommand({ kind: "node-resize", boardId: "b1", nodeId: "n1",
                layout: { x: 1, y: 2, width: 3, height: 4 } });
              d.applyLocalCommand({ kind: "node-resize", boardId: "b1", nodeId: "missing",
                layout: { width: 1 } });
              const added = doc.boards[0].nodes.some((n) => n.id === "n3");
              d.applyLocalCommand({ kind: "node-delete", boardId: "b1", nodeIds: ["n3"] });
              d.applyLocalCommand({ kind: "node-duplicate", boardId: "b1", nodeIds: ["n1"] });
              const duplicate = JSON.parse(JSON.stringify(doc.boards[0].nodes.slice(-1)[0]));
              d.applyLocalCommand({ kind: "node-props", boardId: "b1", nodeId: "n1", props: { text: "B" } });
              d.applyLocalCommand({ kind: "node-props", boardId: "b1", nodeId: "missing", props: { text: "B" } });
              d.applyLocalCommand({ kind: "instance-params", boardId: "b1", nodeId: "n2", params: { size: 1 } });
              d.applyLocalCommand({ kind: "instance-params", boardId: "b1", nodeId: "missing", params: {} });
              d.applyLocalCommand({ kind: "node-group", boardId: "b1", nodeIds: ["n1", "n2"] });
              d.applyLocalCommand({ kind: "node-group", boardId: "b1", nodeIds: [] });
              d.applyLocalCommand({ kind: "unknown-kind", boardId: "b1" });
              return {
                boards: doc.boards.map((b) => ({ id: b.id, name: b.name, width: b.width, height: b.height })),
                added, duplicate, group: doc.boards[0].nodes.slice(-1)[0],
                nodeIds: doc.boards[0].nodes.map((n) => n.id),
                moved: doc.boards[0].nodes[0].layout,
                props: doc.boards[0].nodes[0].props,
                instanceProps: doc.boards[0].nodes[1].props,
              };
            }"""
        )
        self.assertEqual([board["id"] for board in result["boards"]], ["b1", "b2"])
        self.assertEqual(result["boards"][0]["name"], "首页2")
        self.assertEqual(result["boards"][0]["width"], 640)
        self.assertIn("n1", result["nodeIds"])
        self.assertTrue(result["added"])
        self.assertNotIn("n3", result["nodeIds"])
        self.assertEqual(len(result["nodeIds"]), 4)
        self.assertEqual(result["duplicate"]["layout"]["x"], 17)
        self.assertEqual(result["duplicate"]["layout"]["y"], 18)
        self.assertEqual(result["group"]["children"], ["n1", "n2"])
        self.assertEqual(result["group"]["type"], "container")
        self.assertEqual(result["boards"][0]["height"], 480)
        self.assertEqual(result["moved"]["x"], 1)
        self.assertEqual(result["props"]["text"], "B")
        self.assertEqual(result["instanceProps"]["params"], {"size": 1})

    def test_apply_local_command_without_a_document_is_a_noop(self) -> None:
        self.page.evaluate("() => { window.__dpb.state.canvasDocument = null; }")
        self.page.evaluate(
            "() => window.__dpb.applyLocalCommand({kind: 'board-add', boardId: 'b1', name: 'x'})"
        )
        self.assertIsNone(
            self.page.evaluate("() => window.__dpb.state.canvasDocument")
        )

    def test_canvas_content_and_label_cover_every_node_type(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const nodes = [
                { type: "text", props: { text: "T" } },
                { type: "button", props: { label: "B" } },
                { type: "link", props: {} },
                { type: "image", props: { source: "s.png" } },
                { type: "slot", props: { name: "main" } },
                { type: "container", props: {} },
              ];
              const fields = nodes.map((n) => d.canvasContentField(n));
              const labels = nodes.map((n) => d.canvasNodeLabel(n));
              d.state.canvasInstances = new Map([
                ["i1", { revisionNumber: 3 }],
                ["i2", { revisionNumber: null }],
              ]);
              return {
                fields,
                labels,
                instanceKnown: d.canvasNodeLabel({ type: "instance", props: { instanceId: "i1", params: { a: 1, b: 2 } } }),
                instanceUnknown: d.canvasNodeLabel({ type: "instance", props: { instanceId: "i9" } }),
                instanceNoRevision: d.canvasNodeLabel({ type: "instance", props: { instanceId: "i2" } }),
              };
            }"""
        )
        self.assertEqual([row["field"] for row in result["fields"]],
                         ["text", "label", "label", "source", "name", "label"])
        self.assertEqual(result["fields"][0]["label"], "文本")
        self.assertEqual(result["fields"][0]["value"], "T")
        self.assertEqual(result["labels"][0], "T")
        self.assertEqual(result["labels"][2], "link")
        self.assertEqual(result["labels"][3], "s.png")
        self.assertEqual(result["labels"][4], "slot main")
        self.assertEqual(result["labels"][5], "container")
        self.assertIn("第 3 次修订", result["instanceKnown"])
        self.assertIn("2 项", result["instanceKnown"])
        self.assertIn("实例", result["instanceUnknown"])
        self.assertIn("?", result["instanceNoRevision"])


class UiStateTests(_ModuleInternalsCase):
    def test_save_state_covers_all_kinds(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const rows = {};
              for (const kind of ["idle", "saved", "dirty", "saving", "failed", "conflict", "other"]) {
                d.setCanvasSaveState(kind);
                rows[kind] = {
                  text: d.elements.canvasSaveState.textContent,
                  retry: d.elements.canvasRetry.hidden,
                  fork: d.elements.canvasFork.hidden,
                  note: d.elements.canvasDirtyNote.hidden,
                };
              }
              d.setCanvasSaveState("saved", "custom");
              rows.custom = d.elements.canvasSaveState.textContent;
              return rows;
            }"""
        )
        self.assertEqual(result["idle"]["text"], "未载入画布")
        self.assertEqual(result["saved"]["text"], "已保存（服务已确认）")
        self.assertEqual(result["dirty"]["text"], "有未保存编辑…")
        self.assertEqual(result["saving"]["text"], "保存中…")
        self.assertIn("保存失败", result["failed"]["text"])
        self.assertIn("保存冲突", result["conflict"]["text"])
        self.assertEqual(result["other"]["text"], "other")
        self.assertEqual(result["custom"], "custom")
        self.assertFalse(result["failed"]["retry"])
        self.assertFalse(result["conflict"]["fork"])
        self.assertFalse(result["failed"]["note"])
        self.assertFalse(result["conflict"]["note"])
        self.assertTrue(result["idle"]["retry"])
        self.assertTrue(result["idle"]["fork"])
        self.assertTrue(result["idle"]["note"])

    def test_mark_busy_applies_and_restores(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const button = document.createElement("button");
              button.textContent = "保存";
              button.dataset.busyLabel = "正在保存";
              document.body.append(button);
              button.focus();
              const release = d.markBusy(button);
              const busy = { text: button.textContent, disabled: button.disabled,
                             aria: button.getAttribute("aria-busy") };
              release();
              const restored = { text: button.textContent, disabled: button.disabled,
                                 aria: button.getAttribute("aria-busy"),
                                 focused: document.activeElement === button };
              const plain = document.createElement("button");
              plain.textContent = "普通";
              document.body.append(plain);
              const releasePlain = d.markBusy(plain);
              const defaultLabel = plain.textContent;
              releasePlain();
              return { busy, restored, defaultLabel };
            }"""
        )
        self.assertEqual(result["busy"], {"text": "正在保存", "disabled": True, "aria": "true"})
        self.assertEqual(result["restored"]["text"], "保存")
        self.assertFalse(result["restored"]["disabled"])
        self.assertIsNone(result["restored"]["aria"])
        self.assertTrue(result["restored"]["focused"])
        self.assertEqual(result["defaultLabel"], "处理中…")

    def test_selection_reads_and_rendering(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              d.state.canvasDocument = { boards: [
                { id: "b1", nodes: [
                  { id: "n1", type: "text", props: {} },
                  { id: "n2", type: "button", props: {} },
                ] },
                { id: "b2", nodes: [] },
              ] };
              d.state.canvasBoardId = "b2";
              const fallback = d.activeBoard().id;
              d.state.canvasBoardId = "missing";
              const first = d.activeBoard().id;
              d.state.canvasBoardId = "b1";
              d.state.canvasSelection = ["n1"];
              d.renderCanvasSelection();
              const one = d.elements.canvasSelection.textContent;
              d.state.canvasSelection = ["n1", "n2"];
              d.renderCanvasSelection();
              const two = d.elements.canvasSelection.textContent;
              d.state.canvasSelection = [];
              d.renderCanvasSelection();
              const none = d.elements.canvasSelection.textContent;
              d.state.canvasDocument = null;
              const noBoard = d.activeBoard();
              const noNodes = d.selectedNodes();
              return { fallback, first, one, two, none, noBoard, noNodes };
            }"""
        )
        self.assertEqual(result["fallback"], "b2")
        self.assertEqual(result["first"], "b1")
        self.assertEqual(result["one"], "已选择 text 节点")
        self.assertEqual(result["two"], "已选择 2 个节点")
        self.assertEqual(result["none"], "未选择任何节点")
        self.assertIsNone(result["noBoard"])
        self.assertEqual(result["noNodes"], [])

    def test_unsaved_edit_detection_covers_states(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const rows = {};
              d.state.retainedCanvasDraft = { any: 1 };
              rows.retained = d.canvasHasUnsavedEdits();
              d.state.retainedCanvasDraft = null;
              d.state.canvasProject = null;
              rows.noProject = d.canvasHasUnsavedEdits();
              d.state.canvasProject = { projectId: "p" };
              d.state.canvasQueue = [{}];
              rows.queued = d.canvasHasUnsavedEdits();
              d.state.canvasQueue = [];
              d.state.canvasSaveState = "failed";
              rows.failed = d.canvasHasUnsavedEdits();
              d.state.canvasSaveState = "saved";
              d.state.canvasInFlight = Promise.resolve();
              rows.inFlight = d.canvasHasUnsavedEdits();
              d.state.canvasInFlight = null;
              rows.clean = d.canvasHasUnsavedEdits();
              return rows;
            }"""
        )
        self.assertTrue(result["retained"])
        self.assertFalse(result["noProject"])
        self.assertTrue(result["queued"])
        self.assertTrue(result["failed"])
        self.assertTrue(result["inFlight"])
        self.assertFalse(result["clean"])

    def test_resolve_discard_restores_and_drops_held_commands(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const a = { id: "a" }, b = { id: "b" };
              d.state.canvasQueue = [a, b];
              d.state.canvasDiscardHold = new Set([a]);
              d.resolveCanvasDiscard({ restore: true });
              const restored = d.state.canvasQueue.map((item) => item.id);
              d.state.canvasQueue = [a, b];
              d.state.canvasDiscardHold = new Set([a]);
              d.resolveCanvasDiscard({ restore: false });
              const dropped = d.state.canvasQueue.map((item) => item.id);
              return { restored, dropped };
            }"""
        )
        self.assertEqual(result["restored"], ["a", "b"])
        self.assertEqual(result["dropped"], ["b"])

    def test_commit_navigation_handles_session_failure(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              d.state.sessionFailed = true;
              const blocked = d.commitProjectNavigation("p1");
              const blockedState = { current: d.state.currentProjectId,
                server: d.state.serverCurrentProjectId,
                navigationBlocked: d.state.navigationBlocked };
              d.state.sessionFailed = false;
              d.state.currentProjectId = null;
              const changed = d.commitProjectNavigation("p1");
              const unchanged = d.commitProjectNavigation("p1");
              return { blocked, blockedState, changed, unchanged,
                       current: d.state.currentProjectId,
                       server: d.state.serverCurrentProjectId,
                       blockedFlag: d.state.navigationBlocked };
            }"""
        )
        self.assertFalse(result["blocked"])
        self.assertIsNone(result["blockedState"]["current"])
        self.assertIsNone(result["blockedState"]["server"])
        self.assertFalse(result["blockedState"]["navigationBlocked"])
        self.assertTrue(result["changed"])
        self.assertTrue(result["unchanged"])
        self.assertEqual(result["current"], "p1")
        self.assertEqual(result["server"], "p1")
        self.assertFalse(result["blockedFlag"])


class DialogTests(_ModuleInternalsCase):
    def test_alert_dialog_cancel_and_confirm(self) -> None:
        self.page.evaluate(
            """() => { window.__dialog = window.__dpb.openDialog({message: "继续？", text: false}); }"""
        )
        expect(self.page.locator("#dpb-dialog")).to_be_visible()
        self.assertEqual(
            self.page.evaluate("() => document.querySelector('#dpb-dialog .dialog-box').getAttribute('role')"),
            "alertdialog",
        )
        self.page.locator(".dialog-cancel").click()
        self.assertFalse(self.page.evaluate("() => window.__dialog"))

        self.page.evaluate(
            """() => { window.__dialog = window.__dpb.openDialog({message: "继续？", text: false}); }"""
        )
        self.page.locator(".dialog-ok").click()
        self.assertTrue(self.page.evaluate("() => window.__dialog"))

    def test_text_dialog_enter_escape_and_default(self) -> None:
        self.page.evaluate(
            """() => { window.__dialog = window.__dpb.openDialog({message: "名字", defaultValue: "默认", text: true}); }"""
        )
        input_box = self.page.locator("#dpb-dialog input")
        self.assertEqual(input_box.input_value(), "默认")
        self.page.keyboard.press("Enter")
        self.assertEqual(self.page.evaluate("() => window.__dialog"), "默认")

        self.page.evaluate(
            """() => { window.__dialog = window.__dpb.openDialog({message: "名字", text: true}); }"""
        )
        self.page.keyboard.press("Escape")
        self.assertIsNone(self.page.evaluate("() => window.__dialog"))

    def test_a_second_dialog_finishes_the_first(self) -> None:
        self.page.evaluate(
            """() => {
              window.__first = window.__dpb.openDialog({message: "先", text: false});
              window.__second = window.__dpb.openDialog({message: "后", defaultValue: "x", text: true});
            }"""
        )
        self.assertFalse(self.page.evaluate("() => window.__first"))
        self.page.locator(".dialog-cancel").click()
        self.assertIsNone(self.page.evaluate("() => window.__second"))


class _CanvasInternalsCase(_ModuleInternalsCase):
    def setUp(self) -> None:
        self.h = WorkbenchHarness(consume_bootstrap=False)
        self.addCleanup(self.h.stop)
        self.page = _BROWSER.new_page()
        self.addCleanup(self.page.close)
        self.page.goto(self.h.runtime.bootstrap_url)
        expect(self.page.locator("#session-state")).to_contain_text("会话有效")
        source = self.page.evaluate("() => fetch('/app.js').then(r => r.text())")
        marker = "\nstartSession();"
        self.assertIn(marker, source)
        source = source[: source.rfind(marker)]
        names = sorted(set(re.findall(
            r"^(?:async )?function ([A-Za-z_$][\w$]*)\s*\(", source, re.M
        )))
        source += "\nexport { state, elements, " + ", ".join(names) + " };\n"
        self.page.route(
            "**/app-canvas-internals.js",
            lambda route: route.fulfill(
                status=200, body=source,
                content_type="text/javascript; charset=utf-8",
                headers={"Cache-Control": "no-store"},
            ),
        )
        self.page.evaluate(
            "async () => { window.__dpb = await import('/app-canvas-internals.js'); }"
        )

    def _prepare_canvas(self) -> None:
        self.page.evaluate(
            """() => {
              const d = window.__dpb;
              d.state.token = "test-token";
              d.state.sessionFailed = false;
              d.state.projects = [{ projectId: "p1", name: "P",
                connectionState: "connected", grantScopes: ["read", "write"] }];
              d.state.canvasProject = { projectId: "p1", name: "P" };
              d.state.canvas = { canvasId: "c1", counter: 1 };
              d.state.canvasCounter = 1;
              d.state.canvasBoardId = "b1";
              d.state.canvasSelection = [];
              d.elements.canvasPanel.hidden = false;
              d.state.canvasQueue = [];
              d.state.canvasDiscardHold = new Set();
              d.state.canvasDocument = { name: "画布", boards: [{
                id: "b1", name: "首页", width: 1000, height: 800,
                nodes: [
                  { id: "n1", type: "text", props: { text: "A" },
                    layout: { x: 10, y: 10, width: 100, height: 50, z: 0 }, children: [] },
                  { id: "n2", type: "container", props: {},
                    layout: { x: 200, y: 100, width: 200, height: 100, z: 1 }, children: [] },
                ],
                flowEdges: [],
              }] };
              const stage = d.elements.canvasStage;
              stage.getBoundingClientRect = () => ({ left: 0, top: 0, right: 800,
                bottom: 600, width: 800, height: 600 });
              d.elements.canvasViewport.setPointerCapture = () => {};
              d.state.canvasView = { scale: 1, x: 0, y: 0 };
            }"""
        )

    def test_pointer_gestures_cover_pan_box_move_and_resize(self) -> None:
        self._prepare_canvas()
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const nodeEl = document.createElement("div");
              nodeEl.className = "canvas-node";
              nodeEl.dataset.nodeId = "n1";
              const resizeEl = document.createElement("div");
              resizeEl.className = "canvas-node canvas-resize-handle";
              resizeEl.dataset.nodeId = "n2";
              const plain = document.createElement("div");
              const ev = (target, extra) => ({ button: 0, altKey: false, shiftKey: false,
                metaKey: false, ctrlKey: false, clientX: 10, clientY: 10, pointerId: 1,
                preventDefault() {}, target, ...extra });
              d.updateCanvasGesture({ clientX: 1, clientY: 1 });
              d.endCanvasGesture({ shiftKey: false });
              d.beginCanvasGesture(ev(plain, { altKey: true }));
              d.updateCanvasGesture({ clientX: 40, clientY: 50 });
              d.endCanvasGesture({ shiftKey: false });
              const panned = { ...d.state.canvasView };
              d.beginCanvasGesture(ev(plain, { altKey: false }));
              d.updateCanvasGesture({ clientX: 200, clientY: 200 });
              d.endCanvasGesture({ shiftKey: false });
              const boxed = [...d.state.canvasSelection];
              d.state.canvasSelection = ["n2"];
              d.beginCanvasGesture(ev(plain, { altKey: false }));
              d.updateCanvasGesture({ clientX: 0, clientY: 0 });
              d.updateCanvasGesture({ clientX: 300, clientY: 300 });
              d.endCanvasGesture({ shiftKey: true });
              const boxedAdditive = [...d.state.canvasSelection];
              d.beginCanvasGesture(ev(nodeEl, { clientX: 20, clientY: 20 }));
              d.updateCanvasGesture({ clientX: 50, clientY: 60 });
              d.endCanvasGesture({ shiftKey: false });
              const moved = d.state.canvasDocument.boards[0].nodes[0].layout;
              d.state.canvasSelection = ["n2"];
              d.beginCanvasGesture(ev(resizeEl, { clientX: 200, clientY: 100 }));
              d.updateCanvasGesture({ clientX: 260, clientY: 160 });
              d.endCanvasGesture({ shiftKey: false });
              const resized = d.state.canvasDocument.boards[0].nodes[1].layout;
              d.state.canvasQueue = [];
              clearTimeout(d.state.canvasTimers.debounce);
              clearTimeout(d.state.canvasTimers.deadline);
              return { panned, boxed, boxedAdditive, moved, resized };
            }"""
        )
        self.assertEqual(result["panned"], {"scale": 1, "x": 30, "y": 40})
        self.assertEqual(result["boxed"], ["n1"])
        self.assertIn("n2", result["boxedAdditive"])
        self.assertGreater(result["moved"]["x"], 10)
        self.assertGreater(result["moved"]["y"], 10)
        self.assertEqual(result["resized"]["width"], 260)
        self.assertEqual(result["resized"]["height"], 160)

    def test_canvas_keydown_covers_every_branch(self) -> None:
        self._prepare_canvas()
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const keys = [];
              const send = (key, extra = {}) => {
                const event = { key, shiftKey: false, ctrlKey: false, metaKey: false,
                  preventDefault() { keys.push(key); }, target: document.body, ...extra };
                d.canvasKeydown(event);
              };
              d.state.canvasSelection = ["n1"];
              const positions = [];
              for (const key of ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"]) {
                send(key);
                const { x, y } = d.state.canvasDocument.boards[0].nodes[0].layout;
                positions.push([x, y]);
              }
              d.state.canvasSelection = ["n1"];
              send("d", { ctrlKey: true });
              const duplicateCount = d.state.canvasDocument.boards[0].nodes.length;
              send("g", { ctrlKey: true });
              send("a", { ctrlKey: true });
              const selectedAll = [...d.state.canvasSelection];
              send("Escape");
              const escaped = [...d.state.canvasSelection];
              send("+");
              const zoomedIn = d.state.canvasView.scale;
              send("-");
              const zoomedOut = d.state.canvasView.scale;
              send("Tab");
              d.state.canvasSelection = ["n2"];
              send("Delete");
              const remaining = d.state.canvasDocument.boards[0].nodes.map((n) => n.id);
              const deletedSelection = [...d.state.canvasSelection];
              d.state.canvas = null;
              send("ArrowLeft");
              d.state.canvasQueue = [];
              clearTimeout(d.state.canvasTimers.debounce);
              clearTimeout(d.state.canvasTimers.deadline);
              return { keys, selectedAll, positions, duplicateCount, escaped, zoomedIn, zoomedOut, remaining, deletedSelection };
            }"""
        )
        self.assertIn("ArrowLeft", result["keys"])
        self.assertNotIn("Tab", result["keys"])
        self.assertIn("+", result["keys"])
        self.assertIn("-", result["keys"])
        self.assertTrue({"n1", "n2"} <= set(result["selectedAll"]))
        self.assertEqual(result["positions"], [[9, 10], [10, 10], [10, 9], [10, 10]])
        self.assertEqual(result["duplicateCount"], 3)
        self.assertEqual(result["escaped"], [])
        self.assertAlmostEqual(result["zoomedIn"], 1.1)
        self.assertAlmostEqual(result["zoomedOut"], 1)
        self.assertNotIn("n2", result["remaining"])
        self.assertEqual(result["deletedSelection"], [])

    def test_flush_canvas_queue_covers_success_and_failures(self) -> None:
        self._prepare_canvas()
        self.page.route(
            "**/api/v1/projects/p1/actions/canvases/c1/commands",
            lambda route: route.fulfill(
                status=200,
                json={"result": {"canvas": {"canvasId": "c1", "counter": 2},
                                  "document": {"boards": []}, "history": {}},
                      "counter": 2},
            ),
        )
        self.assertTrue(
            self.page.evaluate(
                """async () => {
                  const d = window.__dpb;
                  d.state.canvasQueue = [{ kind: "node-props", boardId: "b1",
                    nodeId: "n1", props: { text: "B" } }];
                  return await d.flushCanvasQueue();
                }"""
            )
        )
        self.assertEqual(
            self.page.evaluate("() => window.__dpb.state.canvasSaveState"), "saved"
        )
        self.assertFalse(self.page.evaluate("() => window.__dpb.flushCanvasQueue()"))
        self.assertFalse(
            self.page.evaluate(
                """async () => { const d = window.__dpb; d.state.canvas = null;
                  return await d.flushCanvasQueue(); }"""
            )
        )
        self._prepare_canvas()
        self.assertFalse(
            self.page.evaluate(
                """async () => { const d = window.__dpb;
                  const held = { kind: "node-props", boardId: "b1", nodeId: "n1", props: {} };
                  d.state.canvasQueue = [held];
                  d.state.canvasDiscardHold = new Set([held]);
                  return await d.flushCanvasQueue(); }"""
            )
        )
        self._prepare_canvas()
        self.assertFalse(
            self.page.evaluate(
                """async () => { const d = window.__dpb; d.state.token = null;
                  d.state.canvasQueue = [{ kind: "node-props", boardId: "b1",
                    nodeId: "n1", props: {} }];
                  return await d.flushCanvasQueue(); }"""
            )
        )

    def test_flush_canvas_queue_reports_conflict_and_generic_failure(self) -> None:
        self._prepare_canvas()
        self.page.route(
            "**/api/v1/projects/p1/actions/canvases/c1/commands",
            lambda route: route.fulfill(
                status=409, json={"error": {"message": "conflict", "code": "conflict"}}
            ),
        )
        self.assertFalse(
            self.page.evaluate(
                """async () => { const d = window.__dpb;
                  d.state.canvasQueue = [{ kind: "node-props", boardId: "b1",
                    nodeId: "n1", props: {} }];
                  return await d.flushCanvasQueue(); }"""
            )
        )
        self.assertEqual(
            self.page.evaluate("() => window.__dpb.state.canvasSaveState"), "conflict"
        )
        self.page.unroute("**/api/v1/projects/p1/actions/canvases/c1/commands")
        self.page.route(
            "**/api/v1/projects/p1/actions/canvases/c1/commands",
            lambda route: route.fulfill(
                status=500, json={"error": {"message": "boom", "code": "internal"}}
            ),
        )
        self._prepare_canvas()
        self.assertFalse(
            self.page.evaluate(
                """async () => { const d = window.__dpb;
                  d.state.canvasQueue = [{ kind: "node-props", boardId: "b1",
                    nodeId: "n1", props: {} }];
                  return await d.flushCanvasQueue(); }"""
            )
        )
        self.assertEqual(
            self.page.evaluate("() => window.__dpb.state.canvasSaveState"), "failed"
        )

    def test_undo_redo_success_conflict_and_failure(self) -> None:
        self._prepare_canvas()
        self.page.route(
            "**/api/v1/projects/p1/actions/canvases/c1/undo",
            lambda route: route.fulfill(
                status=200, json={"result": {"canvas": {"canvasId": "c1",
                    "counter": 2}, "document": {"boards": []}}, "counter": 2}
            ),
        )
        self.page.evaluate("async () => await window.__dpb.canvasUndoRedo('undo')")
        self.assertEqual(
            self.page.evaluate("() => window.__dpb.state.canvasSaveState"), "saved"
        )
        self.page.unroute("**/api/v1/projects/p1/actions/canvases/c1/undo")
        self.page.route(
            "**/api/v1/projects/p1/actions/canvases/c1/redo",
            lambda route: route.fulfill(
                status=409, json={"error": {"message": "conflict", "code": "conflict"}}
            ),
        )
        self.page.evaluate("async () => await window.__dpb.canvasUndoRedo('redo')")
        self.assertEqual(
            self.page.evaluate("() => window.__dpb.state.canvasSaveState"), "conflict"
        )
        self.page.unroute("**/api/v1/projects/p1/actions/canvases/c1/redo")
        self.page.route(
            "**/api/v1/projects/p1/actions/canvases/c1/redo",
            lambda route: route.fulfill(
                status=500, json={"error": {"message": "boom", "code": "internal"}}
            ),
        )
        self.page.evaluate("async () => await window.__dpb.canvasUndoRedo('redo')")
        self.assertFalse(
            self.page.evaluate("() => document.querySelector('#canvas-error').hidden")
        )

    def test_place_asset_on_canvas_success_and_failure(self) -> None:
        self._prepare_canvas()
        self.page.route(
            "**/api/v1/projects/p1/actions/instances",
            lambda route: route.fulfill(
                status=200, json={"result": {"instanceId": "i1", "assetId": "a1",
                    "revisionNumber": 1}}
            ),
        )
        self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              d.elements.canvasPanel.hidden = false;
              await d.placeAssetOnCanvas({ assetId: "a1", name: "A" }, { x: 12, y: 34 });
            }"""
        )
        node = self.page.evaluate(
            "() => window.__dpb.state.canvasDocument.boards[0].nodes.slice(-1)[0]"
        )
        self.assertEqual(node["type"], "instance")
        self.assertEqual(node["layout"]["x"], 12)
        self.assertEqual(node["layout"]["y"], 34)
        self.page.unroute("**/api/v1/projects/p1/actions/instances")
        self.page.route(
            "**/api/v1/projects/p1/actions/instances",
            lambda route: route.fulfill(
                status=500, json={"error": {"message": "boom", "code": "internal"}}
            ),
        )
        self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              await d.placeAssetOnCanvas({ assetId: "a1", name: "A" }, {});
            }"""
        )
        self.assertFalse(
            self.page.evaluate("() => document.querySelector('#canvas-error').hidden")
        )

    def test_node_spacing_and_content_cover_leaf_and_container(self) -> None:
        self._prepare_canvas()
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const queued = () => d.state.canvasQueue.length;
              d.state.canvasSelection = ["n1"];
              d.applyNodeSpacing();
              const leafQueue = queued();
              d.state.canvasSelection = ["n2"];
              d.elements.propGap.value = "";
              d.elements.propPadding.value = "";
              d.elements.propDirection.value = "";
              d.elements.propAlign.value = "";
              d.elements.propColumns.value = "";
              d.applyNodeSpacing();
              const emptyQueue = queued();
              d.elements.propGap.value = "8px";
              d.elements.propPadding.value = "4px";
              d.elements.propDirection.value = "horizontal";
              d.elements.propAlign.value = "center";
              d.elements.propColumns.value = "2";
              d.applyNodeSpacing();
              const fullQueue = queued();
              const props = d.state.canvasQueue[0].props;
              d.state.canvasSelection = ["n1"];
              d.elements.propContent.value = "新文本";
              d.applyNodeContent();
              const content = d.state.canvasDocument.boards[0].nodes[0].props.text;
              const contentQueue = queued();
              d.state.canvasSelection = ["n1", "n2"];
              d.applyNodeContent();
              const multipleQueue = queued();
              d.state.canvasQueue = [];
              clearTimeout(d.state.canvasTimers.debounce);
              clearTimeout(d.state.canvasTimers.deadline);
              return { leafQueue, emptyQueue, fullQueue, props, content, contentQueue, multipleQueue };
            }"""
        )
        self.assertEqual(result["leafQueue"], 0)
        self.assertEqual(result["emptyQueue"], 0)
        self.assertEqual(result["fullQueue"], 1)
        self.assertEqual(result["content"], "新文本")
        self.assertEqual(result["contentQueue"], 2)
        self.assertEqual(result["multipleQueue"], 2)
        self.assertEqual(result["props"], {"gap": "8px", "padding": "4px",
                                           "direction": "horizontal", "align": "center",
                                           "columns": 2})


class _LoaderInternalsCase(_ModuleInternalsCase):
    def project(self, name: str = "Loader") -> dict:
        directory = self.h.make_directory(name.lower().replace(" ", "-"))
        (directory / "brand.md").write_text("# Brand\n", encoding="utf-8")
        registered = self.h.register(directory, name=name)
        assert registered.status == 200, registered.text
        result = registered.json["result"]
        result["canonicalPath"] = str(directory.resolve())
        granted = self.h.grant(project_id=result["projectId"], scopes=["read", "write"],
                               expected_counter=0)
        assert granted.status == 200, granted.text
        return result

    def set_project_state(self, project: dict) -> None:
        self.page.evaluate(
            """([project, token]) => {
              const d = window.__dpb;
              d.state.token = token;
              d.state.projects = [{ ...project, connectionState: "connected",
                grantScopes: ["read", "write"] }];
              d.state.ownerProject = project;
              d.state.proposalsProject = project;
              d.state.workProject = project;
              d.state.tokensProject = project;
              d.state.documentProject = project;
              d.state.canvasProject = project;
              d.state.lifeProject = project;
              d.state.assetsProject = project;
              d.state.contextProjectId = project.projectId;
              d.state.tokensAsset = { assetId: "a1", name: "tokens" };
              d.state.canvas = { canvasId: "c1", counter: 1 };
              d.state.canvasCounter = 1;
              d.state.canvasBoardId = "b1";
              for (const key of ["ownerPanel", "proposalsPanel", "workPanel",
                                 "tokensPanel", "documentPanel", "canvasPanel",
                                 "lifePanel", "settingsPanel"]) {
                if (d.elements[key]) d.elements[key].hidden = false;
              }
            }""",
            [project, self.h.token],
        )


class EmptyStateLoaderTests(_LoaderInternalsCase):
    def test_loaders_are_noops_without_their_state(self) -> None:
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const names = [
                "loadOwnerRuns", "loadOwnerConfirmations", "loadLifecycle",
                "loadArchiveOverview", "loadBlobIntegrity", "loadProposals",
                "loadWorkRequests", "loadTokenDocument", "loadTokenValidation",
                "loadTokenDiff", "loadTokenAffected", "loadSnapshots",
                "loadCanvas", "loadProjectInstances", "loadOwnerRun",
              ];
              const failed = [];
              let requests = 0;
              const originalFetch = window.fetch;
              window.fetch = (...args) => { requests += 1; return originalFetch(...args); };
              for (const name of names) {
                if (typeof d[name] !== "function") { failed.push(name + ":missing"); continue; }
                try { await d[name](); } catch (error) { failed.push(name + ":" + error); }
              }
              for (const [name, arg] of [
                ["renderWorkDetail", null], ["renderProposals", null],
                ["renderCanvasProps", null], ["renderWorkList", null],
                ["renderScheme", null],
              ]) {
                if (typeof d[name] !== "function") { failed.push(name + ":missing"); continue; }
                try { d[name](arg); } catch (error) { failed.push(name + ":" + error); }
              }
              window.fetch = originalFetch;
              return { failed, requests, canvas: d.state.canvas, project: d.state.currentProjectId };
            }"""
        )
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["requests"], 0)
        self.assertIsNone(result["canvas"])
        self.assertIsNone(result["project"])


class FailurePathLoaderTests(_LoaderInternalsCase):
    def test_every_loader_reports_a_server_failure(self) -> None:
        project = self.project()
        self.set_project_state(project)
        self.page.route(
            "**/api/v1/**",
            lambda route: route.fulfill(
                status=500,
                json={"error": {"message": "boom", "code": "internal"}},
            ),
        )
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const failed = [];
              const cases = [
                ["loadOwnerRuns", "ownerError"],
                ["loadOwnerConfirmations", "ownerError"],
                ["loadLifecycle", "lifeError"],
                ["loadArchiveOverview", "lifeError"],
                ["loadProposals", "proposalsError"],
                ["loadWorkRequests", "workError"],
                ["loadTokenDocument", "tokensError"],
                ["loadTokenValidation", "tokensError"],
                ["loadTokenAffected", "tokensError"],
                ["loadSnapshots", "canvasError"],
                ["loadProjectInstances", "canvasError"],
              ];
              for (const [name, errorKey] of cases) {
                if (typeof d[name] !== "function") { failed.push(name + ":missing"); continue; }
                d.elements[errorKey].hidden = true;
                d.elements[errorKey].textContent = "";
                try { await d[name](); } catch (error) { failed.push(name + ":" + error); continue; }
                if (!d.elements[errorKey] || d.elements[errorKey].hidden || !d.elements[errorKey].textContent.includes("boom")) {
                  failed.push(name + ":no-error");
                }
              }
              return failed;
            }"""
        )
        self.assertEqual(result, [])


class SuccessPathLoaderTests(_LoaderInternalsCase):
    def test_owner_runs_and_detail_render_from_a_real_projection(self) -> None:
        project = self.project("Owner")
        projection_dir = (
            self.h.workspace / "owner" / ".design-playbook" / "runs" / "run-1"
        )
        projection_dir.mkdir(parents=True, exist_ok=True)
        (projection_dir / "projection.json").write_text(
            """{
              "version": "owner-projection/v1",
              "runId": "run-1",
              "owner": "run-console",
              "projectId": "%s",
              "runner": "design-playbook run-console",
              "generatedAt": "2026-12-03T00:00:00Z",
              "artifacts": [],
              "criteria": [{"criterionId": "c-1", "verdict": "pass",
                "evidenceHashes": ["sha256:%s"]}],
              "evidence": [{"evidenceId": "e-1", "kind": "screenshot",
                "hash": "sha256:%s", "criterionId": "c-1"}],
              "findings": []
            }""" % (project["projectId"], "a" * 64, "a" * 64),
            encoding="utf-8",
        )
        self.set_project_state(project)
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              d.state.ownerProject = d.state.projects[0];
              await d.loadOwnerRuns();
              const options = d.elements.ownerRun.options.length;
              await d.loadOwnerConfirmations();
              return { options,
                       criteria: d.elements.ownerCriteria.textContent,
                       confirmations: d.elements.ownerConfirmations.textContent };
            }"""
        )
        self.assertEqual(result["options"], 1)
        self.assertIn("c-1", result["criteria"])
        self.assertIn("还没有人工确认", result["confirmations"])

    def test_proposals_empty_list_renders(self) -> None:
        project = self.project("Proposals")
        self.set_project_state(project)
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              await d.loadProposals();
              return { empty: d.elements.proposalsEmpty.hidden,
                       items: d.elements.proposalItems.textContent,
                       error: d.elements.proposalsError.hidden,
                       errorText: d.elements.proposalsError.textContent };
            }"""
        )
        self.assertTrue(result["error"], result)
        self.assertFalse(result["empty"])
        self.assertEqual(result["items"], "")

    def test_work_requests_empty_list_renders(self) -> None:
        project = self.project("Work")
        self.set_project_state(project)
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              await d.loadWorkRequests();
              return { text: d.elements.workList.textContent,
                       error: d.elements.workError.hidden };
            }"""
        )
        self.assertTrue(result["error"], result)
        self.assertIn("还没有任务请求", result["text"])

    def test_lifecycle_and_archive_views_load(self) -> None:
        project = self.project("Life")
        self.set_project_state(project)
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              await d.loadLifecycle();
              const life = d.elements.lifeList.textContent;
              await d.loadArchiveOverview();
              const archive = d.elements.lifeOverviewList.textContent;
              return { life, archive, note: d.elements.lifeOverviewNote.textContent, lifeError: d.elements.lifeError.hidden };
            }"""
        )
        self.assertTrue(result["lifeError"], result)
        self.assertIn("该过滤条件下没有资产", result["life"])
        self.assertIn("还没有页面、方案、提案或运行记录", result["archive"])
        self.assertIn("项目：Life", result["note"])
        self.assertIn("页面 0 · 方案 0 · 提案 0 · 运行 0", result["note"])

    def test_blob_integrity_and_backup_create(self) -> None:
        project = self.project("Backup")
        self.set_project_state(project)
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              await d.loadBlobIntegrity();
              const integrity = d.elements.settingsDiagnostics.textContent;
              await d.createBackup();
              return { integrity, backup: d.elements.backupNote.textContent,
                path: d.elements.backupVerifyPath.value,
                restorePath: d.elements.restorePath.value,
                error: d.elements.settingsError.hidden };
            }"""
        )
        self.assertIn("内容完整性", result["integrity"])
        self.assertTrue(result["error"], result)
        self.assertIn("已创建备份", result["backup"])
        self.assertIn("含凭证：否", result["backup"])
        self.assertIn("含源仓库：否", result["backup"])
        self.assertTrue(Path(result["path"]).is_file(), result)
        self.assertEqual(result["path"], result["restorePath"])


class ClientEntrypointNoContextTests(_ModuleInternalsCase):
    def test_read_entrypoints_are_noops_without_context(self) -> None:
        names = [
            "loadProjects", "loadProposals", "loadAssets", "loadDocument",
            "loadTokenDocument", "loadTokenValidation", "loadTokenAffected",
            "loadTokenDiff", "loadCanvases", "loadCanvas", "loadProjectInstances",
            "loadSnapshots", "loadWorkRequests", "loadOwnerRuns", "loadOwnerRun",
            "loadOwnerConfirmations", "loadLifecycle", "loadArchiveOverview",
            "loadLifeReferences", "loadBlobIntegrity",
        ]
        result = self.page.evaluate(
            """async (names) => {
              const d = window.__dpb;
              const errors = [];
              let requests = 0;
              const originalFetch = window.fetch;
              window.fetch = (...args) => { requests += 1; return originalFetch(...args); };
              for (const name of names) {
                if (typeof d[name] !== "function") { errors.push(name + ":missing"); continue; }
                try {
                  const value = d[name]();
                  if (value && typeof value.then === "function") await value;
                } catch (error) { errors.push(name + ":" + String(error)); }
              }
              window.fetch = originalFetch;
              return { errors, requests, canvas: d.state.canvas, project: d.state.currentProjectId };
            }""",
            names,
        )
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["requests"], 0)
        self.assertIsNone(result["canvas"])
        self.assertIsNone(result["project"])

class ClientRendererEmptyStateTests(_ModuleInternalsCase):
    def test_renderers_handle_empty_state(self) -> None:
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const errors = [];
              const rendered = {};
              const observations = {
                renderProjects: () => !d.elements.listEmpty.hidden && d.elements.table.hidden,
                renderRemovedProjects: () => d.elements.removedProjects.hidden,
                renderAssets: () => !d.elements.assetsEmpty.hidden && d.elements.assetItems.childElementCount === 0,
                renderAssetDetail: () => d.elements.assetDetailHeading.textContent === "A" && d.elements.assetDocumentControls.hidden,
                renderPreviewExternal: () => d.elements.assetPreviewExternal.hidden,
                renderDocumentValidation: () => d.elements.documentValidation.textContent.includes("校验通过 · 0 项"),
                renderInstance: () => d.elements.instanceFrame.hidden && d.elements.instanceVariants.textContent === "",
                renderThemeOptions: () => d.elements.tokensTheme.options.length === 1 && d.elements.tokensTheme.options[0].textContent === "默认（不加主题）",
                renderTokenValidation: () => d.elements.tokensValidation.textContent.includes("校验通过"),
                renderCanvasNodes: () => d.elements.canvasStage.childElementCount === 0,
                renderCanvasSelection: () => d.elements.canvasSelection.textContent === "未选择任何节点",
                renderCanvasProps: () => d.elements.canvasNodeProps.hidden && d.elements.canvasBoardProps.hidden,
                renderFlows: () => d.elements.flowList.textContent === "",
                renderScheme: () => d.elements.schemeNote.textContent === "",
                renderContext: () => d.elements.contextState.textContent === "还没有上下文选择。",
                renderWorkContextNote: () => d.elements.workContextNote.textContent.includes("还没有上下文选择"),
                renderWorkDetail: () => d.elements.workDetail.hidden,
                renderWorkList: () => d.elements.workList.textContent.includes("还没有任务请求"),
                renderLifeList: () => d.elements.lifeList.childElementCount === 0,
                renderArchiveOverview: () => d.elements.lifeOverviewList.textContent.includes("还没有页面、方案、提案或运行记录"),
                renderDiagnostics: () => d.elements.settingsDiagnostics.textContent.includes("已登记项目：0"),
              };
              const run = async (name, call) => {
                if (typeof d[name] !== "function") { errors.push(name + ":missing"); return; }
                try { await call(); rendered[name] = observations[name](); } catch (error) { errors.push(name + ":" + String(error)); }
              };
              d.state.projects = [];
              d.state.removedProjects = [];
              d.state.assets = [];
              d.state.assetsProject = { projectId: "p1", name: "P" };
              d.state.selectedAsset = { assetId: "a1", name: "A", kind: "markdown" };
              d.state.selectedAssetId = "a1";
              d.state.documentProject = { projectId: "p1", name: "P" };
              d.state.documentAsset = null;
              d.state.tokensProject = { projectId: "p1", name: "P" };
              d.state.tokensAsset = null;
              d.state.canvasProject = null;
              d.state.canvas = null;
              d.state.canvasDocument = { boards: [] };
              d.state.canvasSelection = [];
              d.state.workProject = null;
              d.state.context = null;
              d.state.lifeProject = null;
              d.state.lifeData = null;
              await run("renderProjects", () => d.renderProjects());
              await run("renderRemovedProjects", () => d.renderRemovedProjects());
              await run("renderAssets", () => d.renderAssets());
              await run("renderAssetDetail", () => d.renderAssetDetail({ name: "A", kind: "markdown", lifecycle: "draft", capabilities: [], manifest: [] }));
              await run("renderPreviewExternal", () => d.renderPreviewExternal({ externalResources: [] }));
              await run("renderDocumentValidation", () => d.renderDocumentValidation({ valid: true, errors: [] }));
              await run("renderInstance", () => d.renderInstance(null));
              await run("renderThemeOptions", () => d.renderThemeOptions([]));
              await run("renderTokenValidation", () => d.renderTokenValidation({ valid: true, errors: [] }));
              await run("renderCanvasNodes", () => d.renderCanvasNodes([]));
              await run("renderCanvasSelection", () => d.renderCanvasSelection());
              await run("renderCanvasProps", () => d.renderCanvasProps());
              await run("renderFlows", () => d.renderFlows());
              await run("renderScheme", () => d.renderScheme(null));
              await run("renderContext", () => d.renderContext(null));
              await run("renderWorkContextNote", () => d.renderWorkContextNote());
              await run("renderWorkDetail", () => d.renderWorkDetail(null));
              await run("renderWorkList", () => d.renderWorkList());
              await run("renderLifeList", () => d.renderLifeList());
              await run("renderArchiveOverview", () => d.renderArchiveOverview({
                project: { name: "P", archived: false }, pages: [], schemes: [],
                proposals: [], runs: [] }));
              await run("renderDiagnostics", () => d.renderDiagnostics());
              return { errors, rendered };
            }"""
        )
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["rendered"]), 21)
        for name, observed in result["rendered"].items():
            with self.subTest(renderer=name):
                self.assertIs(observed, True, name)

class ClientVerbTests(_ModuleInternalsCase):
    def _ready(self, panel: str = "proposalsPanel") -> None:
        self.page.evaluate(
            """(panel) => {
              const d = window.__dpb;
              d.state.token = "test-token";
              d.state.sessionFailed = false;
              const project = { projectId: "p1", name: "P",
                canonicalPath: "C:/work", grantScopes: ["read", "write"] };
              d.state.projects = [{ ...project, connectionState: "connected" }];
              d.state.proposalsProject = project;
              d.state.lifeProject = project;
              d.state.tokensProject = project;
              d.state.workProject = project;
              d.state.tokensAsset = { assetId: "a1", name: "tokens" };
              for (const key of ["proposalsPanel", "lifePanel", "tokensPanel",
                                 "workPanel", "settingsPanel", "canvasPanel"]) {
                if (d.elements[key]) d.elements[key].hidden = false;
              }
              if (panel === "workPanel") {
                d.state.workSelectedId = "req1";
                d.state.workRequests = [{ requestId: "req1", title: "T",
                  state: "waiting-for-agent", targetStack: "static-html",
                  counter: 1, contextDigest: "sha256:digest" }];
              }
            }""",
            panel,
        )

    def test_project_archive_and_notes_proposal(self) -> None:
        self._ready()
        self.page.route(
            "**/api/v1/projects/p1/actions/project-archive",
            lambda route: route.fulfill(status=200, json={"result": {"ok": True}}),
        )
        self.page.route(
            "**/api/v1/projects/p1/lifecycle",
            lambda route: route.fulfill(status=200, json={"assets": [], "counts": {}}),
        )
        self.page.evaluate("async () => await window.__dpb.projectArchive(true)")
        self.page.wait_for_timeout(100)
        self.assertIn(
            "项目已归档", self.page.evaluate("() => window.__dpb.elements.live.textContent")
        )
        self.page.fill("#notes-path", "")
        self.page.evaluate(
            """() => window.__dpb.proposeNotes({ preventDefault() {} })"""
        )
        self.page.wait_for_timeout(100)
        self.assertIn(
            "说明提案需要", self.page.evaluate("() => window.__dpb.elements.live.textContent")
        )
        self.page.route(
            "**/api/v1/projects/p1/actions/notes-propose",
            lambda route: route.fulfill(
                status=200, json={"result": {"proposal": {
                    "proposalId": "pr1", "state": "pending",
                    "changes": [{"path": "notes.md"}]}}}
            ),
        )
        self.page.fill("#notes-path", "notes.md")
        self.page.fill("#notes-text", "说明内容")
        self.page.evaluate(
            """() => window.__dpb.proposeNotes({ preventDefault() {} })"""
        )
        expect(self.page.locator("#notes-result")).to_contain_text("pr1")


class BranchGapTests(_ModuleInternalsCase):
    """internal unit：验证缺失上下文、错误响应与迟到应答的可观察契约。"""

    def _install_fetch_control(self) -> None:
        self.page.evaluate(
            """() => {
              window.__controlFetch = () => {
                const original = window.fetch;
                const queue = [];
                window.fetch = (input, init) => new Promise((resolve, reject) => {
                  queue.push({ input, init, resolve, reject });
                });
                return {
                  queue,
                  respond(index, status, payload) {
                    const body = payload === undefined ? "" : JSON.stringify(payload);
                    queue[index].resolve(new Response(body, {
                      status,
                      headers: { "Content-Type": "application/json" },
                    }));
                  },
                  restore() { window.fetch = original; },
                };
              };
            }"""
        )

    def test_project_dialog_actions_cover_cancel_and_failure_paths(self) -> None:
        self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const s = d.state;
              const p1 = { projectId: "p1", name: "P1", canonicalPath: "C:/p1",
                grantScopes: ["read", "write"], counter: 1 };
              s.token = "test-token";
              s.sessionFailed = false;
              s.projects = [p1];
              s.currentProjectId = "p1";
              s.serverCurrentProjectId = "p1";
              s.proposalsProject = p1;
              s.ownerProject = p1;
              s.lifeProject = p1;
              d.elements.ownerPanel.hidden = false;
              d.elements.proposalsPanel.hidden = false;
              window.__actionProject = p1;
              window.__dialogRequests = [];
              window.fetch = async (input, init) => { window.__dialogRequests.push({ url: String(input), method: init && init.method }); return new Response(
                JSON.stringify({ error: { message: "boom", code: "internal" } }),
                { status: 500, headers: { "Content-Type": "application/json" } }
              ); };
            }"""
        )
        cancel_actions = [
            "window.__dpb.removeProject(window.__actionProject)",
            "window.__dpb.editGrants(window.__actionProject)",
            "window.__dpb.renameProject(window.__actionProject)",
            "window.__dpb.deleteProjectData(window.__actionProject)",
            "window.__dpb.rebindProject(window.__actionProject)",
            "window.__dpb.backflowOwnerObject('r1', 'object', 'o1')",
            "window.__dpb.confirmOwnerObject('r1', 'object', 'o1', 'sha256:x')",
            "window.__dpb.recoverProposal({ proposalId: 'pr1' }, 'reapply')",
            "window.__dpb.applyProposal({ proposalId: 'pr1', digest: 'sha256:x', changes: [] })",
        ]
        for expression in cancel_actions:
            self.page.evaluate(f"() => {{ window.__task = {expression}; }}")
            expect(self.page.locator("#dpb-dialog")).to_be_visible()
            self.page.locator(".dialog-cancel").click()
            self.page.evaluate("async () => await window.__task")
            self.page.wait_for_timeout(20)

        self.assertEqual(self.page.evaluate("() => window.__dialogRequests"), [])

        ok_actions = [
            "window.__dpb.removeProject(window.__actionProject)",
            "window.__dpb.editGrants(window.__actionProject)",
            "window.__dpb.renameProject(window.__actionProject)",
            "window.__dpb.deleteProjectData(window.__actionProject)",
            "window.__dpb.rebindProject(window.__actionProject)",
            "window.__dpb.backflowOwnerObject('r1', 'object', 'o1')",
            "window.__dpb.confirmOwnerObject('r1', 'object', 'o1', 'sha256:x')",
            "window.__dpb.recoverProposal({ proposalId: 'pr1' }, 'rollback')",
            "window.__dpb.applyProposal({ proposalId: 'pr1', digest: 'sha256:x', changes: [] })",
        ]
        error_keys = ["listError"] * 5 + ["ownerError"] * 2 + ["proposalsError"] * 2
        for expression, error_key in zip(ok_actions, error_keys, strict=True):
            self.page.evaluate(
                "(key) => { const e = window.__dpb.elements[key]; e.hidden = true; e.textContent = ''; window.__dialogRequests = []; }",
                error_key,
            )
            self.page.evaluate(f"() => {{ window.__task = {expression}; }}")
            expect(self.page.locator("#dpb-dialog")).to_be_visible()
            self.page.locator(".dialog-ok").click()
            self.page.evaluate("async () => await window.__task")
            result = self.page.evaluate(
                "(key) => ({hidden: window.__dpb.elements[key].hidden, text: window.__dpb.elements[key].textContent, requests: window.__dialogRequests})",
                error_key,
            )
            self.assertFalse(result["hidden"], expression)
            self.assertIn("boom", result["text"], expression)
            self.assertEqual(sum(request["method"] == "POST" for request in result["requests"]), 1, expression)
            expect(self.page.locator("#dpb-dialog")).to_be_hidden()

    def test_async_actions_cover_generic_failure_paths(self) -> None:
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              const p1 = { projectId: "p1", name: "P1", canonicalPath: "C:/p1",
                grantScopes: ["read", "write"], connectionState: "connected" };
              const setup = () => {
                s.token = "test-token";
                s.sessionFailed = false;
                s.projects = [p1];
                s.currentProjectId = "p1";
                s.serverCurrentProjectId = "p1";
                s.proposalsProject = p1;
                s.proposals = [];
                s.assetsProject = p1;
                s.assets = [];
                s.selectedAsset = null;
                s.tokensProject = p1;
                s.tokensAsset = { assetId: "t1", name: "tokens", kind: "tokens" };
                s.tokensBuffer = null;
                s.documentProject = p1;
                s.documentAsset = { assetId: "a1", kind: "page", name: "p" };
                s.documentBuffer = null;
                s.canvasProject = p1;
                s.canvas = { canvasId: "c1", counter: 1 };
                s.canvasDocument = { boards: [{ id: "b1", nodes: [], flowEdges: [] }] };
                s.canvasBoardId = "b1";
                s.canvasSelection = [];
                s.canvasQueue = [];
                s.canvasInFlight = null;
                s.canvasSaveState = "idle";
                s.canvasInstances = new Map();
                s.ownerProject = p1;
                d.elements.ownerRun.replaceChildren(new Option("R1", "r1"));
                d.elements.ownerRun.value = "r1";
                s.ownerRuns = [];
                s.ownerRun = null;
                s.lifeProject = p1;
                s.lifeSelected = { assetId: "la1", counter: 1, name: "life" };
                s.workProject = p1;
                s.workRequests = [];
                s.workSelectedId = null;
                s.context = { contextSelectionId: "ctx-1" };
                s.contextProjectId = "p1";
                for (const key of ["assetsPanel", "tokensPanel", "documentPanel",
                                   "canvasPanel", "workPanel", "ownerPanel",
                                   "lifePanel", "proposalsPanel", "settingsPanel"]) {
                  d.elements[key].hidden = false;
                }
              };
              let requests = 0;
              window.fetch = async () => { requests += 1; return new Response(
                JSON.stringify({ error: { message: "boom", code: "internal" } }),
                { status: 500, headers: { "Content-Type": "application/json" } }
              ); };
              const event = { preventDefault() {} };
              const calls = [
                ["loadAssets", []],
                ["loadCanvases", []],
                ["loadProjectInstances", []],
                ["loadCanvas", ["c1"]],
                ["loadSnapshots", []],
                ["loadOwnerRuns", []],
                ["loadOwnerRun", ["r1"]],
                ["loadOwnerConfirmations", []],
                ["loadLifecycle", []],
                ["loadArchiveOverview", []],
                ["loadLifeReferences", []],
                ["loadWorkRequests", []],
                ["selectWorkRequest", ["r1"]],
                ["loadTokenDocument", []],
                ["loadTokenValidation", []],
                ["loadTokenAffected", []],
                ["loadTokenDiff", []],
                ["loadDocument", []],
                ["renderInstance", []],
                ["createDocument", ["page"]],
                ["createSnapshot", []],
                ["runComparison", []],
                ["canvasUndoRedo", ["undo"]],
                ["projectArchive", [true]],
                ["lifeVerb", ["delete", {}]],
                ["loadBlobIntegrity", []],
                ["createBackup", []],
                ["restoreBackup", []],
                ["proposeBaseline", [event]],
                ["distillCandidate", [event]],
                ["createWorkRequest", []],
                ["createCanvas", [event]],
              ];
              const errors = [];
              const observed = {};
              const target = {
                loadAssets: "assetsError", loadCanvases: "canvasError",
                loadProjectInstances: "canvasError", loadCanvas: "canvasError",
                loadSnapshots: "canvasError", loadOwnerRuns: "ownerError",
                loadOwnerRun: "ownerError", loadOwnerConfirmations: "ownerError",
                loadLifecycle: "lifeError", loadArchiveOverview: "lifeError",
                loadLifeReferences: "lifeError", loadWorkRequests: "workError",
                selectWorkRequest: "workError", loadTokenDocument: "tokensError",
                loadTokenValidation: "tokensError", loadTokenAffected: "tokensError",
                loadTokenDiff: "tokensError", loadDocument: "documentError",
                renderInstance: "documentError", createDocument: "assetsError",
                createSnapshot: "canvasError", runComparison: "canvasError",
                canvasUndoRedo: "canvasError", projectArchive: "lifeError",
                lifeVerb: "lifeError", loadBlobIntegrity: "settingsError",
                createBackup: "settingsError", restoreBackup: "settingsError",
                proposeBaseline: "tokensError", distillCandidate: "documentError",
                createWorkRequest: "workError", createCanvas: "canvasError",
              };
              for (const [name, args] of calls) {
                setup();
                const errorElement = d.elements[target[name]];
                errorElement.textContent = "";
                errorElement.hidden = true;
                const before = requests;
                if (name === "runComparison") {
                  d.elements.compareLeft.replaceChildren(new Option("S1", "s1"));
                  d.elements.compareRight.replaceChildren(new Option("S2", "s2"));
                }
                if (name === "restoreBackup") {
                  d.elements.restorePath.value = "C:/backup";
                  d.elements.restoreTarget.value = "C:/restore";
                }
                if (name === "proposeBaseline") {
                  d.elements.tokensBaselinePath.value = "tokens.json";
                }
                if (name === "distillCandidate") {
                  d.elements.distillNodes.value = "n1";
                  d.elements.distillName.value = "Candidate";
                }
                if (name === "createWorkRequest") {
                  d.elements.workTitle.value = "Title";
                  d.elements.workGoal.value = "Goal";
                }
                if (name === "canvasUndoRedo") {
                  s.canvasQueue = [{ kind: "board-rename", boardId: "b1", name: "x" }];
                }
                try {
                  await d[name](...args);
                  observed[name] = { requests: requests - before,
                    visible: !errorElement.hidden,
                    text: errorElement.textContent };
                } catch (error) {
                  errors.push(name + ": " + error.message);
                }
              }
              return { errors, observed };
            }"""
        )
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["observed"]), 32)
        for name, observed in result["observed"].items():
            with self.subTest(action=name):
                self.assertEqual(observed["requests"], 1, observed)
                self.assertTrue(observed["visible"], observed)
                self.assertIn("boom", observed["text"], observed)

    def test_load_canvas_and_token_diff_cover_stale_and_empty_paths(self) -> None:
        self._install_fetch_control()
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              s.token = "test-token";
              s.sessionFailed = false;
              const p1 = { projectId: "p1", name: "P1", canonicalPath: "C:/p1",
                grantScopes: ["read", "write"] };
              const p2 = { ...p1, projectId: "p2" };
              s.projects = [p1, p2];
              const respondWhenReady = (control, index, status, payload) =>
                new Promise((resolve, reject) => {
                  let tries = 0;
                  const tick = () => {
                    if (control.queue.length > index) {
                      control.respond(index, status, payload);
                      resolve();
                    } else if (++tries > 300) {
                      reject(new Error("request " + index + " never started"));
                    } else {
                      setTimeout(tick, 10);
                    }
                  };
                  tick();
                });
              const canvasResults = {};
              const runCanvas = async (response, mutate) => {
                const control = window.__controlFetch();
                const label = response.label || "canvas";
                try {
                  const promise = d.loadCanvas("c2");
                  if (mutate) mutate();
                  await respondWhenReady(control, 0, response.status, response.body)
                    .catch((error) => { throw new Error(label + ": " + error.message); });
                  if (response.second) {
                    await respondWhenReady(control, 1, 200, response.second)
                      .catch((error) => { throw new Error(label + ": " + error.message); });
                  }
                  await promise;
                  canvasResults[label] = {
                    canvas: s.canvas && s.canvas.canvasId,
                    board: s.canvasBoardId, requests: control.queue.length,
                    error: d.elements.canvasError.hidden,
                    text: d.elements.canvasError.textContent,
                  };
                } finally {
                  control.restore();
                }
              };

              s.canvasProject = p1;
              s.canvas = null;
              s.canvasDocument = null;
              s.canvasQueue = [];
              d.elements.canvasPanel.hidden = false;
              await runCanvas({ label: "plain", status: 200, body: {
                canvas: { canvasId: "c2", counter: 1 }, document: {}, history: {},
              }, second: { snapshots: [] } });

              s.canvasProject = p1;
              s.canvas = null;
              s.canvasDocument = null;
              await runCanvas({ label: "with-old", status: 200, body: {
                canvas: { canvasId: "c2", counter: 1 },
                document: { boards: [{ id: "b1", nodes: [], flowEdges: [] }] }, history: {},
              }, second: { snapshots: [] } });

              s.canvasProject = p1;
              s.canvas = null;
              await runCanvas({ label: "error", status: 500, body: {
                error: { message: "boom", code: "internal" },
              } });

              s.canvasProject = p1;
              s.canvas = null;
              await runCanvas({ label: "stale", status: 200, body: {
                canvas: { canvasId: "c2", counter: 1 }, document: { boards: [] }, history: {},
              } }, () => { s.canvasProject = p2; });
              s.canvasProject = p1;

              s.tokensProject = p1;
              s.tokensAsset = { assetId: "t1", name: "tokens" };
              d.elements.tokensPanel.hidden = false;
              let control = window.__controlFetch();
              let promise = d.loadTokenDiff();
              await respondWhenReady(control, 0, 200, {
                from: { revisionNumber: 1 }, to: { revisionNumber: 2 },
                counts: { changed: 0, added: 0, removed: 0 },
                changed: [], added: [], removed: [],
              });
              await promise;
              control.restore();
              const empty = d.elements.tokensDiff.textContent;

              control = window.__controlFetch();
              promise = d.loadTokenDiff();
              await respondWhenReady(control, 0, 422, {
                error: { message: "none", code: "invalid-input" },
              });
              await promise;
              control.restore();
              const missing = d.elements.tokensDiffCounts.textContent;

              control = window.__controlFetch();
              promise = d.loadTokenDiff();
              s.tokensAsset = { assetId: "t2", name: "tokens2" };
              d.elements.tokensDiff.textContent = "新目标保留内容";
              await respondWhenReady(control, 0, 200, {
                from: { revisionNumber: 1 }, to: { revisionNumber: 2 },
                counts: { changed: 0, added: 0, removed: 0 },
                changed: [], added: [], removed: [],
              });
              await promise;
              control.restore();
              const staleDiff = d.elements.tokensDiff.textContent;
              s.tokensAsset = { assetId: "t1", name: "tokens" };

              control = window.__controlFetch();
              promise = d.loadTokenDiff();
              await respondWhenReady(control, 0, 500, {
                error: { message: "boom", code: "internal" },
              });
              await promise;
              control.restore();
              return { empty, missing, canvasResults, staleDiff,
                diffError: d.elements.tokensError.textContent,
                diffErrorHidden: d.elements.tokensError.hidden };
            }"""
        )
        self.assertIn("没有差异", result["empty"])
        self.assertIn("两个可比较", result["missing"])
        canvases = result["canvasResults"]
        self.assertEqual(canvases["plain"]["canvas"], "c2")
        self.assertIsNone(canvases["plain"]["board"])
        self.assertEqual(canvases["with-old"]["canvas"], "c2")
        self.assertEqual(canvases["with-old"]["board"], "b1")
        self.assertEqual(canvases["plain"]["requests"], 2)
        self.assertEqual(canvases["with-old"]["requests"], 2)
        self.assertIsNone(canvases["error"]["canvas"])
        self.assertFalse(canvases["error"]["error"])
        self.assertIn("boom", canvases["error"]["text"])
        self.assertIsNone(canvases["stale"]["canvas"])
        self.assertEqual(canvases["stale"]["requests"], 1)
        self.assertEqual(result["staleDiff"], "新目标保留内容")
        self.assertFalse(result["diffErrorHidden"])
        self.assertIn("boom", result["diffError"])

    def test_canvas_gesture_covers_box_and_resize_edges(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              const s = d.state;
              s.canvasProject = { projectId: "p1", name: "P" };
              s.canvas = { canvasId: "c1", counter: 1 };
              s.canvasBoardId = "b1";
              s.canvasSelection = [];
              s.canvasDocument = { boards: [{ id: "b1", nodes: [
                { id: "n1", type: "text", props: { text: "A" },
                  layout: { x: 10, y: 10, width: 100, height: 50, z: 0 }, children: [] },
                { id: "n2", type: "container", props: {},
                  layout: { x: 200, y: 100, width: 200, height: 100, z: 1 }, children: [] },
              ], flowEdges: [] }] };
              d.elements.canvasStage.getBoundingClientRect = () => ({
                left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600,
              });
              d.elements.canvasViewport.setPointerCapture = () => {};
              const plain = document.createElement("div");
              const nodeEl = document.createElement("div");
              nodeEl.className = "canvas-node";
              nodeEl.dataset.nodeId = "n1";
              const resizeEl = document.createElement("div");
              resizeEl.className = "canvas-node canvas-resize-handle";
              resizeEl.dataset.nodeId = "n2";
              const ev = (target, extra) => ({ button: 0, altKey: false, shiftKey: false,
                metaKey: false, ctrlKey: false, clientX: 10, clientY: 10, pointerId: 1,
                preventDefault() {}, target, ...extra });

              // Box gesture ended before any overlay exists.
              d.beginCanvasGesture(ev(plain, { altKey: false }));
              d.endCanvasGesture({ shiftKey: false });

              const noOverlay = [...s.canvasSelection];

              // Tiny box stays under the three-pixel threshold.
              d.beginCanvasGesture(ev(plain, { altKey: false }));
              d.updateCanvasGesture({ clientX: 11, clientY: 11 });
              d.endCanvasGesture({ shiftKey: false });

              const tinyBox = [...s.canvasSelection];

              // A normal box selects the enclosed node.
              d.beginCanvasGesture(ev(plain, { altKey: false }));
              d.updateCanvasGesture({ clientX: 200, clientY: 200 });
              d.endCanvasGesture({ shiftKey: false });
              const selected = [...d.state.canvasSelection];

              // The board disappears before the box ends.
              d.beginCanvasGesture(ev(plain, { altKey: false }));
              d.updateCanvasGesture({ clientX: 200, clientY: 200 });
              d.state.canvasDocument = null;
              d.endCanvasGesture({ shiftKey: false });

              // A move gesture with no board left.
              d.state.canvasDocument = { boards: [{ id: "b1", nodes: [
                { id: "n1", type: "text", props: { text: "A" },
                  layout: { x: 10, y: 10, width: 100, height: 50, z: 0 }, children: [] },
              ], flowEdges: [] }] };
              d.beginCanvasGesture(ev(nodeEl, { clientX: 20, clientY: 20 }));
              d.state.canvasDocument = null;
              d.endCanvasGesture({ shiftKey: false });

              // Resize without moving keeps the original dimensions.
              d.state.canvasDocument = { boards: [{ id: "b1", nodes: [
                { id: "n2", type: "container", props: {},
                  layout: { x: 200, y: 100, width: 200, height: 100, z: 1 }, children: [] },
              ], flowEdges: [] }] };
              d.beginCanvasGesture(ev(resizeEl, { clientX: 300, clientY: 200 }));
              d.endCanvasGesture({ shiftKey: false });

              const unchangedSize = { ...s.canvasDocument.boards[0].nodes[0].layout };

              // Resize after the node vanished.
              d.beginCanvasGesture(ev(resizeEl, { clientX: 300, clientY: 200 }));
              d.state.canvasDocument = { boards: [{ id: "b1", nodes: [], flowEdges: [] }] };
              d.endCanvasGesture({ shiftKey: false });
              return { selected, noOverlay, tinyBox, unchangedSize,
                queue: s.canvasQueue, nodes: s.canvasDocument.boards[0].nodes,
                overlay: Boolean(d.elements.canvasStage.querySelector(".canvas-box")) };
            }"""
        )
        self.assertEqual(result["selected"], ["n1"])
        self.assertEqual(result["noOverlay"], [])
        self.assertEqual(result["tinyBox"], [])
        self.assertEqual(result["unchangedSize"], {"x": 200, "y": 100, "width": 200, "height": 100, "z": 1})
        self.assertEqual(result["queue"], [])
        self.assertEqual(result["nodes"], [])
        self.assertFalse(result["overlay"])

    def test_upgrade_instance_covers_guard_and_race_paths(self) -> None:
        self._install_fetch_control()
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              s.token = "test-token";
              s.sessionFailed = false;
              const p1 = { projectId: "p1", name: "P1", canonicalPath: "C:/p1",
                grantScopes: ["read", "write"], connectionState: "connected" };
              const node = { id: "n1", type: "instance", props: { instanceId: "i1" },
                layout: { x: 0, y: 0, width: 10, height: 10, z: 0 }, children: [] };
              const textNode = { id: "n2", type: "text", props: { text: "T" },
                layout: { x: 0, y: 0, width: 10, height: 10, z: 0 }, children: [] };
              const prep = () => {
                s.canvasProject = p1;
                s.canvas = { canvasId: "c1", counter: 1 };
                s.canvasBoardId = "b1";
                s.canvasSelection = ["n1"];
                s.canvasInstances = new Map();
                s.canvasDocument = { boards: [{ id: "b1", nodes: [node, textNode],
                  flowEdges: [] }] };
                d.elements.canvasPanel.hidden = false;
              };
              const respondWhenReady = (control, index, status, payload) =>
                new Promise((resolve, reject) => {
                  let tries = 0;
                  const tick = () => {
                    if (control.queue.length > index) {
                      control.respond(index, status, payload);
                      resolve();
                    } else if (++tries > 300) {
                      reject(new Error("request " + index + " never started"));
                    } else {
                      setTimeout(tick, 10);
                    }
                  };
                  tick();
                });
              const run = async (responses, mutateBefore) => {
                prep();
                if (mutateBefore) mutateBefore();
                const control = window.__controlFetch();
                try {
                  const promise = d.upgradeInstance();
                  for (const [index, status, payload, mutate] of responses) {
                    await respondWhenReady(control, index, status, payload);
                    if (mutate) mutate();
                  }
                  await promise;
                  return control.queue.map(({ input, init }) => ({
                    url: String(input), method: (init && init.method) || "GET",
                    body: init && init.body ? JSON.parse(init.body) : null,
                  }));
                } finally {
                  control.restore();
                }
              };

              let guardRequests = 0;
              const originalFetch = window.fetch;
              window.fetch = (...args) => { guardRequests += 1; return originalFetch(...args); };
              prep();
              s.canvasSelection = [];
              await d.upgradeInstance();
              prep();
              s.canvasSelection = ["n2"];
              await d.upgradeInstance();
              prep();
              s.canvasProject = null;
              await d.upgradeInstance();

              window.fetch = originalFetch;
              const missing = await run([[0, 200, { instances: [] }]]);
              const success = await run([
                [0, 200, { instances: [{ instanceId: "i1", assetId: "a1", assetCounter: 1 }] }],
                [1, 200, { result: { updatedInstanceIds: ["i1"] } }],
                [2, 200, { instances: [] }],
              ]);
              await new Promise((resolve) => setTimeout(resolve, 30));
              const successText = d.elements.live.textContent;
              const failure = await run([
                [0, 200, { instances: [{ instanceId: "i1", assetId: "a1", assetCounter: 1 }] }],
                [1, 500, { error: { message: "boom", code: "internal" } }],
              ]);
              const errorText = d.elements.canvasError.textContent;
              const stale = await run([
                [0, 200, { instances: [{ instanceId: "i1", assetId: "a1", assetCounter: 1 }] },
                  () => { s.canvasProject = { ...p1, projectId: "p2" }; }],
              ]);
              return { successText, errorText, guardRequests, missing, success, failure, stale };
            }"""
        )
        self.assertIn("实例已升级", result["successText"])
        self.assertIn("boom", result["errorText"])
        self.assertEqual(result["guardRequests"], 0)
        for key, methods in {"missing": ["GET"], "success": ["GET", "POST", "GET"], "failure": ["GET", "POST"], "stale": ["GET"]}.items():
            self.assertEqual([request["method"] for request in result[key]], methods, key)
        self.assertEqual(result["success"][1]["body"]["instanceIds"], ["i1"])
        self.assertEqual(result["success"][1]["body"]["operation"]["expectedCounter"], 1)

    def test_set_current_project_covers_changed_and_error_paths(self) -> None:
        self._install_fetch_control()
        page_errors: list[str] = []
        self.page.on("pageerror", lambda error: page_errors.append(str(error)))
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              s.token = "test-token";
              s.sessionFailed = false;
              const p1 = { projectId: "p1", name: "P1", canonicalPath: "C:/p1",
                grantScopes: ["read", "write"], counter: 1, connectionState: "connected" };
              const p2 = { ...p1, projectId: "p2", name: "P2", canonicalPath: "C:/p2" };
              const reset = () => {
                s.projects = [p1, p2];
                s.currentProjectId = null;
                s.serverCurrentProjectId = null;
                s.navigationBlocked = false;
                s.canvas = null;
                s.canvasProject = null;
                s.canvasQueue = [];
                s.canvasSaveState = "idle";
                s.canvasInFlight = null;
                s.retainedCanvasDraft = null;
                s.sessionFailed = false;
              };
              const respondWhenReady = (control, index, status, payload) =>
                new Promise((resolve, reject) => {
                  let tries = 0;
                  const tick = () => {
                    if (control.queue.length > index) {
                      control.respond(index, status, payload);
                      resolve();
                    } else if (++tries > 300) {
                      reject(new Error("request " + index + " never started"));
                    } else {
                      setTimeout(tick, 10);
                    }
                  };
                  tick();
                });
              const run = async (project, response, mutate) => {
                const control = window.__controlFetch();
                try {
                  const promise = d.setCurrentProject(project);
                  if (mutate) mutate();
                  await respondWhenReady(control, 0, response.status, response.body);
                  if (response.second) {
                    await respondWhenReady(control, 1, response.secondStatus || 200, response.second);
                  }
                  return await Promise.race([
                    promise,
                    new Promise((_, reject) => setTimeout(
                      () => reject(new Error("setCurrentProject timeout")), 3000)),
                  ]);
                } catch (error) {
                  throw new Error(
                    "setCurrentProject " + project.projectId + ":" + response.status +
                    ": " + error.message
                  );
                } finally {
                  control.restore();
                }
              };

              reset();
              const success = await run(p1, { status: 200, body: {} });

              reset();
              s.currentProjectId = "p1";
              s.serverCurrentProjectId = "p1";
              const unchanged = await run(p1, { status: 200, body: {
                projects: [p1, p2], currentProjectId: "p1",
              } });

              reset();
              const cleared = await run(p1, { status: 200, body: {
                projects: [], currentProjectId: null,
              } });

              reset();
              s.currentProjectId = "p1";
              s.serverCurrentProjectId = "p1";
              s.canvasProject = p1;
              s.canvas = { canvasId: "c1" };
              s.canvasQueue = [{}];
              s.canvasSaveState = "failed";
              const blocked = await run(p1, { status: 200, body: {} });

              reset();
              const conflict = await run(p2, { status: 409, body: {
                error: { message: "conflict", code: "conflict" },
              }, second: { projects: [p1, p2], currentProjectId: "p2" } });

              reset();
              const unauthorized = await run(p2, { status: 401, body: {
                error: { message: "expired", code: "unauthorized" },
              }, second: { error: { message: "expired", code: "unauthorized" } },
                secondStatus: 401 });

              return { success, unchanged, cleared, blocked, conflict, unauthorized };
            }"""
        )
        self.assertIs(result["success"], True)
        self.assertIs(result["unchanged"], True)
        self.assertIs(result["cleared"], False)
        self.assertIs(result["blocked"], False)
        self.assertIs(result["conflict"], False)
        self.assertIs(result["unauthorized"], False)
        self.assertEqual(page_errors, [])

    def test_loaders_cover_empty_payloads_and_stale_tokens(self) -> None:
        self._install_fetch_control()
        page_errors: list[str] = []
        self.page.on("pageerror", lambda error: page_errors.append(str(error)))
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              s.token = "test-token";
              s.sessionFailed = false;
              const project = { projectId: "p1", name: "P", canonicalPath: "C:/work",
                grantScopes: ["read", "write"], connectionState: "connected" };
              const errors = [];
              const observed = {};
              const respondWhenReady = (control, index, status, payload) =>
                new Promise((resolve, reject) => {
                  let tries = 0;
                  const tick = () => {
                    if (control.queue.length > index) {
                      control.respond(index, status, payload);
                      resolve();
                    } else if (++tries > 300) {
                      reject(new Error("request " + index + " never started"));
                    } else {
                      setTimeout(tick, 10);
                    }
                  };
                  tick();
                });
              const run = async (name, setup, respond, mutate) => {
                setup();
                const control = window.__controlFetch();
                try {
                  const promise = d[name]();
                  if (mutate) mutate();
                  await respond(control);
                  await Promise.race([
                    promise,
                    new Promise((_, reject) => setTimeout(
                      () => reject(new Error("timeout")), 3000)),
                  ]);
                  return control.queue.length;
                } catch (error) {
                  errors.push(name + ": " + error.message);
                  return control.queue.length;
                } finally {
                  control.restore();
                }
              };

              await run("loadProposals", () => {
                s.proposalsProject = project;
                d.elements.proposalsPanel.hidden = false;
              }, (control) => control.respond(0, 200, {}));

              observed.proposalsEmpty = !d.elements.proposalsEmpty.hidden;
              observed.proposals = [...s.proposals];
              const staleRequests = await run("loadProposals", () => {
                s.proposalsProject = project;
                d.elements.proposalsPanel.hidden = false;
              }, (control) => {
                control.respond(0, 200, { proposals: [{ proposalId: "pr1" }] });
              }, () => { s.proposalsProject = { ...project, projectId: "p2" }; });
              if (staleRequests !== 1) {
                errors.push("stale loadProposals issued " + staleRequests + " requests");
              }
              observed.staleProposals = [...s.proposals];
              observed.staleRequests = staleRequests;
              s.proposalsProject = project;

              await run("loadTokenDocument", () => {
                s.tokensProject = project;
                s.tokensAsset = { assetId: "t1", name: "tokens" };
                d.elements.tokensPanel.hidden = false;
              }, (control) => control.respond(0, 200, { source: { revisionNumber: 2 } }));

              observed.tokenStatus = d.elements.tokensStatus.textContent;
              observed.themeCount = d.elements.tokensTheme.options.length;
              await run("loadTokenAffected", () => {
                s.tokensProject = project;
                s.tokensAsset = { assetId: "t1", name: "tokens" };
                d.elements.tokensPanel.hidden = false;
              }, (control) => control.respond(0, 200, { note: "", components: [], instances: [] }));

              observed.affected = d.elements.tokensAffected.textContent;
              await run("loadDocument", () => {
                s.documentProject = project;
                s.documentAsset = { assetId: "a1", kind: "page", name: "p" };
                d.elements.documentPanel.hidden = false;
              }, (control) => control.respond(0, 200, { source: { revisionNumber: 1 } }));

              observed.malformedDocument = {
                status: d.elements.documentStatus.textContent,
                errorHidden: d.elements.documentError.hidden,
                errorText: d.elements.documentError.textContent,
              };
              await run("loadDocument", () => {}, (control) => control.respond(0, 200, {
                layout: { nodes: [] }, validation: { valid: true, errors: [] },
                source: { revisionNumber: 1 },
              }));
              observed.documentStatus = d.elements.documentStatus.textContent;
              await run("loadOwnerRuns", () => {
                s.ownerProject = project;
                d.elements.ownerPanel.hidden = false;
              }, async (control) => {
                control.respond(0, 200, {
                  runs: [
                    { runId: "r1", state: "unknown", reason: "" },
                    { runId: "r2", state: "ready", owner: "o", criteria: "c" },
                  ],
                });
                await respondWhenReady(control, 1, 200, {
                  runId: "r2", owner: "o", criteria: [], evidence: [],
                  findings: [], verdictSource: "x",
                });
              });

              observed.ownerOptions = [...d.elements.ownerRun.options].map((o) => ({value: o.value, disabled: o.disabled}));
              observed.ownerSelected = d.elements.ownerRun.value;
              observed.ownerNote = d.elements.ownerRunNote.textContent;
              await run("loadCanvas", () => {
                s.canvasProject = project;
                s.canvas = { canvasId: "old" };
                s.canvasDocument = null;
                d.elements.canvasPanel.hidden = false;
              }, (control) => control.respond(0, 200, { document: { boards: [] } }),
                () => { s.sessionFailed = true; });
              observed.terminalCanvas = s.canvas && s.canvas.canvasId;
              observed.terminalDocument = s.canvasDocument;
              s.sessionFailed = false;
              s.canvas = null;

              await run("loadTokenDocument", () => {
                s.tokensProject = project;
                s.tokensAsset = { assetId: "t1", name: "tokens" };
                d.elements.tokensPanel.hidden = false;
              }, (control) => {
                d.elements.tokensDocument.value = "新令牌内容";
                control.respond(0, 200, {});
                s.tokensAsset = { assetId: "t2", name: "tokens2" };
              });
              observed.staleTokenText = d.elements.tokensDocument.value;
              return { errors, observed };
            }"""
        )
        self.assertEqual(result["errors"], [])
        observed = result["observed"]
        self.assertTrue(observed["proposalsEmpty"])
        self.assertEqual(observed["proposals"], [])
        self.assertEqual(observed["staleProposals"], [])
        self.assertEqual(observed["staleRequests"], 1)
        self.assertIn("编辑器内容来自草稿", observed["tokenStatus"])
        self.assertEqual(observed["themeCount"], 1)
        self.assertIn("没有已登记的引用", observed["affected"])
        self.assertFalse(observed["malformedDocument"]["errorHidden"])
        self.assertEqual(observed["malformedDocument"]["status"], "")
        self.assertIn("读取文档失败", observed["malformedDocument"]["errorText"])
        self.assertIn("unknown", observed["malformedDocument"]["errorText"])
        self.assertIn("文档来自草稿", observed["documentStatus"])
        self.assertEqual(observed["ownerOptions"], [{"value": "r1", "disabled": True}, {"value": "r2", "disabled": False}])
        self.assertEqual(observed["ownerSelected"], "r2")
        self.assertIn("工作台不重新裁决", observed["ownerNote"])
        self.assertEqual(observed["terminalCanvas"], "old")
        self.assertIsNone(observed["terminalDocument"])
        self.assertEqual(observed["staleTokenText"], "新令牌内容")
        self.assertEqual(page_errors, [])

    def test_render_instance_covers_empty_declarations_and_failure(self) -> None:
        self._install_fetch_control()
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              s.token = "test-token";
              s.sessionFailed = false;
              const project = { projectId: "p1", name: "P", canonicalPath: "C:/work",
                grantScopes: ["read", "write"] };
              s.documentProject = project;
              s.documentAsset = { assetId: "a1", kind: "component", name: "c" };
              s.documentBuffer = null;
              d.elements.documentPanel.hidden = false;
              d.elements.instanceParams.value = "";

              let control = window.__controlFetch();
              let promise = d.renderInstance();
              control.respond(0, 200, {
                declared: { variants: [], states: [], slots: [] },
                unsetParams: ["size"],
                limitations: "限制",
                previewUrl: "about:blank",
              });
              await promise;
              control.restore();
              const note = d.elements.instanceNote.textContent;
              const variants = d.elements.instanceVariants.textContent;

              control = window.__controlFetch();
              promise = d.renderInstance();
              control.respond(0, 500, { error: { message: "boom", code: "internal" } });
              await promise;
              control.restore();
              const errorHidden = d.elements.documentError.hidden;
              const errorText = d.elements.documentError.textContent;
              return { note, variants, errorHidden, errorText };
            }"""
        )
        self.assertIn("size", result["note"])
        self.assertEqual(result["variants"], "未声明")
        self.assertFalse(result["errorHidden"])
        self.assertIn("boom", result["errorText"])

    def test_work_verb_covers_detail_fallbacks_and_action_failures(self) -> None:
        self._install_fetch_control()
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              s.token = "test-token";
              s.sessionFailed = false;
              const project = { projectId: "p1", name: "P", canonicalPath: "C:/work",
                grantScopes: ["read", "write"] };
              const request = { requestId: "req1", counter: 1, title: "T",
                state: "waiting-for-agent", targetStack: "static-html",
                contextDigest: "sha256:digest" };
              const setup = () => {
                s.workProject = project;
                s.workRequests = [request];
                s.workSelectedId = "req1";
                d.elements.workPanel.hidden = false;
              };
              const errors = [];
              const callWith = async (responses, mutateAfterStart) => {
                setup();
                const control = window.__controlFetch();
                try {
                  const promise = d.workVerb("consent", { digest: "sha256:digest" });
                  if (mutateAfterStart) mutateAfterStart();
                  const respondNext = (index, status, payload) => new Promise((resolve, reject) => {
                    let tries = 0;
                    const tick = () => {
                      if (control.queue.length > index) {
                        control.respond(index, status, payload);
                        resolve();
                      } else if (++tries > 300) {
                        reject(new Error("request " + index + " never started"));
                      } else {
                        setTimeout(tick, 10);
                      }
                    };
                    tick();
                  });
                  for (const [index, status, payload] of responses) {
                    await respondNext(index, status, payload);
                  }
                  await promise;
                  return control.queue.map(({ input, init }) => ({
                    url: String(input), method: (init && init.method) || "GET",
                    body: init && init.body ? JSON.parse(init.body) : null,
                  }));
                } catch (error) {
                  errors.push(error.message);
                } finally {
                  control.restore();
                }
              };

              // Detail has no request row; action succeeds and the list reloads.
              const succeededRequests = await callWith([
                [0, 200, {}],
                [1, 200, { result: { counter: 2 } }],
                [2, 200, { requests: [] }],
              ]);
              await new Promise((resolve) => setTimeout(resolve, 30));
              const success = d.elements.live.textContent;

              // Detail fails with a non-session error; the rendered counter is used.
              const failedRequests = await callWith([
                [0, 500, { error: { message: "detail", code: "internal" } }],
                [1, 500, { error: { message: "action", code: "internal" } }],
              ]);
              const failure = d.elements.workError.textContent;

              // Detail resolves after the selected project changed.
              const staleRequests = await callWith([[0, 200, { request }]], () => {
                s.workProject = { ...project, projectId: "p2" };
              });
              s.workProject = project;
              s.workRequests = [request];
              s.workSelectedId = "req1";
              return { success, failure, errors, succeededRequests, failedRequests, staleRequests };
            }"""
        )
        self.assertEqual(result["errors"], [])
        self.assertIn("已提交 consent", result["success"])
        self.assertIn("action", result["failure"])
        self.assertEqual([r["method"] for r in result["succeededRequests"]], ["GET", "POST", "GET"])
        self.assertEqual([r["method"] for r in result["failedRequests"]], ["GET", "POST"])
        self.assertEqual([r["method"] for r in result["staleRequests"]], ["GET"])
        self.assertEqual(result["failedRequests"][1]["body"]["operation"]["expectedCounter"], 1)

    def test_project_scoped_actions_are_noops_without_a_selected_project(self) -> None:
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              for (const key of ["proposalsProject", "assetsProject", "tokensProject",
                                 "documentProject", "canvasProject", "workProject",
                                 "ownerProject", "lifeProject"]) {
                s[key] = null;
              }
              s.assets = [];
              s.selectedAsset = null;
              s.tokensAsset = null;
              s.documentAsset = null;
              s.canvas = null;
              s.canvasDocument = null;
              s.canvasQueue = [];
              s.canvasInFlight = null;
              s.canvasSelection = [];
              s.context = null;
              s.workSelectedId = null;
              s.workRequests = [];
              s.lifeSelected = null;
              s.sessionFailed = false;
              const event = { preventDefault() {} };
              const calls = [
                ["loadProposals", []],
                ["applyProposal", [{ digest: "sha256:x", changes: [] }]],
                ["recoverProposal", [{ proposalId: "p1" }, "rollback"]],
                ["revertProposal", [{ proposalId: "p1" }]],
                ["rejectProposal", [{ proposalId: "p1" }]],
                ["sendReject", [null, null]],
                ["loadAssets", []],
                ["selectAsset", ["a1"]],
                ["refreshAssetCounter", []],
                ["showAssetPreview", ["static"]],
                ["enableDynamicPreview", []],
                ["openDocument", [null]],
                ["loadDocument", []],
                ["saveDocument", []],
                ["publishDocument", []],
                ["renderInstance", []],
                ["createDocument", ["page"]],
                ["openDesignSystem", []],
                ["loadTokenDocument", []],
                ["loadTokenValidation", []],
                ["loadTokenAffected", []],
                ["saveTokenDraft", []],
                ["publishTokens", []],
                ["renderTokenPreview", []],
                ["loadTokenDiff", []],
                ["proposeNotes", [event]],
                ["loadCanvases", []],
                ["loadCanvas", ["c1"]],
                ["loadProjectInstances", []],
                ["addBoard", []],
                ["forkCanvas", []],
                ["showCanvasSnapshot", []],
                ["placeAssetOnCanvas", [null, null]],
                ["loadSnapshots", []],
                ["createSnapshot", []],
                ["runComparison", []],
                ["buildContext", []],
                ["confirmContext", []],
                ["loadWorkRequests", []],
                ["selectWorkRequest", ["r1"]],
                ["createWorkRequest", []],
                ["workVerb", ["consent", {}]],
                ["consentWork", []],
                ["copyHandoff", []],
                ["loadOwnerRuns", []],
                ["loadOwnerRun", []],
                ["confirmOwnerObject", ["r1", "object", "o1", "sha256:x"]],
                ["backflowOwnerObject", ["r1", "object", "o1"]],
                ["loadOwnerConfirmations", []],
                ["loadLifecycle", []],
                ["loadArchiveOverview", []],
                ["lifeVerb", ["delete", {}]],
                ["loadLifeReferences", []],
                ["hardDeleteLifeAsset", []],
                ["projectArchive", [true]],
                ["verifyBackup", []],
                ["restoreBackup", []],
                ["canvasUndoRedo", ["undo"]],
                ["renderCanvas", []],
                ["fitCanvasView", []],
                ["updateCanvasGesture", [{}]],
                ["endCanvasGesture", [{}]],
                ["moveSelectionBy", [1, 1]],
                ["deleteSelection", []],
                ["duplicateSelection", []],
                ["groupSelection", []],
                ["alignSelection", ["left"]],
                ["layerSelection", ["up"]],
                ["canvasKeydown", [{ key: "ArrowLeft", target: null, shiftKey: false }]],
                ["resizeBoard", [1, 1]],
                ["addFlowEdge", []],
                ["deleteFlowEdge", []],
                ["renderScheme", []],
                ["saveScheme", []],
                ["deriveScheme", []],
                ["renderFlows", []],
                ["renderLifeList", []],
                ["onRegister", [event]],
              ];
              const errors = [];
              let fetchCalls = 0;
              const originalFetch = window.fetch;
              window.fetch = (...args) => {
                fetchCalls += 1;
                return originalFetch(...args);
              };
              for (const [name, args] of calls) {
                try {
                  await d[name](...args);
                } catch (error) {
                  errors.push(name + ": " + error.message);
                }
              }
              return { errors, fetchCalls };
            }"""
        )
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["fetchCalls"], 0)

    def test_partial_contexts_hit_second_guard_operands(self) -> None:
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const s = d.state;
              const project = { projectId: "p1", name: "P", canonicalPath: "C:/work",
                grantScopes: ["read", "write"], connectionState: "connected" };
              const reset = () => {
                for (const key of ["proposalsProject", "assetsProject", "tokensProject",
                                   "documentProject", "canvasProject", "workProject",
                                   "ownerProject", "lifeProject"]) {
                  s[key] = null;
                }
                s.assets = [];
                s.selectedAsset = null;
                s.tokensAsset = null;
                s.tokensBuffer = null;
                s.documentAsset = null;
                s.documentBuffer = null;
                s.canvas = null;
                s.canvasDocument = null;
                s.canvasQueue = [];
                s.canvasInFlight = null;
                s.canvasSelection = [];
                s.context = null;
                s.workSelectedId = null;
                s.workRequests = [];
                s.lifeSelected = null;
                s.sessionFailed = false;
              };
              const errors = [];
              const requests = [];
              const originalFetch = window.fetch;
              window.fetch = (...args) => { requests.push(String(args[0])); return originalFetch(...args); };
              const call = async (name, args = []) => {
                try {
                  await d[name](...args);
                } catch (error) {
                  errors.push(name + ": " + error.message);
                }
              };
              reset();
              s.assetsProject = project;
              await call("showAssetPreview", ["static"]);
              await call("enableDynamicPreview");
              await call("openDocument", [null]);

              reset();
              s.tokensProject = project;
              for (const name of ["loadTokenDocument", "loadTokenValidation",
                                  "loadTokenAffected", "saveTokenDraft",
                                  "publishTokens", "renderTokenPreview",
                                  "loadTokenDiff"]) {
                await call(name);
              }

              reset();
              s.documentProject = project;
              for (const name of ["loadDocument", "saveDocument", "publishDocument",
                                  "renderInstance"]) {
                await call(name);
              }

              reset();
              s.documentProject = project;
              s.documentAsset = { assetId: "a1", kind: "page", name: "p" };
              s.documentBuffer = null;
              await call("saveDocument");
              await call("publishDocument");
              d.elements.instanceParams.value = "{bad json";
              await call("renderInstance");
              const invalidJson = d.elements.instanceNote.textContent;
              const invalidFrameHidden = d.elements.instanceFrame.hidden;
              d.elements.instanceParams.value = "";

              reset();
              s.tokensProject = project;
              s.tokensAsset = { assetId: "t1", name: "tokens" };
              s.tokensBuffer = null;
              await call("saveTokenDraft");
              await call("publishTokens");

              reset();
              s.canvasProject = project;
              for (const name of ["addBoard", "forkCanvas", "showCanvasSnapshot",
                                  "loadSnapshots", "createSnapshot", "runComparison",
                                  "buildContext", "confirmContext", "canvasUndoRedo"]) {
                await call(name, name === "canvasUndoRedo" ? ["undo"] : []);
              }

              reset();
              s.canvas = { canvasId: "c1" };
              for (const name of ["addBoard", "forkCanvas", "showCanvasSnapshot",
                                  "loadSnapshots", "createSnapshot", "runComparison",
                                  "buildContext", "confirmContext", "canvasUndoRedo"]) {
                await call(name, name === "canvasUndoRedo" ? ["undo"] : []);
              }

              reset();
              s.workProject = project;
              s.workRequests = [];
              s.workSelectedId = null;
              await call("workVerb", ["consent", {}]);
              await call("consentWork");
              await call("copyHandoff");

              reset();
              s.ownerProject = project;
              await call("confirmOwnerObject", ["r1", "object", "o1", null]);

              reset();
              s.lifeProject = project;
              s.lifeSelected = null;
              await call("lifeVerb", ["delete", {}]);
              window.fetch = originalFetch;
              return { errors, requests, invalidJson, invalidFrameHidden };
            }"""
        )
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["requests"], [])
        self.assertIn("参数不是合法 JSON", result["invalidJson"])
        self.assertTrue(result["invalidFrameHidden"])

    def test_render_work_detail_covers_optional_status_fields(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              d.renderWorkDetail(null);
              const request = {
                title: "复核",
                state: "waiting-for-agent",
                applied: true,
                verified: true,
                capabilityId: "cap-1",
                contextSelectionId: "ctx-1",
                contextDigest: "sha256:0123456789abcdef",
                contextStillConfirmed: true,
                expiresAt: "2026-12-04T06:40:51",
                plan: { reuse: [], adapt: [], new: [] },
                allowedActions: ["consent"],
                handoffCommand: "",
                attempt: {
                  sequence: 2,
                  state: "failed",
                  leaseExpiresAt: "2026-12-04T07:00:00",
                  progress: null,
                  result: {
                    summary: "完成",
                    targetStack: "static-html",
                    changes: [{ operation: "modify", path: "index.html" }],
                    dependencies: [{ name: "dep", path: "dep.js" }],
                    artifacts: [{ path: "out.html", hash: "" }],
                    entrypoints: {},
                    runReceipt: { command: "", exitCode: 0 },
                  },
                },
              };
              const withAttempt = {
                ...request,
                attempts: undefined,
                attempt: { sequence: 1, state: "running", leaseExpiresAt: "", progress: { step: 1 } },
              };
              d.renderWorkDetail(withAttempt);
              const progressText = d.elements.workAttempt.textContent;
              d.renderWorkDetail(request);
              return {
                hidden: d.elements.workDetail.hidden,
                stateText: d.elements.workDetailState.textContent,
                contextText: d.elements.workDetailContext.textContent,
                expiry: d.elements.workDetailExpiry.textContent,
                attempt: progressText,
                result: d.elements.workResult.textContent,
                rows: [...d.elements.workResultList.children].map((row) => row.textContent),
              };
            }"""
        )
        self.assertFalse(result["hidden"])
        self.assertIn("已应用", result["stateText"])
        self.assertIn("已验证", result["stateText"])
        self.assertIn("仍为已确认", result["contextText"])
        self.assertNotEqual(result["expiry"], "不过期")
        self.assertIn('{"step":1}', result["attempt"])
        self.assertIn("完成", result["result"])
        self.assertIn("运行回执", "\n".join(result["rows"]))

    def test_format_local_time_and_scope_helpers_cover_empty_values(self) -> None:
        result = self.page.evaluate(
            """() => {
              const d = window.__dpb;
              return {
                empty: d.formatLocalTime(null),
                zero: d.formatLocalTime(0),
                scopeNull: d.sameReadScope(null, null),
                currentNull: d.panelReadIsCurrent(null),
                writableNull: d.canvasProjectWritable(null),
              };
            }"""
        )
        self.assertEqual(result["empty"], "—")
        self.assertEqual(result["zero"], "—")
        self.assertFalse(result["scopeNull"])
        self.assertFalse(result["currentNull"])
        self.assertFalse(result["writableNull"])

    def test_apply_and_recover_cancel_paths_announce_without_writing(self) -> None:
        self.page.evaluate(
            """() => {
              const d = window.__dpb;
              window.__cancelRequests = [];
              const originalFetch = window.fetch;
              window.fetch = (...args) => { window.__cancelRequests.push(String(args[0])); return originalFetch(...args); };
              d.state.proposalsProject = { projectId: "p1", name: "P",
                canonicalPath: "C:/work", grantScopes: ["read", "write"] };
              window.__apply = d.applyProposal({ proposalId: "pr1",
                digest: "sha256:digest", changes: [{ path: "index.html" }] });
            }"""
        )
        expect(self.page.locator("#dpb-dialog")).to_be_visible()
        self.page.locator(".dialog-cancel").click()
        self.page.evaluate("async () => await window.__apply")
        self.page.wait_for_timeout(50)
        self.assertIn(
            "已取消应用",
            self.page.evaluate("() => window.__dpb.elements.live.textContent"),
        )

        self.page.evaluate(
            """() => {
              const d = window.__dpb;
              window.__recover = d.recoverProposal({ proposalId: "pr1" }, "rollback");
            }"""
        )
        expect(self.page.locator("#dpb-dialog")).to_be_visible()
        self.page.locator(".dialog-cancel").click()
        self.page.evaluate("async () => await window.__recover")
        self.page.wait_for_timeout(50)
        self.assertIn(
            "已取消恢复",
            self.page.evaluate("() => window.__dpb.elements.live.textContent"),
        )
        self.assertEqual(self.page.evaluate("() => window.__cancelRequests"), [])

    def test_create_work_request_reports_missing_context_and_fields(self) -> None:
        result = self.page.evaluate(
            """async () => {
              const d = window.__dpb;
              const project = { projectId: "p1", name: "P", canonicalPath: "C:/work",
                grantScopes: ["read", "write"] };
              d.state.workProject = project;
              d.elements.workPanel.hidden = false;
              d.state.context = null;
              d.state.contextProjectId = null;
              d.state.workRequests = [];
              d.elements.workTitle.value = "";
              d.elements.workGoal.value = "";
              await d.createWorkRequest();
              const missingContext = {
                errorHidden: d.elements.workError.hidden,
                errorText: d.elements.workError.textContent,
              };
              d.state.context = { contextSelectionId: "ctx-1" };
              d.state.contextProjectId = "p1";
              await d.createWorkRequest();
              await new Promise((resolve) => setTimeout(resolve, 30));
              return {
                missingContext,
                announce: d.elements.live.textContent,
              };
            }"""
        )
        self.page.wait_for_timeout(50)
        self.assertFalse(result["missingContext"]["errorHidden"])
        self.assertIn("上下文", result["missingContext"]["errorText"])
        self.assertIn("标题", result["announce"])


if __name__ == "__main__":  # pragma: no cover - manual run
    unittest.main()
