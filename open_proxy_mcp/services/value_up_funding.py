"""Price a disclosed shareholder-return rule only with inputs on the same basis."""

from __future__ import annotations

import re
from decimal import Decimal


_YEAR = r"(?:FY\s*|['’])?(?:20)?\d{2}"
_SPAN = re.compile(rf"(?<!\d)({_YEAR})\s*년?\s*(?:부터|[~∼～–-])\s*({_YEAR})\s*(?:년|까지|FY|(?=\s|$))", re.I)
_SINGLE = re.compile(r"(?<!\d)(?:FY\s*(\d{2,4})|['’](\d{2})년?|((?:20)\d{2})\s*년)", re.I)
_MONEY = re.compile(r"(?<![\d.])([\d,]+(?:\.\d+)?)\s*(백만|천만|조|억|만|천)?\s*원")
_SCALE = {"조": 10**12, "억": 10**8, "천만": 10**7, "백만": 10**6, "만": 10**4, "천": 10**3}
_RETURN = re.compile(r"주주\s*환원|환원(?:율|할|을|하|재원)|배당(?:성향|재원|금|을|할)|배당\s*정책")
_FIELDS = (
    (r"잉여\s*현금\s*흐름|Free\s*Cash\s*Flow|\bFCF\b", "fcf_krw", "잉여현금흐름"),
    (
        r"지배(?:기업|주주|회사)(?:의?\s*소유주)?(?:에게)?\s*(?:귀속|지분)?\s*(?:당기)?순이익",
        "ni_ctrl_krw",
        "지배주주 순이익",
    ),
    (r"영업\s*이익(?!률)", "op_krw", "영업이익"),
)
_COMPONENT = {
    "주주환원 규모": "전체",
    "현금배당": "배당",
    "정규배당": "정규배당",
    "자사주 매입·소각": "매입·소각",
    "자사주 매입": "매입",
}


def money(text):
    match = _MONEY.fullmatch(text.strip())
    if match:
        return int(Decimal(match[1].replace(",", "")) * _SCALE.get(match[2], 1))
    return None


def years(text):
    def year(raw):
        return 2000 + int(re.search(r"\d+", raw)[0]) % 100

    span = _SPAN.search(text)
    if span:
        first, last = (year(v) for v in span.groups())
        return list(range(first, last + 1)) if first <= last <= first + 9 else []
    dates = set(year(v) for match in _SINGLE.finditer(text) for v in match.groups() if v)
    return sorted(dates) if len(dates) == 1 else []


def formula_rules(lines, source, page=None):
    rules = []
    for line in lines:
        if not _RETURN.search(line):
            continue
        for clause in re.split(r"(?<=다)\.\s+|[\r\n]", line):
            if not _RETURN.search(clause):
                continue
            # A percentage belongs to the named funding base, never to a nearby ROE or CET1 target.
            matched = None
            for pattern, field, label in _FIELDS:
                match = re.search(
                    r"(?:" + pattern + r")\s*(?:\(.*?\)\s*)?(?:의|대비|중)?\s*(\d+(?:\.\d+)?)\s*%",
                    clause,
                    re.I,
                )
                if match:
                    matched = (field, label, match[1])
                    break
            if not matched and not re.search(
                r"CET1|보통주자본비율|총\s*주주환원율|배당성향|순이익.{0,12}%|FCF.{0,15}%", clause, re.I
            ):
                continue
            if not re.search(r"정책|재원|계획|추진|유지|예정|이상|목표|환원할", clause):
                continue
            if re.search(r"기존 정책 하에서|우선 활용|시행한.{0,22}차감|실시하였", clause):
                continue
            term = years(clause)
            reason = ""
            if not matched:
                reason = "공시 산식의 기준 금액·조건을 추가로 확인해야 합니다."
            elif re.search(
                r"조정|차감|제외|초과분|조건|달성\s*시|상한|한도|별도|개별|평균|이하|미만|최대|[~∼～]\s*\d+(?:\.\d+)?\s*%",
                clause,
            ):
                reason = "공시의 조정·조건 또는 별도 기준을 충족하는 입력값이 필요합니다."
            if not term:
                reason = "산식에 적용할 사업연도를 원문에서 확인해야 합니다."
            field, label, rate = matched or (None, "공시 산식", None)
            component = (
                "전체" if re.search(r"주주\s*환원|환원할|환원\s*재원|(?:를|을)\s*환원", clause) else "배당"
            )
            rules.append(
                dict(
                    kind="formula",
                    component=component,
                    years=term,
                    field=field,
                    label=label,
                    rate=rate,
                    threshold="하한" if "이상" in clause else "기준",
                    annual=bool(re.search(r"매년|매\s*사업연도|각\s*연도", clause)) and "누적" not in clause,
                    reason=reason,
                    quote=clause[:750],
                    source=source,
                    page=page,
                )
            )
    return rules


