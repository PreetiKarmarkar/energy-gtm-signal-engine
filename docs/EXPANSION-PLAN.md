# Strategic expansion plan: from ERCOT signal engine to energy GTM intelligence platform

**Status:** plan only. No application code, scoring logic, or pipeline module has been
modified to produce this document.
**Written:** 2026-12-03, against the build dated 2026-12-01 (ERCOT GIS Report November
2026, EIA-860M `october_generator2026.xlsx`).
**Source probes in this document were run on 2026-12-03** and are reproducible with the
commands in appendix A.

---

## 0. The finding that shapes this plan

The product answers one question: **which company should I call, and what do I say?**
That question requires a named company. So before planning anything, I checked every
candidate interconnection queue for a column that names the developer or interconnection
customer — not the transmission owner whose grid the project joins, which is a utility
and not the buyer.

**Most ISOs do not publish the developer.**

| Source | Reachable | Format | Names the developer? | Verified how |
|---|---|---|---|---|
| **ERCOT** GIS Report | yes | xlsx | **Yes** — Interconnecting Entity | in production today |
| **EIA-860M** | yes | xlsx | **Yes** — utility / plant owner | in production today |
| **NYISO** | yes | xlsx, 484 KB | **Yes** — "Developer/Interconnection Customer" | parsed all 9 sheets |
| **CAISO** | yes | xlsx, 385 KB | **No** — 6 columns, no party at all | parsed all 3 sheets |
| **SPP** | yes | csv, 242 KB | **No** — 27 columns; "TO at POI" is the utility | parsed 1,021 rows |
| **MISO** | yes | json, 2.4 MB | **No** — 23 fields; `transmissionOwner` only, and `county`/`state` largely blank | parsed 4,113 rows |
| **PJM** | page only | — | **Unverified** — export is `javascript:void(0)`; the one party column is "TO" | landing page read; file URL not obtainable |
| **ISO-NE** | page only | — | **Unverified** — a `Dev` column is documented, contents unknown | landing page read; file URL not obtainable |
| **LBNL "Queued Up"** | **403** | — | **Unverified** — refuses automated clients | blocked |
| **EIA-861** | yes | page | utility-level, annual aggregates; no project buyer | page read |
| **FERC eLibrary** | yes | page | docket parties are named but unstructured | page read |

Three consequences, and they drive every section below.

1. **ERCOT is unusual, not typical.** The existing product works because ERCOT happens
   to publish the interconnecting entity. "Add six more ISOs" is not an incremental
   change of scale — for CAISO, SPP and MISO it is impossible at the account level, with
   any amount of engineering.
2. **The obvious expansion is not the best one.** The highest-value, lowest-risk first
   move is not a new ISO at all. It is **EIA-860M, which this repository already
   ingests, already parses, and already filters down to Texas.** EIA-860M names the
   owner of every operating generator in the United States. Removing a state filter on
   a working module buys genuine national coverage of operating assets — and operating
   assets are exactly the buyer that the Operations & Maintenance seller categories
   need and that a queue dataset cannot describe.
3. **Several requested seller categories cannot be supported by any source evaluated,**
   and the brief requires those to be named rather than faked. Section 4 names 14 of
   the 30.

---

## 1. Current product and data coverage

### What exists

A 3,646-line Python-and-HTML pipeline that builds a single self-contained page.

| Module | Lines | Role |
|---|---|---|
| `pipeline/sources/ercot_queue.py` | 516 | ERCOT MIS listing + GIS Report xlsx parsing |
| `pipeline/sources/eia_860.py` | 361 | EIA-860M monthly generator inventory |
| `pipeline/normalize.py` | 328 | company canonicalization, queue stage, technology |
| `pipeline/scoring.py` | 702 | six-component model, five seller profiles, action matrix |
| `pipeline/history.py` | 317 | month-over-month report diffing, event attribution |
| `pipeline/profiles.py` | 323 | per-company rollup and "why now" evidence |
| `pipeline/outreach.py` | 310 | all seller-facing prose (added in the UX redesign) |
| `pipeline/build.py` | 424 | orchestration and dataset export |
| `pipeline/selftest.py` | 188 | 10 dataset invariants |
| `app/template.html` | 933 | three-screen workflow |

