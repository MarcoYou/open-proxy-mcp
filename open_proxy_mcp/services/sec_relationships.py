"""Find directional transactions in the issuer's and counterparties' SEC filings."""
import asyncio
import re
from datetime import date, timedelta
from urllib.parse import urlencode

from . import sec_edgar as sec
from .sec_counterparty_notes import counterparty_note_edges
from .sec_sections import document_blocks, document_root, source_url


def short_name(value):
    name = re.sub(r"\s+/[A-Z]{2,4}/?$", "", value.strip())
    name = re.sub(r"[, ]+(?:Corporation|Corp|Incorporated|Inc|PLC|Limited|Ltd)\.?$", "", name, flags=re.I)
    return name.strip(" ,.")


# Match the clause assigning the roles, not all companies mentioned in the paragraph.
MONEY = r"(?:US\s*)?\$\s*[\d,]+(?:\.\d+)?(?:\s*(?i:billion|million|thousand))?"
PARTY = r"[A-Z][A-Za-z0-9&-]*(?: [A-Z][A-Za-z0-9&-]*){0,4}"
CASH_PRICE = re.compile(r"(?i:aggregate purchase price of )(?P<amount>" + MONEY + r") (?i:in cash)")
ISSUER = r"(?i:\b(?:we|the company|the registrant))"
BUY = re.compile(ISSUER + r" (?i:invested) (?P<amount>" + MONEY + r") (?i:in) (?P<party>" + PARTY + r") (?i:common stock|preferred (?:stock|shares))")
GUARANTEE = re.compile(ISSUER + r" (?i:(?:have )?entered into guarantees with) (?P<party>" + PARTY + r")(?=\.|,| to | relating )")
PLACEMENT = re.compile(r"(?i:(?:securities|stock|share) purchase agreement[^.;]{0,80}?\bwith) (?P<party>" + PARTY + r")(?=[., (])")
REVENUE = re.compile(ISSUER + r" (?i:recognized) [^.;]{1,145}?(?i:revenues?)[^.;]{0,140}? (?i:from) (?P<party>" + PARTY + r") (?i:for (?:its|their) purchase)")
SERVICE = re.compile(ISSUER + r" (?i:(?:has |have )?committed to purchase) (?P<amount>" + MONEY + r") (?i:(?:of|in) [^.;]{1,60}? (?:services|capacity) from) (?P<party>" + PARTY + r")(?=[., (]|$)")
PROCEEDS = re.compile(r"(?i:aggregate (?:gross )?(?:cash )?proceeds (?:of |to the company of )?)(?P<amount>" + MONEY + ")")
LIMIT = re.compile(r"(?i:(?:obligation )?capped at (?:a total of )?)(?P<amount>" + MONEY + ")")
RULES = ((BUY, "investment_executed", False), (GUARANTEE, "guarantee", False),
         (PLACEMENT, "investment_commitment", True), (REVENUE, "recognized_revenue", True),
         (SERVICE, "purchase_commitment", False))


def filing_edges(raw, filing, issuer):
    records = []
    for node, paragraph, rank in document_blocks(document_root(raw)):
        if rank or node.tag == "tr":
            continue
        records.extend(counterparty_note_edges(node, paragraph, filing, issuer))
        for pattern, status, inbound in RULES:
            hit = pattern.search(paragraph)
            if not hit:
                continue
            # Keep the matched sentence and its following context. An unrelated
            # agreement, hypothetical or risk in another sentence is not evidence.
            start = max(0, paragraph.rfind(". ", 0, hit.start()) + 2) if ". " in paragraph[:hit.start()] else 0
            excerpt = paragraph[start:start + 680]
            if hit.end() - start > len(excerpt):
                continue
            if re.search(r"\b(?:if|might|may|would|not|expects? to|intends? to|could)\b", paragraph[start:hit.start()], re.I):
                continue
            if pattern is BUY and re.search(r"during the (?:three|six|nine|twelve) months ended", excerpt, re.I) and "Refer to Note" in excerpt:
                # A cash-flow recap points back to the transaction note.
                continue
            if pattern is GUARANTEE and re.search(r"may expose us", excerpt[:220], re.I):
                continue
            peer = short_name(hit["party"])
            if len(peer) < 2 or peer.casefold() in {issuer.casefold(), "the", "the company", "company", "us"}:
                continue
            amount = hit.groupdict().get("amount")
            if pattern is REVENUE:
                # A two-period disclosure can give revenue and costs together.
                # Only label the two amounts immediately preceding "of revenues".
                periods = re.search(r"[Ii]n the three and nine months ended ([A-Z][a-z]+ \d{1,2}, \d{4}), "
                                    r"we recognized (" + MONEY + r") and (" + MONEY + r") of revenues?, respectively",
                                    excerpt)
                if periods:
                    for months, value in (("three", periods[2]), ("nine", periods[3])):
                        records.append(dict(payer=peer, recipient=issuer, status=status, amount=value,
                                            period=f"{months} months ended {periods[1]}", terms=excerpt,
                                            source_date=filing["filed"], source_url=source_url(node, filing["url"], hit.group()[:85])))
                    continue
            if pattern is PLACEMENT:
                # Confirm who issued the equity before inferring the direction.
                if not re.search(r"(?:our|[Cc]ompany[’']s|[Rr]egistrant[’']s) (?:Class [AB] )?(?:common|preferred) (?:stock|shares)", excerpt, re.I):
                    continue
                proceeds = PROCEEDS.search(excerpt)
                if proceeds:
                    amount = proceeds["amount"]
                settled = re.search(r"(?:completed the issuance and sale|shares issued (?:was|were) recorded|issued and sold|placement closed|received .*?gross proceeds)", excerpt, re.I)
                if settled:
                    cash = CASH_PRICE.search(excerpt)
                    status = "cash" if cash else "investment_executed"
                    if cash:
                        amount = cash["amount"]
            if pattern is GUARANTEE:
                cap = LIMIT.search(excerpt)
                if cap:
                    amount = "최대 " + cap["amount"]
            payer, recipient = (peer, issuer) if inbound else (issuer, peer)
            records.append(dict(payer=payer, recipient=recipient, status=status, amount=amount,
                                terms=excerpt, source_date=filing["filed"],
                                source_url=source_url(node, filing["url"], hit.group(0)[:85])))
    return records


