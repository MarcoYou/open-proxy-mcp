"""Source-boundary regressions for SEC period matching, publication cutoffs and evidence."""
from open_proxy_mcp.services import sec_edgar as sec
from open_proxy_mcp.services.sec_financials import _records, release_quarter
from open_proxy_mcp.services.us_earnings import merge_latest
from open_proxy_mcp.tools.us_filings import excerpts
import pytest


FILING = {"form": "8-K", "filed": "2026-11-17", "accession": "0001045810-26-000088"}


def release(title="Consolidated statements of income", profit="77,520", header="Three Months Ended"):
    return f"""<p>{title}</p><p>(in millions)</p><div id="income"></div><table>
    <tr><th></th><th colspan="2">{header}</th><th>Nine Months Ended</th></tr>
    <tr><td></td><td>October 25,</td><td>October 26,</td><td>October 25,</td></tr>
    <tr><td></td><td>2026</td><td>2025</td><td>2026</td></tr>
    <tr><td>Revenue</td><td>$115,844</td><td>$57,006</td><td>$293,681</td></tr>
    <tr><td>Operating income</td><td>{profit}</td><td>36,010</td><td>194,791</td></tr></table>"""


def test_consolidated_quarter_only_and_empty_cell():
    for missing, expected in [("", None), ("0", 0), ("77,520", 77520000000)]:
        row = release_quarter(release(profit=missing), FILING, "https://www.sec.gov/example.htm", "USD")
        assert (row["date"], row["operating_income"]) == ("2026-10-25", expected)
        assert row["evidence"]["revenue"]["url"].endswith("#income")
    assert release_quarter(release("Mobile business segment results"), FILING, "x", "USD") is None
    assert release_quarter(release("Non-GAAP consolidated statements of income"), FILING, "x", "USD") is None
    assert release_quarter(release(header="Nine Months Ended"), FILING, "x", "USD") is None


def test_amended_and_original_documents_respect_publication_cutoff():
    original, revised = "0000001234-26-000001", "0000001234-26-000002"
    def fact(start, filed, acc, form, val):
        return dict(start=start,end="2026-09-30",filed=filed,accn=acc,form=form,val=val)
    tree = {"OperatingIncomeLoss": {"units": {"USD": [
        fact("2026-07-01","2026-10-15",original,"10-Q",2),
        fact("2026-01-01","2026-10-15",original,"10-Q",95),
        fact("2026-07-01","2026-11-02",revised,"10-Q/A",3)]}}}
    def rows(cutoff, acc=""):
        return _records(tree,"0000001234","2026-01-01",cutoff,[],acc)
    assert not rows("2026-10-14")
    assert rows("2026-10-17")[0]["operating_income"] == 2
    assert rows("2026-12-01")[0]["operating_income"] == 3
    assert rows("2026-12-01",original)[0]["operating_income"] == 2


def test_merge_requires_corroboration_preserves_yahoo_date():
    report = release_quarter(release(),FILING,"https://www.sec.gov/example.htm","USD")
    row = {"date":"2026-10-31","currency":"USD","revenue":115844000000,"operating_income":None}
    result = merge_latest([row],[report],"USD")[0]
    assert result["date"] == "2026-10-25" and result["yahoo_date"] == "2026-10-31"
    assert set(result["evidence"]) == {"operating_income"}
    for other in [{**row, "revenue":100}, {**row, "currency":"TWD"}]:
        assert merge_latest([other],[report],"USD") == [other]


def test_notice_part_three_excludes_instructions():
    reason = "An independent investigation and a review of internal controls delayed the quarterly filing."
    html = f"<p>See Part III of this form for relevant information and additional guidance on this form.</p><p>PART III - NARRATIVE</p><div>{reason}</div><p>PART IV</p>"
    assert excerpts(html,True) == reason


def test_urls_dates_validation():
    with pytest.raises(sec.SecError):
        sec.archive("123","../../test")
    with pytest.raises(sec.SecError):
        sec.iso_day("20261240")


@pytest.mark.parametrize(("status", "expected"), [(403, "access_denied"), (429, "rate_limited"),
                                                 (404, "not_found"), (503, "upstream_error")])
def test_sec_read_distinguishes_failure_and_never_retries(monkeypatch, status, expected):
    import asyncio
    import httpx
    seen = []
    async def throttle(_):
        pass
    def respond(req):
        seen.append(req.url.path)
        return httpx.Response(status)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            await sec.read(client, sec.DATA + "/example", json_data=True)
    monkeypatch.setattr(sec, "throttle_web_request", throttle)
    with pytest.raises(sec.SecError) as e:
        asyncio.run(run())
    assert e.value.status == expected and seen == ["/example"]

