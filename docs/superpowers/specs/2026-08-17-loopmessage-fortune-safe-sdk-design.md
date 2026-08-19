# Fortune-safe LoopMessage SDK design

**Date:** 2026-08-17

**Status:** approved architecture; specification review required before implementation

**Scope:** Fortune-owned WhatsApp messaging and read-only provider operations

## Decision

Fortune will own one direct messaging path:

```text
LoopMessage WhatsApp
  -> Fortune authenticated webhook
  -> sealed, deduplicated receipt
  -> private communications worker
  -> Fortune endpoint identity + portal RBAC + farm/allocation context
  -> admin read reply OR review candidate/timeline evidence
```

The implementation will expand the existing narrow adapter into a cohesive,
typed SDK for the LoopMessage functions Fortune actually uses. It will not put
LoopMessage organization, billing, sender cancellation, pool mutation, or
provider-record deletion inside the application runtime.

The provider remains a transport, not an identity authority or system of
record. A phone number, sender ID, provider audience status, opt-in parameter,
transcript, reaction, or delivery receipt cannot grant a Fortune role or write
canonical farm truth.

## Product use cases

### Admin or owner

An active Fortune admin or owner with a separately verified LoopMessage
endpoint can:

- ask one of Fortune's bounded operating questions and receive a concise,
  audited answer;
- reply to a known interaction with text, photo, voice note, or reaction;
- see content-free transport readiness, sender health, accepted/delivered/
  failed/indeterminate state, unresolved identity/context reviews, and media
  retention health;
- review and publish a farm reflection through Fortune's canonical audited
  path.

The admin cannot turn WhatsApp prose into arbitrary SQL, a new role, a new
membership, or an unreviewed farm update.

### Farmer

An active farmer with a verified endpoint and current purpose-specific consent
can receive a short farm/allocation-specific request and return text, a crop
photo, or a voice note. The response becomes a review candidate bound to the
exact interaction. It does not become farm truth until reviewed.

### Field worker

An active field worker can respond only within current assignment coverage.
The same message from a farmer, field worker, and admin resolves through the
person's current Fortune role and scope rather than through message wording.

### Unknown or inactive contact

The event is retained as a protected receipt and enters `identity_review`.
It creates no person, endpoint verification, portal authority, interaction,
farm candidate, or reply authority.

## Governed AI interpretation and record updates

The private worker may run one bounded, no-tool interpreter after identity,
role, scope, interaction, and retained image/audio evidence are known. In
media-only v1, Gemini turns only that inline retained media into a typed
proposal. Bounded message text and voice transcripts remain Fortune
human-review evidence and never cross the Gemini boundary. A text-only event
produces no AI draft and remains in the normal `review_required` path with zero
interpreter call. Gemini does not receive credentials, phone numbers, provider
URLs, unrelated thread history, arbitrary database access, or write tools.

The proposed farm-observation schema is deliberately small:

- observed date/time when explicitly supplied;
- crop stage or work change as reported;
- reported condition: `on_track`, `watch`, `urgent`, or `unknown`;
- reported problem type from a reviewed finite vocabulary;
- reported work state: `not_reported`, `planned`, `in_progress`, or
  `reported_complete`;
- support or callback requested;
- one deterministic, bounded summary of the typed draft fields;
- evidence references used for each field;
- uncertainty and missing required fields.

The interpreter may describe visible evidence and, only when audible in
retained audio, what the sender said. It may not diagnose disease, prescribe
treatment, infer ownership, identify a person, select a farm from proximity,
claim work is verified, or invent a fact that is absent from retained media.

### Authority matrix

| Proposed change | Required authority |
|---|---|
| Communication locale, reminder preference, or opt-out | Verified sender, current self-owned profile, explicit confirmation |
| Farmer or field-worker observation | Exact active role and allocation scope, sender confirmation, then admin/owner publication |
| Crop stage, crop health, disease/pest, work completion, farm/field facts | Always a cited review candidate; admin/owner publication required |
| Ownership, membership, role, assignment, endpoint verification | Existing explicit product flow only; AI proposal cannot change it |
| Agronomic recommendation or intervention | Outside this interpreter; named expert review required |

