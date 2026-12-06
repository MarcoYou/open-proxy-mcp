"""US public filing lookup and published earnings evidence."""
import asyncio
import re
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from open_proxy_mcp.services import sec_current_reports as reports
from open_proxy_mcp.services import sec_edgar as sec
from open_proxy_mcp.services.sec_financials import REPORT, TERM, quarters
from open_proxy_mcp.services.sec_sections import passage
from open_proxy_mcp.services.sec_note_search import indexed_passages
from open_proxy_mcp.services.sec_analysis import management, ownership
from open_proxy_mcp.services.sec_capital_returns import capital_returns


def filing_line(f):
    event = f" · 공시 대상일 {f['period']}" if f.get("period") and f["form"].removesuffix("/A") in reports.CURRENT else ""
    items = f" · Item {f['items']}" if f.get("items") else ""
    return f"{f['filed']}{event}{items} · [{f['form']} 원문]({f['url']}) · [제출 문서·첨부]({f['index']}) · {f['accession']}"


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
    links = {}
    lines = [f"# {name} · {end} 종료 분기", "| 항목 | 금액 | 통화 | 출처 · 제출일 |",
             "|---|---:|---|---|"]
    for row in rows:
        if row["date"] != end:
            continue
        for key, label in TERM.items():
            ref = row["evidence"].get(key)
            if ref:
                if ref.get("nine_month_url"):
                    lines.append(f"| {label} | {row[key]:,} | {row['currency']} | "
                                 f"[연간 {ref['annual_value']:,}]({ref['url']}) − "
                                 f"[9개월 누적 {ref['nine_month_value']:,}]({ref['nine_month_url']}) |")
                    continue
                links.setdefault(ref["url"], ref["form"])
                lines.append(f"| {label} | {row[key]:,} | {row['currency']} | [{ref['source']} · {ref['form']} · {ref['filed']}]({ref['url']}) |")
    lines.extend(f"\n[{form} · {end} 종료 분기 원문 표 바로 열기]({url})" for url, form in links.items())
    return "\n".join(lines)


