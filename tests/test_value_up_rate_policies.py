"""Fiscal ranges, rate evidence and financial-statement scope from disclosure inputs."""

import asyncio

import pytest

from open_proxy_mcp.services.value_up_funding import (
    calculate,
    formula_rules,
    policies,
    years,
)
from open_proxy_mcp.services.value_up_observations import observations
from open_proxy_mcp.services.value_up_rate_evidence import (
    annual_earnings,
    rate_performance,
)
from open_proxy_mcp.services.value_up_return_ledger import periodic_evidence

SOURCE = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260318001423"
PERIOD = "1. 주주환원기간 : 2024사업연도 ~ 2026사업연도"
RULE = (
    "2. 주주환원 재원 규모 : 연간 별도기준 조정 잉여현금흐름(FCF)의 20~35%를 주주환원"
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (PERIOD, [2024, 2025, 2026]),
        ("FY24–FY26", [2024, 2025, 2026]),
        ("‘23회계연도부터 ‘25회계연도까지", [2023, 2024, 2025]),
        ("20~35%", []),
        ("2023년 2분기부터", []),
        ("2017년 5월 12일 발표", []),
    ],
)
def test_years_require_a_fiscal_period(text, expected):
    assert years(text) == expected


def test_formula_bounds_use_only_matching_disclosed_input():
    body = "\n6. 배당에 관한 사항\n" + "\n".join(
        [
            PERIOD,
            RULE,
            "FY2024 연결 조정 FCF 실적: 900억원",
            "FY2024 별도 조정 FCF 실적: 100억원",
        ]
    )
    event, _, _ = periodic_evidence(
        {"text": body}, {"rcept_no": "20250318000001", "rcept_dt": "20250318"}
    )
    rule = next(p for p in policies([event]) if p["years"] == [2024])
    assert (
        rule["rate"],
        rule["rate_high"],
        rule["field"],
        rule["accounting_basis"],
    ) == ("20", "35", "adjusted_fcf_krw", "별도")
    ledger = [
        dict(year=2024, component="배당", executed=300_000_000, approved=200_000_000)
    ]
    result = calculate(rule, event["reported_inputs"], ledger, "20250318", [])
    assert (result["target"], result["target_high"]) == (2_000_000_000, 3_500_000_000)
    assert (result["remaining"], result["remaining_high"]) == (
        1_500_000_000,
        3_000_000_000,
    )
    assert (
        calculate(rule, event["reported_inputs"], ledger, "20250317", [])["target"]
        is None
    )
    assert (
        calculate(rule, event["reported_inputs"][:1], ledger, "20250318", [])["target"]
        is None
    )


def test_filed_return_rate_tables_keep_actuals_estimates_and_missing_years_distinct():
    def table(component, values):
        return (
            f"<TABLE><TR><TD>별도 조정 FCF</TD><TD>목표 {component}</TD></TR>"
            f"<TR><TD>실제 {component}</TD><TD>FY2024</TD><TD>FY2025(E)</TD></TR>"
            f"<TR><TD>{values[0]}%</TD><TD>{values[1]}%</TD></TR></TABLE>"
        )

    doc = {
        "text": "\n6. 배당에 관한 사항\n" + PERIOD + "\n" + RULE,
        "html": table("배당", [7, 10]) + table("매입 및 소각", [24, 26]),
    }
    filing = {"rcept_no": "20260318001423", "rcept_dt": "20260318"}
    event, _, _ = periodic_evidence(doc, filing)
    rule = next(p for p in policies([event]) if p["years"] == [2026])
    rates = rate_performance(rule, [event])
    assert [
        (r["year"], r["rate"], r["estimate"], r["floor_pct"], r["position"])
        for r in rates
    ] == [(2024, 31, False, 155, "범위 내"), (2025, 36, True, 180, "상단 초과")]
    confirmed, _, _ = periodic_evidence(
        dict(doc, html=doc["html"].replace("(E)", "")),
        {"rcept_no": "20261116000001", "rcept_dt": "20261116"},
    )
    assert rate_performance(rule, [confirmed, event])[-1]["estimate"] is False
    other, _, _ = periodic_evidence(
        dict(doc, html=doc["html"].replace("별도 조정", "연결 조정")), filing
    )
    assert not rate_performance(rule, [other])


def test_dual_targets_and_cost_of_equity_spread():
    rows = observations(
        [
            "목표설정",
            "- 2030년 주주환원율 연결기준 40% & 별도기준 50%",
            "- 핵심지표: ROE를 COE spread 2%이상 유지",
        ],
        SOURCE,
    )
    assert [
        (r["metric"], r["period"], r["role"], r["basis"], r["value"]) for r in rows
    ] == [
        ("주주환원율", "2030년", "목표", "연결", "40%"),
        ("주주환원율", "2030년", "목표", "별도", "50%"),
        ("ROE와 자기자본비용 차이", "", "목표", "", "2% 이상"),
    ]
    assert not formula_rules(["· 주주환원율 : 2025년 연결당기순이익의 61.7%"], SOURCE)


