"""
ERCOT interconnection queue ingestion (the monthly "GIS Report").

ERCOT publishes a Generator Interconnection Status (GIS) Report every month as a
single .xlsx workbook on its Market Information System (MIS). Two sheets inside it
hold the project-level queue:

    "Project Details - Large Gen"   -> projects >= 10 MW
    "Project Details - Small Gen"   -> projects <  10 MW

This module does three things and nothing else:

    1. find() / download() ... locate the newest GIS Report on ERCOT MIS and pull it
    2. parse()             ... turn the workbook into a flat list of project dicts
    3. load()              ... the public entry point, with sample-file fallback

Everything downstream (name cleanup, scoring) lives in other modules so each source
stays independently testable.

Source: https://www.ercot.com/gridinfo/resource  (GIS Report, report type 15933)
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request

# ERCOT MIS report type id for "GIS Report". The JSON web service below lists every
# published copy of that report, newest first.
ERCOT_REPORT_TYPE_ID = 15933
ERCOT_LIST_URL = (
    "https://www.ercot.com/misapp/servlets/IceDocListJsonWS?reportTypeId=%d"
    % ERCOT_REPORT_TYPE_ID
)
ERCOT_DOWNLOAD_URL = "https://www.ercot.com/misdownload/servlets/mirDownload?doclookupId=%s"
ERCOT_PUBLIC_PAGE = "https://www.ercot.com/gridinfo/resource"

# Report type 15933 also carries the "Co-located Battery Identification Report", which
# is frequently the newest .xlsx in the feed. Only names with this prefix are the queue.
GIS_REPORT_PREFIX = "GIS_Report"

# A plain, honest User-Agent. ERCOT's MIS serves these files to anonymous clients.
_HEADERS = {"User-Agent": "energy-gtm-signal-engine/1.0 (data pipeline; contact: operator)"}

# The two project sheets we care about, and the size bucket each one represents.
_PROJECT_SHEETS = {
    "Project Details - Large Gen": "Large",
    "Project Details - Small Gen": "Small",
}

# ERCOT column header -> our field name. Header text is matched case-insensitively
# after whitespace collapsing, because ERCOT pads headers with trailing spaces and
# newlines that drift between monthly reports.
_COLUMN_MAP = {
    "inr": "inr",
    "project name": "project_name",
    "gim study phase": "queue_phase",
    "interconnecting entity": "entity_raw",
    "county": "county",
    "cdr reporting zone": "zone",
    "projected cod": "cod",
    "fuel": "fuel_code",
    "technology": "tech_code",
    "capacity (mw)": "capacity_mw",
    "ia signed": "ia_signed",
    "screening study started": "screening_study_started",
    "model ready date": "model_ready_date",
    "poi location": "poi",
}

# The GIS Report's "Changes from Last Report" column is unlabelled in the header row
# (its text sits in the rows beneath it). We locate it positionally: it is the column
# immediately after "Capacity (MW)". Its contents are change flags such as
# "COD", "MW Size", "FIS Request", "SFS/NtP", "Status Change INA-to-PLN".
_CHANGE_COL_OFFSET = 1


# --------------------------------------------------------------------------- fetch


def find_reports(limit: int = 1, timeout: int = 30) -> list:
    """
    Ask ERCOT MIS for the most recent GIS Reports, newest first.

    Returns a list of {doc_id, name, published}, at most `limit` long.

    Report type 15933 carries more than the GIS Report: ERCOT also files the monthly
    "Co-located Battery Identification Report" under it, and that one is often the most
    recently published .xlsx in the feed. Filtering on the FriendlyName prefix is what
    keeps us from parsing the wrong workbook.
    """
    req = urllib.request.Request(ERCOT_LIST_URL, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    docs = [d["Document"] for d in payload["ListDocsByRptTypeRes"]["DocumentList"]]
    reports = [
        d for d in docs
        if d.get("Extension") == "xlsx"
        and str(d.get("FriendlyName", "")).startswith(GIS_REPORT_PREFIX)
    ]
    if not reports:
        raise RuntimeError("ERCOT MIS listed no %s*.xlsx" % GIS_REPORT_PREFIX)
    reports.sort(key=lambda d: d["PublishDate"], reverse=True)
    return [
        {
            "doc_id": d["DocID"],
            "name": d["FriendlyName"],
            "published": d["PublishDate"][:10],
        }
        for d in reports[:limit]
    ]


def find_latest_report(timeout: int = 30) -> dict:
    """The newest GIS Report. Returns {doc_id, name, published}."""
    return find_reports(limit=1, timeout=timeout)[0]


def download_report(doc_id: str, dest_path: str, timeout: int = 180) -> str:
    """Download one GIS Report workbook to dest_path. Returns the path."""
    req = urllib.request.Request(ERCOT_DOWNLOAD_URL % doc_id, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
    # Guard against a captive portal or error page being saved as a "workbook":
    # every .xlsx is a zip archive and therefore starts with "PK".
    if not body.startswith(b"PK"):
        raise RuntimeError("ERCOT returned %d bytes that are not an .xlsx" % len(body))
    os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
    with open(dest_path, "wb") as fh:
        fh.write(body)
    return dest_path


# --------------------------------------------------------------------------- parse


def _norm_header(value) -> str:
    """Collapse an ERCOT header cell to a stable lookup key."""
    if value is None:
        return ""
    return " ".join(str(value).split()).strip().lower()


def _find_header_row(sheet, max_scan: int = 60):
    """
    Return (row_index, {field_name: column_index}) for a project sheet.

    ERCOT prefixes each sheet with a title and a block of footnotes, so the real
    header row floats between reports (row 31 on Large Gen, row 15 on Small Gen in
    the November 2026 report). We scan for the row that contains both "INR" and
    "Project Name" rather than hardcoding a row number.
    """
    for row_idx, row in enumerate(
        sheet.iter_rows(min_row=1, max_row=max_scan, values_only=True), start=1
    ):
        headers = [_norm_header(c) for c in row]
        if "inr" in headers and "project name" in headers:
            columns = {}
            for col_idx, header in enumerate(headers):
                field = _COLUMN_MAP.get(header)
                if field and field not in columns:
                    columns[field] = col_idx
            if "capacity_mw" in columns:
                columns["change_flags"] = columns["capacity_mw"] + _CHANGE_COL_OFFSET
            return row_idx, columns
    raise RuntimeError("could not locate header row in sheet %r" % sheet.title)


def _as_date(value):
    """Coerce an ERCOT date cell to an ISO date string, or None."""
    if isinstance(value, dt.datetime):
        # ERCOT uses 1900-01-01 as a "not applicable" placeholder.
        if value.year <= 1900:
            return None
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, str):
        text = value.strip()[:10]
        try:
            return dt.date.fromisoformat(text).isoformat()
        except ValueError:
            return None
    return None


def _as_mw(value):
    """Coerce a capacity cell to a float MW value, or None."""
    if value is None:
        return None
    try:
        mw = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    # ERCOT reports some retirements/derates as negatives; those are not sales signals.
    return mw if mw > 0 else None


def _as_text(value):
    if value is None:
        return ""
    return " ".join(str(value).split()).strip()


# Sheets that record what happened to projects, rather than what is in the queue.
# These are the only direct evidence the GIS Report carries about project viability.
_OUTCOME_SHEETS = {
    "Inactive Projects": ("inactive", "Inactive Date"),
    "Cancellation Update": ("cancelled", "Cancel Date"),
    "Commissioning Update": ("commissioned", "Approval Date *"),
}


def _find_simple_header(sheet, required, max_scan: int = 20):
    """Locate a header row by the column names it must contain."""
    want = {r.lower() for r in required}
    for row_idx, row in enumerate(
        sheet.iter_rows(min_row=1, max_row=max_scan, values_only=True), start=1
    ):
        headers = [_norm_header(c) for c in row]
        if want.issubset(set(headers)):
            return row_idx, {h: i for i, h in enumerate(headers) if h}
    return None, None


def parse_outcomes(path: str) -> dict:
    """
    Parse the GIS Report's outcome sheets.

    Returns {inactive: [...], cancelled: [...], commissioned: [...]}, each a list of
    {inr, project_name, fuel, county, mw, date, category}.

    These sheets carry no interconnecting entity, so outcomes cannot be attributed to a
    company directly. We use them two ways instead: as a technology-level withdrawal
    base rate that feeds the viability score, and as a per-project lookup, since a
    project appearing in Commissioning Update is as close to built as this data gets.
    """
    import openpyxl

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = {"inactive": [], "cancelled": [], "commissioned": []}

    for sheet_name, (kind, date_header) in _OUTCOME_SHEETS.items():
        if sheet_name not in workbook.sheetnames:
            continue
        sheet = workbook[sheet_name]
        header_row, columns = _find_simple_header(sheet, ["inr", "project name", "fuel"])
        if header_row is None:
            continue

        date_key = _norm_header(date_header)
        # Commissioning Update prefixes its rows with a category column.
        cat_key = "commissioning category"

        for row in sheet.iter_rows(min_row=header_row + 1, values_only=True):
            def cell(key):
                idx = columns.get(key)
                if idx is None or idx >= len(row):
                    return None
                return row[idx]

            inr = _as_text(cell("inr"))
            if not inr or inr.lower() == "inr":
                continue
            out[kind].append(
                {
                    "inr": inr,
                    "project_name": _as_text(cell("project name")),
                    "fuel": _as_text(cell("fuel")),
                    "county": _as_text(cell("county")),
                    "mw": _as_mw(cell("mw **")) or 0.0,
                    "date": _as_date(cell(date_key)),
                    "category": _as_text(cell(cat_key)),
                }
            )

    return out


def parse_workbook(path: str) -> list:
    """Parse a GIS Report workbook into a flat list of project dicts."""
    import openpyxl  # imported lazily so the sample path needs no third-party deps

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    projects = []

    for sheet_name, size_category in _PROJECT_SHEETS.items():
        if sheet_name not in workbook.sheetnames:
            continue
        sheet = workbook[sheet_name]
        header_row, columns = _find_header_row(sheet)

        for row in sheet.iter_rows(min_row=header_row + 1, values_only=True):
            def cell(field):
                idx = columns.get(field)
                if idx is None or idx >= len(row):
                    return None
                return row[idx]

            inr = _as_text(cell("inr"))
            # Rows without an INR are footnotes, spacers, or sub-header text.
            if not inr or inr.lower() == "inr":
                continue

            capacity = _as_mw(cell("capacity_mw"))
            if capacity is None:
                continue

            # "Entered queue" proxy: the first ERCOT milestone on the project.
            # Large Gen exposes "Screening Study Started"; Small Gen exposes
            # "Model Ready Date". Used for queue momentum (see scoring.py).
            entered = _as_date(cell("screening_study_started")) or _as_date(
                cell("model_ready_date")
            )

            projects.append(
                {
                    "inr": inr,
                    "project_name": _as_text(cell("project_name")),
                    "entity_raw": _as_text(cell("entity_raw")),
                    "county": _as_text(cell("county")),
                    "zone": _as_text(cell("zone")),
                    "cod": _as_date(cell("cod")),
                    "fuel_code": _as_text(cell("fuel_code")).upper(),
                    "tech_code": _as_text(cell("tech_code")).upper(),
                    "capacity_mw": capacity,
                    "queue_phase": _as_text(cell("queue_phase")),
                    "ia_signed": _as_date(cell("ia_signed")),
                    "change_flags": _as_text(cell("change_flags")),
                    "entered_queue": entered,
                    "size_category": size_category,
                }
            )

    return projects


# ---------------------------------------------------------------------- sample I/O

_SAMPLE_FIELDS = [
    "inr",
    "project_name",
    "entity_raw",
    "county",
    "zone",
    "cod",
    "fuel_code",
    "tech_code",
    "capacity_mw",
    "queue_phase",
    "ia_signed",
    "change_flags",
    "entered_queue",
    "size_category",
]


def report_label(name: str) -> str:
    """Turn an ERCOT filename stem into a readable report name.

    ERCOT names these files "GIS_Report_November2026", with the month and year
    run together. Underscores become spaces and the year is split off, so the
    UI shows "GIS Report November 2026".
    """
    label = name.replace("_", " ").strip()
    return re.sub(r"([A-Za-z])(\d{4})\b", r"\1 \2", label)


def write_sample(projects: list, path: str, label: str, published: str) -> str:
    """
    Freeze a parsed queue to the bundled sample CSV.

    The sample is a real ERCOT snapshot, not invented data: refresh.py writes it
    whenever a live pull succeeds, so the offline copy is the last good report.
    """
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        fh.write("# ERCOT GIS Report snapshot: %s (published %s)\n" % (label, published))
        fh.write("# Frozen by refresh.py so the app renders with no network access.\n")
        writer = csv.DictWriter(fh, fieldnames=_SAMPLE_FIELDS)
        writer.writeheader()
        for project in projects:
            writer.writerow({k: project.get(k, "") for k in _SAMPLE_FIELDS})
    return path


def read_sample(path: str) -> dict:
    """Read the bundled sample CSV back into the same shape parse_workbook returns."""
    label, published = "bundled ERCOT snapshot", None
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        comments = []
        for line in fh:
            if line.startswith("#"):
                comments.append(line)
                continue
            # Rewind to this first non-comment line and hand the rest to csv.
            rows = list(csv.DictReader([line] + fh.readlines()))
            break
        if comments:
            head = comments[0].lstrip("# ").strip()
            if head.startswith("ERCOT GIS Report snapshot:"):
                label = head.split(":", 1)[1].split("(")[0].strip()
                if "published" in head:
                    published = head.split("published", 1)[1].strip(" )\n")

    projects = []
    for row in rows:
        projects.append(
            {
                "inr": row["inr"],
                "project_name": row["project_name"],
                "entity_raw": row["entity_raw"],
                "county": row["county"],
                "zone": row["zone"],
                "cod": row["cod"] or None,
                "fuel_code": row["fuel_code"],
                "tech_code": row["tech_code"],
                "capacity_mw": float(row["capacity_mw"]),
                "queue_phase": row["queue_phase"],
                "ia_signed": row["ia_signed"] or None,
                "change_flags": row["change_flags"],
                "entered_queue": row["entered_queue"] or None,
                "size_category": row["size_category"],
            }
        )
    return {"projects": projects, "label": label, "published": published}


# -------------------------------------------------------------------------- loader


def load_history(count: int, cache_dir: str = "data/raw", allow_network: bool = True) -> list:
    """
    Load the `count` most recent GIS Reports, newest first, for month-over-month diffing.

    Returns a list of {name, published, projects, outcomes}. Workbooks are cached on
    disk, so only the new month is downloaded on a monthly refresh. Returns an empty
    list when the network is unavailable: history is an enhancement, and the pipeline
    degrades to single-report scoring rather than failing.
    """
    if not allow_network or count < 1:
        return []

    loaded = []
    try:
        for report in find_reports(limit=count):
            path = os.path.join(cache_dir, report["name"] + ".xlsx")
            if not os.path.exists(path):
                download_report(report["doc_id"], path)
            loaded.append(
                {
                    "name": report_label(report["name"]),
                    "published": report["published"],
                    "projects": parse_workbook(path),
                    "outcomes": parse_outcomes(path),
                    "path": path,
                }
            )
    except (urllib.error.URLError, OSError, RuntimeError, KeyError, ValueError):
        # Keep whatever we managed to download; one usable report is enough to score.
        pass

    return loaded


def load(sample_path: str, cache_dir: str = "data/raw", allow_network: bool = True) -> dict:
    """
    Load the ERCOT queue, preferring live data and falling back to the sample.

    Returns a dict with:
        projects   list of project dicts
        is_sample  True when the bundled file was used
        label      human-readable report name
        as_of      ISO date the data represents
        note       one line explaining what happened, surfaced in the UI
    """
    if allow_network:
        try:
            report = find_latest_report()
            path = os.path.join(cache_dir, report["name"] + ".xlsx")
            if not os.path.exists(path):
                download_report(report["doc_id"], path)
            projects = parse_workbook(path)
            if not projects:
                raise RuntimeError("parsed 0 projects from live ERCOT workbook")
            return {
                "projects": projects,
                "is_sample": False,
                "label": report_label(report["name"]),
                "as_of": report["published"],
                "note": "Live pull from ERCOT MIS.",
                "workbook_path": path,
                "report_name": report["name"],
            }
        except (urllib.error.URLError, OSError, RuntimeError, KeyError, ValueError) as exc:
            fallback_reason = "%s: %s" % (type(exc).__name__, exc)
    else:
        fallback_reason = "network disabled (--offline)"

    sample = read_sample(sample_path)
    return {
        "projects": sample["projects"],
        "is_sample": True,
        "label": sample["label"],
        "as_of": sample["published"],
        "note": "ERCOT unreachable, using bundled snapshot (%s)." % fallback_reason,
        "workbook_path": None,
        "report_name": None,
    }
