#!/usr/bin/env python3
"""vNext S6 unit tests: P3 full-profile obligations + dogfood fixture.

Issue #41 exit criteria:
- P3 tier-matrix positives and negatives (a P3 run without the sampling
  matrix block fails G11; a complete P3 run walks the whole chain),
- the S6 dogfood fixture (this repo's own showcase queue surface) passes
  validate_run --strict end to end,
- the cross-document link self-check script stays green (CI wiring).

Black-box through validate_run.py where possible (same wiring as the
S1-S5 suites); in-process for the pure gate functions.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "packages" / "design-playbook"

if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

from design_playbook.scripts.g11_coverage import check_sampling_matrix  # noqa: E402
from design_playbook.scripts.g8_run_registry import (  # noqa: E402
    check_g8_run,
    load_registry,
)
from design_playbook.scripts.run_profile import parse_run_profile  # noqa: E402
from tests.registry_fixtures import copy_current_run, current_craft_text  # noqa: E402

P3_BASE = PKG / "examples" / "export-upgrade"
P3_RUN = P3_BASE / "run"
DOG_BASE = PKG / "examples" / "dogfood"
DOG_RUN = DOG_BASE / "run"
P2_POINTBACK = (PKG / "examples" / "export-entry" / "run" / "point-back.md"
                ).read_text(encoding="utf-8")
P2_SPEC = (PKG / "examples" / "export-entry" / "run" / "spec.md"
           ).read_text(encoding="utf-8")

BASELINE_OWNER = (
    PKG / "skills" / "design-baseline" / "scripts" / "design_baseline.py")
_BASELINE_SPEC = importlib.util.spec_from_file_location(
    "design_baseline_s6", BASELINE_OWNER)
if _BASELINE_SPEC is None or _BASELINE_SPEC.loader is None:
    raise RuntimeError(f"cannot load baseline owner: {BASELINE_OWNER}")
design_baseline = importlib.util.module_from_spec(_BASELINE_SPEC)
_BASELINE_SPEC.loader.exec_module(design_baseline)

# First-party source for the executable fixtures' generated baseline. The
# static example projects ship no frontend source, so a real prepare/confirm
# binding needs one; the run scenario itself is unchanged.
THEME_CSS = """:root {
  --color-background: #ffffff;
  --color-surface: #f7f8fa;
  --color-text: #1a1a1a;
  --color-primary: #2457d6;
}
body { font-family: Inter, system-ui, sans-serif; }
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _validate(run: Path, project: Path, *extra: str) -> subprocess.CompletedProcess[str]:  # noqa: E501
    return subprocess.run(
        [
            sys.executable,
            str(PKG / "scripts" / "validate_run.py"),
            str(run / "spec.md"),
            str(run / "point-back.md"),
            "--preview-dir", str(run / "preview"),
            "--decision-report", str(run / "decision-report.md"),
            "--evidence-dir", str(run / "evidence"),
            "--run-root", str(run),
            "--contract-project", str(project),
            "--contract-run", str(run),
            "--shaping-dir", str(run / "shaping"),
            *extra,
        ],
        capture_output=True, text=True, check=False,
        encoding="utf-8", errors="replace",
    )


def _copy_fixture(base: Path, tmp: Path) -> tuple[Path, Path]:
    """Copy <base>/project + <base>/run into tmp; return (run, project)."""
    run = Path(tmp) / "run"
    project = Path(tmp) / "project"
    copy_current_run(base / "run", run)
    shutil.copytree(base / "project", project)
    return run, project


