# FFL PostgreSQL bootstrap

`0001_agro_private_schema.sql` is the private relational contract for FFL's
Postgres adapter. It is intentionally **not** run by the API or worker.

Before applying it, confirm the exact project and use a reviewed migration role.
The migration creates the private `agro` schema; it must not be exposed through
Supabase's Data API. Create a dedicated, least-privilege server/worker role
afterward. Never put its connection string or a Supabase service-role key in
browser code, Vercel previews, fixtures, or git.

The server-side adapter maps the existing repository vocabulary to the
``agro_*`` relations and normalises placeholders, JSONB values, and primitive
rows. SQLite remains the disposable test/preview target. Configure
`FFL_DATABASE_URL` only in the private Hetzner runtime after the schema is
present; Vercel previews must not receive a production DSN. The application
never applies this migration itself.

The direct WhatsApp release requires the reviewed private communications
migrations through `0042_agro_communication_sender_bound_provider_health.sql`
in their repository order, including the coordinated group migrations `0036`
and `0040`. Applying schema is not traffic activation: the private ingress,
worker, secret-store configuration, exact sender proof, endpoint authority,
and live canary remain separate fail-closed evidence gates.

`0007_agro_field_capture.sql` follows the TrackOlap source-record migration
(`0006`) and adds the private native field-capture pass/candidate ledger. It
does not enable a browser identity, upload endpoint, public Data API, or
provider integration by itself.

`0009_agro_trackwick_private_spatial_evidence.sql` adds the private typed
TrackWick CRM/evidence graph. It enables PostGIS in Supabase's `extensions`
schema and stores only source points—not farm polygons. Apply it with the
direct migration connection, never the Vercel transaction pooler. Its tables
remain outside Supabase's Data API and require an accountable Fortune manager
before the source refresh can run.

`0010_agro_named_access.sql` adds application owners/admins independently of
operational roles or Supabase user metadata. Pending memberships have no email
or Auth subject and cannot authenticate merely because their name is present.

`0011_agro_trackwick_media_origin_check.sql` repairs the original TrackWick
media-host constraint to accept the one explicitly approved S3 prefix. Apply
it after `0009`; it does not broaden the origin allow-list or copy any image.

`0021_agro_communications_control_plane.sql` adds the private, portal/person-
scoped communications profile, endpoint verification, operating-scope, and
append-only scoped-consent foundation. It does not enable WhatsApp traffic,
infer authority from a phone number, expose `agro` through the Data API, or
grant browser/runtime privileges. Apply it only after the customer portal and
person operating relationship migrations are present.

`0023_agro_operating_classification_spine.sql` adds the private, deterministic
place dictionary and task-type taxonomy used by the cached operating record.
It also extends the existing snapshot with place coverage, crop profile, and
latest activity type. It does not create or merge identities, infer a field
boundary, expose raw task labels, or make diagnostic claims. Apply it with the
direct migration connection, then run `scripts/backfill_operating_snapshots.py`
once; future source imports refresh the same facts atomically.

`0024_agro_place_operating_summaries.sql` adds a compact private rollup for
each reported place. It powers fast map and directory context with counts of
reported farms, connected farmers/workers, work, activity, and recorded
evidence. A task is counted only against places connected to its reported
farmer; the rollup never claims that a task happened inside a legal field
boundary. Apply it after `0023` and run the same snapshot backfill once.

`0025_agro_operating_vocabulary_registry.sql` adds a private, versioned
dictionary for the small vocabulary that repeats across source imports: task
labels, source-reported issues, and crop-product spellings. Imports discover
terms automatically without calling a model. After applying the migration with
the direct migration connection, run `scripts/enrich_operating_vocabulary.py`
to populate the dictionary. A deliberate `--apply` run can ask the configured
server-only Gemini Flash-Lite model for bounded spelling/casing/translation
suggestions. It uses `GEMINI_API_KEY` and remains optional. Use `--batches` for
a deliberate one-time backfill; each eight-term batch commits separately. A
model can also record `unmapped` when a term should safely remain raw. Neither
state changes facts, boundaries, identities, or browser-visible filters on its
own.

`0029_agro_operating_language_packs.sql` adds three private, review-first
companions: Hindi vocabulary labels/search aliases, Hindi place display/search
aliases, and a small issue-group review queue for values that already share a
proposed normalized key. Apply it through the direct migration connection, then
run `scripts/enrich_operating_language.py --apply --batches 40`. The model sees
only controlled display labels or village/block/district components. It cannot
merge places, change raw source values, identify people, draw boundaries, or
diagnose a reported issue. Suggested labels remain invisible until reviewed.

