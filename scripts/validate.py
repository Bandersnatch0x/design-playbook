#!/usr/bin/env python3
"""Static validation for the design-playbook plugin.

No third-party dependencies except pinned Ruff when a git inventory exists
(issue #78). Mirrors the static portion of docs/agents/release-checklist.md.
Exit non-zero on any failure.

See docs/agents/release-checklist.md 'Validation surfaces' for the split
between this script (static structure gate), release.py (publish gate),
and doctor.py (read-only diagnostic aggregator).
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path


# scripts/ must resolve even when validate.py is imported in-process rather
# than run as `python scripts/validate.py` (mirrors doctor.py's guard).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _checks
import generated_artifacts

# The registry parser lives with the shipped package scripts so the
# product-level G8 and the run-level G8 (g8_run_registry.py) share one
# canonical module (vNext S3).
ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "packages" / "design-playbook"
sys.path.insert(0, str(PKG / "scripts"))
import adapter_drift  # noqa: E402
import adapter_matrix  # noqa: E402
import frontmatter  # noqa: E402
import rules_registry  # noqa: E402
import self_audit  # noqa: E402

failures: list[str] = []
# filename -> CI step that covers it; an empty value is never a valid reason.
TEST_INVENTORY_EXEMPT: dict[str, str] = {}


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)
        print(f"  FAIL  {msg}")
    else:
        print(f"  ok    {msg}")


def _read_json(path: Path) -> dict:
    """Read a JSON manifest, returning {} on absent or malformed JSON.

    Malformed JSON records a clean FAIL line via ``check`` instead of
    crashing validate.py with a stack trace — same defensive contract as
    doctor.read_json and the inline guard at the .mcp.json block (lines
    ~50-55). Callers downstream already defend against non-dict payloads
    via isinstance checks.
    """
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        check(False, f"{path.relative_to(ROOT)} malformed JSON: {exc}")
        return {}


PROSE_PHRASES: dict[str, list[str]] = {
    "ui-evaluator blocks unattended acceptance": [
        "only after an explicit user decision",
        "user's statement or decision record",
        "remain in recirculate",
        "requests a decision",
    ],
    "orchestrator points to the authoritative evaluator verdict": [
        "authoritative verdict completion criterion in `ui-evaluator`",
    ],
    "fill routes reused-component L5 conflicts back to spec": [
        "reused host component",
        "conflicts with spec L5",
        "recirculate to `spec`",
        "authoritative map in `ui-evaluator`",
    ],
    "L4 implementation constraints name L5 exceptions": [
        "L4 declares control behavior only",
        "Reuse and no-internal-change constraints must name exceptions",
        "conflict with L5",
    ],
    "orchestrator names all five run-contract controls": [
        "**Goal**", "**Success**", "**Evidence**", "**Stop**", "**Confirm**",
    ],
    "orchestrator defines confirmation and stop boundaries": [
        "external, destructive, costly, or scope-expanding",
        "same blocking finding survives two repair and re-evaluate cycles",
        "smallest next decision",
    ],
    "ux-spec binds each success criterion to required evidence": [
        "Required evidence",
        "every L6 item",
        "says what evidence will prove it",
    ],
    "ui-evaluator requires an evidence ledger and blocks missing proof": [
        "Record an evidence ledger",
        "result:    pass|fail|blocked|N/A",
        "unavailable required proof is `blocked`",
    ],
    "ui-evaluator pass requires all evidence rows": [
        "every required evidence row passes",
    ],
    "ui-evaluator consumes craft registry audit rows": [
        "`.scratch/<run>/craft-guard.md`",
        "exactly one seven-column audit row for every registry craft entry whose applicability predicate evaluates to `applicable`",
        "warn when every evaluated entry is `not-applicable`, any `not-applicable` row lacks an observable reason, or the `blocked` rate is abnormal",
        "A detector never decides source, severity, or verdict",
        "Carry every `blocked` row into evaluation as a craft proof gap",
        "Keep craft detector rows out of the G6 manifest and L6 evidence ledger",
    ],
}


def check_skill_prose(text: str, gate: str, *, extra: bool = True,
                     anchor: str = "") -> None:
    """Report one phrase-table gate through the standard validation surface.

    The failure message names the gate, the missing phrases, and the heading
    anchor the section was sliced from — so prose drift is diagnosed in one
    pass instead of leaving the author to grep PROSE_PHRASES for the cause.
    """
    missing = [p for p in PROSE_PHRASES[gate] if not text or p not in text]
    if missing:
        where = f" (in {anchor!r})" if anchor else ""
        check(False, f"{gate}: missing {missing}{where}")
    else:
        check(extra, gate)


def section_between(text: str, start: str, end: str) -> str:
    """Slice body between two heading labels, robust to step renumbering.

    ``"### 5. Accept"`` matches ``"### 9. Accept"`` — the numeric step is
    optional. Returns "" if either anchor is absent or appears more than once.
    """
    def _anchor(label: str) -> str:
        m = re.match(r"^(#+\s*)", label)
        if m:
            prefix = re.escape(m.group(1))
            body = re.sub(r"^\d+\.\s*", "", label[len(m.group(1)):])
            return prefix + r"(?:\d+\.\s*)?" + re.escape(body)
        return re.escape(label)

    start_re = re.compile(_anchor(start))
    end_re = re.compile(_anchor(end))
    if len(start_re.findall(text)) != 1 or len(end_re.findall(text)) != 1:
        return ""
    _, tail = start_re.split(text, 1)
    parts = end_re.split(tail, 1)
    return parts[0] if len(parts) > 1 else ""


def validate_json_manifests():
    print("== JSON manifests ==")
    plugin_json = PKG / ".claude-plugin" / "plugin.json"
    market_json = ROOT / ".claude-plugin" / "marketplace.json"
    pj = json.loads(plugin_json.read_text(encoding="utf-8")) if plugin_json.exists() else {}
    mj = json.loads(market_json.read_text(encoding="utf-8")) if market_json.exists() else {}
    check(bool(pj), f"plugin.json present: {plugin_json}")
    check(bool(mj), f"marketplace.json present at repo root: {market_json}")
    check(bool(pj.get("version")), "plugin.json has explicit semver version")
    check(bool(pj.get("name")), "plugin.json has name")
    check(bool(pj.get("description")), "plugin.json has description")
    package_manifest = _read_json(PKG / "package.json")
    check(
        bool(pj.get("description"))
        and package_manifest.get("description") == pj.get("description"),
        "package.json description matches plugin.json",
    )
    catalog_plugins = mj.get("plugins", [])
    catalog_plugin = next(
        (entry for entry in catalog_plugins
         if isinstance(entry, dict) and entry.get("name") == pj.get("name")),
        {},
    )
    check(
        bool(pj.get("description"))
        and catalog_plugin.get("description") == pj.get("description"),
        "marketplace description matches plugin.json",
    )
    return pj, mj


def validate_plugin_layout() -> None:
    print("== Plugin-root layout (ADR-0006) ==")
    check((PKG / "skills").is_dir(), "skills/ at plugin root")
    check((PKG / "commands").is_dir(), "commands/ at plugin root")
    check(not (PKG / ".claude-plugin" / "skills").exists(), "no skills/ inside .claude-plugin/")
    check(not (PKG / ".claude-plugin" / "commands").exists(), "no commands/ inside .claude-plugin/")
    check(not (PKG / ".claude-plugin" / "marketplace.json").exists(),
          "no in-package marketplace.json (catalog lives at repo root)")


def validate_bundled_mcp() -> None:
    print("== Bundled MCP adapters (marketplace install path) ==")
    mcp_json = PKG / ".mcp.json"
    check(mcp_json.is_file(), "plugin .mcp.json present")
    if mcp_json.is_file():
        try:
            mcp = json.loads(mcp_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            mcp = {}
            check(False, f"plugin .mcp.json is valid JSON: {exc}")
        else:
            servers = mcp.get("mcpServers", {}) if isinstance(mcp, dict) else {}
            check(isinstance(servers, dict) and "design-playbook-preview" in servers,
                  "plugin .mcp.json registers design-playbook-preview")
            check(isinstance(servers, dict) and "design-playbook-evidence" in servers,
                  "plugin .mcp.json registers design-playbook-evidence")
            raw = mcp_json.read_text(encoding="utf-8")
            check("${CLAUDE_PLUGIN_ROOT}" in raw,
                  "plugin .mcp.json uses ${CLAUDE_PLUGIN_ROOT}")
    check((PKG / "mcp" / "preview" / "server.py").is_file(),
          "bundled preview runtime at mcp/preview/server.py")
    check((PKG / "mcp" / "preview" / "integrity.py").is_file(),
          "bundled preview integrity module at mcp/preview/integrity.py")
    for resource_name in ("pin_bridge.js", "control.html", "control.css", "control.js", "control.review.js"):
        check((PKG / "mcp" / "preview" / resource_name).is_file(),
              f"bundled preview frontend resource at mcp/preview/{resource_name}")
    check((PKG / "mcp" / "_shared" / "tokens.css").is_file(),
          "bundled shared token file at mcp/_shared/tokens.css")
    check((PKG / "mcp" / "evidence" / "server.py").is_file(),
          "bundled evidence runtime at mcp/evidence/server.py")


def validate_marketplace_catalog(mj: dict) -> None:
    print("== Marketplace catalog ==")
    if mj:
        plugins = mj.get("plugins", [])
        check(bool(plugins), "marketplace lists >=1 plugin")
        if plugins:
            src = plugins[0].get("source", "")
            check(src.endswith("packages/design-playbook"),
                  f"marketplace plugin source points at package (got {src!r})")


def validate_codex_manifest(pj: dict):
    print("== Codex manifest (ADR-0009 dual-publish) ==")
    # The Codex marketplace install path ships its own plugin.json + mcp.json
    # under packages/design-playbook/.codex-plugin/, plus a separate catalog at
    # .agents/plugins/marketplace.json. None of these are read by the Claude
    # plugin loader, so a static gate is the only thing catching drift between
    # the two publish surfaces. See issue 07 (secure-ship-0.4.4).
    codex_plugin_json = PKG / ".codex-plugin" / "plugin.json"
    codex_mcp_json = PKG / ".codex-plugin" / "mcp.json"
    agents_market_json = ROOT / ".agents" / "plugins" / "marketplace.json"
    cpj = _read_json(codex_plugin_json)
    cmcp = _read_json(codex_mcp_json)
    amj = _read_json(agents_market_json)
    check(bool(cpj), f".codex-plugin/plugin.json present: {codex_plugin_json.relative_to(ROOT)}")
    check(bool(cmcp), f".codex-plugin/mcp.json present: {codex_mcp_json.relative_to(ROOT)}")
    check(bool(amj), f".agents marketplace.json present: {agents_market_json.relative_to(ROOT)}")

    # 1) Codex plugin.json version must equal the Claude plugin.json version.
    #    A bump that touches only the Claude side leaves the Codex marketplace
    #    shipping a stale version — fail-fast here so the gate catches it.
    codex_version = cpj.get("version") if isinstance(cpj, dict) else None
    claude_version = pj.get("version") if isinstance(pj, dict) else None
    check(bool(codex_version), ".codex-plugin/plugin.json has explicit semver version")
    check(
        bool(codex_version) and codex_version == claude_version,
        f".codex-plugin/plugin.json version matches Claude plugin.json "
        f"(codex={codex_version!r}, claude={claude_version!r})",
    )

    # 2) The Codex picker copy is a leading truncation of the canonical description
    #    (ADR-0040 positioning). `description` is pinned across Claude/package/
    #    catalog above, but the Codex `interface.shortDescription` is a second
    #    publish surface: without this check it silently kept a pre-0.24 framing
    #    after the other three moved. A short form may truncate, never rephrase.
    codex_interface = cpj.get("interface") if isinstance(cpj, dict) else None
    codex_short = (codex_interface.get("shortDescription")
                   if isinstance(codex_interface, dict) else None)
    canonical_description = pj.get("description") if isinstance(pj, dict) else None
    check(
        bool(codex_short) and bool(canonical_description)
        and canonical_description.startswith(codex_short),
        ".codex-plugin/plugin.json interface.shortDescription is a prefix of the "
        f"canonical description (short={codex_short!r})",
    )

    # 3) Codex mcp.json preview/evidence target files exist on disk. The Codex
    #    adapter resolves these relative to its install cwd, so a missing file
    #    would surface only at runtime in a foreign agent.
    if isinstance(cmcp, dict):
        codex_servers = cmcp.get("mcpServers", {})
        codex_servers = codex_servers if isinstance(codex_servers, dict) else {}
        for codex_server_name in ("design-playbook-preview", "design-playbook-evidence"):
            entry = codex_servers.get(codex_server_name)
            if not isinstance(entry, dict):
                check(False, f".codex-plugin/mcp.json registers {codex_server_name}")
                continue
            check(True, f".codex-plugin/mcp.json registers {codex_server_name}")
            raw_args = entry.get("args", [])
            args_list = raw_args if isinstance(raw_args, list) else []
            target_arg = args_list[0] if args_list and isinstance(args_list[0], str) else ""
            if not target_arg:
                check(False, f".codex-plugin/mcp.json {codex_server_name} has args[0] path")
                continue
            target_path = PKG / target_arg
            check(target_path.is_file(),
                  f".codex-plugin/mcp.json {codex_server_name} target exists on disk: {target_arg}")

    # 4) .agents marketplace plugins[0].source.path must resolve to a real dir.
    #    Unlike the Claude marketplace, the .agents catalog intentionally has no
    #    version field (issue 07); only the source path is verified here.
    if isinstance(amj, dict):
        agents_plugins = amj.get("plugins", [])
        agents_plugins = agents_plugins if isinstance(agents_plugins, list) else []
        check(bool(agents_plugins), ".agents marketplace lists >=1 plugin")
        if agents_plugins and isinstance(agents_plugins[0], dict):
            agents_src = agents_plugins[0].get("source", "")
            agents_path = ""
            if isinstance(agents_src, dict):
                raw_path = agents_src.get("path", "")
                agents_path = raw_path if isinstance(raw_path, str) else ""
            elif isinstance(agents_src, str):
                agents_path = agents_src
            check(bool(agents_path), ".agents marketplace plugins[0].source.path present")
            if agents_path:
                check((ROOT / agents_path).is_dir(),
                      f".agents marketplace plugins[0].source.path exists: {agents_path}")
    return claude_version


def validate_generated_artifacts() -> None:
    print("== Generated artifact register ==")
    # scripts/generated_artifacts.py is the one owner of "what is generated,
    # from what, by what, and which test keeps it honest". Checking the row
    # here means a new artifact cannot land without a gate, and release.py's
    # validate step runs this file.
    for entry in generated_artifacts.ARTIFACTS:
        if entry.generator is not None:
            check(
                (ROOT / entry.generator).is_file(),
                f"{entry.name}: generator present ({entry.generator})",
            )
        for artifact in entry.artifacts:
            check(
                (ROOT / artifact).is_file(),
                f"{entry.name}: artifact present ({artifact})",
            )
        check(
            (ROOT / entry.gate).is_file(),
            f"{entry.name}: drift gate present ({entry.gate})",
        )


def validate_adapter_drift() -> None:
    print("== Adapter generator drift gate (ADR-0042) ==")
    _gen_script = PKG / "scripts" / "generate_adapter.py"
    check(_gen_script.is_file(), "adapter generator script present at scripts/generate_adapter.py")
    if _gen_script.is_file():
        for _row in adapter_drift.compare_snapshots(PKG):
            _ok = _row["status"] == "clean"
            _text = _row["message"]
            if not _ok and _row["repair"]:
                _text += f": run `{_row['repair']}` to refresh"
            check(_ok, _text)


def validate_publish_manifest(claude_version: str | None):
    print("== npm / pi publish manifest ==")
    # packages/design-playbook/package.json is the third publish surface: pi has
    # no marketplace, and the pi.dev gallery indexes npm for the `pi-package`
    # keyword. Drop the keyword and the package silently vanishes from the
    # gallery while `pi install` keeps working — no runtime symptom to catch it.
    npm_json = PKG / "package.json"
    npmj = _read_json(npm_json)
    check(bool(npmj), f"package.json present: {npm_json.relative_to(ROOT)}")
    if isinstance(npmj, dict) and npmj:
        npm_version = npmj.get("version")
        check(
            bool(npm_version) and npm_version == claude_version,
            f"package.json version matches Claude plugin.json "
            f"(npm={npm_version!r}, claude={claude_version!r})",
        )
        keywords = npmj.get("keywords", [])
        keywords = keywords if isinstance(keywords, list) else []
        check("pi-package" in keywords,
              "package.json keywords include 'pi-package' (pi.dev gallery indexing)")

        # pi resolves these relative to the package root; a stale path means the
        # installed package loads zero skills with no error at install time.
        pi_manifest = npmj.get("pi", {})
        pi_manifest = pi_manifest if isinstance(pi_manifest, dict) else {}
        check(bool(pi_manifest), "package.json has a 'pi' manifest")
        for pi_key, expected_dir in (("skills", "skills"), ("prompts", "commands")):
            entries = pi_manifest.get(pi_key, [])
            entries = entries if isinstance(entries, list) else []
            check(bool(entries), f"package.json pi.{pi_key} declared")
            for entry in entries:
                if not isinstance(entry, str):
                    check(False, f"package.json pi.{pi_key} entry is a string")
                    continue
                check((PKG / entry).is_dir(),
                      f"package.json pi.{pi_key} target exists on disk: {entry}")
            check(any(isinstance(e, str) and e.rstrip("/").endswith(expected_dir)
                      for e in entries),
                  f"package.json pi.{pi_key} points at {expected_dir}/")

        # The npm tarball is the only surface pi users ever see. Keep its public
        # instructions and the inventory that backs them in lockstep.
        files_field = npmj.get("files", [])
        files_field = files_field if isinstance(files_field, list) else []
        for shipped in ("skills", "commands", "mcp", "scripts", "examples"):
            check(shipped in files_field, f"package.json files[] ships {shipped}/")
        check(
            _checks.package_file_is_published("design_playbook.py", files_field),
            "package.json files[] ships design_playbook.py",
        )

        # dsh reads the overlay by path inside the installed package, so a patch
        # that is declared but not published kills profile composition outright
        # (`failed to read overlay ... cordis.patch.yml: ENOENT`) with no install
        # time symptom. The bundle is not named by any shipped Markdown, so
        # discover_package_references cannot see it — check it explicitly.
        dsh_bundle = npmj.get("dsh", {})
        dsh_bundle = dsh_bundle if isinstance(dsh_bundle, dict) else {}
        dsh_patch = dsh_bundle.get("bundle", {})
        dsh_patch = dsh_patch.get("patch") if isinstance(dsh_patch, dict) else None
        check(dsh_patch == "./cordis.patch.yml",
              f"package.json declares dsh.bundle.patch (got {dsh_patch!r})")
        if isinstance(dsh_patch, str):
            target = dsh_patch.lstrip("./")
            check(
                _checks.package_file_is_published(target, files_field),
                f"package.json files[] ships the declared dsh bundle patch: {target}",
            )

        # DSH STORE derives installability from this block alone. Dropping it while
        # editing package.json has no local symptom — the catalog entry just flips
        # to `unlisted` — so the shape is gated here.
        compat_errors = _checks.dsh_compatibility_errors(npmj)
        for message in compat_errors:
            check(False, message)
        if not compat_errors:
            check(True, "package.json declares dsh.compatibility.dshReleases")

        for reference in _checks.discover_package_references(PKG):
            target = PKG / reference.target
            label = f"{reference.surface} -> {reference.target}"
            exists = target.exists()
            check(exists, f"public package reference target exists: {label}")
            if exists:
                check(
                    _checks.package_file_is_published(reference.target, files_field),
                    f"public package reference included by package.json files[]: {label}",
                )

        # A reference that leaves the package root resolves for the monorepo
        # checkout but never for a reader of the published surface (npmjs.com and
        # the pi.dev gallery both resolve relative links against the package root,
        # so `../../README.md` becomes https://cdn.jsdelivr.net/README.md -- 400).
        # Three such links shipped in v0.25.1 and were found only by rendering the
        # gallery page; nothing local could see them.
        escaping = _checks.discover_escaping_package_references(PKG)
        if escaping:
            for reference in escaping:
                check(
                    False,
                    f"public package reference escapes the package root: "
                    f"{reference.surface} -> {reference.target}",
                )
        else:
            check(True, "no public package reference escapes the package root")
    return npmj


def validate_skill_frontmatter() -> None:
    print("== Skill frontmatter ==")
    for skill_dir in sorted((PKG / "skills").iterdir()):
        sm = skill_dir / "SKILL.md"
        check(sm.is_file(), f"{skill_dir.name}/SKILL.md exists")
        if sm.is_file():
            meta, _ = frontmatter.parse_frontmatter(sm.read_text(encoding="utf-8"))
            check(bool(meta.get("name")), f"{skill_dir.name} has name frontmatter")
            check(bool(meta.get("description")), f"{skill_dir.name} has description frontmatter")


def validate_isolated_evaluator() -> None:
    print("== Isolated evaluator invocation (T-160) ==")
    plugin_name = _read_json(PKG / ".claude-plugin" / "plugin.json").get("name")
    agents_dir = PKG / "agents"
    agent_path = agents_dir / "ui-evaluator.md"
    check(agents_dir.is_dir(), "agents/ at plugin root")
    check(agent_path.is_file(), "read-only evaluator agent definition ships")
    if agent_path.is_file():
        meta, _body = frontmatter.parse_frontmatter(agent_path.read_text(encoding="utf-8"))
        check(meta.get("name") == "ui-evaluator",
              "evaluator agent name is ui-evaluator")
        check(bool(meta.get("description")), "evaluator agent has description")
        tools = {part.strip() for part in meta.get("tools", "").split(",") if part.strip()}
        check(tools == {"Read", "Glob", "Grep"},
              f"evaluator agent tools are read-only (got {sorted(tools)})")
        check(meta.get("omitClaudeMd") == "true",
              "evaluator agent omits CLAUDE.md instruction injection")
        check(meta.get("model") == "inherit",
              "evaluator agent inherits the user model")
    fork_skills: list[tuple[str, dict[str, str]]] = []
    for skill_dir in sorted((PKG / "skills").iterdir()):
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.is_file():
            continue
        meta, _body = frontmatter.parse_frontmatter(skill_file.read_text(encoding="utf-8"))
        if meta.get("context") == "fork":
            fork_skills.append((skill_dir.name, meta))
    check(bool(fork_skills), "at least one skill declares context: fork")
    for skill_name, meta in fork_skills:
        agent_id = meta.get("agent", "")
        owner, _, local = agent_id.partition(":")
        check(
            bool(local) and owner == plugin_name,
            f"{skill_name} fork agent is namespaced {plugin_name}:<agent> (got {agent_id!r})",
        )
        check(
            bool(local) and (agents_dir / f"{local}.md").is_file(),
            f"{skill_name} fork agent definition ships (agents/{local}.md)",
        )
        check(meta.get("background") == "false",
              f"{skill_name} fork runs in the foreground (background: false)")
    package_files = _read_json(PKG / "package.json").get("files", [])
    check("agents" in package_files, "package.json files[] ships agents/")
    evaluator_meta, _body = frontmatter.parse_frontmatter(
        (PKG / "skills" / "ui-evaluator" / "SKILL.md").read_text(encoding="utf-8")
    )
    # T-160 N1: the named evaluator's own fork metadata is the contract. The
    # generic loop above only proves *some* skill forks, so an unrelated fork
    # would mask the evaluator silently falling back to inline.
    check(evaluator_meta.get("context") == "fork",
          "ui-evaluator itself declares context: fork")
    check(evaluator_meta.get("background") == "false",
          "ui-evaluator itself runs in the foreground (background: false)")
    check(evaluator_meta.get("agent") == f"{plugin_name}:ui-evaluator",
          f"ui-evaluator forks the shipped agent ({plugin_name}:ui-evaluator)")


def validate_command_frontmatter() -> None:
    print("== Command frontmatter ==")
    for cmd in sorted((PKG / "commands").glob("*.md")):
        meta, _ = frontmatter.parse_frontmatter(cmd.read_text(encoding="utf-8"))
        check(bool(meta.get("description")), f"{cmd.name} has description frontmatter")


# 只登记当前事实声明；历史 ADR、发布记录与已有独立门禁的 README 徽章不在此列。
RELEASE_BASELINE_DOCUMENTS = ("CONTEXT.md", "docs/roadmap.md")
RELEASE_BASELINE_CLAIM = re.compile(
    r"Current repository release baseline|本地可核验的正式发布基线", re.IGNORECASE)
RELEASE_BASELINE = re.compile(
    r"(?:Current repository release baseline:|本地可核验的正式发布基线为) "
    r"`v([0-9]+\.[0-9]+\.[0-9]+)`")


def release_baselines(text: str) -> list[str]:
    """提取每处当前基线声明；缺失或任一疑似声明无法解析时拒绝放行。"""
    claims = list(RELEASE_BASELINE_CLAIM.finditer(text))
    if not claims:
        raise ValueError("missing declaration")
    baselines = []
    for claim in claims:
        match = RELEASE_BASELINE.match(text, claim.start())
        if match is None:
            line = text[claim.start():].splitlines()[0]
            raise ValueError(f"unparseable declaration: {line!r}")
        baselines.append(match.group(1))
    return baselines


def validate_release_identity(pj: dict) -> None:
    print("== Release identity (ADR-0015): version vs command inventory "
          "and declared release baselines ==")
    version_text = pj.get("version", "")
    shipped_commands = frozenset(p.stem for p in (PKG / "commands").glob("*.md"))
    expected = _checks.expected_commands(version_text)
    if expected is not None:
        check(
            shipped_commands == expected,
            f"version {version_text} expects commands {sorted(expected)}, "
            f"shipped {sorted(shipped_commands)} (ADR-0015 stable main)",
        )
    else:
        check(
            False,
            f"version {version_text} has no declared command inventory "
            f"(ADR-0015); add an entry to COMMAND_INVENTORY in scripts/_checks.py",
        )
    for relative in RELEASE_BASELINE_DOCUMENTS:
        document = ROOT / relative
        try:
            baselines = release_baselines(document.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            check(False, f"{relative} declares a release baseline "
                         f"(expected=v{version_text}; {exc})")
            continue
        check(True, f"{relative} declares a release baseline")
        for baseline in baselines:
            check(
                baseline == version_text,
                f"{relative} release baseline matches plugin.json version "
                f"(actual=v{baseline}, expected=v{version_text})",
            )
            record = f"docs/releases/v{baseline}.md"
            check(
                (ROOT / record).is_file(),
                f"{relative}: {record} exists for the declared baseline "
                f"(actual=v{baseline}, expected=v{version_text})",
            )


def validate_capability_claims() -> None:
    print("== Capability claim alignment (ADR-0043 / T-005) ==")
    # Current public claim surfaces must agree with the shipped inventory and
    # the shared maturity vocabulary. Historical records (docs/releases,
    # docs/specs, docs/adr, CONTEXT.md dated entries, the phase table) are
    # deliberately NOT scanned: this gate polices current claims only and never
    # rewrites history.
    _skill_dirs = [d for d in (PKG / "skills").iterdir() if d.is_dir()]
    _command_files = list((PKG / "commands").glob("*.md"))
    for readme in (ROOT / "README.md", ROOT / "README-zh.md"):
        rel = readme.relative_to(ROOT).as_posix()
        if not readme.is_file():
            check(False, f"{rel} present for capability-claim alignment")
            continue
        text = readme.read_text(encoding="utf-8")
        for label, expected, pattern in (
            ("Skills", len(_skill_dirs), r"badge/Skills-(\d+)-"),
            ("Commands", len(_command_files), r"badge/Commands-(\d+)-"),
        ):
            badge = re.search(pattern, text)
            if badge is None:
                check(False, f"{rel}: no {label} count badge found")
            else:
                check(
                    int(badge.group(1)) == expected,
                    f"{rel}: {label} badge count {badge.group(1)} matches "
                    f"shipped inventory ({expected})",
                )

    _agent_total = len(adapter_matrix.MATRIX)
    for _surf, _pat, _label in (
        (ROOT / "README.md", r"(\d+) supported agents", "root README agent count"),
        (ROOT / "README-zh.md", r"(\d+) 个受支持的 agent", "zh README agent count"),
        (ROOT / "AGENTS.md", r"(\d+)-agent 三层矩阵", "AGENTS.md agent count"),
        (PKG / "README.md", r"all (\d+) agents", "package README --list count"),
    ):
        _rel = _surf.relative_to(ROOT).as_posix()
        if not _surf.is_file():
            check(False, f"{_rel}: present for agent-count alignment")
            continue
        _m = re.search(_pat, _surf.read_text(encoding="utf-8"))
        if _m is None:
            check(False, f"{_rel}: no agent-count claim found ({_label})")
        else:
            check(
                int(_m.group(1)) == _agent_total,
                f"{_rel}: agent count {_m.group(1)} matches capability matrix ({_agent_total})",
            )

    # Matrix breadth freeze (ADR-0042 amendment, 2026-09-22; ADR-0045): the
    # published breadth is policy-frozen at 30 rows (2 Tier-1 + 6 Tier-2 +
    # 22 Tier-3, including the `generic` fallback). The lockstep gate above
    # derives the count, so it would silently follow a 31st row; this freeze
    # gate fails closed on any row-count or tier-decomposition change so a
    # matrix edit without a revision decision cannot ship.
    _FROZEN_BREADTH = (2, 6, 22)
    _frozen_tiers = tuple(
        sum(1 for row in adapter_matrix.MATRIX if row.tier == tier)
        for tier in (1, 2, 3)
    )
    check(
        _frozen_tiers == _FROZEN_BREADTH,
        "adapter matrix breadth is frozen at "
        f"{_FROZEN_BREADTH[0]}+{_FROZEN_BREADTH[1]}+{_FROZEN_BREADTH[2]} = "
        f"{sum(_FROZEN_BREADTH)} rows (ADR-0042 amendment); current tiers "
        f"{_frozen_tiers} — adding/removing/re-tiering a row requires a "
        "revision decision first",
    )
    check(
        _agent_total == sum(_FROZEN_BREADTH),
        "adapter matrix total matches the frozen breadth "
        f"({sum(_FROZEN_BREADTH)}; got {_agent_total})",
    )

    # The Run Console is implemented and ships with the package (v0.21.0+), so a
    # current public surface must not still describe it as planned or not
    # shipped. Its public claim stays local / experimental / trial-gated until
    # the separately authorized trial gate passes (ADR-0043).
    _CONSOLE_STALE_CLAIMS = ("planned", "not shipped", "尚未发布", "规划中")
    # Mirror contract (ADR-0043): the same surfaces must not promote the Run
    # Console past that claim either — replacing "experimental" with "stable" or
    # public-release wording is a maturity disagreement the stale-claim check
    # above cannot see. Word-boundary phrases only, so the receipt field name
    # `publicClaim` and ADR-0015 "stable main" wording on unrelated lines do not
    # trip it. Bare "public release" is deliberately absent: negated mentions
    # ("no public release until the trial gate passes") state the current
    # interpretation and must not fail; "publicly released" stays banned because
    # it only appears as an affirmative promotion. Historical records inherit
    # the same exclusion via _claim_surfaces.
    _CONSOLE_PROMOTED_CLAIMS = re.compile(
        r"\bstable\b|\bpublic[ -]beta\b|\bpublicly released\b"
        r"|\bpublic-ready\b|\bgenerally available\b|公测|正式发布|稳定",
        re.I,
    )
    _CONSOLE_NEGATED_CLAIMS = (
        "nothing", "no longer", "must not", "should not", "shall not",
        "cannot", "can't", "won't", "will not", "not yet",
        "不再", "没有", "不得", "并非", "并无", "不会",
    )


    def _console_claim_is_negated(line: str) -> bool:
        folded = line.lower()
        return any(marker in folded for marker in _CONSOLE_NEGATED_CLAIMS)


    _claim_surfaces = [
        ROOT / "README.md",
        ROOT / "README-zh.md",
        PKG / "README.md",
        *_command_files,
    ]
    for surface in _claim_surfaces:
        if not surface.is_file():
            continue
        rel = surface.relative_to(ROOT).as_posix()
        lines = surface.read_text(encoding="utf-8").splitlines()
        stale = [
            line
            for line in lines
            if "console" in line.lower()
            and any(phrase in line.lower() for phrase in _CONSOLE_STALE_CLAIMS)
            and not _console_claim_is_negated(line)
        ]
        check(
            not stale,
            f"{rel}: Run Console claim uses current maturity vocabulary"
            + (f" (stale: {stale[0].strip()[:80]})" if stale else ""),
        )
        promoted = [
            line
            for line in lines
            if "console" in line.lower()
            and _CONSOLE_PROMOTED_CLAIMS.search(line)
            and not _console_claim_is_negated(line)
        ]
        check(
            not promoted,
            f"{rel}: Run Console public claim stays experimental/trial-gated (ADR-0043)"
            + (f" (promoted: {promoted[0].strip()[:80]})" if promoted else ""),
        )


def validate_cordis_commands(npmj: dict) -> None:
    print("== design-playbook commands (P2 Cordis plugin registration) ==")
    # lib/index.js must register every shipped slash command from commands/*.md.
    # The inventory is derived from the directory at runtime; a literal list
    # here would be the second owner this gate exists to stop.
    lib_index = PKG / "lib" / "index.js"
    check(lib_index.is_file(), "lib/index.js present (Cordis plugin entry)")
    if lib_index.is_file():
        lib_src = lib_index.read_text(encoding="utf-8")
        check("'skills'" in lib_src and "'commands'" in lib_src,
              "lib/index.js injects skills + commands")
        check("readdirSync(COMMANDS_DIR" in lib_src,
              "lib/index.js derives the command inventory from commands/")
        check("COMMAND_NAMES = [" not in lib_src,
              "lib/index.js carries no hand-written command list")
        # The handler must use agent.followup (not inject/steer) — slash commands
        # are explicit user actions that open a turn.
        check("agent.followup" in lib_src or "invocation.agent.followup" in lib_src,
              "lib/index.js command handler uses agent.followup")
        check("$ARGUMENTS" in lib_src,
              "lib/index.js substitutes $ARGUMENTS in command prompts")
        files_field_v2 = npmj.get("files", []) if isinstance(npmj, dict) else []
        files_field_v2 = files_field_v2 if isinstance(files_field_v2, list) else []
        check("!lib/test_commands.js" in files_field_v2,
              "package.json files[] excludes lib/test_commands.js from tarball")


def validate_dsh_bundle(npmj: dict) -> None:
    print("== dsh-design-playbook thin bundle (P2 MCP bridge) ==")
    BUNDLE = ROOT / "packages" / "dsh-design-playbook"
    bundle_pkg = _read_json(BUNDLE / "package.json")
    check(bool(bundle_pkg), f"dsh-design-playbook package.json present: {BUNDLE.relative_to(ROOT)}")
    if isinstance(bundle_pkg, dict) and bundle_pkg:
        check(bundle_pkg.get("name") == "dsh-design-playbook",
              f"dsh-design-playbook package name is correct (got {bundle_pkg.get('name')!r})")
        release_group_errors = _checks.release_group_errors(npmj, bundle_pkg)
        if release_group_errors:
            for message in release_group_errors:
                check(False, message)
        else:
            check(
                True,
                "npm release group versions and dsh-design-playbook dependency match",
            )
        bundle_dsh = bundle_pkg.get("dsh", {})
        bundle_dsh = bundle_dsh if isinstance(bundle_dsh, dict) else {}
        bundle_patch = bundle_dsh.get("bundle", {})
        bundle_patch = bundle_patch if isinstance(bundle_patch, dict) else {}
        patch_rel = bundle_patch.get("patch")
        check(patch_rel == "./cordis.patch.yml",
              f"dsh-design-playbook declares dsh.bundle.patch (got {patch_rel!r})")
        bundle_patch_file = BUNDLE / "cordis.patch.yml"
        check(bundle_patch_file.is_file(), "dsh-design-playbook cordis.patch.yml present")
        # Same failure mode as the main package's dsh gate: dsh reads the overlay
        # by path inside the installed package, so a declared-but-unpublished
        # patch kills profile composition at install time.
        bundle_files = bundle_pkg.get("files", [])
        bundle_files = bundle_files if isinstance(bundle_files, list) else []
        check(
            _checks.package_file_is_published("cordis.patch.yml", bundle_files),
            "dsh-design-playbook files[] ships cordis.patch.yml",
        )
        # Same catalog contract as the main package: this manifest is listed
        # separately, so it needs its own declaration.
        bundle_compat_errors = _checks.dsh_compatibility_errors(bundle_pkg)
        for message in bundle_compat_errors:
            check(False, message)
        if not bundle_compat_errors:
            check(True, "dsh-design-playbook declares dsh.compatibility.dshReleases")
        if bundle_patch_file.is_file():
            patch_text = bundle_patch_file.read_text(encoding="utf-8")
            # The patch must bridge both MCP servers, not the skills provider
            # (P1 lives in the main design-playbook package).
            check("design-playbook-preview-mcp" in patch_text,
                  "dsh-design-playbook patch bridges preview MCP")
            check("design-playbook-evidence-mcp" in patch_text,
                  "dsh-design-playbook patch bridges evidence MCP")
            check("@deepseek-ai/dsh-mcp-client" in patch_text,
                  "dsh-design-playbook patch uses dsh-mcp-client")
            # Resolution must use createRequire(baseUrl), not the unavailable
            # global require (the !!js scope has no require — see research.md §11).
            check("process.getBuiltinModule('node:module')" in patch_text
                  and "createRequire(baseUrl)" in patch_text,
                  "dsh-design-playbook patch resolves via createRequire(baseUrl)")
            check("require.resolve(" not in patch_text,
                  "dsh-design-playbook patch does not use unavailable global require")
            check("design-playbook/mcp/preview/server.py" in patch_text,
                  "dsh-design-playbook patch resolves preview server.py")
            check("design-playbook/mcp/evidence/server.py" in patch_text,
                  "dsh-design-playbook patch resolves evidence server.py")
            check((PKG / "mcp" / "preview" / "server.py").is_file(),
                  "design-playbook preview server.py exists for bundle resolution")
            check((PKG / "mcp" / "evidence" / "server.py").is_file(),
                  "design-playbook evidence server.py exists for bundle resolution")


def validate_runtime_surface():
    print("== Clean runtime surface (no upstream/vendor residue) ==")
    # Attribution files (README, NOTICE) legitimately credit sources; scan runtime only.
    # This residue scan keeps its vendor-only face: the runtime surface (e.g.
    # codex/AGENTS.md routing, README attribution) legitimately names external
    # dependencies. The third-party source-name ban is a registry-content rule
    # and lives below (banned_external_sources, G8 content lint).
    banned = re.compile(r"cloudai|阿里云|alibaba-cloud-design|\bACD\b|\bECS\b|演示附件|manuscript|#636AF1", re.I)
    attribution = {"readme.md", "notice", "license"}
    hits = []
    for f in PKG.rglob("*"):
        if not f.is_file() or f.suffix not in {".md", ".json", ".mjs", ".py"}:
            continue
        if f.name.lower() in attribution:
            continue  # required attribution, not residue
        try:
            if banned.search(f.read_text(encoding="utf-8")):
                hits.append(str(f.relative_to(ROOT)))
        except Exception:
            pass
    check(not hits, f"no vendor residue in runtime surface (found in: {hits})" if hits else "no vendor residue in runtime surface")
    return banned


def validate_reference_intake() -> None:
    print("== Reference intake (ADR-0011) ==")
    ref_skill = PKG / "skills" / "reference-intake" / "SKILL.md"
    ref_template = PKG / "skills" / "reference-intake" / "references" / "contract-template.md"
    check(ref_skill.is_file(), "reference-intake skill present")
    check(ref_template.is_file(), "reference-intake contract template present")
    ref_body = ref_skill.read_text(encoding="utf-8") if ref_skill.is_file() else ""
    check(
        "Keep" in ref_body and "Do not copy" in ref_body and "manifest.json" in ref_body,
        "reference-intake names Keep/Do not copy and manifest.json",
    )
    playbook_for_ref = (PKG / "skills" / "design-playbook" / "SKILL.md").read_text(encoding="utf-8")
    check(
        "reference-intake?" in playbook_for_ref and "ADR-0011" in playbook_for_ref,
        "orchestrator data flow includes reference-intake? (ADR-0011)",
    )
    check(
        (PKG / "examples" / "reference-intake" / "screenshot" / "contract.md").is_file()
        and (PKG / "examples" / "reference-intake" / "url" / "manifest.json").is_file()
        and (PKG / "examples" / "reference-intake" / "product-analogy" / "contract.md").is_file(),
        "reference-intake examples cover screenshot/url/product-analogy",
    )
    ux_for_ref = (PKG / "skills" / "ux-spec" / "SKILL.md").read_text(encoding="utf-8")
    picker_for_ref = (PKG / "skills" / "ui-picker" / "SKILL.md").read_text(encoding="utf-8")
    eval_for_ref = (PKG / "skills" / "ui-evaluator" / "SKILL.md").read_text(encoding="utf-8")
    check(
        "reference/contract.md" in ux_for_ref and "always/ask/never" in ux_for_ref,
        "ux-spec consumes reference/contract.md before L1",
    )
    check(
        "reference/contract.md" in picker_for_ref and "Visual cues" in picker_for_ref,
        "ui-picker consumes reference visual cues",
    )
    check(
        "reference/contract.md" in eval_for_ref
        and "never" in eval_for_ref.lower()
        and "L6 proof" in eval_for_ref,
        "ui-evaluator may cite reference but not as L6 proof",
    )
    check(
        "reference/assets" in playbook_for_ref and "reference/example.html" in playbook_for_ref,
        "orchestrator Fill hard-boundary bans reference assets/example.html",
    )
    check(
        "always / ask / never hints:" in ref_template.read_text(encoding="utf-8")
        if ref_template.is_file()
        else False,
        "reference contract template includes always/ask/never hints",
    )


def native_order(text: str) -> tuple[str, ...] | None:
    lines = [line for line in text.splitlines() if line.startswith("Native desktop order:")]
    if len(lines) != 1:
        return None
    seq = lines[0].split(".", 1)[0]
    return tuple(re.findall(r"`([^`]+)`", seq))


def validate_native_routing() -> None:
    print("== Native-desktop routing ==")
    orchestrator = (PKG / "skills" / "design-playbook" / "SKILL.md").read_text(encoding="utf-8")
    codex = (PKG / "codex" / "AGENTS.md").read_text(encoding="utf-8")
    expected_order = (
        "ux-spec",
        "native-craft",
        "ui-picker",
        "fill",
        "craft-guard",
        "ui-evaluator",
    )




    orchestrator_order = native_order(orchestrator)
    check(orchestrator_order == expected_order, "orchestrator owns conditional native route")
    codex_load_order = re.search(r"(?ms)^## Load order\n(.*?)(?=^## |\Z)", codex)
    check(
        codex_load_order is not None
        and all(
            marker in codex_load_order.group(1)
            for marker in (
                "`skills/design-playbook/SKILL.md`",
                "**Run profile**",
                "**Steps**",
                "sole authority",
                "`run_profile.py route`",
            )
        ),
        "Codex adapter delegates routing to the orchestrator",
    )
    check(
        "Standard order:" not in codex and "Native desktop order:" not in codex,
        "Codex adapter does not duplicate stage order",
    )
    web_skip = "Web and mobile Web skip `native-craft`"
    check(web_skip in orchestrator, "orchestrator skips native-craft for Web targets")


def validate_registry(banned: re.Pattern[str]) -> list[rules_registry.RuleEntry]:

    banned_external_sources = re.compile(
        r"\bui-ux-pro-max\b|\bimpeccable\b|\bstitch-loop\b|\btaste-skill\b",
        re.I,
    )

    print("== Registry entries (G8) ==")
    # First-party UX rule registry (rules-prototype §8.2, decision Q6=A): the
    # product-level G8 self-check replaces the former "Craft detector protocol"
    # section. Machine face: id/version/enums/owner hops/references/history;
    # placeholder entries need the full three-state predicate + blocked exit.
    registry_path = PKG.joinpath(*rules_registry.RULES_PATH_PARTS)
    check(registry_path.is_file(), f"registry present: {registry_path.relative_to(ROOT)}")
    registry_text = ""
    registry_entries: list[rules_registry.RuleEntry] = []
    if registry_path.is_file():
        try:
            registry_entries = rules_registry.load_registry(registry_path)
            registry_text = rules_registry.load_registry_text(registry_path)
        except rules_registry.RegistryLayoutError as exc:
            check(False, f"registry layout loads: {exc}")
    registry_errors = rules_registry.validate_registry(registry_entries)
    _registry_craft_ids = tuple(
        entry.id for entry in registry_entries if entry.id.startswith("CRAFT-")
    )
    # Order semantics: the order line in rules.md is maintained by hand, and
    # the tuple below must match it exactly. The non-CRAFT ids and each CRAFT
    # block's placement are written out here rather than derived wholesale
    # from the registry — otherwise this check would be a tautology. (The
    # CRAFT ids inside a block still come from the registry, so reordering
    # within a block passes here; the craft-fixture checks catch it.) New
    # entries usually append at the tail (CRAFT-12, registered 2026-12-03,
    # sits last), but a batch may also be inserted next to its own family:
    # the 2026-12-08 STATE batch was inserted right after STATE-04, so
    # CRAFT-11 (registered 2026-10-10) and CRAFT-12 end up after it. The
    # order is not registration-date order.
    expected_registry_ids = tuple(
        list(_registry_craft_ids[:8])
        + ["A11Y-01", "RESP-01", "I18N-01", "PERF-01", "SEC-01"]
        # Issue #102 batch: copy family, keyboard focus, source-craft pair,
        # decision hygiene — one registration batch after SEC-01.
        + ["COPY-01", "COPY-02", "COPY-03", "A11Y-02"]
        + list(_registry_craft_ids[8:10])
        + ["DECIDE-01"]
        # 2026-09-19 batch: state-completeness family (pending / zero-data /
        # failure feedback) — one registration batch.
        + ["STATE-01", "STATE-02", "STATE-03"]
        # 2026-10-10 Stage S batch (ADR-0048): measured accessibility floors,
        # dialog semantics, transient feedback and scale conformance.
        + ["A11Y-03", "A11Y-04", "A11Y-05", "A11Y-06", "SEC-02", "STATE-04"]
        # 2026-12-08 batch: agent run-state vocabulary (ADR-0045 amendment).
        + ["STATE-05", "STATE-06", "STATE-07", "STATE-08"]
        # 2026-12-09 batch: streaming announcement cadence.
        + ["STATE-09"]
        + list(_registry_craft_ids[10:])
        # 2026-12-14 batch: presented-control actionability.
        + ["ACT-01"]
    )
    registry_ids = tuple(entry.id for entry in registry_entries)
    check(
        registry_ids == expected_registry_ids,
        f"G8 registry has the {len(expected_registry_ids)} expected entries "
        f"in order (got {len(registry_entries)})",
    )
    for entry in registry_entries:
        entry_errors = [
            error for error in registry_errors if error.startswith(f"{entry.id}:")
        ]
        check(
            not entry_errors,
            f"G8 {entry.id} entry valid (v{entry.version}, "
            f"{entry.status}/{entry.provenance}){'' if not entry_errors else ': ' + '; '.join(entry_errors)}",
        )
    check(
        not registry_errors,
        "G8 registry cross-entry checks (references, pinned versions, override cycles)",
    )
    check(
        not banned.search(registry_text)
        and not banned_external_sources.search(registry_text),
        "G8 registry content lint (no external product names or third-party rule text)",
    )

    _skill_pin_re = re.compile(r"\b([A-Z]+-[0-9]{2}(?:/[0-9]{2})*)@([0-9]+)\b")
    _registry_versions = {entry.id: entry.version for entry in registry_entries}
    for _surf in sorted((PKG / "skills").rglob("*.md")):
        if _surf.resolve() == registry_path.resolve():
            continue
        _text = _surf.read_text(encoding="utf-8")
        for _pin_m in _skill_pin_re.finditer(_text):
            _pin_group, _pin_ver = _pin_m.group(1), int(_pin_m.group(2))
            # Slash shorthand (COPY-01/02/03@1): bare segments inherit the
            # family prefix of the first segment.
            _pin_parts = _pin_group.split("/")
            _pin_family = _pin_parts[0].rsplit("-", 1)[0]
            _pin_ids = [
                part if "-" in part else f"{_pin_family}-{part}"
                for part in _pin_parts
            ]
            for _pin_id in _pin_ids:
                _line_no = _text.count(chr(10), 0, _pin_m.start()) + 1
                _rel = _surf.relative_to(ROOT).as_posix()
                if _pin_id not in _registry_versions:
                    check(False, f"{_rel}:{_line_no}: pin {_pin_id}@{_pin_ver} "
                                 "references an unknown registry id")
                else:
                    check(
                        _registry_versions[_pin_id] == _pin_ver,
                        f"{_rel}:{_line_no}: pin {_pin_id}@{_pin_ver} matches "
                        f"registry version ({_registry_versions[_pin_id]})",
                    )

    # Thin reference layer: the eight detector six-field blocks moved to the
    # registry; detectors.md now only carries the execution protocol.
    detector_catalog = PKG / "skills" / "craft-guard" / "references" / "detectors.md"
    detector_text = detector_catalog.read_text(encoding="utf-8") if detector_catalog.exists() else ""
    seven_column_header = (
        "| ID@ver | Applicability | Predicate reason / missing proof | Result "
        "| Rendered evidence | Source evidence | Exception check | Positive fix |"
    )
    check(
        "../design-playbook/references/rules.md" in detector_text
        and seven_column_header in detector_text,
        "craft-guard detector reference is a thin layer over the registry",
    )
    craft_skill_text = (
        PKG / "skills" / "craft-guard" / "SKILL.md"
    ).read_text(encoding="utf-8")
    check(
        "../design-playbook/references/rules.md" in craft_skill_text
        and "Applicability" in craft_skill_text
        and seven_column_header in craft_skill_text,
        "craft-guard skill consumes the registry and the seven-column row format",
    )

    detector_ids = _registry_craft_ids[:8]
    check(
        _registry_craft_ids[8:] == ("CRAFT-09", "CRAFT-10", "CRAFT-11", "CRAFT-12"),
        "CRAFT fixtures cover CRAFT-01..08; CRAFT-09/10/11/12 recorded as "
        "registry-gated without example-fixture coverage",
    )

    saas_fixture = PKG / "examples" / "craft-detectors" / "saas-dashboard.md"
    saas_text = saas_fixture.read_text(encoding="utf-8") if saas_fixture.exists() else ""
    saas_rows = rules_registry.parse_craft_rows(saas_text)
    check(
        tuple(row.entry_id for row in saas_rows) == detector_ids,
        "SaaS craft ledger has all eight registry IDs exactly once",
    )
    check(
        not rules_registry.validate_craft_rows(saas_rows, registry_entries),
        "SaaS craft ledger seven-column rows valid against the registry",
    )
    check(
        any(row.applicability == "not-applicable" and row.reason for row in saas_rows),
        "SaaS craft ledger demonstrates not-applicable with an observable reason",
    )
    check(
        any(row.applicability == "blocked" for row in saas_rows),
        "SaaS craft ledger demonstrates blocked",
    )

    composition_fixture = PKG / "examples" / "craft-detectors" / "composition-contrast.md"
    composition_text = (
        composition_fixture.read_text(encoding="utf-8")
        if composition_fixture.exists() else ""
    )
    composition_rows = rules_registry.parse_craft_rows(
        composition_text, with_case_column=True)
    check(
        not rules_registry.validate_craft_rows(composition_rows, registry_entries),
        "composition contrast seven-column rows valid against the registry",
    )
    for detector_id in detector_ids[:5]:
        results = [
            row.result for row in composition_rows
            if row.entry_id == detector_id and row.applicability == "applicable"
        ]
        check(
            results == ["hit", "clear"],
            f"{detector_id} contrast has hit and clear",
        )
    check(
        any(row.applicability == "not-applicable" and row.reason for row in composition_rows),
        "composition contrast demonstrates not-applicable with an observable reason",
    )
    check(
        any(row.applicability == "blocked" for row in composition_rows),
        "composition contrast demonstrates blocked",
    )

    landing_fixture = PKG / "examples" / "craft-detectors" / "landing-product-contrast.md"
    landing_text = landing_fixture.read_text(encoding="utf-8") if landing_fixture.exists() else ""
    landing_rows = rules_registry.parse_craft_rows(
        landing_text, with_case_column=True)
    check(
        not rules_registry.validate_craft_rows(landing_rows, registry_entries),
        "landing contrast seven-column rows valid against the registry",
    )
    for detector_id in detector_ids[5:]:
        results = [
            row.result for row in landing_rows
            if row.entry_id == detector_id and row.applicability == "applicable"
        ]
        check(
            results == ["hit", "clear"],
            f"{detector_id} contrast has hit and clear",
        )
    check(
        any(row.applicability == "not-applicable" and row.reason for row in landing_rows),
        "landing contrast demonstrates not-applicable with an observable reason",
    )
    check(
        any(row.applicability == "blocked" for row in landing_rows),
        "landing contrast demonstrates blocked",
    )

    brand_fixture = PKG / "examples" / "craft-detectors" / "existing-brand-contrast.md"
    brand_text = brand_fixture.read_text(encoding="utf-8") if brand_fixture.exists() else ""
    brand_rows = rules_registry.parse_craft_rows(brand_text)
    check(
        not rules_registry.validate_craft_rows(brand_rows, registry_entries),
        "existing-brand contrast seven-column rows valid against the registry",
    )
    check(
        any(row.applicability == "not-applicable" and row.reason for row in brand_rows),
        "existing-brand contrast demonstrates not-applicable with an observable reason",
    )
    check(
        any(row.applicability == "blocked" for row in brand_rows),
        "existing-brand contrast demonstrates blocked",
    )
    check(
        all(phrase in brand_text for phrase in (
            "binding status is `ready`",
            "Baseline disposition: clear",
            "verified project choice wins generic detector taste",
        )),
        "verified baseline wins generic detector taste",
    )
    check(
        all(phrase in brand_text for phrase in (
            "Override disposition: hit",
            "safety, usability, and explicit dangerous-action declarations override baseline consistency",
            "Positive fix:",
        )),
        "safety usability and declarations override baseline",
    )
    return registry_entries


def validate_threshold_sources(entries: list[rules_registry.RuleEntry]) -> None:
    """V-2: a number the registry owns lives only in the registry."""
    print("\n== Registry thresholds are the single source (V-2) ==")
    probe = (PKG / "mcp" / "evidence" / "page_defects.py").read_text(encoding="utf-8")
    match = re.search(r"^TAP_MIN_PX = (\d+)$", probe, re.M)
    try:
        floor = rules_registry.threshold(entries, "A11Y-04", "hit-area-floor")
    except (KeyError, ValueError) as exc:
        check(False, f"A11Y-04 hit-area-floor readable from the registry: {exc}")
    else:
        check(
            match is not None and float(match.group(1)) == floor.value,
            "evidence tap probe TAP_MIN_PX equals A11Y-04 hit-area-floor "
            f"({floor.value:g}px; probe has {match.group(1) if match else 'none'})",
        )
    # The craft skills implement PERF-01 and CRAFT-08; they name the terms and
    # never restate the numbers.
    literal = re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s?(?:ms|s)\b")
    craft = PKG / "skills" / "craft-guard"
    for path in [craft / "SKILL.md", *sorted((craft / "references").glob("*.md"))]:
        hits = [
            f"{n}:{m.group(0)}"
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            for m in literal.finditer(line)
        ]
        check(not hits, f"{path.relative_to(ROOT)} restates no duration threshold"
                        + ("" if not hits else f" (found {', '.join(hits)})"))


def validate_registry_split(entries: list[rules_registry.RuleEntry]) -> None:
    """V-4: the registry's own split clause, measured on the real layout."""
    print("\n== Registry split clause (V-4) ==")
    groups = {entry.fields.get("capability-domain", "") for entry in entries}
    check(
        not rules_registry.registry_split_errors(entries),
        f"registry within the single-file limits ({len(entries)} entries <= 30, "
        f"{len(groups)} capability-domain group(s) <= 3), or split",
    )


