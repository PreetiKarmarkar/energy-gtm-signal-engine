"""
Project enrichment and company profiles.

Order of work:

  1. build_projects()        attach canonical company, technology, stage, history-derived
                             momentum and viability to every project in the queue
  2. build_operating_assets() fold EIA generators into one scoreable row per plant
  3. build_fleet_index()     fold EIA generators into a per-company fleet summary
  4. build_company_profiles() group both asset classes by company and join the fleet
  5. build_why_now()         one pasteable sentence, led by the project that drives it

TWO ASSET CLASSES, ONE SCORING PATH

    A company's opportunity rows now carry `asset_state`, which is either "queued" (a
    project in an interconnection queue) or "operating" (a plant already running, from
    EIA-860M). They are different buying opportunities: a queued project is timed by
    how many months remain before commercial operation, and an operating plant is
    timed by how old it is.

    Both are scored by the same six components in scoring.py. Only the buying-window
    function differs, and each seller profile declares which asset classes it can sell
    into at all, so a storage-hardware seller never sees a 1970s hydro plant and an
    equipment-repair seller never sees a project that does not exist yet.

Scoring itself lives in scoring.py. This module's job is to produce the inputs it
needs, and to make every input traceable back to a row in a published report.
"""

from __future__ import annotations

import datetime as dt

from . import scoring
from .normalize import bucket_queue_technology, canonical_company, queue_stage

# Events carrying a positive weight count toward momentum; negative ones subtract.
# Administrative changes (a rename) are weighted zero and are shown but not scored.
from .history import EVENT_WEIGHTS


def _months_between(start: dt.date, end: dt.date) -> float:
    return ((end.year - start.year) * 12 + (end.month - start.month)
            + (end.day - start.day) / 30.0)


def _quarter(iso_date: str) -> str:
    date = dt.date.fromisoformat(iso_date)
    return "Q%d %d" % ((date.month - 1) // 3 + 1, date.year)


def _spell(count: int) -> str:
    words = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six",
             7: "Seven", 8: "Eight", 9: "Nine", 10: "Ten", 11: "Eleven", 12: "Twelve"}
    return words.get(count, "{:,}".format(count))


def _mw(value: float) -> str:
    if value >= 1000:
        return "{:,.0f} MW".format(value)
    return "{:,.1f} MW".format(value).replace(".0 MW", " MW")


def build_projects(raw_projects: list, as_of: dt.date, history: dict) -> list:
    """
    Enrich every queued project with everything the scorer needs.

    `history` is the output of history.build_history(). When it is empty (no network,
    or only one report available) projects simply carry no momentum events, and the
    confidence score reflects that.
    """
    per_project = (history or {}).get("per_project", {})
    projects = []

    for row in raw_projects:
        company = canonical_company(row["entity_raw"])
        stage = queue_stage(row.get("queue_phase"), row.get("ia_signed"))
        record = per_project.get(row["inr"], {})

        # Split the history's signed event weights into a positive and a negative total.
        # Keeping them apart is what lets the score reward progress and penalize
        # slippage separately, instead of netting them into one ambiguous number.
        events = record.get("events", [])
        positive = sum(e["weight"] for e in events if e["weight"] > 0)
        negative = sum(-e["weight"] for e in events if e["weight"] < 0)

        months_to_cod = None
        if row.get("cod"):
            try:
                months_to_cod = round(
                    _months_between(as_of, dt.date.fromisoformat(row["cod"])), 1)
            except ValueError:
                months_to_cod = None

        project = {
            "inr": row["inr"],
            "project_name": row["project_name"] or row["inr"],
            "entity_raw": row["entity_raw"],
            # A queue row is a project that does not exist yet.
            "asset_state": "queued",
            # ERCOT is the Texas interconnection. Carrying the state explicitly rather
            # than assuming it is what lets the account list filter by geography once
            # a second, national source is in the same list.
            "state": "TX",
            # Both belong to an operating plant. Carried as None so every asset row
            # has the same shape and the shipping projection can be a fixed list.
            "age_years": None,
            "operating_year": None,
            "company": company["name"],
            "company_key": company["key"],
            "rollup_rule": company["rollup_rule"],
            "county": row.get("county") or "Unknown",
            "zone": row.get("zone") or "",
            "cod": row.get("cod"),
            "months_to_cod": months_to_cod,
            "capacity_mw": round(row["capacity_mw"], 1),
            "tech": bucket_queue_technology(row.get("fuel_code"), row.get("tech_code")),
            "fuel_code": row.get("fuel_code", ""),
            "tech_code": row.get("tech_code", ""),
            "queue_phase": row.get("queue_phase", ""),
            "stage": stage["stage"],
            "stage_rank": stage["stage_rank"],
            "has_ia": stage["has_ia"],
            "ia_signed": row.get("ia_signed"),
            "size_category": row.get("size_category", ""),
            "events": events,
            "recent_events": record.get("recent_events", []),
            "momentum_positive": round(positive, 3),
            "momentum_negative": round(negative, 3),
            "delay_count": record.get("delay_count", 0),
            "delay_days": record.get("delay_days", 0),
            "commissioned": record.get("commissioned", False),
        }

        viability = scoring.project_viability(project, as_of)
        project["viability"] = round(viability["value"], 4)
        project["viability_reasons"] = viability["reasons"]
        project["is_new"] = any(e["type"] == "new" for e in record.get("recent_events", []))
        # Fields the EIA classes carry and the queue does not. ERCOT publishes no
        # sector, prime mover or retirement date, so these are absent rather than
        # guessed -- and stated as absent, so the shipped-field check stays honest
        # about which source knows what.
        project["sector"] = ""
        project["segment"] = "unknown"
        project["segment_label"] = "Sector not reported"
        project["prime_movers"] = []
        project["is_backup"] = False
        project["retire_year"] = None
        project["months_to_retire"] = None
        project["retiring_soon"] = False
        project["planned_year"] = None
        project["kind"] = None
        # Every ERCOT queue row is by definition inside ERCOT's balancing authority.
        project["ba"] = "ERCO"
        projects.append(project)

    return projects


