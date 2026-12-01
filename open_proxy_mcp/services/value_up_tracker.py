"""Company-reported targets, results and schedules, versioned by disclosure."""
from __future__ import annotations

import asyncio
import re

from open_proxy_mcp.clock import today_kst
from open_proxy_mcp.dart.as_of import get_as_of
from open_proxy_mcp.dart.client import DART_BATCH_HALT_STATUSES, DartClientError, dart_halts_batch
from .amendment_table import parse_amendment_table
from .contracts import AnalysisStatus, ToolEnvelope, build_usage
from .date_utils import format_iso_date
from .value_up_outlook import disclosed_outlooks
from .value_up_rate_evidence import disclosed_inputs
from .value_up_funding import allocation_statements, formula_rules, funding_adjustments
from .filing_search import search_filings_by_report_name
from .value_up import (_classify_value_up_item, _extract_plan_title, _item_disclosure_date,
                       _item_key, _item_report_name, _search_kind_value_up_items, _search_value_up_items)
from .value_up_attachments import filing_attachments, kind_body
from .value_up_observations import (METRIC_GROUP_ORDER, body_lines, metric_group, observations,
                                    qualitative_notes, schedule_notes, table_observations)

_RELATED = re.compile(r"기업\s*가치\s*제고|밸류\s*업|value[ -]?up", re.I)
_ATTACHMENT = re.compile(r"첨부(?:된|한|\s*(?:자료|서류|파일|참조|참고))|별첨|\.pdf", re.I)
_LABEL = {"plan": "본계획", "pre_announcement": "발표 예고", "progress": "이행현황", "meta_amendment": "형식 재공시"}
_LIMIT_FORMAL = 12
_LIMIT_FAIR = 8


def _append_rows(event, lines, source, page=None):
    if event.get("date"):
        event.setdefault("reported_inputs", []).extend(disclosed_inputs(lines, source, event["date"]))
    event.setdefault("funding_adjustments", []).extend(funding_adjustments(lines, source))
    event.setdefault("outlooks", []).extend(disclosed_outlooks(lines, source, page))
    event.setdefault("allocations", []).extend(allocation_statements(lines, source, page))
    event.setdefault("formulas", []).extend(formula_rules(lines, source, page))
    notes = event.setdefault("qualitative", [])
    for note in qualitative_notes(lines, source, page):
        if note not in notes:
            if len(notes) >= 12:
                event["notes"].append("정성 항목 일부 발췌")
                break
            notes.append(note)
    for row in observations(lines, source, page):
        if len(event["observations"]) >= 60:
            event["notes"].append("지표 발췌 한도 도달")
            break
        if row not in event["observations"]:
            event["observations"].append(row)


def _attach(event, record, allow_values):
    title = " ".join((record.get("title") or "첨부").split())
    url = record["source_url"]
    visual = record.get("visual_reading") or {}
    readings = visual.get("readings") or []
    status = "본문 판독" if record["status"] == "read" else "첨부 판독 필요"
    if readings:
        status = "쪽별 기계 판독 · 원문 대조 필요"
    event["attachments"].append({"title": title, "url": url, "status": status,
                                 "pages_read": len(readings)})
    if record.get("kind_acptno"):
        event["attachments"][-1]["kind_acptno"] = record["kind_acptno"]
    if not allow_values:
        return
    native = record.get("native_text", record.get("text", "") if not readings else "")
    if native:
        lines = body_lines("", native)
        _append_rows(event, lines, url)
        event["schedule"].extend(schedule_notes(lines))
    for reading in readings:
        if reading["uncertainties"]:
            event["notes"].append(f"{title} {reading['page']}쪽 판독 불확실 · 원문 확인")
            continue
        lines = body_lines("", reading["text"])
        _append_rows(event, lines, reading.get("source_url") or url, reading["page"])
        event["schedule"].extend(schedule_notes(lines))


