import pytest

from open_proxy_mcp.services.sec_edgar import SecError
from open_proxy_mcp.services.sec_sections import passage

FILING = dict(form="10-Q", period="2026-06-27", filed="2026-07-31",
              accession="0000320193-26-000020", url="https://www.sec.gov/example.htm")
DOC = b"""<html><body>
<table><tr><td><a href="#md">Item 2. Management's Discussion and Analysis</a></td></tr></table>
<h1>Part I. Financial Information</h1>
<h2>Item 1. Financial Statements</h2>
<div id="rev"></div><hr><div></div><p><b>Note 2 - Revenue</b></p>
<p>Revenue by product (in millions)</p><table><tr><th>Product</th><th>Quarter</th><th>Year to date</th></tr>
<tr><td>iPhone</td><td>54,252</td><td>196,515</td></tr></table><p>(1) Includes deferred revenue.</p>
<h3>Note 3 - Earnings Per Share</h3><p>(1) Basic weighted average shares.</p>
<h2 id="md">Item 2. Management's Discussion and Analysis</h2>
<div><span style="font-weight:bold">Gross Margin</span></div><p>Three-month margin was 50.1%.</p>
<div><b>Liquidity</b></div><p>Credit facilities</p>
<h1>Part II. Other Information</h1><h2>Item 2. Unregistered Sales</h2><p>Other disclosure</p>
</body></html>"""


def test_note_range_and_citation_ignore_toc_and_adjacent_note():
    text = passage(DOC, FILING, "주석 2")
    assert "#rev)" in text and "54,252" in text and "196,515" in text
    assert "Basic weighted" not in text and "0000320193-26-000020" in text


def test_parent_scopes_ambiguous_item_and_subsection():
    assert "여러 위치" in passage(DOC, FILING, "Item 2")
    text = passage(DOC, FILING, "Part I Item 2", "Gross Margin")
    assert "50.1%" in text and "Credit facilities" not in text and "Other disclosure" not in text
    assert "찾지 못했습니다" in passage(DOC, FILING, "Part II Item 2", "Gross Margin")
    assert "목차" in passage(DOC, FILING, "Note 23")


def test_table_footnote_is_scoped_and_missing_is_explicit():
    a = passage(DOC, FILING, "Note 2", footnote="(1)")
    assert "Includes deferred revenue" in a and "Basic weighted" not in a
    assert "Basic weighted" in passage(DOC, FILING, "Note 3", footnote="1")
    assert "확인하지 못했습니다" in passage(DOC, FILING, "Note 2", footnote="2")
    with pytest.raises(SecError):
        passage(DOC, FILING, footnote="1")


def test_pagination_returns_tail_within_selected_section(monkeypatch):
    from open_proxy_mcp.services import sec_sections as svc
    import re
    monkeypatch.setattr(svc, "PAGE", 65)
    text = passage(DOC, FILING, "Note 2")
    while (marker := re.search(r"offset=(\d+)", text)):
        text = passage(DOC, FILING, "Note 2", offset=int(marker[1]))
    assert "deferred revenue." in text and "Basic weighted" not in text


def test_footnotes_sharing_a_marker_are_not_reported_as_one():
    d = DOC.replace(b"Includes deferred revenue.</p>", b"Includes deferred revenue.</p><p>(1) Other table detail.</p>")
    assert "여러 개" in passage(d, FILING, "Note 2", footnote="1")


def test_management_outlook_and_historical_drivers_have_separate_evidence():
    from open_proxy_mcp.services.sec_analysis import md_evidence
    d = DOC.replace(b"Credit facilities", b"The Company believes its cash and borrowing facilities will be sufficient to fund operations. Costs increased primarily due to supplier pricing.")
    _, groups = md_evidence(d, FILING, "Liquidity")
    assert "cash" in groups["outlook"][0][0]
    assert "supplier pricing" in groups["cause"][0][0]
    assert groups["outlook"][0][1].title == "Liquidity"


