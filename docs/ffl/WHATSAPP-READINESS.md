# WhatsApp readiness report

`ffl.communications.readiness` is a pure, manager-safe configuration report.
It does not read a message, call LoopMessage, activate a sender, or expose a
secret. Its response contains only booleans, stable gap codes, and the provider
label—never credentials, sender/contact addresses, receipt data, provider IDs,
attachment URLs, or content.

The manager-only route is:

```text
GET /api/v1/communications/readiness
```

It is not the provider webhook and cannot make a lane live.

## Inbound eligibility

`live_inbound_eligible` is true only when all of these deployment-owned facts
are true:

- organization API credential present;
- dashboard webhook authorization present;
- private receipt key present;
- 32+ byte context-token key present;
- dedicated sender configured;
- WhatsApp-only channel enabled;
- literal `sandbox-verified` capability proof plus a bounded reviewed proof
  reference present; and
- the private worker is attested installed and scheduled.

This is still an eligibility report, not evidence that DNS, TLS, dashboard
configuration, migrations, or a canary succeeded. The operator must record
those facts separately in the activation record.

## Ordinary workflow eligibility

`live_outbound_eligible` additionally requires the ordinary workflow transport
capability and, when required by that adapter, a current sender-health snapshot.
The snapshot must be active, WhatsApp-active, at most ten minutes old, and
bound to the exact configured `(provider, sender)` by the private HMAC key.
Readiness exposes only `provider.health_current` and the stable
`provider_health_not_current` gap; it never exposes the sender, HMAC, or check
time.

The report's `status` is:

| Status | Meaning |
|---|---|
| `blocked` | An inbound prerequisite is absent. |
| `inbound_ready` | All configuration eligibility is present, but ordinary workflow outbound is still gated. |
| `ready` | Both inbound and ordinary-workflow configuration eligibility are present. It is not an activation or canary claim. |

The report never makes provider campaigns/templates, group messaging, broad
enrollment, legacy daily scheduling, automatic farm-truth publication, or the
weekly code agent eligible. Those remain off.

For deployment evidence, rollback, and the ordered canary procedure, use the
[direct takeover guide](LOOPMESSAGE-DIRECT-TAKEOVER.md) and
[LoopMessage runbook](LOOPMESSAGE-RUNBOOK.md).
