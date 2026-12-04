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
    "grid_software": {
        "card": "Monitoring, SCADA, and asset management platforms.",
        "sells": "grid software",
        "titles": ["VP of Operations", "Director of Asset Management",
                   "Head of Digital Systems"],
    },
    "storage_hardware": {
        "card": "Battery systems, power conversion, and integration hardware.",
        "sells": "storage hardware",
        "titles": ["VP of Engineering", "Director of Procurement",
                   "Head of Storage Development"],
    },
    "epc": {
        "card": "Engineering, procurement, and construction delivery.",
        "sells": "EPC services",
        "titles": ["VP of Construction", "Director of Project Development",
                   "Head of Procurement"],
    },
    "om": {
        "card": "Long-term operations and maintenance of generating assets.",
        "sells": "O&M services",
        "titles": ["Director of Asset Management", "VP of Operations",
                   "O&M Manager"],
    },
    "interconnection": {
        "card": "Interconnection studies, queue strategy, and grid compliance.",
        "sells": "interconnection consulting",
        "titles": ["Director of Interconnection", "VP of Development",
                   "Transmission Manager"],
    },
}

# The order the cards appear in on the first screen.
SELLER_CARD_ORDER = ["grid_software", "storage_hardware", "epc", "om", "interconnection"]


def _mw(value: float) -> str:
    """Megawatts, rounded the way a seller would say them out loud."""
    if value >= 1000:
        return "{:,.0f} MW".format(value)
    if value >= 100:
        return "{:,.0f} MW".format(value)
    return "{:,.1f} MW".format(value).replace(".0 MW", " MW")


def _count(n: int, noun: str) -> str:
    return "%d %s%s" % (n, noun, "" if n == 1 else "s")


