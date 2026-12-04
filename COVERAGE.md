# Coverage limitations

The primary interface shows only what this build can serve: six categories, each
holding at least one product the data can score with evidence. This document is the
other half of that decision — the one category and fourteen products it cannot serve,
and why, kept out of the interface so a seller's first screen is never a list to read
past.

Every count here is pulled from the same taxonomy the build validates at build time
(`pipeline/selftest.py`, "Taxonomy is complete"), so it cannot go stale independently
of the running app.

## What's shown, briefly

| Category | Supported products |
|---|---|
| Software & Technology | Grid software · Asset management software · Energy analytics and AI |
| Equipment & Hardware | Battery storage · Solar equipment · Wind equipment · Generators & turbines · Transformers & electrical equipment |
| Operations & Maintenance | O&M services · Inspection and monitoring · Equipment repair and refurbishment |
| Engineering & Construction | EPC services |
| Energy & Grid Services | Backup generation |
| Consulting & Advisory | Interconnection consulting |

## What's not shown, and why

### Energy Efficiency & Sustainability — no supported product

Every source integrated here measures *generation*: what a company owns, builds or
operates, and how much power it produces. This whole category sells against
*consumption* — how much a building or process uses and wastes — which is a different
measurement that none of these sources make.

- **Energy audits** — the buyer is now partly visible (931 commercial and industrial
  facilities that own generation, from Phase 1), but there is still no load,
  consumption or floor-area figure to rank one facility's waste above another's.
- **C&I energy efficiency** — the same gap, for the same reason.
- **Carbon management** — needs emissions commitments or inventories; not in a
  generation dataset.

### Energy & Grid Services — one of five products supported

Backup generation is supported because EIA-860M's prime mover code identifies the
asset directly. The other four fail on the same gap: the facilities exist in this
data, but nothing says which of them participate in the specific programme being
sold.

- **Virtual power plants** — distributed assets at named facilities are visible; no
  public source says which are enrolled in an aggregation. Owning a battery is not
  the same as selling its flexibility, and this build will not infer one from the
  other.
- **Demand response** — enrolment is not observable: EIA-861 reports participation
  per utility and never names a customer; ISO registrations stop at the aggregator
  rather than the participating site.
- **Microgrids** — EIA does not say whether a site can island from the grid, which is
  what makes it a microgrid rather than a facility with a generator. That flag lives
  in DOE's onsite-energy database, which is not integrated.
- **Energy trading & optimization** — needs market price, settlement and position
  data; none ingested.

### Software & Technology — two of five products not supported

- **Cybersecurity** — no source carries a security posture, an incident, or a
  compliance deadline.
- **Energy management systems** — the buyer is a building or facility owner, a
  population this data does not resolve to beyond the 931 C&I facilities already
  surfaced for other products.

### Engineering & Construction — one of two products supported

- **Electrical engineering** and **Infrastructure construction** — indistinguishable
  from EPC services in this data: the same accounts, the same timing, nothing that
  separates one discipline from another.

### Consulting & Advisory — one of four products supported

- **Energy strategy** — indistinguishable from EPC and interconnection accounts here,
  for the same reason.
- **Regulatory consulting** — FERC filings are unstructured prose; there is no
  reliable mapping from a filing to a company's need.
- **Environmental consulting** — needs permitting and environmental review status,
  which is not ingested.

## What would close these gaps

Nothing above is a dead end — each names the specific fact that is missing, not a
judgment that the market is unreachable:

- A **DR/VPP participant registry**, if one becomes public, turns on three products
  at once (VPPs, demand response, part of energy strategy).
- The **DOE onsite-energy / combined-heat-and-power database** turns on microgrids.
- **Consumption or load data** for C&I facilities turns on both efficiency products.
- A **security-posture or compliance-deadline feed** turns on cybersecurity.

None of these is part of the current build. Phase 2 of
[`docs/DEMAND-SIDE-FEASIBILITY.md`](docs/DEMAND-SIDE-FEASIBILITY.md) assesses the
first three; it has not been started.
