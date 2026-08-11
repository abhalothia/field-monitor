# AGRO CEO operating architecture

**Status:** canonical product and data contract for the Fortune Rice manager
experience.

## The simple model

AGRO CEO turns the current Fortune field programme into an operating loop:

```mermaid
flowchart LR
  S["TrackWick, farm manifests, reviewed evidence"] --> N["Private normalisation\nsource + time + limitation"]
  N --> R["Reviewed operating record\nfarm · field · crop season · people"]
  R --> D["Manager surface\none clear next move"]
  D --> O["Owned follow-through\nand retained outcome"]
  O --> R
```

The diagram is intentionally not a pipeline into an opaque score. A source
can add *context*; a named review and evidence gate are required before it
becomes an operating fact.

## The primitives

| Primitive | The stable meaning | Headline metric in the manager view | Never infer it from |
|---|---|---|---|
| **Operating unit** | The Fortune programme or managed operating context. | Current scope, not a performance score. | A public company profile or dashboard label. |
| **Farm** | A reviewed physical operating record. | Area when known; otherwise open field work. | A source village, farmer visit, or coverage count. |
| **Field** | The operational block the team can run as one unit. | Its active crop season and latest reviewed fact. | A GPS point without reviewed provenance. |
| **Crop season** | A crop/cultivar on part of a field in one season. | The next stage/work or evidence gap. | A timeless crop label on a person. |
| **Farmer** | A reviewed programme relationship. | Scoped fields/relationship context. | A visit, `customerIden`, phone number, or purchase line. |
| **Field worker** | A reviewed person with a time- and scope-bound role. | Open work and filed activity, separately labelled. | A productivity row alone. |
| **Inbox item** | A decision, exception, or promise needing follow-through. | Priority, owner, due date, state. | A raw event or notification. |

The durable common key is the **season crop allocation**: crop and cultivar on
a defined part of a field for one season. Work, observations, evidence,
exceptions, interventions, harvest, quality, and learning connect to it when
they have field/crop context.

## The manager experience

The primary navigation has five places. Supporting routes are reached when a
decision needs them; they are not competing tabs.

| View | Starts with | One thing the manager can do | What stays out |
|---|---|---|---|
| **Today** | The current field moment and a short rotating owner pulse. | Open the most material next decision. | KPI walls, health scores, and task noise. |
| **Field** | A source-evidence map with Disease, Active, and Compliance lenses. | Filter, inspect, and compare a local pattern. | A farm boundary, diagnosis, or causal hotspot. |
| **Farmers** | Reviewed relationships and safe reported profiles. | Find and open the right person record. | A merged Farms/Farmers object or copied CRM. |
| **Insights** | The concise operating picture and its evidence gaps. | Follow a decision to its supporting surface. | A generic analytics dashboard. |
| **Campaigns** | WhatsApp readiness, workflow health, reflection review, escalation resolution, and bounded source-defined audiences. | Review one farm update, resolve one escalation, or choose one reviewed cohort. | A conversation archive, unreviewed contact list, or marketing blast. |

`/actions` is the supporting **Accountable work** route. It shows canonical
work with a reviewed scope, owner, due date, and audited lifecycle; TrackWick
task state appears only as separate source reference. `/settings` remains the
manager-access boundary. `/farms` and `/fields` remain distinct record routes,
not replacements for Farmers.

The global command surface also provides manager-only **Ask**. It maps a
question to a finite prepared read projection—operating summary, disease
reports, visit coverage, or an exact reviewed farm—and returns source, as-of,
limitations, and links. Only an active portal `owner` or `admin` can use it.
Raw prose is not retained, and the boundary has no SQL, arbitrary tool, or
write capability. Until every underlying projection is portal-keyed, it fails
closed unless exactly one active portal exists.

Cards are deliberately small. Each shows the object's name, one headline
metric, and only the characteristics that explain that metric. Opening a card
reveals the same record in place and, for a field, connects the Inbox to the
relevant decisions. There is no separate detail maze.

## The three truths on Home

Home is not a dashboard. It states only the current values that matter to the
COO's operating intent:

| Truth | It can say | It must not say |
|---|---|---|
| **Supply** | *Farmer reach* in the last 14 days and, once published, an aggregate season purchase share = Fortune purchase quantity / reported harvest. | Reach is purchase share; aggregate purchase share is a field-to-purchase conversion or regional market share. |
| **Proof** | Number of reported chemical events. | Compliance, residues, or EU-export readiness without the approved schedule, lot/application evidence, and applicable verification. |
| **Crop** | Dated signal observations in the stated window. | Diagnosis, prevalence, treatment efficacy, or a prediction of loss. |

The lead message above those values follows a simple ordering: fresh
high/critical field signal first, then worker filing/coverage failure, then
overdue farmer coverage. It always sends the manager to the view where the
next move belongs.

## Map contract

