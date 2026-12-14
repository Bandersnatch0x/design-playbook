<!-- Rule-registry part, located by ../rules.md -->

## STATE-01 — Pending feedback

```yaml
id: STATE-01
version: 2
title: Pending feedback
statement: Asynchronous triggers and data-loading regions present pending feedback that names the operation while it runs (observable); a silent trigger or a bare anonymous spinner leaves users guessing whether the action registered and whether waiting is safe (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the surface contains asynchronous triggers or data-loading regions (form submits, fetch-driven lists, uploads)
applicability-not-applicable: planning-only run, or every visible operation completes synchronously within the interaction (observable reason required)
applicability-blocked: pending states cannot be reached or captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered pending states per asynchronous path; source request and state handling that gates the pending branch
signals-rendered: an asynchronous trigger with no visible pending feedback; a pending region that does not name what is loading or processing (a page-wide bare spinner covering one field's request)
signals-source: request handling with no pending branch bound to a rendered region; a pending flag consumed by nothing visible
evidence-layers: rendered>=1, source>=1
evidence-method: expert-review
severity-default: S2 / fact
exceptions: operations that complete and surface their result within a single frame on the audited device (the pending state would only flash); background prefetch not tied to a visible user task
false-positives: progress already carried by a dedicated inline region that names the operation; a verified baseline prescribing silent local mutations
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: bind each asynchronous path to a pending region that names the operation, keep it scoped to the region it concerns, and resolve it deterministically into the result or failure state (PERF-01 covers the pacing of the feedback itself)
related: PERF-01@2
history: 1 | 2026-09-19 | docs | initial registry registration, benchmark-informed state-completeness entry in first-party wording; 2 | 2026-10-10 | docs | authority recalibrated to usability-heuristic: a usability convention, neither taste nor a measured threshold
```

## STATE-02 — Zero-data presentation

```yaml
id: STATE-02
version: 2
title: Zero-data presentation
statement: Data-fed collection surfaces declare what users see when the list is empty on first load and after filtering (observable); a blank region forces users to guess whether data is still loading, absent, or broken, and hides the next action (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the surface contains a collection or list display fed by data
applicability-not-applicable: planning-only run, or no data-fed collection display in the audited scope (observable reason required)
applicability-blocked: empty states cannot be reached or captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered first-load-empty and filtered-empty presentations; source empty-branch handling for the collection's data source
signals-rendered: the collection region renders with no content and no hint while its data is empty; an empty presentation that offers no next action or explanation
signals-source: empty-result branches that render no region content; a data source with an empty path unhandled in the UI layer
evidence-layers: rendered>=1, source>=1
evidence-method: expert-review
severity-default: S2 / fact
exceptions: create-first surfaces whose documented initial state is intentionally the empty canvas itself; the empty presentation is the specified product behavior (spec or verified baseline)
false-positives: a populated skeleton resolving within the declared loading flow (judged under STATE-01, not here)
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: give every data-fed collection an explicit empty presentation that says what the region is for and offers the next action, visually distinct from the pending presentation (STATE-01) and from failure feedback (STATE-03)
related: STATE-01@2, STATE-03@2
history: 1 | 2026-09-19 | docs | initial registry registration, benchmark-informed state-completeness entry in first-party wording; 2 | 2026-10-10 | docs | authority recalibrated to usability-heuristic: a usability convention, neither taste nor a measured threshold
```

## STATE-03 — Failure feedback