def policies(events):
    latest = {}
    for e in sorted(events, key=lambda x: (x["date"], x.get("id", ""))):
        if e["stage"] in ("관련성 확인 필요", "발표 예고", "형식 재공시"):
            continue
        rules = list(e.get("formulas", []))
        for row in e.get("observations", []):
            component = _COMPONENT.get(row["metric"])
            if row["role"] != "목표" or not component:
                continue
            term = years(row["period"])
            raw = row["value"]
            match = _MONEY.search(raw)
            if not term or not match or re.search(r"[~∼～–]|이하|미만|초과|최대", raw):
                continue
            rules.append(
                dict(
                    kind="amount",
                    component=component,
                    years=term,
                    label=row["metric"],
                    amount=money(match[0]),
                    threshold="하한" if "이상" in raw else "공시 목표",
                    annual="연간" in row["quote"] or "매년" in row["quote"],
                    reason="",
                    quote=row["quote"],
                    source=row["source"],
                    page=row.get("page"),
                )
            )
        for rule in rules:
            schedules = [[y] for y in rule["years"]] if rule["annual"] and rule["years"] else [rule["years"]]
            for term in schedules:
                unpriced_clause = rule["quote"] if not rule.get("field") and rule["kind"] == "formula" else ""
                key = (rule["kind"], rule["component"], tuple(term), unpriced_clause)
                latest[key] = dict(rule, years=term, date=e["date"])
    for rule in latest.values():
        if rule.get("field") != "fcf_krw" or not rule["years"]:
            continue
        for event in events:
            if event["stage"] == "관련성 확인 필요":
                continue
            for adjustment in event.get("funding_adjustments", []):
                if set(rule["years"]) == set(adjustment["years"]):
                    rule["reason"] = "회사 기준 현금흐름 조정액 미확인 · " + adjustment["quote"]
                    rule["adjustment_source"] = adjustment["source"]
    return sorted(
        latest.values(),
        key=lambda r: (
            bool(r["years"]),
            max(r["years"], default=0),
            r["component"] == "전체",
            r["kind"] == "amount",
            r["date"],
        ),
        reverse=True,
    )


def valuation(policy, estimates, end):
    if policy["reason"]:
        return None, [], policy["reason"]
    if policy["kind"] == "amount":
        return policy["amount"], [], ""
    inputs = []
    for year in policy["years"]:
        candidates = [
            r
            for r in estimates or []
            if r.get("period_type") == "FY"
            and re.match(rf"^{year}[./-]", str(r.get("period", "")))
            and r.get("as_of")
            and str(r["as_of"])[:10].replace("-", "") <= end
            and not r.get("basis_conflict")
            and "연결" in str(r.get("basis"))
            and r.get(policy["field"]) is not None
        ]
        if not candidates:
            inputs.append(dict(year=year, value=None))
            continue
        r = max(candidates, key=lambda r: (str(r["as_of"]), not r.get("is_estimate")))
        inputs.append(
            dict(
                year=year,
                value=int(r[policy["field"]]),
                estimate=bool(r["is_estimate"]),
                as_of=str(r["as_of"])[:10],
                basis=r["basis"],
            )
        )
    missing = [str(i["year"]) for i in inputs if i["value"] is None]
    if missing:
        return None, inputs, "같은 기준의 연간 입력 미확인 · " + ", ".join(missing)
    amount = int(sum(i["value"] for i in inputs) * Decimal(policy["rate"]) / 100)
    if amount < 0:
        return None, inputs, "음수 재원의 처리 기준을 원문에서 확인해야 합니다."
    return amount, inputs, ""


def matching_activity(ledger, years, component):
    return [
        r
        for r in ledger
        if r["year"] in years
        and (
            component == "전체"
            or r["component"] == component
            or component == "매입"
            and r["component"] == "매입·소각"
        )
    ]


