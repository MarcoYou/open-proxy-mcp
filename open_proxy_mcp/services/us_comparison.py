"""Compare dated US market observations and public macro series in one view."""
import asyncio
import csv
import io
from datetime import date, datetime, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

import httpx

from . import us_yields
from .macro_history import FRED_NAMES, build_macro
from .trading_screen import _months_back, _norm_dd, _rate_downsample, _to_date, month_base_day, trailing_month
from .us_market import _ALIASES, _TREASURY, build_us_market, format_observation, index_period_summary

FREQUENCIES = {"daily": "일간", "weekly": "주간", "monthly": "월간", "quarterly": "분기"}

INDEX_NAMES = {"^GSPC": "S&P 500", "^IXIC": "나스닥 종합", "^NDX": "나스닥 100",
               "^DJI": "다우존스", "^TNX": "미국 10년물", "^FVX": "미국 5년물", "^TYX": "미국 30년물"}
ALIASES = {**_ALIASES, "SPX": "^GSPC", "SP500": "^GSPC", "NASDAQCOM": "^IXIC", "나스닥": "^IXIC",
           "미국10년물": "^TNX", "미국물가상승률": "CPI_YOY", "CPIYOY": "CPI_YOY", "CPI": "CPI_YOY",
           "CPIAUCNS_YOY": "CPI_YOY", "기준금리": "FEDFUNDS", "미국기준금리": "FEDFUNDS",
           "실효연방기금금리": "FEDFUNDS", **{v.replace(" ", ""): k for k, v in FRED_NAMES.items()}}
MONTHLY = {"CPI_YOY": ("CPIAUCNS", "소비자물가 상승률", "%"),
           "CPIAUCNS": ("CPIAUCNS", "소비자물가지수(비계절조정)", "1982–84=100"),
           "FEDFUNDS": ("FEDFUNDS", "실효 연방기금금리(월평균)", "%")}


def _series(label, unit, source, frequency, points, status="관측값", price=False):
    return dict(label=label, unit=unit, source=source, frequency=frequency, points=points, status=status, price=price)


async def _monthly(code, start, end):
    ident, label, unit = MONTHLY[code]
    first = start.replace(day=1)
    lookback = first.replace(year=first.year - 1) if code == "CPI_YOY" else first
    async with httpx.AsyncClient(timeout=9, follow_redirects=True) as client:
        res = await client.get("https://fred.stlouisfed.org/graph/fredgraph.csv",
                               params={"id": ident, "cosd": lookback.isoformat(), "coed": end.isoformat()})
        res.raise_for_status()
    history = {}
    for row in csv.DictReader(io.StringIO(res.text)):
        raw = row[ident]
        if raw and raw != "." and isfinite(value := float(raw)):
            history[date.fromisoformat(row["observation_date"])] = value
    points = {}
    for day, value in sorted(history.items()):
        if first <= day <= end:
            if code == "CPI_YOY":
                base = history.get(day.replace(year=day.year - 1))
                value = 100 * (value / base - 1) if base else None
            points[day.isoformat()] = value
    return _series(label, unit, f"FRED · {ident}", "월간", points,
                   "공표 지수 전년비" if code == "CPI_YOY" else "공표값")


async def _load(code, start, end, freq):
    if code in MONTHLY:
        return await _monthly(code, start, end)
    if code in FRED_NAMES:
        result = await build_macro(code, start.isoformat(), end.isoformat(), freq)
        if result["status"] != "ok":
            raise ValueError(code)
        data = result["data"]
        points = {_to_date(p["asof"]).isoformat(): p["value"] for p in data["series"]}
        frequency = FREQUENCIES[data["freq"]]
        series = _series(result["subject"], data["unit"], f"FRED · {code}", frequency, points,
                         "공식 추계 · 개정 가능" if code == "GDPC1" else "공표값")
        if "weekly_changes" in data:
            series["weekly_changes"] = data["weekly_changes"]
        return series
    interval = freq or ("monthly" if (end - start).days > 730 else "daily")
    result = await build_us_market(code, "us_price", start.isoformat(), end.isoformat(), interval)
    if result["status"] != "ok":
        raise ValueError(code)
    data = result["data"]
    label = INDEX_NAMES.get(code, code) if data["symbol"] == code else result["subject"]
    series = _series(label, data["unit"] or "단위 미확인", data["source"], FREQUENCIES[interval],
                     {r["date"]: r["close"] for r in data["series"]}, price=data["unit"] not in (None, "%"))
    if "weekly_changes" in data:
        series["weekly_changes"] = data["weekly_changes"]
    return series