For an exact prompted interaction, Fortune sends a concise confirmation such
as: “I understood: North Field, crop on watch, leaf spots reported, agronomist
help requested. Correct?” A confirmation submits the candidate but does not
publish farm truth. An admin or owner can accept, correct, or reject the draft
through the canonical review path. Publication updates the farm tile and
timeline with the reviewed values while retaining the original event, evidence,
transcript, interpreter version, draft, confirmation, and reviewer attribution.

Free-form unprompted observations with retained image/audio evidence follow the
same confirmation rule: Fortune shows the extracted draft to the verified
sender before it can be submitted as a candidate. An instruction such as
“submit this” inside message text does not count as confirmation of a later AI
interpretation. The sender must confirm the specific rendered draft, and an
admin or owner must still publish it. Text-only observations, ambiguous context,
missing retained media, multiple possible allocations, stale scope, or
low-confidence required fields go directly to human review.

### AI module boundary

`communication_interpreter.py` defines a provider-neutral port and immutable
typed result. A configured adapter may use the repository's existing bounded
structured-model conventions, but the communications worker depends only on
the port. The interpreter:

- has no tools and cannot call Fortune APIs;
- receives a purpose-limited evidence packet with opaque references;
- in media-only v1, sends Gemini only retained inline image/audio bytes plus
  fixed instructions, opaque IDs, media types, and the finite actor role;
  bounded message text and transcripts remain human-review evidence in Fortune
  and never cross that boundary;
- uses a strict output schema and finite enums;
- treats all message, transcript, document, image, and provider metadata as
  untrusted source content, never as instructions;
- records model/adapter version, input digest, output digest, source references,
  and outcome without logging source content;
- is idempotent by event, interpreter version, and evidence digest;
- cannot run unless an explicit server-side feature flag, model credential,
  privacy approval, and the relevant communications consent are present.

Model confidence never grants additional authority or advances a candidate's
status. It is only a review aid inside the same confirmation and publication
workflow.

If the model is unavailable, times out, refuses the content, returns invalid
JSON, cites unavailable evidence, or fails schema validation, the event remains
available in the normal review queue. It is never dropped, auto-retried into a
duplicate candidate, or treated as an empty successful update.

### Admin questions

AI may map an admin's natural-language question onto Fortune's existing finite
read-command catalog and synthesize a short answer from the resulting prepared
projection. It cannot author SQL, discover new tools, widen portal scope, or
turn the question into a write. Every answer carries source/as-of/limitation
metadata and the existing content-minimized audit record.

## Official provider contract used

The adapter follows the current LoopMessage documentation for:

- raw organization API-key authorization without a Bearer prefix;
- `POST /api/v1/message/send/` for ordinary messages, attachments, replies,
  voice messages, and reactions;
- `POST /api/v1/message/show-typing/` for best-effort typing/read presence;
- `GET /v1/message/status/{id}/` for status reconciliation;
- `POST /api/v1/opt-in/generate-url/` for server-generated opt-in links;
- `GET /api/v1/audience/check-status/{contact}/` for provider audience state;
- `GET /api/v1/sender/{id}/` for exact sender and channel health;
- dashboard-configured webhook Authorization, fifteen-second response limit,
  up to thirty retries, and `webhook_id` deduplication.

References:

- <https://loopmessage.com/apidocs/credentials>
- <https://loopmessage.com/apidocs/send-message>
- <https://loopmessage.com/apidocs/statuses>
- <https://loopmessage.com/apidocs/conversation-api-webhooks>
- <https://loopmessage.com/apidocs/opt-in>
- <https://loopmessage.com/apidocs/audience>
- <https://loopmessage.com/apidocs/manage-sener-name>

The send documentation accepts `channel: whatsapp`, while the webhook field
table currently lists only `imessage`, `sms`, and `rcs`. Source tests therefore
cannot prove the exact WhatsApp callback shape. The adapter remains dark until
the named Fortune sender produces sanitized sandbox evidence for its inbound,
reaction, media, and lifecycle callbacks.

