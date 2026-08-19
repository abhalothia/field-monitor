# Final whole-branch fix-wave report

Date: 2026-08-18

Reviewed base: `9d66015`

Implementation commit: `43f9c1219e5cbb171ad73353a6b5e7da18eb1aff`

Delivered range: `9d66015..HEAD`

## Outcome

The one Critical, five Important, and two Minor findings are closed in the
source-tested state. No deployment, production configuration, traffic,
identity creation, provider mutation, real contact, or secret operation was
performed.

The provider remains transport-only and direct-WhatsApp-only. Groups are
rejected, unknown provider fields remain non-authoritative, irreversible
ambiguous sends remain terminal/unknown, exact confirmation and authorized
publication remain mandatory, and direct-reply-to-reflection correlation is
still blocked pending reviewed sandbox proof.

## Strict RED/GREEN evidence

| Finding | RED demonstrated before the correction | GREEN correction and proof |
| --- | --- | --- |
| Sender readiness | Official-shaped nested sender responses were incompatible with the old flat `channel` model; degradation, outage, malformed state, and returned-ID mismatch were not represented safely. | The client validates the returned sender ID, parses `system.whatsapp`, and fails closed. Health is true only for exact sender `active` plus WhatsApp `active`; degradation, outage, unknown, malformed, and mismatch remain unhealthy and redacted. |
| PostgreSQL webhook replay | The PostgreSQL adapter regression failed because the event insert had no conflict-safe `RETURNING` path; a uniqueness exception would leave the transaction aborted. | One explicit-column `INSERT ... ON CONFLICT(provider, provider_event_id) DO NOTHING RETURNING *` is followed by a same-transaction winner lookup. SQLite, adapter, and disposable PostgreSQL replay tests return one event/receipt and mark the replay duplicate. |
| Current provider contract | Official-shaped reaction, nested speech/language/metadata, bounded query-bearing media URL, and opt-in fixtures failed the legacy vocabulary and shapes. | The typed contract now matches the documented reaction sets, nested speech language and numeric metadata, operation-specific URL limits, backend opt-in body, and query-bearing smart URL. Provider-only nested state is bounded, copied, and recursively frozen. |
| Message-status identity | Focused outbox and legacy reconciliation tests showed a status for a different provider message could be applied. | The client and both independent reconciliation paths verify the returned ID. A present mismatch is unavailable; a missing ID falls back to the requested path ID only because the official status contract explicitly says response fields may be optional. Non-ASCII mismatches also fail closed instead of raising a comparison type error. |
| Candidate publication | Crash-after-record left a field signal behind, replay rejected an already accepted candidate, and two synchronized managers created two records. The direct-write uniqueness regression also failed without schema support. | The review row is conditionally claimed, validation and field-signal creation run without an intermediate commit, the unique candidate link is persisted, and the transaction commits once. Crash rolls everything back; replay/concurrent managers recover the same single record. |
| Worker database role | The role/preflight module was absent, the runbook used a dialect-only check, and the exact-membership regression initially accepted an extra/transitive role membership. | Forward migration `0044` defines the grants/revokes for a pre-provisioned NOLOGIN group role. The content-free preflight opens the database as the unprivileged login and checks exact head, one direct membership, safe attributes, no ownership/DDL/destructive/sequence/function access, exact grants, and effective access. |
| Nested webhook immutability | Deep mutation of caller-owned language, speech metadata, parameters, group, and unknown nested fields changed typed envelope state. | Nested provider JSON is bounded, deep-copied, and recursively frozen; malformed depth, size, keys, types, and non-finite numbers are rejected. Normalized domain state still omits provider extras. |
| SQLite sender fingerprint parity | Four fresh-schema invalid fingerprints plus one upgraded legacy value bypassed the PostgreSQL-equivalent invariant. | Fresh SQLite now enforces exactly 64 lowercase hexadecimal characters or null. Upgrade rebuilds the private table and converts invalid legacy bindings to null so readiness fails closed. PostgreSQL migration `0042` was not edited. |

Additional seam review reproduced and closed the non-ASCII constant-time ID
comparison failure for sender details, status reconciliation, and inbound
configured-sender enforcement.

## Official LoopMessage wire sources and fixtures

Primary documentation was re-read on 2026-08-18. No third-party provider claim
was used:

