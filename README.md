# Energy GTM Signal Engine

**A go-to-market signal engine for the ERCOT power market.** It ingests the Texas grid
interconnection queue, resolves developers to parent companies, scores each account as
a sales opportunity from project-level evidence, and recommends one next action per
account — for the specific thing you sell.

### ▶️ [**Open the live dashboard**](https://claude.ai/artifact/EHZ8v7at4aLKFuwSh5W7Ex)

---

## Executive summary

**The problem.** ERCOT publishes its interconnection queue every month: 1,697 active
projects and 450 GW of requested capacity, free to anyone. A seller seeking the
companies building power in Texas already has the data. What the spreadsheet will not
tell them is who actually owns each project, which projects are real rather than
speculative, which are close enough to a buying decision to be worth a call this week,
and which accounts are moving forward rather than quietly slipping. Territories get
worked by capacity and by name recognition instead.

**The solution.** A Python pipeline joins the ERCOT queue to the EIA-860 operating
fleet, resolves single-purpose subsidiaries to parent companies, and diffs four
consecutive monthly reports to see what each project actually did. Every project is
scored on six components; project scores roll up to the account over the projects the
chosen seller can actually sell into, so picking "storage hardware" instead of "EPC
services" re-weights and re-ranks the whole list. Each account carries an opportunity
signal and, separately, a data confidence score. Crossing the two produces one
recommended action per account.

**The key finding.** Diffing consecutive reports showed **274 commercial operation
dates slipped against 12 that moved earlier** — 22.8 to one. The first version of this
scorer read ERCOT's "changes from last report" flag as momentum, so it was largely
rewarding projects for falling behind. Scoring each change by direction reversed the
sign and reshaped the weights: project size and count fell from half the score to 15
points, and timing, viability and verified direction took their place.

**Why a revenue team would use it.** It converts a 1,697-row public spreadsheet into a
ranked, filtered call list with the reason attached: 20 accounts to contact this week,
75 that need a few minutes of verification first, and 337 that are prospecting work
rather than calling work because the owner cannot be identified from ERCOT alone. Every
score opens into its own breakdown, so a rep can see why an account ranks where it does
and a manager can argue with the weights. Refresh is one command against the live ERCOT
feed each month.

**What it does not claim.** This is a prioritization and research tool. It has no
access to procurement outcomes, pipeline or closed-won data, and makes no claim about
conversion, win rate or revenue impact.

---

| | |
|---|---|
| **Current build** | ERCOT GIS Report, November 2026 — pulled live |
| **Coverage** | 1,697 active projects · 450,045 MW · 192 Texas counties · 1,232 companies |
| **History** | 4 consecutive monthly reports diffed |
| **Stack** | Python 3.9 standard library + `openpyxl`; single-file HTML app, no framework |
| **Interface** | A three-screen workflow: what you sell → your top 20 accounts → one company |
| **Tests** | 10 build-time invariant checks, plus page-vs-pipeline arithmetic verification |

---

## 1. The business problem

A seller covering the Texas power market has the opposite of a data problem. ERCOT
publishes every project requesting a grid connection, monthly, in public. The queue
currently holds 1,697 active projects and 450 GW of requested capacity — roughly five
times the peak demand of the entire ERCOT grid.

That volume is the problem. The spreadsheet tells you what exists. It does not tell you:

- **Who is behind it.** ERCOT records the *interconnecting entity*, which is almost
  always a single-purpose subsidiary — `Palomino Alpha, LLC` — not the parent a seller
  can actually call.
- **Whether it is real.** Berkeley Lab found roughly three quarters of US
  interconnection capacity requested between 2000 and 2020 had been withdrawn by the
  end of 2025. Queue presence is weak evidence of anything.
- **Whether it is relevant to you.** A battery vendor and an interconnection consultant
  are looking at the same 1,697 rows for entirely different reasons, at entirely
  different points in a project's life.
- **Whether anything is happening.** The monthly report flags that a row changed. It
  does not say whether the project advanced or fell apart.

This project turns that queue into a ranked, explainable account list that answers four
commercial questions and ends in a recommended action.

