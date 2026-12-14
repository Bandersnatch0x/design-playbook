# ADR-0045: External-evidence spend gate until the trial gate is satisfied

Accepted (roundtable verdict A with user preauthorization 「全部按推荐」,
2026-09-22). Implements the capability-freeze recommendation shared by all six
product audits (2026-09-21); tightens, not replaces,
[ADR-0043](0043-product-beachhead-and-operator-continuation.md).

## Context

Six independent audits converged on one structural deficit: external
validation is ≈ 0 (one participant miss, all dogfood runs maintainer-run,
catalog paused), while 27 days of post-baseline releases flowed into work the
roadmap lists as non-goals — adapter breadth, compatibility matrices, and
architecture deepening rounds. ADR-0043 already ruled that "adapter breadth
does not outrank the primary journey"; the audits show the rule was not
binding on effort. The failure mode is specific: coding agents push marginal
engineering cost to near zero, so output drifts toward whatever machines do
cheaply unless a spend gate makes the mainline the only open lane.

## Decision

1. **Until `G-RO-TRIAL-PASS` is satisfied by real external evidence** (per
   `docs/agents/run-console-read-only-trial.md`), no new capability work is
   started in the package: no new skills, commands, gates, rule-registry
   entries, collectors, Console capabilities, or adapter matrix rows.
2. **Agent-side effort is limited to three lanes:** (a) the diagnostic
   export instrument ([ADR-0044](0044-diagnostic-export-contract-v1.md)),
   which makes the trial measurable; (b) repairs that unblock the external
   trial or the trial's evidence path; (c) documentation, drift, and
   positioning normalization. Bug fixes, security-gate repairs, and release
   transactions of already-shipped capability remain in scope — this is a
   spend gate on new capability, not a freeze on correctness.
3. **The gate lifts automatically** when `G-RO-TRIAL-PASS` is satisfied with
   real evidence, and it ends no later than the Day-90 review (about
   2026-11-23), which rules pass / repair / stop against the roadmap
   acceptance floor. An empty exported-evidence set at Day-90 is a valid
   stop result.
4. **Early-stop clause:** if no new unrelated participant enters the
   comprehension check within 30 days of ADR-0044's acceptance, the stop
   review is triggered early rather than awaited.
5. **Adapter breadth is frozen at 30 rows** by the
   [ADR-0042 amendment](0042-multi-platform-adapter-generator.md) of the same
   date; this decision gives that freeze its policy basis.

## Consequences

- The roadmap governance section carries the same rule so the constraint is
  readable from the strategy document, not only from the ADR index.
- Internal roundtable rounds during the gate may only rank candidates drawn
  from these three lanes; a new benchmark scan that proposes capability work
  fails this decision and is recorded as such.
- If the trial resumes and passes, the next capability batch still goes
  through normal decision discipline; lifting the gate re-opens the lane, it
  does not pre-approve anything.

## Amendment (2026-09-24): explicit self-use pause

The maintainer explicitly paused catalog submission and recruitment on
2026-09-24. This preserves the spend
gate and requires explicit resumption during the pause; neither the review
date nor internal dogfood automatically authorizes capability work. The
30-day checkpoint is approximately 2026-10-22, measured from ADR-0044's
2026-09-22 acceptance, not a condition already met on that acceptance date.

## Amendment (2026-09-25): bounded self-use exception

The maintainer explicitly authorized a read-only extension of the existing
run-status entry point: declared change scope to criterion mapping, evidence
gap summaries, and a re-verification proposal that retains every owner
requirement. This is a narrow exception, not satisfaction of the external
trial gate. Snapshot v1, persistent contracts, Console capabilities, and
execution/approval authority are unchanged; no collector or gate is added.
The existing G6 binding check rejects conflicting latest manifest entries
rather than choosing one arbitrarily.

Self-use paired measurement may be prepared, but insufficient real samples
must remain insufficient; deterministic tests cannot establish time savings.
Catalog submission, recruitment, and other new capability work remain paused.

## Amendment (2026-09-26): personal local asset-workbench implementation exception

The maintainer explicitly authorizes implementation and local validation of
one independently distributed, loopback-only asset workbench for a single
personal maintainer. This is an exception to the spend gate, not evidence that
G-RO-TRIAL-PASS has passed and not a reopening of the general capability
lane.

The authorized product boundary is:

- project-scoped local-folder registration with explicit path confirmation,
  plus the project-bound slash entry-point changes needed to select the same
  target when the plugin is installed at project or user scope;
- import, search, immutable asset revisions, explicit cross-project reuse,
  design-system and component maintenance, personal canvas composition,
  design orchestration, archive/delete lifecycle, and backup/restore;
- maintainer-approved repository change proposals with complete diffs,
  baseline hashes, recoverable application, and no automatic commit, push, or
  publication; and
