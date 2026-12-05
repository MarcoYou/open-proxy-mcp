"""Join reported quarterly amounts only with evidence for the same issuer and period."""
from datetime import date

from . import sec_edgar as sec
from .sec_financials import TERM, quarters


def same_quarter(yahoo, report, unit):
    if (yahoo.get("currency") or unit) != report["currency"]:
        return False
    if yahoo["date"] == report["date"]:
        return True
    # Yahoo sometimes labels a 52/53-week fiscal quarter with calendar month-end.
    # Require a nearby closing date AND an exact corroborating GAAP amount.
    delta = abs((date.fromisoformat(yahoo["date"]) - date.fromisoformat(report["date"])).days)
    known = [k for k in TERM if yahoo.get(k) is not None and report.get(k) is not None]
    return delta <= 7 and any(yahoo[k] == report[k] and yahoo[k] != 0 for k in known)


def merge_latest(rows, reports, unit):
    if not reports:
        return rows
    if not rows:
        return reports
    joined = [dict(row) for row in rows]
    for report in reports:
        candidates = [r for r in joined if same_quarter(r, report, unit)]
        if len(candidates) == 1:
            row = candidates[0]
            for key in TERM:
                if row.get(key) is None and report[key] is not None:
                    row[key] = report[key]
                    row.setdefault("evidence", {})[key] = report["evidence"][key]
                elif row.get(key) is not None and report[key] is not None and row[key] != report[key]:
                    ref = report["evidence"][key]
                    row.setdefault("differences", {})[key] = {
                        "yahoo": row[key], "filing": report[key], "delta": row[key] - report[key],
                        "currency": report["currency"], "reference": ref,
                    }
            if row["date"] != report["date"]:
                row["yahoo_date"] = row["date"]
                row["date"] = report["date"]
        elif not any(abs((date.fromisoformat(report["date"]) - date.fromisoformat(r["date"])).days) <= 7
                     for r in joined):
            joined.append(dict(report))
    return sorted(joined, key=lambda r: (r["date"], r.get("currency") or ""))


async def published_quarters(company, start, end):
    async with sec.sec_client() as client:
        cik = await sec.issuer(client, company)
        _, filings = await sec.submissions(client, cik, end, earliest=start)
        return await quarters(client, cik, filings, start, end, keep_verified=True)


def sources(row):
    return " / ".join(f"{label} · {row.get('evidence', {}).get(k, {}).get('source', 'Yahoo Finance')}"
                      for k,label in TERM.items() if row.get(k) is not None)


def difference_labels(row):
    labels = []
    for key, item in row.get("differences", {}).items():
        source = item["reference"]["source"]
        yahoo, filing, delta = (item[k] for k in ("yahoo", "filing", "delta"))
        yahoo, filing, delta = [int(v) if float(v).is_integer() else v for v in (yahoo, filing, delta)]
        labels.append(f"{row['date']} {TERM[key]} ({item['currency']}) · Yahoo {yahoo:,} · "
                      f"{source} {filing:,} · 차이(Yahoo − 공시) {delta:+,}")
    return labels
