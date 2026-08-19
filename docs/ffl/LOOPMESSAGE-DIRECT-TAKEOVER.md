# Fortune direct LoopMessage takeover

Fortune owns the LoopMessage WhatsApp rail end to end. Hermes is not in the
request path.

```text
LoopMessage WhatsApp sender
  -> POST https://api.agroceo.co/api/v1/communications/loopmessage/webhook
  -> exact Authorization + sender/channel/direct-message admission
  -> sealed receipt + webhook_id deduplication in Supabase Postgres
  -> authenticated Vercel Cron worker
  -> verified Fortune endpoint + current RBAC/context
  -> eligible admin reply OR review-only evidence
```

The implementation follows LoopMessage's official credentials, send, webhook,
and status contracts. Because the public webhook field table does not fully
prove WhatsApp sender/correlation behavior, the exact account and sender need
one non-production sandbox proof before activation.

## Hard boundaries

- A contact or phone number never establishes identity or role.
- Unknown contacts become identity review; they are not enrolled.
- Groups and wrong sender/channel payloads are quarantined.
- Reactions are context, not instructions.
- Inbound text, media, AI output, or delivery state never writes canonical
  farm truth automatically.
- Campaigns, provider templates, broad enrollment, scheduled prompts, and
  automatic daily/weekly agents stay off for the pilot.

## Provider dashboard

Use a dedicated Fortune sender-name ID. Configure all available message alerts
to:

```text
https://api.agroceo.co/api/v1/communications/loopmessage/webhook
```

Store the same dashboard Webhook header only as
`FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION` in the `agro-ceo` Vercel Production
environment. The API key and sender-name ID are separate values.

## Runtime

The FastAPI ingress and one-minute authenticated worker run on Vercel. Private
Supabase Postgres and Storage hold durable receipts and evidence; no Vercel
filesystem is authoritative. The worker uses a separate database login that
inherits only `agro_communications_worker`.

See `LOOPMESSAGE-RUNBOOK.md` for the exact environment and deployment steps.

## First canary

After deployment, OTP activation, and separate endpoint verification, send one
ordinary direct WhatsApp text. Record only content-free evidence:

- one provider HTTP 200;
- one deduplicated receipt processed once;
- the expected current Fortune authority;
- no unrelated send, candidate, or canonical farm write.

Then test one image, one voice note, and one reaction separately while
`FFL_COMMUNICATION_INTERPRETER_ENABLED=false`. Media interpretation remains a
later opt-in step and always requires sender confirmation plus authorized human
publication.

## Rollback

Set `FFL_VERCEL_COMMUNICATIONS_WORKER_ENABLED=false`, restore the recorded
provider webhook target, and redeploy. Preserve receipts and delivery state;
never resend an ambiguous outbound delivery.
