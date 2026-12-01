"""Mount a prepared app after the source tool has confirmed there is a view."""
from mcp.types import CallToolResult, TextContent, ToolAnnotations

from open_proxy_mcp.services.widget_views import open_view


def register_tools(mcp):
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @mcp.tool(annotations=read_only)
    async def display_chart(view_id: str) -> CallToolResult:
        """Display a prepared interactive chart, meeting agenda, charter comparison or voting report.
        Use the view_id from a source tool's display instruction in the same reply.
        """
        return open_view("display_chart", view_id)

    @mcp.tool(annotations=read_only)
    async def display_value_up(
        view_id: str = "", company: str = "", year: int = 0,
        start_date: str = "", end_date: str = "",
    ) -> CallToolResult:
        """밸류업 플랜·기업가치 제고계획 이행 현황과 주주환원 집행을 조회해 채팅에 인터랙티브 화면을 연다.
        이행 내역, 목표 대비 실적, 이행 기반 예상 DPS를 물으면 company=회사명으로 바로 호출한다.
        전망 연도는 이행 조회 기간과 구분한다. 별도로 지정한 실적 기간만 year 또는 start_date/end_date로 제한한다.
        한 응답에서는 같은 회사·기간의 화면을 한 번만 연다. 이미 열었다면 그 결과를 사용한다.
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
