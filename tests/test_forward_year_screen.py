"""Use a PostgreSQL fixture to exercise the two-snapshot join and cross-sectional sums."""
import psycopg

from open_proxy_mcp.services import forward_year_screen as yearly
from open_proxy_mcp.services.universe import UniverseList
from open_proxy_mcp.tools.forward_estimates_data import render_payload


def test_annual_cohorts_roll_forward_and_rank_without_double_counting(pg17, monkeypatch):
    unit = 10**9
    with psycopg.connect(pg17, autocommit=True) as db:
        db.execute("CREATE TABLE fwd_asof(as_of date)")
        db.execute("INSERT INTO fwd_asof VALUES ('2029-12-01'),('2029-12-29')")
        db.execute("""CREATE TABLE fwd_stock_ver(stock_code text, sector text, industry text,
                   valid_from date, valid_to date)""")
        db.execute("""INSERT INTO fwd_stock_ver VALUES
            ('A','IT','반도체','2029-01-01','infinity'),('B','IT','장비','2029-01-01','infinity'),
            ('C','금융',NULL,'2029-01-01','infinity')""")
        db.execute("""CREATE TABLE fwd_hist(as_of date, stock_code text, fiscal_year int, period_type text,
            period text, period_end date, basis text, is_estimate boolean,
            op_krw bigint, rev_krw bigint, ni_ctrl_krw bigint)""")
        def point(date, code, year, op, rev, *, period=None, basis="연결", kind="FY", estimate=True):
            db.execute("INSERT INTO fwd_hist VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL)",
                       (date, code, year, kind, period or f"{year}.09E", f"{year}-09-30", basis,
                        estimate, op * unit if op is not None else None, rev * unit if rev is not None else None))
        old, now = "2029-12-01", "2029-12-29"
        point(old, "A", 2030, 20, 90)
        point(now, "A", 2030, 30, 100)
        point(now, "A", 2030, None, None, period="2030E")
        point(now, "A", 2030, 300, 400, kind="Q")
        point(old, "B", 2030, -5, None)
        point(now, "B", 2030, 0, 50)
        point(old, "C", 2030, 9, 20, basis="별도")
        point(now, "C", 2030, 10, 30)
        point(now, "D", 2031, 7, None)
        point(now, "D", 2030, 99, 99, estimate=False)
        point(old, "D", 2032, 99, 99)  # No longer present at the common current snapshot.
        members = UniverseList("all", "전 종목", True, rows=[
            {"ticker": code, "name": code, "market": "KS" if code in "AB" else "KQ"} for code in "ABCD"
        ])
        monkeypatch.setattr(yearly, "pg_rows", lambda q, p: db.execute(q, p).fetchall())
        report = yearly.annual_screen(members, "market", None, "4w", 28)
        assert report["data"]["years"] == [2030, 2031]
        rows = {(r["fiscal_year"], r["group"]): r for r in report["data"]["rows"]}
        market = rows[2030, "전체"]
        assert market["n_estimates"] == 3
        assert market["op_krw"] == {
            "n_current": 3, "current": 40 * unit, "n_matched": 2, "matched_current": 30 * unit,
            "matched_base": 15 * unit, "delta": 15 * unit, "pct": 100.0}
        assert market["rev_krw"]["n_matched"] == 1
        assert market["ni_ctrl_krw"]["current"] is None
        assert rows[2031, "전체"]["op_krw"]["matched_base"] is None
        stocks = yearly.annual_screen(members, "stock", 2030, "4w", 28)
        a, *rest = stocks["data"]["rows"]
        assert (a["ticker"], a["industry"], a["rank"], a["op_krw"]["pct"]) == ("A", "반도체", 1, 50)
        assert all(r["rank"] is None for r in rest)
        industry = yearly.annual_screen(members, "industry", 2030, "4w", 28)
        assert {r["group"] for r in industry["data"]["rows"]} == {"반도체", "장비", "미분류"}
        assert "2030E" in render_payload(industry) and "비교 현재 합계" in render_payload(industry)
        assert yearly.annual_screen(members, "market", 2032, "4w", 28)["status"] == "no_estimates"
        assert "이력 짧음" in yearly.annual_screen(members, "market", 2030, "52w", 364)["warnings"][0]