def calculate(policy, estimates, ledger, end, warnings, historical_pairs=()):
    amount, inputs, reason = valuation(policy, estimates, end)
    component = policy["component"]
    relevant = matching_activity(ledger, policy["years"], component)
    # Regular-only policy cannot absorb special dividends unless the source distinguishes the split.
    covered = set()
    for pair in sorted(historical_pairs, key=lambda p: (len(p["years"]), p["date"]), reverse=True):
        term = set(pair["years"])
        if (
            not term
            or not term.issubset(policy["years"])
            or term & covered
            or component not in {"전체", "배당", "매입", "매입·소각"}
        ):
            continue
        if component == "매입·소각" and "소각" not in pair["quote"]:
            continue
        covered.update(term)
        relevant = [r for r in relevant if r["year"] not in term]
        for part, field in (("배당", "dividend"), ("매입", "buyback")):
            if component in ("전체", part) or component == "매입·소각" and part == "매입":
                relevant.append(
                    dict(
                        component=part,
                        year=None,
                        years=pair["years"],
                        date=pair["date"],
                        executed=pair[field],
                        approved=0,
                        sources=[pair["source"]],
                        aggregate=True,
                    )
                )
    executed = sum(r["executed"] for r in relevant) if relevant else None
    resolved = sum(r["approved"] for r in relevant) if relevant else None
    remaining = max(0, amount - executed - resolved) if amount is not None and executed is not None else None
    return dict(
        policy,
        target=amount,
        inputs=inputs,
        reason=reason,
        executed=executed,
        approved=resolved,
        remaining=remaining,
        remaining_after_execution=max(0, amount - executed) if remaining is not None else None,
        estimate=any(i.get("estimate") for i in inputs),
        evidence=relevant,
        coverage="조회된 결의·집행 근거 기준" if not warnings else "일부 자료 미확인 · 확인된 금액 기준",
    )


def funding_adjustments(lines, source):
    out = []
    for i, line in enumerate(lines):
        if not re.search(r"(?:FCF|잉여현금흐름).{0,12}산정\s*시", line, re.I):
            continue
        snippet = " ".join(lines[i : i + 5])
        adj = re.search(r"^.{0,200}?(?:차감|제외)", snippet)
        if adj:
            term = next(
                (years(s) for s in lines if re.search(r"주주\s*환원\s*정책", s) and len(years(s)) > 1), []
            )
            out.append(dict(years=term, quote=adj[0], source=source))
    return out


def allocation_statements(lines, source, page=None):
    """Preserve stated mix, including per-share guidance, and matched historical pairs."""
    out = []
    for index, line in enumerate(lines):
        if re.search(r"주주환원\s*잔여\s*재원", line):
            discussion = " ".join(lines[index : index + 3])
            if re.search(r"[\d.]+\s*[~∼]\s*[\d.]+조원", discussion):
                out.append(
                    dict(
                        quote=discussion[:600],
                        source=source,
                        page=page,
                        years=[],
                        dividend=None,
                        buyback=None,
                    )
                )
        if not re.search(r"현금\s*배당|정규\s*배당|고정\s*배당|특별\s*배당|주당|자사주|자기주식", line):
            continue
        if not re.search(r"\d\s*(?:%|조|억|원)|종합적으로 고려|배분|병행", line):
            continue
        quote = line.strip()
        if (
            re.search(r"(?:및|와|과)\s*$", quote)
            and index + 1 < len(lines)
            and re.search(r"자사주|자기주식|배당", lines[index + 1])
        ):
            quote += " " + lines[index + 1]
        term = years(quote)
        amt = r"([\d,.]+\s*(?:조|억|백만|만)\s*원)"
        cash = re.search(r"현금\s*배당(?:금)?\s*" + amt, quote)
        buy = re.search(r"(?:자사주|자기주식)\s*(?:매입|취득)(?:\s*[·ㆍ/]\s*소각)?\s*" + amt, quote)
        weights = {}
        if re.search(r"환원\s*(?:재원|금액|액|규모|총액)", quote) and not re.search(
            r"이상|이하|최대|최소|내외|수준|성향|순이익|현금흐름", quote
        ):
            for name, pattern in (
                ("dividend", r"(?:현금)?배당"),
                ("buyback", r"(?:자사주|자기주식)\s*(?:취득|매입)(?:[·/]소각)?"),
            ):
                for form in (
                    r"(\d+(?:\.\d+)?)\s*%\s*(?:는|를|은|을)\s*" + pattern,
                    pattern + r"(?:에|으로)?\s*(\d+(?:\.\d+)?)\s*%",
                ):
                    match = re.search(form, quote)
                    if match:
                        weights[name] = match[1]
                        break
        out.append(
            dict(
                quote=quote[:650],
                weights=weights,
                source=source,
                page=page,
                years=term,
                dividend=money(cash[1]) if cash else None,
                buyback=money(buy[1]) if buy else None,
            )
        )
    return out


