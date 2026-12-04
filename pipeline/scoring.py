"""
Sales Opportunity Signal Score, v2.

NAMING
    This is a signal score, not a probability of purchase. There is no procurement or
    conversion data in these sources to fit weights against, so every weight here is a
    documented judgement call, not a fitted parameter. The UI calls it an "opportunity
    signal" for that reason.

WHAT CHANGED FROM v1, AND WHY

    v1 scored companies directly from portfolio aggregates: total MW, project count,
    earliest COD, "something changed last month", technology mix. Half its weight sat
    on size and volume, which ranked the biggest developers rather than the most
    likely buyers, and its momentum component could not tell a signed interconnection
    agreement from a two-year schedule slip. Diffing four consecutive ERCOT reports
    showed that mattered: 274 commercial-operation dates slipped against 12 that moved
    earlier, so most of what v1 rewarded as momentum was projects falling behind.

    v2 scores every project first, then aggregates to the company, and every component
    is evaluated against what the seller actually sells. A company with 20 projects of
    which 2 are addressable is scored on those 2.

        Seller / ICP fit          25    Does this company need what I sell?
        Buying window             25    Is this the right time to approach them?
        Project viability         20    How credible is the planned project?
        Positive momentum         15    Is something meaningful happening recently?
        Opportunity size          10    How large could the opportunity be?
        Active relevant projects   5    Are there several openings in this account?

    Size drops from 50% of the score (scale + count in v1) to 15%, and what remains is
    measured over addressable megawatts rather than everything in the queue.

KEPT FROM v1
    Log scaling on counts and capacity, seller-specific re-weighting, a component
    breakdown the UI can show in full, and build-time verification that the page's
    arithmetic reproduces these numbers exactly.
"""

from __future__ import annotations

import datetime as dt
import math

# ------------------------------------------------------------------ base weights

# Must sum to 100.
BASE_WEIGHTS = {
    "icp_fit": 25,            # addressable share of the company's queue
    "buying_window": 25,      # is the procurement decision happening now
    "viability": 20,          # will the project actually get built
    "momentum": 15,           # net positive movement, month over month
    "size": 10,               # addressable megawatts
    "relevant_projects": 5,   # how many addressable openings in the account
}

COMPONENT_LABELS = {
    "icp_fit": "Seller / ICP fit",
    "buying_window": "Buying window",
    "viability": "Project viability",
    "momentum": "Positive momentum",
    "size": "Opportunity size",
    "relevant_projects": "Active relevant projects",
}

COMPONENT_QUESTIONS = {
    "icp_fit": "Does this company need what I sell?",
    "buying_window": "Is this the right time to approach them?",
    "viability": "How credible is the planned project?",
    "momentum": "Is something meaningful happening recently?",
    "size": "How large could the opportunity be?",
    "relevant_projects": "Are there several openings in this account?",
}

# Saturation points for log-scaled components: the value that earns full marks.
MW_SATURATION = 3000.0        # addressable MW, lower than v1's 5 GW since it is now
                              # measured over addressable capacity only
COUNT_SATURATION = 8          # addressable projects
MOMENTUM_SATURATION = 4.0     # positive event points in the history window

# The operating fleet needs its own saturations, and this is not a detail.
#
# A company's ERCOT queue and its operating fleet are differently shaped. Among the
# 1,232 companies in the queue, the median holds 1 project and the 99th percentile
# holds 6; the queue saturations above sit just past that, so full marks are rare and
# the component discriminates. Among the 1,788 companies in the national operating
# fleet the median holds 1 plant but the 99th percentile holds 79 and the largest
# holds 284.
#
# Scoring an operating fleet against COUNT_SATURATION = 8 therefore gave full marks
# to everything from 8 plants to 284 -- making the component that carries 35 of
# asset management's 100 points a constant across most of its own pool. That is the
# same failure the zeroed viability weight exists to avoid, and it was caught by
# reading the top of the list rather than by any assertion.
#
# Calibrated to roughly the 99th percentile of the class they score.
OPERATING_MW_SATURATION = 12000.0
OPERATING_COUNT_SATURATION = 40


def _blend(op_share: float, operating_value: float, queued_value: float) -> float:
    """
    Saturation for a pool that may hold both asset classes.

    A linear blend on the pool's own composition, so a wholly operating pool is
    scored on the operating scale, a wholly queued pool on the queue scale, and a
    mixed pool lands between the two without a discontinuity at the boundary.
    """
    op_share = _clamp(op_share)
    return op_share * operating_value + (1.0 - op_share) * queued_value

# A project counts as addressable to a seller when its technology multiplier clears
# this bar. Below it, the seller has nothing to sell into that project.
ADDRESSABLE_MIN_MULTIPLIER = 0.35

# Sub-scores are rounded to this precision before weighting, so the number the UI shows
# is the number the total was built from.
SUB_SCORE_PRECISION = 6


# ------------------------------------------------------------------- viability

# Viability answers "will this project actually get built". Berkeley Lab found that
# roughly three quarters of US interconnection capacity requested between 2000 and 2020
# had been withdrawn by the end of 2025, so queue presence on its own is weak evidence.
# We score the evidence ERCOT actually publishes per project.
VIABILITY_STAGE_WEIGHT = 0.50     # how far through ERCOT's study process
VIABILITY_IA_WEIGHT = 0.25        # a signed interconnection agreement
VIABILITY_PACE_WEIGHT = 0.25      # is it progressing at a normal pace for its vintage
MAX_STAGE_RANK = 4                # see normalize.queue_stage

# Schedule slippage, measured by diffing consecutive monthly reports.
DELAY_PENALTY_EACH = 0.12
DELAY_PENALTY_REPEATED = 0.08     # extra, once a project has slipped twice or more
DELAY_PENALTY_CAP = 0.35

# A project that ERCOT has approved for energization, synchronization or commercial
# operation is as close to built as this dataset gets.
COMMISSIONED_FLOOR = 0.95

# Queue vintage: a project still early in the process years after entering is a weaker
# prospect than a recent one at the same stage.
VINTAGE_FRESH_YEARS = 2.0
VINTAGE_STALE_YEARS = 7.0


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def _log_scale(value: float, saturation: float) -> float:
    """Diminishing-returns scaling of a positive value onto 0..1."""
    if value is None or value <= 0:
        return 0.0
    return min(1.0, math.log10(1.0 + value) / math.log10(1.0 + saturation))


