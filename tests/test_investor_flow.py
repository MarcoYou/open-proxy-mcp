import asyncio
from datetime import date

import pytest

from open_proxy_mcp.services import investor_flow as flow


def request(**changes):
    args = dict(
        company="",
        investor="외국인",
        group_by="stock",
        universe="",
        bucket="",
        since="",
        as_of="",
        freq="",
        sort="금액",
        limit=50,
        trading_days=0,
    )
    return asyncio.run(flow.build_flow(**(args | changes)))


def test_missing_middle_session_blocks_ranking(monkeypatch):
    day = date(2026, 11, 27)

    def read(sql, params):
        assert sql == flow.CALENDAR  # A ranking must never run on an incomplete window.
        return [(date(2022, 1, 3), day, day, day, 20, 19, day, ["feed"])]

    monkeypatch.setattr(flow.db, "pg_rows", read)
    p = request(trading_days=20)
    assert p["status"] == "no_data" and "19/20" in p["warnings"][0]


@pytest.mark.parametrize(
    "args",
    [
        {"as_of": "20260231"},
        {"since": "20261102", "trading_days": 20},
        {"investor": "기타"},
        {"group_by": "unknown"},
        {"limit": 0},
    ],
)
def test_reject_invalid_requests_before_query(monkeypatch, args):
    def unexpected(*args):
        pytest.fail("unexpected database read")

    monkeypatch.setattr(flow.db, "pg_rows", unexpected)
    assert (request(**args))["status"] == "invalid"


def test_quantity_ranking_keeps_signed_amount_and_source(monkeypatch):
    day = date(2026, 11, 27)

    def read(sql, params):
        if sql == flow.CALENDAR:
            return [(day, day, day, day, 1, 1, None, ["일별 수급"])]
        assert "net_shares DESC" in sql and "sum(f.institution_krw)" in sql
        assert "은행" in params and "KS" in params
        return [(None, "000001", -3500, 4, 1, 52)]

    monkeypatch.setattr(flow.db, "pg_rows", read)
    p = request(investor="기관", universe="코스피", bucket="은행", sort="수량", limit=1)
    (row,) = p["data"]["rows"]
    assert (row["net_krw"], row["net_shares"]) == (-3500, 4)
    text = flow.render_flow(p)
    assert "일별 수급" in text and "-3,500" in text and "52행" in text