# A seller has no addressable opportunity with every entity that files an EIA form.
# Thousands of them own a single small backup generator, and many are federal agencies,
# irrigation districts or municipal departments that no commercial seller can call.
# Requiring either real capacity or a multi-site footprint keeps the accounts a seller
# could actually work and drops the long tail. Both bars are needed: a floor on
# megawatts alone would discard an operator of forty small distributed plants, which is
# one of the best asset-management and software accounts in the dataset.
#
# These are commercial judgement calls, not data limits, and the build reports what
# share of national capacity survives them so the trade-off stays visible.
OPERATING_MIN_MW = 100.0
OPERATING_MIN_PLANTS = 3

# The materiality floor above asks "is this a power producer worth selling to", and
# for a producer, capacity is the right question: a 2 MW independent generator is not
# an account. For an energy *consumer* it is the wrong question entirely. A hospital
# with one 5 MW plant fails both bars and is still a real account for backup
# generation, microgrids and onsite energy -- what makes it sellable is that it is a
# large facility, not that it is a large generator.
#
# So consumers are held to EIA's own reporting threshold instead. Anything EIA lists
# is a site of at least 1 MW, which is already a substantial facility.
CONSUMER_MIN_MW = 1.0

# How near a filed retirement has to be before it changes what can be sold.
RETIRING_SOON_YEARS = 3

# EIA's sector string says whether the owner is in the business of selling power or
# is an energy *consumer* that happens to own plant. That distinction is the whole
# demand side, and it was being thrown away: the pipeline read the sheet and ignored
# the column. A hospital with a 5 MW plant is not a small IPP.
_SEGMENTS = (
    ("electric utility", "utility", "Utility"),
    ("ipp", "ipp", "Independent power producer"),
    ("commercial", "commercial", "Commercial facility"),
    ("industrial", "industrial", "Industrial facility"),
)

# Reciprocating engines and combustion turbines held by a commercial or industrial
# site are backup and standby generation. The technology bucket cannot see this --
# it reads "Gas" or "Oil" either way -- so the prime mover is what identifies the
# market, and the sector is what says the owner is a facility rather than a producer.
_BACKUP_PRIME_MOVERS = {"IC", "GT"}


def classify_segment(sector: str):
    """Map an EIA sector string onto (segment key, label). Unknown stays unknown."""
    low = (sector or "").strip().lower()
    for needle, key, label in _SEGMENTS:
        if low.startswith(needle):
            return key, label
    return "unknown", "Sector not reported"


def is_consumer(segment: str) -> bool:
    """True where the owner buys energy for its own operations rather than selling it."""
    return segment in ("commercial", "industrial")


