"""Official KIND low-PBR designations and self-reported high-dividend issuers."""
import asyncio
from datetime import datetime
import re
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from open_proxy_mcp.dart.as_of import get_strict_as_of, publication_day
from open_proxy_mcp.dart.client import get_dart_client

_LISTS = {
    "low_pbr_list": ("lowpbr", "valueupLowpbr", "저PBR기업", "회사명,공표일자,PBR,GICS업종,PBR기준일,결산월"),
    "high_dividend_list": ("dividend", "valueupHighDividend", "고배당기업", "회사명,공시제목,사업연도,결산월,배당성향(%),이익배당금증가율(%)"),
}
_MARKETS = {"": "", "전체": "", "KOSPI": "1", "KOSDAQ": "2", "코스피": "1", "유가증권": "1", "코스닥": "2"}
_BATCH = 3000  # KIND's own download form requests up to 3000 rows per page.


def _parse(html, scope, page, size=_BATCH):
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.list")
    info = soup.select_one(".info em")
    count = info.get_text(strip=True).replace(",", "") if info else ""
    if (not count.isdecimal() or table is None or
            table.get("summary", "").replace(" ", "") != "번호," + _LISTS[scope][3]):
        raise ValueError("KIND 원본에서 명단 열이나 전체 건수를 확인할 수 없습니다.")
    total = int(count)
    expected = min(size, max(0, total - (page - 1) * size))
    # KIND may send the last real page when the requested offset is past the total.
    if total and not expected:
        return total, []
    rows = []
    for tr in table.select("tbody tr"):
        cells = tr.find_all("td", recursive=False)
        if not expected and len(cells) == 1 and "조회된 결과" in cells[0].get_text():
            continue
        if len(cells) != 7 or not cells[1].a or not cells[1].img:
            raise ValueError("KIND 원본의 기업 행을 판독할 수 없습니다.")
        fields = [td.get_text(" ", strip=True) for td in cells]
        if fields[0] != str((page - 1) * size + len(rows) + 1):
            raise ValueError("KIND 명단의 페이지 순서를 확인할 수 없습니다.")
        row = {"company": fields[1], "market": cells[1].img.get("alt")}
        if scope == "low_pbr_list":
            identifier = re.search(r"companysummary_open\('([0-9A-Z]{5})'\)", cells[1].a.get("onclick", ""))
            if identifier:
                row["kind_issuer_id"] = identifier[1]
            row.update(published_on=fields[2], pbr=fields[3], gics_sector=fields[4],
                       pbr_as_of=fields[5], closing_month=fields[6])
        else:
            link = cells[2].find("a")
            receipt = re.search(r"openDisclsViewer\('(\d{14})'", link.get("onclick", "")) if link else None
            if not receipt:
                raise ValueError("KIND 원본의 고배당기업 근거 공시를 확인할 수 없습니다.")
            row.update(kind_acptno=receipt[1], title=fields[2], fiscal_year=fields[3], closing_month=fields[4],
                       payout_ratio_pct=fields[5], dividend_growth_pct=fields[6],
                       filing_url="https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno=" + receipt[1])
        rows.append(row)
    if len(rows) != expected:
        raise ValueError("KIND 원본 건수와 읽은 기업 행 수가 일치하지 않습니다.")
    return total, rows


