"""Scene-set contract owner for Preview collections.

Owns the collection wire shapes, normalization, canonical digests, required
scene derivation, the canonical ``scene_set_result`` log block, and the
read-only log reader. It performs no browser I/O, writes no confirmation and
never infers semantics from decision entries.

Multi-scene navigation and bridge activation share one declaration model:
every scene names a source and an activation; a source that carries more than
one scene must use bridge activation for all of them, so one DOM state can
never stand in for another.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

from design_playbook.mcp.preview import visual_batch

SCENE_SET_SCHEMA_VERSION = 1
SUBMISSION_SCHEMA_VERSION = 1
HANDOFF_SCHEMA_VERSION = 1
SCENE_SET_RESULT_BLOCK = "scene_set_result"

INTENTS = ("confirm", "revise", "skip", "abort")
RECORDED_VALIDITIES = ("valid", "invalid")
CURRENT_VALIDITIES = ("current", "stale", "unknown")

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_DD_ENTRY_RE = re.compile(r"^DD-\d{4}$")
_FENCE_RE = re.compile(
    r"^```" + SCENE_SET_RESULT_BLOCK + r"\r?\n(.*?)\r?\n^```[ \t]*$",
    re.DOTALL | re.MULTILINE,
)
_ROUND_RE = re.compile(r"^## round (\d+)\s*$", re.MULTILINE)
_SELECTOR_MAX = 512
_EQUALS_MAX = 2000
_LABEL_MAX = 120
_MAX_SCENES = 64
_MAX_DIRECTIONS = 16
_MAX_SOURCES = 16
_MAX_CHECKS = 16
_MAX_ANCHORS = 40


class SceneSetError(ValueError):
    """Invalid collection input or submission, rejected at its boundary."""

    def __init__(self, message: str, *, code: str = "invalid_scene_set",
                 field: str = "") -> None:
        super().__init__(message)
        self.details = {
            "error": "preview_scene_set",
            "code": code,
            "message": message,
            "field": field,
        }


class SceneSetReadError(ValueError):
    """A collection result cannot be read from the durable log, fail closed."""

    def __init__(self, message: str, *, code: str = "scene_set_record_invalid",
                 round_n: int = 0, artifact: str = "") -> None:
        super().__init__(message)
        self.details = {
            "error": "preview_scene_set_read",
            "code": code,
            "message": message,
            "round": round_n,
            "artifact": artifact,
        }


def canonical_json(value: object) -> str:
    """The one canonical JSON form used by set digests and result refs."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def _fail(message: str, field: str, *, code: str = "invalid_scene_set") -> None:
    raise SceneSetError(message, code=code, field=field)


def _require_object(value: object, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(f"{field} must be an object", field)
    return value


def _require_exact_keys(value: dict[str, Any], allowed: set[str], field: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        _fail(f"{field} has unknown field(s): {', '.join(unknown)}", field)


def _require_id(value: object, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        _fail(f"{field} must match [A-Za-z0-9][A-Za-z0-9_-]{{0,63}}", field)
    return value


def _require_label(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"{field} must be a non-empty string", field)
    label = value.strip()
    if len(label) > _LABEL_MAX:
        _fail(f"{field} must be at most {_LABEL_MAX} characters", field)
    return label


def _require_string(value: object, field: str, *, allow_empty: bool = True) -> str:
    if not isinstance(value, str):
        _fail(f"{field} must be a string", field)
    if not allow_empty and not value:
        _fail(f"{field} must be non-empty", field)
    return value


def _normalise_directions(raw: object) -> list[dict[str, str]]:
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        _fail("directions must be an array", "directions")
    if len(raw) > _MAX_DIRECTIONS:
        _fail(f"directions exceeds {_MAX_DIRECTIONS}", "directions")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        obj = _require_object(item, f"directions[{index}]")
        _require_exact_keys(obj, {"id", "label"}, f"directions[{index}]")
        direction_id = _require_id(obj.get("id"), f"directions[{index}].id")
        if direction_id in seen:
            _fail(f"duplicate direction id: {direction_id}", "directions")
        seen.add(direction_id)
        out.append({
            "id": direction_id,
            "label": _require_label(obj.get("label"), f"directions[{index}].label"),
        })
    return out


def _normalise_sources(raw: object) -> list[dict[str, str]]:
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        _fail("sources must be an array", "sources")
    if len(raw) > _MAX_SOURCES:
        _fail(f"sources exceeds {_MAX_SOURCES}", "sources")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        obj = _require_object(item, f"sources[{index}]")
        _require_exact_keys(obj, {"id", "path", "html", "liveRouteUrl"},
                            f"sources[{index}]")
        source_id = _require_id(obj.get("id"), f"sources[{index}].id")
        if source_id == "primary":
            _fail("primary source must not be redeclared", f"sources[{index}].id")
        if source_id in seen:
            _fail(f"duplicate source id: {source_id}", "sources")
        seen.add(source_id)
        has_path = "path" in obj and obj.get("path") is not None
        has_html = "html" in obj and obj.get("html") is not None
        if has_path == has_html:
            _fail(f"sources[{index}] must have exactly one of path or html",
                  f"sources[{index}]")
        source: dict[str, str] = {"id": source_id}
        if has_path:
            source["path"] = _require_string(
                obj.get("path"), f"sources[{index}].path", allow_empty=False
            )
        else:
            source["html"] = _require_string(obj.get("html"), f"sources[{index}].html")
        if "liveRouteUrl" in obj:
            from design_playbook.mcp.preview.live_route import validate_live_route_url

            try:
                route_url = validate_live_route_url(
                    _require_string(
                        obj.get("liveRouteUrl"),
                        f"sources[{index}].liveRouteUrl",
                        allow_empty=False,
                    )
                )
            except ValueError as exc:
                _fail(f"sources[{index}].liveRouteUrl is invalid: {exc}",
                      f"sources[{index}].liveRouteUrl")
            source["liveRouteUrl"] = route_url
        out.append(source)
    return out


def _normalise_check(raw: object, field: str) -> dict[str, Any]:
    obj = _require_object(raw, field)
    kind = obj.get("kind")
    if kind == "visible":
        _require_exact_keys(obj, {"selector", "kind"}, field)
        return {
            "selector": _require_selector(obj.get("selector"), f"{field}.selector"),
            "kind": "visible",
        }
    if kind in ("text", "attribute"):
        allowed = {"selector", "kind", "equals"}
        if kind == "attribute":
            allowed.add("name")
        _require_exact_keys(obj, allowed, field)
        check: dict[str, Any] = {
            "selector": _require_selector(obj.get("selector"), f"{field}.selector"),
            "kind": kind,
            "equals": _require_equals(obj.get("equals"), f"{field}.equals"),
        }
        if kind == "attribute":
            check["name"] = _require_string(
                obj.get("name"), f"{field}.name", allow_empty=False
            )
        return check
    _fail(f"{field}.kind must be visible, text or attribute", f"{field}.kind")


def _require_selector(value: object, field: str) -> str:
    selector = _require_string(value, field, allow_empty=False)
    if len(selector) > _SELECTOR_MAX:
        _fail(f"{field} exceeds {_SELECTOR_MAX} characters", field)
    return selector


def _require_equals(value: object, field: str) -> str:
    if not isinstance(value, str):
        _fail(f"{field} must be a string", field)
    if len(value) > _EQUALS_MAX:
        _fail(f"{field} exceeds {_EQUALS_MAX} characters", field)
    return value


def _check_identity(checks: list[dict[str, Any]]) -> tuple[str, ...]:
    """Order-insensitive identity of a declared check set (F37).

    Two scenes on one source are only distinguishable if their checks differ
    as a *set of predicates*. A list comparison let two scenes declare the
    same checks in a different order and still pass as different states.
    """
    return tuple(sorted(canonical_json(check) for check in checks))


def _normalise_activation(raw: object, field: str) -> dict[str, Any]:
    obj = _require_object(raw, field)
    kind = obj.get("kind")
    if kind == "document":
        _require_exact_keys(obj, {"kind"}, field)
        return {"kind": "document"}
    if kind == "bridge":
        _require_exact_keys(obj, {"kind", "key", "checks"}, field)
        key = _require_string(obj.get("key"), f"{field}.key", allow_empty=False)
        checks_raw = obj.get("checks")
        if not isinstance(checks_raw, list) or not checks_raw:
            _fail(f"{field}.checks must be a non-empty array", f"{field}.checks")
        if len(checks_raw) > _MAX_CHECKS:
            _fail(f"{field}.checks exceeds {_MAX_CHECKS}", f"{field}.checks")
        return {
            "kind": "bridge",
            "key": key,
            "checks": [
                _normalise_check(check, f"{field}.checks[{index}]")
                for index, check in enumerate(checks_raw)
            ],
        }
    _fail(f"{field}.kind must be document or bridge", f"{field}.kind")


def input_schema() -> dict[str, Any]:
    """The SceneSetInput JSON Schema, owned here beside its validator.

    ``server.py`` and any other consumer derive the collection tool's input
    shape from this function instead of declaring a bare object (F48/spec 195).
    """
    string = {"type": "string"}
    activation = {
        "oneOf": [
            {
                "type": "object",
                "properties": {"kind": {"const": "document"}},
                "required": ["kind"],
                "additionalProperties": False,
            },
            {
                "type": "object",
                "properties": {
                    "kind": {"const": "bridge"},
                    "key": string,
                    "checks": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": _MAX_CHECKS,
                        "items": {
                            "type": "object",
                            "properties": {
                                "selector": string,
                                "kind": {
                                    "enum": ["visible", "text", "attribute"]
                                },
                                "equals": string,
                                "name": string,
                            },
                            "required": ["selector", "kind"],
                        },
                    },
                },
                "required": ["kind", "key", "checks"],
                "additionalProperties": False,
            },
        ]
    }
    return {
        "type": "object",
        "properties": {
            "schemaVersion": {"const": SCENE_SET_SCHEMA_VERSION},
            "setId": string,
            "revision": {"type": "integer", "minimum": 1},
            "directions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"id": string, "label": string},
                    "required": ["id", "label"],
                    "additionalProperties": False,
                },
            },
            "sources": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": string,
                        "path": string,
                        "html": string,
                        "liveRouteUrl": string,
                    },
                    "required": ["id"],
                    "additionalProperties": False,
                },
            },
            "scenes": {
                "type": "array",
                "minItems": 1,
                "maxItems": _MAX_SCENES,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": string,
                        "label": string,
                        "directionId": {"type": ["string", "null"]},
                        "stepId": string,
                        "stateId": string,
                        "sourceId": string,
                        "activation": activation,
                    },
                    "required": [
                        "id", "label", "directionId", "stepId", "stateId",
                        "sourceId", "activation",
                    ],
                    "additionalProperties": False,
                },
            },
            "initialSceneId": string,
            "ddBinding": {
                "type": ["object", "null"],
                "properties": {
                    "entryId": string,
                    "candidateByDirection": {
                        "type": "object",
                        "additionalProperties": string,
                    },
                },
                "required": ["entryId", "candidateByDirection"],
                "additionalProperties": False,
            },
        },
        "required": [
            "schemaVersion", "setId", "revision", "directions", "sources",
            "scenes", "initialSceneId", "ddBinding",
        ],
        "additionalProperties": False,
    }


def result_schema() -> dict[str, Any]:
    """The canonical SceneSetResult JSON Schema, owned beside its validator."""
    string = {"type": "string"}
    error = {
        "type": "object",
        "properties": {
            "code": string,
            "sceneId": {"type": ["string", "null"]},
            "requestId": {"type": ["string", "null"]},
            "reason": string,
            "retryable": {"type": "boolean"},
        },
        "required": ["code", "sceneId", "requestId", "reason", "retryable"],
        "additionalProperties": False,
    }
    binding = {
        "type": "object",
        "properties": {
            "setId": string,
            "revision": {"type": "integer"},
            "setDigest": string,
            "round": {"type": "integer"},
        },
        "required": ["setId", "revision", "setDigest", "round"],
        "additionalProperties": False,
    }
    scope = {
        "type": "object",
        "properties": {
            "selectedDirectionId": {"type": ["string", "null"]},
            "requiredSceneIds": {"type": "array", "items": string},
            "notSelectedSceneIds": {"type": "array", "items": string},
            "selectionPending": {"type": "boolean"},
        },
        "required": [
            "selectedDirectionId", "requiredSceneIds",
            "notSelectedSceneIds", "selectionPending",
        ],
        "additionalProperties": False,
    }
    scene_result = {
        "type": "object",
        "properties": {
            "sceneId": string,
            "directionId": {"type": ["string", "null"]},
            "stepId": string,
            "stateId": string,
            "sourceId": string,
            "sourceHash": string,
            "routeUrl": string,
            "scopeStatus": {
                "enum": ["required", "not-selected", "selection-pending"]
            },
            "visited": {"type": "boolean"},
            "reviewRevision": {"type": "integer"},
            "inspectionStatus": {
                "enum": ["checked", "unchecked", "invalidated"]
            },
            "data": {"type": "object"},
            "evidenceStatus": {"type": "array", "items": {"type": "object"}},
            "activationReceipts": {"type": "array", "items": {"type": "object"}},
            "stateReceipts": {"type": "array", "items": {"type": "object"}},
            "invalidations": {"type": "array", "items": {"type": "object"}},
            "leaveReceipts": {"type": "array", "items": {"type": "object"}},
            "errors": {"type": "array", "items": error},
        },
        "required": [
            "sceneId", "directionId", "stepId", "stateId", "sourceId",
            "sourceHash", "routeUrl", "scopeStatus", "visited",
            "reviewRevision", "inspectionStatus", "data", "evidenceStatus",
            "activationReceipts", "stateReceipts", "invalidations",
            "leaveReceipts", "errors",
        ],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "schemaVersion": {"const": SCENE_SET_SCHEMA_VERSION},
            "binding": binding,
            "decisionId": string,
            "intent": {"enum": sorted(INTENTS)},
            "scope": scope,
            "recordedValidity": {"enum": sorted(RECORDED_VALIDITIES)},
            "currentValidity": {"enum": sorted(CURRENT_VALIDITIES)},
            "coverage": {
                "type": "object",
                "properties": {
                    "pass": {"type": "boolean"},
                    "missingSceneIds": {"type": "array", "items": string},
                    "reasons": {"type": "array", "items": error},
                },
                "required": ["pass", "missingSceneIds", "reasons"],
                "additionalProperties": False,
            },
            "ddSelection": {"type": ["object", "null"]},
            "globalFeedback": string,
            "scenes": {"type": "array", "items": scene_result},
            "errors": {"type": "array", "items": error},
            "handoff": {"type": "object"},
        },
        "required": sorted(_RESULT_KEYS),
        "additionalProperties": False,
    }


