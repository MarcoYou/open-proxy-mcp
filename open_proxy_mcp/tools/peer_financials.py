"""Compare reported Korean fiscal-year figures across issuers in a single MCP App."""
import asyncio
from typing import Annotated, Literal

from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ConfigDict, Field, field_validator

from open_proxy_mcp.services.dart_safety import DART_EXTERNAL_ERRORS
from open_proxy_mcp.services.financial_metrics import build_financial_metrics_payload
from open_proxy_mcp.services.price_multiple_data import build_valuation_payload

ANNUAL = {
    "fcf_krw": "잉여현금흐름", "dividend_paid_krw": "현금배당 지급액",
    "revenue_krw": "매출", "operating_profit_krw": "영업이익", "operating_margin_pct": "영업이익률",
    "roe_pct": "자기자본이익률", "payout_ratio_pct": "배당성향",
}
MARKET = {"per_fy0": "PER (최근 결산)", "per_ttm": "PER (최근 12개월)", "pbr_mrq": "PBR", "dividend_yield_pct": "배당수익률"}


Metric = Literal["fcf_krw", "dividend_paid_krw", "revenue_krw", "operating_profit_krw", "operating_margin_pct",
                 "roe_pct", "payout_ratio_pct", "per_fy0", "per_ttm", "pbr_mrq", "dividend_yield_pct"]


class PeerFinancialQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["peer_financials"]
    companies: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(min_length=2, max_length=6)
    years: int = Field(default=5, ge=1, le=6)
    metric: Metric | Literal["overview"] = "overview"
    metrics: list[Metric] | None = Field(default=None, min_length=1, max_length=6,
                                         description="첫 화면에서 동시에 비교할 지표. 생략하면 실적·배당과 요청한 배수.")
    valuation: bool = Field(default=False, description="최근 종가 기준 투자배수와 배당수익률도 비교할 때 선택.")

    @field_validator("companies")
    @classmethod
    def distinct(cls, names):
        if len(set(names)) != len(names):
            raise ValueError("비교할 회사를 한 번씩 입력하세요.")
        return names

    async def result(self):
        include_market = self.valuation or self.metric in MARKET or any(k in MARKET for k in self.metrics or [])
        slots = asyncio.Semaphore(2)

        async def read(fetch, name, warning, **kwargs):
            async with slots:
                try:
                    return await fetch(name, **kwargs)
                except DART_EXTERNAL_ERRORS:
                    return {"warnings": [warning]}

        async def company_row(name):
            annual = read(build_financial_metrics_payload, name, "연간 재무 조회 지연", scope="yearly", years=self.years)
            if include_market:
                fin, market = await asyncio.gather(annual, read(build_valuation_payload, name, "투자배수 조회 지연"))
            else:
                fin, market = await annual, {}
            return _issuer(name, fin, market)

        issuers = await asyncio.gather(*(company_row(n) for n in self.companies))
        metrics = ANNUAL | (MARKET if include_market else {})
        if not any(any(v is not None for k, v in row.items() if k in ANNUAL)
                   for issuer in issuers for row in issuer["annual"]) and not any(
                       any(v is not None for v in issuer["market"].values()) for issuer in issuers):
            note = "조회한 기업의 연간 실적과 비교 지표를 확인할 수 없습니다."
            return CallToolResult(is_error=True, content=[TextContent(type="text", text=note)],
                                  meta={"opm/chartStatus": note})
        view = dict(kind=self.kind, metric=self.metric, metrics=metrics, market_metrics=list(MARKET) if include_market else [],
                    issuers=issuers, overview=list(dict.fromkeys(self.metrics)) if self.metrics else None)
        return CallToolResult(content=[TextContent(type="text", text=comparison_table(issuers, metrics))],
                              structured_content={"peer_financials": view}, meta={"opm/peer-financials": view})


def comparison_table(issuers, metrics):
    """A readable fallback and model-visible observations when a host omits the App."""
    lines = ["| 사업연도 | 기업 | " + " | ".join(metrics[k] + ("(억원)" if k.endswith("_krw") else "(%)")
             for k in ANNUAL) + " |", "|---|---|" + "---:|" * len(ANNUAL)]
    for year in sorted({row["year"] for i in issuers for row in i["annual"]}, reverse=True):
        for issuer in issuers:
            row = next((r for r in issuer["annual"] if r["year"] == year), None)
            if row:
                values = ["—" if row[k] is None else f"{row[k] / (1e8 if k.endswith('_krw') else 1):,.2f}" for k in ANNUAL]
                basis = {"CFS": "연결", "OFS": "별도"}.get(row.get("basis"), "")
                lines.append(f"| FY{year} | {issuer['name']} ({issuer['fiscal_month'] or '미확인'}월 결산·{basis}) | " + " | ".join(values) + " |")
    if "pbr_mrq" in metrics:
        lines.extend(["", "| 종가 기준일 | 기업 | PER(최근 결산) | PER(TTM) | PBR | 배당수익률(%) |", "|---|---|---:|---:|---:|---:|"])
        for issuer in issuers:
            values = ["—" if issuer["market"][k] is None else f"{issuer['market'][k]:,.2f}" for k in MARKET]
            lines.append(f"| {issuer['price_date'] or '미확인'} | {issuer['name']} | " + " | ".join(values) + " |")
    return "\n".join(lines)


def _issuer(name, financial, valuation):
    data = financial.get("data") or {}
    annual = []
    for row in data.get("yearly") or []:
        if row.get("reprt_code") != "11011" or row.get("period_basis") != "annual":
            continue
        in_won = row.get("functional_currency", "KRW") == "KRW" or row.get("fx_rate_to_krw")
        annual.append(dict(year=row.get("fiscal_year") or row["year"], basis=row.get("fs_div"),
                           **{k: row.get(k) if in_won or not k.endswith("_krw") else None for k in ANNUAL}))
    m = valuation.get("data") or {}
    return dict(name=data.get("canonical_name") or name, fiscal_month=data.get("fiscal_year_end_month"), annual=annual,
                price_date=m.get("price_date"), market={k: m.get("multiples", {}).get(k) for k in MARKET},
                receipts=[r["rcept_no"] for r in financial.get("evidence_refs", []) if r.get("rcept_no")],
                warnings=list(dict.fromkeys(financial.get("warnings", []) + valuation.get("warnings", []))))
