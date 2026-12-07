"""Interactive MCP chart resources. The original JSON is still available in structuredContent.result."""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import re

from mcp.types import CallToolResult, TextContent

# A chart request with the default scope selects the corresponding detail view.
_SCOPES = {
    "governance_screen": (None, None),
    "performance_analysis": ("summary", "series"),
    "dividend_data": ("firm", "firm"),
    "corp_gov_report": ("summary", "metrics"),
    "shareholder_meeting_results": (None, None),
    "ownership_structure": ("summary", "blocks"),
    "financial_metrics": ("summary", "quarterly"),
    "treasury_share": ("summary", "summary"),
}


_FINANCIAL_SCOPES = {
    "quarterly_amounts": "quarterly", "quarterly_performance": "quarterly", "cash_flow": "yearly", "cash_debt": "yearly", "annual_roe": "yearly"}


CHART_URI = "ui://openproxy/charts-v56.html"
CHART_URIS = (CHART_URI, "ui://openproxy/charts-v55.html", "ui://openproxy/charts-v54.html", "ui://openproxy/charts-v53.html", "ui://openproxy/charts-v52.html", "ui://openproxy/charts-v51.html", "ui://openproxy/charts-v50.html", "ui://openproxy/charts-v49.html", "ui://openproxy/charts-v48.html", "ui://openproxy/charts-v47.html", "ui://openproxy/charts-v46.html", "ui://openproxy/charts-v45.html", "ui://openproxy/charts-v44.html", "ui://openproxy/charts-v43.html", "ui://openproxy/charts-v42.html", "ui://openproxy/charts-v41.html", "ui://openproxy/charts-v40.html", "ui://openproxy/charts-v39.html", "ui://openproxy/charts-v38.html", "ui://openproxy/charts-v37.html", "ui://openproxy/charts-v36.html", "ui://openproxy/charts-v35.html", "ui://openproxy/charts-v34.html", "ui://openproxy/charts-v33.html", "ui://openproxy/charts-v32.html", "ui://openproxy/charts-v31.html", "ui://openproxy/charts-v30.html", "ui://openproxy/charts-v29.html", "ui://openproxy/charts-v28.html", "ui://openproxy/charts-v27.html", "ui://openproxy/charts-v26.html", "ui://openproxy/charts-v25.html", "ui://openproxy/charts-v24.html", "ui://openproxy/charts-v23.html", "ui://openproxy/charts-v22.html", "ui://openproxy/charts-v21.html", "ui://openproxy/charts-v20.html", "ui://openproxy/charts-v19.html", "ui://openproxy/charts-v18.html", "ui://openproxy/charts-v17.html", "ui://openproxy/charts-v16.html", "ui://openproxy/charts-v15.html", "ui://openproxy/charts-v14.html", "ui://openproxy/charts-v13.html", "ui://openproxy/charts-v12.html", "ui://openproxy/charts-v11.html", "ui://openproxy/charts-v10.html", "ui://openproxy/charts-v9.html", "ui://openproxy/charts-v8.html", "ui://openproxy/charts-v7.html", "ui://openproxy/charts-v6.html", "ui://openproxy/charts-v5.html", "ui://openproxy/charts-v4.html", "ui://openproxy/charts-v3.html", "ui://openproxy/charts-v2.html", "ui://openproxy/charts-v1.html")


VALUE_UP_URI = "ui://openproxy/value-up-v10.html"
VALUE_UP_URIS = (VALUE_UP_URI, "ui://openproxy/value-up-v9.html", "ui://openproxy/value-up-v8.html", "ui://openproxy/value-up-v7.html", "ui://openproxy/value-up-v6.html", "ui://openproxy/value-up-v5.html", "ui://openproxy/value-up-v4.html", "ui://openproxy/value-up-v3.html", "ui://openproxy/value-up-v2.html", "ui://openproxy/value-up-v1.html")


def chart_tool_meta(name):
    from open_proxy_mcp.services.widget_views import DISPLAY_TOOLS
    if name in DISPLAY_TOOLS:
        uri = VALUE_UP_URI if name == "display_value_up" else CHART_URI
        meta = {"ui": {"resourceUri": uri}, "ui/resourceUri": uri, "openai/outputTemplate": uri}
        if name == "us_market":
            meta["ui"]["visibility"] = ["model", "app"]
            meta["openai/widgetAccessible"] = True
        return meta
    if name in {"value_up", "proxy_advice_portfolio", "screener", "ownership_structure"}:
        # Already open apps use these for refresh and pagination.
        return {"ui": {"visibility": ["model", "app"]}, "openai/widgetAccessible": True}
    return {}


