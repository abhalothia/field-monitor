# Fortune LoopMessage and Governed AI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete Fortune's direct LoopMessage WhatsApp transport, turn verified text/photo/voice updates into confirmed review candidates, and enable tightly gated Fortune-owned prompts without automatic farm-truth writes.

**Architecture:** A typed LoopMessage wire-contract module feeds the existing provider adapter and sealed direct ingress. The private worker retains evidence, invokes a no-tool structured interpreter, and stores an interpretation separately from canonical farm records; a verified sender must confirm the rendered draft before the existing audited admin review path receives a candidate. Existing Fortune workflow runs use ordinary LoopMessage messages only behind an explicit sender/account proof gate.

**Tech Stack:** Python 3, FastAPI, SQLite/PostgreSQL migrations, `httpx`, existing Gemini structured-output boundary, `pytest`, existing systemd worker.

## Global Constraints

- LoopMessage is transport only; portal identity, role, endpoint verification, consent, allocation scope, and farm truth remain Fortune authorities.
- Direct E.164 WhatsApp contacts and the exact configured sender are the only admitted runtime path.
- Group payloads may be typed and sealed but must remain rejected for domain processing and replies.
- Unknown webhook fields stay inside the encrypted receipt and never become commands or domain attributes.
- Model output has no SQL, tools, identity authority, endpoint authority, role authority, or direct canonical-write access.
- Every AI-extracted farm observation requires confirmation of the exact rendered draft and subsequent admin/owner publication.
- Model confidence never advances workflow state or grants authority.
- Accepted, delivered, failed, and indeterminate transport states remain distinct; ambiguous sends are never blindly retried.
- Provider campaign, organization administration, sender mutation, message-history, data-deletion, cold-contact, and group-send APIs stay structurally unavailable.
- Real outbound traffic remains disabled until the exact sender/account proof is configured and independently reviewed.
- Never log message content, transcripts, attachment URLs, credentials, sender IDs, or full contacts.
- Do not modify `apps/web/**`, agent registry/routes/services, or operating-group schema files; those belong to the coordinated contact/group v1 slice.
- Reserve PostgreSQL migration number `0036` for the coordinated contact/group slice; this plan uses immutable migrations `0037`, `0038`, and `0039`.

---

## Phase 1: Typed LoopMessage SDK and provider policy

### Task 1: Provider wire contract

**Files:**
- Create: `ffl/communications/loopmessage_contract.py`
- Create: `tests/ffl/test_loopmessage_contract.py`

**Interfaces:**
- Produces: `SendMessageRequest.to_payload() -> dict[str, Any]`
- Produces: `PresenceRequest.to_payload() -> dict[str, Any]`
- Produces: `WebhookEnvelope.from_payload(payload: Mapping[str, Any]) -> WebhookEnvelope`
- Produces: `AudienceStatus`, `SenderDetails`, and `OptInUrl` immutable response types
- Consumes: no Fortune database or role types

- [ ] **Step 1: Write failing contract tests**

```python
def test_send_request_forces_whatsapp_and_bounds_media():
    request = SendMessageRequest(
        contact="+15550000001", sender="sender-1", text="Crop update",
        attachments=("https://media.example/photo.jpg",),
        reply_to_id="message-1", passthrough="ffl:opaque-1",
    )
    assert request.to_payload() == {
        "contact": "+15550000001", "sender": "sender-1",
        "channel": "whatsapp", "text": "Crop update",
        "attachments": ["https://media.example/photo.jpg"],
        "reply_to_id": "message-1", "passthrough": "ffl:opaque-1",
    }


def test_webhook_envelope_types_group_without_authorizing_it():
    envelope = WebhookEnvelope.from_payload({
        "event": "message_inbound", "webhook_id": "webhook-1",
        "message_id": "message-1", "contact": "+15550000001",
        "sender": "sender-1", "channel": "whatsapp", "text": "update",
        "message_type": "text", "group": {"id": "group-1"},
        "future_provider_field": {"kept": True},
    })
    assert envelope.group_present is True
    assert envelope.extra_fields == {"future_provider_field": {"kept": True}}
```

- [ ] **Step 2: Run the tests and verify the missing-module failure**

Run: `.venv/bin/pytest tests/ffl/test_loopmessage_contract.py -q`

Expected: FAIL during collection because `ffl.communications.loopmessage_contract` does not exist.

- [ ] **Step 3: Implement immutable, bounded contract types**

```python
@dataclass(frozen=True)
class SendMessageRequest:
    contact: str
    sender: str
    text: str = ""
    attachments: tuple[str, ...] = ()
    reply_to_id: str | None = None
    passthrough: str | None = None

    def to_payload(self) -> dict[str, Any]:
        contact = require_e164(self.contact)
        sender = require_identifier(self.sender, "sender")
        text = require_text(self.text, maximum=10_000)
        attachments = tuple(require_public_https_url(value) for value in self.attachments)
        if len(attachments) > 10 or (not text and not attachments):
            raise ValueError("LoopMessage message requires bounded content")
        payload: dict[str, Any] = {
            "contact": contact, "sender": sender, "channel": "whatsapp", "text": text,
        }
        if attachments:
            payload["attachments"] = list(attachments)
        if self.reply_to_id is not None:
            payload["reply_to_id"] = require_identifier(self.reply_to_id, "reply_to_id")
        if self.passthrough is not None:
            payload["passthrough"] = require_text(self.passthrough, maximum=1_000)
        return payload
```

Add equally bounded `VoiceMessageRequest`, `ReactionRequest`, and `PresenceRequest`; parse the documented webhook event/message fields into `WebhookEnvelope`; accept unknown keys only in `extra_fields`; validate speech text/metadata as untrusted source data; reject booleans where integers are required; and keep URL validation syntactic here so DNS/IP enforcement remains in the provider download boundary.

