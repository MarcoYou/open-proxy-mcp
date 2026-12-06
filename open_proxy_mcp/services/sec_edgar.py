"""Read EDGAR submission metadata, public exhibits and standard XBRL facts."""
import os
import re
from datetime import date
from urllib.parse import unquote, urlsplit

import httpx
from bs4 import BeautifulSoup

from open_proxy_mcp.dart.client import throttle_web_request

DATA = "https://data.sec.gov"
WEB = "https://www.sec.gov"
ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
FILENAME = re.compile(r"[\w.-]+", re.ASCII)
XSL_DOCUMENT = re.compile(r"xsl[\w-]+/[\w-][\w.-]*\.xml", re.ASCII | re.I)
ALIASES = {"엔비디아": "NVDA", "마이크로소프트": "MSFT", "애플": "AAPL",
           "테슬라": "TSLA", "아마존": "AMZN", "알파벳": "GOOGL",
           "오라클": "ORCL", "코어위브": "CRWV", "앤트로픽": "Anthropic"}


class SecError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def sec_client():
    return httpx.AsyncClient(timeout=9, headers={
        "User-Agent": "OpenProxy MCP " + os.getenv("OPM_SEC_CONTACT", "gunhoqw20@gmail.com"),
        "Accept-Encoding": "gzip, deflate",
    })


async def read(client, url, *, json_data=False):
    await throttle_web_request("sec_edgar")
    try:
        response = await client.get(url)
        if response.status_code == 429:
            raise SecError("rate_limited", "SEC 요청 한도에 도달했습니다. 잠시 후 다시 조회하세요.")
        if response.status_code == 403:
            raise SecError("access_denied", "SEC가 공시 자료 요청을 거절했습니다.")
        if response.status_code == 404:
            raise SecError("not_found", "해당 SEC 원문을 찾지 못했습니다.")
        response.raise_for_status()
        return response.json() if json_data else response.content
    except (httpx.HTTPError, ValueError) as exc:
        raise SecError("upstream_error", "SEC에서 응답을 확인하지 못했습니다.") from exc


async def issuer(client, company):
    query = company.strip()
    if not query:
        raise SecError("invalid", "회사명이나 미국 종목 티커를 입력하세요.")
    if re.fullmatch(r"\d{1,10}", query):
        return query.zfill(10)
    listing = await read(client, WEB + "/files/company_tickers.json", json_data=True)
    return listed_issuer(listing, query)


def listed_issuer(listing, query):
    ticker = ALIASES.get(query, query.upper()).replace(".", "-")
    company_name = ALIASES.get(query, query).casefold()
    exact_names, partial = set(), set()
    for row in listing.values():
        cik = str(row["cik_str"]).zfill(10)
        if row["ticker"] == ticker:
            return cik
        name = row["title"].casefold()
        if name == company_name:
            exact_names.add(cik)
        elif len(company_name) >= 3 and re.match(re.escape(company_name) + r"\b", name):
            partial.add(cik)
    matches = exact_names or partial
    if len(matches) == 1:
        return matches.pop()
    raise SecError("invalid" if matches else "not_found",
                   "회사를 특정할 수 없습니다. 미국 종목 티커를 입력하세요.")


def archive(cik, accession):
    if not (re.fullmatch(r"\d{1,10}", cik) and ACCESSION.fullmatch(accession)):
        raise SecError("invalid", "SEC 공시 식별자가 올바르지 않습니다.")
    return f"{WEB}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"


def recent_filings(cik, recent, cutoff):
    filings = []
    for i, accession in enumerate(recent["accessionNumber"]):
        filed = recent["filingDate"][i]
        if filed > cutoff or not ACCESSION.fullmatch(accession):
            continue
        doc = recent["primaryDocument"][i]
        base = archive(cik, accession)
        index = base + accession + "-index.htm"
        primary = base + doc if FILENAME.fullmatch(doc) and doc not in (".", "..") else index
        raw_xml = ""
        if XSL_DOCUMENT.fullmatch(doc):
            primary = base + doc
            raw_xml = base + doc.split("/")[1]
        elif primary != index and doc.lower().endswith(".xml"):
            raw_xml = primary
        filings.append({"accession": accession, "form": recent["form"][i], "filed": filed,
                        "period": recent["reportDate"][i], "items": recent["items"][i],
                        "url": primary, "index": index, "xml_url": raw_xml})
    return sorted(filings, key=lambda f: (f["filed"], f["accession"]), reverse=True)


async def submissions(client, cik, cutoff, *, earliest=None, accession="", form_filter=None, count=1):
    data = await read(client, DATA + f"/submissions/CIK{cik}.json", json_data=True)
    history = data["filings"]
    rows = recent_filings(cik, history["recent"], cutoff)
    def need_form():
        return form_filter and sum(form_filter(row["form"]) for row in rows) < count

    if not rows or need_form() or (earliest and min(history["recent"]["filingDate"], default=cutoff) > earliest) or (
            accession and not any(r["accession"] == accession for r in rows)):
        for file in sorted(history.get("files", []), key=lambda f: f["filingTo"], reverse=True):
            if file["filingFrom"] > cutoff or (earliest and file["filingTo"] < earliest):
                continue
            if not re.fullmatch(r"CIK\d{10}-submissions-\d+\.json", file["name"]):
                continue
            page = await read(client, DATA + "/submissions/" + file["name"], json_data=True)
            rows.extend(recent_filings(cik, page, cutoff))
            if not need_form() and (not earliest or file["filingFrom"] <= earliest) and (not accession or any(r["accession"] == accession for r in rows)):
                break
    return data["name"], sorted(rows, key=lambda f: (f["filed"], f["accession"]), reverse=True)


async def attachments(client, filing, *, all_exhibits=False):
    soup = BeautifulSoup(await read(client, filing["index"]), "lxml")
    base = filing["index"].rsplit("/", 1)[0] + "/"
    docs = []
    for row in soup.select("table.tableFile tr"):
        cells = row.find_all("td", recursive=False)
        prefix = "EX-" if all_exhibits else "EX-99"
        if len(cells) < 4 or not cells[3].get_text(strip=True).upper().startswith(prefix):
            continue
        link = cells[2].find("a", href=True)
        if link:
            filename = unquote(urlsplit(link["href"]).path.rsplit("/", 1)[-1])
            if FILENAME.fullmatch(filename) and filename.lower().endswith((".htm", ".html", ".txt", ".pdf") if all_exhibits else (".htm", ".html")):
                docs.append((cells[3].get_text(strip=True), base + filename))
    return docs


def iso_day(value):
    try:
        day = date.fromisoformat(value) if value else None
    except ValueError as exc:
        raise SecError("invalid", "날짜는 YYYY-MM-DD 또는 YYYYMMDD로 입력하세요.") from exc
    return day.isoformat() if day else ""


async def income_statement_url(client, cik, accession):
    base = archive(cik, accession)
    try:
        raw = await read(client, base + "FilingSummary.xml")
    except SecError as exc:
        if exc.status == "not_found":
            return None
        raise
    for report in BeautifulSoup(raw, "xml").find_all("Report"):
        name, file, menu = (report.find(k) for k in ("ShortName", "HtmlFileName", "MenuCategory"))
        if not (name and file and menu and menu.get_text(strip=True) == "Statements"):
            continue
        if re.fullmatch(r"(?:condensed )?(?:consolidated )?(?:income statements?|statements? of (?:operations|income|earnings))",
                        name.get_text(strip=True), re.I) and re.fullmatch(r"R\d+\.htm", file.get_text(strip=True)):
            return base + file.get_text(strip=True)
    return None
