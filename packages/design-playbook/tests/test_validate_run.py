#!/usr/bin/env python3
"""Regression-test the deterministic run seam and its diagnostics."""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent
VALIDATOR = PACKAGE / "scripts" / "validate_run.py"
RUN_STATUS = PACKAGE / "scripts" / "run_status.py"
FIX = HERE / "fixtures"
PASS = FIX / "pass"
FAIL = FIX / "fail"
# Reports that only satisfy the pre-2026-11 non-strict mode. They are valid
# solely under the explicit --legacy opt-out.
LEGACY = FIX / "legacy"

if str(PACKAGE) not in sys.path:
    sys.path.insert(0, str(PACKAGE))

from tests.registry_fixtures import copy_current_run  # noqa: E402

_BASELINE_OWNER_PATH = (
    PACKAGE / "skills" / "design-baseline" / "scripts" / "design_baseline.py")
_BASELINE_SPEC = importlib.util.spec_from_file_location(
    "design_baseline_seam", _BASELINE_OWNER_PATH)
if _BASELINE_SPEC is None or _BASELINE_SPEC.loader is None:
    raise RuntimeError(f"cannot load baseline owner: {_BASELINE_OWNER_PATH}")
design_baseline = importlib.util.module_from_spec(_BASELINE_SPEC)
_BASELINE_SPEC.loader.exec_module(design_baseline)

# Executable complete-acceptance fixtures need first-party source for a real
# baseline binding; the static example projects ship none.
THEME_CSS = """:root {
  --color-background: #ffffff;
  --color-surface: #f7f8fa;
  --color-text: #1a1a1a;
  --color-primary: #2457d6;
}
body { font-family: Inter, system-ui, sans-serif; }
"""


