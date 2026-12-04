"""
Seller-facing copy: the sentences the dashboard shows but does not write.

The UI is a three-screen workflow (pick what you sell -> top 20 accounts -> one
company). Screens 2 and 3 need prose that is specific to one company and one seller:
a plain-language opportunity size, a short argument connecting that company's actual
projects to what the seller sells, and a draft opening message.

All of it is generated here, in the pipeline, from the company's own figures. The page
renders these strings and never assembles them, so there is exactly one place to audit
what the product claims about an account. Nothing here reads or changes a score: this
module is downstream of scoring and has no effect on ranking.

Every sentence is built from values the pipeline already computed. Where the data does
not support a claim, the sentence is left out rather than softened.
"""

import datetime as dt
import re

from . import scoring

# --------------------------------------------------------------- seller descriptions

# What each seller sells, in the seller's own words. Used on the first screen, where
# the only question is which of these the user is. Kept here rather than in scoring.py
# so that presentation copy never sits beside the weights.
SELLER_COPY = {
    # --- Software & Technology ---------------------------------------------
    "grid_software": {
        "card": "Monitoring, SCADA, and asset management platforms.",
        "sells": "grid software",
        "titles": ["VP of Operations", "Director of Asset Management",
                   "Head of Digital Systems"],
    },
    "asset_management": {
        "card": "Portfolio and work-order systems for operating fleets.",
        "sells": "asset management software",
        "titles": ["Director of Asset Management", "VP of Operations",
                   "Head of Fleet Performance"],
    },
    "analytics": {
        "card": "Performance analytics, forecasting, and AI models.",
        "sells": "energy analytics",
        "titles": ["Director of Analytics", "Head of Performance Engineering",
                   "VP of Digital"],
    },
    # --- Equipment & Hardware ----------------------------------------------
    "storage_hardware": {
        "card": "Battery systems, power conversion, and integration hardware.",
        "sells": "storage hardware",
        "titles": ["VP of Engineering", "Director of Procurement",
                   "Head of Storage Development"],
    },
    "solar_equipment": {
        "card": "Modules, trackers, inverters, and mounting systems.",
        "sells": "solar equipment",
        "titles": ["Director of Procurement", "VP of Engineering",
                   "Head of Solar Development"],
    },
    "wind_equipment": {
        "card": "Turbines, blades, towers, and drivetrain components.",
        "sells": "wind equipment",
        "titles": ["Director of Procurement", "VP of Engineering",
                   "Head of Wind Development"],
    },
    "generators": {
        "card": "Gas turbines, reciprocating engines, and generator sets.",
        "sells": "generators and turbines",
        "titles": ["VP of Engineering", "Director of Procurement",
                   "Plant Manager"],
    },
    "transformers": {
        "card": "Transformers, switchgear, and electrical balance of plant.",
        "sells": "transformers and electrical equipment",
        "titles": ["Director of Procurement", "VP of Engineering",
                   "Head of Electrical Design"],
    },
    # --- Energy & Grid Services ---------------------------------------------
    "backup_generation": {
        "card": "Standby generators and backup power for facilities.",
        "sells": "backup and standby generation",
        "titles": ["Director of Facilities", "Chief Engineer",
                   "Head of Plant Operations"],
    },
    # --- Engineering & Construction ----------------------------------------
    "epc": {
        "card": "Engineering, procurement, and construction delivery.",
        "sells": "EPC services",
        "titles": ["VP of Construction", "Director of Project Development",
                   "Head of Procurement"],
    },
    # --- Operations & Maintenance ------------------------------------------
    "om": {
        "card": "Long-term operations and maintenance of generating assets.",
        "sells": "O&M services",
        "titles": ["Director of Asset Management", "VP of Operations",
                   "O&M Manager"],
    },
    "inspection": {
        "card": "Drone, thermal, and condition-monitoring inspection.",
        "sells": "inspection and monitoring",
        "titles": ["O&M Manager", "Director of Asset Management",
                   "Head of Reliability"],
    },
    "repair": {
        "card": "Component repair, overhaul, and refurbishment.",
        "sells": "repair and refurbishment",
        "titles": ["Plant Manager", "Director of Maintenance",
                   "Head of Reliability"],
    },
    # --- Consulting & Advisory ---------------------------------------------
    "interconnection": {
        "card": "Interconnection studies, queue strategy, and grid compliance.",
        "sells": "interconnection consulting",
        "titles": ["Director of Interconnection", "VP of Development",
                   "Transmission Manager"],
    },
}

