from datetime import date

import asyncio
from open_proxy_mcp.services import sec_edgar as sec
from open_proxy_mcp.services.sec_relationships import filing_edges
from open_proxy_mcp.tools.company_money_flows import company_money_flows

FILING = {"filed": "2025-11-18", "url": "https://www.sec.gov/example.htm"}


def test_does_not_attribute_cash_to_announcement_or_negated_claim():
    html = """<html><p>We have not invested $8 billion in Acme common stock.</p>
    <p>We invested $2 billion in Beta common stock.</p>
    <p>We entered into guarantees with Gamma to back leases. Our obligation is capped at $10 billion.</p></html>"""
    edges = filing_edges(html.encode(), FILING, "Acme")
    assert [(e["recipient"], e["status"], e["amount"]) for e in edges] == [
        ("Beta", "investment_executed", "$2 billion"), ("Gamma", "guarantee", "최대 $10 billion")]
    assert all(e["source_url"].startswith(FILING["url"]+"#") for e in edges)


def test_completed_private_placement_uses_total_cash_not_unit_price():
    html = """<p>We entered into a Securities Purchase Agreement with NewCo Corporation.
    We completed the issuance and sale of our common stock at $80 per share for an aggregate purchase price of $2 billion in cash.</p>"""
    edge, = filing_edges(html.encode(), FILING, "Test Issuer")
    assert (edge["payer"], edge["recipient"], edge["status"], edge["amount"]) == ("NewCo", "Test Issuer", "cash", "$2 billion")


def test_as_of_and_upstream_error_remain_visible(monkeypatch):
    async def unavailable(*args, **kwargs):
        raise sec.SecError("access_denied", "SEC 거절")
    monkeypatch.setattr(sec, "read", unavailable)
    old = asyncio.run(company_money_flows("엔비디아", date(2025, 11, 17)))
    assert old.is_error and not old.structured_content
    partial = asyncio.run(company_money_flows("엔비디아", date(2025, 11, 18)))
    view = partial.structured_content["contract_flow"]
    assert "일부 조회 미완료" in view["scope"]
    assert all(e["source_date"] <= "2025-11-18" for e in view["edges"])
    assert {e["recipient"] for e in view["edges"]} == {"Anthropic", "Microsoft"}


def test_same_placement_at_two_reporting_dates_has_one_arrow():
    from open_proxy_mcp.tools.company_money_flows import connected
    from open_proxy_mcp.tools.contract_flow import ContractEdge

    base = dict(payer="Funder", recipient="Cloud", source_date="2026-01-23")
    cash = ContractEdge(**base, status="cash", amount="$2 billion", source_url="https://example.com/closing",
                        terms="January 23, 2026, par value $0.01 per share, at a price of $87.20 per share.")
    note = ContractEdge(**base, status="investment_executed", amount="$2.0 billion", source_url="https://example.com/note",
                        terms="January 2026, at a purchase price of $87.20 per share.")
    view = connected([note, cash], "Funder")
    assert view == [cash]
    assert str(view[0].supporting_source_url) == str(note.source_url)
