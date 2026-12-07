"""Physical product selection and host-facing first-turn widget contract."""
import asyncio

from mcp.types import TextContent

from open_proxy_mcp.services.supply_chain import contract_edges, party_key
from open_proxy_mcp.tools.supply_chain import supply_chain


def test_product_and_named_counterparty_are_required_for_filing_edges():
    base = dict(contract_name="전력변압기", counterparty="구매사", rcept_no="20260507000001",
                is_external=True, contract_amount_won=80)
    orders = [base, dict(base, contract_name="차단기", counterparty="다른 곳"),
              dict(base, counterparty="미공개"), dict(base, counterparty="계열사", subsidiary_report=True),
              dict(base, counterparty="종료사"), dict(base, counterparty="대형 고객사")]
    edges = contract_edges({"canonical_name":"공급사", "orders":orders,
                            "terminations":[{"counterparty":"종료사"}]}, "변압기")
    assert [(e.supplier, e.buyer, e.item) for e in edges] == [("공급사","구매사","전력변압기")]
    assert party_key("영국 National Grid") == party_key("National Grid")


def test_starlink_product_legs_and_service_legs_have_distinct_evidence():
    result = asyncio.run(supply_chain("Starlink", "통신장비", "suppliers"))
    view = result.structured_content["supply_chain"]
    assert result.meta["opm/supply-chain"] == view
    assert isinstance(result.content[0], TextContent)
    by_pair = {(e["supplier"], e["buyer"]): e for e in view["edges"]}
    assert "전력증폭기" in by_pair["Filtronic",view["focus"]]["item"]
    assert by_pair[view["focus"],"KT SAT"]["stage"] == "국내 재판매"
    assert by_pair["KT SAT","대한해운"]["stage"] == "개통"
    assert all(e["source"].startswith("https://") and e["published"] for e in view["edges"])
    unrelated = asyncio.run(supply_chain("Starlink", "변압기"))
    assert not unrelated.structured_content


def test_starlink_brand_and_translated_product_from_chat():
    from open_proxy_mcp.services.supply_chain import lookup
    for name, product in [("스타링크 (SpaceX)", "Starlink 위성 통신장비"), ("SpaceX / Starlink", "satellite communications equipment")]:
        _, edges, _ = asyncio.run(lookup(name, product, "suppliers"))
        assert any(edge.supplier == "Filtronic" for edge in edges)
    _, edges, _ = asyncio.run(lookup("스타링크", "로켓 엔진", "suppliers"))
    assert not edges



def test_korean_memory_supply_chain_keeps_the_requested_companies_as_suppliers():
    result = asyncio.run(supply_chain("000660", "", "customers", "삼성전자", "US"))
    view = result.structured_content["supply_chain"]
    assert view["focus"] == "SK하이닉스 · 삼성전자"
    pairs = {(e["supplier"], e["buyer"]): e["stage"] for e in view["edges"]}
    assert pairs["SK하이닉스", "NVIDIA"] == "구매사 공시"
    assert pairs["SK하이닉스", "OpenAI"] == "공급 의향서"
    assert pairs["삼성전자", "Tesla"] == "공급 계약"
    assert {supplier for supplier, _ in pairs} == {"SK하이닉스", "삼성전자"}
