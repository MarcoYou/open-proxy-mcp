"""dividend facade 서비스."""

from __future__ import annotations
from open_proxy_mcp.clock import today_kst

import asyncio
import calendar
from datetime import date, timedelta
import math
import re
import time
from typing import Any

from open_proxy_mcp.dart.client import DartClientError, get_dart_client
from open_proxy_mcp.services.company import _company_id, resolve_company_query
from open_proxy_mcp.services.company import company_not_found_warning
from open_proxy_mcp.services.contracts import (
    AnalysisStatus,
    EvidenceRef,
    SourceType,
    ToolEnvelope,
    build_filing_meta,
    build_usage,
    status_from_filing_meta,
)
from open_proxy_mcp.services.dart_safety import is_no_data
from open_proxy_mcp.services.date_utils import format_iso_date, format_yyyymmdd, parse_date_param, resolve_date_window
from open_proxy_mcp.services.filing_search import (
    fetch_filings_for_title_scan,
    report_name_matches,
)
from open_proxy_mcp.services.dividend_parser import (
    DIVIDEND_KEYWORDS,
    build_dividend_summary,
    parse_dividend_decision,
    parse_dividend_items,
    safe_float,
    safe_int,
    settlement_digits,
    share_class,
    split_by_share_class,
)
from open_proxy_mcp.services.ownership_structure import _dart_read_note

_SUPPORTED_SCOPES = {
    "summary",
    "detail",
    "history",
}

# 선배당-후결의 (2024 자본시장법 시행령 개정) 식별 키워드.
# 분기/결산마다 별도 "배당기준일결정" 또는 "주주명부폐쇄(기준일)결정"이
# 현금배당결정과 별도로 제출되면 신정관(선배당-후결의) 채택으로 분류한다.
_RECORD_DATE_NOTICE_KEYWORDS = (
    "현금ㆍ현물배당을위한주주명부폐쇄",
    "현금·현물배당을위한주주명부폐쇄",
    "현금현물배당을위한주주명부폐쇄",
    "중간(분기)배당을위한주주명부폐쇄",
    "중간배당을위한주주명부폐쇄",
    "분기배당을위한주주명부폐쇄",
    "배당기준일결정",
)

# 감액배당 (자본준비금 감소 → 이익잉여금 전입 → 배당) 식별 키워드.
# shareholder_meeting의 안건 제목과 매칭한다.
_CAPITAL_RESERVE_KEYWORDS = (
    "자본준비금",
    "이익잉여금 전입",
    "이익잉여금전입",
    "감액배당",
)


# ── 회계연도 라벨 기준 ────────────────────────────────────────────────
# 이 도구의 FY는 **결산 종료연도** 기준이다 — FY2025 = 2025년에 끝나는 사업연도.
# 6월 결산 회사는 회사 IR 문서가 시작연도로 부르는 일이 많아(포시에스 「FY2025」=
# 2025-07-01~2026-06-30) 같은 라벨이 다른 12개월을 가리킨다. 2026-08-28 U 지적 B-6 —
# 「어느 쪽도 기준을 밝히지 않아 40% 약속이 어느 해 것인지 확정하지 못했다」.
# → 라벨 옆에 항상 날짜 구간과 결산월을 붙이고, 기준을 한 줄로 적는다.
FISCAL_YEAR_BASIS = "이 도구의 FY는 결산 종료연도 기준 (FY2025 = 2025년에 끝나는 사업연도)"


def _fiscal_end_month(stlm_dt: str | None) -> int | None:
    """alotMatter `stlm_dt`(결산기준일, 예 `2025-06-30`) → 결산월. 모르면 None."""
    digits = "".join(ch for ch in (stlm_dt or "") if ch.isdigit())
    if len(digits) < 6:
        return None
    month = int(digits[4:6])
    return month if 1 <= month <= 12 else None


def _fiscal_period(fiscal_year: int, end_month: int | None) -> dict[str, str] | None:
    """FY(결산 종료연도) + 결산월 → 사업연도 날짜 구간. 결산월을 모르면 지어내지 않는다."""
    if not end_month:
        return None
    last_day = calendar.monthrange(fiscal_year, end_month)[1]
    end = date(fiscal_year, end_month, last_day)
    start = date(fiscal_year, 1, 1) if end_month == 12 else date(fiscal_year - 1, end_month + 1, 1)
    return {"start": start.isoformat(), "end": end.isoformat()}


def _fiscal_period_fields(fiscal_year: int, end_month: int | None) -> dict[str, Any]:
    """summary/history row 에 붙일 회계연도 메타."""
    period = _fiscal_period(fiscal_year, end_month)
    return {
        "fiscal_year": fiscal_year,
        "fiscal_year_end_month": end_month,
        "period_start": (period or {}).get("start"),
        "period_end": (period or {}).get("end"),
    }


def _latest_completed_fiscal_year(today: date, end_month: int | None) -> int | None:
    """오늘 기준 **결산이 이미 끝난** 가장 최근 사업연도(종료연도 라벨)."""
    if not end_month:
        return None
    return today.year if today.month > end_month else today.year - 1


def _summary_fiscal_year(summary: dict[str, Any] | None, requested_year: int) -> int:
    """사업보고서 요약이 가리키는 사업연도(결산 종료연도) — `_annual_summary` 가 결산기준일(stlm_dt)에서 읽은 `fiscal_year`.

    DART 에 요청한 사업연도(bsns_year)와 같은 것이 보통이지만, 결산기준일의 해가 요청 연도와 다르게 오면 요약은 **결산기준일의 해** 자리에 선다 —
    요약(`_annual_summary`)과 추이표·「미결의」 판정이 같은 FY 를 쓰게 한다(DATA-FY1). 모르면 요청 연도."""
    fy = (summary or {}).get("fiscal_year")
    return fy if isinstance(fy, int) and not isinstance(fy, bool) and fy > 0 else requested_year


#: 결산이 끝난 뒤 결산배당 결의가 보통 나오는 기간(정기주총 기한 3개월 + 여유).
_DECISION_LAG_DAYS = 183


def _judgeable_undecided_years(newest_reported_fy: int, latest_completed_fy: int | None,
                               end_month: int | None, searched_until: date, today: date) -> list[int]:
    """「결산은 끝났는데 결의가 없다(미결의)」를 판정할 수 있는 사업연도들.

    결의 여부는 배당결정 공시 검색 결과로 본다. 검색이 오늘까지 덮으면 끝난 사업연도 전부를 볼 수 있지만,
    과거 연도를 지정한 조회(year=2020 → 검색은 2021-12-31 까지)는 그 뒤 사업연도의 결의 공시를 **읽지 않았다**.
    예전엔 그런 해들(FY2022~FY2025)까지 「결의 공시 없음 — 미결의」로 경고했다(삼성전자 year=2020 실측 261019).
    → 검색 끝이 오늘 전이면, 결산일 + 결의 기간이 검색 범위 안에 드는 해만 판정한다.
    """
    if latest_completed_fy is None:
        return []
    out: list[int] = []
    for fy in range(newest_reported_fy + 1, latest_completed_fy + 1):
        if searched_until < today:
            period = _fiscal_period(fy, end_month)
            if not period:
                continue
            if date.fromisoformat(period["end"]) + timedelta(days=_DECISION_LAG_DAYS) > searched_until:
                continue   # 그 해 결의가 나올 시기를 검색이 덮지 않았다 — 모른다(미결의 아님)
        out.append(fy)
    return out


async def _resolve_default_year(corp_code: str, today: date) -> dict[str, Any]:
    """`year` 를 안 줬을 때의 기본 사업연도 — 결산월 기준으로 「끝난 최신 사업연도」(DATA-FY1, 260924 후속).

    종전 기본은 늘 올해-1 이었다. 12월 결산은 그게 맞지만 3·6월 결산 회사는 올해 안에 이미 한 사업연도가 더 끝나 결의·사업보고서까지 나왔는데
    (포시에스 6월 결산 FY2026 115원 · 동원모빌리티 3월 결산 FY2026 50원) 기본 요약·추이·결정공시 조사 구간에서 빠졌다.

    결산월은 사업보고서에서만 읽을 수 있어(`stlm_dt`) 먼저 작년 사업보고서를 한 번 읽는다 — 12월 결산이면 그 응답이 곧 기본 연도의 요약이라 **그대로 쓴다**(DART 호출 +0).
    비12월 결산이고 올해 끝난 사업연도의 **사업보고서가 이미 있을 때만** 기본 연도를 그 해로 옮긴다(+1 호출 — 그 응답도 그대로 쓴다).
    보고서가 아직 없으면(결산 직후 몇 주) 옮기지 않는다: 빈 요약을 「무배당」처럼 내는 것보다 종전대로 작년을 두고 「미결의」 안내를 거치는 편이 틀린 값이 없다.
    `prefetched` 는 이미 읽은 `_annual_summary` 결과 — 호출부가 같은 해를 다시 부르지 않게 한다.
    """
    legacy = today.year - 1
    base = await _annual_summary(corp_code, legacy)
    prefetched: dict[int, tuple[dict[str, Any], str | None]] = {legacy: base}
    end_month = _fiscal_end_month((base[0] or {}).get("stlm_dt"))
    latest = _latest_completed_fiscal_year(today, end_month)
    out: dict[str, Any] = {"target_year": legacy, "legacy_year": legacy, "end_month": end_month, "moved": False,
                           "unreported_fy": None, "prefetched": prefetched}
    if latest is None or latest <= legacy:
        return out
    newer = await _annual_summary(corp_code, latest)
    prefetched[latest] = newer
    summary, warning = newer
    if summary and not warning and _summary_fiscal_year(summary, latest) == latest:
        out.update(target_year=latest, moved=True)
    else:
        out["unreported_fy"] = latest
    return out


async def _search_dividend_filings(
    corp_code: str, start_year: int, end_year: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], str | None]:
    """I001 raw를 1회 받아 배당결정 + 명부폐쇄(기준일) 둘 다 필터한다.

    배당결정·명부폐쇄 둘 다 I001(주요경영사항) 하위라, 예전엔 검색을 2번(메인 +
    pre_dividend) 돌렸다. raw 1회 fetch 후 client-side로 양쪽을 필터해 검색 1회·DART
    호출 1개를 절약한다. 반환: (배당결정 filings, 명부폐쇄 notices, fetch notices, error).
    """
    items, notices, error = await fetch_filings_for_title_scan(
        corp_code=corp_code,
        bgn_de=f"{start_year}0101",
        end_de=f"{end_year + 1}1231",
        pblntf_tys="",
        pblntf_detail_ty="I001",
        keyword_label="배당결정+명부폐쇄",
    )
    if error:
        return [], [], notices, f"배당결정 공시 검색 실패: {error}"
    dividend_filings = [i for i in items if report_name_matches(i, DIVIDEND_KEYWORDS)]
    record_notices = [
        i for i in items if report_name_matches(i, _RECORD_DATE_NOTICE_KEYWORDS, strip_spaces=True)
    ]
    return dividend_filings, record_notices, notices, None


def _in_window(date_value: str, start_ymd: str, end_ymd: str) -> bool:
    digits = "".join(ch for ch in (date_value or "") if ch.isdigit())
    return bool(digits) and start_ymd <= digits <= end_ymd


async def _decision_details(filings: list[dict[str, Any]], failed: list[str] | None = None, *, client=None) -> list[dict[str, Any]]:
    """배당 결정 공시 본문 파싱. 병렬 조회 (260607 — 순차 N건 → max 1건 시간).

    문서 순서를 보존하기 위해 gather 결과를 입력 순서대로 조립한다.
    본문을 읽지 못한 건은 `failed` 에 안내문을 담는다 — 판정·문구는 `_dart_read_note` 하나(첨부정정 제목의 014·404 만 「없음」).
    """
    client = client or get_dart_client()

    async def _fetch(item: dict[str, Any]) -> dict[str, Any] | None:
        title = item.get("report_nm") or ""
        attachment = "[첨부정정]" in title or "[첨부추가]" in title
        fail_text = f"배당 결정공시 본문 조회 실패(접수번호 {item.get('rcept_no', '')})"
        try:
            doc = await client.get_document_cached(item["rcept_no"])
        except Exception as exc:
            bad, note = _dart_read_note(exc, empty_text="", fail_text=fail_text, attachment=attachment)
            if bad and failed is not None:
                failed.append(note)
            return None
        if not doc.get("text") and not attachment and failed is not None:
            failed.append(f"{fail_text} — 본문이 비어 있다")
        parsed = parse_dividend_decision(doc.get("text", ""))
        if not parsed:
            return None
        parsed["rcept_no"] = item.get("rcept_no", "")
        parsed["rcept_dt"] = item.get("rcept_dt", "")
        parsed["report_name"] = item.get("report_nm", "")
        return parsed

    results = await asyncio.gather(*[_fetch(item) for item in filings])
    return _mark_superseded([r for r in results if r is not None])


def _is_cancelled(decision: dict[str, Any]) -> bool:
    """금액을 「-」로 지운 정정(배당 결정 취소). 지급이 아니다 — 합산·건수에서 뺀다."""
    return bool((decision.get("amendment") or {}).get("cancelled"))


def _mark_superseded(details: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """정정 공시가 고친 앞 공시(원 공시·앞선 정정)에 `superseded_by`(정정 접수번호)를 단다. (261019)

    🔴 파서가 정정 공시의 값을 정정 **후** 본문에서 읽게 되면서(`dividend_parser._split_amendment`) 종전의
    「(사업연도, 분기, 기준일) 같으면 최신 1건」 중복 제거만으로는 원 공시를 못 지운다 — 정정이 고치는 것이
    바로 기준일이기 때문이다(동화약품 20260224801063: 기준일 2025-03-25 → 2026-03-25 면 원 공시는 FY2024 결산,
    정정은 FY2025 결산으로 갈려 둘 다 남는다). 종전에 맞아 보였던 것은 파서가 정정전 값을 읽어 키가 우연히 같았기 때문이다.
    그래서 정정 공시 쪽 메타(`amendment`)로 원 공시를 직접 찾는다.

    · 열쇠 — 결의일(표에 정정전 값이 있으면 그것, 없으면 본문 값 = 안 고친 것) + 배당구분(같은 규칙).
    · 결의일로 못 찾으면 「정정관련 공시서류제출일」(원 공시 접수일) + 배당구분.
    · 후보가 여럿이면(같은 날 결의 둘) 기준일 정정전 값으로, 그다음 표에 오르지 않은(= 안 고친) 금액이 같은 것으로 좁힌다.
      좁혀 비면 좁히기 전 후보를 쓴다.
    """
    ordered = sorted(details, key=lambda d: d.get("rcept_no", ""))
    for index, amend in enumerate(ordered):
        meta = amend.get("amendment")
        if not meta or not index:
            continue
        earlier = ordered[:index]
        dtype = meta.get("dividend_type_before") or amend.get("dividend_type")
        board = meta.get("board_date_before") or amend.get("board_date")

        def _same_type(d: dict[str, Any]) -> bool:
            return not dtype or d.get("dividend_type") == dtype

        cand = [d for d in earlier if board and d.get("board_date") == board and _same_type(d)]
        if not cand and meta.get("original_filed"):
            filed = meta["original_filed"].replace("-", "")
            cand = [d for d in earlier
                    if "".join(ch for ch in (d.get("rcept_dt") or "") if ch.isdigit())[:8] == filed and _same_type(d)]
        if len(cand) > 1:
            record = meta.get("record_date_before") or amend.get("record_date")
            narrowed = [d for d in cand if d.get("record_date") == record] if record else []
            narrowed = narrowed or cand
            changed = set(meta.get("items") or [])
            for field, item in (("total_amount", "total_amount"), ("dps_common", "dps")):
                if item in changed or len(narrowed) < 2:
                    continue
                same = [d for d in narrowed if d.get(field) == amend.get(field)]
                narrowed = same or narrowed
            cand = narrowed
        for d in cand:
            d["superseded_by"] = amend.get("rcept_no", "")
    return details


async def _annual_summary(corp_code: str, year: int) -> tuple[dict[str, Any], str | None]:
    client = get_dart_client()
    try:
        data = await client.get_dividend_info(corp_code, str(year), "11011")
    except DartClientError as exc:
        if is_no_data(exc):
            # 013 = 그 사업연도 사업보고서의 배당 사항이 DART 에 없다(미제출·합병·상장폐지 등) — **실패가 아니라 답**이고,
            # 빈 표(정상 응답 + 항목 없음, 아래)와 같은 뜻이라 같은 값을 돌려준다(261018: 종전엔 「alotMatter 조회 실패: 013」
            # 이 dividend_disclosure 경고에 그대로 실렸다). 요약이 비면 호출부가 배당결정 공시 합산 또는 「무배당으로 본다」
            # 안내를 이미 싣고, price_multiple_data 의 `_dps_fetch_failed` 도 None 을 「실패 아님」으로 읽는다.
            return {}, None
        return {}, f"alotMatter 조회 실패: {exc.status}"
    items = parse_dividend_items(data)
    if not items:
        return {}, None
    summary = build_dividend_summary(items, "사업보고서(기말)")
    if summary:
        summary["source"] = "alotMatter"
        end_month = _fiscal_end_month(summary.get("stlm_dt"))
        digits = "".join(ch for ch in (summary.get("stlm_dt") or "") if ch.isdigit())
        fy = int(digits[:4]) if len(digits) >= 4 else year
        summary.update(_fiscal_period_fields(fy, end_month))
    return summary, None


def period_dps(items: list[dict[str, Any]] | None) -> dict[str, int]:
    """alotMatter 행 → `{결산기준일 YYYYMMDD: 보통주 주당 현금배당(당기)}` — 결산기마다 한 값. (261019)

    반기·분기 결산 회사(리츠 등)는 사업연도 하나에 사업보고서가 결산기마다 따로 나와, `alotMatter`(사업보고서) 한 번에
    결산기 여럿이 `stlm_dt` 로 갈라져 온다(롯데리츠 FY2025 = 2025-06-30 117원 · 2025-12-31 123원). 결산기마다
    `build_dividend_summary` 와 **같은 종류 규칙**(`split_by_share_class`)으로 보통주 값을 고른다. 특별배당 줄은 빼고(요약의 `cash_dps` 와 같은 정의),
    값이 없는 결산기는 0 이다(무배당 — 빈 줄을 버리지 않는다). 결산기준일이 없는 행은 무시한다."""
    rows: dict[str, list[tuple]] = {}
    for item in items or []:
        cat = item.get("category", "")
        if not ("주당 현금배당금" in cat or ("주당" in cat and "현금배당금" in cat)) or item.get("is_special"):
            continue
        dt = "".join(ch for ch in (item.get("stlm_dt") or "") if ch.isdigit())[:8]
        if len(dt) != 8:
            continue
        rows.setdefault(dt, []).append((item.get("stock_type", ""), safe_int(item.get("current", ""))))
    out: dict[str, int] = {}
    for dt, dps_rows in rows.items():
        common, _, _ = split_by_share_class(dps_rows)
        out[dt] = common or 0
    return out


def _months_between(a: str, b: str) -> int:
    """YYYYMMDD 두 날의 달 수 차이(b − a, 날짜는 무시) — 결산기준일(월말)끼리 쓴다."""
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[4:6]) - int(a[4:6])


