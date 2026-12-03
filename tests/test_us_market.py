import asyncio

import pytest

from open_proxy_mcp.services import us_market


def run(symbol, scope="us_price", **kwargs):
    return asyncio.run(us_market.build_us_market(symbol, scope, **kwargs))


@pytest.mark.parametrize(("symbol", "scope", "suffix"), [
    ("BRK.B", "us_price", "BRK-B/"), ("나스닥 종합", "us_price", "%5EIXIC/"),
    ("엔비디아", "us_financials", "NVDA/financials/"),
])
def test_public_source_links(monkeypatch, symbol, scope, suffix):
    monkeypatch.delenv("OPM_YAHOO_MCP_PORT", raising=False)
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
    monkeypatch.delenv("OPM_YAHOO_MCP_PORT", raising=False)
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
