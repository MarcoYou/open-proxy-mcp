"""Read named counterparties, amounts and periods in disclosures of related transactions."""
import re

from .sec_sections import source_url

# Restrict capture to the clause identifying the customer/investee. Dates and
# money are paired in filing order, not sorted as strings or selected by size.
PARTY = r"[A-Z][\w&-]*(?: [A-Z][\w&-]*){0,2}"
MONEY = r"\$\s*[\d,]+(?:\.\d+)?\s+(?:billion|million|thousand)"
DAY = r"[A-Z][a-z]+ \d{1,2}, \d{4}"
REVENUE = re.compile(r"[Ff]or the (?P<period>(?:three|six|nine|twelve) months ended " + DAY +
                     r"), we recorded revenue from commercial arrangements with (?P<party>" + PARTY +
                     r"), [^.;]*?of (?P<amount>" + MONEY + r")")
RECEIVABLE = re.compile(r"[Aa]ccounts receivable from (?P<party>" + PARTY + r") as of (?P<date>" + DAY +
                        r")(?: and " + DAY + r")? (?:was|were) (?P<amount>" + MONEY + r")")
DATED_RECEIVABLE = re.compile(r"As of (?P<date>" + DAY + r"), accounts receivable from (?P<party>" +
                              PARTY + r") (?:was|were) (?P<amount>" + MONEY + r")")
FUNDING = re.compile(r"We have made total funding commitments of (?P<cap>" + MONEY +
                     r") related to our investment(?: in (?P<party>" + PARTY + r"))?, of which (?P<funded>" +
                     MONEY + r") has been funded as of (?P<date>" + DAY + r")")
CUSTOMER_ORDER = re.compile(r'(?:pursuant to which|under which) (?P<party>' + PARTY +
                            r')(?:, Inc\. \("(?P<alias>[^"]+)"\))? (?:initially )?committed to pay us '
                            r'(?P<amount>(?:up to (?:approximately )?)?' + MONEY + r')')
PLATFORM_ORDER = re.compile(r"(?P<party>" + PARTY + r"), a private company, had committed "
                            r"(?P<amount>(?:approximately )?" + MONEY + r") to use our [^.;]+ platform")
INVESTMENTS = re.compile(r"During the (?P<period>(?:three|six|nine|twelve) months ended " + DAY +
                         r"), we invested (?P<items>[^.;]*(?:\.(?=\d)[^.;]*)*)")
EQUITY_ITEM = re.compile(r"(?P<amount>" + MONEY + r") in (?P<party>" + PARTY +
                         r")(?:[’']s)? (?:Series [A-Z] )?(?:[Nn]onvoting )?[Pp]referred [Ss]tock")
NOTES = re.compile(r"(?P<period>From Q[1-4] \d{4} to Q[1-4] \d{4}), we invested (?P<amount>" +
                   MONEY + r") in convertible notes from (?P<party>" + PARTY + r")")
FACILITY = re.compile(r"make available to (?P<party>" + PARTY + r") an aggregate facility not to exceed " + MONEY)
REMAINING = re.compile(r"reduced the amount available under the facility to (?P<amount>" + MONEY + r")")

SPEND = re.compile(r"entered into an agreement with (?P<party>" + PARTY +
                   r"), pursuant to which we committed to spend an aggregate of "
                   r"(?P<amount>(?:at least |up to )?" + MONEY + r")")
AFFILIATE_SUPPLY = re.compile(r"agreements with (?P<party>[A-Z][A-Za-z0-9.]+) LLC "
                              r"[^;]{0,250}?a wholly owned subsidiary of (?P<parent>[^,]{3,70}), "
                              r"[^;]{1,150}?to access compute[^.]+\. Under the [^,]+, we agreed to spend "
                              r"an aggregate of (?P<amount>up to " + MONEY + r")")


TOP_CUSTOMER = re.compile(r"We recognized an aggregate of (approximately [\d.]+%|[\d.]+%) of our revenue "
                          r"from our (?:top|largest) customer, (" + PARTY + r"), for the year ended (" + DAY + r")")
CUSTOMERS = re.compile(r"(?:Other significant customers include |contracted demand from our largest "
                       r"[A-Za-z ]{1,65} customers, including )([^.;]{2,150})\.")
COMPUTE_CONTRACT = re.compile(r"access to compute capacity and other services through an agreement with "
                              r"(?P<vendor>" + PARTY + r") Cloud Infrastructure \([A-Z]+\) through [^.]+\. "
                              r"The remaining financial commitments for the years (?P<years>[\d, and]+) are "
                              r"(?P<values>.+?), respectively\.")


FACT_NAMES = {
    "recognized_revenue": r"revenuefromcontractwithcustomer",
    "receivable": r"accountsreceivable",
    "investment_commitment": r"fundingcommitments",
    "investment_executed": r"investmentsfunded",
}


