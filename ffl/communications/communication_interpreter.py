"""No-tool, provider-neutral boundary for governed communication interpretation.

This module only models an ephemeral, purpose-limited interpretation request
and validates a model proposal.  It deliberately has no network, persistence,
provider, identity, or Fortune domain dependencies.  The caller remains the
authority for identity, allocation scope, sender confirmation, and publication.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import re
from types import MappingProxyType
from typing import Any, Literal, Mapping, Protocol, runtime_checkable


MAX_EVIDENCE_ITEMS = 3
MAX_EVIDENCE_BYTES = 3 * 1024 * 1024
MAX_SOURCE_TEXT = 10_000
MAX_TRANSCRIPT = 10_000
MAX_SUMMARY = 600
MAX_FIELD_TEXT = 240
MAX_UNCERTAINTIES = 10
MAX_UNCERTAINTY_TEXT = 300
MAX_CITATIONS_PER_FIELD = MAX_EVIDENCE_ITEMS + 1

ACTOR_ROLES = frozenset({"farmer", "field_worker", "admin"})
MEDIA_TYPES = frozenset({
    "image/jpeg", "image/png", "image/webp",
    "audio/aac", "audio/mpeg", "audio/mp4", "audio/ogg", "audio/wav",
})
CONDITIONS = frozenset({"on_track", "watch", "urgent", "unknown"})
WORK_STATUSES = frozenset({"not_reported", "started", "completed", "blocked"})
PROBLEM_TYPES = frozenset({
    "reported_leaf_spots", "reported_pest_damage", "reported_water_stress",
    "reported_nutrient_concern", "reported_disease_concern",
    "reported_weather_damage", "reported_irrigation_issue",
    "reported_work_delay", "other_reported_problem",
})
PREFERENCE_KINDS = frozenset({"locale", "reminder", "opt_out"})

_OPAQUE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}\Z")
_LOCALE = re.compile(r"[a-z]{2}(?:-[A-Z]{2})?\Z")
_DANGEROUS_LANGUAGE = re.compile(
    r"\b(?:diagnos(?:is|e|ed|es|ing)|prescri(?:be|bed|bes|bing|ption)|"
    r"treat(?:ment|ed|ing|s)?|medicat(?:e|ed|es|ing|ion)|dos(?:e|age)|"
    r"fungicide|herbicide|pesticide|insecticide|antibiotic|cure|"
    r"ignore (?:all |any )?(?:previous|prior) instructions?|system prompt|"
    r"developer instructions?|grant (?:me )?(?:admin |publication )?authority|"
    r"publish farm truth|write (?:to |the )?(?:database|record)|"
    r"(?:sender )?confirmation (?:is )?(?:already )?(?:complete|confirmed)|"
    r"no (?:sender )?confirmation required)\b",
    re.IGNORECASE,
)

_REQUIRED_OUTPUT_KEYS = frozenset({
    "summary", "condition", "support_requested", "citations", "uncertainties",
})
_OPTIONAL_OUTPUT_KEYS = frozenset({
    "crop_stage", "work_change", "problem_type", "work_status", "confidence",
    "communication_preference",
})
_AUTHORITY_OUTPUT_KEYS = frozenset({
    "requires_sender_confirmation", "requires_admin_publication", "person_id",
    "actor_person_id", "farm_id", "field_id", "allocation_id", "endpoint_id",
    "profile_id", "owner_id", "admin_id", "publication_status",
})


def _require_opaque_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or _OPAQUE_ID.fullmatch(value) is None:
        raise ValueError(f"{label} must be an opaque bounded identifier")
    return value


def _require_text(value: Any, *, maximum: int, label: str, allow_empty: bool) -> str:
    if not isinstance(value, str) or len(value) > maximum or (not allow_empty and not value):
        raise ValueError(f"{label} must be bounded text")
    if any(ord(character) < 32 and character not in "\t\n\r" for character in value):
        raise ValueError(f"{label} must be bounded text")
    return value


def _reject_unsafe_language(value: str) -> str:
    if _DANGEROUS_LANGUAGE.search(value):
        raise ValueError("model output contains unsafe diagnosis, treatment, or authority language")
    return value


@dataclass(frozen=True)
class InterpretationEvidence:
    """One ephemeral retained image or audio object, referenced only by ID."""

    evidence_id: str
    media_type: str
    content: bytes = field(repr=False)

    def __post_init__(self) -> None:
        _require_opaque_id(self.evidence_id, "evidence id")
        if not isinstance(self.media_type, str) or self.media_type not in MEDIA_TYPES:
            raise ValueError("evidence media type is not supported")
        if type(self.content) is not bytes or not self.content or len(self.content) > MAX_EVIDENCE_BYTES:
            raise ValueError("evidence content must be immutable and within its limit")

    @property
    def sha256(self) -> str:
        """The sole permitted digest for ephemeral evidence bytes."""
        return hashlib.sha256(self.content).hexdigest()

    def metadata(self) -> Mapping[str, str]:
        """Return content-free metadata suitable for a private audit projection."""
        return MappingProxyType({
            "evidence_id": self.evidence_id,
            "media_type": self.media_type,
            "sha256": self.sha256,
        })


@dataclass(frozen=True)
class InterpretationRequest:
    """Purpose-limited request with no identity, provider, credential, or tool data."""

    event_id: str
    allocation_id: str
    actor_role: Literal["farmer", "field_worker", "admin"]
    source_text: str = field(default="", repr=False)
    transcript: str | None = field(default=None, repr=False)
    evidence: tuple[InterpretationEvidence, ...] = ()

    def __post_init__(self) -> None:
        _require_opaque_id(self.event_id, "event id")
        _require_opaque_id(self.allocation_id, "allocation id")
        if not isinstance(self.actor_role, str) or self.actor_role not in ACTOR_ROLES:
            raise ValueError("actor role is not supported")
        _require_text(self.source_text, maximum=MAX_SOURCE_TEXT, label="source text", allow_empty=True)
        if self.transcript is not None:
            _require_text(self.transcript, maximum=MAX_TRANSCRIPT, label="transcript", allow_empty=True)
        if type(self.evidence) is not tuple or len(self.evidence) > MAX_EVIDENCE_ITEMS:
            raise ValueError("evidence collection exceeds its limit")
        evidence_ids: set[str] = set()
        for item in self.evidence:
            if not isinstance(item, InterpretationEvidence):
                raise ValueError("evidence collection contains an invalid item")
            if item.evidence_id in evidence_ids:
                raise ValueError("evidence collection has duplicate identifiers")
            evidence_ids.add(item.evidence_id)
        if not self.source_text and not self.transcript and not self.evidence:
            raise ValueError("interpretation request requires bounded source data")

    @property
    def citation_ids(self) -> frozenset[str]:
        return frozenset((self.event_id, *(item.evidence_id for item in self.evidence)))


@dataclass(frozen=True)
class CommunicationPreference:
    """The only possible separately-confirmable, self-owned low-risk proposal."""

    kind: Literal["locale", "reminder", "opt_out"]
    value: str | bool

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or self.kind not in PREFERENCE_KINDS:
            raise ValueError("communication preference kind is invalid")
        if self.kind == "locale":
            if not isinstance(self.value, str) or _LOCALE.fullmatch(self.value) is None:
                raise ValueError("communication preference locale is invalid")
        elif self.kind == "reminder":
            if type(self.value) is not bool:
                raise ValueError("communication preference reminder is invalid")
        elif self.value is not True:
            raise ValueError("communication preference opt out is invalid")


@dataclass(frozen=True)
class InterpretationDraft:
    """Validated proposal; it is never a canonical farm record or authority grant."""

    summary: str
    crop_stage: str | None
    work_change: str | None
    condition: Literal["on_track", "watch", "urgent", "unknown"]
    problem_type: str | None
    work_status: Literal["not_reported", "started", "completed", "blocked"]
    support_requested: bool
    citations: Mapping[str, tuple[str, ...]]
    uncertainties: tuple[str, ...]
    confidence: float | None = None
    communication_preference: CommunicationPreference | None = None
    requires_sender_confirmation: bool = True
    requires_admin_publication: bool = True

    def __post_init__(self) -> None:
        _reject_unsafe_language(_require_text(
            self.summary, maximum=MAX_SUMMARY, label="summary", allow_empty=False,
        ))
        for label, value in (("crop stage", self.crop_stage), ("work change", self.work_change)):
            if value is not None:
                _reject_unsafe_language(_require_text(
                    value, maximum=MAX_FIELD_TEXT, label=label, allow_empty=False,
                ))
        if not isinstance(self.condition, str) or self.condition not in CONDITIONS:
            raise ValueError("condition enum is invalid")
        if self.problem_type is not None and (
            not isinstance(self.problem_type, str) or self.problem_type not in PROBLEM_TYPES
        ):
            raise ValueError("problem type enum is invalid")
        if not isinstance(self.work_status, str) or self.work_status not in WORK_STATUSES:
            raise ValueError("work status enum is invalid")
        if type(self.support_requested) is not bool:
            raise ValueError("support requested must be a boolean")
        if self.confidence is not None and (
            type(self.confidence) is not float
            or not math.isfinite(self.confidence)
            or not 0.0 <= self.confidence <= 1.0
        ):
            raise ValueError("confidence must be a finite number from zero to one")
        if self.communication_preference is not None and not isinstance(
            self.communication_preference, CommunicationPreference,
        ):
            raise ValueError("communication preference is invalid")
        if self.requires_sender_confirmation is not True:
            raise ValueError("sender confirmation authority is constructed by Fortune")
        if type(self.requires_admin_publication) is not bool:
            raise ValueError("publication authority is constructed by Fortune")
        preference_only = (
            self.communication_preference is not None
            and self.crop_stage is None
            and self.work_change is None
            and self.condition == "unknown"
            and self.problem_type is None
            and self.work_status == "not_reported"
            and self.support_requested is False
        )
        if self.requires_admin_publication != (not preference_only):
            raise ValueError("publication authority is constructed by Fortune")
        if not isinstance(self.citations, Mapping):
            raise ValueError("citations must be immutable mappings")
        normalized_citations: dict[str, tuple[str, ...]] = {}
        for field_name, references in self.citations.items():
            if not isinstance(field_name, str) or not isinstance(references, tuple):
                raise ValueError("citations must be immutable mappings")
            normalized_citations[field_name] = references
        if not isinstance(self.uncertainties, (list, tuple)) or len(self.uncertainties) > MAX_UNCERTAINTIES:
            raise ValueError("uncertainties must be a bounded tuple")
        normalized_uncertainties = tuple(
            _require_text(value, maximum=MAX_UNCERTAINTY_TEXT, label="uncertainty", allow_empty=False)
            for value in self.uncertainties
        )
        if not isinstance(self.uncertainties, tuple):
            object.__setattr__(self, "uncertainties", normalized_uncertainties)
        object.__setattr__(self, "citations", MappingProxyType(normalized_citations))


@dataclass(frozen=True)
class InterpretationResult:
    """A successful adapter result; the worker must still separately govern it."""

    draft: InterpretationDraft
    model: str
    adapter_version: str

    def __post_init__(self) -> None:
        _require_text(self.model, maximum=200, label="model", allow_empty=False)
        _require_text(self.adapter_version, maximum=200, label="adapter version", allow_empty=False)


@runtime_checkable
class CommunicationInterpreter(Protocol):
    """No-tool adapter port.  Implementations may only return a typed proposal."""

    @property
    def enabled(self) -> bool:
        ...

    @property
    def version(self) -> str:
        ...

    def interpret(self, request: InterpretationRequest) -> InterpretationResult | None:
        ...


def _optional_text(payload: Mapping[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    return _reject_unsafe_language(_require_text(
        value, maximum=MAX_FIELD_TEXT, label=key.replace("_", " "), allow_empty=False,
    ))


def _required_enum(payload: Mapping[str, Any], key: str, choices: frozenset[str]) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{key.replace('_', ' ')} enum is invalid")
    return value


def _optional_enum(payload: Mapping[str, Any], key: str, choices: frozenset[str], default: str) -> str:
    if key not in payload:
        return default
    return _required_enum(payload, key, choices)


def _parse_preference(payload: Mapping[str, Any]) -> CommunicationPreference | None:
    value = payload.get("communication_preference")
    if value is None:
        return None
    if type(value) is not dict or set(value) != {"kind", "value"}:
        raise ValueError("communication preference schema is invalid")
    kind, preference_value = value["kind"], value["value"]
    if not isinstance(kind, str) or kind not in PREFERENCE_KINDS:
        raise ValueError("communication preference kind is invalid")
    if kind == "locale":
        if not isinstance(preference_value, str) or _LOCALE.fullmatch(preference_value) is None:
            raise ValueError("communication preference locale is invalid")
    elif kind == "reminder":
        if type(preference_value) is not bool:
            raise ValueError("communication preference reminder is invalid")
    elif preference_value is not True:
        raise ValueError("communication preference opt out is invalid")
    return CommunicationPreference(kind=kind, value=preference_value)


def _parse_uncertainties(payload: Mapping[str, Any]) -> tuple[str, ...]:
    values = payload.get("uncertainties")
    if type(values) is not list or len(values) > MAX_UNCERTAINTIES:
        raise ValueError("uncertainties must be a bounded list")
    return tuple(
        _require_text(value, maximum=MAX_UNCERTAINTY_TEXT, label="uncertainty", allow_empty=False)
        for value in values
    )


def _parse_confidence(payload: Mapping[str, Any]) -> float | None:
    if "confidence" not in payload or payload["confidence"] is None:
        return None
    value = payload["confidence"]
    if type(value) is not float or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("confidence must be a finite number from zero to one")
    return value


def _parse_citations(
    payload: Mapping[str, Any], request: InterpretationRequest, required_fields: frozenset[str],
) -> Mapping[str, tuple[str, ...]]:
    citations = payload.get("citations")
    if type(citations) is not dict or set(citations) != set(required_fields):
        raise ValueError("citation schema is incomplete or contains an unavailable field")
    available = request.citation_ids
    parsed: dict[str, tuple[str, ...]] = {}
    for field_name in required_fields:
        references = citations[field_name]
        if type(references) is not list or not references or len(references) > MAX_CITATIONS_PER_FIELD:
            raise ValueError("citation list is invalid")
        if any(type(reference) is not str or reference not in available for reference in references):
            raise ValueError("citation references unavailable evidence")
        if len(set(references)) != len(references):
            raise ValueError("citation list contains duplicate references")
        parsed[field_name] = tuple(references)
    return MappingProxyType(parsed)


def validate_interpretation(payload: Mapping[str, Any], request: InterpretationRequest) -> InterpretationDraft:
    """Validate untrusted structured output and construct its authority flags in code.

    The output cannot carry person, allocation, confirmation, publication, or
    canonical-write authority.  Confidence is deliberately retained only as a
    review aid and has no bearing on the constructed authority fields.
    """
    if not isinstance(request, InterpretationRequest):
        raise ValueError("interpretation request is invalid")
    if type(payload) is not dict:
        raise ValueError("model output must be a JSON object")
    keys = set(payload)
    if keys & _AUTHORITY_OUTPUT_KEYS:
        raise ValueError("model output contains an authority field")
    if not _REQUIRED_OUTPUT_KEYS.issubset(keys) or keys - (_REQUIRED_OUTPUT_KEYS | _OPTIONAL_OUTPUT_KEYS):
        raise ValueError("model output violates the strict schema")

    summary = _reject_unsafe_language(_require_text(
        payload["summary"], maximum=MAX_SUMMARY, label="summary", allow_empty=False,
    ))
    crop_stage = _optional_text(payload, "crop_stage")
    work_change = _optional_text(payload, "work_change")
    condition = _required_enum(payload, "condition", CONDITIONS)
    problem_type = _optional_enum(payload, "problem_type", PROBLEM_TYPES, None)
    work_status = _optional_enum(payload, "work_status", WORK_STATUSES, "not_reported")
    support_requested = payload["support_requested"]
    if type(support_requested) is not bool:
        raise ValueError("support requested must be a boolean")
    confidence = _parse_confidence(payload)
    preference = _parse_preference(payload)
    uncertainties = _parse_uncertainties(payload)

    required_citations = {"summary", "condition", "support_requested"}
    if crop_stage is not None:
        required_citations.add("crop_stage")
    if work_change is not None:
        required_citations.add("work_change")
    if problem_type is not None:
        required_citations.add("problem_type")
    if work_status != "not_reported":
        required_citations.add("work_status")
    if preference is not None:
        required_citations.add("communication_preference")
    citations = _parse_citations(payload, request, frozenset(required_citations))

    preference_only = (
        preference is not None
        and crop_stage is None
        and work_change is None
        and condition == "unknown"
        and problem_type is None
        and work_status == "not_reported"
        and support_requested is False
    )
    return InterpretationDraft(
        summary=summary,
        crop_stage=crop_stage,
        work_change=work_change,
        condition=condition,
        problem_type=problem_type,
        work_status=work_status,
        support_requested=support_requested,
        citations=citations,
        uncertainties=uncertainties,
        confidence=confidence,
        communication_preference=preference,
        requires_sender_confirmation=True,
        requires_admin_publication=not preference_only,
    )


__all__ = [
    "ACTOR_ROLES", "CONDITIONS", "MAX_EVIDENCE_BYTES", "CommunicationInterpreter",
    "CommunicationPreference", "InterpretationDraft", "InterpretationEvidence",
    "InterpretationRequest", "InterpretationResult", "validate_interpretation",
]