async def _read_event(client, item, fair):
    key, title = _item_key(item), _item_report_name(item)
    rc = item.get("rcept_no")
    url = ("https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + key if rc else
           "https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno=" + key)
    day = format_iso_date(_item_disclosure_date(item))
    event = {"id": key, "date": day, "title": title, "url": url, "stage": "",
             "observations": [], "qualitative": [], "schedule": [], "attachments": [], "corrections": [], "notes": [], "excerpts": []}
    try:
        doc = await client.get_document_cached(key) if rc else await kind_body(client, key)
        if doc.get("url"):
            event["url"] = url = doc["url"]
        html = doc.get("html") or ""
        lines = body_lines(html, doc.get("text") or "")
    except Exception as exc:
        if dart_halts_batch(exc):
            raise
        html, lines = "", []
    text = " ".join(lines)
    if not text:
        event["notes"].append("공시 본문 미확인")
    link_unconfirmed = False
    if fair and not _RELATED.search(title + " " + text):
        if not re.search(r"주주\s*환원\s*(?:정책|계획)", title + " " + text):
            return None, bool(not text or _ATTACHMENT.search(text))
        link_unconfirmed = True
        event["notes"].append("주주환원 관련 공정공시 · 기존 밸류업 계획과의 연결 근거 미확인")
    plan_title = _extract_plan_title(text)
    category = _classify_value_up_item(title, plan_title)
    corrected = "정정" in title
    event["stage"] = "정정" if corrected else ("보완 공정공시" if fair else _LABEL[category])
    if link_unconfirmed:
        event["stage"] = "관련성 확인 필요"
    elif category == "plan" and not corrected and not fair and any(
        re.search(r"이행\s*(?:현황|결과|실적)", line) and not re.search(r"예정|계획|향후|예고", line) for line in lines
    ):
        event["stage"] = "계획·이행 업데이트"
    event["plan_title"] = plan_title
    allow_values = category not in {"pre_announcement", "meta_amendment"}
    if corrected:
        correction = parse_amendment_table(html)
        event["corrections"] = [{k: r[k][:600] for k in ("item", "before", "after")}
                                for r in correction["rows"][:12]]
        for row in event["corrections"]:
            amended = [row["item"] + " " + row["after"]]
            if allow_values:
                _append_rows(event, amended, url)
            event["schedule"].extend(schedule_notes(amended))
        if not correction["rows"]:
            event["notes"].append("정정 전후 대조 필요")
        elif len(correction["rows"]) > 12:
            event["notes"].append("정정표 일부 발췌")
    else:
        event["schedule"] = schedule_notes(lines)
        if allow_values:
            event["observations"] = table_observations(html, url)[:60]
            _append_rows(event, lines, url)
    relevant = re.compile(r"주주환원|배당|자사주|자기주식|이행|주기|목표|첨부|계획|ROE|PBR", re.I)
    event["excerpts"] = [line[:500] for line in lines if relevant.search(line)][:9]
    mentioned = any(_ATTACHMENT.search(line) and not re.search(r"첨부\s*(?:없이|없음|하지 않)", line) for line in lines)
    if allow_values or mentioned:
        event["_attachment_request"] = (item, mentioned, allow_values and (not corrected or "첨부정정" in title))
    event["schedule"] = list(dict.fromkeys(event["schedule"]))
    event["notes"] = list(dict.fromkeys(event["notes"]))
    return event, False


async def _enrich_attachments(client, events, end):
    budget = 5
    deadline = asyncio.get_running_loop().time() + 8
    for event in sorted(events, key=lambda e:(bool(e.get("_attachment_request", (None, False))[1]),e["date"]), reverse=True):
        request = event.pop("_attachment_request", None)
        if not request:
            continue
        item, mentioned, allow_values = request
        time_left = deadline - asyncio.get_running_loop().time()
        if time_left <= 0 or budget <= 0:
            event["notes"].append("첨부 목록 확인 보류 · 공시 원문 참조")
            continue
        try:
            records, notes = await asyncio.wait_for(filing_attachments(client,item,end,budget,mentioned),time_left)
        except (asyncio.TimeoutError, OSError):
            event["notes"].append("첨부 조회 시간 한도 · 공시 원문 참조")
            continue
        except DartClientError as exc:
            if dart_halts_batch(exc):
                raise
            event["notes"].append("첨부 조회 실패 · 공시 원문 참조")
            continue
        event["notes"].extend(notes)
        for record in records:
            _attach(event,record,allow_values)
        budget -= len(records)
        event["schedule"] = list(dict.fromkeys(event["schedule"]))
        event["notes"] = list(dict.fromkeys(event["notes"]))


