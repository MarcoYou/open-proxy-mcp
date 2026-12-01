"""Find issuer presentations in KIND and verified corporate IR archives."""
import calendar
from datetime import date, datetime, timedelta
import hashlib
import json
import re
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
import httpx

from open_proxy_mcp.clock import today_kst
from open_proxy_mcp.dart.as_of import get_as_of, publication_day
from open_proxy_mcp.dart.client import _check_web_response, get_dart_client
from .company import company_ambiguous_warning, company_not_found_warning, resolve_company_query
from .contracts import declare_weak_resolution
from .kind_pdf_page import original_page
from .value_up_attachments import kind_body

KIND = "https://kind.krx.co.kr/corpgeneral/irschedule.do"
LIBRARY = KIND + "?method=searchIRScheduleMain&gubun=iRMaterials"
# Only fetch links published on these archives, within the corresponding file host and path.
ARCHIVES = {
    "035720": ("카카오", "https://www.kakaocorp.com/ir/referenceRoom/earningsAnnouncement?lang=ko",
               "t1.kakaocdn.net", r"/kakaocorp/admin/ir/results-announcement/\d+\.pdf"),
    "005930": ("삼성전자", "https://www.samsung.com/sec/ir/financial-information/earnings-release/",
               "images.samsung.com", r"/kdp/ir/events/[\w./%-]+\.pdf"),
    "028260": ("삼성물산", "https://www.samsungcnt.com/ir/event-earnings/ir-event.do",
               "www.samsungcnt.com", r"/file/down\.do\?id=[\da-f-]{36}"),
    "005380": ("현대자동차", "https://www.hyundai.com/worldwide/ko/company/ir",
               "www.hyundai.com", r"/content/dam/hyundai/[\w./%-]+\.pdf"),
    "066570": ("LG전자", "https://www.lg.com/global/investor-relations/ir-events/",
               "www.lg.com", r"/content/dam/[\w./%-]+\.pdf"),
    "035420": ("NAVER", "https://www.navercorp.com/investment/earnings",
               "www.navercorp.com", r"/api/article/download/[\da-f-]{36}"),
}
ALIASES = {record[0].upper(): code for code, record in ARCHIVES.items()}
ALIASES.update({"네이버": "035420", "현대차": "005380", "엘지전자": "066570"})


def periods(title):
    # Examples in publisher file names include 2026년 3분기, 26Q3, 3Q26 and 2026_3Q.
    # Some PDF text layers put a line break inside the four-digit Korean year.
    title = re.sub(r"(?<!\d)2\s*0\s*(\d)\s*(\d)(?=\s*년)", r"20\1\2", title.upper())
    title = title.replace(chr(96), "'").replace("‘", "'")
    found = []
    for pattern, reverse in (
        (r"(?<!\d)((?:20)?\d{2})[년도 ._\-'’]*(?:Q([1-4])|([1-4])\s*(?:Q|분기))", False),
        (r"Q([1-4])\s+((?:20)?\d{2})(?!\d)", True),
        (r"(?<!\d)([1-4])Q[ ._\-'’]*((?:20)?\d{2})(?!\d)", True),
    ):
        for match in re.finditer(pattern, title):
            y, q = (match[2], match[1]) if reverse else (match[1], match[2] or match[3])
            value = 2000 + int(y) % 100, int(q)
            if value not in found:
                found.append(value)
    return found


def period(title):
    found = periods(title)
    return found[0] if len(found) == 1 else None


def cover_period_check(text, year, quarter):
    if not year:
        return "not_requested", ""
    found = periods(text)
    if not found:
        return "unverified", "표지 텍스트에서 대상 분기를 확인하지 못했습니다. 표지 이미지·본문을 대조하세요."
    if not any(y == year and (not quarter or quarter == q) for y, q in found):
        return "mismatch", "표지의 실적 기간이 요청과 다릅니다. 이 자료를 요청 기간의 근거로 인용하지 마세요."
    if len(found) > 1:
        return "multiple_periods", "표지에서 여러 분기가 읽혔습니다. 화면의 실제 제목을 확인하세요."
    return "matched", ""


def document(code, title, url, source, origin, event_date=""):
    doc_id = hashlib.sha256(f"{code}|{event_date}|{url}".encode()).hexdigest()[:24]
    fiscal = period(title)
    return dict(document_id=doc_id, title=title, url=url, source=source, listed_at=origin,
                event_date=event_date or None, fiscal_year=fiscal[0] if fiscal else None,
                quarter=fiscal[1] if fiscal else None)


