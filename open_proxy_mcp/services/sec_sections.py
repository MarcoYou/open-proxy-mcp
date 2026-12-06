"""Read a cited, bounded part of an EDGAR filing in original document order."""
import re
from dataclasses import dataclass
from urllib.parse import quote

from lxml import etree, html

from .sec_edgar import SecError
from .sec_table_context import CELLS

PART = re.compile(r"^part\s+([ivx]+)\b", re.I)
ITEM = re.compile(r"^item\s+(\d+[a-z]?(?:\.\d+)?)\b", re.I)
NOTE = re.compile(r"^note\s+(\d+[a-z]?)\b", re.I)
FOOT = re.compile(r"^\s*\(([a-z]|\d{1,2})\)\s*(?=\S)", re.I)
BLOCK = {"p", "div", "li", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6"}
ALIASES = {"md&a": "management s discussion and analysis", "경영진 분석": "management s discussion and analysis",
           "위험요인": "risk factors", "위험 요소": "risk factors", "유동성": "liquidity and capital resources",
           "유동성과 자본재원": "liquidity and capital resources", "매출 인식": "revenue recognition",
           "재무제표": "financial statements", "우발부채": "contingencies"}
PAGE = 7200


@dataclass
class Heading:
    title: str
    rank: int
    start: int
    url: str
    path: tuple
    end: int = 0


def clean(text):
    return " ".join(text.split())


def normalized(text):
    return clean(re.sub(r"[^\w]+", " ", text.casefold()))


def source_url(node, base, title):
    # Workiva puts the target on an empty preceding sibling; other filers use
    # a heading ID, named anchor or a containing inline-XBRL disclosure block.
    target = node.get("id") or node.get("name")
    if not target and node.tag == "tr":
        ids = node.xpath('.//*[starts-with(local-name(),"ix:") and @id]/@id')
        if ids:
            target = ids[0]
    if not target:
        names = node.xpath('.//a[@name]/@name | .//*[@id and not(normalize-space(.))]/@id')
        prev = node.getprevious()
        while prev is not None and not prev.get("id") and clean(prev.text_content()).casefold() in {"", "table of contents"}:
            prev = prev.getprevious()
        if names:
            target = names[0]
        elif prev is not None and prev.get("id") and not clean(prev.text_content()):
            target = prev.get("id")
        elif node.getparent() is not None and node.getparent().get("id") and not node.xpath("preceding-sibling::*"):
            target = node.getparent().get("id")
    return base + ("#" + quote(target, safe="") if target else "#:~:text=" + quote(title, safe=""))


def heading_rank(node, title):
    if len(title) > 240 or node.xpath('.//a[starts-with(@href,"#")]'):
        return 0
    style = node.get("style", "")
    styled = re.compile(r"font-weight:\s*(?:bold|[6-9]00)|text-decoration:\s*underline|font-style:\s*italic", re.I)
    inline = [e for e in node.iterdescendants() if isinstance(e.tag, str) and
              (e.tag in {"b", "strong", "em", "i", "u"} or styled.search(e.get("style", "")))]
    emphasis_text = clean(" ".join(e.text_content() for e in inline))
    if re.search(r"font-size:\s*7(?:\.5)?pt", node.get("style", ""), re.I) and not node.get("id"):
        return 0  # repeating MSFT running titles
    explicit = node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}
    emphasis = explicit or bool(styled.search(style)) or normalized(title) in normalized(emphasis_text)
    for rx, level in ((PART, 1), (ITEM, 2), (NOTE, 3)):
        m = rx.match(title)
        if m and (emphasis or title.isupper() or re.match(r"\s*[.:\-–—]", title[m.end():])):
            return level
    if not emphasis or len(title) > 190 or title.endswith(";"):
        return 0
    if explicit:
        return 4 + min(int(node.tag[1:]) - 1, 3)
    if title.isupper() or any("text-decoration:underline" in e.get("style", "") for e in inline):
        return 4
    return 6 if title.endswith(".") or any(e.tag in {"em", "i"} or "font-style:italic" in e.get("style", "") for e in inline) else 5


def table_row(cells):
    values = []
    for cell in cells:
        text = clean(cell.text_content()).replace("|", r"\|")
        if values and text in ("%", ")") and re.search(r"\d$", values[-1]):
            values[-1] += text
        elif values and values[-1] in ("$", "(") and re.match(r"^\(?[\d,]", text):
            values[-1] += text
        else:
            values.append(text)
    return " | ".join(values).strip() if any(values) else ""


