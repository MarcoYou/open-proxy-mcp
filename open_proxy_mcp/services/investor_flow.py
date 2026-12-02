"""완결된 거래일의 순매수 원화 금액·주식 수를 거래 당시 종목·업종·시장별로 조회한다."""

import asyncio
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from open_proxy_mcp import db
from open_proxy_mcp.services.company import COMPANY_LOOKUP_NEXT_ACTION, company_not_found_warning
from open_proxy_mcp.services.trading import _quoted_ticker, _resolve_listed
from open_proxy_mcp.services.trading_screen import _norm_dd, _to_date

INVESTORS = {"외국인": "foreign", "기관": "institution", "개인": "individual"}
MARKETS = {"코스피": "KS", "코스닥": "KQ", "KOSPI": "KS", "KOSDAQ": "KQ", "KS": "KS", "KQ": "KQ"}
GROUPS = {
    "stock": "k.ticker",
    "sector": "coalesce(f.wics_industry,iv.industry,'미분류')",
    "market": "CASE f.market WHEN 'KS' THEN '코스피' WHEN 'KQ' THEN '코스닥' END",
}
SORTS = {
    "금액": "net_krw DESC",
    "수량": "net_shares DESC",
    "순매도금액": "net_krw ASC",
    "순매도수량": "net_shares ASC",
}

CALENDAR = """
WITH bounds AS (SELECT min(trd_dd) AS first,max(trd_dd) AS last FROM krx_day WHERE n>0),
wanted AS (
  SELECT trd_dd FROM krx_day,bounds WHERE n>0 AND trd_dd<=coalesce(%s,last)
    AND (%s::date IS NULL OR trd_dd>=%s) ORDER BY trd_dd DESC LIMIT %s
)
SELECT bounds.first,bounds.last,min(w.trd_dd),max(w.trd_dd),count(w.trd_dd),count(p.traded),
       min(w.trd_dd) FILTER (WHERE p.traded IS NULL),array_agg(DISTINCT p.source_name)
FROM bounds LEFT JOIN wanted w ON true LEFT JOIN investor_flow_day p ON p.traded=w.trd_dd
GROUP BY bounds.first,bounds.last
"""


def _day(value):
    normalized = _norm_dd(value)
    if normalized is None:
        raise ValueError
    return _to_date(normalized) if normalized else None


SECTOR_JOIN = """ LEFT JOIN wise_sector_iv iv ON iv.tid=f.tid AND iv.valid_from<=f.traded
                   AND (iv.valid_to IS NULL OR f.traded<iv.valid_to)"""


def coverage_warning(bounds, start, end, trading_days=0):
    first, latest, _, _, expected, complete, missing, _ = bounds
    if not latest or (start and (start < first or start > latest)) or (end and end > latest):
        return "요청 기간이 확인된 거래일 달력 밖입니다. 최신 거래일 " + str(latest)
    if expected and not complete:
        return f"요청 기간에 게시된 수급 원본이 없습니다. 확인된 거래일 0/{expected}일."
    if not expected or expected != complete or (trading_days and expected < trading_days):
        gap = f"첫 누락일 {missing}. " if missing else ""
        return f"요청 구간에서 수급이 확인된 거래일 {complete}/{expected}일. {gap}기간 합계와 순위를 산출할 수 없습니다."
    return ""


