# LoopMessage production runbook

Run communications maintenance only on the private Hetzner FFL host. It is a
local bounded command, never a public API endpoint:

```bash
python -m ffl.communications.worker --once
```

Do not deploy the live LoopMessage worker or receiving webhook on Vercel,
another serverless/preview runtime, a browser client, or a developer laptop
holding production secrets. The private Hetzner webhook service only durably
accepts a sealed receipt and responds; the Hetzner worker performs later
processing.

## Private environment file

Create `/etc/ffl/communications-worker.env` as `root:root` with `0600` mode:

```ini
FFL_DATABASE_PATH=/srv/ffl/data/ffl.db
FFL_EVIDENCE_DIR=/srv/ffl/evidence
FFL_COMMUNICATION_RECEIPT_KEY=<private receipt key>
FFL_COMMUNICATION_CONTEXT_TOKEN_KEY=<32+ byte private deterministic context-token key>
FFL_LOOPMESSAGE_ORGANIZATION_API_KEY=<organization API key>
FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION=<optional for direct provider ingress; omit for Hermes-only forwarding>
FFL_HERMES_LOOPMESSAGE_FORWARD_SECRET=<same independent forwarding secret configured in Hermes>
FFL_LOOPMESSAGE_SENDER_ID=<exact WhatsApp-capable Hermes sender-name id during the bridge>
FFL_LOOPMESSAGE_WHATSAPP_CHANNEL_ENABLED=true
FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF=sandbox-verified
FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF_REF=<reviewed sandbox evidence ref>
FFL_COMMUNICATION_ALERT_WEBHOOK_URL=https://alerts.example.invalid/ffl
FFL_COMMUNICATION_ALERT_AUTHORIZATION=<optional alert authorization header>
```

No real values belong in Git, test data, seed data, Vercel configuration, logs,
or this runbook. Alert payloads contain counts only—never contacts, field text,
attachment URLs, ciphertext, or provider payloads.

## WhatsApp capability gate

FFL is WhatsApp-only. It never leaves `channel` unset for a work prompt, so
LoopMessage cannot silently choose iMessage, SMS, or RCS. A send requires all
of the following at runtime: the organization key, a dedicated sender ID,
`FFL_LOOPMESSAGE_WHATSAPP_CHANNEL_ENABLED=true`, the literal
`FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF=sandbox-verified`, and a non-empty
immutable validation reference. A true flag by itself does nothing.

The organization key, sender ID, enabled flag, proof literal, proof reference,
receipt key, context-token key, and private worker must be present. Inbound authorization requires
either the direct LoopMessage dashboard header or the independently signed
Hermes forwarding secret; an absent lane or failed proof fails closed.

## Hermes selected-number bridge

Configure these only in the private Hermes worker environment:

```ini
FIELD_MONITOR_LOOPMESSAGE_FORWARD_ENABLED=false
FIELD_MONITOR_LOOPMESSAGE_FORWARD_URL=https://<private-ffl-host>/api/v1/communications/loopmessage/forwarded
FIELD_MONITOR_LOOPMESSAGE_FORWARD_SECRET=<32+ character independent secret>
FIELD_MONITOR_LOOPMESSAGE_CONTACT_ALLOWLIST=+15551230001,+15551230002
FIELD_MONITOR_LOOPMESSAGE_SENDER_ALLOWLIST=<exact LoopMessage sender-name id>
```

The contact allowlist contains participant numbers, not the sender number.
Normalize each value to E.164 and keep the list small during the pilot. The
sender allowlist is an exact LoopMessage sender-name ID; a phone number is not
a sender ID. Do not reuse the LoopMessage organization key, dashboard webhook
authorization, receipt key, or any Butler credential as the forward secret.

Turn the flag on only after the FFL URL is reachable over HTTPS and its
readiness report passes. A selected downstream failure intentionally returns
503 to LoopMessage. Do not replace this with a 200-and-drop path.

Hermes routes only:

- `message_inbound` or `message_reaction` with exact lowercase `whatsapp`, an
  allowlisted contact, the exact sender, and no group object; and
- delivery lifecycle events whose passthrough begins with `ffl:`.

Everything else continues through the existing Hermes handler. The forwarded
body is byte-for-byte identical, but the original provider Authorization
header is not forwarded. FFL verifies the five-minute timestamp and HMAC,
then uses the provider `webhook_id` for durable deduplication.

### Bridge retirement

When Hermes shuts down LoopMessage, first pause FFL outbound, drain `ffl:`
callbacks, point the sender's webhook directly to FFL or a dedicated transport
gateway, configure direct webhook authorization, run the same sanitized
fixtures, and only then disable the Hermes forwarding flag. Do not remove the
bridge while accepted FFL sends still have unresolved delivery callbacks.

