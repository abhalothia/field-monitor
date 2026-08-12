# Hermes → Fortune inbound canary handoff

Give this bounded task to the Codex agent operating the Hermes repository.
It is a configuration-and-proof task unless inspection reproduces a source
defect. The selected-number forwarding source already exists in Hermes commit
`985ceec3`.

## Objective

Route one approved Fortune administrator's direct inbound WhatsApp text from
LoopMessage through Hermes to Field Monitor. Do not send it to Butler. Keep
groups, outbound sends, templates, campaigns, media, reactions, additional
contacts, and all automatic farm-record writes off for the first proof.

## Required inspection

1. Read Hermes `AGENTS.md` and `STATUS.md` completely.
2. Start from a clean current `main`. Confirm `985ceec3` is an ancestor of the
   intended deploy revision.
3. Read the executed paths:
   - `apps/worker/src/channels/loopmessage/field-monitor-forward.ts`
   - `apps/worker/src/channels/loopmessage/webhook.ts`
   - `infra/deploy/docker-compose.hetzner-existing-nginx.yml`
   - `infra/deploy/deploy-hermes-worker.sh`
4. Run `apps/evals/src/phase3/field-monitor-loopmessage-forward.test.ts` and
   the deploy composition test that pins the five environment variables.
5. Read revision-scoped production truth. Do not infer deployment from local
   source, GitHub `main`, or an old status document.

## Do not enable until Fortune proves all of these

- The private Field Monitor HTTPS endpoint is reachable at
  `/api/v1/communications/loopmessage/forwarded`.
- The deployed Field Monitor release contains the Hermes-forward media
  retention fix from `b89c24e` or its descendant.
- The private Field Monitor receipt worker is installed, scheduled, healthy,
  and configured with its receipt key and 32+ byte context-token key.
- Field Monitor has an independent 32+ character forwarding secret. It is not
  a LoopMessage, Butler, database, receipt, or portal-session secret.
- The same forwarding secret is present in Hermes through the established
  secret store.
- The exact LoopMessage WhatsApp sender-name ID is known from reviewed provider
  evidence. A phone number is not a sender-name ID; do not guess it.
- The selected administrator has completed Fortune phone OTP, has an active
  reviewed admin membership, and has a separately active, verified Field
  Monitor communications endpoint for the same approved phone.

## Exact Hermes configuration

Set only these values in the private Hermes worker environment:

```ini
FIELD_MONITOR_LOOPMESSAGE_FORWARD_ENABLED=true
FIELD_MONITOR_LOOPMESSAGE_FORWARD_URL=https://<private-ffl-host>/api/v1/communications/loopmessage/forwarded
FIELD_MONITOR_LOOPMESSAGE_FORWARD_SECRET=<independent shared secret from secret store>
FIELD_MONITOR_LOOPMESSAGE_CONTACT_ALLOWLIST=<Daksh approved E.164 only>
FIELD_MONITOR_LOOPMESSAGE_SENDER_ALLOWLIST=<exact LoopMessage WhatsApp sender-name ID>
```

Do not add another contact, a wildcard, a group ID, or a second sender. Do not
copy any value into source, test fixtures, logs, a PR, or chat.

## Deploy and prove

1. Record the current deployed revision as the rollback target.
2. Deploy a reviewed revision containing `985ceec3` through Hermes' normal
   release/deploy scripts. Preserve the previous revision and require both
   containers to become healthy.
3. Confirm the five variables are present using names/booleans only; never
   print their values.
4. Ask Daksh to send one ordinary direct WhatsApp text. No group, image, voice,
   reaction, or reply test yet.
5. Capture content-free, revision-scoped evidence that:
   - Hermes emitted `field_monitor_loopmessage_forwarded` with
     `route=inbound_contact`;
   - Field Monitor accepted and processed exactly one receipt/candidate;
   - the selected webhook produced no Butler principal resolution, turn,
     conversation item, reply, provider send, ledger intake, or side-effect;
   - the provider webhook received HTTP 200 only after Field Monitor accepted
     the forwarded body.
6. Report the deployed revision, rollback revision, content-free evidence, and
   whether the canary passed. A source test or HTTP reachability probe is not a
   live canary.

## Failure and rollback

If Field Monitor is unavailable, Hermes must return 503 so LoopMessage can
retry. Do not replace that with 200-and-drop. For an unexpected selection or
any Butler intake, immediately set
`FIELD_MONITOR_LOOPMESSAGE_FORWARD_ENABLED=false`, redeploy/restart through the
established configuration path, confirm ordinary Hermes traffic is healthy,
and preserve the evidence for diagnosis.
