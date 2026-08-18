# Fortune direct LoopMessage takeover

**Current state: the adapter is source-tested and all operational traffic is
dark.** The HTTPS hostname, DNS/TLS route, dashboard target, secret-store
values, private worker, sandbox proof, and live canary must each be evidenced
separately. This guide does not claim that any of them exists.

## Decision

Fortune owns the LoopMessage WhatsApp rail end to end. LoopMessage calls the
private Fortune HTTPS ingress directly; Fortune authenticates and seals the
provider event, resolves its own identity/RBAC/context, retains media through
its private worker, and uses its own API client for replies and status checks.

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

## Provider dashboard cutover — only after private readiness

Use a dedicated Fortune organization/sender. In the LoopMessage dashboard:

1. Record the current webhook configuration and deployed Fortune revision as
   rollback evidence.
2. Confirm that the private HTTPS route, worker, private `agro` migrations
   through `0042`, receipt/context/evidence stores, and sender-bound health
   HMAC key are independently evidenced.
3. Confirm the exact sender-name ID and its active WhatsApp capability. A phone
   number is not a sender ID.
4. Set every available message webhook (inbound, reaction, delivery, failure,
   scheduled/status lifecycle) to:

   ```text
   https://<private-ffl-host>/api/v1/communications/loopmessage/webhook
   ```

5. Configure one high-entropy `Authorization` header value and store the same
   value only as `FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION` on the Fortune host.
6. Do not point the provider at Vercel or a developer laptop. The only valid
   target is the private Fortune ingress above.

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

Keep provider campaigns/templates, broad enrollment, groups, weekly agent,
legacy daily scheduling, and outbound workflow sends off. After the normal
Fortune phone OTP and separate communications-endpoint verification, send one
ordinary direct WhatsApp text. Prove, without message content or full numbers:

- the provider received HTTP 200;
- Fortune recorded one deduplicated receipt and processed it once;
- the event resolved to the expected verified endpoint and portal authority;
- no candidate or farm write occurred for this initial direct-text canary;
- no other application recorded an intake, reply, or delivery.

Then, while `FFL_COMMUNICATION_INTERPRETER_ENABLED=false`, test one image, one
voice note, and one reaction separately as retention/context canaries only.
They do not produce an AI draft or confirmation. A later, separately reviewed
AI activation requires `FFL_COMMUNICATION_INTERPRETER_ENABLED=true`, the
secret-store `GEMINI_API_KEY`, and reviewed `FFL_GEMINI_MODEL`, plus proof that
only retained image/audio reaches the stateless no-tool boundary. Roll it back
by setting `FFL_COMMUNICATION_INTERPRETER_ENABLED=false`; never resend a prior
ambiguous confirmation. Text/transcripts never enter the AI boundary. Groups,
campaigns, automatic writes, and broad enrollment remain off.

The public LoopMessage inbound schema does not yet provide a sandbox-proven
direct-reply correlation field for Fortune's outbound interaction. Production
therefore ignores an inbound `reply_to_message_id` rather than guessing its
meaning. Until a non-production sandbox records the exact field, sender echo,
and one-to-one matching semantics in a reviewed proof reference, a direct
photo/audio update may be retained and placed in human review but cannot be
claimed as a daily-reflection link or a farm-timeline canary.

## Rollback

Pause Fortune outbound first if any accepted sends await callbacks. Disable the
provider webhook or restore the recorded dashboard target, preserve its
dashboard/revision evidence, then stop `ffl-loopmessage-ingress.service` and
the worker timer. Restore only after a new private readiness and canary review;
never resend an ambiguous delivery as rollback.