def amount_source(node, url, hit, status, amount):
    # Related-party notes can put several tagged amounts in the same paragraph.
    # Link directly to a fact only when its meaning, displayed value and scale match uniquely.
    fact_name = FACT_NAMES.get(status)
    value = re.fullmatch(r"\$\s*([\d,.]+) (million|billion|thousand)", amount or "")
    if fact_name and value:
        scale = {"thousand": "3", "million": "6", "billion": "9"}[value[2]]
        matches = [child for child in node.iterdescendants()
                   if child.tag == "ix:nonfraction" and child.get("id") and child.get("scale") == scale
                   and re.search(fact_name, child.get("name", ""), re.I)
                   and child.text_content().strip() == value[1]]
        if len(matches) == 1:
            return source_url(matches[0], url, hit.group())
    phrase = hit.group()
    if len(phrase) > 80:
        phrase = phrase[:80].rsplit(" ", 1)[0]
    return source_url(node, url, phrase)


def counterparty_note_edges(node, paragraph, filing, issuer):
    edges = []

    def add(hit, party, status, amount, period="", *, inbound=False, detail=None):
        if party.casefold() == issuer.casefold():
            return
        start, end = hit.span()
        # Keep the complete clause, including qualifications after the headline amount.
        stop = re.search(r"\.(?=\s+[A-Z]|$)", paragraph[end:])
        terms = (detail or paragraph[start:end + (stop.end() if stop else 0)])[:690]
        payer, recipient = (party, issuer) if inbound else (issuer, party)
        edges.append(dict(payer=payer, recipient=recipient, status=status, amount=amount,
                          period=period, terms=terms, source_date=filing["filed"],
                          source_url=amount_source(node, filing["url"], hit, status, amount)))

    for hit in TOP_CUSTOMER.finditer(paragraph):
        share, customer, period = hit.groups()
        add(hit, customer, "recognized_revenue", "매출의 " + share.replace("approximately ", "약 "),
            "year ended " + period, inbound=True)
    for hit in CUSTOMERS.finditer(paragraph):
        for party in re.split(r",(?: and)? | and ", hit[1]):
            if party != "others" and re.fullmatch(r"(?:[A-Z][\w&-]*|xAI)(?: [A-Z][\w&-]*){0,2}", party):
                add(hit, party, "customer", None, inbound=True, detail=hit.group())
    for hit in COMPUTE_CONTRACT.finditer(paragraph):
        years = re.findall(r"\b20\d{2}\b", hit["years"])
        values = re.findall(MONEY, hit["values"])
        if len(years) == len(values):
            for year, amount in zip(years, values):
                add(hit, hit["vendor"], "purchase_commitment", amount, year, detail=hit.group())

    revenues = list(REVENUE.finditer(paragraph))
    for hit in revenues:
        add(hit, hit["party"], "recognized_revenue", hit["amount"], hit["period"], inbound=True)
    balances = [m for pattern in (RECEIVABLE, DATED_RECEIVABLE) for m in pattern.finditer(paragraph)]
    for hit in balances:
        add(hit, hit["party"], "receivable", hit["amount"], hit["date"], inbound=True)

    for hit in FUNDING.finditer(paragraph):
        party = hit["party"]
        if not party:
            # Only resolve "our investment" when this block explicitly identifies
            # the investee and its commercial/receivable disclosure agrees.
            parties = {m["party"] for m in revenues + balances if m.end() < hit.start()}
            if len(parties) != 1:
                continue
            party, = parties
            if not re.search(re.escape(party) + r" is a related party", paragraph[:hit.start()]):
                continue
        add(hit, party, "investment_commitment", hit["cap"], hit["date"])
        add(hit, party, "investment_executed", hit["funded"], hit["date"])
    for hit in CUSTOMER_ORDER.finditer(paragraph):
        add(hit, hit["alias"] or hit["party"], "purchase_commitment", hit["amount"], inbound=True)
    for hit in PLATFORM_ORDER.finditer(paragraph):
        add(hit, hit["party"], "purchase_commitment", hit["amount"], inbound=True)
    for hit in INVESTMENTS.finditer(paragraph):
        for item in EQUITY_ITEM.finditer(hit["items"]):
            add(hit, item["party"], "investment_executed", item["amount"], hit["period"])
    for hit in NOTES.finditer(paragraph):
        add(hit, hit["party"], "investment_executed", hit["amount"], hit["period"])
    for hit in SPEND.finditer(paragraph):
        add(hit, hit["party"], "purchase_commitment", hit["amount"], detail=paragraph)
    for hit in AFFILIATE_SUPPLY.finditer(paragraph):
        # Preserve the operating subsidiary as counterparty, even when its
        # parent is also present elsewhere in the network.
        add(hit, hit["party"], "purchase_commitment", hit["amount"], detail=paragraph)
    facility = FACILITY.search(paragraph)
    remaining = REMAINING.search(paragraph)
    if facility and remaining and remaining.start() > facility.end():
        add(remaining, facility["party"], "financing_available", remaining["amount"], filing.get("period", ""),
            detail=paragraph[max(facility.start(), remaining.start()-330):remaining.end()])
    return edges