async def build_flow(
    company, investor, group_by, universe, bucket, since, as_of, freq, sort, limit, trading_days
):
    base = {"tool": "trading_data", "subject": "투자자별 순매수"}

    def error(status, message):
        return {**base, "status": status, "warnings": [message]}

    if investor not in INVESTORS or group_by not in GROUPS:
        return error(
            "invalid", "investor는 외국인·기관·개인, group_by는 stock·sector·market 중 하나를 지정하세요."
        )
    market = MARKETS.get(universe.strip().upper())
    if universe and not market:
        return error("invalid", "시장은 코스피·코스닥 중 하나를 지정하거나 비우세요.")
    if sort not in SORTS or freq not in ("", "daily") or not 1 <= limit <= 3000:
        return error(
            "invalid",
            "정렬은 금액·수량·순매도금액·순매도수량, freq는 daily 또는 빈 값, limit은 1~3000입니다.",
        )
    try:
        start, end = _day(since), _day(as_of)
    except ValueError:
        return error("invalid", "날짜를 YYYYMMDD 형식으로 지정하세요.")
    if (start and end and start > end) or (start and trading_days) or not 0 <= trading_days <= 3000:
        return error("invalid", "기간은 시작일~끝일 또는 종료일 기준 최근 거래일 수로 지정하세요.")
    if company and group_by != "stock":
        return error("invalid", "개별 종목 조회는 group_by=stock으로 지정하세요.")
    ticker = company.strip()
    if ticker and not re.fullmatch("[0-9A-Z]{6}", ticker):
        corp, early = await _resolve_listed(ticker)
        if early:
            return {**early, "tool": "trading_data"}
        if not corp:
            payload = error("not_found", company_not_found_warning(ticker, listed_only=True))
            payload["next_actions"] = [COMPANY_LOOKUP_NEXT_ACTION]
            return payload
        ticker = _quoted_ticker(corp)[0]
        if not ticker:
            return error("not_found", "이 회사의 거래소 종목코드를 확인할 수 없습니다.")
    window = (trading_days or 1) if not start else None
    bounds = await asyncio.to_thread(db.pg_rows, CALENDAR, (end, start, start, window))
    if not bounds:
        return error("db_error", "수급 수집 달력을 읽지 못했습니다.")
    problem = coverage_warning(bounds[0], start, end, trading_days)
    if problem:
        return error("no_data", problem)
    _, _, lo, hi, expected, _, _, sources = bounds[0]
    group = GROUPS[group_by]
    joins = ""
    filters = ["f.traded BETWEEN %s AND %s"]
    params = [lo, hi]
    if group_by == "stock":
        joins += " JOIN krx_ticker k USING(tid)"
    if group_by == "sector" or bucket:
        joins += SECTOR_JOIN
    for expression, value in (("f.market", market), ("k.ticker", ticker), (GROUPS["sector"], bucket)):
        if value:
            filters.append(expression + "=%s")
            params.append(value)
    owner = INVESTORS[investor]
    point = "f.traded" if freq == "daily" else "NULL::date"
    order = ("1 ASC, " if freq == "daily" else "") + SORTS[sort] + ", 2"
    # Only dictionary-selected SQL expressions are interpolated. All user values are bound.
    sql = f"""SELECT {point} AS day,{group} AS label,sum(f.{owner}_krw) AS net_krw,
              sum(f.{owner}_shares) AS net_shares,count(*) AS observations,count(*) OVER () AS total
              FROM investor_flow_stock f {joins} WHERE {" AND ".join(filters)}
              GROUP BY 1,2 ORDER BY {order} LIMIT %s"""
    rows = await asyncio.to_thread(db.pg_rows, sql, (*params, limit))
    if rows is None:
        return error("db_error", "기간별 순매수를 읽지 못했습니다.")
    if not rows:
        return error("no_data", "선택한 시장·업종·종목에 관측값이 없습니다.")
    count = rows[0][5]
    warnings = []
    if count > limit:
        warnings.append(f"전체 {count}행 중 정렬 순서 앞 {limit}행을 표시합니다.")
    if group_by == "sector" or bucket:
        warnings.append("업종은 거래 당일 WICS 중분류입니다. 당시 분류 이력이 없는 종목은 미분류입니다.")
    return {
        **base,
        "status": "ok",
        "warnings": warnings,
        "data": {
            "scope": "flow",
            "investor": investor,
            "group_by": group_by,
            "freq": freq or "cumulative",
            "since": lo.isoformat(),
            "as_of": hi.isoformat(),
            "trading_days": expected,
            "source": [s for s in sources if s],
            "count": count,
            "rows": [
                {
                    "date": day.isoformat() if day else None,
                    "label": label,
                    "net_krw": int(amount),
                    "net_shares": int(shares),
                    "observations": int(n),
                }
                for day, label, amount, shares, n, _ in rows
            ],
        },
    }


