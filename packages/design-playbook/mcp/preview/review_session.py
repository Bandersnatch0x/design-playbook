"""Authenticated Preview review behind one deep interface.

Opens a centered app window, serves the prototype and trusted control bar,
authenticates one raw submission, and tears down browser and server without
hanging on keep-alive sockets. Decision authority and floor logic belong to
transaction.py.

The owned-Chromium lifecycle lives in ``owned_browser.py`` and the injected
iframe bridge in ``pin_bridge.py``; both are re-exported here so existing
``review_session.<name>`` import paths keep working (#91).
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from design_playbook.mcp.preview.control import _build_control
from design_playbook.mcp.preview.i18n import (
    CONFIRM_LABELS,
    REVISE_LABELS,
    SKIP_LABELS,
    lang,
    t,
)
from design_playbook.mcp.preview import scene_set
from design_playbook.mcp.preview.integrity import (
    evaluate_feedback_floor,
    prototype_html_digest,
)
from design_playbook.mcp.preview.owned_browser import (  # noqa: F401
    BrowserInteraction,
    OwnedBrowserAdapter,
    _browser_candidates,
    _kill_browser_proc,
    _open_preview_window,
    _request_browser_window_close,
    _rm_tree,
    _screen_size,
)
from design_playbook.mcp.preview.pin_bridge import BRIDGE_SCRIPT
from design_playbook.mcp.preview.control import _load_shared_core
from design_playbook.mcp.preview.visual_batch import VisualBatchError, normalize_visual_batch
from design_playbook.mcp.preview.live_route import (
    observe_route,
    observe_visual_source,
    validate_live_route_url,
)
from design_playbook.mcp.listener import bind_without_dns, finish_gracefully
from design_playbook.mcp.util import log as _log

__all__ = [
    "BRIDGE_SCRIPT",
    "BrowserInteraction",
    "OwnedBrowserAdapter",
    "collect_review",
]

# Stage 9 static handoff is Evidence-owned (ADR-0034): the builder in
# mcp/evidence/handoff.py writes its artifacts to disk under the run tree
# (<run_root>/evidence/static-handoff/). This preview server serves only
# the review page at "/" and hosts no delivery route.


def _generate_decision_token() -> str:
    """One-time URL-safe decision token (G5 trust boundary).

    Proves a POST to /decide originated from the trusted parent control bar
    (which renders the hidden field) rather than from prototype scripts running
    inside the sandboxed iframe, which cannot read the parent DOM. Bound to a
    single preview round via :class:`_DecisionSession`.
    """
    return secrets.token_urlsafe(32)


class _DecisionSession:
    """First-decision-wins token lock for a single preview round (G5).

    ``validate`` returns ``True`` only for the first POST whose token matches
    (constant-time) AND whose round matches. Every other POST — missing token,
    reused token, mismatched round, or wrong token — is rejected so the caller
    can fail the decision closed. The session grants at most one valid decision.
    """

    def __init__(self, round_n: int, token: str) -> None:
        self.round_n = round_n
        self._token = token
        self._locked = False
        self._lock = threading.Lock()
        self.last_rejection: str = ""

    @property
    def locked(self) -> bool:
        return self._locked

    def proven(self, posted_round: int, posted_token: str | None) -> bool:
        """Whether this POST carries the form's one-time token; never consumes.

        Reading the body is free, but acting on it is not: the handler only
        fetches the live route for a POST that proves trusted-form origin, so an
        unauthenticated fetch cannot make the server do outbound work.
        """
        with self._lock:
            return (
                bool(posted_token)
                and posted_round == self.round_n
                and not self._locked
                and secrets.compare_digest(posted_token, self._token)
            )

    def validate(self, posted_round: int, posted_token: str | None) -> bool:
        # LOW-1 (secure-ship-0.4.4): the check-then-set on ``_locked`` must
        # be atomic. ThreadingHTTPServer handles each POST on its own
        # thread, so two concurrent valid-token POSTs could both pass the
        # ``if self._locked`` check and each consume the session. Hold the
        # lock for the whole decision so first-decision-wins holds under
        # real concurrency; the lock is uncontended in the single-POST
        # happy path, so the cost is a no-op acquire/release.
        with self._lock:
            if not posted_token:
                self.last_rejection = "missing"
                return False
            if posted_round != self.round_n:
                self.last_rejection = "round_mismatch"
                return False
            if self._locked:
                # First valid decision already consumed the session; every
                # later POST (even with the correct token) is a replay.
                self.last_rejection = "reuse"
                return False
            if not secrets.compare_digest(posted_token, self._token):
                self.last_rejection = "invalid_token"
                return False
            self._locked = True
            self.last_rejection = ""
            return True


def _stop_http_server(
    server: HTTPServer,
    serve_thread: threading.Thread,
    *,
    timeout_s: float = 1.5,
) -> None:
    """Stop the threaded preview server and prove its serve loop exited."""
    errors: list[str] = []
    try:
        server.shutdown()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"http shutdown failed: {exc}")
    try:
        server.server_close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"http server_close failed: {exc}")

    serve_thread.join(timeout=timeout_s)
    if serve_thread.is_alive():
        errors.append(f"http serve thread still alive after {timeout_s:.1f}s")
    if errors:
        message = "; ".join(errors)
        _log(message)
        raise RuntimeError(message)


def _anchor_node_id(round_n: int, index: int, selector: str) -> str:
    """Round-local stable anchor id (schema v2; changes across rounds by design).

    Identifies the anchor within a round's decision entry; it is NOT stable
    across rounds (a changed prototype legitimately re-targets elements).
    """
    return hashlib.sha256(f"{round_n}|{index}|{selector}".encode("utf-8")).hexdigest()[
        :8
    ]


def _anchor_features(item: dict, tag: str) -> dict[str, Any]:
    """Reconnect hints derived from the anchor's existing fields (v2, optional).

    Not a promise of automatic cross-round re-linking (sandboxed iframe limits,
    assets/current-canvas-matrix.md §5/§7): hints are stored so a later manual
    re-pin can propose candidates.
    """
    features: dict[str, Any] = {"tag": str(item.get("dom_tag") or "").strip() or tag or ""}
    label = str(item.get("label") or "")
    quoted = re.search(r'"([^"]+)"', label)
    if quoted:
        features["text"] = quoted.group(1)[:80]
    classes = re.findall(r"\.([A-Za-z][\w-]*)", str(item.get("selector") or ""))
    if classes:
        features["classes"] = classes[:8]
    return features


# Cap shared with the control.js / bridge capture paths: a longer posted
# stroke is truncated rather than rejected (the annotation stays usable).
_DRAW_POINTS_MAX = 512


class AnchorParseError(ValueError):
    """Raised when a submitted anchor list cannot be trusted as supplied.

    The floor rule is "every supplied anchor carries a selector and a comment".
    Dropping an unusable item would shrink the supplied set before the floor
    ever sees it, so an anchor without a selector fails the round instead of
    disappearing. A selector with an empty comment is NOT an error here: it is
    a supplied but incomplete anchor, which the floor must report itself.
    """


def _parse_anchors(raw: str, round_n: int = 0) -> list[dict[str, Any]]:
    if not raw or not raw.strip():
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AnchorParseError("anchor list is not valid JSON") from exc
    if not isinstance(data, list):
        raise AnchorParseError("anchor list is not an array")
    out: list[dict[str, Any]] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise AnchorParseError(f"anchor {index + 1} is not an object")
        selector = str(item.get("selector") or "").strip()
        if not selector:
            raise AnchorParseError(
                f"anchor {index + 1} has no selector; refusing to drop it"
            )
        tag = str(item.get("tag") or "").strip()[:40]
        anchor: dict[str, Any] = {
            "selector": selector,
            "label": str(item.get("label") or "").strip()[:120],
            "comment": str(item.get("comment") or "").strip()[:500],
            "tag": tag,
        }
        # T-083: element anchors classify via the reviewer's category
        # chip in `tag`; the real DOM tag rides along as `dom_tag` so the
        # reconnect hint below keeps pointing at the element kind.
        dom_tag = str(item.get("dom_tag") or "").strip()[:40]
        if dom_tag:
            anchor["dom_tag"] = dom_tag
        if item.get("resolved") is True:
            # Only the exact boolean counts: a truthy string must not silently
            # mark a reviewer's open item as resolved.
            anchor["resolved"] = True
        if "points" in item and isinstance(item["points"], list):
            # Malformed entries are skipped, never fatal: a bad float must
            # not 500 the POST handler (that hangs the session to timeout).
            pts: list[list[float]] = []
            for p in item["points"]:
                if not isinstance(p, (list, tuple)) or len(p) < 2:
                    continue
                try:
                    pts.append([float(p[0]), float(p[1])])
                except (TypeError, ValueError):
                    continue
            if pts:
                anchor["points"] = pts[:_DRAW_POINTS_MAX]
        rect = item.get("rect")
        if isinstance(rect, dict):
            try:
                parsed_rect = {
                    "x": float(rect.get("x")),
                    "y": float(rect.get("y")),
                    "width": float(rect.get("width")),
                    "height": float(rect.get("height")),
                }
            except (TypeError, ValueError):
                parsed_rect = None
            if parsed_rect and all(math.isfinite(v) for v in parsed_rect.values()):
                if parsed_rect["width"] > 0 and parsed_rect["height"] > 0:
                    anchor["rect"] = parsed_rect
        if round_n > 0:
            anchor["node_id"] = _anchor_node_id(round_n, index, selector)
            anchor["features"] = _anchor_features(item, tag)
        out.append(anchor)
    return out[:40]


def _parse_visual_edits(raw: str, source_hash: str, route_url: str = "") -> dict[str, Any]:
    """Parse pending React/WebMCP edits; malformed batches fail closed."""
    if not raw or not raw.strip():
        return normalize_visual_batch({}, source_hash=source_hash, route_url=route_url)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VisualBatchError("visual_edits_json is invalid JSON") from exc
    if isinstance(data, dict) and data.get("edits") and (not data.get("sourceHash") or "routeUrl" not in data):
        raise VisualBatchError("visual edit batch is missing its source binding")
    return normalize_visual_batch(data, source_hash=source_hash, route_url=route_url)


def _parse_criteria_review(raw: str) -> list[dict[str, Any]]:
    if not raw or not raw.strip():
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        criterion_id = str(item.get("id") or "").strip()
        if not criterion_id:
            continue
        out.append({
            "id": criterion_id[:120],
            "title": str(item.get("title") or "").strip()[:240],
            "checked": item.get("checked") is True,
        })
    return out[:80]


def _scene_intent_from_choice(choice: str) -> str:
    folded = (choice or "").casefold()
    if choice == "__abort__":
        return "abort"
    if folded in {label.casefold() for label in SKIP_LABELS}:
        return "skip"
    if folded in {label.casefold() for label in REVISE_LABELS}:
        return "revise"
    if folded in {label.casefold() for label in CONFIRM_LABELS}:
        return "confirm"
    return "abort"


def _scene_set_binding(context: dict[str, Any]) -> dict[str, Any]:
    return {
        "setId": context["setId"],
        "revision": context["revision"],
        "setDigest": context["setDigest"],
        "round": context["round"],
    }


def _scene_binding(context: dict[str, Any]) -> dict[str, Any]:
    return {
        **_scene_set_binding(context),
        "sceneId": context["scene"]["id"],
        "sourceId": context["scene"]["sourceId"],
        "sourceHash": context["sourceHash"],
        "routeUrl": context.get("routeUrl", ""),
        "activationId": context["activationId"],
    }


def _scene_submission_from_form(
    form: dict[str, list[str]], context: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    """Build and structurally validate the collection submission.

    Structure and the confirm preconditions are checked here, before the
    one-time token is consumed. A malformed or uncovered submission therefore
    leaves the round retryable and never reaches the transaction or the source
    observation path.

    Two payload shapes are accepted: the T-173 shell sends ``scenes`` plus the
    per-request receipt arrays (the server owns the binding, intent and global
    feedback); the T-172 single-scene shape (``sceneId`` + ``inspection``)
    stays valid for one document-only declared scene and is rebuilt from the
    form. That compatibility shape never receives real bridge observations, so
    every receipt it synthesizes is marked ``compat-`` and its inspection
    actor defaults to ``compat``: it must stay distinguishable from a real
    human activation record (F46/spec 133/177).
    """
    raw_review = (form.get("scene_set_review_json") or ["{}"])[0]
    try:
        review = json.loads(raw_review)
    except json.JSONDecodeError:
        return {}, "scene review payload is not valid JSON"
    if not isinstance(review, dict):
        return {}, "scene review payload must be an object"
    choice = (form.get("choice") or ["__abort__"])[0]
    intent = _scene_intent_from_choice(choice)
    feedback = (form.get("feedback") or [""])[0]
    declaration = context["declaration"]

    if "scenes" in review:
        return _multi_scene_submission(
            review, intent, feedback, context
        )

    if review.get("sceneId") != context["scene"]["id"]:
        return {}, "scene review payload names an unknown scene"
    declaration_scene = next(
        (
            scene for scene in declaration["scenes"]
            if scene["id"] == context["scene"]["id"]
        ),
        None,
    )
    if (
        declaration_scene is None
        or declaration_scene["activation"]["kind"] != "document"
    ):
        # P-11/S-10: this compatibility shape synthesizes receipts; it can
        # never stand in for a bridge activation that must observe checks.
        return {}, (
            "the legacy single-scene payload only supports document scenes; "
            "a bridge scene must send the scenes payload with real activation "
            "receipts"
        )
    inspection = review.get("inspection")
    if intent == "confirm" and not isinstance(inspection, dict):
        return {}, "mark the scene as checked before confirming"
    if intent == "confirm" and inspection.get("reviewRevision") != 1:
        return {}, "inspection does not match the current review revision"
    anchors_raw = (form.get("anchors_json") or ["[]"])[0]
    try:
        parsed_anchors = _parse_anchors(anchors_raw, int(context["round"]))
    except AnchorParseError as exc:
        return {}, str(exc)
    scene_binding = _scene_binding(context)
    anchor_records: list[dict[str, Any]] = []
    for index, anchor in enumerate(parsed_anchors):
        rect = anchor.get("rect") or {"x": 0, "y": 0, "width": 1, "height": 1}
        anchor_records.append({
            "anchorId": f"anchor-{index + 1}",
            "binding": dict(scene_binding),
            "stateReceiptId": f"compat-capture-{index + 1}",
            "selector": anchor["selector"],
            "comment": anchor["comment"],
            "label": anchor.get("label", ""),
            "tag": anchor.get("tag", ""),
            "geometry": {
                "rect": {
                    "x": float(rect.get("x", 0)),
                    "y": float(rect.get("y", 0)),
                    "width": float(rect.get("width", 1)),
                    "height": float(rect.get("height", 1)),
                },
                "coordinateSpace": "frame-viewport-css-px",
                "viewport": {"width": 1024, "height": 768, "dpr": 1},
                "scroll": {"x": 0, "y": 0},
                "shellScale": 1,
            },
        })
    review_revision = review.get("reviewRevision")
    if not isinstance(review_revision, int) or isinstance(review_revision, bool):
        review_revision = 1
    state_receipts: list[dict[str, Any]] = []
    for index in range(len(anchor_records)):
        state_receipts.append({
            "binding": dict(scene_binding),
            "requestId": f"compat-capture-{index + 1}",
            "stateEpoch": 1,
            "purpose": "capture",
            "status": "valid",
            "observations": [],
        })
    state_receipts.append({
        "binding": dict(scene_binding),
        "requestId": "compat-inspect-1",
        "stateEpoch": 1,
        "purpose": "inspect",
        "status": "valid",
        "observations": [],
    })
    state_receipts.append({
        "binding": dict(scene_binding),
        "requestId": "compat-submit-1",
        "stateEpoch": 1,
        "purpose": "submit",
        "status": "valid",
        "observations": [],
    })
    built_inspection = None
    if isinstance(inspection, dict):
        built_inspection = {
            "activationId": context["activationId"],
            "stateReceiptId": "compat-inspect-1",
            "reviewRevision": review_revision,
            "actor": str(inspection.get("actor") or "compat"),
            "inspectedAt": str(
                inspection.get("inspectedAt") or "2026-12-06T00:00:00+08:00"
            ),
        }
    submission: dict[str, Any] = {
        "schemaVersion": 1,
        "binding": _scene_set_binding(context),
        "intent": intent,
        "selectedDirectionId": None,
        "globalFeedback": feedback,
        "scenes": [{
            "sceneId": context["scene"]["id"],
            "lastBinding": dict(scene_binding),
            "reviewRevision": review_revision,
            "anchors": anchor_records,
            "feedback": [],
            "visualBatches": [],
            "replayReceipts": [],
            "inspection": built_inspection,
        }],
        "activationReceipts": [{
            "binding": dict(scene_binding),
            "requestId": "compat-activation-1",
            "status": "active",
            "stateEpoch": 1,
            "observations": [],
        }],
        "stateReceipts": state_receipts,
        "invalidations": [],
        "leaveReceipts": [],
        "pending": {"settledRequestIds": [], "unresolvedRequestIds": []},
        "errors": [],
    }
    source_facts = []
    if context.get("sourceHash"):
        source_facts.append({
            "sourceId": context["scene"]["sourceId"],
            "sourceHash": context["sourceHash"],
            "routeUrl": context.get("routeUrl", ""),
        })
    try:
        normalized = scene_set.normalize_submission(
            submission, declaration, _scene_set_binding(context),
            source_facts or None,
        )
    except scene_set.SceneSetError as exc:
        return {}, str(exc)
    if intent == "confirm":
        # The legacy single-scene shape runs the same confirm-precondition
        # owner as the multi-scene payload, before the one-time token is
        # consumed (F14). Otherwise an empty confirm would burn the token and
        # only fail later in the transaction.
        error = _confirm_preconditions(declaration, normalized, context)
        if error:
            return {}, error
    return normalized, ""


def _declared_source_path(context: dict[str, Any], location: str) -> Path:
    """Resolve a recorded source location (frozen copies are preview-relative)."""
    path = Path(location)
    if path.is_absolute():
        return path
    base = context.get("previewDir")
    if isinstance(base, str) and base:
        return Path(base) / path
    return path


def _confirm_preconditions(
    declaration: dict[str, Any], normalized: dict[str, Any],
    context: dict[str, Any],
) -> str:
    """The confirm row of the intent table, before the token is consumed.

    One owner for both payload shapes (S-12/F14): the floor and coverage
    blockers run first, then every declared source is re-observed so a drift
    cannot be discovered only after the one-time token was spent (P-12).
    """
    floor_inputs = scene_set.floor_inputs(declaration, normalized)
    floor = evaluate_feedback_floor(
        scene_set.floor_feedback_text(normalized, floor_inputs),
        floor_inputs["anchors"],
        has_visual_edits=floor_inputs["hasVisualEdits"],
    )
    blockers = scene_set.confirm_blockers(
        declaration, normalized,
        floor_pass=floor.passed, floor_failure=floor.reason,
    )
    if blockers:
        return blockers[0]["message"]
    payloads = context.get("sourcePayloads") or {}
    declared_sources = {
        item["id"]: item for item in declaration.get("sources", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    for source in context.get("sources") or []:
        source_id = source.get("sourceId") or ""
        # Re-read the same bytes the transaction's ``_current_validity``
        # reads: the primary source's original path, or an extra source's
        # declared path/html. Reading the frozen copy here reported "current"
        # for an extra file that changed while the review was open, and the
        # transaction then marked the round stale after the token was spent
        # (F38). Inline html has no external bytes to drift.
        raw: bytes | None = None
        path: Path | None = None
        if source_id == "primary":
            location = source.get("location") or ""
            if location:
                path = _declared_source_path(context, location)
        else:
            declared = declared_sources.get(source_id) or {}
            if isinstance(declared.get("path"), str):
                path = Path(declared["path"])
            elif isinstance(declared.get("html"), str):
                raw = declared["html"].encode("utf-8")
        if path is None and raw is None:
            payload = payloads.get(source_id)
            if payload is not None:
                raw = payload
        if source.get("kind") == "live-route":
            route = source.get("routeUrl") or ""
            if not route:
                return "a declared live route has no URL; start a new round"
            try:
                if path is not None:
                    observed = observe_visual_source(path, route)
                elif raw is not None:
                    observed = observe_route(route, prototype_html_digest(raw))
                else:
                    return (
                        "a declared live route has no observed bytes; "
                        "start a new round"
                    )
            except (VisualBatchError, OSError, ValueError):
                return (
                    "a declared source could not be observed before "
                    "confirmation; start a new round"
                )
            if observed != source.get("sourceHash"):
                return (
                    "a declared source changed before confirmation; start a "
                    "new round"
                )
            continue
        if raw is None:
            if path is None:
                # An inline source with no external bytes cannot drift.
                continue
            try:
                raw = path.read_bytes()
            except OSError:
                return (
                    "a declared source changed before confirmation; "
                    "start a new round"
                )
        if prototype_html_digest(raw) != source.get("sourceHash"):
            return (
                "a declared source changed before confirmation; start a new round"
            )
    return ""


def _multi_scene_submission(
    review: dict[str, Any], intent: str, feedback: str,
    context: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """Validate the T-173 shell payload and enforce confirm preconditions."""
    declaration = context["declaration"]
    round_binding = _scene_set_binding(context)
    payload = dict(review)
    # Validate the client's own claims instead of overwriting them: a silent
    # rewrite would accept an unknown version or a forged binding and only
    # fail much later, after the round looked valid (F34/spec 244/252).
    if "sceneId" in payload:
        return {}, (
            "scene review payload mixes the single-scene and collection shapes"
        )
    if payload.get("schemaVersion", scene_set.SUBMISSION_SCHEMA_VERSION) != (
        scene_set.SUBMISSION_SCHEMA_VERSION
    ):
        return {}, "scene review payload declares an unsupported version"
    if "binding" in payload and payload["binding"] != round_binding:
        return {}, "scene review binding does not match this round"
    if "intent" in payload and payload["intent"] != intent:
        return {}, "scene review intent does not match the chosen disposition"
    # The server owns these values; a payload that omits them is the documented
    # shell shape (older collectors send only scenes + receipts). The form's
    # feedback field is the single owner of the global text, and the shipped
    # shell deliberately leaves the payload copy empty, so it is not compared.
    payload["schemaVersion"] = scene_set.SUBMISSION_SCHEMA_VERSION
    payload["binding"] = round_binding
    payload["intent"] = intent
    payload["globalFeedback"] = feedback
    try:
        normalized = scene_set.normalize_submission(
            payload, declaration, _scene_set_binding(context),
            context.get("sources") or None,
        )
    except scene_set.SceneSetError as exc:
        return {}, str(exc)
    if intent != "confirm":
        return normalized, ""
    error = _confirm_preconditions(declaration, normalized, context)
    if error:
        return {}, error
    return normalized, ""


def _timeout_scene_submission(context: dict[str, Any]) -> dict[str, Any]:
    declaration = context["declaration"]
    scenes = []
    for scene in declaration["scenes"]:
        scenes.append({
            "sceneId": scene["id"],
            "lastBinding": None,
            "reviewRevision": 0,
            "anchors": [],
            "feedback": [],
            "visualBatches": [],
            "replayReceipts": [],
            "inspection": None,
        })
    return {
        "schemaVersion": 1,
        "binding": _scene_set_binding(context),
        "intent": "abort",
        "selectedDirectionId": None,
        "globalFeedback": "",
        "scenes": scenes,
        "activationReceipts": [],
        "stateReceipts": [],
        "invalidations": [],
        "leaveReceipts": [],
        "pending": {"settledRequestIds": [], "unresolvedRequestIds": []},
        "errors": [{
            "code": "timeout",
            "sceneId": context["scene"]["id"],
            "requestId": "activation-1",
            "reason": "timeout waiting for user",
            "retryable": True,
        }],
    }


def _done_page_html() -> bytes:
    # Owned Chromium is killed by the server after submit; JS is best-effort only.
    # Use unique %markers + str.replace (not .format) so the CSS/JS braces don't
    # need escaping.
    html_text = """<!DOCTYPE html><html lang="%html_lang%"><head><meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>%done_title%</title>
