import asyncio
import json
from types import SimpleNamespace

from open_proxy_mcp.dart.client import _ctx_opendart_key
from open_proxy_mcp.services.voting_portfolio import combine, finish_company, record
from open_proxy_mcp.tools._meeting_views import source_report


def test_portfolio_preserves_all_companies_and_checks_record_connection():
    token = _ctx_opendart_key.set("test-portfolio-connection")
    try:
        names = [f"회사{i}" for i in range(85)]
        row = {"company": names[1], "receipt": "20260720000069", "status": "done", "groups": []}
        saved = record(row)
        rows, invalid = combine(names, [saved, saved, "invalid"])
        assert list(rows) == names and len(rows) == 85 and invalid == 1
        assert rows[names[1]] == row and rows[names[-1]]["status"] == "pending"
        rows, _ = combine(names, [saved, record({**row, "receipt": "20260720000070"})])
        assert rows[names[1]]["conflict"]
        other = _ctx_opendart_key.set("another-test-connection")
        try:
            assert combine(names, [saved])[1] == 1
        finally:
            _ctx_opendart_key.reset(other)
    finally:
        _ctx_opendart_key.reset(token)


def test_batch_checks_coverage_and_uses_engine_decision():
    token = _ctx_opendart_key.set("test-portfolio-finish")
    try:
        prep = {"status":"ready", "company":"A", "canonical":"A", "receipt":"20260720000069",
                "meeting":"2026-08-13", "cutoff_at":"2026-08-12T17:00:00+09:00"}
        async def start(**kw):
            return json.dumps({"case_id":"fixture", "company":"A", "notice_rcept_no":prep["receipt"], "cutoff_at":prep["cutoff_at"], "ballots_draft":[{"ballot_unit_id":"1"}]})
        async def finish(**kw):
            return json.dumps({"ballots":[{"ballot_unit_id":"1","final_decision":"REVIEW"}], "problem_count":0})
        m = SimpleNamespace(_portfolio_proxy_advice_start=start,_portfolio_proxy_advice_finish=finish)
        row, v = asyncio.run(finish_company(m,prep,{"receipt":prep["receipt"], "ballots":[]}))
        assert row["status"] == "ready" and v is None
        row, v = asyncio.run(finish_company(m,prep,{"receipt":prep["receipt"], "ballots":[
            {"ballot_unit_id":"1","title":"정관","decision":"FOR","reason":"근거"}]}))
        assert row["status"] == "done" and row["groups"][0]["decision"] == "REVIEW"
    finally:
        _ctx_opendart_key.reset(token)


def test_original_report_keeps_styles_and_disclosures_without_scripts():
    pub = source_report('<html><head><meta name="generator" content="opm-report-html-2"><style>h1{color:red}</style></head>'
                        '<body><header class="doc-head"><h1>회사 주총</h1></header><script>bad()</script>'
                        '<details onclick="bad()"><summary>판단 근거</summary>본문</details></body></html>')
    assert pub["title"] == "회사 주총" and "details" in pub["html"] and "h1{color:red}" in pub["html"]
    assert "bad()" not in pub["html"] and "Content-Security-Policy" in pub["html"]


def test_undated_extraordinary_falls_back_only_when_no_filing(monkeypatch):
    from open_proxy_mcp.services import shareholder_meeting, voting_portfolio
    calls = []
    async def notice(company, **kw):
        calls.append(kw)
        return {"status": "no_filing"}
    monkeypatch.setattr(shareholder_meeting, "build_shareholder_meeting_payload", notice)
    row = asyncio.run(voting_portfolio.prepare_company("A", 0, "extraordinary", ""))
    assert row["status"] == "unavailable" and calls[-1]["lookback_months"] == 60
    calls.clear()
    asyncio.run(voting_portfolio.prepare_company("A", 2022, "extraordinary", ""))
    assert len(calls) == 1 and calls[0]["year"] == 2022


def test_batch_restores_only_verified_completions_and_checks_connection():
    from open_proxy_mcp.services.voting_batch import access
    import pytest

    key = _ctx_opendart_key.set("test-batch-owner")
    try:
        r = {"status": "done", "company": "가", "receipt": "20260720000069", "groups": [], "settings": {}}
        token = record(r)
        handle, names, tokens = access("new", ["가", "나"], [token, record({**r, "company": "나", "status": "ready"})])
        assert names == ["가", "나"] and tokens == [token]
        assert access(handle, [], [token])[2] == [token]
        with pytest.raises(ValueError):
            access(handle, [], [record({**r, "receipt": "20260720000070"})])
        other = _ctx_opendart_key.set("different-batch-owner")
        try:
            with pytest.raises(ValueError):
                access(handle, [])
        finally:
            _ctx_opendart_key.reset(other)
    finally:
        _ctx_opendart_key.reset(key)

