"""A dated, issuer-scoped index of the filings behind a control contest."""
from __future__ import annotations

import asyncio
from datetime import date
import re

from mcp.types import CallToolResult, TextContent

from open_proxy_mcp.dart.client import DartClientError, get_dart_client
from open_proxy_mcp.services.company import company_ambiguous_warning, company_not_found_warning, resolve_company_query
from open_proxy_mcp.services.date_utils import format_iso_date, resolve_date_window
from open_proxy_mcp.services.filing_search import search_filings_by_report_name
from open_proxy_mcp.services.proxy_contest import _litigation_dispute_kind

TRACKS = {
    "지분변동": ("주식등의대량보유", "최대주주변경"),
    "공개매수": ("공개매수",),
    "주식발행": ("유상증자결정", "증권신고서(지분증권)", "증권발행실적보고서(지분증권)", "유상증자또는주식관련사채등의발행결과"),
    "의결권 경쟁": ("의결권대리행사", "위임장권유"),
    "주주총회": ("주주총회결과", "주주총회소집공고"),
    "소송": ("소송", "가처분", "경영권분쟁"),
}


def classify(title):
    title = re.sub(r"\s", "", title)
    if "종속회사" in title or "자회사의주요경영사항" in title:
        return None
    for category in ("소송", "공개매수", "의결권 경쟁", "주주총회", "주식발행", "지분변동"):
        if any(word in title for word in TRACKS[category]):
            if category == "소송" and _litigation_dispute_kind(title) != "management":
                return None
            return category
    return None


async def governance_timeline(company: str, start_date: date | None = None, end_date: date | None = None):
    def error(message):
        return CallToolResult(is_error=True, content=[TextContent(type="text", text=message)], meta={"opm/chartStatus":message})

    if start_date and end_date and start_date > end_date:
        return error("시작일은 종료일 이전이어야 합니다.")
    start, end, _ = resolve_date_window(start_date=str(start_date or ""), end_date=str(end_date or ""), lookback_months=36)
    resolution = await resolve_company_query(company)
    if resolution.status == "ambiguous":
        return error(company_ambiguous_warning(company, resolution.candidates))
    if not resolution.selected:
        return error(company_not_found_warning(company))
    corp = resolution.selected
    code = corp["corp_code"]
    name = corp["corp_name"]
    keywords = tuple(word for terms in TRACKS.values() for word in terms)
    docs = search_filings_by_report_name(corp_code=code, bgn_de=start.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"),
                                         pblntf_tys=("D", "B", "I", "C", "E"), keywords=keywords, strip_spaces=True)
    async def holdings():
        try:
            result = await get_dart_client().get_block_holders(code)
            return {row["rcept_no"]: row for row in result.get("list", []) if row.get("rcept_no")}
        except DartClientError:
            return {}

    (items, warnings, failed), blocks = await asyncio.gather(docs, holdings())
    if failed:
        return error(f"{name} 공시 목록을 조회하지 못했습니다 ({failed}).")
    events = {}
    for row in items:
        receipt = row.get("rcept_no", "")
        day = format_iso_date(row.get("rcept_dt", ""))
        title = row.get("report_nm", "").strip()
        category = classify(title)
        if not category or not re.fullmatch(r"[0-9]{14}", receipt) or not day:
            continue
        actor = row.get("flr_nm", "")
        detail = ""
        if block := blocks.get(receipt):
            pct = str(block.get("stkrt") or "").strip()
            if re.fullmatch(r"\d+(?:\.\d+)?", pct):
                detail = f'{block.get("repror") or actor} 보고 보유비율 {pct}%'
            reason = (block.get("report_resn") or "").strip()
            if reason and reason != "-":
                detail = " · ".join(filter(None, (detail, reason)))
        events[receipt] = {"day": day, "track": category, "title": title, "actor": actor, "receipt": receipt, "detail": detail}
    if not events:
        message = f"{name} · {start} ~ {end}에 해당하는 거버넌스 공시가 없습니다. " + " ".join(warnings)
        return CallToolResult(content=[TextContent(type="text", text=message)], meta={"opm/chartStatus":message})
    rows = sorted(events.values(), key=lambda r: (r["day"], r["receipt"]))
    view = dict(kind="governance_timeline", company=name, start=str(start), end=str(end),
                tracks=[track for track in TRACKS if any(r["track"] == track for r in rows)], events=rows, warnings=warnings)
    summary = [f"{name} 경영권 분쟁 관련 공시 타임라인 · {start} ~ {end}. 공시 접수일 기준."]
    for track in view["tracks"]:
        group = [r for r in rows if r["track"] == track]
        summary.append(f'{track} {len(group)}건 · {group[0]["day"]} ~ {group[-1]["day"]}')
        for r in (group if len(group) < 3 else (group[0], group[-1])):
            summary.append(f'{r["day"]} {r["title"]} {r["actor"]} {r["detail"]} https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r["receipt"]}')
    return CallToolResult(content=[TextContent(type="text", text="\n".join([*summary, *warnings]))],
                          structured_content={"governance_timeline": view}, meta={"opm/governance-timeline": view})
