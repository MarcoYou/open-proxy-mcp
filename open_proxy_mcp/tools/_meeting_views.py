"""Add an interactive view alongside the original tool response."""
import json
import re

from mcp.types import CallToolResult, TextContent


class MeetingText(str):
    def __new__(cls, text, key, view):
        result = super().__new__(cls, text)
        result.widget_meta = {key: view}
        return result


def attach_view(text, meta):
    return CallToolResult(content=[TextContent(type="text", text=text)],
                          structured_content={"result": text}, meta=meta)


def advice_view(name, text, arguments):
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    start = name == "proxy_advice_start"
    rows = payload.get("ballots_draft" if start else "ballots")
    if not isinstance(rows, list) or not rows:
        return None
    supplied = {str(b["ballot_unit_id"]): b for b in arguments.get("ballots", []) if b.get("ballot_unit_id")}
    report = arguments.get("report") or {}
    listed = []
    for row in rows:
        bid = str(row.get("ballot_unit_id", ""))
        draft = row if start else supplied.get(bid, {})
        listed.append({"id": bid, "title": draft.get("title") or row.get("title") or "",
                       "decision": row.get("final_decision", ""), "reason": draft.get("reason", ""),
                       "proposer": draft.get("proposer") or row.get("proposer", ""),
                       "proposer_type": row.get("proposer_type") or draft.get("proposer_type"),
                       "source": row.get("source") or draft.get("source"), "problems": row.get("problems", []),
                       "unchecked": bool(row.get("decision_unchecked"))})
    sections = report_sections(payload.get("report_html"))
    publication = source_report(payload.get("report_html"))
    settings = payload.get("settings") or arguments.get("settings") or {}
    settings = {k: v.get("value") if isinstance(v, dict) else v for k, v in settings.items() if k in {"stance", "firmness"}}
    return {"kind": "draft" if start else "advice", "sections": sections, "publication": publication,
            "meeting": report.get("meeting", ""), "cutoff": arguments.get("cutoff_at", ""), "company": payload.get("company") or report.get("company") or "",
            "groups": numbered_groups(listed), "report": payload.get("report_markdown") or "",
            "settings": settings,
            "problems": payload.get("problem_count"), "notes": payload.get("notes", []) if start else [],
            "receipt": payload.get("notice_rcept_no") or report.get("notice_rcept_no") or ""}


def source_report(html):
    """Keep the report publisher's typography, figures and native disclosure controls."""
    if not html:
        return {}
    from bs4 import BeautifulSoup

    doc = BeautifulSoup(html, "html.parser")
    generator = doc.select_one('meta[name="generator"]')
    if not generator or not generator.get("content", "").startswith("opm-report-html-") or not doc.head:
        return {}
    title = doc.select_one(".doc-head h1")
    metadata = {}
    for pair in doc.select(".doc-head .meta > div"):
        dt, dd = pair.find("dt"), pair.find("dd")
        if dt and dd:
            metadata[dt.get_text(" ", strip=True)] = dd.get_text(" ", strip=True)
    ticker_line = doc.select_one(".gl-ticker")
    if ticker_line:
        match = re.match(r"^([0-9A-Z]{6})(?:\s|$)", ticker_line.get_text(" ", strip=True))
        if match:
            metadata["종목코드"] = match[1]
    # No executable content or external assets in the embedded publication.
    for tag in doc.select("script, iframe, object, embed, form, button, link, base, meta[http-equiv]"):
        tag.decompose()
    for tag in doc.find_all(True):
        for attr in list(tag.attrs):
            if attr.lower().startswith("on") or attr in {"src", "srcset", "action", "formaction", "srcdoc", "ping"}:
                del tag[attr]
        if tag.has_attr("href") and not str(tag["href"]).startswith("#"):
            # The outer widget exposes the filing link. Keep all source text here.
            del tag["href"]
    csp = doc.new_tag("meta")
    csp["http-equiv"] = "Content-Security-Policy"
    csp["content"] = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    doc.head.insert(0, csp)
    return {"html": str(doc), "title": title.get_text(" ", strip=True) if title else "", "metadata": metadata}