def test_financial_statement_requires_the_correct_filing_currency_and_scope():
    class Client:
        async def get_fnltt_singl_acnt_all(self, corp, year, *, fs_div):
            assert fs_div == "OFS"
            row = dict(
                corp_code=corp,
                reprt_code="11011",
                bsns_year=year,
                currency="KRW",
                sj_div="IS",
                account_id="ifrs-full_ProfitLoss",
                thstrm_amount="1000",
            )
            return {
                "list": [
                    dict(row, rcept_no="20250318001423"),
                    dict(row, rcept_no="20260318001423"),
                    dict(row, rcept_no="20250318001000", currency="USD"),
                    row,
                ]
            }

    reports = [{"report_nm": "사업보고서 (2024.12)"}]
    rules = formula_rules(["2024년 별도 당기순이익의 50%를 주주환원"], SOURCE)
    rows = []
    asyncio.run(annual_earnings(Client(), "00123456", reports, rules, "20251231", rows))
    assert [(r["net_income_krw"], r["ni_ctrl_krw"], r["basis"]) for r in rows] == [
        (1000, None, "별도")
    ]


def test_cumulative_return_applies_to_all_returns_when_dividend_is_also_mentioned():
    (rule,) = formula_rules(
        [
            "[연간 현금배당 내용] 고정배당금을 지급하고, 정책 기간(2025년~2027년) 동안 발생하는 누적 Free Cash Flow의 50% 이상을 환원할 계획"
        ],
        SOURCE,
    )
    assert rule["component"] == "전체"
    assert rule["years"] == [2025, 2026, 2027]
    assert not rule["annual"]


def test_annual_fixed_dividend_does_not_split_a_multi_year_fcf_pool():
    (rule,) = formula_rules([
        "2024년부터 2026년까지 3년간 발생하는 잉여현금흐름의 50%를 재원으로 활용하여 "
        "연간 9.8조원 수준의 정규배당을 유지하되 잔여 재원은 추가로 환원할 계획입니다"
    ], SOURCE)
    event = dict(date="2026-11-16", stage="본계획", formulas=[rule])
    assert [p["years"] for p in policies([event])] == [[2024, 2025, 2026]]


def test_named_metric_with_dated_target_excludes_prior_and_conditional_figures():
    rows = observations(
        [
            "② 주주환원율 : 50%",
            "- '26년 50% Target",
            "- CET1비율 13%초과 시 주주환원율 50% 이상 검토",
            "25.02.06 제출 기준",
            "① 주주환원율 : 50%",
            "- '26년 45% Target으로 단계적 확대",
        ],
        SOURCE,
    )
    assert [
        (r["period"], r["value"])
        for r in rows
        if r["metric"] == "주주환원율" and r["role"] == "목표"
    ] == [("'26년", "50%")]


def test_raw_report_uses_main_xml_and_completes_after_one_waiter_times_out(monkeypatch):
    import io
    import zipfile

    from open_proxy_mcp.dart.client import DartClient, LruByteCache
    from open_proxy_mcp.services import value_up_report_sections as sections

    client = DartClient(api_keys=["test-key"])
    rc = "20260318000009"
    filing = {"rcept_no": rc, "rcept_dt": rc[:8]}
    chapter = f"<SECTION-2><TITLE>6. 배당에 관한 사항</TITLE><P>{PERIOD}</P><P>{RULE}</P></SECTION-2>"
    burn = "<P>2024년 2월 1일 결의에 따른 자기주식 취득분 500주를 2025년 4월 3일 소각 완료</P>"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(rc + "_00001.xml", chapter.replace("20~35%", "80%"))
        archive.writestr(rc + ".xml", "<DOCUMENT>" + chapter + burn + "</DOCUMENT>")

    monkeypatch.setattr(sections, "_evidence", LruByteCache(1_000_000, 60, "test"))
    monkeypatch.setattr(client, "_load_from_disk", lambda key: None)

    async def run():
        began, finish = asyncio.Event(), asyncio.Event()
        requests = []

        async def download(endpoint, args):
            requests.append((endpoint, args))
            began.set()
            await finish.wait()
            return data.getvalue()

        monkeypatch.setattr(client, "_request_binary", download)
        first = asyncio.create_task(
            sections.periodic_receipt(client, filing, periodic_evidence)
        )
        await began.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(
            sections.periodic_receipt(client, filing, periodic_evidence)
        )
        finish.set()
        event, _, burnt = await second
        assert event["formulas"][0]["rate_high"] == "35"
        assert next(iter(burnt))[:3] == ("2024-02-01", 500, "2025-04-03")
        assert (await sections.periodic_receipt(client, filing, periodic_evidence))[
            0
        ] == event
        assert requests == [("document.xml", {"rcept_no": rc})]
        await client._http.aclose()

    asyncio.run(run())