def validate_external_terms() -> None:
    """V-5: product surfaces carry no outside product, guideline or skill name."""
    print("\n== External-name boundary (V-5) ==")
    config = _read_json(ROOT / "scripts" / "external_terms.json")
    deny = re.compile(
        r"(?<![\w-])(?:" + "|".join(config["deny"]) + r")(?![\w-])", re.I)
    allowed = [re.escape(term) for term in config["allowed_identifiers"]]
    exempt = set(config["exempt_files"])
    paths: set[Path] = set()
    for pattern in config["scope"]:
        paths.update(ROOT.glob(pattern))
    hits: list[str] = []
    for path in sorted(paths):
        rel = path.relative_to(ROOT).as_posix()
        if rel in exempt or set(path.parts) & set(config["exclude_parts"]) or not path.is_file():
            continue
        is_code = path.suffix in config["code_suffixes"]
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if is_code and allowed:
                line = re.sub("|".join(allowed), "", line)
            for match in deny.finditer(line):
                hits.append(f"{rel}:{number}: {match.group(0)}")
    check(not hits, "no external product, guideline or skill name on product surfaces"
                    + ("" if not hits else " (" + "; ".join(hits[:12]) + ")"))


def validate_self_audit(entries: list[rules_registry.RuleEntry]) -> None:
    """V-6: the plugin's own style sheets against A11Y-03/A11Y-02/A11Y-05."""
    print("\n== Own-UI self-audit (V-6) ==")
    ledger_path = PKG / "examples" / "self-audit" / "baseline.json"
    try:
        floors = {
            "text-contrast": rules_registry.threshold(entries, "A11Y-03", "text-contrast").value,
            "nontext-contrast": max(
                rules_registry.threshold(entries, "A11Y-03", "nontext-contrast").value,
                rules_registry.threshold(entries, "A11Y-02", "focus-contrast").value),
            "text-min": rules_registry.threshold(entries, "A11Y-05", "cjk-text-min").value,
        }
    except (KeyError, ValueError) as exc:
        check(False, f"self-audit thresholds readable from the registry: {exc}")
        return
    ledger = self_audit.load_ledger(ledger_path)
    check(bool(ledger.get("viewports")), "self-audit ledger declares the target viewports (RESP-01)")
    new, paid = self_audit.compare(self_audit.audit(ROOT, ledger, floors), ledger)
    check(not new, "own UI meets the registry floors outside the recorded debt"
                   + ("" if not new else " (" + "; ".join(f"{f.key} {f.detail}" for f in new[:8]) + ")"))
    check(not paid, "self-audit debt ledger lists only findings that still fail"
                    + ("" if not paid else " (remove: " + ", ".join(paid[:8]) + ")"))


