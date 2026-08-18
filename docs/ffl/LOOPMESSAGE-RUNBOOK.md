# LoopMessage production runbook

**Current state: no traffic is authorized.** This is an operator procedure for
a future private Fortune deployment, not evidence that the host, dashboard,
sender, or credentials exist today. Do not complete a later step until every
earlier step has recorded content-free evidence and rollback data.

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
# Private secret-store PostgreSQL DSN; never use a browser, Vercel, or local SQLite path.
FFL_DATABASE_URL=<unprivileged-private-PostgreSQL-login-DSN>
FFL_POSTGRES_SCHEMA=agro
FFL_EVIDENCE_DIR=/srv/ffl/evidence
FFL_COMMUNICATION_RECEIPT_KEY=<private receipt key>
FFL_COMMUNICATION_CONTEXT_TOKEN_KEY=<32+ byte private deterministic context-token key>
FFL_COMMUNICATION_PROVIDER_HEALTH_SENDER_FINGERPRINT_KEY=<independent 32+ byte sender-health HMAC key>
FFL_LOOPMESSAGE_ORGANIZATION_API_KEY=<organization API key>
FFL_LOOPMESSAGE_WEBHOOK_AUTHORIZATION=<dedicated provider webhook authorization value>
FFL_LOOPMESSAGE_SENDER_ID=<exact WhatsApp-capable Fortune sender-name id>
FFL_LOOPMESSAGE_API_BASE_URL=https://a.loopmessage.com
FFL_LOOPMESSAGE_WHATSAPP_CHANNEL_ENABLED=true
FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF=sandbox-verified
FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF_REF=<reviewed sandbox evidence ref>
FFL_LOOPMESSAGE_ORDINARY_PROACTIVE_PROOF=conversation-window-proven
FFL_LOOPMESSAGE_ORDINARY_PROACTIVE_PROOF_REF=<reviewed ordinary-send proof ref>
FFL_COMMUNICATION_INTERPRETER_ENABLED=false
FFL_COMMUNICATION_ALERT_WEBHOOK_URL=https://alerts.example.invalid/ffl
FFL_COMMUNICATION_ALERT_AUTHORIZATION=<optional alert authorization header>
```

`FFL_DATABASE_PATH` is a local SQLite preview/test setting only. It must be
absent from the production worker environment: `FFL_DATABASE_URL` takes
precedence, but a stray local path is an avoidable deployment ambiguity.

No real values belong in Git, test data, seed data, Vercel configuration, logs,
or this runbook. Alert payloads contain counts only—never contacts, field text,
attachment URLs, ciphertext, or provider payloads.

The DSN login must be an unprivileged, inheriting member of the checked
`agro_communications_worker` NOLOGIN group role. It must not own the schema,
tables, sequences, functions, or migration ledger and must not inherit any
other application role.

Before enabling the unit, run the content-free database preflight:

```bash
sudo sh -ceu '
  set -a
  . /etc/ffl/communications-worker.env
  set +a
  exec runuser --user ffl-communications --preserve-environment -- \
    /srv/ffl/app/.venv/bin/python -m ffl.communications.database_preflight