def render_flow(payload):
    d = payload["data"]
    label = "일별" if d["freq"] == "daily" else "누적"
    lines = [
        f"# {d['investor']} {label} 순매수",
        "",
        f"{d['since']} ~ {d['as_of']} · {d['trading_days']}거래일 · {', '.join(d['source'])}",
        "",
        "| 날짜 | 대상 | 순매수 금액(원) | 순매수 수량(주) |",
        "|---|---|---:|---:|",
    ]
    lines.extend(
        f"| {r['date'] or '기간 누적'} | {r['label']} | {r['net_krw']:,} | {r['net_shares']:,} |"
        for r in d["rows"]
    )
    return "\n".join(lines + [""] + payload["warnings"])


async def sector_flow_leaders(market, since, as_of):
    """두 주체의 순위와 원본 완결 여부를 같은 DB 스냅샷에서 읽는다."""
    try:
        end = _day(as_of)
        anchor = end or datetime.now(ZoneInfo("Asia/Seoul")).date()
        start = _day(since) or anchor - timedelta(days=anchor.weekday())
    except ValueError:
        return {"status": "invalid", "warnings": ["날짜를 YYYYMMDD 형식으로 지정하세요."]}
    if start > anchor or market not in ("코스피", "코스닥", "전체"):
        return {"status": "invalid", "warnings": ["조회 기간과 시장을 확인하세요."]}
    market_clause = "" if market == "전체" else " AND f.market=%s"
    params = [end, start, start, None]
    if market_clause:
        params.append(MARKETS[market])
    sql = f"""WITH coverage(first_day,last_day,lo,hi,expected,complete,missing,sources) AS ({CALENDAR})
        SELECT c.*, s.label,s.foreign_krw,s.institution_krw FROM coverage c
        LEFT JOIN LATERAL (
          SELECT {GROUPS["sector"]} AS label, sum(f.foreign_krw) AS foreign_krw,
                 sum(f.institution_krw) AS institution_krw
          FROM investor_flow_stock f {SECTOR_JOIN}
          WHERE c.expected=c.complete AND f.traded BETWEEN c.lo AND c.hi {market_clause}
          GROUP BY 1
        ) s ON true ORDER BY s.label"""
    rows = await asyncio.to_thread(db.pg_rows, sql, tuple(params))
    if not rows:
        return {"status": "db_error", "warnings": ["수급 원본과 거래일 달력을 읽지 못했습니다."]}
    bounds = rows[0][:8]
    problem = coverage_warning(bounds, start, end)
    _, latest, lo, hi, expected, complete, _, sources = bounds
    notes = []
    if not end and latest and latest < anchor:
        notes.append(f"OPM이 확인한 최신 거래일은 {latest}입니다.")
    if problem:
        if end and latest and end > latest and expected and complete < expected:
            notes.append(f"달력에서 확인된 {lo} ~ {hi} 수급 원본은 {complete}/{expected}거래일 게시됐습니다.")
        return {"status": "no_data", "warnings": [f"{market} {start} ~ {anchor} · {problem}", *notes]}
    sectors = [(label, int(foreign), int(institution)) for *_, label, foreign, institution in rows
               if label and label != "미분류"]
    if not sectors:
        return {"status": "no_data", "warnings": ["선택한 시장에서 업종이 확인된 수급 원본이 없습니다.", *notes]}
    leaders = []
    for investor, column in (("외국인", 1), ("기관", 2)):
        peak = max(row[column] for row in sectors)
        if peak <= 0:
            notes.append(f"{investor} 순매수 금액이 양수인 업종이 없습니다.")
        else:
            leaders.extend({"investor": investor, "sector": row[0], "net_krw": peak}
                           for row in sectors if row[column] == peak)
    return {"status": "ok", "warnings": notes, "data": {"market": market, "since": lo.isoformat(),
            "as_of": hi.isoformat(), "trading_days": expected, "sources": sorted(s for s in sources if s),
            "sectors": len(sectors), "leaders": leaders}}
