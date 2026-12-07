"""First-call views for comparing issuers, finding filing evidence and inspecting agenda items."""
from typing import Annotated, Literal

import httpx
from mcp.types import ToolAnnotations
from pydantic import Field

from open_proxy_mcp.services.audit_reelection_search import search_audit_reelections
from open_proxy_mcp.services.performance_analysis import build_performance_payload
from open_proxy_mcp.services.trading_screen import month_base_day, trailing_month
from .company_money_flows import company_money_flows
from .supply_chain import supply_chain
from .weekly_shareholder_risk import screen_shareholder_risk
from ._charts import render_for_chat
from ._meeting_views import MeetingText
from .shareholder_meeting_notice import shareholder_meeting_notice
from .trading import us_market
from .us_filings import us_filings


def common_returns(reports, benchmark, *, month=False):
    by_date = []
    names = []
    for report in reports:
        data = report["data"]
        name = data["target"]["label"]
        if name in names or data["target"]["n_members"] != 1:
            raise ValueError("서로 다른 개별 종목으로 지정해 주세요.")
        names.append(name)
        by_date.append({r["dd"]: r["cum_pct"] for r in data["series"] if r.get("cum_pct") is not None})
    data = reports[0]["data"]
    names.append((data.get("relative") or {}).get("benchmark") or benchmark)
    by_date.append({r["dd"]: r["bench_cum_pct"] for r in data["series"] if r.get("bench_cum_pct") is not None})
    dates = sorted(set.intersection(*(set(s) for s in by_date)))
    if month:
        start = month_base_day(dates)
        if not start:
            raise ValueError("한 달 전 기준 종가를 모든 종목에서 확인하지 못했습니다.")
        dates = [d for d in dates if d >= start]
    if len(dates) < 2 or any(series[dates[0]] <= -100 for series in by_date):
        raise ValueError("종목과 지수 모두에 수익률이 있는 공통 거래일을 두 개 이상 확인할 수 없습니다.")
    rows = [[d, *((series[d] - series[dates[0]]) / (1 + series[dates[0]] / 100) for series in by_date)] for d in dates]
    return {"names": names, "rows": rows}


async def compare_stock_returns(companies: Annotated[list[str], Field(min_length=2, max_length=6)],
                                benchmark: str = "코스피", since: str = "", as_of: str = "") -> str:
    """두 종목 이상 주가가 얼마나 올랐는지 지수와 함께 같은 기간의 누적수익률 차트와 표로 비교한다.
    companies에는 개별 회사명을 하나씩 넣는다. 최근 한 달은 since="1m" 그대로 보낸다. 달력 날짜를 직접 계산하지 않는다.
    날짜를 명시하면 since/as_of는 YYYYMMDD, 미지정 시 최근 1년. 일별 또는 주간 공통 관측일 기준.
    """
    reports, warnings = [], []
    month = trailing_month(since)
    for i, company in enumerate(companies):
        report = await build_performance_payload(company, scope="series", since="2m" if month else since,
                                                 as_of=as_of, benchmark=benchmark if i == 0 else "")
        if report.get("status") != "ok" or not report.get("data", {}).get("series"):
            return f"{company}의 주가 비교 자료를 확인할 수 없습니다. " + " ".join(report.get("warnings", []))
        reports.append(report)
        warnings.extend(report.get("warnings", []))
    try:
        comparison = common_returns(reports, benchmark, month=month)
    except ValueError as exc:
        return str(exc)
    chart = await render_for_chat("compared_returns", comparison)
    if not chart:
        return "주가 비교 그림을 생성할 수 없습니다."
    svg, summary, marks = chart
    notes = list(dict.fromkeys(warnings))
    return MeetingText("\n".join([summary, *notes]), "opm/chart", {**marks, "svg": svg, "notes": notes})


async def quarterly_earnings(
    company: str,
    metric: Annotated[Literal["operating_profit", "operating_margin"],
                      Field(description="기본은 영업이익 금액. 사용자가 영업이익률이나 마진을 명시한 경우만 operating_margin.")] = "operating_profit",
    year: int = 0,
    years: int = 3,
    consolidated: bool = True,
) -> str:
    """분기별 매출과 영업이익이 어떻게 변했는지 공시 실적으로 답하고 첫 응답에 금액 막대 두 개를 함께 연다.
    분기 실적·매출·영업이익 추이를 물으면 사용자가 차트를 언급하지 않아도 이 도구를 바로 호출한다.
    영업이익률(마진)을 직접 물으면 operating_margin으로 매출 막대와 이익률 선을 연다.
    year는 마지막 사업연도이며 미지정 시 최근 공시 기준. 위젯에서 지표와 분기를 바꿀 수 있다.
    """
    from .financial_metrics import financial_metrics
    chart = "quarterly_performance" if metric == "operating_margin" else "quarterly_amounts"
    return await financial_metrics(company=company, scope="quarterly", year=year, years=years,
                                   consolidated=consolidated, format="md", chart=chart)


async def meeting_agenda(company: str, year: int = 0, meeting_type: Literal["auto", "annual", "extraordinary"] = "auto",
                         rcept_no: str = "") -> str:
    """정기·임시주총에 올라온 안건과 주주가 제안한 안건을 DART 소집공고에서 읽어 클릭 가능한 안건 목록에 주주제안 표식을 붙여 보여준다."""
    return await shareholder_meeting_notice(company, year=year, meeting_type=meeting_type, rcept_no=rcept_no)


async def screen_audit_reelections(year: int = 0, page: int = 1) -> str:
    """감사위원 자진사임 후 같은 사람을 분리선출한 상장사 사례를 시장에서 찾고 후보별 사임·선임 원문을 펼쳐 본다.
    사례를 찾는 첫 질문에서는 최신 1쪽을 조회하고 확인 범위를 답한다. 전체 조사나 다음 쪽을 요청받으면 페이지별로 검증한다. 동일인의 종전 감사위원 재직과 임기 만료 검증은 governance_screen에서 추가 대조한다.
    """
    try:
        view = await search_audit_reelections(year, page)
    except (httpx.HTTPError, ValueError) as exc:
        return f"감사위원 분리선출 신고서 검색을 완료할 수 없습니다. {exc}"
    lines = [view["coverage"], view["scope_note"]]
    for case in view["cases"]:
        evidence = case["evidence"][0]
        lines.append(f"{case['company']} · {case['candidate']} · {case['meeting']} · {evidence['quote']} "
                     f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={evidence['receipt']}")
    return MeetingText("\n".join(lines), "opm/agenda", view)


def register_tools(mcp):
    mcp.tool(title="제품 공급망 · Suppliers and buyers",
             annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                         idempotentHint=True, openWorldHint=True))(supply_chain)
    mcp.tool(title="기업의 투자자와 주요 고객 · Investors and customers",
             annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                         idempotentHint=True, openWorldHint=True))(company_money_flows)
    mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                        idempotentHint=True, openWorldHint=True))(us_market)
    mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                        idempotentHint=True, openWorldHint=True))(us_filings)
    annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    for fn in (quarterly_earnings, compare_stock_returns, meeting_agenda, screen_audit_reelections, screen_shareholder_risk):
        mcp.tool(annotations=annotations)(fn)
