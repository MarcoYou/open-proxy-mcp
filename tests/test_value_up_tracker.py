"""Synthetic DART list/document and exchange viewer responses. No network."""
import asyncio
import json

import httpx

from open_proxy_mcp.services import charter_documents, filing_search, value_up
from open_proxy_mcp.services.contracts import AnalysisStatus
from open_proxy_mcp.services.company import CompanyResolution
from open_proxy_mcp.services.value_up_observations import observations, schedule_notes, table_observations
from open_proxy_mcp.services.value_up_attachments import kind_attachments, kind_body
from open_proxy_mcp.tools.value_up import register_tools

PLAN = "20250507000001"
NOTICE = "20250102000001"
UPDATE = "20260320000001"
FAIR = "20260618000001"
AMEND = "20260701000001"
OTHER = "20260803000001"
BODIES = {
    PLAN: "2028년 ROE 목표 12% 이상\n매년 이행현황을 공시할 계획",
    NOTICE: "기업가치 제고 계획 공시예정일\n2025년 5월 중",
    UPDATE: "1. 계획서 명칭 2025년 이행현황 2. 주요 내용\n2025년 ROE 실적 8.4%\n2026년 ROE 전망 9%",
    FAIR: "기업가치 제고 계획을 보완하는 주주환원정책\n2026년 주당배당금 목표 1,700원",
    OTHER: "잠정 실적 매출액 20억원",
}
NAMES = {PLAN: "기업가치제고계획", NOTICE: "기업가치제고계획예고", UPDATE: "기업가치제고계획(자율공시)",
         FAIR: "수시공시의무관련사항(공정공시)", OTHER: "잠정실적(공정공시)", AMEND: "[기재정정]기업가치제고계획"}


class Client:
    def __init__(self):
        self._http = httpx.AsyncClient(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text='<select id="att"></select>')))
        self.calls = 0

    def api_call_snapshot(self):
        return self.calls

    async def _throttle_web(self):
        pass

    async def search_filings(self, **params):
        self.calls += 1
        keys = [FAIR, OTHER] if params["pblntf_detail_ty"] == "I002" else [PLAN, NOTICE, UPDATE, AMEND]
        return {"list": [{"rcept_no": key, "rcept_dt": key[:8], "report_nm": NAMES[key]} for key in keys]}

    async def get_document_cached(self, key):
        self.calls += 1
        if key == AMEND:
            return {"html": "<table><tr><td>정정항목</td><td>정정전</td><td>정정후</td></tr>"
                            "<tr><td>2028년 ROE 목표</td><td>12%</td><td>13%</td></tr></table>"}
        return {"text": BODIES[key]}


def test_public_tool_links_chronology_and_evidence(monkeypatch):
    client = Client()
    corp = {"corp_code": "00123456", "stock_code": "123456", "corp_name": "예시"}
    async def resolve(query):
        return CompanyResolution(status=AnalysisStatus.EXACT, query=query, selected=corp, candidates=[])
    monkeypatch.setattr(value_up, "get_dart_client", lambda: client)
    monkeypatch.setattr(filing_search, "get_dart_client", lambda: client)
    monkeypatch.setattr(value_up, "resolve_company_query", resolve)
    class Registrar:
        def tool(self):
            def decorated(fn):
                self.call = fn
                return fn
            return decorated
    mcp = Registrar()
    register_tools(mcp)
    async def run():
        args = dict(company="예시", start_date="20250101", end_date="20261231")
        response = await mcp.call(**args, format="app")
        payload = response.widget_meta["opm/value-up"]
        data = payload["data"]
        assert [e["stage"] for e in data["events"]] == ["발표 예고", "본계획", "이행현황", "보완 공정공시", "정정"]
        assert "2025년 5월 중" in data["events"][0]["schedule"][0]
        history = next(m for m in data["metrics"] if m["metric"] == "ROE")
        assert [r["value"] for r in history["targets"]] == ["12% 이상", "13%"]
        assert [(r["value"], r["period"]) for r in history["results"]] == [("8.4%", "2025년")]
        assert "정정 전 12% → 정정 후 13%" in response
        old = json.loads(await mcp.call(company="예시", scope="tracker", year=2025, format="json"))
        assert [e["id"] for e in old["data"]["events"]] == [NOTICE, PLAN]
        await client._http.aclose()
    asyncio.run(run())


