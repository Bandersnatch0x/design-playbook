"""Shared, host-neutral integrity rules for Preview artifacts."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ARTIFACT_ROUND = re.compile(
    r"^(?:(?:confirm|decision|scene-set)-)?round-(\d+)\.(?:html|json)$", re.I
)
_CONFIRM_NAME = re.compile(r"^confirm-round-(\d+)\.json$", re.I)
_DECISION_NAME = re.compile(r"^decision-round-(\d+)\.json$", re.I)
_LOG_ROUND = re.compile(r"^## round (\d+)", re.MULTILINE)


def confirm_name(round_n: int) -> str:
    """The confirm-record filename for one round (single owner, ADR-0039)."""
    return f"confirm-round-{round_n}.json"


def decision_name(round_n: int) -> str:
    """The decision-entry filename for one round (single owner, ADR-0039)."""
    return f"decision-round-{round_n}.json"


def prototype_name(round_n: int) -> str:
    """The prototype filename for one round (single owner, ADR-0039)."""
    return f"round-{round_n}.html"


@dataclass(frozen=True)
class FloorResult:
    passed: bool
    reason: str


@dataclass(frozen=True)
class IntegrityFact:
    code: str
    detail: str
    path: Path | None = None
    expected: str = ""
    actual: str = ""


@dataclass(frozen=True, init=False)
class ConfirmRecord:
    path: Path
    _data_json: str
    round: int | None
    valid: bool
    prototype_status: str
    expected_digest: str = ""
    actual_digest: str = ""

    def __init__(
        self,
        path: Path,
        data: object,
        round: int | None,
        valid: bool,
        prototype_status: str,
        expected_digest: str = "",
        actual_digest: str = "",
    ) -> None:
        object.__setattr__(self, "path", path)
        object.__setattr__(
            self,
            "_data_json",
            json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )
        object.__setattr__(self, "round", round)
        object.__setattr__(self, "valid", valid)
        object.__setattr__(self, "prototype_status", prototype_status)
        object.__setattr__(self, "expected_digest", expected_digest)
        object.__setattr__(self, "actual_digest", actual_digest)

    @property
    def data(self) -> object:
        """Return a detached value so callers cannot mutate the snapshot."""
        return json.loads(self._data_json)


@dataclass(frozen=True)
class PreviewSnapshot:
    preview_dir: Path
    occurred: bool
    occurrence_sources: tuple[str, ...]
    current_round: int | None
    current_confirms: tuple[ConfirmRecord, ...]
    canonical_current_confirm: ConfirmRecord | None
    facts: tuple[IntegrityFact, ...]
    rounds: tuple[int, ...] = ()
    scene_set_rounds: tuple[int, ...] = ()
    scene_set_current: dict[str, Any] | None = None


def evaluate_feedback_floor(
    feedback: str, anchors: list[object], *, has_visual_edits: bool = False,
) -> FloorResult:
    """Apply ADR-0008; visual intent must already be validated by the transaction."""
    feedback = (feedback or "").strip()
    if not feedback and not anchors and not has_visual_edits:
        return FloorResult(
            False,
            "confirm with no substantive feedback: empty feedback and no anchor",
        )
    for anchor in anchors:
        if not isinstance(anchor, dict):
            return FloorResult(False, "anchor is not an object")
        selector = str(anchor.get("selector") or "").strip()
        comment = str(anchor.get("comment") or "").strip()
        if not selector or not comment:
            return FloorResult(
                False,
                "anchor missing non-empty selector and comment: "
                f"selector={selector!r} comment={comment!r}",
            )
    return FloorResult(True, "")


def prototype_html_digest(raw: bytes) -> str:
    """Return LF-normalized SHA-256 for trusted prototype bytes."""
    normalized = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(normalized).hexdigest()


_MISSING = object()


def compute_binding_digest(
    *, round_n: int, prototype_html_hash: str, report_ref: str,
    summary: str, options: list[str], route_url: str | object = "",
    set_digest: str | object = _MISSING,
) -> dict[str, Any]:
    """Build the binding record (canonical fields + SHA-256 digest).

    Single source of truth for the binding shape — transaction.py uses it
    to write, load_entry() uses it to validate on read, and
    _valid_decision_entry() uses it for the G5 gate. Moving it here keeps
    the write side and read side from drifting.

    Writers use the default (``""``): the key is present, meaning no live
    route. Readers rebuilding a record written before the live-route work
    pass ``_MISSING`` instead, which keeps the key out of the canonical
    bytes so a published record's digest still matches what wrote it.
    See ``binding_equivalent`` for replay comparison.
    """
    fields = {
        "round": round_n,
        "prototype_html_hash": prototype_html_hash,
        "report_ref": report_ref,
        "summary": summary,
        "options": list(options),
    }
    if route_url is not _MISSING:
        # The bound live-route URL is part of the digest so a committed round
        # replays from the record instead of re-observing the network.
        fields["route_url"] = route_url
    if set_digest is not _MISSING:
        # A scene-set round binds its immutable SceneSetSnapshot digest too.
        # Legacy callers omit it so their canonical bytes stay unchanged.
        fields["set_digest"] = set_digest
    canonical = json.dumps(
        fields, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return {"digest": hashlib.sha256(canonical).hexdigest(), **fields}


def binding_equivalent(stored: dict[str, Any], expected: dict[str, Any]) -> bool:
    """Replay comparison across binding eras.

    Equal digests always match. When they differ, an absent ``route_url``
    compares equal to the empty string in both directions: the pre-key and
    static eras have the same meaning (no live route) and a replay of either
    must repair its projections instead of failing the round. Any other
    difference — including two different route URLs — stays a conflict.
    """
    if stored.get("digest") == expected.get("digest"):
        return True
    stored_route = stored.get("route_url", "")
    expected_route = expected.get("route_url", "")
    if not isinstance(stored_route, str) or not isinstance(expected_route, str):
        return False
    if stored_route != expected_route:
        return False
    keys = ["round", "prototype_html_hash", "report_ref", "summary", "options"]
    if "set_digest" in stored or "set_digest" in expected:
        keys.append("set_digest")
    return all(
        stored.get(key) == expected.get(key)
        for key in keys
    )


def _round_from_name(name: str) -> int | None:
    match = _ARTIFACT_ROUND.match(name)
    return int(match.group(1)) if match else None


def _confirm_round(path: Path, data: dict[str, Any]) -> int | None:
    filename_round = _round_from_name(path.name)
    raw = data.get("round")
    json_round: int | None = None
    if isinstance(raw, int) and not isinstance(raw, bool):
        json_round = raw
    elif isinstance(raw, str) and raw.strip().isdigit():
        json_round = int(raw)
    if (
        filename_round is not None
        and json_round is not None
        and filename_round != json_round
    ):
        return None
    return json_round if json_round is not None else filename_round


def _is_confirmed_valid(data: object) -> bool:
    return (
        isinstance(data, dict)
        and data.get("confirmed") is True
        and data.get("floor_pass") is True
        and data.get("aborted") is not True
    )


def _valid_decision_entry(path: Path) -> bool:
    match = _DECISION_NAME.match(path.name)
    if not match or not path.is_file():
        return False
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    if not isinstance(entry, dict) or entry.get("schema_version") != 1:
        return False
    binding = entry.get("binding")
    outcome = entry.get("outcome")
    if not (
        isinstance(entry.get("decision_id"), str)
        and bool(entry["decision_id"])
        and isinstance(binding, dict)
        and binding.get("round") == int(match.group(1))
        and isinstance(binding.get("prototype_html_hash"), str)
        and isinstance(binding.get("report_ref"), str)
        and isinstance(binding.get("summary"), str)
        and isinstance(binding.get("options"), list)
        and all(isinstance(item, str) for item in binding["options"])
        and isinstance(binding.get("route_url", ""), str)
        and isinstance(outcome, dict)
    ):
        return False
    expected = compute_binding_digest(
        round_n=binding["round"],
        prototype_html_hash=binding["prototype_html_hash"],
        report_ref=binding["report_ref"],
        summary=binding["summary"],
        options=binding["options"],
        route_url=binding.get("route_url", _MISSING),
    )
    return binding.get("digest") == expected["digest"]


def _valid_scene_decision_entry(path: Path) -> bool:
    match = _DECISION_NAME.match(path.name)
    if not match or not path.is_file():
        return False
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    return (
        isinstance(entry, dict)
        and entry.get("schema_version") == 2
        and isinstance(entry.get("scene_set"), dict)
        and isinstance(entry["scene_set"].get("result"), dict)
        and isinstance(entry.get("binding"), dict)
        and entry["binding"].get("round") == int(match.group(1))
    )


def _invalid_scene_set_projection(snapshot: object = None) -> dict[str, Any]:
    declaration = snapshot.get("declaration") if isinstance(snapshot, dict) else None
    if not isinstance(declaration, dict):
        declaration = {}
    set_id = declaration.get("setId")
    revision = declaration.get("revision")
    set_digest = snapshot.get("setDigest") if isinstance(snapshot, dict) else None
    return {
        "schemaVersion": 1,
        "setId": set_id if isinstance(set_id, str) else None,
        "revision": (
            revision
            if isinstance(revision, int) and not isinstance(revision, bool)
            else None
        ),
        "setDigest": set_digest if isinstance(set_digest, str) else None,
        "selectedDirectionId": None,
        "requiredSceneIds": [],
        "notSelectedSceneIds": [],
        "selectionPending": False,
        "missingSceneIds": [],
        "recordedValidity": "invalid",
        "currentValidity": "unknown",
        "sourceVersions": [],
        "recordedConfirmed": False,
    }


def _scene_set_current(preview_dir: Path, round_n: int) -> dict[str, Any] | None:
    """Project the read-only Console facts for the current scene-set round.

    The canonical log block is the only semantic authority. A decision entry is
    read solely to decide whether a confirm record should be verified; its
    result never substitutes for the log (F3/S-05).
    """
    from design_playbook.mcp.preview import scene_set as scene_set_module

    snapshot_path = preview_dir / f"scene-set-round-{round_n}.json"
    if not snapshot_path.is_file():
        # The round is still a scene-set round (detected from its decision
        # entry or confirm); a missing snapshot is invalid, never a fallback
        # to the legacy v1 confirm path (P-08).
        return _invalid_scene_set_projection()
    try:
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return _invalid_scene_set_projection()
    if not isinstance(snapshot, dict):
        return _invalid_scene_set_projection()

    readback: dict[str, Any] | None = None
    try:
        from design_playbook.mcp.preview import transaction as transaction_module

        readback = transaction_module.read_scene_set_result(preview_dir, round_n)
    except (OSError, TypeError, ValueError):
        readback = None
    if readback is None:
        result: dict[str, Any] = {}
        recorded_validity = "invalid"
        current_validity = "unknown"
    else:
        result = readback["recordedResult"]
        read_validity = readback["readValidity"]
        recorded_validity = (
            "valid"
            if result.get("recordedValidity") == "valid"
            and read_validity.get("recordedValidity") == "valid"
            else "invalid"
        )
        current_validity = read_validity["currentValidity"]

    entry: dict[str, Any] | None = None
    try:
        entry = json.loads(
            (preview_dir / decision_name(round_n)).read_text(encoding="utf-8")
        )
        if not isinstance(entry, dict) or entry.get("schema_version") != 2:
            entry = None
    except (OSError, UnicodeError, json.JSONDecodeError):
        entry = None

    scope = result.get("scope") if isinstance(result.get("scope"), dict) else {}
    declared = snapshot.get("declaration") if isinstance(
        snapshot.get("declaration"), dict
    ) else {}
    raw_required = scope.get("requiredSceneIds")
    if isinstance(raw_required, list):
        # An empty required list is a legitimate fact (a direction with no
        # common scenes yet), never a missing value to be replaced (F28).
        required = list(raw_required)
    else:
        required = [
            scene["id"] for scene in declared.get("scenes", [])
            if isinstance(scene, dict) and isinstance(scene.get("id"), str)
        ]
    coverage = result.get("coverage") if isinstance(result.get("coverage"), dict) else {}
    source_versions = []
    raw_sources = snapshot.get("sources")
    if isinstance(raw_sources, list):
        for source in raw_sources:
            if not isinstance(source, dict):
                continue
            source_id = source.get("sourceId")
            source_hash = source.get("sourceHash")
            if not isinstance(source_id, str) or not isinstance(source_hash, str):
                continue
            source_versions.append({
                "sourceId": source_id,
                "sourceHash": source_hash,
                "routeUrl": (
                    source.get("routeUrl")
                    if isinstance(source.get("routeUrl"), str) else ""
                ),
            })
    confirm_path = preview_dir / confirm_name(round_n)
    recorded_confirmed = False
    if confirm_path.is_file():
        # F-SEC-01/F49: raw confirm flags are not authority. The only
        # confirmation this projection may believe is the one
        # transaction.load_scene_set_confirm accepts: a scene-set confirm
        # record whose binding, scope, coverage, per-scene inspections and
        # sceneResultRef agree with the canonical log block. The reader no
        # longer needs the recovery-only decision entry; a missing entry is a
        # repair concern, not a semantic one (spec 260/261).
        try:
            from design_playbook.mcp.preview import transaction as transaction_module
            from design_playbook.mcp.preview.transaction_errors import (
                ConfirmRecordError,
                TransactionConflict,
            )

            record = transaction_module.load_scene_set_confirm(preview_dir, round_n)
        except (
            ConfirmRecordError,
            TransactionConflict,
            scene_set_module.SceneSetReadError,
            OSError,
            ValueError,
        ):
            recorded_validity = "invalid"
        else:
            if record is None:
                recorded_validity = "invalid"
            else:
                # A recorded confirmation is only believable when the
                # confirm's own coverage fields agree with the result's
                # derived scope (S-04); raw booleans alone are not authority.
                record_scope = record.get("scope")
                recorded_confirmed = (
                    # Only a confirm result can own a confirmation, and its
                    # coverage/floor facts must agree with the canonical
                    # result, not just with the self-described record
                    # (F26/A02/A16/R07).
                    result.get("intent") == "confirm"
                    and (result.get("coverage") or {}).get("pass") is True
                    and record.get("intent") == "confirm"
                    and record.get("confirmed") is True
                    and record.get("floor_pass") is True
                    and record.get("aborted") is not True
                    and record.get("coverage_pass") is True
                    and isinstance(record_scope, dict)
                    and record_scope.get("selectionPending") is False
                )
    elif (
        isinstance(result, dict)
        and result.get("intent") == "confirm"
        and (result.get("coverage") or {}).get("pass") is True
    ):
        # A complete confirm result without its confirm record is an
        # incomplete projection, not a pass. This is a log fact, so it does
        # not depend on the decision entry (F49).
        recorded_validity = "invalid"
    if recorded_validity != "valid" or not result:
        recorded_confirmed = False
    declaration = snapshot.get("declaration") if isinstance(
        snapshot.get("declaration"), dict
    ) else {}
    set_id = declaration.get("setId")
    revision = declaration.get("revision")
    set_digest = snapshot.get("setDigest")
    return {
        "schemaVersion": 1,
        "setId": set_id if isinstance(set_id, str) else None,
        "revision": (
            revision
            if isinstance(revision, int) and not isinstance(revision, bool)
            else None
        ),
        "setDigest": set_digest if isinstance(set_digest, str) else None,
        "selectedDirectionId": scope.get("selectedDirectionId"),
        "requiredSceneIds": required,
        "notSelectedSceneIds": list(scope.get("notSelectedSceneIds") or []),
        "selectionPending": bool(scope.get("selectionPending")),
        "missingSceneIds": list(coverage.get("missingSceneIds") or []),
        "recordedValidity": recorded_validity if result else "invalid",
        "currentValidity": current_validity,
        "sourceVersions": source_versions,
        "recordedConfirmed": recorded_confirmed,
    }


def inspect_preview(preview_dir: Path) -> PreviewSnapshot:
    """Read Preview artifacts once and return current-first integrity facts."""
    if not preview_dir.is_dir():
        return PreviewSnapshot(
            preview_dir=preview_dir,
            occurred=False,
            occurrence_sources=(),
            current_round=None,
            current_confirms=(),
            canonical_current_confirm=None,
            facts=(),
        )

    facts: list[IntegrityFact] = []
    try:
        entries = sorted(
            preview_dir.iterdir(), key=lambda path: (path.name.casefold(), path.name)
        )
    except OSError as exc:
        log_path = preview_dir / "log.md"
        log_present = log_path.is_file()
        return PreviewSnapshot(
            preview_dir=preview_dir,
            occurred=log_present,
            occurrence_sources=("log.md",) if log_present else (),
            current_round=None,
            current_confirms=(),
            canonical_current_confirm=None,
            facts=(IntegrityFact("preview_unreadable", str(exc), preview_dir),),
        )

    rounds = [
        round_n
        for path in entries
        if path.is_file()
        for round_n in [_round_from_name(path.name)]
        if round_n is not None
    ]
    scene_set_round_set = {
        int(path.name[len("scene-set-round-"):-len(".json")])
        for path in entries
        if path.is_file()
        and path.name.startswith("scene-set-round-")
        and path.name.endswith(".json")
        and path.name[len("scene-set-round-"):-len(".json")].isdigit()
    }
    # A scene-set round is identified by its own artifacts, not only by the
    # snapshot filename: a deleted snapshot must not demote a v2 decision or
    # a collection confirm to the legacy v1 path (P-08).
    for path in entries:
        if not path.is_file():
            continue
        if _DECISION_NAME.match(path.name):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and data.get("schema_version") == 2:
                round_n = _round_from_name(path.name)
                if round_n is not None:
                    scene_set_round_set.add(round_n)
        elif _CONFIRM_NAME.match(path.name):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            # Any explicit scene-set schema version makes this a scene-set
            # round. An unknown version is invalid through the normal reader
            # path; it must never fall back to the legacy v1 confirm (F18).
            if (
                isinstance(data, dict)
                and "scene_set_schema_version" in data
            ):
                round_n = _confirm_round(path, data)
                if round_n is not None:
                    scene_set_round_set.add(round_n)
    scene_set_rounds = sorted(scene_set_round_set)
    log_path = preview_dir / "log.md"
    if log_path.is_file():
        try:
            rounds.extend(
                int(match.group(1))
                for match in _LOG_ROUND.finditer(log_path.read_text(encoding="utf-8"))
            )
        except (OSError, UnicodeError):
            pass
    current_round = max(rounds) if rounds else None
    occurrence_sources: list[str] = []
    if log_path.is_file():
        occurrence_sources.append("log.md")
    for path in entries:
        if not path.is_file():
            continue
        if _round_from_name(path.name) is not None and path.suffix.lower() == ".html":
            occurrence_sources.append(path.name)
        elif _valid_decision_entry(path) or _valid_scene_decision_entry(path):
            occurrence_sources.append(path.name)
    for path in entries:
        if path.is_file() and path.name in {
            f"scene-set-round-{round_n}.json" for round_n in scene_set_rounds
        }:
            occurrence_sources.append(path.name)
    occurred = bool(occurrence_sources)
    scene_set_current = (
        _scene_set_current(preview_dir, current_round)
        if current_round is not None and current_round in scene_set_rounds
        else None
    )

    parsed: list[tuple[Path, object, int | None]] = []
    for path in entries:
        if not path.is_file() or not _CONFIRM_NAME.match(path.name):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            facts.append(
                IntegrityFact(
                    "invalid_confirm_record",
                    f"invalid confirm record {path.name}: {exc}",
                    path,
                )
            )
            continue
        if not isinstance(data, dict):
            facts.append(
                IntegrityFact(
                    "confirm_not_object",
                    f"confirm record {path.name} is not an object",
                    path,
                    expected="JSON object",
                    actual=type(data).__name__,
                )
            )
            parsed.append((path, data, _round_from_name(path.name)))
            continue
        parsed.append((path, data, _confirm_round(path, data)))

    canonical_current_confirm: ConfirmRecord | None = None
    current_records: list[ConfirmRecord] = []
    for path, data, record_round in parsed:
        valid = _is_confirmed_valid(data)
        is_canonical = (
            current_round is not None
            and path == preview_dir / confirm_name(current_round)
        )
        if current_round is not None and record_round != current_round:
            if is_canonical:
                # The canonical filename exists but its JSON round disagrees,
                # so no prototype check runs for it: status stays unchecked.
                canonical_current_confirm = ConfirmRecord(
                    path=path,
                    data=data,
                    round=record_round,
                    valid=valid,
                    prototype_status="unchecked",
                )
            continue
        prototype_status = "unchecked"
        expected_digest = ""
        actual_digest = ""
        if valid:
            stored = data.get("prototype_html_hash")
            if not isinstance(stored, str) or not stored:
                prototype_status = "missing_hash"
                facts.append(
                    IntegrityFact(
                        "missing_hash",
                        "confirmed record missing prototype_html_hash",
                        path,
                    )
                )
            elif current_round is None:
                prototype_status = "missing_prototype"
                facts.append(
                    IntegrityFact(
                        "missing_prototype",
                        "confirmed record prototype html is missing",
                        path,
                    )
                )
            else:
                prototype = preview_dir / prototype_name(current_round)
                try:
                    preview_root = preview_dir.resolve()
                    resolved = prototype.resolve()
                    resolved.relative_to(preview_root)
                    if not resolved.is_file():
                        raise FileNotFoundError(str(resolved))
                    actual_digest = prototype_html_digest(resolved.read_bytes())
                except (OSError, ValueError):
                    prototype_status = "missing_prototype"
                    facts.append(
                        IntegrityFact(
                            "missing_prototype",
                            "confirmed record prototype html is missing",
                            path,
                        )
                    )
                else:
                    expected_digest = stored
                    prototype_status = "match" if actual_digest == stored else "mismatch"
                    if prototype_status == "mismatch":
                        facts.append(
                            IntegrityFact(
                                "hash_mismatch",
                                "confirmed record prototype digest mismatch",
                                path,
                                expected=stored,
                                actual=actual_digest,
                            )
                        )
        record = ConfirmRecord(
            path=path,
            data=data,
            round=record_round,
            valid=valid,
            prototype_status=prototype_status,
            expected_digest=expected_digest,
            actual_digest=actual_digest,
        )
        current_records.append(record)
        if is_canonical:
            # The canonical confirm carries the owner-computed prototype
            # status (match/mismatch/missing_*): ``valid`` stays flags-only,
            # but projections must never upgrade a hash mismatch to a
            # confirmed state (ADR-0013; run-snapshot parity section 2).
            canonical_current_confirm = record

    if (
        scene_set_current is not None
        and current_round is not None
        and scene_set_current["recordedValidity"] != "valid"
    ):
        # A damaged/incomplete scene-set record must never fall back to an
        # older legacy confirm or to a raw confirm file whose canonical log
        # block cannot be verified.
        current_records = [
            record for record in current_records
            if record.path.name != confirm_name(current_round)
        ]
        canonical_current_confirm = None
        facts.append(
            IntegrityFact(
                "scene_set_invalid",
                "scene-set round record is incomplete or corrupt",
                preview_dir / f"scene-set-round-{current_round}.json",
            )
        )

    return PreviewSnapshot(
        preview_dir=preview_dir,
        occurred=occurred,
        occurrence_sources=tuple(occurrence_sources),
        current_round=current_round,
        current_confirms=tuple(current_records),
        canonical_current_confirm=canonical_current_confirm,
        facts=tuple(facts),
        rounds=tuple(sorted(set(rounds))),
        scene_set_rounds=tuple(scene_set_rounds),
        scene_set_current=scene_set_current,
    )