def run(spec: Path, pointback: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    """Invoke the CLI exactly as a user would: no injected strictness flag.

    A bare call therefore exercises the fail-closed default. Tests that judge
    one legacy gate on a legacy-shaped fixture name ``run_legacy`` (or pass
    ``--legacy`` themselves) so the downgrade is part of the test's intent.
    """
    return subprocess.run(
        [sys.executable, str(VALIDATOR), str(spec), str(pointback), *extra],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def run_legacy(
    spec: Path, pointback: Path, *extra: str
) -> subprocess.CompletedProcess[str]:
    """Explicit --legacy opt-out: the pre-2026-11 structural reading."""
    return run(spec, pointback, "--legacy", *extra)


def expect_valid(
    failures: list[str],
    name: str,
    spec: Path,
    pointback: Path,
    *extra: str,
    legacy: bool = False,
) -> None:
    if not spec.is_file() or not pointback.is_file():
        failures.append(f"{name}: fixture pair is incomplete")
        return
    result = run_legacy(spec, pointback, *extra) if legacy else run(
        spec, pointback, *extra
    )
    if result.returncode != 0:
        failures.append(
            f"{name}: expected exit 0, got {result.returncode}; "
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
    elif result.stderr:
        failures.append(f"{name}: unexpected stderr {result.stderr!r}")
    elif "RUN OK" not in result.stdout:
        failures.append(f"{name}: success diagnostic missing")
    else:
        print(f"  ok    {name} is valid")


def expect_invalid(
    failures: list[str],
    name: str,
    spec: Path,
    pointback: Path,
    diagnostic: str,
    *extra: str,
    legacy: bool = False,
) -> None:
    if not spec.is_file() or not pointback.is_file():
        failures.append(f"{name}: fixture pair is incomplete")
        return
    result = run_legacy(spec, pointback, *extra) if legacy else run(
        spec, pointback, *extra
    )
    if result.returncode != 1:
        failures.append(
            f"{name}: expected artifact-invalid exit 1, got "
            f"{result.returncode}; stdout={result.stdout!r} "
            f"stderr={result.stderr!r}"
        )
    elif result.stderr:
        failures.append(f"{name}: unexpected stderr {result.stderr!r}")
    elif diagnostic not in result.stdout:
        failures.append(
            f"{name}: expected diagnostic {diagnostic!r}; stdout={result.stdout!r}"
        )
    else:
        print(f"  ok    {name} rejects with {diagnostic!r}")


def _zero_findings_pair() -> tuple[Path, Path]:
    return PASS / "zero-findings.spec.md", PASS / "zero-findings.point-back.md"


# A decision report that is shape-valid since T-153: G10 now reads the
# top-block axes (scene / density / template / regions / components) whenever
# a report exists, so fixtures whose report content is irrelevant to the test
# still have to declare them.
_SHAPE_VALID_REPORT = (
    "# decision report\n\n"
    "```text\n"
    "scene: ops list\n"
    "density: console-tight\n"
    "template: table shell with a status region\n"
    "regions: main -> list table; status -> row state summary\n"
    "components: row action -> Button (secondary); status -> Badge\n"
    "```\n"
)


def _json_rule_ids(
    result: subprocess.CompletedProcess[str],
) -> set[str] | None:
    """Return the JSON projection's rule-id set, or None when unparseable."""
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, list):
        return None
    return {
        item.get("rule_id")
        for item in payload
        if isinstance(item, dict) and item.get("rule_id")
    }


def _g5_args(case_dir: Path) -> list[str]:
    preview = case_dir / "preview"
    report = case_dir / "decision-report.md"
    args = ["--preview-dir", str(preview)]
    if report.is_file():
        args.extend(["--decision-report", str(report)])
    return args


def _g6_args(case_dir: Path) -> list[str]:
    evidence = case_dir / "evidence"
    return ["--evidence-dir", str(evidence), "--run-root", str(case_dir)]


def _write_text(path: Path, text: str) -> None:
    """Create parent dirs and write a UTF-8 file inside a temp run root."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _executable_example(base: Path, tmp: Path) -> tuple[Path, Path]:
    """Copy a static example into owner containment and bind a real baseline.

    Complete acceptance verifies a present baseline, so executable copies use
    ``<project>/.scratch/run`` (the owner requires the run inside the project),
    drop the stale state, and bind through prepare/confirm. The report's
    current-binding references are re-pointed at the generated sha; scenario
    artifacts otherwise stay verbatim.
    """
    project = Path(tmp) / "project"
    run_dir = project / ".scratch" / "run"
    shutil.copytree(base / "project", project)
    copy_current_run(base / "run", run_dir)
    shutil.rmtree(run_dir / "design-baseline", ignore_errors=True)
    _write_text(project / "src" / "theme.css", THEME_CSS)
    design_baseline.prepare(project, run_dir)
    design_baseline.confirm(project, run_dir, decision="accept")
    state = json.loads(
        (run_dir / "design-baseline" / "state.json").read_text(
            encoding="utf-8"))
    report = run_dir / "decision-report.md"
    text = report.read_text(encoding="utf-8")
    current = re.search(r"(?m)^design-baseline:.*?([0-9a-f]{64})", text)
    if current is None:
        raise AssertionError("fixture report has no design-baseline line")
    _write_text(report, text.replace(
        current.group(1), state["baseline"]["sha256"]))
    return run_dir, project


def _confirm_record(
    round_n: int,
    *,
    confirmed: bool = True,
    floor_pass: bool = True,
    report_ref: str = "decision-report.md",
    prototype_html_hash: str | None = None,
    floor_failure: str = "",
) -> dict:
    """Build a confirm-round JSON payload mirroring trusted-side confirm.py.

    ``prototype_html_hash`` is omitted by default so legacy-style records can
    still be constructed; pass an explicit value to exercise the hash gate.
    """
    record: dict = {
        "round": round_n,
        "report_ref": report_ref,
        "confirmed": confirmed,
        "floor_pass": floor_pass,
        "selected_options": ["确认通过"],
        "feedback": "确认通过，无修改意见",
        "timestamp": "2026-07-21T12:00:00+08:00",
        "prototype_path": f"preview/round-{round_n}.html",
    }
    if prototype_html_hash is not None:
        record["prototype_html_hash"] = prototype_html_hash
    if floor_failure:
        record["floor_failure"] = floor_failure
    return record


# Point-back with one ``evidence/`` observed that escapes the evidence/
# subtree via ``..`` (issue 04/G6). Otherwise shaped to pass G1-G4 against
# the zero-findings spec (5 L6 items, Pass verdict, no findings).
_G6_ESCAPE_POINTBACK = """# Point-back findings - escape probe

## Verdict

**Pass.**

## Evidence ledger

```text
criterion: L6.1
required: declared proof for L6.1
observed: fixture evidence for L6.1
result: pass

criterion: L6.2
required: declared proof for L6.2
observed: fixture evidence for L6.2
result: pass

criterion: L6.3
required: declared proof for L6.3
observed: evidence/../spec.md
result: pass

criterion: L6.4
required: declared proof for L6.4
observed: fixture evidence for L6.4
result: pass

criterion: L6.5
required: declared proof for L6.5
observed: fixture evidence for L6.5
result: pass
```
"""


def _g6_probe_pointback(observed_l6_1: str) -> str:
    """Build a G6-probe point-back: L6.1's observed is the probe; L6.2-L6.5
    are free-text pass rows. Pass verdict + no findings keeps G1-G4 happy
    against the zero-findings spec (5 L6 items), so only G6 fires on L6.1."""
    return f"""# Point-back findings - G6 probe

## Verdict

**Pass.**

## Evidence ledger

```text
criterion: L6.1
required: declared proof for L6.1
observed: {observed_l6_1}
result: pass

criterion: L6.2
required: declared proof for L6.2
observed: fixture evidence for L6.2
result: pass

criterion: L6.3
required: declared proof for L6.3
observed: fixture evidence for L6.3
result: pass

criterion: L6.4
required: declared proof for L6.4
observed: fixture evidence for L6.4
result: pass

criterion: L6.5
required: declared proof for L6.5
observed: fixture evidence for L6.5
result: pass
```
"""


def _verdict_probe_pointback(verdict_section: str) -> str:
    """Build a point-back whose only variable is the Verdict section.

    One non-blocking finding + 5 all-pass L6 evidence rows. Against the
    zero-findings spec (5 L6 items) this passes G1/G2/G4 for both Pass and
    Recirculate, so only G3 fires on a Verdict defect. Used by the
    ADR-0025 Verdict syntax-facts regression (issue #11) to pin G3 rule IDs
    and the run-status sanctioned correction.
    """
    return f"""# Point-back - verdict probe

{verdict_section}
## Findings

```text
issue: polish spacing on card header
source: craft
fix: tighten padding
severity: S1
```

## Evidence ledger

```text
criterion: L6.1
required: declared proof for L6.1
observed: fixture evidence for L6.1
result: pass

criterion: L6.2
required: declared proof for L6.2
observed: fixture evidence for L6.2
result: pass

criterion: L6.3
required: declared proof for L6.3
observed: fixture evidence for L6.3
result: pass

criterion: L6.4
required: declared proof for L6.4
observed: fixture evidence for L6.4
result: pass

criterion: L6.5
required: declared proof for L6.5
observed: fixture evidence for L6.5
result: pass
```
"""


def _native_unlink(path: Path) -> None:
    """Remove a file/symlink bypassing the OS traversal refusal + shim crash.

    On some Windows sandboxes a symlink's *creation* succeeds but the OS
    refuses to *traverse* it (treating it as an untrusted mount point, OSError
    [WinError 448]), which also crashes the CodeBuddy safe-delete shim during
    ``TemporaryDirectory`` cleanup (its ``_path_for_compare`` calls
    ``os.path.realpath``). ``ctypes DeleteFileW`` deletes the link directly
    without resolving it.
    """
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.DeleteFileW(str(path))
    else:
        os.unlink(path)


def _symlink_traversable(link: Path) -> bool:
    """True if ``link`` can actually be traversed (resolved) on this platform.

    Used to skip the M6 realpath-escape assertion when the OS allows creating
    a symlink but refuses to follow it - the test then cannot exercise the
    realpath defence. The freshly-created link is cleaned up natively so the
    enclosing ``TemporaryDirectory`` teardown does not crash.
    """
    try:
        link.resolve(strict=False)
        return True
    except OSError:
        _native_unlink(link)
        return False


def main() -> int:
    failures: list[str] = []

    pass_specs = sorted(PASS.glob("*spec.md"))
    if not pass_specs:
        failures.append("no pass fixtures found")
    for spec in pass_specs:
        pointback = spec.with_name(spec.name.replace("spec.md", "point-back.md"))
        name = spec.name.replace(".spec.md", "").replace("spec", "default")
        expect_valid(failures, f"pass/{name}", spec, pointback, legacy=True)

    expect_valid(
        failures,
        "pass/recirculate-mentions-pass",
        PASS / "zero-findings.spec.md",
        PASS / "recirculate-mentions-pass.point-back.md",
        legacy=True,
    )
    expect_valid(
        failures,
        "showcase/direct",
        PACKAGE / "showcase" / "01-spec.md",
        PACKAGE / "showcase" / "03-point-back.md",
        legacy=True,
    )
    expect_valid(
        failures,
        "showcase/preview-g5",
        PACKAGE / "showcase" / "01-spec.md",
        PACKAGE / "showcase" / "03-point-back.md",
        "--preview-dir",
        str(PACKAGE / "showcase" / "preview"),
        "--decision-report",
        str(PACKAGE / "showcase" / "preview" / "decision-report.md"),
        legacy=True,
    )

    cases = [
        (
            "g1-spec-no-criteria",
            FAIL / "g1-spec-no-criteria.spec.md",
            FAIL / "g1-spec-no-criteria.point-back.md",
            "spec: L6.1 missing Given, When, Then",
        ),
        (
            "g1-missing-when",
            FAIL / "g1-missing-when.spec.md",
            FAIL / "g1-spec-no-criteria.point-back.md",
            "spec: L6.1 missing When",
        ),
        (
            "g1-missing-then",
            FAIL / "g1-missing-then.spec.md",
            FAIL / "g1-spec-no-criteria.point-back.md",
            "spec: L6.1 missing Then",
        ),
        (
            "g2-empty-source",
            FAIL / "g2-empty-source.spec.md",
            FAIL / "g2-empty-source.point-back.md",
            "has empty source",
        ),
        (
            "g2-empty-issue",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-empty-issue.point-back.md",
            "has empty issue",
        ),
        (
            "g2-empty-fix",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-empty-fix.point-back.md",
            "has empty fix",
        ),
        (
            "g2-empty-severity",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-empty-severity.point-back.md",
            "has empty severity",
        ),
        (
            "g2-missing-evidence",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-missing-evidence.point-back.md",
            "evidence: no criterion-shaped ledger entries",
        ),
        (
            "g2-empty-observed",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-empty-observed.point-back.md",
            "evidence: row 3 has empty observed",
        ),
        (
            "g2-missing-l6",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-missing-l6.point-back.md",
            "evidence: missing ledger row for L6.5",
        ),
        (
            "g2-repeated-l6",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-repeated-l6.point-back.md",
            "evidence: repeated ledger rows for L6.4",
        ),
        (
            "g2-unknown-l6",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-unknown-l6.point-back.md",
            "evidence: ledger references unknown L6.6",
        ),
        (
            "g2-pass-failed-evidence",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-pass-failed-evidence.point-back.md",
            "evidence: Pass requires row 3 result pass, got 'fail'",
        ),
        (
            "g2-invalid-evidence-result",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-invalid-evidence-result.point-back.md",
            "evidence: row 3 has invalid result 'maybe'",
        ),
        (
            "g3-fake-closure",
            FAIL / "g3-fake-closure.spec.md",
            FAIL / "g3-fake-closure.point-back.md",
            "Pass verdict but no '0 blocking' closure trail",
        ),
        (
            "g3-pass-no-closure",
            FAIL / "g3-pass-no-closure.spec.md",
            FAIL / "g3-pass-no-closure.point-back.md",
            "Pass verdict but no '0 blocking' closure trail",
        ),
        (
            "g3-missing-verdict",
            PASS / "zero-findings.spec.md",
            FAIL / "g3-missing-verdict.point-back.md",
            "missing explicit Verdict section",
        ),
        (
            "g4-underloop",
            FAIL / "g4-underloop.spec.md",
            FAIL / "g4-underloop.point-back.md",
            "no matching closure trail for issue 'abort run without confirm'",
        ),
    ]
    for name, spec, pointback, diagnostic in cases:
        expect_invalid(failures, name, spec, pointback, diagnostic, legacy=True)

    missing = run(PASS / "zero-findings.spec.md", HERE / "__missing__.md")
    if missing.returncode != 2 or "RUN ERROR" not in missing.stdout:
        failures.append(
            "missing input must be an operational exit 2, not artifact exit 1"
        )
    else:
        print("  ok    missing input exits 2")

    # --- ADR-0025 Verdict syntax-facts (issue #11) ---
    # G3 and run status now share one Verdict parse (verdict_syntax). Pin
    # that the G3 gate still rejects every invalid Verdict cardinality with
    # its stable rule IDs/messages, and that run status never reports
    # `Run complete (Pass)` from missing/malformed/ambiguous/repeated text.
    verdict_spec = PASS / "zero-findings.spec.md"

    # --- T-081 family: run_status --json must be UTF-8 on a locale-codec pipe ---
    # --json is a JSON document, so every consumer reads it as strict UTF-8,
    # and the narration strings in status_projection carry em dashes. Under a
    # pipe whose codec is the locale code page the serialized document used to
    # hold cp936 bytes, which nulled the caller's stdout instead of parsing.
    # PYTHONIOENCODING pins that condition on every platform, so this check
    # fails on Linux CI too when the pipe-encoding guard regresses.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        _write_text(run_root / "spec.md", "spec\n")
        _write_text(run_root / "point-back.md", _verdict_probe_pointback(""))
        locale_env = dict(os.environ)
        locale_env["PYTHONIOENCODING"] = "gbk"
        locale_env.pop("PYTHONUTF8", None)
        piped = subprocess.run(
            [sys.executable, str(RUN_STATUS), str(run_root), "--json"],
            capture_output=True,
            env=locale_env,
        )
        try:
            document = piped.stdout.decode("utf-8")
        except UnicodeDecodeError as exc:
            failures.append(
                "run_status --json is not UTF-8 under a locale-code-page "
                f"pipe: {exc}"
            )
        else:
            if document.isascii():
                failures.append(
                    "the encoding fixture is ASCII-only, so this check proves "
                    "nothing; the run whose narration is non-ASCII must be the "
                    "one sampled here"
                )
            try:
                json.loads(document)
            except json.JSONDecodeError as exc:
                failures.append(f"run_status --json did not parse: {exc}")
            else:
                print("  ok    run_status --json stays UTF-8 on a non-UTF-8 pipe")

    def _run_status_json(run_root: Path) -> subprocess.CompletedProcess[str]:
        # errors="replace": this harness asserts behavior, and the UTF-8
        # guarantee of run_status's piped stdout has its own strict check in
        # the T-081 guard block below.
        return subprocess.run(
            [sys.executable, str(RUN_STATUS), str(run_root), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    # G3 gate: each invalid cardinality rejects with its stable diagnostic.
    verdict_gate_cases = [
        (
            "verdict/repeated-section",
            "## Verdict\n\n**Pass.**\n\n## Verdict\n\n**Pass.**\n",
            "repeated Verdict section",
        ),
        (
            "verdict/ambiguous-values",
            "## Verdict\n\nPass\nRecirculate\n",
            "exactly one Pass or Recirculate",
        ),
        (
            "verdict/no-value",
            "## Verdict\n\nMaybe\n",
            "exactly one Pass or Recirculate",
        ),
    ]
    for name, verdict_section, diagnostic in verdict_gate_cases:
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp)
            _write_text(
                run_root / "point-back.md", _verdict_probe_pointback(verdict_section)
            )
            result = run_legacy(verdict_spec, run_root / "point-back.md")
            if result.returncode != 1 or diagnostic not in result.stdout:
                failures.append(
                    f"{name}: expected exit 1 with {diagnostic!r}; "
                    f"got {result.returncode} {result.stdout!r}"
                )
            else:
                print(f"  ok    {name} rejects with {diagnostic!r}")

    # G3 gate: exactly one valid Pass or Recirculate still passes.
    for name, verdict_section in (
        ("verdict/valid-pass", "## Verdict\n\n**Pass.**\n"),
        ("verdict/valid-recirculate", "## Verdict\n\n**Recirculate.**\n"),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp)
            _write_text(
                run_root / "point-back.md", _verdict_probe_pointback(verdict_section)
            )
            result = run_legacy(verdict_spec, run_root / "point-back.md")
            if result.returncode != 0 or "RUN OK" not in result.stdout:
                failures.append(
                    f"{name}: expected exit 0 RUN OK; "
                    f"got {result.returncode} {result.stdout!r}"
                )
            else:
                print(f"  ok    {name} is valid")

    # Sanctioned correction (ADR-0025): run status must not report
    # `Run complete (Pass)` from anything other than one uniquely valid Pass.
    # Each case is a shape the old permissive line/regex scan accepted as
    # Pass but the shared parser correctly rejects.
    verdict_status_cases = [
        ("verdict-status/missing-heading", ""),
        (
            "verdict-status/repeated-section",
            "## Verdict\n\n**Pass.**\n\n## Verdict\n\n**Pass.**\n",
        ),
        ("verdict-status/ambiguous-values", "## Verdict\n\nPass\nRecirculate\n"),
        ("verdict-status/no-value", "## Verdict\n\nMaybe\n"),
        ("verdict-status/pass-outside-section", "## Verdict\n\n## Notes\n\nPass\n"),
        ("verdict-status/inline-colon-heading", "## Verdict: Pass\n"),
        ("verdict-status/misshapen-heading", "## Verdict notes\n\nPass\n"),
    ]
    for name, verdict_section in verdict_status_cases:
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp)
            _write_text(run_root / "spec.md", "spec\n")
            _write_text(
                run_root / "point-back.md", _verdict_probe_pointback(verdict_section)
            )
            result = _run_status_json(run_root)
            if result.returncode != 0:
                failures.append(
                    f"{name}: run_status exited {result.returncode}; "
                    f"{result.stdout!r} {result.stderr!r}"
                )
                continue
            payload = json.loads(result.stdout)
            if payload["verdict"] is not None:
                failures.append(
                    f"{name}: expected verdict None, got {payload['verdict']!r}"
                )
            elif "Run complete (Pass)" in payload["next"]:
                failures.append(
                    f"{name}: run_status reported Run complete (Pass) from "
                    f"invalid verdict: {payload['next']!r}"
                )
            else:
                print(f"  ok    {name} does not complete the run")

    # Regression guard: one uniquely valid Pass still completes the run.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        _write_text(run_root / "spec.md", "spec\n")
        _write_text(
            run_root / "point-back.md",
            _verdict_probe_pointback("## Verdict\n\n**Pass.**\n"),
        )
        result = _run_status_json(run_root)
        if result.returncode != 0:
            failures.append(
                f"verdict-status/valid-pass: run_status exited "
                f"{result.returncode}; {result.stdout!r} {result.stderr!r}"
            )
        else:
            payload = json.loads(result.stdout)
            if (
                payload["verdict"] != "Pass"
                or "Run complete (Pass)" not in payload["next"]
            ):
                failures.append(
                    f"verdict-status/valid-pass: expected verdict Pass and "
                    f"Run complete (Pass); got {payload!r}"
                )
            else:
                print("  ok    verdict-status/valid-pass completes the run")

    # --- G5 conditional preview gate (matrix B) ---
    spec, pb = _zero_findings_pair()

    expect_valid(
        failures, "pass/g5-no-preview-omit-flag", spec, pb, legacy=True
    )
    expect_valid(
        failures,
        "pass/g5-no-preview-empty-dir",
        spec,
        pb,
        "--preview-dir",
        str(PASS / "g5-no-preview"),
        legacy=True,
    )

    for name in (
        "g5-preview-confirmed",
        "g5-multi-round-last-confirmed",
        "g5-aborted-then-confirmed",
        "g5-floor-fail-then-revised",
    ):
        case = PASS / name
        expect_valid(
            failures, f"pass/{name}", spec, pb, *_g5_args(case), legacy=True
        )

    expect_invalid(
        failures,
        "g5-preview-without-confirm",
        spec,
        pb,
        "G5 preview",
        *_g5_args(FAIL / "g5-preview-without-confirm"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g5-confirm-bad-report-ref",
        spec,
        pb,
        "G5 preview",
        *_g5_args(FAIL / "g5-confirm-bad-report-ref"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g5-only-aborted",
        spec,
        pb,
        "G5 preview",
        *_g5_args(FAIL / "g5-only-aborted"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g5-confirm-aborted-true",
        spec,
        pb,
        "aborted",
        *_g5_args(FAIL / "g5-confirm-aborted-true"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g5-confirm-false-only",
        spec,
        pb,
        "G5 preview",
        *_g5_args(FAIL / "g5-confirm-false-only"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g5-confirm-floor-fail",
        spec,
        pb,
        "failed feedback floor",
        *_g5_args(FAIL / "g5-confirm-floor-fail"),
        legacy=True,
    )

    # Durable decision entries are Preview occurrence signals, never G5
    # confirmation authority. Valid entry-only state therefore fails closed;
    # malformed lookalikes do not change no-preview compatibility.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        preview = run_root / "preview"
        prototype_body = b"<html>round-1</html>"
        prototype_hash = hashlib.sha256(prototype_body).hexdigest()
        binding = {
            "round": 1,
            "prototype_html_hash": prototype_hash,
            "report_ref": "decision-report.md",
            "summary": "review",
            "options": ["确认通过", "需要修改"],
        }
        binding["digest"] = hashlib.sha256(
            json.dumps(
                binding, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        entry = {
            "schema_version": 1,
            "decision_id": "decision-1",
            "timestamp": "2026-07-26T00:00:00Z",
            "binding": binding,
            "outcome": {"confirmed": False},
        }
        _write_text(
            preview / "decision-round-1.json",
            json.dumps(entry, ensure_ascii=False),
        )
        expect_invalid(
            failures,
            "g5-decision-entry-without-confirm",
            spec,
            pb,
            "G5 preview",
            "--preview-dir",
            str(preview),
            legacy=True,
        )

        _write_text(preview / "round-1.html", prototype_body.decode("utf-8"))
        _write_text(run_root / "decision-report.md", _SHAPE_VALID_REPORT)
        _write_text(
            preview / "confirm-round-1.json",
            json.dumps(
                _confirm_record(1, prototype_html_hash=prototype_hash),
                ensure_ascii=False,
            ),
        )
        expect_valid(
            failures,
            "g5-decision-entry-with-current-confirm",
            spec,
            pb,
            "--preview-dir",
            str(preview),
            legacy=True,
        )

    with tempfile.TemporaryDirectory() as tmp:
        preview = Path(tmp) / "preview"
        _write_text(preview / "decision-round-1.json", "{}")
        expect_valid(
            failures,
            "g5-malformed-decision-lookalike",
            spec,
            pb,
            "--preview-dir",
            str(preview),
            legacy=True,
        )

    # --- G6 conditional evidence-binding gate (matrix) ---
    g6_spec, _ = _zero_findings_pair()

    # Zero-evidence legacy report: valid only under the explicit --legacy
    # opt-out. A bare CLI invocation (fail-closed default) must reject it —
    # that default is pinned by the bare-invocation regression below.
    expect_valid(
        failures,
        "legacy/g6-no-evidence",
        g6_spec,
        LEGACY / "g6-no-evidence" / "point-back.md",
        legacy=True,
    )
    expect_valid(
        failures,
        "legacy/g6-no-evidence-omit-flag",
        g6_spec,
        LEGACY / "g6-no-evidence" / "point-back.md",
        "--evidence-dir",
        str(LEGACY / "g6-no-evidence" / "evidence"),
        legacy=True,
    )
    for name in (
        "g6-evidence-bound",
        "g6-observed-with-commentary",
        "g6-multi-entry-latest",
        "g6-manual-provider",
    ):
        case = PASS / name
        expect_valid(
            failures, f"pass/{name}", g6_spec, case / "point-back.md",
            *_g6_args(case), legacy=True,
        )

    # G6 stays conditional on an evidence authority: a legacy or selective
    # reading that names no --run-root / --evidence-dir must not turn every
    # cited evidence/ artifact into an unavailable failure.
    bound_case = PASS / "g6-evidence-bound"
    expect_valid(
        failures,
        "g6-evidence-refs-without-authority/legacy",
        g6_spec,
        bound_case / "point-back.md",
        legacy=True,
    )
    with tempfile.TemporaryDirectory() as tmp:
        coverage_pb = Path(tmp) / "point-back.md"
        _write_text(
            coverage_pb,
            (bound_case / "point-back.md").read_text(encoding="utf-8")
            + "\n## Coverage statement\n\n"
              "必审: primary path complete\n未审: none\n",
        )
        expect_valid(
            failures,
            "g6-evidence-refs-without-authority/selective",
            g6_spec,
            coverage_pb,
            "--require-coverage",
        )
    # Complete acceptance keeps the fail-closed reading: with no evidence
    # authority, the required evidence gate names the missing directory.
    expect_invalid(
        failures,
        "g6-evidence-refs-without-authority/default",
        g6_spec,
        bound_case / "point-back.md",
        "--evidence-dir is missing or not a directory",
    )
    # An authority that names a real directory still binds: the manifest and
    # the bytes share the one explicit root, so the conditional gate runs.
    expect_valid(
        failures,
        "g6-evidence-refs-with-evidence-dir-only",
        g6_spec,
        bound_case / "point-back.md",
        "--evidence-dir", str(bound_case / "evidence"),
        legacy=True,
    )
    # A named but inconsistent authority is fail-closed: the capture refuses
    # to bind a manifest under one root to bytes under another, so the
    # snapshot carries no facts and every reference reports unavailable.
    with tempfile.TemporaryDirectory() as tmp:
        mismatched_evidence = Path(tmp) / "evidence"
        mismatched_evidence.mkdir()
        expect_invalid(
            failures,
            "g6-evidence-authority-mismatch",
            g6_spec,
            bound_case / "point-back.md",
            "no captured artifact facts in this snapshot",
            "--evidence-dir", str(mismatched_evidence),
            "--run-root", str(bound_case),
            "--require-evidence",
        )

    expect_invalid(
        failures,
        "g6-dangling-ref",
        g6_spec,
        FAIL / "g6-dangling-ref" / "point-back.md",
        "G6 evidence",
        *_g6_args(FAIL / "g6-dangling-ref"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g6-missing-artifact",
        g6_spec,
        FAIL / "g6-missing-artifact" / "point-back.md",
        "G6 evidence",
        *_g6_args(FAIL / "g6-missing-artifact"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g6-unknown-criterion",
        g6_spec,
        FAIL / "g6-unknown-criterion" / "point-back.md",
        "G6 evidence",
        *_g6_args(FAIL / "g6-unknown-criterion"),
        legacy=True,
    )
    expect_invalid(
        failures,
        "g6-pass-without-valid-binding",
        g6_spec,
        FAIL / "g6-pass-without-valid-binding" / "point-back.md",
        "G6 evidence",
        *_g6_args(FAIL / "g6-pass-without-valid-binding"),
        legacy=True,
    )

    # --- G6 capture-contract snapshot full shape (ADR-0018) ---
    # Bound evidence must embed a full provider-echoed request snapshot:
    # schemaVersion=1, complete viewport, and freeze. Malformed viewport
    # shape or missing freeze fail closed (was lax under the old partial
    # hand-written checks); existing rule IDs/messages stay for the
    # schema-version and missing-viewport rows.
    capture_cases = [
        (
            "g6-capture-missing-schema",
            {
                "viewport": {
                    "width": 1280,
                    "height": 800,
                    "devicePixelRatio": 1.0,
                    "colorScheme": "light",
                }
            },
            "G6.capture_schema",
            "missing schemaVersion=1",
        ),
        (
            "g6-capture-missing-viewport",
            {"schemaVersion": 1},
            "G6.capture_viewport",
            "missing viewport snapshot",
        ),
        (
            "g6-capture-viewport-shape",
            {"schemaVersion": 1, "viewport": {"width": 1280, "height": 800}},
            "G6.capture_viewport_shape",
            "viewport snapshot malformed",
        ),
        (
            "g6-capture-missing-freeze",
            {
                "schemaVersion": 1,
                "viewport": {
                    "width": 1280,
                    "height": 800,
                    "devicePixelRatio": 1.0,
                    "colorScheme": "light",
                },
            },
            "G6.capture_freeze",
            "freeze snapshot missing",
        ),
        (
            "g6-capture-bad-freeze-shape",
            {
                "schemaVersion": 1,
                "viewport": {
                    "width": 1280,
                    "height": 800,
                    "devicePixelRatio": 1.0,
                    "colorScheme": "light",
                },
                "freeze": {"enabled": True},
            },
            "G6.capture_freeze",
            "freeze snapshot malformed",
        ),
    ]
    for name, request, rule_id, message in capture_cases:
        with tempfile.TemporaryDirectory() as tmp:
            run_root = Path(tmp)
            evidence = run_root / "evidence"
            _write_text(evidence / "L6.1.png", "png")
            _write_text(
                evidence / "manifest.jsonl",
                json.dumps(
                    {
                        "criterion": "L6.1",
                        "artifact": "L6.1.png",
                        "ts": "2026-07-21T00:00:00+08:00",
                        "request": request,
                        "capture": {
                            "type": "screenshot",
                            "schemaVersion": 1,
                            "request": request,
                        },
                    }
                )
                + "\n",
            )
            g6_pb = run_root / "point-back.md"
            _write_text(g6_pb, _g6_probe_pointback("evidence/L6.1.png"))
            args = ["--evidence-dir", str(evidence), "--run-root", str(run_root)]
            result = run_legacy(g6_spec, g6_pb, *args)
            json_result = run_legacy(g6_spec, g6_pb, "--format", "json", *args)
            ok = (
                result.returncode == 1
                and message in result.stdout
                and json_result.returncode == 1
                and json.loads(json_result.stdout)[0].get("rule_id") == rule_id
            )
            if not ok:
                failures.append(
                    f"{name}: expected exit 1 with {rule_id} ({message!r}); "
                    f"text={result.stdout!r} json={json_result.stdout!r}"
                )
            else:
                print(f"  ok    {name} fails closed with {rule_id}")

    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        evidence = run_root / "evidence"
        manifest_spec, manifest_pb = _zero_findings_pair()
        _write_text(
            evidence / "manifest.jsonl",
            "not-json\n[]\n",
        )
        text_result = run_legacy(
            manifest_spec,
            manifest_pb,
            "--evidence-dir",
            str(evidence),
            "--run-root",
            str(run_root),
        )
        json_result = run_legacy(
            manifest_spec,
            manifest_pb,
            "--format",
            "json",
            "--evidence-dir",
            str(evidence),
            "--run-root",
            str(run_root),
        )
        payload = json.loads(json_result.stdout) if json_result.returncode == 1 else []
        manifest_findings = [
            item
            for item in payload
            if str(item.get("rule_id", "")).startswith("G6.manifest_")
        ]
        expected_rules = ["G6.manifest_json", "G6.manifest_entry"]
        if (
            text_result.returncode != 1
            or json_result.returncode != 1
            or [item.get("rule_id") for item in manifest_findings] != expected_rules
            or any(
                item.get("message") not in text_result.stdout
                for item in manifest_findings
            )
        ):
            failures.append(
                "g6-manifest-structured-errors: expected shared text/JSON "
                f"findings {expected_rules}; text={text_result.stdout!r} "
                f"json={json_result.stdout!r}"
            )
        else:
            print("  ok    malformed manifest lines share G6 text+JSON findings")

    # --- G5 latest numeric round + prototype hash (issues 02 / 03) ---
    # round-1 confirmed, round-2 prototype exists with NO confirm: the
    # round-1 confirm is stale and must not satisfy the gate.
    spec, pb = _zero_findings_pair()
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        preview = run_root / "preview"
        _write_text(preview / "round-1.html", "<html>round-1</html>")
        _write_text(preview / "round-2.html", "<html>round-2</html>")
        h1 = hashlib.sha256(b"<html>round-1</html>").hexdigest()
        _write_text(
            preview / "confirm-round-1.json",
            json.dumps(
                _confirm_record(1, prototype_html_hash=h1), ensure_ascii=False, indent=2
            ),
        )
        _write_text(run_root / "decision-report.md", _SHAPE_VALID_REPORT)
        expect_invalid(
            failures,
            "g5-stale-old-round-confirmed",
            spec,
            pb,
            "stale",
            "--preview-dir",
            str(preview),
            "--decision-report",
            str(run_root / "decision-report.md"),
            legacy=True,
        )

    # A durable round-2 entry also makes round 2 current. It cannot let the
    # prior round-1 confirmation satisfy G5 when its projection is incomplete.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        preview = run_root / "preview"
        body = b"<html>round-1</html>"
        _write_text(preview / "round-1.html", body.decode("utf-8"))
        _write_text(
            preview / "confirm-round-1.json",
            json.dumps(
                _confirm_record(
                    1, prototype_html_hash=hashlib.sha256(body).hexdigest()
                ),
                ensure_ascii=False,
            ),
        )
        binding = {
            "round": 2,
            "prototype_html_hash": "c" * 64,
            "report_ref": "decision-report.md",
            "summary": "round two",
            "options": ["确认通过", "需要修改"],
        }
        binding["digest"] = hashlib.sha256(
            json.dumps(
                binding, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        _write_text(
            preview / "decision-round-2.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "decision_id": "decision-2",
                    "timestamp": "2026-07-26T00:00:01Z",
                    "binding": binding,
                    "outcome": {"confirmed": False},
                },
                ensure_ascii=False,
            ),
        )
        _write_text(run_root / "decision-report.md", _SHAPE_VALID_REPORT)
        expect_invalid(
            failures,
            "g5-decision-entry-makes-latest-round-current",
            spec,
            pb,
            "latest round 2",
            "--preview-dir",
            str(preview),
            "--decision-report",
            str(run_root / "decision-report.md"),
            legacy=True,
        )

    # prototype on disk no longer hashes to the recorded prototype_html_hash
    # (prototype altered after confirm) -> G5 fail.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        preview = run_root / "preview"
        _write_text(preview / "round-1.html", "<html>round-1</html>")
        _write_text(
            preview / "confirm-round-1.json",
            json.dumps(
                _confirm_record(1, prototype_html_hash="0" * 64),
                ensure_ascii=False,
                indent=2,
            ),
        )
        _write_text(run_root / "decision-report.md", _SHAPE_VALID_REPORT)
        expect_invalid(
            failures,
            "g5-prototype-hash-mismatch",
            spec,
            pb,
            "prototype_html_hash",
            "--preview-dir",
            str(preview),
            "--decision-report",
            str(run_root / "decision-report.md"),
            legacy=True,
        )

    # A current, confirmed, hash-matching record still passes (hash happy path
    # guards against the gate becoming a blanket reject).
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        preview = run_root / "preview"
        _write_text(preview / "round-1.html", "<html>round-1</html>")
        h1 = hashlib.sha256(b"<html>round-1</html>").hexdigest()
        _write_text(
            preview / "confirm-round-1.json",
            json.dumps(
                _confirm_record(1, prototype_html_hash=h1), ensure_ascii=False, indent=2
            ),
        )
        _write_text(run_root / "decision-report.md", _SHAPE_VALID_REPORT)
        expect_valid(
            failures,
            "g5-prototype-hash-match",
            spec,
            pb,
            "--preview-dir",
            str(preview),
            "--decision-report",
            str(run_root / "decision-report.md"),
            legacy=True,
        )

    # CRLF working-tree bytes must match an LF-normalized confirm hash
    # (Windows core.autocrlf vs Linux CI checkout of the same blob).
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        preview = run_root / "preview"
        body = b"<html>round-1</html>\n"
        (preview).mkdir(parents=True, exist_ok=True)
        (preview / "round-1.html").write_bytes(body.replace(b"\n", b"\r\n"))
        h_lf = hashlib.sha256(body).hexdigest()
        _write_text(
            preview / "confirm-round-1.json",
            json.dumps(
                _confirm_record(1, prototype_html_hash=h_lf),
                ensure_ascii=False,
                indent=2,
            ),
        )
        _write_text(run_root / "decision-report.md", _SHAPE_VALID_REPORT)
        expect_valid(
            failures,
            "g5-prototype-hash-crlf-normalized",
            spec,
            pb,
            "--preview-dir",
            str(preview),
            "--decision-report",
            str(run_root / "decision-report.md"),
            legacy=True,
        )

    # --- G6 observed containment (issue 04): observed must not escape
    # the evidence/ subtree via ".." ---
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        evidence = run_root / "evidence"
        _write_text(evidence / ".keep", "")  # evidence/ must be a directory
        _write_text(
            run_root / "spec.md",
            "# real spec at run root (escape target, must NOT be reached)",
        )
        g6_spec, _ = _zero_findings_pair()
        g6_pb = run_root / "point-back.md"
        _write_text(g6_pb, _G6_ESCAPE_POINTBACK)
        expect_invalid(
            failures,
            "g6-observed-escape-dotdot",
            g6_spec,
            g6_pb,
            "escapes evidence/",
            "--evidence-dir",
            str(evidence),
            "--run-root",
            str(run_root),
            legacy=True,
        )

    # --- M6: realpath defence against symlink escape. Mirror evidence/
    # server.py _resolve_artifact_path on the read side: Path.resolve and
    # os.path.realpath can disagree on symlink chains across platforms, so a
    # symlink under evidence/ that resolves outside must be caught here too.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        evidence = run_root / "evidence"
        evidence.mkdir()
        secret = run_root / "secret.txt"
        secret.write_text("secret at run root", encoding="utf-8")
        link = evidence / "link.txt"
        try:
            os.symlink(secret, link)
        except (OSError, NotImplementedError):
            # Windows without developer mode refuses symlinks; skip rather
            # than false-fail. The escape is still exercised on Linux/CI.
            print("  skip  g6-symlink-escape (symlinks unavailable on this OS)")
        else:
            if not _symlink_traversable(link):
                # Creation succeeded but the OS refuses to follow the link
                # (untrusted mount point on this sandbox); the realpath
                # defence cannot be exercised, so skip. Already cleaned up.
                print("  skip  g6-symlink-escape (symlink traversal unavailable)")
                return
            _write_text(
                evidence / "manifest.jsonl",
                json.dumps(
                    {
                        "criterion": "L6.1",
                        "artifact": "link.txt",
                        "ts": "2026-07-21T00:00:00+08:00",
                    }
                )
                + "\n",
            )
            g6_spec, _ = _zero_findings_pair()
            g6_pb = run_root / "point-back.md"
            _write_text(g6_pb, _g6_probe_pointback("evidence/link.txt"))
            expect_invalid(
                failures,
                "g6-symlink-escape-via-realpath",
                g6_spec,
                g6_pb,
                "escapes evidence/",
                "--evidence-dir",
                str(evidence),
                "--run-root",
                str(run_root),
                legacy=True,
            )

    # --- LOW-3: observed prefix check is case-insensitive. An uppercase
    # EVIDENCE/ row must still bind to G6 (write boundary is casefold on
    # Windows; the read side was case-sensitive, an asymmetry that let
    # EVIDENCE/<x> skip the gate). Without the fix this row is silently
    # skipped and a missing artifact goes unflagged.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        evidence = run_root / "evidence"
        evidence.mkdir()
        _write_text(
            evidence / "manifest.jsonl",
            json.dumps(
                {
                    "criterion": "L6.1",
                    "artifact": "missing.png",
                    "ts": "2026-07-21T00:00:00+08:00",
                }
            )
            + "\n",
        )
        g6_spec, _ = _zero_findings_pair()
        g6_pb = run_root / "point-back.md"
        _write_text(g6_pb, _g6_probe_pointback("EVIDENCE/missing.png"))
        expect_invalid(
            failures,
            "g6-uppercase-observed-prefix-binds",
            g6_spec,
            g6_pb,
            "artifact missing",
            "--evidence-dir",
            str(evidence),
            "--run-root",
            str(run_root),
            legacy=True,
        )

    # --- LOW-2: _prototype_target must keep prototype resolution inside
    # preview/. A prototype_path that resolves outside preview/ (e.g.
    # ../secret.txt) is treated as a missing prototype; the validator must
    # never hash files outside preview/ even when their hash matches the
    # recorded one. log.md triggers preview_occurred without any round-*.html
    # so the round-fallback candidate does not exist.
    spec, pb = _zero_findings_pair()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        run_root = base / "run"
        preview = run_root / "preview"
        preview.mkdir(parents=True)
        secret = base / "secret.txt"  # at run_root.parent, outside preview/
        secret.write_text("<html>secret</html>", encoding="utf-8")
        secret_hash = hashlib.sha256(b"<html>secret</html>").hexdigest()
        _write_text(preview / "log.md", "# preview log\n")
        _write_text(
            preview / "confirm-round-1.json",
            json.dumps(
                {
                    "report_ref": "decision-report.md",
                    "confirmed": True,
                    "floor_pass": True,
                    "selected_options": ["确认通过"],
                    "feedback": "确认通过",
                    "timestamp": "2026-07-21T12:00:00+08:00",
                    "prototype_path": "../secret.txt",
                    "prototype_html_hash": secret_hash,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        _write_text(run_root / "decision-report.md", _SHAPE_VALID_REPORT)
        expect_invalid(
            failures,
            "g5-prototype-path-escapes-preview",
            spec,
            pb,
            "prototype html is missing",
            "--preview-dir",
            str(preview),
            "--decision-report",
            str(run_root / "decision-report.md"),
            legacy=True,
        )

    # --- ADR-0008 adapter floor self-check (bundled runtime) ---
    preview_server = PACKAGE / "mcp" / "preview" / "server.py"
    if preview_server.is_file():
        sc = subprocess.run(
            [sys.executable, str(preview_server), "--self-check"],
            capture_output=True,
            text=True,
        )
        if sc.returncode != 0 or "FLOOR SELF-CHECK PASSED" not in sc.stdout:
            failures.append(
                f"adapter floor self-check: exit {sc.returncode}; "
                f"stdout={sc.stdout!r} stderr={sc.stderr!r}"
            )
        else:
            print("  ok    adapter floor self-check passed")
    else:
        failures.append("adapter floor self-check: bundled server.py not found")

    # --- Fail-closed CLI default (research note I1) ---
    # A normal invocation with no strictness flag must behave as --strict,
    # so a zero-evidence run fails closed; --legacy is the explicit full
    # opt-out (a lone --require-* deliberately keeps only its own check).
    default_spec, default_pb = _zero_findings_pair()
    zero_evidence_pb = LEGACY / "g6-no-evidence" / "point-back.md"
    default_zero = run(default_spec, zero_evidence_pb, "--format", "json")
    strict_zero = run(
        default_spec, zero_evidence_pb, "--strict", "--format", "json"
    )
    default_rules = _json_rule_ids(default_zero)
    strict_rules = _json_rule_ids(strict_zero)
    required_zero_rules = {
        "G5.require_preview",
        "G6.require_evidence_dir",
        "G11.missing_coverage_block",
    }
    if default_zero.returncode != 1 or strict_zero.returncode != 1:
        failures.append(
            "default/zero-evidence: expected exit 1 from both the fail-closed "
            f"default and --strict; bare={default_zero.returncode} "
            f"strict={strict_zero.returncode}"
        )
    elif default_rules is None or strict_rules is None:
        failures.append(
            "default/zero-evidence: expected parseable JSON findings; "
            f"bare={default_zero.stdout!r} strict={strict_zero.stdout!r}"
        )
    elif not required_zero_rules <= default_rules:
        failures.append(
            "default/zero-evidence: default must require preview, evidence, "
            f"and coverage; missing {sorted(required_zero_rules - default_rules)}"
        )
    elif default_rules != strict_rules:
        failures.append(
            "default/zero-evidence: bare default error rule IDs must equal "
            f"--strict; bare={sorted(default_rules)} "
            f"strict={sorted(strict_rules)}"
        )
    else:
        print("  ok    default zero-evidence run matches --strict rule IDs")

    legacy_zero = run_legacy(default_spec, zero_evidence_pb)
    if legacy_zero.returncode != 0 or "RUN OK" not in legacy_zero.stdout:
        failures.append(
            "legacy/zero-evidence: expected exit 0 RUN OK under the explicit "
            f"--legacy opt-out, got {legacy_zero.returncode}; "
            f"stdout={legacy_zero.stdout!r}"
        )
    else:
        print("  ok    explicit --legacy accepts the zero-evidence run")

    # The default is not a blanket reject: a run that satisfies all three
    # obligations passes bare, exactly as it passed under --strict.
    with tempfile.TemporaryDirectory() as tmp:
        full_run, full_run_project = _executable_example(
            PACKAGE / "examples" / "export-upgrade", Path(tmp))
        full_args = (
            "--preview-dir", str(full_run / "preview"),
            "--decision-report", str(full_run / "decision-report.md"),
            "--evidence-dir", str(full_run / "evidence"),
            "--run-root", str(full_run),
            "--contract-project", str(full_run_project),
            "--contract-run", str(full_run),
            "--shaping-dir", str(full_run / "shaping"),
        )
        full_default = run(full_run / "spec.md", full_run / "point-back.md",
                           *full_args)
        full_strict = run(full_run / "spec.md", full_run / "point-back.md",
                          "--strict", *full_args)
        if (
            full_default.returncode != 0
            or "RUN OK" not in full_default.stdout
            or full_default.returncode != full_strict.returncode
        ):
            failures.append(
                "default/full-run: a fully obligated run must pass bare and "
                f"match --strict; bare={full_default.returncode} "
                f"strict={full_strict.returncode} stdout={full_default.stdout!r}"
            )
        else:
            print("  ok    bare default passes a fully obligated run")

    # --legacy cannot silently downgrade an explicit strict request.
    for conflicting in (
        "--strict",
        "--require-preview",
        "--require-evidence",
        "--require-coverage",
    ):
        clash = run_legacy(default_spec, zero_evidence_pb, conflicting)
        if clash.returncode != 2 or "--legacy cannot be combined" not in (
            clash.stdout + clash.stderr
        ):
            failures.append(
                f"legacy/{conflicting}: expected usage exit 2, got "
                f"{clash.returncode}; stdout={clash.stdout!r} "
                f"stderr={clash.stderr!r}"
            )
        else:
            print(f"  ok    --legacy rejects a conflicting {conflicting}")

    # --- Per-gate strict flags (each engages only its own check) ---
    strict_spec, strict_pb = _zero_findings_pair()
    strict_no_preview = run(strict_spec, strict_pb, "--require-preview")
    if (
        strict_no_preview.returncode != 1
        or "require-preview" not in strict_no_preview.stdout
    ):
        failures.append(
            "strict require-preview: expected exit 1 with diagnostic; "
            f"got {strict_no_preview.returncode} {strict_no_preview.stdout!r}"
        )
    else:
        print("  ok    strict --require-preview fails without preview")
    strict_no_evidence = run(strict_spec, strict_pb, "--require-evidence")
    if (
        strict_no_evidence.returncode != 1
        or "require-evidence" not in strict_no_evidence.stdout
    ):
        failures.append(
            "strict require-evidence: expected exit 1 with diagnostic; "
            f"got {strict_no_evidence.returncode} {strict_no_evidence.stdout!r}"
        )
    else:
        print("  ok    strict --require-evidence fails without evidence")
    g6_case = PASS / "g6-evidence-bound"
    g5_case = PASS / "g5-preview-confirmed"
    req_ev = run(
        g6_spec,
        g6_case / "point-back.md",
        "--require-evidence",
        *_g6_args(g6_case),
    )
    if req_ev.returncode != 0:
        failures.append(
            f"strict require-evidence on bound fixture failed: {req_ev.stdout!r}"
        )
    else:
        print("  ok    strict --require-evidence passes with bound evidence")
    req_prev = run(
        strict_spec,
        strict_pb,
        "--require-preview",
        *_g5_args(g5_case),
    )
    if req_prev.returncode != 0:
        failures.append(
            f"strict require-preview on confirmed fixture failed: {req_prev.stdout!r}"
        )
    else:
        print("  ok    strict --require-preview passes with confirmed preview")

    # --- Skeleton anti-forgery (ADR-0033 D12, issue #67) ---
    # The unaudited skeleton (audited: false) is rejected by the fail-closed
    # default and by --strict / --require-evidence / --require-coverage with
    # the AUDIT.* finding — no new gate number. (--require-preview alone does
    # not inspect that marker, but this fixture has no preview either, so it
    # still fails G5.) It passes structurally under the explicit --legacy
    # opt-out. One fixture pair serves every mode: the pass fixture
    # is byte-identical to the single module's generator output (lockstep
    # check below pins that), and the same pair feeds the rejections —
    # identical bytes, different verdicts.
    if str(PACKAGE) not in sys.path:
        sys.path.insert(0, str(PACKAGE))
    from design_playbook.scripts.audit_preferences import (  # noqa: E402
        skeleton_pointback,
    )

    skeleton_spec = PASS / "skeleton.spec.md"
    skeleton_pb = PASS / "skeleton.point-back.md"
    generated = skeleton_pointback(skeleton_spec.read_text(encoding="utf-8"))
    if generated != skeleton_pb.read_text(encoding="utf-8"):
        failures.append(
            "skeleton pass fixture drifted from skeleton_pointback output"
        )
    else:
        print("  ok    skeleton fixture is byte-identical to the generator")

    audit_diagnostic = "AUDIT: point-back carries 'audited: false'"
    expect_invalid(
        failures,
        "skeleton/strict",
        skeleton_spec,
        skeleton_pb,
        audit_diagnostic,
        "--strict",
    )
    expect_invalid(
        failures,
        "skeleton/require-coverage",
        skeleton_spec,
        skeleton_pb,
        audit_diagnostic,
        "--require-coverage",
    )
    expect_invalid(
        failures,
        "skeleton/require-evidence",
        skeleton_spec,
        skeleton_pb,
        audit_diagnostic,
        "--require-evidence",
    )
    expect_valid(
        failures,
        "pass/skeleton-explicit",
        PASS / "skeleton.spec.md",
        PASS / "skeleton.point-back.md",
        legacy=True,
    )

    # --- Structured diagnostics (vNext ticket 02) ---
    # JSON/text projections share one finding model: rule_id, severity, owner,
    # expected, actual, repair. Text keeps historical message substrings.
    required_json_fields = (
        "rule_id",
        "severity",
        "owner",
        "expected",
        "actual",
        "repair",
        "message",
    )
    structured_cases = [
        (
            "G1",
            FAIL / "g1-missing-when.spec.md",
            FAIL / "g1-spec-no-criteria.point-back.md",
            (),
            "G1.",
        ),
        (
            "G2",
            PASS / "zero-findings.spec.md",
            FAIL / "g2-missing-evidence.point-back.md",
            (),
            "G2.",
        ),
        (
            "G3",
            PASS / "zero-findings.spec.md",
            FAIL / "g3-missing-verdict.point-back.md",
            (),
            "G3.",
        ),
        (
            "G4",
            FAIL / "g4-underloop.spec.md",
            FAIL / "g4-underloop.point-back.md",
            (),
            "G4.",
        ),
        (
            "G5",
            PASS / "zero-findings.spec.md",
            PASS / "zero-findings.point-back.md",
            tuple(_g5_args(FAIL / "g5-preview-without-confirm")),
            "G5.",
        ),
        (
            "G6",
            PASS / "zero-findings.spec.md",
            FAIL / "g6-missing-artifact" / "point-back.md",
            tuple(_g6_args(FAIL / "g6-missing-artifact")),
            "G6.",
        ),
    ]
    for gate, spec, pointback, extra, prefix in structured_cases:
        text_result = run_legacy(spec, pointback, *extra)
        json_result = run_legacy(spec, pointback, "--format", "json", *extra)
        if text_result.returncode != 1:
            failures.append(
                f"structured/{gate}/text: expected exit 1, got "
                f"{text_result.returncode}; stdout={text_result.stdout!r}"
            )
            continue
        if json_result.returncode != 1:
            failures.append(
                f"structured/{gate}/json: expected exit 1, got "
                f"{json_result.returncode}; stdout={json_result.stdout!r}"
            )
            continue
        try:
            payload = json.loads(json_result.stdout)
        except json.JSONDecodeError as exc:
            failures.append(f"structured/{gate}/json: invalid JSON: {exc}")
            continue
        if not isinstance(payload, list) or not payload:
            failures.append(
                f"structured/{gate}/json: expected non-empty list, got {payload!r}"
            )
            continue
        first = payload[0]
        missing = [key for key in required_json_fields if key not in first]
        if missing:
            failures.append(
                f"structured/{gate}/json: missing fields {missing} in {first!r}"
            )
            continue
        if not str(first.get("rule_id", "")).startswith(prefix):
            failures.append(
                f"structured/{gate}/json: rule_id {first.get('rule_id')!r} "
                f"does not start with {prefix!r}"
            )
            continue
        if first.get("severity") != "error":
            failures.append(
                f"structured/{gate}/json: severity must be error for "
                f"artifact failures, got {first.get('severity')!r}"
            )
            continue
        if first.get("message") not in text_result.stdout:
            failures.append(
                f"structured/{gate}: text projection missing JSON message "
                f"{first.get('message')!r}"
            )
            continue
        print(f"  ok    structured/{gate} text+json share rule {first['rule_id']}")

    unknown_fmt = run(
        PASS / "zero-findings.spec.md",
        PASS / "zero-findings.point-back.md",
        "--format",
        "sarif",
    )
    if unknown_fmt.returncode != 2 or "unknown --format" not in unknown_fmt.stdout:
        failures.append(
            "structured/unknown-format: expected exit 2 with usage diagnostic; "
            f"got {unknown_fmt.returncode} {unknown_fmt.stdout!r}"
        )
    else:
        print("  ok    structured/unknown-format exits 2")

    # Warnings must not flip a structurally valid run to exit 1.
    with tempfile.TemporaryDirectory() as tmp:
        run_root = Path(tmp)
        evidence = run_root / "evidence"
        artifact = evidence / "L6.1.png"
        _write_text(artifact, "png")
        shared_ts = "2026-07-21T00:00:00+08:00"
        capture_request = {
            "schemaVersion": 1,
            "viewport": {
                "width": 1280,
                "height": 800,
                "devicePixelRatio": 1.0,
                "colorScheme": "light",
            },
            "freeze": {
                "enabled": True,
                "waitFonts": True,
                "networkIdle": False,
            },
        }
        _write_text(
            evidence / "manifest.jsonl",
            "\n".join(
                json.dumps(
                    {
                        "criterion": "L6.1",
                        "artifact": "L6.1.png",
                        "ts": shared_ts,
                        "request": capture_request,
                        "capture": {
                            "type": "screenshot",
                            "schemaVersion": 1,
                            "request": capture_request,
                        },
                    }
                )
                for _ in range(2)
            )
            + "\n",
        )
        pb = run_root / "point-back.md"
        _write_text(pb, _g6_probe_pointback("evidence/L6.1.png"))
        warn_text = run_legacy(
            PASS / "zero-findings.spec.md",
            pb,
            "--evidence-dir",
            str(evidence),
            "--run-root",
            str(run_root),
        )
        warn_json = run_legacy(
            PASS / "zero-findings.spec.md",
            pb,
            "--format",
            "json",
            "--evidence-dir",
            str(evidence),
            "--run-root",
            str(run_root),
        )
        if warn_text.returncode != 0 or "WARN" not in warn_text.stdout:
            failures.append(
                "structured/warning-text: expected exit 0 with WARN; "
                f"got {warn_text.returncode} {warn_text.stdout!r}"
            )
        elif warn_json.returncode != 0:
            failures.append(
                f"structured/warning-json: expected exit 0, got "
                f"{warn_json.returncode} {warn_json.stdout!r}"
            )
        else:
            try:
                warn_payload = json.loads(warn_json.stdout)
            except json.JSONDecodeError as exc:
                failures.append(f"structured/warning-json: invalid JSON: {exc}")
            else:
                severities = {
                    item.get("severity")
                    for item in warn_payload
                    if isinstance(item, dict)
                }
                if "warning" not in severities or "error" in severities:
                    failures.append(
                        "structured/warning-json: expected warning-only "
                        f"findings, got {warn_payload!r}"
                    )
                else:
                    print("  ok    structured/warning stays exit 0")

    # --- vNext S1: P2 fixture run full chain (issue #34, criterion 2) ---
    # Static P2 walkthrough ("data export entry"): shaping session + registry
    # audit + six-block report with one Recirculate round. Runs the whole
    # seam — G1 deepened / G2-G4 / G6 / G7 / G9 / G11 — to a Pass verdict.
    # 当前注册表只回放临时副本，不改写存档 run。
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        p2_base = PACKAGE / "examples" / "export-entry"
        p2_run = copy_current_run(p2_base / "run", root / "run")
        p2_project = root / "project"
        shutil.copytree(p2_base / "project", p2_project)
        expect_valid(
            failures,
            "vnext/p2-export-entry-full-chain",
            p2_run / "spec.md",
            p2_run / "point-back.md",
            "--evidence-dir",
            str(p2_run / "evidence"),
            "--run-root",
            str(p2_run),
            "--contract-project",
            str(p2_project),
            "--contract-run",
            str(p2_run),
            "--shaping-dir",
            str(p2_run / "shaping"),
            legacy=True,
        )
        expect_valid(
            failures,
            "vnext/p2-export-entry-strict-coverage",
            p2_run / "spec.md",
            p2_run / "point-back.md",
            "--evidence-dir",
            str(p2_run / "evidence"),
            "--run-root",
            str(p2_run),
            "--contract-project",
            str(p2_project),
            "--contract-run",
            str(p2_run),
            "--shaping-dir",
            str(p2_run / "shaping"),
            "--require-evidence",
            "--require-coverage",
        )

        # G9 反例：成形日志事件不在闭集内。
        bad_shaping = root / "bad-shaping"
        _write_text(bad_shaping / "shaping-log.jsonl", '{"event": "exploded"}\n')
        expect_invalid(
            failures,
            "vnext/g9-invalid-event",
            p2_run / "spec.md",
            p2_run / "point-back.md",
            "G9 shaping",
            "--shaping-dir",
            str(bad_shaping),
            legacy=True,
        )

        # G11 反例：报告缺少覆盖声明。
        broken_pb = (
            (p2_run / "point-back.md")
            .read_text(encoding="utf-8")
            .replace("## Coverage statement", "## Coverage draft", 1)
        )
        pb = root / "point-back.md"
        _write_text(pb, broken_pb)
        expect_invalid(
            failures,
            "vnext/g11-missing-coverage",
            p2_run / "spec.md",
            pb,
            "G11 coverage",
            legacy=True,
        )

    i2_example = PACKAGE / "examples" / "export-upgrade"
    i2_complete_modes = (("default", ()), ("strict", ("--strict",)))
    i2_structural_modes = (
        ("legacy", ("--legacy",)),
        ("selective", ("--require-evidence", "--require-coverage")),
    )
    with tempfile.TemporaryDirectory() as tmp:
        i2_root = Path(tmp)

        def _example_copy(name: str) -> tuple[Path, Path]:
            return _executable_example(i2_example, i2_root / name)

        def _case_args(
            run_dir: Path,
            project_dir: Path,
            flags: tuple[str, ...],
            *,
            rooted: bool = True,
        ) -> list[str]:
            args = [
                "--preview-dir", str(run_dir / "preview"),
                "--decision-report", str(run_dir / "decision-report.md"),
                "--evidence-dir", str(run_dir / "evidence"),
                "--contract-project", str(project_dir),
                "--contract-run", str(run_dir),
                "--shaping-dir", str(run_dir / "shaping"),
            ]
            if rooted:
                args.extend(("--run-root", str(run_dir)))
            return args + list(flags)

        def _profile_probe(spec: Path, pb: Path, *extra: str) -> tuple[int, set[str]]:
            result = run(spec, pb, "--format", "json", *extra)
            return result.returncode, _json_rule_ids(result) or set()

        valid_run, valid_project = _example_copy("valid")
        for mode, flags in (*i2_complete_modes, *i2_structural_modes):
            code, rules = _profile_probe(
                valid_run / "spec.md", valid_run / "point-back.md",
                *_case_args(valid_run, valid_project, flags),
            )
            if code != 0 or rules:
                failures.append(
                    f"i2/valid/{mode}: the complete sample must stay green; "
                    f"got exit {code} rules={sorted(rules)}"
                )
            else:
                print(f"  ok    i2/valid/{mode} passes with its run-profile")

        def _profile_required(name: str, plan_text: str | None) -> None:
            run_dir, project = _example_copy(name)
            plan = run_dir / "plan.md"
            if plan_text is None:
                plan.unlink()
            else:
                plan.write_text(plan_text, encoding="utf-8")
            for mode, flags in i2_complete_modes:
                code, rules = _profile_probe(
                    run_dir / "spec.md", run_dir / "point-back.md",
                    *_case_args(run_dir, project, flags),
                )
                if code != 1 or "G12.run_profile" not in rules:
                    failures.append(
                        f"i2/{name}/{mode}: complete acceptance must reject a "
                        "run without a valid run-profile (exit 1, "
                        f"G12.run_profile); got exit {code} rules={sorted(rules)}"
                    )
                else:
                    print(f"  ok    i2/{name}/{mode} requires the run-profile")
            for mode, flags in i2_structural_modes:
                code, rules = _profile_probe(
                    run_dir / "spec.md", run_dir / "point-back.md",
                    *_case_args(run_dir, project, flags),
                )
                if code != 0 or rules:
                    failures.append(
                        f"i2/{name}/{mode}: the structural reading must not "
                        f"require a profile; got exit {code} rules={sorted(rules)}"
                    )
                else:
                    print(f"  ok    i2/{name}/{mode} keeps the structural reading")

        _profile_required("missing-plan", None)
        _profile_required("empty-plan", "")
        _profile_required("no-profile-block", "# plan\n\nno profile marker here\n")

        adjacent_run, adjacent_project = _example_copy("adjacent")
        for mode, flags in (*i2_complete_modes, *i2_structural_modes):
            code, rules = _profile_probe(
                adjacent_run / "spec.md", adjacent_run / "point-back.md",
                *_case_args(adjacent_run, adjacent_project, flags, rooted=False),
            )
            if code != 0 or rules:
                failures.append(
                    f"i2/adjacent/{mode}: a valid plan next to the point-back "
                    f"must be read without --run-root; got exit {code} "
                    f"rules={sorted(rules)}"
                )
            else:
                print(f"  ok    i2/adjacent/{mode} reads the neighbouring plan")

        broken_run, broken_project = _example_copy("adjacent-broken")
        broken_plan = (broken_run / "plan.md").read_text(encoding="utf-8")
        (broken_run / "plan.md").write_text(
            broken_plan.replace("run-profile: v1", "run-profile: v99", 1),
            encoding="utf-8",
        )
        for mode, flags in (*i2_complete_modes, *i2_structural_modes):
            code, rules = _profile_probe(
                broken_run / "spec.md", broken_run / "point-back.md",
                *_case_args(broken_run, broken_project, flags, rooted=False),
            )
            if code != 1 or "G12.run_profile" not in rules:
                failures.append(
                    f"i2/adjacent-broken/{mode}: an unsupported profile next to "
                    "the point-back must be rejected in every mode; got "
                    f"exit {code} rules={sorted(rules)}"
                )
            else:
                print(f"  ok    i2/adjacent-broken/{mode} rejects the bad profile")

        matrix_run, matrix_project = _example_copy("p3-matrix")
        matrix_pb = matrix_run / "point-back.md"
        matrix_text = matrix_pb.read_text(encoding="utf-8")
        matrix_pb.write_text(
            matrix_text[:matrix_text.index("采样矩阵:")]
            + matrix_text[matrix_text.index("未审:", matrix_text.index("采样矩阵:")):],
            encoding="utf-8",
        )
        for mode, flags in (("default", ()), ("legacy", ("--legacy",))):
            code, rules = _profile_probe(
                matrix_run / "spec.md", matrix_pb,
                *_case_args(matrix_run, matrix_project, flags, rooted=False),
            )
            if code != 1 or "G11.matrix_required" not in rules:
                failures.append(
                    f"i2/p3-matrix/{mode}: the neighbouring P3 profile must "
                    "engage the existing matrix obligation; got "
                    f"exit {code} rules={sorted(rules)}"
                )
            else:
                print(f"  ok    i2/p3-matrix/{mode} engages the P3 obligation")

        g8_run, g8_project = _example_copy("g8-needs-root")
        g8_craft = (g8_run / "craft-guard.md").read_text(encoding="utf-8")
        (g8_run / "craft-guard.md").write_text(
            "\n".join(line for line in g8_craft.splitlines()
                      if not line.startswith("| PERF-01@2 ")) + "\n",
            encoding="utf-8",
        )
        rooted_code, rooted_rules = _profile_probe(
            g8_run / "spec.md", g8_run / "point-back.md",
            *_case_args(g8_run, g8_project, ()),
        )
        unrooted_code, unrooted_rules = _profile_probe(
            g8_run / "spec.md", g8_run / "point-back.md",
            *_case_args(g8_run, g8_project, (), rooted=False),
        )
        if rooted_code != 1 or "G8.run_missing_row" not in rooted_rules:
            failures.append(
                "i2/g8-needs-root/rooted: an invalid craft-guard under "
                f"--run-root must fail G8; got exit {rooted_code} "
                f"rules={sorted(rooted_rules)}"
            )
        elif unrooted_code != 0 or unrooted_rules:
            failures.append(
                "i2/g8-needs-root/unrooted: without --run-root the run must "
                f"not probe craft-guard; got exit {unrooted_code} "
                f"rules={sorted(unrooted_rules)}"
            )
        else:
            print("  ok    i2/g8-needs-root keeps the G8 boundary at --run-root")

        fallback_run, fallback_project = _example_copy("no-fallback")
        fallback_plan = (fallback_run / "plan.md").read_text(encoding="utf-8")
        (fallback_run / "plan.md").unlink()
        (fallback_run.parent / "plan.md").write_text(
            fallback_plan, encoding="utf-8")
        sibling = i2_root / "sibling"
        sibling.mkdir()
        (sibling / "plan.md").write_text(fallback_plan, encoding="utf-8")
        code, rules = _profile_probe(
            fallback_run / "spec.md", fallback_run / "point-back.md",
            *_case_args(fallback_run, fallback_project, ("--strict",)),
        )
        if code != 1 or "G12.run_profile" not in rules:
            failures.append(
                "i2/no-fallback/strict: a run without its own plan.md must not "
                f"borrow a neighbouring plan; got exit {code} "
                f"rules={sorted(rules)}"
            )
        else:
            print("  ok    i2/no-fallback/strict rejects the borrowed plan")

        wins_run, wins_project = _example_copy("root-plan-wins")
        wins_pb = wins_run / "point-back.md"
        wins_text = wins_pb.read_text(encoding="utf-8")
        wins_pb.write_text(
            wins_text[:wins_text.index("采样矩阵:")]
            + wins_text[wins_text.index("未审:", wins_text.index("采样矩阵:")):],
            encoding="utf-8",
        )
        # The neighbouring plan declares a different valid tier, so the rule
        # set names which of the two plans was read.
        (wins_run.parent / "plan.md").write_text(
            "<!-- run-profile: v1 -->\n```yaml\ntier: P2\n"
            "confirmed_by: user + 2026-11-06T00:00:00Z\n```\n",
            encoding="utf-8",
        )
        wins_code, wins_rules = _profile_probe(
            wins_run / "spec.md", wins_pb,
            *_case_args(wins_run, wins_project, ()),
        )
        if wins_code != 1 or wins_rules != {"G11.matrix_required"}:
            failures.append(
                "i2/root-plan-wins: --run-root/plan.md must govern over the "
                "point-back's neighbouring plan; got exit "
                f"{wins_code} rules={sorted(wins_rules)}"
            )
        else:
            print("  ok    i2/root-plan-wins takes the root plan's tier")

        cwd_run, cwd_project = _example_copy("cwd-stray")
        (i2_root / "plan.md").write_text(
            "<!-- run-profile: v99 -->\n```yaml\ntier: P9\n```\n",
            encoding="utf-8",
        )
        stray = subprocess.run(
            [sys.executable, str(VALIDATOR),
             str(cwd_run / "spec.md"), str(cwd_run / "point-back.md"),
             "--format", "json",
             *_case_args(cwd_run, cwd_project, ())],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(i2_root),
        )
        code = stray.returncode
        rules = _json_rule_ids(stray) or set()
        if code != 0 or rules:
            failures.append(
                "i2/cwd-stray: a stray plan.md in the process cwd must not be "
                f"read; got exit {code} rules={sorted(rules)}"
            )
        else:
            print("  ok    i2/cwd-stray ignores the cwd plan")

        g5_run, g5_project = _example_copy("g5-no-preview")
        g5_probe = run(
            g5_run / "spec.md", g5_run / "point-back.md", "--format", "json",
            "--decision-report", str(g5_run / "decision-report.md"),
            "--evidence-dir", str(g5_run / "evidence"),
            "--contract-project", str(g5_project),
            "--contract-run", str(g5_run),
            "--shaping-dir", str(g5_run / "shaping"),
        )
        g5_code = g5_probe.returncode
        g5_rules = _json_rule_ids(g5_probe) or set()
        if (
            g5_code != 1
            or "G5.require_preview" not in g5_rules
            or "G12.run_profile" in g5_rules
        ):
            failures.append(
                "i2/g5-no-preview: the neighbouring plan must not bypass G5; "
                f"got exit {g5_code} rules={sorted(g5_rules)}"
            )
        else:
            print("  ok    i2/g5-no-preview keeps the G5 requirement")

        io_run, io_project = _example_copy("unreadable-plan")
        (io_run / "plan.md").write_bytes(b"\xff\xfe")
        for mode, flags in (*i2_complete_modes, *i2_structural_modes):
            result = run(
                io_run / "spec.md", io_run / "point-back.md", "--format", "json",
                *_case_args(io_run, io_project, flags),
            )
            if result.returncode != 2 or "USAGE.io_error" not in result.stdout:
                failures.append(
                    f"i2/unreadable-plan/{mode}: a plan read failure must stay "
                    f"an operational exit 2; got {result.returncode} "
                    f"{result.stdout!r}"
                )
            else:
                print(f"  ok    i2/unreadable-plan/{mode} stays an I/O exit 2")

    # --- ADR-0008 frontend floor JS intercept (playwright) ---
    # CI has no playwright (see ci.yml: browser suites stay local/release).
    # Skip when unavailable so seam stays green; run locally when installed.
    frontend_test = HERE / "test_floor_frontend.py"
    if not frontend_test.is_file():
        failures.append("frontend floor test: test_floor_frontend.py not found")
    else:
        has_pw = (
            subprocess.run(
                [sys.executable, "-c", "import playwright"],
                capture_output=True,
            ).returncode
            == 0
        )
        if not has_pw:
            print("  skip  frontend floor intercept (playwright not installed)")
        else:
            ft = subprocess.run(
                [sys.executable, str(frontend_test)], capture_output=True, text=True
            )
            if ft.returncode != 0 or "FRONTEND FLOOR TEST PASSED" not in ft.stdout:
                failures.append(
                    f"frontend floor test: exit {ft.returncode}; "
                    f"stdout={ft.stdout[-400:]!r} stderr={ft.stderr[-400:]!r}"
                )
            else:
                print("  ok    frontend floor intercept test passed")

    print()
    if failures:
        for failure in failures:
            print(f"  FAIL  {failure}")
        print(f"SEAM TEST FAILED: {len(failures)} issue(s)")
        return 1
    print("SEAM TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
