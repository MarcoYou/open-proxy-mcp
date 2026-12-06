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


def test_disconnected_optional_wrapper_uses_direct_yahoo(monkeypatch):
    monkeypatch.setenv("OPM_YAHOO_MCP_PORT", "invalid-port")
    async def direct(symbol, financials, start, end, freq, **kwargs):
        assert symbol == "MSFT" and not financials
        return "USD", [{"date": "2026-11-17", "close": 136.75}]
    monkeypatch.setattr(us_market.yahoo_api, "observations", direct)
    payload = run("MSFT", since="20261116", as_of="20261117")
    assert payload["status"] == "ok" and payload["data"]["series"][0]["close"] == 136.75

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
    from datetime import date
    unit, raw_rows = asyncio.run(us_market.yahoo_api.observations(
        "TSM", True, date(2026, 1, 1), date(2026, 9, 30), "quarterly", yield_index=False))
    p = {"subject": "TSM", "status": "ok", "data": {"source": "Yahoo Finance",
         "scope": "us_financials", "unit": unit, "series": raw_rows}}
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


def test_financial_summary_uses_only_announced_values_for_same_symbol():
    import json
    from open_proxy_mcp.services.yahoo_api import _reported_quarters

    def quarter(day, revenue):
        return {"endDate": {"fmt": day}, "totalRevenue": {"raw": revenue, "fmt": str(revenue)},
                "operatingIncome": {}, "netIncome": {"raw": 55, "fmt": "55"}}

    report = {"price": {"symbol": "NVDA"}, "earningsGaap": {"financialCurrency": "USD",
              "earningsChart": {"quarterly": [
                  {"periodEndDate": {"fmt": "2026-07-31"}, "reportedDate": {"fmt": "2026-08-26"}},
                  {"periodEndDate": {"fmt": "2026-10-31"}, "reportedDate": {"fmt": "2026-11-17"}}]}},
              "incomeStatementHistoryQuarterly": {"incomeStatementHistory": [
                  quarter("2026-07-31", 100), quarter("2026-10-31", 120)]}}
    contents = json.dumps({"body": json.dumps({"quoteSummary": {"result": [report]}})})
    html = f'<script data-url="/quoteSummary/NVDA">{contents}</script>'
    assert list(_reported_quarters(html, "NVDA", "2026-01-01", "2026-11-01")) == [
        {"date": "2026-07-31", "currency": "USD", "revenue": 100, "operating_income": None}]
    assert not list(_reported_quarters(html, "MSFT", "2026-01-01", "2026-12-01"))


def test_currency_chart_keeps_missing_operating_income_and_full_precision_table():
    from open_proxy_mcp.services.chart_images import render_chart

    payload = {"data": {"scope": "us_financials", "symbol": "TEST", "unit": "USD", "series": [
        {"date": "2026-06-30", "revenue": 4000, "operating_income": -125},
        {"date": "2026-09-30", "revenue": 5432, "operating_income": None}]}}
    svg, _, view = render_chart("us_market", payload)
    assert svg and len(view["shapes"]) == 3
    native = view["market"]
    assert native["kind"] == "bars" and native["dates"] == ["2026-06-30", "2026-09-30"]
    assert native["series"][1]["points"] == [[0, -0.125], [1, None]]
    assert view["table"]["rows"] == [["2026-09-30", "5,432", "—"], ["2026-06-30", "4,000", "-125"]]


def test_quarterly_fallback_uses_sec_evidence_only_when_source_allows_it(monkeypatch):
    async def limited(*args, **kwargs):
        raise us_market.yahoo_api.YahooRateLimit

    fetched = []

    async def sec_quarters(symbol, start, end):
        fetched.append(symbol)
        ref = {"source": "SEC 정기보고서", "filed": "2026-10-29", "url": "https://www.sec.gov/Archives/example.htm"}
        return [{"date": "2026-09-30", "currency": "USD", "revenue": 1100,
                 "operating_income": 0, "evidence": {"revenue": ref, "operating_income": ref}}]

    monkeypatch.delenv("OPM_YAHOO_LINKS_ONLY", raising=False)
    monkeypatch.delenv("OPM_YAHOO_MCP_PORT", raising=False)
    monkeypatch.setattr(us_market.yahoo_api, "observations", limited)
    monkeypatch.setattr(us_market.us_earnings, "published_quarters", sec_quarters)
    from open_proxy_mcp.tools.trading import us_market as tool

    recovered = asyncio.run(tool("알파벳", "us_financials"))
    chart = recovered.widget_meta["opm/chart"]
    assert "SEC EDGAR · USD" in recovered and chart["svg"]
    assert chart["table"]["rows"][0] == ["2026-09-30", "1,100", "0", "매출 · SEC 정기보고서 / 영업이익 · SEC 정기보고서"]
    assert chart["filingSources"][0]["url"].endswith("example.htm")
    assert [s["sources"] for s in chart["market"]["series"]] == [["SEC"], ["SEC"]]
    for scope in ("us_financials", "us_price"):
        result = asyncio.run(tool("GOOGL", scope, source="yahoo"))
        assert "요청량을 제한" in result.widget_meta["opm/chartStatus"]
    assert fetched == ["GOOGL"]