def build_operating_assets(generators: list, as_of: dt.date,
                           min_mw: float = OPERATING_MIN_MW,
                           min_plants: int = OPERATING_MIN_PLANTS) -> dict:
    """
    Fold EIA generator rows into one scoreable row per plant, per company.

    Aggregated to the plant rather than the generator unit because a plant is what a
    seller sells into: "Comanche Peak" is one conversation, not two because it holds
    two reactors. Capacity is summed across the plant's units and the plant's vintage
    is its earliest unit, since the oldest equipment is what drives maintenance,
    refurbishment and recontracting.

    Returns {assets, dropped_companies, dropped_mw, kept_mw, states}.
    """
    # Group units into plants, and plants into companies.
    by_company = {}
    for gen in generators:
        company = canonical_company(gen["entity_raw"])
        plants = by_company.setdefault(company["key"], {"company": company, "plants": {}})
        plant_key = gen.get("plant_id") or gen.get("plant_name") or "unknown"
        plants["plants"].setdefault(plant_key, []).append(gen)

    assets = []
    kept_mw = dropped_mw = 0.0
    dropped_companies = 0

    for key, entry in by_company.items():
        company = entry["company"]
        plant_groups = entry["plants"]
        all_units = [u for units in plant_groups.values() for u in units]
        company_mw = sum(u["capacity_mw"] for u in all_units)

        # Which floor applies depends on what the company is. See CONSUMER_MIN_MW.
        company_sector_mw = {}
        for unit in all_units:
            sec = unit.get("sector") or ""
            company_sector_mw[sec] = company_sector_mw.get(sec, 0.0) + unit["capacity_mw"]
        dominant = (max(company_sector_mw, key=company_sector_mw.get)
                    if company_sector_mw else "")
        consumer = is_consumer(classify_segment(dominant)[0])

        # The materiality floor, applied per company rather than per plant so that a
        # qualifying operator keeps its small sites too.
        if consumer:
            keep = company_mw >= CONSUMER_MIN_MW
        else:
            keep = company_mw >= min_mw or len(plant_groups) >= min_plants
        if not keep:
            dropped_companies += 1
            dropped_mw += company_mw
            continue
        kept_mw += company_mw

        for plant_key, units in plant_groups.items():
            capacity = sum(u["capacity_mw"] for u in units)
            if capacity <= 0:
                continue

            years = [u["operating_year"] for u in units if u.get("operating_year")]
            vintage = min(years) if years else None
            age = (as_of.year - vintage) if vintage else None

            # The plant's technology is the bucket holding most of its megawatts.
            tech_mw = {}
            for unit in units:
                bucket = unit.get("tech_bucket") or "Other"
                tech_mw[bucket] = tech_mw.get(bucket, 0.0) + unit["capacity_mw"]
            tech = max(tech_mw, key=tech_mw.get)

            first = units[0]
            # A plant's sector is the sector of the units holding most of its MW,
            # since a site can mix an industrial CHP unit with a small PV array.
            sector_mw = {}
            for unit in units:
                sec = unit.get("sector") or ""
                sector_mw[sec] = sector_mw.get(sec, 0.0) + unit["capacity_mw"]
            sector = max(sector_mw, key=sector_mw.get) if sector_mw else ""
            segment, segment_label = classify_segment(sector)

            movers = {u.get("prime_mover") for u in units if u.get("prime_mover")}
            # The earliest filed retirement across the plant's units: the first one
            # out is what starts the replacement conversation.
            retire_years = [u["retire_year"] for u in units if u.get("retire_year")]
            retire_year = min(retire_years) if retire_years else None

            assets.append({
                # Namespaced so it can never collide with an ERCOT INR, and stable
                # across builds so month-over-month diffing can use it later.
                "inr": "EIA:%s" % plant_key,
                "project_name": first.get("plant_name") or ("Plant %s" % plant_key),
                "entity_raw": first["entity_raw"],
                "company": company["name"],
                "company_key": key,
                "rollup_rule": company["rollup_rule"],
                "asset_state": "operating",
                "state": first.get("state") or "",
                "county": first.get("county") or "Unknown",
                "zone": "",
                "plant_id": str(plant_key),
                "capacity_mw": round(capacity, 1),
                "tech": tech,
                "tech_mw": {k: round(v, 1) for k, v in tech_mw.items()},
                "units": len(units),
                "operating_year": vintage,
                "age_years": age,
                # An operating plant is long past any commercial operation date. The
                # field is kept so every row has the same shape, but no seller's
                # window is scored from it: scoring.py dispatches on asset_state and
                # uses age instead.
                "cod": ("%d-01-01" % vintage) if vintage else None,
                "months_to_cod": (-(age * 12.0) if age is not None else None),
                "stage": "Operating",
                "stage_rank": 4,
                "has_ia": True,
                "ia_signed": None,
                "fuel_code": "",
                "tech_code": "",
                "queue_phase": "",
                "size_category": "",
                # No momentum: this build holds one EIA snapshot, so there is no
                # month-over-month movement to measure for an operating plant. Scored
                # as zero and declared as zero, never imputed from the queue.
                "events": [],
                "recent_events": [],
                "momentum_positive": 0.0,
                "momentum_negative": 0.0,
                "delay_count": 0,
                "delay_days": 0,
                "commissioned": False,
                "is_new": False,
                # The plant exists and is on a federal filing. Viability asks whether a
                # project will get built; for an operating asset the question is already
                # answered, so it is 1.0 by definition rather than by estimate -- which
                # is also why seller profiles that only see operating assets put no
                # weight on the component at all.
                "viability": 1.0,
                "viability_reasons": [
                    "operating plant on federal record (EIA-860M)",
                    ("%d unit%s online since %d"
                     % (len(units), "" if len(units) == 1 else "s", vintage))
                    if vintage else "online, vintage not reported",
                ],
                "status_raw": first.get("status", ""),
                "sector": sector,
                "segment": segment,
                "segment_label": segment_label,
                "prime_movers": sorted(movers),
                # Backup and standby generation: an engine or turbine owned by a
                # facility, not by a power producer.
                "is_backup": bool(movers & _BACKUP_PRIME_MOVERS) and is_consumer(segment),
                "retire_year": retire_year,
                "months_to_retire": (((retire_year - as_of.year) * 12.0)
                                     if retire_year else None),
                # A plant with a filed closure date inside three years is the wrong
                # place to sell a multi-year service contract, however well its age
                # scores. For an equipment seller the same date is the opportunity,
                # so this is a flag each profile reads for itself rather than a
                # blanket exclusion.
                "kind": None,
                "ba": first.get("ba_code") or "",
                "retiring_soon": bool(retire_year
                                      and retire_year - as_of.year <= RETIRING_SOON_YEARS),
                "is_illustrative": bool(first.get("is_illustrative")),
            })

    return {
        "assets": assets,
        "dropped_companies": dropped_companies,
        "dropped_mw": round(dropped_mw, 1),
        "kept_mw": round(kept_mw, 1),
        "states": sorted({a["state"] for a in assets if a["state"]}),
    }


# ERCOT's queue is integrated at far higher fidelity than EIA's planned sheet: it
# carries study stage, interconnection agreements and month-over-month movement. So
# planned rows inside ERCOT's balancing authority are dropped rather than ingested
# twice under two different identities.
QUEUE_COVERED_BA = {"ERCO"}


