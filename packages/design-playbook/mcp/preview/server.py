#!/usr/bin/env python3
"""Minimal stdio MCP server: single tool ``preview_prototype``.

Entry point only: tool schema + handler. JSON-RPC stdio framing lives in
``mcp/_transport.py``; authenticated review lives in ``review_session.py``;
decision authority and persistence live in ``transaction.py``. Control,
confirm, utility, and locale details stay in their sibling modules. No
third-party deps.

Run (plugin-bundled MCP config uses ${CLAUDE_PLUGIN_ROOT}):
  { "command": "python", "args": ["<plugin>/mcp/preview/server.py"] }
Compatibility launcher remains at packages/design-playbook-preview/server.py.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# One import seam (ADR-0022): package root on sys.path once, then absolute
# design_playbook.* imports below. No per-runtime sys.path adapters.
_PKG_ROOT = Path(__file__).resolve().parents[2]
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

# Shared stdio JSON-RPC framing + single-tool dispatch live one level up in
# mcp/_transport.py (both bundled adapters speak the same wire format and
# run the same JSON-RPC protocol; ADR-0009).
from design_playbook.mcp._transport import ToolError, serve_stdio  # noqa: E402

from design_playbook.mcp.preview import review_session  # noqa: E402
from design_playbook.mcp.preview import scene_set as scene_set_contract  # noqa: E402
from design_playbook.mcp.preview.live_route import validate_live_route_url  # noqa: E402
from design_playbook.mcp.preview.i18n import (  # noqa: E402
    CONFIRM_LABELS,
    REVISE_LABELS,
    SKIP_LABELS,
    ZH,
    _STRINGS,
    default_options,
)
from design_playbook.mcp.preview.transaction import (  # noqa: E402
    PreviewTransactionError,
    run_preview_transaction,
    self_check_floor,
)
from design_playbook.mcp.version import package_version  # noqa: E402

TOOL_NAME = "preview_prototype"
SERVER_NAME = "design-playbook-preview"
# Single source: .claude-plugin/plugin.json (T-145), never a literal here.
SERVER_VERSION = package_version()


def _output_schema() -> dict[str, Any]:
    """The decision envelope ``transaction._result`` actually returns.

    Written down so a client can cache or gate the shape it already receives
    through ``structuredContent``; it adds no field and changes no value.
    """
    return {
        "type": "object",
        "properties": {
            "confirmed": {"type": "boolean"},
            "floor_pass": {"type": "boolean"},
            "selected_options": {"type": "array", "items": {"type": "string"}},
            "feedback": {"type": "string"},
            "anchors": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "selector": {"type": "string"},
                        "label": {"type": "string"},
                        "comment": {"type": "string"},
                        "tag": {"type": "string"},
                        "dom_tag": {"type": "string"},
                        "resolved": {"type": "boolean"},
                        "points": {
                            "type": "array",
                            "items": {
                                "type": "array",
                                "items": {"type": "number"},
                            },
                        },
                        "rect": {
                            "type": "object",
                            "properties": {
                                "x": {"type": "number"},
                                "y": {"type": "number"},
                                "width": {"type": "number"},
                                "height": {"type": "number"},
                            },
                            "required": ["x", "y", "width", "height"],
                        },
                        "node_id": {"type": "string"},
                        "features": {"type": "object"},
                    },
                    "required": ["selector", "label", "comment", "tag"],
                },
            },
            "round": {"type": "integer"},
            "confirm_record_path": {"type": "string"},
            "aborted": {"type": "boolean"},
            "skipped": {"type": "boolean"},
            "timeout": {"type": "boolean"},
            "decision_id": {"type": "string"},
            "criteria_review": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "title": {"type": "string"},
                        "checked": {"type": "boolean"},
                    },
                    "required": ["id", "title", "checked"],
                },
            },
            "visual_edits": {"type": "object"},
            "visual_edits_error": {"type": "string"},
            "visual_handoff": {"type": "object"},
            "scene_set_result": scene_set_contract.result_schema(),
        },
        "required": [
            "confirmed",
            "floor_pass",
            "selected_options",
            "feedback",
            "anchors",
            "round",
            "confirm_record_path",
            "aborted",
            "skipped",
            "timeout",
            "decision_id",
        ],
        "additionalProperties": False,
    }


def _tool_schema() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "description": (
            "Show a disposable HTML prototype in a centered app window, collect "
            "user confirm/revise feedback, and write preview confirm records."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute path to prototype HTML (preferred).",
                },
                "live_route_url": {
                    "type": "string",
                    "description": "Opt-in loopback HTTP(S) route; host must embed build_visual_edit_bridge_script(). No source writes.",
                },
                "html": {
                    "type": "string",
                    "description": "Inline full-page HTML when path is absent.",
                },
                "summary": {
                    "type": "string",
                    "description": "Decision-report summary / change note.",
                },
                "round": {
                    "type": "integer",
                    "description": "Loop round number; first round = 1.",
                },
                "report_ref": {
                    "type": "string",
                    "description": "Path or version id of the decision report.",
                },
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Confirm/revise labels. Omit to use the adapter locale's "
                        "defaults; known confirm/revise labels are rendered in "
                        "the adapter locale either way. A custom list MUST "
                        "contain at least one known confirm label (e.g. "
                        f"'{_STRINGS[ZH]['confirm']}') — a list without one "
                        "renders but can never register a confirmation, so it "
                        "is rejected at call time."
                    ),
                },
                "scene_set": {
                    **scene_set_contract.input_schema(),
                    "description": (
                        "Optional scene-set declaration: directions, declared "
                        "sources (path/html plus optional loopback liveRouteUrl), "
                        "and explicit scenes with document or bridge activation. "
                        "When present, path or html must be present exactly once "
                        "and the response adds scene_set_result."
                    ),
                },
            },
            "required": ["summary", "round", "report_ref"],
            "additionalProperties": False,
        },
        "outputSchema": _output_schema(),
        # Writes confirm/decision records under the run's preview dir, opens a
        # browser window, and waits for human input: not read-only, not
        # destructive of existing user data, not idempotent (a repeat call
        # collects a new decision), and it reaches no external world beyond
        # the caller-supplied loopback route.
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    }



def _validate_preview_args(args: dict[str, Any]) -> tuple[str | None, str | None, str, int, str, list[str]]:
    """Validate preview prototype arguments.

    Owns the field-level validation so the handler reads cleanly and the
    validation shape is testable in isolation. Returns
    (path_arg, html, summary, round_n, report_ref, options).
    """
    if "live_route_url" in args:
        validate_live_route_url(args["live_route_url"])
    path_arg = args.get("path")
    html = args.get("html")
    summary = args.get("summary")
    round_n = args.get("round")
    report_ref = args.get("report_ref")
    custom_options = args.get("options")
    options = custom_options or default_options()

    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("summary is required")
    if not isinstance(round_n, int) or isinstance(round_n, bool) or round_n < 1:
        raise ValueError("round must be a positive integer")
    if not isinstance(report_ref, str) or not report_ref.strip():
        raise ValueError("report_ref is required")
    if path_arg is not None and not isinstance(path_arg, str):
        raise ValueError("path must be a string")
    if html is not None and not isinstance(html, str):
        raise ValueError("html must be a string")
    if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
        raise ValueError("options must be string[]")
    if custom_options is not None:
        # D-1 (2026-09-22 rerun): a custom list with no known confirm label
        # renders fine but `user_confirmed` (transaction.py) can never be
        # true, silently burning every preview round — fail at call time.
        confirm_cf = {label.casefold() for label in CONFIRM_LABELS}
        if not any(o.casefold() in confirm_cf for o in options):
            known = " / ".join(sorted(CONFIRM_LABELS))
            raise ValueError(
                "custom options must include at least one known confirm "
                f"label ({known}) — labels outside the set render but never "
                "register a confirmation"
            )
    return path_arg, html, summary, round_n, report_ref, options


def _validate_scene_set_args(args: dict[str, Any]) -> dict[str, Any] | None:
    """Pre-window validation of the optional collection declaration.

    Invalid collection inputs use the original MCP error form: no window opens
    and no decision is written. ``_validate_preview_args`` keeps its historic
    six-value return shape; collection-specific checks live here.
    """
    raw = args.get("scene_set")
    if raw is None:
        return None
    path_arg = args.get("path")
    html = args.get("html")
    has_path = path_arg is not None and path_arg != ""
    has_html = html is not None and html != ""
    if has_path == has_html:
        raise ValueError("scene_set calls require exactly one of path or html")
    declaration = scene_set_contract.normalize_scene_set(raw)
    options = args.get("options") or default_options()
    allowed = {
        label.casefold()
        for label in (*CONFIRM_LABELS, *REVISE_LABELS, *SKIP_LABELS)
    }
    invalid = [option for option in options if option.casefold() not in allowed]
    if invalid:
        raise ValueError(
            "scene_set options only accept known final-disposition labels; "
            f"rejected: {', '.join(invalid)}"
        )
    return declaration


def handle_preview_prototype(args: dict[str, Any]) -> dict[str, Any]:
    path_arg, html, summary, round_n, report_ref, options = _validate_preview_args(args)
    scene_set_input = _validate_scene_set_args(args)

    try:
        return run_preview_transaction(
            path_arg=path_arg,
            html=html,
            summary=summary,
            round_n=round_n,
            report_ref=report_ref,
            options=options,
            collect=review_session.collect_review,
            live_route_url=args.get("live_route_url", ""),
            scene_set=scene_set_input,
        )
    except (PreviewTransactionError, scene_set_contract.SceneSetError) as exc:
        raise ToolError(str(exc), exc.details) from exc


if __name__ == "__main__":
    # One pipe-encoding seam (T-105): UTF-8 on piped stdout/stderr
    # regardless of the host code page. See scripts/stdio_encoding.py.
    for _candidate in Path(__file__).resolve().parents:
        if (_candidate / "design_playbook.py").is_file():
            sys.path.insert(0, str(_candidate))
            break
    from design_playbook.scripts.stdio_encoding import configure_piped_utf8

    configure_piped_utf8()
    if len(sys.argv) > 1 and sys.argv[1] == "--self-check":
        self_check_floor()
    else:
        serve_stdio(
            SERVER_NAME,
            SERVER_VERSION,
            _tool_schema(),
            handle_preview_prototype,
            recover_from_malformed=False,
        )
