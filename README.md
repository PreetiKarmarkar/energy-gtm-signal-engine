# Energy GTM Signal Engine

**A go-to-market signal engine for the US power market.** It ingests the national
EIA-860M operating generator fleet, EIA's national planned-generator pipeline and the
ERCOT interconnection queue, resolves operators, developers and the commercial and
industrial facilities that run plant of their own to parent companies, scores each account as a sales
opportunity from asset-level evidence, and recommends one next action per account —
for the specific thing you sell.

### ▶️ [**Open the live dashboard**](https://claude.ai/artifact/EHZ8v7at4aLKFuwSh5W7Ex)

---

## Executive summary

**The problem.** The data a seller needs to find the companies that own and build power
in America is already public and already free. EIA publishes the operating fleet every
month; ERCOT publishes its interconnection queue every month. Between them this build
holds 11,362 operating plants, 1,410 planned assets and 1,697 queued projects. What a spreadsheet will
not tell a seller is who actually owns each asset, which of those owners are worth a
call *for what they sell*, whether the moment is right, and which accounts are solid
enough to call rather than research. Territories get worked by capacity and by name
recognition instead.

**The solution.** A Python pipeline ingests both sources, resolves single-purpose
subsidiaries to parent companies, aggregates generator units to plants, and diffs four
consecutive ERCOT reports to see what each project actually did. Every asset is scored
on six components; asset scores roll up to the account over the assets the chosen
seller can actually sell into, so picking "equipment inspection" instead of "EPC
services" re-weights, re-filters and re-ranks the whole list — including which of the
three asset classes is even addressable. Each account carries an opportunity signal and,
separately, a data confidence score. Crossing the two produces one recommended action.

**The two findings that shaped it.**

1. **Direction, not change.** Diffing consecutive ERCOT reports showed **274 commercial
   operation dates slipped against 12 that moved earlier** — 22.8 to one. The first
   version of this scorer read ERCOT's "changes from last report" flag as momentum, so
   it was largely rewarding projects for falling behind.
2. **Almost no interconnection queue names the buyer.** Expanding beyond Texas turned
   on one question: does the queue publish the *interconnecting entity*? ERCOT and
   NYISO do. CAISO, SPP and MISO do not, at any level of engineering effort. EIA's
   own planned-generator list closes part of that gap — it names the operator for
   1,410 planned assets in all 51 states — but it is not a queue: it carries no study
   stage, no interconnection agreement and no month-over-month movement, so forward
   coverage outside Texas is real but thinner. The full assessment is in
   [`docs/EXPANSION-PLAN.md`](docs/EXPANSION-PLAN.md).
3. **The demand side was already in the file.** EIA-860M carries a `Sector` column and
   a prime-mover code on every generator. The build had been downloading both and
   discarding them. Reading them separates the 931 commercial and industrial facilities
   that own generation from the utilities and IPPs that sell power, and identifies
   backup generation by prime mover — two markets the brief named, from a source
   already in hand. The assessment is in
   [`docs/DEMAND-SIDE-FEASIBILITY.md`](docs/DEMAND-SIDE-FEASIBILITY.md).

**Why a revenue team would use it.** It converts two large public spreadsheets into a
ranked, filtered call list with the reason attached, per product: for O&M services, 369
accounts to contact, 918 that need a few minutes of verification first, and 183 that are
prospecting work rather than calling work. Every score opens into its own breakdown, so
a rep can see why an account ranks where it does and a manager can argue with the
weights. Refresh is one command against the live feeds each month.

**What it does not claim.** This is a prioritization and research tool. It has no access
to procurement outcomes, pipeline or closed-won data, and makes no claim about
conversion, win rate or revenue impact. It holds no contact details, no budgets and no
buying intent, because its sources contain none.

---

| | |
|---|---|
| **Current build** | EIA-860M `october_generator2026.xlsx` + ERCOT GIS Report November 2026 — both pulled live, 2026-12-01 |
| **Operating assets** | 11,362 plants · 1,370,999 MW · **51 states and DC** · 1,447 counties |
| **Planned assets** | 1,410 · 211,867 MW · **51 states and DC** (EIA's planned list, outside ERCOT's balancing authority) |
| **Queued projects** | 1,697 active · 450,045 MW · **Texas only** (ERCOT) |
| **Companies** | 4,400 — 2,612 operate plants, 1,232 hold queue positions, 807 hold planned assets, 236 hold more than one class |
| **Energy consumers** | 931 commercial and industrial facilities that own generation rather than sell power |
| **Products supported** | 14 of 28 subcategories, in 6 of 7 categories. Unsupported ones are documented in [`COVERAGE.md`](COVERAGE.md), not shown in the app |
| **Stack** | Python 3.9 standard library + `openpyxl`; dependency-free HTML app, no framework |
| **Interface** | What you sell → your accounts, aggregated across the category → one company |
| **Tests** | 18 build-time invariant checks, page-vs-pipeline arithmetic verification, and headless flow, copy, layout and load checks |

---

## 1. The business problem

A seller covering the US power market has the opposite of a data problem. The monthly
public filings describe essentially every generating plant in the country and every
project queued to connect in Texas. This build holds 1.36 TW of operating capacity and
450 GW of requested capacity.

That volume is the problem. The spreadsheets tell you what exists. They do not tell you:

- **Who is behind it.** ERCOT records the *interconnecting entity*, which is almost
  always a single-purpose subsidiary — `Palomino Alpha, LLC` — not the parent a seller
  can call. EIA records the plant operator, which has the same problem one level down.
- **Whether it is real.** Berkeley Lab found roughly three quarters of US
  interconnection capacity requested between 2000 and 2020 had been withdrawn by the
  end of 2025. Queue presence is weak evidence of anything. An operating plant, by
  contrast, is proof — which is why the two classes are scored differently.
