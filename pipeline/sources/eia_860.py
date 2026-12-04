"""
EIA Form 860 ingestion: the existing US generator fleet.

We use EIA-860M ("Monthly Update to the Annual Electric Generator Report"), which is
the monthly refresh of Form EIA-860 and is published as a single .xlsx. It carries
exactly the fields this app needs — owner (Entity Name), plant, nameplate capacity,
technology, status, and state — in one sheet, where the annual EIA-860 release spreads
them across a multi-file zip.

It does two jobs:

  1. Enrichment. Show what a queue company already operates, so a seller can tell a
     first-time ERCOT entrant apart from an incumbent growing its fleet.
  2. Coverage. EIA-860M reports every operating generator in the United States with a
     named owner, so it is a company source in its own right, not only a join. That is
     what takes this product beyond one state: the operating fleet is national, and an
     operating asset is a different buying opportunity from a queued project.

Source: https://www.eia.gov/electricity/data/eia860m/

NOTE ON REACHABILITY
    EIA's index advertises workbook months it has not released yet. A request for one
    of those answers with HTTP 200 and a redirect to EIA's Electricity landing page
    rather than a 404, so the magic bytes are the only reliable test. find_workbook_
    candidates() returns the index newest-first and load() walks it until a response
    is really an .xlsx, recording the announced-but-unpublished months it skipped.
    Only if every candidate fails does this module fall back to the bundled sample,
    which is Texas-only -- so a sample build must not claim national coverage.
"""

from __future__ import annotations

import csv
import os
import re
import urllib.error
import urllib.request

EIA_860M_INDEX = "https://www.eia.gov/electricity/data/eia860m/"
EIA_860M_BASE = "https://www.eia.gov"
EIA_PUBLIC_PAGE = "https://www.eia.gov/electricity/data/eia860m/"

_HEADERS = {"User-Agent": "energy-gtm-signal-engine/1.0 (data pipeline; contact: operator)"}

# Header text -> our field name, matched after whitespace collapsing and lowercasing.
_COLUMN_MAP = {
    "entity id": "entity_id",
    "entity name": "entity_raw",
    "plant id": "plant_id",
    "plant name": "plant_name",
    "plant state": "state",
    "generator id": "generator_id",
    "nameplate capacity (mw)": "capacity_mw",
    "net summer capacity (mw)": "summer_capacity_mw",
    "technology": "technology",
    "status": "status",
    "balancing authority code": "ba_code",
    "operating year": "operating_year",
    "county": "county",
}

# EIA-860M sheet names. "Operating" is the in-service fleet, which is what we want.
_OPERATING_SHEETS = ("Operating", "Operating ", "operating")

# EIA technology strings are long; collapse them to the same buckets we use for ERCOT.
_TECH_BUCKETS = (
    ("batteries", "Storage"),
    ("solar photovoltaic", "Solar"),
    ("solar thermal", "Solar"),
    ("onshore wind", "Wind"),
    ("offshore wind", "Wind"),
    ("natural gas fired combined cycle", "Gas"),
    ("natural gas fired combustion turbine", "Gas"),
    ("natural gas internal combustion", "Gas"),
    ("natural gas steam turbine", "Gas"),
    ("other natural gas", "Gas"),
    ("nuclear", "Nuclear"),
    ("coal", "Coal"),
    ("petroleum", "Oil"),
    ("hydroelectric", "Hydro"),
    ("flywheel", "Storage"),
)


def bucket_technology(text: str) -> str:
    """Map an EIA technology string onto the app's technology buckets."""
    low = (text or "").strip().lower()
    for needle, bucket in _TECH_BUCKETS:
        if needle in low:
            return bucket
    return "Other"


# --------------------------------------------------------------------------- fetch


class NotPublishedYet(RuntimeError):
    """Raised when EIA advertises a workbook month it has not actually released."""


_MONTHS = ["january", "february", "march", "april", "may", "june", "july",
           "august", "september", "october", "november", "december"]


def _release_key(name: str):
    """Sort key for a workbook filename like 'october_generator2026.xlsx'."""
    m = re.match(r"([a-z]+)_generator(\d{4})\.xlsx$", name)
    if not m:
        return (0, 0)
    month, year = m.group(1), int(m.group(2))
    return (year, _MONTHS.index(month) + 1 if month in _MONTHS else 0)


