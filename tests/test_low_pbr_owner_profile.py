from datetime import date

from open_proxy_mcp.services.owner_profile import _age, _day


def test_day_compares_receipts_and_disclosure_rows_on_same_calendar():
    assert _day("20261113001241"[:8]) == "2026-11-13"
    assert _day("2026.9.30") == "2026-09-30"
    assert _day("2025년 5월 30일") == "2025-05-30"
    assert _day("2025.2.30") is None


def test_age_shows_uncertainty_during_birth_month():
    assert _age("1968년 01월",date(2026,12,7)) == "만 58세"
    assert _age("196812",date(2026,12,7)) == "만 57~58세 (생일 일자 미공개)"
    assert _age("196813",date(2026,12,7)) is None