- **Whether it is relevant to you.** A battery vendor, an inspection contractor and an
  interconnection consultant are looking at the same rows for entirely different
  reasons, at entirely different points in an asset's life. Two of those three cannot
  use a development project at all.
- **Whether anything is happening.** The monthly ERCOT report flags that a row changed.
  It does not say whether the project advanced or fell apart.

This project turns those filings into a ranked, explainable account list that answers
four commercial questions and ends in a recommended action.

| Question | Component |
|---|---|
| Does this company need what I sell? | Seller / ICP fit |
| Is this the right time to approach them? | Buying window |
| How credible is the planned project? | Project viability *(development projects only)* |
| Is something meaningful happening recently? | Positive momentum *(development projects only)* |

> **Scope note.** This is a prioritization and research tool. It has no access to
> procurement outcomes, pipeline data or closed-won records, so it makes no claim about
> conversion, win rate or revenue. Every weight in it is a documented judgement call,
> exposed in the UI so it can be challenged and changed.

## 2. Who it is for

| User | What they get |
|---|---|
| **AE / BDR covering energy owners and developers** | A weekly call list of 20 accounts, each with a named lead asset and a pasteable opening line |
| **Sales / GTM engineer** | A reproducible pipeline and a scoring model whose every weight is in one file and visible in the UI |
| **RevOps / sales leadership** | Territory shape: where addressable capacity sits by state, county, technology and asset age |
| **Partnerships / market analyst** | Month-over-month movement in the ERCOT queue, by company and by project |

The seller filter is the core interaction. Selecting *equipment inspection* versus
*interconnection consulting* re-weights every component, changes the window, swaps the
technology multipliers, and — the part that matters most after the national expansion —
changes **which asset class is addressable at all**. An inspection contractor cannot
sell into a project that does not exist yet; an interconnection consultant cannot sell
into a plant that has been running since 1998. The two see almost disjoint account
lists from the same dataset.

## 3. The interface: two clicks to an account

The dashboard is a workflow, not a database. An earlier version put every company and
every column on one screen, then a later one turned "what do you sell" into a
two-step gate — pick a category, then the specific product — before showing a single
account. Both cost a user a decision before they got anything back. The journey is
now **select a category, see the accounts immediately**:

1. Select what your business offers.
2. Immediately see the companies worth your time.
3. Click one to see the opportunity and how to approach it.

### Screen 1 — what does your business offer?

![Choosing what you sell](docs/01-what-you-sell.png)

Six categories, nothing else. Picking one goes straight to its accounts — there is no
second question standing between a seller and the list. **Only the six categories
holding at least one supported product are shown at all.** Energy Efficiency &
Sustainability, which has none, is absent rather than greyed out; the fourteen
unsupported products inside the other six categories are documented in
[`COVERAGE.md`](COVERAGE.md), not rendered here. A seller's first screen should be a
short, honest list of what the product can do, not a longer list of what it cannot —
that explanation still exists, it has simply moved to where someone looks for it on
purpose rather than where it would delay the first useful screen.

Finance & Insurance is absent from the taxonomy entirely for the same reason it was
removed earlier — a scope decision is a different statement from a data gap, and
nothing on screen should imply we intend to serve it later. A build-time assertion
fails if the old "not supported by this build" cards reappear on this screen.

### Screen 2 — your accounts, aggregated across the category

![The top twenty accounts](docs/02-top-accounts.png)

Picking "Operations & Maintenance" does not ask which of its three products you mean
first — it shows the twenty best accounts **across all three at once**, each one
appearing exactly once even when it qualifies for several, **numbered 1 through 20**
so the ranking itself is visible at a glance. A company's row names the product it is
shown under — its strongest of the three, by that product's own score, nothing
blended or re-weighted — and names what else it is relevant for underneath:
*"Inspection and monitoring · also O&M services, Equipment repair and refurbishment."*
The de-duplication matters as much as the aggregation: summing three products' counts
would have read as more accounts than the category holds, the same error the taxonomy
build caught on screen 1 in an earlier phase.

A Texas map sits beside the list, every county shaded by the total MW of queued
projects relevant to the current top 20 accounts — the same relevance test the
"Relevant capacity" column already applies, just summed by county. One hue in five
steps, light to dark; a county with no relevant project stays a flat neutral rather
than the lightest shade of the scale, so "nothing here" reads as a different thing
from "a little here." The five darkest counties are labeled by name on the map
itself. Clicking a county filters the list below to it, and clicking it again clears
the filter; hovering shows the county's name, total MW and company count.

The specific product becomes an **optional filter**, not a gate — a row of chips above
the list narrows the same ranking rather than asking a second question:

![The optional product filter](docs/01b-what-product.png)

Twenty rows, five columns: rank, who, how big (with a thin bar under the number,
scaled to the strongest account on screen), a three-fact **signal** — strongest
evidence, timing, technology, such as *"Agreement signed · Q4 2029 · Wind"* — and one
button. The signal column replaced a full sentence that repeated the same structure on
every row; the one fact that differs between companies used to take a full read to
find. Twenty is a week of calling, not a dataset to browse — and it is *up to* twenty,
because a list of 20 padded with weak accounts is worse than a list of 8 good ones.
Interconnection consulting returns 8 outreach-ready accounts and says so.

A line above the list states the coverage behind it, for whatever the current view is
(the whole category, or one product once a chip narrows it), because the asset classes
have different geography:

> **Operating plants** from EIA-860M operating generators, all 51 states. **Projects in
> development** from EIA's planned pipeline, all 51 states. **Interconnection queue**
> from the ERCOT interconnection queue, Texas only, which adds queue stage and
> month-over-month movement there. Both update monthly; this build is from Dec 1, 2026.

Filters for state, county, technology and minimum MW sit in a bar that is collapsed by
default, and they apply *before* the top twenty is taken, so narrowing to Wyoming
returns the best twenty in Wyoming rather than whatever survives from a fixed national
list. The county list re-scopes to the chosen state.