def navigation_link(node, text):
    """A linked sentence or an exhibit name is still evidence."""
    links = node.xpath('.//a[starts-with(@href,"#")]')
    if not links:
        return False
    if any(e.tag == "nav" or e.get("role") == "navigation" for e in node.iterancestors()):
        return True
    remainder = text
    for link in links:
        label = clean(link.text_content())
        if label:
            remainder = remainder.replace(label, "", 1)
    # A TOC entry can have its page or its Item number outside the link.
    if re.fullmatch(r"[\s|.·–—\d]*(?:Item\s*\d+[A-Z]?\.?)?[\s|.·–—\d]*", remainder, re.I):
        return bool(re.match(r"^(?:part\s+[ivx]+|item\s+\d|table of contents|index to)\b", text, re.I)
                    or re.search(r"\|\s*\d+\s*$", text))
    return False


def document_blocks(root):
    """Flatten paragraphs and leaf table rows in source order."""
    for _, node in etree.iterwalk(root, events=("end",)):
        if not isinstance(node.tag, str):
            continue
        if node.tag == "tr":
            cells = node.xpath(CELLS)
            if not cells or node.find(".//table") is not None:
                continue
            text = table_row(cells)
            if text and not navigation_link(node, text):
                yield node, text, 0
        elif node.tag in BLOCK or node.tag in {"ix:footnote", "ix:continuation"}:
            if node.xpath("ancestor::table") or any(e.tag in BLOCK or e.tag == "table" for e in node.iterdescendants()):
                continue
            text = clean(node.text_content())
            if not text or text.isdigit() or text.casefold() == "table of contents" or navigation_link(node, text):
                continue
            if not node.get("id") and re.fullmatch(r"(?:part [ivx]+|item \d+[a-z]?)", text, re.I) and "7.5pt" in node.get("style",""):
                continue
            yield node, text, heading_rank(node, text)


def join_print_lines(root):
    """Reassemble justified text that an EDGAR document positioned one line at a time."""
    first = layout = previous_top = None
    for line in root.xpath('//div[contains(@style, "absolute") and contains(@style, "justify")]'):
        css = {name.strip(): value.strip() for name, _, value in
               (item.partition(":") for item in line.get("style").split(";"))}
        if css.get("position") != "absolute" or css.get("text-align") != "justify":
            continue
        top = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)(pt|px)", css.pop("top", ""))
        height = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)(pt|px)", css.get("line-height", ""))
        if not top or not height or top[2] != height[2] or line.xpath("ancestor::table|.//table|.//div|.//p"):
            continue
        # Adjacent columns, headings, and the larger gap before a paragraph are boundaries.
        children = line.xpath("font[1]")
        left = re.search(r"(?:^|;)\s*left:\s*([^;]+)", children[0].get("style", "")) if children else None
        current = (css, top[2], left[1] if left else None)
        y = float(top[1])
        is_heading = heading_rank(line, clean(line.text_content()))
        if (first is not None and first.getnext() is line and current == layout
                and not clean(first.tail or "") and 0 < y - previous_top <= 2 * float(height[1])
                and not is_heading):
            # Retain inline facts, anchors, and the original IDs on the joined line.
            line.tag = "span"
            line.text = " " + (line.text or "")
            first.append(line)
        else:
            first = None if is_heading else line
        previous_top, layout = y, current


def document_root(raw):
    try:
        root = html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8", no_network=True, remove_comments=True))
    except (ValueError, etree.ParserError) as exc:
        raise SecError("unsupported", "SEC HTML 본문을 판독할 수 없습니다.") from exc
    for e in root.xpath('//script|//style|//*[local-name()="ix:header" or local-name()="ix:hidden"]|//*[@hidden]'):
        e.drop_tree()
    join_print_lines(root)
    return root


def outline(raw, base):
    lines, heads, stack = [], [], []
    for node, text, rank in document_blocks(document_root(raw)):
        if rank:
            while stack and stack[-1].rank >= rank:
                stack.pop().end = len(lines)
            h = Heading(text, rank, len(lines), source_url(node, base, text), tuple(v.title for v in stack))
            heads.append(h)
            stack.append(h)
        lines.append(text)
    for h in stack:
        h.end = len(lines)
    return lines, heads


