import asyncio
from datetime import date
import json
from pathlib import Path

import pytest

from open_proxy_mcp.services import tax_screen as tax
from open_proxy_mcp.services.tax_screen_history import completed_halves, positions
from open_proxy_mcp.services.tax_screen_sources import parse_indicators


@pytest.fixture(autouse=True)
def mock_owner_evidence(monkeypatch):
    async def add_page(rows):
        for row in rows:
            row["owner"] = {"holders": []}
    monkeypatch.setattr(tax, "add_owner_values", add_page)


def test_actual_kind_indicator_and_changed_column():
    path = Path(__file__).parent / "dart_responses/kind_tax_screen/kospi_pbr_20261207.html"
    html = path.read_text()
    total, rows = parse_indicators(html, "KOSPI", 1, 1)
    assert total == 800
    assert (rows[0]["ticker"], rows[0]["raw_pbr"], rows[0]["pbr_month"]) == ("000650", "42.74", "2026-09")
    with pytest.raises(ValueError, match="PBR"):
        parse_indicators(html.replace(",PBR,PBR</br>", ",PER,PER</br>"), "KOSPI", 1, 1)


def observations(top, outside):
    return [{"industry": "업종", "upper_half": i < top, "outside_bottom_quarter": i < outside} for i in range(6)]


def test_publication_and_tax_status_do_not_follow_one_another():
    day = date(2026, 12, 7)
    def groups(pbr, listed, top, outside, plan=None, dividend=None):
        row = tax.classify({"pbr": pbr, "designated": listed}, observations(top, outside),
                           dividend, None, [], day, plan)
        assert row["legal_status"] == "시행 전"
        assert not {"exempt", "applied"}.intersection(row["groups"])
        return set(row["groups"])
    assert "candidates" not in groups(0.80, True, 3, 6)
    assert "unknown" in groups(0.80, True, 3, 6)
    assert "unknown" in groups(None, True, 3, 6)
    assert {"candidates","borderline","peer"} <= groups(0.79, False, 3, 5)
    assert "borderline" not in groups(0.79, False, 4, 6)
    assert "returns" not in groups(0.79, False, 1, 5, plan={"url": "filing"})
    assert "returns" in groups(0.79, False, 0, 6, dividend={"increased": True})
    assert "returns" not in groups(0.79, True, 1, 6, dividend={"increased": False})
    assert "review" in groups(0.50, True, 2, 5, dividend={"increased": True})


def test_half_year_calculation_and_ties():
    assert completed_halves(date(2026, 12, 7)) == ["202312", "202406", "202412", "202506", "202512", "202606"]
    assert completed_halves(date(2027, 1, 1))[-1] == "202612"
    obs = dict(positions([("a", 9), ("b", 8), ("c", 8), ("d", 2)]))
    assert obs["b"]["upper_half"] is None and obs["b"]["outside_bottom_quarter"] is True
    assert obs["a"]["upper_half"] is True and obs["d"]["outside_bottom_quarter"] is False


def test_outcome_requires_eligible_dated_individual_decision(tmp_path, monkeypatch):
    file = tmp_path / "reviewed.json"
    monkeypatch.setattr(tax, "DECISIONS", file)
    case = dict(ticker="123450", event_date="2028-01-01", decision_date="2028-05-10",
                outcome="exempt", reason="시험용 결정", url="https://www.tt.go.kr/test-decision", authority="시험기관")
    file.write_text(json.dumps([case, {**case,"event_date":"2027-12-31"}]))
    assert tax.decisions(date(2028, 5, 9)) == {}
    assert tax.decisions(date(2028, 5, 10)) == {"123450":[case]}
    file.write_text(json.dumps([{**case,"url":"https://news.example/rumour"}]))
    with pytest.raises(ValueError):
        tax.decisions(date(2028, 5, 10))