def build_planned_assets(planned: list, as_of: dt.date,
                         skip_ba: set = None) -> dict:
    """
    Fold EIA's Planned sheet into one scoreable row per planned plant.

    This is a different kind of evidence from an interconnection queue and is kept
    as its own asset class. A queue position is a *request*, most of which are
    withdrawn; a row here has already cleared enough of the process for EIA to call
    it planned, and its status says how far. That is why its viability comes from a
    stage ladder rather than being assumed, and why it is never merged into the
    queue it is not.

    It is also the only national forward-looking evidence the product has. PJM,
    MISO, CAISO and SPP do not name the interconnecting entity in their queues; EIA
    names the entity here, which is what makes these rows sellable at all.

    Returns {assets, states, skipped_in_queue_ba}.
    """
    skip_ba = QUEUE_COVERED_BA if skip_ba is None else skip_ba

    by_plant = {}
    skipped = 0
    for row in planned:
        if row.get("ba_code") in skip_ba:
            skipped += 1
            continue
        company = canonical_company(row["entity_raw"])
        plant_key = row.get("plant_id") or row.get("plant_name") or "unknown"
        key = (company["key"], plant_key)
        by_plant.setdefault(key, {"company": company, "units": []})["units"].append(row)

    assets = []
    for (company_key, plant_key), entry in by_plant.items():
        units = entry["units"]
        company = entry["company"]
        capacity = sum(u["capacity_mw"] for u in units)
        if capacity <= 0:
            continue

        tech_mw = {}
        for unit in units:
            bucket = unit.get("tech_bucket") or "Other"
            tech_mw[bucket] = tech_mw.get(bucket, 0.0) + unit["capacity_mw"]
        tech = max(tech_mw, key=tech_mw.get)

        # The plant is as far along as its least advanced unit: a site is not
        # finished while part of it is still awaiting approval.
        lead = min(units, key=lambda u: u.get("stage_rank", 0))
        years = [u["planned_year"] for u in units if u.get("planned_year")]
        year = max(years) if years else None
        months = (((year - as_of.year) * 12.0) + (6 - as_of.month)) if year else None

        sector_mw = {}
        for unit in units:
            sec = unit.get("sector") or ""
            sector_mw[sec] = sector_mw.get(sec, 0.0) + unit["capacity_mw"]
        sector = max(sector_mw, key=sector_mw.get) if sector_mw else ""
        segment, segment_label = classify_segment(sector)
        movers = {u.get("prime_mover") for u in units if u.get("prime_mover")}

        first = units[0]
        assets.append({
            "inr": "EIAP:%s" % plant_key,
            "project_name": first.get("plant_name") or ("Plant %s" % plant_key),
            "entity_raw": first["entity_raw"],
            "company": company["name"],
            "company_key": company_key,
            "rollup_rule": company["rollup_rule"],
            "asset_state": "planned",
            "state": first.get("state") or "",
            "county": first.get("county") or "Unknown",
            "zone": "",
            "plant_id": str(plant_key),
            "capacity_mw": round(capacity, 1),
            "tech": tech,
            "tech_mw": {k: round(v, 1) for k, v in tech_mw.items()},
            "units": len(units),
            "operating_year": None,
            "age_years": None,
            "cod": ("%d-07-01" % year) if year else None,
            "months_to_cod": months,
            "planned_year": year,
            "stage": lead.get("stage", "Planned"),
            "stage_rank": lead.get("stage_rank", 0),
            "has_ia": lead.get("stage_rank", 0) >= 2,
            "ia_signed": None,
            "fuel_code": "",
            "tech_code": "",
            "queue_phase": "",
            "size_category": "",
            # One EIA snapshot, so no month-over-month movement here either. Declared
            # as zero rather than imputed from the ERCOT queue, which is a different
            # population behaving differently.
            "events": [],
            "recent_events": [],
            "momentum_positive": 0.0,
            "momentum_negative": 0.0,
            "delay_count": 0,
            "delay_days": 0,
            "commissioned": False,
            "is_new": False,
            "viability": lead.get("viability", 0.25),
            "viability_reasons": [
                "EIA-860M planned: %s" % lead.get("stage", "stage not stated"),
                ("%d unit%s, %s MW planned for %s"
                 % (len(units), "" if len(units) == 1 else "s", _mw(capacity), year))
                if year else "planned, no operation year filed",
            ],
            "status_raw": lead.get("stage", ""),
            "sector": sector,
            "segment": segment,
            "segment_label": segment_label,
            "prime_movers": sorted(movers),
            "is_backup": bool(movers & _BACKUP_PRIME_MOVERS) and is_consumer(segment),
            "retire_year": None,
            "months_to_retire": None,
            "retiring_soon": False,
            "kind": "new_build",
            "ba": first.get("ba_code") or "",
            "is_illustrative": bool(first.get("is_illustrative")),
        })

    return {
        "assets": assets,
        "states": sorted({a["state"] for a in assets if a["state"]}),
        "skipped_in_queue_ba": skipped,
    }