def find_workbook_candidates(timeout: int = 30, limit: int = 6) -> list:
    """
    Newest-first list of EIA-860M generator workbooks that the index advertises.

    A list rather than a single answer, because the index routinely links months that
    are not published yet. EIA answers a request for one of those with HTTP 200 and a
    redirect to its Electricity landing page rather than a 404, so the only way to
    tell a real release from an announced one is to ask for it and look at what comes
    back. The caller walks this list until a response is really an .xlsx.
    """
    req = urllib.request.Request(EIA_860M_INDEX, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", "replace")

    links = re.findall(r'href="([^"]*_generator\d{4}\.xlsx)"', html)
    if not links:
        raise RuntimeError("no generator workbook links found on EIA-860M index")

    seen, candidates = set(), []
    for href in links:
        url = href if href.startswith("http") else EIA_860M_BASE + href
        name = url.rsplit("/", 1)[-1]
        if name in seen:
            continue
        seen.add(name)
        candidates.append({"url": url, "name": name})

    candidates.sort(key=lambda c: _release_key(c["name"]), reverse=True)
    return candidates[:limit]


def find_latest_workbook(timeout: int = 30) -> dict:
    """The newest workbook the index advertises; may not be published yet."""
    return find_workbook_candidates(timeout=timeout, limit=1)[0]


def download_workbook(url: str, dest_path: str, timeout: int = 180) -> str:
    """Download an EIA-860M workbook, refusing anything that is not really an .xlsx."""
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    if not body.startswith(b"PK"):
        # EIA answers a request for an unpublished month with its Electricity landing
        # page under HTTP 200, so the magic bytes are the only reliable check.
        raise NotPublishedYet(
            "EIA returned %d bytes of non-.xlsx content (not published yet)"
            % len(body)
        )
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    with open(dest_path, "wb") as fh:
        fh.write(body)
    return dest_path


# --------------------------------------------------------------------------- parse


def _year(value):
    """EIA writes the operating year as a number, a float, or occasionally blank."""
    try:
        year = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None
    return year if 1880 <= year <= 2100 else None


def _norm_header(value) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split()).strip().lower()


def _find_header_row(sheet, max_scan: int = 12):
    """EIA prefixes each sheet with a title block; find the real header row."""
    for row_idx, row in enumerate(
        sheet.iter_rows(min_row=1, max_row=max_scan, values_only=True), start=1
    ):
        headers = [_norm_header(c) for c in row]
        if "entity name" in headers and "plant name" in headers:
            columns = {}
            for col_idx, header in enumerate(headers):
                field = _COLUMN_MAP.get(header)
                if field and field not in columns:
                    columns[field] = col_idx
            return row_idx, columns
    raise RuntimeError("could not locate header row in EIA sheet %r" % sheet.title)


def parse_workbook(path: str, state: str = None) -> list:
    """
    Parse an EIA-860M workbook into operating-generator dicts.

    `state` filters to one two-letter state code; the default of None keeps every
    state, which is the whole point of the national build. The parameter is retained
    because the sample-freezing path and the tests still use it.
    """
    import openpyxl

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)

    sheet = None
    for candidate in _OPERATING_SHEETS:
        if candidate in workbook.sheetnames:
            sheet = workbook[candidate]
            break
    if sheet is None:
        # Fall back to the first sheet that looks like generator rows.
        sheet = workbook[workbook.sheetnames[0]]

    header_row, columns = _find_header_row(sheet)
    generators = []

    for row in sheet.iter_rows(min_row=header_row + 1, values_only=True):
        def cell(field):
            idx = columns.get(field)
            if idx is None or idx >= len(row):
                return None
            return row[idx]

        entity = cell("entity_raw")
        if not entity:
            continue
        row_state = (str(cell("state") or "")).strip().upper()
        if state and row_state != state.upper():
            continue
        try:
            capacity = float(str(cell("capacity_mw")).replace(",", ""))
        except (TypeError, ValueError):
            continue
        if capacity <= 0:
            continue

        technology = " ".join(str(cell("technology") or "").split())
        generators.append(
            {
                "entity_raw": " ".join(str(entity).split()),
                "plant_name": " ".join(str(cell("plant_name") or "").split()),
                "plant_id": str(cell("plant_id") or "").strip(),
                "state": row_state,
                "county": " ".join(str(cell("county") or "").split()),
                "capacity_mw": capacity,
                "technology": technology,
                "tech_bucket": bucket_technology(technology),
                "status": " ".join(str(cell("status") or "").split()),
                # Operating year drives the only timing signal an operating asset has.
                # A queued project is timed by months to commercial operation; a plant
                # that is already running is timed by how old it is, which is what
                # decides when maintenance, refurbishment and recontracting are bought.
                "operating_year": _year(cell("operating_year")),
                "is_illustrative": False,
            }
        )

    return generators


# ---------------------------------------------------------------------- sample I/O