def find_headings(heads, query):
    query = ALIASES.get(query.strip().casefold(), query.strip())
    query = re.sub(r"^(?:주석\s*(\d+)|제?\s*(\d+)\s*번?\s*주석)", lambda m: "Note " + (m[1] or m[2]), query)
    part = PART.match(query)
    if part and query[part.end():].strip(" .:/->"):
        heads = [h for h in heads if any((m := PART.match(t)) and m[1].upper() == part[1].upper() for t in h.path)]
        query = query[part.end():].strip(" .:/->")
    for rx in (PART, ITEM, NOTE):
        m = rx.match(query)
        if m:
            heads = [h for h in heads if (p := rx.match(h.title)) and p[1].casefold() == m[1].casefold()]
            query = query[m.end():].strip(" .:/->–—")
            break
    key = normalized(query)
    return [h for h in heads if normalized(h.title) == key] or [h for h in heads if not key or " "+key+" " in " "+normalized(h.title)+" "]


def menu(heads):
    return "\n".join(f"- [{' › '.join((*h.path[-2:], h.title))}]({h.url})" for h in heads)


def passage(raw, filing, section="", subsection="", footnote="", offset=0, *, search_missing=None):
    lines, heads = outline(raw, filing["url"])
    meta = f"{filing['form']} · 결산일 {filing['period']} · 제출일 {filing['filed']} · {filing['accession']}"
    if footnote and not (section.strip() or subsection.strip()):
        raise SecError("invalid", "표 각주 번호는 해당 절 또는 주석 제목과 함께 지정하세요.")
    if not section.strip() and not subsection.strip():
        items = [h for h in heads if h.rank <= 3]
        return meta + "\n\n" + (menu(items) or "식별한 본문 제목이 없습니다.") + f"\n\n[공시 원문]({filing['url']})"
    selected = find_headings(heads, section or subsection)
    if section and subsection:
        children = [h for h in heads if any(p.start < h.start < p.end for p in selected)]
        selected = find_headings(children, subsection)
    if len(selected) != 1:
        message = ("여러 위치가 일치합니다. 상위 절과 하위 절을 지정하세요.\n" + menu(selected[:20]) if selected else
                   "이 공시에서 해당 제목을 찾지 못했습니다. 확인할 수 있는 목차입니다.\n" + menu([h for h in heads if h.rank <= 3][:45]))
        # Some clients send a counterparty or a topic as a heading. Keep a
        # numbered citation exact, and retain any explicit parent scope.
        query = (subsection or section).strip()
        numbered = any(rx.match(query) for rx in (PART, ITEM, NOTE)) or re.match(r"^(?:주석\s*\d|제?\s*\d+\s*번?\s*주석)", query)
        if search_missing and not selected and not footnote and not numbered and 1 <= len(query) <= 160:
            return search_missing(raw, filing, query, section if subsection else "", offset=offset,
                                  missing_title=message)
        return meta + "\n\n" + message
    h = selected[0]
    section_lines = lines[h.start:h.end]
    if footnote:
        marker = footnote.strip().strip("()").casefold()
        matches = [i for i,t in enumerate(section_lines) if (m := FOOT.match(t.lstrip(" |"))) and m[1].casefold() == marker]
        if matches:
            if len(matches) > 1:
                return meta + f"\n\n[{h.title}]({h.url}) · 이 범위에는 같은 번호의 각주가 여러 개 있습니다. 하위 제목을 지정하세요.\n" + "\n".join(section_lines[i] for i in matches)
            section_lines = [section_lines[matches[0]]]
        else:
            return meta + f"\n\n[{h.title}]({h.url}) · 이 절에서 표 각주 ({marker})의 설명을 확인하지 못했습니다."
    body = "\n".join(section_lines)
    # Stable text offsets let the client finish even a long Item without
    # receiving the next Item or dropping the rest of a long paragraph.
    if offset < 0 or offset >= len(body):
        raise SecError("invalid", "요청 위치가 선택한 절의 범위를 벗어납니다.")
    end = min(offset + PAGE, len(body))
    if end < len(body):
        linebreak = body.rfind("\n", offset + PAGE // 2, end)
        if linebreak > 0:
            end = linebreak + 1
    tail = f"\n\n다음 위치 offset={end} · 같은 공시번호와 절을 사용하세요." if end < len(body) else ""
    return f"{meta}\n\n[{' › '.join((*h.path, h.title))}]({h.url})\n\n{body[offset:end]}{tail}"