async def official_bytes(client, url, limit):
    await client._throttle_web()
    async with client._http.stream("GET", url, follow_redirects=False, timeout=12) as r:
        r.raise_for_status()
        data = bytearray()
        async for chunk in r.aiter_bytes():
            if len(data) + len(chunk) > limit:
                raise ValueError("공식 IR 파일 용량 한도 초과")
            data.extend(chunk)
    return bytes(data)


def archive_entries(soup, code):
    if code == "035720":
        for row in soup.select("tr"):
            title = row.find("td")
            for anchor in row.select("a[href]"):
                if title and "실적보고서 PT" in anchor.get_text(" ", strip=True):
                    yield anchor["href"], title.get_text(strip=True), ""
        return
    if code == "005380":
        for item in soup.select(".announce-block-box"):
            title = item.select_one(".title")
            button = item.select_one("button.btn-download[onclick]")
            if not title or not button or "실적발표자료" not in title.get_text(strip=True).replace(" ", ""):
                continue
            match = re.fullmatch(r"fileDownload\('([^'\"]+)'\);?", button["onclick"].strip())
            if match:
                # The CMS serializes the posted path with JSON escapes. Only decode the literal.
                try:
                    path = json.loads('"' + match[1] + '"')
                except ValueError:
                    continue
                yield path, title.get_text(strip=True), ""
        return
    for a in soup.select("a[href]"):
        href = a["href"]
        if code == "066570":
            if a.get_text(strip=True) == "Download" and a.has_attr("download") and "earning" in href.lower():
                yield href, unquote(urlsplit(href).path.rsplit("/", 1)[-1]), ""
        elif code == "005930":
            if a.get_text(strip=True) == "Download PDF":
                yield href, unquote(urlsplit(href).path.rsplit("/", 1)[-1]), ""
        else:
            row = a.find_parent("li")
            if row and "실적발표" in row.get_text(" ", strip=True):
                event = row.find("small")
                yield href, row.get_text(" ", strip=True), event.get_text(strip=True) if event else ""


async def official_rows(client, code):
    name, archive, host, pattern = ARCHIVES[code]
    cache_key = "ir-archive:" + archive
    cached = client._doc_cache.get(cache_key)
    if cached is not None:
        return cached
    html = await official_bytes(client, archive, 4 * 1024**2)
    soup = BeautifulSoup(html, "html.parser")
    out = {}
    for href, title, day in archive_entries(soup, code):
        url = urljoin(archive, href)
        parts = urlsplit(url)
        path = parts.path + ("?" + parts.query if parts.query else "")
        if parts.scheme != "https" or parts.netloc != host or not re.fullmatch(pattern, path, re.I):
            continue
        if ".." in unquote(path) or parts.fragment:
            continue
        fiscal = period(title)
        if fiscal:
            title = f"{name} {fiscal[0]}년 {fiscal[1]}분기 실적발표"
            out[url] = document(code, title, url, "official", archive, day)
    if not out:
        raise ValueError("공식 IR 페이지에서 분기 발표자료를 식별하지 못했습니다.")
    rows = list(out.values())
    client._doc_cache.put(cache_key, rows, ttl_sec=300)
    return rows


async def kind_rows(client, code, start, end):
    cache_key = f"kind-ir-events:{code}:{start}:{end}"
    cached = client._doc_cache.get(cache_key)
    if cached is not None:
        return cached
    await client._throttle_kind()
    response = await client._http.post(KIND, timeout=15, follow_redirects=False, data={
        "method": "searchIRMaterialsSub", "repIsuSrtCd": "A" + code, "pageIndex": "1",
        "currentPageSize": "100", "fromDate": start, "toDate": end,
    })
    _check_web_response(response, "kind_ir_materials")
    response.raise_for_status()
    try:
        html = response.content.decode("utf-8")
    except UnicodeDecodeError:
        html = response.content.decode("cp949")
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.list")
    count = soup.select_one(".info em")
    if not table or "첨부" not in table.get("summary", "") or not count:
        raise ValueError("거래소 IR자료실의 목록을 읽지 못했습니다.")
    total = int(count.get_text(strip=True).replace(",", ""))
    seen = 0
    out = []
    for tr in table.select("tbody tr"):
        td = tr.find_all("td", recursive=False)
        if not total and len(td) == 1 and "조회된 결과" in td[0].get_text():
            continue
        if len(td) != 5:
            raise ValueError("거래소 행사 행 판독 실패")
        seen += 1
        day = td[2].get_text(strip=True)
        issuer = td[1].find("a")
        expected = f"companysummary_open('{code[:5]}')"
        if not issuer or expected not in issuer.get("onclick", "") or not start <= day <= end:
            raise ValueError("거래소의 회사 또는 행사일이 요청과 일치하지 않습니다.")
        for a in td[4].select("a[download][href]"):
            path = a["href"]
            if not re.fullmatch(r"/external/dst/irReference/\d+/[^/\\?#\x00-\x1f]+\.pdf", unquote(path), re.I):
                continue
            title = a["download"] or a.get_text(strip=True)
            url = str(httpx.URL(urljoin(KIND, path)))
            out.append(document(code, title, url, "kind", LIBRARY, day))
    if seen != min(100, total):
        raise ValueError("거래소 행사 건수와 읽은 행이 일치하지 않습니다.")
    client._doc_cache.put(cache_key, (out, total), ttl_sec=300)
    return out, total


