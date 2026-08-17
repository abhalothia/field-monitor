"""Purpose-limited, no-tool communication interpretation boundary.

Only this module decodes untrusted model output into an immutable draft.  It
does not know providers, people, contacts, credentials, databases, or tools.
The caller remains responsible for identity/scope checks and all mutations.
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
MAX_SUMMARY = 600
MAX_FIELD_TEXT = 240
MAX_UNCERTAINTIES = 10
MAX_UNCERTAINTY_TEXT = 300
MAX_CITATIONS_PER_FIELD = MAX_EVIDENCE_ITEMS + 1
MAX_OUTPUT_FIELDS = 12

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

_OPAQUE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}\Z")
_LOCALE = re.compile(r"[a-z]{2}(?:-[A-Z]{2})?\Z")
_PREFERENCE_KINDS = frozenset({"locale", "reminder", "opt_out"})
_AUTHORITY_KEYS = frozenset({
    "requires_sender_confirmation", "requires_admin_publication", "person_id",
    "actor_person_id", "farm_id", "field_id", "allocation_id", "endpoint_id",
    "profile_id", "owner_id", "admin_id", "publication_status",
})
_OBSERVATION_REQUIRED = frozenset({
    "summary", "condition", "support_requested", "citations", "uncertainties",
})
_OBSERVATION_OPTIONAL = frozenset({
    "crop_stage", "work_change", "problem_type", "work_status", "confidence",
    "communication_preference",
})
_OBSERVATION_CLAIMS = frozenset({
    "summary", "condition", "support_requested", "crop_stage", "work_change",
    "problem_type", "work_status", "communication_preference",
})
_PREFERENCE_ONLY_KEYS = frozenset({"communication_preference", "citations"})


def _opaque_id(value: Any, label: str) -> str:
    if type(value) is not str or _OPAQUE_ID.fullmatch(value) is None:
        raise ValueError(f"{label} must be an opaque bounded identifier")
    return value


def _text(value: Any, *, maximum: int, label: str, allow_empty: bool = False) -> str:
    """Accept exact, normalized strings with only safe internal whitespace."""
    if type(value) is not str:
        raise ValueError(f"{label} must be bounded text")
    normalized = unicodedata.normalize("NFC", value)
    if len(normalized) > maximum or (not allow_empty and not normalized.strip()):
        raise ValueError(f"{label} must be bounded text")
    if normalized != normalized.strip():
        raise ValueError(f"{label} must be bounded text")
    for character in normalized:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf"} and character not in "\t\n\r":
            raise ValueError(f"{label} must be bounded text")
    return normalized


class InterpretationEvidence:
    """Ephemeral bytes with content-free equality, repr, hash, and audit data."""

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
        """The only content-free evidence projection for an audit record."""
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
        """Keep generic dataclass projections content-free and allocation-free."""
        del memo
        return self


@dataclass(frozen=True, slots=True)
class InterpretationRequest:
    """The entire purpose-limited model input; no URLs, identities, or tools."""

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
        if self.source_text == "":
            source_text = ""
        else:
            source_text = _text(self.source_text, maximum=MAX_SOURCE_TEXT, label="source text")
        object.__setattr__(self, "source_text", source_text)
        if self.transcript is not None:
            object.__setattr__(self, "transcript", _text(
                self.transcript, maximum=MAX_TRANSCRIPT, label="transcript",
            ))
        if type(self.evidence) is not tuple or len(self.evidence) > MAX_EVIDENCE_ITEMS:
            raise ValueError("evidence collection exceeds its limit")
        evidence_ids: set[str] = set()
        for item in self.evidence:
            if type(item) is not InterpretationEvidence:
                raise ValueError("evidence collection contains an invalid item")
            if item.evidence_id in evidence_ids:
                raise ValueError("evidence collection has duplicate identifiers")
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
    text: str
    citations: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "text", _text(
            self.text, maximum=MAX_UNCERTAINTY_TEXT, label="uncertainty",
        ))
        if type(self.citations) is not tuple or not self.citations or len(self.citations) > MAX_CITATIONS_PER_FIELD:
            raise ValueError("uncertainty citations are invalid")
        if any(type(reference) is not str or _OPAQUE_ID.fullmatch(reference) is None for reference in self.citations):
            raise ValueError("uncertainty citations are invalid")
        if len(set(self.citations)) != len(self.citations):
            raise ValueError("uncertainty citations are invalid")


@dataclass(frozen=True, slots=True, init=False)
class InterpretationDraft:
    """A factory-only proposal, never a writable canonical farm record."""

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

    def interpret(self, request: InterpretationRequest) -> InterpretationResult | None: ...


def _draft(
    *, summary: str, crop_stage: str | None, work_change: str | None,
    condition: str, problem_type: str | None, work_status: str,
    support_requested: bool, citations: Mapping[str, tuple[str, ...]],
    uncertainties: tuple[InterpretationUncertainty, ...], confidence: float | None,
    communication_preference: CommunicationPreference | None,
    requires_admin_publication: bool,
) -> InterpretationDraft:
    """Internal endpoint of the one public, request-aware decoder."""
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
    object.__setattr__(draft, "requires_admin_publication", requires_admin_publication)
    return draft


def _enum(value: Any, choices: frozenset[str], label: str) -> str:
    if type(value) is not str or value not in choices:
        raise ValueError(f"{label} enum is invalid")
    return value


def _optional_text(payload: dict[str, Any], key: str) -> str | None:
    if key not in payload or payload[key] is None:
        return None
    return _text(payload[key], maximum=MAX_FIELD_TEXT, label=key.replace("_", " "))


def _optional_enum(payload: dict[str, Any], key: str, choices: frozenset[str], default: str | None) -> str | None:
    if key not in payload or payload[key] is None:
        return default
    return _enum(payload[key], choices, key.replace("_", " "))


def _preference(value: Any) -> CommunicationPreference:
    if type(value) is not dict or len(value) != 2 or set(value) != {"kind", "value"}:
        raise ValueError("communication preference schema is invalid")
    return CommunicationPreference(kind=value["kind"], value=value["value"])


def _citations(value: Any, request: InterpretationRequest, required: frozenset[str]) -> Mapping[str, tuple[str, ...]]:
    if type(value) is not dict or len(value) != len(required) or len(value) > len(_OBSERVATION_CLAIMS):
        raise ValueError("citation schema is incomplete or contains an unavailable field")
    if set(value) != set(required):
        raise ValueError("citation schema is incomplete or contains an unavailable field")
    available = request.citation_ids
    parsed: dict[str, tuple[str, ...]] = {}
    for field_name in required:
        references = value[field_name]
        if type(references) is not list or not references or len(references) > MAX_CITATIONS_PER_FIELD:
            raise ValueError("citation list is invalid")
        if any(type(reference) is not str or reference not in available for reference in references):
            raise ValueError("citation references unavailable evidence")
        if len(set(references)) != len(references):
            raise ValueError("citation list contains duplicate references")
        parsed[field_name] = tuple(references)
    return MappingProxyType(parsed)


def _uncertainties(value: Any, request: InterpretationRequest) -> tuple[InterpretationUncertainty, ...]:
    if type(value) is not list or len(value) > MAX_UNCERTAINTIES:
        raise ValueError("uncertainties must be a bounded list")
    available = request.citation_ids
    parsed: list[InterpretationUncertainty] = []
    for item in value:
        if type(item) is not dict or len(item) != 2 or set(item) != {"text", "citations"}:
            raise ValueError("uncertainty schema is invalid")
        text = _text(item["text"], maximum=MAX_UNCERTAINTY_TEXT, label="uncertainty")
        references = item["citations"]
        if type(references) is not list or not references or len(references) > MAX_CITATIONS_PER_FIELD:
            raise ValueError("uncertainty citations are invalid")
        if any(type(reference) is not str or reference not in available for reference in references):
            raise ValueError("uncertainty citations are invalid")
        if len(set(references)) != len(references):
            raise ValueError("uncertainty citations are invalid")
        parsed.append(InterpretationUncertainty(text=text, citations=tuple(references)))
    return tuple(parsed)


def _confidence(payload: dict[str, Any]) -> float | None:
    if "confidence" not in payload or payload["confidence"] is None:
        return None
    value = payload["confidence"]
    if type(value) is not float or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("confidence must be a finite number from zero to one")
    return value


def _validate_preference_only(payload: dict[str, Any], request: InterpretationRequest) -> InterpretationDraft:
    if set(payload) != set(_PREFERENCE_ONLY_KEYS):
        raise ValueError("preference-only output violates the strict schema")
    preference = _preference(payload["communication_preference"])
    citations = _citations(payload["citations"], request, frozenset({"communication_preference"}))
    return _draft(
        summary=preference.rendered_summary(), crop_stage=None, work_change=None,
        condition="unknown", problem_type=None, work_status="not_reported",
        support_requested=False, citations=citations, uncertainties=(), confidence=None,
        communication_preference=preference, requires_admin_publication=False,
    )


def _validate_observation(payload: dict[str, Any], request: InterpretationRequest) -> InterpretationDraft:
    keys = set(payload)
    allowed = _OBSERVATION_REQUIRED | _OBSERVATION_OPTIONAL
    if not _OBSERVATION_REQUIRED.issubset(keys) or keys - allowed:
        raise ValueError("model output violates the strict schema")
    summary = _text(payload["summary"], maximum=MAX_SUMMARY, label="summary")
    crop_stage = _optional_text(payload, "crop_stage")
    work_change = _optional_text(payload, "work_change")
    condition = _enum(payload["condition"], CONDITIONS, "condition")
    problem_type = _optional_enum(payload, "problem_type", PROBLEM_TYPES, None)
    work_status = _optional_enum(payload, "work_status", WORK_STATUSES, "not_reported")
    support_requested = payload["support_requested"]
    if type(support_requested) is not bool:
        raise ValueError("support requested must be a boolean")
    preference = _preference(payload["communication_preference"]) if "communication_preference" in payload and payload["communication_preference"] is not None else None
    claims = frozenset(key for key in _OBSERVATION_CLAIMS if key in payload)
    citations = _citations(payload["citations"], request, claims)
    return _draft(
        summary=summary, crop_stage=crop_stage, work_change=work_change, condition=condition,
        problem_type=problem_type, work_status=work_status, support_requested=support_requested,
        citations=citations, uncertainties=_uncertainties(payload["uncertainties"], request),
        confidence=_confidence(payload), communication_preference=preference,
        requires_admin_publication=True,
    )


def validate_interpretation(payload: Mapping[str, Any], request: InterpretationRequest) -> InterpretationDraft:
    """Decode one strict output union and construct authority solely in code."""
    if type(request) is not InterpretationRequest:
        raise ValueError("interpretation request is invalid")
    if type(payload) is not dict or len(payload) > MAX_OUTPUT_FIELDS:
        raise ValueError("model output must be a bounded JSON object")
    if set(payload) & _AUTHORITY_KEYS:
        raise ValueError("model output contains an authority field")
    if set(payload) == _PREFERENCE_ONLY_KEYS:
        return _validate_preference_only(payload, request)
    return _validate_observation(payload, request)


__all__ = [
    "ACTOR_ROLES", "CONDITIONS", "MAX_EVIDENCE_BYTES", "CommunicationInterpreter",
    "CommunicationPreference", "InterpretationDraft", "InterpretationEvidence",
    "InterpretationRequest", "InterpretationResult", "InterpretationUncertainty",
    "validate_interpretation",
]
