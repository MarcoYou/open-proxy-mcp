"""Financial chart invariants and backwards-compatible MCP content."""
import asyncio
import json
import math

from open_proxy_mcp.services.chart_images import _dividend, _governance, _performance
from open_proxy_mcp.tools._charts import with_chart_output


def test_performance_gap_and_separate_bases():
    payload = {"data": {
        "target": {"label": "A"}, "relative": {"benchmark": "B", "period": {"start": "20260302"}},
        "period": {"start": "20260301", "end": "20260304"}, "coverage": {"dividend": {"basis": "price"}},
        "series": [
            {"dd": "20260301", "cum_pct": 0, "bench_cum_pct": None},
            {"dd": "20260302", "cum_pct": 4, "bench_cum_pct": 0},
            {"dd": "20260303", "cum_pct": 3, "bench_cum_pct": None},
            {"dd": "20260304", "cum_pct": 5, "bench_cum_pct": -1},
        ],
    }}
    fig, summary = _performance(payload)
    assert len(fig.axes) == 2
    bench = fig.axes[1].lines[0].get_ydata()
    assert math.isnan(bench[2]) and bench[1] == 0 and bench[3] == -1
    assert "비교계열 기준일 20260302" in summary


def test_dividend_keeps_classes_missing_and_zero_separate():
    row = {"bsns_year": 2025, "stlm_dt": "2025-12-31", "row_status": "확정", "rcept_no": "test"}
    rows = [
        dict(row, stock_knd_raw="보통주", dps_krw=0),
        dict(row, stock_knd_raw="우선주A", dps_krw=600),
        dict(row, stock_knd_raw="우선주B", dps_krw=None, row_status="항목없음"),
    ]
    payload = {"subject": "A", "data": {"annual": rows}}
    fig, text = _dividend(payload)
    assert sorted(b.get_height() for b in fig.axes[0].patches) == [0, 600]
    assert "우선주B | — | 항목없음" in text
    rows.append(rows[0])
    assert _dividend(payload) is None


def test_governance_missing_is_distinct_from_not_applicable_and_noncompliance():
    rows = [{"label": "A", "prior": "-", "current": "해당 없음"}, {"label": "B", "prior": "○", "current": "×"}]
    _, text = _governance({"data": {"metrics": rows}})
    assert "| A | 미상 | 해당 없음 |" in text
    assert "| B | 준수 | 미준수 |" in text


def test_chart_dispatch_preserves_result_and_skips_images_for_missing_data():
    calls = []
    async def dividend_data(*, scope="firm", format="md"):
        calls.append((scope, format))
        return json.dumps({"status": "ok", "data": {"annual": []}}) if format == "json" else "기존 본문"

    tool = with_chart_output(dividend_data)
    assert asyncio.run(tool()) == "기존 본문"
    result = asyncio.run(tool(format="chart"))
    assert calls == [("firm", "md"), ("firm", "json")]
    assert [b.type for b in result.content] == ["text"]
    assert json.loads(result.structured_content["result"])["data"] == {"annual": []}
    assert "`firm` 조회" in asyncio.run(tool(format="chart", scope="market"))
    assert len(calls) == 2


def test_preferred_dividend_keeps_comparison_style_when_common_stock_is_absent():
    row = {"bsns_year": 2025, "row_status": "확정", "stock_kind": "우선", "dps_krw": 600}
    def style(rows):
        fig, _ = _dividend({"subject": "A", "data": {"annual": rows}})
        bar = next(b for b in fig.axes[0].containers if b.get_label() == "우선").patches[0]
        return bar.get_facecolor(), bar.get_hatch()
    preferred_only = style([row])
    assert preferred_only[1]
    assert preferred_only == style([row, dict(row, stock_kind="보통")])


def test_vote_chart_uses_only_votes_present_and_preserves_conflicting_remarks():
    from open_proxy_mcp.services.chart_images import _vote_results
    items = [
        {"agenda": "A", "passed": "가결", "approval_rate_issued": "75", "remark": "무효",
         "remark_contradicts_pass": True},
        {"agenda": "B", "passed": "부결", "approval_rate_voted": "0"},
    ]
    fig, summary = _vote_results({"subject": "회사", "data": {"results": {"items": items}}})
    assert [bar.get_width() for bar in fig.axes[0].patches] == [0]
    assert "비율 미확인 | 가결 (비고 확인) | 무효" in summary