The visual map is a confidence boundary, not decoration.

- Only manager-reviewed field points or boundaries from a published farm
  manifest can appear as farm records.
- TrackWick task GPS, source villages, programme coverage, procurement
  aggregates, and public company locations never become farm pins.
- An empty map says why it is empty rather than inventing a cluster.
- A field click opens that field's record; it does not expose raw source
  identifiers, people, or coordinates beyond the authorised manager surface.

## Data contract: source to decision

| Layer | What belongs there | Who can change it | What the manager sees |
|---|---|---|---|
| **Private source receipt** | TrackWick response, CSV import, evidence artifact. | Approved server ingest only. | Nothing raw. |
| **Normalised context** | Visit, issue observation, reported pesticide event, officer activity. | Deterministic mapping with source version. | Aggregates and limitations. |
| **Reviewed operating record** | Farm/field geometry, crop season, people and assignments, accepted signals. | Named manager/reviewer through the governed path. | Primary places and linked supporting routes. |
| **Outcome and follow-through** | Purchase capture aggregate, decision, work, exception, proof, season learning. | Named accountable person. | Home truth or Inbox item. |

The private layer always retains source, observed time, received time, mapping
version, freshness, and limitations. The browser does not receive provider
credentials, task identifiers, raw GPS, mobile numbers, photos, or source
rows.

### Farm Truth review boundary

TrackWick evidence stays in the private source layer and is read-only to the
Farm Truth workflow. A refresh discovers candidates only from the already
ingested typed tables; it neither calls TrackWick nor copies, corrects, or
overwrites those source records.

The manager-reviewed Farm Truth decision is the only bridge from that evidence
to canonical parcels, operational blocks, crop allocations, scoped people
relationships, and rights to operate. `Accept` creates one traceable canonical
set, reviewed source links, and an audit event in one transaction. `Needs
evidence` and `Reject` record accountable review state but make no canonical
farm claim.

Canonical Farm Truth and map publication remain separate reviews. Home and
Farms maps consume only geometry from a separately reviewed, published farm
manifest. An accepted Farm Truth record without published reviewed geometry
therefore remains a valid operating record and does not become a pin or
boundary. TrackWick GPS, addresses, village labels, media locations, and other
source evidence are never map input.

## What is live, what is gated

| Capability | State | Gate before it becomes live Fortune data |
|---|---|---|
| Manager UI and local non-empty fallback | Ready | None; it is read-only and creates no record. |
| Reviewed farm map/cards/table | Ready in code | Published manager-reviewed farm manifest with geometry provenance. |
| Reviewed people/relationships | Ready in code | Named people, scoped roles, effective dates, and approval. |
| TrackWick read-only context | Adapter verified; import intentionally blocked | Real accountable Fortune manager record plus sanctioned server-only credentials. |
| Purchase capture | Aggregate snapshot available only after review/publish | One reviewed seasonal harvest/purchase snapshot. A field-to-purchase cohort still needs an exact shared farmer/season link. |
| Export-ready proof | Not claimed | Approved kit/schedule, product/lot/application evidence, and any required compliance/lab process. |
| Disease steering | Signal and assignment only | Agronomist review; no automatic diagnosis or treatment recommendation. |

## First real-data handoff

The shortest honest activation sequence is:

1. Name the accountable Fortune manager and create their reviewed people
   record.
2. Place the TrackWick configuration in server secrets and run a manager
   refresh; the importer fails closed if the owner is wrong.
3. Choose one operating unit and season, then review candidates individually
   through Farm Truth. The first-session success criterion is **25 accepted,
   evidence-backed records**, not a bulk import.
4. Separately review and publish a farm manifest containing only geometry
   Fortune is permitted to use. This publication, not TrackWick evidence or
   Farm Truth acceptance by itself, supplies Home and Farms maps.
5. Complete the 25-record manager review and its checks before production
   rollout; do not use deployment as the review environment.
6. Publish a one-season purchase capture if the business wants to show an
   aggregate purchase share; add exact shared farmer/season links before
   calling it a field-to-purchase result.
7. Add evidence-backed compliance sources before showing any export claim.

That is enough to make the product more valuable than the current daily
report without pretending to know more than Fortune's data proves.

## Design rules

- Fewer objects, not more tabs.
- One plain-language heading, one primary action, and one visible limitation
  per page.
- Use the Field map only for clearly labelled source evidence or reviewed
  geometry; use Cards/Table to compare objects; use Accountable work to decide.
- Translate the interface completely; preserve source-entered names, crop
  varieties, dates, and units as facts.
- A quiet empty state is better than a fictional farm, person, score, or pin.

For the durable schema and detailed evidence rules, use
[PRD-SYSTEM-SPINE.md](PRD-SYSTEM-SPINE.md). For source-specific operational
contracts, use the linked documents in the [FFL documentation index](README.md).