- scoped Agent handoff and result intake, while the maintainer retains target,
  permission, publication, design-decision, and acceptance authority.

Authority remains partitioned. The workbench owns only its project registry,
asset metadata and revisions, canvases, orchestration records, tasks,
proposals, and lifecycle data. Existing baseline, distillation, preview,
evidence, evaluator, and run owners remain authoritative for their current
facts; the workbench may keep source locators and projections or call narrow
typed bridges, but may not create a second verdict, baseline, evidence, or
arbitrary-file authority. Read, write, execute, and model-send grants are
separate and are checked at the operation boundary.

The exception excludes member invitation, team roles, multi-user or real-time
collaboration, LAN or public hosting, cloud accounts or sync, new adapter rows,
general Console expansion, new collectors or gates, catalog submission, and
participant recruitment. It does not authorize a reading-demo site or a
replacement terminal CLI. The existing plugin CLI remains unchanged; the new
surface is a local service with Web UI and the bounded slash integration above.

Authorization to implement is not a completion claim. Delivery requires a
clean installation, all declared positive and negative acceptance paths,
real Windows and CI-platform evidence where platform semantics differ, real
Agent-host journeys rather than protocol mocks, full repository test gates,
and review that confirms the authority partition above. A missing, blocked, or
unrun required path leaves the capability undelivered. Commit, release,
catalog submission, recruitment, and publication still require their normal
separate decisions.

## Amendment (2026-10-03): bounded self-use exception for host-fixture editing

The maintainer explicitly authorized this bounded exception on 2026-10-03.
Implementation and local validation are limited to
`packages/design-playbook/tests/fixtures/visual-edit-host/**` and the
corresponding `packages/design-playbook/tests/preview/**` fixture tests:

- multi-file apply with all-or-nothing semantics;
- multi-file rollback on a failed post-write observation; and
- concurrent-applier rejection where the later applier fails closed.

The exception excludes real host framework/HMR integration, arbitrary external
asset hashing, cross-process crash-recovery guarantees, any plugin-side source
writer, multiplayer/real-time collaboration (still Phase 2), catalog submission,
and recruitment. The plugin gains no source writer; its `writesSource` boundary
remains false.

Authorization to implement is not a completion claim. This fixture-only
exception does not satisfy the external trial gate or authorize release or
publication; the ADR-0045 spend gate otherwise remains in force.

## Amendment (2026-10-03): bounded self-use exception (round 2: declared multi-asset binding and in-fixture crash recovery)

The maintainer explicitly authorized this second bounded exception on 2026-10-03.
Implementation and local validation are limited to
`packages/design-playbook/tests/fixtures/visual-edit-host/**` and the
corresponding `packages/design-playbook/tests/preview/**` fixture tests:

- binding a HOST-DECLARED set of local assets: the host names its asset set,
  every declared local asset participates in review/confirmation binding, and
  a changed, removed, or newly undeclared declared asset makes the pending
  batch stale or refuses the apply; and
- crash recovery inside the fixture: a write interrupted at a defined point
  leaves no partial state, and a restart reclaims or refuses per the existing
  explicit lock rules with an honest diagnostic.

The exception excludes real host framework/HMR integration and any real
project's build pipeline, third-party or CDN asset fetching/crawling, arbitrary
asset discovery, cross-process or OS-level crash guarantees beyond the fixture,
any plugin-side source writer, multiplayer/real-time collaboration (still
Phase 2), catalog submission, and recruitment. The plugin gains no source
writer; its `writesSource` boundary remains false.

Authorization to implement is not a completion claim. This fixture-only
exception does not satisfy the external trial gate or authorize release or
publication; the ADR-0045 spend gate otherwise remains in force.

## Amendment (2026-10-03): bounded self-use exception (round 3: real local host integration, Vite/React dev server)

The maintainer explicitly authorized implementation and local validation against
one named real host outside this repository (`<local-checkout>/opsbench-demo-host`),
on 2026-10-03. The authorized boundary is limited to:

- the plugin's existing read-only live-route Preview against that host's real
  Vite/React dev server;
- a host-side adapter, a HOST-DECLARED asset map, and real evidence placed ONLY
  under that host's `.scratch/visual-edit-host-real/`; and
- host-side source writes strictly limited to files named in that host's
  declared asset map, only after the existing hash-bound confirmation, starting
  with `src/App.css`.

The exclusions are: installing the design-playbook plugin into the host,
fabricating `.scratch` evidence, any commit or publish in the host, writes to
files outside the declared asset map, git operations in the host, CI/macOS
claims, and multiplayer/real-time collaboration (still Phase 2).

The plugin gains no source writer; `writesSource` stays false and the G5 boundary
is unchanged. Authorization to implement is NOT a completion claim. This is
one real host on one machine, not proof of arbitrary frameworks, other bundlers,
or other platforms; the ADR-0045 spend gate otherwise remains in force.