def test_ownership_excludes_awards_and_footnote_numbers_and_checks_date():
    from open_proxy_mcp.services.sec_analysis import ownership_rows
    d = b"""<div><p id="owners">Stock Ownership Information</p><p>As of September 30, 2026, directors owned common stock.</p>
    <table><tr><th>Beneficial Ownership</th><th>Common Stock</th><th>% of Common Stock</th><th>Additional awards</th><th>Total</th></tr>
    <tr><td>Pat Lee</td><td>900,572</td><td><sup>12</sup></td><td>*</td><td>50,000</td><td>950,572</td></tr></table></div>"""
    rows = ownership_rows(d, FILING)
    assert rows[("pat lee","보통주")][1:5] == (900572,"*","2026-09-30",FILING["url"]+"#owners")
    assert not ownership_rows(d.replace(b"September 30, 2026",b"the record date"),FILING)


def test_compare_keeps_unreadable_latest_proxy_in_its_own_slot(monkeypatch):
    import asyncio
    from open_proxy_mcp.services import sec_analysis as a
    docs = [dict(FILING, form="DEF 14A", filed=f"{year}-04-01", period=f"{year}-06-01", accession=str(year))
            for year in (2026,2025,2024)]
    async def read(c,url):
        return b""
    def parse(raw,f):
        return {} if f["accession"] == "2026" else {
            ("pat","보통주"): ("Pat",123,"2%",f["filed"],f["url"],"")}
    monkeypatch.setattr(a.sec,"read",read)
    monkeypatch.setattr(a,"ownership_rows",parse)
    text = asyncio.run(a.ownership(None,docs,"Pat"))
    assert "2026-04-01" in text and "열 미확인" in text
    assert "2025-04-01" in text and "2024" not in text
    assert "산출 보류" in text


def test_class_percentage_is_separate_from_total_voting_power():
    from open_proxy_mcp.services.sec_analysis import owned_amounts
    row = ["Owner","639,347","*","341,823,978","99.8","60.8"]
    assert owned_amounts(row,["Class A","Class B"],"") == [
        ("Class A",639347,"*"),("Class B",341823978,"99.8%")]


def test_split_percent_spacers_and_footnote_numbers():
    from lxml import html
    from open_proxy_mcp.services.sec_analysis import cell_texts, owned_amounts
    r = html.fromstring("<tr><td>Owner</td><td>4,113,442</td><td>\u200b</td><td>5.7</td><td>%</td></tr>")
    assert owned_amounts(cell_texts(r),[],"common") == [("common",4113442,"5.7%")]


def test_capital_returns_retains_class_allocation_and_execution_vs_authorization():
    from open_proxy_mcp.services.sec_capital_returns import classified
    d = b"""<h2>Item 1. Financial Statements</h2><h3>Note 11. Stockholders' Equity</h3>
    <p>The Board declared a dividend of $0.22 per share for Class A, Class B, and Class C.</p>
    <p>Dividends are cumulative at an annual rate of 6.25% on the preferred stock.</p>
    <p>There were no repurchases of the company's Class A or Class C shares in the quarter.</p>
    <p>The Board authorized a $70 billion share repurchase program for Class A and Class C.</p>"""
    r = classified(d,FILING)
    assert any("$0.22" in t for _,t,_ in r["배당 지급·선언과 주당 금액"])
    assert all("6.25%" not in t for _,t,_ in r["배당 지급·선언과 주당 금액"])
    assert any("6.25%" in t for _,t,_ in r["우선주 배당 조건"])
    assert all("$70 billion" not in t for _,t,_ in r["자사주 매입 집행"])
    assert any("$70 billion" in t for _,t,_ in r["매입 승인·남은 한도"])