# G-2 (U-07): each token file and every file that reads it. The shared file
# feeds the Preview shell and the Run Console; the workbench reads a byte copy
# of it (checked by validate_token_copies).
TOKEN_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("shared", "packages/design-playbook/mcp/_shared/tokens.css", tuple(
        f"packages/design-playbook/mcp/{rel}" for rel in (
            "preview/control.css", "preview/control.html", "preview/control.js",
            "preview/control.review.js", "preview/control.react.js",
            "preview/pin_bridge.js", "run_console/app.css", "run_console/app.html",
            "run_console/app.js"))
        + tuple(f"packages/design-playbook-workbench/design_playbook_workbench/web/{name}"
                for name in ("app.css", "app.html", "app.js"))),
)

# Packages that ship their own copy of the shared token file, as (copy path).
TOKEN_COPIES: tuple[str, ...] = (
    "packages/design-playbook-workbench/design_playbook_workbench/web/tokens.css",
)


def validate_token_copies() -> None:
    """U-07: each shipped copy of the shared token file matches it byte for byte."""
    print("\n== Token copies (U-07) ==")
    source = ROOT / "packages/design-playbook/mcp/_shared/tokens.css"
    want = hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None
    drift = [rel for rel in TOKEN_COPIES
             if want is None or not (ROOT / rel).is_file()
             or hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() != want]
    check(not drift, "workbench token copy is byte-identical to the shared file (U-07)"
                     + ("" if not drift else " (" + ", ".join(drift) + ")"))


