"""
Build-time checks on the finished dataset.

These run on every build, after scoring and before anything is written. They are not
unit tests of individual functions; they are invariants about the shipped artifact, the
things that would quietly produce a wrong call list rather than an exception:

  * weights that no longer sum to 100 after someone edits a seller profile
  * a score outside 0-100, or a NaN that JSON turns into invalid output
  * a component breakdown that does not add up to the score printed above it
  * a recommended action that disagrees with the two scores it is read from
  * duplicate projects double-counting a company's megawatts
  * companies whose addressable pool exceeds their actual queue

Every failure raises, so a bad dataset is never published.
"""

from __future__ import annotations

import math

from . import scoring


class SelfTestError(AssertionError):
    """Raised when the built dataset violates an invariant."""


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


def run(dataset: dict) -> list:
    """Run every check. Returns a list of human-readable pass lines, or raises."""
    checks = []
    companies = dataset["companies"]
    sellers = dataset["scoring"]["sellers"]

    # -- 1. weights --------------------------------------------------------------
    for key, seller in sellers.items():
        total = sum(seller["weights"].values())
        if total != 100:
            raise SelfTestError("seller %r weights sum to %s, not 100" % (key, total))
        for name in seller["weights"]:
            if name not in dataset["scoring"]["component_labels"]:
                raise SelfTestError("seller %r weights unknown component %r" % (key, name))
    checks.append("All %d seller profiles weight to exactly 100." % len(sellers))

    # -- 2. scores are real numbers in range -------------------------------------
    for company in companies:
        for key, score in company["scores"].items():
            if not _finite(score) or not (0.0 <= score <= 100.0):
                raise SelfTestError("%s / %s has out-of-range score %r"
                                    % (company["company"], key, score))
            for name, sub in company["sub"][key].items():
                if not _finite(sub) or not (0.0 <= sub <= 1.0):
                    raise SelfTestError("%s / %s / %s sub-score %r outside 0-1"
                                        % (company["company"], key, name, sub))
        conf = company["confidence"]["value"]
        if not _finite(conf) or not (0.0 <= conf <= 1.0):
            raise SelfTestError("%s confidence %r outside 0-1" % (company["company"], conf))
    checks.append("All %d companies x %d profiles score within 0-100 on finite numbers."
                  % (len(companies), len(sellers)))

    # -- 3. the breakdown adds up to the score shown above it --------------------
    for company in companies:
        for key, seller in sellers.items():
            total = sum(company["sub"][key][name] * weight
                        for name, weight in seller["weights"].items())
            recomputed = round(total * 100.0 / sum(seller["weights"].values()), 1)
            if abs(recomputed - company["scores"][key]) > 0.001:
                raise SelfTestError("%s / %s breakdown sums to %.2f but score is %.2f"
                                    % (company["company"], key, recomputed,
                                       company["scores"][key]))
    checks.append("Every component breakdown re-sums to its own score.")

    # -- 4. the recommended action agrees with the two scores it reads -----------
    for company in companies:
        for key in sellers:
            expected = scoring.recommend_action(
                company["scores"][key], company["confidence"]["value"],
                company["addressable_projects"][key])
            if company["actions"][key] != expected:
                raise SelfTestError("%s / %s action %r should be %r"
                                    % (company["company"], key,
                                       company["actions"][key], expected))
            if company["actions"][key] not in dataset["scoring"]["actions"]:
                raise SelfTestError("%s / %s unknown action %r"
                                    % (company["company"], key, company["actions"][key]))
    checks.append("Every recommended action matches the score and confidence it reads.")

    # -- 5. addressable pools are consistent with the queue ----------------------
    for company in companies:
        queue_mw = company["total_queue_mw"]
        for key in sellers:
            addr_mw = company["addressable_mw"][key]
            addr_n = company["addressable_projects"][key]
            if addr_mw > queue_mw + 0.5:
                raise SelfTestError("%s / %s addressable %s MW exceeds queued %s MW"
                                    % (company["company"], key, addr_mw, queue_mw))
            if addr_n > company["active_projects"]:
                raise SelfTestError("%s / %s addressable %d projects exceeds %d held"
                                    % (company["company"], key, addr_n,
                                       company["active_projects"]))
            # A driver must be one of this company's own projects, and addressable.
            driver = company["drivers"][key]
            if driver is None:
                if addr_n:
                    raise SelfTestError("%s / %s has %d addressable projects but no driver"
                                        % (company["company"], key, addr_n))
            else:
                if not any(p["inr"] == driver for p in company["projects"]):
                    raise SelfTestError("%s / %s driver %r is not one of its projects"
                                        % (company["company"], key, driver))
    checks.append("Addressable pools and lead projects are consistent for every profile.")

    # -- 6. projects are not double counted --------------------------------------
    seen = {}
    for company in companies:
        for project in company["projects"]:
            if project["inr"] in seen:
                raise SelfTestError("project %s appears under both %s and %s"
                                    % (project["inr"], seen[project["inr"]],
                                       company["company"]))
            seen[project["inr"]] = company["company"]
        summed = round(sum(p["capacity_mw"] for p in company["projects"]), 1)
        if abs(summed - company["total_queue_mw"]) > 0.5:
            raise SelfTestError("%s project MW sum %s != total_queue_mw %s"
                                % (company["company"], summed, company["total_queue_mw"]))
        if len(company["projects"]) != company["active_projects"]:
            raise SelfTestError("%s holds %d projects but reports %d"
                                % (company["company"], len(company["projects"]),
                                   company["active_projects"]))
    if len(seen) != dataset["meta"]["counts"]["projects"]:
        raise SelfTestError("project census mismatch: %d unique vs %d reported"
                            % (len(seen), dataset["meta"]["counts"]["projects"]))
    checks.append("All %d projects are unique and roll up to their company's totals."
                  % len(seen))

    # -- 7. per-project fields the page depends on -------------------------------
    for company in companies:
        for project in company["projects"]:
            if not _finite(project["viability"]) or not (0.0 <= project["viability"] <= 1.0):
                raise SelfTestError("project %s viability %r outside 0-1"
                                    % (project["inr"], project["viability"]))
            if project["capacity_mw"] <= 0:
                raise SelfTestError("project %s has non-positive capacity" % project["inr"])
            if project["tech"] not in dataset["technologies"]:
                raise SelfTestError("project %s technology %r not in the published list"
                                    % (project["inr"], project["tech"]))
            if project["months_to_cod"] is not None and not _finite(project["months_to_cod"]):
                raise SelfTestError("project %s has a non-finite months_to_cod"
                                    % project["inr"])
            if project["momentum_positive"] < 0 or project["momentum_negative"] < 0:
                raise SelfTestError("project %s has a negative momentum magnitude"
                                    % project["inr"])
    checks.append("Every project carries finite viability, capacity, technology and timing.")

    # -- 8. every technology has a multiplier in every profile -------------------
    for tech in dataset["technologies"]:
        for key, seller in sellers.items():
            if tech not in seller["tech"] and "Other" not in seller["tech"]:
                raise SelfTestError("seller %r has no multiplier for %r and no Other"
                                    % (key, tech))
    checks.append("Every technology in the data has a multiplier in every profile.")

    # -- 9. the sample-data flags are honest -------------------------------------
    meta = dataset["meta"]
    fleet_rows = [c for c in companies if c["fleet_matched"]]
    if meta["eia"]["is_sample"] and any(not c["fleet_is_sample"] for c in fleet_rows):
        raise SelfTestError("EIA is sampled but some fleet matches are not flagged sample")
    if not meta["eia"]["is_sample"] and any(c["fleet_is_sample"] for c in fleet_rows):
        raise SelfTestError("EIA is live but some fleet matches are flagged sample")
    checks.append("Sample-data flags match the sources actually used.")

    # -- 10. a why-now line exists for every company and seller ------------------
    for company in companies:
        for key in sellers:
            line = company["why_now"].get(key)
            if not line or not line.strip().endswith("."):
                raise SelfTestError("%s / %s has an empty or unterminated why-now line"
                                    % (company["company"], key))
            if company["addressable_projects"][key] == 0 and "No project" not in line:
                raise SelfTestError("%s / %s has nothing addressable but claims an "
                                    "opportunity" % (company["company"], key))
    checks.append("Every company has a complete why-now line for every profile.")

    return checks
