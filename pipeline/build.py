"""
Pipeline entry point: ingest -> normalize -> profile -> score -> dataset.json -> index.html

Run it with:
    python3 -m pipeline.build              # live pull, falls back to samples
    python3 -m pipeline.build --offline    # bundled samples only
    python3 -m pipeline.build --freeze     # also refresh the bundled ERCOT sample

What it writes:
    data/dataset.json   the full scored dataset (inspectable on its own)
    app/index.html      the same dataset inlined into a single self-contained page

HOW THE SCORE REACHES THE BROWSER
    scoring.py is the single source of truth for every weight. This script computes
    the authoritative score for each company under each seller profile in Python, and
    also ships the component sub-scores and the weight tables so the page can redraw a
    score breakdown without re-implementing any judgement. verify_browser_math() below
    checks that the arithmetic the page performs reproduces the Python score exactly,
    so the two can never drift silently.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from . import history as history_mod
from . import selftest
from . import profiles as profiles_mod
from . import outreach
from . import scoring
from .sources import eia_860, ercot_queue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ERCOT_SAMPLE = os.path.join(ROOT, "data", "sample", "ercot_gis_sample.csv")
EIA_SAMPLE = os.path.join(ROOT, "data", "sample", "eia860_tx_fleet_sample.csv")
RAW_DIR = os.path.join(ROOT, "data", "raw")
DATASET_PATH = os.path.join(ROOT, "data", "dataset.json")
TEMPLATE_PATH = os.path.join(ROOT, "app", "template.html")
APP_PATH = os.path.join(ROOT, "app", "index.html")
# A second, split build: a small HTML shell beside dataset.json. Same page, same code;
# it just fetches its data instead of carrying it inline. Handy when you want to edit
# the page without scrolling past three megabytes of inlined JSON.
SPLIT_APP_PATH = os.path.join(ROOT, "app", "index.split.html")
SPLIT_DATA_PATH = os.path.join(ROOT, "app", "dataset.json")

# The marker in template.html that the dataset is spliced into. It deliberately
# includes the `null` that follows the comment, so template.html stays valid
# JavaScript on its own and the substitution replaces the placeholder rather than
# prepending to it.
DATA_MARKER = "/*__DATASET__*/null"


def build(allow_network: bool = True, freeze_sample: bool = False,
          history_reports: int = history_mod.DEFAULT_HISTORY_REPORTS) -> dict:
    """Run the whole pipeline and return the dataset dict."""
    log = []

    # ---------------------------------------------------------------- 1. ingest
    ercot = ercot_queue.load(ERCOT_SAMPLE, cache_dir=RAW_DIR, allow_network=allow_network)
    log.append("ERCOT: %s (%d rows) -- %s"
               % (ercot["label"], len(ercot["projects"]), ercot["note"]))

    eia = eia_860.load(EIA_SAMPLE, cache_dir=RAW_DIR, allow_network=allow_network)
    log.append("EIA:   %s (%d generators) -- %s"
               % (eia["label"], len(eia["generators"]), eia["note"]))

    as_of = dt.date.fromisoformat(ercot["as_of"]) if ercot.get("as_of") else dt.date.today()

    # Freeze a successful live pull as the new offline sample.
    if freeze_sample and not ercot["is_sample"]:
        ercot_queue.write_sample(
            ercot["projects"], ERCOT_SAMPLE, ercot["label"], ercot["as_of"]
        )
        log.append("Froze bundled ERCOT sample from this live pull.")
    if freeze_sample and not eia["is_sample"]:
        eia_860.write_sample(eia["generators"], EIA_SAMPLE, eia["label"])
        log.append("Froze bundled EIA sample from this live pull.")

    # ---------------------------------------------- 1b. month-over-month history
    # Diffing consecutive GIS Reports is what makes momentum directional: it tells a
    # signed interconnection agreement apart from a two-year schedule slip.
    reports = ercot_queue.load_history(
        history_reports, cache_dir=RAW_DIR, allow_network=allow_network
    )
    history = history_mod.build_history(reports)
    withdrawal = history_mod.observed_withdrawal_rate(reports)
    if history["transitions"]:
        log.append("History: %d month-over-month comparisons (%s)."
                   % (history["transitions"],
                      ", ".join(r["name"] for r in history["reports"])))
    else:
        log.append("History: unavailable, momentum scored as neutral for every project.")

    # ------------------------------------------------- 2. normalize and profile
    project_rows = profiles_mod.build_projects(ercot["projects"], as_of, history)
    fleet_index = profiles_mod.build_fleet_index(eia["generators"])
    company_profiles = profiles_mod.build_company_profiles(
        project_rows, fleet_index, history)
    log.append("Normalized %d projects into %d companies (%d matched to an EIA fleet)."
               % (len(project_rows), len(company_profiles),
                  sum(1 for p in company_profiles if p["fleet_matched"])))

    # --------------------------------------------------------------- 3. score
    seller_keys = list(scoring.SELLER_PROFILES.keys())
    companies = []

    for profile in company_profiles:
        scored = {key: scoring.score_company(profile, key) for key in seller_keys}
        default = scored["all"]

        # Every component sub-score depends on the seller, because every component is
        # now measured over that seller's addressable projects. Ship them per seller so
        # the page can redraw a breakdown without re-implementing any judgement.
        sub = {key: {c["name"]: c["sub_score"] for c in scored[key]["components"]}
               for key in seller_keys}
        # Only `detail` varies per company. `basis` depends on the seller alone, so it
        # is shipped once in meta rather than 6 times per company.
        details = {key: {c["name"]: c["detail"] for c in scored[key]["components"]}
                   for key in seller_keys}

        confidence = scoring.data_confidence(
            profile, not ercot["is_sample"], not eia["is_sample"], history["transitions"])

        row = {k: v for k, v in profile.items() if k != "projects"}
        row["projects"] = profile["projects"]
        row["sub"] = sub
        row["details"] = details
        row["scores"] = {k: scored[k]["score"] for k in seller_keys}
        row["drivers"] = {k: (scored[k]["driver"] or {}).get("inr")
                          for k in seller_keys}
        row["addressable_mw"] = {k: scored[k]["addressable_mw"] for k in seller_keys}
        row["addressable_projects"] = {k: scored[k]["addressable_projects"]
                                       for k in seller_keys}
        # The account list gives "why now" one column and one sentence. The fuller
        # picture (momentum, slippage, portfolio context) is not dropped: it is on the
        # company screen, inside the score breakdown, where there is room to read it.
        row["why_now"] = {
            k: outreach.first_sentence(profiles_mod.build_why_now(profile, scored[k], as_of))
            for k in seller_keys
        }

        # Copy for the workflow screens. Generated here, never in the page, so there is
        # one auditable place where the product makes a claim about an account. Only
        # the five real seller types get it; "all" is a comparison view, not a pitch.
        for key in seller_keys:
            ps = scored[key]["project_scores"]
            scored[key]["addressable_list"] = [
                p for p in profile["projects"]
                if ps.get(p["inr"], {}).get("addressable")
            ]
        row["size_phrase"] = {k: outreach.size_phrase(scored[k]) for k in seller_keys}
        row["need"] = {k: outreach.build_need(profile, scored[k], k, as_of)
                       for k in outreach.SELLER_CARD_ORDER}
        row["draft"] = {k: outreach.build_draft(profile, scored[k], k, as_of)
                        for k in outreach.SELLER_CARD_ORDER}
        row["score"] = default["score"]
        row["confidence"] = confidence
        # The two scores stay separate on the row. The action is a reading of both.
        row["actions"] = {k: scoring.recommend_action(
                              scored[k]["score"], confidence["value"],
                              scored[k]["addressable_projects"])
                          for k in seller_keys}
        companies.append(row)

    companies.sort(key=lambda c: -c["score"])
    for rank, company in enumerate(companies, start=1):
        company["rank"] = rank

    # Every number the dashboard's methodology section quotes is computed here, from
    # the reports this build actually diffed.
    event_census = history_mod.summarize_events(history)

    # ------------------------------------------------------- 4. assemble output
    total_mw = sum(c["total_queue_mw"] for c in companies)
    tech_totals = {}
    county_totals = {}
    for project in project_rows:
        tech_totals[project["tech"]] = tech_totals.get(project["tech"], 0.0) + project["capacity_mw"]
        county_totals[project["county"]] = (
            county_totals.get(project["county"], 0.0) + project["capacity_mw"]
        )

    # ERCOT publishes the GIS Report in the first days of each month. Saying when the
    # next one is due is what turns "data as of" into something a seller can act on.
    as_of_date = dt.date.fromisoformat(ercot["as_of"]) if ercot.get("as_of") else as_of
    next_month = (as_of_date.replace(day=1) + dt.timedelta(days=32)).replace(day=1)

    dataset = {
        "meta": {
            "generated_at": dt.datetime.now().replace(microsecond=0).isoformat(),
            "as_of": ercot["as_of"],
            "next_report_expected": next_month.isoformat(),
            "age_days": (dt.date.today() - as_of_date).days,
            "assumptions": [
                "Capacity is as requested by the developer, not as built. The ERCOT "
                "queue is heavily oversubscribed and a large share of queued megawatts "
                "never reach commercial operation.",
                "Commercial operation dates are the developer's own target. Dates in "
                "the past are common and are treated as active, not as errors.",
                "Companies are rolled up from ERCOT's interconnecting-entity names. "
                "Where no parent can be identified the entity stands alone, which is "
                "why most companies here hold a single project.",
                "Scoring weights are documented judgement calls, not fitted "
                "parameters. No procurement or conversion data exists in these sources "
                "to validate them against.",
                "Momentum is measured only over the monthly reports this build diffed, "
                "so steady movement outside that window is invisible.",
            ],
            "ercot": {
                "label": ercot["label"],
                "is_sample": ercot["is_sample"],
                "note": ercot["note"],
                "url": ercot_queue.ERCOT_PUBLIC_PAGE,
                "name": "ERCOT Generator Interconnection Status (GIS) Report",
            },
            "eia": {
                "label": eia["label"],
                "is_sample": eia["is_sample"],
                "note": eia["note"],
                "url": eia_860.EIA_PUBLIC_PAGE,
                "name": "EIA Form 860 / 860M, operating generators",
            },
            "counts": {
                "companies": len(companies),
                "projects": len(project_rows),
                "total_queue_mw": round(total_mw, 1),
                "counties": len(county_totals),
                "fleet_matched": sum(1 for c in companies if c["fleet_matched"]),
                "confidence": {
                    label: sum(1 for c in companies if c["confidence"]["label"] == label)
                    for label in ("High", "Medium", "Low")
                },
                "actions": {
                    key: sum(1 for c in companies if c["actions"]["all"] == key)
                    for key in scoring.ACTION_ORDER
                },
            },
            "tech_totals": {k: round(v, 1) for k, v in
                            sorted(tech_totals.items(), key=lambda kv: -kv[1])},
            "history": {
                "transitions": history["transitions"],
                "reports": history["reports"],
                "withdrawal": withdrawal,
                "cancelled_this_report": len(history["attributed"]["cancelled"]),
                "commissioned_this_report": len(history["attributed"]["commissioned"]),
                # How many of those rows we could actually trace back to a company.
                "cancelled_attributed": sum(
                    1 for r in history["attributed"]["cancelled"] if r["entity_raw"].strip()
                ),
                "commissioned_attributed": sum(
                    1 for r in history["attributed"]["commissioned"] if r["entity_raw"].strip()
                ),
                "left_queue_last_report": len(history["withdrawn"]),
            },
            "event_weights": history_mod.EVENT_WEIGHTS,
            "event_labels": history_mod.EVENT_LABELS,
            "events": event_census,
            "log": log,
        },
        "scoring": {
            "name": "Sales Opportunity Signal Score",
            "base_weights": scoring.BASE_WEIGHTS,
            "component_labels": scoring.COMPONENT_LABELS,
            "component_questions": scoring.COMPONENT_QUESTIONS,
            "component_order": list(scoring.BASE_WEIGHTS.keys()),
            "sellers": {
                key: {
                    "label": resolved["label"],
                    "weights": resolved["weights"],
                    "tech": resolved["tech"],
                    "window": resolved["window"],
                    "rationale": resolved["rationale"],
                    # Workflow copy: what this seller sells, and who buys it.
                    "card": outreach.SELLER_COPY.get(key, {}).get("card", ""),
                    "sells": outreach.SELLER_COPY.get(key, {}).get("sells", ""),
                    "titles": outreach.buyer_titles(key),
                }
                for key, resolved in ((k, scoring.resolve_profile(k)) for k in seller_keys)
            },
            # The five cards on the first screen, in order. "all" is deliberately not
            # among them: the workflow starts by asking what you sell.
            "card_order": list(outreach.SELLER_CARD_ORDER),
            "saturation": {
                "mw": scoring.MW_SATURATION,
                "projects": scoring.COUNT_SATURATION,
                "momentum": scoring.MOMENTUM_SATURATION,
            },
            "addressable_min_multiplier": scoring.ADDRESSABLE_MIN_MULTIPLIER,
            "actions": scoring.ACTIONS,
            "action_order": scoring.ACTION_ORDER,
            "action_thresholds": {
                "score_high": scoring.ACTION_SCORE_HIGH,
                "score_watch": scoring.ACTION_SCORE_WATCH,
                "confidence_high": scoring.ACTION_CONFIDENCE_HIGH,
                "confidence_medium": scoring.ACTION_CONFIDENCE_MEDIUM,
            },
            "viability_weights": {
                "stage": scoring.VIABILITY_STAGE_WEIGHT,
                "ia": scoring.VIABILITY_IA_WEIGHT,
                "pace": scoring.VIABILITY_PACE_WEIGHT,
            },
            "confidence_weights": scoring.CONFIDENCE_WEIGHTS,
            "project_rank_weights": scoring.PROJECT_RANK_WEIGHTS,
            "window_floor": scoring.WINDOW_FLOOR,
            # One representative company is enough to capture the basis strings, since
            # they depend only on the seller profile and the published constants.
            "basis": {
                key: {c["name"]: c["basis"]
                      for c in scoring.score_company(company_profiles[0], key)["components"]}
                for key in seller_keys
            },
        },
        "counties": sorted(county_totals.keys()),
        "technologies": sorted(tech_totals.keys()),
        "companies": companies,
    }

    verify_browser_math(dataset)
    log.append("Verified page-side score arithmetic matches Python for all %d companies "
               "x %d seller profiles." % (len(companies), len(seller_keys)))
    for line in selftest.run(dataset):
        log.append("Self-test: " + line)
    return dataset


def verify_browser_math(dataset: dict) -> None:
    """
    Reproduce the page's score arithmetic in Python and assert it matches scoring.py.

    The page computes, for a seller profile:
        score = sum(sub[seller][component] * weight) / sum(weight) * 100

    Every component sub-score is seller-specific in v2, because every component is
    measured over that seller's addressable projects. If that ever stops
    matching the authoritative score, the build fails loudly rather than shipping a
    page whose breakdown does not add up to its own total.
    """
    sellers = dataset["scoring"]["sellers"]
    for company in dataset["companies"]:
        for key, seller in sellers.items():
            total = 0.0
            weight_total = 0.0
            for component, weight in seller["weights"].items():
                total += company["sub"][key][component] * weight
                weight_total += weight
            recomputed = round(total * 100.0 / weight_total, 1)
            expected = company["scores"][key]
            if abs(recomputed - expected) > 0.001:
                raise AssertionError(
                    "score drift for %s / %s: page math %.2f vs python %.2f"
                    % (company["company"], key, recomputed, expected)
                )


def render_app(dataset: dict) -> str:
    """Inline the dataset into the HTML template to make one self-contained file."""
    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        template = fh.read()
    if DATA_MARKER not in template:
        raise RuntimeError("template.html is missing the %s marker" % DATA_MARKER)

    payload = json.dumps(dataset, separators=(",", ":"), ensure_ascii=False)
    # Neutralize the one sequence that could terminate the <script> block early.
    payload = payload.replace("</", "<\\/")
    html = template.replace(DATA_MARKER, payload)

    with open(APP_PATH, "w", encoding="utf-8") as fh:
        fh.write(html)

    # The split build: leave the marker as `null` so the page fetches dataset.json.
    with open(SPLIT_APP_PATH, "w", encoding="utf-8") as fh:
        fh.write(template.replace(DATA_MARKER, "null"))
    with open(SPLIT_DATA_PATH, "w", encoding="utf-8") as fh:
        json.dump(dataset, fh, separators=(",", ":"))
    return APP_PATH


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the Energy GTM Signal Engine dataset.")
    parser.add_argument("--offline", action="store_true",
                        help="skip the network and use the bundled sample files")
    parser.add_argument("--freeze", action="store_true",
                        help="overwrite the bundled sample files with this live pull")
    parser.add_argument("--history", type=int, default=history_mod.DEFAULT_HISTORY_REPORTS,
                        help="how many monthly ERCOT reports to diff (default %d)"
                             % history_mod.DEFAULT_HISTORY_REPORTS)
    parser.add_argument("--no-app", action="store_true",
                        help="write dataset.json only, skip rendering app/index.html")
    args = parser.parse_args(argv)

    dataset = build(allow_network=not args.offline, freeze_sample=args.freeze,
                    history_reports=args.history)

    os.makedirs(os.path.dirname(DATASET_PATH), exist_ok=True)
    with open(DATASET_PATH, "w", encoding="utf-8") as fh:
        json.dump(dataset, fh, indent=1)

    for line in dataset["meta"]["log"]:
        print("  " + line)
    print("\n  Wrote %s (%.1f MB)"
          % (os.path.relpath(DATASET_PATH, ROOT), os.path.getsize(DATASET_PATH) / 1e6))

    if not args.no_app:
        path = render_app(dataset)
        print("  Wrote %s (%.1f MB)"
              % (os.path.relpath(path, ROOT), os.path.getsize(path) / 1e6))

    sample_flags = []
    if dataset["meta"]["ercot"]["is_sample"]:
        sample_flags.append("ERCOT")
    if dataset["meta"]["eia"]["is_sample"]:
        sample_flags.append("EIA")
    if sample_flags:
        print("\n  NOTE: %s served from bundled sample data; the UI labels it as sample."
              % " and ".join(sample_flags))
    return 0


if __name__ == "__main__":
    sys.exit(main())
