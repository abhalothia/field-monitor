# LoopMessage WhatsApp contract boundary

Status: **DIRECT ADAPTER SOURCE+TESTED; ACCOUNT/SENDER LIVE PROOF BLOCKED.**

Fortune's direct LoopMessage transport is implemented dark as of 17 August
2026. LoopMessage can call Fortune's private webhook directly; Fortune verifies
the dashboard Authorization value, exact WhatsApp sender/channel/direct-message
shape, seals the receipt, and deduplicates by `webhook_id`. The private worker
then resolves Fortune identity/RBAC/context and retains media. Hermes and
Butler are not in the active path.

This repository does not contain credentials for a named non-production
LoopMessage sandbox account or an authorized test contact. No message was sent
while establishing this boundary. Current public documentation establishes
ordinary sends, WhatsApp channel selection, webhooks, attachments, reactions,
and status lookup. It still does not establish a purpose-specific WhatsApp
template request or a campaign request with an exact sender/channel binding,
so proactive/template transport remains disabled.

## Required proof record

The table freezes the provider-neutral fields that downstream FFL code may use.
It does not claim that the similarly named fields are LoopMessage JSON keys.

| Capability | Sandbox result | Required adapter field |
|---|---|---|
| Direct webhook auth/deduplication | SOURCE+TESTED; private deployment pending | Authorization header, `webhook_id` |
| Inbound text | SOURCE+TESTED; exact sender/account canary pending | contact, message ID, text, sender, channel |
| Reaction | SOURCE+TESTED as review-only context; canary pending | reacted-to message ID, reaction retained only in sealed receipt |
| Delivery/status | SOURCE+TESTED; provider callback canary pending | provider message ID, status, passthrough |
| Media | SOURCE+TESTED with HTTPS/SSRF/size bounds; real image/voice canary pending | opaque attachment reference |
| Ordinary reply | SOURCE+TESTED with no-resend ambiguity; real in-window canary pending | contact, text, sender, WhatsApp channel, passthrough |
| Proactive/template campaign | BLOCKED — no exact sender/channel/template wire contract | template ID, locale, parameter map, passthrough |
| Opt-out | BLOCKED — exact provider/account behavior not observed | `opt_out` intent |

## Frozen internal behavior

- `CommunicationsProvider.send_template()` accepts contact, sender, provider
  template ID, locale, a string parameter map, and passthrough context.
- `FakeLoopMessageProvider` preserves those values and returns deterministic
  provider message IDs without network access.
- A normalized inbound event carries an optional `reply_to_message_id`, one of
  the constrained FFL intents (or no intent), and opaque attachment references.
- The deterministic fake recognizes exact `STOP` text as `opt_out` and accepts
  the fake-only top-level `reply_to_message_id` used by contract tests.
- The real adapter uses a reaction's documented message ID only to resolve
  context. A reaction never confirms work, writes farm truth, or closes the
  interaction.
- The real adapter deliberately returns no ordinary reply correlation or
  inferred opt-out mapping and refuses template sends because those exact
  provider/account behaviors remain unverified.
- Raw payloads, contact addresses, and remote media URLs remain available only
  during sealed-receipt processing; routine event storage receives redacted
  metadata and opaque references.

## Evidence needed to unblock

Using a named, non-production LoopMessage sandbox account and authorized test
contact, capture immutable non-secret evidence for every pending row above. Record
the sandbox account label, UTC observation time, API/version reference, sanitized
request/response field paths, configured sender callback behavior, and provider
message/event IDs in redacted form. Only then may the real adapter map and send
the verified template payload. Credentials, full phone numbers, message content,
raw payloads, and remote media URLs must not be committed.