- [ ] **Step 4: Run focused contract tests**

Run: `.venv/bin/pytest tests/ffl/test_loopmessage_contract.py -q`

Expected: PASS for valid boundaries plus malformed identifier, contact, URL, reaction, presence, speech, attachment-count, and event-enum cases.

- [ ] **Step 5: Commit the provider contract**

```bash
git add ffl/communications/loopmessage_contract.py tests/ffl/test_loopmessage_contract.py
git commit -m "feat: type the LoopMessage WhatsApp contract"
```

### Task 2: Complete the safe HTTP client surface

**Files:**
- Modify: `ffl/communications/loopmessage_client.py`
- Modify: `tests/ffl/test_loopmessage_api_client.py`

**Interfaces:**
- Consumes: the request and response types from Task 1
- Produces: `send_message(request)`, `send_voice_message(request)`, `send_reaction(request)`, `send_presence(request)`, `generate_opt_in_url(parameter)`, `get_audience_status(contact)`, `get_sender_details(sender_id)`, and existing `get_message_status(message_id)`

- [ ] **Step 1: Add failing exact-wire tests**

```python
@pytest.mark.parametrize("method_name,path", [
    ("send_voice_message", "/api/v1/message/send/"),
    ("send_reaction", "/api/v1/message/send/"),
    ("send_presence", "/api/v1/message/show-typing/"),
])
def test_client_uses_documented_post_paths(method_name, path):
    observed = {}
    client = LoopMessageApiClient(
        "organization-key",
        request=lambda method, url, **kwargs: observed.update(
            method=method, url=url, kwargs=kwargs,
        ) or _response(200, {"success": True, "message_id": "message-1"}),
    )
    request = _request_for(method_name)
    getattr(client, method_name)(request)
    assert (observed["method"], observed["url"]) == ("POST", "https://a.loopmessage.com" + path)
```

Add separate assertions for raw `Authorization`, no redirects, exact WhatsApp body, GET paths, response enum parsing, 404 audience/status behavior, malformed JSON, provider 4xx rejection, and timeout/redirect/5xx indeterminacy.

- [ ] **Step 2: Prove the new methods are absent**

Run: `.venv/bin/pytest tests/ffl/test_loopmessage_api_client.py -q`

Expected: FAIL with missing client methods.

- [ ] **Step 3: Implement one shared transport boundary**

```python
def send_voice_message(self, request: VoiceMessageRequest) -> SendResult:
    return self._accepted_send(request.to_payload())

def send_reaction(self, request: ReactionRequest) -> SendResult:
    return self._accepted_send(request.to_payload())

def send_presence(self, request: PresenceRequest) -> bool:
    response = self._call("POST", "/api/v1/message/show-typing/", json=request.to_payload())
    return _successful_boolean_response(response, ambiguous=False)
```

Keep send acceptance parsing in one `_accepted_send` helper. Treat transport errors, redirects, 5xx, successful responses without required identifiers, and undecodable success bodies as `ProviderAmbiguousError` for irreversible sends. Presence is best effort and returns `False`; read-only lookups raise typed availability errors without provider prose.

- [ ] **Step 4: Run the complete client test file**

Run: `.venv/bin/pytest tests/ffl/test_loopmessage_api_client.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the HTTP client**

```bash
git add ffl/communications/loopmessage_client.py tests/ffl/test_loopmessage_api_client.py
git commit -m "feat: complete the safe LoopMessage client"
```

### Task 3: Project Fortune policy through the provider

**Files:**
- Modify: `ffl/communications/ports.py`
- Modify: `ffl/communications/loopmessage.py`
- Modify: `ffl/communications/fake.py`
- Modify: `tests/ffl/test_loopmessage_whatsapp_contract.py`
- Modify: `tests/ffl/test_loopmessage_direct_takeover.py`

**Interfaces:**
- Produces provider-neutral methods `send_message(..., attachments=(), reply_to_id=None)`, `send_voice_message(...)`, `send_reaction(...)`, `send_presence(...)`, `get_audience_status(...)`, and `get_sender_details(...)`
- Preserves existing `SendResult`, `MessageStatus`, `AttachmentContent`, and injected fake behavior

- [ ] **Step 1: Add failing provider-policy tests**

```python
def test_provider_ignores_call_site_sender_and_forces_configured_sender():
    client = RecordingLoopMessageClient()
    provider = proven_provider(api_client=client)
    provider.send_message(
        "+15550000001", "update", "attacker-selected-sender", "opaque-1",
        attachments=("https://media.example/photo.jpg",), reply_to_id="message-1",
    )
    assert client.requests[0].sender == "fortune-sender"
    assert client.requests[0].to_payload()["channel"] == "whatsapp"


def test_group_payload_is_typed_but_rejected_before_domain_normalization():
    with pytest.raises(ValueError, match="group"):
        proven_provider().normalize_webhook(_payload(group={"id": "group-1"}))
```

Also prove wrong/missing sender, supplied non-WhatsApp channel, invalid contact, invalid media, unavailable capability proof, and caller-selected sender make zero client calls. Prove reactions never yield `intent`, delivery events never imply work completion, and missing channel remains accepted only under the existing reviewed sandbox proof.

- [ ] **Step 2: Run provider tests and verify signature/behavior failures**

Run: `.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py -q`

Expected: FAIL because the provider-neutral operations and typed envelope projection are incomplete.

- [ ] **Step 3: Implement the policy adapter and fake**

```python
def send_message(
    self, contact: str, text: str, sender: Optional[str], passthrough: str,
    *, attachments: tuple[str, ...] = (), reply_to_id: Optional[str] = None,
) -> SendResult:
    self._require_transport()
    request = SendMessageRequest(
        contact=contact, sender=self.sender_id or "", text=text,
        attachments=attachments, reply_to_id=reply_to_id,
        passthrough=_outbound_passthrough(passthrough),
    )
    return self._api_client().send_message(request)