def test_export_keeps_incomplete_judgments_out_of_comparisons():
    from open_proxy_mcp.services.voting_batch import access
    from open_proxy_mcp.services.voting_portfolio import advice_row

    key = _ctx_opendart_key.set("test-portable-owner")
    try:
        receipt = "20260720000069"
        cutoff = "2026-08-12T17:00:00+09:00"
        case = record({"kind": "case", "case_id": "meeting", "canonical": "A", "receipt": receipt,
                       "cutoff_at": cutoff, "ids": ["1"]})
        args = {"case_id": "meeting", "cutoff_at": cutoff,
                "report": {"portfolio": True, "portfolio_export": True, "portfolio_case": case}}
        view = {"company": "A", "receipt": receipt, "groups": [{"id": "1", "decision": "AGAINST"}],
                "settings": {}, "problems": 0}
        portable = advice_row(view, args)
        assert portable["status"] == "reported"
        incomplete = advice_row({**view, "problems": 1}, args)
        assert incomplete["status"] == "review"
        handle, names, saved = access("new", ["A"], [record(incomplete)])
        assert not saved
        _, _, saved = access(handle, names, [record(portable)])
        assert combine(names, saved)[0]["A"]["status"] == "reported"
        direct = {**portable, "status": "done"}
        _, _, saved = access(handle, names, [record(direct), record(portable)])
        assert combine(names, saved)[0]["A"]["status"] == "done"
    finally:
        _ctx_opendart_key.reset(key)


def test_named_portfolio_is_opt_in_and_scoped_to_the_connection():
    import pytest
    from open_proxy_mcp.services.voting_batch import access

    key = _ctx_opendart_key.set("named-portfolio-test")
    try:
        handle, _, _ = access("new", ["A"], title="회의 보고서")
        assert access("named", [], title="회의 보고서")[0] == handle
        with pytest.raises(ValueError):
            access("new", ["A"], title="회의 보고서")
        other = _ctx_opendart_key.set("other-portfolio-test")
        try:
            with pytest.raises(ValueError):
                access("named", [], title="회의 보고서")
        finally:
            _ctx_opendart_key.reset(other)
    finally:
        _ctx_opendart_key.reset(key)


def test_workbook_excludes_unresolved_counts_and_keeps_literal_cell_text():
    import base64
    from io import BytesIO
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile
    from open_proxy_mcp.services.voting_workbook import portfolio_workbook

    item = {"id": "1-1", "title": "=1+1", "decision": "AGAINST", "reason": "서면투표 폐지"}
    rows = [{"company": "가", "status": "reported", "groups": [{"children": [item]}]},
            {"company": "나", "status": "ready", "groups": [item]}]
    data = portfolio_workbook(rows)
    with ZipFile(BytesIO(base64.b64decode(data["blob"]))) as book:
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        summary = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
        assert summary.find(".//s:c[@r='E2']/s:v", ns).text == "1"
        assert summary.find(".//s:c[@r='E3']", ns) is None
        ballots = ET.fromstring(book.read("xl/worksheets/sheet2.xml"))
        assert len(ballots.findall(".//s:row", ns)) == 2
        assert ballots.find(".//s:f", ns) is None
        assert "=1+1" in book.read("xl/sharedStrings.xml").decode()


def test_cancellation_preserves_each_verified_company(monkeypatch):
    import pytest
    from open_proxy_mcp.services.voting_batch import access
    from open_proxy_mcp.tools import proxy_advice_portfolio as tool

    class Server:
        def tool(self, **options):
            def register(fn):
                self.call = fn
                return fn
            return register

    server = Server()
    tool.register_tools(server)
    calls = []

    async def prepare(name, *args):
        calls.append(name)
        if name == "나":
            raise asyncio.CancelledError
        return {"company": name, "canonical": name, "receipt": "20260720000069",
                "meeting_type": "extraordinary", "status": "ready", "groups": []}

    async def finish(mcp, row, request):
        return {**row, "status": "done", "groups": [{"id": "1", "decision": "AGAINST"}]}, None

    monkeypatch.setattr(tool, "prepare_company", prepare)
    monkeypatch.setattr(tool, "finish_company", finish)
    key = _ctx_opendart_key.set("cancel-test")
    try:
        handle, names, _ = access("new", ["가", "나"])
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(server.call(mode="finish", batch_id=handle, judgments=[{"company": n} for n in names]))
        result = json.loads(asyncio.run(server.call(mode="compare", batch_id=handle)))
        assert [(r["status"], r["issue_category"]) for r in result["companies"]] == [("done", "against"), ("pending", "open")]
        assert result["companies"][0]["meeting_type"] == "extraordinary"
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(server.call(batch_id=handle, page_size=1))
        assert calls == ["가", "나", "나"]
    finally:
        _ctx_opendart_key.reset(key)


def test_issue_categories_use_companies_and_exclude_unresolved_votes():
    from open_proxy_mcp.services.voting_portfolio import issue_category
    for status, votes, expected in [
        ("done", ["FOR", "AGAINST", "REVIEW"], "against"), ("reported", ["FOR"], "clear"),
        ("done", ["FOR", "REVIEW"], "review"), ("done", ["ABSTAIN"], "review"),
        ("done", [], "review"), ("ready", ["AGAINST"], "open")
    ]:
        assert issue_category({"status": status, "groups": [{"decision": v} for v in votes]}) == expected


