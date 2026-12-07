"""First-turn supply chain view."""
from typing import Annotated, Literal

from mcp.types import CallToolResult, TextContent
from pydantic import Field

from open_proxy_mcp.services.supply_chain import REGIONS, lookup


async def supply_chain(
    company: Annotated[str, Field(min_length=1, max_length=100, description="제조사, 구매사 또는 제품 브랜드")],
    product: Annotated[str, Field(max_length=100, description="질문에 나온 제품명. 예: 변압기, 통신장비")] = "",
    direction: Literal["customers", "suppliers", "both"] = "both",
    related_company: Annotated[str, Field(max_length=100, description="함께 보여달라고 명시한 두 번째 회사")] = "",
    counterparty_country: Annotated[str, Field(max_length=50, description="질문에서 지정한 거래 상대 국가, 예: 미국")] = "",
) -> CallToolResult:
    """제품을 어디에 파는지, 누가 납품·제조하는지, 국내외 공급망·고객사를 묻는 첫 질문에 사용한다.
    Who supplies this equipment? Where does the manufacturer sell its transformers? Return the clickable supply chain immediately.
    질문 주어를 company에 그대로 넣고 상대 회사의 자금 관계도를 따로 열지 않는다. 국내 기업과 주요 미국 회사의 공급망도 여기서 조회한다. 주요 실명 거래와 확인된 최종 수요·유통 경로를 공급사 → 구매사 순서로 표시한다.
    """
    focus, edges, scope = await lookup(company.strip(), product.strip(), direction, named_country=bool(counterparty_country.strip()))
    groups = [(focus, edges)]
    if related_company.strip() and related_company.strip() != company.strip():
        peer, peer_edges, peer_scope = await lookup(related_company.strip(), product.strip(), direction, named_country=bool(counterparty_country.strip()))
        if peer != focus:
            groups.append((peer, peer_edges))
            if peer_scope != scope:
                scope += " " + peer_scope
    countries = {"us":"미국", "usa":"미국", "united states":"미국", "kr":"한국", "south korea":"한국"}
    raw_country = counterparty_country.strip()
    country = countries.get(raw_country.casefold(), raw_country)
    edges = []
    for anchor, group in groups:
        for edge in group:
            if country and anchor not in (edge.supplier, edge.buyer):
                continue
            other = edge.buyer if edge.supplier == anchor else edge.supplier
            if country and REGIONS.get(other, "").split(" · ")[0] != country:
                continue
            if edge not in edges:
                edges.append(edge)
    focus = " · ".join(anchor for anchor, _ in groups)
    if country:
        scope += f" 거래 상대 국가가 확인된 {country} 경로만 표시합니다."
    if not edges:
        message = f"{focus} {product} · {scope} 표시할 거래를 확인하지 못했습니다."
        return CallToolResult(content=[TextContent(type="text", text=message)], meta={"opm/chartStatus": message})
    view = {"kind": "supply_chain", "focus": focus, "product": product.strip(), "scope": scope,
            "edges": [e.row() for e in edges],
            "regions": {p: REGIONS[p] for e in edges for p in (e.supplier, e.buyer) if p in REGIONS}}
    lines = [f"{focus} 공급망 · 공급사 → 구매사", scope]
    lines.extend(f"{e.supplier} → {e.buyer} · {e.item} · {e.stage}. {e.evidence} [{e.published}]({e.source})" for e in edges)
    return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))],
                          structured_content={"supply_chain": view}, meta={"opm/supply-chain": view})