| Question | Component |
|---|---|
| Does this company need what I sell? | Seller / ICP fit |
| Is this the right time to approach them? | Buying window |
| How credible is the planned project? | Project viability |
| Is something meaningful happening recently? | Positive momentum |

> **Scope note.** This is a prioritization and research tool. It has no access to
> procurement outcomes, pipeline data or closed-won records, so it makes no claim about
> conversion, win rate or revenue. Every weight in it is a documented judgement call,
> exposed in the UI so it can be challenged and changed.

## 2. Who it is for

| User | What they get |
|---|---|
| **AE / BDR covering energy developers** | A weekly call list of 20 accounts, each with a named lead project and a pasteable opening line |
| **Sales / GTM engineer** | A reproducible pipeline and a scoring model whose every weight is in one file and visible in the UI |
| **RevOps / sales leadership** | Territory shape: where addressable capacity sits by technology, county and buying stage |
| **Partnerships / market analyst** | Month-over-month movement in the ERCOT queue, by company and by project |

The seller filter is the core interaction. Selecting *storage hardware* versus
*interconnection consulting* re-weights every component, changes the buying window and
the technology multipliers, and re-ranks the full list — because those two sellers are
genuinely looking for different companies at different moments.

## 3. The interface: three screens

The dashboard is a workflow, not a database. An earlier version put every company and
every column on one screen, which meant a new user had to decide what to look at before
they could do anything. It read as a query tool for someone who already knew the
dataset. The product is now **one question per screen**.

### Screen 1 — what do you sell?

![Choosing what you sell](docs/01-what-you-sell.png)

Nothing but the question and five cards. Nothing downstream means anything until it is
answered: "best account" is not a property of a company, it is a property of a company
*and* a product. Making it the first and only decision on screen 1 removes the setup
step that the old filter rail buried in a sidebar. The choice is remembered, and
changes from a small control in the header on every later screen.

### Screen 2 — your top 20 accounts

![The top twenty accounts](docs/02-top-accounts.png)

Twenty rows, four columns: who, how big in plain language, why now in one sentence, and
one button. Twenty is a week of calling, not a dataset to browse — a list that ends is
a list that gets worked. Technology, county and minimum-MW filters sit in a bar that is
collapsed by default, and they apply *before* the top twenty is taken, so narrowing to
one county returns the best twenty in that county rather than whatever survives from a
fixed list.

Confidence scores, lead codes, net momentum, viability, addressable MW, technology mix
and the five-way action taxonomy are all gone from this screen. None of them are gone
from the product: they are on screen 3, under "How we scored this company", where a
seller has a reason to read them. A quiet "See all companies" link opens the full
sortable dataset for anyone who wants it, and is deliberately not the default.

### Screen 3 — one company

![One company](docs/03-company.png)

One scrolling page, three sections, no tabs and no nested panels: **what they're
building** (their projects, soonest online date first), **why they need what you sell**
(two or three sentences tying those specific projects to the selected product), and
**what to say** (a copyable opening message with one ask, plus the job titles that
usually own the purchase).

![How we scored this company](docs/04-how-we-scored.png)

At the bottom, one expandable item holds the full score breakdown: every weighted
component, its sub-score, the evidence behind it and the rule that produced it. This is
where the columns removed from screen 2 live. The model stayed inspectable; it stopped
being the first thing a seller has to read.

**What is generated where.** Every sentence on screens 2 and 3 — the plain-language
size, the one-line "why now", the needs paragraph and the draft message — is written by
the pipeline (`pipeline/outreach.py`) and shipped in the dataset. The page renders
strings and never assembles them, so there is exactly one auditable place where the
product makes a claim about an account, and the copy cannot drift from the model: the
buying-window sentence, for instance, counts projects using the same bounds and ramp
that `scoring.BUYING_WINDOWS` uses to score them.

The redesign changed no ingestion, normalization or scoring code. Weights, windows,
multipliers and thresholds are untouched; the same dataset drives both.

## 4. Key finding## 4. Key finding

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
diff makes available. It does not always succeed: a project cancelled out of a queue
older than the four reports held here has nothing left to look up, which is why 6 of
the 16 cancellations stay unattributed. The dashboard reports both numbers rather than
the flattering one. Separately, the weights table below counts 11 commissioning events,
not 21, because it counts only scored changes on projects still in the queue.

