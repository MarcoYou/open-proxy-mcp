"""Issuer-scoped evidence for dividends, treasury acquisitions and disclosed funding rules."""

from __future__ import annotations

import asyncio
import re

import httpx
from bs4 import BeautifulSoup

from open_proxy_mcp.dart.client import DART_BATCH_HALT_STATUSES, DartClientError
from . import dividend, treasury_share
from .date_utils import format_iso_date
from .fiscal_period import fiscal_quarter_from_end, normalize_period_end
from .filing_search import search_filings_by_report_name
from .value_up_funding import (
    allocation_statements,
    calculate,
    distribution,
    formula_rules,
    money,
    policies,
    reported_allocations,
)
from .value_up_outlook import confirms_policy, disclosed_outlooks, policy_outlook
from .value_up_progress import multiyear_progress
from .value_up_report_sections import periodic_receipt
from . import forward_estimates
from .value_up_rate_evidence import (
    annual_earnings,
    disclosed_inputs,
    rate_performance,
    reported_fcf_rates,
    periodic_policy_terms,
)

_DART = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
_DATE = r"(20\d{2})[년.\s-]+(\d{1,2})[월.\s-]+(\d{1,2})"
_RETURN = re.compile(r"소각|주주\s*(?:가치|환원|이익)")
_STAFF = re.compile(r"임직원|직원|성과급|상여|주식\s*(?:보상|기준보상)|스톡옵션")
_PAYMENT = 'ACODE="ifrs-full_DividendsPaidOrdinaryShares"'


def iso(parts):
    return "-".join((parts[0], parts[1].zfill(2), parts[2].zfill(2)))


def periodic_evidence(doc, filing):
    text, html = doc.get("text", ""), doc.get("html", "")
    url = _DART + filing["rcept_no"]
    # Limit the policy search to the issuer's dividend section.
    sections = re.split(r"\n\s*6\.\s*배당에 관한 사항", text)
    section = (
        re.split(
            r"\n\s*(?:7\.|주요배당지표|(?:[가-힣]\.\s*)?배당관련 예측가능성)",
            sections[-1],
        )[0]
        if len(sections) > 1
        else ""
    )
    sentences = re.split(r"(?<=다)\.(?:\s*\*?\s*)|[\r\n]+", section[:22000])
    terms, rates, floors = periodic_policy_terms(section, url)
    rules = [*formula_rules(sentences, url), *terms]
    if any(
        re.search(
            r"(?:FCF|잉여현금흐름).{0,60}(?:에서|산정\s*시).{0,50}(?:차감|제외)",
            s,
            re.I,
        )
        and not re.search(r"환원|시행한", s)
        for s in sentences
    ):
        for rule in rules:
            if rule.get("field") == "fcf_krw":
                rule["reason"] = (
                    "회사가 정한 현금흐름 조정 항목의 금액을 확인해야 합니다."
                )
    event = dict(
        date=format_iso_date(filing["rcept_dt"]),
        id=filing["rcept_no"],
        stage="정기보고서",
        formulas=rules,
        reported_inputs=disclosed_inputs(
            sentences, url, format_iso_date(filing["rcept_dt"])
        ),
        dividend_floors=floors,
        reported_rates=rates + (reported_fcf_rates(doc.get("dividend_html", html), url)
        if "조정" in section and "FCF" in section.upper()
        else []),
        allocations=allocation_statements(sentences, url),
        outlooks=disclosed_outlooks(sentences, url),
    )
    references = re.finditer(
        _DATE
        + r"일?\s*(?:수시공시의무관련사항\s*\(공정공시\)|(?:에\s*)?(?:20\d{2}년\s*)?주주환원.{0,55}?발표)",
        section,
    )
    event["return_disclosure_dates"] = {iso(m.groups()[:3]) for m in references}
    paid = set()
    # Each column has its own XBRL context. Annual and interim (or separate/consolidated)
    # reports can repeat the same payment. Store proof, never sum these cells.
    pos = 0
    while (hit := html.find(_PAYMENT, pos)) >= 0:
        start, stop = html.rfind("<TABLE ", 0, hit), html.find("</TABLE>", hit)
        if stop < 0 or start < 0:
            break
        pos = stop + 8
        table = BeautifulSoup(html[start:pos], "html.parser")
        days = {}
        for row in table.find_all("tr"):
            cells = row.find_all(["td", "te", "th"])
            if cells and re.fullmatch(
                r"(?:이사회|주주총회)\s*결의일", cells[0].get_text(strip=True)
            ):
                for cell in cells[1:]:
                    day = cell.get_text(strip=True)
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                        days[cell.get("acontext")] = day
        scale = treasury_share._nearest_table_unit(html, hit)
        for cell in table.find_all(
            attrs={"acode": "ifrs-full_DividendsPaidOrdinaryShares"}
        ):
            day = days.get(cell.get("acontext"))
            raw = cell.get_text(strip=True).replace(",", "")
            if day and raw.isdigit():
                paid.add((day, int(raw) * scale, scale, url))
    cancellations = set()
    for m in re.finditer(
        _DATE
        + r"일?\s*결의에\s*따른\s*자기주식\s*취득분\s*([\d,]+)주를\s*"
        + _DATE
        + r"일?\s*소각\s*완료",
        text,
    ):
        cancellations.add(
            (iso(m.groups()[:3]), int(m[4].replace(",", "")), iso(m.groups()[4:]), url)
        )
    return event, paid, cancellations