def test_block_chart_distinguishes_reported_zero_and_absent_ratio():
    from open_proxy_mcp.services.chart_images import _block_ownership
    base = {"report_date": "20251101", "reporter": "기관", "ownership_pct": 0}
    rows = [dict(base, ownership_pct_raw="-"), dict(base, ownership_pct_raw="0.00")]
    fig, summary = _block_ownership({"subject": "회사", "data": {"timeline": rows}})
    points = fig.axes[0].collections[0].get_offsets()
    assert len(points) == 1 and points[0][1] == 0
    assert "미확인" in summary and "0%" in summary


def test_treasury_chart_keeps_decisions_separate_from_reported_shares():
    from open_proxy_mcp.services.chart_images import _treasury
    events = [
        {"event": "cancelation_decision", "shares": 700},
        {"event": "disposal_result", "planned_shares": 300},
        {"event": "acquisition_result", "cumulative_shares": 22},
    ]
    for row in events:
        row["rcept_dt"] = "20250917"
    fig, summary = _treasury({"subject": "회사", "data": {"events": events}})
    assert [bar.get_width() for bar in fig.axes[0].patches] == [22]
    assert "소각 결정 | 결정 공시" in summary and "처분 결과 | 수량 미확인" in summary


def test_quarter_chart_respects_fiscal_gaps_cumulative_and_currency():
    from open_proxy_mcp.services.chart_images import _quarterly_performance
    base = dict(fiscal_year=2025, fiscal_quarter="Q1", revenue_krw=12, operating_margin_pct=-5)
    rows = [base, dict(base, fiscal_quarter="Q3", functional_currency="USD", fx_rate_to_krw=None),
            dict(base, fiscal_quarter="Q4", basis="annual_cumulative")]
    fig, summary = _quarterly_performance({"subject": "회사", "data": {"quarterly": rows}})
    assert [b.get_height() for b in fig.axes[0].patches][:1] == [12]
    assert all(math.isnan(b.get_height()) for b in fig.axes[0].patches[1:])
    margins = fig.axes[1].lines[0].get_ydata()
    assert list(margins[::2]) == [-5, -5] and all(math.isnan(v) for v in margins[1::2])
    assert fig.axes[0].get_position().bounds == fig.axes[1].get_position().bounds
    assert "12.0" in [label.get_text() for label in fig.axes[0].texts]
    assert "-5.0%" in [label.get_text() for label in fig.axes[0].texts]
    assert max(t.get_position()[1] for t in fig.axes[0].texts) < 0
    assert "2025 Q2" in summary


def test_quarterly_amounts_show_reported_profit_on_the_sales_axis():
    from open_proxy_mcp.services.chart_images import _quarterly_performance

    base = dict(fiscal_year=2025, revenue_krw=100, operating_margin_pct=15)
    rows = [dict(base, fiscal_quarter="Q1", operating_profit_krw=-12),
            dict(base, fiscal_quarter="Q2", operating_profit_krw=0),
            dict(base, fiscal_quarter="Q3", operating_profit_krw=None)]
    fig, _ = _quarterly_performance({"subject": "회사", "data": {"quarterly": rows}}, amounts=True)
    ax, = fig.axes
    sales, profits = ax.containers
    assert all(bar.get_height() == 100 for bar in sales)
    assert [bar.get_height() for bar in profits[:2]] == [-12, 0]
    assert math.isnan(profits[2].get_height())
    assert sales[0].get_x() + sales[0].get_width() <= profits[0].get_x()
    assert [row[-1] for row in fig.chart_marks.table["rows"]] == ["-12", "0", "—"]


def test_cash_charts_only_use_full_year_flows_and_reported_balances():
    from open_proxy_mcp.services.chart_images import _annual_finance
    annual = dict(year=2024, reprt_code="11011", period_basis="annual", fcf_krw=-20,
                  dividend_paid_krw=0, cash_and_equivalents_krw=100, total_debt_krw=200,
                  net_cash_krw=-100, is_financial_company=True)
    rows = [annual, dict(annual, year=2025, reprt_code="11012")]
    payload = {"subject": "회사", "data": {"yearly": rows}}
    fig, summary = _annual_finance(payload, cash_flow=True)
    assert "금융업" in summary and "-20 | 0" in summary
    assert fig.axes[0].patches[0].get_height() == -20 and math.isnan(fig.axes[0].patches[1].get_height())
    _, summary = _annual_finance(payload, cash_flow=False)
    assert "100 | 200 | -100" in summary and "— | — | —" in summary


