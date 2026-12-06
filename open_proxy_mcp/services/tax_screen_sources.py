"""Live public source documents used for screening. Each source fails independently."""
from __future__ import annotations

import asyncio
from datetime import datetime
from calendar import monthrange
from decimal import Decimal, InvalidOperation
import re
import time
from weakref import WeakKeyDictionary
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

from open_proxy_mcp.dart.client import get_dart_client, throttle_web_request
from .kind_value_up_rosters import roster

KIND = "https://kind.krx.co.kr/valueup/invstindicsectors.do?method=valueupInvstIndicRankIndMain"
ROSTER = "https://kind.krx.co.kr/valueup/lowpbr.do?method=valueupLowpbrMain"
ADMIN = "https://kind.krx.co.kr/investwarn/adminissue.do?method=searchAdminIssueList"
BILL = "https://likms.assembly.go.kr/bill/billDetail.do?billId=PRC_268145733FEB442382832A44369A39"
STATUTE = "https://www.law.go.kr/법령/상속세및증여세법/제63조"
DECREE = "https://www.law.go.kr/법령/상속세및증여세법시행령"
MARKETS = {"KOSPI": "STK", "KOSDAQ": "KSQ"}
KR = ZoneInfo("Asia/Seoul")
# Only success is cached. Keys represent public source datasets, never users or search terms.
_cache = {}
_locks = WeakKeyDictionary()


async def source(key, loader, ttl=3600):
    locks = _locks.setdefault(asyncio.get_running_loop(), {})
    async with locks.setdefault(key, asyncio.Lock()):
        now = time.monotonic()
        if key not in _cache or _cache[key][0] <= now:
            value = await loader()
            _cache[key] = (time.monotonic() + ttl, value)
        return _cache[key][1]


def _table(html, marker, page, size):
    soup = BeautifulSoup(html, "lxml")
    table = soup.select_one("table.list")
    count = soup.select_one(".info em")
    if table is None or not count or not re.fullmatch(r"[0-9,]+", count.get_text(strip=True)):
        raise ValueError("KIND 건수 또는 표 누락")
    if marker not in str(table.get("summary", "")):
        raise ValueError("KIND 표 구조 변경")
    total = int(count.get_text(strip=True).replace(",", ""))
    rows = [tr.find_all("td", recursive=False) for tr in table.select("tbody tr")]
    if total == 0 and len(rows) == 1 and "조회된" in rows[0][0].get_text():
        rows = []
    if len(rows) != min(size, max(0, total - (page - 1) * size)):
        raise ValueError("KIND 원본과 페이지 행 수 불일치")
    return total, rows


def parse_indicators(html, market, page, size):
    # The table summary always says PER even on the PBR tab. Its actual column titles are dynamic.
    if not re.search(r"fn_InitTitle\('\s*순위,종목코드,종목명,[^']*?,PBR,PBR</br>산출시점,", html):
        raise ValueError("KIND PBR 및 산출시점 열 미확인")
    total, cells = _table(html, "종목코드,종목명", page, size)
    rows = []
    for n, line in enumerate(cells, 1 + (page - 1) * size):
        fields = [td.get_text(" ", strip=True) for td in line]
        if len(fields) != 13 or fields[0] != str(n) or not re.fullmatch(r"[0-9A-Z]{6}", fields[1]):
            raise ValueError("KIND 종목 식별 또는 페이지 순서 오류")
        val = None
        if fields[5] not in {"자료없음", "산출불가", "-", ""}:
            try:
                val = Decimal(fields[5].replace(",", ""))
            except InvalidOperation as exc:
                raise ValueError("KIND PBR 수치 형식 변경") from exc
            if not val.is_finite() or val < 0 or not re.fullmatch(r"\d{4}-(?:0[1-9]|1[012])", fields[6]):
                raise ValueError("KIND PBR 또는 관측월 오류")
        rows.append(dict(ticker=fields[1], company=fields[2], market=market,
                         pbr=float(val) if val is not None else None, pbr_month=fields[6], raw_pbr=fields[5]))
    return total, rows


async def market_rows(market):
    client = get_dart_client()
    result = []
    total = None
    page = 1
    while total is None or len(result) < total:
        html = await client.kind_value_up_roster_page("invstindicsectors", "valueupInvstIndicRankInd", {
            "invstIndicTpCd": "2", "orderMode": "5", "orderStat": "D", "locale": "ko_KR",
            "mktId": MARKETS[market], "pageIndex": str(page), "currentPageSize": "3000"})
        count, rows = await asyncio.to_thread(parse_indicators, html, market, page, 3000)
        if total is not None and count != total:
            raise ValueError("조회 중 KIND 모집단 변경")
        total = count
        result.extend(rows)
        page += 1
    if len({row["ticker"] for row in result}) != len(result):
        raise ValueError("KIND 종목코드 중복")
    return result


