"""Official investor relations presentations and page-level sources."""

from typing import Literal

from mcp.types import ToolAnnotations

from open_proxy_mcp.services.ir_materials import ir_query, render_list


def register_tools(mcp):
    @mcp.tool(
        title="공식 IR 자료 · 실적발표 PDF | Investor relations presentations",
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                    idempotentHint=True, openWorldHint=True),
    )
    async def ir_materials(company: str, year: int = 0, quarter: int = 0,
                           document_id: str = "", page: int = 0,
                           read: Literal["auto", "index", "table_image"] = "auto"):
        """Find a Korean listed company's official IR materials, earnings release PDF and segment results.
        한국 상장사 IR 자료·기업설명회·실적발표 원본 또는 그 자료에 관한 후속 질문에 사용한다.
        “삼성전자 IR 자료 줘”처럼 회사만 주면 최신 분기를 찾아 [원본 PDF 열기] 링크를 반환한다.
        “그럼 반도체 영업이익은?”처럼 같은 자료의 부문별 매출·영업이익을 물으면 직전 회사·기간·자료번호를 이어받는다.
        document_id만 주면 쪽 목록, page를 주면 해당 쪽의 텍스트·단위·출처를 읽는다.
        금액 뒤에 해당 쪽의 클릭 가능한 원본 링크(#page=N 포함)를 그대로 인용한다.
        year·quarter는 기간을 지정할 때만 사용한다. 다음 쪽 목록은 read=index와 시작 쪽을 지정한다. 표의 행·열이 불분명한 쪽만 read=table_image로 확인한다.
        """
        if page < 0 or (not document_id and (page or read != "auto")) or (read == "table_image" and not page):
            return "자료를 먼저 선택하고, 원본 쪽을 읽을 때는 1부터 시작하는 쪽 번호를 지정하세요."
        mode = read if page else "index"
        result = await ir_query(company, year, quarter, "", "", "auto", document_id, page or 1, mode)
        if isinstance(result, dict):
            return render_list(result, latest_only=not year)
        return result