```

Build every outbound request with `self.sender_id`; expose sender/audience lookups as evidence only; use `WebhookEnvelope.from_payload` before constructing `NormalizedInboundEvent`; copy only bounded known fields into the normalized envelope; leave `raw` for the sealed receipt; and keep group processing rejected. Update `FakeLoopMessageProvider` to record all new calls without changing its safe default behavior.

- [ ] **Step 4: Run provider, ingress, command, and outbox regressions**

Run: `.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py tests/ffl/test_communications_commands.py tests/ffl/test_communications_outbox.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the provider projection**

```bash
git add ffl/communications/ports.py ffl/communications/loopmessage.py ffl/communications/fake.py tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py
git commit -m "feat: enforce Fortune policy on LoopMessage operations"
```

### Task 4: Complete webhook lifecycle handling and operational evidence

**Files:**
- Create: `db/postgres/0037_agro_communication_provider_health.sql`
- Modify: `db/postgres/README.md`
- Modify: `ffl/communications/service.py`
- Modify: `ffl/communications/outbox.py`
- Modify: `ffl/communications/persistence.py`
- Modify: `ffl/communications/readiness.py`
- Modify: `ffl/communications/worker.py`
- Modify: `tests/ffl/test_communications.py`
- Modify: `tests/ffl/test_communications_readiness.py`

**Interfaces:**
- Consumes: normalized lifecycle events and read-only provider health from Tasks 1-3
- Preserves: existing idempotent lifecycle reconciliation by provider message ID through the typed contract
- Produces: a redacted `communication_provider_health` snapshot refreshed by the private worker
- Produces: readiness booleans/enums without sender IDs, contacts, URLs, or provider prose

- [ ] **Step 1: Add failing lifecycle and redaction tests**

```python
@pytest.mark.parametrize("event,expected", [
    ("message_scheduled", "scheduled"),
    ("message_delivered", "delivered"),
    ("message_failed", "failed"),
    ("unknown", "unknown"),
])
def test_lifecycle_callback_reconciles_once_without_domain_side_effects(
    communication_context, event, expected,
):
    _receive_lifecycle(communication_context, event=event, message_id="provider-message-1")
    _receive_lifecycle(communication_context, event=event, message_id="provider-message-1")
    assert communication_context.dispatch_status() == expected
    assert communication_context.candidate_count() == 0


def test_readiness_returns_only_content_free_provider_evidence():
    report = whatsapp_readiness(proven_readiness_config(
        sender_found=True, sender_active=True, whatsapp_state="degradation",
    ))
    assert report["provider"] == {
        "sender_found": True, "sender_active": True,
        "whatsapp_state": "degradation",
    }
    assert "sender_id" not in repr(report)
```

Add tests for an uncorrelated lifecycle callback remaining review-only, `error_code` never becoming prose, status callbacks not closing work, duplicate `webhook_id`, future fields staying sealed, and audience status not activating consent or endpoint verification.

- [ ] **Step 2: Run the focused tests and verify failures**

Run: `.venv/bin/pytest tests/ffl/test_communications.py tests/ffl/test_communications_readiness.py -q`

Expected: FAIL because provider health evidence is not yet captured and the typed lifecycle projection is incomplete.

- [ ] **Step 3: Implement lifecycle reconciliation and redacted health**

```python
def refresh_provider_health(conn, provider) -> bool:
    try:
        details = provider.get_sender_details(provider.sender_id)
    except Exception:
        persistence.record_provider_health(
            conn, provider.name, sender_found=False, sender_active=False,
            whatsapp_state="unknown",
        )
        return False
    persistence.record_provider_health(
        conn, provider.name, sender_found=True,
        sender_active=details.active,
        whatsapp_state=details.whatsapp_state,
    )
    return True
```

Add `communication_provider_health` to migration `0037` and the SQLite schema with only `provider`, `sender_found`, `sender_active`, `whatsapp_state`, and `checked_at`. Preserve the current callback correlation and conditional state transitions while replacing raw-payload indexing with typed envelope fields. Fetch sender details only in the private worker; reduce the result to booleans and `active|degradation|outage|unknown`; and never persist the sender ID or raw provider response.

- [ ] **Step 4: Run communications regression tests**

Run: `.venv/bin/pytest tests/ffl/test_communications.py tests/ffl/test_communications_readiness.py tests/ffl/test_communications_readiness_route.py -q`

Expected: PASS.

- [ ] **Step 5: Commit lifecycle and readiness support**

```bash
git add db/postgres/0037_agro_communication_provider_health.sql db/postgres/README.md ffl/communications/service.py ffl/communications/outbox.py ffl/communications/persistence.py ffl/communications/readiness.py ffl/communications/worker.py tests/ffl/test_communications.py tests/ffl/test_communications_readiness.py
git commit -m "feat: reconcile LoopMessage lifecycle evidence"
```

---

## Phase 2: Governed multimodal interpretation

### Task 5: Define the no-tool interpretation port and validator

**Files:**
- Create: `ffl/communications/communication_interpreter.py`
- Create: `tests/ffl/test_communication_interpreter.py`

**Interfaces:**
- Produces: `InterpretationEvidence`, `InterpretationRequest`, `InterpretationDraft`, `InterpretationResult`
- Produces: `CommunicationInterpreter.interpret(request) -> InterpretationResult | None`
- Produces: `validate_interpretation(payload, request) -> InterpretationDraft`
- Consumes: opaque evidence IDs, bounded source text/transcript retained for
  Fortune human review, and ephemeral retained image/audio bytes; never
  provider URLs or identities. The media-only v1 Gemini adapter never sends
  source text or transcripts across its provider boundary.

