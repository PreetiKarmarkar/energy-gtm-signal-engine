"""
Month-over-month diffing of consecutive ERCOT GIS Reports.

The v1 scorer treated any entry in ERCOT's "changes from last report" column as
momentum. That column tells you *that* something changed, not *what*, so a project
whose commercial operation date slipped two years scored the same as one that just
signed an interconnection agreement. Those are opposite signals.

This module downloads the last few monthly reports and diffs them by INR, which gives
the direction of every change:

    new project                  +   a fresh opportunity entered the queue
    interconnection agreement    +   the strongest buying signal in the dataset
    commissioning approval       +   ERCOT approved energization / synchronization / COD
    study stage advanced         +   the project is moving through the process
    COD pulled earlier           +   schedule accelerating
    capacity increased           +   bigger opportunity
    project name changed         0   administrative, carries no commercial meaning
    capacity decreased           -   shrinking opportunity
    COD pushed later             -   slipping; repeated slips compound
    cancelled / inactive / gone  x   project removed from scoring entirely

Diffing also lets us attribute cancellations and commissioning approvals to a company.
The GIS Report's outcome sheets carry no interconnecting entity, so the only way to
know whose project was cancelled is to look it up in the previous month's queue.
"""

from __future__ import annotations

import datetime as dt

from .normalize import queue_stage

# How many monthly reports to pull. Four reports give three month-over-month
# transitions, which is the minimum needed to tell a one-off slip from repeated delays.
DEFAULT_HISTORY_REPORTS = 4

# A COD has to move by more than this to count as a real schedule change rather than
# a clerical adjustment.
COD_MOVE_THRESHOLD_DAYS = 25

# A capacity change smaller than this fraction is noise (rounding, re-rating).
MW_MOVE_THRESHOLD = 0.01

# Signed weight per event type. Positive events earn momentum, negative events remove
# it, administrative events are deliberately worth zero.
EVENT_WEIGHTS = {
    "ia_signed": 1.5,
    "commissioned": 1.5,
    "new": 1.0,
    "stage_up": 1.0,
    "cod_pulled_in": 0.5,
    "mw_up": 0.3,
    "name_change": 0.0,
    "mw_down": -0.3,
    "cod_delayed": -0.75,
}

EVENT_LABELS = {
    "ia_signed": "interconnection agreement signed",
    "commissioned": "commissioning approval from ERCOT",
    "new": "entered the queue",
    "stage_up": "advanced a study stage",
    "cod_pulled_in": "moved its online date earlier",
    "mw_up": "increased capacity",
    "name_change": "renamed (administrative)",
    "mw_down": "reduced capacity",
    "cod_delayed": "pushed its online date later",
}

# A month-over-month change is most informative when it is recent. Transitions older
# than the latest one still count, at a decaying weight, so a company that has been
# moving steadily for three months outscores one that moved once and stopped.
TRANSITION_DECAY = [1.0, 0.5, 0.25, 0.125]


def _days_between(a: str, b: str):
    """Signed day difference between two ISO dates, or None if either is missing."""
    if not a or not b:
        return None
    try:
        return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
    except ValueError:
        return None


def _index(projects: list) -> dict:
    """Index a parsed queue by INR."""
    return {p["inr"]: p for p in projects if p.get("inr")}


