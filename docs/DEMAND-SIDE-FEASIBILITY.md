# Demand-side expansion: feasibility assessment and roadmap

**Status: assessment only. No demand-side ingestion has been built.**
Written against the build of 2026-12-01 (2,963 companies, 10,479 operating plants,
51 states, ERCOT development queue).

The direction set for the product is the whole electricity and energy ecosystem:
producers, infrastructure operators, distributed energy resources, and large
commercial and industrial consumers. Energy & Grid Services — VPPs, demand response,
microgrids, backup generation — and energy efficiency are core, not optional. Finance
& Insurance is out of scope and has been removed from the taxonomy (27 subcategories
across 7 categories, down from 30 across 8).

This document answers one question per source: **can it name a company we could sell
to, and does it carry a reason to call them this quarter?** Nothing here is built on
an assumption about a source I did not open.

---

## 0. The finding that reframes this expansion

**The product is already holding demand-side data and discarding it.**

The EIA-860M workbook we download every month carries a `Sector` column. The pipeline
reads the sheet and ignores that column, so every row lands in one undifferentiated
pool of "generators". The October 2026 file breaks down as:

| Sector | Units | Nameplate MW | Distinct entity names |
|---|---:|---:|---:|
| IPP Non-CHP | 14,671 | 658,972 | 4,167 |
| Electric Utility | 10,017 | 697,008 | 810 |
| Commercial Non-CHP | 1,252 | 2,960 | 315 |
| Industrial CHP | 998 | 27,486 | 337 |
| Commercial CHP | 673 | 3,126 | 197 |
| Industrial Non-CHP | 498 | 3,211 | 167 |
| IPP CHP | 443 | 28,879 | 161 |

The four Commercial and Industrial rows are **3,421 units held by 987 distinct named
organizations** — factories, hospitals, campuses and commercial operators with on-site
generation of 1 MW or more. They are energy *consumers* who happen to own generation,
and they are in the file today, named, located to county, with technology, prime mover
and online year.

Three more things in the same workbook, also unread:

| Field | Populated rows | What it is commercially |
|---|---:|---|
| `Planned` sheet | 2,325 generators · 975 entities · **51 states** | A national forward pipeline that is not an interconnection queue |
| `Planned Retirement Year` | 519 units | A dated replacement decision |
| `Planned Uprate Year` | 147 units | A dated capital project |
| `Planned Repower Year` | 48 units | A dated capital project |
| `Prime Mover Code` | 28,552 units | `IC` / `GT` identifies reciprocating-engine and turbine backup generation |

The `Planned` sheet matters beyond the demand side: it is a **national** forward-looking
dataset with named entities in all 51 states, which partially answers the limitation
that development projects are Texas-only. It is not an interconnection queue — it only
holds projects EIA considers planned, so it is smaller and later-stage than a queue —
but it names the entity, which CAISO, SPP and MISO do not.

**Consequence for sequencing.** The first phase of this expansion requires no new
source, no licence review and no new fetcher. It is reading fields out of a file we
already download. That is a materially different risk profile from integrating five
new providers, and it is why it goes first.

---

## 1. What the product covers today

| | Covered | Not covered |
|---|---|---|
| **Who** | Owners and developers of grid-scale generation | Energy consumers: factories, hospitals, data centers, commercial portfolios |
| **What** | 10,479 operating plants, 1,697 ERCOT queue projects | Load, consumption, tariffs, efficiency, demand flexibility |
| **Where** | Operating: 51 states. Development: Texas | — |
| **Why now** | Asset age, queue timing, directional momentum | Energy cost, emissions obligation, resilience need, retirement deadline |

The scoring model is **asset-centric**: a company is interesting because of generation
capacity it owns. Every component — ICP fit by technology, buying window by COD or
plant age, viability, momentum, MW, project count — is a statement about generating
assets. None of it transfers to a hospital buying demand response. This is the central
architectural problem, and section 4 addresses it directly.

---

## 2. Source feasibility assessment

Assessed on the criteria the expansion brief set: accessibility, data quality,
geographic coverage, update frequency, **company identification**, and commercial
relevance. Company identification is weighted hardest, because a dataset that cannot
name a buyer cannot support account-level selling however rich it is otherwise.

### 2.1 Verified and recommended

