# Simple contact, group, and agent plan

**Status:** group resolver and read-only code-agent slice implemented; no traffic enabled
**Prepared:** 17 August 2026

## One system

This is a small layer on top of the existing
[Fortune-safe LoopMessage foundation](../superpowers/specs/2026-08-17-loopmessage-fortune-safe-sdk-design.md).
It does not create another messaging, AI, identity, or workflow stack.

```text
Code-defined agent
  -> internal Fortune group
  -> existing communication workflow
  -> existing outbox and LoopMessage transport
  -> farmer/worker reply with text, voice, or image
  -> existing typed interpretation and confirmation
  -> admin review
  -> existing farm timeline / operating record
```

Groups are internal Fortune audiences. They are **not WhatsApp group chats**.
Every WhatsApp update is still a direct message to one verified person and
passes the existing RBAC, scope, consent, template, quiet-hours, frequency,
and final-send checks.

## Current v1 slice

Implemented now:

- private group and membership records in PostgreSQL and SQLite;
- reviewed district reconciliation, multi-group membership, and person-level
  deduplication;
- one typed code registry with the first three agents;
- manager-only read API and read-only admin cards; and
- no create, edit, publish, or delete agent controls in the app;
- idempotent phone-free agent runs with one recipient per canonical person;
- frozen group reasons linked to the existing workflow run;
- current group membership plus the code enable switch rechecked at final send; and
- the production worker never invokes the legacy portal-wide daily scheduler;
  automated reflection runs must use the code-defined, group-scoped path.

The weekly WhatsApp agent remains disabled. Group scheduling and recipient
handoff are implemented, but delivery activation and AI confirmation still
join the main LoopMessage implementation in Step 3 below; they are not a
second messaging path.

## Simple group model

Add only two core records at first:

### `operating_groups`

- stable `group_key`;
- display name;
- portal;
- type: `district`, `team`, or `farmer_cohort`; and
- status: `active`, `paused`, or `archived`.

### `operating_group_memberships`

- group;
- reviewed person;
- member kind: `admin`, `field_worker`, or `farmer`;
- source: `manual`, `district`, or `reviewed_rule`;
- effective dates; and
- active/ended state.

One person can belong to many groups. Their phone does not belong to the group;
the person does. The verified phone is selected only when a direct update is
about to be sent.

District membership uses the stable `district_context_key` and reviewed
operating relationships. A raw source phone, name, village, or TrackWick row
cannot enroll someone.

## Agents are code-defined in v1

There is **no agent builder or agent-edit UI in v1**.

Codex changes one typed registry in the repository, for example:

```python
AgentDefinition(
    key="weekly-farm-reflection",
    name="Weekly farm reflection",
    trigger={"kind": "weekly", "day": "monday"},
    group_keys=("meerut-farmers",),
    recipient_roles=("farmer",),
    channel="whatsapp_direct",
    template_key="weekly-farm-reflection-hi",
    enabled=True,
)
```

Each definition has only:

- key and version;
- name and short admin description;
- one supported trigger;
- group keys;
- recipient roles;
- channel;
- approved template key; and
- enabled/disabled state.

No free-form SQL, natural-language execution, or arbitrary tool use is
allowed. Codex makes a reviewed code change, runs tests, and deploys it.

The current free-text “Request an agent” box should be removed from the live
surface. Existing free-text requests may remain stored as non-executable ideas,
but they must never be labelled live or scheduled.

## What admins see

The Agents page is read-only. An admin can see:

- agent name and description;
- enabled, disabled, or blocked;
- target groups and recipient roles;
- trigger or schedule;
- delivery channel;
- last run and next run;
- selected, eligible, sent, suppressed, and failed counts; and
- a plain blocker such as missing consent, template, endpoint, or transport.

The page has no create, edit, publish, or delete controls.

The API returns the same typed agent model with:

```json
{
  "definition_source": "code",
  "editable": false
}
```