![The geographic and technology filters](docs/02b-filters.png)

Each row's size phrase is scoped to the filter, so a national operator filtered to one
state reads **"4 of 85 relevant here · 370 MW in WY · 16 states · 54 counties"** rather
than its national total. Getting this wrong is the kind of error that loses a seller's
trust in one glance.

### Screen 3 — one company

![One company](docs/03-company.png)

One scrolling page, four sections, no tabs and no nested panels: **what they run and
what they're building** (their assets, non-addressable classes dimmed), **when it is
coming online** (a timeline of every non-operating asset's target date, filled if its
interconnection agreement is signed, outlined if not), **why they need what you sell**
(three one-line facts, not a paragraph), and **what to say** (a copyable opening
message with one ask, plus the job titles that usually own the purchase). The asset
table itself dropped its own Status column — within one company's queued projects the
status is usually identical down every row, which told a reader nothing twenty times
in a row. It is folded into the Timing column instead, and only printed for whichever
rows are *not* that table's own majority class, so the one asset that is a different
stage from the rest of the account still stands out.

![How we scored this company](docs/04-how-we-scored.png)

At the bottom, one expandable item holds the full score breakdown: every weighted
component, its sub-score, the evidence behind it and the rule that produced it.
Components carrying zero weight for the selected product are shown with the reason
rather than quietly dropped:

> **Project viability** — *not scored for operating plants: the asset exists, so this
> would be the same number for every account.*
>
> **Positive momentum** — *not scored for operating plants: this build holds one EIA
> snapshot, so there is no month-over-month movement to measure.*

**What is generated where.** Every sentence on screens 2 and 3 is written by the
pipeline (`pipeline/outreach.py`) and shipped in the dataset. The page renders strings
and never assembles them, so there is exactly one auditable place where the product
makes a claim about an account, and the copy cannot drift from the model: the
buying-window sentence counts assets using the same bounds and ramp that `scoring.py`
uses to score them. Where no opportunity exists, the fallback sentence is also
pipeline-written — the page never composes a judgement of its own.

## 4. Key findings

### 4.1 Direction, not change

Diffing four consecutive ERCOT reports produced the result that reshaped the model:

> ### 274 commercial operation dates slipped. 12 moved earlier.

The first version of the scorer read ERCOT's "changes from last report" column as
momentum. That column records **that** a row changed, not **what** changed. A project
whose online date slipped two years scored identically to one that had just signed an
interconnection agreement — and since slips outnumber every other change by more than
20 to 1, most of what the model rewarded as momentum was projects falling behind.

Rebuilding momentum on a month-over-month diff fixed the sign and produced three more
usable signals:

| Finding | Source |
|---|---|
| 276 positive movements vs 299 negative, 16 purely administrative | 4-report diff |
| 130 of 1,730 projects left the queue in 3 months | 4-report diff |
| 16 cancellations this report, 10 traceable to a company | Cancellation sheet joined to the prior month's queue |
| 21 commissioning approvals this report, all 21 traceable | Commissioning Update sheet joined to the prior month's queue |

ERCOT's cancellation and commissioning sheets carry no company column. Attribution is
only possible by looking each project ID up in the *previous* month's queue — which the
diff makes available. It does not always succeed, which is why 6 of the 16 cancellations
stay unattributed. The dashboard reports both numbers rather than the flattering one.

### 4.2 Almost no interconnection queue names the buyer

The obvious way to go national is to add interconnection queues: CAISO, PJM, MISO, SPP.
Assessing them first saved that work. The buyer for every product here is the company
*behind* the project, so a queue is only usable as an account source if it publishes
the interconnecting entity.

| Queue | Names the interconnecting entity? | Usable as an account source |
|---|---|---|
| ERCOT | Yes | ✅ integrated |
| NYISO | Yes | ✅ feasible — next |
| CAISO | No — projects are anonymized | ❌ not at any effort |
| SPP | No | ❌ not at any effort |
| MISO | No | ❌ not at any effort |
| PJM | Unverified, and possibly licence-restricted | ⚠️ needs a licence review before any work |
| ISO-NE | Unverified | ⚠️ |

This is a data-availability limit, not an engineering one, and no amount of parsing
fixes it. It is why Phase 1 of the expansion was not "add an ISO" but "un-filter the
EIA module that already parsed the national workbook" — which reached all 50 states and
activated seven new products at once, because operating plants are national and are what
most sellers actually sell into.

[`docs/EXPANSION-PLAN.md`](docs/EXPANSION-PLAN.md) holds the full assessment: the source
matrix, the two explicit rejections, the 30-subcategory mapping, and the six-phase
roadmap.

### 4.3 A materiality floor is a commercial judgement, not a data cleanup

EIA-860M lists every operator, including 4,139 that hold one or two small plants. An
owner enters this dataset only if it holds **at least 100 MW or at least 3 plants**.
Both bars are needed: a megawatt floor alone drops the operator of many small
distributed plants, which is one of the better asset-management accounts in the data.

The floor discards 4,139 owners holding 64,156 MW — **4.5% of national capacity, so
95.5% is retained**. That figure is published in the UI rather than buried here, because
a reader is entitled to know what was thrown away before the ranking was computed.

## 5. Architecture