### Data coverage today

- **Geography:** Texas only. 192 counties.
- **Market:** the ERCOT interconnection queue — 1,697 active projects, 450,045 MW,
  1,232 distinct companies.
- **Operating fleet:** EIA-860M, filtered to Texas; 56 of the 1,232 queue companies
  matched to an existing fleet.
- **Technologies:** Storage 155,250 MW, Solar 152,952 MW, Gas 88,262 MW, Wind 49,262 MW,
  Nuclear 2,657 MW, plus Hydro and others.
- **History:** 3 month-over-month transitions from 4 retained GIS Reports.
- **Update cadence:** ERCOT monthly, EIA-860M monthly. Next report expected 2027-01-01.

### Scoring architecture (to be preserved)

Six components, weighted per seller, aggregated project → company over addressable
projects only:

| Component | Default weight |
|---|---|
| ICP fit | 25 |
| Buying window | 25 |
| Project viability | 20 |
| Momentum | 15 |
| Size | 10 |
| Relevant project count | 5 |

Opportunity signal and **data confidence are scored separately** and crossed into a
five-tier action matrix. Current distribution: outreach 20, verify 86, enrich 326,
monitor 169, deprioritize 631. Confidence: High 39, Medium 245, Low 948.

This separation is the most valuable thing in the repository and section 5 preserves it
unchanged.

### The honest limits of the current build

- One ISO, one state. The product cannot claim US coverage and the README does not.
- Only 39 companies reach High confidence — 3% of the list. The scarcity is real and is
  surfaced rather than smoothed.
- Five seller categories, all generation-development-facing. Nothing serves a seller
  whose buyer is an operating asset owner, a utility, or a commercial end user.
- **ERCOT is hard-wired well past the ingestion layer.** `grep -ci ercot`: `build.py`
  28, `ercot_queue.py` 36, `scoring.py` 15, `normalize.py` 6, `history.py` 4,
  `outreach.py` 3, `profiles.py` 3, plus `app/template.html`. The "source module"
  abstraction stops at ingestion; everything downstream assumes a single ISO's queue.
  This is the single largest piece of technical debt standing in the way of expansion,
  and it is Phase 2.

---

## 2. Proposed energy market coverage

Per the brief, five segments, electricity utilities included where relevant, and
**water, wastewater, and oil & gas exploration/refining excluded.**

| Segment | Sub-domain | Best available source | Company named? | Verdict |
|---|---|---|---|---|
| **Power generation** | gas, coal, nuclear, hydro | EIA-860M (operating), ERCOT/NYISO queue (new build) | yes | **Phase 1 + 3** |
| **Renewable generation** | solar, wind, geothermal | ERCOT/NYISO queue, EIA-860M | yes | **Phase 1 + 3** |
| **Energy storage** | utility-scale batteries | ERCOT/NYISO queue, EIA-860M | yes | **active today** |
| **Grid infrastructure** | transmission, distribution, substations | queue POI/substation fields; FERC | **partly** — queues name the interconnecting substation and transmission owner, not a transmission project developer | **inferred only; see §7** |
| **Distributed energy** | microgrids, VPP, backup gen, demand response | EIA-861 (annual, utility aggregate), state DER programs | **no company-level buyer** | **not supported; disclosed** |

**Electricity utilities** enter as named entities through EIA-860M (plant owner /
operator) and as transmission owners in every queue. That makes utility-facing selling
feasible for operating assets. It does not make distributed-energy selling feasible,
because no evaluated source names the commercial or industrial buyer of a microgrid or a
demand-response program.

Honest statement of coverage after the full roadmap: **two interconnection markets
(ERCOT, NYISO) plus the national operating generation fleet.** That is not "national
coverage of the US power sector" and the product must not say it is.

---

## 3. Data source feasibility assessment

Evaluated on the six criteria the brief names. Scores: ●●● strong, ●● usable, ● weak,
✗ unusable.