def validate_media_blocks() -> None:
    """G-4: every surface carries the increased-contrast, forced-colors and reduced-motion blocks."""
    print("\n== Preference blocks (G-4) ==")
    ledger = self_audit.load_ledger(PKG / "examples" / "self-audit" / "baseline.json")
    missing: list[str] = []
    for surface in ledger["surfaces"]:
        sheets = self_audit.surface_sheets(surface)
        absent = [rel for rel in sheets if not (ROOT / rel).is_file()]
        if absent:
            missing.append(f"{surface['name']}:missing-stylesheet")
            continue
        css = "\n".join((ROOT / rel).read_text(encoding="utf-8") for rel in sheets)
        missing += [f"{surface['name']}:{gap}" for gap in self_audit.media_gaps(css)]
    check(not missing, "every surface carries the increased-contrast, forced-colors and "
                       "reduced-motion blocks (G-4)"
                       + ("" if not missing else " (" + "; ".join(missing) + ")"))


def validate_token_contract() -> None:
    """G-2: every --dpb token is set for the light theme and read somewhere."""
    print("\n== Token contract (G-2) ==")
    gaps: list[str] = []
    for name, definitions, consumers in TOKEN_GROUPS:
        source = ROOT / definitions
        if not source.is_file():
            gaps.append(f"{name}:missing:{definitions}")
            continue
        readers = "\n".join((ROOT / rel).read_text(encoding="utf-8")
                            for rel in consumers if (ROOT / rel).is_file())
        gaps += [f"{name}:{gap}" for gap in
                 self_audit.token_gaps(source.read_text(encoding="utf-8"), readers)]
    check(not gaps, "every --dpb token resolves in both themes and is used (G-2)"
                    + ("" if not gaps else " (" + "; ".join(gaps[:12]) + ")"))