```
  EIA-860M index                           ERCOT MIS (report type 15933)
  current generator workbook (.xlsx)       last 4 monthly GIS Reports (.xlsx)
  ALL STATES                               Texas
            │                                       │
            ▼                                       ▼
  sources/eia_860.py                       sources/ercot_queue.py
  · operating fleet, national              · queue sheets (large + small gen)
  · walks the index newest-first           · outcome sheets (inactive,
  · falls back to bundled sample             cancelled, commissioned)
    and flags every figure                 · falls back to a frozen real snapshot
            │                                       │
            └───────────────┬───────────────────────┘
                            ▼
                     normalize.py          company-name canonicalization,
                                           technology + stage mapping
                            │
                            ▼
                     history.py            month-over-month diff by project ID
                                           → directional, weighted events
                            │
                            ▼
                     profiles.py           plant aggregation + materiality floor,
                                           asset enrichment, company rollup,
                                           three asset classes, segment split,
                                           backup detection, "why now"
                            │
                            ▼
                     scoring.py            viability · buying + operating windows
                                           15 seller profiles · ICP fit
                                           asset predicates (requires / excludes)
                                           confidence · actions
                            │
                            ▼
                     build.py ──► selftest.py   18 invariant checks
                            │    └► verify_browser_math()
                            ▼
        data/dataset.json          the full scored dataset, inspectable alone
        app/index.html             shell + companies.json + details.json  ← published
        app/index.standalone.html  everything inline, opens from disk
```

**Design decisions worth calling out:**

- **Three asset classes in one scoring path.** Every asset carries
  `asset_state ∈ {queued, operating, planned}`. Queued and planned assets are timed by
  months to commercial operation; operating assets by age in years. One scoring
  function dispatches on the class, so there is no second model to keep in step with
  the first. Planned assets are kept distinct from queued ones rather than merged:
  EIA's planned list is a later-stage, thinner signal than an interconnection queue,
  and the page says so wherever it names the class.
- **Sellers that a technology multiplier cannot describe declare an asset predicate.**
  Backup generation does not sell to a technology — it sells to a *duty*. A profile may
  name a boolean the asset must carry (`requires: "is_backup"`, set from EIA's prime
  mover code) or one that disqualifies it (`excludes: "retiring_soon"`, so a
  maintenance contract is not pitched against a plant with a filed retirement date).
  An invariant checks every profile that declares one.
- **The materiality floor is segment-aware.** A 100 MW floor is right for a power
  producer and wrong for the demand side: it deleted exactly the hospitals, factories
  and data centres this build set out to find. Energy consumers are kept at 1 MW,
  EIA's own reporting threshold, and producers still need 100 MW or three plants.
- **Each seller declares which classes it can sell into.** `asset_states` gates
  addressability *and* the ICP denominator, so an inspection contractor's "share of
  portfolio addressable" is measured against operating plants only, not against a
  portfolio it could never serve.
- **Components that cannot discriminate are weighted zero, and that is enforced.**
  Every operating plant has viability 1.0 (it exists), and one EIA snapshot contains no
  month-over-month movement. Leaving those at any non-zero weight would add a constant
  to every score in the pool and look like signal. A self-test invariant rejects any
  operating-only profile that puts weight on either, so this reasoning cannot be
  silently undone later.
- **Per-class saturations.** The queue's 99th percentile is 6 projects and 2,546 MW; the
  operating fleet's is 79 plants and 12,819 MW. Scoring a fleet against the queue's
  8-project saturation gave full marks to everything from 8 plants to 284, turning the
  component that carries 35 of asset management's 100 points into a constant. Operating
  assets saturate at 40 plants and 12,000 MW, and a company holding both classes blends
  the two linearly by pool composition.
- **Plants, not generator units.** A seller sells into a plant, so generator units are
  aggregated to the plant. A plant's vintage is its *earliest* unit, because the oldest
  equipment drives maintenance, refurbishment and recontracting.
- **One source of truth for the model.** Weights, windows, multipliers and thresholds
  live in `scoring.py` and are *exported* to the page, which renders from those values.
- **The page does arithmetic, never judgement.** `verify_browser_math()` reproduces the
  dashboard's own calculation in Python and asserts it matches for all 4,400 companies ×
  15 seller profiles before anything ships.

### Two builds from one template

The published build inlines only the head — taxonomy, counts and the coverage statement,
40 KB gzipped — and fetches the company records separately. Screen 1 only ever asks what
you sell, and that question needs none of the company records; waiting for all of them
first meant **10.6 seconds of blank page** on a throttled phone connection.

The records themselves are then split in two, for the same reason one step further in.
Screens 1 and 2 — pick a category, pick a product, read the twenty accounts — need the
scores, the capacity phrases and the why-now line. They never touch the draft email,
the need statement, the score detail or the asset rows; only an opened company page
does. Those fields are 60% of the payload, so they travel in `details.json`, fetched
*after* `companies.json` lands rather than beside it: on a phone the two would
otherwise share one narrow pipe and the account list would wait on prose that is not
on screen yet. Measured on Slow 4G with 4× CPU throttling and no cache:

| | Original single file | Head split out | Detail split out |
|---|---|---|---|
| Transfer before the first question | 2.03 MB | 0.04 MB | **0.04 MB** |
| First contentful paint | 440 ms | 380 ms | **384 ms** |
| First question on screen, clickable | 10,565 ms | 439 ms | **474 ms** |
| **Pick a product → twenty accounts** | — | 11,536 ms | **5,021 ms** |
| Open an account → company page | — | 78 ms | **104 ms** |

The account detail finishes arriving about 5.8 seconds behind the list, while the list
is being read. If someone opens a company before it lands, that page says "Loading the
account detail for *X*…" and renders itself when the file arrives; a state or county
filter leaves out its scoped line rather than counting from rows it does not yet hold.
Neither ever shows a number it cannot support. `app/index.standalone.html` carries both
halves inline for offline use and opens from disk with no server.

## 6. Data sources