def _prepare_executable(base: Path, tmp: Path) -> tuple[Path, Path]:
    """Rebuild a static example as an executable complete-acceptance fixture.

    Both distributed examples carry stale baseline state bound to a relative
    project root, in a sibling ``project/`` + ``run/`` layout that violates the
    baseline owner's run-inside-project containment. Complete CLI acceptance
    now verifies a present baseline, so the fixture must live at
    ``<project>/.scratch/run`` and bind through real prepare/confirm calls.
    The scenario artifacts are copied verbatim; only the current-binding sha
    references in the report are re-pointed at the freshly generated baseline.
    """

    project = Path(tmp) / "project"
    run = project / ".scratch" / "run"
    shutil.copytree(base / "project", project)
    copy_current_run(base / "run", run)
    shutil.rmtree(run / "design-baseline", ignore_errors=True)
    _write(project / "src" / "theme.css", THEME_CSS)
    design_baseline.prepare(project, run)
    design_baseline.confirm(project, run, decision="accept")
    state = json.loads(
        (run / "design-baseline" / "state.json").read_text(encoding="utf-8"))
    report = run / "decision-report.md"
    text = report.read_text(encoding="utf-8")
    current = re.search(r"(?m)^design-baseline:.*?([0-9a-f]{64})", text)
    if current is None:
        raise AssertionError("fixture report has no design-baseline line")
    _write(report, text.replace(
        current.group(1), state["baseline"]["sha256"]))
    return run, project


def _rules(findings: list) -> set[str]:
    return {finding.rule_id for finding in findings}


MATRIX_MARKER_LINE = "采样矩阵:"


def _strip_matrix(text: str) -> str:
    """Remove the sampling-matrix block (marker line + its list lines)."""
    lines = text.splitlines()
    out: list[str] = []
    skipping = False
    for line in lines:
        if line.strip() == MATRIX_MARKER_LINE:
            skipping = True
            continue
        if skipping:
            stripped = line.strip()
            if stripped.startswith("- "):
                continue
            skipping = False
        out.append(line)
    return "\n".join(out)


class P3MatrixObligationTests(unittest.TestCase):
    """S6 machine face: the effective tier P3 makes the matrix block
    mandatory (loop-prototype 1.2 'sampling matrix fully executed')."""

    def test_p3_without_matrix_fails(self) -> None:
        findings = check_sampling_matrix(
            P2_POINTBACK.replace(MATRIX_MARKER_LINE + "\n", "")
            if MATRIX_MARKER_LINE in P2_POINTBACK else P2_POINTBACK,
            P2_SPEC, tier="P3")
        self.assertIn("G11.matrix_required", _rules(findings))

    def test_p3_with_matrix_passes(self) -> None:
        self.assertEqual(
            check_sampling_matrix(P2_POINTBACK, P2_SPEC, tier="P3"), [])

    def test_matrix_less_reports_stay_legal_below_p3(self) -> None:
        stripped = _strip_matrix(P2_POINTBACK)
        self.assertEqual(check_sampling_matrix(stripped, P2_SPEC), [])
        self.assertEqual(
            check_sampling_matrix(stripped, P2_SPEC, tier="P2"), [])
        self.assertEqual(
            check_sampling_matrix(stripped, P2_SPEC, tier="P1"), [])

    def test_p3_without_coverage_statement_reports_the_gap(self) -> None:
        findings = check_sampling_matrix("# bare report\n", P2_SPEC, tier="P3")
        self.assertIn("G11.matrix_required", _rules(findings))
        self.assertIn("no Coverage statement",
                      findings[0].actual if findings else "")