- <https://loopmessage.com/apidocs/send-message>
- <https://loopmessage.com/apidocs/statuses>
- <https://loopmessage.com/apidocs/opt-in>
- <https://loopmessage.com/apidocs/manage-sener-name>
- <https://loopmessage.com/apidocs/conversation-api-webhooks>

The official documentation establishes the current reaction vocabulary,
256-character outbound attachment/voice URL limit, nested sender
`system.whatsapp` state, nested language/speech metadata, optional status
fields, and backend opt-in POST contract. The backend opt-in endpoint declares
no query parameters: `body` contains `[opt-in-code]`, arbitrary JSON fields are
returned as webhook `parameters`, and the response smart URL itself may carry a
query. The separate documented frontend GET/query method was not enabled.

Official-shaped, synthetic-value fixtures and their capture manifest live in
`tests/fixtures/loopmessage/`. They cover active/degradation/outage sender
details, status with and without the optional ID, exact opt-in request/response,
reaction vocabularies, and nested webhook speech/parameters.

The docs do not prove Fortune's direct-reply correlation semantics. No linked
reflection behavior was inferred from a provider field; the explicit sandbox
blocker remains.

## Schema and compatibility

- `0043_agro_communication_candidate_record_link.sql` adds a unique partial
  link for accepted `field_signal` records. It is intentionally limited to
  field signals so the governed reflection flow may continue linking multiple
  review candidates to one reviewed reflection.
- `0044_agro_communications_worker_role.sql` revokes inherited broad access and
  grants only the current worker's exact read/insert/update inventory. It never
  creates or alters an identity and grants no destructive, owner, migration,
  sequence, function, browser, or PUBLIC access.
- The runbook requires a separately provisioned unprivileged LOGIN that is a
  direct member of the one NOLOGIN group role, loads the root-owned `0600`
  environment before dropping OS privileges, and runs the content-free
  preflight.
- Applied migrations were not rewritten. In particular, `0042` is unchanged;
  all database changes are forward-only after it.
- Existing SQLite databases are upgraded in place. Invalid legacy sender
  fingerprints become null rather than being trusted.

## Final validation

- Full Python: `1068 passed, 2 skipped, 1 warning` in 43.54s. The two skips are
  the explicitly opt-in disposable-PostgreSQL tests.
- Broad communications/provider/database target batch: `468 passed, 2 skipped,
  1 warning` in 14.04s.
- Fresh disposable PostGIS PostgreSQL: all 44 migrations applied through
  `0044-agro-communications-worker-role`.
- Disposable PostgreSQL replay/role batch: `6 passed` in 0.56s, comprising both
  real database probes plus four role/static contract tests.
- Frontend: TypeScript typecheck passed; Vitest passed `4/4`; optimized Next.js
  production build completed and generated static pages `16/16`.
- Static: Python compile passed; `git diff --check` passed; `0042` had no diff;
  the forbidden provider API surface scan had no hits.
- Active-path scan found no Hermes forwarding, provider campaign call, enabled
  group-send claim, or communications auto-publication path. The only broad
  `auto-publish` matches were unrelated negative docstrings in reviewed
  operating-language/vocabulary services.
- Leak scan found no credential, raw provider message, attachment URL, sender
  ID, health fingerprint, full contact, DSN, or database content in production
  code, migrations, runbook, readiness output, or this report. Phone-shaped
  values in the test diff are synthetic reserved fixtures only.
- The full suite retains the exact-sender/direct-channel/group rejection,
  no-tool media-only model boundary, same-endpoint confirmation, high-confidence
  no-authority rule, no-retry ambiguity, group authority, fresh health, daily
  dark, weekly code-disabled, and no-linked-reflection regressions.

## Remaining concerns and activation boundary

- No account/sender sandbox proof or live provider canary was performed. The
  linked-reflection/direct-reply path therefore remains deliberately blocked.
- Migration `0044` deliberately refuses to proceed until operators provision
  the safe NOLOGIN group role. Identity provisioning remains outside this wave;
  the preflight then proves the separate service login has exactly that one
  membership.
- The ordinary full suite records the repository's existing Starlette/httpx
  deprecation warning. It is unrelated to this change.
- The host PostgreSQL lacked PostGIS, so the required full migration proof used
  a fresh isolated local PostGIS container. Role semantics and the provider
  primary documentation created no unresolved implementation ambiguity.