- [ ] **Step 1: Write failing schema and authority tests**

```python
def test_validated_draft_requires_citation_for_every_proposed_field():
    request = InterpretationRequest(
        event_id="event-1", allocation_id="allocation-1", actor_role="farmer",
        source_text="Leaves have spots and I need a callback",
        evidence=(InterpretationEvidence("evidence-1", "image/jpeg", b"fake-image"),),
    )
    draft = validate_interpretation({
        "summary": "Leaf spots reported; callback requested",
        "condition": "watch", "problem_type": "reported_leaf_spots",
        "support_requested": True,
        "citations": {
            "condition": ["event-1"], "problem_type": ["event-1", "evidence-1"],
            "support_requested": ["event-1"], "summary": ["event-1"],
        },
        "uncertainties": ["No diagnosis was made"],
    }, request)
    assert draft.condition == "watch"
    assert draft.requires_sender_confirmation is True
    assert draft.requires_admin_publication is True


def test_model_confidence_cannot_change_authority():
    payload = valid_payload(confidence=1.0, requires_admin_publication=False)
    with pytest.raises(ValueError, match="authority"):
        validate_interpretation(payload, request_fixture())
```

Add cases for absent citations, unavailable evidence references, unknown enums, invented allocation/person fields, diagnosis/treatment language, oversized summaries, prompt-injection strings, NaN/numeric coercion, malformed source data, and self-owned communication preferences being the only separately confirmable low-risk mutation class.

- [ ] **Step 2: Verify the port does not exist yet**

Run: `.venv/bin/pytest tests/ffl/test_communication_interpreter.py -q`

Expected: FAIL during collection.

- [ ] **Step 3: Implement immutable types and strict validation**

```python
@dataclass(frozen=True)
class InterpretationDraft:
    summary: str
    crop_stage: str | None
    work_change: str | None
    condition: Literal["on_track", "watch", "urgent", "unknown"]
    problem_type: str | None
    work_status: Literal["not_reported", "started", "completed", "blocked"]
    support_requested: bool
    citations: Mapping[str, tuple[str, ...]]
    uncertainties: tuple[str, ...]
    requires_sender_confirmation: bool = True
    requires_admin_publication: bool = True


@dataclass(frozen=True)
class InterpretationEvidence:
    evidence_id: str
    media_type: str
    content: bytes = field(repr=False)


class CommunicationInterpreter(Protocol):
    @property
    def enabled(self) -> bool: ...

    @property
    def version(self) -> str: ...

    def interpret(self, request: InterpretationRequest) -> InterpretationResult | None: ...
```

Use exact enums and maximum lengths, allow at most three retained evidence items of at most 3 MiB each, require citations to be a subset of the request's event/evidence IDs, reject any extra output keys, and construct authority booleans in code rather than trusting model output. Evidence bytes are ephemeral request data and must never appear in `repr`, JSON persistence, logs, digests other than their SHA-256, or exception text.

- [ ] **Step 4: Run validator tests**

Run: `.venv/bin/pytest tests/ffl/test_communication_interpreter.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the interpretation boundary**

```bash
git add ffl/communications/communication_interpreter.py tests/ffl/test_communication_interpreter.py
git commit -m "feat: define governed communication interpretations"
```

### Task 6: Add the bounded Gemini adapter

**Files:**
- Create: `ffl/communications/gemini_communication_interpreter.py`
- Create: `tests/ffl/test_gemini_communication_interpreter.py`
- Modify: `ffl/services/gemini_structured.py`
- Modify: `tests/ffl/test_gemini_structured.py`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `CommunicationInterpreter` port and a new `ffl.services.gemini_structured.structured_multimodal_output`
- Produces: `GeminiCommunicationInterpreter(environment=None)` with version `gemini:<model>:communication-v1`
- Configuration: `FFL_COMMUNICATION_INTERPRETER_ENABLED=false`, existing `GEMINI_API_KEY`, existing `FFL_GEMINI_MODEL`
- Media-only v1: source text and transcripts remain in Fortune for review but
  never cross the Gemini boundary. A request with no retained image/audio
  evidence returns `None` without a model call.

- [ ] **Step 1: Add failing privacy and failure tests**

```python
def test_adapter_sends_only_purpose_limited_evidence(monkeypatch):
    captured = {}
    monkeypatch.setattr(gemini_structured, "structured_multimodal_output", lambda **kwargs: (
        captured.update(kwargs) or valid_model_payload(), "gemini-test",
    ))
    result = GeminiCommunicationInterpreter(
        environment={"FFL_COMMUNICATION_INTERPRETER_ENABLED": "true", "GEMINI_API_KEY": "test"},
    ).interpret(request_fixture())
    assert result is not None
    assert "private-source-value" not in captured["prompt"]
    assert "private-transcript-value" not in captured["prompt"]
    assert "may infer only from inline media" in captured["prompt"].lower()