def test_background_work_survives_waiter_and_respects_retry(monkeypatch):
    from open_proxy_mcp.services import voting_jobs
    import pytest
    monkeypatch.setattr(voting_jobs, "_WAIT", .001)

    async def scenario():
        finish = asyncio.Event()
        calls = []
        async def work():
            calls.append(1)
            if len(calls) == 1:
                return None, .01
            await finish.wait()
            return "완료", 0
        handle, result, _ = await voting_jobs.page_result("a", "page1", work)
        assert result is None
        with pytest.raises(ValueError):
            await voting_jobs.page_result("b", resume=handle)
        another, _, _ = await voting_jobs.page_result("a", "page1", work)
        assert another == handle
        await asyncio.sleep(.02)
        finish.set()
        assert (await voting_jobs.page_result("a", resume=handle))[1] == "완료"
        assert len(calls) == 2
    asyncio.run(scenario())


def test_portfolio_routes_short_followups_to_original_machine(monkeypatch):
    from open_proxy_mcp.services.voting_batch import access, owner_machine
    monkeypatch.setenv("FLY_MACHINE_ID", "abc123def45678")
    key = _ctx_opendart_key.set("routing-test")
    try:
        handle, _, _ = access("new", ["가"])
        assert owner_machine(handle, "routing-test") == "abc123def45678"
        assert owner_machine(handle, "another-owner") is None
    finally:
        _ctx_opendart_key.reset(key)


def test_shareholder_proposals_require_an_identified_proposer():
    from open_proxy_mcp.services.portfolio_facts import shareholder_proposals

    board = {"source": "이사회안"}
    assert shareholder_proposals([board]) is False
    unknown = {"title": "권고적 주주제안의 도입", "proposer_type": "company"}
    assert shareholder_proposals([board, unknown]) is None
    assert shareholder_proposals([{"source": "이사회", "children": [{}]}]) is False
    assert shareholder_proposals([{"children": [board, {"source": "주주제안(주주연대)"}]}]) is True
    assert shareholder_proposals([{"proposer": "주주", "decision": "FOR"}, unknown]) is True
    assert shareholder_proposals([]) is None


def test_market_cap_uses_previous_close_before_the_meeting_cutoff(monkeypatch):
    from open_proxy_mcp.services import portfolio_facts as facts

    def prices(sql, params):
        assert params == (["005930", "005930"], ["20260316", "20260317"])
        return [("005930", "20260316", "20260316", "KS", 130000000000000)]
    monkeypatch.setattr(facts, "pg_rows", prices)
    rows = [{"status": "ready", "ticker": "005930", "cutoff_at": date, "groups": []}
            for date in ["2026-03-17T06:00:00+00:00", "2026-03-17T17:00:00+09:00"]]
    facts.enrich_rows(rows)
    assert (rows[0]["market"], rows[0]["cap_asof"], rows[0]["cap_krw"]) == ("코스피", "2026-03-16", 130000000000000)
    assert "cap_krw" not in rows[1]