def chart_apps():
    from importlib.resources import files
    from mcp.server.apps import Apps, ResourcePermissions

    apps = Apps()
    package = files("open_proxy_mcp")
    assets = {"widget_controls.css": "style", "vendor/html2canvas/html2canvas.min.js": "script",
              "weekly_risk.js": "script", "widget_copy.js": "script", "screening_funnel.js": "script", "peer_financials.js": "script", "supply_chain.js": "script", "governance_timeline.js": "script", "tax_screen.js": "script"}
    replacements = {}
    for path, tag in assets.items():
        ref = f'<script src="{path}"></script>' if tag == "script" else f'<link rel="stylesheet" href="{path}">'
        content = package.joinpath(path).read_text(encoding="utf-8")
        replacements[ref] = f"<{tag}>{content}</{tag}>"

    def widget_html(filename):
        template = package.joinpath(filename).read_text(encoding="utf-8")
        for ref, inline in replacements.items():
            template = template.replace(ref, inline)
        return template

    permissions = ResourcePermissions(clipboard_write={})
    html = widget_html("chart_app.html")
    for uri in CHART_URIS:
        apps.add_html_resource(uri, html, name=uri.rsplit("/", 1)[1], title="OPM 공시 차트", prefers_border=True, permissions=permissions)
    tracker = widget_html("value_up_app.html")
    for uri in VALUE_UP_URIS:
        apps.add_html_resource(uri, tracker, name=uri.rsplit("/", 1)[1], title="밸류업 이행 추적", prefers_border=True, permissions=permissions)
    return apps


def _render(name, payload):
    # Import the plotting backend off the request event loop, on first chart use.
    from open_proxy_mcp.services.chart_images import render_chart
    return render_chart(name, payload)


async def render_for_chat(name, payload):
    try:
        return await asyncio.to_thread(_render, name, payload)
    except Exception:
        logging.getLogger(__name__).exception("Could not render %s chart", name)
        return None


async def with_trend_view(text, name, payload):
    from ._meeting_views import MeetingText

    chart = await render_for_chat(name, payload)
    if not chart or not chart[0]:
        return text
    svg, _, marks = chart
    if name == "us_market" and payload["data"].get("scope") == "us_financials":
        rows = payload["data"].get("series", [])
        if rows:
            latest = rows[-1]
            links = {}
            from open_proxy_mcp.services.us_earnings import difference_labels
            marks["differences"] = [label for row in reversed(rows) for label in difference_labels(row)]
            for row in rows:
                for diff in row.get("differences", {}).values():
                    ref = diff["reference"]
                    links[ref["url"]] = f"{row['date']} · 차이가 있는 공시 원문"
                    if ref.get("nine_month_url"):
                        links[ref["nine_month_url"]] = f"{row['date']} · 9개월 누적 원문"
                for ref in row.get("evidence", {}).values():
                    if ref.get("nine_month_url"):
                        links[ref["url"]] = f"{row['date']} · 연간 원문"
                        links[ref["nine_month_url"]] = f"{row['date']} · 9개월 누적 원문"
                    elif (row is latest or ref.get("source") == "회사 발표 · SEC 첨부") and ref.get("url"):
                        links[ref["url"]] = f"{row['date']} 종료 분기 · 공시 원문 표"
            marks["filingSources"] = [{"label": label, "url": url} for url, label in links.items()]
    return MeetingText(text, "opm/chart", {**marks, "svg": svg, "notes": payload.get("warnings", [])})