```yaml
id: STATE-03
version: 2
title: Failure feedback
statement: Failed asynchronous paths present recoverable feedback that names what failed and the next action — retry, undo, or exit — instead of failing silently to the console or surfacing a raw exception trace (observable); users stranded at a failure without a recovery path abandon the flow or retrigger the damage (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the audited scope declares or triggers failure paths for asynchronous operations
applicability-not-applicable: run has no asynchronous failure path in the audited scope (observable reason required)
applicability-blocked: failure states cannot be reached or captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered failure states per asynchronous failure path; source error handling bound to request or mutation paths
signals-rendered: an asynchronous action fails with no rendered feedback beyond the previous state; a raw exception or stack trace rendered to the user; a failure banner offering no retry, undo, or exit action
signals-source: error branches that only log to the console; a catch path with no bound rendered region or recovery action
evidence-layers: rendered>=1, source>=1
evidence-method: expert-review
severity-default: S2 / fact
exceptions: diagnostic or operator surfaces where raw detail is the declared point (spec L1 or verified baseline); security-sensitive withholdings — still state what the user can do next even when the cause is withheld
false-positives: failure feedback deferred by a declared retry policy that still lands in a rendered recovery state; terse diagnostics for a declared expert audience (spec L1)
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: bind each failure path to a rendered recovery region naming what failed where safe and what to do next, with retry or exit always present; keep the tone even (COPY-03 covers the message wording)
related: COPY-03@2, STATE-01@2
history: 1 | 2026-09-19 | docs | initial registry registration, benchmark-informed state-completeness entry in first-party wording; 2 | 2026-10-10 | docs | authority recalibrated to usability-heuristic: a usability convention, neither taste nor a measured threshold
```

## STATE-04 — Transient feedback

```yaml
id: STATE-04
version: 1
title: Transient feedback
statement: Transient notices never carry the only copy of a failure or a required action, stay readable long enough, pause while hovered or focused, are announced to assistive technology at a level matching their urgency, and routine successes stay quiet unless the action is significant (observable). Notices that vanish too fast, or that bury the one critical message among trivia, leave users unaware of what happened (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
threshold: notice-visible >= 5s; action-notice-visible >= 10s; concurrent-notices <= 1count
applicability-applicable: run has Fill output that renders transient notices (toasts, snackbars, inline flashes)
applicability-not-applicable: no transient notice in the audited scope (observable reason required)
applicability-blocked: notice timing or live-region semantics cannot be captured with the available evidence surface
check-type: protocol-check
check-inputs: interaction trace with notice appearance and disappearance timestamps. a11y tree live-region roles. Source notice configuration. Threshold reading: auto-dismissing notices stay visible >= 5 s and pause while hovered or focused; notices carrying an action (undo, retry) do not auto-dismiss before the action is taken or dismissed, or >= 10 s when they must expire
signals-rendered: a failure shown only in an auto-dismissing notice with no persistent state. Notices that disappear before the threshold or while focused. Every routine save confirmed with a notice. Several notices stacked at once
signals-source: notice duration below the threshold. Missing live-region role, or an assertive role on routine information
evidence-layers: interaction>=1, source>=1
evidence-method: runtime-observation
severity-default: S2 / judgment
exceptions: native desktop targets that route background events to the operating system notification area by native-craft declaration
false-positives: a notice that mirrors a persistent inline state already visible. The persistent state is the record
owner: craft -> R4; components -> R4
provenance: benchmark-input-only
status: advisory
fix: keep failures and required actions in a persistent region, and use the notice only as a pointer. Meet the timing threshold, pause on hover and focus, use a polite live region for information and an assertive one only for failures, and drop notices for routine success.
related: STATE-03@2, PERF-01@2
history: 1 | 2026-10-10 | docs | initial registration, benchmark-informed transient-feedback entry; timing numbers are this registry's own rule
```

## STATE-05 — Run progress bound to the step

```yaml
id: STATE-05
version: 1
title: Run progress bound to the step
statement: A surface carrying a running agent presents progress bound to the step being executed — naming what the run is doing and where that step sits (observable); a bare spinner or a run-wide progress bar that stands for the whole run leaves users unable to tell whether work is advancing or stuck (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the surface carries an agent run with more than one step
applicability-not-applicable: no agent run in the audited scope, or the run is declared as one indivisible step (observable reason required)
applicability-blocked: running states cannot be reached or captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered running state per step; the run events they bind to and the step identifier those events carry
signals-rendered: a running surface whose only progress signal is a bare spinner; a run-wide percentage bar with no current-step label while a step executes; a step list that shows no state change as the run advances
signals-source: a progress channel that carries only a global percentage; run events that never bind progress to a step identifier
evidence-layers: rendered>=1, source>=1, interaction>=1
evidence-method: runtime-observation
severity-default: S2 / fact
exceptions: runs whose every step completes within a single frame on the audited device (the progress would only flash); a run declared as one indivisible operation with a named step
false-positives: progress bound to the current step that names what is happening and updates as the run advances; a background prefetch not tied to a visible run
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: bind the visible progress to the current step of the run, naming what the run is doing and where that step sits, so a stall reads as a stall rather than as a slow whole (STATE-01 covers pending feedback on operations that are not agent runs)
related: STATE-01@2, PERF-01@2
history: 1 | 2026-12-08 | docs | initial registration, benchmark-informed run-state entry in first-party wording; scope is a running agent's step-bound progress
```

