# Current product surface

**Reviewed:** 11 August 2026
**Purpose:** the short, current contract for the shipped AGRO CEO manager
experience. It supplements the durable architecture and PRDs; it does not
rewrite dated source inventories, plans, or discovery notes.

## The manager's five primary places

| Place | Job | First useful decision | Keep out |
|---|---|---|---|
| **Today** | Orient to the field day. | Open the most material current signal. | A KPI wall or an activity feed. |
| **Field** | See where field evidence is concentrated. | Switch one lens, filter to a cohort, inspect a location. | A claimed farm boundary or a diagnosis. |
| **Farmers** | Find a reviewed or reported farmer relationship. | Open the right profile or filtered list. | A merged Farms/Farmers object or a copied CRM. |
| **Insights** | Decide what changed and what evidence is still missing. | Follow a linked decision surface. | A generic analytics dashboard. |
| **Campaigns** | Govern WhatsApp operations and prepare a bounded, source-defined farmer audience. | Review one farm reflection, resolve one escalation, or choose one reviewed cohort. | A marketing blast, conversation archive, or unreviewed contact list. |

`/actions` is a supporting owner queue, reached from a decision link or the
command bar. It is not a sixth primary navigation item. `/settings` governs
access; `/farms` and `/fields` remain distinct supporting record routes.

## Today: a small owner pulse

Today shows at most three salient updates at a time. They are chosen from
different categories where possible—field risk, coverage, source/data quality,
or business proof—so three variants of the same alert do not crowd out the
next decision. The operating record revalidates hourly and when the manager
returns to the tab; each pulse retains its source limitation and opens the
relevant destination.

The highest-ranked pulse stays still until the manager chooses another; the
product does not rotate executive information automatically. `Why now?`
states the exact ranking basis and reporting boundary. Opening a pulse marks
that revision as reviewed in the private browser session and temporarily
lowers its rank. When nothing meets the owner-attention threshold, Today says
so explicitly and shows when the record was checked rather than disappearing.

After a current revalidation, Today names up to three material count changes
from the previously cached operating record—such as newly filed visits, a
change in rolling 14-day reach, or movement in the priority-decision queue.
No-change comparisons stay out of the interface. The daily brief can also be
copied as a short, factual meeting note. It includes reporting windows, exact
link quality when available, accountable-work counts, and the purchase-proof
limitation; it includes no private record identifiers or generated analysis.

## Field: one map, three lenses

The Field map has three in-map lenses:

- **Disease:** red means a disease report; green means no disease reported in
  that record. It shows reported observations, not prevalence or diagnosis.
- **Active:** shows open source work and recently checked locations. It is
  source activity, not accountable workload.
- **Compliance:** shows reported fertilizer/pesticide input context and its
  approval state when available. It is a review cue, never an export or
  residue-compliance verdict.

Circles grow with the relevant nearby activity for the selected lens. Light
dashed boxes are automatic local-pattern groupings; they help scan a map and
never define a territory, field boundary, or causal cluster. The normal map
filters are type, reporting window, and specific evidence states such as
disease reported, no disease reported, L7D visits/activity, and open tasks.

## Insights: the decision boundary

Insights holds the concise operating picture: reach, field signals,
accountable work, input-review cues, PO filing rhythm, source queue age, and
place watchlists. Each item links to the surface where the manager can inspect
it.

The **Season scorecard** intentionally keeps two evidence sets side by side:

1. field reach in the last 14 days, including exact farmer identity-link
   quality; and
2. a reviewed, published aggregate season purchase snapshot.

It must never present their relationship as a conversion rate. The current
purchase snapshot retains only aggregate growers, harvest, purchase quantity,
and share. It cannot say whether a recently visited farmer was one of the
growers in that snapshot.

## Work and source task status are different

**Accountable work** is canonical operating work with a reviewed scope, named
owner, due date, and audited lifecycle: plan → work → submit → accept.

TrackWick's pending/in-progress state is useful source context, but it does
not prove an owner, due commitment, acceptance, or capacity demand. The owner
queue shows them separately. It also lists only exactly linked farmers outside
the 14-day coverage window; unmatched source codes remain aggregate-only.

## Command bar

`⌘K` / `Ctrl+K` is the fastest way to find a farm, farmer, field worker, or
reported place, jump to a useful filtered operating view, or ask one common
operating question. Ask maps ordinary language into the same finite,
read-only projections used by the manager WhatsApp command boundary: operating
summary, reported disease, visit coverage, or one exactly named reviewed farm.
Every answer names its source, as-of time when available, limitations, and
decision links. It cannot execute SQL, call arbitrary tools, create work, or
alter a source fact. The server audits the selected intent and result without
retaining raw question prose. Recent record openings remain local to the
browser session and clear on logout.

## Campaigns: the manager communication control plane

Campaigns begins with one contact-free operations view: transport readiness,
delivery attention, daily reflections awaiting human review, published/paused
workflow versions, and open escalation resolution. A manager can view retained
crop photos, play a private voice memo, record the three reviewed answers, and
publish the reflection into the Farm timeline without re-keying evidence.
Publishing atomically closes the reflection's underlying communication
candidates so completed work does not remain as false inbox noise.

The screen can pause a published workflow and resolve an escalation with a
named note. It cannot activate an unproven transport, expose phone numbers, or
search raw conversations. Readiness distinguishes safe inbound processing from
proactive outbound eligibility: the current LoopMessage adapter keeps outbound
locked until its exact proactive-template request contract is implemented from
sandbox evidence.

## Browser and source safety

The browser uses same-origin `/api/v1/*` routes through the FastAPI kernel. It
does not receive a database connection, TrackWick credentials, raw source
codes, task IDs, GPS, contacts, raw forms, or private evidence.

`GET /api/v1/trackwick/farmer-coverage` is operating-read protected. Its
identity crosswalk happens only in the private backend: a published
`farmer_code` is matched exactly to the same source's provider identifier.
The browser receives safe profile IDs/names for exact links; unmatched codes
are returned only as counts. No fuzzy name, village, or GPS match is allowed.

## The next proof to add

The highest-value next connection is a reviewed, one-to-one field/farmer/season
link on both field coverage and procurement capture. Only then can the product
truthfully measure a field-to-purchase cohort. Until then, the scorecard's
separation is the correct answer.