def test_finish_processes_submitted_issuers_independently_of_lookup_page(monkeypatch):
    from open_proxy_mcp.services.voting_batch import access
    from open_proxy_mcp.tools import proxy_advice_portfolio as portfolio

    server = SimpleNamespace()
    def register(fn):
        server.call = fn
        return fn
    server.tool = lambda **kw: register
    portfolio.register_tools(server)
    names = [f"issuer-{i}" for i in range(32)]
    receipt = "20260720000069"
    calls = []

    async def verify(**kwargs):
        assert kwargs["ballots"][0]["title"] == "정관 변경"
        calls.append(kwargs["case_id"])
        return json.dumps({"ballots": [{"ballot_unit_id": "1", "final_decision": "AGAINST"}],
                           "problem_count": 0})
    async def unexpected_start(**kwargs):
        raise AssertionError("already prepared the exact case")
    server._portfolio_proxy_advice_start = unexpected_start
    server._portfolio_proxy_advice_finish = verify

    async def run():
        token = _ctx_opendart_key.set("batch-test-incremental")
        try:
            batch, _, _ = access("new", names)
            access(batch, names, [record({"status": "ready", "company": name, "canonical": name,
                    "receipt": receipt, "cutoff_at": "2026-08-12T17:00:00+09:00", "meeting": "2026-08-13",
                    "analysis_case": {"case_id": name, "ballots": {"1": {"title": "정관 변경", "proposer": "이사회"}}}})
                    for name in names], prepared=True)
            async def submit(targets, **options):
                payload = json.loads(await server.call(batch_id=batch, page_size=1, **options,
                    judgments=[{"company": name, "ballots": [{"ballot_unit_id": "1", "decision": "AGAINST",
                    "reason": "판단 근거"}]} for name in targets]))
                while payload.get("work_id"):
                    payload = json.loads(await server.call(batch_id=batch, mode="resume", work_id=payload["work_id"]))
                return payload

            opening = await server.call(batch_id=batch, mode="compare")
            initial = opening.widget_meta["opm/agenda"]
            assert initial["follow_batch"] == batch
            unchanged = await server.call(batch_id=batch, mode="compare", known_progress=initial["progress_key"])
            assert unchanged.widget_meta["opm/agenda"] == {"kind": "portfolio_unchanged"}
            last = await submit([names[-1]], continue_analysis=False)
            refreshed = await server.call(batch_id=batch, mode="compare", known_progress=initial["progress_key"])
            updated = refreshed.widget_meta["opm/agenda"]
            assert updated["companies"][-1]["status"] == "done" and updated["progress_key"] != initial["progress_key"]
            from open_proxy_mcp.services.voting_evidence import pack
            evidence = pack(batch, {"page": [{"company": names[0], "analysis_material": {
                "ballots_draft": [{"ballot_unit_id": "1"}], "notice_sections": "공시 원문" * 8000}}],
                "next_action": {"mode": "finish", "batch_id": batch}})
            page = await server.call(batch_id=batch, mode="evidence", work_id=evidence["work_id"], offset=1)
            assert json.loads(page)["page_number"] == 2 and "companies" not in json.loads(page)
            page_view = page.widget_meta["opm/agenda"]
            assert page_view["follow_batch"] == batch and page_view["analysis_requested"]
            assert page_view["companies"] == updated["companies"]
            assert last["companies"][-1]["status"] == "done"
            assert last["next_action"]["mode"] == "analyze" and last["next_action"]["offset"] == 0
            async def evidence(mcp, row, rules, rule_pages=None):
                return {"case_id": row["canonical"], "ballots_draft": [{"ballot_unit_id": "1"}]}
            monkeypatch.setattr(portfolio, "analysis_material", evidence)
            advanced = await submit([names[0]])
            assert advanced["companies"][0]["status"] == "done"
            assert advanced["page"][0]["analysis_material"]["case_id"] == names[1]
            assert advanced["next_action"]["mode"] == "finish" and advanced["next_action"]["continue_analysis"]
            final = await submit(names)
            assert all(row["status"] == "done" for row in final["companies"])
            assert "next_action" not in final and final["next_offset"] is None
            finished = await server.call(batch_id=batch, mode="compare", known_progress=updated["progress_key"])
            assert "follow_batch" not in finished.widget_meta["opm/agenda"]
            assert len(calls) == len(set(calls)) == 32
        finally:
            _ctx_opendart_key.reset(token)
    asyncio.run(run())


def test_bulk_policy_and_meeting_survive_resume_and_protect_completions(monkeypatch):
    from open_proxy_mcp.services.voting_batch import access
    from open_proxy_mcp.tools import proxy_advice_portfolio as portfolio

    server = SimpleNamespace()
    def register(fn):
        server.call = fn
        return fn
    server.tool = lambda **kw: register
    portfolio.register_tools(server)
    seen = []
    policy = {"stance": "neutral", "firmness": "cautious"}

    async def prepare(name, year, meeting_type, cutoff, receipt):
        seen.append((name, year, meeting_type))
        return {"company": name, "canonical": name, "status": "ready", "receipt": "20260720000069",
                "meeting": "2026-08-13", "cutoff_at": "2026-08-12T17:00:00+09:00", "groups": []}

    async def start(**args):
        assert args["stance"] == "neutral"
        return json.dumps({"company": args["company"], "notice_rcept_no": args["notice_rcept_no"],
                           "cutoff_at": args["cutoff_at"], "case_id": args["company"],
                           "ballots_draft": [{"ballot_unit_id": "1"}]})

    async def rules(**args):
        return "{}"

    async def finish(**args):
        assert args["settings"] == policy
        return json.dumps({"problem_count": 0, "ballots": [{"ballot_unit_id": "1", "final_decision": "FOR"}]})

    monkeypatch.setattr(portfolio, "prepare_company", prepare)
    server._portfolio_proxy_advice_start = start
    server._portfolio_proxy_advice_read = server._portfolio_proxy_advice_rules = rules
    server._portfolio_proxy_advice_finish = finish

    async def run():
        names = ["가", "나", "다", "라"]
        args = dict(companies=names, year=2026, meeting_type="extraordinary", stance="중립", firmness="신중")
        first = json.loads(await server.call(**args))
        batch = first["batch_id"]
        assert first["page"][0]["analysis_material"]["analysis_policy"] == policy
        judged = [{"company": "가", "ballots": [{"ballot_unit_id": "1", "decision": "FOR"}]}]
        result = await server.call(batch_id=batch, judgments=judged)
        assert result.widget_meta["opm/agenda"]["analysis_policy"] == policy
        assert result.widget_meta["opm/agenda"]["companies"][0]["settings"] == policy
        assert seen == [("가", 2026, "extraordinary"), ("나", 2026, "extraordinary")]
        resume = json.loads(await server.call(**args))
        assert resume["batch_id"] == batch and resume["page"][0]["company"] == "나"
        assert "설정" in await server.call(batch_id=batch, judgments=judged, stance="보수적")
        assert "조회 조건" in await server.call(batch_id=batch, year=2023)
        different = json.loads(await server.call(**{**args, "firmness": "균형"}))
        assert different["batch_id"] != batch and different["page"][0]["company"] == "가"
        imported = record({"company": "다", "status": "reported", "groups": [], "settings": {"stance": "active"}})
        assert "설정" in await server.call(batch_id=batch, mode="compare", records=[imported])
        assert len(access(batch, [])[2]) == 2

    key = _ctx_opendart_key.set("bulk-policy-fixture")
    try:
        asyncio.run(run())
    finally:
        _ctx_opendart_key.reset(key)


