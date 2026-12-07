"""First-page tax screen evidence from the same reporting period as the holder."""
import asyncio
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

import psycopg

from open_proxy_mcp.dart.client import DartClientError, get_dart_client
from . import controlling_eq
from .owner_profile import _day, _name_key, holding_numbers, owner_profile, principal_rows
from .tax_screen_history import _read_db


def _shares(value):
    s = str(value).strip().replace(",", "")
    return int(s) if re.fullmatch(r"[0-9]+", s) else None


def _won(numerator, denominator):
    return int((Decimal(numerator) / denominator).to_integral_value(rounding=ROUND_HALF_UP))


async def _book(client, code, period, basis):
    args = (code, str(period[0]), period[1])

    async def statements():
        for fs in ("CFS", "OFS"):
            try:
                rows = (await client.get_fnltt_singl_acnt_all(*args, fs))["list"]
            except DartClientError as exc:
                if exc.status == "013":
                    continue
                raise
            if rows:
                return fs, rows
        return None, []

    try:
        (fs, financial_rows), stocks = await asyncio.gather(statements(), client.get_stock_total(*args))
    except DartClientError as exc:
        if exc.status == "013":
            return None
        raise
    rows = [r for r in financial_rows if r.get("sj_div") == "BS" and r.get("currency") == "KRW"]
    stock_rows = [r for r in stocks.get("list", []) if _day(r.get("stlm_dt")) == basis]
    total = next((r for r in stock_rows if r.get("se", "").strip() == "합계"), {})
    common = next((r for r in stock_rows if r.get("se", "").strip() in ("보통주", "보통주식")), {})
    outstanding = _shares(total.get("distb_stock_co"))
    equity = controlling_eq.controlling_eq(rows)[0] if fs == "CFS" else controlling_eq.total_eq(rows, controlling_eq.amount)
    if equity is None or not outstanding or not re.fullmatch(r"[0-9]{14}", str(total.get("rcept_no", ""))):
        return None
    receipts = {r.get("rcept_no") for r in rows}
    if len(receipts) != 1 or not re.fullmatch(r"[0-9]{14}", str(next(iter(receipts)))):
        return None
    base = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
    return dict(basis=basis, equity_krw=int(equity), equity_basis="연결 지배자본" if fs == "CFS" else "별도 자본총계",
                outstanding_shares=outstanding, common_issued=_shares(common.get("istc_totqy")),
                total_issued=_shares(total.get("istc_totqy")), bps_krw=_won(int(equity), outstanding),
                equity_source=base + receipts.pop(), shares_source=base + total["rcept_no"])


async def _snapshot(ticker):
    profile = await owner_profile(ticker, screen_snapshot=True)
    period = profile.pop("period", None)
    code = profile.pop("corp_code", None)
    if not period:
        return profile
    client = get_dart_client()
    try:
        book = await _book(client, code, period, profile["basis"])
        # Quarterlies may explicitly omit the entire share capital section. Use a complete
        # half-year / annual snapshot only when its quantities and financials agree in date.
        if not book and period[1] in ("11013", "11014"):
            year, report = (period[0]-1, "11011") if period[1] == "11013" else (period[0], "11012")
            prior = (await client.get_major_shareholders(code, str(year), report)).get("list", [])
            dates = {_day(r.get("stlm_dt")) for r in prior}
            if len(dates) == 1 and (basis := dates.pop()) and basis < profile["basis"]:
                book = await _book(client, code, (year, report), basis)
                if book:
                    past = {_name_key(name): holding_numbers(r) for name, r in principal_rows(prior).items()}
                    for h in profile["holders"]:
                        prev = past.get(_name_key(h["name"]))
                        h["matched_prior_position"] = bool(prev and prev["shares"] is not None and prev["shares"] == h["shares"])
                        if h["matched_prior_position"]:
                            h["valuation_pct"] = prev["stake_pct"]
        profile["book"] = book
    except (DartClientError, KeyError, ValueError):
        profile["book"] = None
    return profile


def _quotes(issuers):
    # Only real, dated observations in the final week up to the balance sheet date.
    tickers, starts, ends = [], [], []
    for ticker, basis in issuers:
        tickers.append(ticker)
        starts.append((date.fromisoformat(basis) - timedelta(days=7)).strftime("%Y%m%d"))
        ends.append(basis.replace("-", ""))
    with _read_db() as conn:
        rows = conn.execute("""
            SELECT u.ticker, q.price_dd, q.close, q.list_shrs
            FROM unnest(%s::text[], %s::text[], %s::text[]) u(ticker,start_dd,end_dd)
            CROSS JOIN LATERAL (
                SELECT price_dd, close, list_shrs FROM krx_weekly WHERE ticker=u.ticker
                   AND price_dd BETWEEN u.start_dd AND u.end_dd AND close>0
                ORDER BY price_dd DESC LIMIT 1
            ) q
        """, (tickers, starts, ends)).fetchall()
    return {ticker: (str(day), int(close), int(listed)) for ticker, day, close, listed in rows if listed}


def value_positions(profile, quote):
    book = profile.get("book")
    if not book:
        return
    if quote and book["common_issued"] == quote[2]:
        day, price, _ = quote
        book.update(quote_date=date.fromisoformat(day).isoformat(), price_krw=price)
    for holder in profile["holders"]:
        if holder.get("matched_prior_position") is False:
            continue
        shares, pct = holder["shares"], holder.get("valuation_pct", holder["stake_pct"])
        if shares is None or pct is None or shares > book["outstanding_shares"]:
            continue
        # Some filings give the percentage of all issued shares, some of common shares.
        if not any(n and abs(100 * shares / n - pct) <= 0.011 for n in (book["common_issued"], book["total_issued"])):
            continue
        holder["book_value_krw"] = _won(book["equity_krw"] * shares, book["outstanding_shares"])
        if "price_krw" in book:
            holder["market_value_krw"] = shares * book["price_krw"]


async def add_owner_values(rows):
    # Enrich only the requested page. Per-key DART throttling is shared by the client.
    gate = asyncio.Semaphore(3)
    async def load(row):
        async with gate:
            if row["ticker"]:
                row["owner"] = await _snapshot(row["ticker"])
    results = await asyncio.gather(*(load(r) for r in rows), return_exceptions=True)
    for row, result in zip(rows, results):
        if isinstance(result, Exception):
            row["owner"] = {"message": "최대주주 공시 조회 미완료"}
        elif isinstance(result, BaseException):
            raise result
    available = [r for r in rows if (r.get("owner") or {}).get("book")]
    if available:
        try:
            quotes = await asyncio.to_thread(_quotes, [(r["ticker"], r["owner"]["book"]["basis"]) for r in available])
        except (psycopg.Error, ValueError):
            quotes = {}
        for row in available:
            value_positions(row["owner"], quotes.get(row["ticker"]))
