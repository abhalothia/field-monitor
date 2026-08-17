# PRD 07 — Field Communications and WhatsApp

**Status:** Fortune-owned direct LoopMessage transport, bounded workflows, daily reflection timeline, and manager communication control are implemented; exact sender proof, reviewed roster/consent activation, private deployment, and the live pilot remain gated

## Objective

Make the FFL operating loop feel immediate in the channel field teams already use: a person can receive the right short prompt, submit a photo or deviation without wrestling with a desktop form, and see that it reached a responsible manager. WhatsApp reduces input friction and missed handoffs; FFL remains the only operational record.

## Product thesis

The magic is not a chatbot. It is a trustworthy handoff: one clear bilingual prompt knows the relevant work and crop stage; one field response becomes a linked, reviewable FFL candidate; one human owns the next action. The team should never have to reconstruct a decision from a lost chat, and the product must never mistake a message read for field work performed.

The first pilot uses a dedicated WhatsApp-capable LoopMessage sender whose
authenticated webhook points directly to Fortune's private FFL ingress.
Fortune owns provider authentication, receipt durability, identity/RBAC
resolution, evidence retention, outbound requests, and delivery reconciliation.
Hermes and Butler are not dependencies. The old signed forwarding route remains
dormant rollback compatibility only.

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

## First release: weekly check-in plus daily farm reflection

The weekly workflow remains the low-frequency survey/follow-up lane. The new
daily reflection is a separate `operational_campaign` lane: one approved
template per farmer/allocation/local calendar day, no automatic reminder, and
a 30-hour exact-reply window. Its fixed request is deliberately small:

1. Send one current crop photo.
2. Send one voice memo answering: what crop stage/work changed, whether the
   crop looks **on track / watch / urgent**, and what help is needed.
3. A manager reviews the evidence and records the three answers plus a short
   summary. Unstructured text, an image, or a transcript never writes canonical
   farm truth by itself.

The Farm tile shows two different scores. **Reported crop health** is a
deterministic presentation of the reviewed condition (`on_track=80`,
`watch=55`, `urgent=25`); it is not a diagnosis. **Evidence completeness** is
20 points for each reviewed answer, 20 for at least one retained photo, and 20
for at least one retained voice memo. The timeline streams media only through
a manager-authorized same-origin endpoint; provider URLs, storage references,
phone numbers, and credentials never reach the browser.

1. A manager publishes one weekly farm-check workflow and, when needed, assigns a stage-critical work item using an approved purpose-specific WhatsApp template.
2. FFL verifies current consent, locale, quiet-hours policy, and the approved sender identity; it sends only through the configured provider contract.
3. The operator receives a concise Hindi/English prompt with the farm and requested action, and can choose **confirm**, **report a deviation**, **send evidence**, or **request a call-back**.
4. FFL records the provider event once, preserves its source and evidence, and resolves it to the named work/allocation only when the relationship is unambiguous.
5. A valid structured response creates the normal FFL signal/exception candidate; missing evidence, unclear location, or unrecognized intent goes to manager review.
6. The responsible FFL user accepts, corrects, or rejects the candidate. Work, exception, decision, and audit state change only through their existing canonical paths.
7. If the send fails, is suppressed by consent, or receives no response by the configured threshold, the manager sees the work still open and the fallback route is invoked.

The weekly flow asks only for current crop stage/activity, on-track/watch/urgent condition, problem type, support request, and optional text/voice/photo evidence. The first implemented cadence is one initial approved template, reminders after 24 and 48 hours, and an internal escalation at the 72-hour response deadline. A correlated response, workflow pause, terminal initial-send suppression, or opt-out cancels every unsent follow-up. Every reminder rechecks current identity, relationship, consent, locale, quiet hours, workflow publication, sender capability, and the weekly frequency cap immediately before its one provider attempt.

### Implemented dark control plane

- The private worker safely attempts weekly capture on every tick; the unique `(profile, allocation, workflow version, weekly window)` key makes repeated and concurrent scheduling idempotent.
- Every captured run owns an immutable ordered step plan. Reminder interactions are bound once and use the existing exactly-once outbox and `ffl:` callback correlation. Unknown provider outcomes are never blindly retried.
- The manager API can publish the bounded weekly workflow for an exact portal/template/day, inspect contact-free run and step state, pause a published version, and resolve an open escalation with a named actor and note.
- Exact correlated replies close the run and suppress every unreserved reminder. Provider delivery alone never completes the survey or the farm record.
- Text, voice, image, and document receipts can be sealed, retained, correlated,
  and placed into human review. Daily photo/voice/text replies append to one
  reflection run, the reviewed minimal answer model projects into the Farm
  timeline, and audio/image bytes remain in private content-addressed storage.
  Ordinary prose is never allowed to write farm facts.