async def _search(corp, start, end, details, words, warnings):
    rows, notes, error = await search_filings_by_report_name(
        corp_code=corp,
        bgn_de=start,
        end_de=end,
        pblntf_tys="",
        pblntf_detail_ty=details,
        keywords=words,
        strip_spaces=True,
        max_pages=4,
    )
    warnings.extend(notes)
    if error == "020":
        raise DartClientError(error, "DART 조회 한도 도달")
    if error and error != "013":
        warnings.append("공시 목록 일부 미확인 · " + ", ".join(words))
    return [
        r
        for r in rows
        if start <= r["rcept_dt"] <= end and r.get("corp_code", corp) == corp
    ]


async def _documents(client, rows, warnings):
    result = []
    for item in rows:
        try:
            doc = await client.get_document_cached(item["rcept_no"])
            if doc.get("text") or doc.get("html"):
                result.append((item, doc))
                continue
        except (DartClientError, OSError, ValueError) as exc:
            if getattr(exc, "status", None) == "020":
                raise
        warnings.append("공시 본문 미확인 · " + item["rcept_no"])
    return result


def _limit(rows, n, warnings):
    if len(rows) > n:
        warnings.append("최근 공시부터 확인 · 일부 과거 공시 미확인")
    return rows[:n]


def _allocation(text):
    for m in re.finditer(
        r"(?:약\s*)?([\d,.]+\s*(?:조|억|백만)?\s*원)(?:은|을)?\s*(?:주주\s*(?:가치|환원)|소각)",
        text,
    ):
        return money(m[1])
    return None


def acquisition_entries(acquisitions, results, cancellations, end_month, warnings):
    ledger = []
    for dec in acquisitions:
        board = treasury_share._norm_date(dec["board_date"])
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", board) or not _RETURN.search(
            dec["purpose"]
        ):
            continue
        approved = (
            dec.get("allocation")
            if _STAFF.search(dec["purpose"])
            else dec["amount_krw"]
        )
        if not approved:
            warnings.append("환원 목적 취득금액 배분 미확인 · " + dec["rcept_no"])
            continue
        component = "매입·소각" if "소각" in dec["purpose"] else "매입"
        urls = [_DART + dec["rcept_no"]]
        actual = 0
        matched = results.get(board)
        if (
            matched
            and sum(
                treasury_share._norm_date(a["board_date"]) == board
                for a in acquisitions
            )
            == 1
        ):
            urls.append(_DART + matched["rcept_no"])
            if _STAFF.search(dec["purpose"]):
                warnings.append(
                    "복합 목적 실제 취득금액 중 환원분 확인 필요 · "
                    + matched["rcept_no"]
                )
            else:
                burnt = next(
                    (
                        c
                        for c in sorted(cancellations)
                        if c[:2] == (board, matched.get("cumulative_shares"))
                    ),
                    None,
                )
                if matched.get("actual_amount_krw") and (component == "매입" or burnt):
                    actual = matched["actual_amount_krw"]
                    approved = 0
                    if burnt:
                        urls.append(burnt[3])
                elif component == "매입·소각":
                    warnings.append(
                        "취득 결과 확인 · 소각 완료 근거 미확인 · "
                        + matched["rcept_no"]
                    )
        ledger.append(
            dict(
                component=component,
                year=int(board[:4]) + (int(board[5:7]) > end_month),
                date=board,
                quarter=fiscal_quarter_from_end(board, end_month),
                executed=actual,
                approved=approved,
                sources=urls,
            )
        )
    return ledger


_FUNDING_LOOKUP_SECONDS = 32