#### EIA-860M `Sector`, `Planned`, retirement and uprate fields — ALREADY INGESTED
| | |
|---|---|
| **Access** | Already downloaded monthly. No new dependency. |
| **Identification** | `Entity Name` — the operator. Same name-join caveats as today. |
| **Coverage** | National, 51 states. |
| **Cadence** | Monthly. |
| **Signal** | Dated retirements, uprates, repowers; planned operation years 2026–2033. |
| **Verdict** | **Build first.** Highest value per unit of effort in this document. |

#### ORNL / DOE Onsite Energy Installation Database
The successor to DOE's CHP and Microgrid Installation Databases, maintained by ICF and
Oak Ridge National Laboratory.

| | |
|---|---|
| **Access** | Free Excel download at `onsite-energy-installations.ornl.gov/download`, no login. An unauthenticated JSON API backs the public map. Separate CHP and microgrid extracts. Last updated 25 Aug 2026. |
| **Identification** | `organization` — the host organization, by brand name. Verified records include `H-E-B`, `Albany Medical Center`, `Alaska Village Electric Cooperative`, `Borough of Highland Park`, `U.S. Military`. |
| **Fields** | `organization`, `projectFacilityName`, `city`, `state`, `zipCode`, `marketSector`, `naicsCode`, `microgrid`, `districtEnergy`, `criticalInfrastructure`, `gridConnected`, `technologies`, per-technology capacity in kW (CHP, solar, wind, hydro, fuel cell, stationary power, battery kW and kWh), `chpFuel`, `chpPrimeMover`, `firstInstall`, `mostRecentInstall`, `lastVerifiedYear`. |
| **Coverage** | National. Industrial facilities of all sizes; other large energy users at ≥1 MW. |
| **Cadence** | Quarterly. |
| **Quality caveat** | `organization` is sometimes null, and sometimes names the **installer rather than the host** — observed `Aegis Energy Services` and `American Microgrid Solutions` in the `organization` field of records whose `projectFacilityName` is a building. This is the same class of problem as ERCOT's single-purpose subsidiaries and needs the same explicit handling. Much of its generation inventory is derived from EIA-860, LBNL *Tracking the Sun* and Sandia's storage database, so it **overlaps the fleet we already hold**; its distinct value is the microgrid / district-energy / critical-infrastructure classification and the host-facility typing, not additional capacity. |
| **Verdict** | **Build second.** This is the single source that activates the Energy & Grid Services category. |

#### ENERGY STAR Registry of Certified Buildings and Plants
| | |
|---|---|
| **Access** | Public registry with a "Download Results (CSV)" export, no login observed. 46,863 results, excluding certified data centers, which are listed separately. |
| **Identification** | **`Property Owner`** — a company or entity name — plus `Property Manager`. |
| **Fields** | Building name and address (street, city, state, ZIP), `Property Owner`, `Property Manager`, `Gross Floor Area (sq. ft.)`, `Property Type`, number of certifications and most recent year (1999–2026). |
| **Coverage** | National, commercial and industrial. `Property Type` spans Office, K-12 School, Hotel, Cement, Petroleum Refinery, Pharmaceutical Manufacturing. |
| **Cadence** | Not stated on the page. **Unverified.** |
| **Quality caveat** | Selection bias is severe and must be stated in the product: these are buildings that *earned* certification, so they are the efficient ones. For an efficiency seller that inverts the signal — a certified building is a *worse* prospect for basic retrofit work and a *better* one for ongoing optimization. CSV column names were not verified, only the fields shown per record. |
| **Verdict** | **Build third**, with the selection bias stated on screen. |

#### EPA Greenhouse Gas Reporting Program (GHGRP)
| | |
|---|---|
| **Access** | Facility-level download via FLIGHT and Envirofacts; a separate **Reported Parent Companies** spreadsheet gives each facility's highest-level US parent and percent ownership. |
| **Identification** | Facility name plus reported parent company. The best corporate resolution of any source here. |
| **Fields** | Facility name, city, county, state, ZIP, NAICS, reporting program ID, parent company, emissions by subpart. |
| **Coverage** | National, **but only facilities emitting ≥25,000 t CO2e** — over 8,000 reporters for RY2023. Heavy industry, refineries, chemicals, cement, paper, metals, landfills, power plants. |
| **Cadence** | **Annual**, published roughly 16 months after the reporting year. |
| **Quality caveat** | The threshold excludes essentially every data center, hospital and commercial building, because their emissions are indirect. EPA states its data does not reflect all emissions associated with a parent company. Annual cadence means no month-over-month momentum is measurable — the same constraint the operating fleet already has. |
| **Verdict** | **Build fourth.** The right source for *factories*, and the wrong one for everything else on the demand side. |