# The first screen asks one question, but twelve flat cards is not one question -- it
# is a list. So it asks the question in two steps: the broad business you are in, then
# the specific thing you sell. Groups are ordered by how much of the dataset they can
# actually act on, not alphabetically.
SELLER_GROUPS = [
    {
        "key": "software",
        "label": "Software & Technology",
        "blurb": "Platforms sold to owners and operators.",
        "sellers": ["grid_software", "asset_management", "analytics"],
    },
    {
        "key": "equipment",
        "label": "Equipment & Hardware",
        "blurb": "Physical plant sold into projects under development.",
        "sellers": ["storage_hardware", "solar_equipment", "wind_equipment",
                    "generators", "transformers"],
    },
    {
        "key": "om",
        "label": "Operations & Maintenance",
        "blurb": "Services sold against assets already running.",
        "sellers": ["om", "inspection", "repair"],
    },
    {
        "key": "construction",
        "label": "Engineering & Construction",
        "blurb": "Delivery of projects being built.",
        "sellers": ["epc"],
    },
    {
        "key": "grid_services",
        "label": "Energy & Grid Services",
        "blurb": "Sold to facilities that run energy assets of their own.",
        "sellers": ["backup_generation"],
    },
    {
        "key": "consulting",
        "label": "Consulting & Advisory",
        "blurb": "Advisory work on projects moving through approval.",
        "sellers": ["interconnection"],
    },
]

# Categories the brief asked for that this build does NOT support, and the specific
# data that is missing in each case. They are shown on the first screen, visibly
# inactive, with the reason -- because a seller who finds their own category listed as
# unsupported learns something true, while one who finds a confident list of accounts
# generated from data that cannot carry it learns something false.
#
# Three of these are not missing data but missing *distinction*: electrical
# engineering, infrastructure construction and energy strategy are all real
# categories, and this dataset cannot tell their accounts apart from EPC's. Shipping
# them would mean three more labels over one account list.
UNSUPPORTED_SELLERS = [
    {"group": "software", "label": "Cybersecurity",
     "why": "No source carries a security posture, incident or compliance deadline."},
    {"group": "software", "label": "Energy management systems",
     "why": "The buyer is a building or facility owner, absent from generation data."},
    {"group": "construction", "label": "Electrical engineering",
     "why": "Indistinguishable from EPC in this data: same accounts, same timing, no "
            "signal that separates them."},
    {"group": "construction", "label": "Infrastructure construction",
     "why": "Indistinguishable from EPC in this data."},
    {"group": "consulting", "label": "Energy strategy",
     "why": "Indistinguishable from EPC and interconnection accounts in this data."},
    {"group": "consulting", "label": "Regulatory consulting",
     "why": "FERC filings are unstructured prose; no reliable company-to-need mapping."},
    {"group": "consulting", "label": "Environmental consulting",
     "why": "Needs permitting and environmental review status; not ingested."},
    {"group": "grid_services", "label": "Virtual power plants",
     "why": "We can see distributed assets at named facilities, but no public source "
            "says which are enrolled in an aggregation. Owning a battery is not the "
            "same as selling its flexibility, and we will not infer one from the "
            "other."},
    {"group": "grid_services", "label": "Demand response",
     "why": "Enrolment is not observable: EIA-861 reports per utility and never names "
            "a customer, and ISO registrations stop at the aggregator rather than the "
            "participating site."},
    {"group": "grid_services", "label": "Microgrids",
     "why": "The facilities are now in the data, but EIA does not say whether a site "
            "can island from the grid, which is what makes it a microgrid. That flag "
            "needs the DOE onsite-energy database, which is not yet integrated."},
    {"group": "grid_services", "label": "Energy trading & optimization",
     "why": "Needs market price, settlement and position data; none ingested."},
    {"group": "efficiency", "label": "Energy audits",
     "why": "The buyer is now partly visible -- commercial and industrial sites that "
            "own generation -- but every source here measures generation, not "
            "consumption, and an audit is sold against how much energy a building "
            "wastes."},
    {"group": "efficiency", "label": "C&I energy efficiency",
     "why": "Same gap: no load, consumption or floor-area data is integrated, so "
            "there is nothing to rank one facility above another on."},
    {"group": "efficiency", "label": "Carbon management",
     "why": "Needs emissions commitments or inventories; not in generation datasets."},
]