## STATE-06 — Approval surface elements

```yaml
id: STATE-06
version: 1
title: Approval surface elements
statement: A run stopped at a human decision point presents the action awaiting approval, the object it acts on, whether that action is reversible, and its cost, and offers observable responses for approve, approve with modification, and refuse or exit (observable); a bare confirm and cancel pair leaves users approving an action they cannot evaluate (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the surface carries a run that stops at a human decision point
applicability-not-applicable: no approval point in the audited scope (observable reason required)
applicability-blocked: approval states cannot be reached or captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered approval surface; the approval payload it renders (action, target, reversibility, cost) and the response branches it binds
signals-rendered: an approval surface that shows only confirm and cancel; a request that names neither the action nor the object it changes; an approval that states no reversibility or cost; no path to modify the proposal before approving
signals-source: an approval state with a single accept branch and no refuse or exit branch; an approval payload that carries no action or target identifier
evidence-layers: rendered>=1, source>=1, interaction>=1
evidence-method: runtime-observation
severity-default: S2 / fact
exceptions: approvals whose declared contract makes a single binary decision sufficient and names the reason (spec or verified baseline); an irreversible action may still offer only refuse, but its irreversibility must be stated
false-positives: an approval surface that names action and target, states reversibility and cost, and offers approve / modify-then-approve / refuse
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: render the approval as a decision surface that names the action and its object, states reversibility and cost, and provides approve, approve-with-modification, and refuse-or-exit; confirm plus cancel alone is incomplete regardless of styling
related: STATE-03@2, DECIDE-01@1
history: 1 | 2026-12-08 | docs | initial registration, benchmark-informed run-state entry in first-party wording; scope is the elements of a run's approval surface
```

## STATE-07 — Pause and resume continuity

```yaml
id: STATE-07
version: 1
title: Pause and resume continuity
statement: A paused run states why it stopped and what resuming will do, and a resumed run keeps its run identity and existing output, showing the step it continues from without silently re-running completed steps (observable); a resumption that restarts the run, or that hides where it continues, makes users pay twice and lose trust in the output (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the surface carries a run that can pause and resume
applicability-not-applicable: no pausable run in the audited scope, or the run is declared non-resumable and ends on interruption (observable reason required)
applicability-blocked: pause or resume states cannot be reached or captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered paused and resumed states; the run state that carries identity and completed-step marks across the interruption
signals-rendered: a paused state with no stop reason; a resumed run shown as a fresh run with no prior output; a resume that re-executes a step already marked complete without announcing the replay
signals-source: resume handling that creates a new run identity; a resume path that clears completed-step state; a pause state with no reason bound to the rendered notice
evidence-layers: rendered>=1, source>=1, interaction>=1
evidence-method: runtime-observation
severity-default: S2 / fact
exceptions: a run declared non-resumable, which must then end under STATE-08 rather than offer a resume that starts over
false-positives: a resumed run that keeps its identity and completed output and shows the continuing step; a deliberate replay of a step that is announced as a replay
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: on pause, state the reason and the consequence of resuming; on resume, keep the run identity and existing output, surface the step it continues from, and never silently re-run completed steps
related: STATE-05@1, STATE-08@1
history: 1 | 2026-12-08 | docs | initial registration, benchmark-informed run-state entry in first-party wording; scope is pause explanation and resume continuity
```

## STATE-08 — Truthful terminal state