def test_ambiguous_values_and_explicit_table_headers():
    rows = observations(["ROE 목표 8% 실적 7%", "주당배당금 실적 0원", "PBR 전망 1.2배",
                         "ROE 향상: 2030년까지 ROE 12% 달성", "2030년까지 배당성향 목표 20~30%"], "본문")
    assert [(r["value"], r["role"]) for r in rows] == [
        ("", "원문 확인"), ("0원", "공시 실적"), ("1.2배", "전망"), ("12%", "목표"), ("20~30%", "목표")]
    revised = observations(["ROE: 15% 달성, 목표 상향('26~28년 평균 18%)"], "본문")
    assert [(r["value"], r["role"], r["period"]) for r in revised] == [
        ("15%", "공시 실적", ""), ("18%", "목표", "'26~28년 평균")]
    assert rows[3]["period"] == "2030년까지"
    assert schedule_notes(["공시 주기를 매년에서 반기로 변경"]) == ["공시 주기를 매년에서 반기로 변경"]
    table = "<table><tr><th>지표</th><th>2025년 실적</th><th>2028년 목표</th></tr><tr><td>ROE</td><td>8%</td><td>12%</td></tr></table>"
    assert [(r["period"], r["role"], r["value"]) for r in table_observations(table, "원문")] == [
        ("2025년", "공시 실적", "8%"), ("2028년", "목표", "12%")]


def test_kind_pdf_receipt_identity_and_page_evidence(monkeypatch):
    from open_proxy_mcp.services.value_up_tracker import _attach
    receipt, doc = "20260114000134", "20260107000861"
    directory = f"/external/2026/01/14/000134/{doc}/"
    fetched = []
    def respond(request):
        path = request.url.path
        fetched.append(path)
        if path.endswith("disclsviewer.do"):
            if request.url.params["method"] == "search":
                return httpx.Response(200, text=f'<select id="attachedDoc"><option value="{doc}">첨부 (2026.01.14)</option></select><select id="mainDoc"><option value="{doc}|Y">본문</option></select>')
            return httpx.Response(200, text=f"setPath('','{directory}99998.htm')")
        if path.endswith(".htm"):
            return httpx.Response(200, text='<a href="plan.pdf">계획서</a><a href="https://example.com/other.pdf">다른 파일</a>')
        assert path == directory + "plan.pdf"
        return httpx.Response(200, content=b"%PDF-synthetic")
    async def reader(request):
        text = "2028년 ROE 목표 11%\n주주 소통 채널을 확대할 계획"
        return {"reader_id": "test", "text": text, "page_count": 1,
                "pages": [{"page": 1, "text": text, "uncertainties": []}]}
    async def run():
        client = Client()
        await client._http.aclose()
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        client._throttle_kind = client._throttle_web
        no_reader, _ = await kind_attachments(client, receipt, "20260114", 1)
        assert no_reader[0]["status"] == "첨부 판독 필요" and not any(p.endswith(".pdf") for p in fetched)
        monkeypatch.setattr(charter_documents, "_visual_reader", reader)
        monkeypatch.setattr(charter_documents, "_visual_reader_id", "test")
        records, _ = await kind_attachments(client, receipt, "20260114", 1)
        event = {"attachments": [], "observations": [], "notes": [], "schedule": []}
        _attach(event, records[0], True)
        row, = event["observations"]
        assert row["page"] == 1 and row["value"] == "11%" and row["source"].endswith("plan.pdf")
        assert event["qualitative"] == [{"quote": "주주 소통 채널을 확대할 계획", "page": 1, "source": row["source"]}]
        assert "계획서" in (await kind_body(client, receipt))["html"]
        assert not (await kind_attachments(client, receipt, "20260113", 5))[0]
        await client._http.aclose()
    asyncio.run(run())