class P3ChainWalkthroughTests(unittest.TestCase):
    """The P3 fixtures walk the full chain; obligations bind on the
    declared (and effective) tier only."""

    def test_export_upgrade_full_p3_chain_strict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run, project = _prepare_executable(P3_BASE, tmp)
            result = _validate(run, project, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("RUN OK", result.stdout)

    def test_export_upgrade_missing_matrix_breaks_the_chain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run, project = _prepare_executable(P3_BASE, tmp)
            _write(run / "point-back.md", _strip_matrix(
                (run / "point-back.md").read_text(encoding="utf-8")))
            result = _validate(run, project)
            self.assertEqual(result.returncode, 1)
            self.assertIn("G11 coverage: P3 (full profile)", result.stdout)
            self.assertIn("sampling matrix", result.stdout)

    def test_effective_tier_after_recorded_upgrade_demands_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run, project = _prepare_executable(P3_BASE, tmp)
            plan = (run / "plan.md").read_text(encoding="utf-8")
            plan = plan.replace(
                "tier: P3",
                "tier: P2"
            ).replace(
                "upgrades: []",
                "upgrades:\n  - 2026-08-14T11:00:00Z E3 (R3 challenge -> "
                "explore re-entry) -> P3"
            )
            _write(run / "plan.md", plan)
            _write(run / "point-back.md", _strip_matrix(
                (run / "point-back.md").read_text(encoding="utf-8")))
            result = _validate(run, project)
            self.assertEqual(result.returncode, 1)
            self.assertIn("G11 coverage: P3 (full profile)", result.stdout)

    def test_legacy_run_without_profile_is_not_rechecked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run, project = _copy_fixture(P3_BASE, tmp)
            (run / "plan.md").unlink()
            _write(run / "point-back.md", _strip_matrix(
                (run / "point-back.md").read_text(encoding="utf-8")))
            result = _validate(run, project, "--legacy")
            self.assertEqual(result.returncode, 0, result.stdout)


class DogfoodFixtureTests(unittest.TestCase):
    """Issue #41: the dogfood run over this repo's own showcase queue
    surface passes the full P3 chain (static synthesized artifacts)."""

    def test_dogfood_full_p3_chain_strict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run, project = _prepare_executable(DOG_BASE, tmp)
            result = _validate(run, project, "--strict")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("RUN OK", result.stdout)

    def test_dogfood_missing_matrix_breaks_the_chain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run, project = _prepare_executable(DOG_BASE, tmp)
            _write(run / "point-back.md", _strip_matrix(
                (run / "point-back.md").read_text(encoding="utf-8")))
            result = _validate(run, project)
            self.assertEqual(result.returncode, 1)
            self.assertIn("G11 coverage: P3 (full profile)", result.stdout)

    def test_dogfood_g8_full_evaluation_enforced(self) -> None:
        # P3 demands one audit row per reviewable advisory entry: drop one
        # row and the run-level registry gate fires (no silent predicate
        # skip on the full profile).
        with tempfile.TemporaryDirectory() as tmp:
            run, project = _prepare_executable(DOG_BASE, tmp)
            craft = (run / "craft-guard.md").read_text(encoding="utf-8")
            lines = [line for line in craft.splitlines()
                     if not line.startswith("| PERF-01@2 ")]
            _write(run / "craft-guard.md", "\n".join(lines) + "\n")
            result = _validate(run, project)
            self.assertEqual(result.returncode, 1)
            self.assertIn("G8 run: P3 demands full predicate evaluation",
                          result.stdout)
            self.assertIn("PERF-01", result.stdout)

    def test_dogfood_run_status_narration(self) -> None:
        result = subprocess.run(
            [sys.executable, str(PKG / "scripts" / "run_status.py"),
             str(DOG_RUN)],
            capture_output=True, text=True, check=False,
        encoding="utf-8", errors="replace",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for needle in ("tier P3", "E3", "R3 x1, R4 x1", "verdict: Pass"):
            self.assertIn(needle, result.stdout)


class ShowcaseG8CoverageTests(unittest.TestCase):
    """T-182: the archived showcase run keeps a complete G8 row set.

    The case-reader run predates several registry entries; its craft-guard
    carries an explicit archive-completion block. This pins that block so a
    missing row cannot reappear silently.
    """

    SHOWCASE_RUN = PKG / "showcase" / "case-reader" / "run"

    @classmethod
    def setUpClass(cls) -> None:
        cls.entries, _ = load_registry()
        cls.craft_text = current_craft_text(
            (cls.SHOWCASE_RUN / "craft-guard.md").read_text(encoding="utf-8"))
        profile = parse_run_profile(
            (cls.SHOWCASE_RUN / "plan.md").read_text(encoding="utf-8"))
        cls.tier = profile.tier if profile is not None else None

    def test_showcase_run_has_every_required_row(self) -> None:
        self.assertEqual(self.tier, "P2")
        self.assertEqual(check_g8_run(self.craft_text, self.entries, self.tier), [])

    def test_dropping_one_row_is_reported(self) -> None:
        lines = [line for line in self.craft_text.splitlines()
                 if not line.startswith("| STATE-05@")]
        self.assertEqual(len(lines), len(self.craft_text.splitlines()) - 1)
        findings = check_g8_run("\n".join(lines) + "\n", self.entries, self.tier)
        self.assertIn("G8.run_missing_row", _rules(findings))
        self.assertTrue(any("STATE-05" in item.message for item in findings))


class ShowcaseStrictRunTests(unittest.TestCase):
    """存档案例在默认严格模式下通过，并对绑定工件缺失保持失败关闭。"""

    SHOWCASE_RUN = PKG / "showcase" / "case-reader" / "run"

    def _validate_run(
        self, run: Path, *, with_contract: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        command = [
            sys.executable, str(PKG / "scripts" / "validate_run.py"),
            str(run / "spec.md"), str(run / "point-back.md"),
            "--run-root", str(run),
            "--evidence-dir", str(run / "evidence"),
        ]
        if with_contract:
            command += [
                "--contract-project", str(self.SHOWCASE_RUN.parent),
                "--contract-run", str(run),
            ]
        return subprocess.run(
            command, cwd=ROOT, capture_output=True, text=True,
            check=False, encoding="utf-8", errors="replace",
        )

    def test_case_reader_passes_default_strict_validation(self) -> None:
        for with_contract in (False, True):
            with self.subTest(with_contract=with_contract), \
                    tempfile.TemporaryDirectory() as tmp:
                run = copy_current_run(self.SHOWCASE_RUN, Path(tmp) / "run")
                result = self._validate_run(run, with_contract=with_contract)
                self.assertEqual(
                    result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("RUN OK", result.stdout)

    def test_manifest_hashes_match_committed_artifacts(self) -> None:
        evidence = self.SHOWCASE_RUN / "evidence"
        entries = [
            json.loads(line)
            for line in (evidence / "manifest.jsonl").read_text(
                encoding="utf-8").splitlines()
        ]
        for entry in entries:
            with self.subTest(artifact=entry["artifact"]):
                digest = hashlib.sha256(
                    (evidence / entry["artifact"]).read_bytes()).hexdigest()
                self.assertEqual(digest, entry["sha256"])

    def test_walk_archive_is_portable_and_intact(self) -> None:
        artifact = self.SHOWCASE_RUN / "evidence" / "L6.1-all-docs-walk.json"
        with zipfile.ZipFile(artifact) as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            frames = {name for name in names if name.endswith(".jpeg")}
            self.assertEqual(len(frames), 6)
            self.assertEqual(len(names), 9)
            self.assertEqual(
                set(names) - frames,
                {"trace.trace", "trace.network", "trace.stacks"},
            )
            for name in names:
                with self.subTest(member=name):
                    data = archive.read(name)
                    if name in frames:
                        self.assertTrue(data.startswith(b"\xff\xd8"))
                        self.assertTrue(data.endswith(b"\xff\xd9"))
                        continue
                    text = data.decode("utf-8")
                    for marker in ("D:", "code_space", "file:///D"):
                        self.assertFalse(
                            marker in text,
                            f"{name} contains host marker {marker!r}",
                        )
                    pending = tuple(
                        json.loads(line) for line in text.splitlines()
                        if line.strip()
                    )
                    while pending:
                        value, *remaining = pending
                        pending = tuple(remaining)
                        if isinstance(value, dict):
                            pending += tuple(value) + tuple(value.values())
                        elif isinstance(value, list):
                            pending += tuple(value)
                        elif isinstance(value, str):
                            self.assertNotRegex(
                                value,
                                r"(?i)[a-z]:[/\\]|[/\\](?:Users|home)[/\\]",
                            )

    def test_missing_bound_artifact_fails_default_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run"
            copy_current_run(self.SHOWCASE_RUN, run)
            baseline = self._validate_run(run)
            self.assertEqual(
                baseline.returncode, 0, baseline.stdout + baseline.stderr)
            artifact = run / "evidence" / "L6.1-all-docs-walk.json"
            artifact.unlink()
            result = self._validate_run(run)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(artifact.name, result.stdout + result.stderr)


class DocLinkSelfCheckTests(unittest.TestCase):
    """The S6 cross-document link checker runs green and is wired in CI."""

    def test_no_broken_relative_links(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_doc_links.py")],
            capture_output=True, text=True, check=False,
        encoding="utf-8", errors="replace",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("DOC LINKS OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
