"""Confirm control-bar resources, builder, and feedback formatting.

Sibling module split from server.py. Loads bundled HTML/CSS/JS resources,
builds locale-aware adaptive-theme controls for runtime and frontend tests,
and formats structured annotation feedback.
"""
from __future__ import annotations

import html as html_lib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from design_playbook.mcp.preview.i18n import (
    CONFIRM_LABELS,
    REVISE_LABELS,
    SKIP_LABELS,
    t,
)
from design_playbook.mcp.preview.visual_batch import (
    SCHEMA_VERSION,
    STATUS_PENDING,
)

HERE = Path(__file__).resolve().parent


def _first_text(*values: object) -> str:
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _normalise_criteria(criteria: list[dict[str, Any]] | None) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for criterion in criteria or []:
        if not isinstance(criterion, dict):
            continue
        criterion_id = str(
            criterion.get("id") or criterion.get("criterion_id") or ""
        ).strip()
        if not criterion_id:
            continue
        # Criteria copy is authored by the run, so a bilingual run supplies both
        # languages and a single-language run keeps working: each locale falls
        # back to the plain field and then to the other locale.
        title = _first_text(criterion.get("title"))
        then = _first_text(criterion.get("then"))
        items.append({
            "id": criterion_id,
            "title": title,
            "then": then,
            "title_zh": _first_text(
                criterion.get("title_zh"), title, criterion.get("title_en")
            ),
            "title_en": _first_text(
                criterion.get("title_en"), title, criterion.get("title_zh")
            ),
            "then_zh": _first_text(
                criterion.get("then_zh"), then, criterion.get("then_en")
            ),
            "then_en": _first_text(
                criterion.get("then_en"), then, criterion.get("then_zh")
            ),
        })
    return items


#: Why the criteria list is empty, as the message key the shell shows.
_CRITERIA_REASON_KEYS = {
    "report-unresolved": "criteria_unavailable_report",
    "spec-missing": "criteria_unavailable_spec",
    "spec-invalid": "criteria_unavailable_invalid",
}


def _render_criteria_cards(
    criteria: list[dict[str, str]], reason: str = ""
) -> str:
    if not criteria:
        key = _CRITERIA_REASON_KEYS.get(reason, "criteria_empty")
        return (
            f'<p class="dpb-spec-empty i18n" data-i18n="{key}">'
            f'{html_lib.escape(t(key))}</p>'
        )

    cards: list[str] = []
    for criterion in criteria:
        criterion_id = criterion["id"]
        label_zh = (
            f"{criterion_id}: {criterion['title_zh']}" if criterion["title_zh"] else criterion_id
        )
        label_en = (
            f"{criterion_id}: {criterion['title_en']}" if criterion["title_en"] else criterion_id
        )
        cards.append(
            '<article class="dpb-spec-card">'
            '<label class="dpb-spec-check-row">'
            '<input type="checkbox" class="dpb-criterion-check" '
            f'data-criterion-id="{html_lib.escape(criterion_id, quote=True)}" '
            f'data-criterion-title="{html_lib.escape(criterion["title"], quote=True)}" />'
            f'<span class="dpb-crit-zh">{html_lib.escape(label_zh)}</span>'
            f'<span class="dpb-crit-en">{html_lib.escape(label_en)}</span>'
            '</label>'
            f'<p><span class="dpb-crit-zh">{html_lib.escape(criterion["then_zh"])}</span>'
            f'<span class="dpb-crit-en">{html_lib.escape(criterion["then_en"])}</span></p>'
            '</article>'
        )
    return "\n".join(cards)


@lru_cache(maxsize=1)
def _load_resources() -> tuple[str, str, str, str]:
    """Load immutable frontend resources bundled beside this module."""
    try:
        html_tpl, css_tpl, js_tpl, review_tpl = tuple(
            (HERE / name).read_text(encoding="utf-8")
            for name in (
                "control.html",
                "control.css",
                "control.js",
                "control.review.js",
            )
        )
        marker = "/* DPB_REVIEW_INSERT */"
        if marker not in js_tpl:
            raise RuntimeError("control.js is missing the review insertion marker")
        js_tpl = js_tpl.replace(marker, review_tpl, 1)
        # The shared token file (mcp/_shared/tokens.css) comes first so
        # control.css reads the same palette the Run Console serves.
        tokens = (HERE.parent / "_shared" / "tokens.css").read_text(encoding="utf-8")
        css_tpl = tokens + "\n" + css_tpl
        return html_tpl, css_tpl, js_tpl, review_tpl
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(
            f"Failed to load preview control resources from {HERE}"
        ) from exc