_SAMPLE_FIELDS = [
    "entity_raw",
    "plant_name",
    "plant_id",
    "state",
    "county",
    "capacity_mw",
    "technology",
    "tech_bucket",
    "status",
    "operating_year",
    "is_illustrative",
]


def write_sample(generators: list, path: str, label: str) -> str:
    """Freeze a parsed EIA fleet to the bundled sample CSV."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        fh.write("# EIA-860M snapshot: %s\n" % label)
        writer = csv.DictWriter(fh, fieldnames=_SAMPLE_FIELDS)
        writer.writeheader()
        for gen in generators:
            writer.writerow({k: gen.get(k, "") for k in _SAMPLE_FIELDS})
    return path


def read_sample(path: str) -> dict:
    """Read the bundled EIA sample CSV back into parse_workbook's shape."""
    label = "bundled EIA-860M sample"
    generators = []
    with open(path, newline="", encoding="utf-8") as fh:
        lines = [l for l in fh]
    comments = [l for l in lines if l.startswith("#")]
    body = [l for l in lines if not l.startswith("#")]
    if comments:
        head = comments[0].lstrip("# ").strip()
        if ":" in head:
            label = head.split(":", 1)[1].strip()

    for row in csv.DictReader(body):
        try:
            capacity = float(row["capacity_mw"])
        except (TypeError, ValueError, KeyError):
            continue
        generators.append(
            {
                "entity_raw": row.get("entity_raw", ""),
                "plant_name": row.get("plant_name", ""),
                "plant_id": row.get("plant_id", ""),
                "state": row.get("state", "TX"),
                "county": row.get("county", ""),
                "capacity_mw": capacity,
                "technology": row.get("technology", ""),
                "tech_bucket": row.get("tech_bucket")
                or bucket_technology(row.get("technology", "")),
                "status": row.get("status", "Operating"),
                "operating_year": _year(row.get("operating_year")),
                # The bundled sample is illustrative, not a real EIA extract. This flag
                # is what drives the "sample" badges in the UI.
                "is_illustrative": str(row.get("is_illustrative", "")).strip().lower()
                in ("yes", "true", "1"),
            }
        )
    return {"generators": generators, "label": label}


# -------------------------------------------------------------------------- loader


def load(sample_path: str, cache_dir: str = "data/raw", allow_network: bool = True,
         state: str = None) -> dict:
    """
    Load the EIA operating fleet, preferring live data and falling back to the sample.

    `state` of None loads every state. Returns {generators, is_sample, label, note,
    states}, where `states` is the sorted list of state codes actually present in the
    rows loaded -- computed from the data rather than assumed, so a fallback to the
    Texas-only bundled sample cannot be reported as national coverage.
    """
    if allow_network:
        skipped = []
        try:
            # Walk the index newest-first. Months EIA has announced but not released
            # answer with a landing page, so the first candidate is routinely not the
            # newest *published* workbook; take the newest one that really downloads.
            for found in find_workbook_candidates():
                path = os.path.join(cache_dir, found["name"])
                try:
                    if not os.path.exists(path):
                        download_workbook(found["url"], path)
                except NotPublishedYet:
                    skipped.append(found["name"])
                    continue

                generators = parse_workbook(path, state=state)
                if not generators:
                    raise RuntimeError(
                        "parsed 0 %s generators from live EIA workbook"
                        % (state or "US"))
                note = "Live pull from EIA-860M, all states."
                if skipped:
                    note += (" %s announced on the index but not published yet."
                             % ", ".join(skipped))
                return {
                    "generators": generators,
                    "is_sample": False,
                    "label": found["name"],
                    "note": note,
                    "states": sorted({g["state"] for g in generators if g["state"]}),
                }
            raise RuntimeError(
                "no published EIA-860M workbook among the newest %d announced (%s)"
                % (len(skipped), ", ".join(skipped) or "none"))
        except (urllib.error.URLError, OSError, RuntimeError, KeyError, ValueError) as exc:
            fallback_reason = "%s: %s" % (type(exc).__name__, exc)
    else:
        fallback_reason = "network disabled (--offline)"

    sample = read_sample(sample_path)
    states = sorted({g["state"] for g in sample["generators"] if g["state"]})
    return {
        "generators": sample["generators"],
        "is_sample": True,
        "label": sample["label"],
        # Say the scope out loud. The bundled sample is Texas-only, so a build that
        # lands here covers one state and the UI has to say so.
        "note": ("EIA unreachable, using bundled sample covering %s (%s)."
                 % (", ".join(states) or "no state", fallback_reason)),
        "states": states,
    }
