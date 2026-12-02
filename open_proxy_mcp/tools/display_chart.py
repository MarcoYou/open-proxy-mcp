"""Mount a prepared app after the source tool has confirmed there is a view."""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from open_proxy_mcp.services.widget_views import open_view


class _ChartQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str = Field(min_length=1, description="분석할 회사 한 곳")


class MeetingQuery(_ChartQuery):
    kind: Literal["agenda", "charter"]
    meeting_type: Literal["auto", "annual", "extraordinary"] = "auto"
    year: int = 0
    rcept_no: str = ""


class PerformanceQuery(_ChartQuery):
    kind: Literal["performance"]
    benchmark: str = ""
    since: str = ""
    as_of: str = ""
    basis: Literal["price", "total"] = "price"


class FinancialQuery(_ChartQuery):
    kind: Literal["quarterly_amounts", "quarterly_performance", "cash_flow", "cash_debt", "annual_roe"]
    year: int = 0
    years: int = 3
    consolidated: bool = True


class SectorFlowQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["sector_flows"]
    market: Literal["코스피", "코스닥", "전체"] = "코스피"
    since: str = ""
    as_of: str = ""


async def sector_flow_view(query):
    from open_proxy_mcp.services.investor_flow import sector_flow_leaders
    from ._charts import render_for_chat

    report = await sector_flow_leaders(query.market, query.since, query.as_of)
    lines = []
    meta = {}
    if report["status"] == "ok":
        d = report["data"]
        lines.append(f"{d['market']} · {d['since']} ~ {d['as_of']} · {d['trading_days']}거래일")
        lines.extend(f"{r['investor']} 순매수 1위: {r['sector']} {r['net_krw']:,}원"
                     for r in d["leaders"])
        lines.append(f"거래일 당시 WICS 중분류 {d['sectors']}개 업종 · 미분류 제외 · {', '.join(d['sources'])}")
        if d["leaders"]:
            chart = await render_for_chat("sector_flows", report)
            if chart and chart[0]:
                svg, _, marks = chart
                meta["opm/chart"] = {**marks, "svg": svg, "notes": [lines[-1], *report["warnings"]]}
            else:
                lines.append("차트를 만들 수 없어 순위를 본문에 표시합니다.")
    lines.extend(report["warnings"])
    text = "\n".join(lines)
    if not meta:
        meta["opm/chartStatus"] = text
    return CallToolResult(content=[TextContent(type="text", text=text)], meta=meta,
                          structured_content={"result": json.dumps(report, ensure_ascii=False)})


def register_tools(mcp):
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @mcp.tool(annotations=read_only)
    async def display_chart(
        view_id: str = "", query: MeetingQuery | PerformanceQuery | FinancialQuery | SectorFlowQuery | None = None,
    ) -> CallToolResult:
        """이번 주 외국인과 기관이 어느 업종을 가장 많이 샀는지 물으면 query.kind=sector_flows로 첫 응답에 주체별 누적 순매수 1위 업종·원화 금액과 위젯을 제공한다. 날짜 생략 시 이번 주, 시장 기본은 코스피.
        주총 안건·주주제안, 정관 변경, 주가와 지수 수익률 비교, 분기 매출과 영업이익률, 현금흐름·차입금 추이를 채팅에서 바로 보여준다.
        분기별 매출·영업이익의 변화나 이익률 질문에는 quarterly_earnings를 먼저 호출한다. 해당 질문은 회사명과 query.kind로 직접 조회한다. 여러 회사의 주가 비교는 compare_stock_returns, 연간 자기자본이익률은 annual_roe로 조회한다.
        이미 준비된 차트·배당·지분·의결권 보고서가 있으면 반환된 view_id만 전달한다.
        """
        if view_id and query is None:
            return open_view("display_chart", view_id)
        if not query or view_id:
            return CallToolResult(is_error=True, content=[TextContent(type="text", text="화면 번호 또는 조회 조건 중 하나를 입력하세요.")])
        if isinstance(query, SectorFlowQuery):
            return await sector_flow_view(query)
        if isinstance(query, MeetingQuery):
            from .shareholder_meeting_notice import shareholder_meeting_notice
            return await shareholder_meeting_notice(query.company, year=query.year, meeting_type=query.meeting_type,
                                                    rcept_no=query.rcept_no, scope="aoi_change" if query.kind == "charter" else "summary")
        from ._charts import with_chart_output
        if isinstance(query, PerformanceQuery):
            from .performance_analysis import performance_analysis
            return await with_chart_output(performance_analysis)(target=query.company, scope="series", format="chart",
                benchmark=query.benchmark, since=query.since, as_of=query.as_of, basis=query.basis)
        from .financial_metrics import financial_metrics
        return await with_chart_output(financial_metrics)(company=query.company, chart=query.kind, format="chart",
            year=query.year, years=query.years, consolidated=query.consolidated)

    @mcp.tool(annotations=read_only)
    async def display_value_up(
        view_id: str = "", company: str = "", year: int = 0,
        start_date: str = "", end_date: str = "",
    ) -> CallToolResult:
        """밸류업 플랜·기업가치 제고계획 이행 현황과 주주환원 집행을 조회해 채팅에 인터랙티브 화면을 연다.
        배당·자사주로 돌려주기로 한 금액 중 얼마나 집행했는지, 분기별 집행이나 목표 대비 실적, 이행 기반 예상 DPS를 물으면 company=회사명으로 바로 호출한다.
        전망 연도는 이행 조회 기간과 구분한다. 별도로 지정한 실적 기간만 year 또는 start_date/end_date로 제한한다.
        같은 응답에서 회사·기간별로 한 번 호출한다. 반환값은 조회 성공을 뜻하며 실제 위젯 표시는 채팅 앱이 담당한다. 답변에는 확인한 집행 근거를 전한다.
        value_up에서 화면 번호를 받았고 아직 열지 않았다면 view_id만 전달한다.
        """
        query = dict(company=company, year=year, start_date=start_date, end_date=end_date)
        if view_id:
            prepared = open_view("display_value_up", view_id)
            query = (prepared.meta or {}).get("opm/value-up-query")
            if not query:
                return prepared
        if not query["company"].strip():
            return CallToolResult(is_error=True, content=[TextContent(
                type="text", text="이행 현황을 조회할 회사명이나 준비된 화면 번호를 입력하세요.")])
        from .value_up import _tracker_response, build_value_up_payload

        report = await build_value_up_payload(query["company"], scope="tracker", year=query["year"] or None,
                                              start_date=query["start_date"], end_date=query["end_date"])
        return _tracker_response(report)