def build_capital_projects(generators: list, as_of: dt.date,
                           company_keys: set = None) -> list:
    """
    Turn filed uprate and repower dates on operating plants into planned projects.

    An operator who has told EIA it will repower a unit in 2028 has made a capital
    decision with a date on it. Commercially that is a project, not an attribute of
    an old plant: it is bought ahead of the date, by the same people who buy for a
    new build. So it is modelled as a planned asset at an existing site rather than
    as a flag nobody scores.

    `company_keys` restricts output to companies already in the dataset, so a
    capital project cannot smuggle past the materiality floor an owner that the
    operating fleet excluded.
    """
    by_plant = {}
    for gen in generators:
        year = gen.get("uprate_year") or gen.get("repower_year")
        if not year:
            continue
        kind = "uprate" if gen.get("uprate_year") else "repower"
        company = canonical_company(gen["entity_raw"])
        if company_keys is not None and company["key"] not in company_keys:
            continue
        plant_key = gen.get("plant_id") or gen.get("plant_name") or "unknown"
        key = (company["key"], plant_key, kind, year)
        by_plant.setdefault(key, {"company": company, "units": []})["units"].append(gen)

    assets = []
    for (company_key, plant_key, kind, year), entry in by_plant.items():
        units = entry["units"]
        company = entry["company"]
        # An uprate's scope is the added capacity it filed; a repower's scope is the
        # plant being rebuilt, which is its existing nameplate.
        if kind == "uprate":
            capacity = sum(u.get("uprate_mw") or 0.0 for u in units)
        else:
            capacity = sum(u["capacity_mw"] for u in units)
        if capacity <= 0:
            continue

        tech_mw = {}
        for unit in units:
            bucket = unit.get("tech_bucket") or "Other"
            tech_mw[bucket] = tech_mw.get(bucket, 0.0) + unit["capacity_mw"]
        tech = max(tech_mw, key=tech_mw.get)

        months = ((year - as_of.year) * 12.0) + (6 - as_of.month)
        first = units[0]
        sector = first.get("sector") or ""
        segment, segment_label = classify_segment(sector)
        movers = {u.get("prime_mover") for u in units if u.get("prime_mover")}
        label = "Uprate" if kind == "uprate" else "Repower"

        assets.append({
            "inr": "EIAC:%s:%s:%d" % (plant_key, kind, year),
            "project_name": "%s - %s %d" % (
                first.get("plant_name") or ("Plant %s" % plant_key), label, year),
            "entity_raw": first["entity_raw"],
            "company": company["name"],
            "company_key": company_key,
            "rollup_rule": company["rollup_rule"],
            "asset_state": "planned",
            "state": first.get("state") or "",
            "county": first.get("county") or "Unknown",
            "zone": "",
            "plant_id": str(plant_key),
            "capacity_mw": round(capacity, 1),
            "tech": tech,
            "tech_mw": {k: round(v, 1) for k, v in tech_mw.items()},
            "units": len(units),
            "operating_year": None,
            "age_years": None,
            "cod": "%d-07-01" % year,
            "months_to_cod": months,
            "planned_year": year,
            "stage": "%s filed for %d" % (label, year),
            # A filed modification at a plant that already exists and already has an
            # interconnection sits above "approvals received" and below a site under
            # construction: the site is real, the work is not started.
            "stage_rank": 3,
            "has_ia": True,
            "ia_signed": None,
            "fuel_code": "",
            "tech_code": "",
            "queue_phase": "",
            "size_category": "",
            "events": [],
            "recent_events": [],
            "momentum_positive": 0.0,
            "momentum_negative": 0.0,
            "delay_count": 0,
            "delay_days": 0,
            "commissioned": False,
            "is_new": False,
            # The plant exists and the modification is on a federal filing, so the
            # only open question is whether the work happens on time.
            "viability": 0.85,
            "viability_reasons": [
                "%s filed with EIA for %d at an operating plant" % (label, year),
                "site, interconnection and operator already in place",
            ],
            "status_raw": label,
            "sector": sector,
            "segment": segment,
            "segment_label": segment_label,
            "prime_movers": sorted(movers),
            "is_backup": bool(movers & _BACKUP_PRIME_MOVERS) and is_consumer(segment),
            "retire_year": None,
            "months_to_retire": None,
            "retiring_soon": False,
            "kind": kind,
            "ba": first.get("ba_code") or "",
            "is_illustrative": bool(first.get("is_illustrative")),
        })
    return assets


def build_fleet_index(generators: list) -> dict:
    """Fold EIA generator rows into a per-company fleet summary, keyed on canonical name."""
    index = {}
    for gen in generators:
        company = canonical_company(gen["entity_raw"])
        entry = index.setdefault(company["key"], {
            "company": company["name"], "mw": 0.0, "plants": set(),
            "tech_mw": {}, "counties": set(), "states": set(),
            "is_illustrative": False,
        })
        entry["mw"] += gen["capacity_mw"]
        if gen.get("plant_name"):
            entry["plants"].add(gen["plant_name"])
        if gen.get("county"):
            entry["counties"].add(gen["county"])
        if gen.get("state"):
            entry["states"].add(gen["state"])
        bucket = gen.get("tech_bucket") or "Other"
        entry["tech_mw"][bucket] = entry["tech_mw"].get(bucket, 0.0) + gen["capacity_mw"]
        if gen.get("is_illustrative"):
            entry["is_illustrative"] = True

    for entry in index.values():
        entry["plant_count"] = len(entry["plants"])
        entry["plants"] = sorted(entry["plants"])[:12]
        entry["counties"] = sorted(entry["counties"])
        entry["states"] = sorted(entry["states"])
        entry["mw"] = round(entry["mw"], 1)
        entry["tech_mw"] = {k: round(v, 1) for k, v in entry["tech_mw"].items()}
    return index