async def build_funding(client, company, events, start, end):
    warnings = []
    corp = company["corp_code"]

    loop = asyncio.get_running_loop()
    deadline = loop.time() + _FUNDING_LOOKUP_SECONDS

    # Latest interim for current evidence, annual statements for previous payment cohorts.
    async def collect_periodic():
        reports.extend(
            await _search(
                corp,
                start,
                end,
                ["A001", "A002", "A003"],
                ("사업보고서", "분기보고서", "반기보고서"),
                warnings,
            )
        )
        selected = []
        for row in reports:
            if not selected or (
                "사업보고서" in row["report_nm"]
                and not any(
                    r["report_nm"].split("]")[-1] == row["report_nm"].split("]")[-1]
                    for r in selected
                )
            ):
                selected.append(row)
        for filing in _limit(selected, 4, warnings):
            try:
                evidence = await periodic_receipt(client, filing, periodic_evidence)
            except (OSError, ValueError, httpx.HTTPError, DartClientError) as exc:
                if (
                    isinstance(exc, DartClientError)
                    and exc.status in DART_BATCH_HALT_STATUSES
                ):
                    raise
                evidence = None
            if evidence is None:
                warnings.append("정기보고서 원문 미확인 · " + filing["rcept_no"])
                continue
            policy, proof, burnt = evidence
            supplemental.append(policy)
            paid.update(proof)
            cancellations.update(burnt)

    async def bounded(coro, seconds, stage, default):
        try:
            remaining = min(seconds, deadline - loop.time())
            return await asyncio.wait_for(coro, timeout=max(0, remaining))
        except (asyncio.TimeoutError, OSError, DartClientError) as exc:
            if (
                isinstance(exc, DartClientError)
                and exc.status in DART_BATCH_HALT_STATUSES
            ):
                raise
            warnings.append(stage + " 일부 미확인")
            return default

    reports, supplemental, paid, cancellations = [], [], set(), set()
    await bounded(collect_periodic(), 18, "정기보고서", None)
    cited = {date for e in supplemental for date in e["return_disclosure_dates"]}
    confirmed_rules = policies([*events, *supplemental])
    for event in events:
        if (
            event["stage"] == "관련성 확인 필요"
            and ((event["date"] in cited and (event.get("formulas") or event.get("allocations")))
                 or confirms_policy(event, confirmed_rules))
        ):
            event["stage"] = "보완 공정공시"
            event["notes"] = [n for n in event["notes"] if "연결 근거 미확인" not in n]
    rules = policies([*events, *supplemental])
    terms = [y for rule in rules for y in rule["years"]]

    async def transactions():
        fiscal = company.get("acc_mt")
        if not fiscal:
            fiscal = (await client.get_company_info(corp)).get("acc_mt")
        month = (
            int(fiscal)
            if str(fiscal or "").isdigit() and 1 <= int(fiscal) <= 12
            else None
        )
        if month is None:
            warnings.append("결산월 미확인 · 결의의 사업연도 귀속 보류")
            return []
        first_year = min([int(start[:4]), *terms])
        begin = f"{first_year - int(month != 12)}{month % 12 + 1:02}01"
        if begin <= end:
            await _ledger(
                client, corp, begin, end, month, paid, cancellations, warnings, ledger
            )

    ledger, estimates = [], []
    floors = {}
    for event in sorted(supplemental, key=lambda e: e["date"]):
        for floor in event.get("dividend_floors", []):
            floors[tuple(floor["years"])] = dict(floor, date=event["date"])
    if rules or floors or (events and reports):

        async def forecasts():
            if not company.get("stock_code"):
                return []
            result = await asyncio.to_thread(
                forward_estimates._fetch, company["stock_code"]
            )
            if result is None:
                warnings.append("컨센서스 조회 실패")
            return result or []

        earnings = []
        jobs = [
            asyncio.create_task(coro)
            for coro in (
                bounded(transactions(), 12, "배당·자사주 집행 자료", []),
                bounded(forecasts(), 5, "컨센서스", []),
                bounded(
                    annual_earnings(client, corp, reports, rules, end, earnings),
                    12,
                    "연간 순이익",
                    None,
                ),
            )
        ]
        try:
            _, estimates, _ = await asyncio.gather(*jobs)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
        estimates = [*estimates, *earnings]
    source_events = [*events, *supplemental]
    estimates.extend(
        row
        for event in source_events
        if event["stage"] not in ("관련성 확인 필요", "발표 예고", "형식 재공시")
        for row in event.get("reported_inputs", [])
    )
    reported, pairs = reported_allocations(source_events)
    rows = [
        calculate(rule, estimates, ledger, end, warnings, pairs.values())
        for rule in rules
    ]
    for row in rows:
        if row.get("rate"):
            row["rate_history"] = rate_performance(row, source_events)
        if row["years"]:
            if row["target"] is None or row["estimate"]:
                outlook = policy_outlook(row, source_events, end)
                if outlook:
                    row["outlook"] = outlook
            row["progress"] = multiyear_progress(row, rows, ledger)
    return dict(
        policies=rows,
        dividend_floors=list(floors.values()),
        distribution=distribution(reported, pairs, rows, ledger, estimates, end),
        warnings=list(dict.fromkeys(warnings)),
        as_of=format_iso_date(end),
    )