async def us_filings(company: str, topic: Literal["recent", "current", "delay", "earnings", "document", "section", "analysis"] = "recent",
                     period_end: str = "", as_of: str = "", accession: str = "",
                     section: str = "", subsection: str = "", footnote: str = "",
                     form: str = "", offset: int = 0,
                     analysis: Literal["management", "ownership", "both", "capital_returns"] = "management", holder: str = "",
                     keyword: str = "", exhibit: str = "") -> str:
    """미국 회사의 SEC 공시·첨부·원문을 찾는다. 제출 지연 이유/감사 이슈는 delay, '그 실적 숫자 어디서 나왔어?'는 earnings.
    답변에는 원문 표 바로 열기 링크의 # 위치까지 그대로 전달한다. 이전 답의 회사·실제 결산일(period_end) 또는 공시번호(accession)를 이어받는다. 단순 실적·시세 추이는 us_market.
    위험요인·MD&A·재무제표 주석은 section. section에 원문 제목이나 'Part I Item 2', 'Note 2', subsection에 하위 제목,
    주석 번호를 모르면 topic=section, keyword에 주제(고객 선급금, 보증, 사모 배정)나 상대방 영문명을 준다. 공시 본문·표·전자공시 태그를 함께 검색한다. 투자설명서 배정은 form=424B4. footnote에 해당 범위 안의 표 각주 번호를 준다. 빈 제목은 목차, offset은 같은 절의 이어 읽기. 연차 10-K, 분기 10-Q.
    analysis는 경영진의 전망·실적 설명 비교(management, subsection으로 범위 지정), 위임장 지분 변화(ownership, holder는 주주명), 또는 both. 배당·자사주 매입·종류주 권리는 capital_returns.
    수시공시는 current(8-K·6-K). 내부자 거래·보유는 form=4·3·5, 매각 예정 신고는 144, 대량보유·목적 변경은 form=13G 또는 13D, 정정만 볼 때 /A. recent는 양식별 목록, document는 회사와 양식으로 최신 원문 또는 공시번호로 특정한 원문을 읽는다. 계약서·실적발표는 exhibit에 EX-10.1·EX-99.1 또는 첨부 파일명.
    날짜는 YYYY-MM-DD 또는 YYYYMMDD. recent는 최근 주요 공시, document는 지정한 공시 본문·첨부.
    """
    try:
        today = datetime.now(ZoneInfo("America/New_York")).date()
        cutoff = min(sec.iso_day(as_of) or today.isoformat(), today.isoformat())
        period = sec.iso_day(period_end)
        if period > cutoff or (accession and not sec.ACCESSION.fullmatch(accession)):
            raise sec.SecError("invalid", "분기 종료일·조회 기준일·공시번호를 확인하세요.")
        form = reports.form_name(form)
        if offset < 0:
            raise sec.SecError("invalid", "offset은 0 이상이어야 합니다.")
        if exhibit and (not (form or accession) or topic not in ("recent", "document", "section")):
            raise sec.SecError("invalid", "첨부를 열 때는 회사와 공시번호 또는 양식을 지정하세요.")
        if exhibit:
            topic = "document"
        if keyword and topic == "recent":
            topic = "section"
        if keyword and (topic not in ("section", "document") or footnote):
            raise sec.SecError("invalid", "문단 검색은 section 또는 document에서 쓰고, 표 각주는 검색 결과의 절을 지정해 따로 읽으세요.")
        async with sec.sec_client() as client:
            cik = await sec.issuer(client, company)
            earliest = period or None
            if topic == "analysis":
                compare_end = date.fromisoformat(period or cutoff)
                earliest = (compare_end - timedelta(days=min(900, compare_end.toordinal()-1))).isoformat()
            filters = {}
            if form and not accession and not period and topic in {"recent", "current", "document", "section"}:
                filters = {"form_filter": lambda kind: reports.matches_form(kind, form),
                           "count": offset + 11 if topic in {"recent", "current"} else 1}
            name, filings = await sec.submissions(client, cik, cutoff, accession=accession, earliest=earliest, **filters)
            if topic == "analysis":
                parts = [f"# {name} · {cutoff}까지 공개된 공시 기준"]
                if analysis == "capital_returns":
                    parts.append(await capital_returns(client, filings, period, form, accession))
                if analysis in ("management", "both"):
                    parts.append(await management(client, filings, period, form, subsection, accession))
                if analysis in ("ownership", "both"):
                    parts.append(await ownership(client, filings, holder, accession if analysis == "ownership" else "", period))
                return "\n\n".join(parts)
            chosen = [f for f in filings if not accession or f["accession"] == accession]
            if form:
                chosen = [f for f in chosen if reports.matches_form(f["form"], form)]
            if period and topic != "delay":
                chosen = [f for f in chosen if f["period"] == period]
            if exhibit and chosen:
                filing = chosen[0]
                exhibits = await sec.attachments(client, filing, all_exhibits=True)
                matches = [(kind, url) for kind, url in exhibits
                           if exhibit.upper() == kind.upper() or exhibit == url.rsplit("/", 1)[-1]]
                if len(matches) != 1:
                    links = [f"[{kind} · {url.rsplit('/', 1)[-1]}]({url})" for kind, url in exhibits]
                    return filing_line(filing) + "\n\n첨부를 특정할 수 없습니다.\n" + "\n".join(links)
                kind, url = matches[0]
                heading = f"# {name}\n{filing_line(filing)}\n[{kind} 원문]({url})\n\n"
                if url.lower().endswith(".pdf"):
                    return heading
                raw = await sec.read(client, url)
                if keyword:
                    return heading + await asyncio.to_thread(indexed_passages, raw, {**filing, "url": url}, keyword, section, subsection, offset)
                return heading + reports.page(reports.html_text(raw), offset)
            if chosen and chosen[0].get("xml_url") and topic in {"document", "section"} and (form or accession):
                filing = chosen[0]
                raw = await sec.read(client, filing["xml_url"])
                body = reports.xml_text(raw, keyword or subsection, section)
                return f"# {name}\n{filing_line(filing)}\n[제출 XML]({filing['xml_url']})\n\n" + reports.page(body, offset)
            if topic == "section" or (topic == "document" and (section or subsection or footnote or keyword)):
                allowed = {form} if form else {"10-Q", "10-K", "20-F", "40-F"}
                docs = [f for f in chosen if (accession or form or f["form"].removesuffix("/A") in allowed)
                        and (not period or f["period"] == period)]
                if not docs:
                    return f"{name} · {cutoff}까지 지정한 결산일·양식의 공시가 없습니다."
                filing = docs[0]
                if filing["url"] == filing["index"]:
                    return f"{filing_line(filing)} · 이 공시의 HTML 본문을 식별하지 못했습니다."
                body = await sec.read(client, filing["url"])
                if keyword:
                    return f"# {name}\n\n" + await asyncio.to_thread(
                        indexed_passages, body, filing, keyword, section, subsection, offset)
                return f"# {name}\n\n" + await asyncio.to_thread(
                    passage, body, filing, section, subsection, footnote, offset, search_missing=indexed_passages)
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
            if topic in ("recent", "current") and (not accession or topic == "current"):
                defaults = reports.CURRENT if topic == "current" else (reports.CURRENT | {"10-Q", "10-K", "20-F", "40-F", "NT 10-Q", "NT 10-K", "NT 20-F"})
                if not form or topic == "current":
                    chosen = [f for f in chosen if f["form"].removesuffix("/A") in defaults]
                lines = [filing_line(f) for f in chosen[offset:offset+10]]
                if len(chosen) > offset + 10:
                    lines.append(f"다음 목록 · offset={offset + 10}")
                return f"# {name} · {cutoff}까지 공시 목록\n" + ("\n".join(lines) or "해당 공시 없음")
            if topic == "document" and not (accession or form):
                return "열려는 공시의 양식이나 공시번호를 지정하세요. recent에서 회사의 공시 목록을 확인할 수 있습니다."
            for f in chosen[:5]:
                if f["url"] == f["index"]:
                    return filing_line(f) + " · 제출 목록에서 본문 원문을 특정하지 못했습니다."
                raw = await sec.read(client, f["url"])
                soup = BeautifulSoup(raw, "lxml")
                if topic == "delay" and period:
                    header = soup.get_text(" ",strip=True)
                    match = re.search(r"For (?:the )?(?:Quarterly )?Period Ended\s*:?\s*([A-Z][a-z]+\s+\d{1,2},\s*\d{4})", header, re.I)
                    if not match or datetime.strptime(match[1], "%B %d, %Y").date().isoformat() != period:
                        continue
                body = (reports.page(reports.html_text(raw), offset) if topic == "document"
                        else excerpts(raw, topic == "delay"))
                lines = [f"# {name}", filing_line(f), body or "근거 문단을 추출하지 못했습니다. 공시 원문을 확인하세요."]
                if topic == "document":
                    lines += [f"[첨부 {kind}]({url})" for kind,url in await sec.attachments(client, f, all_exhibits=True)]
                return "\n\n".join(lines)
            return f"{name} · {cutoff}까지 요청에 해당하는 공시를 찾지 못했습니다."
    except sec.SecError as exc:
        return f"{exc.status} · {exc}"
