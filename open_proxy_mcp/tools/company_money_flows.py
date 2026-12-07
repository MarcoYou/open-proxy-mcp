"""Trace counterparties from a single issuer and return the public relationship widget."""
import asyncio
from collections import Counter
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from mcp.types import CallToolResult, TextContent

from open_proxy_mcp.services import sec_edgar as sec
from open_proxy_mcp.services.sec_relationships import discover, filing_edges, short_name
from .contract_flow import ContractEdge, ContractFlowQuery


# Dated issuer announcements supplement EDGAR, including privately held parties.
# Each record is an individual announced transaction. Do not upgrade to cash on
# the strength of a round total, a press report or an unrelated closing filing.
ROUND = "https://openai.com/index/scaling-ai-for-everyone/"
AZURE = "https://blogs.microsoft.com/blog/2025/11/18/microsoft-nvidia-and-anthropic-announce-strategic-partnerships/"
AWS = "https://openai.com/index/amazon-partnership/"
ANNOUNCEMENTS = (
    ("2026-02-27", ROUND, "NVIDIA", "OpenAI", "investment_commitment", "USD 30 billion", "오픈AI가 투자 유치 발표에서 엔비디아 배정액을 밝혔다. 이 발표는 개별 납입 일정을 밝히지 않았다."),
    ("2026-02-27", ROUND, "SoftBank", "OpenAI", "investment_commitment", "USD 30 billion", "오픈AI가 발표한 이번 투자 라운드의 소프트뱅크 배정액."),
    ("2026-02-27", AWS, "Amazon", "OpenAI", "investment_commitment", "USD 50 billion", "초기 투자 150억 달러와 조건 충족 시 후속 투자 350억 달러를 합한 발표액."),
    ("2026-02-27", AWS, "OpenAI", "Amazon", "purchase_commitment", "추가 USD 100 billion", "오픈AI가 AWS와 맺은 기존 클라우드 계약을 8년간 확대하기로 발표한 증액분."),
    ("2025-11-18", AZURE, "NVIDIA", "Anthropic", "investment_commitment", "최대 USD 10 billion", "엔비디아가 앤트로픽에 투자하기로 한 상한. 회사 공동 발표 기준."),
    ("2025-11-18", AZURE, "Microsoft", "Anthropic", "investment_commitment", "최대 USD 5 billion", "마이크로소프트가 앤트로픽에 투자하기로 한 상한. 회사 공동 발표 기준."),
    ("2025-11-18", AZURE, "Anthropic", "Microsoft", "purchase_commitment", "USD 30 billion", "Azure 용량 300억 달러 구매 약정과 최대 1GW의 추가 용량 계약을 발표했다."),
)
# Signed historical orders and completed issuances may drop out of the latest
# periodic report. Index both the event and the filing date used to substantiate it.
ARCHIVED_CONTRACTS = (
    ContractEdge(payer="NVIDIA", recipient="CoreWeave", status="purchase_commitment", amount="초기 $6.3 billion",
                 terms="서비스 인도·가용성 조건 충족 시 2032년 4월까지 미판매 잔여 용량을 구매. 최초 주문서 가치이며 누적 지급액은 공개하지 않았다.",
                 source_date="2025-09-15", source_url="https://www.sec.gov/Archives/edgar/data/1769628/000176962825000047/crwv-20250909.htm"),
    ContractEdge(payer="CoreWeave", recipient="OpenAI", status="noncash", amount="$350 million",
                 terms="2025년 3월 31일 보통주 875만 주를 주당 40달러로 발행. 코어위브가 대가로 받은 현금은 없다. 투자설명서에서 배정 대상과 발행 조건을 확인할 수 있다.",
                 source_date="2025-05-15", source_url="https://www.sec.gov/Archives/edgar/data/1769628/000176962825000014/crwv-20250331.htm",
                 supporting_source_url="https://www.sec.gov/Archives/edgar/data/1769628/000119312525067651/d899798d424b4.htm"),
    ContractEdge(payer="공모 보통주 투자자", recipient="Oracle", status="investment_executed", amount="예상 순조달액 약 $9.9 billion",
                 terms="2026년 11월 4일 보통주 공모 종결. 금액은 투자설명서의 비용 차감 후 예상 순조달액이다. BofA Securities는 인수단 대표이며 최종 매수자별 배정액은 밝히지 않았다.",
                 source_date="2026-11-04", source_url="https://www.sec.gov/Archives/edgar/data/1341439/000119312526447507/d131790d8k.htm#:~:text=Issuance%20of%20%2410%20Billion%20of%20Common%20Stock",
                 supporting_source_url="https://www.sec.gov/Archives/edgar/data/1341439/000119312526445847/d181425d424b5.htm"),
    ContractEdge(payer="공모채 투자자", recipient="Oracle", status="debt_issued", amount="액면 $10 billion",
                 terms="2026년 11월 4일 선순위채 다섯 종 발행 종결. 표시액은 발행 액면 합계다. 인수단 대표 BofA Securities가 최종 채권 보유자라는 의미는 아니다.",
                 source_date="2026-11-04", source_url="https://www.sec.gov/Archives/edgar/data/1341439/000119312526447507/d131790d8k.htm#:~:text=Oracle%20consummated%20the%20issuance%20and%20sale",
                 supporting_source_url="https://www.sec.gov/Archives/edgar/data/1341439/000119312526445846/d181336d424b2.htm"),
    ContractEdge(payer="CoreWeave", recipient="Core Scientific", status="recognized_revenue",
                 amount="$215.432 million", period="2026년 7–9월",
                 terms="공급사 코어사이언티픽은 코로케이션 매출 전액이 코어위브에서 발생했다고 밝혔다. 표는 천 달러 단위이며 해당 분기의 매출은 215,432천 달러다.",
                 source_date="2026-11-05", source_url="https://www.sec.gov/Archives/edgar/data/1839341/000183934126000030/core-20260930.htm#f-116",
                 supporting_source_url="https://www.sec.gov/Archives/edgar/data/1839341/000183934126000030/core-20260930.htm#:~:text=Our%20colocation%20revenue%20is%20currently%20derived%20entirely%20from%20a%20single%20customer"),
)
NAMES = {"NVDA": "NVIDIA", "MSFT": "Microsoft", "AMZN": "Amazon", "CRWV": "CoreWeave",
         "TSLA": "Tesla", "ORCL": "Oracle", "오픈AI": "OpenAI", "오픈에이아이": "OpenAI",
         "스페이스X": "SpaceX", "소프트뱅크": "SoftBank"}