# Groups that exist in the taxonomy but have no supported subcategory at all. Named so
# the first screen can show them rather than quietly omit them.
#
# Finance & Insurance is deliberately absent from the taxonomy entirely, not listed
# here as unsupported: it was removed from the product's scope, which is a different
# statement from "we lack the data for it". Nothing on screen should imply we intend
# to serve it later.
UNSUPPORTED_GROUPS = [
    {"key": "efficiency", "label": "Energy Efficiency & Sustainability",
     "blurb": "The buyer is a commercial or industrial facility, not a generator."},
]

# Flat order, derived from the groups so the two can never disagree.
SELLER_CARD_ORDER = [k for g in SELLER_GROUPS for k in g["sellers"]]


def _mw(value: float) -> str:
    """Megawatts, rounded the way a seller would say them out loud."""
    if value >= 1000:
        return "{:,.0f} MW".format(value)
    if value >= 100:
        return "{:,.0f} MW".format(value)
    return "{:,.1f} MW".format(value).replace(".0 MW", " MW")


# Nouns whose plural is not formed by adding "s". Without this the generated copy
# read "the work spans 54 countys".
_PLURALS = {"county": "counties", "facility": "facilities", "company": "companies"}


def _count(n: int, noun: str) -> str:
    if n == 1:
        return "%d %s" % (n, noun)
    return "%d %s" % (n, _PLURALS.get(noun, noun + "s"))