async def designations(market):
    part = await roster("low_pbr_list", "", 0, "", "", market, 1, 3000)
    if part["status"] != "ok" or part["next_page"]:
        raise ValueError("KIND 지정 목록 불완전")
    rows = part["rows"]
    ids = {row.get("kind_issuer_id") for row in rows}
    by_name = {row["company"]: row for row in rows}
    if None in ids or len(ids) != len(rows) or len(by_name) != len(rows):
        raise ValueError("KIND 지정 명단의 회사 식별번호를 대조할 수 없습니다.")
    return by_name


async def distress():
    html = await get_dart_client().kind_admin_issue_page(1, 3000)
    count, rows = await asyncio.to_thread(_table, html, "지정사유", 1, 3000)
    if count > 3000:
        raise ValueError("KIND 관리종목 목록 불완전")
    result = {}
    for line in rows:
        if len(line) != 3:
            raise ValueError("KIND 관리종목 열 변경")
        name, day, reason = (td.get_text(" ", strip=True) for td in line)
        if re.search(r"자본잠식|회생절차|파산", reason):
            result[name] = {"reason": reason, "date": day, "url": ADMIN}
    return result


async def legal_source(url):
    await throttle_web_request("tax_law_source")
    async with httpx.AsyncClient(follow_redirects=True, timeout=10) as client:
        page = await client.get(url)
        page.raise_for_status()
    soup = BeautifulSoup(page.content, "lxml")
    if url == BILL:
        heading = soup.select_one("h3.detailh3")
        if not heading or "[2223416]" not in heading.get_text():
            raise ValueError("의안 식별 실패")
        label = soup.find("strong", string="의결결과")
        result = label.find_next_sibling("div") if label else None
        date_label = soup.find("strong", string="의결일자")
        day = date_label.find_next_sibling("div") if date_label else None
        version = f"{day.get_text(strip=True)} {result.get_text(strip=True)}" if day and result else ""
    else:
        label = soup.select_one("p.subTit")
        version = label.get_text(" ", strip=True) if label else ""
        name = "상속세 및 증여세법" + (" 시행령" if url == DECREE else "")
        if not soup.title or name not in soup.title.get_text() or "시행" not in version:
            raise ValueError("법령 버전 식별 실패")
    if not version:
        raise ValueError("원문 버전 누락")
    return {"url": url, "version": version, "checked_at": datetime.now(KR).isoformat(timespec="seconds")}


async def plans(today):
    """Published plans and progress reports in the past three calendar years; retain their provenance."""
    client = get_dart_client()
    page, total, seen = 1, None, 0
    evidence = {}
    year = today.year - 3
    start = today.replace(year=year, day=min(today.day, monthrange(year, today.month)[1]))
    while total is None or seen < total:
        raw = await client.kind_value_up_roster_page("disclsstat", "valueupDisclsStat", {
            "fromDate": str(start),
            "toDate": str(today), "pageIndex": str(page), "currentPageSize": "3000", "locale": "ko_KR"})
        count, rows = await asyncio.to_thread(_table, raw, "공시제목", page, 3000)
        if total is not None and count != total:
            raise ValueError("조회 중 밸류업 공시 건수 변경")
        total = count
        for idx, line in enumerate(rows):
            if len(line) != 4 or line[0].get_text(strip=True) != str(total-seen-idx):
                raise ValueError("밸류업 공시 순서 미확인")
            name, link = line[2].select_one("a"), line[3].select_one("a")
            if not name or not link:
                raise ValueError("밸류업 공시 식별 실패")
            title = link.get_text(strip=True)
            if "기업가치제고계획" not in title.replace(" ", "") or any(w in title for w in ("예고","고배당기업","영문","취소","철회")):
                continue
            match = re.search(r"openDisclsViewer\('(\d{14})'", link.get("onclick", ""))
            if not match:
                raise ValueError("밸류업 원문 링크 누락")
            issuer = re.search(r"companysummary_open\('([0-9A-Z]{5})'\)", name.get("onclick", ""))
            evidence.setdefault(name.get_text(strip=True), dict(kind_issuer_id=issuer[1] if issuer else None, title=title, date=line[1].get_text(strip=True)[:10],
                url="https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno=" + match[1]))
        seen += len(rows)
        page += 1
    return evidence