@lru_cache(maxsize=1)
def _load_react_resources() -> tuple[str, str, str]:
    """Load the offline React editor runtime and mount script."""
    try:
        return tuple(
            (HERE / name).read_text(encoding="utf-8")
            for name in (
                "vendor/react.production.min.js",
                "vendor/react-dom.production.min.js",
                "control.react.js",
            )
        )
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(
            f"Failed to load React visual editor resources from {HERE}"
        ) from exc


@lru_cache(maxsize=1)
def _load_shared_core() -> str:
    """Load the canonical preference stores inlined ahead of the shell bundle."""
    try:
        return (HERE.parent / "_shared" / "dpbui-core.js").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(
            f"Failed to load shared UI core from {HERE.parent / '_shared'}"
        ) from exc


@lru_cache(maxsize=1)
def _load_visual_contract() -> str:
    """Load the generated wire-constant namespace inlined ahead of its readers."""
    try:
        return (HERE / "visual_contract.js").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(
            f"Failed to load the generated visual contract from {HERE}"
        ) from exc


@lru_cache(maxsize=1)
def _load_edit_ledger() -> str:
    """Load the edit-ledger module inlined ahead of the React editor."""
    try:
        return (HERE / "control.edits.js").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(
            f"Failed to load preview edit ledger resources from {HERE}"
        ) from exc


def _script_safe(value: str) -> str:
    """Keep an inline script payload from closing its containing tag."""
    return value.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _render_scene_nav(config: dict[str, Any]) -> str:
    """Server-render the scene navigation chrome (no decision authority).

    Directions are a radiogroup-like button group; scenes are a group whose
    direction-specific entries start hidden until their direction is chosen.
    The check action is explicit and disabled until the scene is active. The
    client shell owns phases, activation and receipts; this markup only gives
    it stable, keyboard-reachable hooks and the visible status slots.
    """
    directions = list(config.get("directions") or [])
    scenes = list(config.get("scenes") or [])
    directions_hidden = "" if directions else " hidden"
    parts: list[str] = [
        '<div class="dpb-scene-strip" id="dpb-scene-strip" role="region" '
        f'aria-label="{html_lib.escape(t("scene_region"))}">',
        f'<div class="dpb-scene-group dpb-scene-directions" id="dpb-scene-directions" '
        f'role="group" aria-label="{html_lib.escape(t("scene_directions"))}"'
        f"{directions_hidden}>",
        '<span class="dpb-scene-label" data-i18n="scene_directions">'
        f'{html_lib.escape(t("scene_directions"))}</span>',
    ]
    for direction in directions:
        parts.append(
            '<button type="button" class="dpb-scene-dir" '
            f'data-direction-id="{html_lib.escape(direction["id"], quote=True)}" '
            'aria-pressed="false">'
            f'{html_lib.escape(direction["label"])}</button>'
        )
    parts.append("</div>")
    parts.append(
        '<div class="dpb-scene-group dpb-scene-list" id="dpb-scene-list" '
        f'role="group" aria-label="{html_lib.escape(t("scene_scene_list"))}">'
        '<span class="dpb-scene-label" data-i18n="scene_scene_list">'
        f'{html_lib.escape(t("scene_scene_list"))}</span>'
    )
    for scene in scenes:
        direction_id = scene.get("directionId")
        hidden = " hidden" if direction_id is not None else ""
        current = scene["id"] == config.get("initialSceneId")
        parts.append(
            '<button type="button" class="dpb-scene-btn" '
            f'data-scene-id="{html_lib.escape(scene["id"], quote=True)}" '
            f'data-direction-id="'
            f'{html_lib.escape(direction_id or "", quote=True)}"'
            f'{hidden} aria-pressed="{"true" if current else "false"}">'
            f'{html_lib.escape(scene["label"])}</button>'
        )
    parts.append("</div>")
    parts.append(
        '<div class="dpb-scene-actions">'
        '<label class="dpb-scene-feedback-label" for="dpb-scene-feedback" '
        'data-i18n="scene_feedback_label">'
        f'{html_lib.escape(t("scene_feedback_label"))}</label>'
        '<textarea id="dpb-scene-feedback" rows="1" '
        'data-i18n-placeholder="scene_feedback_placeholder" '
        f'placeholder="{html_lib.escape(t("scene_feedback_placeholder"), quote=True)}" '
        'disabled></textarea>'
        '<button type="button" id="dpb-scene-check" aria-pressed="false" '
        'disabled data-i18n="scene_check">'
        f'{html_lib.escape(t("scene_check"))}</button>'
        '<button type="button" id="dpb-scene-reactivate" hidden data-i18n="scene_reactivate">'
        f'{html_lib.escape(t("scene_reactivate"))}</button>'
        '<button type="button" id="dpb-scene-cancel-nav" hidden '
        'data-i18n="scene_cancel_navigation">'
        f'{html_lib.escape(t("scene_cancel_navigation"))}</button>'
        '<span id="dpb-scene-status" role="status"></span>'
        '<span id="dpb-scene-coverage" role="status"></span>'
        "</div>"
        "</div>"
    )
    return "".join(parts)