async def compare_us(company, since="", as_of="", freq=""):
    codes = [s.strip().upper() for s in company.split(",") if s.strip()]
    codes = list(dict.fromkeys(ALIASES.get("".join(s.split()), s) for s in codes))
    errors = {"status": "invalid", "subject": "미국 지표 비교"}
    if not 2 <= len(codes) <= 4:
        return {**errors, "warnings": ["서로 다른 미국 지표를 2~4개 선택하세요."]}
    month = trailing_month(since)
    lo, hi = _norm_dd("" if month else since), _norm_dd(as_of)
    if lo is None or hi is None or freq not in ("", "daily", "weekly", "monthly"):
        return {**errors, "warnings": ["시작일·종료일 또는 관측 주기를 확인하세요."]}
    now = datetime.now(ZoneInfo("America/New_York"))
    end = _to_date(hi) if hi else now.date()
    macro = any(s in MONTHLY or s in FRED_NAMES for s in codes)
    price_window = (month or not lo) and not macro and not any(s in _TREASURY for s in codes)
    if price_window:
        end = min(end, now.date() - timedelta(days=int(now.hour < 16)))
    if end.year < 3:
        return {**errors, "warnings": ["조회할 수 있는 기간을 벗어났습니다."]}
    if price_window:
        # Fetch a preceding month as well to find a real shared close across holidays and gaps.
        start = _months_back(end, 2)
    elif month:
        start = _months_back(end, 1)
    else:
        start = _to_date(lo) if lo else end - timedelta(days=365 if macro else 30)
    if start > end or start.year < 2:
        return {**errors, "warnings": ["시작일과 종료일을 확인하세요."]}
    fetched = await asyncio.gather(*(_load(s, start, end, "daily" if price_window else freq) for s in codes), return_exceptions=True)
    series, warnings = [], []
    for code, item in zip(codes, fetched):
        if isinstance(item, Exception) or not any(v is not None for v in item["points"].values()):
            warnings.append(f"{code}의 해당 기간 관측값을 확인하지 못했습니다.")
        else:
            series.append(item)
    if len(series) != len(codes):
        return {**errors, "status": "no_data", "warnings": warnings}
    if "CPI_YOY" in codes and "FEDFUNDS" in codes:
        cpi, rate = (series[codes.index(code)]["points"] for code in ("CPI_YOY", "FEDFUNDS"))
        gap = {d: rate[d] - v if v is not None and d in rate else None for d, v in cpi.items()}
        series.append(_series("금리 - 물가", "%p", "월평균 금리 - 전년비 물가", "월간", gap, "공표값 차이"))
    if "CPI_YOY" in codes:
        warnings.append("물가 상승률은 비계절조정 CPI의 전년 동월 대비입니다. 두 달 중 한쪽 지수가 없으면 비워 둡니다.")
    dates = sorted(set.union(*(set(s["points"]) for s in series)))
    base_day = None
    if all(s["price"] for s in series):
        common = [d for d in dates if all(s["points"].get(d) is not None for s in series)]
        base_day = month_base_day(common) if price_window else next(iter(common), None)
        if len(common) < 2 or not base_day or any(s["points"][base_day] == 0 for s in series):
            return {**errors, "warnings": ["수익률을 비교할 공통 시작·종료 거래일을 확인하지 못했습니다."]}
        dates = [d for d in dates if base_day <= d <= common[-1]]
        if price_window:
            if freq in {"weekly", "monthly"}:
                sampled = _rate_downsample([{"asof": d.replace("-", ""), "date": d} for d in dates], freq)
                dates = sorted({base_day, *(row["date"] for row in sampled)})
            for s in series:
                s["points"] = {d: s["points"][d] for d in dates if d in s["points"]}
                s["frequency"] = FREQUENCIES[freq or "daily"]
    notes = [f"조회 기준일 {end.isoformat()} · 자체 추정 없음 · 빈칸은 관측값 없음"]
    for s in series:
        observed = max((d for d in dates if s["points"].get(d) is not None), default=None)
        notes.append(f"{s['label']} · {s['unit']} · {s['frequency']} · {s['source']} · {s['status']} · 최근 {observed or '—'}")
        if observed and "weekly_changes" in s:
            notes.append(us_yields.weekly_note(s["weekly_changes"], observed))
        if not base_day and s["price"] and s["unit"] == "pt" and observed:
            first = next(d for d in dates if s["points"].get(d) is not None)
            change = index_period_summary(first, s["points"][first], observed, s["points"][observed])
            if change:
                notes.append(f"{s['label']} · {change}")
    if base_day:
        notes.insert(0, f"{'최근 한 달 · ' if price_window else ''}{base_day} ~ {dates[-1]} · 공통 거래일 종가 기준 가격 수익률")
        notes.append("수익률은 반올림 전 종가로 계산합니다.")
    return {"status": "ok", "subject": "미국 지표 비교", "data": {"scope": "us_compare",
            "series": series, "dates": dates, "as_of": end.isoformat(), "base_day": base_day}, "warnings": notes + warnings}


def comparison_table(data):
    columns = ["관측 기준일"]
    bases = []
    for s in data["series"]:
        day = data["base_day"]
        if day is None and s.get("price"):
            day = next((d for d in data["dates"] if s["points"].get(d) is not None), None)
        bases.append(day)
        columns.append(f"{s['label']} ({s['unit']})")
        if "weekly_changes" in s:
            columns.append(f"{s['label']} 전주 말 대비 (bp)")
        if day:
            columns.append(f"{s['label']} 수익률 (%)")
    rows = []
    for d in reversed(data["dates"]):
        row = [d]
        for s, base in zip(data["series"], bases):
            v = s["points"].get(d)
            row.append(format_observation(v, s["unit"]))
            if "weekly_changes" in s:
                row.append(us_yields.bp_cell(s["weekly_changes"], d))
            if base:
                ref = s["points"][base]
                row.append("—" if v is None or not ref else f"{100 * (v / ref - 1):+.2f}")
        rows.append(row)
    return columns, rows
