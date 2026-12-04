import asyncio
from datetime import datetime, timezone

import httpx

import pytest

from open_proxy_mcp.services import us_market


def run(symbol, scope="us_price", **kwargs):
    return asyncio.run(us_market.build_us_market(symbol, scope, **kwargs))


@pytest.mark.parametrize(("symbol", "scope", "suffix"), [
    ("BRK.B", "us_price", "BRK-B/"), ("나스닥 종합", "us_price", "%5EIXIC/"),
    ("엔비디아", "us_financials", "NVDA/financials/"),
])
def test_public_source_links(monkeypatch, symbol, scope, suffix):
    monkeypatch.setenv("OPM_YAHOO_LINKS_ONLY", "1")
    payload = run(symbol, scope)
    assert payload["status"] == "source_link"
    assert payload["data"]["url"] == "https://finance.yahoo.com/quote/" + suffix
    assert "series" not in payload["data"]


@pytest.mark.parametrize(("symbol", "scope", "params"), [
    ("^TNX", "us_financials", {}), ("../NVDA", "us_price", {}),
    ("MSFT", "us_price", {"since": "20261131"}), ("NVDA", "us_financials", {"freq": "monthly"}),
])
def test_invalid_before_query(symbol, scope, params):
    assert run(symbol, scope, **params)["status"] == "invalid"


def test_treasury_labels_alternative_source(monkeypatch):
    monkeypatch.setenv("OPM_YAHOO_LINKS_ONLY", "1")
    async def macro(code, **kwargs):
        assert code == "DGS10" and kwargs["since"] == "20261116"
        return {"status": "ok", "subject": "미국 국채 10년", "data": {
            "indicator": code, "source": "FRED", "unit": "%", "native_freq": "daily",
            "series": [{"asof": "20261116", "value": 4.2}]}}
    monkeypatch.setattr(us_market, "build_macro", macro)
    payload = run("^TNX", since="20261116")
    assert "series" not in payload["data"]
    assert "fred.stlouisfed.org/series/DGS10" in us_market.render_us_market(payload)


def test_disconnected_wrapper_never_reports_no_data(monkeypatch):
    monkeypatch.setenv("OPM_YAHOO_MCP_PORT", "invalid-port")
    payload = run("MSFT")
    assert payload["status"] == "upstream_error" and "series" not in payload["data"]

@pytest.fixture
def yahoo_response(monkeypatch):
    monkeypatch.delenv("OPM_YAHOO_LINKS_ONLY", raising=False)
    monkeypatch.delenv("OPM_YAHOO_MCP_PORT", raising=False)
    original_client = httpx.AsyncClient
    def serve(handler):
        monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler), **kwargs))
    return serve


def test_direct_closes_use_last_eligible_day(yahoo_response):
    dates = [datetime(2026, 11, day, 21, tzinfo=timezone.utc) for day in (16, 17, 18)]
    def response(request):
        assert request.url.host == "query1.finance.yahoo.com"
        assert request.url.path.endswith("/^TNX") and request.url.params["interval"] == "1d"
        assert request.url.params["period2"] == str(int(dates[2].replace(hour=0).timestamp()))
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": "^TNX", "exchangeTimezoneName": "America/Chicago",
                     "instrumentType": "INDEX", "currency": "USD"},
            "timestamp": [int(d.timestamp()) for d in dates], "indicators": {"quote": [{"close": [4, 4.25, 4.5]}]}}]}})
    yahoo_response(response)
    p = run("^TNX", since="20261116", as_of="20261117", freq="weekly")
    assert p["data"]["unit"] == "%" and p["data"]["series"] == [{"date": "2026-11-17", "close": 4.25}]
    md = us_market.render_us_market(p)
    assert md.index("4.25") < md.index("https://finance.yahoo.com/")


def test_quarterly_facts_preserve_currency_gaps_and_zero(yahoo_response):
    def series(key, values):
        return {"meta": {"type": [key], "symbol": ["TSM"]}, key: [
            {"periodType": typ, "asOfDate": day, "currencyCode": currency, "reportedValue": {"raw": n}}
            for day, currency, n, typ in values]}
    def response(request):
        assert request.url.path.endswith("/timeseries/TSM")
        assert set(request.url.params["type"].split(",")) == {"quarterlyTotalRevenue", "quarterlyOperatingIncome"}
        return httpx.Response(200, json={"timeseries": {"result": [
            series("quarterlyTotalRevenue", [("2026-06-30", "USD", 10, "3M"),
                                             ("2026-09-30", "TWD", 100, "3M")]),
            series("quarterlyOperatingIncome", [("2026-06-30", "USD", 0, "3M"),
                                                ("2026-09-30", "TWD", 70, "12M")])]}})
    yahoo_response(response)
    p = run("TSM", "us_financials", since="20260101", as_of="20260930")
    assert p["status"] == "ok" and p["data"]["unit"] is None
    assert p["data"]["series"] == [
        {"date": "2026-06-30", "currency": "USD", "revenue": 10, "operating_income": 0},
        {"date": "2026-09-30", "currency": "TWD", "revenue": 100, "operating_income": None}]
    md = us_market.render_us_market(p)
    assert "| 2026-09-30 | 100 | — | TWD |" in md


@pytest.mark.parametrize(("http_status", "expected"), [(404, "no_data"), (429, "rate_limited"), (503, "upstream_error")])
def test_direct_upstream_failures(yahoo_response, http_status, expected):
    yahoo_response(lambda req: httpx.Response(http_status, json={"chart": {"error": {"code": "Not Found"}}}))
    assert run("MSFT")["status"] == expected


@pytest.mark.parametrize(("description", "expected"), [
    ("Data doesn't exist for startDate = 1514764800, endDate = 1517443200", "no_data"),
    ("Invalid input parameters", "upstream_error"),
])
def test_chart_bad_request_for_prelisting_window(yahoo_response, description, expected):
    yahoo_response(lambda req: httpx.Response(400, json={
        "chart": {"result": None, "error": {"code": "Bad Request", "description": description}}}))
    assert run("UBER", since="20180101", as_of="20180131")["status"] == expected