This keeps a future UI easy: later, a write API and versioned database
repository can produce the same `AgentDefinition` model without changing the
scheduler, group resolver, admin cards, or communications pipeline.

## First agents

### 1. Weekly farm reflection

- Audience: selected farmer groups.
- Channel: direct WhatsApp.
- Uses the existing weekly/daily reflection workflow.
- Accepts text, voice, and image evidence.
- The existing interpreter creates a cited typed draft.
- The sender confirms the draft.
- An admin publishes it to the farm record.

This is the main loop from the LoopMessage foundation.

### 2. No update watch

- Audience: admins and field workers for the relevant group.
- Trigger: no reviewed/reported update inside a fixed supported window.
- Starts as an in-app admin item.
- May later use a reviewed direct-message template.

### 3. Urgent reported problem

- Audience: the group's responsible admin and assigned field worker.
- Trigger: a new reported urgent problem or canonical critical exception.
- Creates one immediate in-app alert.
- Direct WhatsApp is allowed only after the exact template, consent, and
  fallback owner are ready.

No agent diagnoses a problem, recommends treatment, completes work, changes a
role, or directly writes farm truth.

## Recipient rule

For every run:

1. Load the code-defined agent.
2. Resolve active people in its groups.
3. Filter to the configured recipient roles.
4. Deduplicate by person across overlapping groups.
5. Resolve exactly one verified direct endpoint.
6. Reuse the existing communication workflow and outbox.
7. Immediately before sending, recheck group membership plus all existing
   identity, scope, consent, template, and transport rules.
8. Suppress safely if anything changed.

One person in three selected groups receives one update, not three. The run
retains all three group reasons for admin explanation.

## Very small implementation sequence

### Step 1 — groups

- Add the two group tables to PostgreSQL and the SQLite mirror.
- Add group/member read services.
- Add the group check to communication recipient resolution.
- Test multiple groups, ended memberships, district derivation, and person
  deduplication.

### Step 2 — code registry and admin visibility

- Add the typed `AgentDefinition` registry.
- Make `GET /api/v1/agents` return registry definitions plus runtime state.
- Make the Agents page read-only.
- Remove the request/edit controls.
- Show groups, schedule, latest run, delivery counts, and blockers.

### Step 3 — run through the existing foundation

- Let the scheduler evaluate enabled definitions.
- Freeze one recipient snapshot per run/person.
- Create existing interaction/outbox records for eligible recipients.
- Keep inbound replies, evidence, interpretation, confirmation, admin review,
  and publication exactly in the LoopMessage foundation.
- Do not add a second sender, worker, retry loop, or AI path.

## Go-live order

1. Show the code-defined agents to admins with all delivery channels disabled.
2. Run `No update watch` in-app for one district group.
3. Prove overlapping-group deduplication and correct RBAC.
4. Enable one weekly farm-reflection agent for a very small reviewed farmer
   group after the main LoopMessage canary and activation gates pass.
5. Expand groups and cadence only after clean delivery, opt-out, review, and
   publication evidence.

## Launch blockers

- A reviewed provider/phone mapping resolves exactly one canonical person;
  an unknown phone cannot create a person, role, or group membership.
- Group membership cannot grant portal authority.
- A farmer sees only their own farm/allocation prompt.
- A field worker sees only assigned operating context.
- An admin view never exposes a bulk phone list or raw conversation archive.
- Overlapping groups create one recipient.
- Ended membership or revoked consent suppresses an unreserved send.
- Unknown provider outcomes are reconciled and never blindly resent.
- Delivery/read status never becomes work completion or farm truth.
- Every farm update still requires the confirmation and admin-publication
  boundary defined by the main LoopMessage foundation.

## Later UI

When group and agent editing becomes frequent, add:

- versioned agent definitions in the database;
- manager write APIs using the same typed schema;
- group membership and agent editors; and
- preview/publish/pause controls.

That is a later authoring layer only. The group resolver, recipient snapshots,
scheduler, outbox, LoopMessage worker, interpreter, and admin review path stay
the same.