def test_financial_chart_selects_one_query_and_rejects_conflicting_scope():
    calls = []
    async def financial_metrics(**params):
        calls.append(params)
        return json.dumps({"status": "ok", "data": {}})
    tool = with_chart_output(financial_metrics)
    for chart, scope in [("cash_debt", "yearly"), ("cash_flow", "yearly"), ("quarterly_performance", "quarterly"), ("quarterly_amounts", "quarterly")]:
        result = asyncio.run(tool(format="chart", chart=chart))
        assert calls[-1]["scope"] == scope and len(result.content) == 1
    assert "yearly" in asyncio.run(tool(format="chart", chart="cash_flow", scope="quarterly"))
    assert "선택" in asyncio.run(tool(format="chart", chart="unknown"))
    assert len(calls) == 4


def test_transfer_donut_uses_report_grid_including_adjacent_zero_cells():
    from pathlib import Path
    from open_proxy_mcp.services.chart_images import _transfer_donut
    from open_proxy_mcp.services.control_change import event_from_document

    original = next((Path(__file__).parent / "dart_responses/dart").glob("control_transfer_contract*"))
    event = event_from_document({"report_nm": "최대주주변경을수반하는주식양수도계약체결",
                                 "rcept_no": "20260915900001"}, original.read_text())
    payload = {"subject": "회사", "data": {"control_events": [event]}}
    fig, text = _transfer_donut(payload)
    assert "파마앤바이오 신기술조합 | 0% | 27.84%" in text
    assert [ax.get_title() for ax in fig.axes[:2]] == ["계약 전", "계약 이행 예정"]
    assert len(fig.axes[0].patches) == len(fig.axes[1].patches) == 5
    assert "그 밖의 지분" in text


def test_transfer_chart_links_corrections_to_one_original_and_matching_parties():
    from open_proxy_mcp.services.chart_images import _latest_transfer_revision
    fields = {"contract_on": "2026-06-30", "transferor": {"name": "갑"}, "transferee": {"name": "을"}}
    original = {"rcept_no": "20260630900001", "fields": fields}
    revised = {**original, "rcept_no": "20261014900192", "amendment": {"original_filed_date": "2026-06-30"}}
    assert _latest_transfer_revision([revised, original]) is revised
    assert _latest_transfer_revision([original, revised, {**original, "rcept_no": "20260630900002"}]) is None
    assert _latest_transfer_revision([original, {**revised, "fields": {**fields, "transferee": {"name": "병"}}}]) is None


def test_transfer_donut_selects_exact_receipt_and_never_fabricates_missing_stakes():
    from open_proxy_mcp.services.chart_images import _transfer_donut
    columns = ["성명", "관계", "변경전 주식수", "변경전 지분율", "변경후 주식수", "변경후 지분율"]
    row = ["양수인", "", "0", "-", "35", "35"]
    event = {"kind": "transfer_contract", "rcept_no": "20260630900888", "fields": {},
             "holders": {"columns": columns, "rows": [row]}}
    other = dict(event, rcept_no="20260630901591")
    payload = {"subject": "회사", "data": {"control_events": [other, event]}}
    fig, text = _transfer_donut(payload)
    assert fig is None and all(e["rcept_no"] in text for e in (event, other))
    payload["chart_rcept_no"] = event["rcept_no"]
    fig, text = _transfer_donut(payload)
    assert fig is not None and other["rcept_no"] not in text
    assert "양수인 | 0% | 35%" in text
    for shares, pct in (("1", "-"), ("0", ""), ("1", "105"), ("1", "NaN")):
        row[2:4] = [shares, pct]
        assert _transfer_donut(payload)[0] is None
    row[2:4] = ["1", "90"]
    event["holders"]["rows"].append(["다른 주주", "", "1", "20", "2", "2"])
    assert _transfer_donut(payload)[0] is None
    payload["chart_rcept_no"] = "20260630900000"
    assert _transfer_donut(payload)[0] is None


