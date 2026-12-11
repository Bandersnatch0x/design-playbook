#!/usr/bin/env python3
"""Black-box regression tests for the static validation gate.

Mirrors ``tests/test_release.py``: each test builds an isolated fixture
(a copy of scripts/, the plugin package, and the repo-root catalogs) and
runs ``scripts/validate.py`` as a subprocess so the assertions exercise
the real exit code and stdout the CI gate sees.

Covers the Codex dual-publish manifest checks added in issue 07
(secure-ship-0.4.4), which previously had no unit test — only the
parallel ``release.py`` logic was covered by ``test_release.py``. See
review item M4.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKBENCH_APP_CSS = "packages/design-playbook-workbench/design_playbook_workbench/web/app.css"
WORKBENCH_TOKENS = "packages/design-playbook-workbench/design_playbook_workbench/web/tokens.css"
VALIDATE = ROOT / "scripts" / "validate.py"


def _run(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*args], cwd=cwd, capture_output=True, text=True, check=False,
        encoding="utf-8", errors="replace", timeout=60,
    )


class ValidateGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        ignore_caches = shutil.ignore_patterns("__pycache__", ".pytest_cache")
        shutil.copytree(ROOT / "scripts", self.root / "scripts", ignore=ignore_caches)
        shutil.copytree(
            ROOT / "packages" / "design-playbook",
            self.root / "packages" / "design-playbook",
            ignore=ignore_caches,
        )
        # The dsh-design-playbook thin bundle is a separate package that
        # validate.py checks for P2 MCP bridge consistency.
        shutil.copytree(
            ROOT / "packages" / "dsh-design-playbook",
            self.root / "packages" / "dsh-design-playbook",
            ignore=ignore_caches,
        )
        # validate.py reads the repo-root Claude marketplace catalog at
        # ROOT/.claude-plugin/marketplace.json and the Codex/agents catalog
        # at ROOT/.agents/plugins/marketplace.json (ADR-0009 dual-publish).
        shutil.copytree(ROOT / ".claude-plugin", self.root / ".claude-plugin")
        # The generated-artifact register names the gate that keeps each
        # artifact honest, and the fixture must carry those gate files or the
        # register check would fail on a legitimate partial tree.
        (self.root / "tests").mkdir()
        for gate in (
            "test_adapter_drift.py",
            "test_adapter_generator.py",
            "test_ui_shared_parity.py",
        ):
            shutil.copy2(ROOT / "tests" / gate, self.root / "tests" / gate)
        # Private plans and tickets are not validator inputs.
        (self.root / ".agents" / "plugins").mkdir(parents=True)
        shutil.copy2(
            ROOT / ".agents" / "plugins" / "marketplace.json",
            self.root / ".agents" / "plugins" / "marketplace.json",
        )
        # The capability-claim alignment gate (ADR-0043) reads the
        # root README badges and their Run Console maturity vocabulary.
        shutil.copy2(ROOT / "README.md", self.root / "README.md")
        shutil.copy2(ROOT / "README-zh.md", self.root / "README-zh.md")
        shutil.copy2(ROOT / "AGENTS.md", self.root / "AGENTS.md")
        shutil.copy2(ROOT / "CONTEXT.md", self.root / "CONTEXT.md")
        # 发布身份门禁校验当前声明基线的共享文档及对应发布记录。
        (self.root / "docs").mkdir()
        shutil.copy2(ROOT / "docs" / "roadmap.md", self.root / "docs" / "roadmap.md")
        self.version = json.loads(
            (self.root / "packages" / "design-playbook" / ".claude-plugin"
             / "plugin.json").read_text(encoding="utf-8"))["version"]
        record = self.root / "docs" / "releases" / f"v{self.version}.md"
        record.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "docs" / "releases" / f"v{self.version}.md", record)
        # The own-UI self-audit (V-6) reads the workbench's shipped style sheet.
        workbench_css = (
            "packages/design-playbook-workbench/design_playbook_workbench/web/app.css"
        )
        (self.root / workbench_css).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / workbench_css, self.root / workbench_css)
        shutil.copy2(ROOT / WORKBENCH_TOKENS, self.root / WORKBENCH_TOKENS)
        # The register also names the workbench's shared-copy lock artifact.
        workbench_lock = (
            "packages/design-playbook-workbench/design_playbook_workbench/web/"
            "dpbui.lock.json"
        )
        shutil.copy2(ROOT / workbench_lock, self.root / workbench_lock)
        # ...and the generated client route table with its drift gate.
        shutil.copy2(
            ROOT / "packages/design-playbook-workbench/design_playbook_workbench/"
            "web/routes.js",
            self.root / "packages/design-playbook-workbench/"
            "design_playbook_workbench/web/routes.js",
        )
        workbench_tests = self.root / "packages/design-playbook-workbench/tests"
        workbench_tests.mkdir(parents=True)
        shutil.copy2(
            ROOT / "packages/design-playbook-workbench/tests/test_client_routes.py",
            workbench_tests / "test_client_routes.py",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def validate(self) -> subprocess.CompletedProcess[str]:
        return _run(
            sys.executable, str(self.root / "scripts" / "validate.py"),
            cwd=self.root,
        )

    def test_clean_fixture_passes(self) -> None:
        # Regression guard: an unmodified copy of the shipped plugin must
        # pass the full static gate. If this fails, some other change
        # drifted the package out of spec and the FAIL cases below cannot
        # be trusted either.
        self.assertEqual(
            list((self.root / ".agents").iterdir()),
            [self.root / ".agents" / "plugins"],
        )
        self.assertFalse(list(self.root.rglob("__pycache__")))
        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALIDATION PASSED", result.stdout)

    def test_package_description_drift_fails(self) -> None:
        package = self.root / "packages" / "design-playbook" / "package.json"
        manifest = json.loads(package.read_text(encoding="utf-8"))
        manifest["description"] = "An unrelated product claim"
        package.write_text(json.dumps(manifest), encoding="utf-8")

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("package.json description matches plugin.json", result.stdout)

    def test_catalog_description_drift_fails(self) -> None:
        catalog = self.root / ".claude-plugin" / "marketplace.json"
        manifest = json.loads(catalog.read_text(encoding="utf-8"))
        manifest["plugins"][0]["description"] = "An unrelated catalog claim"
        catalog.write_text(json.dumps(manifest), encoding="utf-8")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("marketplace description matches plugin.json", result.stdout)

    def _append_link(self, relative: str, markdown_link: str) -> None:
        path = self.root / "packages" / "design-playbook" / relative
        path.write_text(
            path.read_text(encoding="utf-8") + f"\nSee {markdown_link}.\n",
            encoding="utf-8",
        )

    def test_published_link_escaping_the_package_fails(self) -> None:
        # v0.25.1 shipped `../../README.md` in the package README. The monorepo
        # checkout resolves it, so no local gate saw it; npmjs.com and the
        # pi.dev gallery resolve relative links against the package root, where
        # it becomes https://cdn.jsdelivr.net/README.md (HTTP 400).
        self._append_link("README.md", "[root README](../../README.md#install)")

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("escapes the package root", result.stdout)
        self.assertIn("README.md -> ../../README.md", result.stdout)

    def test_published_link_outside_the_scanned_surface_fails(self) -> None:
        # The same defect in a bundled MCP README: mcp/**/*.md is rendered by
        # the gallery too, and was outside the scanned public surface until
        # v0.25.1's follow-up.
        self._append_link(
            "mcp/evidence/README.md",
            "[host config](../../../design-playbook-evidence/mcp.example.toml)",
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("escapes the package root", result.stdout)
        self.assertIn("mcp/evidence/README.md", result.stdout)

    def test_published_link_to_an_unshipped_file_fails(self) -> None:
        # `.mcp.json` exists in the package but npm does not publish it, so the
        # link 404s on the published surface while passing locally.
        self._append_link("mcp/evidence/README.md", "[plugin config](../../.mcp.json)")

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("included by package.json files[]", result.stdout)
        self.assertIn("mcp/evidence/README.md -> .mcp.json", result.stdout)

    def _rewrite_codex_prompt(self, old: str, new: str) -> None:
        package = self.root / "packages" / "design-playbook"
        for relative in ("scripts/adapter_templates/codex-agents.md", "codex/AGENTS.md"):
            path = package / relative
            text = path.read_text(encoding="utf-8")
            self.assertIn(old, text)
            path.write_text(text.replace(old, new), encoding="utf-8")

    def test_skill_pin_version_drift_fails(self) -> None:
        craft = (
            self.root / "packages" / "design-playbook" / "skills"
            / "craft-guard" / "references" / "craft.md"
        )
        text = craft.read_text(encoding="utf-8")
        self.assertIn("COPY-01/02@1", text)
        craft.write_text(
            text.replace("COPY-01/02@1", "COPY-01/02@2"), encoding="utf-8"
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pin COPY-02@2", result.stdout)

    def rewrite_release_baseline(self, version: str | None) -> None:
        """Point CONTEXT.md's baseline at ``version`` (None removes the line)."""
        context = self.root / "CONTEXT.md"
        text = context.read_text(encoding="utf-8")
        replacement = ("" if version is None
                       else f"Current repository release baseline: `v{version}`")
        text, count = re.subn(
            r"Current repository release baseline: `v[0-9.]+`",
            replacement, text, count=1,
        )
        self.assertEqual(count, 1)
        context.write_text(text, encoding="utf-8")

    def test_release_baseline_drift_from_the_manifest_fails(self) -> None:
        self.rewrite_release_baseline("0.0.1")

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            f"CONTEXT.md release baseline matches plugin.json version "
            f"(actual=v0.0.1, expected=v{self.version})", result.stdout)
        self.rewrite_release_baseline(self.version)
        restored = self.validate()
        self.assertEqual(restored.returncode, 0, restored.stdout + restored.stderr)

    def test_roadmap_release_baseline_drift_fails_then_restores(self) -> None:
        roadmap = self.root / "docs" / "roadmap.md"
        original = roadmap.read_text(encoding="utf-8")
        roadmap.write_text(
            original.replace(f"`v{self.version}`", "`v0.0.1`", 1), encoding="utf-8",
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            f"docs/roadmap.md release baseline matches plugin.json version "
            f"(actual=v0.0.1, expected=v{self.version})", result.stdout)
        roadmap.write_text(original, encoding="utf-8")
        restored = self.validate()
        self.assertEqual(restored.returncode, 0, restored.stdout + restored.stderr)

    def test_unparseable_release_baseline_fails_closed(self) -> None:
        for relative in ("CONTEXT.md", "docs/roadmap.md"):
            for value in ("next", "0.25", f"{self.version}.1"):
                with self.subTest(document=relative, version=value):
                    path = self.root / relative
                    original = path.read_text(encoding="utf-8")
                    path.write_text(
                        original.replace(f"`v{self.version}`", f"`v{value}`", 1),
                        encoding="utf-8",
                    )

                    result = self.validate()

                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"FAIL  {relative} declares a release baseline", result.stdout)
                    self.assertIn(f"expected=v{self.version}", result.stdout)
                    path.write_text(original, encoding="utf-8")

    def test_malformed_claim_beside_a_valid_baseline_fails_closed(self) -> None:
        roadmap = self.root / "docs" / "roadmap.md"
        roadmap.write_text(
            roadmap.read_text(encoding="utf-8") + "\n本地可核验的正式发布基线为 `next`。\n",
            encoding="utf-8",
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL  docs/roadmap.md declares a release baseline", result.stdout)

    def test_missing_roadmap_baseline_document_fails(self) -> None:
        (self.root / "docs" / "roadmap.md").unlink()

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL  docs/roadmap.md declares a release baseline", result.stdout)
        self.assertIn(f"expected=v{self.version}", result.stdout)

    def test_release_baseline_without_a_release_record_fails(self) -> None:
        # 版本仍与 manifest 一致，只移除两份文档共同依赖的发布记录。
        (self.root / "docs" / "releases" / f"v{self.version}.md").unlink()

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        for relative in ("CONTEXT.md", "docs/roadmap.md"):
            self.assertIn(
                f"{relative}: docs/releases/v{self.version}.md exists for the declared baseline "
                f"(actual=v{self.version}, expected=v{self.version})", result.stdout)

    def test_release_baseline_removed_from_context_fails(self) -> None:
        self.rewrite_release_baseline(None)

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("CONTEXT.md declares a release baseline", result.stdout)

    def test_codex_routing_pointer_drift_fails(self) -> None:
        self._rewrite_codex_prompt("`run_profile.py route`", "a host-local guess")

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL  Codex adapter delegates routing to the orchestrator", result.stdout)

    def test_codex_duplicate_stage_order_fails(self) -> None:
        self._rewrite_codex_prompt(
            "## Load order",
            "## Load order\n\nNative desktop order: `ux-spec` → `native-craft` → "
            "`ui-picker` → `fill` → `craft-guard` → `ui-evaluator`.",
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL  Codex adapter does not duplicate stage order", result.stdout)

    def test_orchestrator_web_skip_guard_is_required(self) -> None:
        path = self.root / "packages/design-playbook/skills/design-playbook/SKILL.md"
        text = path.read_text(encoding="utf-8")
        guard = "Web and mobile Web skip `native-craft`"
        self.assertIn(guard, text)
        path.write_text(text.replace(guard, "Web routing is unspecified"), encoding="utf-8")

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL  orchestrator skips native-craft for Web targets", result.stdout)

    def _mutate_matrix(self, old: str, new: str) -> None:
        matrix = (
            self.root / "packages" / "design-playbook" / "scripts"
            / "adapter_matrix.py"
        )
        text = matrix.read_text(encoding="utf-8")
        self.assertIn(old, text)
        matrix.write_text(text.replace(old, new), encoding="utf-8")

    def test_matrix_breadth_freeze_fails_on_tier_change(self) -> None:
        # ADR-0042 amendment (2026-09-22) / ADR-0045: the published breadth
        # is policy-frozen at 2+6+22 = 30. A re-tier that keeps the total
        # at 30 passes the lockstep count gate but must fail the freeze
        # gate: adding/removing/re-tiering a row requires a revision
        # decision first.
        self._mutate_matrix(
            'AgentRow(agent="zed", tier=2, renderer="zed"),',
            'AgentRow(agent="zed", tier=2, renderer="zed"),\n'
            '    AgentRow(agent="generic", tier=2, renderer="generic"),',
        )
        self._mutate_matrix(
            '    "trae",\n    "generic",\n)',
            '    "trae",\n)',
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("adapter matrix breadth is frozen", result.stdout)
        self.assertIn("revision decision", result.stdout)

    def test_matrix_breadth_freeze_fails_on_added_row(self) -> None:
        self._mutate_matrix(
            '    "trae",\n    "generic",\n)',
            '    "trae",\n    "generic",\n    "one-more",\n)',
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("adapter matrix breadth is frozen", result.stdout)

    def test_stale_run_console_claim_fails(self) -> None:
        readme = self.root / "README.md"
        text = readme.read_text(encoding="utf-8")
        self.assertIn("Run Console", text)
        readme.write_text(
            text.replace(
                "Run Console", "Run Console — planned:", 1
            ).replace(
                " — shipped and **experimental**:", ":", 1
            ),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Run Console claim uses current maturity vocabulary", result.stdout)
        self.assertIn("planned", result.stdout)

    def test_command_badge_count_drift_fails(self) -> None:
        # the public command-count badge must equal the shipped
        # commands/ inventory (ADR-0015 stable main).
        readme = self.root / "README.md"
        text = readme.read_text(encoding="utf-8")
        self.assertIn("badge/Commands-", text)
        readme.write_text(
            text.replace(
                "badge/Commands-", "badge/Commands-99-", 1
            ),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Commands badge count 99 matches shipped inventory", result.stdout)

    def test_run_console_promoted_claim_fails(self) -> None:
        # ADR-0043: the current Run Console claim is experimental
        # and trial-gated. Promoting it to stable / public-ready on a
        # current surface is a maturity disagreement the gate must reject
        # even though the Console itself is implemented and shipped — the
        # stale-claim check alone cannot see this direction of drift.
        readme = self.root / "README.md"
        text = readme.read_text(encoding="utf-8")
        self.assertIn("shipped and **experimental**", text)
        for label, promoted in (
            ("stable", "shipped and **stable**"),
            ("public-ready", "shipped, **public-ready**"),
        ):
            with self.subTest(promotion=label):
                readme.write_text(
                    text.replace(
                        "shipped and **experimental**", promoted, 1
                    ),
                    encoding="utf-8",
                )

                result = self.validate()

                self.assertEqual(
                    result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(
                    "Run Console public claim stays experimental/trial-gated",
                    result.stdout,
                )
                self.assertIn(label, result.stdout)

    def test_negated_console_claims_pass(self) -> None:
        # Negation exemption (symmetric across both gates): a line that
        # explicitly negates the Console claim it carries states the
        # current interpretation and must not fail the stale or the
        # promoted direction.
        readme = self.root / "README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8")
            + "\nNothing further is planned for the Run Console until "
            "the trial gate passes.\n"
            + "The Run Console must not be called stable before the "
            "separately authorized trial gate passes.\n",
            encoding="utf-8",
        )
        readme_zh = self.root / "README-zh.md"
        readme_zh.write_text(
            readme_zh.read_text(encoding="utf-8")
            + "\nRun Console 没有规划中的新能力，也不得称为稳定。\n",
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALIDATION PASSED", result.stdout)

    def test_bare_not_does_not_self_exempt_stale_claim(self) -> None:
        # Fail-closed guard for the negation markers: they are whole
        # phrases, so a literal "not shipped" stale claim keeps failing
        # even though the line contains "not".
        readme = self.root / "README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8")
            + "\nThe Run Console is not shipped.\n",
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "Run Console claim uses current maturity vocabulary", result.stdout
        )
        self.assertIn("not shipped", result.stdout)

    def test_historical_records_excluded_from_console_claim_gate(self) -> None:
        # req28: historical release/spec/adr records are preserved as
        # written, so the same stable/public-ready wording that fails on a
        # current surface must not fail when an older record carries it.
        historical = {
            self.root / "docs" / "releases" / "v0.20.0.md":
                "# v0.20.0\n\nThe Run Console is stable and generally "
                "available.\n",
            self.root / "docs" / "specs" / "old-console-spec.md":
                "# Old console spec\n\nThe Run Console is stable and "
                "generally available.\n",
            self.root / "docs" / "adr" / "0001-old.md":
                "# ADR-0001\n\nThe Run Console is stable and generally "
                "available.\n",
        }
        for path, body in historical.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALIDATION PASSED", result.stdout)

    def test_missing_public_package_reference_fails(self) -> None:
        readme = self.root / "packages" / "design-playbook" / "README.md"
        with readme.open("a", encoding="utf-8") as handle:
            handle.write("\nRun `scripts/missing-public-tool.py`.\n")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("README.md", result.stdout)
        self.assertIn("scripts/missing-public-tool.py", result.stdout)
        self.assertIn("target exists", result.stdout)

    def test_existing_but_unpublished_package_reference_fails(self) -> None:
        package_json = self.root / "packages" / "design-playbook" / "package.json"
        payload = json.loads(package_json.read_text(encoding="utf-8"))
        payload["files"] = [entry for entry in payload["files"] if entry != "scripts"]
        package_json.write_text(json.dumps(payload), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("skills/design-playbook/SKILL.md", result.stdout)
        self.assertIn("scripts/validate_run.py", result.stdout)
        self.assertIn("included by package.json files[]", result.stdout)

    def test_non_package_references_are_ignored(self) -> None:
        readme = self.root / "packages" / "design-playbook" / "README.md"
        with readme.open("a", encoding="utf-8") as handle:
            handle.write(
                "\nIgnore `https://example.com/scripts/tool.py`, "
                "`.scratch/<run>/evidence/result.json`, `src/app.py`, and "
                "[host source](src/app.py).\n"
            )

        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALIDATION PASSED", result.stdout)

    def test_skill_heading_rename_fails_named_prose_gate(self) -> None:
        evaluator = (
            self.root / "packages" / "design-playbook" / "skills"
            / "ui-evaluator" / "SKILL.md"
        )
        text = evaluator.read_text(encoding="utf-8")
        self.assertIn("### 4. Verdict", text)
        evaluator.write_text(
            text.replace("### 4. Verdict", "### 4. Final verdict", 1),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("ui-evaluator blocks unattended acceptance", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_registry_enum_drift_fails(self) -> None:
        registry = self._pkg("skills", "design-playbook", "references",
                             "rules", "craft.md")
        text = registry.read_text(encoding="utf-8")
        self.assertIn("id: CRAFT-01", text)
        registry.write_text(
            text.replace("status: advisory", "status: suggested", 1),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("G8 CRAFT-01 entry valid", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    # --- Stage S gates (ADR-0048): V-2, V-4, V-5, V-6 -----------------------

    def _pkg(self, *parts: str) -> Path:
        return self.root / "packages" / "design-playbook" / Path(*parts)

    def _edit(self, path: Path, old: str, new: str) -> None:
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def test_tap_probe_drift_from_registry_fails(self) -> None:
        self._edit(self._pkg("mcp", "evidence", "page_defects.py"),
                   "TAP_MIN_PX = 24", "TAP_MIN_PX = 20")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  evidence tap probe TAP_MIN_PX equals A11Y-04", result.stdout)

    def test_threshold_moved_back_into_the_skill_fails(self) -> None:
        self._edit(self._pkg("skills", "craft-guard", "SKILL.md"),
                   "- UI motion stays within", "- UI motion stays under 300ms and within")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("SKILL.md restates no duration threshold (found", result.stdout)

    def test_measured_threshold_without_threshold_line_fails(self) -> None:
        self._edit(self._pkg("skills", "design-playbook", "references",
                             "rules", "perf.md"),
                   "threshold: placeholder-from = 300ms; indicator-from = 2s; timeout-at = 10s\n", "")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("PERF-01: measured-threshold entry has no threshold field", result.stdout)

    def test_thirty_first_registry_entry_trips_the_split_clause(self) -> None:
        # 真实注册表已有 36 条；合为单文件后校验器必须报告超过分拆上限。
        references = self._pkg("skills", "design-playbook", "references")
        parts = sorted((references / "rules").glob("*.md"))
        self.assertTrue(parts)
        text = "\n\n".join(part.read_text(encoding="utf-8") for part in parts)
        (references / "rules.md").write_text(text, encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  registry within the single-file limits (36 entries", result.stdout)

    def test_split_layout_satisfies_the_split_clause(self) -> None:
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok    registry within the single-file limits (36 entries", result.stdout)

    def test_external_name_in_a_skill_fails(self) -> None:
        craft = self._pkg("skills", "craft-guard", "references", "craft.md")
        craft.write_text(craft.read_text(encoding="utf-8")
                         + "\nSee Refactoring UI for spacing.\n", encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("craft.md", result.stdout)
        self.assertIn("FAIL  no external product, guideline or skill name", result.stdout)

    def test_external_name_in_a_shell_comment_fails(self) -> None:
        html = self._pkg("mcp", "preview", "control.html")
        html.write_text(html.read_text(encoding="utf-8")
                        + "\n<!-- spacing per the HIG -->\n", encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("control.html", result.stdout)

    def test_external_name_in_the_readme_ecosystem_table_passes(self) -> None:
        readme = self.root / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8")
                          + "\n| Refactoring UI | adjacent reading |\n", encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_platform_font_identifiers_in_code_pass(self) -> None:
        # -apple-system and the like already ship in control.css; the shipped
        # tree passing at all is the positive case, and a denied word outside
        # an allowed identifier still fails.
        css = self._pkg("mcp", "preview", "control.css")
        css.write_text(css.read_text(encoding="utf-8")
                       + "\n/* palette after Material Design */\n", encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("control.css", result.stdout)
        self.assertNotIn("apple-system", result.stdout.split("(V-5)")[1].split("==")[0])

    def test_dark_only_token_fails_the_token_gate(self) -> None:
        self._edit(self._pkg("mcp", "_shared", "tokens.css"),
                   "--dpb-overlay: #2A303D;", "--dpb-overlay: #2A303D;\n  --dpb-dusk: #111111;")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  every --dpb token resolves in both themes and is used (G-2)", result.stdout)
        self.assertIn("shared:dark-only:--dpb-dusk", result.stdout)

    def test_undefined_token_reference_fails_the_token_gate(self) -> None:
        css = self._pkg("mcp", "run_console", "app.css")
        css.write_text(css.read_text(encoding="utf-8")
                       + "\n.x { color: var(--dpb-nowhere); }\n", encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("shared:undefined:--dpb-nowhere", result.stdout)

    def test_workbench_token_copy_drift_fails_the_gate(self) -> None:
        self._edit(self.root / WORKBENCH_TOKENS, "--dpb-radius: 8px;", "--dpb-radius: 9px;")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  workbench token copy is byte-identical to the shared file (U-07)", result.stdout)

    def test_missing_workbench_token_copy_fails_the_gate(self) -> None:
        (self.root / WORKBENCH_TOKENS).unlink()
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  workbench token copy is byte-identical to the shared file (U-07)", result.stdout)

    def test_literal_values_outside_tokens_fail_the_gate(self) -> None:
        gate = "FAIL  colour, timing and easing literals live only in tokens.css (G-6)"
        cases = (
            (self._pkg("mcp", "preview", "control.css"), "\n.x { color: #123456; }\n", "control.css:#123456"),
            (self._pkg("mcp", "run_console", "app.css"), "\n.x { transition: top 120ms ease; }\n",
             "app.css:120ms"),
            (self.root / WORKBENCH_APP_CSS, "\n.x { transition-timing-function: cubic-bezier(0,0,1,1); }\n",
             "app.css:cubic-bezier(0,0,1,1)"),
            (self._pkg("mcp", "preview", "pin_bridge.js"), '\nstyle.textContent = "a{color:#123456}";\n',
             "pin_bridge.js:#123456"),
        )
        for path, extra, found in cases:
            with self.subTest(found=found):
                original = path.read_text(encoding="utf-8")
                path.write_text(original + extra, encoding="utf-8")
                try:
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(gate, result.stdout)
                self.assertIn(found, result.stdout)

    def test_vendor_font_names_outside_tokens_fail_the_gate(self) -> None:
        gate = "FAIL  vendor font names live only in the font tokens (G-7)"
        cases = (
            (self._pkg("mcp", "preview", "control.css"), '\n.x { font-family: "Fira Code", monospace; }\n',
             '"Fira Code"'),
            (self._pkg("mcp", "run_console", "app.css"), "\n.x { font: 12px/1 Menlo, monospace; }\n", "Menlo"),
            (self.root / WORKBENCH_APP_CSS, "\n.x { font-family: Arial, sans-serif; }\n", "Arial"),
            (self._pkg("mcp", "preview", "pin_bridge.js"), '\nstyle.textContent = "a{font-family:Georgia,serif}";\n',
             "Georgia"),
        )
        for path, extra, found in cases:
            with self.subTest(found=found):
                original = path.read_text(encoding="utf-8")
                path.write_text(original + extra, encoding="utf-8")
                try:
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(gate, result.stdout)
                self.assertIn(found, result.stdout)

    def test_font_sizes_outside_the_scale_fail_the_gate(self) -> None:
        gate = "FAIL  font sizes read only the type-scale tokens (G-8)"
        cases = (
            (self._pkg("mcp", "preview", "control.css"), "\n.x { font-size: 14px; }\n", "control.css:14px"),
            (self._pkg("mcp", "run_console", "app.css"), "\n.x { font-size: 0.9rem; }\n", "app.css:0.9rem"),
            (self.root / WORKBENCH_APP_CSS, "\n.x { font: 600 13px/1.2 serif; }\n", "app.css:13px"),
            (self._pkg("mcp", "preview", "pin_bridge.js"), '\nstyle.textContent = "a{font-size:10px}";\n',
             "pin_bridge.js:10px"),
        )
        for path, extra, found in cases:
            with self.subTest(found=found):
                original = path.read_text(encoding="utf-8")
                path.write_text(original + extra, encoding="utf-8")
                try:
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(gate, result.stdout)
                self.assertIn(found, result.stdout)

    def test_workbench_base_button_accent_fails_the_gate(self) -> None:
        self._edit(self.root / WORKBENCH_APP_CSS, "button {\n  font: inherit;",
                   "button {\n  background: var(--accent);\n  font: inherit;")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  workbench base button is not accent-filled (G-9)", result.stdout)

    def test_workbench_without_hover_fails_the_gate(self) -> None:
        path = self.root / WORKBENCH_APP_CSS
        text = path.read_text(encoding="utf-8").replace(":hover", ":focus-within")
        path.write_text(text, encoding="utf-8")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  workbench style sheet has a :hover rule (G-9)", result.stdout)

    def test_transition_all_fails_the_gate(self) -> None:
        for rel in ("packages/design-playbook/mcp/preview/control.css",
                    "packages/design-playbook/mcp/run_console/app.css",
                    WORKBENCH_APP_CSS):
            with self.subTest(sheet=rel):
                path = self.root / rel
                original = path.read_text(encoding="utf-8")
                path.write_text(original + "\n.x { transition: all 1ms; }\n", encoding="utf-8")
                try:
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("FAIL  no style sheet uses transition: all (G-10)", result.stdout)

    def test_outline_gate_fails_the_gate(self) -> None:
        css = "packages/design-playbook/mcp/preview/control.css"
        for label, extra in (
            ("bare outline none", "\n.x-bare { outline: none; }\n"),
            ("outline zero", "\n.x-zero { outline: 0; color: red; }\n"),
            ("focus colour literal", "\n.x-f:focus-visible { outline: 2px solid var(--dpb-accent); }\n"),
        ):
            with self.subTest(case=label):
                path = self.root / css
                original = path.read_text(encoding="utf-8")
                path.write_text(original + extra, encoding="utf-8")
                try:
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("FAIL  focus outlines keep a replacement style and the focus token (G-5)", result.stdout)

    def test_important_in_breakpoint_fails_the_gate(self) -> None:
        rel = "packages/design-playbook/mcp/preview/control.css"
        path = self.root / rel
        original = path.read_text(encoding="utf-8")
        path.write_text(original + "\n@media (max-width: 500px) { .x { color: red !important; } }\n", encoding="utf-8")
        try:
            result = self.validate()
        finally:
            path.write_text(original, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  no !important inside a breakpoint block (G-12)", result.stdout)

    def test_important_over_baseline_fails_the_gate(self) -> None:
        for rel in ("packages/design-playbook/mcp/preview/control.css",
                    "packages/design-playbook/mcp/run_console/app.css",
                    WORKBENCH_APP_CSS):
            with self.subTest(sheet=rel):
                path = self.root / rel
                original = path.read_text(encoding="utf-8")
                path.write_text(original + "\n.x { color: red !important; }\n", encoding="utf-8")
                try:
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("FAIL  !important counts stay at or under the registered baseline (G-12)", result.stdout)

    def test_infinite_animation_fails_the_gate(self) -> None:
        for rel in ("packages/design-playbook/mcp/preview/control.css",
                    "packages/design-playbook/mcp/run_console/app.css",
                    WORKBENCH_APP_CSS):
            with self.subTest(sheet=rel):
                path = self.root / rel
                original = path.read_text(encoding="utf-8")
                path.write_text(original + "\n.x { animation: y 1s linear infinite; }\n", encoding="utf-8")
                try:
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("FAIL  no animation loops forever (G-11)", result.stdout)

    def test_slow_motion_token_fails_the_gate(self) -> None:
        rel = "packages/design-playbook/mcp/_shared/tokens.css"
        path = self.root / rel
        original = path.read_text(encoding="utf-8")
        path.write_text(original.replace("--dpb-duration-slow: 300ms;", "--dpb-duration-slow: 450ms;"), encoding="utf-8")
        try:
            result = self.validate()
        finally:
            path.write_text(original, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  interface motion tokens stay at or under 300ms (G-11)", result.stdout)

    def test_spring_named_easing_token_fails_the_gate(self) -> None:
        rel = "packages/design-playbook/mcp/_shared/tokens.css"
        path = self.root / rel
        original = path.read_text(encoding="utf-8")
        path.write_text(original.replace("--dpb-ease-out:", "--dpb-ease-spring:"), encoding="utf-8")
        try:
            result = self.validate()
        finally:
            path.write_text(original, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  easing tokens are named for their curve (G-11)", result.stdout)

    def test_scale_token_under_the_registry_floor_fails_the_gate(self) -> None:
        self._edit(self._pkg("mcp", "_shared", "tokens.css"),
                   "--dpb-text-xs: 12px;", "--dpb-text-xs: 11px;")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  type-scale tokens meet the registry text floors (G-8)", result.stdout)
        self.assertIn("--dpb-text-xs:11px under 12px", result.stdout)

    def test_unused_token_fails_the_token_gate(self) -> None:
        self._edit(self._pkg("mcp", "_shared", "tokens.css"),
                   "--dpb-bg: #F8FAFC;", "--dpb-bg: #F8FAFC;\n  --dpb-spare: #F8FAFC;")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("shared:unused:--dpb-spare", result.stdout)

    def test_new_low_contrast_token_fails_the_self_audit(self) -> None:
        self._edit(self._pkg("mcp", "_shared", "tokens.css"),
                   "--dpb-soft: #475569;", "--dpb-soft: #A0AEC0;")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  own UI meets the registry floors outside the recorded debt", result.stdout)
        self.assertIn("preview:light:--dpb-soft", result.stdout)

    def test_missing_contrast_branch_fails_the_media_gate(self) -> None:
        gate = "FAIL  every surface carries the increased-contrast, forced-colors and reduced-motion blocks (G-4)"
        cases = (
            (self._pkg("mcp", "_shared", "tokens.css"), "@media (forced-colors: active)",
             "@media (forced-colors: none)", "preview:forced-colors"),
            (self._pkg("mcp", "_shared", "tokens.css"), "@media (prefers-contrast: more)",
             "@media (prefers-contrast: less)", "run-console:prefers-contrast"),
            (self.root / "packages" / "design-playbook-workbench" / "design_playbook_workbench"
             / "web" / "app.css", "@media (prefers-reduced-motion: reduce)",
             "@media (prefers-reduced-motion: no-preference)", "workbench:prefers-reduced-motion"),
        )
        for path, old, new, detail in cases:
            with self.subTest(detail=detail):
                original = path.read_text(encoding="utf-8")
                try:
                    self._edit(path, old, new)
                    result = self.validate()
                finally:
                    path.write_text(original, encoding="utf-8")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(gate, result.stdout)
                self.assertIn(detail, result.stdout)

    def test_weak_increased_contrast_block_fails_the_self_audit(self) -> None:
        self._edit(self._pkg("mcp", "_shared", "tokens.css"),
                   "--dpb-muted: var(--dpb-ink);", "--dpb-muted: #94A3B8;")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  own UI meets the registry floors outside the recorded debt", result.stdout)
        self.assertIn("preview:light-more:--dpb-muted", result.stdout)

    def test_paid_debt_must_leave_the_ledger(self) -> None:
        # A ledger line for a pair that already passes is paid debt left behind.
        self._edit(self._pkg("examples", "self-audit", "baseline.json"),
                   '"known": {}', '"known": {"preview:light:--dpb-ink:--dpb-bg": "stale"}')
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("FAIL  self-audit debt ledger lists only findings that still fail", result.stdout)
        self.assertIn("preview:light:--dpb-ink:--dpb-bg", result.stdout)

    def test_self_audit_reads_the_registry_floor(self) -> None:
        # Read-through: raise the registry's text floor and a token pair that
        # passes today (muted on surface, 7.2:1 in dark) starts failing.
        self._edit(self._pkg("skills", "design-playbook", "references",
                             "rules", "a11y.md"),
                   "text-contrast >= 4.5:1", "text-contrast >= 7.5:1")
        result = self.validate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("preview:dark:--dpb-muted:--dpb-surface", result.stdout)

    def test_registry_third_party_source_name_fails_content_lint(self) -> None:
        # G8 content ban (review advisory, R4): naming a third-party source
        # this product does not credit as rule provenance must fail the
        # machine lint, not just the prose declaration in rules.md's header.
        registry = (
            self.root / "packages" / "design-playbook" / "skills"
            / "design-playbook" / "references" / "rules.md"
        )
        for name in ("ui-ux-pro-max", "impeccable", "stitch-loop", "taste-skill"):
            with self.subTest(name=name):
                registry.write_text(
                    registry.read_text(encoding="utf-8")
                    + f"\nProvenance note: derived from {name} materials.\n",
                    encoding="utf-8",
                )

                result = self.validate()

                self.assertEqual(
                    result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("G8 registry content lint", result.stdout)
                self.assertIn("VALIDATION FAILED", result.stdout)

                registry.write_text(
                    registry.read_text(encoding="utf-8").replace(
                        f"\nProvenance note: derived from {name} materials.\n",
                        "",
                    ),
                    encoding="utf-8",
                )

    def test_registry_content_lint_is_case_insensitive(self) -> None:
        registry = (
            self.root / "packages" / "design-playbook" / "skills"
            / "design-playbook" / "references" / "rules.md"
        )
        registry.write_text(
            registry.read_text(encoding="utf-8")
            + "\nProvenance note: derived from UI-UX-PRO-MAX materials.\n",
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("G8 registry content lint", result.stdout)

    def test_registry_abstract_external_reference_wording_passes(self) -> None:
        # False-positive guard: the ban targets the third-party source
        # names, not the abstract category wording the spec uses ("external
        # reference samples are research input only") or common words that
        # merely contain a banned term's fragment (taste, stitch).
        registry = (
            self.root / "packages" / "design-playbook" / "skills"
            / "design-playbook" / "references" / "rules.md"
        )
        registry.write_text(
            registry.read_text(encoding="utf-8")
            + "\n外部参考样本仅作研究输入，不构成规则来源；风格判断 without taste"
            " debate；`.stitch/DESIGN.md` 仅作基线候选路径。\n",
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALIDATION PASSED", result.stdout)

    def test_registry_reference_drift_fails(self) -> None:
        # G8 reference existence: related/overrides/supersedes must resolve
        # to registry ids with pinned versions.
        registry = self._pkg("skills", "design-playbook", "references",
                             "rules", "craft.md")
        text = registry.read_text(encoding="utf-8")
        self.assertIn("related: CRAFT-06@1", text)
        registry.write_text(
            text.replace("related: CRAFT-06@1", "related: CRAFT-99@1", 1),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("references unknown id CRAFT-99", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_craft_not_applicable_reason_drift_fails(self) -> None:
        # Seven-column migration: a blank not-applicable reason is invalid
        # (the old blank-N/A discipline carried into the three-state split).
        fixture = (
            self.root / "packages" / "design-playbook" / "examples"
            / "craft-detectors" / "saas-dashboard.md"
        )
        text = fixture.read_text(encoding="utf-8")
        marker = "Surface declares one restrained standard control radius"
        self.assertIn(marker, text)
        fixture.write_text(
            text.replace(
                "Surface declares one restrained standard control radius in "
                "design tokens; no pill or shape-geometry variation face is "
                "in scope",
                "-",
                1,
            ),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("observable reason", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_composition_detector_coverage_drift_fails(self) -> None:
        fixture = (
            self.root / "packages" / "design-playbook" / "examples"
            / "craft-detectors" / "composition-contrast.md"
        )
        text = fixture.read_text(encoding="utf-8")
        target = "| card-collection-clear | CRAFT-02@1 | applicable | - | clear |"
        self.assertIn(target, text)
        fixture.write_text(text.replace(target, "| card-collection-clear | CRAFT-02@1 | applicable | - | hit |", 1), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("CRAFT-02 contrast has hit and clear", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_craft_baseline_exception_drift_fails(self) -> None:
        fixture = (
            self.root / "packages" / "design-playbook" / "examples"
            / "craft-detectors" / "existing-brand-contrast.md"
        )
        text = fixture.read_text(encoding="utf-8")
        marker = "Baseline disposition: clear"
        self.assertIn(marker, text)
        fixture.write_text(text.replace(marker, "Baseline disposition: hit", 1), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("verified baseline wins generic detector taste", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_evaluator_craft_ledger_contract_drift_fails(self) -> None:
        evaluator = (
            self.root / "packages" / "design-playbook" / "skills"
            / "ui-evaluator" / "SKILL.md"
        )
        text = evaluator.read_text(encoding="utf-8")
        self.assertIn("`.scratch/<run>/craft-guard.md`", text)
        evaluator.write_text(
            text.replace("`.scratch/<run>/craft-guard.md`", "`.scratch/<run>/craft.md`", 1),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("ui-evaluator consumes craft registry audit rows", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_codex_plugin_json_version_drift_fails(self) -> None:
        # Issue 07 acceptance: bump漏改 .codex-plugin/plugin.json ->
        # validate FAIL (gate catches Claude/Codex version drift).
        codex_plugin = (
            self.root / "packages" / "design-playbook" / ".codex-plugin" / "plugin.json"
        )
        payload = json.loads(codex_plugin.read_text(encoding="utf-8"))
        payload["version"] = "9.9.9"  # drift off Claude plugin.json
        codex_plugin.write_text(json.dumps(payload), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("9.9.9", result.stdout)
        self.assertIn("matches Claude plugin.json", result.stdout)

    def test_codex_short_description_drift_fails(self) -> None:
        # ADR-0040 positioning: the Codex picker copy is a leading truncation
        # of the canonical description. Template and snapshot can drift
        # together -- that is how the pre-0.24 framing survived the pinned
        # description trio -- so this counterexample moves every published
        # description site in place (including the generated portable
        # manifest, T-156) and leaves the adapter drift gate clean.
        source = (
            self.root / "packages" / "design-playbook"
            / ".claude-plugin" / "plugin.json"
        )
        old = json.loads(source.read_text(encoding="utf-8"))["description"]
        new = "A rephrased front-door claim that no picker copy truncates"
        for relative in (
            "packages/design-playbook/.claude-plugin/plugin.json",
            "packages/design-playbook/.codex-plugin/plugin.json",
            "packages/design-playbook/package.json",
            "packages/design-playbook/plugin.json",
            ".claude-plugin/marketplace.json",
        ):
            path = self.root / relative
            text = path.read_text(encoding="utf-8")
            self.assertIn(old, text)
            path.write_text(text.replace(old, new), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("interface.shortDescription is a prefix", result.stdout)
        # The drift gate stays clean, so the new positioning check is the
        # failure under test rather than a stale generated snapshot.
        self.assertNotIn("FAIL  adapter", result.stdout)

    def test_dsh_dependency_version_drift_fails(self) -> None:
        dsh_package = (
            self.root / "packages" / "dsh-design-playbook" / "package.json"
        )
        payload = json.loads(dsh_package.read_text(encoding="utf-8"))
        payload["dependencies"]["design-playbook"] = "^0.13.0"
        dsh_package.write_text(json.dumps(payload), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "dsh-design-playbook dependency on design-playbook '^0.13.0'",
            result.stdout,
        )
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_codex_mcp_target_missing_fails(self) -> None:
        # Issue 07 acceptance: .codex-plugin/mcp.json points preview at
        # ./mcp/preview/server.py (resolved relative to its install cwd).
        # A missing target file would surface only at runtime in a foreign
        # agent; the static gate must catch it.
        codex_mcp = (
            self.root / "packages" / "design-playbook" / ".codex-plugin" / "mcp.json"
        )
        payload = json.loads(codex_mcp.read_text(encoding="utf-8"))
        payload["mcpServers"]["design-playbook-preview"]["args"] = [
            "./mcp/preview/missing.py"
        ]
        codex_mcp.write_text(json.dumps(payload), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("target exists on disk", result.stdout)
        self.assertIn("./mcp/preview/missing.py", result.stdout)

    def test_agents_source_path_missing_fails(self) -> None:
        # Issue 07 acceptance: .agents/plugins/marketplace.json plugins[0]
        # .source.path must resolve to a real dir. A stale path ships a
        # broken install to Codex marketplace consumers.
        agents_market = self.root / ".agents" / "plugins" / "marketplace.json"
        payload = json.loads(agents_market.read_text(encoding="utf-8"))
        payload["plugins"][0]["source"]["path"] = "./packages/nonexistent"
        agents_market.write_text(json.dumps(payload), encoding="utf-8")

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("source.path exists", result.stdout)
        self.assertIn("./packages/nonexistent", result.stdout)
    def test_extra_command_without_version_admission_fails(self) -> None:
        # ADR-0015: main must never expose unreleased capability
        # under a released version. A 4th command while plugin.json still
        # declares 0.9.x must fail the gate.
        fake = (
            self.root / "packages" / "design-playbook" / "commands"
            / "fake-review.md"
        )
        fake.write_text(
            "---\ndescription: hypothetical fourth command\n---\nbody\n",
            encoding="utf-8",
        )

        result = self.validate()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("expects commands", result.stdout)
        self.assertIn("VALIDATION FAILED", result.stdout)

    def test_fixture_without_git_skips_ruff(self) -> None:
        result = self.validate()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ruff skipped", result.stdout)
        self.assertIn("no git inventory", result.stdout)

    def test_ci_installs_ruff_from_shared_pin(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import _checks
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertEqual(_checks.RUFF_VERSION, "0.15.12")
        self.assertIn("from _checks import RUFF_VERSION", ci)
        self.assertIn('ruff==${RUFF_VERSION}', ci)
        self.assertNotIn(f"ruff=={_checks.RUFF_VERSION}", ci)

    def test_workflows_install_playwright_from_shared_pin(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import _checks
        for name in ("ci.yml", "release.yml"):
            text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn("from _checks import PLAYWRIGHT_VERSION", text, name)
            self.assertIn('playwright==${PLAYWRIGHT_VERSION}', text, name)
            self.assertNotIn(f"playwright=={_checks.PLAYWRIGHT_VERSION}", text, name)
            self.assertNotIn("pip install playwright\n", text, name)

    def test_windows_job_runs_frontend_review_under_windows_paths(self) -> None:
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        windows = ci.split("powershell-quoting:", 1)[1]
        self.assertIn("runs-on: windows-latest", windows)
        self.assertIn("python -m pip install pytest", windows)
        self.assertIn("python -m pytest tests/test_frontend_review.py", windows)

    def test_no_windows_job_uses_a_backslash_line_continuation(self) -> None:
        """A Windows job runs under PowerShell, where `\\` does not continue.

        The failure is a parser error at the first flag on the next line, so
        the step never even starts the test it was written for.
        """
        import yaml

        data = yaml.safe_load(
            (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        )
        backslash = chr(92)
        offenders = []
        for name, job in data["jobs"].items():
            if "windows" not in str(job.get("runs-on")):
                continue
            for step in job["steps"]:
                if backslash in (step.get("run") or ""):
                    offenders.append(f"{name}: {step.get('name')}")
        self.assertEqual(offenders, [], f"backslash continuations: {offenders}")


    def test_bare_fork_agent_name_fails(self) -> None:
        # A bare agent name silently selects the host's general-purpose child;
        # the gate must require the plugin namespace.
        skill = (
            self.root / "packages" / "design-playbook" / "skills"
            / "ui-evaluator" / "SKILL.md"
        )
        skill.write_text(
            skill.read_text(encoding="utf-8").replace(
                "agent: design-playbook:ui-evaluator", "agent: ui-evaluator"
            ),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("fork agent is namespaced", result.stdout)

    def test_missing_fork_agent_definition_fails(self) -> None:
        (self.root / "packages" / "design-playbook" / "agents"
         / "ui-evaluator.md").unlink()

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("read-only evaluator agent definition ships", result.stdout)
        self.assertIn("fork agent definition ships", result.stdout)

    def test_removed_fork_configuration_fails(self) -> None:
        skill = (
            self.root / "packages" / "design-playbook" / "skills"
            / "ui-evaluator" / "SKILL.md"
        )
        skill.write_text(
            skill.read_text(encoding="utf-8").replace("context: fork\n", ""),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("at least one skill declares context: fork", result.stdout)

    def _add_unrelated_fork_skill(self) -> None:
        skill = (
            self.root / "packages" / "design-playbook" / "skills"
            / "unrelated-fork" / "SKILL.md"
        )
        skill.parent.mkdir(parents=True)
        skill.write_text(
            "---\nname: unrelated-fork\ndescription: unrelated fork skill\n"
            "context: fork\nagent: design-playbook:ui-evaluator\n"
            "background: false\n---\n\nunrelated body\n",
            encoding="utf-8",
        )

    def test_unrelated_fork_cannot_mask_a_missing_evaluator_fork(self) -> None:
        evaluator = (
            self.root / "packages" / "design-playbook" / "skills"
            / "ui-evaluator" / "SKILL.md"
        )
        evaluator.write_text(
            evaluator.read_text(encoding="utf-8").replace("context: fork\n", ""),
            encoding="utf-8",
        )
        self._add_unrelated_fork_skill()

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ui-evaluator itself declares context: fork", result.stdout)

    def test_unrelated_fork_cannot_mask_a_background_evaluator(self) -> None:
        evaluator = (
            self.root / "packages" / "design-playbook" / "skills"
            / "ui-evaluator" / "SKILL.md"
        )
        evaluator.write_text(
            evaluator.read_text(encoding="utf-8").replace(
                "background: false", "background: true"
            ),
            encoding="utf-8",
        )
        self._add_unrelated_fork_skill()

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "ui-evaluator itself runs in the foreground (background: false)",
            result.stdout,
        )

    def test_evaluator_agent_with_a_write_tool_fails(self) -> None:
        agent = (
            self.root / "packages" / "design-playbook" / "agents"
            / "ui-evaluator.md"
        )
        agent.write_text(
            agent.read_text(encoding="utf-8").replace(
                "tools: Read, Glob, Grep", "tools: Read, Glob, Grep, Write"
            ),
            encoding="utf-8",
        )

        result = self.validate()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tools are read-only", result.stdout)


class GitIgnoreBoundaryTests(unittest.TestCase):
    def test_evidence_runtime_sources_are_trackable_without_run_artifacts(self) -> None:
        sources = [
            "packages/design-playbook/mcp/evidence/handoff_i18n.py",
            "packages/design-playbook/tests/evidence/test_handoff_i18n.py",
        ]
        artifacts = [
            "evidence/screenshot.png",
            ".scratch/run/evidence/screenshot.png",
            "packages/design-playbook/mcp/evidence/__pycache__/handoff.pyc",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copy2(ROOT / ".gitignore", repo / ".gitignore")
            subprocess.run(
                ["git", "init", "--quiet"], cwd=repo, capture_output=True, check=True, timeout=10,
            )
            result = subprocess.run(
                ["git", "check-ignore", "--no-index", "--", *sources, *artifacts],
                cwd=repo,
                capture_output=True,
                text=True,
                timeout=10,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), artifacts)


class RuffPinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import _checks
        cls.checks = _checks

    def test_parse_ruff_version_from_cli_banners(self) -> None:
        self.assertEqual(self.checks.parse_ruff_version("ruff 0.15.12\n"), "0.15.12")
        self.assertEqual(
            self.checks.parse_ruff_version(
                "ruff 0.15.12 (66f93cf7e 2026-04-24)\n"
            ),
            "0.15.12",
        )
        self.assertIsNone(self.checks.parse_ruff_version("No module named ruff"))

    def test_pin_errors_name_installed_and_required_versions(self) -> None:
        self.assertEqual(
            self.checks.ruff_pin_errors(None),
            (
                f"ruff {self.checks.RUFF_VERSION} is required; "
                f"pip install ruff=={self.checks.RUFF_VERSION}",
            ),
        )
        mismatch = self.checks.ruff_pin_errors("0.14.0")
        self.assertEqual(len(mismatch), 1)
        self.assertIn("ruff 0.14.0 is installed", mismatch[0])
        self.assertIn(f"required ruff=={self.checks.RUFF_VERSION}", mismatch[0])
        self.assertEqual(self.checks.ruff_pin_errors(self.checks.RUFF_VERSION), ())


class PipedStdoutEncodingTests(unittest.TestCase):
    """The gate must emit UTF-8 regardless of the host's pipe codec.

    T-081 family: under a pipe the Windows default stdout codec is the locale
    code page (cp936 on a zh-CN host). ``validate.py`` prints an em dash in the
    frozen-breadth line, so it used to write cp936 bytes -- and ``release.py``,
    decoding strictly as UTF-8, read a green child as "validate.py failed
    (exit 0)" because the reader thread nulled stdout.

    ``PYTHONIOENCODING`` pins that condition on every platform, so this test
    fails on a UTF-8 CI host too when the pipe-encoding guard regresses.
    """

    def test_validate_emits_utf8_on_a_non_utf8_pipe(self) -> None:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "gbk"
        env.pop("PYTHONUTF8", None)
        proc = subprocess.run(
            [sys.executable, str(VALIDATE)],
            cwd=ROOT,
            capture_output=True,
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        try:
            report = proc.stdout.decode("utf-8")
        except UnicodeDecodeError as exc:
            self.fail(f"validate.py stdout is not UTF-8 on a gbk pipe: {exc}")
        self.assertFalse(
            report.isascii(),
            "the report is ASCII-only, so this check proves nothing; the "
            "frozen-breadth line carries an em dash and must stay sampled",
        )
        self.assertIn("VALIDATION PASSED", report)


if __name__ == "__main__":
    unittest.main()