def window(year, quarter, start, end):
    today = today_kst()
    if quarter and not year or not 0 <= quarter <= 4 or year and not 1900 <= year <= today.year:
        raise ValueError("자료의 사업연도와 분기(1~4)를 확인하세요.")
    if bool(start) != bool(end):
        raise ValueError("행사일 범위는 시작일과 종료일을 함께 입력하세요.")
    if start:
        if not publication_day(start) or not publication_day(end):
            raise ValueError("행사일 형식을 확인하세요.")
        first, last = [datetime.strptime(publication_day(d), "%Y%m%d").date() for d in (start, end)]
    elif year:
        month = (quarter or 4) * 3
        close = date(year, month, calendar.monthrange(year, month)[1])
        first = close if quarter else date(year, 1, 1)
        last = close + timedelta(days=120)
    else:
        first, last = today - timedelta(days=120), today
    if first > last or (last - first).days > 500:
        raise ValueError("행사일 범위를 확인하세요(최대 500일).")
    return first.isoformat(), min(last, today).isoformat()


async def notice_links(client, code, name, start, end):
    rows = await client.kind_search_disclosures(stock_code=code, corp_name=name,
        from_date=start, to_date=end, disclosure_type_code="")
    notice = next((r for r in rows if "기업설명회" in r["report_name"] or "결산실적공시예고" in r["report_name"].replace(" ", "")), None)
    if not notice:
        return []
    data = await kind_body(client, notice["acptno"])
    soup = BeautifulSoup(data["html"], "html.parser")
    result = []
    for row in soup.select("tr"):
        text = row.get_text(" ", strip=True)
        if not any(label in text for label in ("웹페이지", "게재장소", "홈페이지", "홈 페이지")):
            continue
        links = [a["href"] for a in row.select("a[href]")] + re.findall(r"(?:https?://|www\.)[^\s<>\u3000가-힣]+", text)
        for link in links:
            link = link.rstrip(".,);]")
            if link.startswith("www."):
                link = "https://" + link
            parts = urlsplit(link)
            if parts.scheme in ("http", "https") and parts.hostname and "." in parts.hostname and not parts.username:
                if link not in result:
                    result.append(link)
    return [{"filing": data["url"], "title": notice["report_name"], "date": notice["disclosure_date"],
             "publisher_links": result[:8]}]