def _vintage_score(inr: str, stage_rank: int, as_of: dt.date) -> float:
    """
    Score how reasonable a project's age is for the stage it has reached.

    ERCOT INRs start with a two-digit queue year ("23INR0483"). A 2019 project still in
    screening is a weaker prospect than a 2025 project at the same stage; a project that
    has reached FIS complete has earned its time, so the age penalty is halved.
    """
    try:
        year = 2000 + int(str(inr)[:2])
    except (ValueError, TypeError):
        return 0.6              # unknown vintage: neither rewarded nor punished
    age = as_of.year + (as_of.month - 1) / 12.0 - year
    if age <= VINTAGE_FRESH_YEARS:
        fresh = 1.0
    elif age >= VINTAGE_STALE_YEARS:
        fresh = 0.0
    else:
        fresh = 1.0 - (age - VINTAGE_FRESH_YEARS) / (VINTAGE_STALE_YEARS - VINTAGE_FRESH_YEARS)
    if stage_rank >= 3:
        fresh = fresh + (1.0 - fresh) * 0.5
    return _clamp(fresh)


def project_viability(project: dict, as_of: dt.date) -> dict:
    """
    Viability sub-score for one project, with the reasoning that produced it.

    Inputs all come from ERCOT: study stage, interconnection agreement, queue vintage,
    commissioning approvals, and schedule slippage measured across monthly reports.
    """
    stage_rank = project.get("stage_rank", 0)
    stage_norm = _clamp(stage_rank / float(MAX_STAGE_RANK))
    has_ia = 1.0 if project.get("has_ia") else 0.0
    pace = _vintage_score(project.get("inr", ""), stage_rank, as_of)

    value = (VIABILITY_STAGE_WEIGHT * stage_norm
             + VIABILITY_IA_WEIGHT * has_ia
             + VIABILITY_PACE_WEIGHT * pace)

    delay_count = project.get("delay_count", 0)
    penalty = 0.0
    if delay_count:
        penalty = DELAY_PENALTY_EACH * delay_count
        if delay_count >= 2:
            penalty += DELAY_PENALTY_REPEATED
        penalty = min(DELAY_PENALTY_CAP, penalty)
    value = _clamp(value - penalty)

    if project.get("commissioned"):
        value = max(value, COMMISSIONED_FLOOR)

    reasons = []
    reasons.append("%s (%d of %d study stages)" % (project.get("stage", "unknown"),
                                                   stage_rank, MAX_STAGE_RANK))
    if has_ia:
        reasons.append("interconnection agreement signed")
    if project.get("commissioned"):
        reasons.append("ERCOT commissioning approval")
    if delay_count == 1:
        reasons.append("COD slipped once in the report history")
    elif delay_count >= 2:
        reasons.append("COD slipped %d times, repeated delay" % delay_count)
    if pace < 0.4:
        reasons.append("long time in queue for its stage")

    return {"value": value, "reasons": reasons, "pace": round(pace, 3),
            "delay_count": delay_count, "penalty": round(penalty, 3)}


# ---------------------------------------------------------------- buying window

# When a seller's purchase decision happens, in months before the requested commercial
# operation date. Negative means after COD. (full_lo, full_hi, ramp_months): full marks
# inside the window, tapering over `ramp` months either side, with a small floor so a
# company never scores exactly zero on timing alone.
BUYING_WINDOWS = {
    # Transformers, switchgear and protection are ordered against a construction
    # calendar, and lead times have pushed the order earlier than the rest of the
    # electrical scope, so the window opens wide and early.
    "transformers": (12, 42, 18),
    # A planned standby installation is specified late, close to the building being
    # commissioned.
    "backup_generation": (0, 36, 18),
    "all": (0, 36, 18),
    "grid_software": (-12, 12, 18),
    "epc": (12, 30, 12),
    "storage_hardware": (9, 24, 12),
    "om": (-24, 6, 12),
    "interconnection": (30, 72, 18),
    # Profiles added with the national build. The three that see no queued project at
    # all (asset management, inspection, repair) are absent on purpose: their window
    # lives in OPERATING_WINDOWS and a queue window would never be consulted.
    "analytics": (-6, 24, 18),
    "solar_equipment": (9, 24, 12),
    "wind_equipment": (12, 30, 12),
    "generators": (12, 30, 12),
}
WINDOW_FLOOR = 0.05


def buying_window_score(months_to_cod, seller_key: str) -> dict:
    """How well a project's timing lines up with when this seller is actually bought."""
    low, high, ramp = BUYING_WINDOWS.get(seller_key, BUYING_WINDOWS["all"])
    if months_to_cod is None:
        return {"value": 0.0, "note": "no commercial operation date on file"}

    if low <= months_to_cod <= high:
        return {"value": 1.0,
                "note": "inside the %d-%d month buying window" % (low, high)}

    distance = low - months_to_cod if months_to_cod < low else months_to_cod - high
    value = max(WINDOW_FLOOR, 1.0 - distance / float(ramp))
    side = "past" if months_to_cod < low else "ahead of"
    return {"value": value,
            "note": "%.0f months %s the %d-%d month buying window"
                    % (distance, side, low, high)}


# An operating plant has no commercial operation date ahead of it, so "months to COD"
# says nothing about when it is bought. The timing signal for an asset that already
# runs is its age: equipment is maintained, inspected, refurbished and recontracted on
# a schedule measured in years since it came online.
#
# This is the one place where the new market genuinely needs different arithmetic, so
# it gets a second window function rather than a second scoring model. Everything else
# -- the six components, their weights, the action matrix -- is unchanged.
#
# (full_lo_years, full_hi_years, ramp_years), read as plant age.
OPERATING_WINDOWS = {
    "all": (0, 60, 10),
    "grid_software": (0, 30, 8),
    "om": (3, 40, 3),
    "asset_management": (1, 45, 2),
    "inspection": (4, 45, 4),
    "repair": (15, 65, 6),
    "analytics": (0, 35, 8),
    "generators": (20, 65, 8),
    # Standby engines run few hours a year, so they age by calendar rather than by
    # duty: replacement and overhaul decisions cluster from about ten years old.
    "backup_generation": (10, 35, 5),
}


