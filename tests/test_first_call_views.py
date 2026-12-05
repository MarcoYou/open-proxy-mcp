from open_proxy_mcp.services.audit_reelection_search import match_rows
from open_proxy_mcp.services.chart_images import _annual_roe
from open_proxy_mcp.tools.decision_views import common_returns


def test_comparison_rebases_each_series_on_first_shared_observation():
    def report(name, rows):
        return {"data": {"target": {"label": name, "n_members": 1},
                         "series": [dict(dd=d, cum_pct=v, bench_cum_pct=b) for d, v, b in rows]}}
    result = common_returns([report("A", [("01", 0, 0), ("02", 50, 10), ("03", 80, 21)]),
                             report("B", [("02", 0, 0), ("03", -4, 0)])], "지수")
    assert result["rows"] == [["02", 0, 0, 0], ["03", 20, -4, 10]]


def test_korean_comparison_uses_common_month_and_native_period():
    from open_proxy_mcp.services.chart_images import render_chart
    days = ["20260225", "20260227", "20260302", "20260331"]
    reports = [{"data": {"target": {"label": name, "n_members": 1}, "series": [
        {"dd": day, "cum_pct": n, "bench_cum_pct": 2*n} for n, day in enumerate(days)
    ]}} for name in ("가", "나")]
    comparison = common_returns(reports, "코스피", month=True)
    _, _, marks = render_chart("compared_returns", comparison)
    market = marks["market"]
    assert market["returnPeriod"] == ["2026-02-27", "2026-03-31"]
    assert market["series"][-1]["benchmark"]
    assert marks["table"]["rows"][-1] == ["2026-03-31", "+1.98", "+1.98", "+3.92"]


def test_audit_search_requires_matching_identity_dates_and_resignation_reason():
    def row(fields):
        return "<TR>" + "".join(f'<TE ACODE="{k}">{v}</TE>' for k, v in fields.items()) + "</TR>"
    elected = row({"ELC_NM": "김이사", "ELC_BTH": "1970.02", "TRM_BGN_DT": "2026.03.22"})
    resigned = row({"DSM_NM": "김이사", "DSM_BTH": "1970.02", "DSM_GBN": "자진사임", "TRM_END_DT": "2026.03.22",
                    "DSM_RSN": "현재 감사위원인 사외이사의 분리선출을 위한 재선임"})
    def match(r):
        return match_rows("<TABLE>" + elected + r + "</TABLE>", "회사", "20260322000001")
    assert "종전 감사위원 명시" in match(resigned)[0]["stage"]
    for before, after in [("1970.02", "1970.03"), ("자진사임", "해임"), ("03.22", "03.23"),
                          ("분리선출을 위한 재선임", "분리선출과 무관")]:
        assert match(resigned.replace(before, after)) == []


def test_roe_uses_twelve_month_values_and_omits_interim():
    rows = [dict(year=2024, reprt_code="11011", period_basis="annual", roe_pct=7),
            dict(year=2025, reprt_code="11011", period_basis="period_6m", roe_pct=3, roe_12m_pct=8),
            dict(year=2026, reprt_code="11012", roe_pct=2)]
    fig, _ = _annual_roe({"subject": "회사", "data": {"yearly": rows}})
    assert list(fig.axes[0].lines[0].get_ydata()) == [7, 8]


def test_quarterly_markdown_offers_the_same_view_without_fetching_twice(monkeypatch):
    import asyncio
    from open_proxy_mcp.tools import financial_metrics as tool
    from open_proxy_mcp.tools._charts import with_chart_output
    from open_proxy_mcp.tools._meeting_views import MeetingText
    from open_proxy_mcp.tools import _charts
    calls = []

    async def build(company, **args):
        calls.append(company)
        return {"status": "ok", "data": {"quarterly": []}}

    async def view(text, name, payload):
        return MeetingText(text, "opm/chart", {"title": name})

    monkeypatch.setattr(tool, "build_financial_metrics_payload", build)
    monkeypatch.setattr(tool, "_render", lambda p: "분기 표")
    monkeypatch.setattr(_charts, "with_trend_view", view)
    result = asyncio.run(with_chart_output(tool.financial_metrics)(company="현대차", format="md", scope="quarterly"))
    assert result == "분기 표"
    assert result.widget_meta["opm/chart"]["title"] == "quarterly_amounts"
    assert calls == ["현대차"]
