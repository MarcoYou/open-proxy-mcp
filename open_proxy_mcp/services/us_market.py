"""요청 시 미국 시세·기업 손익을 조회하거나 해당 원문을 안내한다."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import quote
from zoneinfo import ZoneInfo

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from open_proxy_mcp.services import sec_edgar, us_earnings, us_yields, yahoo_api
from open_proxy_mcp.services.macro_history import build_macro, render_macro
from open_proxy_mcp.services.trading_screen import _norm_dd, _rate_downsample, _to_date


_ALIASES = {
    **sec_edgar.ALIASES, "버크셔해서웨이B": "BRK-B",
    "S&P500": "^GSPC", "나스닥종합": "^IXIC", "나스닥100": "^NDX", "다우존스": "^DJI",
    "미국국채5년": "^FVX", "미국국채10년": "^TNX", "미국10년물": "^TNX", "미국국채10년물": "^TNX", "미국국채30년": "^TYX",
}
_TREASURY = {"^FVX": "DGS5", "^TNX": "DGS10", "^TYX": "DGS30"}
_INDEXES = {"^GSPC", "^IXIC", "^NDX", "^DJI", "^RUT", "^VIX"}
_INTERVALS = {"daily": "1d", "weekly": "1wk", "monthly": "1mo"}


async def _query(session, tool, symbol, options):
    result = await session.call_tool(tool, {"symbol": symbol, "queryOptions": options})
    if result.is_error:
        detail = " ".join(getattr(block, "text", "") for block in result.content).casefold()
        if "429" in detail or "too many requests" in detail:
            raise yahoo_api.YahooRateLimit
        if "no data found" in detail or "no fundamentals data found" in detail:
            return None
        raise ValueError("upstream tool error")
    return result.structured_content["result"]


async def _sidecar_observations(port, symbol, financials, start, end, freq):
    dates = {"period1": start.isoformat(), "period2": (end + timedelta(days=1)).isoformat()}
    async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (r, w), ClientSession(r, w) as session:
        await session.initialize()
        if financials:
            items = await _query(session, "fundamentalsTimeSeries", symbol,
                                 {**dates, "type": "quarterly", "module": "financials"})
            rows = []
            for item in items or []:
                revenue, profit = yahoo_api.number(item.get("totalRevenue")), yahoo_api.number(item.get("operatingIncome"))
                if item.get("periodType") == "3M" and (revenue is not None or profit is not None):
                    rows.append({"date": item["date"][:10], "revenue": revenue, "operating_income": profit})
            # 시세 통화와 보고 통화는 ADR 등에서 다를 수 있다.
            unit = None
            if rows:
                try:
                    profile = await _query(session, "quoteSummary", symbol, {"modules": ["financialData"]})
                    unit = ((profile or {}).get("financialData") or {}).get("financialCurrency")
                except (ValueError, KeyError):
                    pass
        else:
            result = await _query(session, "chart", symbol, {**dates, "interval": _INTERVALS[freq]})
            if result is None:
                return None, []
            meta = result["meta"]
            if meta["symbol"].upper() != symbol:
                raise ValueError("upstream symbol mismatch")
            unit = "%" if symbol in _TREASURY else "pt" if meta["instrumentType"] == "INDEX" else meta.get("currency")
            zone = ZoneInfo(meta["exchangeTimezoneName"])
            rows = [{"date": datetime.fromisoformat(q["date"].replace("Z", "+00:00")).astimezone(zone).date().isoformat(),
                     "close": q["close"]} for q in result["quotes"] if yahoo_api.number(q.get("close")) is not None]
    return unit, sorted((row for row in rows if start.isoformat() <= row["date"] <= end.isoformat()),
                        key=lambda row: row["date"])


async def _price_observations(symbol, start, end, freq, port):
    if port:
        try:
            with anyio.fail_after(7):
                return await _sidecar_observations(int(port), symbol, False, start, end, freq)
        except yahoo_api.YahooRateLimit:
            raise
        except Exception:
            pass  # The optional local wrapper can be down while Yahoo is reachable.
    return await yahoo_api.observations(symbol, False, start, end, freq, yield_index=symbol in _TREASURY)


async def build_us_market(company, scope, since="", as_of="", freq="", source="auto"):
    symbol = company.strip().upper()
    symbol = _ALIASES.get("".join(symbol.split()), symbol)
    if re.fullmatch(r"[A-Z]{1,5}\.[A-Z]", symbol):
        symbol = symbol.replace(".", "-")
    base = {"tool": "trading_data", "subject": symbol}
    financials = scope == "us_financials"
    is_stock_symbol = re.fullmatch(r"[A-Z]{1,6}(?:-[A-Z])?", symbol)
    if not is_stock_symbol and symbol not in _INDEXES and symbol not in _TREASURY:
        return {"tool": "trading_data", "subject": "미국 시장", "status": "invalid", "warnings": ["미국 종목 티커 또는 지원하는 지수·국채 기호를 입력하세요."]}
    if financials and symbol.startswith("^"):
        return {**base, "status": "invalid", "warnings": ["분기 손익은 기업 종목을 선택하세요."]}
    lo, hi = _norm_dd(since), _norm_dd(as_of)
    if None in (lo, hi) or (lo and hi and lo > hi):
        return {**base, "status": "invalid", "warnings": ["관측 시작일과 종료일을 확인하세요."]}
    end = _to_date(hi) if hi else datetime.now(ZoneInfo("America/New_York")).date()
    if end == date.max:
        return {**base, "status": "invalid", "warnings": ["관측 종료일을 확인하세요."]}
    default_days = 730 if financials else 30
    start = _to_date(lo) if lo else end - timedelta(days=min(default_days, (end - date.min).days))
    if start > end:
        return {**base, "status": "invalid", "warnings": ["시작일이 종료일보다 늦습니다."]}
    freq = freq or ("quarterly" if financials else "daily")
    if (financials and freq != "quarterly") or (not financials and freq not in _INTERVALS):
        return {**base, "status": "invalid", "warnings": ["시세 주기는 daily·weekly·monthly이며 손익은 quarterly입니다."]}
    if not financials and (end - start).days > {"daily": 730, "weekly": 3652, "monthly": 36525}[freq]:
        return {**base, "status": "invalid", "warnings": ["시세 응답이 너무 깁니다. 기간을 줄이거나 더 긴 주기를 선택하세요."]}
    url = f"https://finance.yahoo.com/quote/{quote(symbol, safe='')}/" + ("financials/" if financials else "")
    data = {"scope": scope, "symbol": symbol, "url": url, "from": start.isoformat(), "to": end.isoformat(), "freq": freq}
    port = os.getenv("OPM_YAHOO_MCP_PORT")
    if os.getenv("OPM_YAHOO_LINKS_ONLY") == "1":
        warnings = ["Yahoo Finance 원문 주소입니다. 이 응답에서는 해당 티커의 Yahoo 관측값을 조회하지 않았습니다."]
        if symbol in _TREASURY:
            series = await build_macro(_TREASURY[symbol], since=start.strftime("%Y%m%d"),
                                       as_of=end.strftime("%Y%m%d"), freq=freq)
            if series["status"] == "ok":
                data["official_rate"] = series
            else:
                warnings.append("해당 기간의 FRED 고정만기 금리도 조회하지 못했습니다.")
        return {**base, "status": "source_link", "data": data, "warnings": warnings}
    historic = financials and bool(hi) and end < datetime.now(ZoneInfo("America/New_York")).date()
    if historic and source == "yahoo":
        return {**base, "status": "unavailable_as_of", "data": data, "warnings": [
            "Yahoo의 현재 응답으로는 과거 기준일 당시 공개된 손익 수치를 검증할 수 없습니다."]}
    warnings = []
    sec_fallback = financials and not historic and source == "auto"
    yahoo_failure = None
    try:
        with anyio.fail_after(12 if sec_fallback else 30):
            if historic:
                rows = await us_earnings.published_quarters(symbol, start.isoformat(), end.isoformat())
                unit = None
            elif not financials:
                if symbol == "^TNX":
                    unit, daily = await _price_observations(symbol, us_yields.prior_week_start(start), end, "daily", port)
                    observations = {date.fromisoformat(r["date"]): r["close"] for r in daily}
                    visible = [{"asof": day.strftime("%Y%m%d"), "date": day.isoformat(), "close": value}
                               for day, value in sorted(observations.items()) if start <= day <= end]
                    rows = [{"date": r["date"], "close": r["close"]} for r in _rate_downsample(visible, freq)]
                    data["weekly_changes"] = us_yields.weekly_changes(observations, (date.fromisoformat(r["date"]) for r in rows))
                else:
                    unit, rows = await _price_observations(symbol, start, end, freq, port)
            elif port:
                unit, rows = await _sidecar_observations(int(port), symbol, financials, start, end, freq)
            else:
                unit, rows = await yahoo_api.observations(symbol, financials, start, end, freq,
                                                          yield_index=symbol in _TREASURY)
    except sec_edgar.SecError as exc:
        return {**base, "status": exc.status, "data": data, "warnings": [str(exc)]}
    except Exception as exc:
        if historic:
            return {**base, "status": "upstream_error", "data": data, "warnings": ["SEC 연결에서 응답을 확인하지 못했습니다."]}
        if isinstance(exc, yahoo_api.YahooRateLimit):
            yahoo_failure = "rate_limited"
            warnings.append("Yahoo Finance가 요청량을 제한했습니다. 잠시 후 다시 조회하세요.")
        else:
            yahoo_failure = "upstream_error"
            warnings.append("Yahoo Finance 연결에서 응답을 확인하지 못했습니다.")
        if not (sec_fallback or (source == "auto" and symbol in _TREASURY)):
            return {**base, "status": yahoo_failure, "data": data, "warnings": warnings}
        unit, rows = None, []
    if not rows and source == "auto" and symbol in _TREASURY:
        indicator = _TREASURY[symbol]
        series = await build_macro(indicator, since=start.strftime("%Y%m%d"), as_of=end.strftime("%Y%m%d"), freq=freq)
        if series["status"] == "ok":
            points = [{"date": _to_date(p["asof"]).isoformat(), "close": p["value"]} for p in series["data"]["series"]]
            warnings.append(f"{symbol} 시세를 확인할 수 없어 연준의 고정만기 공표 금리({indicator})를 표시합니다.")
            if indicator == "DGS10":
                data["weekly_changes"] = series["data"].get("weekly_changes", {})
                warnings.append(us_yields.weekly_note(data["weekly_changes"], points[-1]["date"]))
            return {**base, "status": "ok", "subject": series["subject"],
                    "data": {**data, "source": "FRED · 미국 연방준비제도", "symbol": indicator, "unit": "%",
                             "url": f"https://fred.stlouisfed.org/series/{indicator}", "series": points},
                    "warnings": warnings}
        warnings.append(f"같은 기간의 고정만기 공표 금리({indicator})도 확인되지 않았습니다.")
        if yahoo_failure:
            return {**base, "status": yahoo_failure, "data": data, "warnings": warnings}
    sec_only = historic
    if sec_fallback:
        try:
            with anyio.fail_after(18):
                reports = await us_earnings.published_quarters(symbol, start.isoformat(), end.isoformat())
                sec_only = bool(reports) and not rows
                rows = us_earnings.merge_latest(rows, reports, unit)
        except (sec_edgar.SecError, TimeoutError) as exc:
            warnings.append(str(exc) if isinstance(exc, sec_edgar.SecError) else "SEC 공시 조회 시간이 초과됐습니다.")
            if not rows:
                return {**base, "status": getattr(exc, "status", "upstream_error"), "data": data, "warnings": warnings}
    if not rows:
        warnings.append("해당 기간의 SEC 공시에서 분기 손익을 확인하지 못했습니다." if sec_fallback or historic
                        else "해당 기간의 관측값이 없습니다.")
        return {**base, "status": yahoo_failure or "no_data", "data": data, "warnings": warnings}
    has_row_units = all(row.get("currency") for row in rows)
    if financials and has_row_units:
        units = {row["currency"] for row in rows}
        unit = next(iter(units)) if len(units) == 1 else None
    if not unit and not has_row_units:
        warnings.append("일부 값의 단위를 확인하지 못했습니다.")
    if sec_only and any((date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days > 115
                        for a,b in zip(rows,rows[1:])):
        warnings.append("일부 분기의 단독 금액을 확인하지 못해 해당 분기를 건너뛰었습니다.")
    if any(row.get("yahoo_date") for row in rows):
        warnings.append("Yahoo의 월말 표기와 회사 결산일이 다른 분기는 공시로 대조한 결산일을 표시했습니다.")
    if "weekly_changes" in data:
        warnings.append(us_yields.weekly_note(data["weekly_changes"], rows[-1]["date"]))
    if not financials and unit == "pt":
        change = index_period_summary(rows[0]["date"], rows[0]["close"], rows[-1]["date"], rows[-1]["close"])
        if change:
            warnings.append(change)
    has_sec = any(row.get("evidence") or row.get("differences") for row in rows)
    display_source = "SEC EDGAR" if sec_only else ("Yahoo Finance · SEC EDGAR" if has_sec else "Yahoo Finance")
    if financials and rows[-1].get("operating_income") is None:
        warnings.append(f'{rows[-1]["date"][:7]} 영업이익은 조회한 자료에서 확인되지 않았습니다.')
    return {**base, "status": "ok", "data": {**data, "source": display_source, "url": ("https://www.sec.gov/edgar/search/" if sec_only else url), "unit": unit, "series": rows},
            "warnings": warnings}


def format_observation(value, unit):
    if value is None:
        return "—"
    if unit == "pt":
        rounded = Decimal(str(value)).to_integral_value(rounding=ROUND_HALF_UP)
        return f"{rounded:,f}"
    if unit in ("%", "%p"):
        return f"{value:,.2f}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def index_period_summary(start_day, start, end_day, end):
    if start_day == end_day or not start:
        return ""
    return f"{start_day}~{end_day} 등락률 {(end / start - 1) * 100:+.2f}% (반올림 전 종가 기준)"


def render_us_market(payload):
    data = payload.get("data") or {}
    lines = [f"# {payload['subject']}"]
    lines.extend(payload.get("warnings", []))
    if data.get("official_rate"):
        series = data["official_rate"]
        code = series["data"]["indicator"]
        lines += ["", f"[참고 지표 · 미국 국채 고정만기 수익률 (FRED)](https://fred.stlouisfed.org/series/{code})",
                  render_macro(series)]
    if payload["status"] == "ok":
        financials = data["scope"] == "us_financials"
        row_units = financials and not data["unit"] and any("currency" in r for r in data["series"])
        unit = data["unit"] or ("행별 통화" if row_units else "단위 미확인")
        columns = ["결산일", "매출", "영업이익"] if financials else ["날짜", "수익률" if unit == "%" else "종가"]
        if "weekly_changes" in data:
            columns.append("전주 말 대비 (bp)")
        if row_units:
            columns.append("통화")
        has_sec = any(r.get("evidence") for r in data["series"])
        if has_sec:
            columns.append("숫자별 출처")
        lines += ["", f"{data['source']} · {unit}", "| " + " | ".join(columns) + " |",
                  "|" + "---|" + "---:|" * (len(columns) - 1)]
        keys = ("revenue", "operating_income") if financials else ("close",)
        for row in reversed(data["series"][-36:]):
            cells = []
            for key in keys:
                value = row[key]
                if value is None:
                    cells.append("—")
                elif financials:
                    cells.append(f"{value:,.0f}" if float(value).is_integer() else f"{value:,}")
                else:
                    cells.append(format_observation(value, unit))
            if "weekly_changes" in data:
                cells.append(us_yields.bp_cell(data["weekly_changes"], row["date"]))
            if row_units:
                cells.append(row.get("currency") or "미확인")
            if has_sec:
                refs = row.get("evidence", {})
                citations = []
                for k,label in us_earnings.TERM.items():
                    if row[k] is None:
                        continue
                    ref = refs.get(k)
                    if ref and ref.get("nine_month_url"):
                        citations.append(f"{label} [연간]({ref['url']}) − [9개월 누적]({ref['nine_month_url']})")
                        continue
                    citations.append(f"{label} [{ref['source']} · {ref['filed']}]({ref['url']})" if ref else f"{label} Yahoo Finance")
                cells.append(" / ".join(citations))
            lines.append("| " + " | ".join([row["date"], *cells]) + " |")
        for row in data["series"]:
            for difference in us_earnings.difference_labels(row):
                lines.append(difference)
        if len(data["series"]) > 36:
            lines.append("최근 36개 관측을 표시했습니다. 전체 기간은 JSON 응답에서 확인할 수 있습니다.")
    if data.get("url"):
        label = data.get("source", "Yahoo Finance").split(" · ")[0]
        lines += ["", f"[{label} 원문 열기]({data['url']})"]
    return "\n".join(lines)
