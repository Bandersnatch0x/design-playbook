<!-- Rule-registry part, located by ../rules.md -->

## ACT-01 — Presented controls are actionable

```yaml
id: ACT-01
version: 4
title: Presented controls are actionable
statement: A control presented as actionable must be visible, hittable, and enabled (observable); a visible control that is covered or disabled without a state explanation makes users believe they can activate it when they cannot (user impact).
capability-domain: D4
executes-in: D4:cross-cutting
authority: usability-heuristic
check-type: protocol-check
evidence-layers: rendered>=1, interaction>=1, source>=1
evidence-method: runtime-observation
applicability-applicable: the audit scope contains controls presented as actionable
applicability-not-applicable: controls are intentionally covered by an active modal or dialog overlay (the overlay is part of the modal contract and requires an observable reason); or the surface contains no controls
applicability-blocked: hit testing or disabled-state evidence cannot be captured
check-inputs: rendered page; each control's bounding box and center/edge hit-test; overlay/modal state; disabled/aria-disabled state and visible state explanation; keyboard path
signals-rendered: center hit-test lands on an overlay rather than the control; a disabled control has no observable state explanation; a control presented as actionable is reachable only by keyboard and not by pointer
signals-source: an overlay stacked over background controls that neither passes pointer input through nor leaves the control's hit area unobstructed; a disabled or aria-disabled control with no state explanation in its markup or bound copy; a click handler bound outside the control's hit area, or a wrapper that disables pointer input on an otherwise focusable control
exceptions: an active modal or dialog may intentionally block background controls when the modal contract exposes the reason and its own actionable controls remain observable
false-positives: background controls under an active modal overlay; disabled controls whose state is visible; a dismissible temporary toast that covers a control but leaves it reachable after dismissal (observable evidence required)
severity-default: S2 / fact
owner: craft -> R4
provenance: benchmark-input-only
status: advisory
fix: make presented controls hittable and enabled, or expose the state and interaction reason that explains why activation is unavailable; verify center and edge hit-tests together with the keyboard path
related: A11Y-01@1, CRAFT-03@1, STATE-06@1
history: 1 | 2026-12-14 | docs | initial registration, benchmark-informed actionability entry in first-party wording; evidence from the 2026-12-12 V/R/E fixture; 2 | 2026-12-14 | docs | add source-side signals for covered, unexplained-disabled, and keyboard-only controls to pair with the rendered signals; no statement change; 3 | 2026-12-14 | docs | require a source-layer evidence count so the declared layers match the source-side signals; no statement change; 4 | 2026-12-14 | docs | reword the source-side signals in neutral technical first-party wording and name the pointer-input behavior directly; no statement change
```