def connected(edges, focus):
    direct = [e for e in edges if focus.casefold() in {e.payer.casefold(), e.recipient.casefold()}]
    peers = {p.casefold() for e in direct for p in (e.payer, e.recipient)}
    result, seen = [], set()
    for edge in [*direct, *edges]:
        identity = (edge.payer.casefold(), edge.recipient.casefold(), edge.status, edge.terms, edge.period, edge.amount)
        if identity not in seen and peers.intersection((identity[0], identity[1])):
            result.append(edge.model_copy())
            seen.add(identity)
    # A closing filing and a later quarterly note often describe the same
    # placement. Match investor, issuer, transaction month and per-share price
    # before attaching the note as corroboration to the stronger cash record.
    placements = {}
    for i, edge in enumerate(result):
        if edge.status not in {"cash", "investment_executed"}:
            continue
        month = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December) (?:[0-9]{1,2}, )?([0-9]{4})", edge.terms)
        price = re.search(r"price of \$([0-9,.]+) per share", edge.terms)
        amount = re.fullmatch(r"\$([0-9,.]+) (billion|million)", edge.amount or "")
        if month and price and amount:
            identity = (edge.payer.casefold(), edge.recipient.casefold(), month.groups(), price[1],
                        float(amount[1].replace(",", "")), amount[2])
            placements.setdefault(identity, {}).setdefault(edge.status, []).append(i)
    redundant = set()
    for group in placements.values():
        cash, notes = group.get("cash", []), group.get("investment_executed", [])
        if len(cash) == len(notes) == 1:
            result[cash[0]].supporting_source_url = result[notes[0]].source_url
            redundant.add(notes[0])
    return [e for i, e in enumerate(result) if i not in redundant][:40]


