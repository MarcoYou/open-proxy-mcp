import asyncio
from unittest.mock import AsyncMock

from open_proxy_mcp.tools import peer_financials as peer
from open_proxy_mcp.services import price_multiple_data as multiples, screener


def test_comparison_aligns_annual_reports_and_keeps_partial_companies(monkeypatch):
    row = dict(year=2025, reprt_code="11011", period_basis="annual", functional_currency="USD",
               fcf_krw=10, operating_margin_pct=5)
    data = dict(data={"yearly": [row, {**row, "reprt_code":"11014"}]})
    monkeypatch.setattr(peer, "build_financial_metrics_payload", AsyncMock(side_effect=[data, TimeoutError()]))
    monkeypatch.setattr(peer, "build_valuation_payload", AsyncMock(return_value={"data":{
        "price_date":"20261204", "multiples":{"pbr_mrq":0}}}))
    reply = asyncio.run(peer.PeerFinancialQuery(kind="peer_financials", companies=["A","B"], valuation=True).result())
    a,b = reply.structured_content["peer_financials"]["issuers"]
    assert len(a["annual"]) == 1 and a["annual"][0]["fcf_krw"] is None
    assert a["annual"][0]["operating_margin_pct"] == 5 and a["market"]["pbr_mrq"] == 0
    assert not b["annual"] and b["price_date"] == "20261204"
    assert "0.00" in reply.content[0].text and "FY2025" in reply.content[0].text


def test_multiples_batch_preserves_order_absent_prices_and_basis(monkeypatch):
    monkeypatch.setattr(screener, "closing_market_caps", lambda codes, cutoff: ("2026-12-04", {"000002":100}))
    read = AsyncMock(return_value=(None,None,None,0.75,{"basis":{"pbr_mrq":"2025Q4"}}))
    monkeypatch.setattr(multiples, "_firm_val_at", read)
    data = asyncio.run(multiples.screen_firm_multiples(["000001","000002"], "20261205"))
    assert data["price_date"] == "2026-12-04" and data["rows"][0]["missing"] == "price"
    assert data["rows"][1]["pbr_mrq"] == 0.75 and data["rows"][1]["basis"] == {"pbr_mrq":"2025Q4"}
    read.assert_awaited_once_with("000002","20261204",closing_cap=100)