def operating_window_score(age_years, seller_key: str) -> dict:
    """How well an operating plant's age lines up with when this seller is bought."""
    low, high, ramp = OPERATING_WINDOWS.get(seller_key, OPERATING_WINDOWS["all"])
    if age_years is None:
        return {"value": 0.0, "note": "no operating year on file"}

    if low <= age_years <= high:
        return {"value": 1.0,
                "note": "%d years old, inside the %d-%d year window"
                        % (age_years, low, high)}

    distance = low - age_years if age_years < low else age_years - high
    value = max(WINDOW_FLOOR, 1.0 - distance / float(ramp))
    side = "short of" if age_years < low else "beyond"
    return {"value": value,
            "note": "%d years old, %.0f years %s the %d-%d year window"
                    % (age_years, distance, side, low, high)}


# ------------------------------------------------------------------ seller ICP

# Technology multipliers: how much of a project in this technology is addressable to
# this seller. 1.0 means squarely in the ICP, 0 means nothing to sell.
BASE_TECH_MULTIPLIERS = {
    "Storage": 1.00, "Solar": 0.85, "Wind": 0.50, "Gas": 0.45,
    "Nuclear": 0.20, "Hydro": 0.20, "Coal": 0.10, "Oil": 0.10,
    "Biomass": 0.30, "Other": 0.30,
}