'
```

Do not add `set -x`, `env`, or a file dump: this explicitly loads the systemd
`EnvironmentFile` as root (required for the root-owned `0600` file), then
drops to `ffl-communications` while preserving that loaded environment and
opens the database as that unprivileged service identity. It verifies the
private schema, exact `0044` migration head, group-role attributes and
membership, exact table privileges, required `SELECT`/`INSERT`/`UPDATE`
capabilities, and the absence of ownership, DDL, destructive table, sequence,
or function privileges. It prints no DSN, schema, catalog data, or application data.
It does not open a provider connection, start the worker, or send a
message.

## WhatsApp capability gate

FFL is WhatsApp-only. It never leaves `channel` unset for a work prompt, so
LoopMessage cannot silently choose iMessage, SMS, or RCS. A send requires all
of the following at runtime: the organization key, a dedicated sender ID,
`FFL_LOOPMESSAGE_WHATSAPP_CHANNEL_ENABLED=true`, the literal
`FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF=sandbox-verified`, and a non-empty
immutable validation reference. A true flag by itself does nothing.

The organization key, sender ID, enabled flag, proof literal, proof reference,
direct webhook authorization, receipt key, context-token key, and private
worker must be present. The sender-health HMAC key must be an independent 32+
byte deployment secret; it binds a fresh active worker snapshot to the exact
configured sender without persisting or exposing that sender. An absent or
failed fact fails closed.

## Direct provider ingress

The only eligible future endpoint shape is:

```text
https://<private-ffl-host>/api/v1/communications/loopmessage/webhook
```

Configure that exact HTTPS URL and the dedicated authorization value in the
LoopMessage dashboard for every available message event. LoopMessage calls
Fortune directly. The endpoint
accepts all direct contacts on the exact configured Fortune WhatsApp sender,
then resolves each contact against Fortune's separately verified endpoint and
RBAC records. There is no contact allowlist in the transport edge: an unknown
contact becomes `identity_review` and gains no identity or farm authority.

Install `deploy/hetzner/ffl-loopmessage-ingress.service` and the narrow Nginx
location in `deploy/hetzner/ffl-loopmessage-nginx.conf.example`. The ingress
binds only to localhost; Nginx terminates public TLS and exposes only the
webhook route. Do not use Vercel or another serverless runtime for the live
receipt/worker pair.

Before setting these variables for a live account, a named FFL operator must
record an account-level sandbox proof that the configured sender accepts
`channel: whatsapp` for one ordinary reply and produces a status/callback that
can be associated through FFL's passthrough ID. The proof must also show that
each WhatsApp inbound includes a
`sender` field exactly equal to `FFL_LOOPMESSAGE_SENDER_ID`; delivery callbacks
may instead bind through the `ffl:` passthrough namespace. Use a
non-production test contact and the LoopMessage dashboard for this controlled
proof; do not use an operator's production work prompt. Put the signed-off
ticket/record ID in `FFL_LOOPMESSAGE_WHATSAPP_CAPABILITY_PROOF_REF`. If the
provider/account cannot emit that exact sender field on WhatsApp inbound,
leave inbound disabled; FFL will quarantine all inbound payloads.

LoopMessage's current send documentation includes WhatsApp, while its public
webhook field table still lists only iMessage, SMS, and RCS. Therefore FFL
accepts no inbound delivery before this account-level proof exists. After it
exists, an omitted inbound `channel`
is tolerated for the documented schema variance, but a supplied channel must
be exactly `whatsapp`. Every inbound payload must also carry the exact
configured `sender`; missing or mismatched sender values, and any other
channel, are quarantined with HTTP 200 and never enter the candidate workflow.
Ordinary communication records retain only a sender fingerprint, never the raw
sender value.

This proof can make the direct inbound and ordinary-reply configuration
eligible. It does not activate traffic. An ordinary proactive workflow send is
separately gated by the literal `conversation-window-proven` proof and bounded
reference, a fresh sender-bound health snapshot, current workflow authority,
consent, and quiet-hours checks. Provider campaigns/templates remain off.

## Schedule and authorization

Use the checked-in `deploy/hetzner/ffl-communications-worker.service` and
`.timer` templates plus `ffl-loopmessage-ingress.service`. Replace only the
installation paths; do not add secrets to the unit file. Run both services as
the dedicated unprivileged `ffl-communications` user.

```bash
sudo install -m 0644 deploy/hetzner/ffl-loopmessage-ingress.service /etc/systemd/system/
sudo install -m 0644 deploy/hetzner/ffl-communications-worker.service /etc/systemd/system/
sudo install -m 0644 deploy/hetzner/ffl-communications-worker.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ffl-loopmessage-ingress.service
sudo systemctl enable --now ffl-communications-worker.timer
```

Limit manual runs to a named operations group through a narrow sudo rule for
`systemctl start ffl-communications-worker.service`; no public worker trigger
is permitted. The timer runs every minute and alerts when unknown deliveries,
retryable receipts, or terminal media-retention failures exist.

Each private worker tick processes sealed inbound receipts, pending bounded
admin read replies, authenticated media retention, media-only interpretation
jobs, exact interpretation confirmations, sender-health refresh, eligible
code-defined weekly agent runs, the existing workflow outbox, and delivery
reconciliation. It emits content-free integer counters only. Re-running it is
safe: interpretation/model and confirmation sends are single-attempt fenced;
ambiguous outcomes become terminal `unknown`, never an automatic resend.

The legacy portal-wide daily reflection scheduler is not called by the
production worker. The weekly group agent is code-defined but disabled. Do not
turn either on through a timer, API, template, campaign, environment flag, or
manual database change.

## Deployment and activation ladder

1. Provision the reviewed unprivileged login and the
   `agro_communications_worker` NOLOGIN group role without granting either
   ownership. Apply the reviewed private migrations through
   `0044_agro_communications_worker_role.sql` to the private Fortune schema,
   grant the login membership in that one group role, and run the preflight
   above. Confirm no browser/Data API role receives access.
2. Install the ingress, worker, and timer as the dedicated unprivileged user;
   prove localhost ingress, narrow TLS route, worker scheduling, receipt
   storage, context-token key, evidence storage, and health refresh without
   printing values.
3. Record sandbox proof for the exact sender, exact direct WhatsApp channel,
   direct webhook shape, ordinary reply, and callback/status association. Put
   only the reviewed proof reference in the secret store configuration.
4. Record the pre-cutover dashboard target and deployed immutable revision for
   rollback. Configure the exact private HTTPS ingress and dedicated dashboard
   authorization only after steps 1–3 are independently complete.
5. Verify the manager readiness report contains no gaps and that the sender
   health is current. This is eligibility, not a live-canary result.
6. Complete one OTP-activated portal identity and separately verified
   communications endpoint. A telephone number alone never proves either.
   On a portal hostname, only the current active portal `owner`/`admin` passes
   the manager boundary. On the private manager/API boundary, the configured
   named operational manager role is required; a portal role by itself is not a
   cross-host credential.
7. Run exactly one direct-text inbound canary. Retain only content-free proof:
   accepted/deduplicated receipt, one processing outcome, expected current
   authority, and zero unrelated sends or canonical writes.
8. With `FFL_COMMUNICATION_INTERPRETER_ENABLED=false`, test one image, one
   voice memo, and one reaction independently. These are retention/context
   canaries only: record content-free receipt, retention, and review evidence;
   do not expect an AI draft or confirmation.
9. A separate reviewed AI-activation change may set
   `FFL_COMMUNICATION_INTERPRETER_ENABLED=true` only with the existing
   secret-store `GEMINI_API_KEY` and reviewed `FFL_GEMINI_MODEL`. First prove
   the privacy contract: only retained image/audio reaches the stateless,
   no-tool boundary; text/transcripts, contacts, URLs, and provider payloads do
   not. Record content-free model/adapter, evidence-retention, exact-confirm,
   and review results. The rollback is
   `FFL_COMMUNICATION_INTERPRETER_ENABLED=false`; it stops future model calls
   and never resends an already reserved confirmation. A successful draft still
   needs exact sender confirmation and authorized review/publication.

Groups at the transport edge, broad enrollment, provider campaigns/templates,
destructive provider APIs, automatic truth writes, and automatic daily/weekly
messaging remain off throughout this ladder.

## Rollback

First pause/suppress any Fortune ordinary workflow sends and preserve their
content-free lifecycle state. Then restore the recorded dashboard target (or
disable the provider webhook), stop the private ingress, and stop the worker
timer. Preserve receipts, evidence, audit rows, proof references, deployment
revision, and dashboard-change record for review. Do not delete data, rotate a
secret opportunistically, or resend an ambiguous delivery as part of rollback.