## Amendment (2026-10-03): bounded self-use exception (F2: Next.js host bridge proof)

The maintainer explicitly authorized this bounded F2 exception on 2026-10-03.
Implementation and local validation are limited to the named real host
`<local-checkout>/moemail`, using its Next.js dev server rather than
the previously exercised Vite host. The authorized boundary is:

- the plugin's existing read-only live-route Preview against that host;
- a host-side adapter, a HOST-DECLARED asset map, and genuine local evidence
  under that host's `.scratch/visual-edit-host-next/` only; all new host files
  remain within that directory; and
- host-side source writes strictly limited to declared files after the existing
  hash-bound confirmation, with one minimal property edit and restoration of
  the original bytes; temporary bridge integration uses declared existing
  configuration or layout files and is also restored.

The exclusions are: plugin installation into the host, fabricated evidence,
any commit or publish in the host, git operations in the host, writes outside
the declared asset map, changes to the host's `package.json`, and CI/macOS
claims. This does not authorize any plugin version, release, or publication
change, new skills or commands, cloud or telemetry services, or a second
state machine.

The plugin gains no source writer; `writesSource` stays false and the G5
boundary is unchanged. Authorization is NOT a completion claim. This is a
bounded proof on one Next.js host on one machine, not a claim of support for
all frameworks, bundlers, or platforms, and it does not satisfy the external
trial gate. The ADR-0045 spend gate otherwise remains in force.

## Amendment (2026-10-06): bounded self-use exception for the preview control-shell rework

The maintainer explicitly authorized, on 2026-10-06, a bounded rework of the
Preview control shell's button and mode surface. This is a rework of an
already-shipped surface, not a new capability, and it is authorized as an
exception to the spend gate rather than as evidence that `G-RO-TRIAL-PASS` has
passed.

The authorized boundary is:

- the Preview control-shell surface only: `mcp/preview/control.html`,
  `control.css`, `control.js`, `control.review.js`, `control.react.js`,
  `i18n.py`, and the preview tests that pin that surface;
- a pipeline of: consolidate two independent reviews of the current button and
  mode surface; produce a complete page design (layout, interaction, and every
  state) with the Stitch design tool invoked by the designated agent; pull the
  design artifacts local; subject the design to two further independent
  reviews; and implement only after those reviews pass;
- no release, tag, publish, catalog submission, or recruitment.

The exclusions are: any new skill, command, gate, collector, or adapter row
(including new Stitch-related capability in the package); any second source of
preview or review authority; any change to the ADR-0008 feedback-floor
semantics; any new MCP server or runtime shipped in the package; any change to
the G5 boundary or to the read-only live-route contract; Console, workbench, and
evidence surfaces; and any work outside the files listed above.

The plugin gains no source writer; `writesSource` stays false and the G5
boundary is unchanged. Authorization to design and implement is NOT a completion
claim: delivery requires both design reviews to pass, the full repository gates
to be green, and the existing test assertions to remain unweakened. This bounded
exception does not satisfy the external trial gate, and the ADR-0045 spend gate
otherwise remains in force.

## Amendment (2026-10-07): scope extension for the sandbox shortcut allowlist

The maintainer authorized, on 2026-10-07, extending the file list of the
2026-10-06 amendment by exactly one file: `mcp/preview/pin_bridge.py`, and within
it only the frame-side key allowlist (`FRAME_PASS_KEYS`) that decides which of
the parent's shortcuts are forwarded across the sandbox boundary.

Rationale: the reviewed work remapped the Select tool to `A` in the parent. The
frame-side allowlist was never updated, so `A` works with focus in the parent and
not with focus inside the sandboxed prototype - the reviewers reproduced the
split both times. The split cannot be closed from the parent side, because the
child's filter drops the key before the parent ever sees it.

Everything else in the 2026-10-06 amendment is unchanged: the same exclusions,
the same invariants (`writesSource` false, G5 intact, the ADR-0008 floor exact,
a single readiness owner, no new skills, commands, gates, collectors, adapter
rows, MCP servers or runtimes), and no release, tag, publish, catalog submission
or recruitment. Authorization is not a completion claim.

### Additional accepted field (2026-10-07): `inlineStyle` in selection snapshots

A second pi session held this path concurrently and, before ownership was yielded
and the paths frozen, added an `inlineStyle` field to the selection snapshot the
bridge sends for each selected element in `pin_bridge.py`. That is a second field
in the same border file, beyond the key allowlist named above.

The maintainer accepted it on 2026-10-07 rather than reverting, because that
session's reconnect fix depends on it: the child applies a style before sending
its acknowledgment, and when the acknowledgment is lost the parent has no pending
edit record, so on reconnect the child reports `31px -> 31px` and the existing
no-op filter discards the edit. The snapshot must therefore carry the element's
inline style so the parent can recover the original value.

