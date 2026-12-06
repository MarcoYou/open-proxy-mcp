"""order_contracts public tool — 수주(단일판매·공급계약) 추적."""

from __future__ import annotations

from typing import Any

from open_proxy_mcp.services.contracts import as_pretty_json
from open_proxy_mcp.tools._shared import krw_with_raw as _won
from open_proxy_mcp.services.order_contracts import build_order_contracts_payload


def _render_error(payload: dict[str, Any]) -> str:
    lines = [f"# order_contracts: {payload.get('subject', '')}", ""]
    for warning in payload.get("warnings", []):
        lines.append(f"- {warning}")
    return "\n".join(lines)


def _render_ambiguous(payload: dict[str, Any]) -> str:
    data = payload.get("data", {})
    lines = [
        f"# order_contracts: {data.get('query', '')}",
        "",
        "회사 식별이 애매해 자동 선택하지 않았다.",
        "",
        "| 회사명 | ticker | corp_code |",
        "|------|--------|-----------|",
    ]
    for item in data.get("candidates", []):
        lines.append(f"| {item.get('corp_name', '')} | `{item.get('ticker', '')}` | `{item.get('corp_code', '')}` |")
    return "\n".join(lines)


def _pct(v) -> str:
    """매출대비% — None이면 'None%' 노출 방지 ('-'). 0%는 그대로."""
    return f"{v}" if v is not None else "-"


def _period_cell(o: dict[str, Any]) -> str:
    a, b = o.get("period_start"), o.get("period_end")
    return f"{a or '?'}~{b or '?'}" if (a or b) else "-"


def _render(payload: dict[str, Any]) -> str:
    data = payload.get("data", {})
    s = data.get("signal_summary", {})
    orders = data.get("orders", []) or []
    win = data.get("window", {})
    lines = [
        f"# {data.get('canonical_name', '')} 수주 현황",
        "",
        f"- 조회 구간 {win.get('start_date', '')} ~ {win.get('end_date', '')}",
        "",
    ]
    if payload.get("warnings"):
        lines.append("## 유의사항")
        lines += [f"- {w}" for w in payload["warnings"]]
        lines.append("")

    lines += [
        "## 수주 시그널 요약",
        f"- 유효 계약 **{s.get('order_count', 0)}건** (외부 {s.get('external_count', 0)} / 내부·계열 {s.get('internal_count', 0)})",
        f"- 외부 수주 총액 **{_won(s.get('external_total_amount_won'))}**"
        + (f" — 이 중 조건부 {_won(s['conditional_amount_won'])}({s.get('conditional_count')}건, 조건이 채워져야 매출이 된다)"
           if s.get("conditional_amount_won") else ""),
        f"- 최근 매출액 대비 — 단일 최대 **{_pct(s.get('max_revenue_ratio_pct'))}%** / 합계 {_pct(s.get('sum_revenue_ratio_pct'))}%",
        f"- 기재정정 {s.get('correction_count', 0)}건 (변경계약 — 아래 비교)",
    ]
    if s.get("terminated_count"):
        lines.append(
            f"- ⚠️ 계약 해지 **{s.get('terminated_count')}건** {_won(s.get('terminated_total_amount_won'))}"
            + (f" (해지 매출대비 최대 {s.get('max_terminated_revenue_ratio_pct')}%)" if s.get("max_terminated_revenue_ratio_pct") else "")
        )
    lines.append("")

    lines += [
        "## 계약별 (최신순, 정정 반영 후)",
        "| 공시일 | 계약명 | 상대방 | 계약금액 | 매출대비 | 계약기간 | 외부 | 정정 |",
        "|--------|--------|--------|---------|---------|----------|------|------|",
    ]
    for o in orders[:25]:
        corr = ""
        cd = o.get("correction_diff") or {}
        if cd.get("amount_change_pct") is not None:
            sign = "↑" if cd["amount_change_pct"] > 0 else "↓"
            corr = f"{sign}{abs(cd['amount_change_pct'])}%"
        elif cd.get("amount_first_disclosed"):
            corr = "금액 공개"      # 공시유보로 비공개였던 금액이 정정으로 처음 적혔다 — 증감이 아니다
        elif o.get("correction_count"):
            corr = f"{o['correction_count']}회"
        rev_cell = f"{_pct(o.get('revenue_ratio_pct'))}%"
        if o.get("ratio_warning"):  # 공시값과 불일치해 계산값 채택 — 공시값 병기
            rev_cell += f" ⚠(공시 {o.get('revenue_ratio_disclosed_pct')}%)"
        amount_cell = _won(o.get("contract_amount_won"))
        if o.get("is_conditional") and o.get("conditional_amount_won"):
            amount_cell += (" (전액 조건부)" if not o.get("confirmed_amount_won")
                            else f" (조건부 {_won(o['conditional_amount_won'])})")
        lines.append(
            f"| {o.get('rcept_dt', '')} | {(o.get('contract_name') or '-')[:24]} | {(o.get('counterparty') or '-')[:14]} "
            f"| {amount_cell} | {rev_cell} | {_period_cell(o)} | {'O' if o.get('is_external') else '계열'} | {corr or '-'} |"
        )
    holds = [o for o in orders[:25] if o.get("hold_until") or o.get("hold_reason")]
    if holds:
        def _hold(o: dict[str, Any]) -> str:
            why = " ".join(x for x in (o.get("hold_reason"), f"{o['hold_until']}까지" if o.get("hold_until") else "") if x)
            return f"{o.get('rcept_dt', '')} {(o.get('contract_name') or '-')[:14]}: {why}"
        lines += ["", "> 공시유보 — " + " · ".join(_hold(o) for o in holds[:5])
                  + " (금액·상대방이 비공개일 수 있다 — 기한 뒤 정정으로 공개)"]

    terminations = data.get("terminations", []) or []
    if terminations:
        lines += ["", f"## 계약 해지 {len(terminations)}건 (부정 시그널)",
                  "| 공시일 | 해지 계약명 | 상대방 | 해지금액 | 매출대비 | 해지 사유 |",
                  "|--------|-----------|--------|---------|---------|-----------|"]
        for t in terminations[:10]:
            lines.append(
                f"| {t.get('rcept_dt', '')} | {(t.get('contract_name') or '-')[:24]} | {(t.get('counterparty') or '-')[:14]} "
                f"| {_won(t.get('terminated_amount_won'))} | {_pct(t.get('revenue_ratio_pct'))}% | {(t.get('termination_reason') or '-')[:40]} |"
            )

    return "\n".join(lines)