def test_empty_and_incomplete_searches_do_not_assert_absence(monkeypatch):
    from open_proxy_mcp.services.value_up_tracker import build_tracker
    from open_proxy_mcp.dart.client import DartClientError
    company = {"corp_code": "00123456", "corp_name": "예시"}
    class Missing(Client):
        mode = "empty"
        async def search_filings(self, **params):
            if self.mode == "halt":
                raise DartClientError("020", "limit")
            if self.mode == "unread" and params["pblntf_detail_ty"] == "I002":
                return {"list": [{"rcept_no": FAIR, "report_nm": NAMES[FAIR], "rcept_dt": FAIR[:8]}]}
            return {"list": []}

        async def kind_search_value_up(self, **params):
            assert self.mode != "halt"
            return []

        async def get_document_cached(self, rc):
            return {"text": ""}
    client = Missing()
    monkeypatch.setattr(filing_search, "get_dart_client", lambda: client)
    monkeypatch.setattr(value_up, "get_dart_client", lambda: client)
    async def run():
        for mode, status in [("empty", "no_filing"), ("unread", "partial"), ("halt", "error")]:
            client.mode = mode
            r = await build_tracker(client, company, "20260101", "20260630", [], 0)
            assert r["status"] == status and not r["data"]["events"]
            assert bool(r["warnings"]) == (mode != "empty")
        await client._http.aclose()
    asyncio.run(run())


def test_company_metrics_and_deadlines_keep_reported_precision():
    rows = observations(["2040년 6월 30일까지 ROE 목표 9%", "2028-03-31까지 ROE 목표 8%",
                         "2026년 하반기까지 ROE 목표 8%", "재생에너지 사용률: 향후 3년 이내 목표 65%",
                         "2024년 발표한 ROE 목표 8%", "2025년부터 2027년까지 누적 자사주 매입 목표 90억원",
                         "2028년 별도 ROE 목표 10%", "2030년 peer 평균을 상회하는 ROE 목표 12%"], "본문")
    assert [r["period"] for r in rows][:6] == [
        "2040년 6월 30일까지", "2028-03-31까지", "2026년 하반기까지", "향후 3년 이내", "", "2025년부터 2027년까지"]
    assert rows[3]["metric"] == "재생에너지 사용률"
    assert rows[5]["basis"] == "누적" and rows[6]["basis"] == "별도" and not rows[7]["basis"]
    table = ("<table><tr><td>지표</td><td>2025년 실적</td><td>2026~2028년 평균 목표</td></tr>"
             "<tr><td>재생에너지 사용률(%)</td><td>0</td><td>35~45</td></tr>"
             "<tr><td>특허 등록 건수(건)</td><td>4</td><td>10 이상</td></tr></table>")
    parsed = table_observations(table, "원문")
    assert [(r["metric"],r["value"],r["period"]) for r in parsed] == [
        ("재생에너지 사용률", "0%", "2025년"), ("재생에너지 사용률", "35~45%", "2026~2028년 평균"),
        ("특허 등록 건수", "4건", "2025년"), ("특허 등록 건수", "10건 이상", "2026~2028년 평균")]

    for text, label, period, value in [
        ("내년 말까지 재생에너지 사용률 목표 65%", "재생에너지 사용률", "내년 말까지", "65%"),
        ("FY2028 재생전력 사용량 목표 2025 MWh", "재생전력 사용량", "FY2028", "2025 MWh"),
    ]:
        row, = observations([text], "본문")
        assert (row["metric"], row["period"], row["value"], row["quote"]) == (label, period, value, text)


def test_amount_before_metric_and_scoped_return_plan():
    rows = observations(["'28년에 총 12조원 이상의 시설 및 R&D 투자 집행 계획",
                         "FY28 9조원 규모 주주환원 추진", "- 현금배당 3조원 이상",
                         "- 자사주 매입·소각 5조원 이상", "재무구조 개선",
                         "- 2027년 3분기 말 순현금 4조원 확보", "- 현금배당 2조원 이상"], "본문")
    assert [(r["metric"],r["role"],r["period"],r["value"]) for r in rows] == [
        ("시설·연구개발 투자","목표","'28년","12조원 이상"),
        ("주주환원 규모","목표","FY28","9조원"),
        ("현금배당","목표","FY28","3조원 이상"),
        ("자사주 매입·소각","목표","FY28","5조원 이상"),
        ("순현금","공시 실적","2027년 3분기 말","4조원"),
        ("현금배당","원문 확인","","2조원 이상"),
    ]
    mixed = observations(["자기주식 매입 및 소각 계획", "- 매입 규모: 총 50억원"], "본문")
    assert [r["metric"] for r in mixed if r["value"]] == ["자사주 매입"]