### 2.2 Assessed and conditionally usable

#### Municipal building energy benchmarking disclosures
NYC Local Law 84, Chicago, Seattle and roughly two dozen other jurisdictions publish
building-level energy use annually, mostly sourced from ENERGY STAR Portfolio Manager.

- **Why it is the best efficiency signal available:** it carries measured energy use
  intensity per building, which is the only public number that says a specific
  building is wasting energy. Every other source infers.
- **Why it is hard:** every city is a separate dataset with a separate schema and a
  separate release cadence. Coverage is by floor-area threshold (Chicago >50,000 sq ft,
  Seattle >20,000 sq ft), so the datasets describe large buildings in a few dozen
  cities, not a national picture.
- **Identification problem:** these datasets typically name the *property* and often
  the owner of record, which for commercial real estate is frequently an LLC per
  building — the SPV problem again, in a new domain.
- **Verdict:** usable, city by city, and should be scoped to a small number of large
  cities rather than attempted nationally. It must never be presented as national
  coverage.

#### PNNL IM3 Data Center Atlas
| | |
|---|---|
| **Access** | Free, DOE national-laboratory product; GeoPackage and CSV; ODbL licence. |
| **Coverage** | Existing US data center locations, plus projected load growth across 37 CONUS states. |
| **Quality caveat** | **Locations are derived from OpenStreetMap**, a crowd-sourced database, so completeness varies and operator attribution is unreliable. |
| **Verdict** | Usable for territory and load context. **Not account-grade** on its own. The ENERGY STAR certified data center list is a smaller but better-identified complement. |

### 2.3 Assessed and rejected as account sources

| Source | Why it cannot support account-level selling |
|---|---|
| **EIA-861 demand response and energy efficiency files** | Reported **per utility**, organized by state, sector and balancing authority. It tells you how many customers a utility enrolled in demand response; it never names one. Excellent for market sizing, useless for a call list. |
| **ISO/RTO demand response registrations** | Registered at the **aggregator** level. The curtailment service provider is named, the participating facility is not. |
| **Press releases and procurement announcements** | Restated from the earlier assessment and still rejected. Inferring buying intent from marketing copy is fabrication, which this product refuses. |
| **Commercial data center and facility databases** | Several exist with better coverage than any public source. All are paid, and most licences forbid redistribution of the sort this product does. A licence review would have to precede any work. |

### 2.4 The honest gap: demand response and VPPs

The product direction names VPPs and demand response as core. The assessment finding is
uncomfortable and should be stated plainly rather than engineered around:

> **There is no public, company-resolved registry of facilities enrolled in demand
> response or participating in a virtual power plant.** EIA-861 aggregates to the
> utility. ISO registrations stop at the aggregator. No source assessed here names a
> participating site.

What *can* be built is a defensible **proxy**: a facility holding on-site generation or
storage, flagged `criticalInfrastructure` or `gridConnected` in the ORNL database, in a
state with an active DR programme, is a credible VPP or DR prospect. That is an
inference from asset ownership, not an observation of enrollment, and the product must
label it as such — a *likely candidate*, never an "active buying signal". Shipping it
any other way would be exactly the fabrication the earlier briefs prohibited.

---

## 3. Seller category mapping

27 subcategories across 7 categories, after removing Finance & Insurance. Current
state, and what each source would unlock.

### Would become supported

| Category | Subcategory | Unlocked by | Signal |
|---|---|---|---|
| Energy & Grid Services | **Microgrids** | ORNL Onsite Energy | `microgrid` flag, host organization, technologies, install year |
| Energy & Grid Services | **Backup generation** | EIA-860M prime mover + ORNL | Reciprocating-engine and stationary-power capacity at a named host |
| Equipment & Hardware | **Transformers & electrical equipment** | EIA-860M planned uprate/repower | 195 dated capital projects |
| Energy Efficiency | **Energy audits** | ENERGY STAR + benchmarking | Named owner, property type, floor area, measured EUI |
| Energy Efficiency | **C&I energy efficiency** | ENERGY STAR + GHGRP | Named owner or parent, facility type, NAICS, scale |
| Energy Efficiency | **Carbon management** | GHGRP | Reported emissions and parent company — a disclosure obligation is a real buying trigger |

### Would become partially supported, and must be labelled so

