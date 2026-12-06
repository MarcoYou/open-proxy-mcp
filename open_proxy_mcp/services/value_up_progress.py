"""Reconcile multi-year return policies with fiscal-year targets and disclosed activity."""

from decimal import Decimal

from .value_up_funding import matching_activity


def _benchmark(amount, basis, source, executed, approved, **metadata):
    def percent(value):
        return (
            round(100 * value / amount, 2)
            if amount is not None and amount > 0 and value is not None
            else None
        )

    return dict(
        amount=amount,
        basis=basis,
        source=source,
        executed_pct=percent(executed),
        committed_pct=percent(executed + approved if executed is not None else None),
        **metadata,
    )


def _contributions(policy):
    # Use cumulative rounding so signed annual contributions reconcile to the priced policy, to the won.
    allocated = Decimal(0)
    values = {}
    for row in policy["inputs"]:
        if row["value"] is not None:
            previous = int(allocated)
            allocated += Decimal(row["value"]) * Decimal(policy["rate"]) / 100
            values[row["year"]] = int(allocated) - previous
    return values


def _activity(rows, *, quarterly=False):
    activity = {}
    for item in rows:
        years = tuple(item.get("years") or [item["year"]])
        key = years
        if quarterly:
            if len(years) != 1 or item.get("quarter") not in (1, 2, 3, 4):
                continue
            key = (years[0], item["quarter"])
        group = activity.setdefault(
            key, dict(years=list(years), executed=0, approved=0, sources=[])
        )
        group["executed"] += item["executed"]
        group["approved"] += item["approved"]
        for url in item["sources"]:
            if url not in group["sources"]:
                group["sources"].append(url)
    return activity


def _annual_targets(policy, policies):
    targets = {}
    for row in sorted(policies, key=lambda r: (r["kind"] == "amount", r["date"])):
        if (
            len(row["years"]) == 1
            and row["years"][0] in policy["years"]
            and row["component"] == policy["component"]
            and (
                not row.get("accounting_basis")
                or not policy.get("accounting_basis")
                or row["accounting_basis"] == policy["accounting_basis"]
            )
            and (
                row["kind"] == "amount"
                or policy["kind"] == "amount"
                or (
                    row.get("field") == policy.get("field")
                    and (row.get("accounting_basis") or "연결")
                    == (policy.get("accounting_basis") or "연결")
                )
            )
            and row["target"] is not None
        ):
            targets[row["years"][0]] = row
    return targets


def multiyear_progress(policy, policies, ledger=()):
    years = policy["years"]
    activity = _activity(policy["evidence"])
    # A multi-year filing takes precedence in the waterfall. Independently verified
    # single-year transactions can still supply the numerator for the annual view.
    rows = matching_activity(ledger, years, policy["component"])
    transactions = _activity(rows)
    quarters = _activity(rows, quarterly=True)
    targets = (
        _annual_targets(policy, policies) if len(years) > 1 else {years[0]: policy}
    )
    contributions = _contributions(policy)
    inputs = {i["year"]: i for i in policy["inputs"]}
    unassigned = [y for y in years if y not in targets]
    # Disclosed annual targets are reference amounts. Distribute only the balance of a fixed total.
    allocation = {}
    if policy["kind"] == "amount" and unassigned and policy["target"] is not None:
        balance = policy["target"] - sum(r["target"] for r in targets.values())
        if balance >= 0:
            share, extra = divmod(balance, len(unassigned))
            allocation = {y: share + int(i < extra) for i, y in enumerate(unassigned)}

    annual = []
    for year in years:
        proof = activity.get((year,), transactions.get((year,), {}))
        executed, approved = proof.get("executed"), proof.get("approved")
        target = targets.get(year)
        stated = None
        if target and target["target"] is not None:
            stated = _benchmark(
                target["target"],
                "annual_amount" if target["kind"] == "amount" else "annual_formula",
                target["source"],
                executed,
                approved,
                estimate=target["estimate"],
                input_sources=[i.get("source") or ("컨센서스" if i.get("estimate") else "")
                               for i in target.get("inputs", []) if i.get("value") is not None],
                threshold=target["threshold"],
                date=target["date"],
            )
        modeled = None
        if year in contributions and len(years) > 1:
            value = inputs[year]
            modeled = _benchmark(
                contributions[year],
                "policy_formula",
                policy["source"],
                executed,
                approved,
                estimate=value["estimate"],
                input_sources=[value.get("source") or ("컨센서스" if value["estimate"] else "")],
                date=value["as_of"],
                input=value["value"],
                rate=policy["rate"],
                field_label=policy["label"],
            )
        elif year in allocation:
            modeled = _benchmark(
                allocation[year],
                "balance_pace" if targets else "equal_pace",
                policy["source"],
                executed,
                approved,
                estimate=True,
                date=policy["date"],
            )
        quarter_rows = []
        for number in range(1, 5):
            data = quarters.get((year, number), {})
            quarter_rows.append(
                dict(
                    quarter=number,
                    executed=data.get("executed"),
                    approved=data.get("approved"),
                    sources=data.get("sources", []),
                )
            )
        annual.append(
            dict(
                year=year,
                executed=executed,
                approved=approved,
                sources=proof.get("sources", []),
                quarters=quarter_rows,
                separate_transactions=bool(proof and (year,) not in activity),
                disclosed=stated,
                modeled=modeled,
            )
        )

    outlook = policy.get("outlook")
    guidance = (outlook.get("annual") or (outlook if len(years) == 1 else None)) if outlook else None
    if guidance:
        for point in annual:
            if guidance["years"] == [point["year"]] and not point["disclosed"]:
                point["disclosed"] = _benchmark(
                    (guidance["low"] + guidance["high"]) // 2, "annual_outlook", guidance["source"],
                    point["executed"], point["approved"], estimate=True, date=guidance["date"],
                    low=guidance["low"], high=guidance["high"],
                )
    grouped = sorted(activity.values(), key=lambda r: r["years"])
    # A missing last-year consensus does not invalidate the amounts known for earlier years.
    opening = policy["target"]
    basis = "policy"
    if outlook:
        opening = (outlook["low"] + outlook["high"]) // 2
        basis = "issuer_outlook"
    elif opening is None:
        missing = set(years) - contributions.keys()
        if contributions and missing:
            opening, basis = sum(contributions.values()), "known_inputs"
        else:
            basis = "activity_only"
    total_spent = policy["executed"]
    if basis == "known_inputs":
        estimated = any(inputs[year].get("estimate", False) for year in contributions)
    else:
        estimated = basis == "issuer_outlook" or (basis == "policy" and bool(policy.get("estimate")))
    closing = (
        opening - total_spent - policy["approved"]
        if opening is not None and total_spent is not None
        else None
    )
    return dict(
        annual=annual,
        waterfall=dict(
            opening=opening,
            basis=basis,
            estimated=estimated,
            activity=grouped,
            closing=closing,
            contribution_years=list(contributions),
        ),
    )