# G-6 (U-07): style sheets that must read colour, timing and easing from tokens.
LITERAL_SHEETS: tuple[str, ...] = (
    "packages/design-playbook/mcp/preview/control.css",
    "packages/design-playbook/mcp/run_console/app.css",
    "packages/design-playbook-workbench/design_playbook_workbench/web/app.css",
)
# G-6b: scripts whose injected style text (style.textContent) is scanned the same way.
LITERAL_SCRIPTS: tuple[str, ...] = (
    "packages/design-playbook/mcp/preview/pin_bridge.js",
)


def validate_literal_values() -> None:
    """G-6: bare colour, ms and cubic-bezier literals appear only in tokens.css."""
    print("\n== Literal values (G-6) ==")
    found: list[str] = []
    for rel in LITERAL_SHEETS:
        path = ROOT / rel
        if not path.is_file():
            found.append(f"missing:{rel}")
            continue
        found += [f"{path.name}:{value}"
                  for value in self_audit.literal_values(path.read_text(encoding="utf-8"))]
    for rel in LITERAL_SCRIPTS:
        path = ROOT / rel
        if not path.is_file():
            found.append(f"missing:{rel}")
            continue
        found += [f"{path.name}:{value}" for value in
                  self_audit.literal_values(self_audit.bridge_css(path.read_text(encoding="utf-8")))]
    check(not found, "colour, timing and easing literals live only in tokens.css (G-6)"
                     + ("" if not found else " (" + "; ".join(found[:12]) + ")"))