def test_widget_groups_the_same_holder_across_both_contract_rings():
    from open_proxy_mcp.services.chart_images import render_chart

    columns = ["성명", "변경전 주식수", "변경전 지분율", "변경후 주식수", "변경후 지분율"]
    event = {"kind": "transfer_contract", "rcept_no": "20260630900888", "holders": {
        "columns": columns, "rows": [["양수인", "1", "1", "40", "40"], ["양도인", "39", "39", "0", "-"]]}}
    vector, summary, view = render_chart("transfer_donut", {"subject": "회사", "data": {"control_events": [event]}})
    assert "<svg" in vector and "<image" not in vector and "양수인 | 1% | 40%" in summary
    groups = view["groups"]
    assert groups[0]["detail"] == "양수인 · 계약 전 1% → 계약 이행 예정 40% · +39%p"
    shapes = view["shapes"]
    assert len([m for m in shapes if m["group"] == 0 and "path" in m]) == 2
    assert len([m for m in shapes if m["group"] == 1 and "path" in m]) == 1
    assert len([m for m in shapes if m["group"] == 1 and "rect" in m]) == 3


def test_widget_price_table_keeps_each_trading_day_and_missing_benchmark():
    rows = [{"dd": f"202603{day:02}", "cum_pct": day - 1, "bench_cum_pct": None}
            for day in range(1, 9)]
    data = {"target": {"label": "A"}, "relative": {"benchmark": "B"}, "series": rows,
            "period": {"start": rows[0]["dd"], "end": rows[-1]["dd"]},
            "coverage": {"dividend": {"basis": "price"}}}
    fig, summary = _performance({"data": data})
    table = fig.chart_marks.table
    assert table["columns"] == ["거래일", "A", "B"]
    assert [row[0] for row in table["rows"]] == [day["dd"] for day in rows]
    assert table["rows"][1] == ("20260302", "1.00%", "자료 없음")
    assert "20260302" not in summary