def test_capital_returns_preserves_period_share_series_and_repurchase_table_footnotes():
    from open_proxy_mcp.services.sec_capital_returns import classified
    doc = b"""<h2 id="preferred">Note 17 - Preferred Stock</h2>
    <p>Three and nine months ended September 30</p>
    <table><tr><th>Series</th><th>Dividend declared per share</th></tr>
    <tr><td>Series DD</td><td>$143.75</td></tr><tr><td>Series II</td><td>$165.36</td></tr></table>
    <p>(a)Represented by depositary shares.</p>
    <h2>Part II - Other Information</h2><h3>Item 2. Equity Securities</h3>
    <h4 id="common">Repurchases under the common share repurchase program</h4>
    <table><tr><th>Period</th><th>Number of shares repurchased</th><th>Aggregate price (millions)</th></tr>
    <tr><td>Third quarter</td><td>3,089,479</td><td>1,057</td></tr>
    <tr><td>Year-to-date</td><td>52,344,480</td><td>16,088</td></tr></table>
    <p>(a)Excludes excise tax and commissions.</p>"""
    found = classified(doc, FILING)
    pref = found["우선주 배당 조건"][0]
    buyback = found["자사주 매입 집행"][0]
    assert pref[2].endswith("#preferred") and "Series DD | $143.75" in pref[1]
    assert "Series II | $165.36" in pref[1] and "depositary shares" in pref[1]
    assert buyback[2].endswith("#common") and "Aggregate price (millions)" in buyback[1]
    assert "Third quarter | 3,089,479 | 1,057" in buyback[1]
    assert "Year-to-date | 52,344,480 | 16,088" in buyback[1] and "excise tax" in buyback[1]


def test_search_uses_company_xbrl_tags_continuation_and_excludes_hidden_facts():
    from open_proxy_mcp.services.sec_note_search import indexed_passages
    raw = b"""<div><ix:hidden><p>credit support NEVER_SHOW</p></ix:hidden>
    <h2>Note 3 - Other</h2><p id="tagged"><ix:nonnumeric name="ex:GuaranteeTextBlock" continuedAt="continued">Maximum exposure was $70.</ix:nonnumeric></p>
    <ix:continuation id="continued"><p>Expires in 2030.</p></ix:continuation>
    <h2>Note 4 - Revenue</h2><p>Customer prepayments were $15 million.</p></div>"""
    text = indexed_passages(raw, FILING, "보증", "Note 3")
    assert "ex:GuaranteeTextBlock" in text and "#tagged)" in text and "$70" in text
    assert "Expires in 2030" in text and "NEVER_SHOW" not in text and "$15" not in text
    assert "$15" in indexed_passages(raw, FILING, "고객 선급금")
    assert "찾지 못했습니다" in indexed_passages(raw, FILING, "보증", "Note 4")


def test_search_reads_prospectus_table_without_note_number_and_pages_in_order():
    from open_proxy_mcp.services.sec_note_search import indexed_passages
    rows = "".join(f'<tr id="row{i}"><td>Investor Corp</td><td>{100+i} shares</td></tr>' for i in range(7))
    raw = f'<div><h1>The Offering</h1><table>{rows}</table></div>'.encode()
    first = indexed_passages(raw, FILING, "Investor Corp")
    second = indexed_passages(raw, FILING, "Investor Corp", offset=5)
    assert "Investor Corp | 100 shares" in first and "#row0)" in first and "offset=5" in first
    assert "105 shares" not in first and "105 shares" in second and "offset=" not in second


def test_customer_agreement_heading_prioritizes_contract_over_incidental_mentions():
    from open_proxy_mcp.services.sec_note_search import indexed_passages
    incidental = "".join(f"<p>Service agreement {i} was mentioned elsewhere.</p>" for i in range(8))
    raw = ("<div><h1>Debt</h1>" + incidental + '<h1>Strategic Customer Agreement</h1>'
           '<p id="signed">The customer will purchase capacity up to $10, subject to delivery.</p></div>').encode()
    text = indexed_passages(raw, FILING, "고객 계약")
    assert text.index("#signed)") < text.index("Service agreement")


def test_missing_topic_heading_searches_evidence_within_requested_parent_only():
    from open_proxy_mcp.services.sec_note_search import indexed_passages
    raw = DOC.replace(b"Revenue by product", b"Customer prepayments were $15. Revenue by product")
    result = passage(raw, FILING, "고객 선급금", search_missing=indexed_passages)
    assert "본문과 표에서" in result and "Customer prepayments were $15" in result
    result = passage(raw, FILING, "Part II Item 2", "고객 선급금", search_missing=indexed_passages)
    assert "$15" not in result and "목차" in result
    assert "관련 문단" not in passage(raw, FILING, "Note 23", search_missing=indexed_passages)
    assert "관련 문단" not in passage(raw, FILING, "고객 선급금", footnote="1", search_missing=indexed_passages)