SELLER_PROFILES = {
    "all": {
        "label": "All signals (default)",
        "weights": {},
        "tech": {},
        "asset_states": ("queued", "operating"),
        "group": "all",
        "rationale": (
            "Balanced view with no seller assumption: fit, timing, viability, momentum "
            "and size weighted as published."
        ),
    },
    "grid_software": {
        "label": "Grid software",
        "group": "software",
        # Monitoring and SCADA are bought both for plants being built and for plants
        # already running, so this seller sees the whole universe.
        "asset_states": ("queued", "operating", "planned"),
        "excludes": "retiring_soon",
        "weights": {"icp_fit": 15, "buying_window": 25, "viability": 20,
                    "momentum": 20, "size": 5, "relevant_projects": 15},
        "tech": {"Storage": 1.00, "Solar": 0.90, "Wind": 0.85, "Gas": 0.75,
                 "Nuclear": 0.60, "Hydro": 0.60, "Other": 0.50},
        "rationale": (
            "Bought per portfolio and per seat, not per megawatt. Opportunity size "
            "drops to 5 and the count of addressable projects rises to 15, because an "
            "operator with eight small assets is a better software account than one "
            "with a single large plant. Almost every technology is addressable, so ICP "
            "fit does less work here than elsewhere."
        ),
    },
    "epc": {
        "label": "EPC services",
        "group": "construction",
        # You cannot build a plant that is already built.
        "asset_states": ("queued", "planned"),
        "weights": {"icp_fit": 20, "buying_window": 30, "viability": 25,
                    "momentum": 10, "size": 10, "relevant_projects": 5},
        "tech": {"Storage": 1.00, "Solar": 0.95, "Wind": 0.70, "Gas": 0.60,
                 "Nuclear": 0.10, "Hydro": 0.30},
        "rationale": (
            "Construction contracts are awarded on a calendar and only for projects "
            "that actually proceed. Buying window rises to 30 and viability to 25, the "
            "highest of any profile, so a near-term project with a signed "
            "interconnection agreement outranks a larger one that keeps slipping."
        ),
    },
    "storage_hardware": {
        "label": "Battery storage equipment",
        "group": "equipment",
        "asset_states": ("queued", "planned"),
        "weights": {"icp_fit": 35, "buying_window": 25, "viability": 20,
                    "momentum": 10, "size": 8, "relevant_projects": 2},
        "tech": {"Storage": 1.00, "Solar": 0.40, "Wind": 0.02, "Gas": 0.02,
                 "Nuclear": 0.0, "Hydro": 0.0, "Coal": 0.0, "Oil": 0.0,
                 "Biomass": 0.0, "Other": 0.05},
        "rationale": (
            "Only battery megawatts are addressable, so ICP fit carries the most "
            "weight of any component in any profile at 35. Solar keeps a partial "
            "multiplier because solar-plus-storage developers are real buyers; wind "
            "and gas fall below the addressability threshold and drop out entirely."
        ),
    },
    "om": {
        "label": "O&M services",
        "group": "om",
        # The category the national operating fleet changes most. Before this build an
        # O&M seller saw only projects approaching commercial operation in Texas; the
        # buyer of long-term operations and maintenance is overwhelmingly the owner of
        # a plant that is already running.
        "asset_states": ("queued", "operating", "planned"),
        "excludes": "retiring_soon",
        "weights": {"icp_fit": 20, "buying_window": 30, "viability": 25,
                    "momentum": 5, "size": 15, "relevant_projects": 5},
        "tech": {"Storage": 1.00, "Solar": 0.90, "Wind": 0.85, "Gas": 0.60,
                 "Nuclear": 0.20, "Hydro": 0.50},
        "rationale": (
            "O&M is contracted as a plant approaches and passes commercial operation, "
            "so the buying window runs from 24 months before COD to 6 months after and "
            "is weighted at 30. Queue momentum barely matters once an asset is being "
            "commissioned, so it falls to 5."
        ),
    },
    "interconnection": {
        "label": "Interconnection consulting",
        "group": "consulting",
        # Interconnection work happens before a project exists. An operating plant is
        # already connected, so it is not an opportunity here by definition.
        "asset_states": ("queued",),
        "weights": {"icp_fit": 10, "buying_window": 35, "viability": 10,
                    "momentum": 30, "size": 5, "relevant_projects": 10},
        "tech": {"Storage": 0.95, "Solar": 0.95, "Wind": 0.90, "Gas": 0.85,
                 "Nuclear": 0.70, "Hydro": 0.70, "Other": 0.70},
        "rationale": (
            "The work happens while a project is still in study, so the window sits at "
            "30-72 months before COD and momentum rises to 30. Viability drops to 10 "
            "on purpose: a struggling project needs this help most, and a project "
            "already holding an interconnection agreement has passed the buying window."
        ),
    },
    # ------------------------------------------------------------------------
    # Activated by the national operating fleet.
    #
    # Each of these is a category the brief asked for, kept only because EIA-860M
    # carries a signal that actually discriminates between accounts: plant age, plant
    # count, capacity and technology. None of them invents a signal the data does not
    # hold.
    #
    # Two components are deliberately zeroed for the operating-only profiles:
    #
    #   viability  An operating plant is built. The component would be the constant
    #              1.0 for every account, which adds the same number to everyone's
    #              score and discriminates between nobody -- while making the totals
    #              incomparable with the queue profiles. Zero is the honest weight.
    #   momentum   This build holds a single EIA snapshot, so there is no
    #              month-over-month movement for an operating plant to show. Rather
    #              than borrow the queue's momentum, which belongs to different
    #              assets, these profiles score it at zero and say so.
    #
    # Both become scoreable once a second EIA snapshot is retained, which is the
    # intelligence-feed phase.
    # ------------------------------------------------------------------------
    "asset_management": {
        "label": "Asset management software",
        "group": "software",
        "asset_states": ("operating",),
        "excludes": "retiring_soon",
        "weights": {"icp_fit": 20, "buying_window": 20, "viability": 0,
                    "momentum": 0, "size": 25, "relevant_projects": 35},
        "tech": {"Storage": 1.00, "Solar": 0.95, "Wind": 0.95, "Gas": 0.90,
                 "Nuclear": 0.85, "Hydro": 0.85, "Coal": 0.80, "Oil": 0.60,
                 "Biomass": 0.80, "Other": 0.70},
        "rationale": (
            "Bought per site and per portfolio, so the count of operating plants "
            "carries the most weight of any component in any profile at 35, and "
            "capacity 25. An owner running forty small plants is a better account "
            "than one running a single large one. Almost every technology needs asset "
            "management, so ICP fit does little work here."
        ),
    },
    "inspection": {
        "label": "Inspection and monitoring",
        "group": "om",
        "asset_states": ("operating",),
        "excludes": "retiring_soon",
        "weights": {"icp_fit": 25, "buying_window": 30, "viability": 0,
                    "momentum": 0, "size": 20, "relevant_projects": 25},
        "tech": {"Solar": 1.00, "Wind": 1.00, "Storage": 0.80, "Gas": 0.70,
                 "Hydro": 0.70, "Coal": 0.60, "Biomass": 0.60, "Nuclear": 0.50,
                 "Oil": 0.40, "Other": 0.50},
        "rationale": (
            "Solar and wind carry the full multiplier because modules and blades are "
            "inspected on a schedule and degrade visibly. The window opens at four "
            "years, once original workmanship warranties are behind the owner, and "
            "runs through the asset's working life."
        ),
    },
    "repair": {
        "label": "Equipment repair and refurbishment",
        "group": "om",
        "asset_states": ("operating",),
        "excludes": "retiring_soon",
        "weights": {"icp_fit": 20, "buying_window": 40, "viability": 0,
                    "momentum": 0, "size": 25, "relevant_projects": 15},
        "tech": {"Gas": 1.00, "Coal": 0.95, "Hydro": 0.90, "Wind": 0.85,
                 "Oil": 0.80, "Biomass": 0.80, "Nuclear": 0.60, "Solar": 0.50,
                 "Storage": 0.40, "Other": 0.60},
        "rationale": (
            "Age is the signal, so the buying window takes 40 -- the heaviest single "
            "component of any profile -- and opens at fifteen years. Thermal and "
            "rotating plant leads because it wears; batteries and modules are more "
            "often replaced than repaired."
        ),
    },
    "analytics": {
        "label": "Energy analytics and AI",
        "group": "software",
        "asset_states": ("queued", "operating", "planned"),
        "excludes": "retiring_soon",
        "weights": {"icp_fit": 15, "buying_window": 15, "viability": 10,
                    "momentum": 15, "size": 20, "relevant_projects": 25},
        "tech": {"Storage": 1.00, "Solar": 0.95, "Wind": 0.95, "Gas": 0.85,
                 "Nuclear": 0.70, "Hydro": 0.70, "Coal": 0.60, "Oil": 0.50,
                 "Biomass": 0.60, "Other": 0.60},
        "rationale": (
            "Sold against portfolio scale and data volume rather than a single asset, "
            "so plant count takes 25 and capacity 20. It is the one new profile that "
            "sees both asset classes equally: an owner building and running at the "
            "same time has the most to model."
        ),
    },
    "solar_equipment": {
        "label": "Solar equipment",
        "group": "equipment",
        "asset_states": ("queued", "planned"),
        "weights": {"icp_fit": 35, "buying_window": 25, "viability": 20,
                    "momentum": 10, "size": 8, "relevant_projects": 2},
        "tech": {"Solar": 1.00, "Storage": 0.30, "Wind": 0.02, "Gas": 0.0,
                 "Nuclear": 0.0, "Hydro": 0.0, "Coal": 0.0, "Oil": 0.0,
                 "Biomass": 0.0, "Other": 0.05},
        "rationale": (
            "The same architecture as battery storage equipment with the multipliers "
            "moved: only solar megawatts are addressable, so ICP fit carries 35. "
            "Storage sits just under the addressability threshold on purpose -- a "
            "standalone battery project buys no modules, even though many solar "
            "developers also build storage."
        ),
    },
    "wind_equipment": {
        "label": "Wind equipment",
        "group": "equipment",
        "asset_states": ("queued", "planned"),
        "weights": {"icp_fit": 35, "buying_window": 25, "viability": 20,
                    "momentum": 10, "size": 8, "relevant_projects": 2},
        "tech": {"Wind": 1.00, "Solar": 0.02, "Storage": 0.02, "Gas": 0.0,
                 "Nuclear": 0.0, "Hydro": 0.0, "Coal": 0.0, "Oil": 0.0,
                 "Biomass": 0.0, "Other": 0.05},
        "rationale": (
            "Only wind megawatts are addressable. The window opens earlier than solar "
            "or storage, at 12 to 30 months before commercial operation, because "
            "turbine orders carry the longest lead time of any major equipment "
            "package in the dataset."
        ),
    },
    "generators": {
        "label": "Generators and turbines",
        "group": "equipment",
        "asset_states": ("queued", "operating", "planned"),
        "weights": {"icp_fit": 30, "buying_window": 25, "viability": 15,
                    "momentum": 5, "size": 15, "relevant_projects": 10},
        "tech": {"Gas": 1.00, "Oil": 0.70, "Biomass": 0.50, "Coal": 0.40,
                 "Solar": 0.0, "Wind": 0.0, "Storage": 0.0, "Nuclear": 0.0,
                 "Hydro": 0.0, "Other": 0.10},
        "rationale": (
            "Two openings in one profile: new thermal projects in the queue 12 to 30 "
            "months out, and operating thermal plants past twenty years old where "
            "units are replaced rather than rebuilt. Coal keeps a partial multiplier "
            "because gas conversion is a real opportunity."
        ),
    },
    # ---- activated by reading EIA-860M's sector and prime-mover columns ----
    "backup_generation": {
        "label": "Backup and standby generation",
        "group": "grid_services",
        "asset_states": ("operating", "planned"),
        # The market is defined by who owns the machine, not by what it burns. A
        # reciprocating engine at a hospital is backup generation; the identical
        # engine at a merchant plant is a power station. `requires` carries that
        # distinction, which no technology multiplier can.
        "requires": "is_backup",
        "weights": {"icp_fit": 15, "buying_window": 30, "viability": 0,
                    "momentum": 0, "size": 20, "relevant_projects": 35},
        "tech": {"Gas": 1.00, "Oil": 1.00, "Other": 0.60, "Biomass": 0.50,
                 "Coal": 0.30, "Solar": 0.0, "Wind": 0.0, "Storage": 0.40,
                 "Nuclear": 0.0, "Hydro": 0.0},
        "rationale": (
            "Sold to facilities that already own standby plant, which is the only "
            "group this data can prove buys it: a commercial or industrial site with "
            "a reciprocating engine or combustion turbine on federal record. Count of "
            "sites carries 35 points and size 20, because a multi-site operator "
            "replaces engines on a rolling programme rather than once. Viability and "
            "momentum are zero for the same reason they are on every operating-only "
            "profile: the machine exists, and one EIA snapshot shows no movement."
        ),
    },
    "transformers": {
        "label": "Transformers and electrical equipment",
        "group": "equipment",
        # Bought while something is being built or rebuilt, never against a plant
        # that is simply running, so operating assets are not addressable here.
        "asset_states": ("queued", "planned"),
        "weights": {"icp_fit": 15, "buying_window": 35, "viability": 25,
                    "momentum": 10, "size": 10, "relevant_projects": 5},
        # Every generating project needs transformers, switchgear and protection,
        # so technology barely discriminates and ICP fit is weighted low.
        "tech": {"Gas": 1.00, "Solar": 0.95, "Wind": 0.95, "Storage": 0.95,
                 "Coal": 0.70, "Oil": 0.70, "Nuclear": 0.90, "Hydro": 0.85,
                 "Biomass": 0.80, "Other": 0.70},
        "rationale": (
            "Buying window carries 35 and viability 25, the same shape as EPC, "
            "because electrical equipment is ordered against a construction calendar "
            "and only for projects that actually proceed. Filed uprates and repowers "
            "at operating plants count here as well as new build: replacing a "
            "transformer is most of what a repower is."
        ),
    },
}


