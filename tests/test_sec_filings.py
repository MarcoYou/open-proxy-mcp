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
