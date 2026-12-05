"""관측 주기와 출처를 유지해 국내외 거시지표를 조회한다."""
import asyncio
from datetime import datetime, timedelta, timezone

from . import us_yields
from open_proxy_mcp import db
from open_proxy_mcp.macro_series import SERIES, SPREAD, SPREAD_LABEL, resolve
from open_proxy_mcp.services.trading_screen import _norm_dd, _rate_downsample, _to_date

NOTE = "관측일은 통계의 대상 기간입니다. 값은 최신 공표본이며 최초 발표일·당시 공표값을 재현하지 않습니다."
FREQUENCIES = {"D": "daily", "W": "weekly", "M": "monthly", "Q": "quarterly"}
FRED_NAMES = {
    **{f"DGS{term}": f"미국 국채 {term}년" for term in (1, 2, 3, 5, 7, 10, 20, 30)},
    **{f"DGS{term}MO": f"미국 국채 {term}개월" for term in (1, 3, 6)},
    "DFII10": "미국 물가연동국채 10년 실질금리", "T10YIE": "미국 10년 기대인플레이션",
    "EFFR": "미국 실효 연방기금금리", "SOFR": "미국 담보부 익일물 조달금리",
    "DTWEXBGS": "미국 명목 광의달러지수", "CPIAUCSL": "미국 소비자물가지수",
    "CPILFESL": "미국 근원 소비자물가지수", "PCEPI": "미국 개인소비지출 물가지수",
    "PCEPILFE": "미국 근원 개인소비지출 물가지수", "UNRATE": "미국 실업률",
    "PAYEMS": "미국 비농업 고용", "INDPRO": "미국 산업생산지수", "RSAFS": "미국 소매·음식서비스 매출",
    "PCEC96": "미국 실질 개인소비지출", "HOUST": "미국 주택 착공", "PPIFIS": "미국 최종수요 생산자물가지수",
    "ICSA": "미국 신규 실업수당 청구", "NFCI": "미국 시카고 연은 금융여건지수",
    "WALCL": "미국 연준 총자산", "GDPC1": "미국 실질 GDP",
}


def _key(name):
    return "".join(name.casefold().split())


