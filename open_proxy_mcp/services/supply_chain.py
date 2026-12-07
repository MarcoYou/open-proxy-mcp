"""Product-specific routes. Keep a physical delivery distinct from a distribution right."""
from dataclasses import asdict, dataclass
from datetime import datetime
import re

from open_proxy_mcp.dart.client import DartClientError
from open_proxy_mcp.services.order_contracts import build_order_contracts_payload


@dataclass(frozen=True)
class Supply:
    supplier: str
    buyer: str
    item: str
    stage: str
    evidence: str
    published: str
    source: str

    def row(self):
        return asdict(self)


HD = "HD현대일렉트릭"
US_SALES = "HD현대일렉트릭 미국 판매법인"
STARLINK = "SpaceX (Starlink)"
POWER = (
    Supply(HD, US_SALES, "765kV 초고압 변압기", "판매법인 재발주",
           "미국 송전회사의 주문을 받은 애틀랜타 판매법인이 한국 본사에 재발주한 계약이다.",
           "2026-01-06", "https://kind.krx.co.kr/external/2026/01/06/000025/20251230000845/91370.htm"),
    Supply(US_SALES, "American Electric Power", "765kV 초고압 변압기", "최종 발주",
           "1분기보고서의 2026년 1월 5일 계약 행에서 미국 판매법인과 최종 고객 AEP를 함께 확인할 수 있다.",
           "2026-05-15", "https://kind.krx.co.kr/external/2026/05/15/002528/20260515005720/11013.htm#:~:text=765KV%20%EC%B4%88%EA%B3%A0%EC%95%95%20%EB%B3%80%EC%95%95%EA%B8%B0"),
    Supply(HD, "National Grid", "400·275kV 변압기 13대", "공급 계약",
           "영국 전력회사와 체결한 초고압 변압기 공급계약이다.", "2025-07-31",
           "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20250731800031"),
    Supply(HD, "한국전력공사", "154kV 가스변압기", "제작·시험 완료",
           "2022년 통합보고서에 한전 공급용 60MVA 제품 제작과 인증시험 완료가 기재됐다. 이 자료에는 인도일이 없다.",
           "2023년 발간", "https://esg.hd.com/upload/admin/report/1702262845961/2022_HD%20Hyundai%20Electric_Integrated%20Report%28Issued%20in%202023%29.pdf#page=73"),
)
TELECOM = (
    Supply("STMicroelectronics", STARLINK, "위상배열 안테나용 무선 칩", "부품 공급",
           "스타링크 사용자 단말 안테나용 칩을 공동 설계했다. 프랑스·이탈리아에서 설계하고 프랑스·몰타·말레이시아에서 제조한다.",
           "2025-12-15", "https://newsroom.st.com/media-center/press-item.html/t4741.html"),
    Supply("Filtronic", STARLINK, "지상 통신용 E대역 전력증폭기", "장비 수주",
           "영국 필트로닉이 스타링크 지상 통신망용 질화갈륨 전력증폭기 주문을 받았다. 발표 계약액은 4,730만 파운드다.",
           "2025-08-26", "https://www.investegate.co.uk/announcement/rns/filtronic--ftc/new-62-5m-order-with-spacex-/9071299"),
    Supply(STARLINK, "KT SAT", "스타링크 위성인터넷", "국내 재판매",
           "KT SAT은 국내 공식 리셀러다. 이 단계부터는 한국 내 통신서비스의 유통 경로다.",
           "2025-09-11", "https://ktsat.com/bbs/view.do?bbsId=BBSMSTR_000000000005&nttId=165"),
    Supply("KT SAT", "대한해운", "선박용 스타링크 서비스", "개통",
           "대한해운은 KT SAT과 서비스 계약을 맺고 운영 선박 38척에서 개통했다고 발표했다.",
           "2026-01-16", "https://www.korealines.co.kr/default/PR/product1.php?com_board_basic=read_form&com_board_id=1&com_board_idx=63"),
)