## 5. Architecture

```
  ERCOT MIS (report type 15933)            EIA-860M index
  last 4 monthly GIS Reports (.xlsx)       current generator workbook (.xlsx)
            │                                       │
            ▼                                       ▼
  sources/ercot_queue.py                   sources/eia_860.py
  · queue sheets (large + small gen)       · operating fleet, TX
  · outcome sheets (inactive,              · falls back to bundled sample
    cancelled, commissioned)                 and flags every figure
  · falls back to a frozen real snapshot
            │                                       │
            └───────────────┬───────────────────────┘
                            ▼
                     normalize.py          company-name canonicalization,
                                           technology + stage mapping
                            │
                            ▼
                     history.py            month-over-month diff by project ID
                                           → directional, weighted events
                                           → outcome attribution
                            │
                            ▼
                     profiles.py           project enrichment, company rollup,
                                           ERCOT↔EIA join, "why now" generation
                            │
                            ▼
                     scoring.py            viability · buying windows · ICP fit
                                           seller profiles · confidence · actions
                            │
                            ▼
                     build.py ──► selftest.py   10 invariant checks
                            │    └► verify_browser_math()
                            ▼
              data/dataset.json  +  app/index.html
                                    (single self-contained file)
```

**Design decisions worth calling out:**

- **Each source is an independent module** with its own parser, its own `load()` and its
  own sample fallback. One source failing never takes the other down.
- **Scoring is project-first.** Every project is scored on its own; company components
  aggregate only the projects the selected seller can actually sell into.
- **One source of truth for the model.** Weights, windows, multipliers and thresholds
  live in `scoring.py` and are *exported* to the page. The dashboard's methodology
  section, breakdowns and action matrix all render from those exported values, so the
  page cannot drift from the numbers that produced the scores.
- **The page does arithmetic, never judgement.** `verify_browser_math()` reproduces the
  dashboard's own calculation in Python and asserts it matches for every company and
  every seller profile before anything ships.

## 6. Data sources