| Source | Access | Data quality | Geography | Frequency | Company ID | Commercial relevance | Verdict |
|---|---|---|---|---|---|---|---|
| **ERCOT GIS** | ●●● xlsx, stable listing API | ●●● typed, INR-keyed | ● TX only | ●●● monthly | ●●● interconnecting entity | ●●● queue = pre-build buying window | **in production** |
| **EIA-860M** | ●●● xlsx, monthly | ●●● plant/generator keyed, owner named | ●●● **all 50 states** | ●●● monthly | ●●● utility + owner | ●●● operating fleet = O&M/service buyer | **PHASE 1 — highest value** |
| **NYISO** | ●●● xlsx, 9 sheets | ●● sheet-dependent headers | ● NY only | ●● ~monthly | ●●● "Developer/Interconnection Customer"; also **"Developer Name" on a separate Load Projects sheet** | ●●● second queue market + data-centre load signal | **PHASE 3** |
| **ISO-NE** | ● file URL not reachable without a browser session | ? | ● New England | ●● ~monthly | **? `Dev` column documented** | ●● | **PHASE 4 — verify first** |
| **PJM** | ● export is a JS action, no file href; Data Miner 2 is membership-gated and marked "internal use only, redistribution prohibited" | ? | ●●● 13 states | ●● | **? "TO" is the utility** | ●●● largest queue if obtainable | **PHASE 4 — verify, and check licence** |
| **LBNL Queued Up** | ✗ **403 to automated clients** | ●●● harmonized, research-grade | ●●● national | ● annual | ? likely project-level only | ●● good for priors, poor for live signal | **PHASE 4 — reference only** |
| **CAISO** | ●●● xlsx | ● 6 columns total | ● CA | ●● | **✗ no party column** | ✗ cannot identify an account | **rejected as an account source** |
| **SPP** | ●●● csv | ●● 27 typed columns | ●● 14 states | ●● | **✗ no developer** | ✗ | **rejected as an account source** |
| **MISO** | ●●● clean JSON API | ● `county`/`state` largely blank | ●● 15 states | ●● | **✗ `transmissionOwner` only** | ✗ | **rejected as an account source** |
| **EIA-861** | ●●● | ●● utility aggregates | ●●● national | ● **annual** | ● utility, not buyer | ● no project-level signal | **not planned** |
| **FERC eLibrary** | ●● | ● unstructured documents | ●●● national | ●●● continuous | ●● parties named in prose | ●● regulatory signal, heavy NLP | **not planned; see §7** |
| **Procurement / investment announcements** | ●● press, no structured feed | ✗ unverifiable, no primary key | — | irregular | ●● named in prose | ●●● strong intent signal **if true** | **rejected — see below** |

### Two explicit rejections