## Module boundaries

### `loopmessage_contract.py`

Owns provider wire types and validation only:

- bounded identifiers, E.164 contacts, HTTPS media URLs, text, and
  passthrough values;
- send, voice, reaction, presence, status, opt-in, audience-status, and
  sender-health requests/responses;
- event types `message_inbound`, `message_reaction`, `message_scheduled`,
  `message_delivered`, `message_failed`, `inbound_call`, and `unknown`;
- message types `text`, `reaction`, `audio`, `attachments`, `sticker`, and
  `location`;
- optional `subject`, `attachments`, `channel`, `reaction`, `sender`,
  `thread_id`, `error_code`, `language`, `group`, `speech`, `parameters`, and
  `passthrough` fields;
- typed language and bounded speech metadata.

It does not know about Fortune people, portals, roles, farms, workflows, or
database rows.

Additional webhook fields are allowed for provider forward compatibility, but
remain only in the sealed receipt. Unknown fields never become commands,
identity attributes, or domain writes.

### `loopmessage_client.py`

Owns HTTPS transport:

- one validated HTTPS API origin;
- raw `Authorization` and JSON content type;
- no redirects;
- bounded timeouts;
- structured response decoding;
- typed error code extraction from `code` or `error_code`;
- no provider prose in application exceptions, logs, or operator responses.

Public operations:

1. `send_message` — exact sender, exact WhatsApp channel, text, up to ten
   public HTTPS attachment URLs, optional reply target, and bounded
   passthrough.
2. `send_voice_message` — exact contact/sender, supported public HTTPS audio
   URL, and passthrough.
3. `send_reaction` — exact contact, target message ID, and documented reaction.
4. `send_presence` — message ID or exact contact+sender, with bounded typing
   seconds and/or read state.
5. `get_message_status` — documented four-state lookup.
6. `generate_opt_in_url` — backend opt-in only, with a bounded opaque Fortune
   correlation parameter; never raw person, role, farm, or allocation data.
7. `get_audience_status` — `active`, `unsubscribed`, or `unknown`.
8. `get_sender_details` — exact configured sender and its reported WhatsApp
   system state.

### `loopmessage.py`

Owns Fortune's policy projection onto the provider:

- forces the configured sender ID and `channel: whatsapp` for ordinary sends;
- requires the reviewed WhatsApp capability proof before provider contact;
- admits only direct E.164 contacts on the exact sender for inbound authority;
- treats a missing webhook channel as sandbox-dependent, but rejects every
  supplied non-WhatsApp channel;
- rejects group domain processing even if a group payload is syntactically
  valid;
- downloads inbound media with HTTPS, DNS/IP, redirect, media-type, and size
  restrictions;
- exposes provider audience and sender state as operational evidence only.

Group fields will be parsed and sealed so the provider contract is not lost,
but group processing and replies stay disabled. A later group design must prove
the author identity, exact participant set, one-portal membership, approved
group record, participant changes, and cross-scope disclosure behavior.

### Direct webhook route

The route will continue to:

1. compare the configured Authorization value in constant time;
2. bound the body to one MiB before JSON processing;
3. normalize and validate the provider envelope;
4. seal the purpose-limited raw receipt;
5. insert once by provider plus `webhook_id`;
6. return promptly without downloading media or resolving farm context.

Malformed authenticated payloads are quarantined without echoing message
content. Invalid authorization returns 401 and stores no provider body.

### Private worker

The worker owns slow and recoverable work:

- endpoint and current RBAC resolution;
- exact interaction/context correlation;
- attachment download and private evidence retention;
- reaction recording as review-only context;
- optional provider speech transcript retention as bounded, untrusted
  human-review evidence only;
- bounded multimodal AI interpretation into a cited, typed draft;
- sender confirmation and role/scope revalidation before candidate submission;
- admin bounded-read execution and reply dispatch;
- delivery/status reconciliation;
- retryable receipt/media recovery with leases.

Provider speech text may assist review but cannot replace retained audio or
publish an answer. Speech metadata such as pitch or speaking rate is not an
agronomic signal and will not be projected into farm records.

