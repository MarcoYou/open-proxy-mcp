"""Quarterly consolidated amounts with the filing and publication date behind each fact."""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

import anyio
from bs4 import BeautifulSoup

from . import sec_edgar as sec

TAGS = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"),
    "operating_income": ("OperatingIncomeLoss",),
}
TERM = {"revenue": "매출", "operating_income": "영업이익"}
REPORT = "SEC 정기보고서"
RELEASE = "회사 발표 · SEC 첨부"


def _fourth_quarters(facts, docs, start, cutoff, accession):
    # Require both original filing periods (not a later year's comparatives),
    # the same fiscal start, currency and XBRL concept. Direct quarterly facts win.
    annuals, interim = [], {}
    for fact in facts:
        began, end = fact.get("start"), fact["end"]
        filing = docs.get(fact["accn"])
        if not began or not filing or filing.get("period") != end or not end <= fact["filed"] <= cutoff:
            continue
        days = (date.fromisoformat(end) - date.fromisoformat(began)).days
        if fact["form"].removesuffix("/A") == "10-Q" and fact.get("fp") == "Q3" and 249 <= days <= 290:
            interim.setdefault(began, []).append(fact)
        if (start <= end and fact["form"].removesuffix("/A") == "10-K" and fact.get("fp") == "FY"
                and 349 <= days <= 379 and (not accession or fact["accn"] == accession)):
            annuals.append(fact)
    for annual in sorted(annuals, key=lambda f: (f["filed"], f["accn"]), reverse=True):
        matches = [f for f in interim.get(annual["start"], []) if f["filed"] <= annual["filed"]
                   and 75 <= (date.fromisoformat(annual["end"]) - date.fromisoformat(f["end"])).days <= 105]
        if len({f["end"] for f in matches}) == 1:
            yield annual, max(matches, key=lambda f: (f["filed"], f["accn"]))


def _records(tree, cik, start, cutoff, filings, accession=""):
    docs = {f["accession"]: f for f in filings}
    rows = {}
    for metric, tags in TAGS.items():
        for priority, tag in enumerate(tags):
            for unit, facts in tree.get(tag, {}).get("units", {}).items():
                if not re.fullmatch("[A-Z]{3}", unit):
                    continue
                for fact in facts:
                    if accession and fact["accn"] != accession:
                        continue
                    end, began, filed = fact["end"], fact.get("start"), fact["filed"]
                    if not (began and start <= end <= filed <= cutoff and fact["form"].removesuffix("/A") in ("10-Q", "10-K", "20-F", "40-F")):
                        continue
                    if not 75 <= (date.fromisoformat(end) - date.fromisoformat(began)).days <= 105:
                        continue
                    key = (end, unit)
                    row = rows.setdefault(key, {"date": end, "currency": unit, "revenue": None,
                                                "operating_income": None, "evidence": {}})
                    acc = fact["accn"]
                    previous = row["evidence"].get(metric, {})
                    if "nine_month_url" not in previous and (filed, acc, -priority) <= (previous.get("filed", ""), previous.get("accession", ""), previous.get("priority", -999)):
                        continue
                    index = sec.archive(cik, acc) + acc + "-index.htm"
                    document = docs.get(acc, {}).get("url", index)
                    row[metric] = fact["val"]
                    row["evidence"][metric] = {"source": REPORT, "form": fact["form"], "filed": filed,
                        "accession": acc, "url": document, "period_end": end, "start": began,
                        "tag": tag, "priority": -priority}
                for annual, nine in _fourth_quarters(facts, docs, start, cutoff, accession):
                    end = annual["end"]
                    row = rows.setdefault((end, unit), {"date": end, "currency": unit, "revenue": None,
                                                         "operating_income": None, "evidence": {}})
                    if row[metric] is not None:
                        continue
                    row[metric] = annual["val"] - nine["val"]
                    row["evidence"][metric] = {
                        "source": "SEC 연간 − 9개월 누적", "form": annual["form"], "filed": annual["filed"],
                        "accession": annual["accn"], "url": docs[annual["accn"]]["url"], "period_end": end,
                        "start": (date.fromisoformat(nine["end"]) + timedelta(days=1)).isoformat(),
                        "tag": tag, "priority": -priority, "nine_month_url": docs[nine["accn"]]["url"],
                        "annual_value": annual["val"], "nine_month_value": nine["val"],
                    }
    return sorted(rows.values(), key=lambda row: (row["date"], row["currency"]))


