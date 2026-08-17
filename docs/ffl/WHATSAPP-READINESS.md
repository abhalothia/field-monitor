# WhatsApp readiness report

`ffl.communications.readiness` is a pure, manager-safe configuration report
for the FFL LoopMessage lane. It does not read an environment, call a provider,
or inspect/send any message. Its response has only booleans, a bounded ingress
mode, stable gap codes, and the provider name; it never includes credentials, sender/contact addresses,
receipt data, provider message IDs, media URLs, or message content.

This is a close-the-loop dispatch, evidence, and ownership readiness check. It
does not replace existing Trackolap/Streamlit detection, coverage, or hotspot
analytics; reviewed signals from those systems may later create FFL work, while
their analytics remain separately attributable.

The report is fail-closed. Real inbound remains ineligible until every check
is true:

- organization API access is configured;
- direct dashboard webhook authorization is configured (the signed Hermes lane
  is reported only as legacy rollback compatibility);
- the private receipt key is configured;
- the 32+ byte context-token key is configured;
- the dedicated FFL sender is configured;
- the WhatsApp-only channel gate is enabled;
- a reviewed `sandbox-verified` capability proof and its immutable reference
  are present; and
- the private FFL recovery worker is attested as installed and scheduled.

Proactive outbound additionally requires a implemented, sandbox-proven template
transport. Until then the report can be `inbound_ready`, never fully `ready`.

`private_worker_attested` is a deployment-owned input. It must be supplied
only by trusted deployment composition after the private Hetzner worker service
and its timer are installed; it must not come from an HTTP request, browser, or
Vercel/preview environment.

## Manager route

The manager-only `GET /api/v1/communications/readiness` route is implemented.
It:

1. use `Depends(require_manager)`;
2. build `WhatsAppReadinessConfig.from_loopmessage_provider` from
   `request.app.state.communication_provider`, the *boolean* presence of the
   receipt key, and a deployment-owned worker attestation; and
3. return `whatsapp_readiness(config)` directly.

It must not return a raw provider object or read/send/update provider state.
The LoopMessage dashboard authorization terminates only at the private Fortune
provider webhook and is not manager authentication. A separately signed legacy
forwarding route remains dormant for rollback; it is not part of the normal
direct deployment.

For the private deployment and WhatsApp sender-proof procedure, use the
canonical [direct takeover guide](LOOPMESSAGE-DIRECT-TAKEOVER.md) and
[LoopMessage runbook](LOOPMESSAGE-RUNBOOK.md).