def diff_reports(older: list, newer: list) -> dict:
    """
    Compare two parsed queues. Returns {inr: [event, ...]} for projects in `newer`,
    plus a special key "__gone__" listing INRs that left the queue.
    """
    old_index = _index(older)
    new_index = _index(newer)
    events = {}

    for inr, new_row in new_index.items():
        old_row = old_index.get(inr)
        found = []

        if old_row is None:
            found.append({"type": "new", "detail": "entered the queue this report"})
        else:
            # Interconnection agreement newly signed.
            if new_row.get("ia_signed") and not old_row.get("ia_signed"):
                found.append({"type": "ia_signed",
                              "detail": "IA signed " + str(new_row["ia_signed"])})

            # Study stage advanced.
            old_stage = queue_stage(old_row.get("queue_phase"), old_row.get("ia_signed"))
            new_stage = queue_stage(new_row.get("queue_phase"), new_row.get("ia_signed"))
            if new_stage["stage_rank"] > old_stage["stage_rank"]:
                found.append({
                    "type": "stage_up",
                    "detail": "%s to %s" % (old_stage["stage"], new_stage["stage"]),
                })

            # Commercial operation date moved.
            moved = _days_between(old_row.get("cod"), new_row.get("cod"))
            if moved is not None and abs(moved) > COD_MOVE_THRESHOLD_DAYS:
                if moved > 0:
                    found.append({
                        "type": "cod_delayed",
                        "detail": "COD slipped %d days to %s" % (moved, new_row["cod"]),
                        "days": moved,
                    })
                else:
                    found.append({
                        "type": "cod_pulled_in",
                        "detail": "COD pulled in %d days to %s" % (-moved, new_row["cod"]),
                        "days": moved,
                    })

            # Capacity re-rated.
            old_mw = old_row.get("capacity_mw") or 0.0
            new_mw = new_row.get("capacity_mw") or 0.0
            if old_mw > 0 and abs(new_mw - old_mw) / old_mw > MW_MOVE_THRESHOLD:
                kind = "mw_up" if new_mw > old_mw else "mw_down"
                found.append({
                    "type": kind,
                    "detail": "%s MW to %s MW" % (round(old_mw, 1), round(new_mw, 1)),
                })

            # Administrative rename. Recorded so the UI can show it, scored at zero.
            if (old_row.get("project_name") or "").strip() != \
               (new_row.get("project_name") or "").strip():
                found.append({
                    "type": "name_change",
                    "detail": "renamed from %s" % old_row.get("project_name"),
                })

        if found:
            events[inr] = found

    events["__gone__"] = sorted(set(old_index) - set(new_index))
    return events


def build_history(reports: list) -> dict:
    """
    Turn a newest-first list of parsed reports into per-project history.

    Each report is {name, published, projects, outcomes}. Returns:

        per_project   {inr: {events, momentum_raw, delay_count, delay_days,
                             commissioned, recent_events}}
        attributed    {"cancelled": [...], "commissioned": [...]} with entity names
                      recovered from the previous month's queue
        withdrawn     INRs that left the queue over the window
        transitions   how many month-over-month comparisons were available
        reports       the report labels used
    """
    if not reports:
        return {"per_project": {}, "attributed": {"cancelled": [], "commissioned": []},
                "withdrawn": [], "transitions": 0, "reports": []}

    current = reports[0]
    per_project = {}
    for project in current["projects"]:
        per_project[project["inr"]] = {
            "events": [], "recent_events": [], "momentum_raw": 0.0,
            "delay_count": 0, "delay_days": 0, "commissioned": False,
        }

    withdrawn = []

    # Walk consecutive pairs: (newest, previous), (previous, one before), ...
    for step in range(len(reports) - 1):
        newer, older = reports[step], reports[step + 1]
        decay = TRANSITION_DECAY[min(step, len(TRANSITION_DECAY) - 1)]
        diff = diff_reports(older["projects"], newer["projects"])

        if step == 0:
            withdrawn = diff.get("__gone__", [])

        for inr, found in diff.items():
            if inr == "__gone__":
                continue
            record = per_project.get(inr)
            if record is None:
                continue        # the project left the queue in a later report
            for event in found:
                weight = EVENT_WEIGHTS.get(event["type"], 0.0)
                record["momentum_raw"] += weight * decay
                entry = {"type": event["type"], "detail": event.get("detail", ""),
                         "report": newer["name"], "weight": round(weight * decay, 3)}
                record["events"].append(entry)
                if step == 0:
                    record["recent_events"].append(entry)
                if event["type"] == "cod_delayed":
                    record["delay_count"] += 1
                    record["delay_days"] += event.get("days", 0)

    # Commissioning approvals in the current report are a strong positive, and they are
    # not visible from a queue diff because the project's queue row barely changes.
    commissioned_index = {c["inr"]: c for c in current["outcomes"].get("commissioned", [])}
    for inr, info in commissioned_index.items():
        record = per_project.get(inr)
        if record is None:
            continue
        record["commissioned"] = True
        entry = {
            "type": "commissioned",
            "detail": info.get("category") or "commissioning approval",
            "report": current["name"],
            "weight": EVENT_WEIGHTS["commissioned"],
        }
        record["momentum_raw"] += EVENT_WEIGHTS["commissioned"]
        record["events"].append(entry)
        record["recent_events"].append(entry)

    # Attribute this month's cancellations and commissioning approvals to a company, by
    # looking the INR up in the previous month's queue (the outcome sheets have no
    # entity column of their own).
    previous_index = _index(reports[1]["projects"]) if len(reports) > 1 else {}
    attributed = {"cancelled": [], "commissioned": []}

    current_index = _index(current["projects"])
    for kind, rows in (("cancelled", current["outcomes"].get("cancelled", [])),
                       ("commissioned", current["outcomes"].get("commissioned", []))):
        for row in rows:
            # Not every outcome row can be traced: a project cancelled from a queue
            # older than the reports we hold has no entry to look up. Those keep an
            # empty entity_raw and are counted separately, never silently as matches.
            source = previous_index.get(row["inr"]) or current_index.get(row["inr"])
            attributed[kind].append({
                "inr": row["inr"],
                "project_name": row["project_name"],
                "mw": row["mw"],
                "date": row["date"],
                "category": row.get("category", ""),
                "entity_raw": (source or {}).get("entity_raw", ""),
            })

    return {
        "per_project": per_project,
        "attributed": attributed,
        "withdrawn": withdrawn,
        "transitions": max(0, len(reports) - 1),
        "reports": [{"name": r["name"], "published": r["published"]} for r in reports],
    }