The boundary is unchanged in kind: still `mcp/preview/` only, still no new skill,
command, gate, collector, adapter row, MCP server or runtime, still `writesSource`
false and G5 intact, still no release or publication. The field was authored by a
concurrent session whose work is uncommitted and unverified at suite level; it
carries no acceptance claim of its own and must still pass independent review on
the merged tree.

## Amendment (2026-10-08): scope extension for the anchor parser

The maintainer authorized, on 2026-10-08, extending the file list of the
2026-10-08 edit-only amendment by exactly one file: `mcp/preview/review_session.py`,
and within it only `_parse_anchors` and the `do_POST` branch that handles its
failure.

Rationale. The amended ADR-0008 floor states that every supplied anchor needs a
non-empty selector and comment. `_parse_anchors` silently dropped an item whose
selector was empty, so the anchor never reached the floor and a round carrying
valid feedback or an effective visual edit confirmed anyway. An independent
review found this by crafting a real POST. This extension exists to make that
path fail closed, and for nothing else.

Boundary. Only these are authorized: raising `AnchorParseError` instead of
returning a shorter list, and refusing the round before the one-time token is
spent so a malformed submission cannot burn a reviewer's session. The parser
must still retain an anchor that has a selector and an empty comment, because
that is a supplied but incomplete anchor and the floor is what reports it.

Exclusions. No new skill, command, gate, collector, adapter row, MCP server or
runtime. No change to G5 token semantics, first-decision-wins, the ADR-0008
floor itself, `writesSource`, Console or evidence surfaces, or any other
function in `review_session.py`. No release, tag, publish, catalog submission or
recruitment. Authorization is not a completion claim.

## Amendment (2026-10-08): edit-only submission and one rail action

The maintainer explicitly requested that effective visual edits can be submitted
without annotations, that submission buttons remain clickable, and that the
three competing actions in the right rail be consolidated. This authorizes the
control-shell work plus the existing Preview integrity/transaction/visual-batch
modules and their preview tests solely to implement the amended ADR-0008 floor.
It supersedes the earlier requirement to preserve the old feedback-only trigger
for this bounded change; supplied anchors must still all be complete.

No new skill, command, gate, collector, adapter, server, or runtime is authorized.
G5, source/route/hash binding, first-decision-wins, and `writesSource: false` remain
unchanged. Console and evidence surfaces and unrelated shared-tree work remain
excluded. No version bump, push, tag, publish, catalog submission, recruitment,
or external-trial pass is authorized. Authorization is not a completion claim.

### Push authorization (2026-10-08): the feature branch only

The exclusion above says no push is authorized by this exception. The maintainer
separately authorized, on 2026-10-08, pushing this round's work to the feature
branch `feat/preview-control-shell-consolidation` on `origin`. The authorization
is limited to that branch and the commits it carries.

It does not authorize a push to `main`, a tag, a release, a catalog submission or
recruitment, and it does not move the `stable main` invariant: `origin/main` stays
on the commit that matches the latest formal release, and the unreleased work waits
on the branch for review. Pushing a branch is not a completion claim and not
evidence that the work passed any gate beyond the ones recorded above.

### Follow-on (2026-10-08): the rail action is removed, not merely consolidated

The consolidation above first reduced three rail actions to one. An independent
evaluation then found that the surviving rail action was unsafe rather than
merely redundant: it shared `name="choice"` and the confirm value with the header
button while its label promised a submission, so a reviewer who wrote critical
feedback and clicked it approved the round. The maintainer's instruction to
consolidate covers removing that control; the header becomes the only decision
surface and the rail footer becomes a readiness line that names the action.

This extends the same amendment rather than creating a new one, and the ADR-0008
text is corrected in the same change because it still described the removed rail
action. No other boundary moves: the authorized files, the exclusions and the
invariants listed above are unchanged, and authorization is still not a
completion claim.

## Amendment (2026-10-08): scope extension for the transaction floor verdict

The maintainer authorized, on 2026-10-08, extending the file list of the
2026-10-06 amendment by exactly one file: `mcp/preview/transaction.py`, and within
it only the extraction of the floor, skip and timeout decision out of `_run_locked`
into a new `_floor_verdict`.

Rationale. An audit measured `_run_locked` at 146 lines and 29 branches at the
audit revision and named the four-way decision at its centre as the one part worth
extracting, because the rest of the function is linear and readable. That decision
is the ADR-0008 floor applied to a single submission, and it is the part a reader
most needs to find by name rather than by reading a branch chain.