async def roster(scope, company, year, start_date, end_date, market, page, page_size):
    path, method, title, _ = _LISTS[scope]
    result = {"scope": scope, "title": title, "source": f"https://kind.krx.co.kr/valueup/{path}.do?method={method}Main"}
    market = market.strip().upper()
    start, end = publication_day(start_date), publication_day(end_date)
    low = scope == "low_pbr_list"
    if get_strict_as_of():
        return dict(result, status="unavailable", message="KIND는 현재 보이는 명단을 제공합니다. 과거 판단 기준시각의 등재 상태를 확정할 수 없습니다.")
    if market not in _MARKETS or page < 1 or not 1 <= page_size <= _BATCH or year and not 1900 <= year <= 9999:
        return dict(result, status="invalid", message="시장(KOSPI/KOSDAQ), 연도, 페이지(1 이상), 쪽 크기(1~3000)를 확인하세요.")
    if start_date or end_date:
        if not low or (start_date and not start) or (end_date and not end) or (start and end and start > end):
            return dict(result, status="invalid", message="공표일 범위는 저PBR 명단에만 적용됩니다. 시작일과 종료일을 확인하세요.")
    company = company.strip()
    ticker = bool(re.fullmatch(r"[0-9][0-9A-Z]{5}", company))
    local_filter = bool((company and not ticker) or (low and (year or start or end)))
    size = _BATCH if local_filter else page_size
    fields = {"marketType": _MARKETS[market], "currentPageSize": str(size)}
    if ticker:
        fields["repIsuSrtCd"] = company
    if year and not low:
        fields["selYear"] = str(year)
    client = get_dart_client()
    matches = []
    source_page = 1 if local_filter else page
    total = None
    while True:
        html = await client.kind_value_up_roster_page(path, method, {**fields, "pageIndex": str(source_page)})
        try:
            count, rows = await asyncio.to_thread(_parse, html, scope, source_page, size)
        except ValueError as exc:
            return dict(result, status="source_error", message=str(exc))
        if total is not None and count != total:
            return dict(result, status="source_error", message="조회 중 KIND 전체 건수가 바뀌었습니다. 다시 조회하세요.")
        total = count
        for row in rows:
            if company and not ticker and company.replace(" ", "") != row["company"].replace(" ", ""):
                continue
            if low:
                day = publication_day(row["published_on"])
                if not day:
                    return dict(result, status="source_error", message="KIND 공표일을 확인할 수 없습니다.")
                if (year and int(day[:4]) != year) or (start and day < start) or (end and day > end):
                    continue
            matches.append(row)
        if not local_filter or source_page * size >= count:
            break
        source_page += 1
    offset = (page - 1) * page_size
    matched = len(matches) if local_filter else total
    shown = matches[offset:offset + page_size] if local_filter else matches
    note = ("PBR은 KIND 공표 당시의 값이며 GICS 업종은 조회 시점 기준입니다." if low else
            "최근 기업가치 제고 계획 공시에서 고배당기업 여부를 ‘해당’으로 표시한 명단입니다. 사업연도와 고배당기업 해당 연도는 다를 수 있습니다.")
    return dict(result, status="ok", retrieved_at=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
                basis=note, source_rows=total, matched_rows=matched, page=page, page_size=page_size,
                next_page=page + 1 if offset + page_size < matched else None, rows=shown)


def render_roster(result):
    lines = [f"# KIND {result['title']} 명단", "", f"[거래소 원본]({result['source']})"]
    if result["status"] != "ok":
        return "\n".join([*lines, result["message"]])
    lines.extend([result["basis"], f"조회 조건에 맞는 행 {result['matched_rows']}건 · {result['page']}쪽"])
    if result["rows"]:
        if result["scope"] == "low_pbr_list":
            lines.extend(["", "| 회사 | 시장 | 공표일 | PBR | GICS 업종 | PBR 기준일 | 결산월 |", "|---|---|---|---:|---|---|---|"])
            lines.extend("| {company} | {market} | {published_on} | {pbr} | {gics_sector} | {pbr_as_of} | {closing_month} |".format(**r) for r in result["rows"])
        else:
            lines.extend(["", "| 회사 | 시장 | 사업연도 | 결산월 | 배당성향(%) | 이익배당금 증가율(%) | 공시 |", "|---|---|---|---|---:|---:|---|"])
            lines.extend("| {company} | {market} | {fiscal_year} | {closing_month} | {payout_ratio_pct} | {dividend_growth_pct} | [{title}]({filing_url}) |".format(**r) for r in result["rows"])
    if result["next_page"]:
        lines.append(f"다음 쪽: page={result['next_page']}")
    return "\n".join(lines)