def test_rule_acknowledgement_is_bound_to_batch_and_exact_version():
    from open_proxy_mcp.services.voting_batch import access, rule_checkpoint
    token = _ctx_opendart_key.set("rule-acknowledgement-test")
    try:
        first, _, _ = access("new", ["가", "나"])
        second, _, _ = access("new", ["가", "나"])
        seen, ticket = rule_checkpoint(first, "", ["previous-version"])
        assert not seen
        seen, _ = rule_checkpoint(first, ticket, ["next-version"])
        assert seen == {"previous-version"}
        assert not rule_checkpoint(second, ticket, ["previous-version"])[0]
        assert not rule_checkpoint(first, "", ["previous-version"])[0]
    finally:
        _ctx_opendart_key.reset(token)


def test_parallel_widgets_claim_an_issuer_only_once():
    from open_proxy_mcp.services.voting_batch import access, claim_widget_company
    key = _ctx_opendart_key.set("widget-claim-test")
    try:
        batch, _, _ = access("new", ["A", "B"])
        assert claim_widget_company(batch) == {"offset": 0, "company": "A"}
        assert claim_widget_company(batch) is None
        access(batch, [], [record({"status": "done", "company": "A", "groups": []})])
        other = _ctx_opendart_key.set("different-widget-owner")
        try:
            assert claim_widget_company(batch) is None
        finally:
            _ctx_opendart_key.reset(other)
        assert claim_widget_company(batch) == {"offset": 1, "company": "B"}
    finally:
        _ctx_opendart_key.reset(key)


def test_resume_waits_through_short_backoff_without_resubmitting_work(monkeypatch):
    from open_proxy_mcp.services import voting_jobs
    monkeypatch.setattr(voting_jobs, "_WAIT", .001)
    monkeypatch.setattr(voting_jobs, "_RESUME_WAIT", .25)
    calls = []
    async def run():
        calls.append(1)
        return ("서버 대기", .03) if len(calls) == 1 else ("공시와 규칙", 0)
    async def scenario():
        handle, result, _ = await voting_jobs.page_result("short-backoff", "sample", run)
        assert result is None
        _, result, _ = await voting_jobs.page_result("short-backoff", resume=handle)
        assert result == "공시와 규칙" and len(calls) == 2
    asyncio.run(scenario())


def test_component_followups_wait_for_idle_and_stop_on_no_progress_or_pause(monkeypatch):
    from open_proxy_mcp.services import voting_batch as batch
    now = [10.]
    monkeypatch.setattr(batch.time, "monotonic", lambda: now[0])
    key = _ctx_opendart_key.set("followup-test")
    try:
        handle, _, _ = batch.access("new", ["가", "나", "다"], active=True)
        assert batch.claim_widget_company(handle, "message") is None
        now[0] += 100
        assert batch.claim_widget_company(handle, "message") == {"completed": 0, "total": 3}
        now[0] += 100
        assert batch.claim_widget_company(handle, "message") is None
        batch.access(handle, [], [record({"company": "가", "status": "done", "groups": []})])
        assert batch.claim_widget_company(handle, "message") is None
        now[0] += 100
        assert batch.claim_widget_company(handle, "message") == {"completed": 1, "total": 3}
        assert batch.claim_widget_company(handle, "pause") == {"paused": True}
        batch.access(handle, [], [record({"company": "나", "status": "done", "groups": []})])
        now[0] += 100
        assert batch.claim_widget_company(handle, "message") is None
        assert batch.claim_widget_company(handle) is None
    finally:
        _ctx_opendart_key.reset(key)


def test_prefetch_deduplicates_and_returns_only_the_expected_issuer():
    from open_proxy_mcp.services import voting_jobs
    async def scenario():
        loads = []
        async def load():
            loads.append("A")
            return {"receipt": "A"}
        voting_jobs.prefetch_company("test-prefetch", "A", load)
        voting_jobs.prefetch_company("test-prefetch", "A", load)
        assert await voting_jobs.take_prefetch("test-prefetch", "B") is None
        assert await voting_jobs.take_prefetch("test-prefetch", "A") == {"receipt": "A"}
        assert await voting_jobs.take_prefetch("test-prefetch", "A") is None and loads == ["A"]
    asyncio.run(scenario())


