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
from .sources.tx_geo import TX_COUNTY_CENTROID

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ERCOT_SAMPLE = os.path.join(ROOT, "data", "sample", "ercot_gis_sample.csv")
EIA_SAMPLE = os.path.join(ROOT, "data", "sample", "eia860_tx_fleet_sample.csv")
RAW_DIR = os.path.join(ROOT, "data", "raw")
DATASET_PATH = os.path.join(ROOT, "data", "dataset.json")
TEMPLATE_PATH = os.path.join(ROOT, "app", "template.html")
# The published build: a shell carrying the taxonomy, the counts and the coverage
# statement inline -- everything screen 1 asks for -- beside the company records as a
# separate file. Screen 1 is on screen in well under a second and the records download
# while the first question is being read, instead of before it.
APP_PATH = os.path.join(ROOT, "app", "index.html")
APP_DATA_PATH = os.path.join(ROOT, "app", "companies.json")
# The company-page half of each record. Screens 1 and 2 -- pick a category, pick a
# product, read the twenty accounts -- never touch these fields; only an opened
# company page does. Shipping them in the same file as the ranking data meant the
# first account list waited on fourteen megabytes of prose nobody had asked for yet,
# so they travel in a second file the page fetches once the account lists are live.
APP_DETAIL_PATH = os.path.join(ROOT, "app", "details.json")
# Kept in one place because three things have to agree: what render_app strips out of
# companies.json, what it writes to details.json, and what the self-test checks the
# page does not read before that file lands.
DETAIL_FIELDS = ("draft", "need", "need_bullets", "details", "sub", "projects",
                 "rollup_rules", "existing_plant_names")
# The standalone build: everything inline, so the file opens from disk with no server
# and no network. Larger and slower to first paint; the one to use offline.
STANDALONE_PATH = os.path.join(ROOT, "app", "index.standalone.html")

# The marker in template.html that the dataset is spliced into. It deliberately
# includes the `null` that follows the comment, so template.html stays valid
# JavaScript on its own and the substitution replaces the placeholder rather than
# prepending to it.
DATA_MARKER = "/*__DATASET__*/null"
HEAD_MARKER = "/*__HEAD__*/null"
# The preload hint belongs only to the published build; the standalone one has its
# data inline, so the markers below let that build cut the line out.
PRELOAD_OPEN = "<!--PRELOAD-->"
PRELOAD_CLOSE = "<!--/PRELOAD-->"


# Fields an asset row carries to the browser. The pipeline computes a good deal more
# per row -- raw entity strings, ERCOT fuel and technology codes, queue phase text,
# the per-row event log, the company name repeated on every one of its own assets --
# and none of it is read by the page. At twelve thousand rows that is several
# megabytes of payload a phone has to download and parse to display nothing, so the
# projection is explicit and the build fails loudly if a named field disappears.
SHIP_ASSET_FIELDS = (
    "inr", "project_name", "asset_state", "state", "county", "capacity_mw", "tech",
    "cod", "age_years", "operating_year", "stage",
    # A filed closure date, what kind of planned work this is, and whether the asset
    # is facility-owned standby plant. The page shows the first two and the
    # self-test checks the third, which is the only evidence behind the backup
    # generation profile.
    "retire_year", "kind", "is_backup",
    # The balancing authority, which is the market an asset actually sits in. A
    # state is not a market: Texas spans ERCOT, SPP, WECC and MISO, so the queue
    # covering "Texas" covers only the ERCOT part of it.
    "ba",
)