async def ir_query(company, year, quarter, start_date, end_date, source, doc_id, page, read_mode="auto"):
    result = {"status": "invalid", "company": company, "documents": [], "notices": [], "warnings": []}
    if read_mode not in {"auto", "index", "table_image"}:
        return dict(result, message="IR 판독 방식으로 자동 판독, 쪽 목록, 표 이미지 재확인 중 하나를 선택하세요.")
    if get_as_of():
        return dict(result, status="unavailable", message="현재 자료실은 과거 판단 기준시각의 게시 상태를 확인할 수 없습니다.")
    if not company.strip() or source not in {"auto", "kind", "official"} or page < 1:
        return dict(result, message="회사, 자료 출처(auto/kind/official), 1부터 시작하는 쪽 번호를 확인하세요.")
    try:
        start, end = window(year, quarter, start_date, end_date)
    except ValueError as exc:
        return dict(result, message=str(exc))
    code = ALIASES.get(company.strip().upper(), company.strip().upper())
    name = ARCHIVES[code][0] if code in ARCHIVES else ""
    if not re.fullmatch(r"[0-9][0-9A-Z]{5}", code):
        resolution = await resolve_company_query(company)
        if resolution.status == "ambiguous":
            return dict(result, status="ambiguous", message=company_ambiguous_warning(company, resolution.candidates))
        if not resolution.selected or not resolution.selected.get("stock_code"):
            return dict(result, status="not_found", message=company_not_found_warning(company, listed_only=True))
        declare_weak_resolution(result)
        code, name = resolution.selected["stock_code"], resolution.selected["corp_name"]
    result.update(stock_code=code, event_from=start, event_to=end)
    client = get_dart_client()
    rows = []
    failures = []
    if source != "official" and start <= end:
        try:
            found, total = await kind_rows(client, code, start, end)
            rows.extend(found)
            if total > 100:
                result["warnings"].append(f"거래소 행사 {total}건 중 최신 100건을 확인했습니다. 기간을 좁힐 수 있습니다.")
        except (ValueError, httpx.HTTPError):
            failures.append("거래소 IR자료실 조회 실패")
    if source != "kind" and code in ARCHIVES:
        try:
            rows.extend(await official_rows(client, code))
        except (ValueError, httpx.HTTPError):
            failures.append("회사 공식 IR자료실 조회 실패")
    for row in rows:
        if year and row["fiscal_year"] and row["fiscal_year"] != year:
            continue
        if quarter and row["quarter"] and row["quarter"] != quarter:
            continue
        if start_date and (not row["event_date"] or not start <= row["event_date"] <= end):
            continue
        result["documents"].append(row)
    docs = result["documents"]
    docs.sort(key=lambda r: (r["fiscal_year"] or 0, r["quarter"] or 0, r["event_date"] or ""), reverse=True)
    result["official_archive"] = ARCHIVES[code][1] if code in ARCHIVES else None
    if not docs and source != "kind" and start <= end:
        try:
            result["notices"] = await notice_links(client, code, name, start, end)
        except (ValueError, httpx.HTTPError):
            failures.append("IR 공시의 게재처 조회 실패")
    result["warnings"].extend(failures)
    result["status"] = "partial" if failures else ("ok" if docs else "not_found")
    result["message"] = "행사일과 자료 대상 분기는 별개입니다. 분기 미상의 후보는 표지를 열어 확인하고, 답변에 원문 쪽을 인용하세요." if docs else "확인한 자료실에서 요청과 일치하는 PDF를 찾지 못했습니다."
    if not docs and result["notices"] and not failures:
        result.update(status="notice_only", message="IR 공시를 확인했습니다. 해당 행사의 발표 PDF는 아직 확인하지 못했습니다.")
    if not doc_id:
        return result
    item = next((r for r in docs if r["document_id"] == doc_id), None)
    if not item:
        return dict(result, status="unavailable", message="같은 회사와 조회 조건에서 자료번호를 확인할 수 없습니다.")
    kwargs = {"fetch": official_bytes} if item["source"] == "official" else {}
    fiscal_year = year or item["fiscal_year"]
    fiscal_quarter = quarter or item["quarter"]
    return await original_page(client, item, page, item["listed_at"], result["warnings"],
                               {"document": item, "stock_code": code},
                               read_mode=read_mode, check_cover=lambda text: cover_period_check(text, fiscal_year, fiscal_quarter), **kwargs)


def render_list(result, *, latest_only=False):
    lines = []
    rows = result["documents"]
    prefix = "##" if latest_only else "-"
    for row in (rows[:1] if latest_only else rows):
        publisher = "거래소" if row["source"] == "kind" else "회사 공식 IR"
        fiscal = f"{row['fiscal_year']}년 {row['quarter']}분기" if row["quarter"] else "분기 미확인"
        event = f" · 행사 {row['event_date']}" if row["event_date"] else ""
        lines.append(f"{prefix} [원본 PDF 열기]({row['url']}) · {row['title']} · {publisher}{event} · {fiscal} · 자료번호 {row['document_id']}")
    if not rows or not latest_only:
        lines.append(result["message"])
    lines.extend(result["warnings"])
    for row in result["notices"]:
        lines.append(f"- 게시처 참고(요청 자료와의 일치 미확인) · [{row['title']}]({row['filing']}) · " + " · ".join(row["publisher_links"]))
    return "\n".join(lines)