Boundary. Only these are authorized: adding `_floor_verdict`, and replacing the
in-line `if/elif` chain with a call to it. The helper takes the facts the caller
has already decided (rejected, timed out, skip) rather than re-deriving them, so
there remains exactly one derivation of each and the helper is a pure function of
decided facts. The four outcomes, their order and their exact strings are
unchanged.

Exclusions. No new skill, command, gate, collector, adapter row, MCP server or
runtime. No change to G5 token semantics, first-decision-wins, the ADR-0008 floor
itself, `writesSource`, Console or evidence surfaces, or any other function in
`transaction.py`. No release, tag, publish, catalog submission or recruitment.
Authorization is not a completion claim.

Boundary correction (2026-10-08, same day). The exclusions above say "no other
function in `transaction.py`", and a later change in this same bounded effort did
add cases to `transaction.self_check_floor`, which is another function. An
independent review flagged the conflict. The earlier edit-only amendment
authorizes the existing Preview modules "solely to implement the amended ADR-0008
floor", which is what those cases do, so the change is covered; this paragraph
records which of the two statements governs rather than leaving them to conflict.
The authorization is additive and limited to the case list: `self_check_floor`
asserts the floor, it does not implement it, and no other function in
`transaction.py` is opened by this correction.

Evidence. A differential check ran the pre-extraction decision block, taken
verbatim from the previous revision, against `_floor_verdict` over 480
combinations of the six inputs: zero mismatches. `transaction.self_check_floor()`
passes, and the transaction, integrity and visual-batch modules pass 80 tests with
19 subtests. `validate.py` exits 0 with `repeat_blockers=0`.

## Follow-on (2026-10-09): the visual-editing capability has its own ADR

An independent audit found that the visual-editing surface delivered on the
`feat/preview-control-shell-consolidation` branch was authorized by amendments
written inside the same commits that added it, and that a presence client
shipped in the explicitly excluded multiplayer scope. The capability set is now
recorded, and the collaboration part removed, in
[ADR-0047](0047-preview-visual-editing-capability.md). This pointer changes no
boundary above; the exclusions here remain in force and the ADR-0045 spend gate
otherwise remains in force.

## Follow-on (2026-10-10): staged UI-runtime migration has its own ADR

The plan to move the plugin's own surfaces onto one shared component layer is
staged and authorized stage by stage in
[ADR-0048](0048-staged-ui-runtime-migration.md). Its acceptance opens only the
specification prerequisites (Stage S): the listed registry entries, the
`threshold` field and the registry-level checks. Every later stage needs its
own dated amendment there. This pointer changes no boundary above, and the
ADR-0045 spend gate otherwise remains in force.

## Amendment (2026-10-25): bounded self-use exception for a macOS CI leg

The maintainer explicitly authorized, on 2026-10-25, a bounded exception that
adds one macOS leg to the existing browser-matrix job in
`.github/workflows/ci.yml`. This is test-infrastructure hardening of an
already-authorized surface, not a new capability. The authorized boundary is:

- one additional matrix entry in the CI browser job only, running the same
  pytest selections the Windows and ubuntu legs already run;
- the Chromium install path already documented in the workflow
  (ticket-06 default, with the documented fallback when macOS needs system
  dependencies);
- the locale chain pinned to `zh_CN.UTF-8` on the new leg, matching the
  existing `ui_locale.py` LANG resolution chain that the narrow-viewport
  assertions depend on.

The exclusions are: no release, tag, publish, catalog submission or
recruitment; no change to the release workflows' publish semantics; no new
runner image claims beyond macOS; no claim of cross-platform support for the
plugin's product surface; no new capability declaration of any kind. A red
macOS leg is treated like any CI failure: diagnose first, never widen an
assertion to pass.

Authorization is NOT a completion claim. This is one CI leg on one hosted
runner, not evidence that the plugin is validated on macOS, and it does not
satisfy the external trial gate. The ADR-0045 spend gate otherwise remains in
force.

## Amendment (2026-11-02): bounded architecture-deepening round over shipped surfaces

The maintainer explicitly authorized, on 2026-11-02, a bounded
architecture-deepening round. It restructures modules that already ship; it
adds no capability, no gate, no registry entry and no adapter row. It is an
exception to the spend gate, not evidence that `G-RO-TRIAL-PASS` has passed and
not a reopening of the general capability lane.

The authorized boundary is four changes, each delivered on its own feature
branch behind its own pull request, and each an equivalent restructuring: the
observable behaviour, the error strings, the ordering and the stored shapes are
unchanged unless a sentence below says otherwise.

- **Preview transaction surface.** `mcp/preview/transaction.py` absorbs
  `entry_io.py` and `preview_request.py` back into the module that owns the
  transaction. Both pass-through modules are deleted, together with the
  `test_transaction_module_surface.py` assertion that pins their existence. The
  `atomic_write` primitive those modules carried, which `locking.py` also uses,
  moves into `locking.py` so the import direction stays one-way.