def resolve_profile(seller_key: str) -> dict:
    """Merge a seller profile over the base weights and technology multipliers."""
    profile = SELLER_PROFILES.get(seller_key) or SELLER_PROFILES["all"]
    weights = dict(BASE_WEIGHTS)
    weights.update(profile.get("weights") or {})
    multipliers = dict(BASE_TECH_MULTIPLIERS)
    multipliers.update(profile.get("tech") or {})
    return {
        "key": seller_key,
        "label": profile["label"],
        "group": profile.get("group", "all"),
        "weights": weights,
        "tech": multipliers,
        "window": BUYING_WINDOWS.get(seller_key, BUYING_WINDOWS["all"]),
        "operating_window": OPERATING_WINDOWS.get(seller_key),
        # Which asset classes this seller can sell into at all. This is what keeps a
        # storage-hardware seller from being shown a 1970s hydro plant and an
        # equipment-repair seller from being shown a project that does not exist yet.
        "asset_states": tuple(profile.get("asset_states", ("queued", "operating"))),
        # An optional extra test on the asset itself, for markets that technology
        # cannot describe. See score_project.
        "requires": profile.get("requires"),
        # The mirror of `requires`: a boolean on the asset that rules it out. Used
        # for filed retirements, which end a service opportunity and start an
        # equipment one, so each profile decides for itself.
        "excludes": profile.get("excludes"),
        "rationale": profile["rationale"],
    }


# --------------------------------------------------------------- project scoring

# Weights used to rank projects *within* an account, so the UI can name the one project
# that creates the opportunity. This is a ranking aid, not the company score.
PROJECT_RANK_WEIGHTS = {"icp": 0.30, "window": 0.30, "viability": 0.25, "momentum": 0.15}


def score_project(project: dict, seller_key: str) -> dict:
    """
    Score one project for one seller.

    `project` must already carry the seller-independent fields that profiles.py
    computes: months_to_cod, viability, momentum_positive, momentum_negative, tech.
    """
    seller = resolve_profile(seller_key)
    multiplier = seller["tech"].get(project["tech"], seller["tech"].get("Other", 0.3))

    # The one place the two asset classes diverge. A queued project is timed by the
    # months left before commercial operation; a plant that already runs is timed by
    # its age. Everything after this line is identical for both.
    asset_state = project.get("asset_state", "queued")
    if asset_state == "operating":
        window = operating_window_score(project.get("age_years"), seller_key)
    else:
        window = buying_window_score(project.get("months_to_cod"), seller_key)
    viability = project.get("viability", 0.0)
    momentum = _clamp(project.get("momentum_positive", 0.0) / MOMENTUM_SATURATION)

    rank_score = (PROJECT_RANK_WEIGHTS["icp"] * multiplier
                  + PROJECT_RANK_WEIGHTS["window"] * window["value"]
                  + PROJECT_RANK_WEIGHTS["viability"] * viability
                  + PROJECT_RANK_WEIGHTS["momentum"] * momentum)

    return {
        "inr": project["inr"],
        "asset_state": asset_state,
        "multiplier": multiplier,
        # Two independent tests. The technology has to be something this seller sells
        # into, and the asset class has to be one this seller sells to at all. An
        # equipment-repair seller and an EPC seller can both look at a gas plant and
        # only one of them has an opportunity.
        # Two independent tests, plus one optional third. Some markets are not
        # defined by technology at all: backup generation is an engine owned by a
        # facility, and the technology bucket reads "Gas" whether the owner is a
        # hospital or a merchant power plant. `requires` names a boolean the asset
        # itself must carry, so that market can be targeted without pretending a
        # technology multiplier describes it.
        "addressable": (multiplier >= ADDRESSABLE_MIN_MULTIPLIER
                        and asset_state in seller["asset_states"]
                        and (not seller.get("requires")
                             or bool(project.get(seller["requires"])))
                        and not (seller.get("excludes")
                                 and project.get(seller["excludes"]))),
        "window": window["value"],
        "window_note": window["note"],
        "viability": viability,
        "momentum": momentum,
        "rank_score": round(rank_score * 100, 1),
    }