def test_missing_q4_uses_matching_annual_and_nine_month_filings_only():
    annual, interim = "0000001234-26-000001", "0000001234-25-000009"
    filings = [{"period": "2025-12-31", "accession": annual, "url": "https://www.sec.gov/annual"},
               {"period": "2025-09-30", "accession": interim, "url": "https://www.sec.gov/interim"}]
    y = dict(start="2025-01-01", end="2025-12-31", filed="2026-02-01", accn=annual, form="10-K", fp="FY", val=100)
    n = dict(start="2025-01-01", end="2025-09-30", filed="2025-10-31", accn=interim, form="10-Q", fp="Q3", val=110)
    def read(facts, cutoff="2026-02-02"):
        return _records({"OperatingIncomeLoss": {"units": {"USD": facts}}}, "0000001234",
                        "2025-12-31", cutoff, filings)
    row, = read([y, n])
    assert row["operating_income"] == -10 and row["evidence"]["operating_income"]["nine_month_url"] == filings[1]["url"]
    assert not read([y,n], "2026-01-31")
    assert not read([y, {**n, "start": "2025-01-02"}])
    assert not read([y, {**n, "filed": "2026-02-02"}])
    direct = {**y, "val": -9, "start": "2025-10-01"}
    assert read([y,n,direct])[0]["operating_income"] == -9


def test_quarter_year_columns_use_current_quarter_beside_prior_year_and_annual_totals():
    html = """<p>Consolidated statements of income</p><p>(in millions)</p><table>
        <tr><td></td><th colspan="2">Quarter Ended December 31,</th><th>Year Ended December 31,</th></tr>
        <tr><td></td><th>2024</th><th>2025</th><th>2025</th></tr>
        <tr><td>Revenues</td><td>$96,469</td><td>$113,828</td><td>$402,836</td></tr>
        <tr><td>Income from operations</td><td>30,972</td><td>35,934</td><td>129,039</td></tr></table>"""
    q = release_quarter(html, FILING, "https://www.sec.gov/example.htm", "USD")
    assert (q["date"], q["revenue"], q["operating_income"]) == ("2025-12-31", 113828000000, 35934000000)


@pytest.mark.parametrize("yahoo_available", [True, False])
def test_quarter_history_survives_stalled_optional_exhibit(monkeypatch, yahoo_available):
    import asyncio
    from datetime import date, timedelta

    import anyio
    import httpx

    from open_proxy_mcp.services import us_earnings

    ends = ["2024-12-28", "2025-03-29", "2025-06-28", "2025-09-27",
            "2025-12-27", "2026-03-28", "2026-06-27", "2026-09-26"]
    recent = {k: [] for k in ("accessionNumber", "filingDate", "reportDate", "items", "form", "primaryDocument")}
    facts = []

    def filing(end, form, items=""):
        accession = f"0000001234-26-{len(recent['form']) + 1:06d}"
        filed = (date.fromisoformat(end) + timedelta(days=24)).isoformat()
        document = {"accessionNumber": accession, "filingDate": filed, "reportDate": end,
                    "items": items, "form": form, "primaryDocument": "report.htm"}
        for key, value in document.items():
            recent[key].append(value)
        return dict(end=end, filed=filed, accn=accession, form=form)

    for i, end in enumerate(ends):
        if i == 3:
            facts.append(dict(filing(end, "10-K"), start="2024-09-29", fp="FY", val=400))
            filing(end, "8-K", "2.02")
        else:
            start = (date.fromisoformat(end) - timedelta(days=90)).isoformat()
            report = filing(end, "10-K" if i == 7 else "10-Q")
            facts.append(dict(report, start=start, val=100))
            if i == 2:
                facts.append(dict(report, start="2024-09-29", fp="Q3", val=300))
    consulted = []

    async def respond(request):
        if "/submissions/" in request.url.path:
            return httpx.Response(200, json={"name": "Example", "filings": {"recent": recent}})
        if "/companyfacts/" in request.url.path:
            concept = {"units": {"USD": facts}}
            return httpx.Response(200, json={"facts": {"us-gaap": {
                "Revenues": concept, "OperatingIncomeLoss": concept}}})
        assert request.url.path.endswith("-index.htm")
        consulted.append(request.url.path)
        await anyio.sleep_forever()

    async def throttle(_):
        pass

    monkeypatch.setattr(sec, "throttle_web_request", throttle)
    monkeypatch.setattr(sec, "sec_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    yahoo = [dict(date=end, revenue=100, operating_income=100) for end in ends[3:]] if yahoo_available else []

    async def run():
        with anyio.fail_after(1):
            reports = await us_earnings.published_quarters("1234", "2024-12-05", "2026-12-05")
        return merge_latest(yahoo, reports, "USD")

    rows = asyncio.run(run())
    assert [r["date"] for r in rows] == ends
    assert all((r["revenue"], r["operating_income"]) == (100, 100) for r in rows)
    assert len(consulted) == 1  # The standalone fourth quarter can differ even when Yahoo is complete.