def validate_vendor_fonts() -> None:
    """G-7: vendor font names appear only in the three font tokens of tokens.css."""
    print("\n== Vendor font names (G-7) ==")
    found: list[str] = []
    for rel in LITERAL_SHEETS + LITERAL_SCRIPTS:
        path = ROOT / rel
        if not path.is_file():
            found.append(f"missing:{rel}")
            continue
        text = path.read_text(encoding="utf-8")
        if rel in LITERAL_SCRIPTS:
            text = self_audit.bridge_css(text)
        found += [f"{path.name}:{name}" for name in self_audit.vendor_fonts(text)]
    check(not found, "vendor font names live only in the font tokens (G-7)"
                     + ("" if not found else " (" + "; ".join(found[:12]) + ")"))


def validate_type_scale(entries: list[rules_registry.RuleEntry]) -> None:
    """G-8: font sizes read only the type-scale tokens, and the tokens meet the text floors."""
    print("\n== Type scale (G-8) ==")
    try:
        latin = rules_registry.threshold(entries, "A11Y-05", "latin-text-min").value
        cjk = rules_registry.threshold(entries, "A11Y-05", "cjk-text-min").value
    except (KeyError, ValueError) as exc:
        check(False, f"type-scale floors readable from the registry: {exc}")
        return
    found: list[str] = []
    for rel in LITERAL_SHEETS + LITERAL_SCRIPTS:
        path = ROOT / rel
        if not path.is_file():
            found.append(f"missing:{rel}")
            continue
        text = path.read_text(encoding="utf-8")
        if rel in LITERAL_SCRIPTS:
            text = self_audit.bridge_css(text)
        found += [f"{path.name}:{value}" for value in self_audit.font_size_literals(text)]
    check(not found, "font sizes read only the type-scale tokens (G-8)"
                     + ("" if not found else " (" + "; ".join(found[:12]) + ")"))
    tokens = ROOT / "packages/design-playbook/mcp/_shared/tokens.css"
    gaps = (self_audit.type_scale_gaps(tokens.read_text(encoding="utf-8"), latin, cjk)
            if tokens.is_file() else [f"missing:{tokens.name}"])
    check(not gaps, "type-scale tokens meet the registry text floors (G-8)"
                    + ("" if not gaps else " (" + "; ".join(gaps) + ")"))


def validate_button_states() -> None:
    """G-9: the workbench base button is neutral and the sheet styles :hover."""
    print("\n== Button states (G-9) ==")
    path = ROOT / LITERAL_SHEETS[2]
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S) if path.is_file() else ""
    base = re.search(r"(?m)^button\s*\{([^}]*)\}", text)
    accent = bool(base and re.search(r"background(?:-color)?\s*:[^;]*(?:--accent|--dpb-accent)", base.group(1)))
    check(base is not None and not accent, "workbench base button is not accent-filled (G-9)")
    check(":hover" in text, "workbench style sheet has a :hover rule (G-9)")


