"""Public periodic-report evidence about the named largest holder and transfers."""
import asyncio
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from open_proxy_mcp.dart.as_of import get_as_of, publication_day
from open_proxy_mcp.dart.client import DartClientError, get_dart_client
from .contracts import declare_weak_resolution
from .company import company_ambiguous_warning, company_not_found_warning, resolve_company_query
from .ownership_structure import _fetch_change_filings, _is_principal_relation, _is_voting_common_stock

REPORTS = ("11011", "11014", "11012", "11013")
TRANSFER = re.compile(r"상속|증여|수증|유증|가업\s*승계|경영권\s*승계")
INCONCLUSIVE = re.compile(r"예정|계획|철회|해제|취소|무산|미확정|없음|부인|아님|상속세|증여세")
CORPORATION = re.compile(r"㈜|\(\s*주\s*\)|주식회사|유한회사|재단법인|학교법인|사단법인")


def _day(s):
    raw = str(s or "").strip()
    numbers = re.fullmatch(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})\D*", raw)
    if numbers:
        raw = "%04d-%02d-%02d" % tuple(map(int, numbers.groups()))
    digits = publication_day(raw)
    return date.fromisoformat(digits).isoformat() if digits else None


def _source(row):
    return "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + row["rcept_no"]


def _age(month, today):
    parts = re.fullmatch(r"\s*(\d{4})\D*(\d{2})\D*\s*", str(month or ""))
    if not parts:
        return None
    year, month = map(int, parts.groups())
    if not 1 <= month <= 12 or not 18 <= today.year - year <= 120:
        return None
    years = today.year - year
    if today.month == month:
        return f"만 {years - 1}~{years}세 (생일 일자 미공개)"
    return f"만 {years - (today.month < month)}세"


