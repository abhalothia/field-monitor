# LoopMessage production runbook

Fortune receives LoopMessage directly on Vercel. Hermes is not involved.

```text
LoopMessage
  -> https://api.agroceo.co/api/v1/communications/loopmessage/webhook
  -> sealed receipt in private Supabase Postgres
  -> authenticated Vercel Cron once per minute
  -> identity/RBAC resolution and an eligible reply
```

The webhook acknowledges quickly. Slow receipt processing, media retention,
admin replies, status reconciliation, and optional interpretation happen in
the bounded cron worker. Both paths are idempotent.

## Production variables

Set these as encrypted Production variables on the `agro-ceo` Vercel project.
Never add real values to Git, preview deployments, browser variables, or logs.

```ini
# Existing web/API database role.
FFL_DATABASE_URL=<private Supabase transaction-pooler DSN>
FFL_POSTGRES_SCHEMA=agro

# Separate login inheriting only the agro_communications_worker role.
FFL_COMMUNICATION_DATABASE_URL=<private communications-worker pooler DSN>

# Authenticated one-minute worker.
CRON_SECRET=<existing Vercel cron secret>
FFL_VERCEL_COMMUNICATIONS_WORKER_ENABLED=true

# Sealed receipts and sender-bound health.
FFL_COMMUNICATION_RECEIPT_KEY=<independent 32+ byte key>
FFL_COMMUNICATION_CONTEXT_TOKEN_KEY=<independent 32+ byte key>
FFL_COMMUNICATION_PROVIDER_HEALTH_SENDER_FINGERPRINT_KEY=<independent 32+ byte key>

# Direct LoopMessage WhatsApp transport.
FFL_LOOPMESSAGE_ORGANIZATION_API_KEY=<organization API key>
FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION=<same value as the dashboard Webhook header>
FFL_LOOPMESSAGE_SENDER_ID=<exact WhatsApp sender-name ID>
FFL_LOOPMESSAGE_API_BASE_URL=https://a.loopmessage.com
FFL_LOOPMESSAGE_WHATSAPP_CHANNEL_ENABLED=true
FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF=sandbox-verified
FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF_REF=<reviewed proof reference>

# Private media retention. Required before testing photos or voice notes.
FFL_EVIDENCE_STORE=supabase
FFL_EVIDENCE_STORAGE_URL=<Supabase project HTTPS origin>
FFL_EVIDENCE_STORAGE_KEY=<server-only storage credential>
FFL_EVIDENCE_STORAGE_BUCKET=agro-evidence

# Keep model interpretation dark for the first text canary.
FFL_COMMUNICATION_INTERPRETER_ENABLED=false
```

Do not set the ordinary-proactive proof variables for the inbound canary.
Campaigns, provider templates, groups, daily scheduling, weekly scheduling,
automatic enrollment, and automatic farm-truth writes remain off.

## Database

Apply reviewed migrations through
`0044_agro_communications_worker_role.sql`. Provision one unprivileged login
that inherits the `agro_communications_worker` NOLOGIN group role. Put that
login's transaction-pooler DSN in `FFL_COMMUNICATION_DATABASE_URL`.

The worker login must not own the schema or tables and must not have DDL,
DELETE, TRUNCATE, migration, sequence, or unrelated application privileges.

## Vercel deployment

`vercel.json` owns the schedule:

```text
GET /api/v1/communications/cron  every minute
```

Vercel sends `Authorization: Bearer <CRON_SECRET>`. The route rejects missing
or incorrect authorization, non-Vercel execution, a disabled feature flag, or
a missing dedicated communications database target. The function has a
five-minute maximum duration; individual provider and storage operations keep
their smaller timeouts.

Vercel Pro is required for the one-minute cron frequency. Production variables
take effect only on a new deployment.

## LoopMessage dashboard

Configure every available message alert to:

```text
https://api.agroceo.co/api/v1/communications/loopmessage/webhook
```

The dashboard Webhook header must exactly match
`FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION`. A phone number is not the sender-name
ID; obtain the exact ID from the LoopMessage sender record.

Before enabling, record a non-production proof that the WhatsApp callback
contains the configured sender ID and can be associated with the expected
one-to-one conversation. Store only the proof reference in Vercel.

## First canary

1. Deploy the reviewed `main` revision after all Production variables exist.
2. Confirm the webhook rejects a request without its provider header.
3. Confirm the cron rejects a request without its cron bearer token.
4. Send one ordinary direct WhatsApp text from one separately verified Fortune
   endpoint.
5. Confirm, without logging content or a full number: one accepted receipt,
   one processed outcome, the expected current authority, and no unrelated
   send or canonical farm write.
6. Only after text works, test one image, one voice note, and one reaction.

An unknown contact is retained for identity review and receives no authority.
Groups and wrong sender/channel payloads are quarantined. Media-only AI remains
off until separately enabled; any resulting draft would still require exact
sender confirmation and authorized human publication.

## Rollback

Set `FFL_VERCEL_COMMUNICATIONS_WORKER_ENABLED=false`, restore the recorded
LoopMessage webhook target, and redeploy. Preserve receipts and delivery state.
Never resend an ambiguous outbound delivery during rollback.
