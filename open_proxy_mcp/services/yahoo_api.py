"""Read daily closes or reported quarterly income directly from Yahoo Finance."""
import json
import math
from datetime import datetime, time, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup, SoupStrainer

from open_proxy_mcp.dart.client import throttle_web_request
from open_proxy_mcp.services.trading_screen import _rate_downsample

_BASE = "https://query1.finance.yahoo.com"
_CHART_BACKUP = "https://query2.finance.yahoo.com"
_FIELDS = {"quarterlyTotalRevenue": "revenue", "quarterlyOperatingIncome": "operating_income"}


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


class YahooRateLimit(Exception):
    """The upstream explicitly asked the caller to slow down."""


async def _request(path, params, envelope):
    # Both hosts serve Yahoo's own chart feed. Retry transport/server failures
    # only. A rate limit or an unknown symbol is a definitive reply.
    hosts = (_BASE, _CHART_BACKUP) if envelope == "chart" else (_BASE,)
    async with httpx.AsyncClient(timeout=7 if envelope == "chart" else 12,
                                 headers={"User-Agent": "OpenProxy MCP"}) as client:
        for host in hosts:
            await throttle_web_request("yahoo_finance_api")
            try:
                response = await client.get(host + path, params=params)
            except httpx.TransportError:
                if host == hosts[-1]:
                    raise
                continue
            if response.status_code < 500 or host == hosts[-1]:
                break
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


def _reported_quarters(html, symbol, start, end):
    scripts = BeautifulSoup(html, "lxml", parse_only=SoupStrainer("script", attrs={"data-url": True}))
    for tag in scripts.select('script[data-url*="quoteSummary"]'):
        envelope = json.loads(tag.string or "{}")
        quotes = json.loads(envelope.get("body", "{}")).get("quoteSummary", {}).get("result") or []
        for summary in quotes:
            earnings = summary.get("earningsGaap") or {}
            unit = earnings.get("financialCurrency")
            if (summary.get("price") or {}).get("symbol") != symbol or not unit:
                continue
            reports = {r.get("periodEndDate", {}).get("fmt"): r.get("reportedDate", {}).get("fmt")
                       for r in earnings.get("earningsChart", {}).get("quarterly", [])}
            for item in summary.get("incomeStatementHistoryQuarterly", {}).get("incomeStatementHistory", []):
                day = item.get("endDate", {}).get("fmt")
                if not (day and start <= day <= end and reports.get(day) and reports[day] <= end):
                    continue
                facts = {}
                for source, dest in [("totalRevenue", "revenue"), ("operatingIncome", "operating_income")]:
                    fact = item.get(source) or {}
                    facts[dest] = number(fact.get("raw")) if fact.get("fmt") not in (None, "", "--") else None
                if any(v is not None for v in facts.values()):
                    yield {"date": day, "currency": unit, **facts}
            return


async def _latest_quarters(symbol, start, end, rows):
    # The public financials page can already contain a newer GAAP quoteSummary
    # while the historical API is still missing the recently released quarter.
    await throttle_web_request("yahoo_finance_api")
    try:
        async with httpx.AsyncClient(timeout=6, headers={"User-Agent": "OpenProxy MCP"}) as client:
            res = await client.get(f"https://finance.yahoo.com/quote/{quote(symbol, safe='')}/financials/")
        res.raise_for_status()
        reported = list(_reported_quarters(res.content, symbol, start.isoformat(), end.isoformat()))
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError):
        return rows
    merged = {(r["date"], r["currency"]): dict(r) for r in rows}
    for fact in reported:
        key = fact["date"], fact["currency"]
        if key not in merged:
            merged[key] = fact
        else:
            for field in ("revenue", "operating_income"):
                if merged[key][field] is None:
                    merged[key][field] = fact[field]
    return sorted(merged.values(), key=lambda r: (r["date"], r["currency"] or ""))


async def observations(symbol, financials, start, end, freq, *, yield_index):
    utc = timezone.utc
    symbol_path = quote(symbol, safe="")
    params = {"period1": int(datetime.combine(start, time.min, utc).timestamp()),
              "period2": int(datetime.combine(end + timedelta(days=1), time.min, utc).timestamp())}
    if financials:
        params.update({"symbol": symbol, "type": ",".join(_FIELDS)})
        result = await _request(f"/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol_path}",
                                params, "timeseries")
        unit, rows = _quarterly(result, symbol, start, end)
        today = datetime.now(ZoneInfo("America/New_York")).date()
        if (today - timedelta(days=7) <= end <= today
                and (not rows or rows[-1]["date"] < (end - timedelta(days=90)).isoformat())):
            rows = await _latest_quarters(symbol, start, end, rows)
            currencies = {row["currency"] for row in rows}
            unit = currencies.pop() if len(currencies) == 1 else None
        return unit, rows
    # Resample only eligible sessions. A weekly/monthly bar can include days after an as-of date.
    params["interval"] = "1d"
    result = await _request(f"/v8/finance/chart/{symbol_path}", params, "chart")
    return _closes(result, symbol, start, end, freq, yield_index)