# --------------------------------------------------------------- company scoring

# One outstanding project should carry an account even when the rest of the portfolio
# is quiet, but a company where everything is well-timed is a better account than one
# with a single lucky project. The buying-window component blends the two.
WINDOW_BEST_SHARE = 0.60
WINDOW_PORTFOLIO_SHARE = 0.40

# Negative momentum (slipping dates, shrinking capacity) subtracts from the positive
# total rather than being ignored, up to this cap.
MOMENTUM_NEGATIVE_DIVISOR = 8.0
MOMENTUM_NEGATIVE_CAP = 0.40


def score_company(profile_row: dict, seller_key: str) -> dict:
    """
    Score one company for one seller, from its already-scored projects.

    Returns {score, components, addressable_mw, addressable_projects, driver}, where
    driver is the single project that best explains the opportunity.
    """
    seller = resolve_profile(seller_key)
    weights = seller["weights"]
    projects = profile_row["projects"]

    scored = [score_project(p, seller_key) for p in projects]
    by_inr = {s["inr"]: s for s in scored}

    # ICP fit asks "what share of the assets of the kind I sell into is addressable",
    # so the denominator is this seller's own universe, not everything the company
    # owns. Without this, a utility with 20 GW of operating plant and one queued
    # battery would score near zero for a storage-hardware seller purely for being
    # large -- and the five original profiles would have changed meaning the moment a
    # second asset class entered the list.
    # The ICP denominator has to use the same test as addressability, or a seller's
    # "share of portfolio addressable" is measured against assets it could never
    # sell into and reads far worse than it is.
    universe = [p for p in projects
                if p.get("asset_state", "queued") in seller["asset_states"]
                and (not seller.get("requires") or bool(p.get(seller["requires"])))
                and not (seller.get("excludes") and p.get(seller["excludes"]))]
    paired = [(p, by_inr[p["inr"]]) for p in universe]

    total_mw = sum(p["capacity_mw"] for p in universe) or 1.0
    addressable = [(p, s) for p, s in paired if s["addressable"]]
    addressable_mw = sum(p["capacity_mw"] for p, _ in addressable)

    # 1. ICP fit: the share of this company's queued capacity the seller can address.
    icp = sum(p["capacity_mw"] * s["multiplier"] for p, s in paired) / total_mw

    # Everything below is measured over addressable projects only. A company with
    # twenty projects of which two are addressable is scored on those two.
    pool = addressable or []
    pool_mw = addressable_mw or 0.0

    if pool:
        best_window = max(s["window"] for _, s in pool)
        mean_window = sum(p["capacity_mw"] * s["window"] for p, s in pool) / pool_mw
        window = WINDOW_BEST_SHARE * best_window + WINDOW_PORTFOLIO_SHARE * mean_window
        viability = sum(p["capacity_mw"] * s["viability"] for p, s in pool) / pool_mw
        positive = sum(p.get("momentum_positive", 0.0) for p, _ in pool)
        negative = sum(p.get("momentum_negative", 0.0) for p, _ in pool)
    else:
        # Nothing addressable: the seller has no opening here, and the score should say so.
        best_window = mean_window = window = viability = 0.0
        positive = negative = 0.0

    momentum = _clamp(
        _log_scale(positive, MOMENTUM_SATURATION)
        - min(MOMENTUM_NEGATIVE_CAP, negative / MOMENTUM_NEGATIVE_DIVISOR)
    )

    # Scale against whichever asset class this pool is actually made of.
    op_mw = sum(p["capacity_mw"] for p, _ in pool
                if p.get("asset_state") == "operating")
    op_n = sum(1 for p, _ in pool if p.get("asset_state") == "operating")
    mw_sat = _blend(op_mw / (pool_mw or 1.0),
                    OPERATING_MW_SATURATION, MW_SATURATION)
    count_sat = _blend(op_n / float(len(pool) or 1),
                       OPERATING_COUNT_SATURATION, COUNT_SATURATION)

    size = _log_scale(pool_mw, mw_sat)
    relevant = _log_scale(len(pool), count_sat)

    # The driving project: the highest-ranked addressable project, which is what a
    # seller actually opens the conversation about.
    driver = None
    if pool:
        best_project, best_score = max(pool, key=lambda ps: ps[1]["rank_score"])
        driver = {
            "inr": best_project["inr"],
            "project_name": best_project["project_name"],
            "tech": best_project["tech"],
            "capacity_mw": best_project["capacity_mw"],
            "county": best_project["county"],
            # Geography and asset class travel with the driver so the generated copy
            # can say "operates" or "is building" correctly, and can name the state on
            # a dataset that is no longer one state wide.
            "state": best_project.get("state", ""),
            "asset_state": best_project.get("asset_state", "queued"),
            "age_years": best_project.get("age_years"),
            "operating_year": best_project.get("operating_year"),
            "cod": best_project["cod"],
            "stage": best_project["stage"],
            "rank_score": best_score["rank_score"],
            "window_note": best_score["window_note"],
            "viability": round(best_score["viability"], 3),
        }

    raw = {
        "icp_fit": {
            "sub": icp,
            "detail": "%.0f%% of %s MW addressable (%d of %d %s)"
                      % (icp * 100, _fmt(total_mw), len(pool), len(universe),
                         _asset_noun(seller["asset_states"], len(universe))),
            "basis": "capacity-weighted technology multipliers; addressable at >= %.2f"
                     % ADDRESSABLE_MIN_MULTIPLIER,
        },
        "buying_window": {
            "sub": window,
            "detail": (driver["window_note"] if driver else "nothing addressable to sell into"),
            "basis": "%d%% best addressable asset + %d%% capacity-weighted portfolio; %s"
                     % (WINDOW_BEST_SHARE * 100, WINDOW_PORTFOLIO_SHARE * 100,
                        _window_basis(seller)),
        },
        "viability": {
            "sub": viability,
            "detail": "%.2f average across addressable projects" % viability,
            "basis": "stage %d%% + signed IA %d%% + queue pace %d%%, less delay penalties"
                     % (VIABILITY_STAGE_WEIGHT * 100, VIABILITY_IA_WEIGHT * 100,
                        VIABILITY_PACE_WEIGHT * 100),
        },
        "momentum": {
            "sub": momentum,
            "detail": "%.1f positive vs %.1f negative event points" % (positive, negative),
            "basis": "log scale, %.0f positive points = full marks; negatives subtract "
                     "up to %.2f" % (MOMENTUM_SATURATION, MOMENTUM_NEGATIVE_CAP),
        },
        "size": {
            "sub": size,
            "detail": "%s MW addressable" % _fmt(pool_mw),
            "basis": "log scale, %s MW = full marks" % _fmt(mw_sat),
        },
        "relevant_projects": {
            "sub": relevant,
            "detail": "%d addressable %s"
                      % (len(pool), _asset_noun(seller["asset_states"], len(pool))),
            "basis": "log scale, %d %s = full marks"
                     % (round(count_sat),
                        _asset_noun(seller["asset_states"], 2)),
        },
    }

    components = []
    total = 0.0
    for name, weight in weights.items():
        sub = round(raw[name]["sub"], SUB_SCORE_PRECISION)
        points = sub * weight
        total += points
        components.append({
            "name": name,
            "label": COMPONENT_LABELS[name],
            "question": COMPONENT_QUESTIONS[name],
            "weight": weight,
            "sub_score": sub,
            "points": round(points, 2),
            "detail": raw[name]["detail"],
            "basis": raw[name]["basis"],
        })

    weight_total = sum(weights.values()) or 100
    score = round(total * 100.0 / weight_total, 1)
    components.sort(key=lambda c: -c["points"])

    return {
        "score": score,
        "components": components,
        "seller": seller["key"],
        "seller_label": seller["label"],
        "rationale": seller["rationale"],
        "addressable_mw": round(pool_mw, 1),
        "addressable_projects": len(pool),
        "driver": driver,
        "project_scores": {s["inr"]: s for s in scored},
    }


