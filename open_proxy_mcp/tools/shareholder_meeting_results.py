"""주총 결과 (사후) — KIND 기반."""

from __future__ import annotations

from open_proxy_mcp.services.contracts import as_pretty_json
from open_proxy_mcp.services.shareholder_meeting import build_shareholder_meeting_payload
from open_proxy_mcp.tools._meeting_views import result_view
from open_proxy_mcp.tools._shareholder_meeting_render import (
    render_ambiguous,
    render_error,
    render_results,
)


def register_tools(mcp):

    @mcp.tool()
    async def shareholder_meeting_results(
        company: str,
        meeting_type: str = "auto",
        year: int = 0,
        start_date: str = "",
        end_date: str = "",
        lookback_months: int = 12,
        format: str = "md",
    ) -> str:
        """desc: 주주총회 **의결 결과** (사후). 안건별 가결/부결 + 찬반율. DART API 우선, KIND fallback.
        format: md/json/chart. 그림은 출석주식수 기준 안건별 찬성률과 결의 결과를 표시한다.
        when: 주총 종료 후 실제 의결 결과 확인. 사전 안건은 `shareholder_meeting_notice`. 후속 공시(배당/자사주/구조)는 dividend_disclosure·treasury_share 등 각 tool 직접 호출.
        rule: 결과 공시는 거래소 수시공시(접수번호 9번째 자리 8 유가·9 코스닥·6 코넥스) — 계열과 상관없이 DART 원문 fetch, 거래소 번호 대체는 유가(80→00)만. 표 서식은 비고(remark, 가결과 어긋나면 remark_contradicts_pass)·기타사항 무효처리 문장(void_notice), 줄글 서식은 원문 결과문(passed_raw)도 싣는다. 결과 미공시(KIND 노출 지연) 시 status=pending_or_missing.
        meeting_type: `auto` / `annual` / `extraordinary`
        ref: shareholder_meeting_notice, dividend_disclosure, treasury_share, proxy_contest, evidence
        """
        payload = await build_shareholder_meeting_payload(
            company,
            meeting_type=meeting_type,
            scope="results",
            include_charter_view=True,
            year=year or None,
            start_date=start_date,
            end_date=end_date,
            lookback_months=lookback_months,
        )
        if format == "json":
            return result_view(as_pretty_json(payload), payload)
        status = payload.get("status")
        if status == "ambiguous":
            return render_ambiguous(payload, "shareholder_meeting_results")
        if status in {"exact", "partial", "requires_review", "conflict"}:
            return result_view(render_results(payload), payload)
        return render_error(payload, "shareholder_meeting_results")
