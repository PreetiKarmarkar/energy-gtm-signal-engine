"""
Project enrichment and company profiles.

Order of work:

  1. build_projects()        attach canonical company, technology, stage, history-derived
                             momentum and viability to every project in the queue
  2. build_fleet_index()     fold EIA generators into a per-company fleet summary
  3. build_company_profiles() group projects by company and join the fleet
  4. build_why_now()         one pasteable sentence, led by the project that drives it

Scoring itself lives in scoring.py. This module's job is to produce the inputs it
needs, and to make every input traceable back to a row in an ERCOT report.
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


def build_fleet_index(generators: list) -> dict:
    """Fold EIA generator rows into a per-company fleet summary, keyed on canonical name."""
    index = {}
    for gen in generators:
        company = canonical_company(gen["entity_raw"])
        entry = index.setdefault(company["key"], {
            "company": company["name"], "mw": 0.0, "plants": set(),
            "tech_mw": {}, "counties": set(), "is_illustrative": False,
        })
        entry["mw"] += gen["capacity_mw"]
        if gen.get("plant_name"):
            entry["plants"].add(gen["plant_name"])
        if gen.get("county"):
            entry["counties"].add(gen["county"])
        bucket = gen.get("tech_bucket") or "Other"
        entry["tech_mw"][bucket] = entry["tech_mw"].get(bucket, 0.0) + gen["capacity_mw"]
        if gen.get("is_illustrative"):
            entry["is_illustrative"] = True

    for entry in index.values():
        entry["plant_count"] = len(entry["plants"])
        entry["plants"] = sorted(entry["plants"])[:12]
        entry["counties"] = sorted(entry["counties"])
        entry["mw"] = round(entry["mw"], 1)
        entry["tech_mw"] = {k: round(v, 1) for k, v in entry["tech_mw"].items()}
    return index


def build_company_profiles(projects: list, fleet_index: dict, history: dict) -> list:
    """Group projects by canonical company, join the EIA fleet, attach lost deals."""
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
        total_mw = sum(r["capacity_mw"] for r in rows)
        tech_mw = {}
        for r in rows:
            tech_mw[r["tech"]] = tech_mw.get(r["tech"], 0.0) + r["capacity_mw"]

        cods = sorted(r["cod"] for r in rows if r["cod"])
        counties = sorted({r["county"] for r in rows if r["county"]})
        best = max(rows, key=lambda r: (r["stage_rank"], r["capacity_mw"]))

        positive = sum(r["momentum_positive"] for r in rows)
        negative = sum(r["momentum_negative"] for r in rows)
        new_projects = [r for r in rows if r["is_new"]]
        delayed = [r for r in rows if r["delay_count"] > 0]
        commissioned = [r for r in rows if r["commissioned"]]
        ia_recent = [r for r in rows
                     if any(e["type"] == "ia_signed" for e in r["recent_events"])]

        fleet = fleet_index.get(key)

        profiles.append({
            "company_key": key,
            "company": rows[0]["company"],
            "total_queue_mw": round(total_mw, 1),
            "active_projects": len(rows),
            "tech_mw": {k: round(v, 1) for k, v in tech_mw.items()},
            "tech_mix": _tech_mix_label(tech_mw),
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
            "best_stage": best["stage"],
            "best_stage_rank": best["stage_rank"],
            "projects_with_ia": sum(1 for r in rows if r["has_ia"]),
            "mean_viability": round(
                sum(r["capacity_mw"] * r["viability"] for r in rows) / (total_mw or 1), 3),
            "existing_capacity_mw": (fleet or {}).get("mw", 0.0),
            "existing_plants": (fleet or {}).get("plant_count", 0),
            "existing_tech_mw": (fleet or {}).get("tech_mw", {}),
            "existing_plant_names": (fleet or {}).get("plants", []),
            "fleet_is_sample": bool((fleet or {}).get("is_illustrative")),
            "fleet_matched": fleet is not None,
            "cancelled_projects": cancelled_by_company.get(key, []),
            "entity_variants": sorted({r["entity_raw"] for r in rows if r["entity_raw"]}),
            "rollup_rules": sorted({r["rollup_rule"] for r in rows}),
            "projects": sorted(rows, key=lambda r: (r["cod"] or "9999-99-99",
                                                    -r["capacity_mw"])),
        })

    profiles.sort(key=lambda p: -p["total_queue_mw"])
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
        return ("No project in this company's %s MW ERCOT queue matches what you sell. "
                "Shown for coverage, not as a live opportunity."
                % "{:,.0f}".format(profile["total_queue_mw"]))

    # Lead with the specific project.
    lead = "%s, a %s %s project in %s County" % (
        driver["project_name"], _mw(driver["capacity_mw"]),
        driver["tech"].lower(), driver["county"],
    )

    if driver["cod"]:
        cod = dt.date.fromisoformat(driver["cod"])
        if cod <= as_of:
            lead += ", is past its requested %s online date" % _quarter(driver["cod"])
        else:
            lead += ", is targeting commercial operation in %s" % _quarter(driver["cod"])

    # The viability evidence that makes it worth a call.
    evidence = []
    if driver["stage"] == "IA signed":
        evidence.append("its interconnection agreement is signed")
    elif driver["stage"] in ("FIS complete", "FIS underway"):
        evidence.append("its interconnection study is %s"
                        % ("complete" if driver["stage"] == "FIS complete" else "underway"))
    if profile["commissioned_projects"]:
        evidence.append("%s already cleared ERCOT commissioning this month"
                        % (_spell(profile["commissioned_projects"]).lower()
                           + (" project" if profile["commissioned_projects"] == 1
                              else " projects")))
    if evidence:
        # The clause before this already carries an "and", so a second one runs the
        # sentence together. Comma-separate everything but the last item.
        if len(evidence) > 1:
            joined = ", ".join(evidence[:-1]) + ", and " + evidence[-1]
        else:
            joined = evidence[0]
        lead += ", and " + joined

    sentence = lead + "."

    # Portfolio context, in addressable terms rather than headline MW.
    if addressable > 1:
        sentence += " They have %s addressable projects totaling %s in the queue." % (
            _spell(addressable).lower(), _mw(addressable_mw))

    # Directional momentum, only where the report history confirms it.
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

    # Existing fleet, only when the join actually matched.
    if profile["fleet_matched"] and profile["existing_capacity_mw"] > 0:
        sentence += " Already operates %s across %d plant%s in Texas%s." % (
            _mw(profile["existing_capacity_mw"]), profile["existing_plants"],
            "" if profile["existing_plants"] == 1 else "s",
            " (sample fleet data)" if profile["fleet_is_sample"] else "",
        )

    return sentence