```

Add tests proving the HTTP body contains `store: false`, one fixed text input plus bounded inline `image`/`audio` inputs with base64 data and MIME type, and a JSON response format. Prove adversarial source/transcript values do not change the captured request or appear in its prompt/body/base64 data; text-only requests, disabled/uncredentialed adapters, malformed/refused/unavailable responses return `None`; and version/model are recorded. The exact request follows Google's Interactions API [file-input](https://ai.google.dev/gemini-api/docs/file-input-methods) and [API reference](https://ai.google.dev/api/interactions-api) contracts.

- [ ] **Step 2: Run the adapter tests and verify the missing-module failure**

Run: `.venv/bin/pytest tests/ffl/test_gemini_communication_interpreter.py -q`

Expected: FAIL during collection.

- [ ] **Step 3: Implement the adapter over the existing structured boundary**

```python
def interpret(self, request: InterpretationRequest) -> InterpretationResult | None:
    if not self.enabled:
        return None
    payload, model = gemini_structured.structured_multimodal_output(
        prompt=_prompt(request), schema_name="communication_observation_v1",
        schema=INTERPRETATION_SCHEMA,
        media=tuple(
            gemini_structured.InlineMedia(item.media_type, item.content)
            for item in request.evidence
        ),
        environment=self.environment,
    )
    if payload is None or model is None:
        return None
    try:
        draft = validate_interpretation(payload, request)
    except ValueError:
        return None
    return InterpretationResult(draft=draft, model=model, adapter_version="communication-v1")
```

Implement `structured_multimodal_output` as a stateless `POST /v1beta/interactions` with `store: false`, a fixed-instruction text input followed by inline `{type: image|audio, data: base64, mime_type}` inputs, no tools, and a text JSON-schema response format. The prompt contains only fixed instructions, media type plus opaque event/evidence/allocation IDs, and the finite actor role. It says Gemini may infer only from inline media and must use unknown/uncertainty otherwise. Never send source text, transcripts, excerpts, redactions, or derived prose. Load bytes from Fortune's retained evidence store for this single call; do not give Gemini provider URLs, Files API uploads, persistent interaction IDs, or tools.

- [ ] **Step 4: Run adapter and shared Gemini tests**

Run: `.venv/bin/pytest tests/ffl/test_gemini_communication_interpreter.py tests/ffl/test_gemini_structured.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the adapter and dark configuration**

```bash
git add ffl/communications/gemini_communication_interpreter.py tests/ffl/test_gemini_communication_interpreter.py ffl/services/gemini_structured.py tests/ffl/test_gemini_structured.py .env.example
git commit -m "feat: add dark communication interpretation adapter"
```

### Task 7: Persist replay-safe interpretation jobs and run them after evidence retention

**Files:**
- Create: `db/postgres/0038_agro_communication_interpretations.sql`
- Modify: `db/postgres/README.md`
- Modify: `ffl/communications/persistence.py`
- Modify: `ffl/communications/inbound.py`
- Modify: `ffl/communications/service.py`
- Modify: `ffl/communications/worker.py`
- Create: `tests/ffl/test_communication_interpretation_worker.py`

**Interfaces:**
- Produces: `create_interpretation_job(conn, event_id, interaction_run_id, reflection_id, profile_id, endpoint_id, allocation_id, actor_person_id)` where interaction/reflection may be absent only for an unprompted uniquely scoped observation
- Produces: `process_pending_interpretations(conn, provider, receipt_key, interpreter) -> dict[str, int]`
- Stores: one job per event, opaque evidence references, digests, validated draft JSON, finite status, and model/adapter version
- Consumes: retained image/audio evidence links, encrypted receipt, current
  endpoint resolution, and the Task 5 interpreter port. Bounded source text
  and transcripts remain Fortune human-review evidence only.

- [ ] **Step 1: Write failing persistence and worker tests**

```python
def test_interpreter_runs_once_only_after_all_media_is_retained(interpretation_context):
    interpretation_context.receive_photo_update()
    assert process_pending_interpretations(
        interpretation_context.conn, interpretation_context.provider,
        "receipt-key", interpretation_context.interpreter,
    ) == {"drafted": 0, "review_required": 0, "waiting_for_evidence": 1}
    interpretation_context.retain_media()
    assert process_pending_interpretations(
        interpretation_context.conn, interpretation_context.provider,
        "receipt-key", interpretation_context.interpreter,
    ) == {"drafted": 1, "review_required": 0, "waiting_for_evidence": 0}
    assert interpretation_context.interpreter.calls == 1


def test_retained_media_interpretation_never_creates_a_canonical_candidate_by_itself(interpretation_context):
    interpretation_context.receive_photo_update()
    interpretation_context.retain_media()
    process_pending_interpretations(
        interpretation_context.conn, interpretation_context.provider,
        "receipt-key", interpretation_context.interpreter,
    )
    assert interpretation_context.interpretation_status() == "awaiting_confirmation"
    assert interpretation_context.candidate_count() == 0
    assert interpretation_context.canonical_signal_count() == 0


def test_text_only_event_requires_human_review_without_an_interpreter_call(interpretation_context):
    interpretation_context.receive_text_update()
    assert process_pending_interpretations(
        interpretation_context.conn, interpretation_context.provider,
        "receipt-key", interpretation_context.interpreter,
    ) == {"drafted": 0, "review_required": 1, "waiting_for_evidence": 0}
    assert interpretation_context.interpretation_status() == "review_required"
    assert interpretation_context.interpreter.calls == 0
```

Add tests for text-only and transcript-only `review_required`/zero-call behavior,
unknown endpoint, stale membership, stale allocation scope, ambiguous context,
missing/failed evidence, malformed model output, retry/replay, changed
interpreter version, encrypted receipt failure, and content-free worker metrics.
Add a PostgreSQL-to-SQLite migration execution test following existing
communications migration tests.

- [ ] **Step 2: Run the new worker tests and verify missing schema/functions**

Run: `.venv/bin/pytest tests/ffl/test_communication_interpretation_worker.py -q`

Expected: FAIL because interpretation persistence and worker orchestration do not exist.

- [ ] **Step 3: Add the append-safe interpretation schema**