def _dividend_period(decision, month):
    year = dividend._bucket_fiscal_year(decision, month)
    if decision.get("dividend_type") == "결산배당":
        return year, 4
    record = normalize_period_end(decision.get("record_date"))
    if not record or decision.get("dividend_type") not in ("분기배당", "중간배당"):
        return year, None
    label = dividend._quarter_label(decision, month)
    quarter = int(label[1]) if re.match(r"^Q[1-4]", label) else None
    # A Q4 dividend with a record date before the first quarter closes belongs to the previous FY.
    if (
        quarter == 4
        and fiscal_quarter_from_end(record, month) == 1
        and year is not None
    ):
        year -= 1
    return year, quarter


async def _ledger(
    client, corp, begin, end, month, paid, cancellations, warnings, ledger
):
    filings = await _search(
        corp, begin, end, "I001", dividend.DIVIDEND_KEYWORDS, warnings
    )
    decisions = await dividend._decision_details(
        _limit(filings, 40, warnings), warnings, client=client
    )
    effective = dividend._effective_decisions(decisions, end_month=month)
    for d in effective:
        if d.get("dividend_method") in ("현물배당", "주식배당"):
            continue
        amount = d.get("total_amount")
        if not amount:
            warnings.append("배당 결의금액 미확인 · " + d["rcept_no"])
            continue
        dates = {d.get("board_date"), d.get("agm_date")} - {None, ""}
        candidates = [
            p
            for p in paid
            if p[0] in dates
            and abs(p[1] - amount) <= max(p[2], amount // 100)
            and sum(
                p[0] in (other.get("board_date"), other.get("agm_date"))
                for other in effective
            )
            == 1
        ]
        proof = (
            max(candidates, key=lambda p: p[3])
            if len({p[1] for p in candidates}) == 1
            else None
        )
        year, quarter = _dividend_period(d, month)
        ledger.append(
            dict(
                component="배당",
                year=year,
                quarter=quarter,
                date=d.get("board_date") or format_iso_date(d["rcept_dt"]),
                executed=proof[1] if proof else 0,
                approved=0 if proof else amount,
                sources=[_DART + d["rcept_no"]] + ([proof[3]] if proof else []),
            )
        )
    try:
        raw = await client.get_treasury_acquisition(corp, begin, end)
    except DartClientError as exc:
        if exc.status != "013":
            if exc.status == "020":
                raise
            warnings.append("자사주 취득결정 미확인")
        raw = {}
    acquisitions = {}
    for item in sorted(raw.get("list", []), key=lambda r: r.get("rcept_no", "")):
        receipt = item.get("rcept_no", "")
        if not begin <= receipt[:8] <= end or item.get("corp_code", corp) != corp:
            continue
        dec = treasury_share._normalize_acquisition(item)
        if not dec["board_date"]:
            continue
        # Corrected DS005 records retain the original board date and acquisition period.
        acquisitions[(dec["board_date"], dec["start_date"])] = dec
    buys = list(acquisitions.values())
    for dec in buys:
        if _STAFF.search(dec["purpose"]) and _RETURN.search(dec["purpose"]):
            docs = await _documents(client, [dec], warnings)
            if docs:
                dec["allocation"] = _allocation(docs[0][1].get("text", ""))
    if buys:
        filings = await _search(
            corp, begin, end, "E001", ("자기주식취득결과",), warnings
        )
        results = {}
        for filing, doc in reversed(
            await _documents(client, _limit(filings, 24, warnings), warnings)
        ):
            res = treasury_share._parse_acquisition_result_body(
                doc.get("text", ""), doc.get("html", "")
            )
            res["rcept_no"] = filing["rcept_no"]
            warnings.extend(
                treasury_share._sanity_correct_amounts({"acquisition_result": [res]})
            )
            results[treasury_share._norm_date(res.get("main_report_date", ""))] = res
        ledger.extend(
            acquisition_entries(buys, results, cancellations, month, warnings)
        )
    return ledger
