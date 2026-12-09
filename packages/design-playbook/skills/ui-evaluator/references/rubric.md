# evaluator rubric

## How to choose dimensions

- **Landing page**: design quality / originality / craft / function
- **Console**: design quality / usability / information density / craft / consistency

Dimensions are read from the scene. No hardcoded list. **Every criterion must point back to a declaration.**

## Domain coverage

Use the registry index's first-occurrence family order:

```text
CRAFT → A11Y → RESP → I18N → PERF → SEC → COPY → DECIDE → STATE
```

Record one row per family in the Coverage statement. Each row has one state and one sentence of evidence or reason:

- `reviewed`: all in-scope predicates and applicable checks were evaluated with required evidence. Hits remain findings; reviewed does not mean passed.
- `not reviewed`: no applicable check was reviewed, or coverage was partial. Name the unchecked entries and reason. If no check applies, cite the unmet predicate rather than imply review.
- `blocked`: at least one in-scope check lacks required proof. This takes precedence over partial review. Name the missing proof and any unchecked entries.

Do not label a family `reviewed` while one of its checks is blocked. Planning-only review can cover declarations but cannot claim rendered inspection.

Keep an explicit `Unreviewed domains:` line in Coverage. Include every `not reviewed` and `blocked` family with its gap, or write `none`. Repeat those gaps in Limitations. Keep declaration-domain checks in the evaluator's existing check set; this table adds no new declaration authority, rule, or verdict condition. Per-rule craft results remain in craft audit rows, never in the L6 evidence ledger. Per-criterion evidence remains in that ledger. Findings still sort blocking first.

## Recirculate examples

| Finding | Surface wording | Points back to |
| --- | --- | --- |
| No retry on failure | Incomplete interaction | `spec` state flow |
| High-risk grey label | Color not prominent | `domain` + `components` |
| Button hardcodes hex (e.g. `#4f46e5`) | Code violates conventions | `design` token |
| List degrades to card wall | Wrong layout | `template` |

## Agent-run surfaces

A panel that carries an agent run is evidenced through the spec's run-state matrix (idle / streaming / awaiting approval / paused / resumed / ended), not through the five-state matrix alone. Capture each reachable run state and judge it against STATE-05…09; cite the rule id and the captured state in the finding rather than restating its judgment text.

Record a finding when any of these is observed:

- the surface is streaming with no progress bound to the current step (STATE-05);
- the surface streams and the changing content region is itself the live region, or nothing is announced at completion (STATE-09);
- awaiting approval is drawn as loading, or the approval surface omits the action, its object, reversibility, cost, or the response branches (STATE-06);
- after resume the run cannot show which step continues, or completed steps are re-run silently (STATE-07);
- a cancellation is shown as failed or completed, or an ended run omits the finished/unfinished steps and the next owner (STATE-08).

A run state that cannot be reached with the available evidence surface is recorded as blocked in Coverage, not as passing.

## Prohibited

- "Could be improved overall" with no specific pointer, not valid
- Changing CSS only without pointing back to the declaration
- Overwriting underspecified L5 with new aesthetic terminology

## preview seam health (supporting, ADR-0008)

If this run produced `preview*` artifacts (`.scratch/<run>/preview/log.md` + `confirm-round-*.json` exist), list it as a supporting finding:

- Read `preview/log.md` + confirm json: did feedback drive a revision, or did empty / unannotated anchors slide past the structural floor? `decision-round-*.json` is for audit / recovery only; it is not a confirmation authority or a second semantic input (ADR-0013). For scene-set rounds, read the unique canonical `scene_set_result` block in `log.md`: `skip`/`revise`/`abort` have no confirm file and their intent/scope/handoff come from that block, never from a decision-entry reconstruction. Check the collection coverage itself: only the selected direction's scenes plus the common scenes are required, unselected directions must read as not-selected and never as passed, every required scene needs a live inspection receipt on its latest activation, and a direction change must clear the previous checks. Bridge activation is proven by bound receipts and observable state checks, never by iframe load. For visual edits, check the `visual-edit` handoff items' net `oldValue`/`newValue` and `contributingEdits`: replay receipts restore a fresh activation without adding floor credit, a round trip back to the baseline is zero net edit, and the same selector in another scene is a separate effect. A value conflict or failed replay must have blocked the scene and cleared its inspection credit. These are review-only artifacts; `writesSource` remains `false`.
- The structural floor (adapter, G5) only blocks empty feedback / unannotated anchors; **semantic** problems, e.g. example (zh): 「安师大」, a valid CJK string unrelated to the annotated element, cannot be blocked by the structural floor. Catch them here.
- A note whose target is only inferable is not review evidence: a loose arrow, "this one", or an anchor on A that describes B must be re-anchored to the actual element before it counts. Do not pass the round against the inferred target.
- `source` is `preview* seam` (the orchestrator's preview-step contract), not UI source, use this when the defect is in the adapter loop contract rather than the generated UI itself.
- Process gaps (seam contract) are recorded separately from product findings (UI). Do not mix them into the recirculate closure trail.

## observe* mirror surface (supporting)

If any capture in `evidence/manifest.jsonl` declares **`surface: mirror`** (or an equivalent note), there must be a finding:

```text
issue:    observe used semantic mirror, not live Fill host
source:   observe* seam
fix:      re-capture on live host URL when available; keep surface: mirror until then
severity: S1
```

Do not treat G6 artifact presence alone as proof the Fill tree was runtime-verified.
