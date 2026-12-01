"""Annual reported return rates and like-for-like funding inputs from filings."""

import re
from decimal import Decimal

from bs4 import BeautifulSoup

from .controlling_ni import _total_ni, controlling_ni
from .value_up_funding import money, years


def disclosed_inputs(lines, source, date):
    """Only an explicitly reported KRW denominator for a single fiscal year."""
    result = []
    for line in lines:
        match = re.fullmatch(
            r"\s*[-•]?\s*(?:FY\s*)?(20\d{2})(?:년(?:\s*사업연도)?)?\s*"
            r"(연결|별도)(?:\s*기준)?\s*조정\s*(?:FCF|잉여\s*현금\s*흐름)\s*"
            r"(?:실적|확정액|실제액)?\s*[:：]\s*([\d,.]+\s*(?:조|억|백만|천만|만|천)?원)\s*[.]?\s*",
            line,
            re.I,
        )
        if match:
            result.append(
                dict(
                    period=match[1] + ".FY",
                    period_type="FY",
                    basis=match[2],
                    as_of=date,
                    is_estimate=False,
                    adjusted_fcf_krw=money(match[3]),
                    source=source,
                )
            )
    return result


def reported_fcf_rates(html, source):
    """Read the issuer's actual percentages within the dividend-policy tables only."""
    # Find the section's actual tables without materializing an entire annual report DOM.
    marker = re.search(r"(?:목표\s*배당|목표\s*(?:매입|소각))", html)
    if not marker:
        return []
    samples = {}
    for hit in re.finditer(r"목표\s*(?:배당|매입|소각)", html):
        start, stop = (
            html.rfind("<TABLE", 0, hit.start()),
            html.find("</TABLE>", hit.end()),
        )
        if start < 0 or stop < 0 or stop - start > 80000:
            continue
        table = BeautifulSoup(html[start : stop + 8], "lxml")
        rows = [
            [
                c.get_text(" ", strip=True)
                for c in tr.find_all(["td", "te", "th"], recursive=False)
            ]
            for tr in table.find_all("tr")
        ]
        if not rows or not any(
            "별도조정FCF" in "".join(r).replace(" ", "").upper() for r in rows
        ):
            continue
        for header, values in zip(rows, rows[1:]):
            if (
                not header
                or not header[0].replace(" ", "").startswith("실제")
                or len(header) - 1 != len(values)
            ):
                continue
            name = header[0].replace(" ", "")
            component = (
                "배당"
                if "배당" in name
                else "매입·소각"
                if "매입" in name and "소각" in name
                else None
            )
            if not component:
                continue
            for label, cell in zip(header[1:], values):
                period = re.fullmatch(r"FY\s*(20\d{2})\s*(\(E\))?", label, re.I)
                number = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%", cell)
                if period and number:
                    samples[(int(period[1]), component)] = dict(
                        year=int(period[1]),
                        component=component,
                        rate=float(number[1]),
                        estimate=bool(period[2]),
                        source=source,
                        field="adjusted_fcf_krw",
                        accounting_basis="별도",
                    )
    out = list(samples.values())
    for year in sorted({row["year"] for row in out}):
        cash, stock = samples.get((year, "배당")), samples.get((year, "매입·소각"))
        if cash and stock:
            out.append(
                dict(
                    cash,
                    component="전체",
                    rate=round(cash["rate"] + stock["rate"], 6),
                    estimate=cash["estimate"] or stock["estimate"],
                )
            )
    return out


def rate_performance(rule, events):
    rates = {}
    for event in sorted(events, key=lambda e: e["date"]):
        for row in event.get("reported_rates", []):
            if (
                (
                    (
                        row["field"] == rule.get("field")
                        and row["accounting_basis"] == rule.get("accounting_basis")
                    )
                    or (
                        not rule.get("field")
                        and rule.get("metric") == row.get("metric") == "payout_tsr"
                    )
                )
                and row["component"] == rule["component"]
                and row["year"] in rule.get("policy_years", rule["years"])
            ):
                old = rates.get(row["year"])
                if not old or old["estimate"] or not row["estimate"]:
                    low, high = Decimal(rule["rate"]), rule.get("rate_high")
                    actual = Decimal(str(row["rate"]))
                    rates[row["year"]] = dict(
                        row,
                        date=event["date"],
                        floor_pct=float(round(100 * actual / low, 2)) if low else None,
                        position="하단 미달"
                        if actual < low
                        else "상단 초과"
                        if high and actual > Decimal(high)
                        else "범위 내"
                        if high
                        else "하한 도달",
                    )
    return list(sorted(rates.values(), key=lambda r: r["year"]))