async def company_money_flows(company: str, as_of: date | None = None) -> CallToolResult:
    """제품·부품 거래처와 국내외 공급망에는 supply_chain을 질문의 원래 기업으로 호출한다. 상대 회사의 투자망을 대신 열지 않는다. 미국 기업은 누구한테 투자받고 누구한테 돈을 벌어? 투자자와 주요 고객, 매출처·수주처를 묻는 첫 질문에 사용한다. 누가 누구에게 투자하고 누가 서버값을 내는지, AI 업계 순환투자·클라우드 대금·보증을 공시에서 찾아 클릭 가능한 관계도로 보여준다. Who funds this company, and who pays it? Trace investors, named customers, circular financing and cloud payments. 첫 질문에 회사 한 곳만 주면 상대 회사를 찾아 원문을 붙인다."""
    today = datetime.now(ZoneInfo("America/New_York")).date()
    cutoff = as_of or today
    company = company.strip()
    if not company or len(company) > 80 or cutoff > today or cutoff.year < 1995:
        return CallToolResult(is_error=True, content=[TextContent(type="text", text="회사명과 오늘까지의 SEC 조회 기준일을 확인하세요.")])
    aliases = {k.casefold(): v for k, v in NAMES.items()}
    tickers = {v: k for k, v in NAMES.items() if k.isascii() and k.isupper()}
    canonical = {p.casefold(): p for row in ANNOUNCEMENTS for p in row[2:4]}
    canonical.update({p.casefold(): p for p in NAMES.values()})
    key = sec.ALIASES.get(company, company).casefold()
    name = aliases.get(key, canonical.get(short_name(key), ""))
    announcements = [ContractEdge(payer=p, recipient=r, status=s, amount=a, terms=t, source_url=u, source_date=d)
                     for d, u, p, r, s, a, t in ANNOUNCEMENTS if d <= cutoff.isoformat()]
    async with sec.sec_client() as client:
        try:
            focus, found, warnings = await discover(client, tickers.get(name, company), cutoff.isoformat(), name)
        except sec.SecError as exc:
            return CallToolResult(is_error=True, content=[TextContent(type="text", text=str(exc))])
        edges = [ContractEdge(**e) for e in found] + announcements + [e for e in ARCHIVED_CONTRACTS if e.source_date <= cutoff]
        initial = connected(edges, focus)
        if initial and not warnings:
            # A private customer may name no investor in its own filing. Read the
            # issuers on both sides of its known transactions, including suppliers
            # and co-investors reached via that customer.
            partners = Counter(p for e in initial for p in (e.payer, e.recipient) if p != focus)
            try:
                listing = await sec.read(client, sec.WEB + "/files/company_tickers.json", json_data=True)
            except sec.SecError as exc:
                listing = {}
                warnings.append(str(exc))
            read_count = 0
            for peer, _ in partners.most_common():
                try:
                    cik = sec.listed_issuer(listing, tickers.get(peer, peer))
                except sec.SecError:
                    continue
                if read_count >= 6:
                    break
                read_count += 1
                try:
                    forms = {"10-K", "10-Q", "20-F", "424B4"}
                    _, filings = await sec.submissions(client, cik, cutoff.isoformat(), form_filter=forms.__contains__)
                    report = next((f for f in filings if f["form"] in forms), None)
                    if report:
                        raw = await sec.read(client, report["url"])
                        extra = await asyncio.to_thread(filing_edges, raw, report, peer)
                        edges.extend(ContractEdge(**e) for e in extra)
                except sec.SecError as exc:
                    warnings.append(f"{peer} · {exc}")
                    if exc.status in {"rate_limited", "access_denied"}:
                        break
    edges = connected(edges, focus)
    scope = "조회한 SEC 공시와 날짜가 확인된 회사 발표 기준. 기간 매출과 기말 미수금은 수금액이 아닙니다. 투자 약정과 실제 집행액은 합산하지 않습니다."
    if warnings:
        scope += " 일부 조회 미완료 · " + " ".join(dict.fromkeys(warnings))
    if not edges:
        return CallToolResult(content=[TextContent(type="text", text=f"{focus} · {cutoff} · {scope} 방향과 당사자를 특정할 수 있는 거래를 찾지 못했습니다. us_filings에서 관련 계약이나 주석을 추가 조회할 수 있습니다.")], is_error=bool(warnings))
    return ContractFlowQuery(kind="contract_flow", focus=focus, edges=edges, as_of=cutoff).result(scope=scope, include_edges=True)
