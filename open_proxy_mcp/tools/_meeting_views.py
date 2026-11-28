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
                       "proposer": draft.get("proposer", ""), "problems": row.get("problems", []),
                       "unchecked": bool(row.get("decision_unchecked"))})
    return {"kind": "draft" if start else "advice", "company": payload.get("company") or report.get("company") or "",
            "groups": numbered_groups(listed), "report": payload.get("report_markdown") or "",
            "settings": payload.get("settings") or arguments.get("settings") or {},
            "problems": payload.get("problem_count"), "notes": payload.get("notes", []) if start else [],
            "receipt": payload.get("notice_rcept_no") or report.get("notice_rcept_no") or ""}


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