<style>
body{margin:0;min-height:100vh;display:grid;place-items:center;
font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;
background:#0f1218;color:#e5e7eb}
.card{width:min(420px,92vw);padding:28px 24px;border-radius:14px;
background:#171b24;border:1px solid #2c3444;text-align:center}
h1{margin:0 0 8px;font-size:18px;font-weight:650;letter-spacing:-.02em}
p{margin:0;color:#9aa3b2;font-size:13px}
.ok{display:inline-flex;align-items:center;justify-content:center;
width:40px;height:40px;border-radius:999px;margin-bottom:14px;
background:rgba(20,184,166,.14);color:#5eead4;font-weight:700}
</style>
<script>
setTimeout(function () {
  try { window.open("", "_self"); window.close(); } catch (e) {}
  try { window.close(); } catch (e) {}
}, 200);
</script>
</head><body><div class="card">
<div class="ok" aria-hidden="true">OK</div>
<h1>%done_title%</h1><p>%done_body%</p>
</div></body></html>"""
    return (
        html_text.replace("%html_lang%", lang())
        .replace("%done_title%", t("done_title"))
        .replace("%done_body%", t("done_body"))
    ).encode("utf-8")


# G5: the parent control form's opening tag — a stable hook for token
# injection. control.py owns the template; we only splice hidden fields in.
_FORM_MARKER = '<form method="POST" action="/decide" id="dpb-decide-form">'


def _inject_token_fields(control_html: str, token: str, round_n: int) -> str:
    """Insert hidden dpb_token + dpb_round fields into the control form (G5).

    The token is the parent page's proof-of-origin; the round binds it to this
    preview session. Spliced in post-template so control.py stays untouched
    (sibling agents own its contents).
    """
    safe_token = html.escape(token, quote=True)
    fields = (
        f'<input type="hidden" name="dpb_token" value="{safe_token}"/>'
        f'<input type="hidden" name="dpb_round" value="{round_n}"/>'
    )
    if _FORM_MARKER in control_html:
        return control_html.replace(_FORM_MARKER, _FORM_MARKER + fields, 1)
    # Defensive fallback: anchor to any <form ...> open tag if the template
    # marker ever moves. Lambda keeps the replacement literal (no backslash
    # expansion of the HTML/JS payload).
    return re.sub(
        r"(<form\b[^>]*>)",
        lambda m: m.group(1) + fields,
        control_html,
        count=1,
    )


def _build_parent_page(
    prototype_html: str, control_html: str, *, live_route_url: str = "",
    visual_binding: dict[str, str] | None = None, frame_src: str = "",
) -> str:
    """Build the trusted parent document (G5 trust boundary).

    The parent renders only the control bar; the prototype is isolated inside
    a sandboxed iframe: srcdoc for artifacts, src for an explicitly opted-in
    loopback live route whose host embeds the bridge. ``allow-same-origin`` is
    deliberately omitted so the iframe is treated as a unique opaque origin and
    prototype scripts cannot reach the parent DOM — where the one-time decision
    token lives as a hidden form field.

    The pin-to-annotate bridge (``BRIDGE_SCRIPT``, pin_bridge.py) is appended
    to the prototype BEFORE escaping so it executes inside the iframe document,
    where it can see the prototype DOM. While pin mode is on it captures
    clicks/hover, computes a cssPath selector on its own side of the trust
    boundary, and postMessages ``{selector, tag}`` to the parent — restoring
    anchor collection that G5's cross-origin boundary took away (the parent
    can no longer see iframe clicks or traverse iframe DOM). The parent pushes
    the pin state back down (``dpbPinState``) so the bridge only intercepts
    while the user is actually picking (#56), and drives cross-origin
    locate/badges (``dpbPinLocate`` / ``dpbPinAnchors``, #57 scheme A). The
    bridge never touches ``parent.document`` or the token; postMessage is its
    only outbound channel (verified by test_browser_control).
    """
    # html.escape neutralizes every </script> (and quote) in both the prototype
    # and the bridge trailer to entity form inside the srcdoc ATTRIBUTE, so the
    # prototype's own script boundaries cannot leak across and truncate the
    # bridge. The browser decodes the entities when rendering the iframe
    # document, restoring the original <script>...</script> blocks. This is the
    # attribute-escaping context (safe); it is NOT the inline-<script> context
    # where </script> would need splitting.
    live_route_url = validate_live_route_url(live_route_url) if live_route_url else ""
    # The bridge reads DPBUI.pure, and the iframe is a unique opaque origin
    # that cannot see the parent page's copy, so the shared core ships into
    # the frame document ahead of the bridge — same bytes, second inline.
    frame_source = ('src="' + html.escape(frame_src, quote=True) if frame_src else
                    ('src="' + html.escape(live_route_url, quote=True) if live_route_url else
                     'srcdoc="' + html.escape(
                         prototype_html + "<script>" + _load_shared_core() + "</script>"
                         + BRIDGE_SCRIPT, quote=True)))
    visual_binding = visual_binding or {
        "sourceHash": prototype_html_digest(prototype_html.encode("utf-8")),
        "routeUrl": live_route_url,
    }
    binding_script = "<script>window.DPB_VISUAL_BINDING = " + json.dumps(visual_binding).replace("<", "\\u003c") + ";</script>"
    # String concatenation (not .format): the CSS braces are literal here, and
    # concatenation sidesteps the format()-on-HTML brace-escaping trap.
    return (
        '<!DOCTYPE html><html data-dpb-shell lang="' + lang() + '"><head>'
        '<meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
        "<title>" + html.escape(t("app_title")) + "</title>"
        "<style>"
        "html,body{margin:0;padding:0;height:100%;background:#0f1218;}"
        # v9 shell: the control script relocates the frame into the artboard
        # (#dpb-artboard-inner); until then it stays out of the layout so the
        # shell paints first without a full-viewport flash.
        ".dpb-proto-frame{display:none;}"
        "</style></head><body>"
        + binding_script + control_html
        + '<iframe class="dpb-proto-frame" sandbox="allow-scripts" '
        + frame_source
        + '" title="' + html.escape(t("prototype_label"), quote=True) + '"></iframe>'
        + "</body></html>"
    )


DEFAULT_PREVIEW_PORT = 4619

# Chromium refuses to navigate to these (net::ERR_UNSAFE_PORT), so an ephemeral
# port that lands here leaves the review round impossible to open.
_BROWSER_BLOCKED_PORTS = frozenset({
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79,
    87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137,
    139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540,
    548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049,
    3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679,
    6697, 10080,
})


class _PreviewHTTPServer(HTTPServer):
    """Preview server whose bind is exclusive where reuse would alias a live peer.

    ``http.server.HTTPServer`` sets ``allow_reuse_address`` (SO_REUSEADDR). On
    POSIX that still refuses a port another socket is actively listening on, so
    the documented ephemeral fallback in ``_bind_preview_server`` works. On
    Windows SO_REUSEADDR *allows* that bind, so two concurrent previews silently
    aliased one origin and both reported the same ``server_address[1]``: a
    browser could then be served the other session's control shell, whose iframe
    points at the other session's live route (observed as an adapter iframe-src
    mismatch), and a submission could reach the wrong session. Disabling reuse on
    Windows makes a taken port raise, so the fallback runs as documented; a port
    still in TIME_WAIT also falls back there, which is the safe direction.
    """

    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if os.name == "nt":
            # Without reuse the bind is already strict; EXCLUSIVEADDRUSE also
            # stops another local process that sets SO_REUSEADDR from binding
            # the port this preview is listening on (Windows-only option).
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        bind_without_dns(self)


def _bind_preview_server(handler: type) -> HTTPServer:
    """Bind the preview HTTP server (fixed default port, ephemeral fallback).

    A fixed default keeps the control shell on one origin across rounds, so
    localStorage (onboarding seen-flag, drafts) persists between preview
    rounds; fall back to an ephemeral port when it is taken (concurrent
    previews). DESIGN_PLAYBOOK_PREVIEW_PORT overrides; 0 forces ephemeral.
    """
    port = int(os.environ.get("DESIGN_PLAYBOOK_PREVIEW_PORT", str(DEFAULT_PREVIEW_PORT)))
    try:
        return _PreviewHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        for _ in range(20):
            server = _PreviewHTTPServer(("127.0.0.1", 0), handler)
            if server.server_address[1] not in _BROWSER_BLOCKED_PORTS:
                return server
            server.server_close()
        raise RuntimeError("no browser-safe ephemeral port for the preview server")


def _collection_sources(
    context: dict[str, Any],
) -> tuple[dict[str, bytes], str]:
    """Prepare the declared local sources for serving inside the sandbox.

    Only sources the caller declared (and the transaction already observed)
    are addressable. Each served document is the observed bytes plus the pin
    bridge, so a document/bridge activation always has the protocol present.
    Live-route sources are not proxied: the frame points at the explicit
    loopback route and the host must embed the same bridge.
    """
    declaration = context["declaration"]
    payloads = context.get("sourcePayloads") or {}
    sources = {
        item["sourceId"]: item for item in context.get("sources", [])
    }
    served: dict[str, bytes] = {}
    for source_id, source in sources.items():
        if source.get("kind") == "live-route":
            continue
        raw = payloads.get(source_id)
        if raw is None:
            raise RuntimeError(
                f"declared source {source_id} has no observed bytes"
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RuntimeError(
                f"declared source {source_id} is not UTF-8 HTML"
            ) from exc
        bridged = (
            text + "<script>" + _load_shared_core() + "</script>" + BRIDGE_SCRIPT
        )
        served[source_id] = bridged.encode("utf-8")
    initial_scene = next(
        scene for scene in declaration["scenes"]
        if scene["id"] == declaration["initialSceneId"]
    )
    initial_source = sources[initial_scene["sourceId"]]
    return served, initial_source["frameUrl"]


def collect_review(
    prototype: Path,
    summary: str,
    options: list[str],
    round_n: int,
    browser_adapter: BrowserInteraction | None = None,
    *,
    criteria: list[dict[str, str]] | None = None,
    criteria_reason: str = "",
    live_route_url: str = "",
    scene_set_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serve prototype + control form; block until user submits or aborts.

    Stage 6 only (ADR-0034): this owns the review round - the page, the
    one-time decision token, and the teardown of browser and server. The
    Stage 9 static handoff is a separate Evidence-owned projection built
    from durable run artifacts by ``mcp/evidence/handoff.py``; it shares
    no process, port, or lifecycle with this session.
    """
    live_route_url = validate_live_route_url(live_route_url) if live_route_url else ""
    adapter = browser_adapter or OwnedBrowserAdapter()
    result: dict[str, Any] = {
        "choice": "",
        "feedback": "",
        "aborted": True,
        "anchors": [],
    }
    done = threading.Event()

    # TOCTOU fix: read bytes once, hash (LF-normalized), then decode for display
    raw_bytes = prototype.read_bytes()
    prototype_html_hash = prototype_html_digest(raw_bytes)
    prototype_html = raw_bytes.decode("utf-8")
    result["prototype_html_hash"] = prototype_html_hash

    # Hash the collector observed live for the accepted batch. The transaction
    # records the handoff against this instead of fetching the route a second
    # time microseconds later, which could only disagree by racing itself.
    visual_source_hash = ""

    def with_prototype_hash(submission: dict[str, Any]) -> dict[str, Any]:
        submission["prototype_html_hash"] = prototype_html_hash
        if visual_source_hash:
            submission["visual_source_hash"] = visual_source_hash
        return submission

    control = _build_control(
        round_n,
        summary.strip(),
        options,
        criteria=criteria,
        criteria_reason=criteria_reason,
        scene_set=scene_set_context,
    )
    # G5 trust boundary: one-time token + first-decision-wins session. The
    # token renders as a hidden field in the PARENT control form (trusted);
    # the sandboxed prototype iframe cannot read it, so a forged
    # fetch('/decide', ...) arrives without proof and fails closed.
    token = _generate_decision_token()
    control = _inject_token_fields(control, token, round_n)
    visual_hash = observe_visual_source(prototype, live_route_url) if live_route_url else prototype_html_hash
    collection_sources: dict[str, bytes] | None = None
    frame_src = ""
    if scene_set_context is not None and scene_set_context.get("sources"):
        collection_sources, frame_src = _collection_sources(scene_set_context)
    page = _build_parent_page(prototype_html, control, live_route_url=live_route_url,
                              visual_binding={"sourceHash": visual_hash, "routeUrl": live_route_url},
                              frame_src=frame_src)
    session = _DecisionSession(round_n, token)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
            _log("http: " + (fmt % args))

        def finish(self) -> None:
            super().finish()
            finish_gracefully(self.connection)

        def do_GET(self) -> None:  # noqa: N802
            # Stage 6 only (ADR-0034): the review page. Delivery routes
            # (/static-handoff, /export-zip, /disclosure-review.json) are gone
            # with the Stage 9 handoff - served nowhere near this server.
            if collection_sources is not None and self.path.startswith(
                "/source/"
            ):
                source_id = self.path[len("/source/"):]
                data = collection_sources.get(source_id)
                if data is None:
                    self.send_error(404)
                    return
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                # A source document is untrusted prototype HTML served on the
                # same origin as the control page, where the one-time token
                # lives. CSP sandbox keeps it renderable inside the framed
                # review, while a top-level navigation is forced into an
                # opaque origin that cannot read the token (F43/R09).
                self.send_header(
                    "Content-Security-Policy", "sandbox allow-scripts"
                )
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                return
            if self.path not in ("/", "/index.html"):
                self.send_error(404)
                return
            data = page.encode("utf-8")
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:  # noqa: N802
            nonlocal result, visual_source_hash
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            form = parse_qs(body)
            choice = (form.get("choice") or ["__abort__"])[0]
            feedback = (form.get("feedback") or [""])[0]
            try:
                posted_round = int((form.get("dpb_round") or [""])[0])
            except (ValueError, TypeError):
                posted_round = -1
            anchors: list[dict[str, Any]] = []
            anchors_error = ""
            try:
                anchors = _parse_anchors(
                    (form.get("anchors_json") or ["[]"])[0], posted_round
                )
            except AnchorParseError as exc:
                anchors_error = str(exc)
            criteria_review = _parse_criteria_review(
                (form.get("criteria_json") or ["[]"])[0]
            )
            posted_token = (form.get("dpb_token") or [None])[0]
            # Only a POST that proves trusted-form origin may make this server do
            # outbound work: observe_visual_source fetches the live route, so an
            # unauthenticated POST must not reach it (a forged cross-origin fetch
            # could otherwise make every preview pay for a route round trip).
            proven = session.proven(posted_round, posted_token)
            if scene_set_context is not None:
                if not proven:
                    # A wrong/missing/reused token must not make the server
                    # read declared local sources or observe a live route
                    # (P-12). Record the token rejection and stop here.
                    session.validate(posted_round, posted_token)
                    submission, scene_error = {}, ""
                    validated = False
                else:
                    submission, scene_error = _scene_submission_from_form(
                        form, scene_set_context
                    )
                    validated = False if scene_error else session.validate(
                        posted_round, posted_token
                    )
                if scene_error:
                    if not session.locked:
                        result = {
                            "scene_set_submission": None,
                            "prototype_html_hash": prototype_html_hash,
                            "rejected": True,
                            "rejection": scene_error,
                            "aborted": True,
                            "timeout": False,
                        }
                    reply = (
                        '<!doctype html><meta charset="utf-8"><h1>'
                        + t("visual_stale")
                        + '</h1><p role="alert">'
                        + html.escape(scene_error)
                        + "</p>"
                    ).encode("utf-8")
                elif not validated:
                    if not session.locked:
                        result = {
                            "scene_set_submission": None,
                            "prototype_html_hash": prototype_html_hash,
                            "rejected": True,
                            "rejection": session.last_rejection,
                            "aborted": True,
                            "timeout": False,
                        }
                    reply = _done_page_html()
                else:
                    result = {
                        "scene_set_submission": submission,
                        "prototype_html_hash": prototype_html_hash,
                        "timeout": False,
                        "choice": choice,
                        "feedback": feedback,
                        "anchors": anchors,
                        "aborted": submission["intent"] == "abort",
                    }
                    reply = _done_page_html()
                self.close_connection = True
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(reply)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(reply)
                self.wfile.flush()
                if validated:
                    done.set()
                return
            visual_edits: dict[str, Any] = normalize_visual_batch(
                {}, source_hash=prototype_html_hash
            )
            visual_edits_error = ""
            if proven and not anchors_error:
                try:
                    visual_source_hash = observe_visual_source(prototype, live_route_url)
                    visual_edits = _parse_visual_edits(
                        (form.get("visual_edits_json") or [""])[0],
                        visual_source_hash,
                        live_route_url,
                    )
                except (VisualBatchError, OSError) as exc:
                    visual_edits_error = str(exc)
            # An unusable anchor list or edit batch must fail closed BEFORE the
            # one-time token is spent. validate() consumes the session on a valid
            # token, so rejecting afterwards would burn the round and leave the
            # reviewer with no way to retry from the real form.
            validated = (
                False
                if anchors_error or visual_edits_error
                else session.validate(posted_round, posted_token)
            )
            if anchors_error or visual_edits_error:
                if not session.locked:
                    result = with_prototype_hash(
                        {
                            "choice": "",
                            "feedback": feedback,
                            "aborted": False,
                            "anchors": anchors,
                            "criteria_review": criteria_review,
                            "visual_edits": visual_edits,
                            "visual_edits_error": visual_edits_error,
                            "rejected": True,
                            "rejection": anchors_error or visual_edits_error,
                            "floor_failure": anchors_error or visual_edits_error,
                        }
                    )
            elif not validated:
                # Fail closed: missing / reused / mismatched token -> NOT confirmed.
                # First-decision-wins also guards the shared ``result`` slot:
                # once a valid POST owns the result, a later rejected POST (replay,
                # mismatch) must NOT clobber it — otherwise a double-click or
                # browser retry after a valid confirm overwrites the confirmed
                # result with an aborted/rejected one and G5 fails despite the
                # user's confirm. Only mutate ``result`` before any valid
                # decision has landed (session not yet locked).
                if not session.locked:
                    result = with_prototype_hash(
                        {
                            "choice": "",
                            "feedback": feedback,
                            "aborted": True,
                            "anchors": anchors,
                            "criteria_review": criteria_review,
                            "visual_edits": visual_edits,
                            "visual_edits_error": visual_edits_error,
                            "rejected": True,
                            "rejection": session.last_rejection,
                        }
                    )
            else:
                result = with_prototype_hash(
                    {
                        "choice": choice,
                        "feedback": feedback,
                        "aborted": choice == "__abort__",
                        "anchors": anchors,
                        "criteria_review": criteria_review,
                        "visual_edits": visual_edits,
                        "visual_edits_error": visual_edits_error,
                    }
                )
            reply = _done_page_html()
            if visual_edits_error or anchors_error:
                # Keep a rejection visible; the successful response auto-closes.
                reply = ('<!doctype html><meta charset="utf-8"><h1>' + t("visual_stale") +
                         '</h1><p role="alert">' + html.escape(visual_edits_error or anchors_error) + "</p>").encode("utf-8")
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(reply)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(reply)
            self.wfile.flush()
            # MEDIUM-1 (secure-ship-0.4.4) anti-DoS: only end the session when
            # the POST proves trusted-form origin — validated (first valid
            # decision) OR carried a dpb_token at all (real control-form
            # submit, even on replay/mismatch). A forged cross-origin fetch
            # arrives with no token (sandboxed iframe cannot read the hidden
            # field); responding 200 keeps it quiet, but the server stays
            # alive so the real user can still confirm. Unconditional
            # done.set() here let one forged POST abort every preview before
            # the user clicked anything. Fail-closed semantics above are
            # unchanged — only session termination is now gated.
            if validated or (proven and visual_edits_error):
                # A refused edit batch ends the round: the source moved under the
                # review, so no retry can succeed and the caller must receive the
                # structured refusal. The token stays unspent anyway, so nothing
                # about the round was consumed. An unusable anchor list does NOT
                # end it: that one the reviewer can fix and resubmit.
                done.set()

    server = _bind_preview_server(Handler)
    port = server.server_address[1]
    thread = threading.Thread(
        target=server.serve_forever, name="dpb-preview-http", daemon=True
    )
    thread.start()
    url = f"http://127.0.0.1:{port}/"
    _log(f"preview UI at {url}")
    handle = adapter.open(url)
    try:
        if not done.wait(timeout=1800):
            if scene_set_context is not None:
                result = {
                    "scene_set_submission": _timeout_scene_submission(
                        scene_set_context
                    ),
                    "prototype_html_hash": prototype_html_hash,
                    "timeout": True,
                    "aborted": True,
                }
            else:
                result = with_prototype_hash(
                    {
                        "choice": "",
                        "feedback": "timeout waiting for user",
                        # T-086: mark the timeout so the transaction never
                        # evaluates this system text against the ADR-0008 floor.
                        "timeout": True,
                        "aborted": True,
                        "anchors": [],
                    }
                )
    finally:
        # Close the owned Chromium first so keep-alive sockets cannot block
        # HTTPServer.shutdown; the response is already flushed before
        # done.set(). The adapter hides window-hide + process kill + profile
        # cleanup behind the seam; HTTP stop stays here so a bound MCP call
        # always returns even if the adapter raises.
        try:
            adapter.close(handle)
        finally:
            _stop_http_server(server, thread, timeout_s=1.5)
    return result