def register_tools(mcp):

    @mcp.tool()
    async def order_contracts(
        company: str,
        start_date: str = "",
        end_date: str = "",
        max_documents: int = 30,
        format: str = "md",
    ) -> str:
        """desc: 회사의 **수주**(단일판매·공급계약체결) 추적 — 계약금액·**매출액 대비%**·상대방·계약기간. 적자 디폴트인 코스닥 바이오/기술주에서 수주 = 미래 매출 가시성 시그널. 기재정정(변경계약) 자동 dedup + 증액/감액 diff.
        when: 제품을 어디에 팔고 누가 공급하는지 묻는 질문은 supply_chain. 얼마짜리 수주를 따냈나, 수주가 매출 대비 얼마나 큰가(적자기업 가시성), 최근 수주 모멘텀, 외부 수주 vs 계열 일감(공시 관계필드 기준), 계약 해지, 수주 증액/감액 변경. 지분 인수/매각(타법인주식)은 `corporate_deals`.
        rule: DART list.json I001 — 단일판매ㆍ공급계약체결/해지 (일반+자율공시 모두 I001, 자회사 변형 포함). 본문 파싱: 계약금액(단위 원/천원/백만원 환산)·최근매출액·매출액대비%·상대방·관계(외부/계열)·계약기간. dedup: (계약명+상대방) 그룹 + 정정본 정정전금액으로 원본↔정정 매칭(같은 키라도 금액 체인 불일치 시 별개). 기본 lookback 24개월.
        max_documents: 본문 파싱 상한 (기본 30).
        ref: corporate_deals (타법인주식 지분 인수/매각), financial_metrics (매출·수익성), evidence (원문 확인)
        """
        payload = await build_order_contracts_payload(
            company,
            start_date=start_date,
            end_date=end_date,
            max_documents=max(5, min(max_documents, 50)),
        )
        if format == "json":
            return as_pretty_json(payload)
        if payload.get("status") == "ambiguous":
            return _render_ambiguous(payload)
        if payload.get("status") == "error":
            return _render_error(payload)
        return _render(payload)