# G-5: elements that take programmatic focus without being controls.
FOCUS_TARGETS: frozenset[str] = frozenset({".dpb-canvas", ".view-heading:focus"})


def validate_focus_outlines() -> None:
    """G-5: `outline: none|0` keeps a replacement style; focus outlines use the focus token."""
    print("\n== Focus outlines (G-5) ==")
    bad = []
    for rel in LITERAL_SHEETS:
        path = ROOT / rel
        if not path.is_file():
            continue
        rules = [(ctx, sel.strip(), body) for ctx, sel, body in self_audit._blocks(path.read_text(encoding="utf-8"))
                 if not sel.strip().startswith("@")]
        for ctx, sel, body in rules:
            if "keyframes" in ctx:
                continue
            body = body.rstrip().rstrip(";") + ";"
            if re.search(r"(?<![\w-])outline\s*:\s*(none|0)\s*(?:;|!)", body):
                own = re.search(r"(?<![\w-])(box-shadow|border(?:-color)?)\s*:", body)
                sibling = any(
                    s.startswith(sel) and re.search(r":focus(?:-visible)?$", s)
                    and re.search(r"(box-shadow|border-color|background)\s*:", b)
                    for _, s, b in rules)
                if not (own or sibling or sel in FOCUS_TARGETS or sel + ":focus" in FOCUS_TARGETS):
                    bad.append(f"{rel}: {sel}")
            if re.search(r":focus(?:-visible)?\b", sel):
                for value in re.findall(r"(?<![\w-])outline(?:-color)?\s*:\s*([^;]+);", body.rstrip(";") + ";"):
                    if re.search(r"var\(|#[0-9a-fA-F]{3,8}\b|rgb", value) and not re.search(
                            r"var\(--(?:dpb-)?focus\)", value):
                        bad.append(f"{rel}: {sel} outline colour")
    check(not bad, "focus outlines keep a replacement style and the focus token (G-5)"
          + (": " + "; ".join(bad[:6]) if bad else ""))


def validate_transition_all() -> None:
    """G-10: transitions name their properties; `all` is banned."""
    print("\n== Transitions (G-10) ==")
    bad = []
    for rel in LITERAL_SHEETS:
        path = ROOT / rel
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S) if path.is_file() else ""
        if re.search(r"transition(?:-property)?\s*:\s*all\b", text):
            bad.append(rel)
    check(not bad, "no style sheet uses transition: all (G-10)")


def validate_surface_shape() -> None:
    """G-13: radii read tokens; blur backdrops carry a reduced-transparency fallback."""
    print("\n== Surface shape (G-13) ==")
    bad = []
    for rel in LITERAL_SHEETS:
        path = ROOT / rel
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S) if path.is_file() else ""
        if re.search(r"border(?:-[a-z]+)*-radius\s*:[^;}]*\d+px", text):
            bad.append(rel + ":radius-literal")
        if "backdrop-filter: blur" in text and not re.search(
                r"prefers-reduced-transparency: reduce\)\s*\{.*backdrop-filter: none", text, flags=re.S):
            bad.append(rel + ":no-reduced-transparency")
    check(not bad, "radii come from tokens and blur backdrops drop under reduced transparency (G-13)"
                   + ("" if not bad else " (" + "; ".join(bad) + ")"))


def validate_motion_limits() -> None:
    """G-11: no animation loops forever; interface motion tokens stay at or under 300ms."""
    print("\n== Motion (G-11) ==")
    looping = []
    for rel in LITERAL_SHEETS:
        path = ROOT / rel
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S) if path.is_file() else ""
        if re.search(r"\binfinite\b", text):
            looping.append(rel)
    bridge = PKG / "mcp" / "preview" / "pin_bridge.js"
    if bridge.is_file() and re.search(r"\binfinite\b", bridge.read_text(encoding="utf-8")):
        looping.append("pin_bridge.js")
    check(not looping, "no animation loops forever (G-11)")
    tokens = (PKG / "mcp" / "_shared" / "tokens.css").read_text(encoding="utf-8")
    slow = [
        name for name, ms in re.findall(r"--dpb-duration-([a-z-]+):\s*(\d+)ms;", tokens)
        if name not in ("flash", "ring") and int(ms) > 300
    ]
    check(not slow, "interface motion tokens stay at or under 300ms (G-11)")
    check("--dpb-ease-spring" not in tokens and "--dpb-ease-out:" in tokens,
          "easing tokens are named for their curve (G-11)")


IMPORTANT_BASELINE = (29, 0, 3)


def validate_important_limits() -> None:
    """G-12: `!important` only goes down, and never inside a breakpoint block."""
    print("\n== Specificity (G-12) ==")
    from self_audit import _blocks
    over, in_breakpoint = [], []
    for rel, limit in zip(LITERAL_SHEETS, IMPORTANT_BASELINE):
        path = ROOT / rel
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        bare = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        if bare.count("!important") > limit:
            over.append(rel)
        for context, selector, body in _blocks(text):
            if "max-width" in context and "!important" in body and not selector.startswith("@"):
                in_breakpoint.append(rel)
    check(not in_breakpoint, "no !important inside a breakpoint block (G-12)")
    check(not over, "!important counts stay at or under the registered baseline (G-12)")


def validate_skill_contracts() -> None:
    print("== Dogfood 004 regression guards ==")




    evaluator = (PKG / "skills" / "ui-evaluator" / "SKILL.md").read_text(encoding="utf-8")
    verdict = section_between(evaluator, "### 4. Verdict", "## Recirculate map")
    check_skill_prose(verdict, "ui-evaluator blocks unattended acceptance", anchor="### 4. Verdict")

    playbook = (PKG / "skills" / "design-playbook" / "SKILL.md").read_text(encoding="utf-8")
    accept = section_between(playbook, "### 5. Accept", "## Recirculate")
    check_skill_prose(
        accept,
        "orchestrator points to the authoritative evaluator verdict",
        extra="explicitly accepted" not in accept,
        anchor="### 5. Accept",
    )

    fill = section_between(playbook, "### 3. Fill", "### 4. Craft")
    check_skill_prose(fill, "fill routes reused-component L5 conflicts back to spec", anchor="### 3. Fill")

    spec_template = (
        PKG / "skills" / "ux-spec" / "references" / "spec-template.md"
    ).read_text(encoding="utf-8")
    l4 = section_between(spec_template, "## L4", "## L5")
    check_skill_prose(l4, "L4 implementation constraints name L5 exceptions", anchor="## L4")

    print("== Outcome-first run contract ==")
    run_contract = section_between(playbook, "## Run contract", "## Steps")
    check_skill_prose(run_contract, "orchestrator names all five run-contract controls", anchor="## Run contract")
    check_skill_prose(run_contract, "orchestrator defines confirmation and stop boundaries", anchor="## Run contract")

    ux_spec = (PKG / "skills" / "ux-spec" / "SKILL.md").read_text(encoding="utf-8")
    # End anchor is the worked-snippet heading, not the old lone `---` rule:
    # spec-schema 2 adds L2/L5 tables whose separator rows are also `---`,
    # and section_between requires the end anchor to be unique in the file.
    l6 = section_between(spec_template, "## L6", "## Worked snippet")
    check_skill_prose(
        f"{l6}\n{ux_spec}",
        "ux-spec binds each success criterion to required evidence",
        extra=bool(l6),
        anchor="## L6",
    )

    run_checks = section_between(evaluator, "### 2. Run checks", "### 3. Emit point-back findings")
    check_skill_prose(
        run_checks,
        "ui-evaluator requires an evidence ledger and blocks missing proof",
        anchor="### 2. Run checks",
    )
    check_skill_prose(run_checks, "ui-evaluator consumes craft registry audit rows", anchor="### 2. Run checks")
    check_skill_prose(verdict, "ui-evaluator pass requires all evidence rows", anchor="### 4. Verdict")


def _join_continuations(ci_lines: list[str]) -> list[tuple[int, str]]:
    r"""Join shell ``\`` line continuations into one logical line per command.

    A trailing backslash keeps the next physical line in the same command, so
    selection flags written on a wrapped line still reach token parsing. Each
    pair carries the first physical line number for messages.
    """
    joined: list[tuple[int, str]] = []
    start = 0
    pending: str | None = None
    for lineno, line in enumerate(ci_lines, start=1):
        text = line.rstrip()
        if pending is None:
            start = lineno
            pending = ""
        else:
            pending += " "
        if text.endswith("\\"):
            pending += text[:-1]
        else:
            pending += text
            joined.append((start, pending))
            pending = None
    if pending is not None:
        joined.append((start, pending))
    return joined


def _ci_command_tokens(raw_line: str) -> list[str]:
    """Split one workflow line into shell tokens, or [] when it is not a command.

    Only a line whose first effective token is an interpreter can register
    coverage or a script invocation, so YAML layout is reduced first: comment
    lines, the ``- `` list marker, and an inline ``run:`` key. Both spellings
    are read — one-line (``run: python3 ...``) and block (``run: |`` with
    indented command lines).
    """
    line = raw_line.strip()
    if not line or line.startswith("#"):
        return []
    line = re.split(r"\s#", line, maxsplit=1)[0].strip()
    if not line:
        return []
    if line.startswith("- "):
        line = line[2:].strip()
    if line.startswith("run:"):
        line = line[len("run:"):].strip()
        if line in ("", "|", "|-", "|+", ">", ">-", ">+"):
            return []
    try:
        return shlex.split(line, comments=False)
    except ValueError:
        return line.split()


_ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_INTERPRETERS = ("python", "python3", "pytest")


def _first_command_token(tokens: list[str]) -> int | None:
    """Index of the first token that is not a leading ``NAME=value`` assignment."""
    for index, token in enumerate(tokens):
        if not _ENV_ASSIGNMENT.match(token):
            return index
    return None


def _normalize_test_path(token: str) -> str:
    """Strip ``./`` so both spellings of tests/<name>.py compare equal."""
    return token[2:] if token.startswith("./") else token


_SELECTION_FLAGS = (
    "-k", "--ignore", "--deselect", "--collect-only", "--co", "--setup-plan",
)


def _line_disables_collection(tokens: list[str]) -> bool:
    """A line that narrows, excludes, or only lists collection cannot vouch for a file."""
    if any(
        token in _SELECTION_FLAGS
        or token.startswith("--ignore=")
        or token.startswith("--deselect=")
        or (token.startswith("-k") and not token.startswith("--"))
        for token in tokens
    ):
        return True
    if "pytest" not in tokens:
        return False
    # `python3 -m pytest` puts the module flag before pytest and is legitimate;
    # a marker filter after pytest can deselect the only test in a file.
    return any(
        token.startswith("-m") and not token.startswith("--")
        for token in tokens[tokens.index("pytest") + 1:]
    )


def _line_covers(tokens: list[str], filename: str) -> bool:
    """Whether one workflow command line runs top-level ``tests/<filename>``."""
    if _line_disables_collection(tokens):
        return False
    first = _first_command_token(tokens)
    if first is None or tokens[first] not in _INTERPRETERS:
        return False
    target = f"tests/{filename}"
    return any(_normalize_test_path(token) == target for token in tokens)