def summarize_events(history: dict) -> dict:
    """
    Count every classified change across the history window.

    The dashboard's methodology section quotes these numbers, so they are computed from
    whatever reports this build actually diffed rather than written down anywhere. If a
    future month reverses the pattern, the page says so on its own.
    """
    counts = {}
    projects_with_events = 0
    for record in history.get("per_project", {}).values():
        if record.get("events"):
            projects_with_events += 1
        for event in record["events"]:
            counts[event["type"]] = counts.get(event["type"], 0) + 1

    positive = sum(n for t, n in counts.items() if EVENT_WEIGHTS.get(t, 0) > 0)
    negative = sum(n for t, n in counts.items() if EVENT_WEIGHTS.get(t, 0) < 0)
    neutral = sum(n for t, n in counts.items() if EVENT_WEIGHTS.get(t, 0) == 0)
    return {
        "counts": counts,
        "positive": positive,
        "negative": negative,
        "neutral": neutral,
        "projects_with_events": projects_with_events,
    }


def observed_withdrawal_rate(reports: list) -> dict:
    """
    Observed rate at which queued projects left the queue over the history window.

    Reported as dataset context, not used as a per-technology prior: a three-month
    window is far too short to estimate a lifetime withdrawal rate, and presenting one
    as if it were would be worse than saying nothing. Berkeley Lab's work on 2000-2020
    interconnection requests is the right reference for the lifetime figure; this is
    just what we can see in the data we actually hold.
    """
    if len(reports) < 2:
        return {"window_months": 0, "left_queue": 0, "starting_projects": 0, "rate": None}

    oldest = _index(reports[-1]["projects"])
    newest = set(_index(reports[0]["projects"]))
    gone = [inr for inr in oldest if inr not in newest]
    return {
        "window_months": len(reports) - 1,
        "left_queue": len(gone),
        "starting_projects": len(oldest),
        "rate": round(len(gone) / len(oldest), 4) if oldest else None,
    }