def build_company_profiles(projects: list, fleet_index: dict, history: dict) -> list:
    """
    Group both asset classes by canonical company, join the EIA fleet, attach lost deals.

    `projects` is the combined list of queued projects and operating plants. Every
    aggregate that described the queue before this change still describes only the
    queue -- total_queue_mw, active_projects, earliest_cod, best_stage, mean_viability
    -- so nothing downstream that relied on those means something different now.
    Operating assets get their own fields beside them.
    """
    grouped = {}
    for project in projects:
        grouped.setdefault(project["company_key"], []).append(project)

    # Cancellations recovered from the previous month's queue, keyed by company. These
    # are the only directly attributable negative outcomes in the dataset.
    cancelled_by_company = {}
    for row in ((history or {}).get("attributed", {}).get("cancelled") or []):
        if not row.get("entity_raw"):
            continue
        key = canonical_company(row["entity_raw"])["key"]
        cancelled_by_company.setdefault(key, []).append(row)

    profiles = []
    for key, rows in grouped.items():
        # Keep the three classes apart. Every "queue" aggregate below is computed
        # over ERCOT queue rows only, so its meaning is unchanged from the
        # single-source build. Matching on "queued" rather than "not operating" is
        # what keeps EIA's planned pipeline out of figures that say "queue".
        queued = [r for r in rows if r.get("asset_state", "queued") == "queued"]
        operating = [r for r in rows if r.get("asset_state") == "operating"]
        planned = [r for r in rows if r.get("asset_state") == "planned"]

        total_mw = sum(r["capacity_mw"] for r in queued)
        tech_mw = {}
        for r in queued:
            tech_mw[r["tech"]] = tech_mw.get(r["tech"], 0.0) + r["capacity_mw"]
        op_tech_mw = {}
        for r in operating:
            op_tech_mw[r["tech"]] = op_tech_mw.get(r["tech"], 0.0) + r["capacity_mw"]

        cods = sorted(r["cod"] for r in queued if r["cod"])
        counties = sorted({r["county"] for r in rows if r["county"]})
        states = sorted({r["state"] for r in rows if r.get("state")})

        # Best stage describes progress through an interconnection queue, so it is a
        # queue-only idea. A company with no queued project is simply operating.
        if queued:
            best = max(queued, key=lambda r: (r["stage_rank"], r["capacity_mw"]))
            best_stage, best_rank = best["stage"], best["stage_rank"]
        else:
            best_stage, best_rank = "Operating", 4

        positive = sum(r["momentum_positive"] for r in rows)
        negative = sum(r["momentum_negative"] for r in rows)
        new_projects = [r for r in queued if r["is_new"]]
        delayed = [r for r in queued if r["delay_count"] > 0]
        commissioned = [r for r in queued if r["commissioned"]]
        ia_recent = [r for r in queued
                     if any(e["type"] == "ia_signed" for e in r["recent_events"])]

        op_years = [r["operating_year"] for r in operating if r.get("operating_year")]
        op_ages = [r["age_years"] for r in operating if r.get("age_years") is not None]
        op_mw = sum(r["capacity_mw"] for r in operating)

        planned_mw = sum(r["capacity_mw"] for r in planned)
        planned_tech_mw = {}
        for r in planned:
            planned_tech_mw[r["tech"]] = planned_tech_mw.get(r["tech"], 0.0) + r["capacity_mw"]
        planned_years = [r["planned_year"] for r in planned if r.get("planned_year")]

        # What the company is to a seller: a producer of power, or a facility that
        # consumes it and happens to own plant. The segment holding most of the
        # company's megawatts is the headline; the full set is kept beside it,
        # because a few owners genuinely straddle.
        segment_mw = {}
        for r in rows:
            seg = r.get("segment") or "unknown"
            segment_mw[seg] = segment_mw.get(seg, 0.0) + r["capacity_mw"]
        segment = max(segment_mw, key=segment_mw.get) if segment_mw else "unknown"
        segments = sorted(segment_mw)

        retiring = [r for r in operating if r.get("retire_year")]
        backup = [r for r in rows if r.get("is_backup")]

        fleet = fleet_index.get(key)

        profiles.append({
            "company_key": key,
            "company": rows[0]["company"],
            "total_queue_mw": round(total_mw, 1),
            "active_projects": len(queued),
            "tech_mw": {k: round(v, 1) for k, v in tech_mw.items()},
            "tech_mix": _tech_mix_label(tech_mw),
            # Operating side, kept in its own fields so neither class is ever read as
            # the other.
            "operating_mw": round(op_mw, 1),
            "operating_plants": len(operating),
            "operating_tech_mw": {k: round(v, 1) for k, v in op_tech_mw.items()},
            "operating_tech_mix": _tech_mix_label(op_tech_mw),
            "oldest_plant_year": min(op_years) if op_years else None,
            "newest_plant_year": max(op_years) if op_years else None,
            "mean_plant_age": (round(sum(op_ages) / len(op_ages), 1)
                               if op_ages else None),
            # EIA's own forward pipeline, in its own fields. Never added to the
            # queue totals: the two are different evidence about different things.
            "planned_mw": round(planned_mw, 1),
            "planned_assets": len(planned),
            "planned_tech_mw": {k: round(v, 1) for k, v in planned_tech_mw.items()},
            "earliest_planned_year": min(planned_years) if planned_years else None,
            "capital_projects": sum(1 for r in planned
                                    if r.get("kind") in ("uprate", "repower")),
            # Demand side: what this company is, and the two facts that make it
            # sellable to the grid-services and backup markets.
            "segment": segment,
            "segments": segments,
            "segment_label": next((r.get("segment_label") for r in rows
                                   if r.get("segment") == segment), "Sector not reported"),
            "is_consumer": is_consumer(segment),
            "backup_assets": len(backup),
            "backup_mw": round(sum(r["capacity_mw"] for r in backup), 1),
            "retiring_plants": len(retiring),
            "retiring_mw": round(sum(r["capacity_mw"] for r in retiring), 1),
            "earliest_retirement": (min(r["retire_year"] for r in retiring)
                                    if retiring else None),
            "asset_classes": sorted({r.get("asset_state", "queued") for r in rows}),
            "states": states,
            "counties": counties,
            "zones": sorted({r["zone"] for r in rows if r["zone"]}),
            "earliest_cod": cods[0] if cods else None,
            "latest_cod": cods[-1] if cods else None,
            "momentum_positive": round(positive, 2),
            "momentum_negative": round(negative, 2),
            "new_projects": len(new_projects),
            "delayed_projects": len(delayed),
            "commissioned_projects": len(commissioned),
            "ia_signed_recently": len(ia_recent),
            "best_stage": best_stage,
            "best_stage_rank": best_rank,
            "projects_with_ia": sum(1 for r in queued if r["has_ia"]),
            "mean_viability": round(
                sum(r["capacity_mw"] * r["viability"] for r in queued) / (total_mw or 1), 3)
            if queued else None,
            "existing_capacity_mw": (fleet or {}).get("mw", 0.0),
            "existing_plants": (fleet or {}).get("plant_count", 0),
            "existing_tech_mw": (fleet or {}).get("tech_mw", {}),
            "existing_plant_names": (fleet or {}).get("plants", []),
            "existing_states": (fleet or {}).get("states", []),
            "fleet_is_sample": bool((fleet or {}).get("is_illustrative")),
            "fleet_matched": fleet is not None,
            "cancelled_projects": cancelled_by_company.get(key, []),
            "entity_variants": sorted({r["entity_raw"] for r in rows if r["entity_raw"]}),
            "rollup_rules": sorted({r["rollup_rule"] for r in rows}),
            "projects": sorted(rows, key=lambda r: (r["cod"] or "9999-99-99",
                                                    -r["capacity_mw"])),
        })

    # Sorted by everything the company has in play, since an operating-only owner has
    # no queued megawatts at all and would otherwise sort last regardless of size.
    profiles.sort(key=lambda p: -(p["total_queue_mw"] + p["operating_mw"]
                                  + p["planned_mw"]))
    return profiles