def _quarter(iso_date: str) -> str:
    d = dt.date.fromisoformat(iso_date)
    return "Q%d %d" % ((d.month - 1) // 3 + 1, d.year)


def size_phrase(scored: dict) -> str:
    """
    Relevant project capacity in plain language: "820 MW across 4 projects".

    Capacity, not revenue: megawatts say how much plant is being built, and what that
    is worth depends entirely on what the reader sells.

    Measured over addressable projects only, so it answers "how much of this is mine"
    rather than "how big is this company".
    """
    mw = scored.get("addressable_mw", 0.0)
    count = scored.get("addressable_projects", 0)
    if not count:
        return "nothing addressable"
    if count == 1:
        return "%s, one project" % _mw(mw)
    return "%s across %s" % (_mw(mw), _count(count, "project"))


def _window_split(projects: list, seller: str) -> dict:
    """
    Where these projects sit relative to this seller's buying window.

    The bounds and the ramp come from scoring.BUYING_WINDOWS, so the sentence
    describes exactly what the buying-window component scores. The ramp matters: a
    project one month outside a window still scores above 0.9, and calling that
    "not a live deal" would understate the opportunity to the seller reading it.
    """
    start, end, ramp = scoring.BUYING_WINDOWS[seller]
    out = {"inside": 0, "approaching": 0, "far": 0}
    for p in projects:
        m = p.get("months_to_cod")
        if m is None:
            out["far"] += 1
        elif start <= m <= end:
            out["inside"] += 1
        elif (start - ramp) <= m < start or end < m <= (end + ramp):
            out["approaching"] += 1
        else:
            out["far"] += 1
    return out


def _operating_or_past(projects: list) -> int:
    return sum(1 for p in projects
               if p.get("months_to_cod") is not None and p["months_to_cod"] <= 0)


def _lead_clause(driver: dict, as_of: dt.date) -> str:
    """The project that creates the opportunity, named."""
    clause = "%s, %s of %s in %s County" % (
        driver["project_name"], _mw(driver["capacity_mw"]),
        driver["tech"].lower(), driver["county"])
    if driver.get("cod"):
        cod = dt.date.fromisoformat(driver["cod"])
        clause += (", now past its %s target" if cod <= as_of
                   else ", due online %s") % _quarter(driver["cod"])
    return clause


def build_need(profile: dict, scored: dict, seller: str, as_of: dt.date) -> str:
    """
    "Why they need what you sell": two or three sentences tying this company's own
    projects to this seller's product. Every number is theirs.
    """
    copy = SELLER_COPY.get(seller)
    if copy is None:
        return ""

    driver = scored.get("driver")
    addressable = scored.get("addressable_projects", 0)
    addressable_mw = scored.get("addressable_mw", 0.0)
    pool = scored.get("addressable_list") or []
    if not driver or not addressable:
        return ("Nothing in this company's %s ERCOT queue matches %s. They are listed "
                "for coverage, not as an opportunity."
                % (_mw(profile["total_queue_mw"]), copy["sells"]))

    split = _window_split(pool, seller)
    in_window = split["inside"]
    operating = _operating_or_past(pool)
    stage_ready = sum(1 for p in pool if p.get("has_ia"))
    tech_mw = {}
    for p in pool:
        tech_mw[p["tech"]] = tech_mw.get(p["tech"], 0.0) + p["capacity_mw"]
    ranked = sorted(tech_mw, key=tech_mw.get, reverse=True)
    counties = sorted({p["county"] for p in pool})

    # Name the portfolio's technology honestly. Calling a mixed portfolio by its
    # largest technology alone reads as a contradiction the moment the lead project
    # is a different one, so name the top two whenever the first does not dominate.
    if not ranked:
        tech_label = ""
    elif len(ranked) == 1 or tech_mw[ranked[0]] >= 0.8 * addressable_mw:
        tech_label = ranked[0].lower()
    else:
        tech_label = "%s and %s" % (ranked[0].lower(), ranked[1].lower())

    # Sentence 1: what they are building that is relevant, led by the live project.
    first = "They are bringing %s of %s capacity through the ERCOT queue, led by %s." % (
        _mw(addressable_mw), tech_label, _lead_clause(driver, as_of))

    # Sentence 2: why this is their moment, counted over this seller's own buying
    # window rather than a window described from memory.
    window_note = {
        "grid_software": "the window where monitoring, SCADA and asset management "
                         "are chosen rather than revisited",
        "storage_hardware": "the window where cells, enclosures and power conversion "
                            "are specified and ordered",
        "epc": "the window in which engineering and construction scope is awarded",
        "om": "the window where operations and maintenance is contracted rather "
              "than deferred",
        "interconnection": "the window where queue position, study scope and "
                           "compliance work are decided",
    }[seller]
    if in_window:
        second = "%s of them %s inside %s." % (
            "One" if in_window == 1 else str(in_window),
            "sits" if in_window == 1 else "sit",
            window_note)
    elif split["approaching"]:
        n = split["approaching"]
        second = ("%s of them %s within a few months of %s \u2014 early enough to shape "
                  "the decision rather than respond to it."
                  % ("One" if n == 1 else str(n), "sits" if n == 1 else "sit",
                     window_note))
    else:
        # Say so plainly rather than implying a timing fit the data does not support.
        second = ("None of them are near %s yet, so this is a relationship to open "
                  "early rather than a live deal." % window_note)

    # Sentence 3: evidence that this is a real counterparty. Only where the data
    # carries it, and never stitched from a claim the pipeline cannot check.
    third = []
    if stage_ready:
        third.append("%s already %s a signed interconnection agreement"
                     % (_count(stage_ready, "project"),
                        "holds" if stage_ready == 1 else "hold"))
    if operating and seller in ("om", "grid_software"):
        third.append("%s %s already at or past the online date"
                     % (_count(operating, "project"),
                        "is" if operating == 1 else "are"))
    if profile.get("fleet_matched") and profile.get("existing_capacity_mw"):
        third.append("they already operate %s across %s in Texas"
                     % (_mw(profile["existing_capacity_mw"]),
                        _count(profile.get("existing_plants", 0) or 1, "plant")))
    elif len(counties) > 1:
        third.append("the work spans %s" % _count(len(counties), "county"))

    sentence = first + " " + second
    if third:
        joined = ", and ".join([", ".join(third[:-1]), third[-1]]) if len(third) > 2 \
            else " and ".join(third)
        sentence += " " + joined[0].upper() + joined[1:] + "."
    return sentence


def build_draft(profile: dict, scored: dict, seller: str, as_of: dt.date) -> str:
    """
    "What to say": a short opening message with one ask.

    Deliberately plain. It names the project, says why that project is the reason for
    the note, and asks for one thing. The seller's own company is a placeholder, since
    the pipeline has no idea who is using this.
    """
    copy = SELLER_COPY.get(seller)
    if copy is None:
        return ""

    driver = scored.get("driver")
    if not driver or not scored.get("addressable_projects"):
        return ("No addressable project here, so there is nothing specific to open "
                "with. Better spent elsewhere.")

    addressable = scored.get("addressable_projects", 0)
    cod = (", targeting %s" % _quarter(driver["cod"])) if driver.get("cod") else ""

    opener = ("Hi [name] — I saw %s is carrying %s through the ERCOT "
              "interconnection queue in %s County%s."
              % (profile["company"], _mw(driver["capacity_mw"]) + " of "
                 + driver["tech"].lower() + " at " + driver["project_name"],
                 driver["county"], cod))

    if addressable > 1:
        opener += (" It looks like one of %s you have moving in Texas right now."
                   % _count(addressable, "project"))

    middle = {
        "grid_software": "We put monitoring and asset management in place for projects "
                         "at roughly this stage, so the data is running before the "
                         "first revenue month rather than after it.",
        "storage_hardware": "We supply battery systems and power conversion for "
                            "projects at this point in the queue, usually while the "
                            "specification is still open.",
        "epc": "We handle engineering and construction delivery for projects at this "
               "stage, and this is typically when scope is being shaped.",
        "om": "We run long-term operations and maintenance for assets like this one, "
              "including the handover from construction.",
        "interconnection": "We work on interconnection studies and queue strategy for "
                           "projects at this point, where the cost and the schedule "
                           "are still movable.",
    }[seller]

    ask = ("Worth a 15-minute call to see whether we are useful on %s? If someone "
           "else owns this, I am happy to be pointed their way."
           % driver["project_name"])

    return opener + " " + middle + " " + ask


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