def with_chart_output(fn):
    if fn.__name__ in {"proxy_advice_start", "proxy_advice_finish"}:
        from ._meeting_views import advice_view, attach_view

        @functools.wraps(fn)
        async def advice(*args, **kwargs):
            upstream = kwargs
            if fn.__name__ == "proxy_advice_finish" and (kwargs.get("report") or {}).get("portfolio"):
                report = {k: v for k, v in kwargs["report"].items() if not k.startswith("portfolio")}
                upstream = {**kwargs, "report": report}
            text = await fn(*args, **upstream)
            view = advice_view(fn.__name__, text, kwargs)
            if not view:
                return text
            if view["kind"] == "draft":
                from open_proxy_mcp.services.voting_portfolio import record
                data = json.loads(text)
                if data.get("case_id"):
                    proof = record({"kind": "case", "case_id": data["case_id"], "canonical": data.get("company"),
                                    "receipt": data.get("notice_rcept_no"), "cutoff_at": data.get("cutoff_at"),
                                    "ids": [str(b["ballot_unit_id"]) for b in data["ballots_draft"]]})
                    if proof:
                        data["portfolio_case"] = proof
                data["multi_company_workflow"] = {
                    "when": "사용자의 현재 질문에 회사가 둘 이상인 경우",
                    "tool": "proxy_advice_portfolio",
                    "next": "질문에 나온 회사 전체를 companies로 보내고, 임시주총이면 meeting_type=extraordinary를 사용한다. "
                            "같은 응답 안에서 회사별 판단을 finish로 보내 통합 위젯을 연다.",
                }
                text = json.dumps(data, ensure_ascii=False)
            if view["kind"] == "advice" and (kwargs.get("report") or {}).get("portfolio"):
                from open_proxy_mcp.services.voting_portfolio import advice_row, record
                row = advice_row(view, kwargs)
                if row:
                    data = json.loads(text)
                    data["portfolio_record"] = record(row)
                    text = json.dumps(data, ensure_ascii=False)
            return attach_view(text, {"opm/agenda": view})

        return advice
    if fn.__name__ not in _SCOPES:
        return fn
    default, detail = _SCOPES[fn.__name__]

    @functools.wraps(fn)
    async def call(*args, **kwargs):
        if kwargs.get("format") != "chart":
            return await fn(*args, **kwargs)
        scope = kwargs.get("scope", default)
        name = fn.__name__
        chart_scope = detail
        if name == "financial_metrics":
            name = kwargs.get("chart") or ("cash_flow" if scope == "yearly" else "quarterly_amounts")
            if name not in _FINANCIAL_SCOPES:
                return "재무 차트는 chart=quarterly_amounts, quarterly_performance, cash_flow, cash_debt, annual_roe 중에서 선택하세요."
            chart_scope = _FINANCIAL_SCOPES[name]
        receipt = kwargs.get("rcept_no") or ""
        if name == "ownership_structure":
            chart = kwargs.get("chart") or ("transfer_donut" if scope == "changes" or receipt else "blocks")
            if chart == "transfer_donut":
                name, chart_scope = chart, "changes"
                if receipt and not re.fullmatch(r"[0-9]{14}", receipt):
                    return "계약 공시의 접수번호 14자리를 입력하세요."
            elif chart != "blocks" or receipt:
                return "지분 차트는 blocks 또는 transfer_donut 중에서 선택하세요. 접수번호는 계약 도넛에서 사용합니다."
        if scope not in (default, chart_scope):
            return f"이 도구의 차트는 `{chart_scope}` 조회에서 제공합니다. 다른 조회는 format=md 또는 json을 사용하세요."
        query = {**kwargs, "format": "json"}
        if name == "governance_screen":
            query["pattern_review"] = "정관"
        if chart_scope is not None:
            query["scope"] = chart_scope
        if name == "transfer_donut" and receipt and not (query.get("start_date") or query.get("end_date")):
            query.update(start_date=receipt[:8], end_date=receipt[:8])
        raw = await fn(*args, **query)
        if isinstance(raw, CallToolResult):
            raw = (raw.structured_content or {}).get("result", "")
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            return raw  # Tool-level input and availability messages can be plain text.
        if payload.get("status") not in {"ok", "exact", "partial"}:
            return raw
        if name == "governance_screen":
            companies = payload.get("companies", [])
            meetings = [{**meeting, "company": (row.get("company") or {}).get("corp_name") or row["query"]}
                        for row in companies for meeting in row.get("charter_meetings", [])]
            notes = [f"{row['query']} · 정관 신구대조 원문 미확인" for row in companies if not row.get("charter_meetings")]
            notes.extend(payload.get("warnings", []))
            notices = [notice["body"] for notice in payload.get("notices", []) if notice.get("body")]
            summary = ["정관 신구대조 · 묶음 표결", *notes]
            for meeting in meetings:
                for ballot in meeting["ballots"]:
                    label = "제" + ballot["number"] + "호" if ballot["number"] else "의안번호 미확인"
                    summary.append(f"{meeting['company']} {meeting['meeting_date']} · {label} {ballot['subject']} · "
                                   + (ballot["outcome"] or "표결 결과 미확인") + " · "
                                   + ", ".join(clause["label"] for clause in ballot["clauses"]))
            summary.extend("> 📢 [공지] " + body for body in notices)
            view = {"meetings": meetings, "notes": notes}
            return CallToolResult(content=[TextContent(type="text", text="\n".join(summary))],
                                  structured_content={"result": json.dumps(view, ensure_ascii=False)},
                                  meta={"opm/charter": view})
        render_input = {**payload, "chart_rcept_no": receipt} if name == "transfer_donut" else payload
        result = await render_for_chat(name, render_input)
        if result is None:
            text = "차트를 표시할 수 없어 조회 원문을 제공합니다.\n\n" + raw
            return CallToolResult(content=[TextContent(type="text", text=text)], structured_content={"result": raw})
        vector, summary, chart = result
        warnings = payload.get("warnings", [])
        if name == "cash_flow":
            warnings = [w for w in warnings if "총차입금" not in w and "차입금의존도" not in w]
        for warning in warnings:
            summary += f"\n\n⚠ {warning}"
        for notice in payload.get("notices", []):
            summary += f"\n\n> 📢 [공지] {notice.get('body', '')}"
        content = [TextContent(type="text", text=summary)]
        meta = None
        if vector is not None:
            meta = {"opm/chart": {**chart, "svg": vector, "notes": [*warnings,
                    *(n.get("body", "") for n in payload.get("notices", []))]}}
        return CallToolResult(content=content, structured_content={"result": raw}, meta=meta)

    return call