def ship_asset(row: dict) -> dict:
    """Project one asset row down to the fields the page actually reads."""
    missing = [f for f in SHIP_ASSET_FIELDS if f not in row]
    if missing:
        raise RuntimeError("asset row %r is missing shipped field(s) %s"
                           % (row.get("inr"), missing))
    return {f: row[f] for f in SHIP_ASSET_FIELDS}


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

    # The operating fleet is a company source in its own right, not only a join. This
    # is what takes the product past one state: EIA-860M names the owner of every
    # operating generator in the country, and an operating plant is a different buying
    # opportunity from a queued project.
    operating = profiles_mod.build_operating_assets(eia["generators"], as_of)
    log.append("EIA:   %d operating plants across %d states, %d owner%s below the "
               "materiality floor dropped (%s MW, %.1f%% of national capacity)."
               % (len(operating["assets"]), len(operating["states"]),
                  operating["dropped_companies"],
                  "" if operating["dropped_companies"] == 1 else "s",
                  "{:,.0f}".format(operating["dropped_mw"]),
                  100.0 * operating["dropped_mw"]
                  / ((operating["dropped_mw"] + operating["kept_mw"]) or 1)))

    # EIA's own forward pipeline. Not an interconnection queue, and never merged
    # into one: a queue position is a request, most of which are withdrawn, while a
    # planned row has cleared enough of the process for EIA to call it planned and
    # says how far along it is. It is also the only national development evidence
    # the product has, because PJM, MISO, CAISO and SPP do not name the entity in
    # their queues and EIA does.
    planned = profiles_mod.build_planned_assets(eia.get("planned") or [], as_of)
    log.append("EIA:   %d planned plants across %d states (%d rows inside ERCOT's "
               "balancing authority skipped, already held at higher fidelity in the "
               "queue)."
               % (len(planned["assets"]), len(planned["states"]),
                  planned["skipped_in_queue_ba"]))

    # Filed uprates and repowers at plants that already exist. A dated capital
    # decision is a project, not an attribute of an old asset.
    material = {a["company_key"] for a in operating["assets"]}
    capital = profiles_mod.build_capital_projects(
        eia["generators"], as_of, company_keys=material)
    if capital:
        log.append("EIA:   %d filed capital projects at operating plants (%d uprates, "
                   "%d repowers)."
                   % (len(capital),
                      sum(1 for c in capital if c["kind"] == "uprate"),
                      sum(1 for c in capital if c["kind"] == "repower")))

    retiring = [a for a in operating["assets"] if a.get("retire_year")]
    if retiring:
        log.append("EIA:   %d operating plants carry a filed retirement date, held by "
                   "%d companies."
                   % (len(retiring), len({a["company_key"] for a in retiring})))

    asset_rows = project_rows + operating["assets"] + planned["assets"] + capital
    company_profiles = profiles_mod.build_company_profiles(
        asset_rows, fleet_index, history)
    log.append("Normalized %d queued projects, %d operating plants and %d planned "
               "assets into %d companies."
               % (len(project_rows), len(operating["assets"]),
                  len(planned["assets"]) + len(capital), len(company_profiles)))

    consumers = [p for p in company_profiles if p.get("is_consumer")]
    if consumers:
        log.append("EIA:   %d of those companies are energy consumers -- commercial "
                   "and industrial facilities that own plant rather than sell power."
                   % len(consumers))

    # --------------------------------------------------------------- 3. score
    seller_keys = list(scoring.SELLER_PROFILES.keys())
    component_order = list(scoring.BASE_WEIGHTS.keys())

    def comp_lookup(scored_one, name):
        for comp in scored_one["components"]:
            if comp["name"] == name:
                return comp["sub_score"]
        raise RuntimeError("component %r missing from a scored company" % name)

    def comp_detail(scored_one, name):
        for comp in scored_one["components"]:
            if comp["name"] == name:
                return comp["detail"]
        raise RuntimeError("component %r missing from a scored company" % name)

    companies = []

    for profile in company_profiles:
        scored = {key: scoring.score_company(profile, key) for key in seller_keys}
        default = scored["all"]

        confidence = scoring.data_confidence(
            profile, not ercot["is_sample"], not eia["is_sample"], history["transitions"])

        # The two scores stay separate on the row. The action is a reading of both,
        # and it is also what decides whether this account is worth generating a pitch
        # for at all: a deprioritized pair is the product saying "do not call these",
        # so writing one would be the product arguing with itself.
        actions = [scoring.recommend_action(
                       scored[k]["score"], confidence["value"],
                       scored[k]["addressable_projects"])
                   for k in seller_keys]
        recommended = [a != "deprioritize" for a in actions]

        # Every component sub-score depends on the seller, because every component is
        # measured over that seller's addressable assets. Ship them per seller so the
        # page can redraw a breakdown without re-implementing any judgement.
        #
        # Seller-keyed maps become arrays indexed by scoring.seller_order, and the
        # component map an array indexed by component_order. The names were costing
        # more than the numbers: thirteen profiles times six components times thousands
        # of companies is millions of repeated key strings. Same data, same order,
        # published once in meta.
        # No further rounding here. score_company already rounds each sub-score to
        # scoring.SUB_SCORE_PRECISION and builds the total from those exact values, so
        # shipping anything else lets the page's arithmetic land on the other side of
        # a rounding boundary -- which is precisely what verify_browser_math caught
        # when this shipped 5 decimal places instead of 6.
        sub = [[comp_lookup(scored[key], name) for name in component_order]
               for key in seller_keys]

        # Only `detail` varies per company; `basis` depends on the seller alone and is
        # shipped once in meta. Detail is carried for a recommended account only: for a
        # deprioritized pair the breakdown still shows every sub-score, weight and
        # published basis, which is the part that explains the number.
        details = [([comp_detail(scored[key], name) for name in component_order]
                    if recommended[i] else None)
                   for i, key in enumerate(seller_keys)]

        # Which sellers each asset is addressable to, as a bitmask over
        # seller_order. One small integer per asset lets the page state a scoped fact
        # when a geographic filter is on -- "12 of 85 relevant assets in WY" -- which
        # it otherwise could not do, because the capacity phrase is a national total
        # and a seller filtering to one state would read it as that state's.
        #
        # The judgement of what is addressable stays here; the page only counts rows
        # it was handed.
        fit_by_inr = {}
        for bit, key in enumerate(seller_keys):
            for inr, ps in scored[key]["project_scores"].items():
                if ps.get("addressable"):
                    fit_by_inr[inr] = fit_by_inr.get(inr, 0) | (1 << bit)

        row = {k: v for k, v in profile.items() if k != "projects"}
        row["projects"] = []
        for asset in profile["projects"]:
            shipped = ship_asset(asset)
            shipped["fit"] = fit_by_inr.get(asset["inr"], 0)
            row["projects"].append(shipped)
        row["sub"] = sub
        row["details"] = details
        row["scores"] = [scored[k]["score"] for k in seller_keys]
        row["drivers"] = [(scored[k]["driver"] or {}).get("inr") for k in seller_keys]
        row["addressable_mw"] = [scored[k]["addressable_mw"] for k in seller_keys]
        row["addressable_projects"] = [scored[k]["addressable_projects"]
                                       for k in seller_keys]
        # The account list gives "why now" one column and one sentence. The fuller
        # picture (momentum, slippage, portfolio context) is not dropped: it is on the
        # company screen, inside the score breakdown, where there is room to read it.
        row["why_now"] = [
            (outreach.first_sentence(
                profiles_mod.build_why_now(profile, scored[k], as_of))
             if recommended[i] else None)
            for i, k in enumerate(seller_keys)
        ]
        # The same column, compressed to three facts instead of a sentence: the
        # account list shows this, not why_now, which stays in the dataset only
        # because the detail-screen score breakdown still reads from it.
        row["signal"] = [
            (profiles_mod.build_signal(profile, scored[k], as_of)
             if recommended[i] else None)
            for i, k in enumerate(seller_keys)
        ]

        # Copy for the workflow screens. Generated here, never in the page, so there is
        # one auditable place where the product makes a claim about an account. Only
        # the five real seller types get it; "all" is a comparison view, not a pitch.
        for key in seller_keys:
            ps = scored[key]["project_scores"]
            scored[key]["addressable_list"] = [
                p for p in profile["projects"]
                if ps.get(p["inr"], {}).get("addressable")
            ]
        # Generated only for the sellers that actually have an opening in this
        # account. With 13 profiles over thousands of companies, most pairs are empty
        # -- a repair seller has nothing to say about a project that does not exist
        # yet, and a wind-equipment seller has nothing to say about a gas plant. The
        # page falls back to one pipeline-written sentence from meta for those, which
        # keeps the rule that the page renders strings and never assembles judgement,
        # and keeps the dataset from carrying tens of megabytes of "nothing here".
        row["size_phrase"] = [outreach.size_phrase(scored[k]) for k in seller_keys]
        row["need"] = [(outreach.build_need(profile, scored[k], k, as_of)
                        if recommended[i] else None)
                       for i, k in enumerate(seller_keys)]
        row["need_bullets"] = [(outreach.build_need_bullets(profile, scored[k], k, as_of)
                               if recommended[i] else None)
                              for i, k in enumerate(seller_keys)]
        row["draft"] = [(outreach.build_draft(profile, scored[k], k, as_of)
                         if recommended[i] else None)
                        for i, k in enumerate(seller_keys)]
        row["score"] = default["score"]
        row["confidence"] = confidence
        row["actions"] = actions
        companies.append(row)

    companies.sort(key=lambda c: -c["score"])
    for rank, company in enumerate(companies, start=1):
        company["rank"] = rank

    prose_budget = prune_pitches(companies, seller_keys)
    log.append("Pitch copy: kept %d of %d recommended pairs (%s); the account list "
               "keeps its why-now line for every one."
               % (prose_budget["kept"], prose_budget["recommended"],
                  prose_budget["rule"]))

    # Every number the dashboard's methodology section quotes is computed here, from
    # the reports this build actually diffed.
    event_census = history_mod.summarize_events(history)

    # ------------------------------------------------------- 4. assemble output
    total_mw = sum(c["total_queue_mw"] for c in companies)
    operating_total_mw = sum(c["operating_mw"] for c in companies)
    tech_totals = {}
    operating_tech_totals = {}
    county_totals = {}
    state_totals = {}
    counties_by_state = {}
    for project in project_rows:
        tech_totals[project["tech"]] = tech_totals.get(project["tech"], 0.0) + project["capacity_mw"]
    for row in asset_rows:
        county_totals[row["county"]] = (
            county_totals.get(row["county"], 0.0) + row["capacity_mw"]
        )
        state = row.get("state") or ""
        if state:
            state_totals[state] = state_totals.get(state, 0.0) + row["capacity_mw"]
            # The county list is scoped to its state. A flat national list of a few
            # thousand county names is not a filter a seller can use, and several
            # county names repeat across states.
            counties_by_state.setdefault(state, set()).add(row["county"])
    for asset in operating["assets"]:
        operating_tech_totals[asset["tech"]] = (
            operating_tech_totals.get(asset["tech"], 0.0) + asset["capacity_mw"])
    counties_by_state = {k: sorted(v) for k, v in sorted(counties_by_state.items())}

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
                "Operating plants carry no momentum score. This build holds a single "
                "EIA-860M snapshot, so there is no month-over-month movement to "
                "measure for an asset that already runs, and the profiles that sell "
                "only to operating assets weight momentum at zero rather than "
                "borrowing the queue's.",
                "Viability is not scored for operating plants. The asset exists, so "
                "the component would be the constant 1.0 for every account and would "
                "discriminate between none of them.",
                "An operating plant's timing is its age, taken from the earliest "
                "operating year among its units. A plant that added a new unit "
                "recently is still treated as old, because the oldest equipment is "
                "what drives maintenance and refurbishment.",
                "Owners holding less than %s MW and fewer than %d plants are excluded "
                "from the operating fleet as commercially immaterial. They are %.1f%% "
                "of national operating capacity."
                % ("{:,.0f}".format(profiles_mod.OPERATING_MIN_MW),
                   profiles_mod.OPERATING_MIN_PLANTS,
                   100.0 * operating["dropped_mw"]
                   / ((operating["dropped_mw"] + operating["kept_mw"]) or 1)),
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
                "operating_plants": len(operating["assets"]),
                "operating_mw": round(operating_total_mw, 1),
                # EIA's forward pipeline, counted on its own. Kept out of "projects",
                # which means the ERCOT queue and nothing else.
                "planned_assets": len(planned["assets"]) + len(capital),
                "planned_mw": round(sum(a["capacity_mw"] for a in
                                        planned["assets"] + capital), 1),
                "planned_states": len(planned["states"]),
                "capital_projects": len(capital),
                "retiring_plants": len(retiring),
                "consumer_companies": sum(1 for c in companies if c.get("is_consumer")),
                "backup_companies": sum(1 for c in companies if c.get("backup_assets")),
                "states": len(state_totals),
                "counties": len(county_totals),
                "queue_companies": sum(1 for c in companies if c["active_projects"]),
                "operating_companies": sum(1 for c in companies if c["operating_plants"]),
                "both_classes": sum(1 for c in companies
                                    if c["active_projects"] and c["operating_plants"]),
                "fleet_matched": sum(1 for c in companies if c["fleet_matched"]),
                "confidence": {
                    label: sum(1 for c in companies if c["confidence"]["label"] == label)
                    for label in ("High", "Medium", "Low")
                },
                "actions": {
                    key: sum(1 for c in companies
                             if c["actions"][seller_keys.index("all")] == key)
                    for key in scoring.ACTION_ORDER
                },
                # Per seller, how many accounts clear the bar at all. This is the
                # number that says whether a category is worth a seller's time, and
                # it is why the account list is "up to 20" rather than always 20.
                "qualified_by_seller": {
                    key: sum(1 for c in companies
                             if c["actions"][i] != "deprioritize")
                    for i, key in enumerate(seller_keys)
                },
                "addressable_by_seller": {
                    key: sum(1 for c in companies if c["addressable_projects"][i])
                    for i, key in enumerate(seller_keys)
                },
                # Per category, how many DISTINCT accounts qualify for at least one
                # of its products. Summing the per-product counts instead would be
                # double counting -- most accounts qualify for several products in
                # the same category -- and the sum ran well past the 2,963 companies
                # that exist, which is a claim the data does not support.
                "qualified_by_group": {
                    group["key"]: len({
                        c["company_key"] for c in companies
                        for k in group["sellers"]
                        if c["actions"][seller_keys.index(k)] != "deprioritize"
                    })
                    for group in outreach.SELLER_GROUPS
                },
            },
            "tech_totals": {k: round(v, 1) for k, v in
                            sorted(tech_totals.items(), key=lambda kv: -kv[1])},
            "operating_tech_totals": {
                k: round(v, 1) for k, v in
                sorted(operating_tech_totals.items(), key=lambda kv: -kv[1])},
            # Coverage is computed from the rows actually loaded, never written down.
            # A build that falls back to the bundled Texas-only sample must not be
            # able to report national coverage, and this is what makes that
            # structurally impossible rather than a thing to remember.
            "coverage": {
                "queue": {
                    "name": "ERCOT interconnection queue",
                    "states": sorted({p["state"] for p in project_rows if p.get("state")}),
                    "scope": "one market",
                    "cadence": "monthly",
                    "note": "Development projects. ERCOT is the only interconnection "
                            "queue integrated so far, so everything about projects "
                            "under development is Texas only.",
                },
                "operating": {
                    "name": "EIA-860M operating generators",
                    "states": operating["states"],
                    "scope": ("national" if len(operating["states"]) > 40
                              else "partial"),
                    "cadence": "monthly",
                    "note": ("Operating plants, all states. "
                             if len(operating["states"]) > 40
                             else "Operating plants, limited coverage. ")
                            + ("Owners below the materiality floor are excluded: "
                               "%d of them, holding %.1f%% of national operating "
                               "capacity."
                               % (operating["dropped_companies"],
                                  100.0 * operating["dropped_mw"]
                                  / ((operating["dropped_mw"]
                                      + operating["kept_mw"]) or 1))),
                },
                "planned": {
                    "name": "EIA-860M planned generators",
                    "states": planned["states"],
                    "scope": ("national" if len(planned["states"]) > 40
                              else "partial" if planned["states"] else "none"),
                    "cadence": "monthly",
                    "note": ("EIA's own forward pipeline, not an interconnection "
                             "queue: a row here has already cleared enough of the "
                             "process for EIA to call it planned, and its status says "
                             "how far. Rows inside ERCOT's balancing authority are "
                             "left out, because the queue holds them at higher "
                             "fidelity. Includes filed uprates and repowers at "
                             "operating plants."),
                },
                "claim": (
                    "National coverage of the operating generation fleet and of "
                    "EIA's planned pipeline, plus the ERCOT interconnection queue. "
                    "Development coverage outside Texas is EIA's planned list, which "
                    "is later-stage and thinner than a queue: it carries no study "
                    "stage, no interconnection agreements and no month-over-month "
                    "movement. Not a complete picture of any market outside Texas."
                    if len(operating["states"]) > 40 and len(planned["states"]) > 40
                    else
                    "National coverage of the operating generation fleet, plus the "
                    "ERCOT development queue."
                    if len(operating["states"]) > 40 else
                    "Texas only: the operating fleet fell back to bundled sample data, "
                    "so this build makes no national claim."
                ),
            },
            "states": sorted(state_totals.keys()),
            "state_totals": {k: round(v, 1) for k, v in sorted(state_totals.items())},
            "counties_by_state": counties_by_state,
            "materiality": {
                "min_mw": profiles_mod.OPERATING_MIN_MW,
                "min_plants": profiles_mod.OPERATING_MIN_PLANTS,
                "dropped_companies": operating["dropped_companies"],
                "dropped_mw": operating["dropped_mw"],
                "kept_mw": operating["kept_mw"],
                "kept_share": round(
                    100.0 * operating["kept_mw"]
                    / ((operating["dropped_mw"] + operating["kept_mw"]) or 1), 1),
                "note": "An owner is included when it holds at least %s MW or at "
                        "least %d plants. Both bars are needed: a megawatt floor "
                        "alone would drop an operator of many small distributed "
                        "plants, which is one of the better asset-management "
                        "accounts in the data."
                        % ("{:,.0f}".format(profiles_mod.OPERATING_MIN_MW),
                           profiles_mod.OPERATING_MIN_PLANTS),
            },
            # One pipeline-written sentence for the seller/company pairs that have no
            # opening, so the page never has to compose that judgement itself.
            "pitch_coverage": {
                "global": PITCH_TOP_GLOBAL,
                "per_state": PITCH_TOP_PER_STATE,
                "per_tech": PITCH_TOP_PER_TECH,
                "note": "A tailored pitch is written for the top %d accounts in each "
                        "seller's national ranking, plus the top %d in each state and "
                        "each technology. Every recommended account keeps its why-now "
                        "line, so the account list is never affected; further down a "
                        "ranking the company screen shows the asset table and score "
                        "breakdown with a general line in place of a written pitch."
                        % (PITCH_TOP_GLOBAL, PITCH_TOP_PER_STATE),
            },
            "no_opportunity": {
                "why_now": "No addressable project or plant for this seller.",
                "need": "Nothing in this company's portfolio matches what you sell. "
                        "Listed for coverage, not as an opportunity.",
                "draft": "No addressable asset here, so there is nothing specific to "
                         "open with. Better spent elsewhere.",
            },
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
            # The index for every per-company array on a company row: scores,
            # actions, sub, details, why_now, need, draft, size_phrase, drivers,
            # addressable_mw and addressable_projects are all in this order.
            "seller_order": seller_keys,
            "base_weights": scoring.BASE_WEIGHTS,
            "component_labels": scoring.COMPONENT_LABELS,
            "component_questions": scoring.COMPONENT_QUESTIONS,
            "component_order": list(scoring.BASE_WEIGHTS.keys()),
            "sellers": {
                key: {
                    "label": resolved["label"],
                    "group": resolved["group"],
                    "weights": resolved["weights"],
                    "tech": resolved["tech"],
                    "window": resolved["window"],
                    "operating_window": resolved["operating_window"],
                    # What this seller sells to at all, which is what the UI uses to
                    # label an account list "development projects", "operating plants"
                    # or both.
                    "asset_states": list(resolved["asset_states"]),
                    # Extra tests on the asset itself, for markets technology cannot
                    # describe. Exported so the self-test can check the page is
                    # shown exactly what the profile claims to address.
                    "requires": resolved.get("requires"),
                    "excludes": resolved.get("excludes"),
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
            # The first screen asks its one question in two steps: which business you
            # are in, then what you sell. Unsupported categories ship alongside the
            # supported ones, with the reason, so a seller whose category this build
            # cannot serve is told that rather than shown a plausible-looking list.
            "groups": outreach.SELLER_GROUPS,
            "unsupported_groups": outreach.UNSUPPORTED_GROUPS,
            "unsupported_sellers": outreach.UNSUPPORTED_SELLERS,
            "saturation": {
                "mw": scoring.MW_SATURATION,
                "projects": scoring.COUNT_SATURATION,
                "momentum": scoring.MOMENTUM_SATURATION,
                # The operating fleet is differently shaped from the queue and is
                # scaled against its own distribution; a pool holding both is scaled
                # on a blend of the two.
                "operating_mw": scoring.OPERATING_MW_SATURATION,
                "operating_plants": scoring.OPERATING_COUNT_SATURATION,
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
        "technologies": sorted(set(tech_totals) | set(operating_tech_totals)),
        "companies": companies,
    }

    # A flat, map-ready slice of the ERCOT interconnection queue: one row per TX
    # queued project, carrying only what the account-list map draws. Built at the
    # dataset level (not per company) so screen 2 can paint it from the small inline
    # payload immediately, rather than waiting on the company-record files, which
    # carry the full project list but arrive later and only for whichever company
    # the user opens. County, not project, is the join key to the centroid table:
    # the data has no project-level coordinate, so every project in a county plots
    # at that county's centroid.
    queue_map = []
    skipped_counties = set()
    for company in companies:
        for p in company.get("projects", []):
            if p.get("asset_state") != "queued" or p.get("state") != "TX":
                continue
            centroid = TX_COUNTY_CENTROID.get(p["county"])
            if not centroid:
                skipped_counties.add(p["county"])
                continue
            queue_map.append({
                "company": company["company"], "county": p["county"],
                "lat": centroid[0], "lon": centroid[1],
                "tech": p["tech"], "mw": p["capacity_mw"], "cod": p.get("cod"),
                "stage": p.get("stage"), "project": p["project_name"],
            })
    if skipped_counties:
        raise RuntimeError("no centroid for TX counties in the queue: %s"
                           % sorted(skipped_counties))
    dataset["tx_queue_map"] = queue_map
    log.append("Texas map: plotted %d queued projects across %d counties."
               % (len(queue_map), len({r["county"] for r in queue_map})))

    verify_browser_math(dataset)
    log.append("Verified page-side score arithmetic matches Python for all %d companies "
               "x %d seller profiles." % (len(companies), len(seller_keys)))
    for line in selftest.run(dataset):
        log.append("Self-test: " + line)
    return dataset


# How far down each seller's ranking a tailored pitch is written.
#
# Screen 2 shows up to twenty accounts and screen 3 writes a pitch for one. Writing a
# pitch for all 14,397 recommended company/seller pairs put 2 MB on the wire, which on
# a throttled phone connection was ten seconds before the first question appeared --
# most of it copy nobody would ever open.
#
# So the pitch is written for the accounts the product can actually surface: the top
# of each seller's national ranking, plus the top of each state and each technology so
# that filtering never lands on an account with no pitch behind it. The multiples are
# generous against the twenty rows a screen shows.
#
# The account list is untouched: every recommended pair keeps its why-now line, so no
# row of screen 2 is ever degraded. Only screen 3's pitch falls back, and only for
# accounts far enough down a filtered ranking that the product is not recommending
# them anyway. The company screen still shows the full asset table and score
# breakdown for every company.
PITCH_TOP_GLOBAL = 200
PITCH_TOP_PER_STATE = 25
PITCH_TOP_PER_TECH = 25


def prune_pitches(companies: list, seller_keys: list) -> dict:
    """Drop need/draft/detail for pairs the product would never put on a screen."""
    recommended = sum(1 for c in companies
                      for i in range(len(seller_keys))
                      if c["actions"][i] != "deprioritize")

    keep = set()
    for i in range(len(seller_keys)):
        ranked = sorted((c for c in companies if c["actions"][i] != "deprioritize"),
                        key=lambda c: -c["scores"][i])
        for c in ranked[:PITCH_TOP_GLOBAL]:
            keep.add((i, c["company_key"]))

        seen_state, seen_tech = {}, {}
        for c in ranked:
            for st in (c.get("states") or []):
                n = seen_state.get(st, 0)
                if n < PITCH_TOP_PER_STATE:
                    seen_state[st] = n + 1
                    keep.add((i, c["company_key"]))
            techs = set(c.get("tech_mw") or {}) | set(c.get("operating_tech_mw") or {})
            for tech in techs:
                n = seen_tech.get(tech, 0)
                if n < PITCH_TOP_PER_TECH:
                    seen_tech[tech] = n + 1
                    keep.add((i, c["company_key"]))

    for c in companies:
        for i in range(len(seller_keys)):
            if (i, c["company_key"]) not in keep:
                c["need"][i] = None
                c["need_bullets"][i] = None
                c["draft"][i] = None
                c["details"][i] = None
    return {
        "kept": len(keep), "recommended": recommended,
        "rule": "top %d nationally, top %d per state, top %d per technology"
                % (PITCH_TOP_GLOBAL, PITCH_TOP_PER_STATE, PITCH_TOP_PER_TECH),
    }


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
    order = dataset["scoring"]["seller_order"]
    components = dataset["scoring"]["component_order"]
    for company in dataset["companies"]:
        for si, key in enumerate(order):
            weights = sellers[key]["weights"]
            total = 0.0
            weight_total = 0.0
            for ci, component in enumerate(components):
                weight = weights[component]
                total += company["sub"][si][ci] * weight
                weight_total += weight
            recomputed = round(total * 100.0 / weight_total, 1)
            expected = company["scores"][si]
            if abs(recomputed - expected) > 0.001:
                raise AssertionError(
                    "score drift for %s / %s: page math %.2f vs python %.2f"
                    % (company["company"], key, recomputed, expected)
                )


def _inline(obj) -> str:
    """JSON for a <script> block: the one sequence that could end it early is escaped."""
    return json.dumps(obj, separators=(",", ":"),
                      ensure_ascii=False).replace("</", "<\\/")


def render_app(dataset: dict) -> str:
    """Write the published shell + companies.json, and the standalone single file."""
    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        template = fh.read()
    for marker in (DATA_MARKER, HEAD_MARKER):
        if marker not in template:
            raise RuntimeError("template.html is missing the %s marker" % marker)

    # The head is the dataset minus the company records: taxonomy, seller copy,
    # counts, coverage and limitations. Screen 1 reads nothing else.
    head = {k: v for k, v in dataset.items() if k != "companies"}

    # Two halves, in the same order, so the page can zip them back together by
    # position without shipping the company key twice.
    lean, detail = [], []
    for company in dataset["companies"]:
        lean.append({k: v for k, v in company.items() if k not in DETAIL_FIELDS})
        detail.append({k: company[k] for k in DETAIL_FIELDS if k in company})
    with open(APP_DATA_PATH, "w", encoding="utf-8") as fh:
        json.dump(lean, fh, separators=(",", ":"))
    with open(APP_DETAIL_PATH, "w", encoding="utf-8") as fh:
        json.dump(detail, fh, separators=(",", ":"))
    # The page joins the two halves by position and reads the company-page fields
    # only from the second. Both of those are assumptions worth failing the build
    # over: a leak would ship the prose twice, and a length mismatch would attach
    # one company's draft email to another company's name.
    if len(lean) != len(detail):
        raise RuntimeError("the two record halves disagree: %d lean vs %d detail"
                           % (len(lean), len(detail)))
    leaked = sorted({f for row in lean for f in DETAIL_FIELDS if f in row})
    if leaked:
        raise RuntimeError("companies.json still carries company-page field(s) %s"
                           % leaked)
    missing = sorted({f for row in detail for f in DETAIL_FIELDS if f not in row})
    if missing:
        raise RuntimeError("details.json is missing field(s) %s" % missing)
    # Every reader of a company-page field in the page has to be behind the
    # readiness flag, or it will print a blank for whoever opens a company while
    # the second file is still in flight.
    if "DETAILS_READY" not in template:
        raise RuntimeError("template.html does not gate the company-page half")
    # The primary interface shows only what it can serve: unsupported categories and
    # products are documented in COVERAGE.md, not rendered. A stray "card-off" would
    # mean someone re-added the old unsupported-category cards to screen 1.
    if "card-off" in template:
        raise RuntimeError("template.html still renders unsupported-category cards; "
                           "coverage limitations belong in COVERAGE.md, not screen 1")
    with open(APP_PATH, "w", encoding="utf-8") as fh:
        fh.write(template.replace(HEAD_MARKER, _inline(head)))

    standalone = template.replace(DATA_MARKER, _inline(dataset))
    start, end = standalone.find(PRELOAD_OPEN), standalone.find(PRELOAD_CLOSE)
    if start == -1 or end == -1:
        raise RuntimeError("template.html is missing the preload markers")
    standalone = standalone[:start] + standalone[end + len(PRELOAD_CLOSE):]
    with open(STANDALONE_PATH, "w", encoding="utf-8") as fh:
        fh.write(standalone)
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
        render_app(dataset)
        for path in (APP_PATH, APP_DATA_PATH, APP_DETAIL_PATH, STANDALONE_PATH):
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