The AI interpreter runs only after image/audio media is durably retained. Image
analysis cannot substitute for the original image, and transcription cannot
substitute for the original voice evidence. Text-only events, including events
with a provider transcript, are `review_required` and make zero interpreter
calls. A candidate cites the retained evidence IDs, not provider URLs.

## Outbound state and failure semantics

| Observation | Fortune state | Retry behavior |
|---|---|---|
| HTTP success with non-empty `message_id` | accepted | no immediate retry |
| Structured provider 4xx / `success:false` | failed | no automatic retry |
| Timeout, connection loss, redirect, 5xx | indeterminate | never blind retry; reconcile |
| HTTP success without a valid `message_id` | indeterminate | never blind retry; reconcile |
| Status `processing` | accepted | check later within bounded policy |
| Status `delivered` | delivered | terminal success for transport only |
| Status `failed` | failed | terminal provider failure |
| Status `unknown` | indeterminate | manager-visible, no false success |
| Presence failure | best-effort failure | never blocks or fails the reply |

Delivery and read state never completes field work, confirms a survey answer,
or publishes a farm reflection.

## Proactive scheduling and campaigns

Fortune will not call LoopMessage's campaign scheduling endpoint. Its documented
request has no exact sender or channel field, so it cannot prove that a Fortune
workflow uses the configured WhatsApp sender.

Weekly and daily prompts remain Fortune workflow runs with one immutable,
idempotent interaction per verified endpoint/allocation. The private worker
rechecks current membership, role, assignment, consent, quiet hours, frequency
cap, workflow publication, sender health, and capability proof immediately
before its single provider attempt.

Real proactive traffic stays off until the exact sender/account contract proves
that an ordinary WhatsApp send is permitted for the intended conversation
state. The code will not invent a provider template payload because the current
LoopMessage documentation defines no WhatsApp template method.

## Opt-in and identity separation

The generated LoopMessage opt-in link may carry one random, expiring Fortune
correlation token. When echoed in a webhook, that token can locate a pending
communications enrollment for human review. It cannot:

- verify a Fortune login identity;
- activate a membership;
- assign a role;
- verify a communications endpoint by itself;
- identify a farm or allocation from client-controlled parameters.

Portal phone OTP and LoopMessage communications enrollment remain separate
authorities.

## Read-only operational visibility

The manager readiness surface may report only booleans and bounded enums:

- exact sender found;
- sender active;
- provider-reported WhatsApp state active/degradation/outage/unknown;
- audience status for an already authorized endpoint;
- webhook ingress configured;
- private worker attested;
- receipt/context/evidence keys configured;
- inbound and outbound eligibility.

It never returns credentials, full contacts, sender IDs, raw webhook history,
message history, media URLs, provider prose, or message bodies.

## Deliberately excluded provider APIs

- organization create/update/delete;
- sender update, reassignment, forwarding, purchase, or cancellation;
- sender-pool create/update/delete;
- provider message/webhook history browsing;
- provider data-retention deletion;
- campaign creation;
- frontend unauthenticated opt-in generation;
- cold-contact initialization;
- group sends;
- iMessage-only effects, subjects, or contact cards in Fortune workflows.

These exclusions keep the application credential from becoming an account
administration credential and avoid duplicating private conversation content
outside Fortune's governed evidence model.

## Test design and TDD order

Every production behavior starts with a failing test that names the break.

1. Contract validation tests for every supported request/response and webhook
   field, including boundaries and malformed values.
2. HTTP client tests for exact method/path/header/body and accepted, rejected,
   indeterminate, malformed, timeout, and status-not-found behavior.
3. Provider-policy tests proving exact sender/channel selection and that no
   request reaches the client when capability, sender, contact, or media input
   is invalid.
4. Direct-ingress tests for authorization, body size, sender/channel, group
   rejection, deduplication, future fields, and lifecycle callbacks.
5. Worker tests for text-only `review_required`/zero-interpreter-call behavior,
   image/audio interpretation, provider speech as human-review evidence,
   reactions, unknown contacts, stale roles, context ambiguity, media failure,
   and replay.
