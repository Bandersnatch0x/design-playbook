<!-- spec-schema: 2 -->

# [Feature Name] Interaction Design Spec

schema 2 adds the L2-L5 structured field blocks (per-page duty table, path table, per-page five-state matrix, and the run-state matrix for panels carrying an agent run) consumed by the deepened G1 gate. Legacy schema-1 specs are not re-checked. New runs author against this template.

## L1 Positioning and intent
- User-visible goal:
- Target user:
- Scene list:
- Non-goals:
- Behavior boundary: always / ask first / never

(Shaping-session projection obligation: each of the five fields maps one-to-one to `l1.goal / l1.target_user / l1.scenes / l1.non_goals / l1.boundaries`; assumption values are explicitly annotated "Assumption" and point to the contract field path.)

## L2 Information architecture
- Spatial region definitions:
- Region boundary rules:
- Content growth rules:

### Page duties

| Page | Duty |
| --- | --- |
| <page-id> | <one owner duty per page, what this page alone is for> |

## L3 Core flow
- State list:
- Primary path:
- Branch paths:

### Paths

| Path | Steps |
| --- | --- |
| P1 | <page or decision points in order, primary path. Structural alternatives go through CP-B> |

## L4 Component behavior detail
- Component role and function list
- Default / hover / loading / disabled / error states
- L4 declares control behavior only. Reuse and no-internal-change constraints must name exceptions (for example, allow a minimal patch when they conflict with L5).

## L5 Edge conditions
- Empty state:
- Loading state:
- Error state:
- Permission downgrade:

### Five-state matrix

| Page | initial | loading | success | failure | empty |
| --- | --- | --- | --- | --- | --- |
| <page-id> | <value or not applicable (reason)> | <value> | <value> | <value> | <value> |

### Run-state matrix

Required only for a panel that carries an agent run; every other page writes one row of `not applicable (reason)`. The five-state matrix above is unchanged and is not replaced by this table. A run-state value may be cited from L6 as the capture seed `state=<run-state>`.

| Page | idle | streaming | awaiting approval | paused | resumed | ended |
| --- | --- | --- | --- | --- | --- | --- |
| <page-id> | <what the panel shows before a run starts> | <what shows the current step and its progress> | <what the approval surface shows and offers> | <why it stopped and what resuming does> | <which step continues and what output is kept> | <completed / cancelled / failed, plus finished and unfinished steps and the next owner> |
| <page-id without a run> | not applicable (reason) | not applicable (reason) | not applicable (reason) | not applicable (reason) | not applicable (reason) | not applicable (reason) |

## L6 Acceptance criteria
- Each acceptance criterion is a top-level list item containing `Given`, then `When`, then `Then` in that fixed order. State its required evidence. Cite a reachable path from the L3 path table as `(path: P<n>)`.
  - Required evidence: <screenshot | a11y_tree | interaction_trace | automated_check | declaration_coverage>[; state=<state>][; viewport=<w>x<h>]
  - Only that exact token form is machine-read. Prose ("screenshots and a test", "interaction record") stays unknown, and complete acceptance cannot close a blocking finding against an unknown proof type. `automated_check` and `declaration_coverage` are nonvisual retest roles; they add no capture type. When evidence is a runtime state, name the capture seed (state to capture + capture type). Do not write selector, URL, and actions

Design done definition: <plain paragraph, not a list item. Every top-level bullet in this section is machine-counted as a criterion>

---

## Worked snippet (illustrative)

For an agent-ops list: a failed item must show cause + retry (L3/L4). No-data shows a non-blank empty state (L5). Without permission the dangerous action is disabled with a reason (L5). Acceptance ticks each of these (L6) and names the path that exercises it. Adapt to the actual product. This is not a fixed domain.
