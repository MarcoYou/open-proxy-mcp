import asyncio
import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from scripts import ecos_macro_history as collector
from open_proxy_mcp.macro_series import SERIES
from open_proxy_mcp.services import macro_history


def _row():
    return {"STAT_CODE": "731Y001", "ITEM_CODE1": "0000001", "UNIT_NAME": "원",
            "TIME": "20261030", "DATA_VALUE": "1380.35"}


@pytest.mark.parametrize("kind", ["ok", "unit", "duplicate", "truncated", "date"])
def test_ecos_identity_and_completeness(kind):
    row = _row()
    if kind == "unit":
        row["UNIT_NAME"] = "달러"
    if kind == "date":
        row["TIME"] = "2026103"
    rows = [row, row] if kind == "duplicate" else [row]
    raw = json.dumps({"StatisticSearch": {"row": rows, "list_total_count": 2 if kind == "truncated" else len(rows)}}).encode()
    args = raw, SERIES["usdkrw"], date(2026, 10, 1), date(2026, 10, 31)
    if kind == "ok":
        assert collector.parse(*args) == {date(2026, 10, 30): Decimal("1380.35")}
    else:
        with pytest.raises(ValueError):
            collector.parse(*args)


@pytest.mark.parametrize("status", [401, 429, 503])
def test_error_stops_at_first_http_request(status):
    calls = []
    def handler(req):
        calls.append(req)
        return httpx.Response(status)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError) as err:
            collector.collect(client, "TEST_SECRET_SENTINEL", date(2026, 11, 2), {}, False)
    assert len(calls) == 1 and "TEST_SECRET_SENTINEL" not in str(err.value)


def test_spread_uses_matched_observations_and_bp(monkeypatch):
    rows = [("ktb3", date(2020, 1, 2), Decimal("2.45")), ("corp3aa", date(2020, 1, 2), Decimal("3.12")),
            ("corp3aa", date(2020, 1, 3), Decimal("3.30"))]
    monkeypatch.setattr(macro_history.db, "pg_rows", lambda *_: rows)
    p = asyncio.run(macro_history.build_macro("회사채 금리차", "20200101", "20200201"))
    assert p["data"]["series"] == [{"asof": "20200102", "value": 67.0}]
    assert p["data"]["unit"] == "bp"


@pytest.mark.parametrize(("query", "code", "title", "cycle", "source", "display"), [
    ("미국 실질 GDP", "GDPC1", "Real Gross Domestic Product", "Q", "FRED", "2026년 3분기"),
    ("icsa", "ICSA", "Initial Claims", "W", "FRED", "2026-07-01"),
    ("서울 아파트 매매거래량", "transactions_apt_seoul", "서울 아파트 매매거래량", "M", "KOSIS 한국부동산원", "2026-07"),
])
def test_extended_history_preserves_original_period_and_source(monkeypatch, query, code, title, cycle, source, display):
    def read(sql, params=()):
        if "extra_catalog" in sql:
            return [(code, title, "unit", cycle, source)]
        assert params[0] == code
        return [(code, date(2026, 7, 1), 0), (code, date(2026, 7, 2), None)]

    monkeypatch.setattr(macro_history.db, "pg_rows", read)
    payload = asyncio.run(macro_history.build_macro(query, "20260701", "20260930", "daily"))
    assert payload["data"]["freq"] == {"Q": "quarterly", "W": "weekly", "M": "monthly"}[cycle]
    assert payload["data"]["latest"] == {"asof": "20260701", "value": 0.0}
    output = macro_history.render_macro(payload)
    assert display in output and source in output


def test_catalog_includes_builtins_and_available_extensions(monkeypatch):
    monkeypatch.setattr(macro_history.db, "pg_rows", lambda *_: [("GDPC1", "Real GDP", "USD", "Q", "FRED")])
    catalog = asyncio.run(macro_history.build_macro())["data"]["catalog"]
    assert catalog["GDPC1"] == "미국 실질 GDP" and catalog["ktb3"] == "국고채 3년"


def test_ten_year_weekly_change_uses_fred_history_outside_display_window(monkeypatch):
    monday, friday = date(2026, 11, 30), date(2026, 12, 4)
    def read(sql, params=()):
        if "extra_catalog" in sql:
            return [("DGS10", "Treasury", "Percent", "D", "FRED")]
        assert params == ("DGS10", date(2026, 11, 23), friday)
        return [("DGS10", date(2026, 11, 27), Decimal("4.936")),
                ("DGS10", monday, Decimal("5.001")), ("DGS10", friday, Decimal("5.022"))]
    monkeypatch.setattr(macro_history.db, "pg_rows", read)
    p = asyncio.run(macro_history.build_macro("DGS10", "20261130", "20261204", "weekly"))
    assert p["data"]["weekly_changes"] == {"2026-12-04": {"base_date": "2026-11-27", "change_bp": 8.6}}
    assert p["data"]["unit"] == "%"
    assert p["data"]["observations"] == 2 and p["data"]["series"] == [{"asof": "20261204", "value": 5.022}]
    assert "| 2026-12-04 | 5.02 | +8.60 |" in macro_history.render_macro(p)
