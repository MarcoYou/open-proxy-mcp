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
    old = asyncio.run(company_money_flows("엔비디아", date(2025, 4, 1)))
    assert old.is_error and not old.structured_content
    partial = asyncio.run(company_money_flows("엔비디아", date(2025, 11, 18)))
    view = partial.structured_content["contract_flow"]
    assert "일부 조회 미완료" in view["scope"]
    assert all(e["source_date"] <= "2025-11-18" for e in view["edges"])
    assert {e["recipient"] for e in view["edges"]} == {"Anthropic", "Microsoft", "CoreWeave", "OpenAI"}


def test_same_placement_at_two_reporting_dates_has_one_arrow():
    from open_proxy_mcp.tools.company_money_flows import connected
    from open_proxy_mcp.tools.contract_flow import ContractEdge

    base = dict(payer="Funder", recipient="Cloud", source_date="2026-01-23")
    cash = ContractEdge(**base, status="cash", amount="$2 billion", source_url="https://example.com/closing",
                        terms="January 23, 2026, par value $0.01 per share, at a price of $87.20 per share.")
    note = ContractEdge(**base, status="investment_executed", amount="$2.0 billion", source_url="https://example.com/note",
                        terms="January 2026, at a purchase price of $87.20 per share.")
    view = connected([note, cash], "Funder")
    assert len(view) == 1 and view[0].source_url == cash.source_url
    assert cash.supporting_source_url is None
    assert str(view[0].supporting_source_url) == str(note.source_url)


def test_related_party_quarter_revenue_and_receivable_are_not_cash():
    html = b"""<p>ExampleCo is a related party. For the three months ended September 30, 2026, we recorded revenue from commercial arrangements with ExampleCo, inclusive of revenue-sharing payments, of $10.0 billion. Accounts receivable from ExampleCo as of September 30, 2026 and June 30, 2026 was $7.2 billion and $6.0 billion, respectively. We have made total funding commitments of $13.0 billion related to our investment, of which $12.0 billion has been funded as of September 30, 2026.</p>"""
    edges = filing_edges(html, FILING, "Issuer")
    assert [(e["payer"], e["recipient"], e["status"], e["amount"]) for e in edges] == [
        ("ExampleCo", "Issuer", "recognized_revenue", "$10.0 billion"),
        ("ExampleCo", "Issuer", "receivable", "$7.2 billion"),
        ("Issuer", "ExampleCo", "investment_commitment", "$13.0 billion"),
        ("Issuer", "ExampleCo", "investment_executed", "$12.0 billion"),
    ]
    assert edges[0]["period"].startswith("three months") and edges[1]["period"] == "September 30, 2026"
    ambiguous = html.replace(b"receivable from ExampleCo", b"receivable from OtherCo")
    assert len(filing_edges(ambiguous, FILING, "Issuer")) == 2


def test_same_pair_separate_cash_and_non_cash_from_historical_filing():
    from open_proxy_mcp.tools.company_money_flows import ARCHIVED_CONTRACTS, connected
    edges = connected([e for e in ARCHIVED_CONTRACTS if e.source_date.year == 2025], "NVIDIA")
    assert [(e.payer, e.recipient, e.status) for e in edges] == [
        ("NVIDIA", "CoreWeave", "purchase_commitment"), ("CoreWeave", "OpenAI", "noncash")]


def test_receivable_link_opens_matching_fact_not_prior_balance():
    html = b"""<p>Accounts receivable from Customer as of September 30, 2026 and June 30, 2026 was
    $<ix:nonfraction name="us-gaap:AccountsReceivableNet" scale="9" id="current">7.2</ix:nonfraction> billion and
    $<ix:nonfraction name="us-gaap:AccountsReceivableNet" scale="9" id="prior">6.0</ix:nonfraction> billion, respectively.</p>"""
    edge, = filing_edges(html, FILING, "Issuer")
    assert edge["amount"] == "$7.2 billion" and edge["source_url"] == FILING["url"] + "#current"


def test_customer_names_and_yearly_commitments_preserve_measure_and_role():
    html = b"""<p>Other significant customers include CloudCo and BrightCo.</p>
    <p>We recognized an aggregate of approximately 55% of our revenue from our top customer, CloudCo, for the year ended December 31, 2025.</p>
    <p>The Company has access to compute capacity and other services through an agreement with Blue Cloud Infrastructure (BCI) through early 2028. The remaining financial commitments for the years 2026, 2027, and 2028 are $2 million, $3 million, and $1 million, respectively.</p>"""
    edges = filing_edges(html, FILING, "Issuer")
    assert [(e["payer"], e["recipient"], e["amount"]) for e in edges if e["status"] == "customer"] == [
        ("CloudCo", "Issuer", None), ("BrightCo", "Issuer", None)]
    revenue, = (e for e in edges if e["status"] == "recognized_revenue")
    assert (revenue["payer"], revenue["amount"], revenue["period"]) == ("CloudCo", "매출의 약 55%", "year ended December 31, 2025")
    schedule = [(e["recipient"], e["period"], e["amount"]) for e in edges if e["status"] == "purchase_commitment"]
    assert schedule == [("Blue", "2026", "$2 million"), ("Blue", "2027", "$3 million"), ("Blue", "2028", "$1 million")]
    mismatch = html.replace(b", and $1 million", b"")
    assert all(e["status"] != "purchase_commitment" for e in filing_edges(mismatch, FILING, "Issuer"))


def test_issuer_aliases_follow_the_same_filing_lookup(monkeypatch):
    import importlib
    flows = importlib.import_module("open_proxy_mcp.tools.company_money_flows")
    calls = []

    async def discover(client, query, cutoff, name):
        calls.append((query, name))
        return name, [], ["upstream offline"]

    monkeypatch.setattr(flows, "discover", discover)
    for alias in ("오라클", "ORCL", "Oracle", "ORACLE CORP", "Oracle Corporation"):
        asyncio.run(company_money_flows(alias))
    assert calls == [("ORCL", "Oracle")] * 5