# ------------------------------------------------------------- data confidence

# How much to trust one company's recommendation, given what the pipeline could
# actually verify. Surfaced as a High / Medium / Low badge next to the score.
# Most of this weight sits on what we know about the specific account, not on the
# pipeline's own health. Data freshness is identical for every company in a given
# build, so weighting it heavily would just move every company up or down together and
# tell a seller nothing about which recommendation to trust.
CONFIDENCE_WEIGHTS = {
    "identified_parent": 0.30,   # resolved to a named parent, not a bare SPV
    "corroborated": 0.20,        # more than one asset pointing the same way
    "fleet": 0.20,               # matched to a real operating fleet
    "source_live": 0.17,         # live pull rather than the bundled snapshot
    "record": 0.13,              # corroborating record over time
}


def data_confidence(profile_row: dict, ercot_live: bool, eia_live: bool,
                    transitions: int) -> dict:
    """
    Confidence 0..1 plus a label and the reasons behind it.

    Source-aware, because the two asset classes are evidenced differently. Before the
    national build every company came from the ERCOT queue, so two of these five
    weights could safely name ERCOT. A company known only from EIA-860M has no queue
    pull and no queue history, and would have been capped at 0.70 -- unable to reach
    High confidence no matter how strong the evidence. That would have been an
    artefact of the scoring, not a fact about the account: an operating plant on a
    federal filing, with a plant ID and an operating year, is stronger evidence that a
    company is real than four snapshots of a queue it has applied to.

    So each weight is awarded against whichever source actually backs the company, and
    the reason text says which one it was.
    """
    points = 0.0
    reasons = []

    has_queue = (profile_row.get("active_projects") or 0) > 0
    has_operating = (profile_row.get("operating_plants") or 0) > 0

    # 1. Was the source behind this company pulled live?
    if has_queue and has_operating:
        live, which = (ercot_live and eia_live), "ERCOT and EIA"
    elif has_queue:
        live, which = ercot_live, "ERCOT"
    else:
        live, which = eia_live, "EIA"
    if live:
        points += CONFIDENCE_WEIGHTS["source_live"]
        reasons.append("live %s pull" % which)
    else:
        reasons.append("bundled %s snapshot" % which)

    # 2. Corroborating record over time.
    if has_queue:
        share = min(1.0, transitions / 3.0)
        points += CONFIDENCE_WEIGHTS["record"] * share
        if transitions:
            reasons.append("%d month-over-month comparison%s"
                           % (transitions, "" if transitions == 1 else "s"))
        else:
            reasons.append("no report history, momentum unverified")
    else:
        # An operating plant is reported to EIA with a plant ID and the year it came
        # online. That is a stronger temporal record than a queue diff, so it earns
        # the weight in full -- and the reason names the year so a reader can see why.
        points += CONFIDENCE_WEIGHTS["record"]
        year = profile_row.get("oldest_plant_year")
        reasons.append("operating capacity on federal record%s"
                       % (" since %d" % year if year else ""))

    # 3. Matched to a real operating fleet.
    if profile_row.get("fleet_matched") and eia_live:
        points += CONFIDENCE_WEIGHTS["fleet"]
        reasons.append("matched to EIA operating fleet")
    elif profile_row.get("fleet_matched"):
        points += CONFIDENCE_WEIGHTS["fleet"] * 0.25
        reasons.append("fleet match is sample data")
    else:
        reasons.append("no EIA fleet match")

    # 4. Resolved to a company a seller can actually call, rather than a bare
    #    single-purpose entity with no discoverable parent.
    #
    #    The brand-prefix and known-subsidiary tests were written for ERCOT, where the
    #    interconnecting entity is almost always an SPV. EIA reports the operating
    #    entity, which is usually a real business -- and a company running several
    #    plants under one name across several sites is evidence of that, not a guess.
    #    Without this an operator of 85 plants in 16 states was capped at Medium
    #    confidence purely because its name matched no prefix in our list.
    rules = profile_row.get("rollup_rules") or []
    plants = profile_row.get("operating_plants") or 0
    counties = len(profile_row.get("counties") or [])
    if any(r.startswith("brand prefix") or r.startswith("known subsidiary") for r in rules):
        points += CONFIDENCE_WEIGHTS["identified_parent"]
        reasons.append("resolved to a named parent company")
    elif plants >= 3 and counties >= 2:
        points += CONFIDENCE_WEIGHTS["identified_parent"]
        reasons.append("operates %d plants across %d counties under one name"
                       % (plants, counties))
    else:
        reasons.append("single-purpose entity, parent not identified")

    # 5. More than one asset pointing the same way, of either class.
    assets = (profile_row.get("active_projects") or 0) + \
             (profile_row.get("operating_plants") or 0)
    if assets >= 2:
        points += CONFIDENCE_WEIGHTS["corroborated"]
        reasons.append("%d assets corroborate" % assets)

    value = round(_clamp(points), 3)
    label = "High" if value >= 0.75 else "Medium" if value >= 0.50 else "Low"
    return {"value": value, "label": label, "reasons": reasons}


