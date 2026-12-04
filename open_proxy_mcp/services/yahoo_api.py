"""Read daily closes or reported quarterly income directly from Yahoo Finance."""
import math
from datetime import datetime, time, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from open_proxy_mcp.dart.client import throttle_web_request
from open_proxy_mcp.services.trading_screen import _rate_downsample

_BASE = "https://query1.finance.yahoo.com"
_FIELDS = {"quarterlyTotalRevenue": "revenue", "quarterlyOperatingIncome": "operating_income"}


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


class YahooRateLimit(Exception):
    """The upstream explicitly asked the caller to slow down."""


async def _request(path, params, envelope):
    await throttle_web_request("yahoo_finance_api")
    async with httpx.AsyncClient(timeout=12, headers={"User-Agent": "OpenProxy MCP"}) as client:
        response = await client.get(_BASE + path, params=params)
    if response.status_code == 429:
        raise YahooRateLimit
    if response.status_code in (400, 404):
        error = response.json()[envelope].get("error") or {}
        if response.status_code == 404 and error.get("code") == "Not Found":
            return []
        if (response.status_code == 400 and envelope == "chart" and error.get("code") == "Bad Request"
                and (error.get("description") or "").startswith("Data doesn't exist for startDate = ")):
            return []
    response.raise_for_status()
    body = response.json()[envelope]
    if body.get("error"):
        raise ValueError("Yahoo Finance returned an error")
    return body["result"] or []


def _closes(result, symbol, start, end, freq, yield_index):
    if not result:
        return None, []
    item = result[0]
    meta = item["meta"]
    if meta["symbol"].upper() != symbol:
        raise ValueError("Yahoo returned a different symbol")
    unit = "%" if yield_index else ("pt" if meta["instrumentType"] == "INDEX" else meta.get("currency"))
    timestamps = item.get("timestamp") or []
    if not timestamps:
        return unit, []
    closes = item["indicators"]["quote"][0]["close"]
    series = []
    zone = ZoneInfo(meta["exchangeTimezoneName"])
    for stamp, close in zip(timestamps, closes, strict=True):
        day = datetime.fromtimestamp(stamp, zone).date()
        if start <= day <= end and number(close) is not None:
            series.append({"asof": day.strftime("%Y%m%d"), "date": day.isoformat(), "close": close})
    sampled = _rate_downsample(series, freq)
    return unit, [{"date": observation["date"], "close": observation["close"]} for observation in sampled]


def _quarterly(result, symbol, start, end):
    rows = {}
    for series in result:
        if symbol not in series["meta"]["symbol"]:
            raise ValueError("Yahoo returned a different symbol")
        field = series["meta"]["type"][0]
        if field not in _FIELDS:
            continue
        for fact in series.get(field) or []:
            if not fact or fact.get("periodType") != "3M":
                continue
            day = fact["asOfDate"]
            amount = number((fact.get("reportedValue") or {}).get("raw"))
            if amount is None or not start.isoformat() <= day <= end.isoformat():
                continue
            # Pair only amounts reported for the same quarter in the same currency.
            currency = fact.get("currencyCode")
            row = rows.setdefault((day, currency), {"date": day, "currency": currency,
                                                    "revenue": None, "operating_income": None})
            row[_FIELDS[field]] = amount
    ordered = sorted(rows.values(), key=lambda row: (row["date"], row["currency"] or ""))
    currencies = {row["currency"] for row in ordered}
    return (currencies.pop() if len(currencies) == 1 else None), ordered


async def observations(symbol, financials, start, end, freq, *, yield_index):
    utc = timezone.utc
    symbol_path = quote(symbol, safe="")
    params = {"period1": int(datetime.combine(start, time.min, utc).timestamp()),
              "period2": int(datetime.combine(end + timedelta(days=1), time.min, utc).timestamp())}
    if financials:
        params.update({"symbol": symbol, "type": ",".join(_FIELDS)})
        result = await _request(f"/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol_path}",
                                params, "timeseries")
        return _quarterly(result, symbol, start, end)
    # Resample only eligible sessions. A weekly/monthly bar can include days after an as-of date.
    params["interval"] = "1d"
    result = await _request(f"/v8/finance/chart/{symbol_path}", params, "chart")
    return _closes(result, symbol, start, end, freq, yield_index)