```yaml
id: STATE-08
version: 1
title: Truthful terminal state
statement: An ended run distinguishes completed, cancelled, and failed, lists which steps finished and which did not, and names who acts next (observable); folding a cancellation into failure or completion, or ending without the unfinished list, leaves users unsure whether work remains and who owes it (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the surface carries a run that reaches a terminal state
applicability-not-applicable: no run in the audited scope (observable reason required)
applicability-blocked: terminal states cannot be reached or captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered terminal state per outcome; the terminal classification written by the run and its per-step outcome records
signals-rendered: a cancelled run shown as failed or completed; a failed run shown as completed; an ended surface that lists neither finished nor unfinished steps; no next owner on any terminal state
signals-source: terminal resolution that maps cancel into the failure branch; an end-of-run path that writes no per-step outcome
evidence-layers: rendered>=1, source>=1, interaction>=1
evidence-method: runtime-observation
severity-default: S2 / fact
exceptions: an ended state whose declared contract intentionally withholds step detail for an expert audience — it still names the terminal class and the next owner
false-positives: an ended surface that names the terminal class, lists finished and unfinished steps, and names the next owner
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: resolve the run into one of completed / cancelled / failed, list the steps on each side of that line, and name the next owner; never present a cancellation as failure or completion (STATE-03 covers recovery affordances for a failed operation, not terminal classification)
related: STATE-03@2, STATE-07@1
history: 1 | 2026-12-08 | docs | initial registration, benchmark-informed run-state entry in first-party wording; scope is terminal-state classification and the unfinished list
```

## STATE-09 — Streaming announcement cadence

```yaml
id: STATE-09
version: 2
title: Streaming announcement cadence
statement: A content region that changes incrementally is not itself a live region; one pre-existing status region announces completion once, and may announce only completion for a long reply; reduced-motion preference stops automatic scroll-follow and replaces looping indicators with a static state (observable); repeated announcements and forced movement make it harder to follow the reply and can cause discomfort (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
applicability-applicable: run has Fill output and the surface renders content that changes incrementally while the user watches (streamed reply, token-by-token output, auto-following log)
applicability-not-applicable: no incrementally-changing content region in the audited scope (observable reason required)
applicability-blocked: the announcement behavior or the scroll-follow behavior cannot be captured with the available evidence surface
check-type: protocol-check
check-inputs: rendered capture during generation; the a11y tree at start, mid-generation and completion; the scroll container's follow behavior with and without the reduced-motion preference; source binding of the live region; a controlled fixture of predetermined content (ordinary prose, paragraph boundaries, headings, links) delivered incrementally at a reproducible interval, run under five conditions — normal completion, interruption mid-generation, incomplete output, error, and retry — recording per condition the number of announcements and their text (completion announcements, any per-increment announcements, whether an interrupted run still announces the complete answer, and whether an error or retry produces any announcement at all)
signals-rendered: the changing content region itself carries a live region and updates with every increment; no announcement occurs at completion; the status region is absent before generation and inserted only at completion; scrolling still follows automatically with reduced motion enabled; a looping indicator still moves with reduced motion enabled; an interrupted run that still announces the complete answer; an error or retry that produces no announcement at all; a run that records no per-condition announcement count
signals-source: the live region is bound to a node updated with every increment; scroll-follow has no condition that the user is at the bottom; the reduced-motion branch does not disable scroll-follow
evidence-layers: rendered>=1, source>=1, interaction>=1
evidence-method: runtime-observation
severity-default: S2 / fact
exceptions: one-time output that does not change incrementally; a user who explicitly paused automatic follow
false-positives: the content region is not a live region and a pre-existing status region is written only at phase changes; a message list that only appends new messages uses additions semantics
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: move announcements from the content region to a pre-existing status region and announce only phase changes and completion; follow scrolling only while the user is at the bottom, stop automatic follow with reduced motion enabled, and replace looping indicators with a static state
related: CRAFT-08@2, STATE-04@1
history: 1 | 2026-12-09 | docs | initial registration, benchmark-informed streaming-announcement entry in first-party wording; scope is announcement cadence and scroll-follow, distinct from CRAFT-08's motion existence and duration; 2 | 2026-12-14 | docs | extend check-inputs to a controlled fixture and the interruption, incomplete-output, error and retry conditions; announcement counts and content recorded per condition
```
