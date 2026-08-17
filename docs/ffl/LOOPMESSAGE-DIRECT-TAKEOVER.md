# Fortune direct LoopMessage takeover

## Decision

Fortune owns the LoopMessage WhatsApp rail end to end. LoopMessage calls the
private Fortune HTTPS ingress directly; Fortune authenticates and seals the
provider event, resolves its own identity/RBAC/context, retains media through
its private worker, and uses its own API client for replies and status checks.
Hermes and Butler are not in the active path.

The implemented wire subset follows LoopMessage's current official
[credentials](https://loopmessage.com/apidocs/credentials),
[send](https://loopmessage.com/apidocs/send-message),
[webhook](https://loopmessage.com/apidocs/conversation-api-webhooks), and
[status](https://loopmessage.com/apidocs/statuses) contracts. The webhook
field table still omits WhatsApp from its channel enum even though the send API
and product roadmap include it, so the exact account/sender sandbox proof
remains a deliberate activation gate.

```text
LoopMessage WhatsApp sender
  -> POST /api/v1/communications/loopmessage/webhook
  -> exact Authorization + sender/channel/direct-message admission
  -> sealed receipt + webhook_id deduplication
  -> private worker
  -> verified Fortune endpoint + portal role + operating context
  -> admin read reply OR human-review candidate/timeline evidence
```

Unknown direct contacts on the exact Fortune sender are accepted into a sealed
receipt and end in `identity_review`; they do not become people, members,
verified endpoints, candidates, or farm facts. Groups and non-WhatsApp
channels are quarantined. A reaction is review-only context and cannot confirm
work. Text, photos, and voice attachments can enter the existing review/evidence
pipeline, but no inbound message writes canonical farm truth automatically.

## Provider dashboard cutover

Use a dedicated Fortune organization/sender. In the LoopMessage dashboard:

1. Record the current webhook configuration and deployed Fortune revision as
   rollback evidence.
2. Confirm the exact sender-name ID and its active WhatsApp capability. A phone
   number is not a sender ID.
3. Set every available message webhook (inbound, reaction, delivery, failure,
   scheduled/status lifecycle) to:

   ```text
   https://<private-ffl-host>/api/v1/communications/loopmessage/webhook
   ```

4. Configure one high-entropy `Authorization` header value and store the same
   value only as `FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION` on the Fortune host.
5. Do not point the provider at Vercel, a developer laptop, Hermes, or the
   legacy `/forwarded` endpoint.

LoopMessage expects a response within 15 seconds and retries non-200 responses.
Fortune performs only authentication, bounded parsing, sealing, and durable
deduplication before returning 200; slow identity, media, and workflow work is
owned by the private worker.

## Host configuration

Install the ingress and worker units plus the narrow Nginx location:

```bash
sudo install -m 0644 deploy/hetzner/ffl-loopmessage-ingress.service /etc/systemd/system/
sudo install -m 0644 deploy/hetzner/ffl-communications-worker.service /etc/systemd/system/
sudo install -m 0644 deploy/hetzner/ffl-communications-worker.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ffl-loopmessage-ingress.service
sudo systemctl enable --now ffl-communications-worker.timer
```

Copy the reviewed Nginx stanza from
`deploy/hetzner/ffl-loopmessage-nginx.conf.example` into the TLS virtual host,
validate with `nginx -t`, and reload through the host's normal procedure. The
full environment contract remains in `LOOPMESSAGE-RUNBOOK.md`.

## First canary

Keep campaigns/templates/outbound sends off. After Daksh completes the normal
Fortune phone OTP and separate communications-endpoint verification, send one
ordinary direct WhatsApp text. Prove, without message content or full numbers:

- the provider received HTTP 200;
- Fortune recorded one deduplicated receipt and processed it once;
- the event resolved to the expected verified endpoint and portal authority;
- no candidate or farm write occurred unless an exact reviewed interaction
  required a review candidate;
- Hermes/Butler recorded no intake, turn, reply, or delivery.

Then test one image, one voice note, and one reaction separately. Groups,
campaigns, automatic writes, and broad enrollment remain off.

## Rollback

Pause Fortune outbound first if any accepted sends await callbacks. Restore the
previous provider webhook target/header from the recorded dashboard state,
then stop `ffl-loopmessage-ingress.service`. Do not run direct and legacy
forwarded ingress simultaneously: provider `webhook_id` deduplication prevents
duplicate domain work, but a dual path creates unnecessary operational
ambiguity.

The signed `/api/v1/communications/loopmessage/forwarded` route remains dormant
compatibility code for rollback only. It requires its independent secret and
is never part of direct-ingress readiness.