def _grid(table):
    grid = []
    for tr in table.find_all("tr"):
        row, position = [], 0
        for cell in tr.find_all(["td", "th"], recursive=False):
            span = cell.get("colspan", "1")
            if not str(span).isdigit() or cell.get("rowspan", "1") != "1":
                return []
            end = position + int(span)
            row.append((position, end, cell.get_text(" ", strip=True)))
            position = end
        grid.append(row)
    return grid


def _release_period(grid):
    header = [(lo, hi, text) for row in grid[:10] for lo, hi, text in row]
    for lo, hi, text in header:
        shared = re.fullmatch(r"(?:quarter|three months) ended ([A-Za-z]{3,9})\.? (\d{1,2}),?", text, re.I)
        if shared:
            years = [(v, x, y) for x,y,v in header if lo <= x < y <= hi and re.fullmatch(r"20\d\d", v)]
            if years:
                year, left, right = max(years)
                try:
                    day = datetime.strptime(f"{shared[1][:3]} {shared[2]} {year}", "%b %d %Y").date()
                    return left, right, day.isoformat()
                except ValueError:
                    continue
        if not re.fullmatch(r"three months ended|quarter ended", text, re.I):
            continue
        for left, right, title in header:
            if not lo <= left < right <= hi:
                continue
            md = re.fullmatch(r"([A-Za-z]{3,9})\.? (\d{1,2}),?(?: (20\d\d))?", title)
            if not md:
                continue
            year = md[3] or next((v for x,y,v in header if x == left and y == right and re.fullmatch(r"20\d\d", v)), None)
            if year:
                try:
                    day = datetime.strptime(f"{md[1][:3]} {md[2]} {year}", "%b %d %Y").date()
                    return left, right, day.isoformat()
                except ValueError:
                    continue


def release_quarter(raw, filing, url, expected_currency):
    soup = BeautifulSoup(raw, "lxml")
    for table in soup.find_all("table"):
        title = " ".join(str(v).strip() for v in table.find_all_previous(string=True, limit=18) if str(v).strip())[:280]
        scale = re.search(r"\bin (millions|thousands)\b", title, re.I)
        if not scale or not re.search(r"consolidated statements? of (?:income|operations|earnings)", title, re.I):
            continue
        if re.search(r"non.gaap|adjusted (?:income|results)", title, re.I):
            continue
        grid = _grid(table)
        period = _release_period(grid)
        if not period:
            continue
        left, right, end = period
        currency = "USD" if re.search(r"\bUSD\b|U\.S\. dollars", title, re.I) else expected_currency
        if currency != "USD" or end > filing["filed"]:
            continue
        values = {}
        has_dollar = False
        for row in grid:
            label = next((v.lower() for x,y,v in row if y <= left and v), "")
            if re.fullmatch(r"(?:total |net )?(?:revenues?|sales)", label):
                key = "revenue"
            elif label in ("operating income", "operating loss", "income from operations", "loss from operations", "operating income (loss)"):
                key = "operating_income"
            else:
                continue
            raw_value = "".join(v for x,y,v in row if left <= x < y <= right)
            has_dollar |= "$" in raw_value
            val = raw_value.replace(",", "").replace("$", "").replace(" ", "")
            if re.fullmatch(r"-?\d+(?:\.\d+)?|\(\d+(?:\.\d+)?\)", val):
                amount = Decimal(val.replace("(", "-").replace(")", ""))
                values[key] = int(amount * (1000000 if scale[1].lower() == "millions" else 1000))
        if not values or not has_dollar:
            continue
        marker = table.find_previous(id=True)
        fragment = quote(marker["id"], safe="") if marker else ":~:text=Three%20Months%20Ended"
        ref = {"source": RELEASE, "form": filing["form"], "url": url + "#" + fragment,
               "filed": filing["filed"], "accession": filing["accession"], "period_end": end}
        return {"date": end, "currency": currency, **{k: values.get(k) for k in TAGS},
                "evidence": {k: dict(ref) for k in values}}


