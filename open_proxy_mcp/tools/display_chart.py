"""Mount a prepared app after the source tool has confirmed there is a view."""
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from open_proxy_mcp.services.widget_views import open_view
from open_proxy_mcp.services.tax_screen import TaxFilters
from .peer_financials import PeerFinancialQuery
from .screening_funnel import ScreeningFunnelQuery
from .contract_flow import ContractEdge, ContractFlowQuery, Party


class _ChartQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str = Field(min_length=1, description="분석할 회사 한 곳")


class TaxQuery(TaxFilters):
    kind: Literal["tax_screen"]
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=15, ge=1, le=50)


class RosterQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["krx_low_pbr"]
    market: Literal["", "KOSPI", "KOSDAQ"] = ""
    company: str = ""


class TimelineQuery(_ChartQuery):
    kind: Literal["governance_timeline"]
    start_date: date | None = None
    end_date: date | None = None


class SupplyQuery(_ChartQuery):
    kind: Literal["supply_chain"]
    related_company: str = Field(default="", max_length=100, description="같은 공급망에 함께 표시해 달라고 지정한 두 번째 회사")
    counterparty_country: str = Field(default="", max_length=50, description="요청한 거래 상대의 국가, 예: 미국")
    product: str = ""
    direction: Literal["customers", "suppliers", "both"] = "both"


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


async def low_pbr_result(query: RosterQuery | TaxQuery) -> CallToolResult:
    if isinstance(query, RosterQuery):
        from open_proxy_mcp.services.kind_value_up_rosters import roster, render_roster
        result = await roster("low_pbr_list", query.company, 0, "", "", query.market, 1, 3000)
        if result["status"] != "ok":
            return CallToolResult(is_error=True, content=[TextContent(type="text", text=result["message"])])
        view = dict(result, kind="tax_screen", mode="exchange")
        excerpt = dict(result, rows=result["rows"][:15])
        return CallToolResult(content=[TextContent(type="text", text=render_roster(excerpt))],
                              structured_content={"tax_screen": view}, meta={"opm/tax-screen": view})
    if isinstance(query, TaxQuery):
        from open_proxy_mcp.services.tax_screen import screen, render
        filters = TaxFilters(**query.model_dump(exclude={"kind", "offset", "limit"}))
        result = await screen(filters, query.offset, query.limit)
        if "rows" not in result:
            return CallToolResult(is_error=True, content=[TextContent(type="text", text=result["message"])],
                                  meta={"opm/chartStatus": result["message"]})
        return CallToolResult(content=[TextContent(type="text", text=render(result))],
                              structured_content={"tax_screen": result}, meta={"opm/tax-screen": result})


ChartQuery = Annotated[
    RosterQuery | TaxQuery | TimelineQuery | MeetingQuery | PerformanceQuery | FinancialQuery
    | SupplyQuery | ContractFlowQuery | ScreeningFunnelQuery | PeerFinancialQuery,
    Field(discriminator="kind"),
]


