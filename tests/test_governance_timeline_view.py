import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from open_proxy_mcp.tools import governance_timeline as timeline


@pytest.mark.parametrize(("title", "track"), [
    ("공개매수에관한의견표명서", "공개매수"),
    ("소송등의제기ㆍ신청(경영권분쟁소송)", "소송"),
    ("소송등의제기ㆍ신청(일정금액 이상의 청구)", None),
    ("주요사항보고서(유상증자결정)", "주식발행"),
    ("유상증자결정(종속회사의주요경영사항)", None),
    ("정기주주총회결과", "주주총회"),
])
def test_timeline_classifies_issuer_events(title, track):
    assert timeline.classify(title) == track


def test_timeline_returns_multiple_tracks_and_dated_sources(monkeypatch):
    corp = SimpleNamespace(selected={"corp_name": "기업", "corp_code": "123"}, status="ok")
    monkeypatch.setattr(timeline, "resolve_company_query", AsyncMock(return_value=corp))
    holder = {"rcept_no": "20250102000001", "stkrt": "12.34", "repror": "보고자"}
    monkeypatch.setattr(timeline, "get_dart_client", lambda: SimpleNamespace(get_block_holders=AsyncMock(return_value={"list":[holder]})))
    rows = [{"rcept_no":"20250307000011","rcept_dt":"20250307","report_nm":"임시주주총회결과"},
            {"rcept_no":holder["rcept_no"],"rcept_dt":"20250102","report_nm":"주식등의대량보유상황보고서"}]
    scan = AsyncMock(return_value=(rows + rows, ["일부 자료"], None))
    monkeypatch.setattr(timeline, "search_filings_by_report_name", scan)
    out = asyncio.run(timeline.governance_timeline("기업", date(2025,1,1), date(2025,4,1)))
    view = out.structured_content["governance_timeline"]
    assert view == out.meta["opm/governance-timeline"]
    assert [r["receipt"] for r in view["events"]] == [holder["rcept_no"], rows[0]["rcept_no"]]
    assert view["tracks"] == ["지분변동", "주주총회"]
    assert "12.34%" in view["events"][0]["detail"]
    assert "opm/agenda" not in out.meta and view["warnings"] == ["일부 자료"]