def _tech_mix_label(tech_mw: dict) -> str:
    total = sum(tech_mw.values())
    if total <= 0:
        return "Unknown"
    parts = sorted(tech_mw.items(), key=lambda kv: -kv[1])
    return " / ".join("%s %d%%" % (t, round(mw / total * 100)) for t, mw in parts[:3])


# ------------------------------------------------------------------- why now

def build_why_now(profile: dict, scored: dict, as_of: dt.date) -> str:
    """
    One sentence a seller can paste into an email, led by the project that creates the
    opportunity rather than by the size of the portfolio.

    Built only from this company's own data, and only from movements the report history
    actually confirms. If no addressable project exists for this seller, the sentence
    says so rather than inventing a reason to call.
    """
    driver = scored.get("driver")
    addressable = scored.get("addressable_projects", 0)
    addressable_mw = scored.get("addressable_mw", 0.0)

    if not driver:
        held = []
        if profile.get("total_queue_mw"):
            held.append("%s MW in development" % "{:,.0f}".format(profile["total_queue_mw"]))
        if profile.get("operating_mw"):
            held.append("%s MW operating" % "{:,.0f}".format(profile["operating_mw"]))
        return ("No project or plant in this company's %s matches what you sell. "
                "Shown for coverage, not as a live opportunity."
                % (" and ".join(held) or "portfolio"))

    # Lead with the specific asset, in the right tense for its class.
    #
    # This branch is the whole point. Run against an operating plant, the queue
    # wording below reported a plant that has been generating since 2008 as "past its
    # requested Q1 2008 online date" -- which reads as a four-year-late project rather
    # than an eighteen-year-old asset, and is the opposite of the opportunity.
    asset_state = driver.get("asset_state", "queued")
    operating = asset_state == "operating"
    planned = asset_state == "planned"
    where = driver["county"] + " County"
    if driver.get("state"):
        where += ", " + driver["state"]

    if operating:
        lead = "%s, a %s %s plant in %s" % (
            driver["project_name"], _mw(driver["capacity_mw"]),
            driver["tech"].lower(), where,
        )
        if driver.get("operating_year"):
            age = driver.get("age_years")
            lead += ", has been running since %d" % driver["operating_year"]
            if age:
                lead += " (%d year%s)" % (age, "" if age == 1 else "s")
    elif planned:
        # EIA's planned pipeline, which is not a queue position. The stage is what
        # EIA itself filed, so it is quoted rather than translated into queue
        # language that would overstate how far along the project is.
        kind = driver.get("kind") or "new_build"
        if kind in ("uprate", "repower"):
            lead = "%s has filed to %s %s at %s in %s" % (
                profile["company"], kind,
                _mw(driver["capacity_mw"]) + " of " + driver["tech"].lower(),
                driver["project_name"].rsplit(" - ", 1)[0], where)
        else:
            lead = "%s, a %s %s project in %s" % (
                driver["project_name"], _mw(driver["capacity_mw"]),
                driver["tech"].lower(), where)
        if driver.get("planned_year"):
            lead += ", is planned for %d" % driver["planned_year"]
    else:
        lead = "%s, a %s %s project in %s" % (
            driver["project_name"], _mw(driver["capacity_mw"]),
            driver["tech"].lower(), where,
        )
        if driver["cod"]:
            cod = dt.date.fromisoformat(driver["cod"])
            if cod <= as_of:
                lead += ", is past its requested %s online date" % _quarter(driver["cod"])
            else:
                lead += ", is targeting commercial operation in %s" % _quarter(driver["cod"])

    # The evidence that makes it worth a call. Study stage and commissioning are queue
    # concepts and say nothing about a plant that already runs, so an operating asset
    # is evidenced by its fleet instead.
    evidence = []
    if operating:
        if profile.get("operating_plants", 0) > 1:
            evidence.append("it is one of %s they run"
                            % (_spell(profile["operating_plants"]).lower() + " plants"))
        if profile.get("oldest_plant_year"):
            evidence.append("their fleet goes back to %d" % profile["oldest_plant_year"])
        # A filed closure date is the hardest dated signal an operating plant has,
        # and it points in opposite directions depending on what is being sold. It
        # is stated plainly either way rather than spun.
        if driver.get("retire_year"):
            evidence.append("it is filed to retire in %d" % driver["retire_year"])
    elif planned:
        evidence.append("EIA records it as %s" % driver["stage"].lower())
        if profile.get("planned_assets", 0) > 1:
            evidence.append("it is one of %s they have planned"
                            % (_spell(profile["planned_assets"]).lower() + " assets"))
    else:
        if driver["stage"] == "IA signed":
            evidence.append("its interconnection agreement is signed")
        elif driver["stage"] in ("FIS complete", "FIS underway"):
            evidence.append("its interconnection study is %s"
                            % ("complete" if driver["stage"] == "FIS complete"
                               else "underway"))
        if profile["commissioned_projects"]:
            evidence.append("%s already cleared ERCOT commissioning this month"
                            % (_spell(profile["commissioned_projects"]).lower()
                               + (" project" if profile["commissioned_projects"] == 1
                                  else " projects")))
    # One evidence clause hangs off the lead with "and". Two or more cannot: the
    # joiner's own "and" then collides with it and the sentence reads ", and it is
    # one of 160 plants they run, and their fleet goes back to 1999". Past one
    # clause, start a new sentence.
    if len(evidence) == 1:
        sentence = lead + ", and " + evidence[0] + "."
    elif evidence:
        joined = ", ".join(evidence[:-1]) + " and " + evidence[-1]
        sentence = lead + ". " + joined[0].upper() + joined[1:] + "."
    else:
        sentence = lead + "."

    # Portfolio context, in addressable terms rather than headline MW.
    if addressable > 1:
        noun = ("operating plants" if operating
                else "planned assets" if planned else "projects in the queue")
        sentence += " They have %s addressable %s totaling %s." % (
            _spell(addressable).lower(), noun, _mw(addressable_mw))

    # Directional momentum, only where the report history confirms it, and only for
    # the queue: a single EIA snapshot shows no movement for an operating plant.
    movements = []
    if profile["new_projects"]:
        movements.append("%s entered the queue" % (
            _spell(profile["new_projects"]).lower()
            + (" project" if profile["new_projects"] == 1 else " projects")))
    if profile["ia_signed_recently"]:
        movements.append("%s signed an interconnection agreement" % (
            _spell(profile["ia_signed_recently"]).lower()
            + (" project" if profile["ia_signed_recently"] == 1 else " projects")))
    if movements:
        sentence += " In the last report, " + " and ".join(movements) + "."

    # Say the uncomfortable part too: a seller who walks into a slipping account
    # without knowing is worse off than one who does.
    if profile["delayed_projects"]:
        sentence += " Note %s in this account %s slipped its online date in the last %s." % (
            ("%d projects" % profile["delayed_projects"]
             if profile["delayed_projects"] > 1 else "one project"),
            "have" if profile["delayed_projects"] > 1 else "has",
            "few reports",
        )

    # Existing fleet, only when the join actually matched. The geography is read from
    # the data rather than written down: this used to say "in Texas", which stopped
    # being true the moment the operating fleet went national.
    if profile["fleet_matched"] and profile["existing_capacity_mw"] > 0:
        states = profile.get("existing_states") or []
        if len(states) == 1:
            where = " in " + states[0]
        elif 1 < len(states) <= 3:
            where = " in " + ", ".join(states[:-1]) + " and " + states[-1]
        elif states:
            where = " across %d states" % len(states)
        else:
            where = ""
        sentence += " Already operates %s across %d plant%s%s%s." % (
            _mw(profile["existing_capacity_mw"]), profile["existing_plants"],
            "" if profile["existing_plants"] == 1 else "s",
            where,
            " (sample fleet data)" if profile["fleet_is_sample"] else "",
        )

    return sentence


