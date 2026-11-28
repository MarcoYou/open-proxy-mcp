import asyncio
import json

from open_proxy_mcp.tools import _wrap_tool_errors
from open_proxy_mcp.tools._charts import with_chart_output
from open_proxy_mcp.tools._meeting_views import MeetingText, numbered_groups


def test_out_of_order_hierarchy_preserves_parent_and_siblings():
    groups = numbered_groups([{"id": "2-1", "title": "가"}, {"id": "2", "title": "상위"},
                              {"id": "2-2-1", "title": "나"}, {"id": "A", "title": "별도"}])
    assert [g["title"] for g in groups] == ["상위", "별도"]
    assert [r["id"] for r in groups[0]["children"]] == ["2-1", "2-2"]
    assert groups[0]["children"][1]["children"][0]["title"] == "나"


def test_finish_uses_final_decision_and_retains_original_report():
    raw = json.dumps({"ballots": [{"ballot_unit_id": "2-1", "final_decision": "REVIEW"}],
                      "report_markdown": "보고서", "problem_count": 1}, ensure_ascii=False)

    async def proxy_advice_finish(ballots):
        return raw
    tool = with_chart_output(proxy_advice_finish)
    result = asyncio.run(tool(ballots=[{"ballot_unit_id": "2-1", "title": "선임", "decision": "FOR", "reason": "근거"}]))
    view = result.meta["opm/agenda"]
    row = view["groups"][0]["children"][0]
    assert (row["title"], row["decision"], row["reason"]) == ("선임", "REVIEW", "근거")
    assert view["report"] == "보고서" and result.structured_content == {"result": raw}


def test_notice_preserves_plain_response_and_native_metadata():
    async def shareholder_meeting_notice():
        return MeetingText("기존 응답", "opm/agenda", {"groups": []})
    result = asyncio.run(_wrap_tool_errors(shareholder_meeting_notice)())
    assert "기존 응답" in result.content[0].text and result.meta["opm/agenda"] == {"groups": []}


def test_results_keep_charter_and_ballot_details_together():
    from open_proxy_mcp.tools._meeting_views import result_view

    result = result_view("원문", {"data": {"canonical_name": "예시", "charter_meetings": [{"ballots": []}],
                        "results": {"items": [{"number": "제2-1호", "agenda": "정관 변경", "passed": "가결",
                                               "remark": "비고 원문", "approval_rate_voted": 0}]}}})
    view = result.widget_meta["opm/agenda"]
    assert view["meetings"][0]["company"] == "예시"
    child = view["groups"][0]["children"][0]
    assert (child["title"], child["decision"], child["remark"], child["voted_rate"]) == ("정관 변경", "가결", "비고 원문", 0)
    assert result == "원문"


def test_html_report_becomes_readable_sections_without_executable_markup():
    from open_proxy_mcp.tools._meeting_views import report_sections

    html = """<main><section><header><h2>권고 요약</h2></header><p>미검토 초안</p><script>example()</script>
              <table><tr><th>안건</th><td>1호</td></tr></table>
              <a href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260720000069">공시</a></section></main>"""
    sections = report_sections(html)
    assert sections[0]["title"] == "권고 요약"
    text = json.dumps(sections, ensure_ascii=False)
    assert "미검토 초안" in text and '"tag": "table"' in text and "rcpNo=20260720000069" in text
    assert "example()" not in text and "script" not in text
