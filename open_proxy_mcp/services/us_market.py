"""요청 시 미국 시세·기업 손익을 조회하거나 해당 원문을 안내한다."""
from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from open_proxy_mcp.services import yahoo_api
from open_proxy_mcp.services.macro_history import build_macro, render_macro
from open_proxy_mcp.services.trading_screen import _norm_dd, _to_date


_ALIASES = {
    "애플": "AAPL", "엔비디아": "NVDA", "마이크로소프트": "MSFT", "버크셔해서웨이B": "BRK-B",
    "S&P500": "^GSPC", "나스닥종합": "^IXIC", "나스닥100": "^NDX", "다우존스": "^DJI",
    "미국국채5년": "^FVX", "미국국채10년": "^TNX", "미국국채30년": "^TYX",
}
_TREASURY = {"^FVX": "DGS5", "^TNX": "DGS10", "^TYX": "DGS30"}
_INDEXES = {"^GSPC", "^IXIC", "^NDX", "^DJI", "^RUT", "^VIX"}
_INTERVALS = {"daily": "1d", "weekly": "1wk", "monthly": "1mo"}


async def _query(session, tool, symbol, options):
    result = await session.call_tool(tool, {"symbol": symbol, "queryOptions": options})
    if result.is_error:
        detail = " ".join(getattr(block, "text", "") for block in result.content).casefold()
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


async def build_us_market(company, scope, since="", as_of="", freq=""):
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
    try:
        with anyio.fail_after(30):
            if port:
                unit, rows = await _sidecar_observations(int(port), symbol, financials, start, end, freq)
            else:
                unit, rows = await yahoo_api.observations(symbol, financials, start, end, freq,
                                                          yield_index=symbol in _TREASURY)
    except yahoo_api.YahooRateLimit:
        return {**base, "status": "rate_limited", "data": data,
                "warnings": ["Yahoo Finance가 요청량을 제한했습니다. 잠시 후 다시 조회하세요."]}
    except Exception:
        return {**base, "status": "upstream_error", "data": data,
                "warnings": ["Yahoo Finance 연결에서 응답을 확인하지 못했습니다."]}
    if not rows:
        return {**base, "status": "no_data", "data": data, "warnings": ["해당 기간의 관측값이 없습니다."]}
    has_row_units = all(row.get("currency") for row in rows)
    warnings = [] if unit or has_row_units else ["일부 값의 단위를 확인하지 못했습니다."]
    if financials and rows[-1].get("operating_income") is None:
        warnings.append(f'{rows[-1]["date"][:7]} 영업이익은 조회한 Yahoo 자료에 없습니다.')
    return {**base, "status": "ok", "data": {**data, "source": "Yahoo Finance", "unit": unit, "series": rows},
            "warnings": warnings}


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
        if row_units:
            columns.append("통화")
        lines += ["", f"Yahoo Finance · {unit}", "| " + " | ".join(columns) + " |",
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
                    cells.append(f"{value:,.4f}".rstrip("0").rstrip("."))
            if row_units:
                cells.append(row.get("currency") or "미확인")
            lines.append("| " + " | ".join([row["date"], *cells]) + " |")
        if len(data["series"]) > 36:
            lines.append("최근 36개 관측을 표시했습니다. 전체 기간은 JSON 응답에서 확인할 수 있습니다.")
    if data.get("url"):
        lines += ["", f"[Yahoo Finance 원문 열기]({data['url']})"]
    return "\n".join(lines)