- **Preview contract vocabulary and net-effect mirror.**
  `scripts/generate_visual_contract.py` keeps `mcp/preview/visual_batch.py` as
  the single owner of the values the client reads, and stops emitting the six
  server-only constants no client reads. Separately, the client-side net-effect decision
  in `mcp/preview/control.review.js` gains a node-harness comparison against the
  server-side decision in `visual_batch.py`. Where the two disagree on case
  folding, the client's behaviour governs and the server changes to match,
  because the client's decision is what a reviewer sees.
- **Run-snapshot shape owner and repair-packet lockstep.**
  `mcp/run_console/snapshot_v1.schema.json` becomes the single owner of the
  seven-part snapshot shape, and the client's list of those parts is generated
  from it. The repair-packet lockstep gains an object comparison through the
  existing node harness, and the `_next_action_field` divergence between
  `mcp/run_console/repair_packet.py` and `mcp/run_console/app.js` is closed.
- **Workbench mutation gate and response envelope.** The six workbench mutation
  steps move behind one module in
  `packages/design-playbook-workbench/design_playbook_workbench/`, whose
  interface takes the operation, the kind, a row loader and an apply callback;
  replay, authorization, load verification, counter comparison, transaction and
  record stay behind that seam. The workbench server's route table and its
  response envelope each get a single owner. No counter enforcement is added,
  and the client-side route derivation is explicitly out of scope.

The exclusions are: no new skill, command, gate, collector, registry entry,
adapter row, MCP server or runtime; no Stage R or Stage W runtime migration
(ADR-0048); no counter enforcement, which stays a separate undelivered ticket;
no release, tag, publish, catalog submission or recruitment; no change to the
Content-Security-Policy surfaces, to the ADR-0008 feedback-floor semantics, or
to the `writesSource: false` boundary; no change to the workbench distribution
boundary or to its loopback threat model; and no work outside the files named
above and the tests that pin them.

**Amendment (2026-11-04, T-127 — work-request counter enforcement).**
Maintainer-authorized with the architecture follow-up batch. `work_requests`
writes now compare the request counter through the one mutation gate:
`consent`, `cancel`, `retry`, `reject`, `claim`, `heartbeat`, `submit_result`
and `fail_attempt` require the caller's `expectedCounter` and refuse a stale
or absent one. The workbench client reads the current row before acting, so
an agent write between render and click is a conflict rather than a lost
update. The Agent client reads the counter through its request-bound
capability without requiring the `read-context` grant: the counter is
concurrency metadata, while `read-context` gates the context payload.
Proposals have no counter column; the payload digest is their
concurrency unit, recorded in `CONTEXT.md`. Project archives and context
selections keep `require_counter=False`: the former takes no client counter,
the latter carries the canvas counter, and both stay outside this amendment.
This lifts the "no counter enforcement" exclusion for work-request rows only;
every other exclusion above stays in force. No release, tag, or publish is
authorized by this amendment.

The plugin gains no source writer; `writesSource` stays false and the G5
boundary is unchanged. Authorization to implement is NOT a completion claim:
delivery requires every change to pass the full repository gates — the three
quick scripts, the full non-browser suite, the browser matrix, the drift and
parity checks, and a baseline run on `main` to compare against — and requires
the existing assertions to remain unweakened. This bounded exception does not
satisfy the external trial gate, and the ADR-0045 spend gate otherwise remains
in force.

## Amendment (2026-11-06): the research backlog is authorized

The maintainer authorized the remaining work items in the 2026-11-05 ecosystem
research by an explicit "authorize everything" decision. This amendment names
that scope so later work does not have to relitigate it item by item. It
reopens the clauses the earlier record held shut, and only for the items named
here:

- **Edit-time hook (S1).** A provider-native hook surface may be added for
  Tier-1 hosts, so declared machine-checkable rules can fire on edit instead of
  relying on the agent remembering to run them. Hosts without a hook event keep
  the skill-side path.
- **Agent Plugins generation face (S4) and adapter lifecycle state (S7).**
  Adapter breadth reopens to the extent of adding a generated Agent Plugins
  manifest from the existing matrix and recording per-row lifecycle
  (`active`, `deprecated`, `rebranded`, `dead`) with successors. It does not
  justify new adapters for products that no longer exist; rows are marked, not
  multiplied.
- **Distribution (I12).** Package landing points and marketplace entry points
  may be prepared, including a `.agents/skills` default landing point and a
  second marketplace layout. Public submission and publication stay a concrete
  external step: the maintainer sees the exact artifact before it is pushed to
  a public catalog.
- **Declaration-to-render closure (S5, S8).** The baseline verifier may enter a
  gate and emit stable finding codes, and rendered computed values may be
  probed against declared scales.