def _script_style_test(tokens: list[str]) -> str | None:
    """The top-level test filename when this line runs it directly as a script."""
    if _line_disables_collection(tokens):
        return None
    first = _first_command_token(tokens)
    if first is None or tokens[first] not in ("python", "python3"):
        return None
    if first + 1 >= len(tokens):
        return None
    path = _normalize_test_path(tokens[first + 1])
    if not path.startswith("tests/"):
        return None
    name = path[len("tests/"):]
    if "/" in name or not name.endswith(".py"):
        return None
    return name


def _step_block(ci_lines: list[str], step: str) -> list[str] | None:
    """The lines of the step named ``step``, up to the next sibling ``- `` item."""
    needle = f"- name: {step}"
    for index, line in enumerate(ci_lines):
        if line.strip() != needle:
            continue
        indent = len(line) - len(line.lstrip())
        block = [line]
        for following in ci_lines[index + 1:]:
            if (
                following.strip().startswith("- ")
                and len(following) - len(following.lstrip()) == indent
            ):
                break
            block.append(following)
        return block
    return None


def _step_covers_tests_dir(block: list[str]) -> bool:
    """Whether the step runs pytest over the tests directory as a whole."""
    saw_pytest = False
    saw_tests_dir = False
    for _, line in _join_continuations(block):
        tokens = _ci_command_tokens(line)
        if not tokens or _line_disables_collection(tokens):
            continue
        first = _first_command_token(tokens)
        if first is None or tokens[first] not in _INTERPRETERS:
            continue
        saw_pytest = saw_pytest or "pytest" in tokens
        saw_tests_dir = saw_tests_dir or any(
            _normalize_test_path(token).rstrip("/") == "tests" for token in tokens
        )
    return saw_pytest and saw_tests_dir


def validate_test_inventory() -> None:
    r"""Every top-level tests/test_*.py file must be registered in ci.yml.

    Support scope: ci.yml is read as shell command tokens, with ``\``
    continuations joined. Step-level ``if:`` conditions and ``env:`` injection
    are not parsed; those spellings are unsupported, so the gate stays
    conservative and would rather report a false failure than pass them.
    """
    print("== CI test inventory (every top-level test file is registered) ==")
    workflow = ROOT / ".github" / "workflows" / "ci.yml"
    if not workflow.is_file():
        # ponytail: 既有无 Git、无 workflow 的局部复制夹具不承担 CI 清单校验。
        if _checks.git_tracked_python_files(ROOT) is None:
            print("  info  CI test inventory check skipped (no git inventory or ci.yml)")
            return
        check(False, "CI test inventory: .github/workflows/ci.yml is missing; restore it")
        return

    ci_lines = workflow.read_text(encoding="utf-8").splitlines()
    command_lines: list[tuple[int, list[str]]] = []
    for lineno, line in _join_continuations(ci_lines):
        tokens = _ci_command_tokens(line)
        if tokens:
            command_lines.append((lineno, tokens))

    for filename, step in sorted(TEST_INVENTORY_EXEMPT.items()):
        block = _step_block(ci_lines, step) if step.strip() else None
        check(
            block is not None and _step_covers_tests_dir(block),
            f"TEST_INVENTORY_EXEMPT[{filename!r}] names an existing CI step "
            f"that runs pytest over the tests directory (current value: {step!r})",
        )

    test_files = sorted((ROOT / "tests").glob("test_*.py"))
    if not test_files:
        if _checks.git_tracked_python_files(ROOT) is None:
            # Nothing to check against and nothing to cover: a true skip.
            print(
                "  info  CI test inventory check skipped "
                "(empty tests/ and no git inventory)"
            )
            return
        # A missing or empty tests/ must not read as "nothing to cover": with a
        # real git inventory the gate would otherwise pass vacuously.
        check(
            False,
            "CI test inventory: tests/ contains test_*.py files "
            "(an empty tests/ would pass the gate vacuously)",
        )
    for test_file in test_files:
        covered = any(
            _line_covers(tokens, test_file.name) for _, tokens in command_lines
        )
        check(
            covered or test_file.name in TEST_INVENTORY_EXEMPT,
            f"{test_file.name} is covered by ci.yml or TEST_INVENTORY_EXEMPT; "
            f"to fix an uncovered file, add `python3 tests/{test_file.name}` or "
            f"`python3 -m pytest tests/{test_file.name} -q` to a CI step, "
            "or name the covering step in the exemption",
        )

    for lineno, tokens in command_lines:
        name = _script_style_test(tokens)
        if name is None:
            continue
        target = ROOT / "tests" / name
        has_entry = target.is_file() and "if __name__" in target.read_text(
            encoding="utf-8", errors="replace",
        )
        check(
            has_entry,
            f"ci.yml:{lineno} runs tests/{name} as a script, so the file needs "
            f"an `if __name__` entry (a pytest-style module would run zero cases; "
            f"use `python3 -m pytest tests/{name} -q` instead)",
        )


def validate_test_executability() -> None:
    print("== Test executability (no tracked test file is unreachable) ==")
    # A tracked test file runs one of two ways: pytest collects it (needs a test_*
    # function) or ci.yml invokes it as a script. A file with neither never runs
    # anywhere and "passes" by being absent — the shape that let the v9 rewrite of
    # test_pin_bridge_frontend ship unverified. This gate bans that state; it does
    # not opine on which of the two mechanisms a given file should use.
    _all_tracked_python = _checks.git_tracked_python_files(ROOT)
    if _all_tracked_python is None:
        print("  info  test-executability gate skipped (no git inventory in this tree)")
    else:
        _ci_yml = ROOT / ".github" / "workflows" / "ci.yml"
        _ci_text = _ci_yml.read_text(encoding="utf-8") if _ci_yml.is_file() else ""
        _unreachable = sorted(
            path
            for path in _all_tracked_python
            if Path(path).name.startswith("test_")
            # fixtures/ is test data, not a suite; showcase ships a node harness.
            and "/fixtures/" not in path
            and not path.startswith("packages/design-playbook/showcase/")
            and path not in _ci_text
            and "def test_" not in (ROOT / path).read_text(encoding="utf-8", errors="replace")
        )
        check(
            not _unreachable,
            "every tracked test file is reachable by pytest or ci.yml"
            + (f" (unreachable: {', '.join(_unreachable)})" if _unreachable else ""),
        )


def validate_ruff() -> None:
    print("== Ruff (tracked Python, issue #78) ==")
    tracked_python = _checks.git_tracked_python_files(ROOT)
    if tracked_python is None:
        print("  info  ruff skipped (no git inventory in this tree)")
    else:
        ruff_errors = _checks.ruff_check_errors(ROOT)
        if ruff_errors:
            for message in ruff_errors:
                check(False, message)
        else:
            check(
                True,
                f"ruff=={_checks.RUFF_VERSION} clean ({len(tracked_python)} files)",
            )


def validate_run_aggregate() -> None:
    print("== Run aggregate (v0.9) ==")
    # Smoke only runs where a dogfood corpus exists. Fixture copies (e.g.
    # tests/test_validate.py: scripts + package + catalogs, no .scratch) are
    # legitimate static-gate inputs, so an absent corpus is a skip, not a FAIL.
    if not any((ROOT / ".scratch").glob("**/dogfood/*/point-back.md")):
        print("  info  no dogfood runs under .scratch - aggregate smoke skipped")
    else:
        try:
            agg_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            agg = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "aggregate_runs.py"), "--top", "5"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                cwd=ROOT, env=agg_env, timeout=180,
            )
            agg_data = json.loads(agg.stdout) if agg.returncode == 0 else None
            if agg_data is None:
                check(False, f"aggregate_runs exited {agg.returncode}: "
                             f"{(agg.stdout + agg.stderr).strip()[-200:]}")
            else:
                total = agg_data.get("runs_total", 0)
                repeat = len(agg_data.get("repeat_blockers", []))
                check(total >= 1, f"aggregate_runs discovers >=1 dogfood run ({total})")
                print(f"  info  runs={total} repeat_blockers={repeat} "
                      f"rollup={agg_data.get('rollup', {}).get('by_result', {})}")
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
            check(False, f"aggregate_runs smoke failed: {exc}")


# Ordered registry: one entry per check, ``(function, inputs, targets)``.
# ``inputs`` names the earlier results the check consumes and ``targets`` names
# the values it binds for later checks, so ``main`` is a runner over this list
# rather than a procedure written by hand. A check that is defined but never
# listed never runs; tests/test_validate.py pins that the two sets match.
CHECKS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("validate_json_manifests", (), ("pj", "mj")),
    ("validate_plugin_layout", (), ()),
    ("validate_bundled_mcp", (), ()),
    ("validate_marketplace_catalog", ("mj",), ()),
    ("validate_codex_manifest", ("pj",), ("claude_version",)),
    ("validate_generated_artifacts", (), ()),
    ("validate_adapter_drift", (), ()),
    ("validate_publish_manifest", ("claude_version",), ("npmj",)),
    ("validate_skill_frontmatter", (), ()),
    ("validate_isolated_evaluator", (), ()),
    ("validate_command_frontmatter", (), ()),
    ("validate_release_identity", ("pj",), ()),
    ("validate_capability_claims", (), ()),
    ("validate_cordis_commands", ("npmj",), ()),
    ("validate_dsh_bundle", ("npmj",), ()),
    ("validate_runtime_surface", (), ("banned",)),
    ("validate_reference_intake", (), ()),
    ("validate_native_routing", (), ()),
    ("validate_registry", ("banned",), ("registry_entries",)),
    ("validate_threshold_sources", ("registry_entries",), ()),
    ("validate_registry_split", ("registry_entries",), ()),
    ("validate_external_terms", (), ()),
    ("validate_self_audit", ("registry_entries",), ()),
    ("validate_token_contract", (), ()),
    ("validate_media_blocks", (), ()),
    ("validate_token_copies", (), ()),
    ("validate_literal_values", (), ()),
    ("validate_vendor_fonts", (), ()),
    ("validate_type_scale", ("registry_entries",), ()),
    ("validate_button_states", (), ()),
    ("validate_focus_outlines", (), ()),
    ("validate_transition_all", (), ()),
    ("validate_surface_shape", (), ()),
    ("validate_motion_limits", (), ()),
    ("validate_important_limits", (), ()),
    ("validate_skill_contracts", (), ()),
    ("validate_test_inventory", (), ()),
    ("validate_test_executability", (), ()),
    ("validate_ruff", (), ()),
    ("validate_run_aggregate", (), ()),
)


def main() -> int:
    """Run every registered check in order and return the exit status."""
    failures.clear()
    bound: dict[str, object] = {}
    for name, inputs, targets in CHECKS:
        result = globals()[name](*(bound[arg] for arg in inputs))
        values = result if len(targets) > 1 else (result,) * len(targets)
        bound.update(zip(targets, values, strict=True))
    print()
    if failures:
        print(f"VALIDATION FAILED: {len(failures)} issue(s)")
        return 1
    print("VALIDATION PASSED")
    return 0


if __name__ == "__main__":
    # The pipe-encoding seam and the package path belong to the process entry
    # point, not to main(): importing this module or calling main() in process
    # must not re-encode the caller's streams or edit its sys.path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "design-playbook"))
    from design_playbook.scripts.stdio_encoding import configure_piped_utf8

    configure_piped_utf8()
    sys.exit(main())