Before setting those variables for a live account, a named FFL operator must
record an account-level sandbox proof that the configured sender accepts
`channel: whatsapp`, can use the selected externally approved WhatsApp
template, and produces a status/callback that can be associated through FFL's
passthrough ID. The proof must also show that each WhatsApp inbound includes a
`sender` field exactly equal to `FFL_LOOPMESSAGE_SENDER_ID`; delivery callbacks
may instead bind through the `ffl:` passthrough namespace. Use a
non-production test contact and the LoopMessage dashboard for this controlled
proof; do not use an operator's production work prompt. Put the signed-off
ticket/record ID in `FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF_REF`. If the
provider/account cannot emit that exact sender field on WhatsApp inbound,
leave inbound disabled; FFL will quarantine all inbound payloads.

LoopMessage's current public webhook channel documentation lists iMessage, SMS,
and RCS rather than WhatsApp. Therefore FFL accepts no inbound delivery before
this account-level proof exists. After it exists, an omitted inbound `channel`
is tolerated for the documented schema variance, but a supplied channel must
be exactly `whatsapp`. Every inbound payload must also carry the exact
configured `sender`; missing or mismatched sender values, and any other
channel, are quarantined with HTTP 200 and never enter the candidate workflow.
Ordinary communication records retain only a sender fingerprint, never the raw
sender value.

## Schedule and authorization

Use the checked-in `deploy/hetzner/ffl-communications-worker.service` and
`.timer` templates. Replace only the installation paths; do not add secrets to
the unit file. Run as the dedicated unprivileged `ffl-communications` user.

```bash
sudo install -m 0644 deploy/hetzner/ffl-communications-worker.service /etc/systemd/system/
sudo install -m 0644 deploy/hetzner/ffl-communications-worker.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ffl-communications-worker.timer
```

Limit manual runs to a named operations group through a narrow sudo rule for
`systemctl start ffl-communications-worker.service`; no public worker trigger
is permitted. The timer runs every minute and alerts when unknown deliveries,
retryable receipts, or terminal media-retention failures exist.

Each private worker tick performs this bounded sequence: process sealed
inbound receipts, send pending admin read replies, retain provider media,
capture eligible daily reflections, capture this week's eligible workflow runs, dispatch unsent initial prompts,
dispatch due reminders, open due internal escalations, and reconcile unknown
provider outcomes. Re-running the command is expected and does not create a
second weekly run or a second provider attempt.

## Weekly workflow activation

Apply `db/postgres/0032_agro_communication_workflow_followups.sql` before
publishing the first weekly workflow. The selected template must already be a
published, provider-approved `weekly_farmer_checkin` template in the same
locale as every target profile and endpoint.

Use the manager-authenticated API, never a public worker trigger:

```http
POST /api/v1/communications/workflows/weekly
{
  "portal_id": "<reviewed portal id>",
  "template_id": "<published provider-approved template id>",
  "day_of_week": 0
}
```

`day_of_week` uses Monday=`0` through Sunday=`6`. The immutable first plan is
initial send, reminders at 24 and 48 hours, and an internal escalation at 72
hours. Inspect contact-free lifecycle state with
`GET /api/v1/communications/workflow-runs?portal_id=<id>`, pause future sends
with `POST /api/v1/communications/workflows/<version-id>/pause`, and resolve an
open escalation with
`POST /api/v1/communications/workflow-escalations/<step-id>/resolve` plus a
short `resolution_note`.

Publishing does not override readiness. Keep the private worker stopped until
the provider proof, exact sender, context-token key, receipt key, reviewed
profiles, verified endpoints, scoped consent, relationships, locale, quiet
hours, and template approval are all present.

## Daily reflection activation

Apply `db/postgres/0033_agro_daily_farm_reflections.sql` after `0021` and
`0032`. Provision admins through runtime data—never a checked-in phone list.
For a local proof only, the following command creates a masked one-of-two admin
roster, a synthetic farmer/farm, and three reviewed image/voice reflections;
it pauses the sample workflow before exit:

```bash
FFL_ADMIN_PHONE_E164='<approved E.164 phone>' \
  python scripts/setup_daily_reflection_sample.py
```

The phone is read from the process environment and is not printed. “Approved”
means the admin is on the portal roster; login remains `invited` until the
existing OTP path binds a real Auth subject.

Add each subsequent named owner/admin with the generic, idempotent provisioner:

```bash
FFL_ADMIN_PHONE_E164='<confirmed E.164 phone>' \
  python scripts/provision_whatsapp_admin.py \
  --portal-slug field-monitor-pilot \
  --name '<approved person>' \
  --role owner
```

The command never accepts a phone in argv, returns only its last four digits,
rejects cross-person phone collisions, and will not silently rewrite an
existing portal role. OTP activation remains a separate step.

For live activation, first create and publish a provider-approved
`operational_campaign` template containing the fixed photo/voice/three-question
request, then call:

```http
POST /api/v1/communications/workflows/daily-reflection
{
  "portal_id": "<reviewed portal id>",
  "template_id": "<published provider-approved template id>",
  "local_time": "09:00"
}
```

One run is allowed per farmer, active allocation, workflow version, and the
farmer profile's local date. Inspect the two-admin masked roster with
`GET /api/v1/communications/admins?portal_id=<id>`. Review collected evidence
through `POST /api/v1/communications/reflections/<id>/review`; the Farm API then
returns the reviewed timeline and its reported-health/evidence scores.