def _quarter(iso_date: str) -> str:
    d = dt.date.fromisoformat(iso_date)
    return "Q%d %d" % ((d.month - 1) // 3 + 1, d.year)


def _classes(pool: list) -> dict:
    """How many of these rows are operating plants and how many are queued projects."""
    op = sum(1 for p in pool if p.get("asset_state") == "operating")
    return {"operating": op, "queued": len(pool) - op, "total": len(pool)}


def _asset_word(pool: list, count: int) -> str:
    """Name the rows for what they are: plants, projects, or a mix."""
    c = _classes(pool)
    plural = "" if count == 1 else "s"
    if c["total"] and c["operating"] == c["total"]:
        return "operating plant" + plural
    if c["total"] and c["queued"] == c["total"]:
        return "project" + plural
    return "asset" + plural


def _state_list(pool: list, limit: int = 3) -> str:
    """Name the states this work sits in, or count them once there are too many."""
    states = sorted({p.get("state") for p in pool if p.get("state")})
    if not states:
        return ""
    if len(states) == 1:
        return states[0]
    if len(states) <= limit:
        return ", ".join(states[:-1]) + " and " + states[-1]
    return "%d states" % len(states)


def size_phrase(scored: dict) -> str:
    """
    Relevant capacity in plain language: "820 MW across 4 projects", or
    "1,400 MW across 6 operating plants".

    Capacity, not revenue: megawatts say how much plant there is, and what that is
    worth depends entirely on what the reader sells.

    Measured over addressable rows only, so it answers "how much of this is mine"
    rather than "how big is this company". The noun changes with the asset class,
    because "4 projects" and "4 operating plants" are different opportunities and a
    seller should never have to guess which one the number refers to.
    """
    mw = scored.get("addressable_mw", 0.0)
    count = scored.get("addressable_projects", 0)
    pool = scored.get("addressable_list") or []
    if not count:
        return "nothing addressable"
    if count == 1:
        return "%s, one %s" % (_mw(mw), _asset_word(pool, 1))

    c = _classes(pool)
    phrase = "%s across %d %s" % (_mw(mw), count, _asset_word(pool, count))
    if c["operating"] and c["queued"]:
        # A mixed pool is two different conversations. Say so rather than hiding it
        # behind a single total.
        phrase += " (%d operating, %d in development)" % (c["operating"], c["queued"])
    return phrase


def _window_split(projects: list, seller: str) -> dict:
    """
    Where these rows sit relative to this seller's buying window.

    Dispatches per row on asset class: a queued project is measured in months before
    commercial operation, an operating plant in years of age. Both come from
    scoring.py, so the sentence describes exactly what the buying-window component
    scored. The ramp matters -- a project one month outside a window still scores
    above 0.9, and calling that "not a live deal" would understate the opportunity.
    """
    out = {"inside": 0, "approaching": 0, "far": 0}
    for p in projects:
        if p.get("asset_state") == "operating":
            bounds = scoring.OPERATING_WINDOWS.get(seller)
            value = p.get("age_years")
        else:
            bounds = scoring.BUYING_WINDOWS.get(seller)
            value = p.get("months_to_cod")
        if bounds is None or value is None:
            out["far"] += 1
            continue
        start, end, ramp = bounds
        if start <= value <= end:
            out["inside"] += 1
        elif (start - ramp) <= value < start or end < value <= (end + ramp):
            out["approaching"] += 1
        else:
            out["far"] += 1
    return out


def _operating_or_past(projects: list) -> int:
    return sum(1 for p in projects
               if p.get("asset_state") == "operating"
               or (p.get("months_to_cod") is not None and p["months_to_cod"] <= 0))


# What each seller's buying window actually is, as a plain noun phrase, per asset
# class. Written so the sentence reads as English rather than as a model description.
WINDOW_NOTES = {
    "grid_software": {
        "queued": "the window where monitoring, SCADA and asset management are "
                  "chosen rather than revisited",
        "operating": "the age at which an operating fleet replaces the monitoring "
                     "stack it started with",
    },
    "asset_management": {
        "operating": "the point where a portfolio is run on real systems rather than "
                     "on spreadsheets",
    },
    "analytics": {
        "queued": "the window where performance modelling is set up before the first "
                  "revenue month",
        "operating": "the age at which a fleet has enough operating history to be "
                     "worth modelling",
    },
    "storage_hardware": {
        "queued": "the window where cells, enclosures and power conversion are "
                  "specified and ordered",
    },
    "solar_equipment": {
        "queued": "the window where modules, trackers and inverters are specified "
                  "and ordered",
    },
    "wind_equipment": {
        "queued": "the window where turbine supply is contracted, the longest lead "
                  "time on the project",
    },
    "generators": {
        "queued": "the window where turbine and engine packages are ordered",
        "operating": "the age at which thermal units are replaced rather than rebuilt",
    },
    "epc": {
        "queued": "the window in which engineering and construction scope is awarded",
    },
    "om": {
        "queued": "the window where operations and maintenance is contracted rather "
                  "than deferred",
        "operating": "the age at which operations and maintenance contracts come up "
                     "for renewal",
    },
    "inspection": {
        "operating": "the age at which scheduled inspection and condition monitoring "
                     "begins in earnest",
    },
    "repair": {
        "operating": "the age at which major components are overhauled rather than "
                     "simply maintained",
    },
    "interconnection": {
        "queued": "the window where queue position, study scope and compliance work "
                  "are decided",
    },
}


def _window_note(seller: str, pool: list) -> str:
    """The window phrase for whichever asset class dominates this seller's pool."""
    notes = WINDOW_NOTES.get(seller, {})
    c = _classes(pool)
    key = "operating" if c["operating"] >= c["queued"] else "queued"
    return notes.get(key) or notes.get(
        "queued" if key == "operating" else "operating") or "their buying window"


def _lead_clause(driver: dict, as_of: dt.date) -> str:
    """The asset that creates the opportunity, named."""
    where = driver["county"] + " County"
    if driver.get("state"):
        where += ", " + driver["state"]

    if driver.get("asset_state") == "operating":
        clause = "%s, %s of %s in %s" % (
            driver["project_name"], _mw(driver["capacity_mw"]),
            driver["tech"].lower(), where)
        if driver.get("operating_year"):
            clause += ", running since %d" % driver["operating_year"]
        return clause

    clause = "%s, %s of %s in %s" % (
        driver["project_name"], _mw(driver["capacity_mw"]),
        driver["tech"].lower(), where)
    if driver.get("cod"):
        cod = dt.date.fromisoformat(driver["cod"])
        clause += (", now past its %s target" if cod <= as_of
                   else ", due online %s") % _quarter(driver["cod"])
    return clause


def build_need(profile: dict, scored: dict, seller: str, as_of: dt.date) -> str:
    """
    "Why they need what you sell": two or three sentences tying this company's own
    assets to this seller's product. Every number is theirs.
    """
    copy = SELLER_COPY.get(seller)
    if copy is None:
        return ""

    driver = scored.get("driver")
    addressable = scored.get("addressable_projects", 0)
    addressable_mw = scored.get("addressable_mw", 0.0)
    pool = scored.get("addressable_list") or []
    if not driver or not addressable:
        # Say which universe was searched, so "nothing here" is a finding rather than
        # a shrug. A repair seller looking at a pure development company and a storage
        # seller looking at a pure wind company are both empty for different reasons.
        held = []
        if profile.get("total_queue_mw"):
            held.append("%s in development" % _mw(profile["total_queue_mw"]))
        if profile.get("operating_mw"):
            held.append("%s operating" % _mw(profile["operating_mw"]))
        return ("Nothing in this company's %s matches %s. They are listed for "
                "coverage, not as an opportunity."
                % (" and ".join(held) or "portfolio", copy["sells"]))

    split = _window_split(pool, seller)
    in_window = split["inside"]
    classes = _classes(pool)
    stage_ready = sum(1 for p in pool if p.get("has_ia")
                      and p.get("asset_state") != "operating")
    tech_mw = {}
    for p in pool:
        tech_mw[p["tech"]] = tech_mw.get(p["tech"], 0.0) + p["capacity_mw"]
    ranked = sorted(tech_mw, key=tech_mw.get, reverse=True)
    counties = sorted({p["county"] for p in pool})
    where = _state_list(pool)

    # Name the portfolio's technology honestly. Calling a mixed portfolio by its
    # largest technology alone reads as a contradiction the moment the lead asset is a
    # different one, so name the top two whenever the first does not dominate.
    # The lead asset's own technology must appear in the label. Naming only the
    # largest technology produced "9,151 MW of wind capacity, led by San Luis Valley
    # Solar Ranch, 35 MW of solar" -- a sentence that contradicts itself one clause
    # later, because the driver is picked on timing and viability rather than size.
    driver_tech = (driver.get("tech") or "").lower()
    if not ranked:
        tech_label = ""
    elif len(ranked) == 1:
        tech_label = ranked[0].lower()
    elif tech_mw[ranked[0]] >= 0.8 * addressable_mw and ranked[0].lower() == driver_tech:
        tech_label = ranked[0].lower()
    else:
        pair = [ranked[0].lower()]
        if driver_tech and driver_tech != pair[0]:
            pair.append(driver_tech)
        elif len(ranked) > 1:
            pair.append(ranked[1].lower())
        tech_label = " and ".join(pair)

    # Sentence 1: what they hold that is relevant, in the right tense for its class.
    if classes["operating"] and not classes["queued"]:
        verb = "They operate %s of %s capacity" % (_mw(addressable_mw), tech_label)
    elif classes["queued"] and not classes["operating"]:
        verb = ("They are bringing %s of %s capacity through the interconnection queue"
                % (_mw(addressable_mw), tech_label))
    else:
        verb = ("They hold %s of %s capacity you can sell into, across %d operating "
                "plant%s and %d project%s in development"
                % (_mw(addressable_mw), tech_label,
                   classes["operating"], "" if classes["operating"] == 1 else "s",
                   classes["queued"], "" if classes["queued"] == 1 else "s"))
    if where:
        verb += " in " + where
    first = "%s, led by %s." % (verb, _lead_clause(driver, as_of))

    # Sentence 2: why this is their moment, counted over this seller's own window
    # rather than a window described from memory.
    note = _window_note(seller, pool)
    if in_window:
        second = "%s of them %s inside %s." % (
            "One" if in_window == 1 else str(in_window),
            "sits" if in_window == 1 else "sit", note)
    elif split["approaching"]:
        n = split["approaching"]
        second = ("%s of them %s within reach of %s \u2014 early enough to shape the "
                  "decision rather than respond to it."
                  % ("One" if n == 1 else str(n), "sits" if n == 1 else "sit", note))
    else:
        second = ("None of them are near %s yet, so this is a relationship to open "
                  "early rather than a live deal." % note)

    # Sentence 3: evidence that this is a real counterparty. Only where the data
    # carries it, and never stitched from a claim the pipeline cannot check.
    third = []
    if stage_ready:
        third.append("%s already %s a signed interconnection agreement"
                     % (_count(stage_ready, "project"),
                        "holds" if stage_ready == 1 else "hold"))
    if classes["operating"] and profile.get("oldest_plant_year"):
        third.append("their oldest running plant dates to %d"
                     % profile["oldest_plant_year"])
    if (profile.get("operating_plants") or 0) > classes["operating"]:
        third.append("they run %s in total"
                     % _count(profile["operating_plants"], "plant"))
    elif len(counties) > 1:
        third.append("the work spans %s" % _count(len(counties), "county"))

    # These clauses are unrelated facts with different subjects, so stringing three
    # of them into one comma list read as a run-on with a splice in it: "9 projects
    # already hold a signed interconnection agreement, their oldest running plant
    # dates to 1999, and the work spans 99 counties." Two to a sentence at most.
    sentence = first + " " + second
    while third:
        clause = " and ".join(third[:2])
        third = third[2:]
        sentence += " " + clause[0].upper() + clause[1:] + "."
    return sentence


def build_need_bullets(profile: dict, scored: dict, seller: str, as_of: dt.date) -> list:
    """
    The company page's "Why they need what you sell" as three short facts instead of
    a paragraph: headline capacity, strongest evidence, lead-project timing. Reads
    the same addressable pool and driver as build_need; nothing here is computed
    twice with different logic, only written shorter.
    """
    copy = SELLER_COPY.get(seller)
    driver = scored.get("driver")
    addressable = scored.get("addressable_projects", 0)
    addressable_mw = scored.get("addressable_mw", 0.0)
    pool = scored.get("addressable_list") or []
    if copy is None or not driver or not addressable:
        return []

    classes = _classes(pool)
    stage_ready = sum(1 for p in pool if p.get("has_ia")
                      and p.get("asset_state") != "operating")
    tech_mw = {}
    for p in pool:
        tech_mw[p["tech"]] = tech_mw.get(p["tech"], 0.0) + p["capacity_mw"]
    ranked = sorted(tech_mw, key=tech_mw.get, reverse=True)
    tech_label = ranked[0].lower() if ranked else ""
    counties = sorted({p["county"] for p in pool})

    bullets = []

    if classes["operating"] and not classes["queued"]:
        bullets.append("%s of %s operating" % (_mw(addressable_mw), tech_label))
    elif classes["queued"] and not classes["operating"]:
        bullets.append("%s of %s in the interconnection queue"
                       % (_mw(addressable_mw), tech_label))
    else:
        bullets.append("%s of %s across %s operating and %s in development"
                       % (_mw(addressable_mw), tech_label,
                          _count(classes["operating"], "plant"),
                          _count(classes["queued"], "project")))

    if stage_ready:
        bullets.append("%s %s a signed interconnection agreement"
                       % ("Both projects" if stage_ready == 2 and addressable == 2
                          else _count(stage_ready, "project"),
                          "hold" if stage_ready != 1 else "holds"))
    elif classes["operating"] and profile.get("oldest_plant_year"):
        bullets.append("Oldest running plant dates to %d" % profile["oldest_plant_year"])
    elif len(counties) > 1:
        bullets.append("Work spans %s" % _count(len(counties), "county"))

    if driver.get("asset_state") == "operating" and driver.get("operating_year"):
        age = driver.get("age_years")
        bullets.append("Lead asset online since %d%s" % (
            driver["operating_year"], " (%d yr)" % age if age else ""))
    elif driver.get("cod"):
        cod = dt.date.fromisoformat(driver["cod"])
        if cod <= as_of:
            bullets.append("Lead project past its %s target" % _quarter(driver["cod"]))
        else:
            bullets.append("First unit due online %s" % _quarter(driver["cod"]))
    elif driver.get("planned_year"):
        bullets.append("Lead asset planned for %d" % driver["planned_year"])

    return bullets[:3]


# The one line in the draft that says what the seller does, per asset class.
DRAFT_MIDDLE = {
    "grid_software": {
        "queued": "We put monitoring and asset management in place for projects at "
                  "roughly this stage, so the data is running before the first "
                  "revenue month rather than after it.",
        "operating": "We replace monitoring and asset management stacks on fleets of "
                     "about this vintage, usually without taking units offline.",
    },
    "asset_management": {
        "operating": "We run portfolio and work-order systems for owners with "
                     "fleets of about this size, where the reporting has outgrown "
                     "spreadsheets.",
    },
    "analytics": {
        "queued": "We stand up performance modelling and forecasting before first "
                  "revenue, so the baseline exists from day one.",
        "operating": "We build performance and forecasting models on operating "
                     "history like yours, where there is enough data to be worth it.",
    },
    "storage_hardware": {
        "queued": "We supply battery systems and power conversion for projects at "
                  "this point in the queue, usually while the specification is "
                  "still open.",
    },
    "solar_equipment": {
        "queued": "We supply modules, trackers and inverters for projects at this "
                  "point, typically before the equipment package is locked.",
    },
    "wind_equipment": {
        "queued": "We supply turbines and major components for projects at this "
                  "stage, which is usually when supply has to be secured.",
    },
    "generators": {
        "queued": "We supply turbine and engine packages for thermal projects at "
                  "this stage, while the configuration is still open.",
        "operating": "We handle unit replacement and uprates on thermal plant of "
                     "about this age, where rebuilding is no longer the cheaper "
                     "option.",
    },
    "epc": {
        "queued": "We handle engineering and construction delivery for projects at "
                  "this stage, and this is typically when scope is being shaped.",
    },
    "om": {
        "queued": "We run long-term operations and maintenance for assets like this "
                  "one, including the handover from construction.",
        "operating": "We take over long-term operations and maintenance on plants of "
                     "about this age, which is usually when the first contract term "
                     "is up.",
    },
    "inspection": {
        "operating": "We run scheduled inspection and condition monitoring on assets "
                     "of about this age, where early detection is still worth more "
                     "than repair.",
    },
    "repair": {
        "operating": "We overhaul and refurbish major components on plant of about "
                     "this vintage, as an alternative to replacement.",
    },
    "interconnection": {
        "queued": "We work on interconnection studies and queue strategy for "
                  "projects at this point, where the cost and the schedule are "
                  "still movable.",
    },
}


def build_draft(profile: dict, scored: dict, seller: str, as_of: dt.date) -> str:
    """
    "What to say": a short opening message with one ask.

    Deliberately plain. It names the asset, says why that asset is the reason for the
    note, and asks for one thing. The seller's own company is a placeholder, since the
    pipeline has no idea who is using this.
    """
    copy = SELLER_COPY.get(seller)
    if copy is None:
        return ""

    driver = scored.get("driver")
    if not driver or not scored.get("addressable_projects"):
        return ("No addressable asset here, so there is nothing specific to open "
                "with. Better spent elsewhere.")

    addressable = scored.get("addressable_projects", 0)
    pool = scored.get("addressable_list") or []
    operating = driver.get("asset_state") == "operating"

    where = driver["county"] + " County"
    if driver.get("state"):
        where += ", " + driver["state"]
    asset = "%s of %s at %s" % (_mw(driver["capacity_mw"]),
                                driver["tech"].lower(), driver["project_name"])

    if operating:
        since = (", online since %d" % driver["operating_year"]
                 if driver.get("operating_year") else "")
        opener = ("Hi [name] \u2014 I saw %s operates %s in %s%s."
                  % (profile["company"], asset, where, since))
    else:
        cod = (", targeting %s" % _quarter(driver["cod"])) if driver.get("cod") else ""
        opener = ("Hi [name] \u2014 I saw %s is carrying %s through the "
                  "interconnection queue in %s%s."
                  % (profile["company"], asset, where, cod))

    if addressable > 1:
        opener += (" It looks like one of %d %s I can see on your side."
                   % (addressable, _asset_word(pool, addressable)))

    middle_for = DRAFT_MIDDLE.get(seller, {})
    middle = (middle_for.get("operating" if operating else "queued")
              or middle_for.get("queued") or middle_for.get("operating") or "")

    ask = ("Worth a 15-minute call to see whether we are useful on %s? If someone "
           "else owns this, I am happy to be pointed their way."
           % driver["project_name"])

    return " ".join(x for x in (opener, middle, ask) if x)


def buyer_titles(seller: str) -> list:
    """The two or three roles most likely to own this purchase."""
    return list(SELLER_COPY.get(seller, {}).get("titles", []))


def first_sentence(text: str) -> str:
    """
    The first sentence of a generated paragraph.

    The workflow's account list asks one question per column, so "why now" gets one
    sentence. Splitting only before a capital letter keeps decimals such as
    "102.1 MW" and abbreviations from being read as sentence ends.
    """
    if not text:
        return ""
    parts = re.split(r"(?<=[a-z0-9\)])\.\s+(?=[A-Z])", text.strip(), maxsplit=1)
    head = parts[0].strip()
    return head if head.endswith(".") else head + "."
