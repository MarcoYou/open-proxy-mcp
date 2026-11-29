"""Meeting-level facts shown beside each issuer's voting recommendations."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from open_proxy_mcp.db import pg_rows

MARKETS = {"KS": "코스피", "KQ": "코스닥", "Y": "코스피", "K": "코스닥", "N": "코넥스"}
PROPOSAL_LABELS = {True: "있음", False: "없음", None: "미확인"}


def shareholder_proposals(groups):
    """A missing proposer cannot establish absence. Children can override a group proposer."""
    def walk(items, parent=None):
        for item in items:
            if item.get("decision") == "NO_VOTE":
                continue
            source = (item.get("source") or item.get("proposer") or "").replace(" ", "")
            if item.get("proposer_type") == "shareholder_proposal" or source.startswith("주주제안(") or source in {"주주", "주주제안", "shareholder"}:
                value = True
            elif source in {"이사회", "이사회안", "회사", "회사안", "회사제안", "이사회제안", "board", "company"}:
                value = False
            else:
                value = None if source else parent
            if value is True or item.get("decision") or not item.get("children"):
                yield value
            yield from walk(item.get("children") or [], value)

    states = set(walk(groups))
    return True if True in states else False if states == {False} else None


def _last_close_day(cutoff):
    try:
        stamp = datetime.fromisoformat(cutoff)
        if stamp.utcoffset() is None:
            return None
    except (ValueError, TypeError):
        return None
    local = stamp.astimezone(ZoneInfo("Asia/Seoul"))
    return local.date() - timedelta(days=local.time() < time(15, 30))


def enrich_rows(rows):
    """Use the notice's identity and the most recent observed close at the analysis cutoff."""
    by_receipt = {}
    for row in rows:
        if "shareholder_proposal" not in row:
            row["shareholder_proposal"] = shareholder_proposals(row.get("groups") or [])
            if row["shareholder_proposal"] is False and row["status"] not in {"done", "reported", "ready"}:
                row["shareholder_proposal"] = None
        if row.get("receipt") and not row.get("ticker"):
            by_receipt.setdefault(row["receipt"], []).append(row)
    if by_receipt:
        for receipt, ticker, market in pg_rows(
            "SELECT rcept_no, stock_code, corp_cls FROM dart_events WHERE rcept_no = ANY(%s)",
            (list(by_receipt),),
        ) or []:
            for row in by_receipt[receipt]:
                row.update(ticker=ticker, market=MARKETS.get(market))
    requests = {}
    for row in rows:
        day = _last_close_day(row.get("cutoff_at"))
        if row.get("ticker") and day:
            requests.setdefault((row["ticker"], day.strftime("%Y%m%d")), []).append(row)
    if not requests:
        return
    tickers, days = zip(*requests)
    quotes = pg_rows("""
        SELECT q.ticker, q.day, p.dd, p.market, p.mktcap
        FROM unnest(%s::text[], %s::text[]) AS q(ticker, day)
        CROSS JOIN LATERAL (
            SELECT dd, market, mktcap FROM (
                SELECT trd_dd AS dd, market, mktcap FROM krx_daily_v
                WHERE ticker=q.ticker AND trd_dd BETWEEN to_char(to_date(q.day,'YYYYMMDD')-14,'YYYYMMDD') AND q.day
                UNION ALL
                SELECT price_dd, market, mktcap FROM krx_weekly
                WHERE ticker=q.ticker AND price_dd BETWEEN to_char(to_date(q.day,'YYYYMMDD')-14,'YYYYMMDD') AND q.day
            ) s WHERE mktcap > 0 ORDER BY dd DESC LIMIT 1
        ) p""", (list(tickers), list(days)))
    for ticker, day, dd, market, cap in quotes or []:
        for row in requests[ticker, day]:
            row.update(market=MARKETS.get(market) or row.get("market"),
                       cap_krw=int(cap), cap_asof=f"{dd[:4]}-{dd[4:6]}-{dd[6:]}")