async def counterparty_filings(client, name, cutoff):
    # EDGAR full-text search includes counterparties' filings even when the
    # issuer does not disclose their names in its own accounts.
    start = date.fromisoformat(cutoff) - timedelta(days=365)
    query = urlencode(dict(q=f'"with {name}"', forms="8-K,10-Q,10-K", dateRange="custom",
                           startdt=start.isoformat(), enddt=cutoff, size=30))
    result = await sec.read(client, "https://efts.sec.gov/LATEST/search-index?" + query, json_data=True)
    filings, issuers = [], set()
    for hit in result.get("hits", {}).get("hits", []):
        info = hit.get("_source", {})
        accession, _, filename = hit.get("_id", "").partition(":")
        ciks, names = info.get("ciks") or [], info.get("display_names") or []
        if (len(ciks) != 1 or not names or ciks[0] in issuers or not sec.ACCESSION.fullmatch(accession)
                or not sec.FILENAME.fullmatch(filename) or not filename.lower().endswith((".htm", ".html"))
                or not start.isoformat() <= (info.get("file_date") or "") <= cutoff):
            continue
        issuers.add(ciks[0])
        issuer = short_name(re.split(r"\s+\(", names[0], maxsplit=1)[0])
        filings.append((issuer, dict(url=sec.archive(ciks[0], accession) + filename, filed=info["file_date"])))
        if len(filings) == 4:
            break
    return filings


# Customer schedules and closing terms may only appear in one historical filing.
# Index the public document; extract the evidence through the same reader as current hits.
REFERENCE_FILINGS = {
    "oracle": (
        ("Oracle", "2026-02-02", "1341439/000119312526032650/d36096dfwp.htm"),
        ("Absci", "2026-03-24", "1672688/000167268826000068/absi-20251231.htm"),
    ),
    "coreweave": (
        ("CoreWeave", "2026-01-26", "1769628/000176962826000044/crwv-20260123.htm"),
        ("CoreWeave", "2026-03-02", "1769628/000176962826000104/crwv-20251231.htm"),
    ),
}


async def discover(client, company, cutoff, known_name=""):
    warnings, documents = [], []
    focus = known_name
    material = []
    search_name = known_name or company
    try:
        cik = await sec.issuer(client, company)
        legal, filings = await sec.submissions(client, cik, cutoff, form_filter=lambda f: f in {"10-K", "10-Q", "20-F"})
        focus = focus or short_name(legal)
        search_name = focus + " Corporation" if re.search(r"\bCORP\.?$", legal, re.I) else focus
        report = next((f for f in filings if f["form"] in {"10-K", "10-Q", "20-F"}), None)
        material = [f for f in filings if f["form"] == "8-K" and {"1.01", "3.02"}.intersection(x.strip() for x in f["items"].split(","))][:2]
        if report:
            documents.append((focus, report))
    except sec.SecError as exc:
        if exc.status in {"access_denied", "rate_limited"}:
            return focus or company, [], [str(exc)]
        if exc.status != "not_found" or not focus:
            warnings.append(str(exc))
    focus = focus or company
    if not re.fullmatch(r"[\w &.'-]{1,80}", focus):
        raise sec.SecError("invalid", "회사명 또는 티커를 입력하세요.")
    try:
        peers = await counterparty_filings(client, search_name, cutoff)
        documents.extend((n, f) for n, f in peers if n.casefold() != focus.casefold())
    except sec.SecError as exc:
        warnings.append(str(exc))
        if exc.status in {"access_denied", "rate_limited"}:
            return focus, [], warnings
    documents.extend((focus, f) for f in material if f["url"] not in {d["url"] for _, d in documents})
    indexed_urls = {f["url"] for _, f in documents}
    for issuer, filed, path in REFERENCE_FILINGS.get(focus.casefold(), ()):
        url = sec.WEB + "/Archives/edgar/data/" + path
        if filed <= cutoff and url not in indexed_urls:
            documents.append((issuer, {"filed": filed, "url": url}))
    edges = []
    for issuer, filing in documents:
        try:
            raw = await sec.read(client, filing["url"])
            found = await asyncio.to_thread(filing_edges, raw, filing, issuer)
            # A search hit may mention the focus only in a different paragraph.
            edges.extend(e for e in found if focus.casefold() in (e["payer"].casefold(), e["recipient"].casefold()))
        except sec.SecError as exc:
            warnings.append(str(exc))
            if exc.status in {"rate_limited", "access_denied"}:
                break
    return focus, edges, list(dict.fromkeys(warnings))
