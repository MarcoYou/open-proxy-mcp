import pytest

from open_proxy_mcp.services import sec_current_reports as current
from open_proxy_mcp.services import sec_edgar as sec


def test_edgar_views_preserve_renderer_and_original_xml_for_same_submission():
    recent = dict(accessionNumber=["0001197647-26-000015"], filingDate=["2026-12-04"],
                  primaryDocument=["xslF345X06/wk-form4.xml"], form=["4"], reportDate=["2026-12-02"], items=[""])
    row, = sec.recent_filings("0001045810", recent, "2026-12-04")
    assert row["url"].endswith("/1045810/000119764726000015/xslF345X06/wk-form4.xml")
    assert row["xml_url"] == row["url"].replace("/xslF345X06/", "/")
    recent["primaryDocument"] = ["../unrelated.xml"]
    row, = sec.recent_filings("0001045810", recent, "2026-12-04")
    assert row["url"] == row["index"] and not row["xml_url"]


def test_amendment_filter_and_legacy_schedule_names():
    assert current.matches_form("SC 13G/A", "13G")
    assert current.matches_form("SCHEDULE 13G/A", "13G/A")
    assert not current.matches_form("SC 13G", "13G/A")
    assert not current.matches_form("SCHEDULE 13D", "13G")


def test_xml_keeps_zero_gift_price_and_only_its_applicable_note():
    raw = b"""<ownershipDocument><nonDerivativeTable><nonDerivativeTransaction>
      <transactionCode>G</transactionCode><transactionPricePerShare><value>0</value><footnoteId id="F2"/></transactionPricePerShare>
      </nonDerivativeTransaction><nonDerivativeHolding><securityTitle><value>Unrelated holding</value></securityTitle>
      </nonDerivativeHolding></nonDerivativeTable><footnotes><footnote id="F1">Another note</footnote>
      <footnote id="F2">Gift without consideration.</footnote></footnotes></ownershipDocument>"""
    result = current.xml_text(raw, "증여")
    assert "주당 거래가 · 0 · [F2] Gift without consideration." in result
    assert "Another note" not in result and "Unrelated holding" not in result


@pytest.mark.parametrize("container", [b"items", b"items1To7"])
def test_schedule_numbered_item_scope_and_keyword(container):
    raw = b"""<edgarSubmission xmlns="urn:sec"><formData><items>
    <item4><transactionPurpose>Portfolio management</transactionPurpose></item4>
    <item6><contracts>Portfolio derivatives</contracts></item6></items></formData></edgarSubmission>"""
    raw = raw.replace(b"items", container)
    selected = current.xml_text(raw, "portfolio", "Item 4")
    assert "Portfolio management" in selected and "derivatives" not in selected
    assert not current.xml_text(raw, "derivatives", "Item 4")


def test_paging_keeps_single_long_source_paragraph_recoverable():
    raw = "x" * (current.PAGE + 20)
    assert current.page(raw, current.PAGE) == "x" * 20
    assert f"offset={current.PAGE}" in current.page(raw, 0)
    with pytest.raises(sec.SecError):
        current.page(raw, -1)


def test_form_144_proposed_and_past_sales_and_form_3_opening_position():
    notice = b"""<edgarSubmission><formData>
       <securitiesInformation><noOfUnitsSold>16153</noOfUnitsSold></securitiesInformation>
       <securitiesSoldInPast3Months><amountOfSecuritiesSold>4811</amountOfSecuritiesSold></securitiesSoldInPast3Months>
       </formData></edgarSubmission>"""
    body = current.xml_text(notice)
    assert "매각 예정 수량 · 16153" in body and "과거 매각 수량 · 4811" in body
    position = current.xml_text(b"""<ownershipDocument><nonDerivativeTable><nonDerivativeHolding>
      <sharesOwnedFollowingTransaction><value>63</value></sharesOwnedFollowingTransaction>
      </nonDerivativeHolding></nonDerivativeTable></ownershipDocument>""")
    assert "보유 주수 · 63" in position and "거래" not in position