# ------------------------------------------------------- recommended action

# The opportunity signal and the confidence score measure different things and are
# deliberately kept separate: one asks "how good is this opportunity", the other asks
# "how much do we actually know about this account". Blending them into one number
# would hide which of the two is weak, and those two weaknesses call for different
# work. Crossing them gives the action instead.
#
#                   confidence High        Medium               Low
#                   (>= 0.75)              (0.50 - 0.75)        (< 0.50)
#   signal >= 70    Prioritize outreach    Verify, then contact Research and enrich
#   signal >= 45    Monitor                Monitor              Deprioritize
#   signal <  45    Deprioritize           Deprioritize         Deprioritize
#
# The three cells across the top row are the point of this split. All three are strong
# opportunities; they differ only in how much groundwork stands between the seller and
# a credible first call:
#
#   outreach  nothing. Named parent, corroborating projects, fleet on record.
#   verify    one gap to close, usually an unconfirmed parent or no fleet match.
#             Ten minutes of checking, then call.
#   enrich    the account itself is unidentified: a single-purpose entity with no
#             discoverable parent. Real signal, but it is a prospecting task, not a
#             calling task.
#
# A strong signal we cannot attribute to a real company is not a bad lead. It is an
# unfinished one.
ACTION_SCORE_HIGH = 70.0
ACTION_SCORE_WATCH = 45.0
ACTION_CONFIDENCE_HIGH = 0.75
ACTION_CONFIDENCE_MEDIUM = 0.50

ACTIONS = {
    "outreach": {
        "label": "Prioritize outreach",
        "short": "Outreach",
        "description": "Strong opportunity on an account we can fully identify.",
        "next_step": "Contact this week, leading with the project named above.",
        "effort": "No groundwork needed.",
        "tone": "high",
    },
    "verify": {
        "label": "Verify, then contact",
        "short": "Verify",
        "description": "Strong opportunity, but one gap in what we know about the "
                       "account.",
        "next_step": "Confirm the parent company and operating fleet, then contact.",
        "effort": "Minutes of checking.",
        "tone": "mid",
    },
    "enrich": {
        "label": "Research and enrich",
        "short": "Enrich",
        "description": "Strong opportunity behind a single-purpose entity we cannot "
                       "attribute to a parent from ERCOT alone.",
        "next_step": "Resolve the owner and a decision-maker before any outreach.",
        "effort": "A prospecting task, not a calling task.",
        "tone": "info",
    },
    "monitor": {
        "label": "Monitor",
        "short": "Monitor",
        "description": "Real activity, but not yet in a buying window worth a call.",
        "next_step": "Re-check on the next monthly ERCOT report.",
        "effort": "Passive.",
        "tone": "neutral",
    },
    "deprioritize": {
        "label": "Deprioritize",
        "short": "Deprioritize",
        "description": "Little or nothing here that this seller can sell into, or too "
                       "little known to justify the work.",
        "next_step": "No action. Revisit only if the queue changes materially.",
        "effort": "None.",
        "tone": "low",
    },
}

ACTION_ORDER = ["outreach", "verify", "enrich", "monitor", "deprioritize"]


def recommend_action(score: float, confidence: float, addressable_projects: int) -> str:
    """
    Cross the opportunity signal with data confidence to get one recommended action.

    Returns an ACTIONS key. Both inputs stay visible and unmodified on the company:
    this is a reading of the two scores, not a third score.
    """
    # A seller with nothing addressable in the account has no action to take, whatever
    # the arithmetic says. This is the one override.
    if addressable_projects <= 0:
        return "deprioritize"

    if score >= ACTION_SCORE_HIGH:
        if confidence >= ACTION_CONFIDENCE_HIGH:
            return "outreach"
        if confidence >= ACTION_CONFIDENCE_MEDIUM:
            return "verify"
        return "enrich"

    if score >= ACTION_SCORE_WATCH and confidence >= ACTION_CONFIDENCE_MEDIUM:
        # Worth watching only if we know who it is. An unidentified entity with a
        # middling signal is not worth a seller's attention this month.
        return "monitor"

    return "deprioritize"


def _asset_noun(asset_states, count: int) -> str:
    """"projects", "operating plants", or "assets" -- whichever this seller sees."""
    plural = "" if count == 1 else "s"
    if asset_states == ("operating",):
        return "operating plant" + plural
    if asset_states == ("queued",):
        return "project" + plural
    return "asset" + plural


def _window_basis(seller: dict) -> str:
    """Describe the buying window(s) that actually apply to this seller."""
    parts = []
    if "queued" in seller["asset_states"]:
        low, high, _ = seller["window"]
        parts.append("queued: %d to %d months before COD" % (low, high))
    if "operating" in seller["asset_states"] and seller.get("operating_window"):
        low, high, _ = seller["operating_window"]
        parts.append("operating: %d to %d years old" % (low, high))
    return "; ".join(parts) or "no window defined"


def _fmt(value) -> str:
    if value is None:
        return "0"
    return "{:,.0f}".format(value)
