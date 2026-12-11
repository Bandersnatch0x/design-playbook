# ADR-0042: Multi-platform adapter generator (three-tier fidelity)

Accepted (grilling + two research rounds, 2026-08-28). Extends ADR-0009
(Codex dual-publish) from one hand-maintained sibling manifest to a
generator that renders every platform surface from the canonical
sources.

## Context

The playbook ships natively for Claude Code and, via ADR-0009, Codex.
The user wants installs for the full modern agent matrix (28 agents:
Cursor, OpenCode, GitHub Copilot, Gemini CLI, Windsurf, Qoder, Kiro,
Amp, Trae, Antigravity, ...). Two research rounds
(`.scratch/platform-adapter/research{,2}.md`, snapshots summarized in
the now-local planning file `.agents/specs/2026-08-28-multi-platform-adapter.md`) surveyed
auto-embedded, spec-kit (upstream), ruler, rulesync, vibe-rules,
BMAD-METHOD, ai-rulez, and the Linux Foundation AGENTS.md standard.
Findings: npx is the dominant entry form (4/6 active tools); the two
strongest fidelity strategies are rulesync's per-agent capability flag
matrix and spec-kit's binary skills-vs-prompts tier gate; 22+ agents
natively read AGENTS.md, making it the generic floor. A strict
full-fidelity gate would ship only the two platforms that already
exist, so breadth requires explicit, honest degradation.

## Decision

1. **Generator, not N hand-built directories.**
   `scripts/generate_adapter.py` renders per-platform artifacts from
   the canonical `skills/`, `commands/`, and `mcp/` sources. One rule
   must not fork: hand-editing generated output is prohibited.
2. **Entry form: npm bin shim delegating to Python.**
   `package.json` gains `"bin"`; a small JS shim checks for Python and
   delegates. `npx design-playbook init <platform>` is the primary
   invocation; direct `python scripts/generate_adapter.py` remains
   equivalent.
3. **Three-tier fidelity model** (capability matrix is data, one row
   per agent, tracked in the repo):
   - **Tier 1 — full fidelity:** Claude Code, Codex — skills, commands,
     MCP registration, hooks where supported.
   - **Tier 2 — skills + MCP:** Cursor, Gemini CLI, OpenCode, Windsurf,
     GitHub Copilot — skills rendered into the platform's rules format,
     project-level MCP config where the platform supports it; commands
     degrade to documented prompt equivalents.
   - **Tier 3 — rules floor:** all matrix agents — a generated
     AGENTS.md carrying the orchestrator contract plus an MCP
     installation guide. AGENTS.md is the fallback for any agent
     without a dedicated renderer.
4. **Install-time absent→skip.** The runtime G5/G6 probe-and-skip
   contract extends to install time as a platform-capability gate: MCP
   config is emitted only for platforms with a project-level config
   location. For those platforms the generator creates the config file
   when absent and merge-safely deep-merges into an existing one,
   never removing user keys and failing loud on malformed JSON
   (Windsurf's global-only MCP is documented, never written into user
   global config).
5. **`.codex-plugin/` becomes a generated, committed snapshot.**
   `validate.py` gains a drift gate: regenerate in dry-run and diff
   against committed Tier-1 snapshots; any mismatch fails the gate.
6. **Honest surface disclosure.** The capability matrix (tier, per-
   surface support) is published in the README; degraded surfaces are
   named, never silently dropped.

## Consequences

- The spec (`.agents/specs/2026-08-28-multi-platform-adapter.md`, now local
  planning) contained the platform matrix, artifact map, and slice plan. It
  was the implementation authority for this work.
- `release.py` version-lockstep extends to generated manifests via the
  generator templates, not new hand-edited version sites.
- Adding an agent = adding a matrix row (+ renderer only if it rises
  above Tier 3); removing ADR-0009's hand-maintained status for
  `.codex-plugin/` supersedes that portion of ADR-0009 while keeping
  its dual-publish intent.
- The npm package must keep working when consumers lack Python: the
  shim fails with a clear message; the plugin surfaces for Claude Code
  remain usable without ever running the generator.

## Amendment (2026-09-20, T-040): capability flags retired

The matrix's per-surface flags (rules / commands / mcp_project / hooks /
skills / rules_target) had no production consumer — no renderer, gate, or
CLI ever read them; dispatch is the name-keyed renderer map plus the
AGENTS.md floor fallback. They are removed from `AgentRow`; the tier
encodes the capability class and each renderer documents its own output
surface. The "flag-driven rendering" wording above is superseded by
name/tier/native dispatch. Published agent counts (README ×2, AGENTS.md,
package README) are now derived from the matrix and enforced by a
validate.py gate, closing the hand-bump drift the Zed adapter row
demonstrated (commit 903f6c6 missed the zh README). Decision recorded in
`.agents/specs/2026-09-20-arch-deepening-round6.md` D6.

## Amendment (2026-09-22, product-audit closeout): matrix breadth frozen at 30

The matrix is policy-frozen at its current breadth: 30 rows (2 Tier-1 +
6 Tier-2 + 22 Tier-3), with the `generic` fallback row required to stay.
Adding, removing, or re-tiering a row now requires an explicit revision
decision (a new ADR or a superseding amendment); until then the
`validate.py` breadth-freeze gate fails closed on any row-count change, so a
matrix edit without a decision cannot ship. The Consequences bullet above
("adding an agent = adding a matrix row") remains true mechanically but is no
longer sufficient: the row is necessary, and the revision decision is the
gate. Basis: six product audits (2026-09-21) found engineering flowing into
adapter breadth while the primary journey lacked external evidence —
"adapter breadth does not outrank the primary journey"
([ADR-0043](0043-product-beachhead-and-operator-continuation.md) decision 6),
now enforced as
[ADR-0045](0045-external-evidence-spend-gate.md). Decision recorded in
`.agents/specs/2026-09-22-product-audit-closeout.md`.

## Documentation amendment (2026-09-24)

The spec paths above record the original implementation context. Those personal
planning files are now local and untracked, not public implementation authority.
The current adapter inventory is owned by
[adapter_matrix.py](../../packages/design-playbook/scripts/adapter_matrix.py);
rendering is owned by
[generate_adapter.py](../../packages/design-playbook/scripts/generate_adapter.py)
and its templates. This ADR retains the decisions and freeze boundary.