async def build_macro(name="", since="", as_of="", freq=""):
    name = name.strip()
    code = resolve(name)
    catalog = {key: s.label for key, s in SERIES.items()} | {SPREAD: SPREAD_LABEL}
    base = {"tool": "trading_data", "subject": name or "매크로 지표"}
    if code:
        cycle, unit = ("D", "bp") if code == SPREAD else (SERIES[code].cycle, SERIES[code].unit)
        source = "한국은행 ECOS"
    else:
        extra = await asyncio.to_thread(db.pg_rows, """
            SELECT code,label,unit,cycle,source FROM public.opm_macro_extra_catalog ORDER BY code
        """)
        if extra is None:
            return {**base, "status": "db_error", "warnings": ["매크로 지표 목록을 읽지 못했습니다."]}
        for ident, title, measure, periodicity, provider in extra:
            label = FRED_NAMES.get(ident, title)
            catalog[ident] = label
            if name and _key(name) in {_key(ident), _key(title), _key(label)}:
                code, cycle, source = ident, periodicity, provider
                unit = "%" if measure == "Percent" else measure
        if not name:
            return {**base, "status": "ok", "data": {"scope": "macro", "catalog": catalog}}
        if not code:
            return {**base, "status": "invalid", "warnings": ["조회 가능한 지표: " + ", ".join(catalog.values())]}
    lo, hi = _norm_dd(since), _norm_dd(as_of)
    if lo is None or hi is None or (lo and hi and lo > hi):
        return {**base, "status": "invalid", "warnings": ["조회 시작일과 종료일을 확인하세요."]}
    end = _to_date(hi) if hi else datetime.now(timezone(timedelta(hours=9))).date()
    start = _to_date(lo) if lo else end - timedelta(days=365)
    if cycle in ("M", "Q"):
        start = start.replace(month=((start.month - 1) // 3 * 3 + 1) if cycle == "Q" else start.month, day=1)
    if freq and freq not in ("daily", "weekly", "monthly"):
        return {**base, "status": "invalid", "warnings": ["freq는 daily, weekly, monthly 중 선택하세요."]}
    if code in SERIES or code == SPREAD:
        inputs = ["corp3aa", "ktb3"] if code == SPREAD else [code]
        rows = await asyncio.to_thread(db.pg_rows, """
            SELECT DISTINCT ON (series,period) series, period, value FROM ecos_macro_obs
            WHERE series=ANY(%s) AND period BETWEEN %s AND %s ORDER BY series,period,observed_at DESC
        """, (inputs, start, end))
    else:
        rows = await asyncio.to_thread(db.pg_rows, """
            SELECT code,period,value FROM public.opm_macro_extra_observations
            WHERE code=%s AND period BETWEEN %s AND %s ORDER BY period
        """, (code, us_yields.prior_week_start(start) if code == "DGS10" else start, end))
    if rows is None:
        return {**base, "status": "db_error", "warnings": [f"{source} 저장분을 읽지 못했습니다."]}
    if code == SPREAD:
        corp = {d: v for series, d, v in rows if series == "corp3aa"}
        gov = {d: v for series, d, v in rows if series == "ktb3"}
        observations = {d: (corp[d] - gov[d]) * 100 for d in corp.keys() & gov.keys()}
    else:
        observations = {d: v for _, d, v in rows if v is not None}
    points = [{"asof": d.strftime("%Y%m%d"), "value": float(v)} for d, v in sorted(observations.items()) if start <= d <= end]
    if not points:
        return {**base, "status": "no_data", "warnings": ["해당 기간에 관측값이 없습니다."]}
    native = FREQUENCIES[cycle]
    interval = native
    if cycle == "D":
        interval = freq or ("weekly" if len(points) > 300 else "daily")
    elif cycle == "W" and freq == "monthly":
        interval = freq
    sampled = points if interval == native else _rate_downsample(points, interval)
    weekly = {}
    if code == "DGS10":
        weekly["weekly_changes"] = us_yields.weekly_changes(observations, (_to_date(p["asof"]) for p in sampled))
    return {**base, "status": "ok", "subject": catalog[code], "warnings": [NOTE],
            "data": {"scope": "macro", "indicator": code, "unit": unit, "source": source, "native_freq": native,
                     "freq": interval, "latest": points[-1], "from": points[0]["asof"], "observations": len(points),
                     "series": sampled, **weekly}}


def render_macro(payload):
    data = payload["data"]
    if "catalog" in data:
        return "# 매크로 지표\n\n" + "\n".join(f"- {label} ({key})" for key, label in data["catalog"].items())
    native = data["native_freq"]
    weekly = data.get("weekly_changes")
    header = "| 관측 기간 | 값 |" + (" 전주 말 대비 (bp) |" if weekly is not None else "")
    lines = [f"# {payload['subject']} · {data['unit']}", "", header, "|---|---:|" + ("---:|" if weekly is not None else "")]
    for row in reversed(data["series"][-24:]):
        day = _to_date(row["asof"])
        label = day.strftime("%Y-%m" if native == "monthly" else "%Y-%m-%d")
        if native == "quarterly":
            label = f"{day.year}년 {(day.month - 1) // 3 + 1}분기"
        value = f"{row['value']:,.2f}" if data["unit"] in ("%", "%p") else f"{row['value']:,}"
        change = f" {us_yields.bp_cell(weekly, day.isoformat())} |" if weekly is not None else ""
        lines.append(f"| {label} | {value} |{change}")
    return "\n".join([*lines, "", f"{data['source']} · 최근 표시 {min(24, len(data['series']))}개 · {NOTE}"])