async def quarters(client, cik, filings, start, cutoff, period="", accession="", *, market_covers=None):
    tree = {}
    try:
        tree = await sec.read(client, sec.DATA + f"/api/xbrl/companyfacts/CIK{cik}.json", json_data=True)
        rows = _records(tree["facts"].get("us-gaap", {}), cik, start, cutoff, filings, accession)
    except sec.SecError as exc:
        if exc.status != "not_found":
            raise
        rows = []
    if period:
        rows = [r for r in rows if r["date"] == period]
    if market_covers is not None and rows:
        # Keep the already parsed filing figures if an optional exhibit outlasts
        # the market request. External cancellation still propagates.
        remaining = anyio.current_effective_deadline() - anyio.current_time()
        with anyio.move_on_after(max(0, remaining - 0.5)):
            return await _with_releases(client, filings, start, cutoff, period, accession, tree, rows, market_covers)
        return rows
    return await _with_releases(client, filings, start, cutoff, period, accession, tree, rows, market_covers)


async def _with_releases(client, filings, start, cutoff, period, accession, tree, rows, market_covers):
    candidates = [f for f in filings if f["form"].removesuffix("/A") == "8-K"
                  and "2.02" in f["items"] and f["filed"] >= (period or start)
                  and (not accession or f["accession"] == accession)]
    if not accession:
        # Bound optional exhibit reads on long histories. Older fourth quarters
        # keep the two-filing calculation when no standalone fact is available.
        derived = [row for row in rows if any(ref.get("nine_month_url") for ref in row["evidence"].values())
                   and not (market_covers and market_covers(row))]
        for row in derived[-2:]:
            computed = {k: ref for k, ref in row["evidence"].items()
                        if ref.get("nine_month_url") and ref["form"] == "10-K"}
            if not computed:
                continue
            annual_date = date.fromisoformat(next(iter(computed.values()))["filed"])
            nearby = [f for f in candidates if row["date"] <= f["filed"]
                      and abs((annual_date - date.fromisoformat(f["filed"])).days) <= 30]
            if not nearby:
                continue
            filing = min(nearby, key=lambda f: abs((annual_date - date.fromisoformat(f["filed"])).days))
            try:
                for _, url in (await sec.attachments(client, filing))[:2]:
                    q = release_quarter(await sec.read(client, url), filing, url, row["currency"])
                    if q and q["date"] == row["date"] and q["currency"] == row["currency"]:
                        for key in computed:
                            if q[key] is not None:
                                row[key], row["evidence"][key] = q[key], q["evidence"][key]
                        break
            except sec.SecError:
                # The verified fiscal-year minus nine-month values remain available.
                continue
    if rows and not accession and candidates:
        # Normal reports already include same-day earnings releases.
        published = min((e["filed"] for e in rows[-1]["evidence"].values()), default="")
        candidates = [f for f in candidates if f["filed"] > published]
    if period:
        candidates = [f for f in candidates if (date.fromisoformat(f["filed"]) - date.fromisoformat(period)).days <= 140]
    for f in candidates[:2]:
        try:
            docs = await sec.attachments(client, f)
        except sec.SecError:
            if not rows:
                raise
            continue
        for _, url in docs[:2]:
            try:
                raw = await sec.read(client, url)
            except sec.SecError:
                if not rows:
                    raise
                continue
            unit = rows[-1]["currency"] if rows else None
            if unit is None:
                dollar_facts = tree.get("facts", {}).get("us-gaap", {})
                units = {unit for t in TAGS["revenue"] for unit,hist in dollar_facts.get(t,{}).get("units",{}).items()
                         if any(h["filed"] <= cutoff for h in hist)}
                unit = units.pop() if len(units) == 1 else None
            q = release_quarter(raw, f, url, unit)
            if q and start <= q["date"] <= cutoff and (not period or period == q["date"]):
                if not any(r["date"] == q["date"] and r["currency"] == q["currency"] for r in rows):
                    rows.append(q)
                return sorted(rows, key=lambda r: r["date"])
    return rows