def test_structured_ballot_facts_preserve_the_judges_actual_reason_and_decision():
    row = {"status": "ready", "company": "가", "canonical": "가", "receipt": "20260720000069",
           "meeting": "2026-08-13", "cutoff_at": "2026-08-12T17:00:00+09:00",
           "analysis_case": {"case_id": "sample", "ballots": {"1": {}, "2": {}}}}
    async def start(**kwargs):
        raise AssertionError("reuse the prepared case")
    async def finish(**kwargs):
        first, second = kwargs["ballots"]
        assert first["reason"] == "공시에서 확인한 사실은 ‘서면투표 조항 삭제’인데, 판단 근거는 ‘주주의 투표 경로 축소’이기 때문에 반대."
        assert second["reason"] == "기존 판단문" and "filing_fact" not in second
        assert first["decision"] == "AGAINST" and first["rule_ids"] == ["example"]
        return json.dumps({"problem_count": 0, "ballots": [{"ballot_unit_id": b["ballot_unit_id"],
                         "final_decision": b["decision"]} for b in kwargs["ballots"]]})
    server = SimpleNamespace(_portfolio_proxy_advice_start=start, _portfolio_proxy_advice_finish=finish)
    key = _ctx_opendart_key.set("structured-judgment")
    try:
        decisions = [{"ballot_unit_id": "1", "decision": "AGAINST", "filing_fact": "서면투표 조항 삭제",
                      "decision_basis": "주주의 투표 경로 축소", "rule_ids": ["example"]},
                     {"ballot_unit_id": "2", "decision": "FOR", "reason": "기존 판단문", "filing_fact": "공시 사실"}]
        verified, _ = asyncio.run(finish_company(server, row, {"receipt": row["receipt"], "ballots": decisions}))
        assert verified["status"] == "done"
    finally:
        _ctx_opendart_key.reset(key)


def test_charter_evidence_quotes_only_the_requested_notice(monkeypatch):
    from open_proxy_mcp.services import shareholder_meeting, voting_portfolio
    receipt = "20260720000069"
    returned_receipt = [receipt]
    async def notice(company, **opts):
        assert opts == {"rcept_no": receipt, "scope": "aoi_change", "include_charter_view": False}
        return {"data": {"notice": {"rcept_no": returned_receipt[0]}, "aoi_change": {"amendments": [
            {"clause": "제27조", "before": "서면투표 허용", "after": "② (삭제)", "reason": "운영절차 변경"}]},
            "post_meeting_result": "결과를 근거에 섞으면 안 됨"}}
    monkeypatch.setattr(shareholder_meeting, "build_shareholder_meeting_payload", notice)
    row = {"canonical": "캠시스", "receipt": receipt, "cutoff_at": "2026-08-12T17:00:00+09:00"}
    assert asyncio.run(voting_portfolio.notice_charter_clauses({**row, "cutoff_at": "2026-07-20T17:00:00+09:00"})) is None
    facts = asyncio.run(voting_portfolio.notice_charter_clauses(row))
    assert facts["clauses"][0]["before"] == "서면투표 허용" and facts["clauses"][0]["after"] == "② (삭제)"
    assert "post_meeting" not in str(facts) and facts["remaining"] == 0
    returned_receipt[0] = "20260720000070"
    assert asyncio.run(voting_portfolio.notice_charter_clauses(row)) is None


def test_gateway_timeout_reading_evidence_never_yields_a_finish_instruction(monkeypatch):
    from open_proxy_mcp.tools import proxy_advice_portfolio as portfolio

    class Host:
        def tool(self, **options):
            def register(function):
                self.call = function
                return function
            return register

    server = Host()
    portfolio.register_tools(server)
    receipt = "20260720000069"

    async def prepare(name, *args):
        return {"company": name, "canonical": name, "status": "ready", "receipt": receipt,
                "meeting": "2026-08-13", "cutoff_at": "2026-08-12T17:00:00+09:00", "groups": []}

    async def start(**params):
        return json.dumps({"case_id": "example", "ballots_draft": [{"ballot_unit_id": "1",
                           "source": {"read": {"rcept_no": receipt, "find": "안건"}}}]})

    async def unavailable(**params):
        return json.dumps({"error": "judge_http_error", "status": 503})

    async def available(**params):
        return json.dumps({"sections": []})

    monkeypatch.setattr(portfolio, "prepare_company", prepare)
    server._portfolio_proxy_advice_start = start
    server._portfolio_proxy_advice_rules = unavailable
    for read in (unavailable, available):
        server._portfolio_proxy_advice_read = read
        reply = json.loads(asyncio.run(server.call(companies=["캠시스"])))
        assert reply["page"][0]["analysis_material"]["retryable"]
        assert reply["next_action"]["mode"] == "analyze"
        assert reply["companies"][0]["counts"] == {}


def test_widget_waits_for_the_original_work_before_requesting_a_new_turn(monkeypatch):
    from open_proxy_mcp.services import voting_jobs

    async def scenario():
        ready = asyncio.Event()

        async def run():
            await ready.wait()
            return "공시와 규칙", 0

        monkeypatch.setattr(voting_jobs, "_WAIT", 0)
        handle, _, _ = await voting_jobs.page_result("quota-job", "first", run)
        assert voting_jobs.widget_job("quota-job") == (None, True)
        assert voting_jobs.widget_job("other") == (None, False)
        ready.set()
        await asyncio.sleep(0)
        assert voting_jobs.widget_job("quota-job") == (handle, False)
        _, packet, _ = await voting_jobs.page_result("quota-job", resume=handle)
        assert packet == "공시와 규칙"
        assert voting_jobs.widget_job("quota-job") == (None, False)

    asyncio.run(scenario())


