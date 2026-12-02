"""Discover voluntary resignations and match the named appointment in the original filing."""
import asyncio
import re
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
import httpx

from open_proxy_mcp.clock import today_kst
from open_proxy_mcp.dart.as_of import clamp_end_de
from open_proxy_mcp.dart.client import DartClientError, get_dart_client, throttle_web_request


def search_rows(html):
    soup = BeautifulSoup(html, "lxml")
    count = soup.select_one("#totalCnt")
    if not count:
        raise ValueError("DART 본문검색의 결과 건수를 확인할 수 없습니다.")
    filings = {}
    for tr in soup.select("tr"):
        link, company = tr.select_one("a.second[href]"), tr.select_one("a.company")
        if not link or not company or "중도퇴임에관한신고" not in "".join(link.stripped_strings).replace(" ", ""):
            continue
        receipt = parse_qs(urlsplit(link["href"]).query).get("rcpNo", [""])[0]
        if re.fullmatch(r"[0-9]{14}", receipt):
            filings[receipt] = company.get_text(strip=True)
    return int(count["value"].replace(",", "")), filings


def match_rows(xml, company, receipt):
    soup = BeautifulSoup(xml, "xml")
    elected, resigned = {}, []
    for tr in soup.find_all("TR"):
        fields = {(c.get("ACODE") or c.get("AUNIT")): c.get_text(" ", strip=True) for c in tr.find_all(["TE", "TU"], recursive=False)}
        for prefix in ("ELC", "DSM"):
            name = fields.get(prefix + "_NM", "")
            birth = re.sub(r"\D", "", fields.get(prefix + "_BTH", ""))
            if not name or len(birth) != 6:
                continue
            if prefix == "ELC":
                elected[name, birth] = fields
            else:
                resigned.append((name, birth, fields))
    cases = []
    for name, birth, row in resigned:
        appointment = elected.get((name, birth), {})
        reason = row.get("DSM_RSN", "")
        compact = re.sub(r"\s+", "", reason)
        if not ("자진사임" in row.get("DSM_GBN", "") and "감사위원" in compact and "분리선출" in compact):
            continue
        if re.search(r"분리선출(?:과|에|이|을|대상)?(?:무관|해당하지|아닌|하지않|되지않|철회|취소|부결)", compact):
            continue
        prior_office = re.search(r"(?:현재|기존|종전)(?:의)?감사위원(?:회위원)?(?:인|으로|이었던|이던)", compact)
        stage = "종전 감사위원 명시 · 동일인 선임" if prior_office else "동일인 선임 · 종전 직위 확인 필요"
        end = re.sub(r"\D", "", row.get("TRM_END_DT", ""))
        start = re.sub(r"\D", "", appointment.get("TRM_BGN_DT", ""))
        if not re.fullmatch(r"\d{8}", end) or not re.fullmatch(r"\d{8}", start) or start < end:
            continue
        cases.append({"company": company, "candidate": name, "meeting": appointment["TRM_BGN_DT"],
                      "stage": stage, "evidence": [
                          {"label": "사임 사유", "receipt": receipt, "quote": f"{name} · {row['TRM_END_DT']} 자진사임 · {reason}"},
                          {"label": "선임 내역", "receipt": receipt, "quote": f"{name} · {appointment['TRM_BGN_DT']} · {appointment.get('ELC_GBN', '')} · 공시 양쪽 표의 성명과 생년월 일치"}]})
    return cases


async def search_audit_reelections(year, page):
    today = today_kst()
    year = year or today.year
    if not 2015 <= year <= today.year or not 1 <= page <= 100:
        raise ValueError("조회 연도와 결과 페이지를 확인해 주세요.")
    end = clamp_end_de(min(today.strftime("%Y%m%d"), f"{year}1231"))
    if end < f"{year}0101":
        raise ValueError("조회 연도가 기준일 이후입니다.")
    params = dict(keyword="분리선출", reportName="중도퇴임에관한신고", currentPage=page, maxResults=10,
                  startDate=f"{year}0101", endDate=end, sort="DATE", sortType="desc", dspType="E", docType="N")
    async with httpx.AsyncClient(timeout=12) as http:
        await throttle_web_request("audit_reelection_search")
        result = await http.get("https://dart.fss.or.kr/dsab007/search.ax", params=params)
        result.raise_for_status()
    total, filings = search_rows(result.text)
    dart = get_dart_client()
    gate = asyncio.Semaphore(3)

    async def inspect(receipt, company):
        async with gate:
            try:
                doc = await dart.get_document_cached(receipt)
            except (DartClientError, httpx.HTTPError, TimeoutError):
                return None
        if not doc or not doc.get("html"):
            return None
        return match_rows(doc["html"], company, receipt)

    results = await asyncio.gather(*(inspect(r, c) for r, c in filings.items() if r[:8] <= end))
    cases = [case for matches in results if matches for case in matches]
    checked = sum(matches is not None for matches in results)
    coverage = (f"DART 본문검색 {total}건 중 {page}쪽 · 신고서 원문 {checked}건 대조 · "
                f"동일인 연결 {len(cases)}건 · 원문 미확인 {len(results) - checked}건")
    return {"kind": "audit_reelection", "as_of": end, "company_count": len(set(filings.values())),
            "coverage": coverage, "cases": cases, "date_label": "새 임기 시작일",
            "scope_note": "사임 사유에 감사위원 분리선출이 명시되고 같은 신고서에서 재선임된 사례입니다. 종전 감사위원 재직 및 종전 임기 만료일은 별도 공시 대조가 필요합니다."}