- **Pipeline machine artifacts (I3, I4).** The Fill stage may gain a machine
  artifact, and decision reports and the reference contract may gain
  gate-consumed structure.
- **Review independence and repair evidence (I7, I8, I9, I10).** Review may run
  isolated from the producing session, repair claims may require paired
  before/after evidence, coverage enumeration may precede acceptance, and
  skip-excuse tables may name the blocked-not-passed consequence.
- **Context budget (I11).** The registry split clause may be revisited, which
  supersedes the earlier recorded reading that the clause could never trigger.
  Implemented 2026-11-07 (T-154): entries are split by ID prefix into
  per-family part files under `rules/` while `rules.md` stays the index
  carrying the global entry order. ID prefixes are physical part names, not
  capability-domain groups, so the >30-entry / >3-domain trigger and every
  rule's D4 domain are unchanged; the clause now measures the loaded layout.

Authorization to implement is not a completion claim. Every item still lands
through its own ticket with the full repository gates, unweakened assertions,
and a two-axis review. The spend gate above otherwise remains in force, and no
item here changes the preview floor, the evidence binding rule, or the
confirmation authority.

## Amendment (2026-11-07): repaired-blocker evidence enforcement

The maintainer authorized the remaining research backlog on 2026-11-06, which
names repair claims requiring paired before/after evidence (I8). This amendment
records the resulting acceptance semantics so later work does not relitigate
them item by item:

> Complete acceptance derives proof obligations from each uniquely closed
> blocking finding. A finding names its declared L6 criteria; unknown
> association or proof type is blocked, never an implicit legacy exemption.
> Visible-state repairs require a named before/after pair belonging to that
> closure; other proof types retain their declared retest obligations and do
> not require screenshots. Evidence references share the existing G6 binding
> and captured-file-integrity owner. Declared hashes must match captured bytes;
> required repair pairs must carry hashes. Unchanged image bytes establish
> insufficient visual change evidence, not functional failure; changed bytes do
> not establish criterion success. Explicit legacy and selective validation
> retain structural scope. The finding `criteria:` field and precise nonvisual
> proof tokens are part of this amendment, not retroactive claims about older
> reports.

The amendment adds no capture type, no manifest protocol, and no second
integrity authority. Authorization to implement is not a completion claim:
delivery still requires the ticket's full repository gates, unweakened
assertions, and a two-axis review.

## Amendment (2026-12-04): 多场景 Preview 具名例外

维护者已明确批准启动多场景 Preview，并委托按推荐路径完成实施决策。
[ADR-0051](0051-multiscene-preview.md) 单独记录该能力的范围、排除项和验收边界。
它只扩展既有 Preview 的场景集合、激活、批注、覆盖和修改重审契约，
明确记录新集合协议对 G5 的增量条件，不修改 ADR-0008 feedback floor。
本例外不整体解除本 ADR、ADR-0047 或 ADR-0048 的冻结，不扩展独立的
资产列表试点或开放完整 Console/Workbench 迁移，不授予任何 Git 发布动作。
授权不等于实现或验收通过；独立前置评审及功能验收仍未完成。

## Release authorization

The gate above requires a separate maintainer decision for each release. The
record below is that decision; `scripts/release.py` reads exactly one fenced
block and refuses the tag when it is missing, malformed, or names another tag.

```release-authorization
{
  "tag": "v0.25.10",
  "decision": "approved",
  "authority": "maintainer",
  "reason": "Patch release by the maintainer's 2026-12-10 decision to publish v0.25.10, after an explicit choice of this version number over a minor bump. It carries 32 commits that landed on main after v0.25.9 without a release, which left main's installable inventory ahead of the published one in breach of ADR-0015; this release is the catch-up that makes them agree again, and it does not claim those commits were previously shipped. Content: six rule-registry entries (STATE-05..09 run states, CRAFT-12 template-default signals), SEC-01 v3 caller-boundary signals, I18N-01 v2, the multi-scene Preview collection review authorized separately by ADR-0051, the workbench operator workspace with seven state-integrity fixes, a governance requirement that a machine-enforced rule record perturbation and stability, CI gates for orphaned and deselected tests, and documentation corrections. No command, skill, or MCP server is added or removed. Known limits carried forward: ADR-0051's macOS browser leg, real screen reader, real network loss, real keyboard journeys, and WSL/Linux remain unverified. Public catalog submission remains paused.",
  "contentSha256": "beff7eecb0ca8196ade4e7778ce9a9f5ce9e79349449114e7a3dbf7643dbe470"
}
```

The record binds to `contentSha256`: SHA-256 over HEAD's tracked entries with
this ADR excluded, so the approval names the exact tree it authorizes. A change
to any tracked file other than this ADR invalidates the binding until a new
decision is recorded.

## Amendment (2026-12-08): 运行态词汇的有界例外

