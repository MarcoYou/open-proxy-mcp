import asyncio
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from open_proxy_mcp.tools import screening_funnel as funnel
from open_proxy_mcp.services import screener


def screen(**kwargs):
    args = dict(kind="screening_funnel", title="조회", as_of="2026-12-05", sources=["공시"],
                stages=[dict(label="모집단", remaining=5, detail="전체"),
                        dict(label="조건", remaining=2, detail="기준 충족")],
                candidates=[dict(name="기업 가", ticker="000001"), dict(name="기업 나", ticker="000002")])
    return funnel.ScreeningFunnelQuery.model_validate({**args, **kwargs})


def test_screen_only_reads_candidate_caps_on_the_same_prior_close(monkeypatch):
    read = Mock(return_value=[("20261204",)])
    caps = Mock(return_value={"000001": 541407300280})
    monkeypatch.setattr(screener, "pg_rows", read)
    monkeypatch.setattr(screener, "_krx_mktcap_map", caps)
    result = asyncio.run(screen().result())
    view = result.structured_content["screening_funnel"]
    assert view == result.meta["opm/screening-funnel"]
    assert read.call_args.args[1] == ("20261205",)
    caps.assert_called_once_with(["000001", "000002"], "20261204")
    assert view["price_date"] == "2026-12-04"
    assert [row["mktcap_krw"] for row in view["candidates"]] == [541407300280, None]
    assert view["stages"][1]["held"] is None


def test_zero_survivors_need_no_market_lookup(monkeypatch):
    read = Mock(side_effect=AssertionError)
    monkeypatch.setattr(screener, "pg_rows", read)
    stages = [dict(label="모집단", remaining=3, detail="전체"), dict(label="조건", remaining=0, held=1, detail="근거")]
    result = asyncio.run(screen(stages=stages, candidates=[]).result())
    assert result.structured_content["screening_funnel"]["stages"][-1]["held"] == 1
    read.assert_not_called()


@pytest.mark.parametrize("overrides", [
    {"stages": [dict(label="시작", remaining=4, detail="최초"), dict(label="다음", remaining=2, held=3, detail="근거")]},
    {"price_as_of": "2026-12-07"},
    {"candidates": [dict(name="중복", ticker="000001")] * 2},
    {"candidates": [dict(name="회사", ticker="000001", rcept_no="20261208000001")]},
])
def test_inconsistent_dated_populations_are_rejected(overrides):
    with pytest.raises(ValidationError):
        screen(**overrides)


def test_reopen_undated_counts_never_requests_prices(monkeypatch):
    monkeypatch.setattr(funnel, "closing_market_caps", Mock(side_effect=AssertionError))
    query = funnel.ScreeningFunnelQuery.model_validate(dict(kind="screening_funnel",
              stages=[{"label":"전체","count":9},{"label":"통과","count":2}], final=["가", "나"]))
    data = asyncio.run(query.result()).structured_content["screening_funnel"]
    assert data["as_of"] is None and data["price_date"] is None
    assert [s["remaining"] for s in data["stages"]] == [9, 2]
    assert [c["name"] for c in data["candidates"]] == ["가", "나"]
    assert all(c["mktcap_krw"] is None for c in data["candidates"])
