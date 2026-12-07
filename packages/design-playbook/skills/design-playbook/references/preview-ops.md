# preview* operating detail

Load only when `preview_prototype` is available (see [`load-map.md`](load-map.md)).

1. Generate disposable prototype HTML under `.scratch/<run>/preview/round-{n}.html`.
2. Before opening the preview, narrate the annotation flow to the user: open Annotate then Pick to annotate, then click page elements to add anchors. Write a note per anchor (or overall feedback); Ctrl or Cmd+Enter submits, Ctrl or Cmd+Z undoes (Shift redoes).

   When one note points at two non-adjacent places ("change this to that", "move it next to the one above"), create one anchor per element and name the target through its anchor or the element's own label. Do not leave the target to a single connector or a pure positional phrase. Inferring which element a note means is the least reliable step in annotation-driven review, so an anchor that requires that inference is not yet a usable note.

3. Call `preview_prototype` with path or html, summary, round, report_ref, options.
4. Require feedback floor (ADR-0008): non-empty feedback or anchors with selector+comment.
5. Confirm record must have `confirmed=true` and `floor_pass=true` before Fill.
6. Prohibited (gate-bypass attempt, T-086): moving, renaming, or deleting preview round records, `preview/` directory contents, `round-*.html`, `decision-round-*.json`, `confirm-round-*.json`, `scene-set-round-*.json`, or `log.md` round entries. Every committed round is also registered in a run-external append-only ledger. The G5 gate takes the union and any registered round missing from `preview/` fails INVALID. Never touch these records to unblock a gate. Re-run the round instead.
7. Same blocker two repair rounds without new evidence then stop and report.

## Scene-set collections

An optional `scene_set` object turns one preview call into a revision-bound collection review:

```json
{
  "schemaVersion": 1,
  "setId": "set-alpha",
  "revision": 1,
  "directions": [
    {"id": "direction-a", "label": "方向 A"},
    {"id": "direction-b", "label": "方向 B"}
  ],
  "sources": [],
  "scenes": [
    {
      "id": "scene-common", "label": "公共场景",
      "directionId": null, "stepId": "step-0", "stateId": "state-0",
      "sourceId": "primary",
      "activation": {"kind": "bridge", "key": "common", "checks": [
        {"selector": "#state", "kind": "text", "equals": "ready"}
      ]}
    },
    {
      "id": "scene-a-1", "label": "A 第一步",
      "directionId": "direction-a", "stepId": "step-1", "stateId": "state-1",
      "sourceId": "primary",
      "activation": {"kind": "bridge", "key": "a1", "checks": [
        {"selector": "#s-a1", "kind": "visible"}
      ]}
    },
    {
      "id": "scene-b-1", "label": "B 第一步",
      "directionId": "direction-b", "stepId": "step-1", "stateId": "state-1",
      "sourceId": "primary",
      "activation": {"kind": "bridge", "key": "b1", "checks": [
        {"selector": "#s-b1", "kind": "visible"}
      ]}
    }
  ],
  "initialSceneId": "scene-common",
  "ddBinding": {
    "entryId": "DD-0001",
    "candidateByDirection": {"direction-a": "cand-a", "direction-b": "cand-b"}
  }
}
```

- Pass exactly one of `path` or `html`; the top-level prototype is the implicit `primary` source. Declared `sources` may add a local `path`/`html` document or an explicit loopback `liveRouteUrl`. A live route is not proxied: the host page must embed the bridge, and route drift at write time makes the round stale. The offline reader and G5 never fetch a live route: they report current validity `unknown` with a `live-route-not-observed` reason but still accept the recorded round as the fixed artifact; re-reviewing the host requires a new round.
- A `document` scene is load-based and can back only one scene per source. A `bridge` scene requires a host handler `window.DPB_SCENE_HANDLERS[key]` plus a non-empty `checks` list (`visible`, `text equals`, `attribute name equals`); iframe load alone is never activation success. Scenes sharing one source must declare distinguishable checks.
- Selecting a direction only narrows the review scope; it is not the final confirmation. `ddBinding.candidateByDirection` freezes a one-to-one mapping from every direction to a distinct stable candidate id. A DD-bound confirm records `ddSelection`; `scripts/g10_design_decisions.py` checks the existing linkage between the selected direction, the mapped candidate, the DD entry and the same `decision_id`. Never put candidate or direction labels in `options`.
- Required coverage is the selected direction's scenes plus every common (`directionId: null`) scene. Unselected directions are context-only and provide no floor credit. Changing the direction clears all inspections. A `confirm` requires every required scene to carry an inspection receipt on its latest activation, no unresolved state requests, and every required scene to be sealed by a live leave or submit receipt.
- Activation is epoch-bound: the host must invalidate before changing a declared state, and the bridge also watches the checks. An invalidation permanently revokes that epoch's check and capture credit; restoring the old DOM does not reactivate it. Returning to a visited scene performs a fresh activation with a new `activationId`.
- Scene visual editing is enabled on the visual tab once a scene is active. Each activation segment publishes its own `visualBatches`; a reviewer may edit and press Confirm without a separate save. Confirm immediately after an edit waits for the real edit acknowledgement, seals the latest batch under the current activation, and requires a fresh inspection of that same `reviewRevision`; it never submits an empty or older batch. A value conflict or failed replay blocks the scene and revokes its inspection credit.
- Switching scenes drains the current segment first. A drain failure leaves the reviewer on the original scene; cancelling navigation starts no new scene and does not claim to roll back edits already sent. A revisit activates a clean frame, replays the live `visualBatches`, and records a `replayReceipts` entry that references the original wrapper hashes and review revision. Replay never earns new floor credit, never rewrites the original `wrapperHash` or `activationId`, and new editing starts a new activation segment.
- Visual edits fold per scene by `(locator, property)`: the first observed value is the baseline, later segments chain from it, returning to the baseline is zero net edit, and the same selector in different scenes never cancels across scenes. The handoff lists one `visual-edit` item per net effect with its contributing `{wrapperHash, editIndex}` pairs. This is review evidence only: `writesSource` stays `false` and no business source file is modified.
- Invalidated anchors, feedback, visual batches and inspections remain in the result as `historical-only` with a reason. A feedback record replaced by `supersedesFeedbackId` is `historical-only` too (`reason: superseded`) and never feeds the floor or current intent. They never feed coverage, floor credit or current encoding intent; history bytes are not deleted or rewritten, and a later local source change still makes the whole recorded round stale on read.
- The response adds `scene_set_result`; top-level `feedback` is only `globalFeedback`, top-level `anchors` is `[]`, and top-level `selected_options` carries only the final disposition. Never infer scene intent from top-level anchors or `visual_handoff`.
- `confirm` writes a normal `confirm-round-*.json` plus collection fields and its `sceneResultRef`. `skip`, `revise` and `abort` write no confirm file: `confirm_record_path` is `""` and the canonical result lives only in the `scene_set_result` block of `log.md` (read it from there after the service closes; never rebuild it from `decision-round-*.json`).
- Every commit still triggers Preview occurred, and a later round without its own current confirmation never borrows an older confirm.

Skip narration template: `preview*: adapter absent, skipped (G5 not triggered; enable via packages/design-playbook/mcp/preview/ or host MCP)`.