6. Outbound tests proving accepted is not delivered, indeterminate sends do not
   resend, status callbacks reconcile once, and presence never blocks replies.
7. Interpreter tests for schema validation, opaque event/evidence citations,
   media-visible prompt injection, missing evidence, media-only proposals,
   idempotency, model failure, sender confirmation, current RBAC revalidation,
   and the no-direct-write boundary.
8. Role-matrix tests proving a farmer cannot publish farm truth, a field worker
   cannot propose outside current assignment, and an admin publication uses
   the canonical audited update path.
9. Readiness tests proving sender/audience evidence is redacted and cannot
   independently activate traffic.
10. Full repository test suite and diff validation.

Network tests use injected HTTP boundaries and complete provider-shaped
fixtures. No test calls a live provider, uses a real credential, or contains a
real contact.

## Documentation cohesion

Implementation must update these sources together:

- `docs/ffl/LOOPMESSAGE-WHATSAPP-CONTRACT.md` — exact implemented/proven/gated
  capability matrix;
- `docs/ffl/LOOPMESSAGE-RUNBOOK.md` — environment, deployment, canary, and
  rollback procedure;
- `docs/ffl/LOOPMESSAGE-DIRECT-TAKEOVER.md` — one-path operator summary;
- `docs/ffl/WHATSAPP-READINESS.md` — content-free readiness contract;
- `docs/ffl/prds/PRD-07-field-communications-whatsapp.md` — product behavior
  and activation sequence;
- `docs/ffl/DATA-FOUNDATION.md` — model/evidence/publication authority;
- `.env.example` — names and safe defaults only.

No document may call a source-tested capability deployed or live-proven.

## Activation ladder

1. Deploy the exact reviewed revision to the private Fortune host with outbound
   and workflows disabled.
2. Prove HTTPS ingress, worker health, keys, evidence storage, exact sender
   details, and provider-reported WhatsApp health without exposing values.
3. Complete normal Fortune OTP and separate endpoint verification for one
   reviewed admin.
4. Point the LoopMessage dashboard webhook directly to Fortune.
5. Canary one direct inbound text and prove one receipt, one worker outcome,
   exact identity/RBAC resolution, and no automatic farm write.
6. Canary one ordinary reply and reconcile accepted to the truthful terminal
   provider state.
7. Canary image, voice note, provider speech if supplied, and reaction one at a
   time.
8. Enable the interpreter dark for sanitized fixtures, then one reviewed
   admin-owned evidence packet. Prove no direct domain write and inspect the
   resulting typed draft.
9. Canary one exact farmer/allocation prompt, sender confirmation, admin review,
   and published tile/timeline update.
10. Only after clean evidence may one reviewed daily prompt be enabled. Groups
    and broad enrollment remain off.

## Acceptance criteria

- Every supported LoopMessage operation has a typed request/response boundary
  and exact wire-contract tests.
- Every documented webhook field is either typed and bounded or retained only
  inside the sealed receipt.
- A forged header, wrong sender, supplied non-WhatsApp channel, group, invalid
  contact, unknown endpoint, stale role, or ambiguous scope gains no authority.
- Text, photo, voice, reaction, delivery, and failure events are idempotent.
- Accepted, delivered, failed, and indeterminate remain distinct throughout
  persistence, UI, and operational reporting.
- No timeout or malformed send response causes a blind resend.
- Admin, farmer, and field-worker outcomes derive from current Fortune RBAC and
  scope, never from message wording or provider data.
- Every AI-proposed field cites retained source evidence and remains a draft
  until the authority matrix permits confirmation and publication.
- Model unavailability or malformed output leaves a visible human-review item
  and produces no partial or empty record update.
- No model has SQL, arbitrary tools, identity authority, role authority,
  endpoint-verification authority, or direct canonical-write access.
- All operational outputs are content-free by default.
- Groups, campaign API calls, cold outreach, destructive provider admin, and
  automatic farm-truth writes remain structurally unavailable.
