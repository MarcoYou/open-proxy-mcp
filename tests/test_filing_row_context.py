from open_proxy_mcp.services.sec_note_search import indexed_passages

FILING = dict(form="10-K", filed="2025-03-01", accession="test", url="https://www.sec.gov/filing.htm")


def test_linked_evidence_survives_but_table_of_contents_does_not():
    raw = b"""<div><!-- editorial comment --><h2>Financing</h2>
    <table><tr><td><a href="#n">Item 8. Required collateral</a></td><td>27</td></tr></table>
    <p>See <a href="#n">Note 4</a>: required collateral is $41 million.</p>
    <table><tr><td><a href="#n">Required collateral</a></td><td>$41 million</td></tr></table></div>"""
    out = indexed_passages(raw, FILING, "required collateral")
    assert "2곳" in out and "Note 4: required collateral" in out and "$41 million" in out
    assert "Item 8. Required collateral" not in out


def test_multi_level_headers_currency_footnote_and_neighbour_boundary():
    raw = b"""<div><p>(in millions)</p><div><table>
    <tr><td rowspan="2">Region</td><td colspan="2">2025</td><td colspan="2">2024</td></tr>
    <tr><td>Q1</td><td>Q2</td><td>Q1</td><td>Q2</td></tr>
    <tr><td>Inventory<a href="#f">(1)</a></td><td>18</td><td>21</td><td>11</td><td>13</td></tr>
    <tr><td>Other balance (2)</td><td>71</td></tr></table></div><p>(2) Units exclude freight.</p>
    <table><tr><td>Other table</td><td>99</td></tr></table>
    <p>(2) Different note.</p><p id="f">(1) Includes raw materials.</p></div>"""
    out = indexed_passages(raw, FILING, "Inventory")
    assert "in millions" in out and "2025 / Q2 = 21" in out and "2024 / Q1 = 11" in out
    assert "Includes raw materials" in out and "Units exclude freight" not in out
    assert "Different note" not in out


def test_repeated_values_keep_their_own_periods():
    raw = b"""<table><tr><td></td><td>2025</td><td>2024</td></tr>
    <tr><td>Goods</td><td>11</td><td>12</td></tr>
    <tr><td></td><td>2023</td><td>2022</td></tr>
    <tr><td>Goods</td><td>11</td><td>12</td></tr></table>"""
    out = indexed_passages(raw, FILING, "Goods")
    assert "2곳" in out and "2025 = 11" in out and "2022 = 12" in out


def test_numbered_footnotes_remain_with_the_marked_row_or_header():
    raw = b"""<div><table><tr><th>Item</th><th>2025 (b)</th></tr>
    <tr><td>Borrowings</td><td>100</td></tr>
    <tr><td>Hedge adjustment (a)</td><td>(8)</td></tr></table><div>__________</div>
    <p>(a) Swaps affect the adjustment.</p><p>(b) At year end.</p></div>"""
    plain = indexed_passages(raw, FILING, "Borrowings")
    hedge = indexed_passages(raw, FILING, "Hedge adjustment")
    assert "Swaps affect" not in plain and "At year end" in plain
    assert "Swaps affect" in hedge and "At year end" in hedge


def test_positioned_prospectus_lines_join_within_paragraph_and_preserve_links():
    def line(y, text):
        return f'<div style="position:absolute;top:{y}pt;line-height:7.18pt;text-align:justify">{text}</div>'
    raw = ("<div>" + line(106.2, "A different contract ends here.") +
           line(126.6, "Under the Lambda Agreements the company") +
           line(138, 'will spend $41.3 billion. See <a href="#terms">terms</a>.') +
           line(149.4, "Of this, $34.9 billion is terminable.") +
           line(169.8, "A different supplier charged $70 billion.") + "</div>").encode()
    result = indexed_passages(raw, FILING, "Lambda Agreements")
    assert "$41.3 billion" in result and "$34.9 billion" in result and "#terms)" in result
    assert "different contract" not in result and "$70 billion" not in result
