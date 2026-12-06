"""Read event reports and the structured ownership disclosures in EDGAR."""
import re

from lxml import etree

from .sec_edgar import SecError
from .sec_sections import document_blocks, document_root

CURRENT = {"8-K", "6-K"}
PAGE = 8000


def form_name(value):
    name = " ".join(value.upper().strip().split()).removeprefix("FORM ")
    return re.sub(r"^(?:SC|SCHEDULE)\s+(?=13[DG])", "", name)


def matches_form(actual, requested):
    name = form_name(actual)
    return name == requested if requested.endswith("/A") else name.removesuffix("/A") == requested


def page(text, offset):
    if offset < 0:
        raise SecError("invalid", "offset은 0 이상이어야 합니다.")
    if not text:
        return "원문에서 일치하는 내용을 찾지 못했습니다."
    if offset >= len(text):
        return "마지막 페이지 이후입니다."
    stop = min(offset + PAGE, len(text))
    if stop < len(text):
        boundary = text.rfind("\n", offset + PAGE // 2, stop)
        if boundary > offset:
            stop = boundary + 1
    more = f"\n\n이어 읽기 · offset={stop}" if stop < len(text) else ""
    return text[offset:stop].strip() + more


def html_text(raw):
    root = document_root(raw)
    paragraphs = [text for _, text, _ in document_blocks(root)]
    return "\n\n".join(paragraphs) or " ".join(root.text_content().split())


LABELS = {
    "securitiesSoldInPast3Months": "최근 3개월 실제 매각", "securitiesToBeSold": "매각 예정 증권의 취득 내역",
    "transactionPurpose": "거래 목적", "aggregateAmountOwned": "합계 보유 주수",
    "periodOfReport": "보고 기준일", "issuerName": "발행회사", "issuerTradingSymbol": "티커",
    "rptOwnerName": "보고자", "officerTitle": "직책", "transactionDate": "거래일",
    "securityTitle": "증권", "transactionCode": "거래 코드", "transactionShares": "거래 주수",
    "transactionPricePerShare": "주당 거래가", "transactionAcquiredDisposedCode": "취득·처분",
    "sharesOwnedFollowingTransaction": "거래 후 보유 주수", "directOrIndirectOwnership": "직접·간접",
    "natureOfOwnership": "보유 형태", "eventDateRequiresFilingThisStatement": "보고 사유 발생일",
    "reportingPersonName": "보고자", "reportingPersonBeneficiallyOwnedAggregateNumberOfShares": "합계 보유 주수",
    "classPercent": "해당 종류 지분율 (%)", "amendmentNo": "정정 차수", "securitiesClassTitle": "증권 종류",
    "nonDerivativeTransaction": "비파생증권 거래", "derivativeTransaction": "파생증권 거래",
    "nonDerivativeHolding": "비파생증권 보유", "derivativeHolding": "파생증권 보유",
}
TRANSACTIONS = {"G": "증여", "P": "매수", "S": "매도", "A": "부여·보상 등", "F": "행사가·세금 충당",
                "M": "파생증권 행사·전환"}


def label(tag):
    if re.fullmatch(r"item[0-9]+[a-z]?", tag, re.I):
        return "Item " + tag[4:]
    return LABELS.get(tag, re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", tag))


def fields(node, notes):
    """Keep one transaction, reporting person or numbered item in its own block."""
    lines = []
    for leaf in node.iter():
        if len(leaf) or not (leaf.text or "").strip():
            continue
        key = leaf.getparent() if leaf.tag == "value" else leaf
        name = key.tag
        text = " ".join(leaf.text.split())
        if name == "transactionCode" and text in TRANSACTIONS:
            text += f" ({TRANSACTIONS[text]})"
        refs = [n.get("id") for n in key.findall("footnoteId")]
        detail = " ".join(f"[{r}] {notes.get(r, '')}".rstrip() for r in refs)
        field = label(name)
        if name == "sharesOwnedFollowingTransaction" and node.tag in {"nonDerivativeHolding", "derivativeHolding"}:
            field = "보유 주수"
        if node.tag == "securitiesInformation" and name == "noOfUnitsSold":
            field = "매각 예정 수량"
        if node.tag == "securitiesSoldInPast3Months" and name == "amountOfSecuritiesSold":
            field = "과거 매각 수량"
        lines.append(f"{field} · {text}" + (f" · {detail}" if detail else ""))
    return "\n".join(lines)


def xml_text(raw, keyword="", section=""):
    try:
        root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True,
                                                    remove_comments=True, remove_pis=True))
    except etree.XMLSyntaxError as exc:
        raise SecError("upstream_error", "SEC XML 원문을 해석하지 못했습니다.") from exc
    for node in root.iter():
        if isinstance(node.tag, str):
            node.tag = etree.QName(node).localname
    notes = {n.get("id"): " ".join("".join(n.itertext()).split()) for n in root.findall(".//footnote")}
    blocks = []
    if root.tag == "ownershipDocument":
        nodes = root.xpath("periodOfReport|issuer|reportingOwner|nonDerivativeTable/*|derivativeTable/*|remarks|ownerSignature")
    else:
        form_data = root.find("formData")
        if form_data is None:
            form_data = root
        nodes = []
        for part in form_data:
            if part.tag == "headerData":
                continue
            if any(re.fullmatch(r"item[0-9]+[a-z]?", child.tag, re.I) for child in part
                   if isinstance(child.tag, str)) or part.tag in {"reportingPersons", "coverPageHeaderReportingPersons"}:
                nodes.extend(part)
            else:
                nodes.append(part)
    for node in nodes:
        content = fields(node, notes)
        if content:
            blocks.append(f"**{label(node.tag)}**\n{content}")
    if section:
        heading = re.sub(r"\s+", "", section).casefold()
        blocks = [b for b in blocks if re.sub(r"\s+", "", b.splitlines()[0].strip("*")).casefold() == heading]
    if keyword:
        term = keyword.strip().casefold()
        blocks = [block for block in blocks if term in block.casefold()]
    return "\n\n".join(blocks)