async def annual_earnings(client, corp, reports, rules, end, result):
    """Use only FY statements already filed as of the cutoff, with same-basis KRW net income."""
    filed = {}
    for report in reports:
        match = re.search(r"사업보고서\s*\((20\d{2})[.]", report["report_nm"])
        if match:
            filed.setdefault(int(match[1]), report)
    requests = {
        (year, rule.get("accounting_basis") or "연결")
        for rule in rules
        if rule.get("field") in ("net_income_krw", "ni_ctrl_krw") and not rule["reason"]
        for year in rule["years"]
        if year in filed
    }
    for year, basis in sorted(requests, reverse=True):
        raw = await client.get_fnltt_singl_acnt_all(
            corp, str(year), fs_div="OFS" if basis == "별도" else "CFS"
        )
        rows = [
            r
            for r in raw.get("list", [])
            if r.get("corp_code") == corp
            and r.get("reprt_code") == "11011"
            and r.get("bsns_year") == str(year)
            and re.fullmatch(r"\d{14}", r.get("rcept_no") or "")
            and r["rcept_no"][:8] <= end
            and r.get("currency") == "KRW"
        ]
        receipts = {r["rcept_no"] for r in rows}
        if len(receipts) != 1:
            continue
        rc = receipts.pop()
        date = rc[:4] + "-" + rc[4:6] + "-" + rc[6:8]
        total = _total_ni(rows)
        ctrl = controlling_ni(rows)[0] if basis == "연결" else None
        result.append(
            dict(
                period=f"{year}.FY",
                period_type="FY",
                as_of=date,
                basis=basis,
                is_estimate=False,
                ni_ctrl_krw=ctrl,
                net_income_krw=total,
                source="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + rc,
            )
        )


def periodic_policy_terms(section, source):
    """Keep per-share floors, won commitments and income-based return rates in their own units."""
    rules, rates, floors = [], [], []
    text = " ".join(section.split())
    headings = list(re.finditer(r"\d+개년\(([^)]{3,25})\)\s*주주환원\s*정책", text))
    for i, heading in enumerate(headings):
        stop = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        part = text[heading.end() : min(stop, heading.end() + 360)]
        term = years(heading[1])
        floor = re.search(
            r"최소\s*주당\s*배당금(?:은|는)?\s*([\d,]+)원(?:에서\s*([\d,]+)원으로\s*상향)?",
            part,
        )
        if term and floor:
            floors.append(
                dict(
                    years=term,
                    dps=int((floor[2] or floor[1]).replace(",", "")),
                    source=source,
                    quote=heading[0] + part[: floor.end()],
                )
            )

    # TSR also means total shareholder *return* on a stock. Require the issuer's
    # payout numerator and controlling-shareholder income denominator in print.
    income_basis = re.search(
        r"\(\s*(?:현금배당액|배당총액)\s*\+\s*(?:자기주식|자사주)\s*매입\s*[/·]\s*소각\s*(?:금액|액)\s*\)"
        r"\s*/\s*지배주주\s*귀속\s*(?:당기)?순이익",
        text,
    )
    term_name = r"(20\d{2})년\s*주주가치\s*제고\s*정책"
    annual_target = re.compile(
        term_name
        + r"['’]?\s*(?:을 통해|에 따라),?\s*TSR\s*([\d.]+)%\s*(\+|이상)?\s*목표"
    )
    cycle_target = re.compile(
        r"(20\d{2}\s*[~∼–-]\s*20\d{2}년)\s*귀속\s*기간\s*동안의\s*TSR\(총주주환원율\)\*?\s*목표를\s*([\d.]+)%"
    )
    for pattern in (annual_target, cycle_target):
        for match in pattern.finditer(text):
            if (
                not income_basis
                and pattern is annual_target
                and not re.search(
                    r"주주환원.{0,20}$",
                    text[max(0, match.start() - 30) : match.start()],
                )
            ):
                continue
            term = [int(match[1])] if pattern is annual_target else years(match[1])
            if term:
                rules.append(
                    dict(
                        kind="formula",
                        component="전체",
                        years=term,
                        policy_years=term,
                        field="ni_ctrl_krw" if income_basis else None,
                        label="지배주주 순이익" if income_basis else "공시 환원율",
                        rate=match[2],
                        rate_high=None,
                        accounting_basis="연결" if income_basis else "",
                        threshold="하한"
                        if pattern is annual_target and match[3]
                        else "기준",
                        annual=False,
                        reason=""
                        if income_basis
                        else "회사 환원율의 분모 미확인 · 금액 환산 보류",
                        metric="payout_tsr",
                        quote=match[0],
                        source=source,
                        page=None,
                    )
                )
    if income_basis:
        for actual in re.finditer(
            r"TSR\s*([\d.]+)%를\s*달성하여\s*"
            + term_name
            + r"\s*이행을\s*(?:성실히\s*)?완료하였습니다",
            text,
        ):
            rates.append(
                dict(
                    year=int(actual[2]),
                    component="전체",
                    rate=float(actual[1]),
                    estimate=False,
                    source=source,
                    metric="payout_tsr",
                    field="ni_ctrl_krw",
                    accounting_basis="연결",
                )
            )
    for sentence in re.split(r"(?<=다)\.", text):
        amount = re.search(r"현금환원\s+([\d,.]+\s*(?:조|억)원)\s*\+\s*[αa]", sentence)
        term = years(sentence)
        if amount and len(term) > 1 and "목표" in sentence:
            rules.append(
                dict(
                    kind="amount",
                    component="전체",
                    years=term,
                    label="현금환원",
                    amount=money(amount[1]),
                    threshold="하한",
                    annual=False,
                    reason="",
                    quote=sentence.strip()[:750],
                    source=source,
                    page=None,
                )
            )
    return rules, rates, floors