- The Campaigns manager surface reports inbound/outbound readiness separately,
  shows contact-free delivery health and workflow state, streams authorized
  reflection media, publishes the reviewed three-answer reflection, pauses
  workflows, and resolves open escalations with a named note. Reviewing a
  reflection closes its correlated message candidates atomically so the
  generic inbox does not preserve already-completed work.
- Proactive outbound remains visibly locked even when the inbound lane is
  otherwise ready because the production LoopMessage adapter still refuses to
  invent an unproven template request body. Sandbox evidence must drive that
  final adapter implementation.

## Role contract

| Capability | Farmer | Field worker | Admin/owner |
|---|---|---|---|
| Read profile and farm context | Own scope | Assigned scope | Active portal |
| Submit reported weekly state/evidence | Own scope | Assigned scope | Active portal |
| Change preferences | Own | Own | Active portal |
| Change canonical farm/field/assignment facts | Proposal only | Proposal only | Reviewed, audited path |
| Manage people, consent, campaigns, and reviews | No | No | Active portal |

A phone number is only an endpoint locator. Current profile, membership, relationship, allocation, consent, and scope records authorize every read, reply, and update. An admin is portal-wide, never globally cross-tenant.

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

- A provider-approved template is required whenever the provider's conversation policy requires it. FFL versions templates, validates variables, records the initiating user/policy, and stops a send that has no valid template or consent.
- The product supports only direct operational communications: assigned-work prompts, safety/exception escalation, request-for-evidence, callback coordination, and non-material status acknowledgement. It does not run marketing, harvesting campaigns, generic chat, or group management.
- Deterministic reminders use a published FFL rule and an approved template. Free-form replies, material decision requests, and any crop-intervention content require a named human review and send approval.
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
- Every published result links to its communication event, template version, sender, consent, received time, evidence, allocation resolution, and accepting actor. Users can trace FFL facts outward without exposing unrelated thread content.

## Success criteria

- A consented field operator can report a material deviation with evidence in WhatsApp, and a manager can accept it into the canonical exception path without manual re-entry.
- Replayed provider webhooks produce exactly one communication event and no duplicated signal, exception, or work transition.
- An opt-out, invalid signature, unavailable template, undelivered prompt, or ambiguous sender is visible and cannot falsely show a work item as completed.
- A manager can trace a WhatsApp-originated operating record to its provider event, consent, template/version, timestamps, and evidence in under two minutes.
- The native field PWA remains fully usable when WhatsApp is unavailable, declined, delayed, or unsuitable.
- An unknown number gains no authority; a mismatched sender, iMessage/SMS/RCS
  payload, group message, or forged authorization reaches no FFL domain data.
- An inbound or `ffl:` delivery callback reaches FFL exactly once even when
  LoopMessage retries after an outage.

## Activation sequence

1. Capture sanitized WhatsApp text, reaction, voice, image, opt-out, send, and
   delivery/failure fixtures for the exact Fortune sender.
2. Apply the FFL communications migrations and configure the private ingress,
   receipt worker, receipt/context keys, and evidence storage.
3. Import reviewed person/role/scope/phone/consent mappings; do not derive them from raw TrackWick party roles.
4. Record the old LoopMessage dashboard webhook, configure the direct Fortune
   URL and dedicated Authorization header, and verify readiness without values.
5. Start with one OTP-activated admin and a separately verified communications
   endpoint; keep campaigns and outbound disabled.
6. Run direct inbound-only canaries. Confirm unknown contacts enter identity
   review, known contacts resolve correctly, and Butler receives no event.
7. Apply migrations `0032_agro_communication_workflow_followups.sql` and
   `0033_agro_daily_farm_reflections.sql`; enable one approved weekly template
   and one approved daily-reflection template through the manager-only APIs.
8. Start with two named admins, but activate a login only after that person's
   phone completes the existing OTP binding. Review delivery, daily evidence,
   scoring, opt-out, duplicate, and review-queue truth every day.
9. Enroll additional reviewed endpoints only after zero cross-scope disclosures,
   duplicate sends, or ambiguous automatic writes.
10. Remove the dormant legacy forwarding route only after the direct rail is
    live-proven and no old `ffl:` callback can still arrive through it.

## Non-goals

- A general-purpose AI agent, unbounded WhatsApp chat, group ingestion, contact synchronization, or marketing automation.
- Autonomous agronomic advice, pesticide/irrigation instruction, trial assignment, decision approval, or record publication through a message.
- Use of the Hermes/Butler brain, principal store, memory, conversations, tools,
  transport, or personal-assistant authorization for FFL work.
- Treating message delivery/read status as consent, attendance, work completion, or agronomic evidence.
