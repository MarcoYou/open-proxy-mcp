"""2027 제출용 거래소 가이드라인을 기존 전자공시 구조에 적용한 합성 사례."""
import json

import httpx
import pytest
from starlette.testclient import TestClient

from open_proxy_mcp.server import build_app
from open_proxy_mcp.services import company, corp_gov_report, filing_search
from open_proxy_mcp.services.corp_gov_form import FORM_TABLES

OLD_CHAIR = "사외이사가 이사회 의장인지 여부"
NEW_CHAIR = "독립이사가 이사회 의장인지 여부"
NEW_NOTICE = "주주총회 4주간(間) 전에 소집공고 실시"
PRIOR = "(직전 보고서) 준수여부"
REASON = "시차임기를 폐지해 동시에 선임할 수 있는 이사가 늘었습니다."


def report(revised):
    prior = PRIOR if revised else "(직전 공시대상기간)준수여부"
    chair = NEW_CHAIR if revised else OLD_CHAIR
    notice = NEW_NOTICE if revised else "주주총회 4주 전에 소집공고 실시"
    concept = FORM_TABLES["#key-indicators"]["aclass"]
    treasury = """<p class="table-name">표 1-5-2-1: 최근 3개 사업연도 내 취득한 자기주식 현황</p>
    <table-group aclass="krx-cg_Synthetic"><table class="fact-table">
    <tr><th>취득수량</th><th>소각수량</th><th>미소각 사유</th></tr>
    <tr><td>300</td><td>0</td><td>임직원 보상</td></tr></table></table-group>"""
    return f"""<body>
    <table-group aclass="{concept}"><table class="fact-table">
    <thead><tr><th>핵심 지표</th><th>준수여부</th><th>{prior}</th><th>비고</th></tr></thead>
    <tbody><tr><th>{notice}</th><td>O</td><td></td><td>직전 보고서 없음</td></tr>
    <tr><th>전자투표 실시</th><td></td><td>O</td><td>당기 공란</td></tr>
    <tr><th>{chair}</th><td>{"O" if revised else "X"}</td><td>X</td><td>의장 선임</td></tr>
    </tbody></table></table-group>
    <div class="detail-principle"><section-1><p roleid="DetailedPrinciple_4-3">[304300] (세부원칙 4-3) - 이사 선임</p></section-1>
    <div>상기 세부원칙에 대한 준수여부를 간략하게 기술한다. (100자 이내)</div><div>주주의 의견을 청취합니다.</div>
    <div>다. 집중투표에 영향을 주는 이사 임기 변경 사유</div><div>{REASON}</div></div>
    <div class="detail-principle"><section-1><p roleid="DetailedPrinciple_1-1">[201100] (세부원칙 1-1) - 주총 정보</p></section-1>
    <div>사업보고서 제출일과 주주총회일 사이 기간</div></div>
    <div class="detail-principle"><section-1>[201500] (세부원칙 1-5) - 주주환원</section-1>
    {treasury if revised else ""}</div></body>"""


@pytest.fixture
def call(monkeypatch):
    class Documents:
        def api_call_snapshot(self):
            return 0

        async def lookup_corp_code_all(self, query):
            return [{"corp_code": "00126380", "stock_code": "005930", "corp_name": "삼성전자"}]

        async def get_company_info(self, code):
            return {"corp_cls": "Y"}

        async def search_filings(self, **kwargs):
            rows = [{"rcept_no": dt + "800001", "rcept_dt": dt, "report_nm": "기업지배구조보고서공시"}
                    for dt in ("20270531", "20260601")]
            return {"status": "000", "list": rows, "total_count": len(rows)}

        async def get_document_cached(self, receipt):
            return {"html": report(receipt.startswith("2027"))}

    async def reject_network(*args, **kwargs):
        pytest.fail("원문 경계 밖의 외부 호출")

    raw = Documents()
    monkeypatch.setattr(httpx.AsyncClient, "send", reject_network)
    for module in (company, corp_gov_report, filing_search):
        monkeypatch.setattr(module, "get_dart_client", lambda: raw)
    with TestClient(build_app()) as client:
        def invoke(scope, fmt="json", **kwargs):
            response = client.post("/mcp?opendart=fixture", headers={
                "Host": "open-proxy-mcp.fly.dev", "Accept": "application/json, text/event-stream"
            }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "corp_gov_report", "arguments": {
                    "company": "005930", "scope": scope, "format": fmt, **kwargs}}})
            result = response.json()["result"]
            assert not result.get("isError"), result
            body = result["content"][0]["text"]
            return json.loads(body) if fmt == "json" else body
        yield invoke


def test_report_preserves_row_values_and_comparison_basis(call):
    data = call("metrics")["data"]
    assert data["report_meta"]["metric_prior_header"] == PRIOR
    assert [(m["label"], m["current"], m["prior"], m["note"]) for m in data["metrics"]] == [
        (NEW_NOTICE, "O", "", "직전 보고서 없음"), (NEW_CHAIR, "O", "X", "의장 선임")]
    assert PRIOR in call("metrics", "md")
    assert f"| 항목 | {PRIOR} | 당기 |" in call("metrics", "chart")
    assert [m["label"] for m in call("summary")["data"]["metrics_summary"]] == [NEW_NOTICE, NEW_CHAIR]


def test_timeline_joins_the_renamed_chair_metric(call):
    changes = call("timeline")["data"]["transitions"]
    assert [(c["label"], c["from_val"], c["to_val"]) for c in changes] == [(NEW_CHAIR, "X", "O")]


def test_company_explanation_is_scoped_to_the_requested_principle(call):
    for fmt in ("md", "json"):
        payload = call("principles", fmt, principle="4-3")
        body = payload if fmt == "md" else payload["data"]["principle_detail"]["source_text"]
        assert REASON in body
        assert "사업보고서 제출일" not in body
    missing = call("principles", principle="2-3")
    assert missing["status"] != "exact" and missing["warnings"]
    assert not missing["data"]["principle_detail"]["source_text"]


def test_treasury_non_retirement_reason_is_in_the_table_and_source(call):
    row = call("tables")["data"]["tables"]["1-5-2-1"]["rows"][0]
    assert row == {"취득수량": "300", "소각수량": "0", "미소각 사유": "임직원 보상"}
    assert "300 | 0 | 임직원 보상" in call("principles", "md", principle="1-5")


def test_invalid_principle_selector_explains_how_to_request_one(call):
    for scope, number in [("summary", "1-1"), ("principles", "1")]:
        result = call(scope, principle=number)
        assert result["status"] == "error"
        assert "4-3" in result["warnings"][0]
