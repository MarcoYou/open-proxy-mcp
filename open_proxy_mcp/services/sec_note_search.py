"""Find cited paragraphs and table rows in one filing, including inline XBRL labels."""
import re
from urllib.parse import quote

from .sec_edgar import SecError
from .sec_sections import document_blocks, document_root, find_headings, Heading, normalized, source_url
from .filing_table_context import FilingTable

# Filing vocabulary varies by issuer. The original words and tags remain in the results.
TOPICS = {
    "고객 선급금": ("선수금", "고객선수금", "prepayment", "customer advance", "advance payment", "significant financing component"),
    "고객 계약": ("고객계약", "서버 대금", "customer agreement", "customer contract", "service agreement", "order form"),
    "사모 배정": ("사모 발행", "투자자별 배정", "private placement", "directed allocation", "concurrent private"),
    "지급 보증": ("보증", "guarantee", "guarantor", "credit support"),
    "우발부채": ("우발채무", "contingencies", "loss contingency", "contingent liabilities"),
    "구매 약정": ("구매약정", "purchase commitment", "purchase obligation", "capacity commitment", "remaining capacity"),
    "고객 집중도": ("매출 집중도", "major customer", "customer concentration", "significant customer", "concentration of credit risk"),
    "매출 인식": ("수익 인식", "revenue recognition", "recognition of revenue", "revenue from contract"),
    "이행의무": ("수주잔고", "performance obligation", "contract backlog"),
    "리스": ("임대차", "lease", "leasing"),
    "차입금": ("부채 만기", "borrowings", "debt", "credit facility"),
}


def search_pattern(keyword):
    term = normalized(keyword)
    if not term or len(term) > 160:
        raise SecError("invalid", "주석 검색어를 1~160자로 입력하세요.")
    words = [" ".join(keyword.split())]
    for label, aliases in TOPICS.items():
        if term in (label, *aliases) or term.replace(" ", "") == label.replace(" ", ""):
            words = [label, *aliases]
            break
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w).replace(r"\ ", r"[\s-]+") for w in words)
                      + r")(?:es|s)?(?!\w)", re.I)


def concept_words(qname):
    name = qname.rsplit(":", 1)[-1]
    return normalized(re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name))


def indexed_passages(raw, filing, keyword, section="", subsection="", offset=0, *, missing_title=""):
    pattern = search_pattern(keyword)
    root = document_root(raw)
    # Inline facts can continue in blocks outside the element that carries the label.
    continuations = {e.get("id"): e for e in root.iter("ix:continuation") if e.get("id")}
    continued = {}
    for fact in root.xpath('//*[@continuedat and @name]'):
        target = fact.get("continuedat")
        visited = set()
        while target in continuations and target not in visited:
            visited.add(target)
            continued.setdefault(target, set()).add(fact.get("name"))
            target = continuations[target].get("continuedat")

    hits, stack, seen = [], [], set()
    table_context = {}
    for idx, (node, text, rank) in enumerate(document_blocks(root)):
        if rank:
            while stack and stack[-1].rank >= rank:
                stack.pop()
            stack.append(Heading(text, rank, idx, source_url(node, filing["url"], text), tuple(h.title for h in stack)))
            continue
        if section or subsection:
            parents = find_headings(stack, section or subsection)
            if not parents or (section and subsection and not find_headings(
                    [h for h in stack if h.start > parents[0].start], subsection)):
                continue
        table = next(node.iterancestors("table")) if node.tag == "tr" else None
        location = node if table is not None else (stack[-1].start if stack else None, text)
        if location in seen:
            continue
        direct = pattern.search(text)
        tags = {e.get("name") for e in node.iter() if isinstance(e.tag, str) and
                e.tag.startswith("ix:") and e.get("name")}
        for e in (node, *node.iterancestors()):
            if isinstance(e.tag, str) and e.tag.startswith("ix:"):
                if e.get("name"):
                    tags.add(e.get("name"))
                tags.update(continued.get(e.get("id"), ()))
        matching_tags = sorted(t for t in tags if pattern.search(concept_words(t)))
        in_heading = any(pattern.search(h.title) for h in stack)
        if not (direct or matching_tags or in_heading):
            continue
        seen.add(location)
        # Direct evidence precedes broad headings; layout tables and risk cross-references
        # can mention a topic without giving a transaction or a value.
        specific_heading = bool(stack and pattern.search(stack[-1].title))
        score = 5 * bool(direct) + 4 * bool(matching_tags) + 2 * in_heading + 5 * specific_heading
        score += bool(re.search(r"[0-9]", text))
        if node.tag == "tr" and re.search(r"[$%]|[0-9],[0-9]{3}", text):
            score += 1
        left = max(0, direct.start() - 280) if direct else 0
        excerpt = ("…" if left else "") + text[left:left + 1400] + ("…" if len(text) > left + 1400 else "")
        # A preceding bold segment name can belong to the previous table.
        # Cite the enclosing numbered section and use the actual table caption.
        headings = [h for h in stack if h.rank <= 3] if table is not None else stack
        label = " › ".join(h.title for h in headings[-2:]) or ("표 원문" if table is not None else "본문")
        # Pipes separate cells in our output and do not occur in the source HTML.
        target = next((cell.strip() for cell in text.split(" | ") if cell.strip()), text) if node.tag == "tr" else text
        url = source_url(node, filing["url"], target[:85])
        hits.append((-score, idx, label, url, excerpt, matching_tags, table, node))
    hits.sort()
    meta = f"{filing['form']} · 제출일 {filing['filed']} · {filing['accession']} · [공시 원문]({filing['url']})"
    if offset < 0 or (offset and offset >= len(hits)):
        raise SecError("invalid", "요청 위치가 주석 검색 결과 범위를 벗어납니다.")
    if not hits:
        return meta + f"\n\n이 공시의 검색 범위에서 ‘{keyword}’와 일치하는 문단이나 표 행을 찾지 못했습니다." + ("\n\n" + missing_title if missing_title else "")
    lines = [meta, f"‘{keyword}’ 관련 문단·표 행 {len(hits)}곳"]
    if missing_title:
        lines.insert(1, "요청한 제목이 없어 같은 범위의 본문과 표에서 찾았습니다.")
    for _, _, label, url, excerpt, tags, table, node in hits[offset:offset + 5]:
        if table is not None:
            if table not in table_context:
                table_context[table] = FilingTable(table)
            excerpt = table_context[table].around(node, excerpt)
        references = {}
        for link in node.xpath('.//a[starts-with(@href,"#")]'):
            name = " ".join(link.text_content().split())
            fragment = link.get("href")[1:]
            if name and fragment:
                references[name, fragment] = f"[{name}]({filing['url']}#{quote(fragment, safe='')})"
        if references:
            excerpt += "\n본문 참조 · " + " · ".join(list(references.values())[:5])
        lines.append(f"[{label}]({url})" + (f" · 공시 태그 {', '.join(tags[:3])}" if tags else "") + "\n" + excerpt)
    if offset + 5 < len(hits):
        lines.append(f"같은 공시번호와 검색어로 이어 읽기 · offset={offset + 5}")
    return "\n\n".join(lines)