```sql
CREATE TABLE agro_communication_interpretations (
    id uuid PRIMARY KEY,
    event_id uuid NOT NULL UNIQUE REFERENCES agro_communication_events(id),
    interaction_run_id uuid REFERENCES agro_communication_interaction_runs(id),
    reflection_id uuid REFERENCES agro_communication_farm_reflections(id),
    profile_id uuid NOT NULL REFERENCES agro_communication_profiles(id),
    endpoint_id uuid NOT NULL REFERENCES agro_communication_endpoints(id),
    allocation_id uuid NOT NULL REFERENCES agro_crop_allocations(id),
    actor_person_id uuid NOT NULL REFERENCES agro_people(id),
    interpreter_version text,
    evidence_digest text,
    input_digest text,
    output_digest text,
    draft_json jsonb,
    status text NOT NULL CHECK (status IN (
        'pending', 'waiting_for_evidence', 'awaiting_confirmation',
        'review_required', 'confirmed', 'declined', 'submitted'
    )),
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    CHECK ((status = 'awaiting_confirmation' AND draft_json IS NOT NULL)
        OR status <> 'awaiting_confirmation')
);
```

Mirror the table and immutable-capture triggers in `create_communications_schema`; add conditional claim/update helpers so only `pending|waiting_for_evidence` jobs run and a completed digest/version pair cannot run twice. `draft_json` may contain only the validated typed draft and opaque citations.

- [ ] **Step 4: Queue and process jobs in the private worker**

```python
def process_pending_interpretations(conn, provider, receipt_key, interpreter):
    counts = {"drafted": 0, "review_required": 0, "waiting_for_evidence": 0}
    if not interpreter.enabled:
        return counts
    for job in persistence.pending_interpretation_jobs(conn):
        claim = persistence.claim_interpretation_job(conn, job["id"])
        if claim is None:
            continue
        outcome = _interpret_claimed_job(conn, provider, receipt_key, interpreter, job, claim)
        counts[outcome] += 1
    return counts
```

Queue only a currently resolved farmer/field-worker observation: either an exact daily-reflection interaction or an unprompted event for which current Fortune relationships resolve exactly one active allocation. Store exact interaction/reflection references when present, but do not create or link a `communication_candidates` row yet. Only retained image/audio evidence is eligible for Gemini interpretation; source text and transcripts remain bounded human-review evidence and a text-only event becomes `review_required` with zero interpreter calls. Multiple possible allocations, an admin media message without exact interaction context, or a stale relationship remains human context review. Run interpretation after `process_pending_communication_media`; inject the interpreter into `run_once` for tests and otherwise construct the configured Gemini adapter. When its feature flag is false, leave jobs pending without a claim or model call. When enabled, decrypt the original receipt only inside this worker call; load retained evidence by opaque ID; re-run active portal membership, endpoint verification, role, relationship, and allocation checks immediately before the model boundary; store digests and typed draft; and convert any missing prerequisite/model failure into `review_required`, never an empty draft.

- [ ] **Step 5: Run migration, worker, media, and replay tests**

Run: `.venv/bin/pytest tests/ffl/test_communication_interpretation_worker.py tests/ffl/test_communications.py -q`

Expected: PASS.

- [ ] **Step 6: Commit replay-safe interpretation jobs**

```bash
git add db/postgres/0038_agro_communication_interpretations.sql db/postgres/README.md ffl/communications/persistence.py ffl/communications/inbound.py ffl/communications/service.py ffl/communications/worker.py tests/ffl/test_communication_interpretation_worker.py
git commit -m "feat: process governed communication interpretations"
```

### Task 8: Require sender confirmation before creating an admin-review candidate

**Files:**
- Create: `db/postgres/0039_agro_communication_interpretation_confirmations.sql`
- Modify: `db/postgres/README.md`
- Modify: `ffl/communications/persistence.py`
- Modify: `ffl/communications/inbound.py`
- Modify: `ffl/communications/service.py`
- Modify: `ffl/communications/worker.py`
- Create: `tests/ffl/test_communication_interpretation_confirmation.py`

**Interfaces:**
- Produces: `dispatch_interpretation_confirmations(conn, provider) -> dict[str, int]`
- Produces: `resolve_interpretation_confirmation(conn, endpoint_id, context_token_hash, intent) -> outcome`
- Consumes: exactly one `awaiting_confirmation` interpretation for the currently verified endpoint
- Produces: an existing `communication_candidates` review row only after confirmation and current RBAC/scope revalidation

- [ ] **Step 1: Add failing confirmation state-machine tests**

```python
def test_exact_yes_submits_review_candidate_but_not_farm_truth(confirmation_context):
    confirmation_context.interpret_and_dispatch_confirmation()
    confirmation_context.reply("yes", echo_confirmation_passthrough=True)
    assert confirmation_context.interpretation_status() == "submitted"
    assert confirmation_context.candidate_status() == "review"
    assert confirmation_context.canonical_signal_count() == 0


def test_ambiguous_confirmation_send_is_not_retried(confirmation_context):
    confirmation_context.provider.ambiguous_after_accept = True
    assert dispatch_interpretation_confirmations(
        confirmation_context.conn, confirmation_context.provider,
    ) == {"accepted": 0, "failed": 0, "unknown": 1}
    assert dispatch_interpretation_confirmations(
        confirmation_context.conn, confirmation_context.provider,
    ) == {"accepted": 0, "failed": 0, "unknown": 0}
    assert len(confirmation_context.provider.sent) == 1
```

Add cases for decline, reaction, non-exact text, multiple open drafts, wrong endpoint, stale role/scope after draft, replayed confirmation, high model confidence, and admin acceptance using the existing `accept_candidate` audited canonical path.

- [ ] **Step 2: Run the confirmation tests and verify missing state transitions**

Run: `.venv/bin/pytest tests/ffl/test_communication_interpretation_confirmation.py -q`