**CAISO, SPP and MISO are rejected as account sources, not as data.** They are reachable
and clean. They simply do not say who the developer is, and the brief forbids
fabricating company information. They could later serve as *market context* ("California
added 4 GW of storage to its queue this quarter") on a clearly separate screen. They
must never populate an account list, because any company name attached to those rows
would be invented.

**Public procurement and investment announcements are rejected for now.** They are the
most commercially attractive signal in the brief and the most dangerous. They have no
primary key, no schedule, no schema, and no way to verify that a reported deal happened.
Ingesting press releases into a dataset that drives outreach copy is the single most
likely way this product would end up asserting a procurement budget or a buying
intention that does not exist. Excluded until there is a structured, attributable feed.

**And one licence flag:** PJM's Data Miner 2 page states the data is for internal use and
that redistribution without an active PJM membership is prohibited. Even if PJM names
developers, publishing it in a public dashboard may not be permissible. That must be
resolved before engineering, not after.

---

## 4. Seller category and buying-signal mapping

30 subcategories across 8 groups. Each is validated against data that actually exists.
**5 are active, 11 become supportable, 14 cannot be supported and are disclosed as
unsupported rather than shipped.**

### 4.1 Active today (validated, unchanged)

| Subcategory | ICP | Buying signal | Window | Titles |
|---|---|---|---|---|
| Grid software | queue developer, pre-COD | project approaching energization | 0–18 mo to COD | VP Operations, Dir. Asset Mgmt, Head of Digital Systems |
| Battery storage equipment | storage developer | storage project pre-specification | 9–24 mo | VP Engineering, Dir. Procurement, Head of Storage Dev |
| EPC services | developer with IA progress | scope award window | 12–30 mo | VP Construction, Dir. Project Dev, Head of Procurement |
| Asset maintenance (O&M) | owner of assets at/near COD | handover from construction | 0–12 mo and operating | Dir. Asset Mgmt, VP Operations, O&M Manager |
| Interconnection consulting | developer early in queue | study/queue-position decisions | 18–48 mo | Dir. Interconnection, VP Development, Transmission Mgr |

### 4.2 Supportable (activate on the roadmap)

| Subcategory | Unlocked by | Signal | Confidence in the mapping |
|---|---|---|---|
| Asset management | **Phase 1** EIA national fleet | fleet size, plant age, owner concentration | high |
| Inspection & monitoring | **Phase 1** | operating fleet by technology and age | high |
| Equipment repair | **Phase 1** | ageing fleet, technology mix | medium — no outage or failure data |
| Energy analytics & AI | Phase 1 + existing queue | fleet scale + new build in parallel | medium |
| Solar equipment | existing queue | solar project pre-procurement | high — same architecture as storage, different multiplier |
| Wind equipment | existing queue | wind project pre-procurement | high |
| Generators (gas) | existing queue + Phase 1 | gas project pre-order; fleet replacement | high |
| Electrical engineering | existing queue | IA signed, design phase | medium |
| Infrastructure construction | existing queue | construction-stage projects | medium |
| Energy strategy consulting | Phase 1 + queue | portfolio growth, delay clusters | medium |
| Transformers & electrical equipment | existing queue | every project needs them | **low — flag it.** The queue holds no balance-of-plant detail, so the model cannot distinguish one project's transformer need from another's. Activating this would rank by project size alone and dress it as insight. Build only with a stated caveat, or not at all. |

### 4.3 Not supported — to be shown as unsupported, with the reason

The brief requires these to be identified rather than filled with misleading output.
Each is listed with the specific data that is missing.

| Subcategory | Why no evaluated source supports it |
|---|---|
| Cybersecurity | no source carries a security posture, incident, or compliance-deadline signal |
| Energy management systems | buyer is a building or facility owner; no C&I or building dataset ingested |
| Virtual power plants | needs DER-program enrolment data; EIA-861 is annual utility aggregate with no company buyer |
| Demand response | same — no company-level buyer in any evaluated source |
| Microgrids | buyer is a campus, hospital, or industrial site; absent from all sources |
| Energy trading & optimization | needs market price, settlement and position data; none ingested |
| Project financing | needs capital structure, financing status, sponsor equity; not published in queues |
| Infrastructure investment | same |
| Energy insurance | needs coverage, loss, and risk data; none exists publicly at project level |
| Carbon management | needs emissions commitments or inventories; not in generation datasets |
| Energy audits | buyer is a C&I facility; absent |
| C&I energy efficiency | same |
| Regulatory consulting | FERC filings are unstructured prose; no reliable company-to-need mapping without NLP that would itself be inference |
| Environmental consulting | needs permitting and environmental review status; not ingested |

**Product requirement:** these 14 appear in the Screen 1 taxonomy, visibly marked
unsupported, with the missing data named. Showing them greyed out with an honest reason
is more useful to a seller than hiding them, and far more useful than generating a
plausible-looking list of accounts from data that cannot support it.

---

## 5. Recommended technical architecture

### Principle

Preserve the validated scoring architecture. Add a **second scoring basis** rather than a
second scoring model, because the new market genuinely differs in one respect only: a
queue project has a *future* commercial operation date and an operating plant does not.
That is a buying-window difference, not a new model.

### 5.1 Decouple source from pipeline (Phase 2, prerequisite for everything)

Introduce a normalized intermediate record that every source produces, so that nothing
downstream of ingestion names an ISO:

```
Project:   source_id, source_name, native_key, company_raw, company_key,
           capacity_mw, technology, state, county, stage, stage_rank,
           cod, months_to_cod, has_ia, asset_state ∈ {queued, under_construction, operating},
           observed_at, source_url
Asset:     source_id, native_key, owner_raw, company_key, capacity_mw,
           technology, state, county, online_date, asset_state = operating
```

`asset_state` is the one new field that matters. It lets `scoring.py` apply the existing
buying-window function to queued projects and an **age-based window** to operating
assets, without a second model and without touching the six component weights.

Required refactors, all mechanical:
- `scoring.py` — replace 15 ERCOT references with `source_name` from the record.
- `build.py` — replace 28 references; iterate a source registry instead of two imports.
- `outreach.py` — replace 3 hard-coded "ERCOT queue" phrases with the record's source
  name. Every generated sentence then names its own source correctly.
- `history.py` — generalize INR diffing to `(source_id, native_key)`.
- `app/template.html` — source label becomes data, as weights already are.

### 5.2 Normalization and deduplication across sources

The existing canonicalizer (legal-suffix stripping, brand prefixes, explicit subsidiary
exceptions, **no fuzzy matching**) is the right foundation and its conservatism must
survive. Cross-source matching adds exactly one rule: two records merge only on an
**exact canonical key match**. A near-match is recorded as a *candidate* and surfaced for
review, never merged silently. Wrongly merging two developers would corrupt an account
list in a way a seller could not detect.

### 5.3 History and the intelligence feed

`history.py` already does the hard part for ERCOT: diff two monthly snapshots by key and
classify the direction of every change. Generalizing it per source gives the feed in
section 7 of the brief for free.

**Frequency honesty is an architectural constraint, not a copy decision.** Each source
carries its own `cadence` and `last_published`. A feed item may only be dated to its
source's actual publication, and the feed must state the window it covers. ERCOT and
EIA-860M are monthly. The feed is therefore a **monthly briefing**, and the UI must say
so. Presenting monthly data as daily news would be the clearest possible version of the
dishonesty the brief prohibits.

### 5.4 What stays exactly as it is

- The six components and their per-seller weights.
- The separation of opportunity signal from data confidence.
- The five-tier action matrix and its thresholds.
- Single source of truth: weights exported from Python; the page renders strings and
  never assembles a judgement.
- `verify_browser_math()` build-time assertion and the 10 invariants in `selftest.py`,
  extended to cover each new source.

---

## 6. Prioritized implementation roadmap

Ordered by value ÷ risk, not by ambition. Each phase ships a working product.

### Phase 1 — National operating fleet (EIA-860M, all states) ★ do this first

**Why first:** highest value, lowest risk, no new source. The module exists, is live, and
is already parsing the national workbook — it then filters to Texas. Lifting that filter
takes the product from one state to **all 50**, from ~2,500 Texas generators to the
entire US operating fleet, each with a named owner.

It also closes the gap the user flagged: O&M, asset management, inspection and repair
sellers target *operating* assets, and a queue cannot describe one.

- Un-filter `eia_860.py`; retain state as a dimension.
- Add `asset_state = operating` and an age-based buying window.
- Activate: asset management, inspection & monitoring, equipment repair, energy
  analytics, and strengthen O&M with real national evidence.
- Extend `selftest.py` with per-state invariants.
- **Ship.** Honest claim: "national operating fleet, plus the ERCOT development queue."

### Phase 2 — Source abstraction refactor

No user-visible change. Pure debt repayment, and the gate on every later phase. Normalized
`Project`/`Asset` records; remove ~60 ERCOT references downstream of ingestion; source
registry in `build.py`; source name becomes data in the UI. Tests must pass with byte-
identical scores for the ERCOT dataset — that is the acceptance criterion.

### Phase 3 — NYISO queue

The second market whose queue names developers. Parse `Interconnection Queue`,
`Cluster Projects`, `Load Projects`, `Withdrawn`. The **Load Projects** sheet is a
distinct prize: it names developers of large new load, which is the data-centre
interconnection signal, and it has no analogue in the current product.

Ships a two-market account list and the first cross-source deduplication.

### Phase 4 — Verify the unresolved three

Time-boxed investigation, not committed engineering:
- **PJM** — obtain the definitions workbook; confirm whether any column names the
  customer; **resolve the redistribution licence before writing a parser.**
- **ISO-NE** — obtain the queue export and determine what `Dev` contains.
- **LBNL** — reach the harmonized file by a route it permits; use for withdrawal-rate
  priors, replacing the current 3-month observational estimate.

Integrate only what passes the company-identification test.

### Phase 5 — Intelligence feed

Requires two retained snapshots per source, so it follows Phase 1 by at least one month.
Generalize `history.py`; classify new projects, approvals, capacity changes, milestones,
delays, cancellations; render per selected seller as *what happened → why it matters to
you → recommended next step*. Labelled a monthly briefing, dated to each source's real
publication.

### Phase 6 — Taxonomy and UX

Screen 1 becomes two steps (group → subcategory) with the 14 unsupported subcategories
shown and explained. Screens 2 and 3 keep their current shape; technical metrics,
score breakdowns and source evidence stay in secondary navigation.

### Explicitly not on the roadmap

CAISO, SPP and MISO as account sources. EIA-861. FERC NLP. Procurement and investment
press announcements. Each is excluded for a stated reason in section 3, not for lack of
effort.

---

## 7. Known limitations and trade-offs

1. **Coverage will remain partial, and the product must say so.** After the whole
   roadmap: national *operating* fleet, two *development* queues. Not national coverage
   of the US power sector. No claim of industry-wide coverage until the data supports
   it.
2. **Three of the seven largest ISOs cannot support account-level selling at all.**
   CAISO, SPP and MISO publish no developer. This is a property of the public data, not
   a solvable engineering problem, and it caps the addressable market of the product
   itself.
3. **Grid infrastructure coverage is inferred, not observed.** Queues name the
   interconnecting substation and transmission owner. They do not describe transmission
   or distribution projects as projects. Anything the product says about a grid
   infrastructure opportunity is an inference from generation data and must be labelled
   as one.
4. **Nearly half the requested seller taxonomy is unsupported** — 14 of 30. The trade-off
   is deliberate: show them as unsupported with the missing data named, rather than
   produce confident output from data that cannot carry it.
5. **This is a monthly product.** Both live sources publish monthly. There is no daily
   signal to be had from them, and manufacturing the appearance of one would be
   dishonest.
6. **Cross-source deduplication will under-merge.** Exact-canonical-only matching will
   leave the same developer appearing twice under different legal names. Under-merging is
   visible to a user and recoverable; wrongly merging two developers is invisible and
   corrupting. Accepted deliberately.
7. **"Relevant project capacity" is still capacity.** MW measures power, not revenue, and
   what a megawatt is worth depends entirely on what the reader sells. The product must
   keep refusing to translate it into deal size.
8. **No contact data, and none planned.** Decision-maker *titles* are generated from the
   seller profile. Names, emails and phone numbers are not in any evaluated source and
   will not be invented.
9. **High-confidence accounts will stay scarce.** 39 of 1,232 today. Broader coverage
   raises the absolute count but not necessarily the rate; the product's value is in
   admitting the difference between a verified opportunity and a lead worth researching.
10. **PJM may be legally unusable** even if technically feasible, given its stated
    redistribution restriction. Checked in Phase 4 before any code is written.
11. **Phase 2 is unglamorous and unskippable.** ~60 ERCOT references sit downstream of
    ingestion. Adding a second queue without the refactor would double that debt instead.

---

## Appendix A — reproducing the source probes

```bash
# Developer-column check, run 2026-12-03
curl -A "energy-gtm-research/1.0" -o caiso.xlsx \
  "<CAISO public queue report xlsx>"          # 3 sheets, 6 cols, no party column
curl -A "energy-gtm-research/1.0" -o spp.csv \
  "<SPP active requests csv>"                  # 1,021 rows, 27 cols, "TO at POI" only
curl -A "energy-gtm-research/1.0" -o nyiso.xlsx \
  "<NYISO interconnection queue xlsx>"         # 9 sheets; Developer/Interconnection Customer
curl -A "energy-gtm-research/1.0" \
  "https://www.misoenergy.org/api/giqueue/getprojects"   # 4,113 rows, 23 fields, no developer
```

Each file was parsed and its full column list inspected; "no developer" means no column
naming a developer, interconnection customer, owner, applicant or sponsor was present —
not that one was present and empty.

Unresolved at the time of writing: PJM's export is a JavaScript action with no file href;
ISO-NE's queue export URL is not exposed on its landing page; LBNL returns HTTP 403 to
automated clients. All three are Phase 4 investigations and none is assumed either way in
this plan.