| Subcategory | What is real | What is inferred |
|---|---|---|
| **Demand response** | The facility, its owner, its on-site assets | That it would enroll. Nothing observes enrollment. |
| **Virtual power plants** | Distributed assets at named hosts | That the host would aggregate them |

### Would remain unsupported

| Subcategory | Missing fact |
|---|---|
| Energy trading & optimization | Market position, settlement and price exposure data; none public per company |
| Cybersecurity | No public signal distinguishes a buyer from a non-buyer |
| Energy management systems | Needs incumbent-system or building-controls data |
| Regulatory / environmental / strategy consulting | Needs permitting, docket and compliance records keyed to company |
| Electrical engineering · Infrastructure construction | No public scope-of-work signal |

### Removed from scope
Finance & Insurance, and its three subcategories (project financing, infrastructure
investment, energy insurance). Removed from the taxonomy entirely rather than listed as
unsupported, so nothing on screen implies we intend to serve it later. A self-test
invariant now fails the build if it reappears.

**Net:** 12 supported today → **18 supported, 2 partial, 7 unsupported** of 27.

---

## 4. Architecture: what actually has to change

This is not another source module. The demand side breaks an assumption the whole
scoring model rests on.

### 4.1 A third record type

Today every row is an `Asset` with `asset_state ∈ {queued, operating}` and a capacity
in MW. A hospital is not that. It needs a `Site` record:

```
Site
  organization        the host, by brand name
  facility_name       the site
  city, state, zip, county
  facility_type       hospital, factory, data center, office, campus, grocery
  naics
  floor_area          where known (ENERGY STAR, benchmarking)
  emissions           where known (GHGRP)
  onsite_assets[]     generation, storage, CHP, microgrid, backup
  flags               microgrid, district_energy, critical_infrastructure, grid_connected
  disclosure          benchmarking obligation, certification year, EUI
```

`asset_state` becomes `{queued, operating, site}`. The existing dispatch in
`score_project` already branches on class, and seller profiles already declare which
classes they sell into via `asset_states` — so the *mechanism* extends cleanly. What
does not extend is the scoring content.

### 4.2 Scoring: a genuinely new model, and only here

The earlier brief's constraint was to preserve the validated scoring architecture and
introduce new models only where the market requires fundamentally different signals.
The demand side is that case, and it is worth being precise about why:

| Component | Generation assets | Demand-side sites |
|---|---|---|
| ICP fit | Technology multipliers (storage 1.0, coal 0.1) | Facility type and NAICS |
| Buying window | Months to COD, or plant age | Disclosure deadline, certification expiry, retirement date, equipment vintage |
| Viability | Queue stage, IA signed | **Not applicable — the site exists** |
| Momentum | Month-over-month queue movement | **Not measurable from annual/quarterly sources** |
| Size | Nameplate MW | Floor area, emissions, or on-site kW — **never MW, which is not what they buy** |
| Count | Projects | Sites in the portfolio — a 40-store grocery chain is one account, forty opportunities |

Two components therefore go to zero weight on sites, for exactly the reason they are
already zero on operating plants, and the existing invariant that enforces zero
weights for non-discriminating components should be extended to cover the site class.

**The multi-site rollup is the commercially valuable part.** H-E-B is one account with
many stores. That is the same parent-rollup problem the product already solves for
developers, pointed at a different population, and it is what turns a list of 46,863
buildings into a list of a few thousand sellable accounts.

### 4.3 Identity is the binding constraint, again

Every phase of this roadmap runs into the same wall the ISO assessment ran into:
**does the record name a company you can call?** The sources that do (ORNL
`organization`, ENERGY STAR `Property Owner`, GHGRP parent company) are the ones worth
building. The sources that do not (EIA-861, ISO DR registrations) are not, regardless
of how much energy they describe.

Cross-source company resolution is the hard problem and will be the main source of
defects: `H-E-B` in ORNL, `HEB Grocery Company LP` in GHGRP, and a property LLC in a
benchmarking file may be one account. The existing canonicalization in `normalize.py`
was built for exactly this and will need demand-side-specific rules — and, as with
`Georgia Power`, it will need testing against real names before being trusted.

---

## 5. Roadmap

Sequenced by evidence strength and dependency, not by segment glamour. Each phase ships
a working product and states its own coverage honestly. **No phase integrates a source
whose company identification has not been verified first.**

### Phase 1 — Unlock what EIA-860M already contains
*No new source. No licence question. The file is already on disk.*

