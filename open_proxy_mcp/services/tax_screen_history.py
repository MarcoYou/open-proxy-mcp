"""Comparable market observations for research. No observations are tax determinations."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date
import os

import psycopg

from open_proxy_mcp.services import period_cells, report_calendar, restated_pit, wise_sector_dates
from open_proxy_mcp.services.price_multiple_data import _row_val

DART = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="


def completed_halves(today):
    ends = [date(y, m, d) for y in range(today.year - 3, today.year + 1)
            for m, d in ((6, 30), (12, 31))]
    return [day.strftime("%Y%m") for day in ends if day < today][-6:]


def positions(values):
    """At a boundary count a tie only if the entire tied group clears it."""
    ordered = sorted(v for _, v in values)
    n = len(ordered)
    for ticker, pbr in values:
        best = n - bisect_right(ordered, pbr) + 1
        worst = n - bisect_left(ordered, pbr)
        def within(den, num):
            if worst * den <= n * num:
                return True
            if best * den > n * num:
                return False
            return None
        yield ticker, {"best": best, "worst": worst, "peers": n, "upper_half": within(2, 1),
                       "outside_bottom_quarter": within(4, 3)}


def _read_db():
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise ValueError("OPM 시장 원장 미연결")
    return psycopg.connect(dsn, connect_timeout=5,
        options="-c default_transaction_read_only=on -c statement_timeout=15000")


def peer_history(today):
    months = completed_halves(today)
    history = defaultdict(list)
    with _read_db() as con:
        fyes = report_calendar.load_fye_map(con)
        def fiscal(ticker):
            return report_calendar.fiscal(fyes.get(ticker, 12), ticker)
        since = int(months[0][:4]) - 2
        annual = restated_pit.load_annual(con, fiscal, since_year=since)
        quarters = restated_pit.load_quarter(con, fiscal, since_year=since)
        for ticker, cal in fyes.items():
            if ticker in annual:
                report_calendar.mask_transition(annual[ticker], cal)
        periods = period_cells.apply_marked(annual, quarters, period_cells.load_marked(con))
        # The last available trading week in each half and industry membership as observed then.
        # Currency conversion must be explicit. Exclude missing/non-KRW financials from the proxy.
        sector_day_sql = wise_sector_dates.max_dd_le(con.execute(wise_sector_dates.KIND_SQL).fetchone() == ("v",))
        for month in months:
            start, end = month + "01", month + "31"
            dd = con.execute("SELECT max(price_dd) FROM krx_weekly WHERE price_dd BETWEEN %s AND %s",
                             (start, end)).fetchone()[0]
            if not dd or int(dd[-2:]) < 24:
                continue
            rows = con.execute(f"""
                SELECT p.ticker, p.mktcap, s.industry, s.snap_dd FROM krx_weekly p
                JOIN dart_fundamentals f ON f.ticker=p.ticker AND f.currency='KRW'
                JOIN wise_sector s ON s.ticker=p.ticker AND s.snap_dd={sector_day_sql}
                WHERE p.price_dd=%s AND p.mktcap > 0 AND s.industry IS NOT NULL
                """, (dd, dd))
            groups = defaultdict(list)
            for ticker, cap, industry, sector_day in rows:
                if not industry:
                    continue
                cal = fiscal(ticker)
                if ticker in periods:
                    cal = report_calendar.with_cells(cal, periods[ticker])
                row = _row_val(dd, float(cap), annual.get(ticker, {}), quarters.get(ticker, {}), cal)
                if row and row["pbr_mrq"] is not None:
                    groups[(industry, sector_day)].append((ticker, row["pbr_mrq"]))
            for (industry, sector_day), values in groups.items():
                if len(values) < 2:
                    continue
                for ticker, rank in positions(values):
                    history[ticker].append(dict(day=dd, industry=industry, sector_day=sector_day, **rank))
    return dict(history)


def dividend_changes(today):
    # Only comparable ordinary-share DPS explicitly reported for consecutive annual year ends.
    # A missing amount is zero only where the source explicitly reports no dividend.
    with _read_db() as con:
        rows = con.execute("""
          SELECT tickers, bsns_year, stlm_dt, rcept_no, status, dps_krw FROM div_declared
          WHERE reprt_code='11011' AND stock_kind=%s AND bsns_year >= %s
            AND se_raw LIKE %s AND substring(rcept_no,1,8)<=%s
          ORDER BY bsns_year, rcept_no
        """, ("보통", today.year - 3, "주당%현금배당금%", today.strftime("%Y%m%d")))
        by_code = defaultdict(dict)
        for codes, year, end, receipt, status, dps in rows:
            if not codes or not end or not receipt:
                continue
            amount = 0 if status == "무배당" else dps if status == "확정" else None
            for code in codes.split(","):
                by_code[code.strip()][year] = (str(end), amount, receipt)
    result = {}
    for code, years in by_code.items():
        last = max(years)
        if last < today.year - 1 or last - 1 not in years:
            continue
        prior, curr = years[last - 1], years[last]
        if prior[1] is None or curr[1] is None or prior[0][5:7] != curr[0][5:7]:
            continue
        result[code] = {"increased": curr[1] > prior[1], "prior_amount": float(prior[1]),
                        "amount": float(curr[1]), "dates": [prior[0], curr[0]],
                        "urls": [DART + prior[2], DART + curr[2]]}
    return result
