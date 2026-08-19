"""Structured, no-tool boundary for governed communication interpretations.

The untrusted side supplies only JSON-like enum/boolean/citation data. It has
no prose field: summaries and uncertainty text are rendered deterministically
here. This module has no provider, identity, persistence, credential, or tool
dependency; callers retain all scope, confirmation, and publication authority.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import re
from types import MappingProxyType
from typing import Any, Literal, Mapping, Protocol, runtime_checkable
import unicodedata


MAX_EVIDENCE_ITEMS = 3
MAX_EVIDENCE_BYTES = 3 * 1024 * 1024
MAX_SOURCE_TEXT = 10_000
MAX_TRANSCRIPT = 10_000
MAX_CITATIONS_PER_FIELD = MAX_EVIDENCE_ITEMS + 1
MAX_UNCERTAINTIES = 10
MAX_OUTPUT_FIELDS = 10

ACTOR_ROLES = frozenset({"farmer", "field_worker", "admin"})
MEDIA_TYPES = frozenset({
    "image/jpeg", "image/png", "image/webp",
    "audio/aac", "audio/mpeg", "audio/mp4", "audio/ogg", "audio/wav",
})
CONDITIONS = frozenset({"on_track", "watch", "urgent", "unknown"})
CROP_STAGES = frozenset({
    "unknown", "seedling", "vegetative", "flowering", "fruiting", "harvest_ready", "harvested",
})
WORK_CHANGES = frozenset({
    "none", "irrigation_delayed", "pesticide_application_delayed", "weeding_started",
    "harvest_started", "harvest_completed", "input_shortage",
})
PROBLEM_TYPES = frozenset({
    "reported_leaf_spots", "reported_pest_damage", "reported_water_stress",
    "reported_nutrient_concern", "reported_disease_concern",
    "reported_weather_damage", "reported_irrigation_issue",
    "reported_work_delay", "other_reported_problem",
})
WORK_STATUSES = frozenset({"not_reported", "started", "completed", "blocked"})
UNCERTAINTY_TEXT = MappingProxyType({
    "diagnosis_not_made": "No diagnosis was made.",
    "image_quality_limited": "Image quality limits interpretation.",
    "crop_stage_uncertain": "Crop stage is uncertain.",
    "allocation_uncertain": "Allocation context is uncertain.",
    "work_status_uncertain": "Work status is uncertain.",
    "needs_human_review": "Human review is needed.",
})
UNCERTAINTY_CODES = frozenset(UNCERTAINTY_TEXT)

_OPAQUE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}\Z")
_LOCALE = re.compile(r"[a-z]{2}(?:-[A-Z]{2})?\Z")
_PREFERENCE_KINDS = frozenset({"locale", "reminder", "opt_out"})
_AUTHORITY_KEYS = frozenset({
    "requires_sender_confirmation", "requires_admin_publication", "person_id",
    "actor_person_id", "farm_id", "field_id", "allocation_id", "endpoint_id",
    "profile_id", "owner_id", "admin_id", "publication_status",
})
_OBSERVATION_REQUIRED = frozenset({"condition", "support_requested", "citations", "uncertainties"})
_OBSERVATION_OPTIONAL = frozenset({
    "crop_stage", "work_change", "problem_type", "work_status", "confidence",
    "communication_preference",
})
_CITED_OBSERVATION_FIELDS = frozenset({
    "condition", "support_requested", "crop_stage", "work_change", "problem_type",
    "work_status", "communication_preference",
})
_PREFERENCE_ONLY_KEYS = frozenset({"communication_preference", "citations"})


def _freeze_json(value: Any) -> Any:
    """Return an immutable JSON-shaped value for the model response contract."""
    if type(value) is dict:
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if type(value) is list:
        return tuple(_freeze_json(item) for item in value)
    return value


def interpretation_schema() -> Mapping[str, Any]:
    """Return immutable Gemini response-format guidance for the Task 5 union.

    This deliberately uses only the documented Interactions schema subset.
    ``validate_interpretation`` remains the authority for exact citations,
    preference coupling, Python types, and all other strict output rules.
    """
    citation_references = {
        "type": "array", "maxItems": MAX_CITATIONS_PER_FIELD,
        "items": {"type": "string"},
    }
    citations = {
        "type": "object",
        "properties": {
            field: citation_references for field in sorted(_CITED_OBSERVATION_FIELDS)
        },
    }
    uncertainty = {
        "type": "object",
        "required": ["code", "citations"],
        "properties": {
            "code": {"type": "string", "enum": sorted(UNCERTAINTY_CODES)},
            "citations": citation_references,
        },
    }
    preference_values = [
        _provider_preference_value("locale", {"type": "string"}),
        _provider_preference_value("reminder", {"type": "boolean"}),
        _provider_preference_value("opt_out", {"type": "boolean"}),
    ]
    observation_properties = {
        "condition": {"type": "string", "enum": sorted(CONDITIONS)},
        "support_requested": {"type": "boolean"},
        "citations": citations,
        "uncertainties": {
            "type": "array", "maxItems": MAX_UNCERTAINTIES, "items": uncertainty,
        },
        "crop_stage": {"type": "string", "enum": sorted(CROP_STAGES)},
        "work_change": {"type": "string", "enum": sorted(WORK_CHANGES)},
        "problem_type": {"type": "string", "enum": sorted(PROBLEM_TYPES)},
        "work_status": {"type": "string", "enum": sorted(WORK_STATUSES)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "communication_preference": {"anyOf": preference_values},
    }
    preference_variants = [
        _provider_preference_schema("locale", {"type": "string"}),
        _provider_preference_schema("reminder", {"type": "boolean"}),
        _provider_preference_schema("opt_out", {"type": "boolean"}),
    ]
    return _freeze_json({
        "anyOf": [
            *preference_variants,
            {
                "type": "object",
                "required": ["condition", "support_requested", "citations", "uncertainties"],
                "properties": observation_properties,
            },
        ],
    })


def _provider_preference_schema(kind: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["communication_preference", "citations"],
        "properties": {
            "communication_preference": _provider_preference_value(kind, value),
            "citations": {
                "type": "object", "required": ["communication_preference"],
                "properties": {"communication_preference": {"type": "array", "items": {"type": "string"}}},
            },
        },
    }


def _provider_preference_value(kind: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object", "required": ["kind", "value"],
        "properties": {
            "kind": {"type": "string", "enum": [kind]},
            "value": value,
        },
    }


# Adapters consume this single frozen provider-guidance instance. The factory
# remains available for code that needs guidance without importing this value.
INTERPRETATION_SCHEMA = interpretation_schema()


def _opaque_id(value: Any, label: str) -> str:
    if type(value) is not str or _OPAQUE_ID.fullmatch(value) is None:
        raise ValueError(f"{label} must be an opaque bounded identifier")
    return value


def _text(value: Any, *, maximum: int, label: str, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise ValueError(f"{label} must be bounded text")
    normalized = unicodedata.normalize("NFC", value)
    if len(normalized) > maximum or (not allow_empty and not normalized.strip()) or normalized != normalized.strip():
        raise ValueError(f"{label} must be bounded text")
    if any(unicodedata.category(character) in {"Cc", "Cf"} and character not in "\t\n\r" for character in normalized):
        raise ValueError(f"{label} must be bounded text")
    return normalized


def _bounded_mapping(value: Any, *, label: str, maximum: int) -> dict[str, Any]:
    if type(value) is not dict or len(value) > maximum or any(type(key) is not str for key in value):
        raise ValueError(f"{label} mapping is invalid")
    return value


def _exact_mapping(value: Any, *, label: str, keys: frozenset[str]) -> dict[str, Any]:
    mapping = _bounded_mapping(value, label=label, maximum=len(keys))
    if len(mapping) != len(keys) or set(mapping) != set(keys):
        raise ValueError(f"{label} schema is invalid")
    return mapping


class InterpretationEvidence:
    """Ephemeral media bytes with no byte-bearing repr, equality, or hash."""

    __slots__ = ("evidence_id", "media_type", "_content")

    def __init__(self, evidence_id: str, media_type: str, content: bytes) -> None:
        object.__setattr__(self, "evidence_id", _opaque_id(evidence_id, "evidence id"))
        if type(media_type) is not str or media_type not in MEDIA_TYPES:
            raise ValueError("evidence media type is not supported")
        if type(content) is not bytes or not content or len(content) > MAX_EVIDENCE_BYTES:
            raise ValueError("evidence content must be immutable and within its limit")
        object.__setattr__(self, "media_type", media_type)
        object.__setattr__(self, "_content", content)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("interpretation evidence is immutable")

    @property
    def content(self) -> bytes:
        return self._content

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self._content).hexdigest()

    def audit_projection(self) -> Mapping[str, str]:
        return MappingProxyType({
            "evidence_id": self.evidence_id,
            "media_type": self.media_type,
            "sha256": self.sha256,
        })

    def __repr__(self) -> str:
        return f"InterpretationEvidence(evidence_id={self.evidence_id!r}, media_type={self.media_type!r})"

    def __eq__(self, other: object) -> bool:
        if type(other) is not InterpretationEvidence:
            return NotImplemented
        return (self.evidence_id, self.media_type) == (other.evidence_id, other.media_type)

    def __hash__(self) -> int:
        return hash((self.evidence_id, self.media_type))

    def __deepcopy__(self, memo: dict[int, object]) -> "InterpretationEvidence":
        del memo
        return self


@dataclass(frozen=True, slots=True)
class InterpretationRequest:
    event_id: str
    allocation_id: str
    actor_role: Literal["farmer", "field_worker", "admin"]
    source_text: str = field(default="", repr=False)
    transcript: str | None = field(default=None, repr=False)
    evidence: tuple[InterpretationEvidence, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _opaque_id(self.event_id, "event id"))
        object.__setattr__(self, "allocation_id", _opaque_id(self.allocation_id, "allocation id"))
        if type(self.actor_role) is not str or self.actor_role not in ACTOR_ROLES:
            raise ValueError("actor role is not supported")
        if type(self.source_text) is not str:
            raise ValueError("source text must be bounded text")
        object.__setattr__(self, "source_text", "" if self.source_text == "" else _text(
            self.source_text, maximum=MAX_SOURCE_TEXT, label="source text",
        ))
        if self.transcript is not None:
            object.__setattr__(self, "transcript", _text(
                self.transcript, maximum=MAX_TRANSCRIPT, label="transcript",
            ))
        if type(self.evidence) is not tuple or len(self.evidence) > MAX_EVIDENCE_ITEMS:
            raise ValueError("evidence collection exceeds its limit")
        evidence_ids: set[str] = set()
        for item in self.evidence:
            if type(item) is not InterpretationEvidence or item.evidence_id in evidence_ids:
                raise ValueError("evidence collection is invalid")
            evidence_ids.add(item.evidence_id)
        if not self.source_text and self.transcript is None and not self.evidence:
            raise ValueError("interpretation request requires bounded source data")

    @property
    def citation_ids(self) -> frozenset[str]:
        return frozenset((self.event_id, *(item.evidence_id for item in self.evidence)))


@dataclass(frozen=True, slots=True)
class CommunicationPreference:
    kind: Literal["locale", "reminder", "opt_out"]
    value: str | bool

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in _PREFERENCE_KINDS:
            raise ValueError("communication preference kind is invalid")
        if self.kind == "locale":
            if type(self.value) is not str or _LOCALE.fullmatch(self.value) is None:
                raise ValueError("communication preference locale is invalid")
        elif self.kind == "reminder":
            if type(self.value) is not bool:
                raise ValueError("communication preference reminder is invalid")
        elif self.value is not True:
            raise ValueError("communication preference opt out is invalid")

    def rendered_summary(self) -> str:
        if self.kind == "locale":
            return f"Communication preference: locale {self.value}."
        if self.kind == "reminder":
            return "Communication preference: reminders enabled." if self.value else "Communication preference: reminders disabled."
        return "Communication preference: opt out requested."


@dataclass(frozen=True, slots=True)
class InterpretationUncertainty:
    code: Literal[
        "diagnosis_not_made", "image_quality_limited", "crop_stage_uncertain",
        "allocation_uncertain", "work_status_uncertain", "needs_human_review",
    ]
    citations: tuple[str, ...]

    def __post_init__(self) -> None:
        # Keep this boundary deliberately uniform: callers cannot create an
        # uncertainty whose renderer might later leak a lookup KeyError.
        if (
            type(self.code) is not str
            or self.code not in UNCERTAINTY_CODES
            or type(self.citations) is not tuple
            or not self.citations
            or len(self.citations) > MAX_CITATIONS_PER_FIELD
            or any(
                type(citation) is not str
                or _OPAQUE_ID.fullmatch(citation) is None
                for citation in self.citations
            )
            or len(set(self.citations)) != len(self.citations)
        ):
            raise ValueError("interpretation uncertainty is invalid")

    @property
    def text(self) -> str:
        return UNCERTAINTY_TEXT[self.code]


@dataclass(frozen=True, slots=True, init=False)
class InterpretationDraft:
    summary: str
    crop_stage: str | None
    work_change: str | None
    condition: Literal["on_track", "watch", "urgent", "unknown"]
    problem_type: str | None
    work_status: Literal["not_reported", "started", "completed", "blocked"]
    support_requested: bool
    citations: Mapping[str, tuple[str, ...]]
    uncertainties: tuple[InterpretationUncertainty, ...]
    confidence: float | None
    communication_preference: CommunicationPreference | None
    requires_sender_confirmation: bool
    requires_admin_publication: bool

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise TypeError("InterpretationDraft is created only by validate_interpretation")


@dataclass(frozen=True, slots=True)
class InterpretationResult:
    draft: InterpretationDraft
    model: str
    adapter_version: str

    def __post_init__(self) -> None:
        if type(self.draft) is not InterpretationDraft:
            raise ValueError("interpretation result requires an exact validated draft")
        object.__setattr__(self, "model", _text(self.model, maximum=200, label="model"))
        object.__setattr__(self, "adapter_version", _text(
            self.adapter_version, maximum=200, label="adapter version",
        ))


@runtime_checkable
class CommunicationInterpreter(Protocol):
    @property
    def enabled(self) -> bool: ...

    @property
    def version(self) -> str: ...

    @property
    def adapter_version(self) -> str: ...

    @property
    def model(self) -> str: ...

    def interpret(self, request: InterpretationRequest) -> InterpretationResult | None: ...


def _enum(value: Any, choices: frozenset[str], label: str) -> str:
    if type(value) is not str or value not in choices:
        raise ValueError(f"{label} enum is invalid")
    return value


def _preference(value: Any) -> CommunicationPreference:
    mapping = _exact_mapping(value, label="communication preference", keys=frozenset({"kind", "value"}))
    return CommunicationPreference(kind=mapping["kind"], value=mapping["value"])


def _references(value: Any, request: InterpretationRequest, label: str) -> tuple[str, ...]:
    if type(value) is not list or not value or len(value) > MAX_CITATIONS_PER_FIELD:
        raise ValueError(f"{label} citations are invalid")
    available = request.citation_ids
    if any(type(reference) is not str or reference not in available for reference in value) or len(set(value)) != len(value):
        raise ValueError(f"{label} citations are invalid")
    return tuple(value)


def _citations(value: Any, request: InterpretationRequest, required: frozenset[str]) -> Mapping[str, tuple[str, ...]]:
    mapping = _bounded_mapping(value, label="citation", maximum=len(_CITED_OBSERVATION_FIELDS))
    if len(mapping) != len(required) or set(mapping) != set(required):
        raise ValueError("citation schema is incomplete or contains an unavailable field")
    return MappingProxyType({field: _references(mapping[field], request, "citation") for field in required})


def _uncertainties(value: Any, request: InterpretationRequest) -> tuple[InterpretationUncertainty, ...]:
    if type(value) is not list or len(value) > MAX_UNCERTAINTIES:
        raise ValueError("uncertainty list is invalid")
    result: list[InterpretationUncertainty] = []
    codes: set[str] = set()
    for item in value:
        mapping = _exact_mapping(item, label="uncertainty", keys=frozenset({"code", "citations"}))
        code = _enum(mapping["code"], UNCERTAINTY_CODES, "uncertainty")
        if code in codes:
            raise ValueError("uncertainty codes must be unique")
        codes.add(code)
        result.append(InterpretationUncertainty(code=code, citations=_references(
            mapping["citations"], request, "uncertainty",
        )))
    return tuple(result)


def _summary(
    condition: str, crop_stage: str | None, work_change: str | None,
    problem_type: str | None, work_status: str, support_requested: bool,
) -> str:
    parts = [f"Condition: {condition}"]
    if crop_stage is not None:
        parts.append(f"crop stage: {crop_stage}")
    if work_change is not None:
        parts.append(f"work change: {work_change}")
    if problem_type is not None:
        parts.append(f"problem: {problem_type}")
    if work_status != "not_reported":
        parts.append(f"work status: {work_status}")
    if support_requested:
        parts.append("support requested")
    return "; ".join(parts) + "."


def _summary_citations(
    citations: Mapping[str, tuple[str, ...]], uncertainties: tuple[InterpretationUncertainty, ...],
) -> tuple[str, ...]:
    return tuple(sorted({reference for values in citations.values() for reference in values} | {
        reference for uncertainty in uncertainties for reference in uncertainty.citations
    }))


def _issue_observation(
    *, summary: str, crop_stage: str | None, work_change: str | None, condition: str,
    problem_type: str | None, work_status: str, support_requested: bool,
    citations: Mapping[str, tuple[str, ...]], uncertainties: tuple[InterpretationUncertainty, ...],
    confidence: float | None, communication_preference: CommunicationPreference | None,
) -> InterpretationDraft:
    draft = object.__new__(InterpretationDraft)
    object.__setattr__(draft, "summary", summary)
    object.__setattr__(draft, "crop_stage", crop_stage)
    object.__setattr__(draft, "work_change", work_change)
    object.__setattr__(draft, "condition", condition)
    object.__setattr__(draft, "problem_type", problem_type)
    object.__setattr__(draft, "work_status", work_status)
    object.__setattr__(draft, "support_requested", support_requested)
    object.__setattr__(draft, "citations", MappingProxyType(dict(citations)))
    object.__setattr__(draft, "uncertainties", uncertainties)
    object.__setattr__(draft, "confidence", confidence)
    object.__setattr__(draft, "communication_preference", communication_preference)
    object.__setattr__(draft, "requires_sender_confirmation", True)
    object.__setattr__(draft, "requires_admin_publication", True)
    return draft


def _issue_preference(preference: CommunicationPreference, citations: Mapping[str, tuple[str, ...]]) -> InterpretationDraft:
    draft = object.__new__(InterpretationDraft)
    object.__setattr__(draft, "summary", preference.rendered_summary())
    object.__setattr__(draft, "crop_stage", None)
    object.__setattr__(draft, "work_change", None)
    object.__setattr__(draft, "condition", "unknown")
    object.__setattr__(draft, "problem_type", None)
    object.__setattr__(draft, "work_status", "not_reported")
    object.__setattr__(draft, "support_requested", False)
    object.__setattr__(draft, "citations", MappingProxyType(dict(citations)))
    object.__setattr__(draft, "uncertainties", ())
    object.__setattr__(draft, "confidence", None)
    object.__setattr__(draft, "communication_preference", preference)
    object.__setattr__(draft, "requires_sender_confirmation", True)
    object.__setattr__(draft, "requires_admin_publication", False)
    return draft


def _validate_preference(payload: dict[str, Any], request: InterpretationRequest) -> InterpretationDraft:
    if set(payload) != _PREFERENCE_ONLY_KEYS:
        raise ValueError("preference-only output violates the strict schema")
    preference = _preference(payload["communication_preference"])
    citations = _citations(payload["citations"], request, frozenset({"communication_preference"}))
    citations = MappingProxyType({**citations, "summary": citations["communication_preference"]})
    return _issue_preference(preference, citations)


def _validate_observation(payload: dict[str, Any], request: InterpretationRequest) -> InterpretationDraft:
    keys = set(payload)
    allowed = _OBSERVATION_REQUIRED | _OBSERVATION_OPTIONAL
    if not _OBSERVATION_REQUIRED.issubset(keys) or keys - allowed:
        raise ValueError("model output violates the strict schema")
    condition = _enum(payload["condition"], CONDITIONS, "condition")
    support_requested = payload["support_requested"]
    if type(support_requested) is not bool:
        raise ValueError("support requested must be a boolean")
    crop_stage = _enum(payload["crop_stage"], CROP_STAGES, "crop stage") if "crop_stage" in payload else None
    work_change = _enum(payload["work_change"], WORK_CHANGES, "work change") if "work_change" in payload else None
    problem_type = _enum(payload["problem_type"], PROBLEM_TYPES, "problem type") if "problem_type" in payload else None
    work_status = _enum(payload["work_status"], WORK_STATUSES, "work status") if "work_status" in payload else "not_reported"
    preference = _preference(payload["communication_preference"]) if "communication_preference" in payload else None
    confidence = payload.get("confidence")
    if confidence is not None and (type(confidence) is not float or not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0):
        raise ValueError("confidence must be a finite number from zero to one")
    claims = frozenset(key for key in _CITED_OBSERVATION_FIELDS if key in payload)
    citations = _citations(payload["citations"], request, claims)
    uncertainties = _uncertainties(payload["uncertainties"], request)
    citations = MappingProxyType({**citations, "summary": _summary_citations(citations, uncertainties)})
    return _issue_observation(
        summary=_summary(condition, crop_stage, work_change, problem_type, work_status, support_requested),
        crop_stage=crop_stage, work_change=work_change, condition=condition, problem_type=problem_type,
        work_status=work_status, support_requested=support_requested, citations=citations,
        uncertainties=uncertainties, confidence=confidence, communication_preference=preference,
    )


def validate_interpretation(payload: Mapping[str, Any], request: InterpretationRequest) -> InterpretationDraft:
    """Decode the strict preference-only or structured-observation output union."""
    if type(request) is not InterpretationRequest:
        raise ValueError("interpretation request is invalid")
    mapping = _bounded_mapping(payload, label="model output", maximum=MAX_OUTPUT_FIELDS)
    if set(mapping) & _AUTHORITY_KEYS:
        raise ValueError("model output contains an authority field")
    if set(mapping) == _PREFERENCE_ONLY_KEYS:
        return _validate_preference(mapping, request)
    return _validate_observation(mapping, request)


__all__ = [
    "ACTOR_ROLES", "CONDITIONS", "INTERPRETATION_SCHEMA", "MAX_EVIDENCE_BYTES", "CommunicationInterpreter",
    "CommunicationPreference", "InterpretationDraft", "InterpretationEvidence",
    "InterpretationRequest", "InterpretationResult", "InterpretationUncertainty",
    "interpretation_schema", "validate_interpretation",
]
