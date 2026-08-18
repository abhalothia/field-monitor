# LoopMessage WhatsApp contract boundary

**State: source-tested; sandbox, deployment, and live-canary proof are all
pending.** Nothing in this document enables traffic.

Fortune owns a deliberately narrow direct LoopMessage adapter. The only
receiving route is the private Fortune ingress:

```text
POST /api/v1/communications/loopmessage/webhook
```

The ingress authenticates the dashboard `Authorization` value, admits only the
exact configured Fortune sender and direct WhatsApp shape, seals a minimal
receipt, and deduplicates by `webhook_id`. It returns promptly; a private worker
performs identity/context resolution, media retention, and all later work.
Groups, other senders, non-WhatsApp channels, malformed payloads, and oversized
bodies are quarantined. Unknown direct contacts are retained only for
`identity_review` and gain no person, membership, endpoint, farm, or send
authority.

## Evidence state is not activation state

| Capability | Source-tested | Sandbox-proven | Deployed | Live canary |
|---|---|---|---|---|
| Authenticated direct receipt and deduplication | Yes | No | No proof recorded | No |
| Direct text, image/audio receipt, reaction, lifecycle projection | Yes | No | No proof recorded | No |
| Retained-media interpretation and exact sender confirmation | Yes | Not applicable to provider wire | No proof recorded | No |
| Admin read command and ordinary direct reply | Yes | No | No proof recorded | No |
| Ordinary proactive workflow send | Yes, gated | No | No proof recorded | No |
| Provider campaigns/templates/destructive APIs | Deliberately absent | No | Off | Off |

“Source-tested” means deterministic tests exercise the code and fake provider;
it is not an account, DNS, secret, sender, or production claim. A sandbox proof
must record a reviewed, non-secret reference before the corresponding live gate
can be eligible. Deployment means the private ingress, worker, migrations, and
secret-store configuration have been independently evidenced. A live canary is
one separately approved direct message with content-free receipt/worker
evidence.

## Frozen direct wire subset

The typed client follows LoopMessage's published
[credentials](https://loopmessage.com/apidocs/credentials),
[send](https://loopmessage.com/apidocs/send-message),
[webhooks](https://loopmessage.com/apidocs/conversation-api-webhooks), and
[status](https://loopmessage.com/apidocs/statuses) references. Fortune uses a
small, fail-closed subset: ordinary `send_message` with the exact configured
sender and `whatsapp` channel; direct inbound, image/audio attachment
references, reaction context, and lifecycle/status projections; sender-status
lookup for worker-owned health; and the dashboard webhook authorization value.

The adapter does not call campaign, template, audience mutation, sender
mutation, contact-enrollment, or destructive provider APIs. It never infers a
provider opt-out from ordinary prose. A reaction is context only: it cannot
confirm a draft, close work, establish consent, or write farm truth.

Raw contacts, message text, provider payloads, attachment URLs, credentials,
and secret values are sealed/private and do not enter normal event records,
metrics, readiness, manager routes, or this repository.

The published inbound webhook examples do not establish a direct-reply
correlation field for WhatsApp. The production adapter deliberately discards
an inbound `reply_to_message_id`; only reaction `message_id` is projected, and
that is review-only context. A future sandbox proof must capture the exact
WhatsApp wire location, sender echo, and one-to-one semantics before Fortune
maps a direct reply to an outbound interaction. Until then media can be
retained under verified endpoint/scope or held for human review, but it cannot
be linked to a daily reflection or treated as a farm-timeline canary.

## Governed interpretation and confirmation

Only retained image/audio evidence may reach the optional Gemini boundary.
Text and transcripts never cross that boundary; they route to human review.
The model emits a bounded finite observation draft, not prose, advice, or a
write. Every observation draft requires an exact sender `yes`/`no` confirmation.
`yes` creates a normal review candidate only after current endpoint, membership,
role, relationship, allocation, and linked-context checks. `no`, a reaction,
free text, a wrong token, or an ambiguous open draft creates no candidate.

Neither interpretation nor confirmation creates a signal, reflection event,
outbound workflow, or canonical farm fact. On a portal host, an active portal
`owner`/`admin` uses the existing reviewed, audited publication path. The
private manager/API boundary instead requires its configured named operational
manager role; portal membership is not a cross-host credential.

## Ordinary proactive boundary

An ordinary proactive workflow send is a separate, dark capability. It needs
the normal direct transport proof plus a reviewed
`conversation-window-proven` proof and bounded proof reference, a current
active WhatsApp sender-health snapshot bound with a private HMAC to the exact
configured sender, current consent/quiet-hours/context authority, and the
existing workflow/outbox final-send gate. An ambiguous or malformed provider
result is terminal `unknown`; it is never retried automatically.

The weekly code-defined group agent remains disabled. Transport-edge groups,
broad enrollment, provider campaigns/templates, legacy portal-wide daily
scheduling, automatic farm-truth writes, and all traffic are off.