`0030_agro_field_context_enrichment.sql` extends the cached operating snapshot
with the latest non-empty reported crop stage, water condition, kit status, and
observed timestamp, plus the reported plot count. Apply it after `0023`, then
run `scripts/backfill_operating_snapshots.py` once. Future imports refresh the
same facts atomically. It does not predict crop state, diagnose a field, infer
a farm relationship, or create a boundary; a visit reaches a farm only through
an existing exact source association.

`0032_agro_communication_workflow_followups.sql` adds the private ordered step
plan for bounded weekly WhatsApp runs: reminder due times, one-time reminder
interaction bindings, and manager-owned escalation lifecycle. Apply it after
`0021`, `0026`, and `0028` and before publishing a weekly workflow. It does not
enable the provider, create consent, infer a recipient from a phone number, or
grant browser/Data API access; every reminder still passes through the existing
final-send gate.

`0033_agro_daily_farm_reflections.sql` adds one review-first reflection per
farmer/allocation/local date and an append-only link to each exactly correlated
inbound candidate. Reviewed answers, reported-health score, and evidence-
completeness score are private server records; photos and voice notes remain in
content-addressed evidence storage and are streamed only through the manager-
authorized API. Apply it after `0021` and `0032`. It does not publish a
template, grant consent, activate a phone identity, or enable LoopMessage.

`0034_agro_close_reviewed_reflection_candidates.sql` repairs pre-release
reflection evidence candidates that remained in the generic review inbox after
their farm reflection had already been reviewed. New reviews close those
candidates atomically; this migration performs the same attribution-preserving
repair for existing rows. Apply it after `0033`.

`0035_agro_manager_questions.sql` adds the private, append-only audit for
browser owner/admin questions over prepared operating projections. It stores
the finite intent, grounded result, source and limitations with an input
fingerprint; raw question prose is not retained. The migration grants no
browser access, SQL/tool execution, write capability, or phone-derived
authority. Apply it after the customer portal and person migrations and keep
the table outside the Data API.

`0036_agro_operating_groups.sql` adds private internal groups and reviewed
many-to-many memberships for code-defined agent audiences. District groups can
be reconciled from existing reviewed operating relationships; team and farmer
cohort membership remains explicit. A group is never a WhatsApp group chat,
does not grant a portal role, and cannot establish identity, consent, or send
authority from a phone number. Apply it after the customer portal, person, and
operating-relationship migrations and keep both tables outside the Data API.

`0037_agro_communication_provider_health.sql` adds the worker-owned,
content-free sender-health snapshot. It holds only the provider name, sender
presence/activity booleans, finite WhatsApp state, and check time. It does not
store a sender ID, contact, URL, credential, raw provider response, consent, or
traffic-enablement state; keep the table outside the Data API.

`0038_agro_communication_interpretations.sql` adds the private, one-job-per-
event ledger for retained image/audio interpretation. It stores opaque evidence
references/digests and validated typed drafts only; sealed receipts remain the
only raw-message store. A job cannot create a candidate, signal, exception, or
farm-reflection event until later sender-confirmation and manager-review paths.
An interpreter attempt is durably fenced before model I/O; an expired worker
lease becomes terminal human review rather than a second model call. Only a
currently verified farmer/field-worker with exactly one active allocation may
queue an unprompted direct-media observation; admins and ambiguous scopes stay
in human review.
Apply it after `0033`; it remains outside the Data API and does not enable the
interpreter or WhatsApp traffic.

`0039_agro_communication_interpretation_confirmations.sql` adds a private,
single-attempt confirmation outbox for already validated interpretation drafts.
It stores only an opaque token digest, finite delivery state, and a provider
message identifier when available. Exact sender confirmation can create a
normal manager-review candidate only after live endpoint, membership, role,
relationship, and allocation revalidation. A provider-ambiguous confirmation
send is terminal `unknown` and is never automatically retried. This migration
does not enable traffic, confirm reactions, publish farm truth, or grant
browser/Data API access. Apply it after `0038`.

`0040_agro_operating_agent_runs.sql` adds a private, phone-free execution
ledger for code-defined agents: one idempotent run, one deduplicated canonical
person snapshot with every group reason, and an append-only link to workflow
runs created by the existing communications stack. It does not select an
endpoint, grant consent, or authorize transport. Apply it after `0036` and the
communications workflow migration; keep all three tables outside the Data API.

`0041_agro_communication_interpretation_declines.sql` adds the terminal,
content-free `declined` inbound outcome used when a sender rejects a governed
interpretation draft. It is independently applicable after the existing
inbound-outcome table, follows the coordinated group migration `0040`, and
does not create a review item, candidate, reflection event, or farm-truth
write.

`0042_agro_communication_sender_bound_provider_health.sql` adds an opaque,
deployment-keyed HMAC binding to the private sender-health snapshot. Existing
unbound snapshots deliberately fail closed until the private worker refreshes
them. The migration stores neither sender, provider response, timestamp
exposure, credential, nor traffic-enablement state; it remains outside the
Data API.