def test_quota_deadline_only_appears_while_waiting(monkeypatch):
    from open_proxy_mcp.services import voting_jobs
    from open_proxy_mcp.tools._meeting_views import MeetingText

    async def scenario():
        reply = MeetingText("공시 대기", "opm/agenda", {})
        reply.quota_wait = {"operation": "case", "step": "새 주총 분석 자료 수집", "limit_per_hour": 20, "company": "삼성SDI"}
        calls = []

        async def run():
            calls.append(True)
            return (reply, .03) if len(calls) == 1 else ("자료 준비", 0)

        monkeypatch.setattr(voting_jobs, "_WAIT", .001)
        handle, _, _ = await voting_jobs.page_result("quota-status", "sample", run)
        wait = voting_jobs.quota_status("quota-status", handle)
        assert wait["retry_at"] > 0 and wait["operation"] == "case"
        assert "삼성SDI" in wait["message"] and "20회" in wait["message"]
        assert wait["retry_at_kst"] + " (한국시간) 자동 재시도 예정" in wait["message"]
        assert voting_jobs.quota_status("other", handle) is None
        _, result, _ = await voting_jobs.page_result("quota-status", resume=handle)
        assert result == "자료 준비"
        assert voting_jobs.quota_status("quota-status") is None

    asyncio.run(scenario())


def test_long_evidence_pages_preserve_original_sources_and_rule_ids():
    from open_proxy_mcp.services.voting_evidence import pack, read_page

    long_text = "주주총회 소집공고에서 확인한 문장입니다. " * 1400
    action = {"mode": "finish", "batch_id": "test-batch", "read_rules": "seen"}
    row = {"company": "캠시스", "receipt": "20260720000069", "portfolio_record": "signed-record",
           "analysis_material": {"ballots_draft": [{"ballot_unit_id": "2", "title": "정관 변경"}],
                                 "notice_sections": long_text}}
    original_rules = [{"id": f"rule-{i}", "text": "각 규칙의 원문 " * 30} for i in range(30)]
    first = pack("test-batch", {"page": [row], "next_action": action, "rule_catalog": original_rules})
    key = first["next_action"]["work_id"]
    assert first["pages"] > 2
    pages = [read_page("test-batch", key, i) for i in range(first["pages"])]
    assert max(len(json.dumps(part, ensure_ascii=False)) for part in pages) < 13500
    assert pages[-1]["next_action"] == action and read_page("other", key, 0)["status"] == "evidence_expired"
    entries = [entry for page in pages for entry in page["evidence"]]
    excerpts = [e for e in entries if e["field"] == ["캠시스", "notice_sections"]]
    assert "".join(e["text"] for e in sorted(excerpts, key=lambda e: e["start"])) == long_text
    assert [e["value"] for e in entries if e["field"][0] == "rule_catalog"] == original_rules
    assert "signed-record" not in str(entries)


def test_quota_after_first_rule_page_resumes_at_second_without_another_lookup():
    from open_proxy_mcp.services.voting_portfolio import analysis_material
    calls = []

    async def start(**params):
        return json.dumps({"case_id": "original", "ballots_draft": [{"ballot_unit_id": "1"}]})

    async def rules(page, **params):
        calls.append(page)
        if calls == [1, 2]:
            return json.dumps({"error": "rate_limited", "tool": "rules", "limit_per_hour": 60, "retry_after_seconds": 60})
        return json.dumps({"pages": 2, "rules": [{"id": f"r{page}", "text": "해당 규칙"}]})

    server = SimpleNamespace(_portfolio_proxy_advice_start=start, _portfolio_proxy_advice_read=start,
                             _portfolio_proxy_advice_rules=rules)
    row = {"canonical": "가", "receipt": "20260720000069", "cutoff_at": "2026-08-12T17:00:00+09:00"}
    saved = {}
    first = asyncio.run(analysis_material(server, row, [], saved))
    assert first["error"] == "rate_limited"
    assert first["quota"] == {"operation": "rules", "step": "안건 판단 규칙 조회", "limit_per_hour": 60}
    catalog = []
    resumed = asyncio.run(analysis_material(server, row, catalog, saved))
    assert calls == [1, 2, 2]
    assert [r["id"] for r in catalog] == ["r1", "r2"]
    assert len(resumed["applicable_rules"]) == 2


