# FFL Deployment Decision

## Decision

Run the AGRO CEO pilot as a Next.js manager web project plus a FastAPI kernel
project on Vercel, backed by the private Supabase Postgres `agro` schema. The
browser reaches the kernel through same-origin `/api/v1/*` rewrites; the
database—not a function filesystem—is the authoritative operating record. The
prior Hetzner runtime plan is superseded for this pilot.

## Target topology

```mermaid
flowchart LR
  F["Field PWA"] --> API["AGRO CEO FastAPI on Vercel"]
  M["Manager web: Next.js"] --> W["Same-origin API rewrite"] --> API
  API --> DB["Supabase Postgres: private agro schema"]
  API --> E["Private Supabase Storage"]
  L["LoopMessage"] --> API
  C["Authenticated Vercel Cron"] --> API
```

## Production configuration

Set these only in the FastAPI Vercel project's encrypted Production
environment, never in git or browser configuration:

- `FFL_DATABASE_URL`: the Supabase **transaction-pooler** DSN for the
  least-privilege `agro_vc_runtime` role.
- `FFL_POSTGRES_SCHEMA=agro`
- `FFL_LAUNCH_PASSWORD`
- `FFL_LAUNCH_COOKIE_SECURE=true`
- `FFL_PUBLIC_ORIGIN=https://www.agroceo.co`

Do not copy a database owner/migration password or unrelated credentials to
Vercel. Fortune's LoopMessage and private Storage credentials belong only in
the FastAPI project's encrypted Production environment. The runtime roles
cannot create schema objects, and Supabase's Data API remains unexposed for
`agro`.

The separate Next.js project receives only `FFL_API_ORIGIN` (the FastAPI
origin). It must not receive a database URL, Supabase secret, manager secret,
source credential, evidence-store credential, or launch password. The detailed
domain and cutover contract is in [NEXT-WEB-CUTOVER.md](NEXT-WEB-CUTOVER.md).

## Rollout order

1. Deploy and verify the Vercel production function against the private
   transaction-pooler role.
2. Create the real Fortune operating unit, people, rights, season, allocations,
   and owner records through reviewed pilot flows—never seed fictional farm
   data.
3. Add durable private evidence storage before accepting production uploads.
4. Enable one reviewed public-data adapter at a time, with provenance and
   source-run records.
5. Enable the authenticated communications cron only after its separate role,
   provider proof, secrets, and verified endpoint are complete.

## WhatsApp and AI gates

Fortune owns its LoopMessage rail directly on this Vercel project; Hermes is
not in the request path and no personal-assistant data or credentials cross
into FFL. The webhook only seals authenticated receipts. A separate
least-privilege database role and authenticated Vercel Cron run the bounded
worker. Campaigns, templates, groups, automatic enrollment, scheduled prompts,
and automatic farm-truth writes remain disabled for the first canary.

AGRO CEO does not currently make automatic agronomic recommendations. Any
future intelligence is an attributable, human-reviewed draft, never a
replacement for a field observation, decision, or approval.