def normalize_scene_set(
    raw: object, *, max_scenes: int = _MAX_SCENES, allow_bridge: bool = True,
) -> dict[str, Any]:
    """Validate a ``SceneSetInput`` and return its normalized declaration.

    T-173 lifts the T-172 single-scene slice: up to 64 scenes, 16 directions
    and 16 declared sources, bridge activation with observable checks. The
    keyword limits stay for callers/tests that need to prove the old boundary
    explicitly; they are never used to silently truncate an input.
    """
    obj = _require_object(raw, "scene_set")
    _require_exact_keys(
        obj,
        {"schemaVersion", "setId", "revision", "directions", "sources", "scenes",
         "initialSceneId", "ddBinding"},
        "scene_set",
    )
    if obj.get("schemaVersion") != SCENE_SET_SCHEMA_VERSION:
        _fail("scene_set.schemaVersion must be 1", "scene_set.schemaVersion",
              code="unsupported_scene_set_version")
    set_id = _require_id(obj.get("setId"), "scene_set.setId")
    revision = obj.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        _fail("scene_set.revision must be a positive integer", "scene_set.revision")
    directions = _normalise_directions(obj.get("directions"))
    sources = _normalise_sources(obj.get("sources"))
    direction_ids = {item["id"] for item in directions}
    source_ids = {item["id"] for item in sources}

    scenes_raw = obj.get("scenes")
    if not isinstance(scenes_raw, list):
        _fail("scene_set.scenes must be an array", "scene_set.scenes")
    if not scenes_raw:
        _fail("scene_set.scenes must not be empty", "scene_set.scenes")
    if len(scenes_raw) > max_scenes:
        _fail(
            f"scene_set.scenes declares {len(scenes_raw)} scenes; this call "
            f"accepts at most {max_scenes}",
            "scene_set.scenes",
            code="multi_scene_unsupported",
        )
    if len(scenes_raw) > _MAX_SCENES:
        _fail(f"scene_set.scenes exceeds {_MAX_SCENES}", "scene_set.scenes")

    scenes: list[dict[str, Any]] = []
    seen_scene_ids: set[str] = set()
    document_sources: set[str] = set()
    scene_kinds_by_source: dict[str, set[str]] = {}
    bridge_scenes_by_source: dict[str, list[dict[str, Any]]] = {}
    for index, item in enumerate(scenes_raw):
        field = f"scenes[{index}]"
        scene = _require_object(item, field)
        _require_exact_keys(
            scene,
            {"id", "label", "directionId", "stepId", "stateId", "sourceId",
             "activation"},
            field,
        )
        scene_id = _require_id(scene.get("id"), f"{field}.id")
        if scene_id in seen_scene_ids:
            _fail(f"duplicate scene id: {scene_id}", "scenes")
        seen_scene_ids.add(scene_id)
        direction_id = scene.get("directionId")
        if direction_id is not None:
            direction_id = _require_id(direction_id, f"{field}.directionId")
            if direction_id not in direction_ids:
                _fail(f"{field}.directionId does not resolve", f"{field}.directionId")
        source_id = _require_id(scene.get("sourceId"), f"{field}.sourceId")
        if source_id != "primary" and source_id not in source_ids:
            _fail(f"{field}.sourceId does not resolve", f"{field}.sourceId")
        activation = _normalise_activation(scene.get("activation"), f"{field}.activation")
        if activation["kind"] == "bridge" and not allow_bridge:
            _fail(
                "bridge activation is not enabled for this call",
                f"{field}.activation",
                code="bridge_activation_unsupported",
            )
        if activation["kind"] == "document":
            if source_id in document_sources:
                _fail(
                    "a document source can only back one document scene",
                    f"{field}.activation",
                )
            document_sources.add(source_id)
        normalized_scene = {
            "id": scene_id,
            "label": _require_label(scene.get("label"), f"{field}.label"),
            "directionId": direction_id,
            "stepId": _require_id(scene.get("stepId"), f"{field}.stepId"),
            "stateId": _require_id(scene.get("stateId"), f"{field}.stateId"),
            "sourceId": source_id,
            "activation": activation,
        }
        scene_kinds_by_source.setdefault(source_id, set()).add(
            activation["kind"]
        )
        if activation["kind"] == "bridge":
            bridge_scenes_by_source.setdefault(source_id, []).append(
                normalized_scene
            )
        scenes.append(normalized_scene)

    for source_id, kinds in scene_kinds_by_source.items():
        if len(kinds) > 1:
            _fail(
                "a source that carries more than one scene must use bridge "
                f"activation for every scene: {source_id}",
                "scene_set.scenes",
            )

    for source_id, bridge_scenes in bridge_scenes_by_source.items():
        if len(bridge_scenes) < 2:
            continue
        # Same-source scenes are only distinct coverage when the declared
        # checks can actually tell their states apart. Identical check lists
        # would let one DOM state stand in for another.
        for position, scene in enumerate(bridge_scenes):
            for other in bridge_scenes[position + 1:]:
                if _check_identity(
                    scene["activation"]["checks"]
                ) == _check_identity(other["activation"]["checks"]):
                    _fail(
                        "scenes on one source declare indistinguishable "
                        f"checks: {scene['id']} and {other['id']}",
                        "scene_set.scenes",
                    )

    if directions:
        used_directions = {
            scene["directionId"] for scene in scenes if scene["directionId"]
        }
        missing = [item["id"] for item in directions if item["id"] not in used_directions]
        if missing:
            _fail(
                f"every direction needs at least one scene: {', '.join(missing)}",
                "directions",
            )
    initial = _require_id(obj.get("initialSceneId"), "scene_set.initialSceneId")
    if initial not in seen_scene_ids:
        _fail("scene_set.initialSceneId does not resolve", "scene_set.initialSceneId")

    dd_binding = obj.get("ddBinding")
    if dd_binding is not None:
        dd = _require_object(dd_binding, "scene_set.ddBinding")
        _require_exact_keys(dd, {"entryId", "candidateByDirection"},
                            "scene_set.ddBinding")
        entry_id = dd.get("entryId")
        if not isinstance(entry_id, str) or not _DD_ENTRY_RE.fullmatch(entry_id):
            _fail("scene_set.ddBinding.entryId must match DD-####",
                  "scene_set.ddBinding.entryId")
        mapping = _require_object(
            dd.get("candidateByDirection"),
            "scene_set.ddBinding.candidateByDirection",
        )
        if set(mapping) != direction_ids:
            _fail(
                "scene_set.ddBinding.candidateByDirection must map every direction "
                "one-to-one",
                "scene_set.ddBinding.candidateByDirection",
            )
        for direction_id, candidate_id in mapping.items():
            _require_id(candidate_id, f"candidateByDirection.{direction_id}")
        candidates = list(mapping.values())
        if len(set(candidates)) != len(candidates):
            _fail(
                "scene_set.ddBinding.candidateByDirection must map each "
                "direction to a distinct candidate",
                "scene_set.ddBinding.candidateByDirection",
            )
        dd_binding = {
            "entryId": entry_id,
            "candidateByDirection": dict(mapping),
        }

    return {
        "schemaVersion": SCENE_SET_SCHEMA_VERSION,
        "setId": set_id,
        "revision": revision,
        "directions": directions,
        "sources": sources,
        "scenes": scenes,
        "initialSceneId": initial,
        "ddBinding": dd_binding,
    }