def register_tools(mcp):
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @mcp.tool(annotations=read_only, title="저PBR 지정 기업 · 주가누르기방지법 후보와 최대주주")
    async def screen_low_pbr(
        scope: Literal["krx_designated", "tax_candidates", "tax_borderline"] = "tax_candidates",
        market: Literal["all", "KOSPI", "KOSDAQ"] = "all",
        company: str = "",
    ) -> CallToolResult:
        """거래소가 지정한 저PBR 기업 어디야? 주가누르기방지법에서 예외 기준을 간신히 넘길 만한 회사는 어디야?
        주가누르기방지법 해당 기업·최대주주·순자산 질문은 기본 tax_candidates. 첫 화면에 최대주주 본인 유형·이름·지분율·공개 나이와 주당·보유분 장부 순자산 비교를 표시한다. 한국거래소 공식 저PBR 공표·지정 기업 명단은 krx_designated. 상속세·증여세 주식평가 예외 경계 후보는 tax_borderline.
        첫 질문에서 바로 회사별 근거를 펼칠 수 있는 명단을 반환한다. 회사명과 시장을 생략하면 전체 시장.
        거래소 공표일·PBR 또는 최근 여섯 반기 업종 순위, 최대주주 개인·법인·나이·승계 공시 근거를 확인한다.
        """
        if scope == "krx_designated":
            return await low_pbr_result(RosterQuery(kind="krx_low_pbr", market="" if market == "all" else market,
                                                    company=company))
        return await low_pbr_result(TaxQuery(kind="tax_screen", group="borderline" if scope == "tax_borderline" else "candidates", market=market, company=company))

    @mcp.tool(annotations=read_only)
    async def display_chart(
        view_id: str = "", query: ChartQuery | None = None,
        edges: list[ContractEdge] | None = None, as_of: date | None = None, focus: Party | None = None,
    ) -> CallToolResult:
        """경영권 분쟁·지분변동·공개매수·증자·소송·의결권·주총 등 여러 사건의 흐름/연표는 query.kind="governance_timeline"과 회사명으로 한 화면에 표시한다. 주총이 함께 언급돼도 시간순 흐름이면 이 유형을 먼저 호출한다.
        거래소가 지정한 저PBR 기업은 kind=krx_low_pbr로 KIND 공표 명단을 연다. 주가누르기방지법에서 예외 기준을 간신히 넘길 만한 회사는 kind=tax_screen, group=borderline으로 반기별 근거가 있는 별도 명단을 연다.
        주총 안건·주주제안, 정관 변경, 주가와 지수 수익률 비교, 분기 매출과 영업이익률, 현금흐름·차입금 추이를 채팅에서 바로 보여준다.
        제품을 어디에 파는지, 장비를 누가 공급하는지 묻는 첫 질문은 query.kind="supply_chain", company=회사 또는 브랜드, product=품목으로 채팅에 공급망 앱을 연다. 여러 회사를 연결할 때 related_company에 함께 지정한 회사를 넣고, 미국 등 거래 상대 국가를 지정하면 counterparty_country에 넣는다.
        분기별 매출·영업이익의 변화나 이익률 질문에는 quarterly_earnings를 먼저 호출한다. 해당 질문은 회사명과 query.kind로 직접 조회한다. 여러 회사의 주가 비교는 compare_stock_returns, 연간 자기자본이익률은 annual_roe로 조회한다.
        기업 간 투자·서버 대금은 공개 공시를 확인한 뒤 edges(거래 목록), as_of(조회일), focus(중심 기업)를 최상위 인자로 보낸다. query는 생략한다. 각 거래에 payer, recipient, status, terms, source_date, source_url을 넣는다. amount는 통화 포함 문자열. status는 cash, noncash, investment_commitment, purchase_commitment, recognized_revenue, intent, guarantee 중 하나.
        여러 국내 회사의 주주환원·현금흐름·실적·멀티플 비교는 query.kind="peer_financials", companies에 모두 넣어 한 번만 호출한다. 멀티플도 물으면 valuation=true. 동시에 비교할 지표가 지정되면 metrics에 담는다. 표만 필요하거나 이미 같은 결과를 표시했으면 별도 위젯을 추가하지 않는다.
        여러 조건으로 국내 종목을 차례로 좁히면 같은 답변에서 query.kind="screening_funnel"로 이미 확인한 단계별 집계를 재조회 없이 표시한다. stages에는 label, remaining 또는 count를 넣고, 최종 후보는 candidates 또는 final에 전달한다. 마지막 거래일 시총은 자동 조회한다.
        이미 준비된 차트·배당·지분·의결권 보고서가 있으면 반환된 view_id만 전달한다.
        """
        if edges is not None or focus is not None or as_of is not None:
            if query is not None or view_id or not edges or as_of is None:
                return CallToolResult(is_error=True, content=[TextContent(type="text", text=(
                    "기업 관계도에는 edges와 as_of를 함께 입력하세요. focus는 선택이며 query와 view_id는 생략합니다."))])
            return ContractFlowQuery(kind="contract_flow", edges=edges, as_of=as_of, focus=focus).result()
        if view_id and query is None:
            return open_view("display_chart", view_id)
        if not query or view_id:
            return CallToolResult(is_error=True, content=[TextContent(type="text", text="화면 번호 또는 조회 조건 중 하나를 입력하세요.")])
        if isinstance(query, (PeerFinancialQuery, ScreeningFunnelQuery)):
            return await query.result()
        if isinstance(query, ContractFlowQuery):
            return query.result()
        if isinstance(query, (RosterQuery, TaxQuery)):
            return await low_pbr_result(query)
        if isinstance(query, TimelineQuery):
            from .governance_timeline import governance_timeline
            return await governance_timeline(query.company, query.start_date, query.end_date)
        if isinstance(query, SupplyQuery):
            from .supply_chain import supply_chain
            return await supply_chain(query.company, query.product, query.direction, query.related_company, query.counterparty_country)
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
