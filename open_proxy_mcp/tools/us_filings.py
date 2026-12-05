"""US public filing lookup and published earnings evidence."""
import re
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from open_proxy_mcp.services import sec_edgar as sec
from open_proxy_mcp.services.sec_financials import REPORT, TERM, quarters


def filing_line(f):
    return f"{f['filed']} · [{f['form']} 원문]({f['url']}) · [제출 문서·첨부]({f['index']}) · {f['accession']}"


def excerpts(raw, delayed=False):
    soup = BeautifulSoup(raw, "lxml")
    for tag in soup(["script", "style", "ix:header"]):
        tag.decompose()
    elements = soup.find_all(["p", "div", "td"])
    chunks = [" ".join(e.stripped_strings) for e in elements if not e.find(["p", "div", "td"])]
    if delayed:
        start = next((i for i,x in enumerate(chunks) if re.match(r"^PART\s+III\b", x.strip(), re.I)), None)
        if start is not None:
            chunks = chunks[start+1:]
        stop = next((i for i,x in enumerate(chunks) if re.search(r"PART\s+IV\b|Cautionary Notice Regarding Forward", x, re.I)), len(chunks))
        chunks = chunks[:stop]
    chosen = []
    for x in chunks:
        if len(x) < 65 or x.startswith(("State below", "Nothing in this form")):
            continue
        if x not in chosen:
            chosen.append(x)
        if sum(len(v) for v in chosen) > 9000:
            break
    return "\n\n".join(chosen)[:11000]


def earnings_table(name, rows):
    if not rows:
        return f"{name} · 지정한 기간과 공시에서 확인된 분기 손익이 없습니다."
    end = rows[-1]["date"]
    lines = [f"# {name} · {end} 종료 분기", "| 항목 | 금액 | 통화 | 출처 · 제출일 |",
             "|---|---:|---|---|"]
    for row in rows:
        if row["date"] != end:
            continue
        for key, label in TERM.items():
            ref = row["evidence"].get(key)
            if ref:
                lines.append(f"| {label} | {row[key]:,} | {row['currency']} | [{ref['source']} · {ref['form']} · {ref['filed']}]({ref['url']}) |")
    return "\n".join(lines)


async def us_filings(company: str, topic: Literal["recent", "delay", "earnings", "document"] = "recent",
                     period_end: str = "", as_of: str = "", accession: str = "") -> str:
    """미국 회사의 SEC 공시·첨부·원문을 찾는다. 제출 지연 이유/감사 이슈는 delay, '그 실적 숫자 어디서 나왔어?'는 earnings.
    이전 답의 회사·실제 결산일(period_end) 또는 공시번호(accession)를 이어받는다. 단순 실적·시세 추이는 us_market.
    날짜는 YYYY-MM-DD 또는 YYYYMMDD. recent는 최근 주요 공시, document는 지정한 공시 본문·첨부.
    """
    try:
        today = datetime.now(ZoneInfo("America/New_York")).date()
        cutoff = min(sec.iso_day(as_of) or today.isoformat(), today.isoformat())
        period = sec.iso_day(period_end)
        if period > cutoff or (accession and not sec.ACCESSION.fullmatch(accession)):
            raise sec.SecError("invalid", "분기 종료일·조회 기준일·공시번호를 확인하세요.")
        async with sec.sec_client() as client:
            cik = await sec.issuer(client, company)
            name, filings = await sec.submissions(client, cik, cutoff, accession=accession, earliest=period or None)
            chosen = [f for f in filings if not accession or f["accession"] == accession]
            if topic == "earnings":
                day = date.fromisoformat(cutoff)
                start = period or (day - timedelta(days=min(730, day.toordinal()-1))).isoformat()
                values = await quarters(client, cik, filings, start, cutoff, period, accession)
                if values:
                    targets = {ref["accession"] for row in values if row["date"] == values[-1]["date"]
                               for ref in row["evidence"].values() if ref["source"] == REPORT}
                    for target in targets:
                        statement = await sec.income_statement_url(client, cik, target)
                        if statement:
                            for row in values:
                                for ref in row["evidence"].values():
                                    if ref["accession"] == target:
                                        ref["url"] = statement
                return earnings_table(name, values)
            if topic == "delay":
                chosen = [f for f in chosen if f["form"].startswith(("NT 10-Q", "NT 10-K", "NT 20-F"))]
            elif period:
                chosen = [f for f in chosen if f["period"] == period]
            if topic == "recent" and not accession:
                chosen = [f for f in chosen if f["form"].removesuffix("/A") in
                          ("10-Q", "10-K", "8-K", "6-K", "20-F", "40-F", "NT 10-Q", "NT 10-K", "NT 20-F")]
                return f"# {name} · {cutoff}까지 주요 공시\n" + ("\n".join(filing_line(f) for f in chosen[:10]) or "해당 공시 없음")
            if topic == "document" and not accession:
                return "본문을 열 공시번호가 필요합니다. recent에서 회사의 공시 목록을 확인하세요."
            for f in chosen[:5]:
                raw = await sec.read(client, f["url"])
                soup = BeautifulSoup(raw, "lxml")
                if topic == "delay" and period:
                    header = soup.get_text(" ",strip=True)
                    match = re.search(r"For (?:the )?(?:Quarterly )?Period Ended\s*:?\s*([A-Z][a-z]+\s+\d{1,2},\s*\d{4})", header, re.I)
                    if not match or datetime.strptime(match[1], "%B %d, %Y").date().isoformat() != period:
                        continue
                body = excerpts(raw, topic == "delay")
                lines = [f"# {name}", filing_line(f), body or "근거 문단을 추출하지 못했습니다. 공시 원문을 확인하세요."]
                if topic == "document":
                    lines += [f"[첨부 {kind}]({url})" for kind,url in await sec.attachments(client, f)]
                return "\n\n".join(lines)
            return f"{name} · {cutoff}까지 요청에 해당하는 공시를 찾지 못했습니다."
    except sec.SecError as exc:
        return f"{exc.status} · {exc}"