@pytest.mark.parametrize("roster_state", ["ok", "missing"])
def test_cross_market_names_missing_prices_and_roster_outage(monkeypatch, roster_state):
    def metric(ticker, name):
        return dict(ticker=ticker,company=name,market="KOSPI",pbr=0.5,pbr_month="2026-09",raw_pbr="0.50")
    async def fake_source(key, loader, ttl=3600):
        if key == "KOSPI":
            return [metric("123450","약칭"),metric("234560","다른회사")]
        if key == "명단KOSPI":
            if roster_state == "missing":
                raise ValueError("KIND unavailable")
            return {"정식상호": {"company":"정식상호", "kind_issuer_id":"12345", "pbr":"0.31"},
                    "상장지표미확인": {"company":"상장지표미확인", "kind_issuer_id":"55555"}}
        if key in tax.REVIEWED:
            return {"version":tax.REVIEWED[key],"url":key}
        return {}
    monkeypatch.setattr(tax.src, "source", fake_source)
    async def run():
        f = tax.TaxFilters(market="KOSPI",group="all")
        result = await tax.screen(f)
        off = await tax.screen(f.model_copy(update={"designated":False}))
        if roster_state == "missing":
            assert result["status"] == "partial" and off["matched"] == 0
            assert all(r["designated"] is None for r in result["rows"])
        else:
            assert off["matched"] == 1 and off["rows"][0]["company"] == "다른회사"
            assert result["rows"][-1]["pbr"] is None and result["rows"][-1]["designated"] is True
            alias = await tax.screen(f.model_copy(update={"company":"정식상호"}))
            row = alias["rows"][0]
            assert row["ticker"] == "123450" and row["designated"] is True
            assert row["pbr"] == 0.5 and row["designation"]["pbr"] == "0.31"
    asyncio.run(run())


def test_decision_follows_the_transaction_even_if_the_share_price_later_rises():
    case = dict(ticker="123450", event_date="2028-01-01", decision_date="2029-03-15",
                outcome="applied", authority="시험기관", reason="검증용")
    row = tax.classify({"pbr": 1.25, "designated": False}, [], None, None, [case], date(2029, 4, 1))
    assert "applied" in row["groups"] and "candidates" not in row["groups"]
    assert row["decisions"] == [case]


def test_historical_cutoff_cannot_use_todays_roster(monkeypatch):
    monkeypatch.setattr(tax, "get_as_of", lambda: "20250101")
    result = asyncio.run(tax.screen(tax.TaxFilters()))
    assert result["status"] == "unavailable"
    assert "rows" not in result


def test_new_decree_requires_review_before_any_claim_of_legal_status(monkeypatch):
    async def changed_source(key, loader, ttl=3600):
        if key == "KOSPI":
            return [dict(company="검증기업", ticker="123450", market=key, pbr=0.45,
                         raw_pbr="0.45", pbr_month="2026-09")]
        if key in tax.REVIEWED:
            version = "새 시행령 판본" if key == tax.src.DECREE else tax.REVIEWED[key]
            return {"url": key, "version": version}
        return {}
    monkeypatch.setattr(tax.src, "source", changed_source)
    view = asyncio.run(tax.screen(tax.TaxFilters(market="KOSPI")))
    assert view["matched"] == 1 and view["legal_check"] == "원문 재검토 필요"
    assert view["status"] == "partial" and view["rows"][0]["legal_status"] == "법령 판본 재확인 필요"
    assert view["warnings"] and not {"applied", "exempt"}.intersection(view["rows"][0]["groups"])


def test_enrich_only_the_filtered_page(monkeypatch):
    pages = []
    async def record_page(rows):
        pages.append([r["ticker"] for r in rows])
    async def sources(key, loader, ttl=3600):
        if key == "KOSPI":
            return [dict(company=str(i), ticker=f"{i:06}", market=key, pbr=i/10, raw_pbr=str(i/10), pbr_month="2026-09")
                    for i in (1, 2, 3, 9)]
        if key in tax.REVIEWED:
            return {"url": key, "version":tax.REVIEWED[key]}
        return {}
    monkeypatch.setattr(tax, "add_owner_values", record_page)
    monkeypatch.setattr(tax.src, "source", sources)
    result = asyncio.run(tax.screen(tax.TaxFilters(market="KOSPI"), offset=1, limit=1))
    assert pages == [["000002"]] and result["matched"] == 3 and result["next_offset"] == 2
