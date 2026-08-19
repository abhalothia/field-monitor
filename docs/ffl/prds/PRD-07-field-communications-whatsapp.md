# PRD 07 — Field Communications and WhatsApp

**Status:** Fortune-owned direct LoopMessage transport and governed
media-only-draft/confirmation boundaries are source-tested. Sandbox proof,
private deployment, reviewed endpoints/consent, and the live pilot remain
gated; all operational WhatsApp traffic is dark.

## Objective

Make the FFL operating loop feel immediate in the channel field teams already use: a person can receive the right short prompt, submit a photo or deviation without wrestling with a desktop form, and see that it reached a responsible manager. WhatsApp reduces input friction and missed handoffs; FFL remains the only operational record.

## Product thesis

The magic is not a chatbot. It is a trustworthy handoff: one clear bilingual prompt knows the relevant work and crop stage; one field response becomes a linked, reviewable FFL candidate; one human owns the next action. The team should never have to reconstruct a decision from a lost chat, and the product must never mistake a message read for field work performed.

The first pilot uses a dedicated WhatsApp-capable LoopMessage sender whose
authenticated webhook points directly to Fortune's private FFL ingress.
Fortune owns provider authentication, receipt durability, identity/RBAC
resolution, evidence retention, outbound requests, and delivery reconciliation.

## Transport decision — 17 August 2026

Direct provider ingress is the approved route:

```mermaid
flowchart LR
  LM[Dedicated LoopMessage WhatsApp sender] -->|Exact Authorization| F[Private FFL direct ingress]
  F --> R[Sealed receipt + idempotent event]
  R --> I[FFL identity, portal role, and operating scope]
  I -->|Known + exact context| C[Admin read or review candidate]
  I -->|Unknown endpoint| Q[Identity review]
```

The route is dark unless the private HTTPS service, dashboard-configured
authorization value, organization API key, exact sender-name ID, WhatsApp
capability proof, receipt/context keys, evidence storage, and scheduled worker
are all present. There is no transport contact allowlist: every direct contact
on the dedicated Fortune sender reaches the sealed identity-resolution boundary.
Unknown endpoints receive no authority and enter `identity_review`. Exact
sender mismatch, another supplied channel, groups, oversized bodies, and
malformed payloads are quarantined. FFL returns promptly after durable receipt
acceptance and deduplicates provider retries by `webhook_id`.

## Users and promises

| User | Promise FFL makes |
|---|---|
| Field operator | “I receive a short, understandable request and can report what I see with a photo, voice note, location, or structured reply.” |
| Farm manager | “Every WhatsApp-originated item is tied to a known sender and farm context, or clearly asks me to resolve it.” |
| Agronomist | “A message can surface a crop-stage deviation quickly, but it cannot fabricate a completion, diagnosis, or intervention.” |
| Operations lead | “I can see consent, delivery health, unresolved communications, and fallback failures without reading private conversations.” |

## First release: direct evidence and review, not automation

The intended field prompt is deliberately small: one current crop photo and a
voice memo covering crop stage/work change, reported condition
(`on_track`/`watch`/`urgent`), and requested help. That product design is not
an enabled daily campaign or provider template. Transport-edge groups, provider
campaigns/templates, broad enrollment, legacy portal-wide daily scheduling,
and the code-defined weekly group agent are all off.

1. A direct receipt is authenticated, sealed, and deduplicated before any
   identity or media work.
2. Current verified endpoint, portal role, relationship, allocation, consent,
   and linked context determine whether it can proceed; ambiguity is review.
3. Retained image/audio only may form a finite cited draft after a separate
   reviewed AI activation. While
   `FFL_COMMUNICATION_INTERPRETER_ENABLED=false` (the default), media remains
   retention/context evidence only. Text/transcripts stay private human
   evidence and never enter the AI boundary.
4. An exact sender `yes` can create one normal review candidate; `no`, a
   reaction, free prose, or an ambiguous token cannot.
5. Publication uses the existing audited canonical route and its host-specific
   authority: an active portal `owner`/`admin` on that portal hostname, or a
   configured named operational manager on the private manager/API boundary.
   A field worker is denied. No message, draft, confirmation, or delivery
   status writes farm truth automatically.

When an authorized admin publishes a reviewed reflection, the Farm tile can
show two different scores. **Reported crop health** is a deterministic
presentation of the reviewed condition (`on_track=80`, `watch=55`,
`urgent=25`); it is not a diagnosis. **Evidence completeness** is 20 points
for each reviewed answer, 20 for at least one retained photo, and 20 for at
least one retained voice memo. The timeline streams media only through a
manager-authorized same-origin endpoint; provider URLs, storage references,
phone numbers, and credentials never reach the browser.