def reported_allocations(events):
    """Reported allocations and historical comparisons have separate provenance."""
    reported = []
    pairs = {}
    for event in sorted(events, key=lambda e: e["date"], reverse=True):
        if event["stage"] in ("관련성 확인 필요", "형식 재공시", "발표 예고"):
            continue
        for s in event.get("allocations", []):
            item = dict(s, date=event["date"])
            if any(r["quote"] == s["quote"] for r in reported):
                continue
            reported.append(item)
            term = s["years"]
            if (
                term
                and max(term) < int(event["date"][:4])
                and s["dividend"] is not None
                and s["buyback"] is not None
                and not re.search(r"목표|예정|계획|이상|전망|예상", s["quote"])
            ):
                pairs.setdefault(tuple(term), item)
    return reported, pairs


def distribution(reported, pairs, rules, ledger, estimates, end):
    periods = {}
    for row in ledger:
        if row["year"] is None:
            continue
        y = periods.setdefault(
            row["year"],
            dict(
                year=row["year"],
                dividend=None,
                buyback=None,
                approved_dividend=None,
                approved_buyback=None,
                sources=[],
            ),
        )
        name = "dividend" if row["component"] == "배당" else "buyback"
        y[name] = (y[name] or 0) + row["executed"]
        y["approved_" + name] = (y["approved_" + name] or 0) + row["approved"]
        y["sources"].extend(link for link in row["sources"] if link not in y["sources"])
    dps = {}
    for r in estimates or []:
        if (
            r.get("period_type") != "FY"
            or r.get("dps_krw") is None
            or r.get("basis_conflict")
            or not r.get("as_of")
        ):
            continue
        if str(r["as_of"])[:10].replace("-", "") > end:
            continue
        dps[str(r["period"])] = dict(
            period=r["period"],
            dps=int(r["dps_krw"]),
            estimate=bool(r["is_estimate"]),
            date=str(r["as_of"])[:10],
        )
    # Individual transactions are a sample. Only use a closed year with verified
    # cash on both legs and no unresolved resolutions, and label this weaker basis.
    samples = [
        dict(
            years=[r["year"]], dividend=r["dividend"], buyback=r["buyback"], sources=r["sources"], sample=True
        )
        for r in periods.values()
        if r["year"] < int(end[:4])
        and r["dividend"]
        and r["buyback"]
        and not r["approved_dividend"]
        and not r["approved_buyback"]
    ]
    splits = []
    stated_splits = []
    for rule in rules:
        if rule["component"] != "전체" or not rule["years"] or rule["target"] is None:
            continue
        allocation = next(
            (
                s
                for s in reported
                if s["years"] == rule["years"]
                and s.get("weights")
                and sum(Decimal(p) for p in s["weights"].values()) <= 100
            ),
            None,
        )
        if allocation:
            parts = {
                name: int(rule["target"] * Decimal(ratio) / 100)
                for name, ratio in allocation["weights"].items()
            }
            stated_splits.append(
                dict(
                    years=rule["years"],
                    kind=rule["kind"],
                    target=rule["target"],
                    **parts,
                    unallocated=rule["target"] - sum(parts.values()),
                    base=allocation,
                )
            )
        prior = max(
            (p for t, p in pairs.items() if max(t) < min(rule["years"]) and p["dividend"] + p["buyback"] > 0),
            key=lambda p: max(p["years"]),
            default=None,
        )
        if not prior:
            prior = max(
                (s for s in samples if max(s["years"]) < min(rule["years"])),
                key=lambda s: max(s["years"]),
                default=None,
            )
        if prior:
            legs = [
                p
                for p in rules
                if p["years"] == rule["years"]
                and p["kind"] == "amount"
                and p["component"] in ("배당", "정규배당", "매입", "매입·소각")
            ]
            if any(p["threshold"] != "하한" for p in legs):
                continue
            floors = {}
            for p in legs:
                leg = "dividend" if p["component"] in ("정규배당", "배당") else "buyback"
                floors[leg] = max(floors.get(leg, 0), p["target"])
            discretionary = rule["target"] - sum(floors.values())
            if discretionary < 0:
                continue
            cash = floors.get("dividend", 0) + discretionary * prior["dividend"] // (
                prior["dividend"] + prior["buyback"]
            )
            splits.append(
                dict(
                    years=rule["years"],
                    kind=rule["kind"],
                    target=rule["target"],
                    dividend=cash,
                    buyback=rule["target"] - cash,
                    after_floors=bool(floors),
                    base=prior,
                )
            )
    return dict(
        statements=reported[:30],
        historic_pairs=list(pairs.values()),
        history=sorted(periods.values(), key=lambda r: -r["year"]),
        dps=sorted(dps.values(), key=lambda r: r["period"]),
        scenarios=splits,
        stated_splits=stated_splits,
    )