def _build_control(
    round_n: int,
    summary: str,
    options: list[str],
    criteria: list[dict[str, Any]] | None = None,
    criteria_reason: str = "",
    scene_set: dict[str, Any] | None = None,
) -> str:
    """Build the injected confirm control-bar HTML (ADR-0008 floor-aware).

    Shared by collect_review (runtime) and test_floor_frontend
    (playwright) so the option/button markup is not duplicated across them.
    """
    confirm_cf = {c.casefold() for c in CONFIRM_LABELS}
    revise_cf = {r.casefold() for r in REVISE_LABELS}
    criteria_items = _normalise_criteria(criteria)
    criteria_hidden = html_lib.escape(
        json.dumps(
            [
                {"id": item["id"], "title": item["title"], "checked": False}
                for item in criteria_items
            ],
            ensure_ascii=False,
        ),
        quote=True,
    )
    visual_edits_hidden = html_lib.escape(
        json.dumps({
            "schemaVersion": SCHEMA_VERSION,
            "status": STATUS_PENDING,
            "edits": [],
        }),
        quote=True,
    )
    criteria_count = len(criteria_items)
    criteria_count_label = html_lib.escape(
        t("criteria_count", checked=0, total=criteria_count)
    )
    criteria_toggle_hidden = " hidden" if criteria_count == 0 else ""

    def label_key(opt: str) -> str | None:
        """Render known confirm/revise labels in the ACTIVE locale.

        The submitted value stays the raw option (CONFIRM/REVISE union sets
        still classify it); only the visible label is localized, so options
        a caller copied from another locale's docs cannot mix languages into
        an otherwise locale-consistent control bar.
        """
        if opt in CONFIRM_LABELS or opt.casefold() in confirm_cf:
            return "confirm"
        if opt in REVISE_LABELS or opt.casefold() in revise_cf:
            return "revise"
        return None

    def display_label(opt: str) -> str:
        key = label_key(opt)
        return t(key) if key else opt

    # Draft persistence key (wayfinder canvas-upgrade 07): per-run isolation so
    # one preview run's draft never leaks into another page/run.
    import hashlib
    draft_key = "dpb.draft." + hashlib.sha256(
        f"{round_n}|{summary}".encode("utf-8")).hexdigest()[:16]
    # The promoted primary renders via the header/drawer slots below; keep it
    # out of the option loop so a custom label (unknown to CONFIRM_LABELS)
    # does not appear twice (2026-09-22 rerun UI-1).
    primary_opt = next(
        (o for o in options if o in CONFIRM_LABELS or o.casefold() in confirm_cf),
        options[0] if options else t("confirm"),
    )
    primary_bits: list[str] = []
    secondary_bits: list[str] = []
    confirm_desc = html_lib.escape(t("confirm_desc"), quote=True)
    revise_desc = html_lib.escape(t("revise_desc"), quote=True)
    for opt in options:
        if opt == primary_opt:
            continue
        safe_val = html_lib.escape(opt, quote=True)
        safe_label = html_lib.escape(display_label(opt))
        primary = opt in CONFIRM_LABELS or opt.casefold() in confirm_cf
        is_revise = opt in REVISE_LABELS or opt.casefold() in revise_cf
        cls = "dpb-btn dpb-btn-primary" if primary else "dpb-btn dpb-btn-secondary"
        desc = confirm_desc if primary else (revise_desc if is_revise else "")
        key = label_key(opt)
        desc_attr = (
            f' title="{desc}" aria-description="{desc}"'
            f' data-i18n-title="{key}_desc" data-i18n-aria-description="{key}_desc"'
        ) if desc else ""
        label_attr = f' data-i18n="{key}"' if key else ""
        bit = (
            f'<button type="submit" name="choice" value="{safe_val}" class="{cls}"'
            f"{desc_attr}{label_attr}>{safe_label}</button>"
        )
        (primary_bits if primary else secondary_bits).append(bit)
    secondary_html = "\n".join(secondary_bits)
    summary_safe = html_lib.escape(summary)
    primary_val = html_lib.escape(primary_opt, quote=True)
    primary_label = html_lib.escape(display_label(primary_opt))
    # JS-side strings: inject via JSON script (not .format into JS literals).
    # Translations with quotes, braces, or "/{" must not break JS or raise KeyError.
    # HTML {t_xxx} placeholders stay on .format (html.escape-safe static chrome).
    from design_playbook.mcp.preview.i18n import EN, ZH, _STRINGS, lang
    # json.dumps is JS-safe for quotes/backslashes; also neutralize </script>
    # and U+2028/2029 (pre-ES2019 JS string breaks) in case translations ever
    # carry them - defense, not a current risk.
    def _js_safe(obj: object) -> str:
        return (
            json.dumps(obj, ensure_ascii=False)
            .replace("</", "<\\/")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )

    i18n_json = _js_safe(_STRINGS[lang()])
    # Dual-locale dictionary for the live L toggle (v9): both tables ship so
    # the client can swap languages without a server round-trip.
    dual_json = _js_safe(
        {k: {"zh": _STRINGS[ZH][k], "en": _STRINGS[EN][k]}
         for k in _STRINGS[ZH]}
    )
    scene_set_html = ""
    scene_config: dict[str, Any] | None = None
    if scene_set is not None:
        from design_playbook.mcp.preview import scene_set as scene_set_contract

        scene_config = scene_set_contract.browser_scene_config(scene_set)
        scene_set_html = _render_scene_nav(scene_config)
    html_tpl, css_tpl, js_tpl, _review_tpl = _load_resources()
    react_js, react_dom_js, react_editor_js = _load_react_resources()
    shared_core = _load_shared_core()
    visual_contract = _load_visual_contract()
    edit_ledger = _load_edit_ledger()
    js_formatted = js_tpl
    localized_copy = {f"t_{key}": html_lib.escape(t(key), quote=True) for key in _STRINGS[ZH]}
    localized_copy["t_round"] = html_lib.escape(t("round_n", n=round_n))
    html_formatted = html_tpl.format(
        locale=lang(),
        round_n=round_n,
        **localized_copy,
        summary_safe=summary_safe,
        criteria_html=_render_criteria_cards(criteria_items, criteria_reason),
        criteria_hidden=criteria_hidden,
        visual_edits_hidden=visual_edits_hidden,
        criteria_count_label=criteria_count_label,
        criteria_count=criteria_count,
        criteria_toggle_hidden=criteria_toggle_hidden,
        spec_tab_hidden=" hidden" if criteria_count == 0 else "",
        secondary_html=secondary_html,
        primary_val=primary_val,
        primary_label=primary_label,
        primary_i18n=f' data-i18n="{label_key(primary_opt)}"' if label_key(primary_opt) else "",
        skip_val=html_lib.escape(t("skip"), quote=True),
        scene_set_html=scene_set_html,
    )

    # ADR-0008: SKIP_LABELS in i18n.py is the single label source. Ship the
    # whole cross-locale set rather than the active locale's word, so adding a
    # locale keeps the frontend and transaction.py in step automatically.
    skip_labels_json = json.dumps(
        sorted(label.casefold() for label in SKIP_LABELS), ensure_ascii=False
    )
    scene_set_script = (
        "<script>window.DPB_SCENE_SET = " + _js_safe(scene_config) + ";</script>\n"
        if scene_config is not None else ""
    )

    return (
        f"<style>\n{css_tpl}\n</style>\n"
        f"{html_formatted}\n"
        f"<script>window.DPB_I18N = {i18n_json};</script>\n"
        f"<script>window.DPB_I18N_DUAL = {dual_json};</script>\n"
        f"<script>window.DPB_SKIP_LABELS = {skip_labels_json};</script>\n"
        f"<script>window.DPB_DRAFT_KEY = {json.dumps(draft_key)};</script>\n"
        + scene_set_script +
        # The canonical stores ride in their own block, byte-for-byte, so the
        # shell below reads through them instead of copying them. The generated
        # wire constants ride ahead of every reader for the same reason.
        f"<script>\n{shared_core}</script>\n"
        f"<script>\n{visual_contract}</script>\n"
        f"<script>\n{js_formatted}\n</script>\n"
        # The ledger module must be defined before the editor starts its
        # component: the component reads `window.DPBEdit` while it is defined.
        f"<script>\n{_script_safe(edit_ledger)}\n</script>\n"
        f"<script>\n{_script_safe(react_js)}\n</script>\n"
        f"<script>\n{_script_safe(react_dom_js)}\n</script>\n"
        f"<script>\n{_script_safe(react_editor_js)}\n</script>"
    )


def _format_feedback(feedback: str, anchors: list[dict[str, Any]]) -> str:
    feedback = (feedback or "").strip()
    if not anchors:
        return feedback
    lines = []
    if feedback:
        lines.append(feedback)
        lines.append("")
    lines.append(t("anchor_note_label", n=len(anchors)))
    for i, a in enumerate(anchors, 1):
        label = a.get("label") or a.get("tag") or "?"
        note = a.get("comment") or t("no_text")
        sel = a.get("selector") or ""
        lines.append(f"{i}. [{label}] {note} — {sel}")
    return "\n".join(lines)
