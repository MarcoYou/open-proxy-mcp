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
