"""First-turn supply chain view."""
from typing import Annotated, Literal

from mcp.types import CallToolResult, TextContent
from pydantic import Field

from open_proxy_mcp.services.supply_chain import REGIONS, lookup


async def supply_chain(
    company: Annotated[str, Field(min_length=1, max_length=100, description="제조사, 구매사 또는 제품 브랜드")],
    product: Annotated[str, Field(max_length=100, description="질문에 나온 제품명. 예: 변압기, 통신장비")] = "",
    direction: Literal["customers", "suppliers", "both"] = "both",
) -> CallToolResult:
    """제품을 어디에 파는지, 누가 납품·제조하는지, 국내외 공급망·고객사를 묻는 첫 질문에 사용한다.
    Who supplies this equipment? Where does the manufacturer sell its transformers? Return the clickable supply chain immediately.
    회사나 브랜드와 품목을 넣는다. 주요 실명 거래와 확인된 최종 수요·유통 경로를 공급사 → 구매사 순서로 표시한다.
    """
    focus, edges, scope = await lookup(company.strip(), product.strip(), direction)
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
