import asyncio

import httpx

from open_proxy_mcp.services import us_comparison, us_earnings
from open_proxy_mcp.services.chart_images import render_chart


def test_official_difference_is_visible_with_sign_and_evidence():
    ref = {"source": "회사 발표 · SEC 첨부", "url": "https://www.sec.gov/Archives/example.htm"}
    market = {"date": "2025-12-31", "currency": "USD", "revenue": 113829000000., "operating_income": 35934000000}
    release = {**market, "revenue": 113828000000, "evidence": {"revenue": ref, "operating_income": ref}}
    row, = us_earnings.merge_latest([market], [release], "USD")
    assert row["revenue"] == market["revenue"] and set(row["differences"]) == {"revenue"}
    assert row["differences"]["revenue"]["reference"] == ref
    label, = us_earnings.difference_labels(row)
    assert "113,829,000,000" in label and "113,828,000,000" in label and label.endswith("+1,000,000")
    assert not us_earnings.merge_latest([market], [{**release, "currency": "EUR"}], "USD")[0].get("differences")


def test_inflation_joins_exact_reference_month_without_interpolating(monkeypatch):
    original = httpx.AsyncClient
    def respond(request):
        code = request.url.params["id"]
        assert code in {"CPIAUCNS", "FEDFUNDS"}
        values = ("2024-09-01,100\n2024-10-01,.\n2025-09-01,103\n2025-10-01,105" if code == "CPIAUCNS"
                  else "2025-09-01,4.0\n2025-10-01,3.8")
        return httpx.Response(200, text=f"observation_date,{code}\n{values}")
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    payload = asyncio.run(us_comparison.compare_us("CPI_YOY,FEDFUNDS", "20250901", "20251031"))
    svg, _, marks = render_chart("us_compare", payload)
    assert svg and marks["table"]["rows"] == [["2025-10-01", "—", "3.80", "—"], ["2025-09-01", "3.00", "4.00", "1.00"]]
    native = marks["market"]
    assert native["dates"] == ["2025-09-01", "2025-10-01"]
    assert native["series"][0]["points"][-1] == (1, None)
    assert native["series"][2]["columns"] == [3]
    assert "자체 추정 없음" in payload["warnings"][0]


def test_indexes_use_shared_base_and_keep_unmatched_close(monkeypatch):
    async def prices(symbol, *args):
        series = [{"date": "2026-10-31", "close": 90}] if symbol == "^IXIC" else []
        series.extend([{"date": "2026-11-02", "close": 100}, {"date": "2026-11-04", "close": 95}])
        if symbol == "^GSPC":
            series.insert(1, {"date": "2026-11-03", "close": 105})
        return {"status": "ok", "subject": symbol, "data": {"symbol": symbol, "source": "Yahoo Finance", "unit": "pt", "series": series}}
    monkeypatch.setattr(us_comparison, "build_us_market", prices)
    data = asyncio.run(us_comparison.compare_us("^IXIC,^GSPC", "20261031", "20261104"))["data"]
    _, rows = us_comparison.comparison_table(data)
    assert data["base_day"] == "2026-11-02"
    assert rows[0] == ["2026-11-04", "95", "-5.00", "95", "-5.00"]
    assert rows[1] == ["2026-11-03", "—", "—", "105", "+5.00"]


def test_index_display_rounds_only_after_calculation():
    from open_proxy_mcp.services.us_market import format_observation
    days = ["2026-11-27", "2026-12-04"]
    points = dict(zip(days, [7297.4902, 7297.0698]))
    data = {"dates": days, "base_day": days[0], "series": [{"unit": "pt", "label": "S&P 500", "points": points}]}
    _, rows = us_comparison.comparison_table(data)
    assert rows[0] == ["2026-12-04", "7,297", "-0.01"] and rows[1][1] == "7,297"
    assert points[days[-1]] == 7297.0698
    assert format_observation(24129.5, "pt") == "24,130" and format_observation(5.022, "%") == "5.02"


def test_mixed_table_shows_returns_and_bp_with_independent_bases():
    days = ["2026-11-27", "2026-12-04"]
    index = {"label": "S&P 500", "unit": "pt", "price": True, "points": dict(zip(days, [7297.49, 7297.0698]))}
    yield_series = {"label": "미국 10년물", "unit": "%", "points": dict(zip(days, [4.936, 5.022])),
                    "weekly_changes": {days[1]: {"base_date": days[0], "change_bp": 8.6}}}
    cols, rows = us_comparison.comparison_table({"series": [index, yield_series], "dates": days, "base_day": None})
    assert "수익률 (%)" in cols[2] and "전주 말 대비 (bp)" in cols[4]
    assert rows == [[days[1], "7,297", "-0.01", "5.02", "+8.60"], [days[0], "7,297", "+0.00", "4.94", "—"]]