def test_app_prioritises_return_metrics_and_preserves_qualitative_sources(monkeypatch):
    from starlette.testclient import TestClient
    from open_proxy_mcp.server import build_app

    client = Client()
    company = {"corp_code": "00123456", "stock_code": "123456", "corp_name": "예시"}

    async def resolve(query):
        return CompanyResolution(status=AnalysisStatus.EXACT, query=query, selected=company, candidates=[])

    action = "이사회 독립성을 강화할 계획"
    followup = "이사회 운영 규정 개편을 완료"
    monkeypatch.setitem(BODIES, PLAN, "\n".join([
        "시설투자 목표 2조원", "부채비율 목표 55%", "잉여현금흐름 전망 1조원",
        "2028년 영업이익률 목표 9%", "2028년 ROE 목표 12%", "정규배당 목표 3억원",
        "2028년 재생에너지 사용률 목표 65%", action]))
    monkeypatch.setitem(BODIES, UPDATE, BODIES[UPDATE] + "\n" + followup)
    monkeypatch.setattr(value_up, "get_dart_client", lambda: client)
    monkeypatch.setattr(filing_search, "get_dart_client", lambda: client)
    monkeypatch.setattr(value_up, "resolve_company_query", resolve)
    with TestClient(build_app()) as app:
        def rpc(method, params):
            reply = app.post("/mcp?opendart=test", headers={
                "Host": "open-proxy-mcp.fly.dev", "Accept": "application/json, text/event-stream",
            }, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            reply.raise_for_status()
            return reply.json()["result"]

        tool = next(t for t in rpc("tools/list", {})["tools"] if t["name"] == "display_value_up")
        resource = rpc("resources/read", {"uri": tool["_meta"]["ui"]["resourceUri"]})
        assert "정성적 약속과 이행 기록" in resource["contents"][0]["text"]
        reply = rpc("tools/call", {"name": "value_up", "arguments": {
            "company": "예시", "start_date": "20250101", "end_date": "20261231", "format": "app"}})
        assert not reply.get("isError")
        display = reply["structuredContent"]["display"]
        assert display["tool"] == "display_value_up"
        assert display["view_id"] in reply["content"][0]["text"].splitlines()[0]
        shown = rpc("tools/call", {"name": display["tool"], "arguments": {"view_id": display["view_id"]}})
        assert shown["_meta"] == reply["_meta"]
        direct = rpc("tools/call", {"name": "display_value_up", "arguments": {
            "company": "예시", "start_date": "20250101", "end_date": "20261231"}})
        assert not direct.get("isError")
        assert "display" not in direct.get("structuredContent", {})
        assert direct["_meta"]["opm/value-up"]["data"]["metrics"] == reply["_meta"]["opm/value-up"]["data"]["metrics"]
        assert action in direct["content"][0]["text"]
        request = dict(company="예시", start_date="20250101", end_date="20261231")
        for fmt in ["md", "json"]:
            commitments = rpc("tools/call", {"name": "value_up", "arguments": {
                **request, "scope": "commitments", "format": fmt}})
            assert not commitments.get("isError"), commitments["content"]
            next_view = commitments["structuredContent"]["display"]
            first = commitments["content"][0]["text"]
            if fmt == "md":
                assert next_view["view_id"] in first.splitlines()[0]
            else:
                assert json.loads(first)["data"]["latest_plan"]
            report = rpc("tools/call", {"name": next_view["tool"],
                                        "arguments": {"view_id": next_view["view_id"]}})
            assert report["_meta"]["opm/value-up"]["data"]["metrics"] == direct["_meta"]["opm/value-up"]["data"]["metrics"]
        assert rpc("tools/call", {"name": "display_value_up", "arguments": {}})["isError"]
        data = reply["_meta"]["opm/value-up"]["data"]
        assert list(dict.fromkeys(m["category"] for m in data["metrics"])) == [
            "주주환원", "실적", "환원재원", "자본구조", "투자", "기타 정량지표"]
        assert data["metrics"][0]["metric"] == "정규배당"
        evidence = [(e["id"], n["quote"], n["source"]) for e in data["events"] for n in e["qualitative"]]
        assert [(key, quote) for key, quote, url in evidence if url.endswith(key)] == [
            (PLAN, action), (UPDATE, followup)]
        assert action in reply["content"][0]["text"] and followup in reply["content"][0]["text"]
    asyncio.run(client._http.aclose())


def test_funding_refreshes_consensus_and_replaces_resolved_dividend_with_payment(monkeypatch):
    from starlette.testclient import TestClient
    from open_proxy_mcp.server import build_app
    from open_proxy_mcp.services import forward_estimates

    div_id, report_id = "20260320000080", "20260701000090"
    paid = False
    plan_period = "2026년"
    estimate = 40_000_000
    class FundClient(Client):
        async def search_filings(self, **kw):
            detail = kw["pblntf_detail_ty"]
            items = {PLAN: NAMES[PLAN]}
            if detail == "I001":
                items[div_id] = "현금ㆍ현물배당결정"
            elif detail in ("A001", "A002", "A003"):
                items = {report_id: "반기보고서"} if paid and detail == "A002" else {}
            elif detail == "I002":
                items = {}
            return {"list": [dict(report_nm=v,rcept_no=k,rcept_dt=k[:8]) for k,v in items.items()]}

        async def get_document_cached(self, rc):
            if rc == PLAN:
                return {"text": f"{plan_period} 연결 지배주주 순이익의 40%를 주주환원할 계획\n"
                                "2026년 주주환원 재원의 60%는 현금배당, 40%는 자사주 매입으로 배분\n"
                                "2024년 주주환원 실적 현금배당 2억원 및 자사주 매입 3억원"}
            if rc == div_id:
                return {"text":"1. 배당구분 분기배당 2. 배당종류 현금배당 5. 배당금총액(원) 1,000,000 "
                               "6. 배당기준일 2026-03-31 7. 배당금지급 예정일자 2026-04-30 "
                               "10. 이사회결의일(결정일) 2026-03-20"}
            assert rc==report_id
            return {"html": '<TABLE WIDTH="100"><TR><TE>이사회 결의일</TE><TE ACONTEXT="Q1">2026-03-20</TE></TR>'
                        '<TR><TE>지급된 배당금</TE><TE ACODE="ifrs-full_DividendsPaidOrdinaryShares" '
                        'ACONTEXT="Q1">1000000</TE></TR></TABLE>'}

        async def get_treasury_acquisition(self, *args):
            return {"list":[]}

    client = FundClient()
    async def resolve(query):
        company = dict(corp_code="00123456",stock_code="123456",corp_name="테스트회사",acc_mt="12")
        return CompanyResolution(status=AnalysisStatus.EXACT,query=query,selected=company,candidates=[])
    monkeypatch.setattr(value_up, "get_dart_client", lambda: client)
    monkeypatch.setattr(filing_search, "get_dart_client", lambda: client)
    monkeypatch.setattr(value_up, "resolve_company_query", resolve)
    def raw(ticker):
        assert ticker=="123456"
        return [dict(period="2026.12E",period_type="FY",as_of="2026-06-30",basis="IFRS연결",
                     is_estimate=True,ni_ctrl_krw=estimate,dps_krw=0)]
    monkeypatch.setattr(forward_estimates, "_fetch", raw)
    with TestClient(build_app()) as app:
        def call(args):
            result=app.post("/mcp?opendart=test",headers={"Host":"open-proxy-mcp.fly.dev","Accept":"application/json, text/event-stream"},
                          json=dict(jsonrpc="2.0",id=4,method="tools/call",params=dict(name="value_up",arguments=args))).json()["result"]
            assert not result.get("isError"), result
            if args.get("format")=="app":
                return result["_meta"]["opm/value-up"]["data"]
            return json.loads(result["content"][0]["text"])["data"]
        data=call(dict(company="123456",format="app",start_date="20250101",end_date="20260801"))
        f=data["funding"]; r,=f["policies"]
        assert (r["target"],r["executed"],r["approved"],r["remaining"])==(16_000_000,0,1_000_000,15_000_000)
        q1, q2, q3, q4 = r["progress"]["annual"][0]["quarters"]
        assert (q1["executed"], q1["approved"]) == (0, 1_000_000)
        assert all(q["executed"] is None for q in (q2,q3,q4))
        assert f["distribution"]["stated_splits"][0]["dividend"]==9_600_000
        assert f["distribution"]["scenarios"][0]["dividend"]==6_400_000
        assert f["distribution"]["dps"][0]["dps"]==0
        paid=True; estimate=50_000_000
        r,=call(data["refresh"])["funding"]["policies"]
        q1 = r["progress"]["annual"][0]["quarters"][0]
        assert (q1["executed"], q1["approved"]) == (1_000_000, 0) and len(q1["sources"]) == 2
        assert (r["target"],r["executed"],r["approved"],r["remaining"])==(20_000_000,1_000_000,0,19_000_000)
        hist=call(dict(data["refresh"],end_date="20260531"))["funding"]
        assert hist["policies"][0]["target"] is None and hist["policies"][0]["approved"]==1_000_000
        assert not hist["distribution"]["dps"]
        plan_period = "2025년부터 2027년까지 누적"
        cycle, = call(data["refresh"])["funding"]["policies"]
        year = cycle["progress"]["annual"][1]
        assert year["disclosed"] is None and year["modeled"]["amount"] == 20_000_000
        assert year["modeled"]["executed_pct"] == 5 and year["modeled"]["committed_pct"] == 5
        assert cycle["progress"]["waterfall"]["basis"] == "known_inputs"
    asyncio.run(client._http.aclose())


def test_historical_mix_respects_company_floors_and_excludes_pending_evidence():
    from open_proxy_mcp.services.value_up_funding import distribution
    total = dict(years=[2026], kind="amount", component="전체", target=1000)
    floors = [dict(total, component="배당", target=300, threshold="하한"),
              dict(total, component="매입·소각", target=600, threshold="하한")]
    history = [dict(year=2025, component="배당", executed=80, approved=0, sources=["div"]),
               dict(year=2025, component="매입", executed=20, approved=0, sources=["repurchase"])]
    rules = [total, *floors]
    scenario, = distribution([], {}, rules, history, [], "20261101")["scenarios"]
    assert (scenario["dividend"],scenario["buyback"]) == (380,620)
    assert scenario["after_floors"] and scenario["base"]["sample"]
    assert not distribution([], {}, rules, [history[0], dict(history[1], approved=1)], [], "20261101")["scenarios"]


def test_multiyear_progress_compares_like_components_and_preserves_partial_and_joint_periods():
    from open_proxy_mcp.services.value_up_progress import multiyear_progress

    payout = dict(year=2026, executed=30, approved=15, sources=["dividend", "board"])
    joint = dict(year=None, years=[2024, 2025], executed=20, approved=0, sources=["filing"])
    rule = dict(years=[2024, 2025, 2026], component="전체", kind="amount", target=130, inputs=[],
                evidence=[joint, payout], executed=50, approved=15, source="policy", date="2024-01-01")
    annual = dict(rule, years=[2024], target=50, date="2024-03-01", threshold="공시 목표", estimate=False)
    result = multiyear_progress(rule, [rule, annual, dict(annual, years=[2026], component="배당")])
    y24, y25, y26 = result["annual"]
    assert y24["disclosed"]["amount"] == 50 and y24["disclosed"]["executed_pct"] is None
    assert y25["modeled"]["amount"] == 40 and y25["executed"] is None
    assert y26["modeled"]["executed_pct"] == 75 and y26["modeled"]["committed_pct"] == 112.5
    assert y26["disclosed"] is None
    extra = [dict(payout, year=2025, quarter=2, component="배당", executed=10, approved=0)]
    separate = multiyear_progress(rule, [rule,annual], extra)
    assert separate["annual"][1]["modeled"]["executed_pct"] == 25
    assert separate["annual"][1]["separate_transactions"]
    assert [q["executed"] for q in separate["annual"][1]["quarters"]] == [None, 10, None, None]
    assert separate["waterfall"]["closing"] == result["waterfall"]["closing"]
    flow=result["waterfall"]
    assert not flow["estimated"]
    assert flow["closing"] == 65 and [a["years"] for a in flow["activity"]] == [[2024,2025],[2026]]
    assert multiyear_progress(dict(rule,target=60),[])["waterfall"]["closing"] == -5

    actual = dict(year=2024, value=150, as_of="2025-02-01", estimate=False)
    estimated = dict(actual, year=2026, value=0, estimate=True)
    formula = dict(rule, kind="formula", target=None, label="잉여현금흐름", inputs=[actual,dict(year=2025,value=None),estimated], rate="50")
    view = multiyear_progress(formula, [formula])
    assert view["waterfall"]["opening"] == 75 and view["waterfall"]["basis"] == "known_inputs"
    assert view["waterfall"]["estimated"]
    actual_only = dict(formula, inputs=[actual, dict(year=2026, value=None, estimate=True)])
    assert not multiyear_progress(actual_only, [])["waterfall"]["estimated"]
    assert view["annual"][1]["modeled"] is None
    assert view["annual"][2]["modeled"]["amount"] == 0 and view["annual"][2]["modeled"]["executed_pct"] is None
    assert multiyear_progress(dict(formula,inputs=[]),[])["waterfall"]["closing"] is None


def test_funding_quarters_use_fiscal_dates_and_dividend_attribution():
    from open_proxy_mcp.services.value_up_return_ledger import _dividend_period, acquisition_entries

    def dividend_period(kind, record, month):
        return _dividend_period(dict(dividend_type=kind, record_date=record, rcept_dt="20260701"), month)
    assert dividend_period("분기배당", "2025-08-14", 3) == (2026, 1)
    assert dividend_period("분기배당", "2026-01-12", 12) == (2025, 4)
    assert dividend_period("결산배당", "2026-02-27", 12) == (2025, 4)
    assert dividend_period("분기배당", "", 12) == (2026, None)
    assert dividend_period("특별배당", "2026-02-02", 12) == (2026, None)

    buy = dict(board_date="2025-08-14",purpose="주주환원",amount_krw=100,rcept_no="20250814000001")
    row, = acquisition_entries([buy], {}, set(), 3, [])
    assert (row["year"], row["quarter"], row["approved"]) == (2026, 2, 100)


def test_fair_disclosure_timeout_preserves_primary_targets_and_funding(monkeypatch):
    from open_proxy_mcp.services.value_up_tracker import build_tracker

    class SlowFairFilings(Client):
        async def get_treasury_acquisition(self, *args):
            return {"list": []}

        async def search_filings(self, **params):
            if params.get("pblntf_detail_ty") == "I002":
                raise asyncio.TimeoutError()
            if params.get("pblntf_detail_ty") == "I001":
                return {"list": [{"rcept_no": PLAN, "report_nm": NAMES[PLAN], "rcept_dt": PLAN[:8]}]}
            return {"list": []}

        async def get_document_cached(self, key):
            return {"text": "목표설정\n2030년 주주환원율 연결기준 40% & 별도기준 50%\n2030년 현금배당 목표 1조원"}

    client = SlowFairFilings()
    monkeypatch.setattr(filing_search, "get_dart_client", lambda: client)
    company = {"corp_code": "00123456", "corp_name": "예시", "acc_mt": "12"}

    async def run():
        try:
            return await build_tracker(client, company, "20250101", "20261231", [], 0)
        finally:
            await client._http.aclose()

    result = asyncio.run(run())
    assert result["status"] == "partial"
    assert result["data"]["funding"]["policies"]
    metric = next(m for m in result["data"]["metrics"] if m["metric"] == "주주환원율")
    assert [(r["basis"], r["value"]) for r in metric["targets"]] == [("연결", "40%"), ("별도", "50%")]


def test_funding_deadline_keeps_a_completed_report_when_the_next_report_stalls(monkeypatch):
    from open_proxy_mcp.services import value_up_return_ledger as service

    class Reports(Client):
        async def search_filings(self, **params):
            return {"list": [
                {"rcept_no": "20260318000001", "rcept_dt": "20260318", "report_nm": "사업보고서 (2025.12)"},
                {"rcept_no": "20250318000001", "rcept_dt": "20250318", "report_nm": "사업보고서 (2024.12)"},
            ]}

        async def get_document_cached(self, receipt):
            if receipt.startswith("2025"):
                await asyncio.Event().wait()
            return {"text": "\n6. 배당에 관한 사항\n2025년 연간 별도 조정 FCF의 20~35%를 주주환원\n"
                            "FY2025 별도 조정 FCF 실적: 100억원\n7. 기타"}

    client = Reports()
    monkeypatch.setattr(filing_search, "get_dart_client", lambda: client)
    monkeypatch.setattr(service, "_FUNDING_LOOKUP_SECONDS", 0.2)

    async def run():
        try:
            return await asyncio.wait_for(service.build_funding(client, {"corp_code": "00123456", "acc_mt": "12"},
                                                                [], "20250101", "20261231"), 2)
        finally:
            await client._http.aclose()

    data = asyncio.run(run())
    assert any("정기보고서" in message for message in data["warnings"])
    rule = next(r for r in data["policies"] if r.get("rate_high"))
    assert (rule["target"], rule["target_high"], rule["executed"]) == (2_000_000_000, 3_500_000_000, None)
