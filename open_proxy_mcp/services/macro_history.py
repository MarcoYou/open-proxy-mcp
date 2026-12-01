"""ECOS 원계열과 동일 거래일 회사채 스프레드를 조회한다."""
import asyncio
from datetime import datetime, timedelta, timezone

from open_proxy_mcp import db
from open_proxy_mcp.macro_series import SERIES, SPREAD, SPREAD_LABEL, resolve
from open_proxy_mcp.services.trading_screen import _norm_dd, _rate_downsample, _to_date

NOTE = "관측일은 통계의 대상 기간입니다. 값은 최신 공표본이며 최초 발표일·당시 공표값을 재현하지 않습니다."


async def build_macro(name="", since="", as_of="", freq=""):
    code = resolve(name)
    catalog = {key: s.label for key, s in SERIES.items()} | {SPREAD: SPREAD_LABEL}
    base = {"tool": "trading_data", "subject": name or "매크로 지표"}
    if not name:
        return {**base, "status": "ok", "data": {"scope": "macro", "catalog": catalog}}
    if not code:
        return {**base, "status": "invalid", "warnings": ["조회 가능한 지표: " + ", ".join(catalog.values())]}
    lo, hi = _norm_dd(since), _norm_dd(as_of)
    if lo is None or hi is None or (lo and hi and lo > hi):
        return {**base, "status": "invalid", "warnings": ["조회 시작일과 종료일을 확인하세요."]}
    end = _to_date(hi) if hi else datetime.now(timezone(timedelta(hours=9))).date()
    start = _to_date(lo) if lo else end - timedelta(days=365)
    cycle = "D" if code == SPREAD else SERIES[code].cycle
    if cycle == "M":
        start = start.replace(day=1)
    if freq and freq not in ("daily", "weekly", "monthly"):
        return {**base, "status": "invalid", "warnings": ["freq는 daily, weekly, monthly 중 선택하세요."]}
    inputs = ["corp3aa", "ktb3"] if code == SPREAD else [code]
    # 초도 백필 뒤 원천이 정정한 값은 같은 관측일의 새 판으로 저장한다.
    rows = await asyncio.to_thread(db.pg_rows, """
        SELECT DISTINCT ON (series,period) series, period, value FROM ecos_macro_obs
        WHERE series=ANY(%s) AND period BETWEEN %s AND %s ORDER BY series,period,observed_at DESC
    """, (inputs, start, end))
    if rows is None:
        return {**base, "status": "db_error", "warnings": ["ECOS 저장분을 읽지 못했습니다."]}
    values = {key: {} for key in inputs}
    for series, period, value in rows:
        values[series][period] = value
    if code == SPREAD:
        corp, gov = values["corp3aa"], values["ktb3"]
        observations = {d: (corp[d] - gov[d]) * 100 for d in corp.keys() & gov.keys()}
    else:
        observations = values[code]
    if not observations:
        return {**base, "status": "no_data", "warnings": ["해당 기간에 관측값이 없습니다."]}
    points = [{"asof": d.strftime("%Y%m%d"), "value": float(observations[d])} for d in sorted(observations)]
    interval = "monthly" if cycle == "M" else freq or ("weekly" if len(points) > 300 else "daily")
    sampled = _rate_downsample(points, interval)
    return {**base, "status": "ok", "subject": catalog[code], "warnings": [NOTE],
            "data": {"scope": "macro", "indicator": code, "unit": "bp" if code == SPREAD else SERIES[code].unit,
                     "source": "한국은행 ECOS", "native_freq": "monthly" if cycle == "M" else "daily",
                     "freq": interval, "latest": points[-1], "from": points[0]["asof"], "observations": len(points),
                     "series": sampled}}


def render_macro(payload):
    data = payload["data"]
    if "catalog" in data:
        return "# 매크로 지표\n\n" + "\n".join(f"- {label} ({key})" for key, label in data["catalog"].items())
    monthly = data["native_freq"] == "monthly"
    lines = [f"# {payload['subject']} · {data['unit']}", "", "| 관측 기간 | 값 |", "|---|---:|"]
    for row in reversed(data["series"][-24:]):
        day = _to_date(row["asof"])
        label = day.strftime("%Y-%m" if monthly else "%Y-%m-%d")
        lines.append(f"| {label} | {row['value']:,} |")
    return "\n".join([*lines, "", f"한국은행 ECOS · 최근 표시 {min(24, len(data['series']))}개 · {NOTE}"])