Expected: FAIL because the confirmation outbox and routing do not exist.

- [ ] **Step 3: Add a single-attempt confirmation outbox**

```sql
CREATE TABLE agro_communication_interpretation_confirmations (
    interpretation_id uuid PRIMARY KEY REFERENCES agro_communication_interpretations(id),
    provider_message_id text UNIQUE,
    status text NOT NULL CHECK (status IN (
        'pending', 'dispatching', 'accepted', 'failed', 'unknown', 'confirmed', 'declined'
    )),
    final_send_reserved_at timestamptz,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL
);
```

Mirror it in SQLite. Claim `pending -> dispatching`, atomically reserve the final send, render a bounded confirmation from the validated draft, and call ordinary `provider.send_message` with an opaque digest passthrough. Any unclassified exception after reservation becomes `unknown` and is never retried.

- [ ] **Step 4: Route exact confirmation and create the review candidate**

```python
if intent in {"confirm", "decline"}:
    interpretation = persistence.single_open_interpretation(
        conn, endpoint["id"], event.get("_ffl_context_token_hash"),
    )
    if interpretation is not None:
        return resolve_interpretation_confirmation(
            conn, interpretation, endpoint, intent, current_resolution,
        )
```

Prefer the one-way digest of an echoed opaque passthrough token. Permit the endpoint-only fallback only when exactly one accepted confirmation is open; do not infer ordinary-reply correlation from LoopMessage's reaction-only `message_id` behavior or an unproven `thread_id` mapping. On `confirm`, revalidate current profile, role, relationship, and allocation, then create a normal `communication_candidates` row whose draft contains the validated fields, citations, interpretation ID/version, sender-confirmed timestamp, and no raw source. If the interpretation belongs to a daily reflection, call the existing `capture_reflection_candidate` only after that candidate exists. On `decline`, close without a candidate or reflection-event link. Reactions remain review-only and cannot confirm.

- [ ] **Step 5: Run confirmation, candidate, and role-matrix tests**

Run: `.venv/bin/pytest tests/ffl/test_communication_interpretation_confirmation.py tests/ffl/test_communications.py tests/ffl/test_communications_identity.py -q`

Expected: PASS.

- [ ] **Step 6: Commit sender confirmation**

```bash
git add db/postgres/0039_agro_communication_interpretation_confirmations.sql db/postgres/README.md ffl/communications/persistence.py ffl/communications/inbound.py ffl/communications/service.py ffl/communications/worker.py tests/ffl/test_communication_interpretation_confirmation.py
git commit -m "feat: confirm AI drafts before review submission"
```

---

## Phase 3: Gated Fortune-owned prompts and cohesive operations

### Task 9: Send workflow prompts as proven ordinary WhatsApp messages

**Files:**
- Modify: `ffl/communications/loopmessage.py`
- Modify: `ffl/communications/outbox.py`
- Modify: `ffl/communications/readiness.py`
- Modify: `ffl/communications/worker.py`
- Modify: `.env.example`
- Modify: `tests/ffl/test_communications_outbox.py`
- Modify: `tests/ffl/test_communications_workflows.py`
- Modify: `tests/ffl/test_communications_readiness.py`

**Interfaces:**
- Produces: `LoopMessageProvider.ordinary_workflow_transport_enabled`
- Configuration: `FFL_LOOPMESSAGE_ORDINARY_PROACTIVE_PROOF=` and `FFL_LOOPMESSAGE_ORDINARY_PROACTIVE_PROOF_REF=`
- Consumes: existing immutable workflow versions, exact endpoint/allocation targets, scoped consent, quiet hours, frequency caps, and final-send gate
- Uses: ordinary `send_message`; never provider campaign/template endpoints

- [ ] **Step 1: Write failing gating and dispatch tests**

```python
def test_real_provider_suppresses_workflow_without_ordinary_send_proof(dispatch_context):
    provider = proven_provider(ordinary_proactive_proof=None)
    result = dispatch_ready_interaction(
        dispatch_context.conn, provider, dispatch_context.run.interaction_run_id,
        dispatch_context.now, context_token=dispatch_context.run.context_token,
    )
    assert result.reason == "ordinary_workflow_transport_not_enabled"
    assert provider.api_client.requests == []


def test_proven_workflow_uses_ordinary_send_and_exact_internal_copy(dispatch_context):
    provider = proven_provider(
        ordinary_proactive_proof="conversation-window-proven",
        ordinary_proactive_proof_ref="reviewed-proof-1",
    )
    result = dispatch_ready_interaction(
        dispatch_context.conn, provider, dispatch_context.run.interaction_run_id,
        dispatch_context.now, context_token=dispatch_context.run.context_token,
    )
    assert result.status == "dispatched"
    assert provider.api_client.requests[0].to_payload()["text"] == "Weekly check-in"
```

Add tests that consent revocation, quiet hours, paused workflow, stale role/allocation, absent or older-than-ten-minutes sender health, sender outage, final-gate races, frequency caps, and ambiguous responses suppress or become unknown without a resend. Prove the provider campaign URL is never called.

- [ ] **Step 2: Run outbox/workflow tests and verify the gated failure**

Run: `.venv/bin/pytest tests/ffl/test_communications_outbox.py tests/ffl/test_communications_workflows.py tests/ffl/test_communications_readiness.py -q`

Expected: FAIL because real LoopMessage workflow transport is still hard-disabled.

- [ ] **Step 3: Implement the explicit ordinary-send proof gate**

```python
@property
def ordinary_workflow_transport_enabled(self) -> bool:
    return bool(
        self.whatsapp_transport_enabled
        and self.ordinary_proactive_proof == "conversation-window-proven"
        and self.ordinary_proactive_proof_ref
    )
```