def report_sections(html):
    """Retain the report's sections, paragraphs and tables as inert widget data."""
    if not html:
        return []
    from bs4 import BeautifulSoup, Comment, NavigableString, Tag

    soup = BeautifulSoup(html, "html.parser")
    for node in soup.select("script, style, nav, button, form, svg, [aria-hidden=true]"):
        node.decompose()
    allowed = {"p", "ul", "ol", "li", "strong", "em", "small", "h3", "h4", "h5", "br",
               "table", "thead", "tbody", "tr", "th", "td", "caption", "details", "summary", "dl", "dt", "dd"}

    def nodes(parent):
        result = []
        for child in parent.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                result.append(str(child))
            elif isinstance(child, Tag):
                content = nodes(child)
                if child.name in allowed:
                    result.append({"tag": child.name, "items": content})
                elif child.name == "a" and re.fullmatch(r"https://dart\.fss\.or\.kr/dsaf001/main\.do\?rcpNo=\d{14}", child.get("href", "")):
                    result.append({"tag": "a", "href": child["href"], "items": content})
                elif child.name in {"div", "article"}:
                    result.append({"tag": "div", "items": content})
                else:
                    result.extend(content)
        return result

    sections = []
    for section in soup.select("section"):
        heading = section.find("h2")
        if heading:
            title = heading.get_text(" ", strip=True)
            heading.extract()
            sections.append({"title": title, "items": nodes(section)})
    return sections


def numbered_groups(rows):
    """Preserve encounter order and only derive parents from explicit dotted/hyphenated numbers."""
    roots, indexed = [], {}
    for row in rows:
        raw = str(row["id"])
        match = re.fullmatch(r"(?:제\s*)?(\d+(?:[.-]\d+)*)(?:\s*호(?:\s*의안)?)?", raw.strip())
        if not match:
            roots.append({**row, "children": []})
            continue
        parts = re.split(r"[.-]", match[1])
        siblings = roots
        for depth in range(1, len(parts) + 1):
            key = "-".join(parts[:depth])
            if key not in indexed:
                indexed[key] = {"id": key, "title": "", "children": []}
                siblings.append(indexed[key])
            node = indexed[key]
            siblings = node["children"]
        if node.get("listed"):
            siblings.append({**row, "children": []})
        else:
            node.update(row, listed=True)
    return roots


def notice_view(text, payload, scope):
    data = payload.get("data") or {}
    company = data.get("canonical_name") or payload.get("subject")
    meetings = [{**meeting, "company": company} for meeting in data.get("charter_meetings", [])]
    if scope == "aoi_change" and meetings:
        return MeetingText(text, "opm/charter", {"meetings": meetings, "notes": payload.get("warnings", [])})
    if scope == "summary" and data.get("agendas"):
        return MeetingText(text, "opm/agenda", {"kind": "notice", "company": company,
                           "receipt": (data.get("notice") or {}).get("rcept_no"), "groups": data["agendas"],
                           "meetings": meetings, "notes": payload.get("warnings", [])})
    return text


def result_view(text, payload):
    data = payload.get("data") or {}
    results = data.get("results") or {}
    rows = []
    for item in results.get("items", []):
        rows.append({"id": item.get("number") or "", "title": item.get("agenda") or "",
                     "decision": item.get("passed") or "", "reason": item.get("passed_raw") or "",
                     "source": item.get("source"), "proposer_type": item.get("proposer_type"),
                     "remark": item.get("remark") or "", "voted_rate": item.get("approval_rate_voted")})
    company = data.get("canonical_name") or payload.get("subject")
    meetings = [{**meeting, "company": company} for meeting in data.get("charter_meetings", [])]
    if not rows and not meetings:
        return text
    return MeetingText(text, "opm/agenda", {
        "kind": "results", "company": company, "groups": numbered_groups(rows), "meetings": meetings,
        "receipt": (data.get("notice") or {}).get("rcept_no"),
        "result_receipt": (data.get("result_reference") or {}).get("rcept_no"),
        "notes": [n for n in [results.get("void_notice"), *payload.get("warnings", [])] if n],
    })
