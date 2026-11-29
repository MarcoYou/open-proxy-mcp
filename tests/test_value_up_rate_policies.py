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
    rows = asyncio.run(
        annual_earnings(Client(), "00123456", reports, rules, "20251231")
    )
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