def compute_set_digest(
    declaration: dict[str, Any], source_summaries: list[dict[str, Any]]
) -> str:
    """Canonical set digest: declaration plus source facts, no self digest."""
    payload = {
        "declaration": declaration,
        "sources": sorted(source_summaries, key=lambda item: item["sourceId"]),
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def required_scene_ids(
    declaration: dict[str, Any], selected_direction_id: str | None
) -> list[str]:
    if not declaration["directions"]:
        return [scene["id"] for scene in declaration["scenes"]]
    if selected_direction_id is None:
        return [
            scene["id"] for scene in declaration["scenes"]
            if scene["directionId"] is None
        ]
    return [
        scene["id"] for scene in declaration["scenes"]
        if scene["directionId"] in (None, selected_direction_id)
    ]


def scope_for(
    declaration: dict[str, Any], selected_direction_id: str | None
) -> dict[str, Any]:
    direction_ids = {item["id"] for item in declaration["directions"]}
    if selected_direction_id is not None and selected_direction_id not in direction_ids:
        _fail("selectedDirectionId does not resolve", "selectedDirectionId")
    required = required_scene_ids(declaration, selected_direction_id)
    not_selected = [] if not declaration["directions"] else [
        scene["id"] for scene in declaration["scenes"]
        if scene["directionId"] is not None
        and scene["directionId"] != selected_direction_id
    ]
    return {
        "selectedDirectionId": selected_direction_id,
        "requiredSceneIds": required,
        "notSelectedSceneIds": not_selected,
        "selectionPending": bool(declaration["directions"])
        and selected_direction_id is None,
    }


def dd_selection_for(
    declaration: dict[str, Any], selected_direction_id: str | None
) -> dict[str, Any] | None:
    """The frozen one-to-one direction -> DD candidate selection, if bound."""
    dd_binding = declaration.get("ddBinding")
    if dd_binding is None or selected_direction_id is None:
        return None
    candidate = dd_binding["candidateByDirection"].get(selected_direction_id)
    if candidate is None:
        _fail("selectedDirectionId has no frozen DD candidate mapping",
              "selectedDirectionId")
    return {
        "entryId": dd_binding["entryId"],
        "candidateId": candidate,
        "directionId": selected_direction_id,
    }


PURPOSES = ("capture", "edit", "inspect", "leave", "submit", "replay")
RECEIPT_STATUSES = ("valid", "invalid")
ACTIVATION_STATUSES = ("active", "failed")


def _check_observation(value: object, field: str) -> dict[str, Any]:
    obj = _require_object(value, field)
    _require_exact_keys(obj, {"checkIndex", "matched", "observed"}, field)
    index = obj.get("checkIndex")
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        _fail(f"{field}.checkIndex must be a non-negative integer", field)
    if not isinstance(obj.get("matched"), bool):
        _fail(f"{field}.matched must be a boolean", field)
    return {
        "checkIndex": index,
        "matched": obj["matched"],
        "observed": obj.get("observed"),
    }


def _check_observations(value: object, field: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > _MAX_CHECKS:
        _fail(f"{field} must be an array of at most {_MAX_CHECKS} observations",
              field)
    return [
        _check_observation(item, f"{field}[{index}]")
        for index, item in enumerate(value)
    ]


def _check_observations_cover(
    observations: list[dict[str, Any]], checks: list[dict[str, Any]],
    field: str, *, require_match: bool,
) -> None:
    """A live bridge receipt must observe the declared checks exactly.

    Failed or invalid receipts may carry a partial snapshot, but their indices
    must still name declared checks; they never provide credit. This is the
    server-side second gate over the shell's self-reported observation list.
    """
    expected = set(range(len(checks)))
    indices = [item["checkIndex"] for item in observations]
    if any(index not in expected for index in indices):
        _fail(f"{field} names a check index outside the declared checks", field)
    if len(set(indices)) != len(indices):
        _fail(f"{field} repeats a check index", field)
    if not require_match:
        return
    if len(observations) != len(checks) or set(indices) != expected:
        _fail(f"{field} must observe every declared check", field)
    if not all(item["matched"] for item in observations):
        _fail(f"{field} must match every declared check", field)


def _check_activation_receipt(value: object, field: str) -> dict[str, Any]:
    obj = _require_object(value, field)
    _require_exact_keys(
        obj, {"binding", "requestId", "status", "stateEpoch", "observations",
              "reason"},
        field,
    )
    status = obj.get("status")
    if status not in ACTIVATION_STATUSES:
        _fail(f"{field}.status must be active or failed", f"{field}.status")
    epoch = obj.get("stateEpoch")
    if not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 1:
        _fail(f"{field}.stateEpoch must be a positive integer",
              f"{field}.stateEpoch")
    receipt: dict[str, Any] = {
        "binding": _check_scene_binding(obj.get("binding"), f"{field}.binding"),
        "requestId": _require_string(
            obj.get("requestId"), f"{field}.requestId", allow_empty=False
        ),
        "status": status,
        "stateEpoch": epoch,
        "observations": _check_observations(
            obj.get("observations", []), f"{field}.observations"
        ),
    }
    if obj.get("reason") is not None:
        receipt["reason"] = _require_string(
            obj.get("reason"), f"{field}.reason"
        )
    return receipt


def _check_state_receipt(value: object, field: str) -> dict[str, Any]:
    obj = _require_object(value, field)
    _require_exact_keys(
        obj, {"binding", "requestId", "stateEpoch", "purpose", "status",
              "observations", "reason"},
        field,
    )
    purpose = obj.get("purpose")
    if purpose not in PURPOSES:
        _fail(f"{field}.purpose is unsupported", f"{field}.purpose")
    status = obj.get("status")
    if status not in RECEIPT_STATUSES:
        _fail(f"{field}.status must be valid or invalid", f"{field}.status")
    epoch = obj.get("stateEpoch")
    if not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 1:
        _fail(f"{field}.stateEpoch must be a positive integer",
              f"{field}.stateEpoch")
    receipt: dict[str, Any] = {
        "binding": _check_scene_binding(obj.get("binding"), f"{field}.binding"),
        "requestId": _require_string(
            obj.get("requestId"), f"{field}.requestId", allow_empty=False
        ),
        "stateEpoch": epoch,
        "purpose": purpose,
        "status": status,
        "observations": _check_observations(
            obj.get("observations", []), f"{field}.observations"
        ),
    }
    if obj.get("reason") is not None:
        receipt["reason"] = _require_string(obj.get("reason"), f"{field}.reason")
    return receipt


def _check_invalidation(value: object, field: str) -> dict[str, Any]:
    obj = _require_object(value, field)
    _require_exact_keys(obj, {"binding", "stateEpoch", "reason"}, field)
    epoch = obj.get("stateEpoch")
    if not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 1:
        _fail(f"{field}.stateEpoch must be a positive integer",
              f"{field}.stateEpoch")
    return {
        "binding": _check_scene_binding(obj.get("binding"), f"{field}.binding"),
        "stateEpoch": epoch,
        "reason": _require_string(
            obj.get("reason"), f"{field}.reason", allow_empty=False
        ),
    }


def _check_record_binding(
    binding: dict[str, Any], set_binding: dict[str, Any],
    declaration: dict[str, Any], source_facts: dict[str, dict[str, Any]],
    field: str,
) -> None:
    for key in ("setId", "revision", "setDigest", "round"):
        if binding[key] != set_binding[key]:
            _fail(f"{field}.{key} does not match the round binding", field)
    scene = next(
        (item for item in declaration["scenes"]
         if item["id"] == binding["sceneId"]),
        None,
    )
    if scene is None:
        _fail(f"{field}.sceneId names no declared scene", field)
    if scene["sourceId"] != binding["sourceId"]:
        _fail(f"{field}.sourceId does not match the scene", field)
    facts = source_facts.get(scene["sourceId"])
    if facts is not None:
        if binding["sourceHash"] != facts["sourceHash"]:
            _fail(f"{field}.sourceHash does not match the observed source",
                  field)
        if binding["routeUrl"] != facts.get("routeUrl", ""):
            _fail(f"{field}.routeUrl does not match the declared route", field)


def _epoch_invalidated(
    activation_id: str, epoch: int, invalidations: list[dict[str, Any]]
) -> bool:
    return any(
        item["binding"]["activationId"] == activation_id
        and item["stateEpoch"] >= epoch
        for item in invalidations
    )


def _scene_activations(
    submission: dict[str, Any], scene_id: str
) -> list[dict[str, Any]]:
    return [
        receipt for receipt in submission["activationReceipts"]
        if receipt["binding"]["sceneId"] == scene_id
    ]


def _latest_activation(
    submission: dict[str, Any], scene_id: str
) -> dict[str, Any] | None:
    activations = _scene_activations(submission, scene_id)
    return activations[-1] if activations else None


def _state_receipt(
    submission: dict[str, Any], request_id: str
) -> dict[str, Any] | None:
    return next(
        (receipt for receipt in submission["stateReceipts"]
         if receipt["requestId"] == request_id),
        None,
    )


def _all_scene_receipts(
    submission: dict[str, Any], scene_id: str,
) -> list[dict[str, Any]]:
    records = list(submission["stateReceipts"]) + list(
        submission["leaveReceipts"]
    )
    return [
        receipt for receipt in records
        if receipt["binding"]["sceneId"] == scene_id
    ]


def _receipt_is_live(
    receipt: dict[str, Any], submission: dict[str, Any]
) -> bool:
    activation_id = receipt["binding"]["activationId"]
    activation = next(
        (
            item for item in submission["activationReceipts"]
            if item["binding"]["activationId"] == activation_id
        ),
        None,
    )
    if activation is None or activation["status"] != "active":
        return False
    # The activation's own epoch is the only authoritative clock: a receipt
    # cannot claim a newer epoch to survive an explicit invalidation.
    if _epoch_invalidated(
        activation_id, activation["stateEpoch"], submission["invalidations"]
    ):
        return False
    return receipt["status"] == "valid"


def _latest_activation_id(submission: dict[str, Any], scene_id: str) -> str:
    latest = _latest_activation(submission, scene_id)
    return latest["binding"]["activationId"] if latest is not None else ""


def _live_visual_wrapper_hashes(
    data: dict[str, Any], submission: dict[str, Any],
) -> list[str]:
    """Wrapper hashes of live edit segments that belong to an older visit."""
    latest_id = _latest_activation_id(submission, data["sceneId"])
    hashes: list[str] = []
    for batch in data["visualBatches"]:
        if batch["binding"]["activationId"] == latest_id:
            continue
        receipt = _state_receipt(submission, batch["stateReceiptId"])
        if receipt is None or receipt["purpose"] != "edit":
            continue
        if _receipt_is_live(receipt, submission):
            hashes.append(batch["wrapperHash"])
    return hashes


def _scene_needs_replay(
    data: dict[str, Any], submission: dict[str, Any],
) -> bool:
    """Whether recorded evidence belongs to an activation before the latest."""
    latest_id = _latest_activation_id(submission, data["sceneId"])
    if not latest_id:
        return False
    for anchor in data["anchors"]:
        if anchor["binding"]["activationId"] != latest_id:
            return True
    for feedback in data["feedback"]:
        binding = feedback.get("binding")
        if isinstance(binding, dict) and (
            binding["activationId"] != latest_id
        ):
            return True
    return bool(_live_visual_wrapper_hashes(data, submission))


def _scene_evidence_restored(
    data: dict[str, Any], submission: dict[str, Any],
) -> bool:
    """Whether a revisit restored this scene's earlier evidence.

    A live ``replay`` receipt bound to the scene's latest activation, with
    ``status='restored'`` and the same review revision, is the only proof.
    The receipt must name every live wrapper from an earlier visit in segment
    order. Scenes without earlier evidence need no replay.
    """
    if not _scene_needs_replay(data, submission):
        return True
    latest_id = _latest_activation_id(submission, data["sceneId"])
    older_wrappers = _live_visual_wrapper_hashes(data, submission)
    for replay in data["replayReceipts"]:
        if replay["binding"]["activationId"] != latest_id:
            continue
        if replay["status"] != "restored":
            continue
        # The replay restores the revision that was live at restore time.
        # Later edits legitimately advance the scene revision (and revoke the
        # inspection), so a replay may lag the current revision; it may never
        # claim a future one.
        if replay["restoredReviewRevision"] > data["reviewRevision"]:
            continue
        if older_wrappers and replay["originalWrapperHashes"] != older_wrappers:
            continue
        receipt = _state_receipt(submission, replay["stateReceiptId"])
        if receipt is None or receipt["purpose"] != "replay":
            continue
        if not _receipt_is_live(receipt, submission):
            continue
        return True
    return False


def _capture_live_anchors(
    data: dict[str, Any], submission: dict[str, Any],
) -> set[str]:
    """Anchors whose capture receipt is live, regardless of the visit."""
    live: set[str] = set()
    for anchor in data["anchors"]:
        receipt = _state_receipt(submission, anchor["stateReceiptId"])
        if receipt is None or receipt["purpose"] != "capture":
            continue
        if receipt["binding"]["sceneId"] != data["sceneId"]:
            continue
        if _receipt_is_live(receipt, submission):
            live.add(anchor["anchorId"])
    return live


def inspection_for_scene(
    scene: dict[str, Any], data: dict[str, Any], submission: dict[str, Any]
) -> dict[str, Any] | None:
    """The currently effective inspection of one scene, or None.

    A mark-check is only effective when its receipt is a live ``inspect``
    observation of the scene's latest activation and its review revision still
    matches the submitted data. A newer activation (a revisit after a leave)
    requires a fresh mark-check; a direction change clears it in the shell and
    the old inspection stops counting here because its activation is no
    longer the latest. A revisit must also have restored the scene's earlier
    evidence through a live replay receipt before any inspection credit
    survives.
    """
    inspection = data.get("inspection")
    if not isinstance(inspection, dict):
        return None
    if inspection.get("reviewRevision") != data.get("reviewRevision"):
        return None
    latest = _latest_activation(submission, scene["id"])
    if latest is None or inspection.get("activationId") != (
        latest["binding"]["activationId"]
    ):
        return None
    receipt = _state_receipt(submission, str(inspection.get("stateReceiptId")))
    if receipt is None or receipt["purpose"] != "inspect":
        return None
    if receipt["binding"]["sceneId"] != scene["id"]:
        return None
    if receipt["binding"]["activationId"] != inspection.get("activationId"):
        return None
    if not _receipt_is_live(receipt, submission):
        return None
    visual = visual_net_effects(data, submission)
    if visual["conflict"] or visual["replayFailed"]:
        return None
    if not _scene_evidence_restored(data, submission):
        return None
    return inspection


def checked_scene_ids(
    declaration: dict[str, Any], submission: dict[str, Any]
) -> set[str]:
    checked: set[str] = set()
    for scene in declaration["scenes"]:
        data = next(
            item for item in submission["scenes"]
            if item["sceneId"] == scene["id"]
        )
        if inspection_for_scene(scene, data, submission) is not None:
            checked.add(scene["id"])
    return checked


def sealed_scene_ids(submission: dict[str, Any]) -> set[str]:
    """Scenes whose latest activation ended in a live leave or submit receipt."""
    sealed: set[str] = set()
    for scene in submission["scenes"]:
        scene_id = scene["sceneId"]
        latest = _latest_activation(submission, scene_id)
        if latest is None:
            continue
        activation_id = latest["binding"]["activationId"]
        candidates = list(submission["stateReceipts"]) + list(
            submission["leaveReceipts"]
        )
        for receipt in candidates:
            if receipt["binding"]["activationId"] != activation_id:
                continue
            if receipt["purpose"] not in ("leave", "submit"):
                continue
            if _receipt_is_live(receipt, submission):
                sealed.add(scene_id)
                break
    return sealed


def current_anchor_ids(
    data: dict[str, Any], submission: dict[str, Any]
) -> set[str]:
    """Anchors usable as current intent (historical ones stay stored).

    A live capture receipt is necessary but not sufficient after a revisit:
    anchors captured under an earlier activation are only current again once
    the scene's latest activation restored them through a replay receipt.
    """
    live = _capture_live_anchors(data, submission)
    if not live:
        return live
    latest_id = _latest_activation_id(submission, data["sceneId"])
    restored = _scene_evidence_restored(data, submission)
    return {
        anchor["anchorId"] for anchor in data["anchors"]
        if anchor["anchorId"] in live
        and (
            anchor["binding"]["activationId"] == latest_id
            or restored
        )
    }


def _feedback_activation_current(
    data: dict[str, Any], feedback: dict[str, Any],
    submission: dict[str, Any], *, restored: bool | None = None,
) -> bool:
    binding = feedback.get("binding")
    if not isinstance(binding, dict):
        return False
    if binding["activationId"] == _latest_activation_id(
        submission, data["sceneId"]
    ):
        return True
    if restored is None:
        restored = _scene_evidence_restored(data, submission)
    return restored


def _visual_effect_current(
    data: dict[str, Any], submission: dict[str, Any],
    effect: dict[str, Any], *, restored: bool | None = None,
) -> bool:
    """Every contributing segment belongs to the latest or a restored visit."""
    latest_id = _latest_activation_id(submission, data["sceneId"])
    if restored is None:
        restored = _scene_evidence_restored(data, submission)
    batches = {
        batch["wrapperHash"]: batch for batch in data["visualBatches"]
    }
    for contribution in effect["contributingEdits"]:
        batch = batches.get(contribution["wrapperHash"])
        if batch is None:
            return False
        receipt = _state_receipt(submission, batch["stateReceiptId"])
        if receipt is None or receipt["purpose"] != "edit":
            return False
        if not _receipt_is_live(receipt, submission):
            return False
        if batch["binding"]["activationId"] != latest_id and not restored:
            return False
    return True


def _latest_replay_failure(
    data: dict[str, Any], submission: dict[str, Any]
) -> dict[str, Any] | None:
    """A failed replay for the scene's latest activation blocks its credit."""
    last = data.get("lastBinding")
    if not isinstance(last, dict):
        return None
    activation_id = last.get("activationId")
    latest: dict[str, Any] | None = None
    for replay in data["replayReceipts"]:
        if replay["binding"].get("activationId") != activation_id:
            continue
        latest = replay
    if latest is not None and latest["status"] == "failed":
        return latest
    return None


def visual_net_effects(
    data: dict[str, Any], submission: dict[str, Any]
) -> dict[str, Any]:
    """Fold live shell edit segments per scene by locator/property.

    Only live ``edit`` receipts (same activation, not invalidated) contribute;
    replay receipts are proof of restoration, never new edits. The first
    observed value is the baseline, each later segment must chain from the
    previous value, and a final value equal to the baseline is zero net edit.
    Scenes are independent, so the same selector never cancels across scenes.
    """
    values: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    conflicts: list[dict[str, Any]] = []
    for batch in data["visualBatches"]:
        receipt = _state_receipt(submission, batch["stateReceiptId"])
        if receipt is None or receipt["purpose"] != "edit":
            continue
        if not _receipt_is_live(receipt, submission):
            continue
        for edit_index, edit in enumerate(batch["batch"].get("edits", [])):
            if edit.get("source") != visual_batch.SHELL_SOURCE:
                continue
            key = (str(edit["locator"]), str(edit["property"]))
            kind = str(edit.get("kind") or "style")
            if key not in values:
                order.append(key)
                values[key] = {
                    "baseline": str(edit["oldValue"]),
                    "current": str(edit["oldValue"]),
                    "kind": kind,
                    "viewport": str(edit.get("viewport") or "any"),
                    "contributingEdits": [],
                    "batchHashes": [],
                    "conflict": False,
                }
            entry = values[key]
            if visual_batch._comparable(edit["oldValue"], entry["kind"]) != (
                visual_batch._comparable(entry["current"], entry["kind"])
            ):
                entry["conflict"] = True
                conflicts.append({
                    "sceneId": data["sceneId"],
                    "locator": key[0],
                    "property": key[1],
                    "expected": entry["current"],
                    "actual": str(edit["oldValue"]),
                })
            entry["contributingEdits"].append({
                "wrapperHash": batch["wrapperHash"],
                "editIndex": edit_index,
            })
            entry["batchHashes"].append(str(batch["batch"].get("batchHash", "")))
            entry["current"] = str(edit["newValue"])
            entry["kind"] = kind
            entry["viewport"] = str(edit.get("viewport") or "any")
    effects: list[dict[str, Any]] = []
    for key in order:
        entry = values[key]
        if entry["conflict"]:
            continue
        if visual_batch._comparable(entry["baseline"], entry["kind"]) == (
            visual_batch._comparable(entry["current"], entry["kind"])
        ):
            continue
        contributions = entry["contributingEdits"]
        last_contribution = contributions[-1]
        effects.append({
            "locator": key[0],
            "property": key[1],
            "kind": entry["kind"],
            "viewport": entry["viewport"],
            "oldValue": entry["baseline"],
            "newValue": entry["current"],
            "source": visual_batch.SHELL_SOURCE,
            "wrapperHash": last_contribution["wrapperHash"],
            "batchHash": entry["batchHashes"][-1],
            "editIndex": last_contribution["editIndex"],
            "contributingEdits": list(contributions),
        })
    replay_failure = _latest_replay_failure(data, submission)
    return {
        "effects": effects,
        "conflicts": conflicts,
        "conflict": bool(conflicts),
        "replayFailure": replay_failure,
        "replayFailed": replay_failure is not None,
    }


def has_effective_visual_edits(
    data: dict[str, Any], submission: dict[str, Any]
) -> bool:
    """True when the scene's live shell segments fold to a non-zero net edit.

    Segments from an earlier visit only count after the latest activation
    restored them in a clean frame (P-05); otherwise the record would claim
    a net effect that no current frame carries.
    """
    visual = visual_net_effects(data, submission)
    if not visual["effects"]:
        return False
    restored = _scene_evidence_restored(data, submission)
    return any(
        _visual_effect_current(data, submission, effect, restored=restored)
        for effect in visual["effects"]
    )


def superseded_feedback_ids(scene: dict[str, Any]) -> set[str]:
    """Feedback ids that a later same-scene record replaced (F29).

    A superseded record stays in the durable history but never provides
    current intent, floor credit or a handoff item: the replacing record is
    the only live statement of that scene's feedback.
    """
    return {
        item["supersedesFeedbackId"]
        for item in scene["feedback"]
        if item.get("supersedesFeedbackId")
    }


def floor_inputs(
    declaration: dict[str, Any], submission: dict[str, Any],
) -> dict[str, Any]:
    """The required-scope evidence that feeds the existing floor.

    Global feedback plus every live, current per-scene feedback text, live
    anchors and effective shell edits. Unselected or historical records stay
    out. Both the HTTP boundary and the transaction consume this one
    projection so the floor cannot drift between them (P-17/S-12).
    """
    scope = scope_for(declaration, submission["selectedDirectionId"])
    required = set(scope["requiredSceneIds"])
    anchors: list[dict[str, Any]] = []
    feedback_texts: list[str] = []
    has_visual_edits = False
    for scene in submission["scenes"]:
        if scene["sceneId"] not in required:
            continue
        live = current_anchor_ids(scene, submission)
        anchors.extend(
            anchor for anchor in scene["anchors"]
            if anchor["anchorId"] in live
        )
        restored = _scene_evidence_restored(scene, submission)
        superseded = superseded_feedback_ids(scene)
        for item in scene["feedback"]:
            if item["feedbackId"] in superseded:
                # A replaced record is history, never current floor credit
                # (F29/A06/A07/A12).
                continue
            if item["binding"] is None:
                continue
            receipt = _state_receipt(
                submission, item["stateReceiptId"] or ""
            )
            if receipt is None or not _receipt_is_live(receipt, submission):
                continue
            if not _feedback_activation_current(
                scene, item, submission, restored=restored
            ):
                continue
            if item["text"].strip():
                feedback_texts.append(item["text"])
        if has_effective_visual_edits(scene, submission):
            has_visual_edits = True
    return {
        "anchors": anchors,
        "feedback": feedback_texts,
        "hasVisualEdits": has_visual_edits,
    }


def floor_feedback_text(
    submission: dict[str, Any], inputs: dict[str, Any],
) -> str:
    """Join global and per-scene feedback for the existing floor check."""
    parts = [submission["globalFeedback"]]
    parts.extend(inputs["feedback"])
    return "\n".join(part for part in parts if part.strip())


def confirm_blockers(
    declaration: dict[str, Any],
    submission: dict[str, Any],
    *,
    floor_pass: bool,
    floor_failure: str = "",
) -> list[dict[str, str]]:
    """The confirm row of the intent table, owned once (A15/R07/S-12).

    Returns one typed blocker per failed precondition; an empty list means the
    intent table passes. Both ``review_session`` (before the one-time token is
    consumed) and ``transaction`` (before persistence) call this function.
    """
    blockers: list[dict[str, str]] = []
    for scene in submission["scenes"]:
        visual = visual_net_effects(scene, submission)
        if visual["conflict"]:
            conflict = visual["conflicts"][0]
            blockers.append({
                "code": "visual_conflict",
                "field": "scene_set_submission.scenes",
                "message": (
                    "visual edit value conflict on "
                    f"{scene['sceneId']} {conflict['locator']}."
                    f"{conflict['property']}: expected "
                    f"{conflict['expected']!r}, got {conflict['actual']!r}"
                ),
            })
        if visual["replayFailed"]:
            failure = visual["replayFailure"]
            blockers.append({
                "code": "replay_failed",
                "field": "scene_set_submission.scenes",
                "message": (
                    f"scene replay failed on {scene['sceneId']}: "
                    f"{failure.get('reason') or 'replay-failed'}"
                ),
            })
    # Every submitted anchor must be complete, including comments kept on an
    # unselected direction: an empty anchor cannot hide behind a direction the
    # floor does not evaluate (F24/A07/A12/R03/R05).
    for scene in submission["scenes"]:
        for anchor in scene["anchors"]:
            if anchor["comment"].strip():
                continue
            blockers.append({
                "code": "incomplete_anchor",
                "field": "scene_set_submission.scenes",
                "message": (
                    "confirm requires every submitted anchor to carry a "
                    f"comment; {scene['sceneId']} {anchor['anchorId']} is empty"
                ),
            })
    scope = scope_for(declaration, submission["selectedDirectionId"])
    if scope["selectionPending"]:
        blockers.append({
            "code": "coverage_incomplete",
            "field": "selectedDirectionId",
            "message": (
                "confirm requires a selected direction before coverage can "
                "be evaluated"
            ),
        })
    checked = checked_scene_ids(declaration, submission)
    missing = [
        scene_id for scene_id in scope["requiredSceneIds"]
        if scene_id not in checked
    ]
    if missing:
        blockers.append({
            "code": "coverage_incomplete",
            "field": "scene_set_submission.scenes",
            "message": (
                "confirm requires every required scene to be checked; "
                "missing: " + ", ".join(missing)
            ),
        })
    unresolved = list(submission["pending"]["unresolvedRequestIds"])
    if unresolved:
        blockers.append({
            "code": "pending_unsettled",
            "field": "scene_set_submission.pending",
            "message": (
                "confirm requires every pending request to settle; "
                "unresolved: " + ", ".join(unresolved)
            ),
        })
    sealed = sealed_scene_ids(submission)
    unsealed = [
        scene_id for scene_id in scope["requiredSceneIds"]
        if scene_id not in sealed
    ]
    if unsealed:
        blockers.append({
            "code": "sealing_incomplete",
            "field": "scene_set_submission",
            "message": (
                "confirm requires a leave or submit receipt sealing every "
                "required scene; missing: " + ", ".join(unsealed)
            ),
        })
    if not floor_pass:
        blockers.append({
            "code": "floor_failed",
            "field": "scene_set_submission",
            "message": "confirm requires the feedback floor to pass"
            + (f": {floor_failure}" if floor_failure else ""),
        })
    return blockers


def browser_scene_config(context: dict[str, Any]) -> dict[str, Any]:
    """The JSON-safe scene config injected into the shell (no source bytes)."""
    scenes = context.get("scenes")
    if isinstance(scenes, list) and scenes:
        declaration = context.get("declaration") or {}
        return {
            "schemaVersion": SCENE_SET_SCHEMA_VERSION,
            "setId": context["setId"],
            "revision": context["revision"],
            "setDigest": context["setDigest"],
            "round": context["round"],
            "initialSceneId": context["initialSceneId"],
            "directions": [
                {"id": item["id"], "label": item["label"]}
                for item in declaration.get("directions", [])
            ],
            "scenes": [
                {
                    "id": scene["id"],
                    "label": scene["label"],
                    "directionId": scene.get("directionId"),
                    "stepId": scene["stepId"],
                    "stateId": scene["stateId"],
                    "sourceId": scene["sourceId"],
                    "activation": dict(scene["activation"]),
                    "sourceHash": scene.get("sourceHash", ""),
                    "routeUrl": scene.get("routeUrl", ""),
                }
                for scene in scenes
            ],
            "sources": [
                {
                    "sourceId": source["sourceId"],
                    "kind": source.get("kind", "html"),
                    "sourceHash": source.get("sourceHash", ""),
                    "routeUrl": source.get("routeUrl", ""),
                    "frameUrl": source.get("frameUrl", ""),
                }
                for source in context.get("sources", [])
            ],
            "ddBinding": declaration.get("ddBinding"),
        }
    scene = context["scene"]
    return {
        "schemaVersion": SCENE_SET_SCHEMA_VERSION,
        "setId": context["setId"],
        "revision": context["revision"],
        "setDigest": context["setDigest"],
        "round": context["round"],
        "initialSceneId": scene["id"],
        "directions": [],
        "scenes": [{
            "id": scene["id"],
            "label": scene["label"],
            "directionId": None,
            "stepId": scene["stepId"],
            "stateId": scene["stateId"],
            "sourceId": scene["sourceId"],
            "activation": {"kind": "document"},
            "sourceHash": context.get("sourceHash", ""),
            "routeUrl": context.get("routeUrl", ""),
        }],
        "sources": [{
            "sourceId": scene["sourceId"],
            "kind": "path",
            "sourceHash": context.get("sourceHash", ""),
            "routeUrl": context.get("routeUrl", ""),
            "frameUrl": "",
        }],
        "ddBinding": None,
    }


def _check_scene_binding(value: object, field: str) -> dict[str, Any]:
    obj = _require_object(value, field)
    _require_exact_keys(
        obj,
        {"setId", "revision", "setDigest", "round", "sceneId", "sourceId",
         "sourceHash", "routeUrl", "activationId"},
        field,
    )
    for key in ("setId", "setDigest", "sceneId", "sourceId", "sourceHash",
                "activationId"):
        _require_string(obj.get(key), f"{field}.{key}", allow_empty=key != "routeUrl")
    if not isinstance(obj.get("revision"), int) or isinstance(obj.get("revision"), bool):
        _fail(f"{field}.revision must be an integer", f"{field}.revision")
    if not isinstance(obj.get("round"), int) or isinstance(obj.get("round"), bool):
        _fail(f"{field}.round must be an integer", f"{field}.round")
    _require_string(obj.get("routeUrl", ""), f"{field}.routeUrl")
    return dict(obj)


def _require_finite(value: object, field: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        _fail(f"{field} must be a finite number", field)
    number = float(value)
    if not math.isfinite(number):
        _fail(f"{field} must be a finite number", field)
    return number


def _check_geometry(value: object, field: str) -> dict[str, Any]:
    obj = _require_object(value, field)
    _require_exact_keys(
        obj,
        {"rect", "points", "coordinateSpace", "viewport", "scroll",
         "shellScale"},
        field,
    )
    rect = _require_object(obj.get("rect"), f"{field}.rect")
    _require_exact_keys(rect, {"x", "y", "width", "height"}, f"{field}.rect")
    parsed_rect = {
        key: _require_finite(rect.get(key), f"{field}.rect.{key}")
        for key in ("x", "y", "width", "height")
    }
    if parsed_rect["width"] <= 0 or parsed_rect["height"] <= 0:
        _fail(f"{field}.rect must have positive width and height",
              f"{field}.rect")
    if obj.get("coordinateSpace") != "frame-viewport-css-px":
        _fail(f"{field}.coordinateSpace is unsupported", f"{field}.coordinateSpace")
    viewport = _require_object(obj.get("viewport"), f"{field}.viewport")
    _require_exact_keys(viewport, {"width", "height", "dpr"}, f"{field}.viewport")
    parsed_viewport = {
        key: _require_finite(viewport.get(key), f"{field}.viewport.{key}")
        for key in ("width", "height", "dpr")
    }
    if parsed_viewport["width"] <= 0 or parsed_viewport["height"] <= 0:
        _fail(f"{field}.viewport must have positive width and height",
              f"{field}.viewport")
    if parsed_viewport["dpr"] <= 0:
        _fail(f"{field}.viewport.dpr must be positive", f"{field}.viewport.dpr")
    scroll = _require_object(obj.get("scroll"), f"{field}.scroll")
    _require_exact_keys(scroll, {"x", "y"}, f"{field}.scroll")
    parsed_scroll = {
        key: _require_finite(scroll.get(key), f"{field}.scroll.{key}")
        for key in ("x", "y")
    }
    scale = _require_finite(obj.get("shellScale"), f"{field}.shellScale")
    if scale <= 0:
        _fail(f"{field}.shellScale must be positive", f"{field}.shellScale")
    geometry: dict[str, Any] = {
        "rect": parsed_rect,
        "coordinateSpace": "frame-viewport-css-px",
        "viewport": parsed_viewport,
        "scroll": parsed_scroll,
        "shellScale": scale,
    }
    if obj.get("points") is not None:
        points_raw = obj.get("points")
        if not isinstance(points_raw, list) or not points_raw:
            _fail(f"{field}.points must be a non-empty array", f"{field}.points")
        if len(points_raw) > 512:
            _fail(f"{field}.points exceeds 512", f"{field}.points")
        points: list[list[float]] = []
        for index, point in enumerate(points_raw):
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                _fail(f"{field}.points[{index}] must be [x, y]",
                      f"{field}.points")
            points.append([
                _require_finite(point[0], f"{field}.points[{index}][0]"),
                _require_finite(point[1], f"{field}.points[{index}][1]"),
            ])
        geometry["points"] = points
    return geometry


def _normalise_scene_review_data(
    value: object, declaration_scene: dict[str, Any], binding: dict[str, Any],
    field: str,
) -> dict[str, Any]:
    obj = _require_object(value, field)
    _require_exact_keys(
        obj,
        {"sceneId", "lastBinding", "reviewRevision", "anchors", "feedback",
         "visualBatches", "replayReceipts", "inspection"},
        field,
    )
    if obj.get("sceneId") != declaration_scene["id"]:
        _fail(f"{field}.sceneId must be {declaration_scene['id']}", f"{field}.sceneId")
    last_binding = obj.get("lastBinding")
    if last_binding is not None:
        last_binding = _check_scene_binding(last_binding, f"{field}.lastBinding")
        for key in ("setId", "revision", "setDigest", "round"):
            if last_binding[key] != binding[key]:
                _fail(f"{field}.lastBinding.{key} does not match the round binding",
                      f"{field}.lastBinding")
        if last_binding["sceneId"] != declaration_scene["id"]:
            _fail(f"{field}.lastBinding.sceneId is cross-scene",
                  f"{field}.lastBinding")
        if last_binding["sourceId"] != declaration_scene["sourceId"]:
            _fail(f"{field}.lastBinding.sourceId does not match the scene",
                  f"{field}.lastBinding")
    revision = obj.get("reviewRevision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        _fail(f"{field}.reviewRevision must be a non-negative integer",
              f"{field}.reviewRevision")

    anchors_raw = obj.get("anchors")
    if not isinstance(anchors_raw, list) or len(anchors_raw) > _MAX_ANCHORS:
        _fail(f"{field}.anchors must be an array of at most {_MAX_ANCHORS}",
              f"{field}.anchors")
    anchors: list[dict[str, Any]] = []
    for index, anchor_raw in enumerate(anchors_raw):
        anchor_field = f"{field}.anchors[{index}]"
        anchor = _require_object(anchor_raw, anchor_field)
        _require_exact_keys(
            anchor,
            {"anchorId", "binding", "stateReceiptId", "selector", "comment",
             "label", "tag", "geometry"},
            anchor_field,
        )
        anchor_binding = _check_scene_binding(anchor.get("binding"), f"{anchor_field}.binding")
        if anchor_binding["sceneId"] != declaration_scene["id"]:
            _fail(f"{anchor_field}.binding.sceneId is cross-scene",
                  f"{anchor_field}.binding")
        anchors.append({
            "anchorId": _require_string(anchor.get("anchorId"),
                                        f"{anchor_field}.anchorId", allow_empty=False),
            "binding": anchor_binding,
            "stateReceiptId": _require_string(
                anchor.get("stateReceiptId"), f"{anchor_field}.stateReceiptId",
                allow_empty=False,
            ),
            "selector": _require_selector(anchor.get("selector"),
                                          f"{anchor_field}.selector"),
            "comment": _require_string(anchor.get("comment"),
                                       f"{anchor_field}.comment"),
            "label": _require_string(anchor.get("label", ""), f"{anchor_field}.label"),
            "tag": _require_string(anchor.get("tag", ""), f"{anchor_field}.tag"),
            "geometry": _check_geometry(anchor.get("geometry"),
                                        f"{anchor_field}.geometry"),
        })

    feedback_raw = obj.get("feedback")
    if not isinstance(feedback_raw, list):
        _fail(f"{field}.feedback must be an array", f"{field}.feedback")
    feedback = []
    for index, item in enumerate(feedback_raw):
        item_field = f"{field}.feedback[{index}]"
        item_obj = _require_object(item, item_field)
        _require_exact_keys(
            item_obj,
            {"feedbackId", "binding", "stateReceiptId", "text",
             "supersedesFeedbackId"},
            item_field,
        )
        feedback_binding = item_obj.get("binding")
        feedback_receipt = item_obj.get("stateReceiptId")
        if (feedback_binding is None) != (feedback_receipt is None):
            _fail(
                f"{item_field}.binding and stateReceiptId must both be null "
                "(context-only) or both be set",
                item_field,
            )
        if feedback_binding is not None:
            feedback_binding = _check_scene_binding(
                feedback_binding, f"{item_field}.binding"
            )
            if feedback_binding["sceneId"] != declaration_scene["id"]:
                _fail(f"{item_field}.binding.sceneId is cross-scene",
                      f"{item_field}.binding")
            feedback_receipt = _require_string(
                feedback_receipt, f"{item_field}.stateReceiptId",
                allow_empty=False,
            )
        supersedes = item_obj.get("supersedesFeedbackId")
        if supersedes is not None:
            supersedes = _require_string(
                supersedes, f"{item_field}.supersedesFeedbackId",
                allow_empty=False,
            )
        feedback.append({
            "feedbackId": _require_string(
                item_obj.get("feedbackId"),
                f"{item_field}.feedbackId", allow_empty=False,
            ),
            "binding": feedback_binding,
            "stateReceiptId": feedback_receipt,
            "text": _require_string(
                item_obj.get("text"), f"{item_field}.text"
            ),
            "supersedesFeedbackId": supersedes,
        })

    batches_raw = obj.get("visualBatches")
    if not isinstance(batches_raw, list):
        _fail(f"{field}.visualBatches must be an array", f"{field}.visualBatches")
    batches = []
    for index, item in enumerate(batches_raw):
        item_field = f"{field}.visualBatches[{index}]"
        item_obj = _require_object(item, item_field)
        _require_exact_keys(
            item_obj,
            {"binding", "stateReceiptId", "batch", "wrapperHash"},
            item_field,
        )
        batch_binding = _check_scene_binding(
            item_obj.get("binding"), f"{item_field}.binding"
        )
        if batch_binding["sceneId"] != declaration_scene["id"]:
            _fail(f"{item_field}.binding.sceneId is cross-scene",
                  f"{item_field}.binding")
        for key in ("setId", "revision", "setDigest", "round"):
            if batch_binding[key] != binding[key]:
                _fail(f"{item_field}.binding.{key} does not match the round binding",
                      f"{item_field}.binding")
        try:
            normalised_batch = visual_batch.normalize_visual_batch(
                item_obj.get("batch"),
                source_hash=batch_binding["sourceHash"],
                route_url=batch_binding["routeUrl"],
            )
        except visual_batch.VisualBatchError as exc:
            _fail(f"{item_field}.batch is invalid: {exc}", f"{item_field}.batch")
        if not normalised_batch["edits"]:
            _fail(f"{item_field}.batch must contain at least one edit",
                  f"{item_field}.batch")
        wrapper_hash = _require_string(
            item_obj.get("wrapperHash"),
            f"{item_field}.wrapperHash", allow_empty=False,
        )
        if len(wrapper_hash) > 200:
            _fail(f"{item_field}.wrapperHash exceeds 200 characters",
                  f"{item_field}.wrapperHash")
        batches.append({
            "binding": batch_binding,
            "stateReceiptId": _require_string(
                item_obj.get("stateReceiptId"),
                f"{item_field}.stateReceiptId", allow_empty=False,
            ),
            "batch": normalised_batch,
            "wrapperHash": wrapper_hash,
        })

    replays_raw = obj.get("replayReceipts")
    if not isinstance(replays_raw, list):
        _fail(f"{field}.replayReceipts must be an array", f"{field}.replayReceipts")
    replays = []
    for index, item in enumerate(replays_raw):
        item_field = f"{field}.replayReceipts[{index}]"
        item_obj = _require_object(item, item_field)
        _require_exact_keys(
            item_obj,
            {"binding", "requestId", "originalWrapperHashes",
             "restoredReviewRevision", "stateReceiptId", "status", "reason"},
            item_field,
        )
        replay_binding = _check_scene_binding(
            item_obj.get("binding"), f"{item_field}.binding"
        )
        if replay_binding["sceneId"] != declaration_scene["id"]:
            _fail(f"{item_field}.binding.sceneId is cross-scene",
                  f"{item_field}.binding")
        for key in ("setId", "revision", "setDigest", "round"):
            if replay_binding[key] != binding[key]:
                _fail(f"{item_field}.binding.{key} does not match the round binding",
                      f"{item_field}.binding")
        hashes_raw = item_obj.get("originalWrapperHashes")
        if not isinstance(hashes_raw, list):
            _fail(f"{item_field}.originalWrapperHashes must be an array",
                  f"{item_field}.originalWrapperHashes")
        hashes = [
            _require_string(value, f"{item_field}.originalWrapperHashes[{position}]",
                            allow_empty=False)
            for position, value in enumerate(hashes_raw)
        ]
        status = item_obj.get("status")
        if status not in ("restored", "failed"):
            _fail(f"{item_field}.status must be restored or failed",
                  f"{item_field}.status")
        restored_revision = item_obj.get("restoredReviewRevision")
        if (
            not isinstance(restored_revision, int)
            or isinstance(restored_revision, bool)
            or restored_revision < 0
        ):
            _fail(f"{item_field}.restoredReviewRevision must be a non-negative "
                  "integer", f"{item_field}.restoredReviewRevision")
        replay: dict[str, Any] = {
            "binding": replay_binding,
            "requestId": _require_string(
                item_obj.get("requestId"), f"{item_field}.requestId",
                allow_empty=False,
            ),
            "originalWrapperHashes": hashes,
            "restoredReviewRevision": restored_revision,
            "stateReceiptId": _require_string(
                item_obj.get("stateReceiptId"), f"{item_field}.stateReceiptId",
                allow_empty=False,
            ),
            "status": status,
        }
        if status == "failed":
            replay["reason"] = _require_string(
                item_obj.get("reason"), f"{item_field}.reason", allow_empty=False
            )
        elif item_obj.get("reason") is not None:
            replay["reason"] = _require_string(
                item_obj.get("reason"), f"{item_field}.reason"
            )
        replays.append(replay)

    inspection_raw = obj.get("inspection")
    inspection = None
    if inspection_raw is not None:
        inspection = _require_object(inspection_raw, f"{field}.inspection")
        _require_exact_keys(
            inspection,
            {"activationId", "stateReceiptId", "reviewRevision", "actor",
             "inspectedAt"},
            f"{field}.inspection",
        )
        inspection = {
            "activationId": _require_string(
                inspection.get("activationId"),
                f"{field}.inspection.activationId", allow_empty=False,
            ),
            "stateReceiptId": _require_string(
                inspection.get("stateReceiptId"),
                f"{field}.inspection.stateReceiptId", allow_empty=False,
            ),
            "reviewRevision": inspection.get("reviewRevision"),
            "actor": _require_string(
                inspection.get("actor"), f"{field}.inspection.actor",
                allow_empty=False,
            ),
            "inspectedAt": _require_string(
                inspection.get("inspectedAt"),
                f"{field}.inspection.inspectedAt", allow_empty=False,
            ),
        }
        if not isinstance(inspection["reviewRevision"], int) or isinstance(
            inspection["reviewRevision"], bool
        ):
            _fail(f"{field}.inspection.reviewRevision must be an integer",
                  f"{field}.inspection.reviewRevision")

    return {
        "sceneId": declaration_scene["id"],
        "lastBinding": last_binding,
        "reviewRevision": revision,
        "anchors": anchors,
        "feedback": feedback,
        "visualBatches": batches,
        "replayReceipts": replays,
        "inspection": inspection,
    }


def _inspection_status(
    data: dict[str, Any], submission: dict[str, Any]
) -> str:
    """checked / unchecked / invalidated from receipt + epoch facts."""
    if inspection_for_scene({"id": data["sceneId"]}, data, submission) is not None:
        return "checked"
    if any(
        item["binding"]["sceneId"] == data["sceneId"]
        for item in submission["invalidations"]
    ):
        return "invalidated"
    return "unchecked"


def normalize_submission(
    raw: object,
    declaration: dict[str, Any],
    binding: dict[str, Any],
    source_facts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate a ``SceneSetSubmission`` against its immutable declaration."""
    obj = _require_object(raw, "scene_set_submission")
    _require_exact_keys(
        obj,
        {"schemaVersion", "binding", "intent", "selectedDirectionId",
         "globalFeedback", "scenes", "activationReceipts", "stateReceipts",
         "invalidations", "leaveReceipts", "pending", "errors"},
        "scene_set_submission",
    )
    if obj.get("schemaVersion") != SUBMISSION_SCHEMA_VERSION:
        _fail("scene_set_submission.schemaVersion must be 1",
              "scene_set_submission.schemaVersion",
              code="unsupported_submission_version")
    raw_binding = _require_object(obj.get("binding"), "scene_set_submission.binding")
    _require_exact_keys(raw_binding, {"setId", "revision", "setDigest", "round"},
                        "scene_set_submission.binding")
    if raw_binding != binding:
        _fail("scene_set_submission.binding does not match the round binding",
              "scene_set_submission.binding")

    intent = obj.get("intent")
    if intent not in INTENTS:
        _fail("scene_set_submission.intent is invalid",
              "scene_set_submission.intent")
    selected_direction_id = obj.get("selectedDirectionId")
    if selected_direction_id is not None:
        _require_id(selected_direction_id, "scene_set_submission.selectedDirectionId")
        if selected_direction_id not in {
            item["id"] for item in declaration["directions"]
        }:
            _fail("scene_set_submission.selectedDirectionId does not resolve",
                  "scene_set_submission.selectedDirectionId")
    global_feedback = _require_string(
        obj.get("globalFeedback"), "scene_set_submission.globalFeedback"
    )

    scenes_raw = obj.get("scenes")
    if not isinstance(scenes_raw, list):
        _fail("scene_set_submission.scenes must be an array",
              "scene_set_submission.scenes")
    by_id = {scene["id"]: scene for scene in declaration["scenes"]}
    received: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(scenes_raw):
        item_obj = _require_object(item, f"scene_set_submission.scenes[{index}]")
        scene_id = item_obj.get("sceneId")
        if not isinstance(scene_id, str):
            # A list or object here used to reach the dict membership test and
            # raise an uncaught TypeError; the boundary must answer with its
            # own typed error (F39).
            _fail(
                f"unknown scene id in submission: {scene_id!r}",
                "scene_set_submission.scenes",
            )
        if scene_id not in by_id:
            _fail(f"unknown scene id in submission: {scene_id!r}",
                  "scene_set_submission.scenes")
        if scene_id in received:
            _fail(f"duplicate scene in submission: {scene_id}",
                  "scene_set_submission.scenes")
        received[scene_id] = _normalise_scene_review_data(
            item_obj, by_id[scene_id], binding,
            f"scene_set_submission.scenes[{index}]",
        )
    missing = [scene_id for scene_id in by_id if scene_id not in received]
    if missing:
        _fail(
            "every declared scene needs exactly one submission item: "
            + ", ".join(missing),
            "scene_set_submission.scenes",
        )

    pending = _require_object(obj.get("pending"), "scene_set_submission.pending")
    _require_exact_keys(
        pending, {"settledRequestIds", "unresolvedRequestIds"},
        "scene_set_submission.pending",
    )
    for key in ("settledRequestIds", "unresolvedRequestIds"):
        value = pending.get(key)
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            _fail(f"scene_set_submission.pending.{key} must be string[]",
                  f"scene_set_submission.pending.{key}")

    raw_errors = obj.get("errors", [])
    if not isinstance(raw_errors, list):
        # ``errors: null`` used to reach the for-loop and raise a bare
        # TypeError instead of a fixable boundary error (F39).
        _fail("scene_set_submission.errors must be an array",
              "scene_set_submission.errors")
    errors: list[dict[str, Any]] = []
    for index, item in enumerate(raw_errors):
        field = f"scene_set_submission.errors[{index}]"
        error = _require_object(item, field)
        _require_exact_keys(
            error, {"code", "sceneId", "requestId", "reason", "retryable"},
            field,
        )
        for key in ("sceneId", "requestId"):
            if error.get(key) is not None and not isinstance(error.get(key), str):
                _fail(f"{field}.{key} must be a string or null", f"{field}.{key}")
        if not isinstance(error.get("retryable"), bool):
            # A string "false" used to be silently coerced to False; the
            # declared shape is a real boolean (F34/spec 252).
            _fail(f"{field}.retryable must be a boolean", f"{field}.retryable")
        errors.append({
            "code": _require_string(error.get("code"), f"{field}.code",
                                    allow_empty=False),
            "sceneId": error.get("sceneId"),
            "requestId": error.get("requestId"),
            "reason": _require_string(error.get("reason"), f"{field}.reason"),
            "retryable": error["retryable"],
        })
    # An unresolved pending request is a diagnostic the round must keep: the
    # durable result records the real requestId and reason, never a fabricated
    # acknowledgement (spec 252/278; F36).
    for request_id in pending["unresolvedRequestIds"]:
        errors.append({
            "code": "pending-unresolved",
            "sceneId": None,
            "requestId": request_id,
            "reason": "request did not settle before the review ended",
            "retryable": True,
        })

    def _normalised_records(
        source: dict[str, Any], key: str, checker,
    ) -> list[dict[str, Any]]:
        value = source.get(key)
        if not isinstance(value, list):
            _fail(f"scene_set_submission.{key} must be an array",
                  f"scene_set_submission.{key}")
        return [
            checker(item, f"scene_set_submission.{key}[{index}]")
            for index, item in enumerate(value)
        ]

    source_facts_by_id = {
        item["sourceId"]: item for item in (source_facts or [])
        if isinstance(item, dict) and isinstance(item.get("sourceId"), str)
    }
    submission = {
        "schemaVersion": SUBMISSION_SCHEMA_VERSION,
        "binding": dict(binding),
        "intent": intent,
        "selectedDirectionId": selected_direction_id,
        "globalFeedback": global_feedback,
        "scenes": [received[scene["id"]] for scene in declaration["scenes"]],
        "activationReceipts": _normalised_records(
            obj, "activationReceipts", _check_activation_receipt
        ),
        "stateReceipts": _normalised_records(
            obj, "stateReceipts", _check_state_receipt
        ),
        "invalidations": _normalised_records(
            obj, "invalidations", _check_invalidation
        ),
        "leaveReceipts": _normalised_records(
            obj, "leaveReceipts", _check_state_receipt
        ),
        "pending": {
            "settledRequestIds": list(pending["settledRequestIds"]),
            "unresolvedRequestIds": list(pending["unresolvedRequestIds"]),
        },
        "errors": errors,
    }
    if intent != "confirm":
        # A replay whose state request timed out has no persisted receipt, so
        # a shell may still name it in the diagnostic receipt. A non-confirm
        # disposition must remain saveable: drop the dangling reference and
        # keep the real requestId as an error (F42/spec 252).
        settled_receipts = {
            receipt["requestId"] for receipt in submission["stateReceipts"]
        }
        for scene in submission["scenes"]:
            kept: list[dict[str, Any]] = []
            for replay in scene["replayReceipts"]:
                if replay["stateReceiptId"] in settled_receipts:
                    kept.append(replay)
                    continue
                submission["errors"].append({
                    "code": "replay-receipt-missing",
                    "sceneId": scene["sceneId"],
                    "requestId": replay["requestId"],
                    "reason": "replay state request did not settle",
                    "retryable": True,
                })
            scene["replayReceipts"] = kept
    _validate_scene_graph(
        submission, declaration, binding, source_facts_by_id
    )
    return submission


def _validate_scene_graph(
    submission: dict[str, Any], declaration: dict[str, Any],
    binding: dict[str, Any], source_facts: dict[str, dict[str, Any]],
) -> None:
    """Validate receipt identity, epoch validity and cross-scene references.

    Structure is checked when each record is normalized; this pass proves the
    graph: every record belongs to this round and its scene, receipts name a
    known activation, anchors/feedback/batches resolve to a receipt of their
    own activation, ids never collide across scenes, and the scene data's
    ``lastBinding`` is the latest activation it reports. Evidence *credit*
    (whether an epoch is still live) is derived later by the result helper, not
    by rejecting history.
    """
    activations = submission["activationReceipts"]
    scene_checks = {
        scene["id"]: (
            scene["activation"]["checks"]
            if scene["activation"]["kind"] == "bridge" else []
        )
        for scene in declaration["scenes"]
    }
    activation_by_id: dict[str, dict[str, Any]] = {}
    activation_requests: set[str] = set()
    for index, receipt in enumerate(activations):
        field = f"scene_set_submission.activationReceipts[{index}]"
        _check_record_binding(
            receipt["binding"], binding, declaration, source_facts, field
        )
        activation_id = receipt["binding"]["activationId"]
        if activation_id in activation_by_id:
            _fail(f"duplicate activationId: {activation_id}", field)
        if receipt["requestId"] in activation_requests:
            _fail(f"duplicate activation requestId: {receipt['requestId']}", field)
        activation_requests.add(receipt["requestId"])
        checks = scene_checks[receipt["binding"]["sceneId"]]
        if checks:
            _check_observations_cover(
                receipt["observations"], checks, f"{field}.observations",
                require_match=receipt["status"] == "active",
            )
        activation_by_id[activation_id] = receipt

    def _check_receipt_set(
        records: list[dict[str, Any]], name: str,
        purposes: tuple[str, ...] | None,
    ) -> dict[str, dict[str, Any]]:
        by_request: dict[str, dict[str, Any]] = {}
        for index, receipt in enumerate(records):
            field = f"scene_set_submission.{name}[{index}]"
            _check_record_binding(
                receipt["binding"], binding, declaration, source_facts, field
            )
            if purposes is not None and receipt["purpose"] not in purposes:
                _fail(f"{field}.purpose must be one of {', '.join(purposes)}",
                      f"{field}.purpose")
            if receipt["requestId"] in by_request:
                _fail(f"duplicate {name} requestId: {receipt['requestId']}", field)
            activation = activation_by_id.get(receipt["binding"]["activationId"])
            if activation is None:
                _fail(f"{field} names an activation that is not in this "
                      "submission", field)
            if activation["binding"] != receipt["binding"]:
                _fail(f"{field}.binding does not match its activation", field)
            # Every operation's epoch is the activation epoch; a mismatch is a
            # cross-epoch receipt and cannot be credited.
            if receipt["stateEpoch"] != activation["stateEpoch"]:
                _fail(f"{field}.stateEpoch does not match its activation",
                      f"{field}.stateEpoch")
            checks = scene_checks[receipt["binding"]["sceneId"]]
            if checks:
                _check_observations_cover(
                    receipt["observations"], checks, f"{field}.observations",
                    require_match=receipt["status"] == "valid",
                )
            by_request[receipt["requestId"]] = receipt
        return by_request

    state_by_request = _check_receipt_set(
        submission["stateReceipts"], "stateReceipts", None
    )
    _check_receipt_set(
        submission["leaveReceipts"], "leaveReceipts", ("leave",)
    )
    for index, invalidation in enumerate(submission["invalidations"]):
        field = f"scene_set_submission.invalidations[{index}]"
        _check_record_binding(
            invalidation["binding"], binding, declaration, source_facts, field
        )
        invalidation_activation = activation_by_id.get(
            invalidation["binding"]["activationId"]
        )
        if invalidation_activation is None:
            _fail(f"{field} names an activation that is not in this submission",
                  field)
        if invalidation["stateEpoch"] < invalidation_activation["stateEpoch"]:
            _fail(f"{field}.stateEpoch predates its activation",
                  f"{field}.stateEpoch")
    for receipt in submission["leaveReceipts"]:
        if receipt["purpose"] != "leave":
            _fail("leaveReceipts only accept purpose=leave",
                  "scene_set_submission.leaveReceipts")

    anchor_ids: set[str] = set()
    feedback_ids: set[str] = set()
    for scene in declaration["scenes"]:
        data = next(
            item for item in submission["scenes"]
            if item["sceneId"] == scene["id"]
        )
        field = f"scene_set_submission.scenes[{scene['id']}]"
        scene_activations = [
            receipt for receipt in activations
            if receipt["binding"]["sceneId"] == scene["id"]
        ]
        if data["lastBinding"] is None:
            if scene_activations and submission["intent"] != "abort":
                _fail(f"{field}.lastBinding is required for a visited scene",
                      f"{field}.lastBinding")
            empty = (
                not data["anchors"]
                and not data["feedback"]
                and not data["visualBatches"]
                and not data["replayReceipts"]
                and data["inspection"] is None
            )
            if empty and data["reviewRevision"] != 0:
                _fail(
                    f"{field}.reviewRevision must be 0 for an unvisited, "
                    "empty scene",
                    f"{field}.reviewRevision",
                )
        else:
            latest = scene_activations[-1] if scene_activations else None
            if latest is None:
                if submission["intent"] != "abort":
                    _fail(f"{field}.lastBinding names no activation", field)
            elif data["lastBinding"] != latest["binding"]:
                _fail(f"{field}.lastBinding is not the scene's latest "
                      "activation", f"{field}.lastBinding")

        for anchor in data["anchors"]:
            anchor_id = anchor["anchorId"]
            if anchor_id in anchor_ids:
                _fail(f"duplicate anchorId: {anchor_id}", f"{field}.anchors")
            anchor_ids.add(anchor_id)
            receipt = state_by_request.get(anchor["stateReceiptId"])
            if receipt is None or receipt["purpose"] != "capture":
                _fail(f"{field}.anchors references no capture receipt",
                      f"{field}.anchors")
            if receipt["binding"] != anchor["binding"]:
                _fail(f"{field}.anchors binding does not match its capture "
                      "receipt", f"{field}.anchors")

        superseded: set[str] = set()
        earlier: set[str] = set()
        for feedback in data["feedback"]:
            feedback_id = feedback["feedbackId"]
            if feedback_id in feedback_ids:
                _fail(f"duplicate feedbackId: {feedback_id}", f"{field}.feedback")
            feedback_ids.add(feedback_id)
            if feedback["binding"] is not None:
                receipt = state_by_request.get(feedback["stateReceiptId"] or "")
                if receipt is None or receipt["purpose"] != "capture":
                    _fail(f"{field}.feedback references no capture receipt",
                          f"{field}.feedback")
                if receipt["binding"] != feedback["binding"]:
                    _fail(f"{field}.feedback binding does not match its "
                          "capture receipt", f"{field}.feedback")
            target = feedback["supersedesFeedbackId"]
            if target is not None:
                if target not in earlier:
                    _fail(f"{field}.feedback supersedes a record that is not "
                          "an earlier same-scene record", f"{field}.feedback")
                if target in superseded:
                    _fail(f"{field}.feedback branches a supersedes chain",
                          f"{field}.feedback")
                superseded.add(target)
            earlier.add(feedback_id)

        wrapper_hashes: set[str] = set()
        for batch in data["visualBatches"]:
            receipt = state_by_request.get(batch["stateReceiptId"])
            if receipt is None or receipt["purpose"] != "edit":
                _fail(f"{field}.visualBatches references no edit receipt",
                      f"{field}.visualBatches")
            if receipt["binding"] != batch["binding"]:
                _fail(f"{field}.visualBatches binding does not match its "
                      "receipt", f"{field}.visualBatches")
            if batch["wrapperHash"] in wrapper_hashes:
                _fail(f"{field}.visualBatches duplicates a wrapperHash",
                      f"{field}.visualBatches")
            wrapper_hashes.add(batch["wrapperHash"])

        replay_requests: set[str] = set()
        for replay in data["replayReceipts"]:
            request_id = replay["requestId"]
            if request_id in replay_requests:
                _fail(f"{field}.replayReceipts duplicates a requestId",
                      f"{field}.replayReceipts")
            replay_requests.add(request_id)
            receipt = state_by_request.get(replay["stateReceiptId"])
            if receipt is None or receipt["purpose"] != "replay":
                _fail(f"{field}.replayReceipts references no replay receipt",
                      f"{field}.replayReceipts")
            if receipt["binding"] != replay["binding"]:
                _fail(f"{field}.replayReceipts binding does not match its "
                      "receipt", f"{field}.replayReceipts")
            if replay["restoredReviewRevision"] > data["reviewRevision"]:
                _fail(f"{field}.replayReceipts restoredReviewRevision is newer "
                      "than the scene", f"{field}.replayReceipts")
            for original in replay["originalWrapperHashes"]:
                if original not in wrapper_hashes:
                    _fail(
                        f"{field}.replayReceipts originalWrapperHashes names "
                        f"an unknown wrapper: {original}",
                        f"{field}.replayReceipts",
                    )

        inspection = data["inspection"]
        if inspection is not None:
            receipt = state_by_request.get(inspection["stateReceiptId"])
            if receipt is None or receipt["purpose"] != "inspect":
                _fail(f"{field}.inspection references no inspect receipt",
                      f"{field}.inspection")
            if receipt["binding"]["activationId"] != inspection["activationId"]:
                _fail(f"{field}.inspection does not match its receipt's "
                      "activation", f"{field}.inspection")
            if inspection["reviewRevision"] != data["reviewRevision"]:
                _fail(f"{field}.inspection reviewRevision does not match the "
                      "scene", f"{field}.inspection")


def build_handoff(
    *,
    declaration: dict[str, Any],
    binding: dict[str, Any],
    decision_id: str,
    intent: str,
    submission: dict[str, Any],
    scope: dict[str, Any],
    current_validity: str,
) -> dict[str, Any]:
    """Project the read-only handoff from validated submission intent.

    Only currently-live, required-scope evidence of confirm/revise intent is
    ``current-intent``. Unselected or invalidated evidence stays
    ``context-only`` with its reason; nothing here grants source writes.
    """
    required = set(scope["requiredSceneIds"])
    selection_pending = bool(scope["selectionPending"])
    items: list[dict[str, Any]] = []
    has_unbound_content = False
    for decl_scene in declaration["scenes"]:
        data = next(
            scene for scene in submission["scenes"]
            if scene["sceneId"] == decl_scene["id"]
        )
        status = _inspection_status(data, submission)
        if decl_scene["id"] in required:
            scope_status = "required"
        else:
            scope_status = "selection-pending" if selection_pending else (
                "not-selected"
            )
        if selection_pending:
            scene_eligible = False
        elif intent == "confirm":
            scene_eligible = (
                scope_status == "required"
                and status == "checked"
                and current_validity == "current"
            )
        elif intent == "revise":
            # revise does not require a mark-check; the record's own live
            # receipt is the eligibility gate.
            scene_eligible = (
                scope_status == "required" and current_validity == "current"
            )
        else:
            scene_eligible = False
        if scene_eligible:
            scene_reason = ""
        elif selection_pending:
            scene_reason = "selection-pending"
        elif scope_status != "required":
            scene_reason = "not-selected"
        elif intent == "confirm" and status != "checked":
            scene_reason = "inspection-" + status
        elif current_validity != "current":
            scene_reason = "source-" + current_validity
        else:
            scene_reason = "intent-" + intent
        last = data.get("lastBinding")
        scene_binding = (
            last if isinstance(last, dict) else
            {
                "setId": binding["setId"], "revision": binding["revision"],
                "setDigest": binding["setDigest"], "round": binding["round"],
                "sceneId": decl_scene["id"], "sourceId": decl_scene["sourceId"],
                "sourceHash": "", "routeUrl": "", "activationId": "",
            }
        )
        live_anchors = _capture_live_anchors(data, submission)
        current_anchors = current_anchor_ids(data, submission)
        restored = _scene_evidence_restored(data, submission)
        superseded_feedback = superseded_feedback_ids(data)
        latest_id = _latest_activation_id(submission, data["sceneId"])
        for anchor in data["anchors"]:
            anchor_live = anchor["anchorId"] in current_anchors
            # An anchor with no comment is recorded context, never intent
            # (A07/A12): an incomplete anchor cannot enter the handoff as a
            # statement the coding chain must act on.
            anchor_has_content = bool(anchor["comment"].strip())
            disposition = (
                "current-intent"
                if scene_eligible and anchor_live and anchor_has_content
                else "context-only"
            )
            if disposition == "current-intent":
                reason = ""
            elif not anchor_has_content:
                reason = "empty-comment"
            elif anchor["anchorId"] not in live_anchors:
                reason = "anchor-invalidated"
            elif (
                anchor["binding"]["activationId"] != latest_id
                and not restored
            ):
                reason = "replay-required"
            else:
                reason = scene_reason
            items.append({
                "binding": anchor["binding"],
                "stateReceiptId": anchor["stateReceiptId"],
                "kind": "anchor",
                "disposition": disposition,
                "reason": reason,
                "anchorId": anchor["anchorId"],
                "payload": anchor,
            })
        for feedback in data["feedback"]:
            feedback_has_content = bool(feedback["text"].strip())
            if feedback["binding"] is None:
                # Free text with no activation identity stays in SceneResult;
                # the handoff never invents a SceneBinding for it. Empty text
                # is not content either (A07/A12).
                has_unbound_content = has_unbound_content or feedback_has_content
                continue
            receipt = _state_receipt(
                submission, feedback["stateReceiptId"] or ""
            )
            feedback_live = bool(
                receipt is not None and _receipt_is_live(receipt, submission)
            )
            feedback_current = bool(
                feedback_live
                and _feedback_activation_current(
                    data, feedback, submission, restored=restored
                )
            )
            feedback_superseded = feedback["feedbackId"] in superseded_feedback
            disposition = (
                "current-intent"
                if (
                    scene_eligible and feedback_current and feedback_has_content
                    and not feedback_superseded
                )
                else "context-only"
            )
            if disposition == "current-intent":
                reason = ""
            elif feedback_superseded:
                reason = "superseded"
            elif not feedback_has_content:
                reason = "empty-text"
            elif not feedback_live:
                reason = "feedback-invalidated"
            elif not feedback_current:
                reason = "replay-required"
            else:
                reason = scene_reason
            items.append({
                "binding": feedback["binding"],
                "stateReceiptId": feedback.get("stateReceiptId") or "",
                "kind": "feedback",
                "disposition": disposition,
                "reason": reason,
                "feedbackId": feedback["feedbackId"],
                "payload": feedback,
            })
        visual = visual_net_effects(data, submission)
        for effect in visual["effects"]:
            contribution_binding = scene_binding
            for batch in data["visualBatches"]:
                if batch["wrapperHash"] == effect["wrapperHash"]:
                    contribution_binding = batch["binding"]
                    break
            receipt = None
            for batch in data["visualBatches"]:
                if batch["wrapperHash"] == effect["wrapperHash"]:
                    receipt = _state_receipt(submission, batch["stateReceiptId"])
                    break
            receipt_live = bool(
                receipt is not None and _receipt_is_live(receipt, submission)
            )
            batch_live = bool(
                receipt_live
                and _visual_effect_current(
                    data, submission, effect, restored=restored
                )
            )
            disposition = (
                "current-intent" if scene_eligible and batch_live
                else "context-only"
            )
            if disposition == "current-intent":
                reason = ""
            elif not receipt_live:
                reason = "edit-invalidated"
            elif not batch_live:
                reason = "replay-required"
            else:
                reason = scene_reason
            items.append({
                "binding": contribution_binding,
                "stateReceiptId": receipt["requestId"] if receipt else "",
                "kind": "visual-edit",
                "disposition": disposition,
                "reason": reason,
                "wrapperHash": effect["wrapperHash"],
                "batchHash": effect["batchHash"],
                "editIndex": effect["editIndex"],
                "contributingEdits": effect["contributingEdits"],
                "payload": {
                    "kind": effect["kind"],
                    "viewport": effect["viewport"],
                    "locator": effect["locator"],
                    "property": effect["property"],
                    "oldValue": effect["oldValue"],
                    "newValue": effect["newValue"],
                    "source": effect["source"],
                },
            })
    has_global = bool(submission["globalFeedback"].strip())
    visual_blocked = False
    for decl in declaration["scenes"]:
        data = next(
            scene for scene in submission["scenes"]
            if scene["sceneId"] == decl["id"]
        )
        visual = visual_net_effects(data, submission)
        if visual["conflict"] or visual["replayFailed"]:
            visual_blocked = True
            break
    if visual_blocked:
        status = "blocked"
    elif not items and not has_global and not has_unbound_content:
        status = "empty"
    elif any(item["disposition"] == "current-intent" for item in items):
        status = "pending-review"
    elif (
        has_global
        and not items
        and not has_unbound_content
        and intent in ("confirm", "revise")
        and not selection_pending
        and current_validity == "current"
    ):
        status = "pending-review"
    else:
        status = "blocked"
    return {
        "schemaVersion": HANDOFF_SCHEMA_VERSION,
        "kind": "preview-scene-set-handoff",
        "binding": dict(binding),
        "decisionId": decision_id,
        "intent": intent,
        "scope": dict(scope),
        "status": status,
        "requiresUserConfirmation": True,
        "writesSource": False,
        "items": items,
        "globalFeedback": submission["globalFeedback"],
        "errors": list(submission["errors"]),
    }


def build_scene_set_result(
    *,
    declaration: dict[str, Any],
    binding: dict[str, Any],
    decision_id: str,
    intent: str,
    submission: dict[str, Any],
    coverage_pass: bool,
    missing_scene_ids: list[str],
    recorded_validity: str,
    current_validity: str,
    dd_selection: dict[str, Any] | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the canonical SceneSetResult from a validated submission."""
    if recorded_validity not in RECORDED_VALIDITIES:
        _fail("recordedValidity is invalid", "recordedValidity")
    if current_validity not in CURRENT_VALIDITIES:
        _fail("currentValidity is invalid", "currentValidity")
    source_by_id = {
        item["sourceId"]: item for item in (sources or [])
        if isinstance(item, dict) and isinstance(item.get("sourceId"), str)
    }
    scope = scope_for(declaration, submission["selectedDirectionId"])
    handoff = build_handoff(
        declaration=declaration,
        binding=binding,
        decision_id=decision_id,
        intent=intent,
        submission=submission,
        scope=scope,
        current_validity=current_validity,
    )
    required = set(scope["requiredSceneIds"])
    scene_results: list[dict[str, Any]] = []
    all_derived_errors: list[dict[str, Any]] = []
    for decl_scene in declaration["scenes"]:
        data = next(
            scene for scene in submission["scenes"]
            if scene["sceneId"] == decl_scene["id"]
        )
        scene_status = "required" if decl_scene["id"] in required else (
            "selection-pending" if scope["selectionPending"] else "not-selected"
        )
        visual = visual_net_effects(data, submission)
        derived_errors: list[dict[str, Any]] = []
        if visual["conflict"]:
            for conflict in visual["conflicts"]:
                derived_errors.append({
                    "code": "visual_conflict",
                    "sceneId": decl_scene["id"],
                    "requestId": None,
                    "reason": (
                        f"visual edit for {conflict['locator']}."
                        f"{conflict['property']} does not chain: expected "
                        f"{conflict['expected']!r}, got {conflict['actual']!r}"
                    ),
                    "retryable": True,
                })
        if visual["replayFailed"]:
            derived_errors.append({
                "code": "replay_failed",
                "sceneId": decl_scene["id"],
                "requestId": visual["replayFailure"].get("requestId"),
                "reason": str(visual["replayFailure"].get("reason") or "replay-failed"),
                "retryable": True,
            })
        inspection_status = _inspection_status(data, submission)
        if visual["conflict"] or visual["replayFailed"]:
            inspection_status = "invalidated"
        scene_errors = [
            error for error in submission["errors"]
            if error.get("sceneId") in (None, decl_scene["id"])
        ] + derived_errors
        all_derived_errors.extend(derived_errors)
        scene_activations = [
            receipt for receipt in submission["activationReceipts"]
            if isinstance(receipt.get("binding"), dict)
            and receipt["binding"].get("sceneId") == decl_scene["id"]
        ]
        scene_states = [
            receipt for receipt in submission["stateReceipts"]
            if isinstance(receipt.get("binding"), dict)
            and receipt["binding"].get("sceneId") == decl_scene["id"]
        ]
        scene_invalidations = [
            receipt for receipt in submission["invalidations"]
            if isinstance(receipt.get("binding"), dict)
            and receipt["binding"].get("sceneId") == decl_scene["id"]
        ]
        scene_leaves = [
            receipt for receipt in submission["leaveReceipts"]
            if isinstance(receipt.get("binding"), dict)
            and receipt["binding"].get("sceneId") == decl_scene["id"]
        ]
        if scope["selectionPending"]:
            scene_eligible = False
        elif intent == "confirm":
            scene_eligible = (
                scene_status == "required"
                and inspection_status == "checked"
                and current_validity == "current"
            )
        elif intent == "revise":
            # revise does not require a mark-check; each item still needs a
            # live receipt of its own activation to enter current-intent.
            scene_eligible = (
                scene_status == "required" and current_validity == "current"
            )
        else:
            scene_eligible = False
        if scene_eligible:
            scene_reason = ""
        elif scope["selectionPending"]:
            scene_reason = "selection-pending"
        elif scene_status != "required":
            scene_reason = "not-selected"
        elif intent == "confirm" and inspection_status != "checked":
            scene_reason = "inspection-" + inspection_status
        elif current_validity != "current":
            scene_reason = "source-" + current_validity
        else:
            scene_reason = "intent-" + intent
        live_anchors = _capture_live_anchors(data, submission)
        current_anchors = current_anchor_ids(data, submission)
        restored = _scene_evidence_restored(data, submission)
        superseded_feedback = superseded_feedback_ids(data)
        latest_id = _latest_activation_id(submission, data["sceneId"])
        evidence_status: list[dict[str, Any]] = []
        for anchor in data["anchors"]:
            anchor_live = anchor["anchorId"] in current_anchors
            # Empty content is never eligible evidence (A07/A12).
            anchor_has_content = bool(anchor["comment"].strip())
            item_eligible = scene_eligible and anchor_live and anchor_has_content
            if item_eligible:
                reason = ""
            elif not anchor_has_content:
                reason = "empty-comment"
            elif anchor["anchorId"] not in live_anchors:
                reason = "anchor-invalidated"
            elif (
                anchor["binding"]["activationId"] != latest_id
                and not restored
            ):
                reason = "replay-required"
            else:
                reason = scene_reason
            evidence_status.append({
                "kind": "anchor",
                "id": anchor["anchorId"],
                "status": "eligible" if item_eligible else "historical-only",
                "reason": reason,
            })
        for feedback in data["feedback"]:
            feedback_has_content = bool(feedback["text"].strip())
            if feedback["binding"] is None:
                feedback_live = False
                feedback_current = False
            else:
                receipt = _state_receipt(
                    submission, feedback["stateReceiptId"] or ""
                )
                feedback_live = bool(
                    receipt is not None and _receipt_is_live(receipt, submission)
                )
                feedback_current = bool(
                    feedback_live
                    and _feedback_activation_current(
                        data, feedback, submission, restored=restored
                    )
                )
            item_eligible = (
                scene_eligible and feedback_current and feedback_has_content
                and feedback["feedbackId"] not in superseded_feedback
            )
            if item_eligible:
                reason = ""
            elif feedback["feedbackId"] in superseded_feedback:
                reason = "superseded"
            elif not feedback_has_content:
                reason = "empty-text"
            elif not feedback_live:
                reason = "feedback-invalidated"
            elif not feedback_current:
                reason = "replay-required"
            else:
                reason = scene_reason
            evidence_status.append({
                "kind": "feedback",
                "id": feedback["feedbackId"],
                "status": "eligible" if item_eligible else "historical-only",
                "reason": reason,
            })
        for batch in data["visualBatches"]:
            receipt = _state_receipt(submission, batch["stateReceiptId"])
            receipt_live = bool(
                receipt is not None and _receipt_is_live(receipt, submission)
            )
            batch_current = bool(
                receipt_live
                and (
                    batch["binding"]["activationId"] == latest_id
                    or restored
                )
            )
            item_eligible = scene_eligible and batch_current
            if item_eligible:
                reason = ""
            elif not receipt_live:
                reason = "edit-invalidated"
            elif not batch_current:
                reason = "replay-required"
            else:
                reason = scene_reason
            evidence_status.append({
                "kind": "visual-batch",
                "id": batch["wrapperHash"],
                "status": "eligible" if item_eligible else "historical-only",
                "reason": reason,
            })
        if data["inspection"] is not None:
            inspection_eligible = (
                intent in ("confirm", "revise")
                and scene_status == "required"
                and not scope["selectionPending"]
                and inspection_status == "checked"
                and current_validity == "current"
            )
            evidence_status.append({
                "kind": "inspection",
                "id": data["inspection"].get("stateReceiptId", ""),
                "status": "eligible" if inspection_eligible
                else "historical-only",
                "reason": "" if inspection_eligible else scene_reason,
            })
        facts = source_by_id.get(decl_scene["sourceId"], {})
        last = data.get("lastBinding") if isinstance(
            data.get("lastBinding"), dict
        ) else {}
        scene_results.append({
            "sceneId": decl_scene["id"],
            "directionId": decl_scene["directionId"],
            "stepId": decl_scene["stepId"],
            "stateId": decl_scene["stateId"],
            "sourceId": decl_scene["sourceId"],
            "sourceHash": facts.get("sourceHash", last.get("sourceHash", "")),
            "routeUrl": facts.get("routeUrl", last.get("routeUrl", "")),
            "scopeStatus": scene_status,
            "visited": any(
                receipt.get("status") == "active"
                for receipt in scene_activations
            ),
            "reviewRevision": data["reviewRevision"],
            "inspectionStatus": inspection_status,
            "data": data,
            "evidenceStatus": evidence_status,
            "activationReceipts": scene_activations,
            "stateReceipts": scene_states,
            "invalidations": scene_invalidations,
            "leaveReceipts": scene_leaves,
            "errors": scene_errors,
        })
    return {
        "schemaVersion": SCENE_SET_SCHEMA_VERSION,
        "binding": dict(binding),
        "decisionId": decision_id,
        "intent": intent,
        "scope": scope,
        "recordedValidity": recorded_validity,
        "currentValidity": current_validity,
        "coverage": {
            "pass": bool(coverage_pass),
            "missingSceneIds": list(missing_scene_ids),
            "reasons": [
                error for error in submission["errors"]
                if error.get("code") in ("coverage", "inspection")
            ],
        },
        "ddSelection": dd_selection,
        "globalFeedback": submission["globalFeedback"],
        "scenes": scene_results,
        "errors": list(submission["errors"]) + all_derived_errors,
        "handoff": handoff,
    }


def scene_result_digest(result: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(result).encode("utf-8")).hexdigest()


def scene_result_ref(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": SCENE_SET_SCHEMA_VERSION,
        "setDigest": result["binding"]["setDigest"],
        "round": result["binding"]["round"],
        "sha256": scene_result_digest(result),
    }


def render_scene_set_log_block(result: dict[str, Any]) -> str:
    """One canonical, machine-readable result block (unique per round)."""
    return (
        "\n```" + SCENE_SET_RESULT_BLOCK + "\n"
        + canonical_json(result)
        + "\n```\n"
    )


_RESULT_KEYS = {
    "schemaVersion", "binding", "decisionId", "intent", "scope",
    "recordedValidity", "currentValidity", "coverage", "ddSelection",
    "globalFeedback", "scenes", "errors", "handoff",
}
_HANDOFF_KEYS = {
    "schemaVersion", "kind", "binding", "decisionId", "intent", "scope",
    "status", "requiresUserConfirmation", "writesSource", "items",
    "globalFeedback", "errors",
}
_SCOPE_KEYS = {
    "selectedDirectionId", "requiredSceneIds", "notSelectedSceneIds",
    "selectionPending",
}
_COVERAGE_KEYS = {"pass", "missingSceneIds", "reasons"}


def submission_from_result(result: dict[str, Any]) -> dict[str, Any]:
    """Reassemble the normalized submission facts recorded in a result.

    The canonical block carries every scene's ``SceneReviewData`` and receipts;
    rebuilding from it lets the read side reproject handoff without ever
    consulting a decision entry.
    """
    scenes: list[dict[str, Any]] = []
    activation_receipts: list[dict[str, Any]] = []
    state_receipts: list[dict[str, Any]] = []
    invalidations: list[dict[str, Any]] = []
    leave_receipts: list[dict[str, Any]] = []
    for scene in result["scenes"]:
        scenes.append(dict(scene["data"]))
        activation_receipts.extend(scene["activationReceipts"])
        state_receipts.extend(scene["stateReceipts"])
        invalidations.extend(scene["invalidations"])
        leave_receipts.extend(scene["leaveReceipts"])
    errors = [
        error for error in result["errors"]
        if error.get("code") not in ("visual_conflict", "replay_failed")
    ]
    return {
        "schemaVersion": SUBMISSION_SCHEMA_VERSION,
        "binding": dict(result["binding"]),
        "intent": result["intent"],
        "selectedDirectionId": result["scope"]["selectedDirectionId"],
        "globalFeedback": result["globalFeedback"],
        "scenes": scenes,
        "activationReceipts": activation_receipts,
        "stateReceipts": state_receipts,
        "invalidations": invalidations,
        "leaveReceipts": leave_receipts,
        "pending": {"settledRequestIds": [], "unresolvedRequestIds": []},
        "errors": errors,
    }


def reproject_handoff(
    recorded_result: dict[str, Any],
    declaration: dict[str, Any],
    *,
    current_validity: str,
) -> dict[str, Any]:
    """Project handoff again against the read-time source validity."""
    if current_validity not in CURRENT_VALIDITIES:
        _fail("currentValidity is invalid", "currentValidity")
    submission = submission_from_result(recorded_result)
    return build_handoff(
        declaration=declaration,
        binding=recorded_result["binding"],
        decision_id=recorded_result["decisionId"],
        intent=recorded_result["intent"],
        submission=submission,
        scope=scope_for(
            declaration, recorded_result["scope"]["selectedDirectionId"]
        ),
        current_validity=current_validity,
    )


def _normalise_snapshot_sources(raw: object) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        _fail("scene_set_snapshot.sources must be an array", "sources")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        field = f"scene_set_snapshot.sources[{index}]"
        obj = _require_object(item, field)
        _require_exact_keys(
            obj,
            {"sourceId", "kind", "sourceHash", "routeUrl", "location",
             "originalLocation"},
            field,
        )
        source_id = _require_id(obj.get("sourceId"), f"{field}.sourceId")
        if source_id in seen:
            _fail(f"duplicate sourceId in snapshot: {source_id}", field)
        seen.add(source_id)
        kind = obj.get("kind")
        if kind not in ("path", "html", "live-route"):
            _fail(f"{field}.kind is unsupported", f"{field}.kind")
        out.append({
            "sourceId": source_id,
            "kind": kind,
            "sourceHash": _require_string(
                obj.get("sourceHash"), f"{field}.sourceHash", allow_empty=False
            ),
            "routeUrl": _require_string(
                obj.get("routeUrl", ""), f"{field}.routeUrl"
            ),
            "location": _require_string(
                obj.get("location", ""), f"{field}.location"
            ),
            "originalLocation": _require_string(
                obj.get("originalLocation", ""), f"{field}.originalLocation"
            ),
        })
    if not out:
        _fail("scene_set_snapshot.sources must not be empty", "sources")
    return out


def validate_scene_set_snapshot(
    value: object, *, expected_round: int | None = None,
) -> dict[str, Any]:
    """Validate a scene-set input snapshot and recompute its set digest.

    A stored ``setDigest`` label is never trusted: the declaration and source
    summaries are normalized again and hashed, and any disagreement is a read
    failure. This is the read-side half of "tampering with the set digest must
    be rejected".
    """
    try:
        obj = _require_object(value, "scene_set_snapshot")
        _require_exact_keys(
            obj,
            {"schemaVersion", "round", "setId", "revision", "setDigest",
             "declaration", "sources"},
            "scene_set_snapshot",
        )
        if obj.get("schemaVersion") != 1:
            _fail("scene_set_snapshot.schemaVersion is unsupported",
                  "scene_set_snapshot.schemaVersion")
        round_n = obj.get("round")
        if not isinstance(round_n, int) or isinstance(round_n, bool):
            _fail("scene_set_snapshot.round must be an integer",
                  "scene_set_snapshot.round")
        if expected_round is not None and round_n != expected_round:
            _fail("scene_set_snapshot.round disagrees with the log section",
                  "scene_set_snapshot.round")
        declaration = normalize_scene_set(obj.get("declaration"))
        if declaration["setId"] != obj.get("setId"):
            _fail("scene_set_snapshot.setId disagrees with its declaration",
                  "scene_set_snapshot.setId")
        if declaration["revision"] != obj.get("revision"):
            _fail("scene_set_snapshot.revision disagrees with its declaration",
                  "scene_set_snapshot.revision")
        stored_digest = obj.get("setDigest")
        if not isinstance(stored_digest, str) or not stored_digest:
            _fail("scene_set_snapshot.setDigest is invalid",
                  "scene_set_snapshot.setDigest")
        sources = _normalise_snapshot_sources(obj.get("sources"))
        computed = compute_set_digest(declaration, sources)
        if computed != stored_digest:
            _fail(
                "scene_set_snapshot.setDigest does not match its declaration "
                "and sources",
                "scene_set_snapshot.setDigest",
            )
    except SceneSetError as exc:
        raise SceneSetReadError(
            f"scene-set snapshot is invalid: {exc}",
            code="scene_set_snapshot_invalid",
            round_n=expected_round or 0,
        ) from exc
    return {
        "schemaVersion": 1,
        "round": round_n,
        "setId": declaration["setId"],
        "revision": declaration["revision"],
        "setDigest": stored_digest,
        "declaration": declaration,
        "sources": sources,
    }


def validate_scene_set_result(
    value: object, *, expected_round: int | None = None,
    declaration: dict[str, Any] | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate the canonical ``SceneSetResult``, deeply when a declaration is known.

    The shallow pass only proves the top-level envelope. With the snapshot
    declaration available the result is re-derived from its own recorded scene
    data and receipts and compared byte-for-byte; a block that was minimized,
    extended or made internally inconsistent fails closed.
    """
    try:
        obj = _require_object(value, "scene_set_result")
        missing = sorted(_RESULT_KEYS - set(obj))
        if missing:
            _fail(
                f"scene_set_result is missing field(s): {', '.join(missing)}",
                "scene_set_result",
            )
        _require_exact_keys(obj, _RESULT_KEYS, "scene_set_result")
        if obj.get("schemaVersion") != SCENE_SET_SCHEMA_VERSION:
            _fail("scene_set_result.schemaVersion is unsupported",
                  "scene_set_result.schemaVersion")
        binding = _require_object(obj.get("binding"), "scene_set_result.binding")
        _require_exact_keys(
            binding, {"setId", "revision", "setDigest", "round"},
            "scene_set_result.binding",
        )
        for key in ("setId", "setDigest"):
            if not isinstance(binding.get(key), str) or not binding[key]:
                _fail(f"scene_set_result.binding.{key} is invalid",
                      f"scene_set_result.binding.{key}")
        for key in ("revision", "round"):
            if not isinstance(binding.get(key), int) or isinstance(
                binding.get(key), bool
            ):
                _fail(f"scene_set_result.binding.{key} is invalid",
                      f"scene_set_result.binding.{key}")
        if expected_round is not None and binding["round"] != expected_round:
            _fail(
                "scene_set_result binding round disagrees with section",
                "scene_set_result.binding.round",
            )
        if not isinstance(obj.get("decisionId"), str) or not obj["decisionId"]:
            _fail("scene_set_result.decisionId is invalid",
                  "scene_set_result.decisionId")
        if obj.get("intent") not in INTENTS:
            _fail("scene_set_result.intent is invalid", "scene_set_result.intent")
        scope = _require_object(obj.get("scope"), "scene_set_result.scope")
        missing = sorted(_SCOPE_KEYS - set(scope))
        if missing:
            _fail(
                "scene_set_result.scope is missing field(s): "
                + ", ".join(missing),
                "scene_set_result.scope",
            )
        _require_exact_keys(scope, _SCOPE_KEYS, "scene_set_result.scope")
        coverage = _require_object(
            obj.get("coverage"), "scene_set_result.coverage"
        )
        missing = sorted(_COVERAGE_KEYS - set(coverage))
        if missing:
            _fail(
                "scene_set_result.coverage is missing field(s): "
                + ", ".join(missing),
                "scene_set_result.coverage",
            )
        _require_exact_keys(coverage, _COVERAGE_KEYS, "scene_set_result.coverage")
        if not isinstance(coverage.get("pass"), bool):
            _fail("scene_set_result.coverage.pass must be a boolean",
                  "scene_set_result.coverage.pass")
        for key in ("missingSceneIds", "reasons"):
            if not isinstance(coverage.get(key), list):
                _fail(f"scene_set_result.coverage.{key} must be an array",
                      f"scene_set_result.coverage.{key}")
        if not isinstance(obj.get("globalFeedback"), str):
            _fail("scene_set_result.globalFeedback must be a string",
                  "scene_set_result.globalFeedback")
        if not isinstance(obj.get("scenes"), list):
            _fail("scene_set_result.scenes must be an array",
                  "scene_set_result.scenes")
        if not isinstance(obj.get("errors"), list):
            _fail("scene_set_result.errors must be an array",
                  "scene_set_result.errors")
        handoff = _require_object(obj.get("handoff"), "scene_set_result.handoff")
        missing = sorted(_HANDOFF_KEYS - set(handoff))
        if missing:
            _fail(
                "scene_set_result.handoff is missing field(s): "
                + ", ".join(missing),
                "scene_set_result.handoff",
            )
        _require_exact_keys(handoff, _HANDOFF_KEYS, "scene_set_result.handoff")
        if handoff.get("kind") != "preview-scene-set-handoff":
            _fail("scene_set_result.handoff.kind is invalid",
                  "scene_set_result.handoff.kind")
        if handoff.get("status") not in ("pending-review", "blocked", "empty"):
            _fail("scene_set_result.handoff.status is invalid",
                  "scene_set_result.handoff.status")
        if not isinstance(handoff.get("items"), list):
            _fail("scene_set_result.handoff.items must be an array",
                  "scene_set_result.handoff.items")
        if obj.get("recordedValidity") not in RECORDED_VALIDITIES:
            _fail("scene_set_result.recordedValidity is invalid",
                  "scene_set_result.recordedValidity")
        if obj.get("currentValidity") not in CURRENT_VALIDITIES:
            _fail("scene_set_result.currentValidity is invalid",
                  "scene_set_result.currentValidity")
    except SceneSetError as exc:
        raise SceneSetReadError(
            f"scene_set_result is invalid: {exc}",
            code="scene_set_record_invalid",
            round_n=expected_round or 0,
        ) from exc
    if declaration is None:
        return obj
    # The recorded set binding must agree with the frozen declaration and its
    # recomputed digest; a block that renumbers its own set cannot be accepted
    # (F27/A14/A16/R06/R08).
    if (
        binding["setId"] != declaration["setId"]
        or binding["revision"] != declaration["revision"]
    ):
        raise SceneSetReadError(
            "scene_set_result.binding does not match the frozen declaration",
            code="scene_set_record_mismatch",
            round_n=expected_round or 0,
        )
    if sources is not None and (
        compute_set_digest(declaration, sources) != binding["setDigest"]
    ):
        raise SceneSetReadError(
            "scene_set_result.binding.setDigest does not match the frozen "
            "declaration and sources",
            code="scene_set_record_mismatch",
            round_n=expected_round or 0,
        )
    try:
        submission = submission_from_result(obj)
        normalised = normalize_submission(submission, declaration, binding, sources)
        # Coverage is derived, never accepted from the block (S-04): rebuild
        # it from the recorded receipts and inspections before projecting.
        derived_scope = scope_for(
            declaration, normalised["selectedDirectionId"]
        )
        derived_checked = checked_scene_ids(declaration, normalised)
        derived_missing = [
            scene_id for scene_id in derived_scope["requiredSceneIds"]
            if scene_id not in derived_checked
        ]
        derived_pass = bool(
            derived_scope["requiredSceneIds"]
            and not derived_missing
            and not derived_scope["selectionPending"]
        )
        if (
            coverage["pass"] != derived_pass
            or list(coverage["missingSceneIds"]) != derived_missing
        ):
            _fail(
                "scene_set_result.coverage does not match its recorded "
                "receipts and inspections",
                "scene_set_result.coverage",
                code="scene_set_record_mismatch",
            )
        if obj["intent"] == "confirm" and not derived_pass:
            _fail(
                "a confirm result cannot record incomplete coverage",
                "scene_set_result.coverage",
                code="scene_set_record_mismatch",
            )
        # ddSelection is derived from the frozen declaration and the selected
        # direction, never trusted from the block (A14/A16/R06/R08).
        derived_dd_selection = dd_selection_for(
            declaration, normalised["selectedDirectionId"]
        )
        rebuilt = build_scene_set_result(
            declaration=declaration,
            binding=binding,
            decision_id=obj["decisionId"],
            intent=obj["intent"],
            submission=normalised,
            coverage_pass=derived_pass,
            missing_scene_ids=derived_missing,
            recorded_validity=obj["recordedValidity"],
            current_validity=obj["currentValidity"],
            dd_selection=derived_dd_selection,
            sources=sources,
        )
    except SceneSetReadError:
        raise
    except (SceneSetError, KeyError, TypeError, ValueError) as exc:
        raise SceneSetReadError(
            f"scene_set_result is invalid: {exc}",
            code="scene_set_record_invalid",
            round_n=expected_round or 0,
        ) from exc
    if canonical_json(rebuilt) != canonical_json(obj):
        raise SceneSetReadError(
            "scene_set_result content does not match its declared inputs",
            code="scene_set_record_mismatch",
            round_n=expected_round or 0,
        )
    return obj


def _log_line_value(value: object) -> str:
    return str(value).replace("\r", "\\r").replace("\n", "\\n")


def _log_line_text(value: str) -> str:
    return value.replace("\\r", "\r").replace("\\n", "\n")


def read_scene_set_round_facts(log_text: str, round_n: int) -> dict[str, Any]:
    """Parse the human-readable round header the canonical block sits under.

    The confirm reader no longer consults the recovery-only decision entry
    (F49), so the facts the confirm also records in prose (report_ref,
    timestamp, feedback, selected labels, floor/coverage) are cross-checked
    against this projection of the same log. The canonical JSON block remains
    the semantic authority; this only closes the fields the block does not
    carry.
    """
    matches = list(_ROUND_RE.finditer(log_text))
    sections: list[tuple[int, int]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(log_text)
        if int(match.group(1)) == round_n:
            sections.append((match.end(), end))
    if len(sections) != 1:
        raise SceneSetReadError(
            f"log.md has {len(sections)} sections for round {round_n}; "
            "expected one",
            code="scene_set_round_section_invalid" if sections
            else "scene_set_log_missing",
            round_n=round_n,
        )
    start, end = sections[0]
    section = log_text[start:end]
    fence = section.find("```" + SCENE_SET_RESULT_BLOCK)
    if fence >= 0:
        section = section[:fence]
    facts: dict[str, Any] = {"round": round_n}
    for line in section.splitlines():
        if not line.startswith("- "):
            continue
        key, _, value = line[2:].partition(": ")
        if key == "feedback":
            try:
                facts["feedback"] = json.loads(value)
            except json.JSONDecodeError:
                facts["feedback"] = value
        elif key == "selected":
            facts["selected_options"] = [
                _log_line_text(item) for item in value.split(", ") if item
            ]
        elif key in ("aborted", "skipped", "floor_pass", "coverage_pass",
                     "timeout"):
            facts[key] = value.strip() == "true"
        elif key in ("report_ref", "timestamp", "decision_id", "intent"):
            facts[key] = _log_line_text(value)
    return facts


def read_scene_set_log_result(
    log_text: str, round_n: int, *,
    declaration: dict[str, Any] | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read the unique canonical result block for one round from ``log.md``.

    Missing log, missing block, duplicate block or a binding conflict all fail
    closed. Decision entries are never consulted as a fallback.
    """
    matches = list(_ROUND_RE.finditer(log_text))
    sections: list[tuple[int, int]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(log_text)
        if int(match.group(1)) == round_n:
            sections.append((match.end(), end))
    if len(sections) != 1:
        raise SceneSetReadError(
            f"log.md has {len(sections)} sections for round {round_n}; expected one",
            code="scene_set_round_section_invalid" if sections else "scene_set_log_missing",
            round_n=round_n,
        )
    start, end = sections[0]
    section = log_text[start:end]
    blocks = _FENCE_RE.findall(section)
    if len(blocks) != 1:
        raise SceneSetReadError(
            f"log.md round {round_n} has {len(blocks)} canonical blocks; expected one",
            code="scene_set_block_duplicate" if blocks else "scene_set_block_missing",
            round_n=round_n,
        )
    try:
        payload = json.loads(blocks[0])
    except json.JSONDecodeError as exc:
        raise SceneSetReadError(
            f"log.md round {round_n} canonical block is unreadable: {exc}",
            code="scene_set_block_corrupt", round_n=round_n,
        ) from exc
    return validate_scene_set_result(
        payload, expected_round=round_n, declaration=declaration, sources=sources
    )