def test_price_network_failure_uses_alternate_yahoo_host(yahoo_response):
    calls = []
    def respond(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            raise httpx.ReadTimeout("timeout", request=req)
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": "GOOGL", "exchangeTimezoneName": "UTC", "instrumentType": "EQUITY", "currency": "USD"},
            "timestamp": [int(datetime(2026, 11, 17, 18, tzinfo=timezone.utc).timestamp())],
            "indicators": {"quote": [{"close": [100.25]}]}}]}})
    yahoo_response(respond)
    result = run("GOOGL", since="20261117", as_of="20261117", source="yahoo")
    assert calls == ["query1.finance.yahoo.com", "query2.finance.yahoo.com"]
    assert result["data"]["series"] == [{"date": "2026-11-17", "close": 100.25}]


def test_yield_fallback_names_the_observed_rate_and_preserves_actual_observation_date(yahoo_response, monkeypatch):
    requests = []
    def reply(req):
        requests.append(req.url.host)
        return httpx.Response(429)
    yahoo_response(reply)
    async def macro(indicator, since, as_of, freq):
        assert (indicator, since, as_of, freq) == ("DGS10", "20261201", "20261205", "daily")
        return {"status": "ok", "subject": "미국 국채 10년", "data": {"series": [{"asof": "20261203", "value": 5.08}]}}
    monkeypatch.setattr(us_market, "build_macro", macro)
    params = dict(since="20261201", as_of="20261205")
    result = run("^TNX", **params)
    assert result["data"]["symbol"] == "DGS10" and result["data"]["series"] == [{"date": "2026-12-03", "close": 5.08}]
    assert "고정만기" in us_market.render_us_market(result) and "[FRED 원문" in us_market.render_us_market(result)
    assert run("^TNX", source="yahoo", **params)["status"] == "rate_limited"
    assert requests == ["query1.finance.yahoo.com"] * 2


@pytest.mark.parametrize("freq", ["daily", "weekly", "monthly"])
def test_previous_week_bp_uses_unrounded_same_source_holiday_close(yahoo_response, freq):
    # Friday was a holiday. The following Tuesday is the end of the requested window.
    stamps = [datetime(2026, 4, day, 20, tzinfo=timezone.utc) for day in (2, 6, 7, 8)]
    def reply(req):
        assert req.url.params["interval"] == "1d"
        return httpx.Response(200, json={"chart": {"result": [{
            "meta": {"symbol": "^TNX", "instrumentType": "INDEX", "exchangeTimezoneName": "America/Chicago"},
            "timestamp": [int(d.timestamp()) for d in stamps],
            "indicators": {"quote": [{"close": [4.936, 4.932, 5.022, 9.99]}]}}]}})
    yahoo_response(reply)
    params = dict(since="20260406", as_of="20260407", freq=freq)
    p = run("^TNX", **params)
    assert p["data"]["weekly_changes"]["2026-04-07"] == {"base_date": "2026-04-02", "change_bp": 8.6}
    assert p["data"]["series"][-1]["close"] == 5.022
    md = us_market.render_us_market(p)
    assert "2026-04-07 | 5.02 | +8.60" in md
    from open_proxy_mcp.services.chart_images import render_chart
    table = render_chart("us_market", p)[2]["table"]
    assert table["rows"][0] == ["2026-04-07", "5.02", "+8.60"]
    if freq == "daily":
        assert table["rows"][1] == ["2026-04-06", "4.93", "-0.40"]
    from open_proxy_mcp.services.us_comparison import _load, comparison_table
    series = asyncio.run(_load("^TNX", stamps[1].date(), stamps[2].date(), freq))
    columns, rows = comparison_table({"series": [series], "base_day": None, "dates": sorted(series["points"])})
    assert columns[-1].endswith("전주 말 대비 (bp)") and rows[0] == table["rows"][0]


def test_weekly_bp_does_not_bridge_an_unobserved_week_or_year_boundary():
    from datetime import date
    from open_proxy_mcp.services.us_yields import weekly_changes
    year_end, jan4, jan18 = (date.fromisoformat(d) for d in ("2026-12-31", "2027-01-04", "2027-01-18"))
    changes = weekly_changes({year_end: 4.10, jan4: 4.10, jan18: 4.56}, [jan4, jan18])
    assert changes == {"2027-01-04": {"base_date": "2026-12-31", "change_bp": 0}}