### Implemented dark control plane

- The private worker is the only process that handles sealed receipts, media
  retention, sender health, optional interpretation, confirmation delivery,
  and ordinary workflow outbox work. It reports content-free counters only.
- Provider health is active only when the private worker's fresh snapshot is
  HMAC-bound to the exact configured sender; the report exposes no sender or
  fingerprint.
- A code-defined weekly group agent can create a frozen-person workflow
  audience, but it is disabled. Group membership is rechecked before ordinary
  dispatch and final reservation; it is never a WhatsApp group chat or a role.
- Ordinary proactive sends use `send_message`, not provider templates. They
  require a reviewed `conversation-window-proven` reference, current sender
  health, and all existing consent/quiet-hours/final-send gates. Unknown or
  malformed provider outcomes are terminal `unknown`, never retried.

## Role contract

| Capability | Farmer | Field worker | Admin/owner |
|---|---|---|---|
| Read profile and farm context | Own scope | Assigned scope | Active portal |
| Submit reported weekly state/evidence | Own scope | Assigned scope | Active portal |
| Change preferences | Own | Own | Active portal |
| Change canonical farm/field/assignment facts | Proposal only | Proposal only | Reviewed, audited path |
| Manage people, consent, campaigns, and reviews | No | No | Active portal |

A phone number is only an endpoint locator. Current profile, membership,
relationship, allocation, consent, and scope records authorize every read,
reply, and update. On a portal hostname, an active portal owner/admin is
portal-wide but never cross-tenant. The private manager/API boundary is a
separate configured named-operational-manager authority; neither identity is
silently substituted for the other.

## Required records

| Record | Purpose |
|---|---|
| Communication endpoint | A reviewed WhatsApp destination associated with a person/contact, provider, locale, and scoped operating relationship. |
| Communication consent | Purpose-specific permission, proof, capture time, revocation, and retention basis. |
| Communication template | Versioned, provider-approved message/flow identity, variables, locale, owner, and allowed operational intent. |
| Communication event | Immutable inbound/outbound envelope keyed by provider event ID, direction, timing, sender/recipient, intent, and processing state. |
| Delivery attempt/status | Provider acceptance and later delivery/read/failure updates, separate from a user action. |
| Workflow run and ordered step plan | One weekly allocation capture with bounded reminder due times, one escalation owner, lifecycle, and exactly-once reminder interaction bindings. |
| Daily farm reflection | One farmer/allocation/local-date capture with reviewed answers, deterministic reported-health score, evidence-completeness score, and append-only correlated inbound events. |
| Communication link | The explicit link from an event to a draft signal, exception candidate, evidence artifact, or work item. |

The original provider event remains attributable and append-only. Corrections are linked records; FFL does not mutate a historical message to make it fit a later understanding.

## Functional requirements

### Consent, identity, and trust

- No outgoing operational message is sent without current, purpose-specific opt-in for that contact and operating relationship. Capture consent and opt-out through an accountable, reviewable path; provider opt-out signals take immediate effect.
- FFL does not infer a person, farm, or allocation merely from a phone number, display name, language, or previous conversation. A conflict or ambiguity must enter review.
- Access to message content and media is role-scoped and purpose-limited. The manager dashboard shows operational status by default, not a searchable employee conversation archive.
- The implementation follows applicable WhatsApp Business policies and FFL's data-rights/privacy review before real numbers or live production messaging are enabled.

### Inbound reliability

- FFL verifies LoopMessage's dashboard-configured static Authorization value
  with a timing-safe comparison before parsing. Nginx exposes only the exact
  webhook route and bounds the body; the application repeats the one-MiB bound.
- Persist the minimal receipt atomically, then acknowledge promptly. Route slow media retrieval, transcription, normalization, and candidate creation through a recoverable background worker; no event is lost because FFL took too long to respond.
- Quarantine invalid signatures, malformed messages, unsupported types, unresolvable endpoints, duplicate conflicts, and exhausted processing retries. Managers can see and resolve the queue without the item silently disappearing.
- Persist observed/created time supplied by the operator separately from provider-received time and FFL-processed time.

### Outbound reliability and human authority

- Fortune does not invoke provider template or campaign APIs. The sole
  implemented proactive path is an ordinary direct message guarded by explicit
  account-level conversation-window proof, fresh sender-bound health, current
  consent, quiet hours, workflow authority, and final-send reservation.