维护者于 2026-12-08 明确授权本例外：规则注册表新增四条运行态条目
（STATE-05 运行进度绑定、STATE-06 审批面要素、STATE-07 暂停与恢复连续性、
STATE-08 终态如实呈现），并为承载 agent 运行的面板在 ux-spec 中增加运行态矩阵。
依据是规格 `2026-12-08-agent-run-states.md` 记录的两项事实：既有规则只覆盖
pending / 空数据 / 失败 / 瞬时提示，五态矩阵只覆盖 initial / loading / success /
failure / empty；审批、暂停恢复与终态区分没有可判据的登记面。范围限于一处规则部件
（`references/rules/state.md`）、其索引 order 行、ux-spec 的 SKILL 与模板、
evaluator 的取证指引，以及相应测试与文档记录。非目标：不改 runtime、Console、
Preview schema 或任何 MCP 工具；不做审批组件库；不改 STATE-01…04 的语义与阈值；
不引入外部协议名或其术语原文；不为规则新增自动检测脚本；不触碰 T-171 冻结字节、
发布流程与 Workbench 迁移边界。本例外不整体解除
本 ADR 的支出闸门；授权不等于实现或验收通过，交付仍需该票的完整仓库门禁与两轴评审。

## Amendment (2026-12-09): 流式播报与本地化信号的有界例外

维护者于 2026-12-09 明确指示落地 `2026-12-09.md` 的 Top 1 与 Top 3。
`.agents/research/ui-ai-radar/2026-12-09.md` §6.1 记录的三项只读自检全部翻红，提供了本机 A 级证据。
授权范围仅限：
1. 在 `references/rules/state.md` 新增一条流式内容区播报节奏条目，并同步 `rules.md` 的 order 行。
2. 将 `references/rules/i18n.md` 的 I18N-01 升至 v2，补入书写方向、物理属性与膨胀阈值三类信号。
3. 修改承载这两条规则的测试与文档记录。

非目标：不改 CRAFT-08 的语义与版本；不改 STATE-01…08；不改 runtime、Console、Preview schema 或任何 MCP 工具；不引入外部协议名或其术语原文；不为规则新增自动检测脚本；不触碰 T-171 冻结字节、发布流程与 Workbench 迁移边界。
本例外不整体解除本 ADR 的支出闸门；授权不等于实现或验收通过，交付仍需完整仓库门禁与两轴评审。

## Day-90 review (2026-12-09, ruling issued 16 days after the nominal date)

The Day-90 review required by Decision 3 is recorded here. Verdict: **stop**.

The exported-evidence set is empty: no trial-export subtree exists, no
authorized participant has been recruited under the remediated protocol since
the single recorded miss, and `G-RO-TRIAL-PASS` remains NOT SATISFIED. Every
item of the roadmap acceptance floor stands at zero measured, not at a partial
sample. Decision 3 names this outcome explicitly: an empty exported-evidence set
at Day-90 is a valid stop result.

What stops: the external-acceptance direction — Console promotion, Role
attestation unlock, public beta, catalog submission, and recruitment — and new
capability proposals justified by awaiting external evidence. Empty evidence is
a conclusion, not a pending item.

What continues: the three lanes of Decision 2, bug fixes, security-gate repairs,
release transactions of shipped capability, and maintainer self-use.

What changes: the gate is no longer in force as a standing freeze. Further
capability work goes through normal decision discipline, as the Consequences
section already states — lifting the gate re-opens the lane, it does not
pre-approve anything. The twenty-one dated exceptions recorded above stay as
history; they are not renewed by this section.

Evidence for this ruling: `.agents/research/ui-ai-radar/2026-12-09-day-90-review.md`.

## Amendment (2026-12-14): bounded actionability and lifecycle evidence

The maintainer authorizes two rule-text changes, limited to the first-party UX
rule registry and its index: register `ACT-01` as an advisory protocol check for
presented-control actionability, and extend `STATE-09`'s `check-inputs` and
`signals-rendered` to cover a controlled fixture and the five completion,
interruption, incomplete-output, error, and retry conditions, with announcement
counts and content recorded per condition. `STATE-09` advances from `@1` to `@2`;
previously recorded run artifacts remain historical and unchanged.

This amendment authorizes no new runtime, script, detector, or machine-enforced
promotion, and changes no verdict or severity semantics. It is reversible by
removing the `ACT-01` entry and reverting the `STATE-09` text and version. The
assessment and supporting proposal are recorded in
`.agents/research/ui-ai-radar/2026-12-14-rule-change-plan-assessment.md`,
`.agents/research/ui-ai-radar/2026-12-12-state09-lifecycle-proposal.md`, and
`.agents/research/ui-ai-radar/2026-12-12-vre-fixture-experiment.md`. No
`release-authorization` is granted by this amendment.