def trailing_period_dps(periods: dict[str, int]) -> dict[str, Any] | None:
    """반기·분기 결산 회사의 **최근 12개월 결산기 DPS 합**. 해당하지 않으면 None. (261019)

    종전 `price_multiple_data` 는 사업보고서 요약의 `cash_dps` — 결산기가 여럿이면 **마지막 한 결산기** — 를 연 배당처럼 썼다.
    롯데리츠(반기) 배당수익률이 연 배당 기준의 절반, SK리츠(분기)는 4분의 1로 나갔다(10-19 운영 실측 3.01%·1.24%).

    규칙: 가장 늦은 결산기준일 L 에서 거꾸로 결산 주기(마지막 두 결산기 사이 달 수 — 3 또는 6)마다 결산기가 빠짐없이 있어
    12개월을 정확히 채울 때만(분기 4개·반기 2개) 그 합을 낸다. **창 첫 결산기의 앞 결산기까지** 같은 주기여야 한다 — 결산기준일만으로는
    그 결산기가 몇 달짜리인지 모르므로, 앞 결산기와의 간격으로 확인한다. 결산월을 바꾼 해(6월 결산 12개월 사업보고서 + 7~12월 6개월 이행기)처럼
    주기가 고르지 않거나 확인할 앞 결산기가 없으면 None — 호출부는 종전 값을 쓴다(한 해 반치를 연 배당으로 만들지 않는다).
    반환: {"dps": 합, "periods": [(결산기준일, DPS) …] 오름차순, "months": 주기}."""
    dates = sorted(periods)
    if len(dates) < 2:
        return None
    cadence = _months_between(dates[-2], dates[-1])
    if cadence not in (3, 6):
        return None
    need = 12 // cadence
    if len(dates) < need + 1:
        return None
    chain = dates[-(need + 1):]                 # 창(need 개) + 그 앞 결산기 하나 — 간격이 모두 주기여야 한다
    if any(_months_between(x, y) != cadence for x, y in zip(chain, chain[1:])):
        return None
    window = chain[1:]
    return {"dps": sum(periods[d] for d in window), "periods": [(d, periods[d]) for d in window], "months": cadence,
            "prior": (chain[0], periods[chain[0]])}


