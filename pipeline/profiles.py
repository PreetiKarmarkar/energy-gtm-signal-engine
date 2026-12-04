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
        company_mw = sum(u["capacity_mw"] for units in plant_groups.values() for u in units)

        # The materiality floor, applied per company rather than per plant so that a
        # qualifying operator keeps its small sites too.
        if company_mw < min_mw and len(plant_groups) < min_plants:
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
                "is_illustrative": bool(first.get("is_illustrative")),
            })

    return {
        "assets": assets,
        "dropped_companies": dropped_companies,
        "dropped_mw": round(dropped_mw, 1),
        "kept_mw": round(kept_mw, 1),
        "states": sorted({a["state"] for a in assets if a["state"]}),
    }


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
        # Keep the two classes apart. Every "queue" aggregate below is computed over
        # queued rows only, so its meaning is unchanged from the single-source build.
        queued = [r for r in rows if r.get("asset_state") != "operating"]
        operating = [r for r in rows if r.get("asset_state") == "operating"]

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
    profiles.sort(key=lambda p: -(p["total_queue_mw"] + p["operating_mw"]))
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
    operating = driver.get("asset_state") == "operating"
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
        sentence += " They have %s addressable %s totaling %s." % (
            _spell(addressable).lower(),
            "operating plants" if operating else "projects in the queue",
            _mw(addressable_mw))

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