async def build_tracker(client, company, start, end, warnings, calls_start):
    end = min(end, get_as_of() or end, today_kst().strftime("%Y%m%d"))
    events, problems = [], []
    coverage = {"formal_candidates": 0, "fair_candidates": 0, "unexamined": 0, "fair_unresolved": 0}
    data = {"scope": "tracker", "start_date": format_iso_date(start), "end_date": format_iso_date(end),
            "events": events, "coverage": coverage}

    def result(status):
        data["usage"] = build_usage(client.api_call_snapshot() - calls_start)
        return ToolEnvelope(tool="value_up", status=status, subject=company["corp_name"],
                            warnings=list(dict.fromkeys(warnings + problems)), data=data).to_dict()

    if start > end:
        problems.append("조회 시작일이 확인 가능한 기준일보다 늦습니다.")
        return result(AnalysisStatus.ERROR)
    loop = asyncio.get_running_loop()
    started = loop.time()
    try:
        formal, notices, error = await asyncio.wait_for(_search_value_up_items(company["corp_code"], bgn_de=start, end_de=end), 8)
    except (asyncio.TimeoutError, OSError):
        formal, notices, error = [], ["전자공시 계획 목록 조회 시간 한도"], None
    warnings.extend(notices)
    if error:
        problems.append(f"기업가치 제고 공시 목록 조회 실패 ({error})")
        if error in DART_BATCH_HALT_STATUSES:
            return result(AnalysisStatus.ERROR)
    if not formal:
        try:
            formal, error = await asyncio.wait_for(_search_kind_value_up_items(company.get("stock_code", ""), company["corp_name"], bgn_de=start, end_de=end), 5)
        except (asyncio.TimeoutError, OSError):
            formal, error = [], "timeout"
        if error:
            problems.append("거래소 기업가치 제고 공시 목록 조회 실패")
    try:
        fair, notices, error = await asyncio.wait_for(search_filings_by_report_name(
            corp_code=company["corp_code"], bgn_de=start, end_de=end, pblntf_tys="", pblntf_detail_ty="I002",
            keywords=("공정공시", "기업가치", "밸류업", "주주환원"), strip_spaces=True), 5)
    except (asyncio.TimeoutError, OSError):
        fair, notices, error = [], [], "timeout"
    listed = loop.time()
    warnings.extend(notices)
    if error and error != "013":
        problems.append(f"공정공시 목록 조회 실패 ({error})")
        if error in DART_BATCH_HALT_STATUSES:
            return result(AnalysisStatus.ERROR)
    seen = set()
    deadline = min(listed + 15, started + 25)
    quota_halt = False
    halted = False
    for group, is_fair, limit, counter in ((formal, False, _LIMIT_FORMAL, "formal_candidates"),
                                           (fair, True, _LIMIT_FAIR, "fair_candidates")):
        ordered = sorted(group, key=lambda i: (format_iso_date(_item_disclosure_date(i)), _item_key(i)), reverse=True)
        unique = []
        for item in ordered:
            key = _item_key(item)
            day = format_iso_date(_item_disclosure_date(item)).replace("-", "")
            if key not in seen and re.fullmatch(r"\d{14}", key) and start <= day <= end:
                unique.append(item)
                seen.add(key)
        if is_fair:
            unique.sort(key=lambda item:bool(_RELATED.search(_item_report_name(item)) or "주주환원" in _item_report_name(item)), reverse=True)
        coverage[counter] = len(unique)
        coverage["unexamined"] += max(0, len(unique) - limit)
        for index, item in enumerate(unique[:limit]):
            if halted:
                coverage["unexamined"] += len(unique[:limit]) - index
                break
            try:
                event, unresolved = await asyncio.wait_for(
                    _read_event(client, item, is_fair),
                    timeout=max(0, deadline - asyncio.get_running_loop().time()),
                )
            except asyncio.TimeoutError:
                problems.append("공시 원문 조회 시간 한도 도달")
                halted = True
            except Exception as exc:
                if not dart_halts_batch(exc):
                    raise
                quota_halt = True
                problems.append(f"전자공시 조회 중단 ({exc.status})")
                halted = True
            if halted:
                coverage["unexamined"] += len(unique[:limit]) - index
                break
            coverage["fair_unresolved"] += int(unresolved)
            if event:
                events.append(event)
    if coverage["unexamined"] or coverage["fair_unresolved"]:
        problems.append("일부 후보 공시를 확인하지 못했습니다. 조회 기간을 좁혀 확인할 수 있습니다.")
    events.sort(key=lambda e: (e["date"], e["id"]))
    originals = loop.time()
    if not quota_halt:
        try:
            await _enrich_attachments(client, events, end)
        except DartClientError as exc:
            quota_halt = True
            problems.append(f"첨부 조회 중단 ({exc.status})")
    for e in events:
        e.pop("_attachment_request", None)
    attached = loop.time()
    if not quota_halt:
        from .value_up_return_ledger import build_funding

        try:
            # Each enrichment stage respects the shared deadline. Finalize completed
            # evidence even if decoding a large filing overran one of those stages.
            funding = await build_funding(client, company, events, start, end)
            if events or funding["policies"] or funding.get("dividend_floors"):
                data["funding"] = funding
            problems.extend(funding["warnings"])
        except (asyncio.TimeoutError, OSError):
            problems.append("주주환원 재원·집행 추가 조회 시간 초과 또는 연결 실패")
        except DartClientError as exc:
            problems.append(f"주주환원 재원·집행 공시 조회 중단 ({exc.status})")
    data["timings_ms"] = {key:round(1000*(b-a)) for key,a,b in (
        ("listing",started,listed),("originals",listed,originals),("attachments",originals,attached),("funding",attached,loop.time()))}
    data["metrics"] = metric_history(events)
    funding_incomplete = any(p["reason"] for p in data.get("funding", {}).get("policies", []))
    incomplete = problems or warnings or funding_incomplete or any(e["notes"] or any(a["status"] != "본문 판독" for a in e["attachments"]) for e in events)
    if events or data.get("funding"):
        return result(AnalysisStatus.PARTIAL if incomplete else AnalysisStatus.EXACT)
    return result(AnalysisStatus.PARTIAL if incomplete else AnalysisStatus.NO_FILING)

def metric_history(events):
    """Count explicit source roles per metric, without comparing unlike periods."""
    history = {}
    for event in events:
        if event["stage"] == "관련성 확인 필요":
            continue
        for row in event["observations"]:
            metric = history.setdefault(row["metric"], {"metric": row["metric"], "targets": [], "results": []})
            group = {"목표": "targets", "공시 실적": "results"}.get(row["role"])
            if group and row["value"]:
                metric[group].append({"date": event["date"], "period": row["period"], "value": row["value"],
                                      "basis": row.get("basis", ""), "source": row["source"], "page": row["page"]})
    for item in history.values():
        if item["results"] and item["targets"]:
            item["status"] = "목표와 실적 공시 확인"
        elif item["targets"]:
            item["status"] = "목표 확인 · 실적 미확인"
        elif item["results"]:
            item["status"] = "실적 확인 · 목표 미확인"
        else:
            item["status"] = "원문 확인"
    for item in history.values():
        item["category"] = metric_group(item["metric"])
    return sorted(history.values(), key=lambda item: METRIC_GROUP_ORDER.index(item["category"]))