| | Source | Used for | Live |
|---|---|---|---|
| Queue | [ERCOT GIS Report](https://www.ercot.com/gridinfo/resource) | Projects, entity, county, MW, fuel/technology, requested COD, study phase, IA date | ✅ |
| Outcomes | Same workbook — Inactive, Cancellation, Commissioning sheets | Viability evidence and attributable outcomes | ✅ |
| History | Previous 3 GIS Reports | Directional month-over-month momentum | ✅ |
| Fleet | [EIA Form 860 / 860M](https://www.eia.gov/electricity/data/eia860m/) | Existing operating capacity per company | ✅ |

**Two parsing details that matter:**

1. **The header row floats between monthly reports** (row 31 on Large Gen, row 15 on
   Small Gen in the November 2026 file). It is located by searching for the row
   containing both `INR` and `Project Name`.
2. **Report type 15933 is not only the GIS Report.** ERCOT files the monthly Co-located
   Battery Identification Report under the same type, and it is frequently the *newest*
   `.xlsx` in the feed. Taking "the latest xlsx" silently parses the wrong workbook.
   The fetcher filters on the `GIS_Report` filename prefix.

3. **EIA's index advertises months it has not published.** This one was misdiagnosed
   for several builds. The index links `december_generator2026.xlsx` and
   `november_generator2026.xlsx`; requesting either returns **HTTP 200 with a redirect
   to EIA's Electricity landing page**, not a 404 — 55,914 bytes of HTML where a 14 MB
   workbook should be. Taking the first link therefore failed every time, and the
   earlier read of that failure ("EIA blocks non-browser clients") was wrong: October
   2026 and every month before it download normally with the same client and headers.
   The fetcher now walks the index newest-first and takes the newest workbook that
   actually arrives as a zip, reporting the skipped months in the UI's source line.

The sample fallback is still wired and still honest: if nothing downloads, **every
figure derived from it is badged `sample` in the UI**, including inside the generated
"why now" sentence, so it cannot be pasted into an email without the caveat.

The ERCOT sample, by contrast, is a *real frozen snapshot*, overwritten by every
successful live pull, so the offline path always replays the last good report.

## 7. Scoring methodology

### Base weights

| Component | Weight | Measured over |
|---|---|---|
| Seller / ICP fit | 25 | Capacity-weighted technology multipliers across the queue |
| Buying window | 25 | 60% best addressable project + 40% capacity-weighted portfolio |
| Project viability | 20 | Capacity-weighted mean viability of addressable projects |
| Positive momentum | 15 | Log-scaled positive event points, less a penalty for negatives |
| Opportunity size | 10 | Log-scaled **addressable** MW (3,000 MW = full marks) |
| Active relevant projects | 5 | Log-scaled count of addressable projects (8 = full marks) |

Size and count are 15 points, not the 50 they carried in the first version. What remains
is measured over addressable capacity only. **Log scaling throughout:** a developer with
40 projects is not four times the opportunity of one with 10, and linear scaling pins a
handful of mega-developers at 100 while flattening everyone else into noise.

### Project viability

```
viability = 0.50 × study stage (0–4, normalized)
          + 0.25 × interconnection agreement signed
          + 0.25 × queue pace for its vintage
          − delay penalty (0.12 per slip, +0.08 once repeated, capped at 0.35)
```

Queue pace reads the queue year from the project ID (`23INR0483` → 2023): under two
years old scores full marks, over seven scores zero. A project that reached FIS complete
has its age penalty halved — it earned the time. A project with an ERCOT commissioning
approval floors at 0.95.

### Buying window

Different things are bought at different points in a project's life, so each seller has
a window in months before the requested commercial operation date.

| Seller | Window | Why |
|---|---|---|
| Interconnection consulting | 30 → 72 | The work happens during the study process |
| EPC services | 12 → 30 | Awarded on a construction calendar |
| Storage hardware | 9 → 24 | Equipment procurement precedes construction |
| Grid software | −12 → 12 | Bought around commissioning and operations |
| O&M services | −24 → 6 | Contracted as a plant approaches and passes COD |

Negative means *after* commercial operation.

### Momentum, by direction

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

### Data confidence — a separate score

Confidence weights what we know about the **account**, not the pipeline's health. Data
freshness is identical for every company in a build and would only move everyone
together.

| Signal | Weight |
|---|---|
| Resolved to a named parent, not a bare SPV | 0.30 |
| More than one project corroborating | 0.20 |
| Matched to a real operating fleet | 0.20 |
| Live ERCOT pull rather than bundled snapshot | 0.17 |
| Month-over-month history available | 0.13 |

Current build: **37 High · 213 Medium · 982 Low.**

### From two scores to one action

The opportunity signal and confidence are never blended — that would hide which of the
two is weak, and the two weaknesses call for different work.

| | **High confidence** ≥ 0.75 | **Medium** ≥ 0.50 | **Low** |
|---|---|---|---|
| **signal ≥ 70** | Prioritize outreach | Verify, then contact | Research and enrich |
| **signal ≥ 45** | Monitor | Monitor | Deprioritize |
| **below 45** | Deprioritize | Deprioritize | Deprioritize |

The top row is the point of the split. All three are strong opportunities; they differ
only in how much groundwork sits between the seller and a credible first call:

- **Prioritize outreach** — none. Named parent, corroborating projects, fleet on record.
- **Verify, then contact** — one gap to close, usually an unconfirmed parent or no fleet
  match. Minutes of checking.
- **Research and enrich** — the account itself is unidentified. Real signal, but a
  prospecting task rather than a calling task.

Current build, default profile: **20 outreach · 75 verify · 337 enrich · 148 monitor ·
652 deprioritize.** A company with nothing addressable is always deprioritized,
whatever the arithmetic says.

### "Why now"

One sentence per company per seller, generated from that company's own data and led by
the project that drives the score:

> **Tempus Power Management** — Prairie Horizon Energy Storage 1, a 102.1 MW storage
> project in Robertson County, is targeting commercial operation in Q4 2027, and its
> interconnection study is complete.

One sentence, because the account list gives it one column. The rest of what the
pipeline knows about that account — portfolio size, what moved last month, which
projects slipped, the operating fleet — is on the company screen, where there is room
to read it. It reports the bad news too: a seller who walks into a slipping account
without knowing is worse off than one who does. If nothing in a company's queue is
relevant to the selected seller, the line says exactly that rather than inventing a
reason to call.

## 8. Testing and verification

Three layers, all run on every build. Any failure raises before anything is written.

**1. Page-vs-pipeline arithmetic.** `verify_browser_math()` reproduces the dashboard's
own score calculation in Python and asserts it matches the authoritative score for all
1,232 companies × 6 seller profiles. Sub-scores are rounded once, before weighting, so a
breakdown always sums to the score printed above it.

**2. Dataset invariants** — `pipeline/selftest.py`:

| # | Check |
|---|---|
| 1 | Every seller profile weights to exactly 100, over known components |
| 2 | Every score finite and within 0–100; every sub-score within 0–1 |
| 3 | Every component breakdown re-sums to its own score |
| 4 | Every recommended action matches the two scores it reads |
| 5 | No addressable pool exceeds its own queue; every lead project belongs to its company and is addressable |
| 6 | No project double counted; capacities sum to company totals |
| 7 | Every project carries finite viability, positive capacity, a published technology, sane timing |
| 8 | Every technology in the data has a multiplier in every profile |
| 9 | Sample-data flags match the sources actually used |
| 10 | Every company has a complete why-now line; nothing addressable never claims an opportunity |

**3. Rendered-page checks.** The dashboard is rendered headlessly and exercised —
sorting, seller switching, filters, the company screen — to confirm no console errors and
that the interactions produce the expected re-ranking. Every defect listed here was
found this way, not by reading the code: an inlined dataset concatenating with its
`null` placeholder (invalid JavaScript, blank page); a hardcoded count in a summary
tile; a modal scrim that swallowed every row click; filter counts that advertised more
rows than selecting them produced; and, in the three-screen rebuild, a project table
whose right-aligned MW column ran into the county beside it and a filter whose change
handler rewrote the DOM mid-blur.

```
Self-test: All 6 seller profiles weight to exactly 100.
Self-test: All 1232 companies x 6 profiles score within 0-100 on finite numbers.
Self-test: Every component breakdown re-sums to its own score.
Self-test: Every recommended action matches the score and confidence it reads.
Self-test: Addressable pools and lead projects are consistent for every profile.
Self-test: All 1697 projects are unique and roll up to their company's totals.
...
```

## 9. Setup

Requires Python 3.9+. `openpyxl` is the only third-party dependency, needed by the
`.xlsx` parsers; the offline path runs on the standard library alone. No API keys, no
credentials, no account anywhere.

```bash
git clone https://github.com/PreetiKarmarkar/energy-gtm-signal-engine.git
cd energy-gtm-signal-engine
./refresh.sh                 # creates .venv, pulls the latest ERCOT reports, rebuilds
open app/index.html          # the dashboard: one self-contained file, no server
```

| Command | Effect |
|---|---|
| `./refresh.sh` | Live pull, re-freeze the bundled samples, rebuild dataset and app |
| `./refresh.sh --offline` | Rebuild from bundled samples only, no network |
| `python3 -m pipeline.build --history 6` | Diff six monthly reports instead of four |
| `python3 -m pipeline.build --no-app` | Dataset only, skip rendering the page |
| `python3 serve.py` | Serve the split build at `localhost:8777` for editing |

Build outputs (`app/index.html`, `data/dataset.json`) are **not** committed — they are
regenerated by `refresh.sh`, and committing an 8 MB generated file on every monthly
refresh would bloat the history. The bundled sample CSVs *are* committed, so a fresh
clone with no network still produces a working dashboard.

**What the two paths produce.** `./refresh.sh` pulls four consecutive GIS Reports and
reproduces the figures quoted throughout this README: 1,697 projects, 37 high-confidence
accounts, 20 marked for outreach. `./refresh.sh --offline` has only the single frozen
snapshot to work from — the monthly `.xlsx` workbooks live in `data/raw/`, which is
ignored — so it diffs **zero** report transitions. The dashboard still renders and
scores, but with no momentum events and no history to corroborate an account, nothing
reaches high confidence: 0 high · 37 medium · 1,195 low, and 0 accounts marked for
outreach. That is the model behaving correctly on thinner evidence, not a broken build.
Run `./refresh.sh` once with network access to see the figures above.

## 10. Limitations

Stated plainly, because a scoring tool that hides its limits is worse than no tool.

1. **No outcome data, so no validated weights.** Nothing here was fitted against
   procurement, pipeline or closed-won records, because none exist in these sources.
   Treat the ranking as a prioritized research list, not a forecast. It makes no claim
   about conversion or revenue.
2. **Fleet coverage is thin, though now real.** This build pulls EIA-860M live
   (`october_generator2026.xlsx`, 2,507 Texas generators) and matches 56 of 1,232
   companies to an operating fleet totalling 53,155 MW. The other 1,176 show no fleet
   — mostly because of the name-join limitation below, not because they own nothing.
3. **The ERCOT↔EIA join is a name join.** It misses fleets held under a
   differently-named operating subsidiary, which is most of them. A blank operating
   capacity means "no name match", not "owns nothing".
4. **982 of 1,232 companies are low confidence**, almost all single-project SPVs whose
   parent is not discoverable from the GIS Report. Resolving them properly needs an
   ownership dataset the free sources do not provide — which is exactly why those
   accounts route to *research and enrich* rather than to a seller's call list.
5. **Lowering the weight on size surfaces small, unidentifiable entities.** Cutting size
   and count from 50% to 15% is the right correction for "bigger ≠ better", but it lets
   a well-timed one-project SPV outrank a 27-project developer. The confidence score and
   action framework are the counterweight. With real outcome data, this trade-off is the
   first thing to revisit.
6. **Capacity is as requested, not as built**, and commercial operation dates are the
   developer's own target. Dates in the past are common and are treated as active.
7. **Offline builds have no momentum.** There is nothing to diff, so every project scores
   neutral on it. The build logs it, the dashboard swaps the insights section for a
   notice, and confidence is docked for every company.
8. **Momentum sees four reports, not a full history.** Enough to tell a one-off slip from
   a repeated delay; not enough to estimate a lifetime withdrawal rate. The dashboard
   reports only the rate *observed* over its own window and does not extrapolate.
9. **ERCOT only.** Other ISOs publish queues in different formats; each would need its
   own source module. The architecture is built for that, but it is not built.

### Deliberately out of scope

Funding and financing signals, hiring signals, procurement announcements, named
decision-makers, and true corporate hierarchy. Each would raise the hit rate, each needs
sources beyond ERCOT and EIA, and none is needed to demonstrate the approach.

## 11. Project layout

```
pipeline/
  sources/
    ercot_queue.py      MIS discovery, download, queue + outcome sheet parsing
    eia_860.py          EIA-860M index scrape, download, parse, sample I/O
  history.py            month-over-month diffing, directional events, attribution
  normalize.py          company-name canonicalization, technology + stage mapping
  profiles.py           project enrichment, company rollup, EIA join, "why now"
  scoring.py            weights, viability, buying windows, seller profiles,
                        confidence, action framework  ← single source of truth
  outreach.py           seller-facing copy: plain-language size, the needs
                        paragraph, the draft message, buyer job titles
  build.py              orchestration, dataset.json, index.html, math verification
  selftest.py           build-time invariant checks on the finished dataset
  make_eia_sample.py    regenerates the illustrative EIA fallback
data/sample/            bundled fallbacks (ERCOT: real snapshot · EIA: illustrative)
docs/                   dashboard screenshots used in this README
app/template.html       the three-screen app, with a marker where the dataset
                        is spliced in
refresh.sh              pull the latest reports and rebuild
serve.py                static server for the split build
```

---

Data: [ERCOT](https://www.ercot.com/gridinfo/resource) ·
[EIA](https://www.eia.gov/electricity/data/eia860m/). Withdrawal-rate context:
Lawrence Berkeley National Laboratory, *Queued Up*.