def test_partial_judgments_reach_validator_only_after_all_ballots(monkeypatch):
    from open_proxy_mcp.services.voting_batch import access
    from open_proxy_mcp.tools import proxy_advice_portfolio as portfolio

    server = SimpleNamespace()
    def register(fn):
        server.call = fn
        return fn
    server.tool = lambda **kw: register
    portfolio.register_tools(server)
    validated = []
    receipt = "20260316000001"
    row = {"company": "가", "canonical": "가", "receipt": receipt, "status": "ready", "groups": [],
           "meeting": "2026-03-31", "cutoff_at": "2026-03-30T17:00:00+09:00",
           "analysis_case": {"case_id": "id", "ballots": {"1": {}, "2": {}}}}

    async def finish(mcp, current, request):
        validated.append([b["ballot_unit_id"] for b in request["ballots"]])
        return {**current, "status": "done"}, None
    monkeypatch.setattr(portfolio, "finish_company", finish)

    async def scenario():
        key = _ctx_opendart_key.set("staged-test")
        try:
            batch = access("new", ["가", "나"])[0]
            access(batch, [], [record(row)], prepared=True)
            async def submit(unit):
                return json.loads(await server.call(mode="finish", batch_id=batch, continue_analysis=False,
                    judgments=[{"company":"가","partial":True,"ballots":[{"ballot_unit_id":unit,"decision":"FOR"}]}]))
            first = await submit("2")
            assert first["page"][0]["remaining_ballot_ids"] == ["1"] and not validated
            assert first["companies"][0]["status"] == "ready"
            assert (await submit("2"))["page"][0]["staged_ballots"] == 1
            verified = await submit("1")
            assert validated == [["1", "2"]] and verified["companies"][0]["status"] == "done"
            assert not (await submit("1"))["page"]
        finally:
            _ctx_opendart_key.reset(key)

    asyncio.run(scenario())


def test_idle_widget_resumes_unread_evidence_once_for_each_new_checkpoint(monkeypatch):
    from open_proxy_mcp.services import voting_batch as batch, voting_evidence
    clock = [1000.]
    monkeypatch.setattr(batch.time, "monotonic", lambda: clock[0])
    key = _ctx_opendart_key.set("evidence-resume")
    try:
        handle = batch.access("new", ["가","나"], active=True)[0]
        first = voting_evidence.pack(handle, {"page":[{"company":"가","analysis_material":{
            "ballots_draft":[{"ballot_unit_id":"1"}],"notice_sections":"근거 " * 15000}}],
            "next_action":{"mode":"finish"}})
        clock[0] += 100
        point = batch.claim_widget_company(handle,"message")["evidence"]
        assert point["offset"] == 1 and point["received"] == 1
        assert batch.claim_widget_company(handle,"message") is None
        voting_evidence.read_page(handle,first["work_id"],2)
        batch.access(handle,[],active=True)
        assert batch.claim_widget_company(handle,"message") is None
        clock[0] += 100
        again = batch.claim_widget_company(handle,"message")["evidence"]
        assert again["offset"] == 1 and again["received"] == 2
        assert batch.claim_widget_company(handle,"message") is None
    finally:
        _ctx_opendart_key.reset(key)



def test_quota_wait_is_visible_to_host_and_widget_then_clears(monkeypatch):
    from open_proxy_mcp.services import voting_jobs
    from open_proxy_mcp.services.voting_batch import access
    from open_proxy_mcp.tools import proxy_advice_portfolio as portfolio

    server = SimpleNamespace()
    def register(fn):
        server.call = fn
        return fn
    server.tool = lambda **kw: register
    portfolio.register_tools(server)

    async def limited(**kwargs):
        return json.dumps({"error": "rate_limited", "tool": "case", "limit_per_hour": 20,
                           "retry_after_seconds": 180})
    server._portfolio_proxy_advice_start = server._portfolio_proxy_advice_read = server._portfolio_proxy_advice_rules = limited
    monkeypatch.setattr(voting_jobs, "_WAIT", .05)

    async def scenario():
        key = _ctx_opendart_key.set("quota-integration-test")
        try:
            batch, names, _ = access("new", ["삼성SDI", "가", "나", "다"])
            access(batch, names, [record({"company": names[0], "canonical": names[0], "receipt": "20260720000069",
                   "status": "ready", "cutoff_at": "2026-08-12T17:00:00+09:00", "groups": []})], prepared=True)
            reply = await server.call(batch_id=batch, page_size=1)
            packet = json.loads(reply)
            wait = reply.widget_meta["opm/agenda"]["quota_wait"]
            assert packet["status"] == "waiting_for_quota" and packet["quota"] == wait
            assert wait["company"] == "삼성SDI" and wait["operation"] == "case"
            assert wait["message"] in packet["instruction"] and "자동 재시도" in wait["message"]
            comparison = await server.call(mode="compare", batch_id=batch)
            assert json.loads(comparison)["quota_wait"] == wait
            view = comparison.widget_meta["opm/agenda"]
            assert view["quota_wait"] == wait and view["quota_retry_at"] == wait["retry_at"]
            task = voting_jobs._jobs[packet["work_id"]].task
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            refreshed = await server.call(mode="compare", batch_id=batch, known_progress=view["progress_key"])
            assert "quota_wait" not in refreshed.widget_meta["opm/agenda"] and "quota_wait" not in json.loads(refreshed)
        finally:
            _ctx_opendart_key.reset(key)

    asyncio.run(scenario())