def period_cash_meta(items: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """alotMatter 행 → `{결산기준일 YYYYMMDD: {"total_mil": 현금배당금총액(백만원, 없으면 0), "rcept_dt": 사업보고서 접수일 YYYYMMDD 또는 None}}`.

    DPS 를 지금 주가와 같은 주식 기준으로 맞출 때(`align_dps_to_price`) 쓴다 — 접수일 뒤의 분할·병합은 그 보고서 DPS 에 반영됐을 수 없고,
    총액 ÷ DPS(배당받은 주식 수)는 DPS 가 이벤트 앞뒤 어느 주식 수 기준인지 알려 준다. (261019)"""
    out: dict[str, dict[str, Any]] = {}
    for item in items or []:
        dt = "".join(ch for ch in (item.get("stlm_dt") or "") if ch.isdigit())[:8]
        if len(dt) != 8:
            continue
        m = out.setdefault(dt, {"total_mil": 0, "rcept_dt": None})
        rn = str(item.get("rcept_no") or "")
        if len(rn) >= 8 and rn[:8].isdigit() and (m["rcept_dt"] is None or rn[:8] > m["rcept_dt"]):
            m["rcept_dt"] = rn[:8]
        if "현금배당금총액" in (item.get("category") or ""):
            v = safe_int(item.get("current", ""))
            if v:
                m["total_mil"] = v
    return out


#: 한 행의 당기·전기·전전기 칸 이름과 「몇 번째 앞 결산기인가」(반기·분기 결산 회사는 연 단위가 아니라 결산기 단위로 앞선다).
_PERIOD_COLUMNS = (("current", 0), ("previous", 1), ("before_previous", 2))


def _shift_period_end(d8: str, months: int) -> str:
    """결산기준일 `YYYYMMDD` 를 `months` 개월(음수 = 과거) 옮긴 **달의 말일** `YYYYMMDD`."""
    idx = int(d8[:4]) * 12 + int(d8[4:6]) - 1 + months
    y, m = divmod(idx, 12)
    m += 1
    return f"{y:04d}{m:02d}{calendar.monthrange(y, m)[1]:02d}"


def _iso8(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"


def _column_cell(rows: list[dict[str, Any]], col: str) -> dict[str, Any]:
    """alotMatter 행(한 결산기분)의 한 칸(`current`/`previous`/`before_previous`)에서 읽은 값 한 묶음.

    주당값은 기말 요약(`build_dividend_summary`)과 **같은 규칙**(`split_by_share_class`)으로 종류를 가른다 —
    「우선주」 글자 없는 종류주식(1종 종류주식·종류주 …)이 보통주를 덮지 않게. 빈 행(`-`→0)은 버킷을 덮지 않는다."""
    payout: float | None = None
    total_amount = 0
    net_income = 0
    has_face = False                 # 액면가 = 그 칸의 기간에 회사가 있었다는 신호
    explicit = False                 # 배당 칸에 `-` 가 아닌 값(`0` 포함)이 적혔다 = 그 결산기에 배당 사항이 보고됐다
    dps_rows: list[tuple] = []
    yield_rows: list[tuple] = []
    for item in rows:
        cat = item.get("category", "")
        sknd = item.get("stock_type", "")
        val_raw = item.get(col, "")
        if "주당액면가액" in cat and safe_int(val_raw) > 0:
            has_face = True
        if ("주당 현금배당금" in cat or "현금배당금총액" in cat) and str(val_raw or "").strip() not in ("", "-", "－", "N/A", "n/a"):
            explicit = True
        if "주당 현금배당금" in cat:
            dps_rows.append((sknd, safe_int(val_raw)))
        elif "현금배당금총액" in cat:
            total_amount = safe_int(val_raw)
        elif "현금배당성향" in cat:
            v = safe_float(val_raw)
            if v > 0 and (payout is None or "연결" in cat):
                payout = v
        elif "현금배당수익률" in cat:
            yield_rows.append((sknd, safe_float(val_raw)))
        elif "연결" in cat and "당기순이익" in cat:
            net_income = safe_int(val_raw)
    common, other, pref_label = split_by_share_class(dps_rows)
    yld, yld_pref, _ = split_by_share_class(yield_rows)
    return {"dps": common or 0, "dps_pref": other or 0, "pref_label": pref_label, "total_mil": total_amount, "payout": payout,
            "yield": yld, "yield_pref": yld_pref, "ni": net_income, "face": has_face, "explicit": explicit}


def _cell_exists(cell: dict[str, Any]) -> bool:
    """칸 전체가 비었으면(보고서 범위 밖/회사 미존재) 없는 기간이다. 회사가 있었는데(액면가/순이익 있음) 배당만 0 이면 무배당 — 있는 기간."""
    return bool(cell["face"] or cell["ni"] != 0 or cell["dps"] > 0 or cell["total_mil"] > 0 or cell["payout"] is not None)


def _period_reported(cell: dict[str, Any]) -> bool:
    """결산기 단위 열에서 그 결산기가 **있었는가** — 액면가만으로는 모자란다(앞 결산기 열이 상장 전인데 액면가 칸만 채워진 서식이 있다 — 신한글로벌액티브리츠 2024-02).
    배당 칸에 `0` 이라도 적혔거나, 값이 있거나, 순이익이 있으면 있던 결산기다. (결산기가 하나인 응답의 연 단위 열은 종전대로 `_cell_exists`.)"""
    return bool(cell["explicit"] or cell["dps"] > 0 or cell["total_mil"] > 0 or cell["payout"] is not None or cell["ni"] != 0)


def settlement_periods(items: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """결산기가 둘 이상 섞인 alotMatter 응답(반기·분기 결산 리츠 등) → **결산기별 값**. 결산기가 하나면 None. (261021)

    반기·분기 결산 회사는 사업연도 하나에 사업보고서가 결산기마다 따로 나온다 — 롯데리츠 FY2025 = 2025-06-30 행(제13기) · 2025-12-31 행(제14기).
    🔴 **한 행의 당기·전기·전전기는 연 단위가 아니라 결산기 단위다**: 2025-12-31 행 = 123(2025-12) · 117(2025-06) · 112(2024-12), 2025-06-30 행 =
    117 · 112 · 103(2024-06) — 연속한 결산기다(실측 롯데리츠 등 95개 (회사, 사업연도) 묶음에서 앞 행의 당기 = 뒤 행의 전기가 어긋난 곳 0). 종전
    다년 칸은 이 열을 「한 해 앞」으로 읽어 FY2024 = 2025-06 결산기 117원 · FY2023 = 2024-12 결산기 112원으로 한 결산기씩 밀렸다.

    행들의 결산기준일 간격이 모두 같고 3·6개월이면(`regular`) 열을 결산기 단위로 읽는다 — 같은 결산기가 여러 행에 있으면 **그 결산기 자신의 행(당기)** 이,
    없으면 가장 가까운 뒤 보고서의 열이 이긴다. 간격이 고르지 않으면(결산월 변경 이행기: 한국주철관 2020 03→12, 체시스 2023 06→12) 열이 몇 개월 앞인지
    알 수 없어 행마다 **자기 당기만** 쓰고, 가장 앞 행만 종전처럼 연 단위 전기·전전기를 쓴다.
    반환: `{"months": 주기|None, "regular": bool, "periods": {결산기말일: 칸}, "face_only": {…}, "dates": [결산기준일…], "covered": (처음, 끝)|None}`."""
    by: dict[str, list[dict[str, Any]]] = {}
    for it in items or []:
        d = settlement_digits(it)
        if d:
            by.setdefault(d, []).append(it)
    if len(by) < 2:
        return None
    dates = sorted(by)
    gaps = {_months_between(a, b) for a, b in zip(dates, dates[1:])}
    months = next(iter(gaps)) if len(gaps) == 1 else None
    regular = months in (3, 6)
    periods: dict[str, dict[str, Any]] = {}
    face_only: dict[str, dict[str, Any]] = {}      # 액면가만 있는 결산기 — 그 해에 보고된 결산기가 하나도 없을 때만 「무배당 해」로 쓴다

    def put(day: str, cell: dict[str, Any], k: int, src: str, col: str) -> None:
        keep = _period_reported(cell) if regular else _cell_exists(cell)
        if not keep:
            if regular and cell["face"]:
                face_only.setdefault(day, {**cell, "stlm": day, "k": k, "source_stlm": src, "source_column": col, "rcept_no": ""})
            return
        cur = periods.get(day)
        if cur is None or k < cur["k"]:
            rc = next((str(r.get("rcept_no") or "") for r in by[src] if r.get("rcept_no")), "")
            periods[day] = {**cell, "stlm": day, "k": k, "source_stlm": src, "source_column": col, "rcept_no": rc}

    if regular:
        for src in dates:
            for col, k in _PERIOD_COLUMNS:
                put(_shift_period_end(src, -k * months), _column_cell(by[src], col), k, src, col)
        covered = (_shift_period_end(dates[0], -2 * months), _shift_period_end(dates[-1], 0))
    else:
        for src in dates:
            put(_shift_period_end(src, 0), _column_cell(by[src], "current"), 0, src, "current")
        first = dates[0]
        put(_shift_period_end(first, -12), _column_cell(by[first], "previous"), 1, first, "previous")
        put(_shift_period_end(first, -24), _column_cell(by[first], "before_previous"), 2, first, "before_previous")
        covered = None
    return {"months": months if regular else None, "regular": regular, "periods": periods, "face_only": face_only,
            "dates": dates, "covered": covered}


def _fy_settlement_summary(fy: int, plist: list[dict[str, Any]], end_month: int, months: int | None, regular: bool) -> dict[str, Any]:
    """사업연도 = 그 해(결산기준일의 해)에 끝난 결산기들의 합. 필드는 단일 결산기 다년 칸(`_alot_multiyear_summaries`)과 같다 + 결산기 목록."""
    plist = sorted(plist, key=lambda p: p["stlm"])
    dps = sum(p["dps"] for p in plist)
    pref = sum(p["dps_pref"] for p in plist)
    total = sum(p["total_mil"] for p in plist)
    ni = sum(p["ni"] for p in plist)
    labels = [p["pref_label"] for p in plist if p["pref_label"]]

    def summed(key: str) -> float | None:
        # 결산기마다 시가배당률 — 그 결산기 DPS 가 0 이면 0 으로 센다. 하나라도 값이 없으면(공시가 그 칸을 비웠다) 합을 만들지 않는다.
        vals = []
        for p in plist:
            v = p[key]
            if v is None:
                if p["dps"] > 0 and key == "yield":
                    return None
                v = 0.0
            vals.append(v)
        return round(sum(vals), 2) if any(vals) else None

    payout = None
    if any(p["payout"] is not None for p in plist) and ni > 0 and all(p["ni"] != 0 for p in plist):
        payout = round(total / ni * 100, 2)         # 결산기별 성향은 더할 수 없다 — 배당총액 합 ÷ 순이익 합
    fiscal = _fiscal_period_fields(fy, end_month)
    return {
        "period": f"{fy} 사업보고서(기말)",
        "stlm_dt": _iso8(plist[-1]["stlm"]),
        **fiscal,
        "cash_dps": dps,
        "cash_dps_preferred": pref,
        "cash_dps_preferred_label": labels[-1] if labels else "",
        "stock_dps": 0,
        "special_dps": 0,
        "total_dps": dps,
        "total_amount_mil": total,
        "payout_ratio_dart": payout,
        "yield_dart": summed("yield"),
        "yield_preferred_dart": summed("yield_pref") if pref else None,
        "net_income_consolidated_mil": ni,
        "source": "alotMatter_multiyear",
        "dps_basis": "sum_of_settlement_periods" if regular else "sum_of_settlement_periods_irregular",
        "settlement_months": months,
        "settlement_periods": [
            {"stlm_dt": _iso8(p["stlm"]), "dps_krw": p["dps"], "total_amount_mil": p["total_mil"], "yield_pct": p["yield"],
             "source_column": p["source_column"], "rcept_no": p["rcept_no"]}
            for p in plist
        ],
    }


def _settlement_year_summaries(plan: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """`settlement_periods` 결과 → `{사업연도: 그 해 결산기 합 요약}`. 사업연도 = 결산기준일의 해, 결산월 = **가장 늦은 결산기**의 달.

    규칙적인 주기에서는 사업연도의 결산기가 모두 열 범위 안에 있을 때만 만든다 — 범위 밖(예: 응답이 2024-06 까지만 거슬러 올라가는데 FY2023)이면
    한 결산기만 보고 연 DPS 를 지어내지 않고 건너뛴다(호출부가 결정공시 합산으로 채운다). 범위 안에서 칸이 빈 결산기(상장 전)는 없는 결산기로 센다."""
    dates, months, regular = plan["dates"], plan["months"], plan["regular"]
    end_month = int(dates[-1][4:6])
    by_year: dict[int, list[dict[str, Any]]] = {}
    for day, cell in plan["periods"].items():
        by_year.setdefault(int(day[:4]), []).append(cell)
    for day, cell in (plan.get("face_only") or {}).items():       # 보고된 결산기가 없는 해 = 회사는 있었는데 배당 사항이 전부 빈 해(무배당) — 0 으로 둔다
        if int(day[:4]) not in by_year:
            by_year.setdefault(int(day[:4]), []).append(cell)
    out: dict[int, dict[str, Any]] = {}
    for fy, plist in by_year.items():
        if regular:
            lo, hi = plan["covered"]
            expected = [f"{fy}{m:02d}{calendar.monthrange(fy, m)[1]:02d}" for m in range(1, 13) if (m - end_month) % months == 0]
            if not all(lo <= d <= hi for d in expected):
                continue
        out[fy] = _fy_settlement_summary(fy, plist, end_month, months, regular)
    return out


#: DPS 를 지금 주가의 주식 기준으로 맞추는 이벤트 — `price_multiple_data.ADJ_EVENT_SQL` 과 같은 조건(확정 라벨의 분할·병합·무상증자·주식배당).
#: 주가와 주식 수가 서로 상쇄하는 이벤트라, 그 앞에 정한 DPS 는 계수만큼 바꿔야 지금 주가와 견줄 수 있다.
DPS_SHARE_EVENT_TYPES = ("split", "merge", "bonus", "stock_div")
#: 그 밖의 기준가 조정(라벨 없음·감자 등)은 DPS 를 바꾸지 않고, 이 범위를 벗어날 만큼 크면 안내만 한다
#: (리츠 대규모 배당락의 기준가 조정 — 10-19 운영 코람코더원리츠 2026-08-28 10,930원 → 2,290원, 계수 0.21).
PRICE_EVENT_LO, PRICE_EVENT_HI = 0.8, 1.25
#: 확정 라벨이 없는 조정을 분할·병합·무상증자(주가와 주식 수가 상쇄)로 볼 기준 — 상장주식 수 배율 r 이 계수 f 의 역수에 가깝고
#: (f × r = 1 ± 2%) 주식 수가 실제로 바뀌었을 때(|r − 1| ≥ 3%). 라벨 원천(v2·DART 공시 장부)이 2026-06·07 에 멎어 그 뒤 이벤트는
#: 모두 「unlabeled」라(`scripts/adj_factor_v3.py`), 확정 라벨만 보면 7월 뒤 분할·병합·무상증자를 하나도 못 본다. (261019 p1c)
SHARE_MATCH_TOL, SHARE_MOVE_MIN = 0.02, 0.03


def share_ratio_for(adj_factor: float, pre: float | None, posts: list[float] | None) -> float | None:
    """이벤트 앞 상장주식 수 `pre` 와 이벤트 뒤 상장주식 수 후보들(`posts` — 날짜 순) 가운데 **계수의 역수에 가장 가까운** 배율. 없으면 None.

    분할·병합은 그날 주식 수가 바뀌지만 무상증자·주식배당 신주는 권리락(기준가 조정일) 뒤 3~5주에 상장한다(10-19 운영 실측 17~33일 —
    엠앤씨솔루션 06-26 → 07-29, 가온전선 06-30 → 07-23, 남성 07-21 → 08-07). 이벤트 뒤 첫 주 하나만 보면 무상증자는 늘 「주식 수 그대로」라
    대규모 배당락처럼 보였다. 판정(맞는지)은 `align_dps_to_price` 가 `SHARE_MATCH_TOL`·`SHARE_MOVE_MIN` 으로 한다. (261019 p1c)"""
    try:
        f = float(adj_factor)
        pre = float(pre) if pre else None
    except (TypeError, ValueError):
        return None
    cands = [float(p) / pre for p in (posts or []) if pre and p and float(p) > 0]
    if not f or f <= 0 or not cands:
        return None
    return min(cands, key=lambda r: abs(math.log(f * r)))


def _shares_match(f: float, r: float | None) -> bool:
    return bool(r) and abs(r - 1) >= SHARE_MOVE_MIN and abs(f * r - 1) <= SHARE_MATCH_TOL


def _num_out(v: float) -> float | int:
    """DPS 출력값 — 정수면 int, 아니면 소수 둘째 자리(1:3 분할 1,000원 → 333.33원)."""
    r = round(v, 2)
    return int(r) if r == int(r) else r


def align_dps_to_price(periods: list[tuple[str, float]], meta: dict[str, dict[str, Any]], events: list[tuple] | None,
                       shares_fy: float | None, price_after: str | None = None,
                       share_ratios: dict[str, float] | None = None) -> dict[str, Any]:
    """결산기 DPS 를 **지금 주가와 같은 주식 기준**으로 맞춘다 — 배당수익률 = DPS ÷ 지금 주가. (261019)

    종전엔 사업보고서 DPS 를 그대로 나눴다. 사업연도가 끝난 뒤 액면분할·무상증자를 하면 DPS 는 옛 주식 기준, 주가는 새 주식 기준이라
    배당수익률이 분할 비율만큼 부풀었다(10-19 운영: INVENI 015360 1:5 분할 38.46% — 맞는 값 7.69%, 미원화학 134380 1:10 42.06% — 4.21%.
    병합은 반대로 줄어든다). 배수(PER·PBR)는 시총 기반이라 이 문제가 없다.

    periods: `[(결산기준일 YYYYMMDD, DPS)]`. events: `krx_adj_events` 행 `(event_dd, adj_factor, event_type, label_confidence, prev_close, base_price)`.
    결산기준일 뒤의 **확정 라벨 분할·병합·무상증자·주식배당**만 계수를 곱한다. 확정 라벨이 없는 조정도 상장주식 수가 그 계수의
    역수만큼 바뀌었으면(`share_ratios` — 이벤트 앞뒤 상장주식 수 배율(`share_ratio_for`), 계수 × 배율이 1 ± 2% 이고 주식 수가 3% 넘게
    바뀜) 주가와 주식 수가 상쇄하는 조정으로 보고 곱한다(라벨 원천이 멎었다 — 10-19 운영 영화금속 012280 2026-08-28 5:1 병합·
    대교 019680 2:1 병합은 unlabeled, 엠앤씨솔루션 484870 2026-06-26 무상증자 1:2 는 DART 공시 라벨 「dart」). 「excluded_…」 라벨
    (시장 이전·호가단위 맞춤)은 기업 행위가 아니라 빼고 본다.
      · 사업보고서 접수일 뒤의 이벤트 — 그 DPS 에 반영됐을 수 없다 → 곱한다.
      · 결산기준일과 접수일 사이의 이벤트 — 배당 기준일이 이벤트 뒤면 DPS 가 이미 새 주식 기준일 수 있다. 배당받은 주식 수(총액 ÷ DPS)가
        사업연도 말 유통주식 수(`shares_fy`)에 가까우면 옛 기준(곱한다), 이벤트 뒤 주식 수에 가까우면 새 기준(그대로). 둘 다 없으면 그대로 두고
        `undetermined` 로 알린다.
    그 밖의 기준가 조정(라벨 없음·감자 등)이 첫 결산기준일(`price_after` 를 주면 그날) 뒤에 크게(계수 0.8 이하·1.25 이상) 있으면
    `price_events` 로 알린다 — DPS 는 그대로다.
    반환: `{"periods": [(결산기준일, 맞춘 DPS)], "adjusted": [...], "undetermined": [...], "price_events": [...]}`."""
    evs = []
    for row in events or []:
        dd, f, et, lab = row[0], row[1], row[2], row[3]
        try:
            f = float(f) if f is not None else None
        except (TypeError, ValueError):
            f = None
        if not dd or not f or f <= 0 or str(lab or "").startswith("excluded"):
            continue
        r = (share_ratios or {}).get(str(dd))
        evs.append({"event_dd": str(dd), "adj_factor": f, "event_type": et, "label": lab,
                    "prev_close": row[4] if len(row) > 4 else None, "base_price": row[5] if len(row) > 5 else None,
                    "shares_match": _shares_match(f, r), "shares_ratio": r})

    def share_event(e: dict[str, Any]) -> bool:
        return (e["event_type"] in DPS_SHARE_EVENT_TYPES and e["label"] == "confirmed") or e["shares_match"]

    def prod(es: list[dict[str, Any]]) -> float:
        f = 1.0
        for e in es:
            f *= e["adj_factor"]
        return f

    def ev_out(es: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"event_dd": f"{e['event_dd'][:4]}-{e['event_dd'][4:6]}-{e['event_dd'][6:8]}", "event_type": e["event_type"],
                 "adj_factor": round(e["adj_factor"], 6),
                 **({"basis": "listed_shares_ratio", "shares_ratio": round(e["shares_ratio"], 4)}
                    if e["shares_match"] and not (e["event_type"] in DPS_SHARE_EVENT_TYPES and e["label"] == "confirmed") else {})}
                for e in es]

    out: list[tuple[str, float]] = []
    adjusted: list[dict[str, Any]] = []
    undetermined: list[dict[str, Any]] = []
    for d, v in periods:
        conf = [e for e in evs if e["event_dd"] > d and share_event(e)]
        if not conf or not v:
            out.append((d, v))
            continue
        m = meta.get(d) or {}
        rdt = m.get("rcept_dt")
        after = [e for e in conf if rdt and e["event_dd"] > rdt]
        between = [e for e in conf if e not in after]
        f, used, basis = prod(after), list(after), "filed_before_event" if after else None
        if between:
            fb = prod(between)
            implied = (m.get("total_mil") or 0) * 1_000_000 / v if m.get("total_mil") else None
            if implied and shares_fy:
                r = implied / shares_fy
                if abs(math.log(r)) <= abs(math.log(r * fb)):   # 배당받은 주식 수가 사업연도 말 주식 수에 가깝다 = 옛 주식 기준
                    f *= fb
                    used += between
                    basis = "dividend_shares_pre_event"
                else:
                    basis = basis or "dividend_shares_post_event"
            else:
                undetermined.append({"stlm_dt": f"{d[:4]}-{d[4:6]}-{d[6:]}", "dps_krw": _num_out(v), "events": ev_out(between)})
        if f != 1.0:
            nv = _num_out(v * f)
            adjusted.append({"stlm_dt": f"{d[:4]}-{d[4:6]}-{d[6:]}", "dps_reported_krw": _num_out(v), "factor": round(f, 6),
                             "dps_krw": nv, "basis": basis, "events": ev_out(used)})
            out.append((d, nv))
        else:
            out.append((d, v))
    first = price_after or min((d for d, _ in periods), default=None)
    price_events = []
    if first:
        for e in evs:
            if e["event_dd"] > first and not share_event(e) and not (PRICE_EVENT_LO < e["adj_factor"] < PRICE_EVENT_HI):
                price_events.append({**ev_out([e])[0], "prev_close": e["prev_close"], "base_price": e["base_price"],
                                     **({"shares_ratio": round(e["shares_ratio"], 4)} if e["shares_ratio"] else {})})
    return {"periods": out, "adjusted": adjusted, "undetermined": undetermined, "price_events": price_events}


async def _current_dps_share_basis(ticker: str, corp_code: str, summary: dict[str, Any],
                                   year: int | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    """현재가 기준 배당수익률의 DPS 를 지금 주식 기준으로(261019 p1b) — `price_multiple_data` 와 같은 `align_dps_to_price`.
    반환: (바꿨으면 그 결산기 항목, 경고 문장들). 이벤트가 없으면 (None, []) — 읽기 한 번.
    결산기준일~접수일 사이 이벤트는 배당받은 주식 수(총액 ÷ DPS)를 사업연도 말 유통주식 수와 견줘야 해서, 그런 회사(드묾)에서만
    주식 총수를 한 번 더 읽는다(DART 1콜 — 배당 사항을 읽은 사업연도 `year`, 없으면 결산기준일의 해). 못 읽으면 그대로 두고 경고한다.
    반기·분기 결산 회사(`summary["settlement_periods"]`, 261021)는 사업연도 합 DPS 의 **결산기마다** 따로 맞춘 뒤 더한다 — 결산기 사이에 낀
    이벤트는 앞 결산기에만 곱해야 한다. 이때 반환 항목은 합산 한 줄(`dps_reported_krw`·`dps_krw`·`factor`·`events`) + 결산기별 `periods`."""
    from open_proxy_mcp.services.price_multiple_data import _dps_events, _shares_outstanding
    dps = summary.get("cash_dps")
    sp = summary.get("settlement_periods") if summary.get("dps_basis") == "sum_of_settlement_periods" else None
    meta = period_cash_meta(summary.get("items"))
    if sp:
        chain = [(p["stlm_dt"].replace("-", ""), p["dps_krw"]) for p in sp]
        for p in sp:                                    # 열(전기·전전기)에서 온 결산기는 그 열을 낸 보고서의 접수일·총액으로
            d = p["stlm_dt"].replace("-", "")
            if d not in meta:
                meta[d] = {"total_mil": p.get("total_amount_mil") or 0, "rcept_dt": (p.get("rcept_no") or "")[:8] or None}
        st = chain[0][0]
    else:
        per = period_dps(summary.get("items"))
        st = max(per) if per else "".join(ch for ch in (summary.get("stlm_dt") or "") if ch.isdigit())[:8]
        chain = [(st, dps)]
    if not dps or len(st) != 8:
        return None, []
    ev, ratios = await _dps_events(ticker, st)
    if not ev:
        return None, []
    al = align_dps_to_price(chain, meta, ev, None, share_ratios=ratios)
    if al["undetermined"]:
        try:
            sh = await _shares_outstanding(get_dart_client(), corp_code, int(year or st[:4]))
        except Exception:  # noqa: BLE001 — 보조 읽기: 실패하면 확인 못 함 경고
            sh = {}
        if (sh or {}).get("total"):
            al = align_dps_to_price(chain, meta, ev, sh["total"], share_ratios=ratios)
    warns = []
    for u in al["undetermined"]:
        evs = " · ".join(f"{e['event_dd']} 계수 {e['adj_factor']:g}" for e in u["events"])
        warns.append(f"결산기준일 {u['stlm_dt']} 뒤 주식 분할·병합({evs}) — DPS 가 그 앞뒤 어느 주식 수 기준인지 확인하지 못해 "
                     "현재가 기준 배당수익률에 그대로 썼다. 옛 주식 기준이면 계수만큼 어긋난다.")
    if not al["adjusted"]:
        return None, warns
    if len(chain) == 1:
        return al["adjusted"][0], warns
    aligned = _num_out(sum(v for _, v in al["periods"]))
    seen: set[str] = set()
    events = [e for a in al["adjusted"] for e in a["events"] if not (e["event_dd"] in seen or seen.add(e["event_dd"]))]
    return {"dps_reported_krw": dps, "factor": round(aligned / dps, 6), "dps_krw": aligned, "events": events,
            "periods": al["adjusted"]}, warns


def _year_sum_summary(summary: dict[str, Any], year_sum: dict[str, Any] | None) -> tuple[dict[str, Any], str | None]:
    """반기·분기 결산 회사의 요약(가장 늦은 결산기 한 통)을 **사업연도 합**으로 바꾼 새 dict 와 알림 문장. 해당이 없으면 (그대로, None). (261021)

    사업보고서 `alotMatter` 한 통의 주당 배당금·총액은 결산기 하나(반기 결산이면 6개월)분이다 — 요약의 「연간 DPS」로 그대로 내면 롯데리츠 FY2025 가
    240원이 아니라 123원이다. 규칙적인 주기에서 그 해 결산기가 모두 열 범위 안에 있을 때만(`_alot_multiyear_summaries`) 바꾼다. 가장 늦은 결산기의 값은
    `latest_period` 에 남긴다. 결산기 길이가 고르지 않은 응답(결산월 변경 이행기)은 합을 헤드라인으로 쓰지 않는다 — 12개월이 아닐 수 있다."""
    if not summary or not year_sum or year_sum.get("dps_basis") != "sum_of_settlement_periods" or not year_sum.get("cash_dps"):
        return summary, None
    periods = year_sum.get("settlement_periods") or []
    out = {**summary}
    out["latest_period"] = {"stlm_dt": summary.get("stlm_dt"), "cash_dps": summary.get("cash_dps"),
                            "total_amount_mil": summary.get("total_amount_mil")}
    for key in ("cash_dps", "total_dps", "cash_dps_preferred", "total_amount_mil", "payout_ratio_dart", "yield_dart",
                "yield_preferred_dart", "net_income_consolidated_mil", "dps_basis", "settlement_months", "settlement_periods"):
        out[key] = year_sum[key]
    cadence = {3: "분기", 6: "반기"}.get(year_sum.get("settlement_months"), "")
    parts = " + ".join(f"{p['stlm_dt']} {p['dps_krw']:,}원" for p in periods)
    note = (f"{cadence} 결산 회사 — FY{year_sum['fiscal_year']} 배당은 결산기 {len(periods)}개의 합이다: {parts} = {year_sum['cash_dps']:,}원 "
            f"(배당총액 {year_sum['total_amount_mil']:,}백만원). 사업보고서 `alotMatter` 한 통의 주당 배당금은 결산기 하나분이라 "
            "그것만 연 배당으로 읽으면 어긋난다.")
    return out, note


def dps_unevenness(chain: list[tuple[str, float]], ratio: float = 3.0) -> dict[str, Any] | None:
    """반기·분기 결산 DPS 가 결산기마다 크게 다른가 — 최근 12개월 창과 그 앞 결산기 하나(`chain`)에서. 아니면 None. (261019)

    리츠는 자산을 팔면 그 이익을 그 결산기에 배당한다(10-19 운영 NH프라임리츠 2025-11 625원 · 2026-05 837원, 그 앞 2025-05 126원 —
    DART 원문·이사회 결의 그대로다). 그런 결산기가 창에 들면 12개월 합 배당수익률(39.57%)이 앞으로 이어질 수준이 아니다. 거꾸로 배당을
    줄이거나 멈춘 결산기가 들어도 같다. 값은 바꾸지 않고 사실만 낸다 — **창 안** 가장 큰 결산기가 앞 결산기까지 넣은 가장 작은(양수) 결산기의
    `ratio` 배 이상이거나, 창의 가장 늦은 결산기가 무배당인데 다른 결산기에는 배당이 있을 때.
    가장 작은 쪽은 앞 결산기까지 본다 — NH프라임리츠처럼 창의 두 결산기가 모두 크면 평소 수준(126원)은 앞 결산기만 안다. 가장 큰 쪽은 창 안에서만
    본다(261019 p1c) — 큰 배당이 창을 벗어나 앞 결산기 자리로 가면 12개월 합은 이미 평소 수준인데도 반년 동안 「일회성이 섞였다」고
    잘못 알렸다(운영 적재분 이지스밸류플러스리츠 2024-08 612원 → 창 173·172원).
    반환: `{"max": {...}, "min": {...}, "ratio": 배수 | None, "latest_zero": bool}`."""
    pos = [(d, v) for d, v in chain if v and v > 0]
    if len(pos) < 1:
        return None
    win = [(d, v) for d, v in chain[1:] if v and v > 0]
    hi = max(win or pos, key=lambda x: x[1])
    lo = min(pos, key=lambda x: x[1])
    latest_zero = bool(chain) and not chain[-1][1] and len(pos) >= 1
    big = bool(win) and len(pos) >= 2 and hi[1] >= ratio * lo[1]
    if not (big or latest_zero):
        return None
    fmt = lambda x: {"stlm_dt": f"{x[0][:4]}-{x[0][4:6]}-{x[0][6:]}", "dps_krw": _num_out(x[1])}
    return {"max": fmt(hi), "min": fmt(lo), "ratio": round(hi[1] / lo[1], 1) if big else None, "latest_zero": latest_zero}


def _alot_multiyear_summaries(latest_summary: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    """최신 사업보고서 alotMatter 1회 응답의 당기/전기/전전기 컬럼으로
    최근 3개 사업연도 요약을 구성한다.

    연도별 alotMatter 개별 호출은 (1) 특정 연도 DPS=0 반환 (2) 비면 자회사·정정
    공시 합산 fallback 유발 등으로 불안정하다. 반면 최신 보고서의 다년 컬럼
    (current/previous/before_previous)은 단일 출처·동일 기준이라 권위 있다.
    이 값을 history 연간 DPS/배당성향/수익률의 source of truth로 쓴다.

    🔴 결산기가 둘 이상 섞인 응답(반기·분기 결산 리츠)은 열이 연 단위가 아니라 결산기 단위다 — `settlement_periods` 로 결산기별 값을
    만들고 **사업연도 = 그 해 결산기 합**으로 낸다(261021: 롯데리츠 FY2025 123 → 240 · FY2024 117 → 215, FY2023 은 응답 열 범위 밖이라 건너뜀).
    결산월은 가장 늦은 결산기준일로 정한다. 결산기가 하나인 응답은 종전 그대로다.
    """
    if not latest_summary:
        return {}
    items = latest_summary.get("items") or []
    if not items:
        return {}
    stlm = (latest_summary.get("stlm_dt") or "").strip()
    digits = "".join(ch for ch in stlm if ch.isdigit())
    if len(digits) < 4:
        return {}
    plan = settlement_periods(items)
    if plan:
        return _settlement_year_summaries(plan)
    base_year = int(digits[:4])
    # 결산월을 stlm_dt에서 읽는다. 예전엔 아래에서 stlm_dt를 f"{fy}-12-31"로 박아
    # 6월 결산 회사의 사업연도 구간이 통째로 틀렸다(2026-08-28 U 지적 B-6).
    end_month = _fiscal_end_month(stlm)
    out: dict[int, dict[str, Any]] = {}
    for col, offset in (("current", 0), ("previous", -1), ("before_previous", -2)):   # 컬럼 → 사업연도 offset (당기=base, 전기=-1, 전전기=-2)
        fy = base_year + offset
        cell = _column_cell(items, col)
        # 컬럼 전체가 비어 있으면(보고서 범위 밖/회사 미존재) 스킵 → fallback 위임.
        # 회사가 존재했는데(액면가/순이익 있음) 배당만 0이면 = 무배당이므로 0-summary로
        # 유지한다 — pending_annual 제거 후 history 윈도우에서 무배당 연도가 빠지지 않게.
        if not _cell_exists(cell):
            continue
        fiscal = _fiscal_period_fields(fy, end_month)
        out[fy] = {
            "period": f"{fy} 사업보고서(기말)",
            "stlm_dt": fiscal["period_end"] or f"{fy}-12-31",
            **fiscal,
            "cash_dps": cell["dps"],
            "cash_dps_preferred": cell["dps_pref"],
            "cash_dps_preferred_label": cell["pref_label"],
            "stock_dps": 0,
            "special_dps": 0,
            "total_dps": cell["dps"],
            "total_amount_mil": cell["total_mil"],
            "payout_ratio_dart": cell["payout"],
            "yield_dart": cell["yield"],
            "yield_preferred_dart": cell["yield_pref"],
            "net_income_consolidated_mil": cell["ni"],
            "source": "alotMatter_multiyear",
        }
    return out


# 최신 미확정 사업연도의 '중간배당 진행분'을 분기/반기 alotMatter 누적 컬럼에서 읽는다.
# 가장 최근 기간 우선: 3분기(11014) → 반기(11012) → 1분기(11013).
_INTERIM_REPRT: tuple[tuple[str, str], ...] = (
    ("11014", "3분기까지"),
    ("11012", "반기까지"),
    ("11013", "1분기까지"),
)


async def _interim_dividend_from_quarterly(corp_code: str, year: int, failed: list[str] | None = None) -> dict[str, Any] | None:
    """사업보고서가 배당을 아직 확정하지 않은 최신 연도의 '중간배당 진행분'을
    분기/반기 alotMatter의 당기(current) 누적 컬럼에서 읽는다.

    분기/반기 alotMatter 당기값 = 해당 기간까지 누적 배당 (현대차 3분기=Q1-Q3 합).
    사업보고서(11011)와 동일한 15행 구조라 `parse_dividend_items`로 파싱해 보통주
    주당현금배당금·총액·배당성향을 추출한다. 가장 최근 기간부터 시도해 양수 DPS가 잡히는
    첫 보고서를 반환, 없으면 None. (출처 맵 B — wiki/rules/disclosures/배당공시유형.md)
    조회가 013(보고서 없음)이 아닌 오류로 실패한 보고서는 `failed` 에 안내문을 담는다 — None 이 「중간배당 없음」이 아니라 「모름」일 수 있다.
    """
    client = get_dart_client()
    for reprt_code, period_label in _INTERIM_REPRT:
        try:
            data = await client.get_dividend_info(corp_code, str(year), reprt_code)
        except DartClientError as exc:
            bad, note = _dart_read_note(exc, empty_text="", fail_text=f"{year}년 {period_label} 배당 항목(alotMatter) 조회 실패")
            if bad and failed is not None:
                failed.append(note)
            continue
        items = parse_dividend_items(data)
        if not items:
            continue
        total_amount = 0
        payout: float | None = None
        dps_rows: list[tuple] = []
        for item in items:
            cat = item.get("category", "")
            sknd = item.get("stock_type", "")
            val_raw = item.get("current", "")
            if "주당 현금배당금" in cat:
                dps_rows.append((sknd, safe_int(val_raw)))
            elif "현금배당금총액" in cat:
                total_amount = safe_int(val_raw)
            elif "현금배당성향" in cat:
                v = safe_float(val_raw)
                if v > 0 and (payout is None or "연결" in cat):
                    payout = v
        # 보통주는 사업보고서 요약과 같은 규칙(`split_by_share_class`)으로 — 「1종 종류주식」 같은 우선주 아닌 종류 행이 보통주를 덮지 않게(DATA-EQ4).
        cash_dps = split_by_share_class(dps_rows)[0] or 0
        if cash_dps > 0:
            return {
                "interim_dps": cash_dps,
                "interim_total_mil": total_amount,
                "interim_payout_ratio": payout,
                "period": period_label,
                "reprt_code": reprt_code,
            }
    return None


def _common_cash_dps_from_items(items: list[dict[str, Any]], column: str = "current") -> int:
    """alotMatter items에서 보통주 주당현금배당금을 읽는다 (빈 행 덮어쓰기 가드 포함).

    사업보고서 요약(`build_dividend_summary`)·다년 칸(`_column_cell`)과 **같은 규칙**(`split_by_share_class`)으로 종류를 가른다 —
    「우선주」 글자 없는 종류주식 행이 보통주를 덮지 않게(DATA-EQ4)."""
    rows = [(item.get("stock_type", ""), safe_int(item.get(column, "")))
            for item in items if "주당 현금배당금" in item.get("category", "")]
    return split_by_share_class(rows)[0] or 0


async def _quarterly_dps_from_cumulative(corp_code: str, year: int, failed: list[str] | None = None) -> list[dict[str, Any]]:
    """분기/반기/사업 alotMatter의 누적 보통주 주당현금배당금을 차분해 분기별 권위 DPS를 만든다.

    Q1 = 1분기(11013) / Q2 = 반기(11012) - Q1 / Q3 = 3분기(11014) - 반기 / 결산 = 연간(11011) - 3분기.
    누락 보고서가 있으면 차분 불가한 분기는 제외. 결정공시 fiscal-year 추론(_bucket_fiscal_year)이
    전환기 경계에서 어긋날 때 권위 출처(B)로 교정하는 용도. (wiki/rules/disclosures/배당공시유형.md #2)
    013 이 아닌 오류로 못 읽은 보고서는 `failed` 에 안내문을 담는다(그 보고서를 지나는 분기는 이미 차분 불가로 빠진다).
    """
    client = get_dart_client()
    cum: dict[str, int] = {}
    for pos, reprt_code in enumerate(("11013", "11012", "11014", "11011"), start=1):
        try:
            data = await client.get_dividend_info(corp_code, str(year), reprt_code)
        except DartClientError as exc:
            bad, note = _dart_read_note(exc, empty_text="", fail_text=f"{year}년 {_CUM_REPORT_NAMES.get(pos, '사업보고서')} 배당 항목(alotMatter) 조회 실패")
            if bad and failed is not None:
                failed.append(note)
            continue
        items = parse_dividend_items(data)
        if items:
            cum[reprt_code] = _common_cash_dps_from_items(items, "current")
    out: list[dict[str, Any]] = []
    c1, c2, c3, ann = cum.get("11013"), cum.get("11012"), cum.get("11014"), cum.get("11011")
    if c1 is not None:
        out.append({"quarter": "Q1", "dps_common_krw": c1})
    if c1 is not None and c2 is not None:
        out.append({"quarter": "Q2", "dps_common_krw": c2 - c1})
    if c2 is not None and c3 is not None:
        out.append({"quarter": "Q3", "dps_common_krw": c3 - c2})
    if c3 is not None and ann is not None:
        out.append({"quarter": "결산", "dps_common_krw": ann - c3})
    return out


def _cum_full_from_items(items: list[dict[str, Any]], column: str = "current") -> dict[str, Any] | None:
    """alotMatter 한 컬럼에서 보통/우선 DPS + 배당총액(백만)을 종합 추출. **응답에 행이 하나도 없으면** None(= 없는 보고서).

    🔴 「있는 보고서」와 「없는 보고서」는 값이 아니라 **응답 모양**으로 가른다(DATA-DIV8, 조사 N9). DART 는 보고서가 없으면 013(행 없음)을
    주고, 보고서가 있으면 그 시점 누적 배당이 없어도 000 과 함께 행을 준다 — 값 칸이 전부 「-」인 행(기업은행 2025 1분기·3분기).
    예전에는 주당액면가액>0 또는 연결 당기순이익≠0 인 행이 없으면 「없음」으로 보아, 값이 「-」뿐인 있는 보고서가 합산 라벨(「3분기보고서 없음」)로 둔갑했다.
    표본 확인(2026-10-23, 2024·2025): div_quarterly 「보고서없음」 6건은 모두 013, 「무배당」 6건과 기업은행 2건은 모두 000+행.
    """
    total_mil = 0
    exists = bool(items)
    dps_rows: list[tuple] = []
    for item in items:
        cat = item.get("category", "")
        v = safe_int(item.get(column, ""))
        if "주당 현금배당금" in cat:
            dps_rows.append((item.get("stock_type", ""), v))
        elif "현금배당금총액" in cat:
            total_mil = v
    if not exists:
        return None
    # 보통주는 요약과 같은 규칙(`split_by_share_class`)으로 — 우선주 글자 없는 종류주식이 보통주를 덮지 않게(DATA-EQ4).
    # 🔴 `dps_preferred` 에는 **우선주 행만** 넣는다(종전 뜻). 우선주 아닌 종류주식(「1종 종류주식」 …)은 새 칸 `dps_class` 와 원문 이름 `dps_class_label` 로
    #    따로 싣는다 — 우선주 칸에 섞거나 우선주+종류주식이 함께 있을 때 마지막 행이 이기게 두지 않는다. 여러 줄이면 마지막 줄이 남는다(요약과 같다).
    common, other, _label = split_by_share_class(dps_rows)
    pref = klass = 0
    klass_label = ""
    if other is not None:                       # 종류 표기 행뿐인 단일 종류 회사는 보통주로 올라가 `other` 가 None 이다
        for stock_type, value in dps_rows:
            if value is None or value <= 0:
                continue
            kind = share_class(stock_type)
            if kind == "preferred":
                pref = value
            elif kind == "class":
                klass, klass_label = value, str(stock_type or "").strip()
    return {"dps_common": common or 0, "dps_preferred": pref, "dps_class": klass, "dps_class_label": klass_label, "total_mil": total_mil}


#: 누적차분 표의 이름 — 보고서 순서(1분기·반기·3분기·사업) 위치별 분기 이름과 보고서 이름.
_CUM_QUARTER_NAMES = {1: "Q1", 2: "Q2", 3: "Q3", 4: "결산"}
_CUM_REPORT_NAMES = {1: "1분기보고서", 2: "반기보고서", 3: "3분기보고서"}


async def _quarterly_full_from_cumulative(corp_code: str, year: int, failed: list[str] | None = None) -> list[dict[str, Any]]:
    """분기/반기/사업 alotMatter 누적값을 차분해 분기별 **보통+우선 DPS + 배당총액**을 만든다.

    `_quarterly_dps_from_cumulative`(보통주 DPS만)의 확장판. 결정공시 버킷팅보다 정확하고
    우선주·총액·무배당 분기(0)까지 잡는다. 최신/미완료 연도의 분기 분해에 권위 사용 (정확도 우선).
    각 row: {quarter, dps_common, dps_preferred, dps_class, dps_class_label, total_mil}. 차분 불가 분기는 제외.
    `dps_preferred` 는 우선주만, 우선주 아닌 종류주식은 `dps_class`(원문 이름 `dps_class_label`)다.
    013(보고서 없음)이 아닌 오류로 못 읽은 보고서는 `failed` 에 안내문을 담고, 그 보고서를 지나는 합산 행은 「없음」 라벨을 달지 않고 내지 않는다.
    """
    client = get_dart_client()
    cum: dict[str, dict[str, Any]] = {}
    unread: set[int] = set()
    for pos, reprt_code in enumerate(("11013", "11012", "11014", "11011"), start=1):
        try:
            data = await client.get_dividend_info(corp_code, str(year), reprt_code)
        except DartClientError as exc:
            bad, note = _dart_read_note(exc, empty_text="", fail_text=f"{year}년 {_CUM_REPORT_NAMES.get(pos, '사업보고서')} 배당 항목(alotMatter) 조회 실패")
            if bad:
                unread.add(pos)
                if failed is not None:
                    failed.append(note)
            continue
        col = _cum_full_from_items(parse_dividend_items(data), "current")
        if col is not None:
            cum[reprt_code] = col
    seq = [("Q1", "11013"), ("반기", "11012"), ("3분기", "11014"), ("연간", "11011")]
    have = [(i, cum[rc]) for i, (_lbl, rc) in enumerate(seq, start=1) if rc in cum]
    out: list[dict[str, Any]] = []
    prev = {"dps_common": 0, "dps_preferred": 0, "dps_class": 0, "dps_class_label": "", "total_mil": 0}
    prev_i = 0
    for i, cur in have:
        # 🔴 앞 보고서 행이 없으면(예: 반기보고서 없음) 이 차분은 한 분기가 아니라 **둘 이상의 분기분**이다 — 한 분기 이름을 붙이지 않고 합산이라고 적는다(B4, DATA-DIV8).
        span = [_CUM_QUARTER_NAMES[k] for k in range(prev_i + 1, i + 1)]
        row = {
            "quarter": span[0] if len(span) == 1 else "+".join(span) + " 합산(" + "·".join(_CUM_REPORT_NAMES[k] for k in range(prev_i + 1, i)) + " 없음)",
            "dps_common": cur["dps_common"] - prev["dps_common"],
            "dps_preferred": cur["dps_preferred"] - prev["dps_preferred"],
            "dps_class": cur["dps_class"] - prev["dps_class"],
            "dps_class_label": cur["dps_class_label"] or prev["dps_class_label"],
            "total_mil": cur["total_mil"] - prev["total_mil"],
        }
        if len(span) > 1:
            row.update(merged=True, span=span, missing_reports=[_CUM_REPORT_NAMES[k] for k in range(prev_i + 1, i)])
        if not unread.intersection(range(prev_i + 1, i)):
            out.append(row)
        prev, prev_i = cur, i
    return out


# 주주명부폐쇄(기준일)결정 공시 §2 의 배당기준일. 보일러플레이트("기준일을 정할 수…")는
# 날짜가 바로 안 붙어 매칭 안 됨 (whitespace만 허용).
_NOTICE_RECORD_DATE_RE = re.compile(r"기준일[\s]*(\d{4}-\d{2}-\d{2})")


async def _record_date_from_notices(notices: list[dict[str, Any]], target_year: int) -> str | None:
    """주주명부폐쇄(기준일)결정 공시(출처 D) 본문에서 **target_year 결산 배당기준일**을 추출한다.

    선배당-후결의 '확정 전' 케이스: 현금배당결정(금액)이 아직 없어도 결산 기준일은 이 공시에
    이미 설정돼 있다. 단 결산 배당기준일은 target_year 11-12월 또는 target_year+1 1-4월에
    찍히므로(전년 결산 기준일과 혼동 방지), 해당 연도 결산에 맞는 기준일만 반환.
    자회사 공시(자회사의 주요경영사항)는 모회사 기준일이 아니므로 제외.
    """
    if not notices:
        return None
    client = get_dart_client()
    for n in sorted(notices, key=lambda x: x.get("rcept_dt", ""), reverse=True):
        if "자회사" in (n.get("report_nm") or ""):
            continue
        rcept = n.get("rcept_no")
        if not rcept:
            continue
        try:
            doc = await client.get_document_cached(rcept)
        except Exception:
            continue
        m = _NOTICE_RECORD_DATE_RE.search(doc.get("text", ""))
        if not m:
            continue
        rd = m.group(1)
        y, mo = int(rd[:4]), int(rd[5:7])
        # target_year 결산 기준일: 그 해 11-12월 또는 다음 해 1-4월.
        if (y == target_year and mo >= 11) or (y == target_year + 1 and mo <= 4):
            return rd
    return None


def _decisions_summary_for_year(
    decisions: list[dict[str, Any]], year: int, end_month: int | None = None
) -> dict[str, Any]:
    """해당 연도 배당결정 공시를 합산해 summary 형식으로 반환.

    `alotMatter`가 비어 있을 때(사업보고서 미제출 또는 무배당 회사가 특별배당·분기배당
    결정만 공시한 경우) 확정된 배당 결정을 source of truth로 사용하기 위한 fallback.
    """

    year_decisions = [d for d in decisions if _bucket_fiscal_year(d, end_month) == year]
    # 정정/재공시 중복 제거 (같은 fiscal_year/분기/기준일 → 최신 1건). 자회사 공시는
    # 상위 details 단계에서 이미 제외됨.
    year_decisions = _effective_decisions(year_decisions, end_month=end_month)

    if not year_decisions:
        return {}

    cash_dps_total = sum(int(d.get("dps_common") or 0) for d in year_decisions)
    cash_dps_pref_total = sum(int(d.get("dps_preferred") or 0) for d in year_decisions)
    total_amount_mil = sum(int((d.get("total_amount") or 0)) for d in year_decisions) // 1_000_000
    # 🔴 `special_dps` 는 **비고에서 뽑아낸 특별배당분만**이다(정보용). 예전에는 특별배당이 낀
    # 결의의 주당배당금 **전액**을 더했다 — 삼성전자 FY2020이 1,578(실제 특별분)이 아니라
    # 1,932(전액)로 나왔다. 금액을 못 뽑으면 0이다. 특별배당이 있었다는 사실 자체는
    # `has_special` 이 따로 나른다.
    # 🔴 기준이 원장 경로와 다르다 — 결정공시의 「1주당 배당금」은 정기·특별분이 **합산된**
    # 한 숫자라 여기서는 `cash_dps` 에 특별분이 이미 들어 있고 `total_dps = cash_dps` 다
    # (삼성전자 FY2020: cash 1,932 · special 1,578). 원장(`alotMatter`) 경로는 특별배당이
    # 별도 행이라 `total_dps = cash + special` 로 더한다(`dividend_parser.py`). 두 경로의
    # `cash_dps` 를 나란히 놓으면 특별분만큼 어긋난다 — `source` 칸이 어느 경로인지 말한다.
    special_dps = sum(int(d.get("special_dps_krw") or 0) for d in year_decisions)

    fiscal = _fiscal_period_fields(year, end_month)
    return {
        "period": f"{year} 배당결정 공시 합산",
        "stlm_dt": fiscal["period_end"] or f"{year}-12-31",
        **fiscal,
        "cash_dps": cash_dps_total,
        "cash_dps_preferred": cash_dps_pref_total,
        "stock_dps": 0,
        "special_dps": special_dps,
        "total_dps": cash_dps_total,
        "total_amount_mil": total_amount_mil,
        "payout_ratio_dart": None,
        "yield_dart": None,
        "yield_preferred_dart": None,
        "net_income_consolidated_mil": 0,
        "decision_count": len(year_decisions),
        "source": "decisions",
    }


async def _detect_capital_reserve_reduction(
    company_query: str,
    year: int,
) -> tuple[bool, list[dict[str, Any]]]:
    """감액배당 cross-link — 자본준비금 감소 안건이 주총에 상정됐는지 확인.

    `shareholder_meeting`의 agenda_summary.titles를 가져와 키워드 매칭한다.
    무한 루프 방지를 위해 import는 함수 내부에서.

    감액배당은 시간순서: 자본준비금 감소 결의 → 이익잉여금 전입 → 배당.
    공고→결과 참조 OK, 결과→공고 금지 (data_direction 규칙 준수).
    """

    try:
        from open_proxy_mcp.services.shareholder_meeting import load_shareholder_meeting_agenda_titles
    except Exception:
        return False, []

    try:
        titles = await load_shareholder_meeting_agenda_titles(
            company_query,
            meeting_type="annual",
            year=year,
        )
    except Exception:
        return False, []

    matched: list[dict[str, Any]] = []
    for title in titles:
        if not title:
            continue
        if any(kw in title for kw in _CAPITAL_RESERVE_KEYWORDS):
            matched.append({"title": title})

    return bool(matched), matched


def _bucket_fiscal_year(item: dict[str, Any], end_month: int | None = 12) -> int | None:
    """해당 배당결정 공시를 어느 사업연도(결산 **종료**연도, `FISCAL_YEAR_BASIS`)로 집계할지 결정.

    한국 결산배당은 사업연도 말일에 귀속되지만 공시는 결산 뒤 1~3개월에 제출된다.
    또한 2024년 이후 시행된 기준일 분리형은 record_date도 결산 뒤 1~4개월로 밀릴 수 있다.
    `end_month`(결산월, `_fiscal_end_month`)를 받아 기준일(없으면 접수일)이 속한 사업연도로 묶는다 — 모르면(None) 12월 결산으로 본다. (DATA-FY1)

    규칙 (기준일 월 m, 결산월 em — 12월 결산이면 종전과 같다):
    - dividend_type == "결산배당": 기준일이 결산일(m = em)이거나 결산 뒤 4개월 안이면 **방금 끝난 사업연도**
      (12월 결산: 12월 → 그 해, 1~4월 → 전년. 3월 결산: 3월 → 그 해, 4~7월 → 그 해). 그 밖의 달은 기준일이 속한 사업연도.
      (예: 12월 결산 rcept_dt=2024-02-22 · record_date 없음 → 2023 사업연도, 3월 결산 rcept_dt=2025-05-12 → 2025 사업연도)
    - 중간배당/분기배당: record_date가 사업연도 안에 있으므로 그 기준일이 속한 사업연도
      (6월 결산 기준일 2024-12-31 → 2025 사업연도, 12월 결산 2025-06-30 → 2025)
    - record_date와 rcept_dt 모두 없으면 None (버킷 불가)
    """

    rcept_dt = (item.get("rcept_dt") or "").strip()
    record_date = (item.get("record_date") or "").strip()
    dtype = (item.get("dividend_type") or "").strip()
    em = end_month if end_month and 1 <= end_month <= 12 else 12

    def _digits(value: str) -> str:
        return "".join(ch for ch in value if ch.isdigit())

    def _containing(year: int, month: int) -> int:
        """그 달이 속한 사업연도의 종료연도 — 결산월 이전(포함)이면 같은 해, 이후면 다음 해."""
        return year if month <= em else year + 1

    if dtype == "결산배당":
        # record_date 우선 — 2024 신법 선배당-후결의 케이스 보강.
        # 기준일이 결산 뒤 1~4개월이면(분리형·12월 결산의 1~4월) 방금 끝난 사업연도의 결산배당이다.
        if record_date:
            digits = _digits(record_date)
            if len(digits) >= 6:
                year, month = int(digits[:4]), int(digits[4:6])
                if 1 <= month <= 12:
                    lag = (month - em) % 12                      # 결산월로부터 몇 달 뒤인가 (0 = 결산월 자신)
                    if lag <= 4:
                        return year if month >= em else year - 1  # 결산월 달 이후면 같은 해에 끝난 사업연도, 해를 넘겼으면 전년에 끝난 사업연도
                    # 기타 (결산 뒤 5~11개월) — 비정상이지만 기준일이 속한 사업연도 사용
                    return _containing(year, month)
        if rcept_dt and len(rcept_dt) >= 4 and rcept_dt[:4].isdigit():
            # record_date 없을 때만 rcept_dt fallback (정정공시 패턴) — 접수일 시점에 **방금 끝난** 사업연도
            digits = _digits(rcept_dt)
            year = int(digits[:4])
            month = int(digits[4:6]) if len(digits) >= 6 and 1 <= int(digits[4:6]) <= 12 else None
            if month is None:
                return year - 1
            return year if month > em else year - 1

    base = record_date or rcept_dt
    if not base:
        return None
    digits = _digits(base)
    if len(digits) < 4:
        return None
    year = int(digits[:4])
    if len(digits) >= 6 and 1 <= int(digits[4:6]) <= 12:
        return _containing(year, int(digits[4:6]))
    return year


def _history_rows(end_year: int, annual_summaries: dict[int, dict[str, Any]], decisions: list[dict[str, Any]],
                  end_month: int | None = 12) -> list[dict[str, Any]]:
    decisions_by_year: dict[int, list[dict[str, Any]]] = {}
    for item in decisions:
        year = _bucket_fiscal_year(item, end_month)
        if year is None:
            continue
        decisions_by_year.setdefault(year, []).append(item)

    history: list[dict[str, Any]] = []
    for year, summary in sorted(annual_summaries.items()):
        # 정정/재공시 중복 제거 후 집계 — 단일 결산배당이 정정 때문에 2건으로 잡혀
        # "분기/중간 포함"으로 오분류되는 것 방지 (자회사는 상위에서 이미 제외).
        yearly = _effective_decisions(decisions_by_year.get(year, []), end_month=end_month)
        annual_dps = summary.get("total_dps", 0)
        if len(yearly) > 1:
            pattern = "분기/중간 포함"
        elif yearly:
            pattern = "연간배당"
        elif annual_dps:
            # alotMatter에 DPS가 잡혔으나 결정 공시가 해당 연도에 없는 경우
            # (사업보고서에만 반영된 배당이거나 결정공시 기준일이 다른 연도로 이월된 케이스)
            pattern = "연간배당 (결정 공시 없음)"
        else:
            pattern = "무배당"
        history.append({
            "year": year,
            "period_start": summary.get("period_start"),
            "period_end": summary.get("period_end"),
            "fiscal_year_end_month": summary.get("fiscal_year_end_month"),
            "annual_dps": annual_dps,
            "decision_count": len(yearly),
            "payout_ratio": summary.get("payout_ratio_dart"),
            "yield_pct": summary.get("yield_dart"),
            "has_special": any(item.get("has_special") for item in yearly),
            "pattern": pattern,
        })
    return history


def _quarter_label(item: dict[str, Any], end_month: int | None = 12) -> str:
    """배당결정 공시 → 분기 label (Q1/Q2/Q3/Q4 또는 결산/중간/특별).

    분기 = **배당기준일 당일 또는 그 이전에 끝난 가장 최근 회계 분기**다(회계연도 결산월 `end_month` 기준, 기준일이 분기 말 날이면 그 분기). 결산배당은 「결산」.
    기준일 달력 월로만 매기던 종전 규칙은 4월에 결의해 5월 12일을 기준일로 한 1분기 배당(KB금융 2025)을 「Q2」로 불렀고, 정기보고서 누적차분 표(1분기 = Q1)와 어긋났다(B4).
    기준일이 분기 말(3-31·6-30·9-30·12-31)인 회사(삼성전자 등)는 종전과 같은 분기다. 결산월을 모르면(None) 12월 결산으로 본다.
    기준일이 첫 분기가 끝나기 전(12월 결산이면 1-1~3-30)이면 가장 최근에 끝난 분기는 **전년도 4분기**라 「Q4 (예비결산)」이다 — 사업연도 묶기(`_bucket_fiscal_year`)는
    결산월을 받아 기준일이 속한 사업연도(결산 종료연도)로 묶는다(12월 결산이면 결산배당의 1~4월 기준일만 전년, 나머지는 기준일 연도)."""
    dtype = (item.get("dividend_type") or "").strip()
    if dtype == "결산배당":
        return "결산"
    record_date = (item.get("record_date") or "").strip()
    digits = "".join(ch for ch in record_date if ch.isdigit())
    if len(digits) >= 6:
        year, month = int(digits[:4]), int(digits[4:6])
        em = end_month if end_month and 1 <= end_month <= 12 else 12
        day = int(digits[6:8]) if len(digits) >= 8 else None
        last_day = calendar.monthrange(year, month)[1] if 1 <= month <= 12 else 0
        # 그 날짜까지 **끝난 달** 수(사업연도 시작 = 결산월 다음 달). 기준일이 그 달의 마지막 날이면 그 달도 끝난 것으로 센다.
        done = ((month - em - 1) % 12) + (1 if day is not None and day >= last_day else 0)
        return {1: "Q1", 2: "Q2 (중간)", 3: "Q3"}.get(done // 3, "Q4 (예비결산)")     # 0(첫 분기 끝나기 전)·4(사업연도 말일) → 4분기
    return dtype or "기타"


def _effective_decisions(
    decisions: list[dict[str, Any]], *, keep_cancelled: bool = False, end_month: int | None = 12
) -> list[dict[str, Any]]:
    """같은 (fiscal_year, 분기, 기준일) 그룹에서 최신(rcept_dt, rcept_no) 1건만 남긴다.

    정정공시(`[기재정정]…`)나 동일 결의 재공시가 합산에 중복 반영돼 DPS가 부풀려지는
    것을 막기 위한 dedup. `_quarterly_breakdown` 의 is_superseded 판정과 같은 키를 쓴다.
    정정이 고친 앞 공시(`superseded_by`, `_mark_superseded`)는 키와 상관없이 먼저 뺀다.
    결정 취소 정정(`_is_cancelled`)도 지급이 아니라 뺀다 — 목록에 보여 줄 때만 `keep_cancelled=True`.
    """
    ordered = sorted(
        (d for d in decisions
         if not d.get("superseded_by") and (keep_cancelled or not _is_cancelled(d))),
        key=lambda d: (d.get("rcept_dt", ""), d.get("rcept_no", "")),
    )
    effective: dict[tuple, dict[str, Any]] = {}
    for d in ordered:
        key = (_bucket_fiscal_year(d, end_month), _quarter_label(d, end_month), (d.get("record_date") or "").strip())
        effective[key] = d  # 뒤(최신)가 앞을 덮어씀
    return list(effective.values())


def _company_class_label(summaries: list[dict[str, Any] | None]) -> str:
    """사업보고서(`alotMatter`)가 **우선주가 아닌 종류주식**으로 적은 종류의 원문 이름 — 없으면 빈 문자열. (DATA-EQ4)

    결정공시 서식의 DPS 줄 이름은 그냥 「종류주식」이라 그 값이 우선주인지 「종류주식」·「1종 종류주식」인지는 공시 한 건만 봐서는 가를 수 없다.
    그 회사의 사업보고서가 비보통 종류를 어떻게 부르는지가 같은 주식의 원문 이름이므로(누적차분 표가 `dps_class_label` 로 내는 것과 같은 출처) 그것을 따른다.
    사업보고서에 **우선주 행도** 있으면 결정공시의 한 줄을 어느 쪽에 줄지 알 수 없다 — 빈 문자열로 종전(우선주 칸)을 둔다.
    """
    classes: list[str] = []
    for summary in summaries:
        for part in str((summary or {}).get("cash_dps_preferred_label") or "").split("·"):
            label = part.strip()
            if not label:
                continue
            kind = share_class(label)
            if kind == "preferred":
                return ""
            if kind == "class" and label not in classes:
                classes.append(label)
    return "·".join(classes)


def _quarterly_breakdown(decisions: list[dict[str, Any]], year_list: list[int], end_month: int | None = 12,
                         class_label: str = "") -> list[dict[str, Any]]:
    """연도별 × 분기별 DPS breakdown — 분기배당 회사 (삼성전자 등) 검증용.

    각 row: {year, quarter, dps, rcept_dt, rcept_no, base_date, type}
    `class_label`(`_company_class_label`)이 있으면 결정공시의 비보통 DPS 줄은 우선주가 아니라 그 종류주식의 값이다 —
    `dps_preferred_krw` 는 0 으로 두고 `dps_class_krw`·`dps_class_label` 에 원문 이름과 함께 싣는다(누적차분 표 `quarterly_full` 과 같은 규칙).
    없으면(우선주 회사·종류주식 없는 회사) 행의 키와 값은 종전 그대로다.
    """
    rows: list[dict[str, Any]] = []
    for item in decisions:
        bucket = _bucket_fiscal_year(item, end_month)
        if bucket is None or (year_list and bucket not in year_list):
            continue
        rows.append({
            "year": bucket,
            "quarter": _quarter_label(item, end_month),
            "dps_common_krw": int(item.get("dps_common") or 0),
            "dps_preferred_krw": 0 if class_label else int(item.get("dps_preferred") or 0),
            **({"dps_class_krw": int(item.get("dps_preferred") or 0), "dps_class_label": class_label} if class_label else {}),
            "total_amount_krw": int(item.get("total_amount") or 0),
            "yield_common_pct": item.get("yield_common"),
            "rcept_dt": item.get("rcept_dt", ""),
            "rcept_no": item.get("rcept_no", ""),
            "record_date": item.get("record_date", ""),
            "type": item.get("dividend_type", ""),
            "is_amendment": "정정" in (item.get("report_name", "") or ""),
            # 정정이 고친 앞 공시는 키(연도·분기·기준일)가 달라도 대체됐다 — 정정이 기준일을 고친 경우(`_mark_superseded`).
            "is_superseded": bool(item.get("superseded_by")),
            "is_cancelled": _is_cancelled(item),
        })
    # 🔴 접수일이 같으면 접수번호로 — 같은 날 정정(동화약품·하나금융지주)은 원 공시와 접수일이 같다. 접수일만으로
    #    정렬하면 입력 순서(최신 먼저)가 남아 **정정본이 (대체됨)**, 원 공시가 남는 쪽이 됐다(261019 운영 응답 실측).
    #    `_effective_decisions` 는 이미 (접수일, 접수번호)로 정렬한다 — 두 곳이 같은 쪽을 남기게 맞춘다.
    rows.sort(key=lambda r: (r["year"], r["rcept_dt"], r["rcept_no"]))
    # dedupe: same (year, quarter, record_date) → keep latest (rcept_dt) only as effective.
    # 나머지는 is_superseded=True 표시 (raw audit 보존, 합계는 effective만).
    # 이미 대체됐거나 취소 정정인 행은 키 비교에 끼지 않는다 — 그 행이 남의 행을 대체됐다고 표시하지 않게.
    seen: dict[tuple, int] = {}
    for i, r in enumerate(rows):
        if r["is_superseded"] or r["is_cancelled"]:
            continue
        key = (r["year"], r["quarter"], r["record_date"])
        if key in seen:
            # 이전 entry는 superseded (later iteration이 latest)
            rows[seen[key]]["is_superseded"] = True
        seen[key] = i
        r.setdefault("is_superseded", False)
    return rows


def _select_history_years(
    annual_summaries: dict[int, dict[str, Any]],
    *,
    requested_years: int,
) -> list[int]:
    available_years = sorted(annual_summaries.keys())
    if not available_years:
        return []
    return available_years[-requested_years:]


def _policy_signals(history: list[dict[str, Any]]) -> dict[str, Any]:
    if not history:
        return {
            "trend": "insufficient_data",
            "has_quarterly_pattern": False,
            "has_special_dividend": False,
            "latest_change_pct": None,
        }
    sorted_history = sorted(history, key=lambda item: item["year"])
    latest = sorted_history[-1]
    prev = sorted_history[-2] if len(sorted_history) >= 2 else None
    latest_change_pct = None
    trend = "stable"
    if prev and prev.get("annual_dps"):
        latest_change_pct = round((latest["annual_dps"] - prev["annual_dps"]) / prev["annual_dps"] * 100, 2)
        if latest_change_pct > 5:
            trend = "increasing"
        elif latest_change_pct < -5:
            trend = "decreasing"
    return {
        "trend": trend,
        "has_quarterly_pattern": any(item.get("decision_count", 0) > 1 for item in history),
        "has_special_dividend": any(item.get("has_special") for item in history),
        "latest_change_pct": latest_change_pct,
    }


def _unsupported_scope_payload(company_query: str, scope: str) -> dict[str, Any]:
    return ToolEnvelope(
        tool="dividend_disclosure",
        status=AnalysisStatus.REQUIRES_REVIEW,
        subject=company_query,
        warnings=[f"`{scope}` scope는 아직 지원하지 않는다."],
        data={"query": company_query, "scope": scope},
    ).to_dict()


async def build_dividend_payload(
    company_query: str,
    *,
    scope: str = "summary",
    year: int | None = None,
    years: int = 3,
    start_date: str = "",
    end_date: str = "",
) -> dict[str, Any]:
    total_started_at = time.perf_counter()
    timings_ms: dict[str, int] = {}

    def _mark(stage: str, started_at: float) -> None:
        timings_ms[stage] = int((time.perf_counter() - started_at) * 1000)

    if scope not in _SUPPORTED_SCOPES:
        return _unsupported_scope_payload(company_query, scope)

    client = get_dart_client()
    _calls_start = client.api_call_snapshot()
    stage_started_at = time.perf_counter()
    resolution = await resolve_company_query(company_query)
    _mark("resolve_company", stage_started_at)
    if resolution.status == AnalysisStatus.ERROR or not resolution.selected:
        timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
        return ToolEnvelope(
            tool="dividend_disclosure",
            status=AnalysisStatus.ERROR,
            subject=company_query,
            warnings=[company_not_found_warning(company_query)],
            data={
                "query": company_query,
                "scope": scope,
                "usage": build_usage(client.api_call_snapshot() - _calls_start),
                "timings_ms": timings_ms,
            },
        ).to_dict()
    if resolution.status == AnalysisStatus.AMBIGUOUS:
        timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
        return ToolEnvelope(
            tool="dividend_disclosure",
            status=AnalysisStatus.AMBIGUOUS,
            subject=company_query,
            warnings=["회사 식별이 애매해 배당 데이터를 자동 선택하지 않았다."],
            data={
                "query": company_query,
                "scope": scope,
                "candidates": [
                    {
                        "company_id": _company_id(corp),
                        "corp_name": corp.get("corp_name", ""),
                        "ticker": corp.get("stock_code", ""),
                        "corp_code": corp.get("corp_code", ""),
                    }
                    for corp in resolution.candidates[:10]
                ],
                "usage": build_usage(client.api_call_snapshot() - _calls_start),
                "timings_ms": timings_ms,
            },
        ).to_dict()

    async def timed_call(stage: str, coro):
        started_at = time.perf_counter()
        try:
            return await coro
        finally:
            _mark(stage, started_at)

    selected = resolution.selected
    explicit_start = parse_date_param(start_date)
    explicit_end = parse_date_param(end_date)
    today = today_kst()
    default_year: dict[str, Any] | None = None       # 기본 연도를 결산월로 정했을 때만 — `year`·`end_date` 를 준 호출은 None (종전 그대로)
    if year:
        target_year = year
    elif explicit_end:
        target_year = explicit_end.year
    else:
        stage_started_at = time.perf_counter()
        default_year = await _resolve_default_year(selected["corp_code"], today)
        _mark("default_year", stage_started_at)
        target_year = default_year["target_year"]
    prefetched_annual: dict[int, tuple[dict[str, Any], str | None]] = (default_year or {}).get("prefetched") or {}

    async def _annual_for(fy: int) -> tuple[dict[str, Any], str | None]:
        """이미 읽은 사업보고서 응답(기본 연도 조사)이 있으면 그대로 — 같은 해를 DART 에 다시 묻지 않는다."""
        return prefetched_annual[fy] if fy in prefetched_annual else await _annual_summary(selected["corp_code"], fy)

    # 결산배당 결정 공시는 보통 fiscal year 종료 후 다음 해 1-3월에 공시됨.
    # window_end를 다음 해 6월까지 확장해 최신 결산 결정 빠짐 방지 (정기주총 시점까지 커버).
    from datetime import date as _date_cls, timedelta as _td
    candidate_end = _date_cls(target_year + 1, 6, 30)
    default_end = candidate_end if candidate_end <= today else today
    window_start, window_end, window_warnings = resolve_date_window(
        start_date=start_date,
        end_date=end_date,
        default_end=default_end,
        # years × 12 + 6개월 buffer (분기배당 회사 첫 분기/중간 기준일 cut 방지)
        lookback_months=max(18, years * 12 + 6),
    )
    warnings: list[str] = list(window_warnings)
    # 읽지 못한 건(결정공시 본문·분기 alotMatter)의 안내문. 끝에서 경고로 싣고 건수는 filing_meta 의 parsing_failures 가 된다.
    read_failed: list[str] = []
    history_start_year = window_start.year if (explicit_start or explicit_end) else (target_year - max(1, years) + 1)
    # 최근 N개 완료 사업연도를 보여주기 위해 한 해 더 넓게 본다.
    if scope == "history":
        history_start_year = min(history_start_year, target_year - max(1, years))
    year_list = list(range(history_start_year, target_year + 1))

    # ── 메타 cross-link: 선배당-후결의 + 감액배당 ────────────────────────
    # summary/CSR/TSR/history scope에서 추가 호출 발생. 배당 요약/공시 파싱과 독립이므로
    # 먼저 시작해 downstream DART/API 대기와 겹친다 (추가 지연 ~0).
    # history는 최신 사업연도가 "확정 전(기준일만 설정)"인지 판정하려고 선배당 신호만 쓴다
    # (감액배당 cross-link은 불필요해 생략 → 호출 1회만 추가).
    pre_dividend_post_resolution = False
    record_date_notices: list[dict[str, Any]] = []
    capital_reserve_reduction = False
    capital_reserve_agendas: list[dict[str, Any]] = []
    meta_task: asyncio.Task[None] | None = None
    # 선배당-후결의(명부폐쇄) 신호는 메인 I001 검색에 통합됨 (gather 직후 record_notices 재사용).
    # 아래 meta_task는 감액배당 cross-link(shareholder_meeting 의존)만 담당한다.
    if scope == "summary":
        async def run_capital_reserve_detection() -> None:
            nonlocal capital_reserve_reduction, capital_reserve_agendas
            stage_started_at = time.perf_counter()
            try:
                capital_reserve_reduction, capital_reserve_agendas = await _detect_capital_reserve_reduction(
                    company_query, target_year
                )
            except Exception as exc:
                warnings.append(f"감액배당 메타 추출 실패: {exc}")
            finally:
                _mark("capital_reserve_detection", stage_started_at)

        meta_task = asyncio.create_task(run_capital_reserve_detection())

    # 연도별 값은 target_year 사업보고서의 **다년 컬럼(당기/전기/전전기)**이 권위라,
    # 최근 3개 연도는 latest_summary 1콜로 충분하다(_alot_multiyear_summaries). 과거엔
    # 비-target 연도마다 alotMatter를 개별 호출(pending_annual)했으나 multiyear와 중복이라
    # 제거했다 — multiyear 미커버 연도는 배당결정 공시 합산(_decisions_summary_for_year,
    # 추가 호출 0)으로 fallback. (감사 #1: 중복 호출 -2/회사)

    # latest_summary와 filings 검색은 independent — 병렬 호출.
    latest_summary_task = timed_call(
        "summary_and_filings.annual_summary",
        _annual_for(target_year),
    )
    filings_task = timed_call(
        "summary_and_filings.search_filings",
        _search_dividend_filings(selected["corp_code"], year_list[0], target_year),
    )
    stage_started_at = time.perf_counter()
    (latest_summary, summary_warning), (filings, record_notices_search, filing_notices, filing_warning) = await asyncio.gather(
        latest_summary_task, filings_task,
    )
    _mark("summary_and_filings", stage_started_at)
    if summary_warning:
        warnings.append(summary_warning)
    warnings.extend(filing_notices)
    if filing_warning:
        warnings.append(filing_warning)
        filings = []
    # pre_dividend 통합: 메인 검색에서 같이 필터한 명부폐쇄 notice를 재사용 (별도 검색 제거).
    # 신호 윈도우는 기존과 동일(target_year ~ +1년 4월)로 좁혀 동작 보존. 기준일 본문 파싱은
    # latest_year_classification 블록에서 _record_date_from_notices가 연도매칭으로 수행.
    if scope in {"summary", "history"}:
        _pd_bgn, _pd_end = f"{target_year}0101", f"{target_year + 1}0430"
        record_date_notices = [
            n for n in record_notices_search
            if _pd_bgn <= "".join(c for c in (n.get("rcept_dt") or "") if c.isdigit())[:8] <= _pd_end
        ]
        pre_dividend_post_resolution = bool(record_date_notices)
    # 결정 공시만 정밀 타겟 (cap 방식이 아니라 "해당 기간의 해당 공시만"):
    #  - 기간(bgn_de/end_de)·공시유형(I001)은 검색 단계에서 서버가 이미 좁힘
    #  - "배당결정" 제목만 (주주명부폐쇄/배당락 등 비결정 공시 제외)
    #  - "자회사의 주요경영사항"(지주사 산하 자회사가 모회사에 주는 배당) 제외
    #    — 지주사 DPS 과대계상의 주원인.
    # 이렇게 거른 집합 자체가 "그 기간 모회사 배당결정 공시 전부"라 개수가 자연히
    # 작다(분기배당사 ~연 4건). 임의 cap 없이 타겟된 공시만 파싱한다 — 구버전의
    # raw [:20] 절단처럼 과거 연도가 통째로 누락되는 일이 없다.
    decision_filings = [
        f for f in filings
        if "배당결정" in (f.get("report_nm") or "")
        and "자회사" not in (f.get("report_nm") or "")
    ]
    stage_started_at = time.perf_counter()
    details = await _decision_details(decision_filings, read_failed) if decision_filings else []
    _mark("decision_details", stage_started_at)

    # alotMatter가 비어있거나 cash_dps=0이면 해당 연도 배당결정 공시 합산을 source of truth로 대체.
    # 결산월은 사업보고서 alotMatter의 stlm_dt가 권위. 못 읽으면 None으로 두고
    # 사업연도 구간을 아예 표시하지 않는다(12월 결산으로 단정하지 않는다).
    fiscal_end_month = _fiscal_end_month((latest_summary or {}).get("stlm_dt"))
    # 창(window)으로 잘라내기 전의 결정공시 — 「그 사업연도에 결의가 있었나」 판정용.
    details_all = list(details)
    if default_year and default_year["moved"]:
        _p = _fiscal_period(target_year, fiscal_end_month) or {}
        warnings.append(
            f"year 를 주지 않아 결산월({fiscal_end_month}월) 기준 끝난 최신 사업연도 FY{target_year}"
            f"({_p.get('start', '?')}~{_p.get('end', '?')})를 기본으로 잡았다 — 12월 결산 가정의 작년(FY{default_year['legacy_year']})이 아니다. "
            "다른 해는 `year` 로 지정한다.")
    elif default_year and default_year["unreported_fy"] is not None and fiscal_end_month:
        # 기본 연도를 옮기지 못한 까닭이 「사업보고서가 아직 없다」인데 그 해 결산배당 결의 공시는 이미 있으면 — 종전엔 이 결의가 어디에도 안 보였다.
        _fy = default_year["unreported_fy"]
        if any(_bucket_fiscal_year(d, fiscal_end_month) == _fy for d in details_all):
            warnings.append(
                f"FY{_fy} 결산배당 결의 공시는 있으나 그 사업연도 사업보고서가 아직 없어 기본 연도를 FY{default_year['legacy_year']} 로 두었다 — "
                f"FY{_fy} 결의는 `year={_fy}` 로 조회한다.")
    if (not latest_summary or int(latest_summary.get("cash_dps") or 0) == 0) and details:
        fallback = _decisions_summary_for_year(details, target_year, fiscal_end_month)
        if fallback and fallback.get("cash_dps", 0) > 0:
            latest_summary = fallback
            warnings.append(f"{target_year}년 사업보고서 배당 요약이 비어 있어 해당 연도 배당결정 공시 {fallback.get('decision_count', 0)}건을 합산해 요약을 구성했습니다.")
    start_ymd = format_yyyymmdd(window_start)
    end_ymd = format_yyyymmdd(window_end)
    details = [
        item for item in details
        if _in_window(item.get("rcept_dt", ""), start_ymd, end_ymd)
    ]

    # 반기·분기 결산(리츠 등) — 사업보고서 한 통은 결산기 하나분이다. 다년 칸과 요약을 **사업연도 = 그 해 결산기 합**으로 맞춘다(261021).
    #   결산월은 가장 늦은 결산기준일로 정한다(`build_dividend_summary` 가 가장 늦은 결산기 행에서 읽는다). 현재가 기준 배당수익률도 이 합(12개월)으로 센다.
    alot_multi = _alot_multiyear_summaries(latest_summary)
    # 요약이 서는 사업연도 = 결산기준일(stlm_dt)의 해 (`_annual_summary` 와 같은 FY). 요청 연도와 다르면 year_list 에 더한다.
    summary_fy = _summary_fiscal_year(latest_summary, target_year)
    if summary_fy not in year_list:
        year_list = sorted({*year_list, summary_fy})
    latest_summary, _sum_note = _year_sum_summary(latest_summary, alot_multi.get(summary_fy))
    if _sum_note:
        warnings.append(_sum_note)

    # 현재가 기준 배당수익률 (valuation 로직 이식, 260705) — yield_dart(결의 당시 시가배당률)와
    # 별개로 '지금 사면 몇 %인가'를 답한다. 시세 = 일별 시세 저장분의 최신 거래일 종가(Supabase `price_latest`,
    # serve-time KRX 0콜 — 261018 krx_weekly 이번 주 행에서 옮김. 저장분에 없으면 `_market_for` 가 KRX 라이브로 확인),
    # 기준일(price_date) 명시. 지역 import — valuation이 이 모듈(_annual_summary)을 import하므로
    # 모듈 top import는 순환.
    if latest_summary and int(latest_summary.get("cash_dps") or 0) > 0:
        _isu = (resolution.selected or {}).get("stock_code")
        if _isu:
            from open_proxy_mcp.services.price_multiple_data import _market_for
            _mk = await _market_for(_isu)
            if _mk.get("price"):
                # 261019(p1b): 결산기준일 뒤 액면분할·병합·무상증자(확정 라벨)면 DPS 를 지금 주식 기준으로 바꿔 나눈다 — `price_multiple_data` 와
                #   같은 규칙(`align_dps_to_price`). 종전엔 옛 주식 기준 DPS 를 새 주가로 나눠 INVENI 38.46%·미원화학 42.06% 가 나갔다.
                #   결산기준일과 사업보고서 접수일 사이의 이벤트가 있는 회사만 주식 총수를 한 번 더 읽어 확인하고, 못 읽으면 그대로 두고 경고한다.
                _dps_now = latest_summary["cash_dps"]
                try:
                    _adj, _warns = await _current_dps_share_basis(_isu, selected["corp_code"], latest_summary, target_year)
                except Exception:  # noqa: BLE001 — 배당 fail-open: 맞춤이 깨져도 종전 값으로 수익률을 낸다
                    _adj, _warns = None, []
                if _adj:
                    _dps_now = _adj["dps_krw"]
                    latest_summary["yield_current_dps_krw"] = _dps_now
                    latest_summary["yield_current_dps_adjustment"] = _adj
                warnings.extend(_warns)
                latest_summary["yield_current_pct"] = round(_dps_now / _mk["price"] * 100, 2)
                latest_summary["yield_current_price_krw"] = _mk["price"]
                latest_summary["yield_current_price_date"] = _mk["date"]

    # 비-target 연도는 multiyear 컬럼 또는 결정공시 합산 fallback으로 채운다 (개별 호출 없음).
    annual_summaries: dict[int, dict[str, Any]] = {}
    year_to_result: dict[int, tuple[dict[str, Any], str | None]] = {summary_fy: (latest_summary, None)}

    # 권위 소스: 최신 사업보고서 alotMatter 의 다년 컬럼(당기/전기/전전기) — 위에서 만든 `alot_multi`.
    # 연도별 개별 호출/결정 합산보다 우선 적용한다.

    for y in year_list:
        summary, warning = year_to_result.get(y, (None, None))
        if warning:
            warnings.append(f"{y}년 {warning}")
        if y in alot_multi:
            summary = alot_multi[y]
        elif (not summary or int(summary.get("cash_dps") or 0) == 0):
            fallback = _decisions_summary_for_year(details, y, fiscal_end_month)
            if fallback and fallback.get("cash_dps", 0) > 0:
                summary = fallback
        if summary:
            annual_summaries[y] = summary

    history_years = _select_history_years(
        annual_summaries,
        requested_years=max(1, years) if scope == "history" else len(annual_summaries),
    )
    selected_annual_summaries = {
        y: annual_summaries[y]
        for y in history_years
    } if history_years else annual_summaries
    history = _history_rows(target_year, selected_annual_summaries, details, fiscal_end_month)

    # 결산은 끝났는데 배당 결의가 아직 없는 사업연도를 「미결의」로 세운다.
    # 비12월 결산 회사는 target_year(=작년) 뒤에 이미 끝난 사업연도가 하나 더 있는데,
    # 예전엔 그 해가 화면에서 통째로 빠져 직전 연도 배당이 최신인 것처럼 읽혔다
    # (포시에스: 회사 공시는 「FY2025 결산 배당 아직 없음」인데 도구는 FY2025 지급 완료로 표시).
    # 「미결의」는 배당 결의 공시도 **사업보고서 배당 항목도** 없다는 뜻이라, 결의 공시가 없는 해는 그 해 사업보고서(alotMatter)를 읽어 확인한다 —
    # 이미 나온 보고서의 확정 DPS 를 「미결의 0」으로 내지 않게(DATA-FY1). 보고서 위치는 요약과 같이 결산기준일의 해(`fiscal_year`)로 정한다.
    undecided_fiscal_years: list[dict[str, Any]] = []
    latest_completed_fy = _latest_completed_fiscal_year(today_kst(), fiscal_end_month)
    newest_reported_fy = max(annual_summaries) if annual_summaries else target_year
    reported_late: dict[int, dict[str, Any]] = {}       # 목표 연도 뒤에 결산이 끝났고 사업보고서가 이미 나온 해 → 추이표 행
    if latest_completed_fy is not None:
        decided_fys = {_bucket_fiscal_year(d, fiscal_end_month) for d in details_all}
        # 검색 범위는 `_search_dividend_filings(…, target_year)` 와 같다(…target_year+1 년 말).
        candidates = [
            fy for fy in _judgeable_undecided_years(newest_reported_fy, latest_completed_fy, fiscal_end_month,
                                                    date(target_year + 1, 12, 31), today_kst())
            if fy not in decided_fys and fy not in annual_summaries
        ]
        lookup_failed: set[int] = set()
        if candidates:
            stage_started_at = time.perf_counter()
            fetched = await asyncio.gather(*[_annual_for(fy) for fy in candidates])
            _mark("undecided_annual_check", stage_started_at)
            for fy, (late_summary, late_warning) in zip(candidates, fetched):
                if late_warning:
                    # 사업보고서 조회가 실패(013 아님)하면 「미결의」가 아니라 「모른다」 — 단정하지 않는다.
                    lookup_failed.add(fy)
                    warnings.append(f"{fy}년 {late_warning} — FY{fy} 사업보고서 배당 항목을 확인하지 못해 미결의로 단정하지 않는다.")
                    continue
                if not late_summary:
                    continue
                late_fy = _summary_fiscal_year(late_summary, fy)
                if late_fy in annual_summaries or late_fy in reported_late:
                    # 이미 있는 해의 보고서가 왔다 — 요청한 해(fy)의 보고서는 아니다. 보고서가 있는지 없는지 모르는 것이지 「미결의」가 아니므로
                    # 조회 실패와 같이 「모른다」로 두고 경고한다(합성 장면에서만 생긴다: 실제 DART 는 요청 연도와 결산기준일의 해가 같다).
                    lookup_failed.add(fy)
                    warnings.append(f"FY{fy} 사업보고서를 읽었더니 이미 다룬 FY{late_fy} 의 보고서였다 — FY{fy} 사업보고서 배당 항목을 확인하지 못해 미결의로 단정하지 않는다.")
                    continue
                late_alot = _alot_multiyear_summaries(late_summary)
                late_summary, _late_note = _year_sum_summary(late_summary, late_alot.get(late_fy))
                reported_late[late_fy] = late_alot.get(late_fy) or late_summary
                if _late_note:
                    warnings.append(_late_note)
        for fy in candidates:
            if fy in reported_late or fy in lookup_failed:
                continue
            fiscal = _fiscal_period_fields(fy, fiscal_end_month)
            undecided_fiscal_years.append(fiscal)
            history.append({
                **fiscal,
                "year": fy,
                "annual_dps": 0,
                "decision_count": 0,
                "payout_ratio": None,
                "yield_pct": None,
                "has_special": False,
                "pattern": "미결의 (결산 종료 · 배당 결의 공시·사업보고서 모두 미확인)",
                "pending_confirmation": True,
            })
            warnings.append(
                f"FY{fy}({fiscal['period_start']}~{fiscal['period_end']})은 결산이 끝났으나 "
                "배당 결의 공시도 사업보고서 배당 항목도 확인되지 않는다 — 미결의. "
                "아래 수치는 그 이전 사업연도의 것이다."
            )
        if reported_late:
            history.extend(_history_rows(target_year, reported_late, details, fiscal_end_month))
            annual_summaries.update(reported_late)
        history.sort(key=lambda row: row["year"])

    if meta_task is not None:
        await meta_task

    # 선배당-후결의(2024 신법) 신호가 있으면, 최신 사업연도가 결정공시·alotMatter 모두
    # 비어 "무배당"으로 보이는 것을 "확정 전"으로 바로잡는다 (예: 메리츠금융지주 —
    # 배당기준일만 설정하고 금액은 주총/사업보고서로 확정). 진짜 무배당(신규상장 등,
    # 기준일 공시 자체가 없음)은 신호가 False라 그대로 "무배당".
    _latest_class_started = time.perf_counter()
    if scope == "history" and pre_dividend_post_resolution:
        for row in history:
            if row["year"] == target_year and row["pattern"] == "무배당" and not row.get("annual_dps"):
                # 출처 맵 B: 사업보고서가 미확정이어도 분기/반기 alotMatter에 중간배당
                # 누적값이 있으면 "확정 전(금액 미정)" 대신 "중간배당 확정 (N분기까지)"로 보강.
                # '확정 전'은 **target연도 증거가 있을 때만** 선언한다 (false-positive 방지):
                #   ① 분기/반기 alotMatter에 중간배당 누적이 있거나(출처 B),
                #   ② target연도 결산 배당기준일이 설정됐거나(출처 D, 연도매칭).
                # 둘 다 없으면 pre_dividend 신호가 전년 notice에 발동한 오발동이므로 '무배당' 유지.
                _failed_before = len(read_failed)
                interim = await _interim_dividend_from_quarterly(selected["corp_code"], target_year, read_failed)
                interim_unread = len(read_failed) > _failed_before
                if interim:
                    row["pattern"] = f"중간배당 확정 ({interim['period']}) · 결산 미정"
                    row["interim_dps"] = interim["interim_dps"]
                    row["interim_payout_ratio"] = interim["interim_payout_ratio"]
                    row["interim_period"] = interim["period"]
                    row["interim_source"] = f"분기보고서 alotMatter ({interim['reprt_code']})"
                    row["pending_confirmation"] = True
                    warnings.append(
                        f"{target_year} 사업연도는 {interim['period']} 중간배당 "
                        f"{interim['interim_dps']:,}원이 확정됐고 결산배당은 아직 미정이다 (선배당-후결의)."
                    )
                else:
                    rd = await _record_date_from_notices(record_date_notices, target_year)
                    if rd:
                        row["pattern"] = f"확정 전 (배당기준일 {rd} 설정 · 금액 미정)"
                        row["record_date"] = rd
                        row["pending_confirmation"] = True
                        warnings.append(
                            f"{target_year} 사업연도는 배당기준일({rd})만 설정되고 금액이 아직 확정되지 않았다 "
                            "(선배당-후결의). 무배당이 아니라 확정 전 상태다."
                        )
                    else:
                        # target연도 결산 기준일·중간배당 모두 없음. 직전 연도 배당 이력으로
                        # '무배당'(진짜 0) vs '미공시'(payer인데 결산 미확정) 구분.
                        prior_paid = any(
                            (r.get("annual_dps") or 0) > 0
                            for r in history if r["year"] < target_year
                        )
                        if prior_paid:
                            # 시간축 판정: 해당 사업연도 정기주총(12월결산 ≈ 익년 3월)이 지났으면
                            # '미확정'은 stale이다. 주총에서 배당이 결정됐는데도 결정공시·기준일이
                            # 전혀 없다는 것은 결산 현금배당을 하지 않기로 확정한 것으로 본다
                            # (예: FY2025 배당재원을 전액 자사주 소각으로 전환한 메리츠금융지주 →
                            # 종전엔 '미확정'으로 고착됐음). 익년 5월말 이후를 경과 기준으로(버퍼).
                            agm_passed = today_kst() > date(target_year + 1, 5, 31)
                            # 중간배당 조회가 실패했으면 「중간배당 없음」을 모르는 것이라 확정 무배당으로 단정하지 않는다.
                            if agm_passed and not interim_unread:
                                row["pattern"] = "무배당 (확정 · 결산 현금배당 없음)"
                                warnings.append(
                                    f"{target_year} 사업연도 정기주총이 지났고 결산 현금배당 결정·기준일이 "
                                    "확인되지 않는다 — 결산 현금배당을 하지 않기로 확정된 것으로 본다(배당재원을 "
                                    "자사주 소각 등으로 전환했을 수 있다). 미확정이 아니다."
                                )
                            else:
                                row["pattern"] = "미공시 (결산 배당 미확정)"
                                row["pending_confirmation"] = True
                                warnings.append(
                                    f"{target_year} 사업연도 결산배당이 아직 공시되지 않았다 — 직전 배당 이력이 있는 "
                                    "회사라 무배당으로 단정하지 않는다 (선배당-후결의로 금액이 사업보고서에 미반영되었거나 결정 전)."
                                )
                        # else: 직전도 배당 이력 없음 → '무배당' 유지 (진짜 무배당)
    _mark("latest_year_classification", _latest_class_started)

    # 추세는 확정된 연도만으로 계산 (미확정 최신 연도의 DPS=0 이 -100% 로 왜곡 방지).
    policy = _policy_signals([r for r in history if not r.get("pending_confirmation")])

    # latest_summary에 신호 메타 부착 (None safe).
    if latest_summary is not None:
        latest_summary.setdefault("pre_dividend_post_resolution", pre_dividend_post_resolution)
        latest_summary.setdefault("capital_reserve_reduction", capital_reserve_reduction)

    latest_decision = details[0] if details else None
    # 사건 발견 vs 진짜 partial 분리.
    # filing_count = 배당 결정 공시 수 + alotMatter 연간 요약 수.
    # 둘 다 0이면 진짜 무배당(no_filing) — 다만 dividend는 "사건 없음 = 무배당"이므로
    # latest_summary가 있어도 cash_dps=0이면 사실상 no_filing 신호.
    has_dividend_signal = bool(details) or bool(
        latest_summary and int(latest_summary.get("cash_dps") or 0) > 0
    )
    # 🔴 배당 사항(alotMatter)·배당결정 공시 검색 중 하나라도 **실패**(013 이 아닌 DART 오류)했는데 0건이면 「무배당」이 아니라
    #    「모른다」다 — no_filing·「무배당으로 본다 (정상)」으로 적지 않는다(261018: 020 한도 초과가 무배당으로 나갔다).
    #    읽지 못한 건(read_failed)은 parsing_failures 로 올리고, 공시가 0건인데 읽지 못한 건이 있으면 fetch_failed 로 「모른다」를 낸다.
    _filing_count = len(details) + (1 if (latest_summary and int(latest_summary.get("cash_dps") or 0) > 0) else 0)
    filing_meta = build_filing_meta(
        filing_count=_filing_count,
        parsed_count=_filing_count,
        parsing_failures=len(read_failed),
        fetch_failed=bool(summary_warning or filing_warning or read_failed),
    )

    data: dict[str, Any] = {
        "query": company_query,
        "company_id": _company_id(selected),
        "canonical_name": selected.get("corp_name", ""),
        "identifiers": {
            "ticker": selected.get("stock_code", ""),
            "corp_code": selected.get("corp_code", ""),
        },
        "year": target_year,
        **({"default_year": {"fiscal_year": target_year, "previous_default": default_year["legacy_year"],
                             "fiscal_year_end_month": fiscal_end_month,
                             "basis": "year 를 주지 않았을 때 결산월 기준 끝난 최신 사업연도 (사업보고서가 있는 해)"}}
           if default_year and default_year["moved"] else {}),
        "fiscal_year_basis": FISCAL_YEAR_BASIS,
        "fiscal_year_end_month": fiscal_end_month,
        "undecided_fiscal_years": undecided_fiscal_years,
        "window": {
            "start_date": start_ymd,
            "end_date": end_ymd,
        },
        "history_selection": {
            "requested_years": years,
            "selected_years": history_years,
            "available_years": sorted(annual_summaries.keys()),
            "selection_basis": "recent_completed_years" if scope == "history" else "window",
        },
        "summary": latest_summary,
        **filing_meta,
        "available_scopes": sorted(_SUPPORTED_SCOPES),
    }
    # latest_decisions 노출용 — 정정/재공시 중복 제거 (연도·분기·기준일 최신 1건) + 최신순.
    # 연간 집계와 동일한 _effective_decisions 키를 써서 표시/합산 일관성 유지.
    effective_details = sorted(
        _effective_decisions(details, keep_cancelled=True, end_month=fiscal_end_month),
        key=lambda d: (d.get("rcept_dt", ""), d.get("rcept_no", "")),
        reverse=True,
    )
    # 감사 #3: per-decision 시가배당률은 개별 배당결정 공시에 자주 0/미기재라 오해를 준다.
    # 0/falsy는 None으로 억제한다 (연간 시가배당률=alotMatter yield_dart가 권위). 유효 비0값은 유지.
    for _d in effective_details:
        if not _d.get("yield_common"):
            _d["yield_common"] = None
        if not _d.get("yield_preferred"):
            _d["yield_preferred"] = None
    if scope in {"summary", "detail"}:
        # 분기배당 회사 (삼성전자 등) 3년치 = 최대 12 quarters + 결산 → 20건 노출.
        data["latest_decisions"] = effective_details[:20]
    if scope == "history":
        _qb_started = time.perf_counter()
        data["history"] = history
        # quarterly_breakdown: details에서 연도/분기별 grouping (분기배당 회사 분기별 검증용)
        _class_label = _company_class_label([latest_summary, *annual_summaries.values()])
        quarterly_breakdown = _quarterly_breakdown(details, history_years or year_list, fiscal_end_month, _class_label)
        data["quarterly_breakdown"] = quarterly_breakdown
        # policy_signals: history scope에 통합 (별도 scope 폐지)
        data["policy_signals"] = policy
        # 정합성 경고: 분기 breakdown 합(정정 제외) ≠ 사업보고서 연간 DPS.
        # 깜깜이배당 해소 전환기엔 전년 결산과 올해 Q1이 같은 봄에 공시되고 결산 기준일이
        # 다음 해로 밀려, 공시별 fiscal-year 추론이 경계에서 어긋날 수 있다. 이때 연간값
        # (사업보고서)이 정확하고 분기 표가 ±. 헤드라인을 못 믿게 만들지 않도록 명시한다.
        qb_year_sum: dict[int, int] = {}
        for r in quarterly_breakdown:
            if not r.get("is_superseded"):
                qb_year_sum[r["year"]] = qb_year_sum.get(r["year"], 0) + r["dps_common_krw"]
        for row in history:
            if row.get("pending_confirmation"):
                continue
            annual = int(row.get("annual_dps") or 0)
            qsum = qb_year_sum.get(row["year"])
            if annual > 0 and qsum and qsum != annual:
                # #2: 불일치 연도만 정기보고서 누적 차분으로 권위 분기값을 교정 (출처 B).
                # 결정공시 fiscal-year 추론이 전환기 경계에서 어긋난 케이스를 바로잡는다.
                auth = await _quarterly_dps_from_cumulative(selected["corp_code"], row["year"], read_failed)
                auth_sum = sum(q["dps_common_krw"] for q in auth)
                if auth and auth_sum == annual:
                    row["quarterly_dps_authoritative"] = auth
                    warnings.append(
                        f"{row['year']} 분기 breakdown을 정기보고서 누적 차분으로 교정했다 "
                        f"(결정공시 귀속 합 {qsum:,}원 → 권위 분기합 {auth_sum:,}원 = 연간 {annual:,}원). "
                        "row.quarterly_dps_authoritative 참조."
                    )
                else:
                    warnings.append(
                        f"⚠ {row['year']} 분기 breakdown 합({qsum:,}원)이 사업보고서 연간 DPS"
                        f"({annual:,}원)와 다르다 — 전환기 결산/분기 기준일 경계 귀속 이슈로 보인다. "
                        "연간값(사업보고서)이 정확하며 분기 표는 참고용."
                    )
        # 최신연도(target_year)는 결정공시 버킷팅이 어긋나기 쉬움(중복 결산·예비결산 등).
        # 정기보고서 누적차분으로 보통/우선 DPS + 배당총액을 권위 산출 (정확도 우선, 무배당 분기 0 포함).
        target_paid = any(
            r.get("year") == target_year and (r.get("annual_dps") or 0) > 0 for r in history
        )
        if target_paid:
            data["quarterly_full"] = await _quarterly_full_from_cumulative(
                selected["corp_code"], target_year, read_failed
            )
        _mark("quarterly_breakdown", _qb_started)
        # 분기 조회에서 늘어난 읽지 못한 건까지 — 상태 칸(filing_status·parsing_failures)과 아래 status 가 같은 값에서 나오게 다시 낸다.
        filing_meta = build_filing_meta(
            filing_count=_filing_count,
            parsed_count=_filing_count,
            parsing_failures=len(read_failed),
            fetch_failed=bool(summary_warning or filing_warning or read_failed),
        )
        data.update(filing_meta)
    if scope == "summary":
        data["policy_signals"] = policy
        data["meta_signals"] = {
            "pre_dividend_post_resolution": pre_dividend_post_resolution,
            "record_date_notice_count": len(record_date_notices),
            "capital_reserve_reduction": capital_reserve_reduction,
            "capital_reserve_agendas": capital_reserve_agendas,
        }
    if scope == "detail":
        # detail scope는 모든 filings 노출 (limit 50 — 3년 × 4분기 + 결산 + 정정 충분).
        data["detail"] = {
            "annual_summary": latest_summary,
            "latest_decisions": effective_details[:50],
            "decision_count": sum(1 for d in effective_details if not _is_cancelled(d)),
            "raw_decision_count": len(details),
        }
        # alotMatter (사업보고서) vs filings 합산 mismatch warning
        if latest_summary and latest_summary.get("source") == "alotMatter":
            alot_dps = int(latest_summary.get("cash_dps") or 0)
            # 해당 사업연도 bucket 결정 공시 합산 (정정/재공시 dedup 후 — 자회사는 이미 제외)
            year_eff = _effective_decisions([d for d in details if _bucket_fiscal_year(d, fiscal_end_month) == target_year], end_month=fiscal_end_month)
            decisions_dps = sum(int(d.get("dps_common") or 0) for d in year_eff)
            if alot_dps and decisions_dps and abs(alot_dps - decisions_dps) > max(1, alot_dps * 0.05):
                warnings.append(f"⚠ {target_year}년 사업보고서 alotMatter DPS({alot_dps:,}원)와 배당결정 공시 합산 DPS({decisions_dps:,}원) 불일치 — 정정 또는 신규 결정 누락 가능성, latest_decisions 원문 검토 권장.")

    evidence_refs: list[EvidenceRef] = []
    if latest_summary:
        src = latest_summary.get("source")
        if src == "alotMatter":
            evidence_refs.append(
                EvidenceRef(
                    evidence_id=f"ev_dividend_api_{selected['corp_code']}_{target_year}",
                    source_type=SourceType.DART_API,
                    section="alotMatter",
                    note=f"{selected.get('corp_name', '')} {target_year}년 사업보고서 배당 요약 (DART OpenAPI)",
                )
            )
        elif src == "decisions":
            evidence_refs.append(
                EvidenceRef(
                    evidence_id=f"ev_dividend_decisions_{selected['corp_code']}_{target_year}",
                    source_type=SourceType.DART_XML,
                    section="현금ㆍ현물배당결정 합산",
                    note=f"{target_year}년 배당결정 공시 {latest_summary.get('decision_count', 0)}건 합산",
                )
            )
    if latest_decision and latest_decision.get("rcept_no"):
        evidence_refs.append(
            EvidenceRef(
                evidence_id=f"ev_dividend_{latest_decision['rcept_no']}",
                source_type=SourceType.DART_XML,
                rcept_no=latest_decision["rcept_no"],
                rcept_dt=format_iso_date(latest_decision.get("rcept_dt", "")),
                report_nm=latest_decision.get("report_name", ""),
                section="현금ㆍ현물배당결정",
                note=f"{latest_decision.get('dividend_type', '')} / DPS {latest_decision.get('dps_common', 0):,}원",
            )
        )

    # 선배당-후결의 시그널 evidence (배당기준일결정/주주명부폐쇄 공시).
    for notice in record_date_notices[:3]:
        if not notice.get("rcept_no"):
            continue
        evidence_refs.append(
            EvidenceRef(
                evidence_id=f"ev_record_date_{notice['rcept_no']}",
                source_type=SourceType.DART_XML,
                rcept_no=notice["rcept_no"],
                rcept_dt=format_iso_date(notice.get("rcept_dt", "")),
                report_nm=notice.get("report_nm", ""),
                section="배당기준일결정",
                note="선배당-후결의 신정관 채택 시그널 (2024 자본시장법 시행령)",
            )
        )

    warnings.extend(read_failed)
    status = status_from_filing_meta(filing_meta)
    if filing_meta["no_filing"]:
        warnings.append(f"조사 구간 ({start_ymd}~{end_ymd}) 내 배당결정 공시 없음 + 사업보고서 배당 요약도 비어 있어 무배당으로 본다 (정상)")
    if scope == "history" and len(history) < max(1, years):
        warnings.append("요청한 연수보다 완료 사업연도 수가 적어, 조회 가능한 최근 완료 사업연도만 반환한다.")

    data["usage"] = build_usage(client.api_call_snapshot() - _calls_start)
    timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
    data["timings_ms"] = timings_ms

    if scope == "summary":
        next_actions = [
            "history scope로 최근 3년 배당 추이 확인",
            "detail scope로 최근 배당 결정 공시 확인",
            "treasury_share로 자사주 매입·소각까지 포함한 주주환원 확인",
        ]
    else:
        next_actions = ["ownership_structure와 함께 보면 주주환원 맥락이 더 잘 보인다."]

    return ToolEnvelope(
        tool="dividend_disclosure",
        status=status,
        subject=selected.get("corp_name", company_query),
        warnings=warnings,
        data=data,
        evidence_refs=evidence_refs,
        next_actions=next_actions,
    ).to_dict()
