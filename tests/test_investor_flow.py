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


@pytest.mark.parametrize("coverage", ["complete", "partial", "missing", "outside"])
def test_sector_widget_first_call(monkeypatch, coverage):
    from datetime import timedelta
    import json
    from starlette.testclient import TestClient
    from open_proxy_mcp.server import build_app

    monday, tuesday = date(2026, 11, 30), date(2026, 12, 1)
    complete = {"complete": 2, "partial": 1, "missing": 0, "outside": 2}[coverage]

    def read(sql, params):
        assert "investor_flow_stock" in sql and "GROUP BY 1" in sql
        assert params[1:] == (monday, monday, None, "KS")
        header = (monday, tuesday, monday, tuesday, 2, complete, monday, ["시험 원본"])
        return [(*header, "업종가", 900, -30), (*header, "업종나", 900, 10),
                (*header, "업종다", -40, 700), (*header, "미분류", 9999, 9999)]

    monkeypatch.setattr(flow.db, "pg_rows", read)
    end = tuesday + timedelta(days=1) if coverage == "outside" else tuesday
    query = {"kind": "sector_flows", "as_of": end.isoformat()}
    headers = {"Host": "localhost:8000", "Accept": "application/json, text/event-stream"}
    with TestClient(build_app()) as client:
        resp = client.post("/mcp?opendart=test", headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "display_chart", "arguments": {"query": query}}})
    result = resp.json()["result"]
    assert not result.get("isError")
    report = json.loads(result["structuredContent"]["result"])
    meta = result["_meta"]
    if coverage == "complete":
        assert report["data"]["leaders"] == [
            {"investor": "외국인", "sector": "업종가", "net_krw": 900},
            {"investor": "외국인", "sector": "업종나", "net_krw": 900},
            {"investor": "기관", "sector": "업종다", "net_krw": 700}]
        assert len(meta["opm/chart"]["groups"]) == len(meta["opm/chart"]["table"]["rows"]) == 3
        assert "<svg" in meta["opm/chart"]["svg"]
        assert "업종다 700원" in result["content"][0]["text"]
    else:
        assert report["status"] == "no_data" and "opm/chart" not in meta
        reason = {"partial": "1/2", "missing": "0/2", "outside": "달력 밖"}[coverage]
        assert reason in meta["opm/chartStatus"]


def test_no_positive_sector_no_buy_leader(monkeypatch):
    first = date(2026, 11, 30)
    last = date(2026, 12, 1)
    bounds = (first, last, first, last, 2, 2, None, ["시험 원본"])
    monkeypatch.setattr(flow.db, "pg_rows", lambda *args: [(*bounds, "은행", -30, 0)])
    report = asyncio.run(flow.sector_flow_leaders("전체", "20261130", "20261201"))
    assert report["status"] == "ok" and report["data"]["leaders"] == []
    assert len(report["warnings"]) == 2
