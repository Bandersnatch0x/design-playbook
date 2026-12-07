"""Source-bound Run Snapshot v1 builder.

One build of one selected canonical run root produces exactly one atomic,
contract-valid Run Snapshot v1 document:

- the fixed Source registry (slice A) is selected for the session first;
- every allowlisted parser input is captured once through the owner seams
  (RunFacts, Specification, Point-back, run status, run metadata, G6
  evidence) and hashed at capture time -- this module never re-implements
  an owner parser;
- after projection, and after the optional mid-build hook, the same
  registry entries are read and hashed again: a source that changed during
  the build makes its dependent assertions ``stale`` with unequal
  observed/verified hashes and degrades the whole build -- a previously
  served snapshot is never substituted for the failed build;
- missing, unreadable, malformed, partially-written, and conflicting
  sources surface as typed non-known results inside the one document.

The builder writes nothing, opens no socket, and every failure is one
stable, path-free :class:`SnapshotBuildError`.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from design_playbook.mcp.run_console.contract import (
    SNAPSHOT_VERSION,
    validate_snapshot,
)
from design_playbook.mcp.run_console.repair_packet import packet_from_document
from design_playbook.mcp.run_console.source_registry import (
    RegisteredSource,
    SourceRegistry,
    SourceRegistryError,
    select_source_registry,
)
from design_playbook.scripts.contract_v1 import (
    BIND_CONFLICTING_RESOLUTION,
    BIND_PARTIAL_WRITE,
    bind_resolution_lists,
    parse_bind_snapshot,
)
from design_playbook.scripts.escalation_signals import effective_tier
from design_playbook.scripts.g1_spec import (
    SpecificationProjectionError,
    project_specification,
)
from design_playbook.scripts.g6_evidence import (
    EvidenceReference,
    validate_references,
)
from design_playbook.scripts.pointback_projection import (
    NonKnownFinding,
    PointBackProjectionError,
    VerdictDisposition,
    project_pointback,
)
from design_playbook.scripts.run_facts import (
    STATE_MISSING,
    RunFacts,
    capture_run_facts,
)
from design_playbook.scripts.run_metadata import (
    PackageMetadataProjection,
    project_limitations,
    project_package_metadata,
)
from design_playbook.scripts.run_profile import validate_run_profile
from design_playbook.scripts.status_projection import (
    StageState,
    inspect_run,
    inspect_vnext,
    project_next_action,
)

SELECTED_RUN_INVALID = "selected-run-invalid"
BUILD_INPUT_INVALID = "build-input-invalid"
BUILD_FAILED = "build-failed"

_ERROR_MESSAGES = {
    SELECTED_RUN_INVALID: "The selected run selection is invalid.",
    BUILD_INPUT_INVALID: "The snapshot build input is invalid.",
    BUILD_FAILED: "The snapshot build could not be completed.",
}

# Fixed reason messages; none of them carries a path or caller input.
_REASON_MESSAGES = {
    "not-produced": "The owning stage has not produced this value yet.",
    "source-missing": "The source bound to this assertion is missing.",
    "source-unreadable": "The source bound to this assertion could not be read.",
    "source-malformed": "The source bound to this assertion is malformed.",
    "no-canonical-value": "The owner reports no canonical value for this assertion.",
    "dependency-unavailable": "A dependency of this assertion is unavailable.",
    "owner-unmapped": "No existing authority owner is mapped for this assertion.",
    "partial-write": "The source was observed during a partial write.",
    "invariant-violation": "Current source records violate an invariant.",
    "source-changed-during-build": "The source changed during the build.",
    "preview-source-changed": "A recorded preview source no longer matches the current source.",
}

_TIMESTAMP_PATTERN = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$"
)
_DOMAIN_ID_PATTERN = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)+$")
_SOURCE_REF_PATTERN = re.compile(
    r"^source\.[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)*$"
)

# The retained-fields source-set digest of the v1 contract: the producer
# emits exactly this form for sources.sourceSetHash,
# identity.snapshot.sourceSetHash, and each assertion's set hashes.
_RETAINED_FIELDS = (
    "sourceRef",
    "authorityKey",
    "readState",
    "observedHash",
    "verifiedHash",
    "freshness",
)

# Binding availability is the shared G6 validation result itself: any G6
# finding for this row means the artifact is not a publishable binding, and a
# declared binding that cannot be established degrades the manifest source.
# Keeping a hand-maintained subset of failure codes here is exactly the drift
# that let a stale declared digest stay published.

# Fixed source refs of the fifteen-key registry (parity section 2).
_REF_SELECTED_RUN = "source.selected-run"
_REF_PACKAGE = "source.package-metadata"
_REF_PROFILE = "source.run-profile"
_REF_SPEC = "source.specification"
_REF_CONTRACT = "source.contract-bind"
_REF_RUN_FACTS = "source.run-facts"
_REF_PREVIEW = "source.preview"
_REF_REPAIR = "source.repair-report"
_REF_EVALUATOR = "source.evaluator-report"
_REF_LEDGER = "source.evidence-ledger"
_REF_MANIFEST = "source.evidence-manifest"
_REF_STATUS = "source.run-status"
_REF_LIMITATIONS = "source.owner-limitations.run-metadata"


class SnapshotBuildError(ValueError):
    """A stable, path-free snapshot build failure."""

    def __init__(self, code: str) -> None:
        super().__init__(_ERROR_MESSAGES.get(code, code))
        self.code = code


@dataclass(frozen=True)
class BuiltSnapshot:
    """One built document together with the registry that issued it."""

    document: dict[str, Any]
    registry: SourceRegistry


@dataclass(frozen=True)
class _Capture:
    """One full capture of every parser input the build consumes.

    The manifest and package texts ride their owner captures (T-042,
    spec D8): ``facts.manifest_raw_text`` from the RunFacts read and
    ``product.read_state``/``product.raw_text`` from the run-metadata
    projection — the builder never re-reads those files through a second
    parser.
    """

    facts: RunFacts
    contract_text: str | None
    contract_state: str
    product: PackageMetadataProjection


@dataclass(frozen=True)
class _Projection:
    """Values produced by projection and consumed at assembly (T-042):

    the phase-bridge fields the builder used to carry as mutable
    ``self._manifest_degraded`` / ``self._limitations`` state now flow
    explicitly from ``_project`` to ``_assemble``.
    """

    manifest_degraded: bool = False
    limitations: tuple[Any, ...] = ()
    limitations_digest: str = ""


class _ProjectionAcc:
    """Mutable accumulator scoped to one ``_project`` pass (T-042): the
    phase-bridge fields it collects flow to assembly as a ``_Projection``
    value instead of ``self``-carried state."""

    def __init__(self) -> None:
        self.manifest_degraded = False
        self.limitations: tuple[Any, ...] = ()
        self.limitations_digest = ""


@dataclass(frozen=True)
class _Observation:
    """One source as observed by one capture pass."""

    authority_key: str
    kind: str
    read_state: str
    hash: str | None


@dataclass(frozen=True)
class _ReasonSkeleton:
    """A reason before the final source records exist."""

    code: str
    message: str
    refs: tuple[str, ...]
    conflicts: tuple[dict[str, str], ...] = ()


@dataclass
class _DraftAssertion:
    """One assertion before end-of-build verification."""

    assertion_id: str
    refs: tuple[str, ...]
    availability: str
    result: Any
    reason: _ReasonSkeleton | None


def _digest_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _digest_json(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return _digest_text(encoded)


def _records_digest(records: list[dict[str, Any]]) -> str:
    retained = [
        {key: record[key] for key in _RETAINED_FIELDS} for record in records
    ]
    return _digest_text(
        json.dumps(retained, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    )


def _verified_view(record: dict[str, Any]) -> dict[str, Any]:
    """The record as the source set would look after re-verification."""
    if record["freshness"] == "changed":
        updated = dict(record)
        updated["observedHash"] = record["verifiedHash"]
        updated["freshness"] = "current"
        return updated
    return record


def _slug(value: str) -> str:
    return value.strip().lower().replace(".", "-")


def _canonical(value: Any) -> Any:
    """JSON-stable shape of an owner-read value (T-043): sets/tuples become
    ordered lists so digests are deterministic across processes, and
    non-JSON objects fall back to their (dataclass-stable) repr."""
    if isinstance(value, (set, frozenset)):
        return sorted(str(item) for item in value)
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _canonical(item)
            for key, item in sorted(value.items(), key=lambda kv: str(kv[0]))
        }
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)
    return value


class _ObservedFacts:
    """Read-logging wrapper around ``RunFacts`` (T-043, spec D9).

    Every attribute access is recorded with a canonical digest of the
    returned value; callables are wrapped so the *call result* is logged
    instead of the method object. Observation digests derive from this
    log, so an owner reading a new input extends its digest without a
    hand-maintained list.
    """

    def __init__(self, facts: RunFacts) -> None:
        object.__setattr__(self, "_facts", facts)
        object.__setattr__(self, "reads", [])

    def __getattribute__(self, name: str) -> Any:
        if name in ("_facts", "reads"):
            return object.__getattribute__(self, name)
        value = getattr(object.__getattribute__(self, "_facts"), name)
        reads = object.__getattribute__(self, "reads")
        if callable(value):
            def _logged(*args: Any, **kwargs: Any) -> Any:
                result = value(*args, **kwargs)
                reads.append((
                    f"{name}()",
                    _digest_json(_canonical(args)),
                    _digest_json(_canonical(result)),
                ))
                return result
            return _logged
        reads.append((name, _digest_json(_canonical(value))))
        return value


class _Builder:
    """One snapshot build over one selected run root."""

    def __init__(
        self, registry: SourceRegistry, package_root: Path, now: str
    ) -> None:
        self._registry = registry
        self._run_root = registry.selected_root
        self._package_root = package_root
        self._now = now
        self._sources: dict[str, RegisteredSource] = {
            source.source_ref: source
            for source in registry.sources
            if source.source_ref is not None
        }
        self._records: dict[str, dict[str, Any]] = {}
        self._drafts: list[_DraftAssertion] = []
        self._artifact_sources: dict[str, RegisteredSource] = {}
        self._artifact_hashes_observed: dict[str, str | None] = {}
        self._artifact_hashes_verified: dict[str, str | None] = {}


    def build(self, mid_build_hook: Callable[[], None] | None) -> dict[str, Any]:
        capture = self._capture()
        projection = self._project(capture)
        if mid_build_hook is not None:
            mid_build_hook()
        verify = self._capture()
        self._artifact_hashes_verified = self._frozen_hashes(verify.facts)
        document = self._assemble(capture, verify, projection)
        # The packet is a derived section of the contract, filled here from
        # the sections just assembled; the final check validates all of it.
        document["repairPacket"] = packet_from_document(document)
        validate_snapshot(document)
        return document


    def _capture(self) -> _Capture:
        facts = capture_run_facts(run_root=self._run_root)
        contract_text, contract_state = self._read_optional_text(
            self._run_root / "contract-bind.json"
        )
        product = project_package_metadata(self._package_root)
        return _Capture(
            facts=facts,
            contract_text=contract_text,
            contract_state=contract_state,
            product=product,
        )

    def _read_optional_text(self, path: Path) -> tuple[str | None, str]:
        if not path.is_file():
            return None, "missing"
        try:
            return path.read_text(encoding="utf-8"), "complete"
        except (OSError, UnicodeDecodeError):
            return None, "unreadable"

    def _frozen_hashes(self, facts: RunFacts) -> dict[str, str | None]:
        """Digests of the artifacts one capture froze, keyed by G6 reference.

        The projection reads no artifact after its capture: the binding view
        and the freshness view both come from the two captures' immutable
        facts. A file rewritten between the captures is therefore reported as
        changed (or unverified when it disappeared), never published as bytes
        that never passed the shared G6 owner.
        """
        by_reference = {
            fact.reference: (f"sha256:{fact.sha256}" if fact.ok else None)
            for fact in (facts.evidence_artifacts or ())
        }
        return {
            reference: by_reference.get(reference)
            for reference in self._artifact_sources
        }


    def _manifest_state(self, facts: RunFacts, projection: _Projection) -> str:
        if projection.manifest_degraded:
            # The Manifest was read, but a declared binding cannot be
            # established (missing or escaping artifact, rejected artifact
            # name, unreadable artifact bytes): the manifest record maps to a
            # malformed read so the degradation is explicit in the source set.
            return "malformed"
        for error in facts.read_errors:
            if error.artifact == "manifest":
                return "unreadable" if error.code == "unreadable" else "malformed"
        return facts.artifact_state("manifest")


    def _project(self, capture: _Capture) -> _Projection:
        facts = capture.facts
        acc = _ProjectionAcc()
        self._project_identity(capture)
        spec_criteria = self._project_intent(facts)
        self._project_contract(capture)
        states = self._project_progress(facts)
        self._project_preview(facts)
        pointback_state = self._project_repair(facts)
        self._project_evaluation(facts, pointback_state, spec_criteria, acc)
        self._project_next_action(facts, states)
        # The owner emits no alternatives; the empty list is owner-known.
        return _Projection(
            manifest_degraded=acc.manifest_degraded,
            limitations=acc.limitations,
            limitations_digest=acc.limitations_digest,
        )

    def _project_identity(self, capture: _Capture) -> None:
        facts = capture.facts
        self._draft(
            "identity.run",
            (_REF_SELECTED_RUN,),
            "known",
            {"runId": self._registry.run_id, "label": None},
        )

        # identity.product: package metadata owner (read during capture —
        # the owner's captured text also feeds the observation hash).
        product = capture.product
        if product.availability == "known" and product.value is not None:
            self._draft(
                "identity.product",
                (_REF_PACKAGE,),
                "known",
                {"name": product.value.name, "version": product.value.version},
            )
        else:
            self._draft_unknown(
                "identity.product",
                (_REF_PACKAGE,),
                product.reason or "source-missing",
            )

        plan_state = facts.artifact_state("plan")
        if plan_state == "missing":
            self._draft_unknown("identity.profile", (_REF_PROFILE,), "source-missing")
        elif plan_state == "unreadable":
            self._draft_unknown(
                "identity.profile", (_REF_PROFILE,), "source-unreadable"
            )
        else:
            profile = facts.run_profile
            if profile is None:
                self._draft_unknown(
                    "identity.profile", (_REF_PROFILE,), "not-produced"
                )
            elif validate_run_profile(profile):
                self._draft_unknown(
                    "identity.profile", (_REF_PROFILE,), "source-malformed"
                )
            else:
                self._draft(
                    "identity.profile",
                    (_REF_PROFILE,),
                    "known",
                    {
                        "declaredTier": profile.tier or None,
                        "effectiveTier": effective_tier(
                            profile.tier, profile.upgrades
                        ),
                        "confirmedBy": "human" if profile.confirmed_by else None,
                    },
                )

    def _project_intent(self, facts: RunFacts) -> tuple[Any, ...]:
        spec_state = facts.artifact_state("spec")
        spec_summary: str | None = None
        spec_criteria: tuple[Any, ...] = ()
        spec_code: str | None = None
        if spec_state == "missing":
            spec_code = "source-missing"
        elif spec_state == "unreadable":
            spec_code = "source-unreadable"
        else:
            try:
                projection = project_specification(facts.spec_text)
            except SpecificationProjectionError:
                spec_code = "source-malformed"
            else:
                spec_summary = projection.summary
                spec_criteria = projection.criteria
        if spec_code is None:
            self._draft("intent.summary", (_REF_SPEC,), "known", spec_summary)
        else:
            self._draft_unknown("intent.summary", (_REF_SPEC,), spec_code)
        for criterion in spec_criteria:
            self._draft(
                f"intent.criteria.{_slug(criterion.criterion_id)}",
                (_REF_SPEC,),
                "known",
                {
                    "criterionId": criterion.criterion_id,
                    "title": criterion.title,
                    "given": criterion.given,
                    "when": criterion.when,
                    "then": criterion.then,
                },
            )
        return spec_criteria

    def _project_progress(self, facts: RunFacts) -> list[StageState]:
        states = inspect_run(
            self._run_root, preview_snapshot=facts.preview, run_facts=facts
        )
        skipped = (
            dict(facts.run_profile.skipped) if facts.run_profile is not None else {}
        )
        observed_stages = []
        for state in states:
            if state.present:
                presence, skip_reason = "present", None
            elif state.key in skipped:
                presence, skip_reason = "skipped", skipped[state.key]
            else:
                presence, skip_reason = "absent", None
            observed_stages.append(
                {
                    "stageId": state.key,
                    "label": state.skill,
                    "presence": presence,
                    "skipReason": skip_reason,
                }
            )
        latest = next(
            (state.key for state in reversed(states) if state.present), None
        )
        self._draft(
            "execution.progress",
            (_REF_RUN_FACTS, _REF_PROFILE),
            "known",
            {"observedStages": observed_stages, "latestObservedStage": latest},
        )
        return states

    def _project_preview(self, facts: RunFacts) -> None:
        snapshot = facts.preview
        if snapshot is None or not snapshot.occurred:
            preview_result: dict[str, Any] = {
                "state": "absent", "round": None, "sceneSet": None,
            }
            self._draft("execution.preview", (_REF_PREVIEW,), "known", preview_result)
            return
        scene = snapshot.scene_set_current
        if scene is not None:
            source_summary = ", ".join(
                f"{item['sourceId']}={item['sourceHash'][:12]}"
                for item in (scene.get("sourceVersions") or [])
                if isinstance(item, dict)
                and isinstance(item.get("sourceId"), str)
                and isinstance(item.get("sourceHash"), str)
            ) or "none"
            if scene["recordedValidity"] != "valid":
                context = []
                if scene.get("setId"):
                    context.append(f"set {scene['setId']}")
                if scene.get("revision") is not None:
                    context.append(f"revision {scene['revision']}")
                if snapshot.current_round is not None:
                    context.append(f"round {snapshot.current_round}")
                prefix = (
                    "Recorded scene set " + ", ".join(context) + ": "
                    if context else ""
                )
                self._draft_inconsistent(
                    "execution.preview",
                    (_REF_PREVIEW,),
                    prefix
                    + "the scene-set record is incomplete or corrupt"
                    + f"; recorded sources: {source_summary}.",
                )
                return
            if scene["currentValidity"] == "stale":
                # A known drift keeps the verified record context as a
                # state=invalid result; only unknown/inconsistent force
                # result=null (P-09).
                self._draft_stale(
                    "execution.preview",
                    (_REF_PREVIEW,),
                    "preview-source-changed",
                    (
                        "Recorded scene set "
                        f"{scene['setId']} revision {scene['revision']} "
                        f"round {snapshot.current_round}: a recorded source "
                        "no longer matches the current source."
                    ),
                    result={
                        "state": "invalid",
                        "round": snapshot.current_round,
                        "sceneSet": scene,
                    },
                )
                return
            if scene["currentValidity"] == "unknown":
                self._draft_unknown(
                    "execution.preview", (_REF_PREVIEW,),
                    "dependency-unavailable",
                    message=(
                        "Recorded scene set "
                        f"{scene['setId']} revision {scene['revision']} "
                        f"round {snapshot.current_round}; selected direction: "
                        + (str(scene.get("selectedDirectionId")) or "none")
                        + "; selection pending: "
                        + ("true" if scene.get("selectionPending") else "false")
                        + "; required scenes: "
                        + ", ".join(scene["requiredSceneIds"])
                        + "; not selected: "
                        + ", ".join(scene["notSelectedSceneIds"])
                        + "; missing scenes: "
                        + (", ".join(scene.get("missingSceneIds") or []) or "none")
                        + "; recorded confirmed: "
                        + ("true" if scene.get("recordedConfirmed") else "false")
                        + f"; recorded sources: {source_summary}"
                        + ". A recorded source is not observable now, so the "
                        "record is context only."
                    ),
                )
                return
            preview_result = {
                "state": "confirmed" if scene["recordedConfirmed"] else "open",
                "round": snapshot.current_round,
                "sceneSet": scene,
            }
            self._draft("execution.preview", (_REF_PREVIEW,), "known", preview_result)
            return
        confirm = snapshot.canonical_current_confirm
        if (
            confirm is not None
            and isinstance(confirm.data, dict)
            and confirm.data.get("aborted") is True
        ):
            preview_state = "aborted"
        elif (
            confirm is not None
            and confirm.valid
            # Parity spec section 2 (execution.preview): a prototype
            # hash mismatch reported by the integrity owner can never
            # be upgraded to a confirmed state.
            and confirm.prototype_status != "mismatch"
        ):
            preview_state = "confirmed"
        elif confirm is not None:
            preview_state = "invalid"
        else:
            preview_state = "open"
        preview_result = {
            "state": preview_state,
            "round": snapshot.current_round,
            # A legacy round has no scene-set projection; the key is present
            # and null so the shape never depends on the round kind (P-09).
            "sceneSet": None,
        }
        self._draft("execution.preview", (_REF_PREVIEW,), "known", preview_result)

    def _project_repair(self, facts: RunFacts) -> str:
        pointback_state = facts.artifact_state("point_back")
        if pointback_state == "missing":
            self._draft_unknown("execution.repair", (_REF_REPAIR,), "source-missing")
        elif pointback_state == "unreadable":
            self._draft_unknown(
                "execution.repair", (_REF_REPAIR,), "source-unreadable"
            )
        else:
            narration = inspect_vnext(self._run_root, run_facts=facts).repair
            if narration is None:
                repair_result = {
                    "rounds": 0,
                    "closeReason": None,
                    "waitingForHuman": False,
                    "routes": [],
                }
            else:
                repair_result = {
                    "rounds": narration.rounds,
                    "closeReason": narration.close_reason,
                    "waitingForHuman": narration.wait_user,
                    "routes": [route for route, _count in narration.routes],
                }
            self._draft(
                "execution.repair",
                (_REF_REPAIR, _REF_PROFILE),
                "known",
                repair_result,
            )
        return pointback_state

    def _project_next_action(self, facts: RunFacts, states: list[StageState]) -> None:
        action = project_next_action(
            states,
            self._run_root,
            preview_snapshot=facts.preview,
            run_facts=facts,
        ).primary
        action_result = {
            "actionId": action.action_id,
            "kind": action.kind.value,
            "label": action.label,
            "owner": {
                "actor": action.owner.actor.value,
                "role": action.owner.role,
            },
            "copyableAgentCommand": action.copyable_agent_command,
        }
        if action.action_id == "action.repair-after-recirculate":
            action_result["invalidatedEvidence"] = (
                list(action.invalidated_evidence)
                if action.invalidated_evidence is not None
                else None
            )
            action_result["resumeStage"] = action.resume_stage
            action_result["recaptureRequirement"] = action.recapture_requirement
        self._draft(
            "next-actions.primary",
            (_REF_STATUS,),
            "known",
            action_result,
        )

    def _project_contract(self, capture: _Capture) -> None:
        if capture.contract_state == "missing":
            self._draft_unknown("intent.contract", (_REF_CONTRACT,), "source-missing")
            return
        if capture.contract_state == "unreadable":
            self._draft_unknown(
                "intent.contract", (_REF_CONTRACT,), "source-unreadable"
            )
            return
        # The bind-snapshot read authority classifies the captured text
        # (ADR-0039); the Console maps its states onto snapshot availability
        # and never re-implements the parse or the resolution invariant.
        read = parse_bind_snapshot(capture.contract_text or "")
        if read.state == BIND_PARTIAL_WRITE:
            self._draft_unknown("intent.contract", (_REF_CONTRACT,), "partial-write")
            return
        if read.state == BIND_CONFLICTING_RESOLUTION:
            self._drafts.append(
                _DraftAssertion(
                    "intent.contract",
                    (_REF_CONTRACT,),
                    "inconsistent",
                    None,
                    _ReasonSkeleton(
                        "invariant-violation",
                        _REASON_MESSAGES["invariant-violation"],
                        (_REF_CONTRACT,),
                        (
                            {
                                "sourceRef": _REF_CONTRACT,
                                "summary": (
                                    "The contract bind record assigns one field "
                                    "to conflicting resolutions."
                                ),
                            },
                        ),
                    ),
                )
            )
            return
        if not read.complete or read.data is None:
            self._draft_unknown(
                "intent.contract", (_REF_CONTRACT,), "source-malformed"
            )
            return
        payload = read.data
        field_lists = bind_resolution_lists(payload)
        blockers = payload.get("blockers", [])
        if not isinstance(blockers, list):
            self._draft_unknown(
                "intent.contract", (_REF_CONTRACT,), "source-malformed"
            )
            return
        self._draft(
            "intent.contract",
            (_REF_CONTRACT,),
            "known",
            {
                "openFields": sorted(set(field_lists["open_fields"])),
                "assumedFields": sorted(set(field_lists["assumed_fields"])),
                "staleFields": sorted(set(field_lists["stale_fields"])),
                "blocking": bool(blockers),
            },
        )

    def _project_evaluation(
        self,
        facts: RunFacts,
        pointback_state: str,
        spec_criteria: tuple[Any, ...],
        acc: _ProjectionAcc,
    ) -> None:
        criteria_ids = tuple(c.criterion_id for c in spec_criteria)
        verdict_result: str | None = None
        verdict_code: str | None = None
        coverage_result: dict[str, Any] | None = None
        coverage_code: str | None = None
        evaluated: list[tuple[Any, list[dict[str, Any]]]] = []
        findings: list[Any] = []
        if pointback_state == "missing":
            verdict_code = coverage_code = "source-missing"
        elif pointback_state == "unreadable":
            verdict_code = coverage_code = "source-unreadable"
        elif not criteria_ids:
            # The point-back source is readable, but the declared criterion
            # set it must be projected against is unavailable.
            verdict_code = coverage_code = "dependency-unavailable"
        else:
            try:
                pointback = project_pointback(facts.pointback_text, criteria_ids)
            except PointBackProjectionError:
                verdict_code = coverage_code = "source-malformed"
            else:
                if pointback.verdict in (
                    VerdictDisposition.PASS,
                    VerdictDisposition.RECIRCULATE,
                ):
                    verdict_result = pointback.verdict.value
                else:
                    verdict_code = "no-canonical-value"
                coverage_result = {
                    "declared": pointback.coverage.declared,
                    "reviewed": pointback.coverage.reviewed,
                    "unreviewed": pointback.coverage.unreviewed,
                    "complete": pointback.coverage.complete,
                }
                for evaluation in pointback.criteria:
                    bindings = self._evidence_bindings(facts, criteria_ids, evaluation, acc)
                    evaluated.append((evaluation, bindings))
                findings = list(pointback.findings)

        if verdict_code is None:
            self._draft(
                "evaluation.verdict", (_REF_EVALUATOR,), "known", verdict_result
            )
        else:
            self._draft_unknown(
                "evaluation.verdict", (_REF_EVALUATOR,), verdict_code
            )
        if coverage_code is None:
            self._draft(
                "evaluation.coverage", (_REF_LEDGER,), "known", coverage_result
            )
        else:
            self._draft_unknown("evaluation.coverage", (_REF_LEDGER,), coverage_code)

        for evaluation, bindings in evaluated:
            self._draft(
                f"evaluation.criteria.{_slug(evaluation.criterion_id)}",
                (_REF_LEDGER, _REF_MANIFEST),
                "known",
                {
                    "criterionId": evaluation.criterion_id,
                    "outcome": evaluation.outcome,
                    "requiredProof": evaluation.required_proof,
                    "observedSummary": evaluation.observed_summary,
                    "evidenceBindings": bindings,
                },
            )

        unmapped_ids: list[str] = []
        for finding in findings:
            assertion_id = f"evaluation.findings.{finding.finding_id}"
            if isinstance(finding, NonKnownFinding):
                unmapped_ids.append(assertion_id)
                self._draft_unknown(
                    assertion_id, (_REF_EVALUATOR,), "owner-unmapped"
                )
                continue
            self._draft(
                assertion_id,
                (_REF_EVALUATOR,),
                "known",
                {
                    "findingId": finding.finding_id,
                    "criterionIds": list(finding.criterion_ids),
                    "issue": finding.issue,
                    "severity": finding.severity,
                    "disposition": finding.disposition,
                    "owner": {
                        "kind": finding.owner.kind,
                        "domainId": self._safe_domain_id(finding.owner.domain_id),
                        "sourceRef": self._safe_source_ref(finding.owner.source_ref),
                    },
                    "repair": finding.repair,
                },
            )

        # limitations: run-metadata owner (never caller-authored prose).
        acc.limitations = project_limitations(
            owner_unmapped_assertion_ids=tuple(sorted(unmapped_ids))
        )
        acc.limitations_digest = _digest_json(
            [
                {
                    "code": item.code,
                    "summary": item.summary,
                    "affectsAssertionIds": list(item.affects_assertion_ids),
                }
                for item in acc.limitations
            ]
        )
        for limitation in acc.limitations:
            self._draft(
                f"limitations.items.{_slug(limitation.code)}",
                (_REF_LIMITATIONS,),
                "known",
                {
                    "code": limitation.code,
                    "summary": limitation.summary,
                    "affectsAssertionIds": list(limitation.affects_assertion_ids),
                },
            )

    def _evidence_bindings(
        self,
        facts: RunFacts,
        criteria_ids: tuple[str, ...],
        evaluation: Any,
        acc: _ProjectionAcc,
    ) -> list[dict[str, Any]]:
        """Project the Manifest evidence binding for one ledger row.

        The G6 owner seam decides whether the row's artifact is bound: any G6
        finding for this row means no publishable binding, and the manifest
        source degrades. A bound row publishes the digest the shared owner
        validated over this capture's frozen facts; no artifact is read here,
        so a later filesystem view can never replace it.
        """
        token = evaluation.artifact_token
        if not isinstance(token, str) or not token.casefold().startswith("evidence/"):
            return []
        binding = validate_references(
            [EvidenceReference(evaluation.criterion_id, token)],
            self._manifest_entries(facts),
            {f"L6.{n}" for n in range(1, len(criteria_ids) + 1)},
            # The projection consumes the snapshot's frozen facts; a snapshot
            # without them fails closed instead of re-reading the artifact.
            facts.evidence_artifacts,
        )[0]
        if binding.diagnostics:
            # A present manifest whose declared binding cannot be established
            # is a degraded source; an absent manifest keeps its own "missing"
            # read state instead of being renamed malformed.
            if facts.artifact_state("manifest") != STATE_MISSING:
                acc.manifest_degraded = True
            return []
        leaf = token[len("evidence/"):]
        try:
            source = self._registry.derive_evidence_artifact_source(leaf)
        except SourceRegistryError:
            acc.manifest_degraded = True
            return []
        # Key the artifact by the shared G6 reference identity that validated
        # this capture. The registry's canonical target spelling may lowercase
        # a legal mixed-case name, so the registry spelling cannot key the
        # second capture's facts; this identity can.
        reference = binding.canonical
        # The published digest is the one the shared G6 owner validated over
        # the frozen capture facts - never a later filesystem view.
        artifact_hash = (
            None if binding.sha256 is None else f"sha256:{binding.sha256}")
        if artifact_hash is None:
            acc.manifest_degraded = True
            return []
        self._artifact_sources[reference] = source
        self._sources[source.source_ref] = source
        self._artifact_hashes_observed[reference] = artifact_hash
        slug = source.source_ref[len("source.evidence-artifact."):]
        return [
            {
                "artifactId": f"evidence-artifact.{slug}",
                "sourceRef": source.source_ref,
                "contentHash": artifact_hash,
            }
        ]

    def _manifest_entries(self, facts: RunFacts) -> list[dict[str, Any]]:
        try:
            return list(facts.manifest_entries)
        except (json.JSONDecodeError, TypeError):
            return []


    def _draft(
        self,
        assertion_id: str,
        refs: tuple[str, ...],
        availability: str,
        result: Any,
    ) -> None:
        self._drafts.append(
            _DraftAssertion(assertion_id, tuple(sorted(refs)), availability, result, None)
        )

    def _draft_unknown(
        self, assertion_id: str, refs: tuple[str, ...], code: str,
        *, message: str | None = None,
    ) -> None:
        self._drafts.append(
            _DraftAssertion(
                assertion_id,
                tuple(sorted(refs)),
                "unknown",
                None,
                _ReasonSkeleton(
                    code, message or _REASON_MESSAGES[code],
                    tuple(sorted(refs)), ()
                ),
            )
        )

    def _draft_stale(
        self, assertion_id: str, refs: tuple[str, ...], code: str, message: str,
        *, result: Any = None,
    ) -> None:
        self._drafts.append(
            _DraftAssertion(
                assertion_id,
                tuple(sorted(refs)),
                "stale",
                result,
                _ReasonSkeleton(code, message, tuple(sorted(refs)), ()),
            )
        )

    def _draft_inconsistent(
        self, assertion_id: str, refs: tuple[str, ...], message: str
    ) -> None:
        self._drafts.append(
            _DraftAssertion(
                assertion_id,
                tuple(sorted(refs)),
                "inconsistent",
                None,
                _ReasonSkeleton(
                    "invariant-violation",
                    message,
                    tuple(sorted(refs)),
                    (
                        {
                            "sourceRef": _REF_PREVIEW,
                            "summary": message,
                        },
                    ),
                ),
            )
        )

    @staticmethod
    def _safe_domain_id(value: Any) -> str | None:
        if isinstance(value, str) and _DOMAIN_ID_PATTERN.fullmatch(value):
            return value
        return None

    @staticmethod
    def _safe_source_ref(value: Any) -> str | None:
        if isinstance(value, str) and _SOURCE_REF_PATTERN.fullmatch(value):
            return value
        return None


    def _preview_digest(self, snapshot: Any) -> dict[str, Any]:
        if snapshot is None:
            return {
                "occurred": False,
                "occurrenceSources": [],
                "currentRound": None,
                "facts": [],
            }
        return {
            "occurred": snapshot.occurred,
            "occurrenceSources": sorted(snapshot.occurrence_sources),
            "currentRound": snapshot.current_round,
            "facts": [fact.code for fact in snapshot.facts],
            "sceneSet": snapshot.scene_set_current,
        }

    def _owner_read_digest(self, capture: _Capture, *, chain: str) -> str:
        """Digest what the projection owner actually read (T-043, spec D9).

        The owner is re-invoked over a read-logging wrapper of the captured
        facts; the log (accessed attribute + canonical digest of each value,
        plus the preview input passed by argument) is the observation
        digest. Extending an owner with a new input extends its digest with
        no hand-maintained input list to forget.
        """
        facts = capture.facts
        proxy = _ObservedFacts(facts)
        proxy.reads.append(
            ("preview_snapshot", _digest_json(self._preview_digest(facts.preview)))
        )
        states = inspect_run(
            self._run_root, preview_snapshot=facts.preview, run_facts=proxy
        )
        if chain == "next-action":
            project_next_action(
                states,
                self._run_root,
                preview_snapshot=facts.preview,
                run_facts=proxy,
            )
        return _digest_json(proxy.reads)

    def _observations(
        self,
        capture: _Capture,
        artifact_hashes: dict[str, str | None],
        projection: _Projection,
    ) -> dict[str, _Observation]:
        facts = capture.facts
        observations: dict[str, _Observation] = {}

        def add(
            source: RegisteredSource, read_state: str, hash_value: str | None
        ) -> None:
            observations[source.source_ref or ""] = _Observation(
                authority_key=source.authority_key,
                kind=source.kind,
                read_state=read_state,
                hash=hash_value,
            )

        add(
            self._registry.source("session.selected-run"),
            "complete",
            _digest_text(self._registry.run_id),
        )
        add(
            self._registry.source("package.metadata"),
            capture.product.read_state,
            _digest_text(capture.product.raw_text)
            if capture.product.raw_text is not None
            else None,
        )
        plan_state = facts.artifact_state("plan")
        add(
            self._registry.source("run.profile"),
            plan_state,
            _digest_text(facts.plan_text) if plan_state == "complete" else None,
        )
        spec_state = facts.artifact_state("spec")
        add(
            self._registry.source("intent.specification"),
            spec_state,
            _digest_text(facts.spec_text) if spec_state == "complete" else None,
        )
        add(
            self._registry.source("intent.contract"),
            capture.contract_state,
            _digest_text(capture.contract_text)
            if capture.contract_text is not None
            else None,
        )
        add(
            self._registry.source("execution.stage-registry"),
            "complete",
            self._owner_read_digest(capture, chain="stage-registry"),
        )
        add(
            self._registry.source("execution.preview"),
            "complete",
            _digest_json(self._preview_digest(facts.preview)),
        )
        pointback_state = facts.artifact_state("point_back")
        for key in ("execution.repair", "evaluation.evaluator", "evaluation.ledger"):
            add(
                self._registry.source(key),
                pointback_state,
                _digest_text(facts.pointback_text)
                if pointback_state == "complete"
                else None,
            )
        manifest_state = self._manifest_state(facts, projection)
        add(
            self._registry.source("evaluation.manifest"),
            manifest_state,
            _digest_text(facts.manifest_raw_text)
            if manifest_state == "complete"
            else None,
        )
        add(
            self._registry.source("run.next-action"),
            "complete",
            self._owner_read_digest(capture, chain="next-action"),
        )
        add(
            self._registry.source("run.limitations"),
            "complete",
            projection.limitations_digest,
        )
        for reference, source in self._artifact_sources.items():
            hash_value = artifact_hashes.get(reference)
            add(source, "complete" if hash_value is not None else "missing", hash_value)
        return observations

    def _finalize_records(
        self,
        observed: dict[str, _Observation],
        verified: dict[str, _Observation],
    ) -> None:
        for ref in sorted(observed):
            observation = observed[ref]
            verification = verified.get(ref)
            observed_hash = observation.hash
            if observed_hash is None:
                verified_hash, freshness, verified_at = None, "unverified", None
            elif verification is None or verification.hash is None:
                verified_hash, freshness, verified_at = None, "unverified", None
            elif verification.hash == observed_hash:
                verified_hash, freshness, verified_at = (
                    observed_hash,
                    "current",
                    self._now,
                )
            else:
                verified_hash, freshness, verified_at = (
                    verification.hash,
                    "changed",
                    self._now,
                )
            source = self._sources[ref]
            locator = None
            if source.viewable and observed_hash is not None:
                locator = self._registry.issue_locator(
                    source_ref=ref, expected_hash=observed_hash, now=self._now
                )
            self._records[ref] = {
                "sourceRef": ref,
                "authorityKey": observation.authority_key,
                "kind": observation.kind,
                "locator": locator,
                "readState": observation.read_state,
                "observedHash": observed_hash,
                "verifiedHash": verified_hash,
                "freshness": freshness,
                "observedAt": self._now,
                "verifiedAt": verified_at,
            }


    def _finalize_reason(self, skeleton: _ReasonSkeleton) -> dict[str, Any]:
        refs = sorted(set(skeleton.refs))
        observed = [
            self._records[ref]["observedHash"]
            for ref in refs
            if self._records[ref]["observedHash"] is not None
        ]
        verified = [
            self._records[ref]["verifiedHash"]
            for ref in refs
            if self._records[ref]["verifiedHash"] is not None
        ]
        conflicts = []
        for conflict in skeleton.conflicts:
            record = self._records[conflict["sourceRef"]]
            conflicts.append(
                {
                    "sourceRef": conflict["sourceRef"],
                    "hash": record["observedHash"],
                    "summary": conflict["summary"],
                }
            )
        return {
            "code": skeleton.code,
            "message": skeleton.message,
            "sourceRefs": refs,
            "observedHashes": observed,
            "verifiedHashes": verified,
            "conflicts": conflicts,
        }

    def _assertion_source(self, refs: tuple[str, ...]) -> dict[str, Any]:
        records = [self._records[ref] for ref in refs]
        return {
            "refs": list(refs),
            "observedSetHash": _records_digest(records),
            "verifiedSetHash": _records_digest(
                [_verified_view(record) for record in records]
            ),
        }

    def _finalize_assertions(self) -> list[dict[str, Any]]:
        finalized: list[dict[str, Any]] = []
        for draft in self._drafts:
            refs = draft.refs
            changed = [
                ref for ref in refs if self._records[ref]["freshness"] == "changed"
            ]
            availability, result, reason = (
                draft.availability,
                draft.result,
                draft.reason,
            )
            if changed and availability in ("known", "unknown"):
                availability = "stale"
                result = None
                reason = _ReasonSkeleton(
                    "source-changed-during-build",
                    _REASON_MESSAGES["source-changed-during-build"],
                    tuple(changed),
                    (),
                )
            finalized.append(
                {
                    "id": draft.assertion_id,
                    "availability": availability,
                    "result": result,
                    "reason": None if reason is None else self._finalize_reason(
                        reason
                    ),
                    "source": self._assertion_source(refs),
                    "approval": None,
                }
            )
        finalized.sort(key=lambda assertion: assertion["id"])
        return finalized

    def _assemble(
        self, capture: _Capture, verify: _Capture, projection: _Projection
    ) -> dict[str, Any]:
        observed = self._observations(
            capture, self._artifact_hashes_observed, projection
        )
        verified = self._observations(
            verify, self._artifact_hashes_verified, projection
        )
        self._finalize_records(observed, verified)
        assertions = self._finalize_assertions()
        items = [self._records[ref] for ref in sorted(self._records)]
        source_set_hash = _records_digest(items)
        degraded = any(
            record["freshness"] != "current" for record in items
        ) or any(
            assertion["availability"] != "known" for assertion in assertions
        )
        by_id = {assertion["id"]: assertion for assertion in assertions}

        def family(prefix: str) -> list[dict[str, Any]]:
            return [
                assertion
                for assertion in assertions
                if assertion["id"].startswith(prefix)
            ]

        return {
            "schemaVersion": SNAPSHOT_VERSION,
            "identity": {
                "snapshot": {
                    "builtAt": self._now,
                    "sourceSetHash": source_set_hash,
                    "buildState": "degraded" if degraded else "current",
                },
                "run": by_id["identity.run"],
                "product": by_id["identity.product"],
                "profile": by_id["identity.profile"],
            },
            "intent": {
                "summary": by_id["intent.summary"],
                "criteria": family("intent.criteria."),
                "contract": by_id["intent.contract"],
            },
            "execution": {
                "progress": by_id["execution.progress"],
                "preview": by_id["execution.preview"],
                "repair": by_id["execution.repair"],
            },
            "evaluation": {
                "verdict": by_id["evaluation.verdict"],
                "criteria": family("evaluation.criteria."),
                "findings": family("evaluation.findings."),
                "coverage": by_id["evaluation.coverage"],
            },
            "nextActions": {
                "primary": by_id["next-actions.primary"],
                "alternatives": family("next-actions.alternative."),
            },
            "limitations": {"items": family("limitations.items.")},
            "sources": {"sourceSetHash": source_set_hash, "items": items},
        }


def _validate_build_input(
    selected_root: object,
    package_root: object,
    session_secret: object,
    now: object,
    mid_build_hook: object,
) -> None:
    if not isinstance(now, str) or _TIMESTAMP_PATTERN.fullmatch(now) is None:
        raise SnapshotBuildError(BUILD_INPUT_INVALID)
    if mid_build_hook is not None and not callable(mid_build_hook):
        raise SnapshotBuildError(BUILD_INPUT_INVALID)
    if not isinstance(selected_root, Path):
        raise SnapshotBuildError(BUILD_INPUT_INVALID)
    if not isinstance(package_root, Path):
        raise SnapshotBuildError(BUILD_INPUT_INVALID)
    if not isinstance(session_secret, bytes) or not session_secret:
        raise SnapshotBuildError(BUILD_INPUT_INVALID)


def build_snapshot(
    *,
    selected_root: Path,
    package_root: Path,
    session_secret: bytes,
    now: str | None = None,
    mid_build_hook: Callable[[], None] | None = None,
) -> BuiltSnapshot:
    """Build one immutable Run Snapshot v1 document for the selected run.

    The document is assembled from one captured, hashed source set that is
    re-verified at end-of-build; the returned :class:`BuiltSnapshot` pairs
    the contract-valid document with the registry that issued its opaque
    source locators.  A failed build raises one typed
    :class:`SnapshotBuildError` and never returns a previous snapshot.
    """
    _validate_build_input(
        selected_root, package_root, session_secret, now, mid_build_hook
    )
    try:
        registry = select_source_registry(selected_root, package_root, session_secret)
    except SourceRegistryError as error:
        raise SnapshotBuildError(error.code) from None
    except TypeError:
        raise SnapshotBuildError(BUILD_INPUT_INVALID) from None
    builder = _Builder(registry, package_root, now)
    try:
        document = builder.build(mid_build_hook)
    except SnapshotBuildError:
        raise
    except Exception:
        raise SnapshotBuildError(BUILD_FAILED) from None
    return BuiltSnapshot(document=document, registry=registry)