| | Source | Used for | Scope | Live |
|---|---|---|---|---|
| Fleet | [EIA Form 860 / 860M](https://www.eia.gov/electricity/data/eia860m/) | Operating plants, operator, state, county, MW, technology, online year | **National — 51 states and DC** | ✅ |
| Queue | [ERCOT GIS Report](https://www.ercot.com/gridinfo/resource) | Projects, entity, county, MW, fuel/technology, requested COD, study phase, IA date | Texas | ✅ |
| Outcomes | Same ERCOT workbook — Inactive, Cancellation, Commissioning sheets | Viability evidence and attributable outcomes | Texas | ✅ |
| History | Previous 3 GIS Reports | Directional month-over-month momentum | Texas | ✅ |
| Geography | [us-atlas `counties-10m`](https://github.com/topojson/us-atlas), built from the US Census Bureau's cartographic boundary files | County outlines baked into `app/template.html` as `TX_COUNTY_PATH`, for the account-list map only | Texas, 254 counties | — |

The boundary file draws a shape; it never scores one. It carries no capacity, company
or timing fact and plays no part in `scoring.py` — it is why that row has no update
cadence to report.

Both sources publish monthly, and the UI says so. Neither is presented as more current
than it is: a monthly inventory is never described as news.

### Sources assessed and rejected

Adding sources to grow the dataset was explicitly not the goal. Two categories were
assessed and rejected:

- **CAISO, SPP and MISO interconnection queues** — do not publish the interconnecting
  entity, so they cannot support account-level selling however well they are parsed.
  They would add megawatts and no accounts.
- **Procurement, funding and investment announcements** — the one category that would
  genuinely raise hit rate, and the one with no free, structured, company-resolved
  source. Scraping press releases for buying intent means inferring intent from
  marketing copy, which is exactly the fabrication this product refuses.

### Three parsing details that matter

1. **The ERCOT header row floats between monthly reports** (row 31 on Large Gen, row 15
   on Small Gen in the November 2026 file). It is located by searching for the row
   containing both `INR` and `Project Name`.
2. **Report type 15933 is not only the GIS Report.** ERCOT files the monthly Co-located
   Battery Identification Report under the same type, and it is frequently the *newest*
   `.xlsx` in the feed. Taking "the latest xlsx" silently parses the wrong workbook. The
   fetcher filters on the `GIS_Report` filename prefix.
3. **EIA's index advertises months it has not published.** The index links
   `december_generator2026.xlsx` and `november_generator2026.xlsx`; requesting either
   returns **HTTP 200 with a redirect to EIA's Electricity landing page**, not a 404 —
   56 KB of HTML where a 14 MB workbook should be. The fetcher therefore walks the index
   newest-first and tests the `PK` zip magic bytes rather than the status code, taking
   the newest workbook that actually arrives and reporting the skipped months in the
   UI's source line.

The sample fallback is still wired and still honest: if nothing downloads, **every
figure derived from it is badged `sample` in the UI**, including inside the generated
"why now" sentence. The state list in the coverage claim is computed from the rows
actually loaded, so a fallback to the Texas-only bundled sample cannot be reported as
national coverage.

## 7. Scoring methodology

### 7.1 Which products are supported, and why

| Category | Supported products | Not supported |
|---|---|---|
| Software & Technology | Grid software · Asset management software · Analytics & forecasting | Cybersecurity · Energy management systems |
| Equipment & Hardware | Storage hardware · Solar equipment · Wind equipment · Generators & turbines · Transformers & electrical equipment | — |
| Operations & Maintenance | O&M services · Equipment inspection · Repair & refurbishment | — |
| Engineering & Construction | EPC services | Electrical engineering · Infrastructure construction |
| Consulting & Advisory | Interconnection consulting | Energy strategy · Regulatory consulting · Environmental consulting |
| Energy & Grid Services | Backup generation | Virtual power plants · Demand response · Microgrids · Energy trading |
| Energy Efficiency | *none* | Energy audits · C&I efficiency · Carbon management |

The seven products the national expansion activated — asset management, inspection,
repair, analytics, solar equipment, wind equipment, generators — are supported because
EIA-860M carries the three facts they need: what the asset is, where it is, and how old
it is. The two this phase activated come from fields in that same workbook that the
build had been discarding: **backup generation** from the prime mover code, which
identifies engines and combustion turbines held by commercial and industrial sites, and
**transformers & electrical equipment** from the planned pipeline, since new and
repowered plant is where that equipment is specified.

The 14 unsupported ones fail on a missing fact, not on missing effort. Demand response
and VPP products are the clearest case: the companies exist in this data and the
facilities are named, but **no public registry says which of them are enrolled in a
programme**, and enrolment is the signal. Inventing a proxy for it would produce a list
that looks like intent and is not, so those products stay off with the reason stated.
Energy audits and C&I efficiency need consumption data this build has none of.
Consulting products need regulatory and permitting records. Each states its own reason
in the UI.

### 7.2 Base weights, per product

Six components, always summing to 100. `icp_fit / buying_window / viability / momentum /
size / relevant_projects`:

| Product | Weights | Sells into | Window |
|---|---|---|---|
| Grid software | 15/25/20/20/5/15 | both | queued −12→12 · operating 0→30 yr |
| Asset management software | 20/20/**0**/**0**/25/35 | operating | 1→45 yr |
| Analytics & forecasting | 15/15/10/15/20/25 | both | queued −6→24 · operating 0→35 yr |
| Storage hardware | 35/25/20/10/8/2 | queued | 9→24 months |
| Solar equipment | 35/25/20/10/8/2 | queued | 9→24 months |
| Wind equipment | 35/25/20/10/8/2 | queued | 12→30 months |
| Generators & turbines | 30/25/15/5/15/10 | both | queued 12→30 · operating 20→65 yr |
| O&M services | 20/30/25/5/15/5 | both | queued −24→6 · operating 3→40 yr |
| Equipment inspection | 25/30/**0**/**0**/20/25 | operating | 4→45 yr |
| Repair & refurbishment | 20/40/**0**/**0**/25/15 | operating | 15→65 yr |
| EPC services | 20/30/25/10/10/5 | queued | 12→30 months |
| Interconnection consulting | 10/35/10/30/5/10 | queued | 30→72 months |
| Backup generation | 15/30/**0**/**0**/20/35 | operating · planned | operating 10→35 yr · planned 0→36 months |
| Transformers & electrical equipment | 15/35/25/10/10/5 | queued · planned | 12→42 months |

Queue and planned windows are months before the commercial operation date; negative
means *after* it. Operating windows are the plant's age in years. The bolded zeros are
the enforced ones described in section 5. The last two rows also carry an asset
predicate rather than relying on technology alone: backup generation `requires` an
asset flagged `is_backup` from its prime mover code, and the six operating-fleet
service profiles `exclude` assets flagged `retiring_soon`.

**Log scaling throughout:** a developer with 40 projects is not four times the
opportunity of one with 10, and linear scaling pins a handful of mega-operators at 100
while flattening everyone else into noise.

### 7.3 Project viability *(development projects only)*

```
viability = 0.50 × study stage (0–4, normalized)
          + 0.25 × interconnection agreement signed
          + 0.25 × queue pace for its vintage
          − delay penalty (0.12 per slip, +0.08 once repeated, capped at 0.35)
```

Queue pace reads the queue year from the project ID (`23INR0483` → 2023): under two
years old scores full marks, over seven scores zero. A project that reached FIS complete
has its age penalty halved. A project with an ERCOT commissioning approval floors at
0.95. Operating plants are not scored on this at all — they exist.

### 7.4 Momentum, by direction *(development projects only)*

| Event | Weight | Observed |
|---|---|---|
| Interconnection agreement signed | +1.5 | 32 |
| ERCOT commissioning approval | +1.5 | 11 |
| Entered the queue | +1.0 | 101 |
| Advanced a study stage | +1.0 | 94 |
| COD pulled earlier | +0.5 | 12 |
| Capacity increased | +0.3 | 26 |
| Renamed (administrative) | **0** | 16 |
| Capacity decreased | −0.3 | 25 |
| COD pushed later | −0.75 | 274 |
| Cancelled / withdrawn | *excluded* | 16 |

Older transitions count at a decaying weight (1.0 / 0.5 / 0.25), so steady movement
outscores a single burst.

### 7.5 Data confidence — a separate score

Confidence weights what we know about the **account**, not the pipeline's health.

| Signal | Weight |
|---|---|
| Resolved to a named parent, not a bare SPV | 0.30 |
| More than one asset corroborating | 0.20 |
| Matched to a real operating fleet | 0.20 |
| Live pull rather than bundled snapshot | 0.17 |
| Month-over-month history available | 0.13 |

The national expansion forced one correction here. The parent test originally matched
against a list of known brand prefixes, which capped an 85-plant operator across 16
states at Medium because its name was not on the list. Operating 3+ plants across 2+
counties *is* evidence of an identifiable parent — an SPV holds one asset in one place.
Adding that branch moved 469 accounts from Medium to High.

Current build: **508 High · 1,513 Medium · 942 Low.**

### 7.6 From two scores to one action

The opportunity signal and confidence are never blended — that would hide which of the
two is weak, and the two weaknesses call for different work.

| | **High confidence** ≥ 0.75 | **Medium** ≥ 0.50 | **Low** |
|---|---|---|---|
| **signal ≥ 70** | Prioritize outreach | Verify, then contact | Research and enrich |
| **signal ≥ 45** | Monitor | Monitor | Deprioritize |
| **below 45** | Deprioritize | Deprioritize | Deprioritize |

- **Prioritize outreach** — nothing in the way. Named parent, corroborating assets.
- **Verify, then contact** — one gap to close. Minutes of checking.
- **Research and enrich** — the account itself is unidentified. Real signal, but a
  prospecting task rather than a calling task.

A company with nothing addressable is always deprioritized, whatever the arithmetic
says. Current build, by product:

| Product | Outreach | Verify | Enrich | Monitor | Deprioritize |
|---|---|---|---|---|---|
| O&M services | 369 | 918 | 183 | 564 | 929 |
| Equipment inspection | 301 | 296 | 0 | 949 | 1,417 |
| Asset management software | 245 | 9 | 0 | 1,437 | 1,272 |
| Repair & refurbishment | 240 | 480 | 0 | 246 | 1,997 |
| Generators & turbines | 135 | 328 | 28 | 213 | 2,259 |
| Grid software | 134 | 10 | 18 | 1,552 | 1,249 |
| Analytics & forecasting | 128 | 24 | 2 | 1,717 | 1,092 |
| EPC services | 22 | 129 | 411 | 102 | 2,299 |
| Storage hardware | 8 | 50 | 287 | 129 | 2,489 |
| Interconnection consulting | 8 | 12 | 9 | 160 | 2,774 |
| Solar equipment | 3 | 55 | 202 | 105 | 2,598 |
| Wind equipment | 0 | 14 | 32 | 24 | 2,893 |

Wind equipment returns **zero** outreach-ready accounts, and the product says so rather
than promoting its best 20 anyway. Only 70 companies qualify at all, because wind
equipment sells into queued wind projects and ERCOT's current queue is overwhelmingly
solar and storage. That is the honest answer for that seller from this data.

### 7.7 "Why now"

One sentence per company per product, generated from that company's own data and led by
the asset that drives the score. For a development project:

> **Tempus Power Management** — Prairie Horizon Energy Storage 1, a 102.1 MW storage
> project in Robertson County, TX, is targeting commercial operation in Q4 2027, and its
> interconnection study is complete.

For an operating plant:

> **Avangrid** — San Luis Valley Solar Ranch, a 35 MW solar plant in Alamosa County, CO,
> has been running since 2011 (15 years).

The split matters more than it looks. Before it existed, the queue wording was applied
to operating plants and reported an eighteen-year-old working asset as *"past its
requested Q1 2008 online date"* — which reads as a late project rather than a mature
asset, and inverts the opportunity.

### 7.8 Where the tailored pitch is written

Writing the full needs paragraph and draft message for all 20,856 recommended
company/product pairs put far more on the wire than a 20-row screen could ever use.
The pitch is now written for the pairs the product can actually surface: the top 200
in each product's national ranking, plus the top 25 in each state and each
technology — 7,177 pairs, generous against the 20 rows a screen shows, and against the
category aggregation on screen 2, which draws on several products' rankings at once.

**Every recommended account keeps its why-now line**, so no row of screen 2 is ever
degraded, and every company keeps its full asset table and score breakdown. Only the
tailored paragraphs fall back, and only far enough down a filtered ranking that the
product is not recommending the account anyway.

## 8. Testing and verification

Four layers. Any build-time failure raises before anything is written.

**1. Page-vs-pipeline arithmetic.** `verify_browser_math()` reproduces the dashboard's
own score calculation in Python and asserts it matches the authoritative score for all
**4,400 companies × 15 seller profiles**. Sub-scores are rounded once, before weighting,
so a breakdown always sums to the score printed above it.

**2. Dataset invariants** — `pipeline/selftest.py`, 18 checks:

| # | Check |
|---|---|
| 1 | Every seller profile weights to exactly 100, over known components |
| 2 | Every score finite and within 0–100; every sub-score within 0–1 |
| 3 | Every component breakdown re-sums to its own score |
| 4 | Every recommended action matches the two scores it reads |
| 5 | Addressable pools and lead assets are consistent for every profile, per class |
| 6 | No asset double counted; capacities sum to company totals, each class to its own |
| 7 | Every asset carries capacity, technology, geography and an addressability mask |
| 8 | Every technology in the data has a multiplier in every profile |
| 9 | Sample-data flags match the sources actually used |
| 10 | Every recommended account has a why-now line and a signal (within an 8-word budget); nothing deprioritized carries either, and need/need_bullets never disagree on whether a pair was budgeted a pitch |
| 11 | Every asset is a well-formed member of its class |
| 12 | No profile leads with an asset class it does not sell to |
| 13 | **Operating-only profiles put no weight on components that cannot discriminate** |
| 14 | The published coverage claim is consistent with the states actually loaded |
| 15 | The taxonomy is complete and in scope: 14 supported, 14 declared unsupported with a reason, Finance & Insurance absent |
| 16 | No published account count exceeds the number of companies in the dataset |
| 17 | **Every profile that declares an asset predicate has it honoured in its addressable pool** |
| 18 | **No planned asset duplicates a balancing authority the interconnection queue already covers** |

Invariants 13 and 14 exist to stop reasoning being silently undone. 13 rejects any
operating-only profile that puts weight on viability or momentum. 14 recomputes the
state list from the loaded rows and rejects a national coverage claim that the data does
not support — so an offline build falling back to the Texas-only sample cannot publish
a national claim.

**3. Rendered-page checks.** The dashboard is rendered headlessly and exercised — the
category-to-accounts flow, the optional product filter, de-duplication across a
category's products, every geographic filter combination, the company screen, the
score box, the paged all-companies view — confirming no console errors and correct
re-ranking. A text scan reads the generated copy for all 14 products × 20 accounts ×
3 fields, and the whole dataset is scanned for malformed prose.

Every defect listed here was found this way, not by reading the code:

- An inlined dataset concatenating with its `null` placeholder — blank page.
- A modal scrim that swallowed every row click.
- Filter counts that advertised more rows than selecting them produced.
- A filter whose change handler rewrote the DOM mid-blur.
- `"the work spans 54 countys"`, `"operating plantsoperating plants"`, and
  `"you can sell o&m services into"` from lowercasing an acronym.
- A portfolio label reading *"9,151 MW of **wind** capacity … led by San Luis Valley
  **Solar** Ranch"* — the lead asset's technology has to appear in the label.
- A geographic filter showing national capacity while filtered to one state.
- A comma splice chaining three unrelated clauses: *"9 projects already hold a signed
  interconnection agreement, their oldest running plant dates to 1999, and the work
  spans 99 counties."* Evidence clauses are now capped at two per sentence, and the
  whole dataset is scanned for the pattern.

**4. Phone and connection checks.** Layout is verified on an emulated iPhone 13 across
8 screen states for horizontal overflow and tappable target size, and cold load is
measured on emulated Slow 4G with 4× CPU throttling and no cache. Those measurements
drove the split build in section 5.

```
Self-test: All 15 seller profiles weight to exactly 100.
Self-test: All 4400 companies x 15 profiles score within 0-100 on finite numbers.
Self-test: Every component breakdown re-sums to its own score.
Self-test: Every recommended action matches the score and confidence it reads.
Self-test: Addressable pools and lead projects are consistent for every profile.
Self-test: All 14469 assets are unique and roll up to their company's totals, each class to its own.
Self-test: Every asset carries capacity, technology, geography and an addressability mask.
Self-test: Operating-only profiles put no weight on components that cannot discriminate.
Self-test: The coverage claim is consistent with the 51 states actually loaded.
Self-test: Taxonomy is complete: 14 supported, 14 declared unsupported with a stated reason.
Self-test: Asset predicates are honoured for the 7 profiles that declare one.
Self-test: No planned asset duplicates a market the queue already covers (ERCO).
...
```

## 9. Setup

Requires Python 3.9+. `openpyxl` is the only third-party dependency, needed by the
`.xlsx` parsers; the offline path runs on the standard library alone. No API keys, no
credentials, no account anywhere.

```bash
git clone https://github.com/PreetiKarmarkar/energy-gtm-signal-engine.git
cd energy-gtm-signal-engine
./refresh.sh                            # creates .venv, pulls live data, rebuilds
open app/index.standalone.html          # the dashboard, one self-contained file
```

| Command | Effect |
|---|---|
| `./refresh.sh` | Live pull, re-freeze the bundled samples, rebuild dataset and app |
| `./refresh.sh --offline` | Rebuild from bundled samples only, no network |
| `python3 -m pipeline.build --history 6` | Diff six monthly ERCOT reports instead of four |
| `python3 -m pipeline.build --no-app` | Dataset only, skip rendering the page |
| `python3 serve.py` | Serve the published split build at `localhost:8777` |

**Which file to open.** `app/index.standalone.html` has everything inline and opens
straight from disk. `app/index.html` is the published build and needs
`app/companies.json` and `app/details.json` beside it over HTTP — use
`python3 serve.py`, since a browser will not let a `file://` page fetch a sibling.

Build outputs are **not** committed — they are regenerated by `refresh.sh`, and
committing 28 MB of generated files on every monthly refresh would bloat the history. The
bundled sample CSVs *are* committed, so a fresh clone with no network still produces a
working dashboard.

**What the two paths produce.** `./refresh.sh` pulls the national EIA workbook and four
consecutive GIS Reports, reproducing the figures in this README. `./refresh.sh
--offline` has only the frozen snapshots — the EIA sample is Texas only — so it diffs
zero report transitions and loads one state. The dashboard still renders and scores, but
with no momentum events, no history to corroborate an account, and a coverage claim that
correctly says Texas rather than national. That is the model behaving correctly on
thinner evidence, not a broken build.

## 10. Limitations

Stated plainly, because a scoring tool that hides its limits is worse than no tool.

1. **No outcome data, so no validated weights.** Nothing here was fitted against
   procurement, pipeline or closed-won records, because none exist in these sources.
   Treat the ranking as a prioritized research list, not a forecast.
2. **Development-project coverage is Texas only.** Operating assets are national;
   projects under development are ERCOT. The UI states this per product, and a product
   that sells only into development projects says outright that it cannot see projects
   outside Texas. Three of the five ISOs assessed cannot ever fix this, because they do
   not name the interconnecting entity (section 4.2).
3. **No contact details, budgets or buying intent.** The sources contain none, and none
   is inferred. "Why now" is evidence of a *moment*, not of a decision.
4. **One EIA snapshot, so operating assets have no momentum.** Month-over-month movement
   is measurable in the ERCOT queue and not in the fleet. Those components are weighted
   zero for operating-only products rather than filled with a neutral value.
5. **The materiality floor discards 4.5% of national capacity** — 4,139 owners holding
   64,156 MW. The floor is a commercial judgement about what is worth selling into, not
   a statement that those plants do not matter.
6. **Company resolution is a name join.** It misses fleets held under a
   differently-named operating subsidiary. A blank queue position means "no name match",
   not "building nothing". Regulated utilities are commonly named `<State> Power`, which
   required explicit handling so that "Georgia Power" does not canonicalize to
   "Georgia".
7. **1,526 of 4,400 companies are low confidence**, mostly single-asset SPVs whose parent
   is not discoverable from the public filings. Resolving them needs an ownership dataset
   the free sources do not provide — which is why those accounts route to *research and
   enrich* rather than onto a call list.
8. **Lowering the weight on size surfaces small, unidentifiable entities.** The
   confidence score and action framework are the counterweight. With real outcome data,
   this trade-off is the first thing to revisit.
9. **Capacity is as requested, not as built**, for queued projects, and commercial
   operation dates are the developer's own target. Dates in the past are common and are
   treated as active.
10. **Momentum sees four reports, not a full history.** Enough to tell a one-off slip
    from a repeated delay; not enough to estimate a lifetime withdrawal rate.
11. **14 of the 28 product subcategories in scope are unsupported**, documented in
    [`COVERAGE.md`](COVERAGE.md) rather than shown in the app. This is a stated limit
    rather than a hidden one, but it is still a limit: most of the energy buying
    market is not addressable from these two sources.
12. **The tailored pitch is written for 7,177 of 20,856 recommended pairs** (section
    7.8). Far down a filtered ranking, the company screen shows the asset table and
    score breakdown with a general line instead of a written pitch.

### Deliberately out of scope

Funding and financing signals, hiring signals, procurement announcements, named
decision-makers, and true corporate hierarchy. Each would raise the hit rate, each needs
sources beyond EIA and ERCOT, and none is needed to demonstrate the approach.

## 11. Project layout

```
pipeline/
  sources/
    eia_860.py          EIA-860M index walk, download, national parse, sample I/O
    ercot_queue.py      MIS discovery, download, queue + outcome sheet parsing
  history.py            month-over-month diffing, directional events, attribution
  normalize.py          company-name canonicalization, technology + stage mapping
  profiles.py           plant aggregation, materiality floor, company rollup,
                        three asset classes, segment split, backup detection,
                        "why now"
  scoring.py            weights, viability, buying + operating windows, 15 seller
                        profiles, confidence, actions  ← single source of truth
  outreach.py           seller-facing copy: size phrase, needs paragraph, draft
                        message, buyer titles, and the unsupported-category reasons
  build.py              orchestration, dataset.json, both app builds, math
                        verification, pitch budgeting
  selftest.py           build-time invariant checks on the finished dataset
  make_eia_sample.py    regenerates the EIA fallback
data/sample/            bundled fallbacks (ERCOT: real snapshot · EIA: Texas subset)
docs/EXPANSION-PLAN.md  national expansion strategy: source feasibility, seller
                        mapping, architecture, roadmap, trade-offs
docs/DEMAND-SIDE-FEASIBILITY.md
                        demand-side assessment: C&I consumers, grid services and
                        efficiency -- sources verified, rejected and sequenced
COVERAGE.md             every unsupported product and category, and why -- kept out
                        of the app so screen 1 stays a short list of what it can do
docs/                   dashboard screenshots used in this README
app/template.html       the app, with markers where the data is spliced in
refresh.sh              pull the latest reports and rebuild
serve.py                static server for the published split build
```

---

Data: [EIA](https://www.eia.gov/electricity/data/eia860m/) ·
[ERCOT](https://www.ercot.com/gridinfo/resource). Withdrawal-rate context:
Lawrence Berkeley National Laboratory, *Queued Up*.
