"""
Company-name normalization and technology bucketing.

The hard problem in this dataset is that ERCOT records the *interconnecting entity*,
which is almost always a single-purpose subsidiary ("Palomino Alpha, LLC",
"Boulevard Associates, LLC"), not the parent a seller actually calls. EIA-860 records
the operating entity, which uses a different convention again. Joining the two on raw
strings produces nonsense, so everything funnels through canonical_company() first.

The approach, in order of confidence:

  1. Case-fold and strip legal suffixes. This alone collapses pure casing/suffix
     variants -- e.g. "Tempus Power management LLC", "Tempus power management LLC" and
     "Tempus Power Management LLC" become one company.
  2. Match a known brand prefix. If the cleaned name starts with a brand token we
     recognize ("RWE Solar Development" -> RWE Clean Energy), roll it to that parent.
  3. Match a known subsidiary by exact name. A short, hand-maintained list for cases
     where the SPV name carries no brand token at all but the owner is public
     knowledge ("Boulevard Associates" -> NextEra Energy).
  4. Otherwise keep the cleaned name as its own company.

We deliberately do NOT fuzzy-match beyond this. Edit-distance clustering on SPV names
merges unrelated developers ("Felix 1, LLC" and "Felix 2, LLC" are safe; "Glass
Mountain Solar" and "Glass Mountain Wind" are probably one developer but could be two
buyers of the same site). Every rollup this module performs is recorded on the company
profile so the UI can show its work.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------- name cleanup

# Legal forms and corporate boilerplate that carry no identity.
_LEGAL_SUFFIXES = [
    "limited liability company", "limited partnership", "general partnership",
    "incorporated", "corporation", "company", "holdings", "holdco", "limited",
    "l l c", "llc", "l p", "lp", "lllp", "llp", "pllc", "inc", "corp", "co",
    "ltd", "plc", "gmbh", "sa", "nv", "bv", "ab", "as",
]

# Words that describe the business, not the business's identity. Removed only when
# they trail the name, so "Solar Proponent" keeps its head token.
_TRAILING_NOISE = [
    "development", "developments", "developer", "projects", "project",
    "interconnection", "interconnect", "energy storage", "renewables",
    "renewable energy", "clean energy", "energy", "power", "generation",
    "usa", "us", "north america", "america",
]

_PUNCT = re.compile(r"[.,;:&/\\()\[\]'\"’‘“”]+")
_WS = re.compile(r"\s+")


def clean_name(raw: str) -> str:
    """Lowercase, de-punctuate and strip legal suffixes. Returns a comparison key."""
    if not raw:
        return ""
    text = _PUNCT.sub(" ", str(raw).lower())
    text = text.replace("-", " ")
    text = _WS.sub(" ", text).strip()

    # Strip legal suffixes repeatedly: "Foo Energy Holdings, LLC" sheds both.
    changed = True
    while changed:
        changed = False
        for suffix in _LEGAL_SUFFIXES:
            if text.endswith(" " + suffix):
                text = text[: -(len(suffix) + 1)].strip()
                changed = True
    return text


# Words that are not an identity on their own. Stripping "Clean Energy Partners" down
# to "Clean" produces a company name no seller could act on, so a strip that lands on
# one of these (or on a very short fragment) is refused and the fuller name is kept.
_NOT_AN_IDENTITY = {
    "clean", "green", "renewable", "renewables", "energy", "power", "solar", "wind",
    "storage", "battery", "electric", "generation", "grid", "new", "the",
    "american", "national", "united", "global", "first", "next", "one", "project",
    # Geography is not an identity either, and on a national dataset this matters far
    # more than it did on ERCOT alone. Regulated utilities are routinely named
    # "<State> Power" or "<State> Electric", so stripping the trailing descriptor
    # turns "Georgia Power" into "Georgia" -- a name no seller can act on, and one
    # that would collide with every other company starting the same way. Refusing the
    # strip keeps the brand intact.
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
    "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho", "illinois",
    "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland",
    "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana",
    "nebraska", "nevada", "hampshire", "jersey", "mexico", "york", "carolina",
    "dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode", "island",
    "tennessee", "texas", "utah", "vermont", "virginia", "washington", "wisconsin",
    "wyoming", "columbia", "puerto", "rico",
    # Directional and regional words that behave the same way: "Southern Power" and
    # "Southern Company" would otherwise both reduce to "southern" and merge.
    "north", "south", "east", "west", "northern", "southern", "eastern", "western",
    "central", "upper", "lower", "gulf", "coast", "coastal", "valley", "river",
    "mountain", "lake", "city", "county", "municipal", "public", "rural",
}


def _strip_trailing_noise(text: str) -> str:
    """
    Remove trailing descriptive words, but never reduce a name to something generic.

    "Nova Clean Energy" -> "Nova" is a useful rollup key. "Clean Energy Holdings" ->
    "Clean" is not: it is a word, not a company, and it would collide with every other
    developer whose name starts the same way.
    """
    changed = True
    while changed:
        changed = False
        for noise in _TRAILING_NOISE:
            if text.endswith(" " + noise):
                candidate = text[: -(len(noise) + 1)].strip()
                if (candidate
                        and len(candidate) >= 4
                        and candidate not in _NOT_AN_IDENTITY):
                    text = candidate
                    changed = True
    return text


# ------------------------------------------------- parent rollup (steps 2 and 3)

# Brand prefix -> canonical parent. Keyed on the first token(s) of the cleaned name.
# Every entry here is a brand that appears in the name itself, so the rollup is
# evidence-based rather than a guess about ownership.
BRAND_PREFIXES = {
    "nextera": "NextEra Energy",
    "rwe": "RWE Clean Energy",
    "engie": "ENGIE North America",
    "orsted": "Orsted",
    "lightsource": "Lightsource bp",
    "origis": "Origis Energy",
    "invenergy": "Invenergy",
    "vistra": "Vistra",
    "aes": "AES",
    "enel": "Enel North America",
    "edf": "EDF Renewables",
    "edp": "EDP Renewables",
    "leeward": "Leeward Renewable Energy",
    "cypress creek": "Cypress Creek Renewables",
    "pine gate": "Pine Gate Renewables",
    "hanwha": "Hanwha Qcells",
    "plus power": "Plus Power",
    "key capture": "Key Capture Energy",
    "eolian": "Eolian",
    "jupiter power": "Jupiter Power",
    "broad reach": "Broad Reach Power",
    "spearmint": "Spearmint Energy",
    "hunt": "Hunt Energy Network",
    "tempus": "Tempus Power Management",
    "black mountain": "Black Mountain",
    "puresky": "PureSky Energy",
    "nova clean": "Nova Clean Energy",
    "longroad": "Longroad Energy",
    "arevon": "Arevon Energy",
    "recurrent": "Recurrent Energy",
    "clearway": "Clearway Energy Group",
    "totalenergies": "TotalEnergies",
    "total": "TotalEnergies",
    "repsol": "Repsol",
    "apex": "Apex Clean Energy",
    "scout": "Scout Clean Energy",
    "pattern": "Pattern Energy",
    "savion": "Savion",
    "intersect": "Intersect Power",
    "innovative solar": "Innovative Solar Systems",
    "sunchase": "SunChase Power",
    "doral": "Doral Renewables",
    "peregrine": "Peregrine Energy",
    "greengo": "GreenGo Energy",
    "adapture": "Adapture Renewables",
    "s&s": "S&S Renewables",
    "lcra": "Lower Colorado River Authority",
    "cps": "CPS Energy",
    "brazos": "Brazos Electric Cooperative",
    "san miguel": "San Miguel Electric Cooperative",
    "oncor": "Oncor",
    "aep": "AEP",
    "nrg": "NRG Energy",
    "calpine": "Calpine",
    "wattbridge": "WattBridge",
    "gulfstar": "GulfStar Power",
    "glass mountain": "Glass Mountain Renewables",
    "panhandle solar": "Panhandle Solar Group",
    "kickstart": "Kickstart Infrastructure",
    "powerpulse": "PowerPulse",
    "flexen": "Flexen",
    "trailblazer": "Trailblazer Infrastructure",
    "enerverse": "Enerverse",
    "dgc": "DGC Renewables",
    "aets": "AETS",
    "amphion": "Amphion Solar",
    "renew": "Renew Development",
}

# Exact cleaned-name -> parent, for SPVs whose names carry no brand token. Short and
# conservative on purpose: each line is a publicly known ownership relationship.
SUBSIDIARY_EXCEPTIONS = {
    "boulevard associates": "NextEra Energy",
    "mcrae wind ii": "NextEra Energy",
}

# Display-name overrides so the UI shows a name a seller would recognize.
_DISPLAY_FIXES = {
    "lcra": "Lower Colorado River Authority",
    "cps": "CPS Energy",
}


# Short tokens that are ordinary words rather than acronyms. Without this, the
# "uppercase anything three letters or shorter" rule that correctly renders AEP and
# NRG also renders "South Carolina Electric & Gas" as "Electric GAS". Utility names
# are full of short real words, so on a national dataset the rule needs an exception
# list rather than a cleverer guess.
_SHORT_WORDS = {
    "the", "and", "of", "for", "at", "on", "in", "to", "by",
    "gas", "oil", "sun", "air", "bay", "dam", "run", "big", "new", "mid", "old",
    "red", "oak", "elk", "ash", "fox", "ice", "key", "bar", "box", "hot", "dry",
    "two", "six", "ten", "one", "san", "las", "los", "rio", "del", "de", "la", "el",
}


def _titleize(cleaned: str) -> str:
    """Turn a cleaned key back into a presentable display name."""
    if cleaned in _DISPLAY_FIXES:
        return _DISPLAY_FIXES[cleaned]
    words = []
    for word in cleaned.split():
        if len(word) <= 3 and word not in _SHORT_WORDS:
            words.append(word.upper())          # AEP, NRG, IEP, EG
        else:
            words.append(word[:1].upper() + word[1:])
    return " ".join(words)


def canonical_company(raw: str) -> dict:
    """
    Resolve a raw entity string to a canonical company.

    Returns {name, key, rollup_rule} where rollup_rule names the step that fired, so
    the UI and README can show exactly why two strings became one company.
    """
    cleaned = clean_name(raw)
    if not cleaned:
        return {"name": "Unknown", "key": "unknown", "rollup_rule": "missing name"}

    # Step 3: exact known subsidiary.
    if cleaned in SUBSIDIARY_EXCEPTIONS:
        parent = SUBSIDIARY_EXCEPTIONS[cleaned]
        return {
            "name": parent,
            "key": clean_name(parent),
            "rollup_rule": "known subsidiary of %s" % parent,
        }

    # Step 2: known brand prefix. Longest prefix wins so "cypress creek" beats "cypress".
    for prefix in sorted(BRAND_PREFIXES, key=len, reverse=True):
        if cleaned == prefix or cleaned.startswith(prefix + " "):
            parent = BRAND_PREFIXES[prefix]
            return {
                "name": parent,
                "key": clean_name(parent),
                "rollup_rule": "brand prefix '%s'" % prefix,
            }

    # Step 1 only: cleaned name stands on its own.
    core = _strip_trailing_noise(cleaned) or cleaned
    return {
        "name": _titleize(core),
        "key": core,
        "rollup_rule": "legal-suffix cleanup only",
    }


# ------------------------------------------------------------- technology buckets

# ERCOT reports a fuel code and a technology code; the pair tells you what to sell to.
# BA (battery) is the one that matters most for storage buyers, and it hides under
# fuel code OTH, so technology code has to win over fuel code.
_TECH_CODE_BUCKETS = {
    "BA": "Storage",
    "PV": "Solar",
    "WT": "Wind",
    "CC": "Gas",
    "GT": "Gas",
    "IC": "Gas",
    "ST": "Gas",
}

_FUEL_CODE_BUCKETS = {
    "SOL": "Solar",
    "WIN": "Wind",
    "GAS": "Gas",
    "NUC": "Nuclear",
    "OIL": "Oil",
    "HYD": "Hydro",
    "WAT": "Hydro",
    "BIO": "Biomass",
    "COA": "Coal",
}


def bucket_queue_technology(fuel_code: str, tech_code: str) -> str:
    """Map an ERCOT (fuel, technology) code pair onto one technology bucket."""
    tech = (tech_code or "").strip().upper()
    fuel = (fuel_code or "").strip().upper()

    # Technology code first: it distinguishes batteries from "other" fuel.
    if tech in _TECH_CODE_BUCKETS:
        bucket = _TECH_CODE_BUCKETS[tech]
        # A steam/combustion turbine on a non-gas fuel is not a gas plant.
        if bucket == "Gas" and fuel in _FUEL_CODE_BUCKETS and fuel != "GAS":
            return _FUEL_CODE_BUCKETS[fuel]
        return bucket

    if fuel in _FUEL_CODE_BUCKETS:
        return _FUEL_CODE_BUCKETS[fuel]
    return "Other"


# ----------------------------------------------------------------- queue status

def queue_stage(queue_phase: str, ia_signed) -> dict:
    """
    Reduce ERCOT's "GIM Study Phase" string to an ordered development stage.

    ERCOT phase strings look like "SS Completed, FIS Started, No IA". The interesting
    distinction for a seller is how far along the interconnection process a project is,
    because that determines who is buying and what they are buying.
    """
    phase = (queue_phase or "").lower()
    has_ia = bool(ia_signed) or ("no ia" not in phase and " ia" in phase)

    # ERCOT phases are a pair of independent states, screening study and full
    # interconnection study, e.g. "SS Started, FIS Started, No IA". Testing the FIS
    # state first would rank "SS Started, FIS Started" level with "SS Completed, FIS
    # Started", which is wrong: 63 projects in the November 2026 report have not
    # finished screening and are less advanced than the 1,002 that have.
    ss_complete = "ss completed" in phase
    fis_complete = "fis completed" in phase
    fis_started = "fis started" in phase

    if has_ia:
        stage, rank = "IA signed", 4
    elif fis_complete:
        stage, rank = "FIS complete", 3
    elif ss_complete and fis_started:
        stage, rank = "FIS underway", 2
    elif ss_complete:
        stage, rank = "Screening complete", 1
    else:
        # Screening study still open, whatever the FIS column says.
        stage, rank = "Early screening", 0

    return {"stage": stage, "stage_rank": rank, "has_ia": has_ia}