def test_only_display_requests_mount_financial_widget(monkeypatch):
    from starlette.testclient import TestClient

    from open_proxy_mcp.server import build_app
    from open_proxy_mcp.services import price_multiple_data
    from open_proxy_mcp.tools.dividend_data import dd

    async def resolve(company):
        return {"corp_name": company, "corp_code": "00126380", "stock_code": "005930"}, None

    monkeypatch.setattr(price_multiple_data, "_resolve_listed", resolve)
    monkeypatch.setattr(dd, "year_range", lambda market: (2024, 2025))
    rows = [{"bsns_year": 2025, "row_status": "확정", "stock_kind": "보통", "dps_krw": 100}]
    monkeypatch.setattr(dd, "firm_history", lambda *args: {"status": "ok", "annual": rows})
    monkeypatch.setattr(dd, "payment_counts", lambda *args: {"rows": []})
    with TestClient(build_app()) as app:
        def rpc(method, params):
            response = app.post("/mcp?opendart=test", headers={
                "Host": "open-proxy-mcp.fly.dev", "Accept": "application/json, text/event-stream",
            }, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            response.raise_for_status()
            return response.json()["result"]

        catalog = {tool["name"]: tool for tool in rpc("tools/list", {})["tools"]}
        for name in catalog.keys() - {"us_market", "display_chart", "display_value_up", "quarterly_earnings", "compare_stock_returns", "screen_audit_reelections", "screen_shareholder_risk", "screen_low_pbr", "meeting_agenda", "company_money_flows", "supply_chain"}:
            meta = catalog[name].get("_meta", {})
            assert "resourceUri" not in meta.get("ui", {})
            assert "openai/outputTemplate" not in meta
        for tool in ("us_market", "quarterly_earnings", "compare_stock_returns", "meeting_agenda", "screen_audit_reelections", "screen_shareholder_risk", "screen_low_pbr", "company_money_flows", "supply_chain"):
            assert catalog[tool]["_meta"]["ui"]["resourceUri"] == catalog["display_chart"]["_meta"]["ui"]["resourceUri"]
        meta = catalog["display_chart"]["_meta"]
        uri = meta["ui"]["resourceUri"]
        assert meta["openai/outputTemplate"] == uri
        assert "조회 결과는 채팅 답변에서" not in rpc("resources/read", {"uri": uri})["contents"][0]["text"]

        result = rpc("tools/call", {"name": "dividend_data", "arguments": {"company": "삼성전자", "format": "json"}})
        assert json.loads(result["content"][0]["text"])["data"]["annual"] == rows
        assert "opm/chart" not in result.get("_meta", {})
        assert "display" not in result["structuredContent"]
        result = rpc("tools/call", {"name": "dividend_data", "arguments": {
            "company": "삼성전자", "format": "chart"}})
        display = result["structuredContent"]["display"]
        assert display["tool"] == "display_chart"
        shown = rpc("tools/call", {"name": display["tool"], "arguments": {"view_id": display["view_id"]}})
        assert not shown.get("isError"), shown
        assert shown["_meta"] == result["_meta"]
        assert "<svg" in shown["_meta"]["opm/chart"]["svg"]
        assert shown["_meta"]["opm/chart"]["table"]

        def firm(**options):
            return rpc("tools/call", {"name": "dividend_data", "arguments": {"company": "삼성전자", **options}})

        assert "display" not in firm().get("structuredContent", {})
        rows.append({**rows[0], "bsns_year": 2024, "dps_krw": 90})
        history = firm()
        handoff = history["structuredContent"]["display"]
        assert handoff["tool"] == "display_chart"
        assert handoff["view_id"] in history["content"][0]["text"].splitlines()[0]
        plain = firm(format="md")
        assert plain["content"][0]["text"] in history["content"][0]["text"]
        assert "display" not in plain.get("structuredContent", {})
        opened = rpc("tools/call", {"name": "display_chart", "arguments": {"view_id": handoff["view_id"]}})
        assert opened["_meta"]["opm/chart"]["table"] == history["_meta"]["opm/chart"]["table"]
        wrong = rpc("tools/call", {"name": "display_value_up", "arguments": {"view_id": display["view_id"]}})
        assert wrong["isError"]
        result = rpc("tools/call", {"name": "dividend_data", "arguments": {"scope": "market", "format": "chart"}})
        assert "display" not in result.get("structuredContent", {})


def test_view_requires_matching_key_and_valid_lifetime(monkeypatch):
    from mcp.types import CallToolResult
    from open_proxy_mcp.dart.client import _ctx_opendart_key
    from open_proxy_mcp.services import widget_views
    from open_proxy_mcp.services.voting_batch import owner_machine

    monkeypatch.setenv("FLY_MACHINE_ID", "aaaabbbbcccc")
    clock = [100.0]
    monkeypatch.setattr(widget_views, "time", type("Clock", (), {"monotonic": lambda: clock[0]}))
    token = _ctx_opendart_key.set("key-a")
    try:
        for meta in ({"opm/charter": {"meetings": []}}, {"opm/agenda": {"kind": "portfolio_unchanged"}},
                     {"opm/value-up": {"data": {"events": []}}}):
            empty = CallToolResult(content=[], meta=meta)
            widget_views.offer_view(empty)
            assert empty.structured_content is None
        result = CallToolResult(content=[], meta={"opm/agenda": {"kind": "notice", "groups": [{"id": "1"}]}})
        widget_views.offer_view(result)
        handle = result.structured_content["display"]["view_id"]
        assert owner_machine(handle, "key-a") == "aaaabbbbcccc"
        assert owner_machine(handle, "key-b") is None
        _ctx_opendart_key.set("key-b")
        assert widget_views.open_view("display_chart", handle).is_error
        _ctx_opendart_key.set("key-a")
        assert widget_views.open_view("display_chart", handle).meta == result.meta
        clock[0] += widget_views._TTL
        assert widget_views.open_view("display_chart", handle).is_error
    finally:
        _ctx_opendart_key.reset(token)


def test_quarterly_metric_picker_switches_the_table_and_marks_with_the_chart():
    from open_proxy_mcp.services.chart_images import render_chart

    payload = {"subject": "회사", "data": {"quarterly": [
        dict(fiscal_year=2025, fiscal_quarter="Q1", revenue_krw=200, operating_profit_krw=5,
             operating_margin_pct=2.5),
    ]}}
    for chart, metric, value, alt in [("quarterly_amounts", "profit", "5", "2.50%"),
                                      ("quarterly_performance", "margin", "2.50%", "5")]:
        svg, _, marks = render_chart(chart, payload)
        other = marks["alternateMetric"]
        assert marks["quarterly"]["metric"] == metric and other["svg"] != svg
        assert marks["table"]["rows"][0][-1] == value
        assert other["table"]["rows"][0][-1] == alt
        assert marks["groups"][0]["label"] == other["groups"][0]["label"] == "2025 Q1"
        assert len(marks["shapes"]) == len(other["shapes"]) == 2
