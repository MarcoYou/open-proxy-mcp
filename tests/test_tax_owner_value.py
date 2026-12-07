import asyncio
from unittest.mock import AsyncMock

from open_proxy_mcp.dart.client import DartClientError
from open_proxy_mcp.services.owner_profile import holding_numbers
from open_proxy_mcp.services.tax_owner_value import _book, value_positions


def test_period_end_principal_fields_keep_zero_and_unknown_separate():
    assert holding_numbers({"trmend_posesn_stock_co": "3,137,470", "trmend_posesn_stock_qota_rt": "31.37%"}) == {
        "shares": 3137470, "stake_pct": 31.37}
    assert holding_numbers({"trmend_posesn_stock_co": 0, "trmend_posesn_stock_qota_rt": 0}) == {"shares": 0, "stake_pct": 0}
    assert holding_numbers({"trmend_posesn_stock_co": "-","trmend_posesn_stock_qota_rt": "101"}) == {"shares": None, "stake_pct": None}


def test_book_and_market_values_use_exact_quantity_and_unrounded_bps():
    h = {"shares": 3137470, "stake_pct": 31.37}
    book = {"equity_krw": 52413251233, "outstanding_shares": 9264511, "common_issued": 10000000, "total_issued": 10000000}
    wrong = {"shares": 3137, "stake_pct": 31.37}
    value_positions({"holders": [h,wrong], "book": book}, ("20260923",1990,10000000))
    assert (h["book_value_krw"], h["market_value_krw"]) == (17749992778,6243565300)
    assert "book_value_krw" not in wrong
    assert book["quote_date"] == "2026-09-23"
    other = {k:v for k,v in book.items() if k not in ("quote_date","price_krw")}
    value_positions({"holders":[], "book":other}, ("20260923",1990,5000000))
    assert "price_krw" not in other


def test_only_use_standalone_when_consolidated_is_absent():
    client = AsyncMock()
    receipt = "20261116000106"
    shares = dict(se="합계", stlm_dt="2026.9.30", rcept_no=receipt, distb_stock_co="20256888",istc_totqy="20256888")
    client.get_stock_total.return_value = {"list":[shares]}
    standalone = {"list":[dict(sj_div="BS",account_id="ifrs-full_Equity",currency="KRW",
                               thstrm_amount="39432293249",rcept_no=receipt)]}
    args = (client,"00000001",(2026,"11014"),"2026-09-30")
    client.get_fnltt_singl_acnt_all.side_effect = [DartClientError("013","자료 없음"),standalone]
    v = asyncio.run(_book(*args))
    assert v["bps_krw"] == 1947 and v["equity_basis"] == "별도 자본총계"
    client.get_fnltt_singl_acnt_all.side_effect = [{"list":[{**standalone["list"][0],"currency":"USD"}]}]
    assert asyncio.run(_book(*args)) is None
    client.get_stock_total.return_value = {"list":[{**shares,"stlm_dt":"2025-09-30"}]}
    client.get_fnltt_singl_acnt_all.side_effect = [standalone]
    assert asyncio.run(_book(*args)) is None


def test_org_table_matches_the_direct_holder_not_its_ultimate_owner():
    from open_proxy_mcp.services.owner_profile import disclosed_holder_organization
    table = """<P>(1) 최대주주(법인 또는 단체)의 기본정보</P>
    <TABLE><TR><TH>명 칭</TH><TH>최대주주(최대출자자)</TH></TR>
    <TR><TH>명 칭</TH><TH>성명</TH></TR><TR><TD>(주)에스지케이</TD><TD>이의범</TD></TR></TABLE>"""
    assert disclosed_holder_organization(table) == "(주)에스지케이"
    assert disclosed_holder_organization(table.replace("최대주주(법인", "차상위주주(법인")) is None


def test_prior_period_position_requires_the_same_person_and_quantity():
    h = dict(shares=10,stake_pct=10.0,matched_prior_position=False)
    book = dict(equity_krw=1000, outstanding_shares=100, common_issued=100,total_issued=100)
    value_positions({"holders":[h],"book":book},None)
    assert "book_value_krw" not in h