def test_company_outlook_reconciles_only_the_disclosed_period_at_the_cutoff():
    from open_proxy_mcp.services.value_up_outlook import confirms_policy, disclosed_outlooks, policy_outlook

    def event(date, text):
        return dict(date=date, stage="본계획", outlooks=disclosed_outlooks([text], SOURCE))

    prior = event("2026-08-21", "2026년 주주환원 잔여 재원(3년간 총 FCF 50%에서 "
                  "2024~2025년에 시행한 29.3조원 차감)은 약 90~110조원 규모로 예상")
    revision = event("2026-11-16", "2026년 총 주주환원 규모는 약 95조원~115조원으로 예상")
    policy = dict(component="전체", years=[2024, 2025, 2026])
    events = [revision, prior]
    rule = dict(policy, field="fcf_krw", rate="50")
    assert confirms_policy(prior, [rule])
    assert not confirms_policy(prior, [dict(rule, rate="30")])
    trillion = 10**12
    assert policy_outlook(policy, events, "20260820") is None
    earlier = policy_outlook(policy, events, "20261031")
    assert (earlier["low"], earlier["high"]) == (1193*trillion//10, 1393*trillion//10)
    updated = policy_outlook(policy, events, "20261116")
    assert updated["high"] == 1443*trillion//10
    assert updated["annual"]["low"] == 95*trillion
    assert policy_outlook(dict(policy, years=[2023, 2024, 2025, 2026]), events, "20261116") is None
    assert policy_outlook(dict(policy, component="배당"), events, "20261116") is None
    assert not disclosed_outlooks(["2026년 주주환원 잔여 재원은 약 55~75조원으로 예상"], SOURCE)


def test_periodic_cash_commitment_and_floor_apply_to_named_policy_terms():
    from open_proxy_mcp.services.value_up_rate_evidence import periodic_policy_terms
    from open_proxy_mcp.services.value_up_funding import years

    assert years("'2024년 주주가치 제고 정책'") == [2024]
    rules, _, floors = periodic_policy_terms(
        "차기 3개년('23~'25년) 주주환원정책에 따라 최소 주당배당금 2,000원. "
        "차기 3개년('26~'28년) 주주환원정책은 최소 주당 배당금은 2,000원에서 2,500원으로 상향하였습니다. "
        "2024년부터 2027년까지 배당 2.4조원+α와 매입을 포함한 현금환원 3.7조원+α를 목표로 제시하였습니다.",
        "filing",
    )
    assert [(r["years"], r["dps"]) for r in floors] == [
        ([2023, 2024, 2025], 2000),
        ([2026, 2027, 2028], 2500),
    ]
    assert [(r["amount"], r["threshold"], r["years"]) for r in rules] == [
        (3_700_000_000_000, "하한", [2024, 2025, 2026, 2027])
    ]


def test_tsr_requires_filed_basis_and_completed_outcome():
    from open_proxy_mcp.services.value_up_rate_evidence import periodic_policy_terms

    statement = "'2025년 주주가치 제고 정책'에 따라, TSR 30%+ 목표를 제시했습니다. "
    result = "TSR 32.8%를 달성하여 2025년 주주가치 제고정책 이행을 성실히 "
    basis = "TSR은 (현금배당액 + 자기주식 매입/소각 금액) / 지배주주귀속 당기순이익으로 산출됩니다."
    assert periodic_policy_terms(statement + result + "완료하였습니다.", "filing") == (
        [],
        [],
        [],
    )
    unpriced, _, _ = periodic_policy_terms(
        "차기 주주환원 정책인 " + statement, "filing"
    )
    assert unpriced[0]["field"] is None and unpriced[0]["reason"]
    rules, rates, _ = periodic_policy_terms(
        basis + statement + result + "완료할 예정입니다.", "filing"
    )
    assert [(r["years"], r["rate"], r["threshold"]) for r in rules] == [
        ([2025], "30", "하한")
    ]
    assert rates == []
    _, rates, _ = periodic_policy_terms(basis + result + "완료하였습니다.", "filing")
    assert [(r["year"], r["rate"]) for r in rates] == [(2025, 32.8)]