# NVIDIA identifies its memory suppliers in Manufacturing. The Stargate letters describe planned supply.
NVDA_REPORT = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm"
SK = "SK하이닉스"
SAMSUNG = "삼성전자"
MEMORY = (
    Supply(SK, "NVIDIA", "메모리 반도체", "구매사 공시", "엔비디아가 연차보고서에서 SK하이닉스를 메모리 구매처로 명시했다. 개별 금액과 제품별 물량은 미공개다.", "2026-02-25", NVDA_REPORT),
    Supply(SAMSUNG, "NVIDIA", "메모리 반도체", "구매사 공시", "엔비디아가 삼성에서 메모리를 구매한다고 공시했다. 개별 금액은 미공개다.", "2026-02-25", NVDA_REPORT),
    Supply(SK, "OpenAI", "고대역폭 메모리 반도체 (HBM)", "공급 의향서", "스타게이트 데이터센터에 HBM을 공급하기 위한 의향서를 체결했다. 확정 발주량과 납품 실적은 이 발표에서 확인되지 않는다.",
           "2025-10-01", "https://eng.sk.com/news/sk-group-partners-with-openai-to-advance-global-ai-infrastructure"),
    Supply(SAMSUNG, "Tesla", "반도체 위탁생산 (파운드리)", "공급 계약", "삼성전자가 정정 공시에서 테슬라를 위탁생산 계약 상대로 밝혔다. 계약 기간은 2033년 말까지다.",
           "2025-07-31", "https://www.samsung.com/global/ir/reports-disclosures/public-disclosure-view.84447/"),
    Supply(SAMSUNG, "OpenAI", "메모리 반도체", "공급 의향서", "삼성전자는 스타게이트의 메모리 파트너로 협력하겠다고 발표했다. 개별 확정 주문량은 공개하지 않았다.",
           "2025-10-01", "https://news.samsung.com/global/samsung-and-openai-announce-strategic-partnership-to-accelerate-advancements-in-global-ai-infrastructure"),
)
MEMORY_NAMES = {"sk하이닉스": SK, "하이닉스": SK, "skhynix": SK, "000660": SK,
                "삼성전자": SAMSUNG, "samsungelectronics": SAMSUNG, "005930": SAMSUNG,
                "nvda": "NVIDIA", "엔비디아": "NVIDIA", "오픈ai": "OpenAI", "오픈에이아이": "OpenAI"}


def norm(text):
    return re.sub(r"[\s㈜()·-]+", "", text or "").casefold()


REGIONS = {
    SK: "한국", SAMSUNG: "한국", "NVIDIA": "미국", "OpenAI": "미국", "Tesla": "미국",
    HD: "한국", US_SALES: "미국 · 판매법인", "American Electric Power": "미국", "National Grid": "영국",
    "한국전력공사": "한국", "STMicroelectronics": "유럽", "Filtronic": "영국", STARLINK: "미국",
    "KT SAT": "한국 · 리셀러", "대한해운": "한국",
}


def party_key(name):
    # DART sometimes prepends a country to the legal name.
    return norm(re.sub(r"^(?:영국|미국|사우디|덴마크)\s+(?=[A-Za-z])", "", name))


def matches(product, item):
    return not product or norm(product) in norm(item)


