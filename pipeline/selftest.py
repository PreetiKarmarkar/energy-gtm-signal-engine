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
    # Per-company values ship as arrays indexed by seller_order / component_order
    # rather than as maps keyed by name, because the names cost more than the numbers
    # at this scale. Resolve the indices once here so every check below reads by name.
    order = dataset["scoring"]["seller_order"]
    components = dataset["scoring"]["component_order"]
    si = {key: i for i, key in enumerate(order)}
    ci = {name: i for i, name in enumerate(components)}
    if sorted(order) != sorted(sellers):
        raise SelfTestError("seller_order and the seller profiles disagree")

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
        for key in order:
            score = company["scores"][si[key]]
            if not _finite(score) or not (0.0 <= score <= 100.0):
                raise SelfTestError("%s / %s has out-of-range score %r"
                                    % (company["company"], key, score))
            for name in components:
                sub = company["sub"][si[key]][ci[name]]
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
            total = sum(company["sub"][si[key]][ci[name]] * weight
                        for name, weight in seller["weights"].items())
            recomputed = round(total * 100.0 / sum(seller["weights"].values()), 1)
            if abs(recomputed - company["scores"][si[key]]) > 0.001:
                raise SelfTestError("%s / %s breakdown sums to %.2f but score is %.2f"
                                    % (company["company"], key, recomputed,
                                       company["scores"][si[key]]))
    checks.append("Every component breakdown re-sums to its own score.")

    # -- 4. the recommended action agrees with the two scores it reads -----------
    for company in companies:
        for key in sellers:
            expected = scoring.recommend_action(
                company["scores"][si[key]], company["confidence"]["value"],
                company["addressable_projects"][si[key]])
            if company["actions"][si[key]] != expected:
                raise SelfTestError("%s / %s action %r should be %r"
                                    % (company["company"], key,
                                       company["actions"][si[key]], expected))
            if company["actions"][si[key]] not in dataset["scoring"]["actions"]:
                raise SelfTestError("%s / %s unknown action %r"
                                    % (company["company"], key,
                                       company["actions"][si[key]]))
    checks.append("Every recommended action matches the score and confidence it reads.")

    # -- 5. addressable pools are consistent with the queue ----------------------
    for company in companies:
        held_mw = (company["total_queue_mw"] + company["operating_mw"]
                   + company["planned_mw"])
        held_n = (company["active_projects"] + company["operating_plants"]
                  + company["planned_assets"])
        for key in sellers:
            addr_mw = company["addressable_mw"][si[key]]
            addr_n = company["addressable_projects"][si[key]]
            if addr_mw > held_mw + 0.5:
                raise SelfTestError("%s / %s addressable %s MW exceeds the %s MW held"
                                    % (company["company"], key, addr_mw, held_mw))
            if addr_n > held_n:
                raise SelfTestError("%s / %s addressable %d assets exceeds %d held"
                                    % (company["company"], key, addr_n, held_n))
            # A driver must be one of this company's own projects, and addressable.
            driver = company["drivers"][si[key]]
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
        # Each class rolls up to its own total. Checking the combined sum would let
        # a queued project and an operating plant trade places unnoticed.
        queued = [p for p in company["projects"]
                  if p.get("asset_state", "queued") == "queued"]
        running = [p for p in company["projects"] if p.get("asset_state") == "operating"]
        planned = [p for p in company["projects"] if p.get("asset_state") == "planned"]
        q_sum = round(sum(p["capacity_mw"] for p in queued), 1)
        o_sum = round(sum(p["capacity_mw"] for p in running), 1)
        p_sum = round(sum(p["capacity_mw"] for p in planned), 1)
        if abs(q_sum - company["total_queue_mw"]) > 0.5:
            raise SelfTestError("%s queued MW sum %s != total_queue_mw %s"
                                % (company["company"], q_sum, company["total_queue_mw"]))
        if abs(o_sum - company["operating_mw"]) > 0.5:
            raise SelfTestError("%s operating MW sum %s != operating_mw %s"
                                % (company["company"], o_sum, company["operating_mw"]))
        if len(queued) != company["active_projects"]:
            raise SelfTestError("%s holds %d queued projects but reports %d"
                                % (company["company"], len(queued),
                                   company["active_projects"]))
        if len(running) != company["operating_plants"]:
            raise SelfTestError("%s holds %d operating plants but reports %d"
                                % (company["company"], len(running),
                                   company["operating_plants"]))
        if abs(p_sum - company["planned_mw"]) > 0.5:
            raise SelfTestError("%s planned MW sum %s != planned_mw %s"
                                % (company["company"], p_sum, company["planned_mw"]))
        if len(planned) != company["planned_assets"]:
            raise SelfTestError("%s holds %d planned assets but reports %d"
                                % (company["company"], len(planned),
                                   company["planned_assets"]))
    expected_rows = (dataset["meta"]["counts"]["projects"]
                     + dataset["meta"]["counts"]["operating_plants"]
                     + dataset["meta"]["counts"]["planned_assets"])
    if len(seen) != expected_rows:
        raise SelfTestError("asset census mismatch: %d unique vs %d reported"
                            % (len(seen), expected_rows))
    checks.append("All %d assets are unique and roll up to their company's totals, "
                  "each class to its own." % len(seen))

    # -- 7. per-project fields the page depends on -------------------------------
    for company in companies:
        for project in company["projects"]:
            if project["capacity_mw"] <= 0:
                raise SelfTestError("project %s has non-positive capacity" % project["inr"])
            if project["tech"] not in dataset["technologies"]:
                raise SelfTestError("project %s technology %r not in the published list"
                                    % (project["inr"], project["tech"]))
            if not isinstance(project.get("fit"), int):
                raise SelfTestError("asset %s ships no addressability mask, so the "
                                    "page could not scope a geographic filter"
                                    % project["inr"])
    checks.append("Every asset carries capacity, technology, geography and an "
                  "addressability mask.")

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

    # -- 10. prose exists exactly where there is an opening, and nowhere else ----
    # Generated copy is now sparse on purpose: a seller/company pair with nothing
    # addressable gets one sentence from meta rather than a tailored paragraph. The
    # invariant is therefore two-sided -- prose present whenever there is an opening,
    # and absent whenever there is not. A missing line would leave a blank screen; a
    # present one would be the product describing an opportunity that does not exist.
    # "all" is a comparison view, not a pitch: it has no seller copy by design, so it
    # is held to the why-now line only.
    cards = set(dataset["scoring"]["card_order"])
    for company in companies:
        for key in order:
            i = si[key]
            qualified = company["actions"][i] != "deprioritize"
            # The why-now line is the account list's own column, so it must exist
            # for every recommended account and for no deprioritized one. The
            # tailored pitch is budgeted (meta.pitch_coverage) and so is only
            # checked one way: it may be absent, but never present without an
            # opening behind it.
            text = company["why_now"][i]
            if qualified and not (text or "").strip():
                raise SelfTestError("%s / %s is a recommended account but has no "
                                    "why-now line" % (company["company"], key))
            if not qualified and text is not None:
                raise SelfTestError("%s / %s is deprioritized but carries a why-now "
                                    "line, which the product should not be writing"
                                    % (company["company"], key))
            if text and not text.strip().endswith("."):
                raise SelfTestError("%s / %s why-now line is unterminated"
                                    % (company["company"], key))
            # The account list reads "signal", not why_now -- a compressed version
            # of the same driver, following the account list's own existence rule
            # (present for every recommended account, absent for every
            # deprioritized one) but not its grammar: a fact-tag is not a sentence,
            # so it carries no period, and it is held to a hard word budget instead.
            signal = company["signal"][i]
            if qualified and not (signal or "").strip():
                raise SelfTestError("%s / %s is a recommended account but has no "
                                    "signal" % (company["company"], key))
            if not qualified and signal is not None:
                raise SelfTestError("%s / %s is deprioritized but carries a signal"
                                    % (company["company"], key))
            if signal and len([w for w in signal.split() if w != "·"]) > 8:
                raise SelfTestError("%s / %s signal is over the 8-word budget: %r"
                                    % (company["company"], key, signal))
            if key in cards:
                for field in ("need", "draft"):
                    pitch = company[field][i]
                    if pitch is not None and not qualified:
                        raise SelfTestError("%s / %s is deprioritized but carries a %s"
                                            % (company["company"], key, field))
                    if pitch is not None and not pitch.strip():
                        raise SelfTestError("%s / %s ships an empty %s"
                                            % (company["company"], key, field))
                need_pitch = company["need"][i]
                bullets = company["need_bullets"][i]
                if bullets is not None and not qualified:
                    raise SelfTestError("%s / %s is deprioritized but carries "
                                        "need_bullets" % (company["company"], key))
                if bullets is not None and (
                        not bullets or any(not b.strip() for b in bullets)):
                    raise SelfTestError("%s / %s ships an empty need_bullets entry"
                                        % (company["company"], key))
                # need and need_bullets are two views of one fact set, generated
                # together in build.py from the same scored pair; they are pruned
                # to the same pitch budget there, and checked here as one
                # invariant so the two can never drift to disagreeing presence.
                if (need_pitch is not None) != (bullets is not None):
                    raise SelfTestError("%s / %s need and need_bullets disagree on "
                                        "whether this pair was budgeted a pitch"
                                        % (company["company"], key))
            if company["details"][i] is not None and not qualified:
                raise SelfTestError("%s / %s is deprioritized but ships score detail"
                                    % (company["company"], key))
    for field in ("why_now", "need", "draft"):
        if not dataset["meta"]["no_opportunity"].get(field):
            raise SelfTestError("meta.no_opportunity is missing %r, so the page would "
                                "have nothing to show for an empty pair" % field)
    checks.append("Generated copy is present for every recommended account and "
                  "absent for every deprioritized one, with a pipeline-written "
                  "fallback for the rest.")

    # -- 11. the three asset classes are well formed -----------------------------
    for company in companies:
        for row in company["projects"]:
            state = row.get("asset_state")
            if state not in ("queued", "operating", "planned"):
                raise SelfTestError("asset %s has unknown asset_state %r"
                                    % (row["inr"], state))
            if state == "operating":
                if row.get("age_years") is not None and row["age_years"] < 0:
                    raise SelfTestError("operating plant %s has negative age %r"
                                        % (row["inr"], row["age_years"]))
            else:
                if row.get("age_years") is not None:
                    raise SelfTestError("%s asset %s carries an age, which belongs to "
                                        "operating plant only" % (state, row["inr"]))
            if state == "planned":
                # A planned asset's whole claim is that someone has filed a date and
                # a stage for it. Without both it is an assertion, not evidence.
                if not row.get("cod"):
                    raise SelfTestError("planned asset %s has no operation date"
                                        % row["inr"])
                if not (row.get("stage") or "").strip():
                    raise SelfTestError("planned asset %s has no stage" % row["inr"])
    checks.append("Every asset is a well-formed member of its class.")

    # -- 12. no seller is ever shown an asset class it does not sell to ----------
    # The guard that keeps an equipment-repair seller away from a project that does
    # not exist yet, and a storage-hardware seller away from a 1970s hydro plant.
    for company in companies:
        for key, seller in sellers.items():
            allowed = set(seller["asset_states"])
            driver = company["drivers"][si[key]]
            if driver is None:
                continue
            row = next(p for p in company["projects"] if p["inr"] == driver)
            if row.get("asset_state") not in allowed:
                raise SelfTestError("%s / %s leads with a %s asset but sells only to %s"
                                    % (company["company"], key,
                                       row.get("asset_state"), sorted(allowed)))
    checks.append("No profile leads with an asset class it does not sell to.")

    # -- 13. components that carry no information are weighted at zero -----------
    # Viability is the constant 1.0 for an operating plant and momentum is
    # unmeasurable from a single snapshot. A profile that sells only to operating
    # assets must therefore weight both at zero: any other weight would add the same
    # number to every account, discriminating between none of them while making the
    # totals incomparable with the queue profiles. Asserted so it cannot be undone by
    # a later edit without the build failing.
    for key, seller in sellers.items():
        if list(seller["asset_states"]) == ["operating"]:
            for name in ("viability", "momentum"):
                if seller["weights"].get(name, 0) != 0:
                    raise SelfTestError(
                        "operating-only profile %r weights %s at %s; it carries no "
                        "information for an asset that already exists"
                        % (key, name, seller["weights"][name]))
    checks.append("Operating-only profiles put no weight on components that cannot "
                  "discriminate.")

    # -- 14. the coverage claim matches the data actually loaded -----------------
    coverage = dataset["meta"]["coverage"]
    op_states = coverage["operating"]["states"]
    if len(op_states) != dataset["meta"]["counts"]["states"] and len(op_states) > 1:
        # The queue contributes states too, so operating states must be a subset.
        if not set(op_states) <= set(dataset["meta"]["states"]):
            raise SelfTestError("coverage names states absent from the data: %s"
                                % sorted(set(op_states) - set(dataset["meta"]["states"])))
    claims_national = "National coverage" in coverage["claim"]
    if claims_national and len(op_states) <= 40:
        raise SelfTestError("dataset claims national coverage on %d states"
                            % len(op_states))
    if dataset["meta"]["eia"]["is_sample"] and claims_national:
        raise SelfTestError("dataset claims national coverage while the operating "
                            "fleet is bundled sample data")
    checks.append("The coverage claim is consistent with the %d states actually "
                  "loaded." % len(op_states))

    # -- 15. every supported seller is a real profile, and the taxonomy is whole --
    scoring_block = dataset["scoring"]
    grouped = [k for g in scoring_block["groups"] for k in g["sellers"]]
    if sorted(grouped) != sorted(scoring_block["card_order"]):
        raise SelfTestError("the grouped seller list and the flat card order disagree")
    for key in grouped:
        if key not in sellers:
            raise SelfTestError("group lists %r, which is not a scoring profile" % key)
    supported = len(scoring_block["card_order"])
    unsupported = len(scoring_block["unsupported_sellers"])
    # The taxonomy began as 30 subcategories across 8 categories. Finance & Insurance
    # and its 3 subcategories were removed from the product's scope -- a decision, not
    # a data gap -- leaving 27. Backup and standby generation was then added as a
    # subcategory of its own, which the original taxonomy did not have, giving 28.
    # The number is pinned so a subcategory cannot be added or dropped silently:
    # changing it should take a deliberate edit here.
    if supported + unsupported != 28:
        raise SelfTestError("taxonomy covers %d subcategories, not the 28 in scope"
                            % (supported + unsupported))
    if any(g["key"] == "finance" for g in scoring_block["groups"]) or \
            any(u["group"] == "finance" for u in scoring_block["unsupported_sellers"]):
        raise SelfTestError("Finance & Insurance was removed from scope but is still "
                            "in the taxonomy")
    for entry in scoring_block["unsupported_sellers"]:
        if not entry.get("why", "").strip():
            raise SelfTestError("unsupported category %r ships without a reason, which "
                                "is the one thing it must carry" % entry.get("label"))
    checks.append("Taxonomy is complete: %d supported, %d declared unsupported with a "
                  "stated reason." % (supported, unsupported))

    # ---- 16. No published count claims more accounts than exist ----------------
    # Screen 1 once advertised "5,276 qualified accounts" for a three-product
    # category, by summing the per-product counts -- in a dataset of 2,963
    # companies. A seller reading that is being told the tool covers roughly twice
    # the market it actually holds.
    total = len(companies)
    by_seller = dataset["meta"]["counts"]["qualified_by_seller"]
    by_group = dataset["meta"]["counts"].get("qualified_by_group") or {}
    for group in dataset["scoring"]["groups"]:
        n = by_group.get(group["key"])
        if n is None:
            raise SelfTestError("category %r publishes no distinct account count, so "
                                "screen 1 has nothing honest to show"
                                % group["label"])
        if n > total:
            raise SelfTestError("category %r claims %d qualified accounts out of %d "
                                "companies" % (group["label"], n, total))
        widest = max(by_seller[k] for k in group["sellers"])
        if n < widest:
            raise SelfTestError("category %r claims %d accounts, fewer than its own "
                                "widest product's %d" % (group["label"], n, widest))
    for key, n in by_seller.items():
        if n > total:
            raise SelfTestError("product %r claims %d qualified accounts out of %d "
                                "companies" % (key, n, total))
    checks.append("No published account count exceeds the %d companies in the "
                  "dataset." % total)

    # ---- 17. per-seller asset predicates are actually honoured -----------------
    # Some markets are not defined by technology. Backup generation is an engine
    # owned by a facility, and a filed retirement ends a service opportunity. Those
    # rules live on the profile as `requires` and `excludes`, and they decide both
    # addressability and the ICP denominator -- so a silent regression would quietly
    # sell standby generators to merchant power plants. Checked against the assets
    # the page can actually reach.
    order = dataset["scoring"]["seller_order"]
    for key, seller in sellers.items():
        need, bar = seller.get("requires"), seller.get("excludes")
        if not need and not bar:
            continue
        idx = order.index(key)
        for company in companies:
            for row in company["projects"]:
                if not (row.get("fit", 0) >> idx) & 1:
                    continue
                if need and not row.get(need):
                    raise SelfTestError(
                        "%s / %s is addressable on asset %s, which does not satisfy "
                        "the profile's own %r test"
                        % (company["company"], key, row["inr"], need))
                if bar and row.get(bar):
                    raise SelfTestError(
                        "%s / %s is addressable on asset %s, which the profile's %r "
                        "rule excludes" % (company["company"], key, row["inr"], bar))
    gated = [k for k, v in sellers.items() if v.get("requires") or v.get("excludes")]
    checks.append("Asset predicates are honoured for the %d profile%s that declare "
                  "one." % (len(gated), "" if len(gated) == 1 else "s"))

    # ---- 18. the planned pipeline never double counts the ERCOT queue ----------
    # EIA lists planned generators in ERCOT too. They are dropped at ingest, because
    # the queue holds the same projects with stage, interconnection agreements and
    # month-over-month movement. If that filter ever lapses, Texas development would
    # be counted twice under two identities, which is the kind of error that inflates
    # every Texas number in the product at once.
    # The test is on the balancing authority, not the state. Texas spans ERCOT, SPP,
    # WECC and MISO, so a planned project in El Paso or the Panhandle is in Texas and
    # is not in the ERCOT queue -- checking by state would wrongly drop it.
    covered_ba = {row.get("ba") for company in companies for row in company["projects"]
                  if row.get("asset_state") == "queued"} - {None, ""}
    for company in companies:
        for row in company["projects"]:
            if row.get("asset_state") != "planned":
                continue
            if row.get("kind") in ("uprate", "repower"):
                continue  # a modification at an existing plant, not a queue project
            if row.get("ba") in covered_ba:
                raise SelfTestError(
                    "planned asset %s sits in balancing authority %s, which the "
                    "interconnection queue already covers, so it would be counted "
                    "twice" % (row["inr"], row.get("ba")))
    checks.append("No planned asset duplicates a market the queue already covers "
                  "(%s)." % ", ".join(sorted(covered_ba)))

    return checks