- The product supports only direct operational communications: assigned-work prompts, safety/exception escalation, request-for-evidence, callback coordination, and non-material status acknowledgement. It does not run marketing, harvesting campaigns, generic chat, or group management.
- Free-form replies, material decision requests, and any crop-intervention
  content require named human review and send approval. The weekly agent and
  all automatic reminders are disabled until a separately reviewed activation.
- Delivery, read, and button-response data are observable events. None of them closes work, resolves an exception, or counts as evidence of execution.
- A hard failure or configurable no-response window escalates to the named fallback owner through FFL; it never changes the underlying work status to successful.

### Owner/admin operating questions

- An active portal owner or admin may ask for the operating summary, reported
  disease, visit coverage, or one exactly named reviewed farm in WhatsApp or
  the browser command surface. Both channels use the same finite read-command
  engine and prepared projections.
- Natural language is classification input only. It never becomes SQL, an
  arbitrary tool invocation, a write command, or authority inferred from a
  phone number.
- Each browser answer returns source, as-of time when available, limitations,
  and safe decision links. Its audit record retains the selected intent,
  arguments, result, actor, and a one-way input fingerprint—not the raw
  question prose.
- Owner/admin reads fail closed for an invited or suspended identity, ambiguous
  portal membership, non-manager role, or a multi-portal projection that has
  not yet been tenant-keyed.

### Structured capture

- Render only context-specific, low-cognitive-load questions. Provider-supported buttons/lists/flows may collect an explicit intent; they may not create arbitrary fields or bypass signal-template validation.
- A location, photo, voice note, document, or text becomes an immutable evidence artifact and candidate input. High-risk or ambiguous information remains human-reviewed; optional transcription/extraction is a cited draft, not a farm fact.
- Every published result links to its communication event, sender fingerprint,
  consent/context facts where applicable, received time, evidence, allocation
  resolution, and accepting actor. Users can trace FFL facts outward without
  exposing unrelated thread content.

## Success criteria

- A consented field operator can report a material deviation with evidence in WhatsApp, and a manager can accept it into the canonical exception path without manual re-entry.
- Replayed provider webhooks produce exactly one communication event and no duplicated signal, exception, or work transition.
- An opt-out, invalid signature, unavailable ordinary-send gate, undelivered
  prompt, or ambiguous sender is visible and cannot falsely show work complete.
- A manager can trace a WhatsApp-originated operating record to its provider
  event, sender/context proof, timestamps, and evidence in under two minutes.
- The native field PWA remains fully usable when WhatsApp is unavailable, declined, delayed, or unsuitable.
- An unknown number gains no authority; a mismatched sender, iMessage/SMS/RCS
  payload, group message, or forged authorization reaches no FFL domain data.
- An inbound or `ffl:` delivery callback reaches FFL exactly once even when
  LoopMessage retries after an outage.

## Activation sequence

1. Capture sanitized direct text, image/audio, reaction, lifecycle, ordinary
   send, and status fixtures for the exact Fortune sender.
2. Apply private migrations through `0042`, configure the private ingress,
   worker, receipt/context/HMAC keys, and evidence storage, and record only
   content-free deployment proof.
3. Import reviewed person/role/scope/consent mappings; do not infer authority
   from a raw contact or source party role.
4. Record the old dashboard target and immutable deployment revision; configure
   the direct Fortune HTTPS route and authorization only after private readiness
   is independently proven.
5. Complete normal OTP activation and separate endpoint verification for one
   reviewed admin; keep all outbound, groups, campaigns, and automation off.
6. Run one direct-text inbound canary. Confirm unknown contacts resolve only to
   identity review and the approved endpoint resolves only under current scope.
7. Test one image, one voice memo, and one reaction independently. Until the
   direct-reply wire field and semantics have a reviewed WhatsApp sandbox
   proof, media is retained/human-review evidence only and cannot be claimed
   as a daily-reflection link. A later draft needs exact sender confirmation
   and audited admin publication before truth.
8. Add a second approved admin only through the normal identity/membership
   flows; a phone number never grants a role or endpoint verification.
9. Do not enable the weekly group agent or ordinary proactive sends until their
   separate authority, proof, sender-health, and rollback review is complete.
10. Retire the old dashboard target only after direct rail proof and its
    rollback window close.

## Non-goals

- A general-purpose AI agent, unbounded WhatsApp chat, group ingestion, contact synchronization, or marketing automation.
- Autonomous agronomic advice, pesticide/irrigation instruction, trial assignment, decision approval, or record publication through a message.
- Delegating Fortune identity, authorization, memory, or farm truth to an
  external assistant.
- Treating message delivery/read status as consent, attendance, work completion, or agronomic evidence.
