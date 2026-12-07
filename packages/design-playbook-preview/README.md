# design-playbook-preview

Optional **Preview MCP adapter** for [design-playbook](../design-playbook/).

**v0.3+:** runtime is bundled inside the main plugin at
`packages/design-playbook/mcp/preview/` and auto-registered via the plugin's
`.mcp.json` (`${CLAUDE_PLUGIN_ROOT}`). This sibling directory is a
**compatibility launcher + docs** surface for monorepo / older local configs.

Orchestrator still probes MCP `tools/list` for tool name `preview_prototype`; if
absent, preview is skipped and the pipeline goes straight to Fill.

## Tool

`preview_prototype`

| Field | Required | Notes |
| --- | --- | --- |
| `path` | one of path/html | Absolute HTML path (preferred) |
| `html` | one of path/html | Inline full-page HTML |
| `summary` | yes | Decision-report summary / change note |
| `round` | yes | 1-based loop index |
| `report_ref` | yes | Decision report path or version id |
| `options` | no | Default depends on locale (see i18n.py), e.g. `["确认通过","需要修改"]` (zh) or `["Confirm","Needs changes"]` (en) |
| `scene_set` | no | Revision-bound multi-scene collection declaration: explicit directions, steps/states, document or bridge activation with observable checks, plus optional one-to-one `ddBinding.candidateByDirection`. Adds `scene_set_result` to the response. |

Returns: `confirmed`, `selected_options`, `feedback`, `anchors`, `round`,
`confirm_record_path`, `aborted`. Collection calls additionally return
`scene_set_result` and keep top-level `anchors` empty; `feedback` is only the
collection's global feedback.

`anchors` is a list of `{selector, label, comment, tag}` from DOM pin comments
when the user enables **点选批注** and clicks elements before revise.

On confirm, writes `.scratch/<run>/preview/confirm-round-{n}.json` (next to the
prototype when `path` is under `preview/`) and appends `log.md`.

For a `scene_set` call, only `user_confirmed` writes a confirm record. `skip`,
`revise` and `abort` write no confirm file (`confirm_record_path` is `""`);
their canonical result lives in the unique `scene_set_result` block of
`log.md`. Required coverage is the selected direction's scenes plus the common
scenes; unselected directions stay not-selected and contribute no floor credit.
Bridge activation is proven by bound receipts and observable checks, never by
iframe load, and an invalidated epoch cannot be revived by restoring the old
DOM. Reading the log after the service closes returns the same
scope/source/round facts and never borrows an older round's confirm.

Scene visual editing is settled per activation. Pressing Confirm immediately
after an edit waits for the real edit acknowledgement, seals the latest
`visualBatches` segment against the current activation, and requires a fresh
inspection of the same review revision; an empty or older batch is never
submitted. Switching scenes drains the current segment first and leaves the
scene in place if that drain fails. Cancelling a navigation does not claim to
roll back edits already sent. A revisit replays the live segments into a clean
frame, stores a `replayReceipts` entry referencing the original wrapper hashes
and review revision, and does not earn extra floor credit. Edits fold per scene
by locator/property (restoring the baseline is zero net edit; identical
selectors in different scenes never cancel), and a value conflict or failed
replay blocks the scene. This is review evidence only: `writesSource` is
`false`.

## Install / MCP config

Stdio server, stdlib only:

**Preferred (plugin install):** no manual config — marketplace / `--plugin-dir`
loads `packages/design-playbook/.mcp.json`.

**Monorepo / manual config:** the plugin's [`packages/design-playbook/.mcp.json`](../design-playbook/.mcp.json) is the source of truth (marketplace / `--plugin-dir` loads it automatically). For a monorepo dev checkout, see the repo-root `.mcp.json`; for Codex, see [`mcp.example.toml`](./mcp.example.toml). The compatibility launcher at `packages/design-playbook-preview/server.py` still works for older local configs but is not the preferred path.

## Implementation notes

- Stack: pure Python 3 stdlib (JSON-RPC framing + local HTTP form + Chromium `--app` window).
- Window: centered app window (Chrome/Edge); falls back to default browser.
- On decide: the adapter-launched app window is hidden immediately, then its
  private Chromium process tree is terminated. A URL opened manually in an
  existing browser tab is outside adapter ownership and must be closed there.
- Revise UX: optional DOM pin mode → per-element comments in the dock.
- Not Tauri/wry — ticket 06 leaves stack open; this is the minimal usable surface.
- Prototype files must not be copied into Fill source trees (orchestrator rule).