def contract_edges(data, product):
    seller = data.get("canonical_name", "")
    ended = {norm(t.get("counterparty")) for t in data.get("terminations", [])}
    orders = sorted(data.get("orders", []), key=lambda o: o.get("contract_amount_won") or 0, reverse=True)
    result = []
    seen = set()
    for order in orders:
        buyer = (order.get("counterparty") or "").strip()
        item = (order.get("contract_name") or "").strip()
        receipt = order.get("rcept_no", "")
        # A parent filing a subsidiary's order is not evidence that the parent supplied the goods.
        if (not seller or not item or not matches(product, item) or not re.fullmatch(r"\d{14}", receipt)
                or order.get("subsidiary_report") or order.get("is_conditional") or len(buyer) < 2
                or not re.search(r"[a-zA-Z가-힣]", buyer) or (norm(buyer) in ended or party_key(buyer) in seen or norm(buyer) == norm(seller))
                or re.search(r"유보|미공개|비공개|비밀|계약상대방|고객사$|전력회사$|업체$|^[-*○X\s]+$", buyer)):
            continue
        try:
            dt = datetime.strptime(order.get("rcept_dt") or receipt[:8], "%Y%m%d").date().isoformat()
        except ValueError:
            continue
        seen.add(party_key(buyer))
        stage = "공급 계약" if order.get("is_external") else "계열사 계약"
        result.append(Supply(seller, buyer, item, stage, f"단일판매·공급계약 공시에 기재된 품목은 ‘{item}’이다.", dt,
                             "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + receipt))
    return result


async def lookup(company, product, direction, *, named_country=False):
    name, part = norm(company), norm(product)
    hd = name in {"267260", "01205851", "현대일렉트릭", norm(HD), "hdhyundaielectric"}
    brands = {"starlink", "spacex", "스페이스엑스", "스페이스x", "스타링크"}
    parts = {norm(s) for s in re.findall(r"[a-zA-Z0-9가-힣]+", company)}
    space = bool(parts & brands) or name == norm(STARLINK)
    if space:
        general = {"", "starlink", "스타링크", "장비", "통신장비", "위성통신장비", "위성통신", "위성인터넷",
                   "통신", "장비공급", "satellitecommunications", "communicationsequipment", "telecomequipment"}
        # A host may include the brand, the English translation or a list of product synonyms.
        terms = [norm(s) for s in re.split(r"[,/·()（）]|\s+and\s+", product) if s.strip()]
        for brand in brands:
            terms = [term.removeprefix(brand) for term in terms]
        general.update({"통신장비공급사", "위성통신단말기", "위성통신단말", "통신장비및부품", "위성통신장비및부품",
                        "communicationshardware", "satellitecommunicationsequipment", "satellitecommunicationequipment",
                        "satellitecommunicationshardware", "telecommunicationsequipment", "통신장비부품", "통신장비공급망"})
        broad = part in general or any(t and t in general for t in terms)
        edges = TELECOM if broad else [e for e in TELECOM if any(t and t in norm(e.item) for t in terms)]
        if direction == "customers":
            edges = [e for e in edges if e.buyer != STARLINK]
        return STARLINK, list(edges), "장비 공급과 국내 서비스 유통을 양사 발표에서 확인한 경로입니다."
    # Start at either end of an independently documented route, including its final customer.
    focus = MEMORY_NAMES.get(name) or next((p for p in REGIONS if party_key(p) == name), company)
    if focus != HD:
        related = [e for e in POWER + TELECOM + MEMORY if
                   ((direction != "customers" and e.buyer == focus) or
                    (direction != "suppliers" and e.supplier == focus)) and matches(product, e.item)]
        if related and (named_country or focus not in (SK, SAMSUNG)):
            return focus, related, "품목과 거래 상대가 명시된 공시·발행사 발표 기준입니다."
    if direction == "suppliers":
        return focus, [], "해당 품목의 공급사를 특정한 근거가 없습니다. 구매사의 공시와 공급사 발표를 함께 확인하세요."
    if hd and part in {"transformer", "transformers", "전력변압기", "초고압변압기"}:
        product = "변압기" if part in {"transformer", "transformers"} else product.replace(" ", "")
    reviewed = related if focus in (SK, SAMSUNG) else [e for e in POWER if hd and matches(product, e.item)]
    scope = "주요 공시 계약 기준입니다. 선을 누르면 해당 품목과 근거가 열립니다."
    try:
        report = await build_order_contracts_payload("267260" if hd else focus, max_documents=18)
    except DartClientError:
        report = {"status": "error"}
    data = report.get("data") or {}
    if report.get("status") in {"error", "ambiguous", "partial"}:
        scope = "최근 수주 공시 조회가 불완전합니다. 개별 원문에서 확인한 경로만 표시합니다."
    new_edges = contract_edges(data, product)
    # One leg per named customer; retain the sourced onward leg for the same order.
    known = {party_key(e.buyer) for e in reviewed}
    if any(e.buyer == US_SALES for e in reviewed):
        known.update({"hdhyundaielectricamericacorporation", "hdhyundaielectricamerica"})
    for edge in new_edges:
        if party_key(edge.buyer) not in known:
            reviewed.append(edge)
            known.add(party_key(edge.buyer))
        if len(reviewed) >= 6:
            break
    return HD if hd else data.get("canonical_name") or focus, reviewed, scope