- Read `Sector`; separate C&I self-generation from utilities and IPPs.
- Ingest the `Planned` sheet: 2,325 planned generators, 975 entities, 51 states — a
  national forward pipeline, clearly distinguished from the ERCOT queue, which is a
  different kind of evidence and must not be merged with it.
- Ingest planned retirement, uprate and repower dates as dated buying windows.
- Use `Prime Mover Code` to identify backup generation.
- **Delivers:** backup generation and transformers/electrical equipment as supported
  categories; national forward-looking signal for every existing seller; a first,
  honest C&I population of 987 named organizations.
- **Risk:** low. Existing fetcher, existing parser, existing company resolution.

### Phase 2 — ORNL Onsite Energy Installation Database
- Ingest the quarterly Excel extract; model microgrid, district energy and critical
  infrastructure flags.
- Handle the installer-vs-host ambiguity in `organization` explicitly: where the
  organization looks like an energy services company rather than a host, treat the
  account as unresolved and route it to *research and enrich* rather than guessing.
- De-duplicate against the EIA fleet, since much of this database is derived from it.
- **Delivers:** Microgrids supported; Demand response and VPPs as *labelled proxies*.
- **Risk:** medium, concentrated in de-duplication and host identification.

### Phase 3 — The `Site` record and demand-side scoring
- Introduce the third class and its scoring model; extend the zero-weight invariant.
- Build multi-site parent rollup.
- **Risk:** medium-high. This is the architectural phase and should not be bundled with
  a new source.

### Phase 4 — ENERGY STAR Registry
- 46,863 buildings and plants with named owners.
- State the selection bias on screen.
- **Delivers:** Energy audits, C&I energy efficiency.
- **Risk:** medium. Cadence unverified; CSV schema unverified.

### Phase 5 — EPA GHGRP
- Facility file plus the parent company file.
- **Delivers:** Carbon management; much better corporate resolution for factories.
- **Risk:** low technically. The constraint is annual cadence and the 25,000 t threshold.

### Phase 6 — Municipal benchmarking, a few cities only
- Start with the largest, best-documented programmes.
- Must be presented as city-level coverage, never national.

### Deferred pending a licence review
PJM's queue, and any commercial facility or data center database. Neither should be
touched before someone has read the terms.

### Not on the roadmap
Energy trading, cybersecurity, energy management systems, and the three consulting
subcategories. Each fails on a missing fact, not on effort, and each should stay
visible in the UI with its reason.

---

## 6. Limitations and trade-offs

1. **The brief asks for the whole energy ecosystem; the public data supports most of
   it, unevenly.** Generation is excellent. Large industry is good but annual.
   Commercial buildings are good where certified or where a city mandates disclosure,
   and absent otherwise. Data centers are the weakest segment in public data, which is
   the inverse of their commercial importance right now.
2. **Demand response and VPP enrollment is not observable.** Section 2.4. The product
   can offer a labelled proxy or nothing; it cannot offer a signal.
3. **No momentum on the demand side.** Quarterly and annual sources cannot support the
   month-over-month diffing that makes the ERCOT half of the product distinctive.
4. **Cross-source identity is the main defect risk**, and it will not be fully solved.
   Expect a meaningful share of demand-side accounts to route to *research and enrich*.
5. **Selection bias runs in opposite directions by source.** GHGRP over-represents
   heavy emitters; ENERGY STAR over-represents efficient buildings; benchmarking
   over-represents large buildings in a few cities. A combined account list inherits
   all three, and the UI has to say so per source rather than once in a footnote.
6. **Breadth will dilute the per-account evidence** unless resisted. Today a
   recommendation rests on a named project with a date. A demand-side recommendation
   may rest on a named building with a floor area, which is thinner. The confidence
   score and action framework already exist to handle exactly this and should carry the
   weight rather than the opportunity score being inflated to compensate.
7. **This assessment verified access and fields; it did not verify volumes.** Record
   counts for the ORNL database and the exact ENERGY STAR CSV schema were not
   confirmed, because scripted bulk querying of those endpoints was out of scope here.
   Each phase should begin by confirming volume before design.

---

Sources opened for this assessment: EIA-860M `october_generator2026.xlsx` (local),
`onsite-energy-installations.ornl.gov` (database, download page and public API),
`energystar.gov/buildings/certified_buildings_and_plants`, EPA GHGRP data sets pages,
EIA Form 861 detailed data pages, PNNL IM3 Data Center Atlas listings, and the Seattle
and Chicago benchmarking dataset catalogue entries.
