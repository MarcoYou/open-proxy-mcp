"""Quarterly consolidated amounts with the filing and publication date behind each fact."""
import re
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote

from bs4 import BeautifulSoup

from . import sec_edgar as sec

TAGS = {
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"),
    "operating_income": ("OperatingIncomeLoss",),
}
TERM = {"revenue": "매출", "operating_income": "영업이익"}
REPORT = "SEC 정기보고서"
RELEASE = "회사 발표 · SEC 첨부"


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
                    if (filed, acc, -priority) <= (previous.get("filed", ""), previous.get("accession", ""), previous.get("priority", -999)):
                        continue
                    index = sec.archive(cik, acc) + acc + "-index.htm"
                    document = docs.get(acc, {}).get("url", index)
                    row[metric] = fact["val"]
                    row["evidence"][metric] = {"source": REPORT, "form": fact["form"], "filed": filed,
                        "accession": acc, "url": document, "period_end": end, "start": began,
                        "tag": tag, "priority": -priority}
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
            label = " ".join(v.lower() for x,y,v in row if y <= left and v)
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


async def quarters(client, cik, filings, start, cutoff, period="", accession=""):
    tree = {}
    try:
        tree = await sec.read(client, sec.DATA + f"/api/xbrl/companyfacts/CIK{cik}.json", json_data=True)
        rows = _records(tree["facts"].get("us-gaap", {}), cik, start, cutoff, filings, accession)
    except sec.SecError as exc:
        if exc.status != "not_found":
            raise
        rows = []
    candidates = [f for f in filings if f["form"].removesuffix("/A") == "8-K"
                  and "2.02" in f["items"] and f["filed"] >= (period or start)
                  and (not accession or f["accession"] == accession)]
    if period:
        rows = [r for r in rows if r["date"] == period]
    if rows and not accession and candidates:
        # Normal reports already include same-day earnings releases.
        published = min((e["filed"] for e in rows[-1]["evidence"].values()), default="")
        candidates = [f for f in candidates if f["filed"] > published]
    if period:
        candidates = [f for f in candidates if (date.fromisoformat(f["filed"]) - date.fromisoformat(period)).days <= 140]
    for f in candidates[:2]:
        docs = await sec.attachments(client, f)
        for _, url in docs[:2]:
            raw = await sec.read(client, url)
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