async def owner_profile(company, as_of_date=""):
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    if as_of_date or get_as_of():
        return {"message": "현재 조회용 최대주주 자료입니다. 과거 기준일의 상태는 해당 시점 원문에서 확인하세요."}
    result = await resolve_company_query(company)
    selected = result.selected
    if result.status == "ambiguous":
        return {"message": company_ambiguous_warning(company, result.candidates)}
    if not selected:
        return {"message": company_not_found_warning(company)}
    resolution = declare_weak_resolution({})
    if resolution.get("warnings"):
        return {"message": " ".join(resolution["warnings"]) + " 종목코드로 회사를 확인해 주세요."}
    client = get_dart_client()
    code = selected["corp_code"]
    errors = set()

    async def read(method, year, report):
        try:
            data = await getattr(client, method)(code, str(year), report)
        except DartClientError as exc:
            if exc.status != "013":
                errors.add(method)
            return []
        rows = []
        for r in data.get("list", []):
            receipt = str(r.get("rcept_no", ""))
            if re.fullmatch(r"\d{14}", receipt) and (_day(receipt[:8]) or "9999") <= today.isoformat():
                rows.append(r)
        return rows

    periods = []
    holders = []
    for year in (today.year, today.year - 1):
        reports = await asyncio.gather(*(read("get_major_shareholders", year, report) for report in REPORTS))
        for report, rows in zip(REPORTS, reports):
            if rows:
                end = max((_day(r.get("stlm_dt")) or "" for r in rows), default="")
                if end and end <= today.isoformat():
                    periods.append((end, year, report, rows))
        if periods:
            break
    latest = max(periods, key=lambda item: item[0]) if periods else None
    if latest:
        basis, year, report, rows = latest
        names = {}
        for row in rows:
            name = (row.get("nm") or "").strip()
            if name and _is_principal_relation(row.get("relate")) and _is_voting_common_stock(row.get("stock_knd") or ""):
                names[name] = row
        need_people = [n for n in names if not CORPORATION.search(n)]
        executives = []
        if need_people:
            for y, rep in dict.fromkeys([(year, report), (year, "11011"), (year - 1, "11011")]):
                executives.extend(await read("get_executive_status", y, rep))
                if all(any(x.get("nm", "").strip() == n and _is_principal_relation(x.get("mxmm_shrholdr_relate")) and _age(x.get("birth_ym"), today) for x in executives) for n in need_people):
                    break
        for name, row in names.items():
            person = next((x for x in executives if x.get("nm", "").strip() == name and _is_principal_relation(x.get("mxmm_shrholdr_relate")) and _age(x.get("birth_ym"), today)), None)
            kind = "법인" if CORPORATION.search(name) else "개인" if person else "미확인"
            if kind == "미확인":
                match = await resolve_company_query(name)
                if match.selected and match.selected.get("corp_name") == name and (match.selected.get("stock_code") or match.selected.get("ticker")):
                    kind = "법인"
            holders.append(dict(name=name, kind=kind, age=_age(person.get("birth_ym"), today) if person else None,
                                source=_source(row), age_source=_source(person) if person else None))
    if any(h["kind"] == "미확인" for h in holders):
        filings, warnings = await _fetch_change_filings(code, today - timedelta(days=365), today, client)
        if warnings:
            errors.add("I004")
        for h in holders:
            if h["kind"] != "미확인":
                continue
            for filing in filings:
                found = [r.get("holder_kind", "") for rep in filing["reports"] for r in rep["total_holders"]
                         if r.get("name") == h["name"] and _is_principal_relation(r.get("relation"))]
                kinds = {k for k in ("개인", "법인") if any(k in value for value in found)}
                if len(kinds) == 1:
                    h["kind"] = kinds.pop()
                    h["kind_source"] = _source(filing)
                    break
    try:
        cutoff = today.replace(year=today.year - 3)
    except ValueError:  # Leap day.
        cutoff = date(today.year - 3, 2, 28)
    windows = [(today.year - n, "11011") for n in range(4)]
    if latest:
        windows.insert(0, (latest[1], latest[2]))
    changes = await asyncio.gather(*(read("get_major_shareholder_changes", y, r) for y, r in dict.fromkeys(windows)))
    events = {}
    for rows in changes:
        for row in rows:
            day = _day(row.get("change_on"))
            reason = (row.get("change_cause") or "").strip()
            if not day or not cutoff.isoformat() <= day <= today.isoformat() or not TRANSFER.search(reason) or INCONCLUSIVE.search(reason):
                continue
            name = (row.get("mxmm_shrholdr_nm") or "").strip()
            key = day, name, reason
            if key not in events or row["rcept_no"] > events[key]["receipt"]:
                events[key] = dict(day=day, name=name, reason=reason, source=_source(row), receipt=row["rcept_no"])
    return dict(as_of=str(today), basis=latest[0] if latest else None, holders=holders, since=str(cutoff),
                events=[events[k] for k in sorted(events, reverse=True)], partial=bool(errors),
                evidence_coverage="정기보고서 최대주주 변동사유에서 확인한 상속·증여 등 지분 변동. 경영권 승계 완료 여부는 별도 확인.")


def render_profile(p):
    if "message" in p:
        return p["message"]
    lines = [f"최대주주 공시 기준 {p['basis'] or '미확인'} · 나이 기준 {p['as_of']}"]
    for h in p["holders"]:
        lines.append(f"- [{h['name']}]({h['source']}) · {h['kind']}" + (f" · [{h['age']}]({h['age_source']})" if h['age'] else ""))
    if not p["holders"]:
        lines.append("최대주주 본인 미확인")
    lines.append(p["evidence_coverage"])
    for e in p["events"]:
        lines.append(f"- [{e['day']} {e['name']} · {e['reason']}]({e['source']})")
    if not p["events"]:
        lines.append("최근 3년 조회한 변동사유에서 승계 단서 미확인")
    if p["partial"]:
        lines.append("공시 일부 조회 미완료")
    return "\n".join(lines)