def build_signal(profile: dict, scored: dict, as_of: dt.date) -> str | None:
    """
    The account list's "Signal" column: the same driver asset as build_why_now,
    compressed to three facts -- strongest evidence, timing, technology -- instead
    of a sentence. Nothing here is a new judgement; it reads the same driver record
    build_why_now reads, it just stops writing prose about it.
    """
    driver = scored.get("driver")
    if not driver:
        return None

    tech = (driver.get("tech") or "").strip()
    asset_state = driver.get("asset_state", "queued")
    parts = []

    if asset_state == "operating":
        if driver.get("retire_year"):
            parts.append("Retirement filed")
        elif profile.get("operating_plants", 0) > 1:
            parts.append("%s plants running" % _spell(profile["operating_plants"]).lower())
        else:
            parts.append("Operating asset")
        if driver.get("operating_year"):
            parts.append("Online %d" % driver["operating_year"])
    elif asset_state == "planned":
        stage = driver.get("stage") or "Planned"
        parts.append(stage if len(stage) <= 22 else "Planned")
        if driver.get("planned_year"):
            parts.append(str(driver["planned_year"]))
    else:
        stage = driver.get("stage")
        if stage == "IA signed":
            parts.append("Agreement signed")
        elif stage == "FIS complete":
            parts.append("Study complete")
        elif stage == "FIS underway":
            parts.append("Study underway")
        elif profile.get("new_projects"):
            parts.append("%s added to queue" % _spell(profile["new_projects"]).lower())
        elif (scored.get("addressable_projects") or 0) > 1:
            parts.append("%d projects active" % scored["addressable_projects"])
        else:
            parts.append(stage or "In queue")
        if driver.get("cod"):
            cod = dt.date.fromisoformat(driver["cod"])
            parts.append("Past target" if cod <= as_of else _quarter(driver["cod"]))

    if tech:
        parts.append(tech)
    return " · ".join(parts) if parts else None