Load the two new environment values in `from_environment`. In `_dispatch_details`, require this property for real LoopMessage while preserving the fake provider's explicit test capability. Re-render only the stored published internal template body with the existing finite parameter map; reject unresolved braces, control characters, or a body above 2,000 characters. Immediately before the irreversible call, repeat all mutable policy checks and require a provider-health snapshot no older than ten minutes with sender active and WhatsApp state `active`; then use `provider.send_message` and retain the current final-send reservation and ambiguity semantics.

- [ ] **Step 4: Run workflow, campaign, worker, and readiness regressions**

Run: `.venv/bin/pytest tests/ffl/test_communications_outbox.py tests/ffl/test_communications_workflows.py tests/ffl/test_communications_interactions.py tests/ffl/test_communications_readiness.py tests/ffl/test_communications.py -q`

Expected: PASS.

- [ ] **Step 5: Commit gated ordinary-message workflows**

```bash
git add ffl/communications/loopmessage.py ffl/communications/outbox.py ffl/communications/readiness.py ffl/communications/worker.py .env.example tests/ffl/test_communications_outbox.py tests/ffl/test_communications_workflows.py tests/ffl/test_communications_readiness.py
git commit -m "feat: gate Fortune WhatsApp workflow sends"
```

### Task 10: Align documentation and prove the complete dark-to-canary path

**Files:**
- Modify: `docs/ffl/LOOPMESSAGE-WHATSAPP-CONTRACT.md`
- Modify: `docs/ffl/LOOPMESSAGE-RUNBOOK.md`
- Modify: `docs/ffl/LOOPMESSAGE-DIRECT-TAKEOVER.md`
- Modify: `docs/ffl/WHATSAPP-READINESS.md`
- Modify: `docs/ffl/prds/PRD-07-field-communications-whatsapp.md`
- Modify: `docs/ffl/DATA-FOUNDATION.md`
- Modify: `docs/ffl/README.md` only after reconciling the parallel user's existing edits
- Modify: `tests/ffl/test_loopmessage_direct_takeover.py`

**Interfaces:**
- Documents: implemented, source-tested, sandbox-proven, deployed, and live-canary states as separate facts
- Proves: direct text, photo, voice, reaction, lifecycle, interpretation, confirmation, admin review, and gated daily/weekly prompt behavior
- Does not deploy, configure secrets, enroll contacts, or enable traffic

- [ ] **Step 1: Add one failing end-to-end dark-path test**

```python
def test_verified_farmer_multimodal_update_requires_admin_publication(pilot):
    pilot.receive_photo_and_voice_update_with_provider_speech()
    pilot.run_worker_until_idle()
    assert pilot.interpretation_status() == "awaiting_confirmation"
    pilot.reply_yes()
    pilot.run_worker_until_idle()
    assert pilot.candidate_status() == "review"
    assert pilot.farm_truth_updates() == []
    assert pilot.content_free_metrics() == {
        "receipts_processed": 2,
        "media_retained": 2,
        "interpretations_drafted": 1,
        "interpretations_submitted": 1,
    }
    pilot.admin_publish_reflection(condition="watch")
    assert pilot.reflection_timeline()["latest"] == {
        "condition": "watch", "reported_health_score": 55,
        "photo_count": 1, "voice_count": 1,
        "evidence_completeness_score": 100,
    }
```

Add an adjacent direct admin-question case proving the current finite read-command catalog returns a readable answer and never becomes a write. Use fake contacts, sender IDs, content, and credentials only.

- [ ] **Step 2: Run the end-to-end test and fix only integration breaks**

Run: `.venv/bin/pytest tests/ffl/test_loopmessage_direct_takeover.py -q`

Expected: PASS after connecting the already-tested components; if it fails, add the smallest failing focused test before changing production code.

- [ ] **Step 3: Update the operator and product documentation**

Record the exact API paths, environment variable names, content-free readiness fields, status semantics, interpretation/confirmation authority matrix, rollback order, and activation ladder. Mark all runtime capabilities as dark until deployment evidence exists. State explicitly that groups, automatic farm-truth writes, provider campaigns, and destructive provider APIs are off.

- [ ] **Step 4: Run static validation and the entire repository suite**

Run: `git diff --check`

Expected: no whitespace errors.

Run: `.venv/bin/pytest -q`

Expected: all tests pass with only previously documented warnings.

Run: `rg -n "Hermes|forwarded|auto.?publish|group sends enabled|campaigns/new" ffl tests docs/ffl .env.example`

Expected: no active Hermes forwarding path, no automatic publication claim, no enabled group-send claim, and no provider campaign call. Historical decision text may name excluded paths explicitly.

- [ ] **Step 5: Review the final diff for secret/content leakage**

Run: `git diff -- . ':!.env' ':!.env.local' | rg -n "Authorization.*[A-Za-z0-9]{24}|https://[^ ]+attachment|\+[0-9]{10,15}"`

Expected: no real credential, attachment URL, or production contact; fake test contacts are acceptable only under `tests/`.

- [ ] **Step 6: Commit documentation and integration proof**

```bash
git add docs/ffl/LOOPMESSAGE-WHATSAPP-CONTRACT.md docs/ffl/LOOPMESSAGE-RUNBOOK.md docs/ffl/LOOPMESSAGE-DIRECT-TAKEOVER.md docs/ffl/WHATSAPP-READINESS.md docs/ffl/prds/PRD-07-field-communications-whatsapp.md docs/ffl/DATA-FOUNDATION.md tests/ffl/test_loopmessage_direct_takeover.py
git commit -m "docs: complete Fortune WhatsApp operations guide"
```

Stage `docs/ffl/README.md` separately only after the coordinated edits have landed and a manual diff proves no contact/group content was overwritten.
