"""corp_gov_report data tool.

기업지배구조보고서 (2026년 제출분부터 전체 KOSPI 의무공시).
- DART 전용 구조화 API 없음 → list.json + 원문 파싱 방식
- 원문에서 15개 핵심지표 준수 여부, 기업개요, 준수율 추출
- KOSDAQ 대상은 자율공시 (일부만 제출)
"""

from __future__ import annotations
from open_proxy_mcp.clock import today_kst

import asyncio
import re
import time
from datetime import date
from typing import Any

from bs4 import BeautifulSoup

from open_proxy_mcp.dart.client import DartClientError, get_dart_client
from open_proxy_mcp.services.company import _company_id, resolve_company_query
from open_proxy_mcp.services.company import company_not_found_warning
from open_proxy_mcp.services.contracts import (
    AnalysisStatus,
    EvidenceRef,
    SourceType,
    ToolEnvelope,
    build_filing_meta,
    build_usage,
    status_from_filing_meta,
)
from open_proxy_mcp.services.date_utils import format_iso_date, format_yyyymmdd
from open_proxy_mcp.services.corp_gov_form import (
    COMPLIANCE_FLAGS,
    FORM_TABLES,
    KEY_LABELS,
    parse_compliance_flags,
    parse_form_tables,
)
from open_proxy_mcp.services.filing_search import search_filings_by_report_name


_SUPPORTED_SCOPES = {
    "summary", "metrics", "principles", "filings", "timeline", "tables", "flags",
}

# "기업지배구조보고서공시"만 대상. 다음 서식들은 일반 KOSPI 거버넌스 보고서 표가 없어 제외:
# - "연차보고서": 금융지주/은행/보험/증권 등이 「금융회사의 지배구조에 관한 법률」에 따라 제출.
#   본문은 단순 메타데이터(500-800자)이고 실제 내용은 PDF 첨부에 있어 표 파싱 불가.
# - "(자율공시)": 자회사의 주요경영사항 신고 형태로 지주회사가 자회사 보고서를 대신 공시.
# - "[첨부정정]"/"[첨부추가]": 본문 014 (파일 없음) 에러 케이스가 다수.
_GOV_KEYWORDS = ("기업지배구조보고서공시",)
_EXCLUDE_REPORT_SUBSTR = (
    "(자율공시)",
    "[첨부정정]",
    "[첨부추가]",
)

# 금융회사가 「금융회사의 지배구조에 관한 법률」 연차보고서로 갈음한 건. 이름으로 걸러 버리면
# 금융회사는 해당 연도 공시가 통째로 사라져 몇 해 전 보고서를 최신인 양 가리키게 되므로
# 목록에는 남기고, 같은 회사에 거래소 서식이 함께 있을 때만 뒤로 미룬다.
# (실측 금융회사 26사는 전부 연차보고서 단독 제출 — 병행 제출 0사)
_ANNUAL_REPORT_SUBSTR = "연차보고서"

# 본문에서 금융회사 지배구조 연차보고서 형식임을 식별하는 마커 (suffix 없는 옛 보고서 대응).
# 이 마커가 본문에 있으면 일반 거버넌스 보고서 형식이 아니라 PDF 첨부 메타에 본문이 있어
# 표 파싱이 불가능. partial_failure가 아니라 "다른 서식" (NO_FILING)으로 분류.
_FINANCIAL_FORM_MARKERS = (
    "금융회사 지배구조 연차보고서",
    "지배구조 및 보수체계 연차보고서",
)

# 15개 핵심지표 표준 라벨(원문 변형 허용)
_METRIC_LABELS = [
    "주주총회 4주 전에 소집공고 실시",
    "전자투표 실시",
    "주주총회의 집중일 이외 개최",
    "현금 배당관련 예측가능성 제공",
    "배당정책 및 배당실시 계획을 연 1회 이상 주주에게 통지",
    "최고경영자 승계정책 마련 및 운영",
    "위험관리 등 내부통제정책 마련 및 운영",
    "사외이사가 이사회 의장인지 여부",
    "집중투표제 채택",
    "기업가치 훼손 또는 주주권익 침해에 책임이 있는 자의 임원 선임을 방지하기 위한 정책 수립 여부",
    "이사회 구성원 모두 단일성(性)이 아님",
    "독립적인 내부감사부서 (내부감사업무 지원 조직)의 설치",
    "내부감사기구에 회계 또는 재무 전문가 존재 여부",
    "내부감사기구가 분기별 1회 이상 경영진 참석 없이 외부감사인과 회의 개최",
    "경영 관련 중요정보에 내부감사기구가 접근할 수 있는 절차 마련 여부",
]


def _is_financial_form(text: str) -> bool:
    """본문이 금융회사 지배구조 연차보고서 형식인지 식별.

    KB금융/신한지주/삼성생명/하나금융/카카오뱅크 등 18개 금융지주/은행/보험/증권사는
    「금융회사의 지배구조에 관한 법률」에 따라 별도 서식으로 제출. 본문은 메타데이터만
    있고(약 500-800자) 실제 내용은 PDF 첨부 → 일반 KOSPI 15-metric 표 파싱 불가.
    """
    if not text:
        return False
    return any(marker in text for marker in _FINANCIAL_FORM_MARKERS)


def _parse_compliance_rate(text: str) -> float | None:
    """'준수율' 근처 숫자 추출."""
    m = re.search(r"준수율\s*\n+\s*(\d+(?:\.\d+)?)", text)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


# 음수 재무 표기 정규식: 일반(123,456) · 부호(-123,456) · △(△123,456) · 괄호((123,456)).
_NUM_TOKEN_RE = re.compile(r"\(\s*-?[\d,]+\s*\)|[△▲-]?\s*[\d,]+")


def _normalize_amount(raw: str) -> str:
    """재무 수치 표기를 부호 있는 정규형 문자열로 변환.

    '123,456' → '123,456' · '-977,063' → '-977,063' · '△977,063' → '-977,063'
    · '(977,063)' → '-977,063'. 콤마는 표시 호환을 위해 유지한다.
    """
    s = (raw or "").strip()
    if not s:
        return ""
    negative = False
    # 괄호 음수 (회계 표기)
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    # △/▲/- 선두 음수 부호
    while s and s[0] in "△▲-▵":
        negative = True
        s = s[1:].strip()
    digits = re.sub(r"[^\d,]", "", s)
    if not digits or not re.search(r"\d", digits):
        return ""
    return ("-" + digits) if negative else digits


def _extract_amount_after(text: str, label: str) -> str | None:
    """라벨 직후 첫 수치 토큰을 음수 표기까지 포함해 추출(text 폴백용)."""
    m = re.search(rf"{re.escape(label)}\s*\n+\s*({_NUM_TOKEN_RE.pattern})", text)
    if not m:
        return None
    norm = _normalize_amount(m.group(1))
    return norm or None


def _find_summary_table(html: str):
    """표 1-0-0(기업개요): 최대주주·지분율·소액주주가 모두 든 첫 table을 찾는다.

    원문은 수 MB라 전체를 BeautifulSoup로 파싱하면 수백 ms가 든다. '소액주주'는
    이 개요 표에만 등장하므로(법적 정의문구·다른 표에 없음), 해당 위치를 둘러싼
    <table>…</table> 약 5KB 조각만 잘라 파싱한다(문자열 슬라이스 → 부분 파싱).
    """
    if not html:
        return None
    anchor = html.find("소액주주")
    if anchor != -1:
        start = html.rfind("<table", 0, anchor)
        end = html.find("</table>", anchor)
        if start != -1 and end != -1:
            frag = html[start : end + len("</table>")]
            t = BeautifulSoup(frag, "lxml").find("table")
            if t is not None:
                txt = t.get_text(" ", strip=True)
                if "최대주주" in txt and "지분율" in txt:
                    return t
    # 폴백: 슬라이스 실패 시 전체 스캔(서식 변형 대비).
    soup = BeautifulSoup(html, "lxml")
    for t in soup.find_all("table"):
        txt = t.get_text(" ", strip=True)
        if "최대주주" in txt and "소액주주" in txt and "지분율" in txt:
            return t
    return None


def _parse_summary_from_table(table) -> dict[str, Any]:
    """표 1-0-0을 td 단위로 파싱(BeautifulSoup table 구조 기반).

    행 구조 예:
      ['최대주주 등', '삼성생명 외 14명 …', '최대주주등의 지분율(%)', '19.71']
      ['', '', '소액주주 지분율(%)', '66.04']
      ['업종', '비금융(Non-financial)', '주요 제품', '전기 전자 제품 등']
      ['기업집단명', '삼성', '', '']
      ['(연결) 당기순이익', '45,206,805', '34,451,351', '15,487,100']  # 당기/전기/전전기
    """
    out: dict[str, Any] = {}
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        rows.append(cells)

    # (label, value) 인접 쌍 사전 — 라벨 셀 바로 다음 셀을 값으로.
    kv: dict[str, str] = {}
    for cells in rows:
        for i, cell in enumerate(cells):
            label = (cell or "").strip()
            if not label:
                continue
            val = cells[i + 1].strip() if i + 1 < len(cells) else ""
            # 같은 라벨이 빈 값으로 먼저 잡혔으면 비지 않은 값으로 갱신.
            if label not in kv or (not kv[label] and val):
                kv[label] = val

    def _kv(*labels: str) -> str:
        for lb in labels:
            for k, v in kv.items():
                if (k == lb or k.startswith(lb)) and v:
                    return v
        return ""

    out["max_shareholder"] = _kv("최대주주 등", "최대주주등", "최대주주")
    out["max_shareholder_pct"] = _kv(
        "최대주주등의 지분율(%)", "최대주주등의 지분율", "최대주주 등의 지분율"
    )
    out["minority_shareholder_pct"] = _kv("소액주주 지분율(%)", "소액주주 지분율")
    out["industry"] = _kv("업종")
    out["main_products"] = _kv("주요 제품", "주요제품")
    out["corporate_group"] = _kv("기업집단명")

    # 요약 재무 — 당기 컬럼(라벨 셀 바로 다음). 음수 표기 정규화.
    fin_map = {
        "revenue_current": "(연결) 매출액",
        "operating_income_current": "(연결) 영업이익",
        "net_income_current": "(연결) 당기순이익",
        "total_assets_current": "(연결) 자산총액",
    }
    for out_key, fin_label in fin_map.items():
        target = fin_label.replace(" ", "")
        for cells in rows:
            if cells and cells[0].strip().replace(" ", "") == target:
                amt = _normalize_amount(cells[1]) if len(cells) > 1 else ""
                if amt:
                    out[out_key] = amt
                break
    return out


def _parse_company_summary(text: str, html: str = "") -> dict[str, Any]:
    """기업개요(표 1-0-0): 최대주주, 지분율, 소액주주, 업종, 기업집단, 요약 재무.

    1순위: HTML table을 td 단위로 구조 파싱(정확). flatten 텍스트의 '최대주주(그의
    상법상 특수관계인을 포함한다)' 정의문구 괄호 오긁음 문제를 회피한다.
    2순위: HTML이 없거나 표를 못 찾으면 text 기반 폴백(음수 표기 대응 포함).
    """
    out: dict[str, Any] = {}

    table = _find_summary_table(html) if html else None
    if table is not None:
        out = _parse_summary_from_table(table)

    def _after(label: str) -> str:
        m = re.search(rf"{re.escape(label)}\s*\n+([^\n]+)", text)
        return m.group(1).strip() if m else ""

    # 표에서 못 채운 필드는 text 폴백으로 보완.
    if not out.get("max_shareholder"):
        out["max_shareholder"] = _after("최대주주 등") or _after("최대주주등")
    if not out.get("max_shareholder_pct"):
        out["max_shareholder_pct"] = _after("최대주주등의 지분율")
    if not out.get("minority_shareholder_pct"):
        out["minority_shareholder_pct"] = _after("소액주주 지분율")
    if not out.get("industry"):
        out["industry"] = _after("업종")
    if not out.get("main_products"):
        out["main_products"] = _after("주요 제품")
    if not out.get("corporate_group"):
        out["corporate_group"] = _after("기업집단명")

    # reporting_period_end는 표 밖 본문에 있어 text 기반 유지.
    out["reporting_period_end"] = out.get("reporting_period_end") or _after("공시대상 기간 종료일")

    # 요약 재무 — 표에서 못 채운 항목만 text 폴백(음수 표기 대응).
    for out_key, fin_label in (
        ("revenue_current", "(연결) 매출액"),
        ("operating_income_current", "(연결) 영업이익"),
        ("net_income_current", "(연결) 당기순이익"),
        ("total_assets_current", "(연결) 자산총액"),
    ):
        if not out.get(out_key):
            amt = _extract_amount_after(text, fin_label)
            if amt:
                out[out_key] = amt
    return out


_COMPLIANCE_VALUES = {"O", "X", "○", "×", "해당없음", "해당 없음"}


def _is_compliance_val(s: str) -> bool:
    return s in _COMPLIANCE_VALUES


def _metric_key(label: str) -> str:
    """공시 원문 표기는 유지하고, 같은 지표를 연도 사이에서 연결할 때만 정규화한다."""
    key = re.sub(r"\s+", "", label)
    key = re.sub(r"(?:10|11)\)$", "", key)
    return key.replace("4주간(間)전", "4주전").replace("독립이사가이사회의장", "사외이사가이사회의장")


def _read_metrics(soup: BeautifulSoup, text: str) -> tuple[list[dict[str, Any]], str]:
    spec = FORM_TABLES["#key-indicators"]
    group = soup.find("table-group", aclass=spec["aclass"])
    table = group.find("table", class_="fact-table") if group else None
    if table is None:
        # 구서식·개념코드 변경 시에도 머리글이 있는 표를 우선한다.
        for header in soup.find_all(string=re.compile(r"^\s*핵심\s*지표\s*$")):
            cell = header.find_parent(["th", "td"])
            if cell:
                table = cell.find_parent("table")
                if table:
                    break
    if table is None:
        prior_heading = re.search(r"\(\s*직전\s*(?:공시대상기간|보고서)\s*\)\s*준수\s*여부", text)
        return _parse_metrics(text), " ".join(prior_heading[0].split()) if prior_heading else ""

    rows = table.select(":scope > tr, :scope > thead > tr, :scope > tbody > tr")
    for pos, row in enumerate(rows):
        headings = [c.get_text(" ", strip=True) for c in row.find_all(["th", "td"], recursive=False)]
        compact = [re.sub(r"\s+", "", h) for h in headings]
        if "핵심지표" not in compact:
            continue
        current = [i for i, h in enumerate(compact) if "준수여부" in h and "직전" not in h]
        prior = [i for i, h in enumerate(compact) if "준수여부" in h and "직전" in h]
        if len(current) != 1 or len(prior) != 1:
            return [], ""
        current_col, prior_col = current[0], prior[0]
        label_col = compact.index("핵심지표")
        note_col = compact.index("비고") if "비고" in compact else None
        metrics = []
        for body_row in rows[pos + 1:]:
            cells = body_row.find_all(["th", "td"], recursive=False)
            if len(cells) != len(headings):
                continue
            values = [c.get_text(" ", strip=True) or str(c.get("value") or "").strip() for c in cells]
            if values[label_col] and _is_compliance_val(values[current_col]):
                metrics.append({
                    "label": values[label_col], "current": values[current_col], "prior": values[prior_col],
                    "note": values[note_col] if note_col is not None else "",
                })
        return metrics, headings[prior_col]
    return [], ""


def _principle_source(soup: BeautifulSoup, number: str) -> str:
    """요청한 절 하나에서 서식 문항·회사 답변·표의 행을 원문 순서로 제공한다."""
    marker = re.compile(r"\(\s*세부원칙\s*" + re.escape(number) + r"\s*\)")
    for section in soup.select(".detail-principle"):
        heading = section.find("section-1")
        if not heading or not marker.search(heading.get_text(" ", strip=True)):
            continue
        for hidden in section.select("table[class*='not-display'], script, style"):
            hidden.decompose()
        for table in section.select("table.fact-table"):
            rows = [" | ".join(c.get_text(" ", strip=True) or str(c.get("value") or "")
                               for c in row.find_all(["th", "td"], recursive=False))
                    for row in table.find_all("tr")]
            table.replace_with("\n".join(rows))
        return section.get_text("\n", strip=True)
    return ""


def _parse_metrics(text: str) -> list[dict[str, Any]]:
    """15개 핵심지표 표 파싱 (서식 차이 대응).

    표준 지표 라벨을 기준으로 본문에서 위치를 찾고, 각 지표 블록에서 O/X 패턴 2개와
    비고(선택)를 추출. 삼성(비고 전혀 없음), SK하이닉스(일부만 비고), 현대차(매건 비고)
    모두 지원.
    """
    # XBRL 태그 시작 전까지 유효
    end_idx = text.find("krx-cg_")
    scan_text = text[:end_idx] if end_idx != -1 else text

    # 각 지표의 시작 위치 찾기 (prefix 25자 매칭)
    metric_starts: list[tuple[int, str]] = []
    for label in (*_METRIC_LABELS, "주주총회 4주간(間) 전에 소집공고 실시",
                  "현금배당 관련 예측가능성 제공", "독립이사가 이사회 의장인지 여부"):
        key = label[:25]
        idx = scan_text.find(key)
        if idx != -1:
            metric_starts.append((idx, label))
    metric_starts.sort()
    if not metric_starts:
        return []

    results: list[dict[str, Any]] = []
    for i, (idx, label) in enumerate(metric_starts):
        # 다음 지표의 시작 또는 XBRL 태그 시작까지를 블록 범위로
        next_idx = metric_starts[i + 1][0] if i + 1 < len(metric_starts) else len(scan_text)
        block = scan_text[idx:next_idx]
        block_lines = [l.strip() for l in block.split("\n") if l.strip()]
        # 첫 줄: 라벨의 첫 줄 (또는 라벨이 한 줄이면 그대로)
        # 라벨이 여러 줄에 걸친 경우도 있으므로 라벨의 "끝"을 찾음
        # 전체 라벨과 매칭되는 누적 줄 건너뛰기
        joined = ""
        start_idx_in_block = 0
        for k, line in enumerate(block_lines):
            joined += line
            if label[:30].replace(" ", "") in joined.replace(" ", ""):
                start_idx_in_block = k + 1
                break

        current = ""
        prior = ""
        note_lines: list[str] = []
        for line in block_lines[start_idx_in_block:]:
            if _is_compliance_val(line):
                if not current:
                    current = line
                elif not prior:
                    prior = line
                else:
                    # 다음 지표 구간으로 넘어감 (방어)
                    break
            else:
                if current and prior:
                    note_lines.append(line)
                # current만 있고 prior 없는데 텍스트면 — 비고로 오탐 방지 차 skip
        if current:
            results.append({
                "label": label,
                "current": current,
                "prior": prior or "",
                "note": " ".join(note_lines)[:200],
            })
    return results


_NOTE_POINTER = re.compile(r"세부원칙\s*(\d+)\s*[-–]\s*(\d+)")


def _resolve_note_pointer(note: str, by_no: dict[str, Any]) -> str:
    """비고가 「(세부원칙 4-1) 참고」처럼 **다른 절을 가리키기만 할 때** 그 절을 데려온다.

    서식에 따라 15개 지표의 비고를 전부 포인터로 채우는 회사가 있다(캐시 1건은 15/15).
    그 회사는 지금까지 미준수 사유가 통째로 빈 것과 같았다. 세부원칙은 같은 문서에서
    이미 파싱되므로 추가 DART 콜 0. 원문 note 는 그대로 두고 별도 필드로 붙인다.
    「표 1-1-1 참고」처럼 표를 가리키는 것은 해소하지 않는다(대상이 원칙이 아니다).
    """
    m = _NOTE_POINTER.search(note or "")
    if not m:
        return ""
    p = by_no.get(f"{m.group(1)}-{m.group(2)}")
    if not isinstance(p, dict):
        return ""
    return re.sub(r"\s+", " ", (p.get("response") or "")).strip()[:300]


def _parse_principles(text: str) -> list[dict[str, Any]]:
    """세부원칙별 준수여부 텍스트 추출.

    실제 원문 패턴:
      [201100] (세부원칙 1-1) - 기업은 주주에게 주주총회의 일시, 장소 및 의안...
      상기 세부원칙에 대한 준수여부를 간략하게 기술한다. (100자 이내)
      당사는 주주총회 관련 정보를...

    세부원칙 마커(`(세부원칙 X-Y)`)를 찾고 → 그 원칙 설명 → 응답 순서로 추출.
    """
    principles: list[dict[str, Any]] = []

    # '(세부원칙 X-Y)' ~ '상기 세부원칙에 대한 준수여부를' 사이를 원칙 설명, 그 다음 줄이 응답
    # DOTALL 아님, 줄 단위 DOTALL: 원칙 설명은 여러 줄 가능 (실제로는 1-2줄)
    pattern = re.compile(
        r"\(\s*세부원칙\s+([\d\-]+)\s*\)\s*"     # 원칙 번호 (X-Y)
        r"[-\s]*"                                  # 선택적 하이픈
        r"(.+?)"                                   # 원칙 설명 (DOTALL)
        r"\s*상기 세부원칙에 대한 준수여부를[^\n]*"  # 응답 전 안내문
        r"\s*\n+"                                  # 줄바꿈
        r"([^\n]{5,400})",                         # 응답 텍스트 (1줄)
        re.DOTALL,
    )

    for m in pattern.finditer(text):
        principle_num = m.group(1).strip()
        principle_desc = re.sub(r"\s+", " ", m.group(2).strip())[:300]
        response = m.group(3).strip()[:300]
        # 응답이 "당사는", "본 회사는", "회사는" 등으로 시작하는지로 유효성 검증
        if response in ("-", "해당사항없음"):
            response = ""
        principles.append({
            "principle_number": principle_num,
            "principle_description": principle_desc,
            "response": response,
        })

    return principles


#: 목록 검색 실패 문구의 머리 — 같은 모듈의 호출부가 이걸로 「실패해서 0건」과 「없어서 0건」을 가른다(261018).
#: (013 은 검색 도우미가 빈 목록으로 돌려주므로 여기 오지 않는다.)
_SEARCH_FAILED = "기업지배구조보고서 검색 실패:"


async def _fetch_latest_reports(
    corp_code: str,
    years: int = 3,
) -> tuple[list[dict[str, Any]], list[str], int]:
    """최근 N년 기업지배구조보고서 리스트."""
    client = get_dart_client()
    today = today_kst()
    start = date(today.year - years, 1, 1)
    calls_before = client.api_call_snapshot()
    items, notices, error = await search_filings_by_report_name(
        corp_code=corp_code,
        bgn_de=format_yyyymmdd(start),
        end_de=format_yyyymmdd(today),
        pblntf_tys="",
        pblntf_detail_ty="I001",  # 기업지배구조보고서공시 ∈ I001 (차집합 0 검증) — I 전체 페이지컷 회피
        keywords=_GOV_KEYWORDS,
        strip_spaces=True,
    )
    api_calls = client.api_call_snapshot() - calls_before
    warnings: list[str] = list(notices)
    if error:
        warnings.append(f"{_SEARCH_FAILED} {error}")
        return [], warnings, api_calls
    rows: list[dict[str, Any]] = []
    for it in items:
        nm = it.get("report_nm", "")
        # 금융지주 "연차보고서" 등 다른 서식 제외
        if any(excl in nm for excl in _EXCLUDE_REPORT_SUBSTR):
            continue
        rows.append({
            "rcept_no": it.get("rcept_no", ""),
            "rcept_dt": it.get("rcept_dt", ""),
            "report_nm": nm,
            "is_correction": nm.startswith("[기재정정]"),
            "is_annual_report": _ANNUAL_REPORT_SUBSTR in nm,
        })
    return rows, warnings, api_calls


def _pick_filing(filings: list[dict[str, Any]]) -> dict[str, Any] | None:
    """읽을 보고서 하나를 고른다. 목록은 최신순이므로 순서를 지키고 종류만 뒤로 미룬다.

    [기재정정]은 본문이 변경 부분만 담을 수 있어 뒤로 미룬다(KOSPI 의무 + 매년 5월말 제출 +
    정정 빈번, [[architecture/multi-upstream-pattern]]). 연차보고서는 거래소 서식 표가 없어
    뒤로 미루되 **같은 해에 거래소 서식이 함께 있을 때만** 미룬다 — 연도를 넘어 미루면
    금융회사에서 몇 해 전 보고서가 올해 것을 이긴다. 미룬 것뿐이라 하나도 남지 않는 경우는 없다.
    """
    exchange_form_years = {
        (f.get("rcept_dt") or "")[:4] for f in filings if not f.get("is_annual_report")
    }

    def superseded_by_exchange_form(f: dict[str, Any]) -> bool:
        return bool(f.get("is_annual_report")) and (f.get("rcept_dt") or "")[:4] in exchange_form_years

    for skip_annual in (True, False):
        for skip_correction in (True, False):
            for f in filings:
                if skip_annual and superseded_by_exchange_form(f):
                    continue
                if skip_correction and (f.get("report_nm") or "").startswith("[기재정정]"):
                    continue
                return f
    return None


def _unsupported_scope_payload(company_query: str, scope: str) -> dict[str, Any]:
    return ToolEnvelope(
        tool="corp_gov_report",
        status=AnalysisStatus.REQUIRES_REVIEW,
        subject=company_query,
        warnings=[f"`{scope}` scope 미지원."],
        data={
            "query": company_query,
            "scope": scope,
            "supported_scopes": sorted(_SUPPORTED_SCOPES),
            "usage": build_usage(0),
        },
    ).to_dict()


async def build_corp_gov_report_payload(
    company_query: str,
    *,
    scope: str = "summary",
    year: int = 0,
    principle: str = "",
) -> dict[str, Any]:
    total_started_at = time.perf_counter()
    timings_ms: dict[str, int] = {}

    def _mark(stage: str, started_at: float) -> None:
        timings_ms[stage] = int((time.perf_counter() - started_at) * 1000)

    if scope not in _SUPPORTED_SCOPES:
        return _unsupported_scope_payload(company_query, scope)
    principle = principle.strip()
    if principle and (scope != "principles" or not re.fullmatch(r"[1-9]\d?-[1-9]\d?", principle)):
        return ToolEnvelope(
            tool="corp_gov_report", status=AnalysisStatus.ERROR, subject=company_query,
            warnings=["세부원칙 번호는 세부원칙 조회에서 4-3처럼 지정하세요."],
            data={"scope": scope, "usage": build_usage(0)},
        ).to_dict()

    client = get_dart_client()
    calls_start = client.api_call_snapshot()

    stage_started_at = time.perf_counter()
    resolution = await resolve_company_query(company_query)
    _mark("resolve_company", stage_started_at)
    if resolution.status == AnalysisStatus.ERROR or not resolution.selected:
        timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
        return ToolEnvelope(
            tool="corp_gov_report",
            status=AnalysisStatus.ERROR,
            subject=company_query,
            warnings=[company_not_found_warning(company_query)],
            data={
                "query": company_query,
                "scope": scope,
                "usage": build_usage(client.api_call_snapshot() - calls_start),
                "timings_ms": timings_ms,
            },
            next_actions=["company tool로 회사 식별 확인"],
        ).to_dict()
    if resolution.status == AnalysisStatus.AMBIGUOUS:
        timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
        return ToolEnvelope(
            tool="corp_gov_report",
            status=AnalysisStatus.AMBIGUOUS,
            subject=company_query,
            warnings=["회사 식별이 애매해 자동 선택하지 않았다."],
            data={
                "query": company_query,
                "scope": scope,
                "candidates": [
                    {
                        "company_id": _company_id(corp),
                        "corp_name": corp.get("corp_name", ""),
                        "ticker": corp.get("stock_code", ""),
                        "corp_code": corp.get("corp_code", ""),
                    }
                    for corp in resolution.candidates[:10]
                ],
                "usage": build_usage(client.api_call_snapshot() - calls_start),
                "timings_ms": timings_ms,
            },
        ).to_dict()

    async def timed_call(stage: str, coro):
        started_at = time.perf_counter()
        try:
            return await coro
        finally:
            _mark(stage, started_at)

    selected = resolution.selected
    corp_code = selected["corp_code"]
    report_search_years = 4 if scope in {"filings", "timeline"} else 2

    # filings 검색과 company_info 조회는 independent — 병렬 실행.
    filings_task = timed_call(
        "filings_and_company_info.fetch_latest_reports",
        _fetch_latest_reports(corp_code, years=report_search_years),
    )
    info_task = timed_call(
        "filings_and_company_info.company_info",
        client.get_company_info(corp_code),
    )
    stage_started_at = time.perf_counter()
    filings_result, info_result = await asyncio.gather(
        filings_task, info_task, return_exceptions=True,
    )
    _mark("filings_and_company_info", stage_started_at)

    if isinstance(filings_result, BaseException):
        raise filings_result
    filings, fetch_warnings, _ = filings_result
    warnings: list[str] = list(fetch_warnings)
    # 검색이 실패했으면 0건은 「미제출」이 아니라 「모른다」다 — 아래 메타를 fetch_failed(status=error)로 적는다(261018).
    search_failed = any(w.startswith(_SEARCH_FAILED) for w in fetch_warnings)

    # 시장 구분 힌트 (KOSDAQ은 자율공시)
    corp_cls = ""
    if isinstance(info_result, dict):
        corp_cls = (info_result.get("corp_cls") or "").strip()
    elif isinstance(info_result, DartClientError):
        pass
    elif isinstance(info_result, BaseException):
        raise info_result
    market_label = {"Y": "KOSPI", "K": "KOSDAQ", "N": "KONEX", "E": "기타"}.get(corp_cls, corp_cls or "미상")
    if corp_cls == "K" and not filings:
        warnings.append("KOSDAQ은 기업지배구조보고서 자율공시 — 제출되지 않았을 수 있음.")

    # 필요한 연도 결정
    target_filing = None
    if year:
        year_str = str(year)
        # 보고서 rcept_dt는 제출연도. 공시대상연도는 -1일 수 있으므로 둘 다 체크
        same_year = [
            f for f in filings
            if (f.get("rcept_dt", "").startswith(year_str)
                or f.get("rcept_dt", "").startswith(str(year + 1)))
        ]
        target_filing = _pick_filing(same_year)
    if not target_filing and filings:
        target_filing = _pick_filing(filings)

    data: dict[str, Any] = {
        "query": company_query,
        "company_id": _company_id(selected),
        "canonical_name": selected.get("corp_name", ""),
        "identifiers": {
            "ticker": selected.get("stock_code", ""),
            "corp_code": corp_code,
        },
        "market": market_label,
        "mandatory": corp_cls == "Y",  # KOSPI면 의무, KOSDAQ은 자율
        "scope": scope,
        # 검색으로 찾은 보고서 건수. 공용 `filing_count`(build_filing_meta) 는 status 를 매기려고
        # 「파싱 대상으로 인정한 사건 수」를 담아 뜻이 다르다 — 금융회사 연차보고서 서식이거나
        # 대상 연도 건이 없으면 그쪽만 0 이 된다(KB금융: 여기 1, 저기 0).
        "filings_found": len(filings),
        "supported_scopes": sorted(_SUPPORTED_SCOPES),
    }

    if scope == "filings":
        # filings_filing_meta: 기업지배구조보고서 list 자체를 사건 단위로 본다.
        # KOSDAQ + filings 0건 = 자율공시 미제출 (NO_FILING 정상).
        # KOSPI + filings 0건 = 의무 미준수 (PARTIAL — 진짜 누락).
        filings_meta = build_filing_meta(
            filing_count=len(filings),
            parsing_failures=(1 if (corp_cls == "Y" and not filings) else 0),
            fetch_failed=search_failed,
        )
        data["filings"] = filings[:10]
        data.update(filings_meta)
        data["usage"] = build_usage(client.api_call_snapshot() - calls_start)
        timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
        data["timings_ms"] = timings_ms
        status = status_from_filing_meta(filings_meta)
        if filings_meta["no_filing"]:
            if corp_cls == "K":
                warnings.append("KOSDAQ 자율공시 — 기업지배구조보고서 미제출 (정상)")
            else:
                warnings.append("조회된 기업지배구조보고서 없음")
        return ToolEnvelope(
            tool="corp_gov_report",
            status=status,
            subject=selected.get("corp_name", company_query),
            warnings=warnings,
            data=data,
            evidence_refs=[
                EvidenceRef(
                    evidence_id=f"ev_cgr_filing_{f.get('rcept_no', '')}",
                    source_type=SourceType.DART_API,
                    rcept_no=f.get("rcept_no", ""),
                    rcept_dt=format_iso_date(f.get("rcept_dt", "")),
                    report_nm=f.get("report_nm", ""),
                    section="기업지배구조보고서 list",
                )
                for f in filings[:5]
            ],
        ).to_dict()

    if not target_filing:
        # KOSDAQ 자율공시는 NO_FILING 정상, KOSPI 의무공시는 PARTIAL.
        no_target_meta = build_filing_meta(
            filing_count=0,
            parsing_failures=(1 if corp_cls == "Y" else 0),
            fetch_failed=search_failed and not filings,
        )
        data.update(no_target_meta)
        data["usage"] = build_usage(client.api_call_snapshot() - calls_start)
        timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
        data["timings_ms"] = timings_ms
        if no_target_meta["filing_status"] == "fetch_failed":
            pass                     # 실패 사유는 위 검색 실패 경고가 이미 말한다 — 「미제출 (정상)」을 덧붙이지 않는다
        elif corp_cls == "K":
            warnings.append("KOSDAQ 자율공시 — 기업지배구조보고서 미제출 (정상)")
        else:
            warnings.append("기업지배구조보고서 원문을 찾지 못함")
        return ToolEnvelope(
            tool="corp_gov_report",
            status=status_from_filing_meta(no_target_meta),
            subject=selected.get("corp_name", company_query),
            warnings=warnings,
            data=data,
            next_actions=["scope=filings로 제출 이력 확인"],
        ).to_dict()

    # 원문 파싱
    rcept_no = target_filing["rcept_no"]
    stage_started_at = time.perf_counter()
    try:
        doc = await client.get_document_cached(rcept_no)
        html = doc.get("html", "") if isinstance(doc, dict) else ""
    except DartClientError as exc:
        warnings.append(f"원문 조회 실패: {exc.status}")
        html = ""
    _mark("load_report_document", stage_started_at)

    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text("\n", strip=True)

    # 금융회사 지배구조 연차보고서 형식 감지 (KB금융·신한지주·삼성생명·미래에셋증권 등).
    # 「금융회사의 지배구조에 관한 법률」 연차보고서를 기한 내 공시하면 거래소 서식 제출이
    # 면제되므로, 이들 원문에는 KRX 서식 표지(krx-cg_*)가 아예 없고 본문은 600자 안팎의
    # 첨부 안내뿐이다(실측 16사 전부 krx-cg 0). 서식이 다른 것이지 미제출이 아니므로
    # 문구에서 그 구분을 분명히 하고 evidence 는 보존한다.
    is_financial_form = _is_financial_form(text)
    if is_financial_form:
        financial_meta = build_filing_meta(filing_count=0, parsing_failures=0)
        data.update(financial_meta)
        data["report_format"] = "financial_holding_annual"
        data["report_meta"] = {
            "rcept_no": rcept_no,
            "rcept_dt": target_filing.get("rcept_dt", ""),
            "report_nm": target_filing.get("report_nm", ""),
            "format_note": "금융회사 지배구조·보수체계 연차보고서 (내용은 첨부 PDF, 거래소 서식 표 없음)",
        }
        data["usage"] = build_usage(client.api_call_snapshot() - calls_start)
        timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
        data["timings_ms"] = timings_ms
        warnings.append(
            "**미제출이 아니라 서식이 다릅니다.** 이 회사는 「금융회사의 지배구조에 관한 법률」에 "
            "따른 지배구조·보수체계 연차보고서를 냈습니다. 이 연차보고서를 기한(5월 31일) 내 "
            "공시하면 거래소 서식 기업지배구조보고서 제출이 면제되므로, 원문에 15개 핵심지표·"
            "세부원칙·서식 표가 애초에 없습니다. 내용은 아래 원문 링크의 첨부 PDF에 있습니다."
        )
        return ToolEnvelope(
            tool="corp_gov_report",
            status=status_from_filing_meta(financial_meta),
            subject=selected.get("corp_name", company_query),
            warnings=warnings,
            data=data,
            evidence_refs=[
                EvidenceRef(
                    evidence_id=f"ev_cgr_fin_{rcept_no}",
                    source_type=SourceType.DART_API,
                    rcept_no=rcept_no,
                    rcept_dt=format_iso_date(target_filing.get("rcept_dt", "")),
                    report_nm=target_filing.get("report_nm", "기업지배구조보고서"),
                    section="금융회사 지배구조 연차보고서 (PDF 첨부)",
                    note="본문은 첨부 PDF — DART 뷰어에서 직접 확인",
                )
            ],
            next_actions=[
                "DART 뷰어에서 첨부 PDF 직접 확인",
                "scope=filings로 제출 이력 확인",
            ],
        ).to_dict()

    compliance_rate = _parse_compliance_rate(text) if text else None
    summary_block = _parse_company_summary(text, html) if text else {}
    metrics, prior_header = _read_metrics(soup, text)
    source = _principle_source(soup, principle) if principle else ""
    principles = _parse_principles(source if principle else text) if scope in {"summary", "principles"} else []
    del soup

    compliant = sum(1 for m in metrics if m.get("current") in ("O", "○", "준수"))
    non_compliant = sum(1 for m in metrics if m.get("current") in ("X", "×", "미준수"))

    report_meta = {
        "rcept_no": rcept_no,
        "rcept_dt": target_filing.get("rcept_dt", ""),
        "report_nm": target_filing.get("report_nm", ""),
        "reporting_period_end": summary_block.get("reporting_period_end", ""),
        "compliance_rate": compliance_rate,
        "metrics_parsed_count": len(metrics),
        "metrics_compliant": compliant,
        "metrics_non_compliant": non_compliant,
        "metric_prior_header": prior_header,
    }
    data["report_meta"] = report_meta
    data["company_overview"] = summary_block

    if scope == "summary":
        # metrics 압축 요약
        # note(회사가 적은 사유)·prior(전년)를 버리지 않는다 — 준수/미준수보다 **사유**가
        # 판단에 더 닿는다. 「사외이사가 이사회 의장인지 여부 X」만 보면 왜인지 모르는데
        # 회사는 「사내이사가 이사회 의장직 수행」이라고 적어 둔다. 캐시 15건 실측:
        # 미준수(X) 85개 중 실제 설명 57개(67.1%) · 포인터 14개 · 사유 없음 14개.
        _by_no = {p.get("principle_number"): p for p in principles}
        data["metrics_summary"] = [
            {"label": m["label"], "current": m["current"],
             "prior": m.get("prior") or "", "note": m.get("note") or "",
             "note_ref": _resolve_note_pointer(m.get("note") or "", _by_no)}
            for m in metrics
        ]
    if scope == "metrics":
        data["metrics"] = metrics
    if scope == "principles":
        if principle:
            data["principle_detail"] = {"principle_number": principle, "source_text": source}
            data["principles"] = [p for p in principles if p["principle_number"] == principle]
            if not source:
                warnings.append(f"세부원칙 {principle}의 본문을 식별하지 못했습니다. 공시 원문을 확인하세요.")
        else:
            data["principles"] = principles[:30]
    if scope == "tables":
        # 이미 받아 둔 원문에서 뽑으므로 DART 콜은 늘지 않는다. 표는 원문 열 이름을 그대로
        # 쓴다 — 서식 라벨을 우리 이름으로 바꾸면 원문 대조가 끊긴다.
        tables = parse_form_tables(html) if html else {}
        data["tables"] = tables
        revised_form = "직전보고서" in re.sub(r"\s+", "", prior_header)
        if revised_form and "1-2-2" in tables:
            tables["1-2-2"]["unit_note"] = (
                "집중투표 대상 안건의 행사·찬성 수량은 의결권 수로 기재합니다."
            )
        missing = [no for no in sorted(KEY_LABELS) if no not in tables and (no != "1-5-2-1" or revised_form)]
        if missing:
            warnings.append(f"서식 표 미추출: {', '.join('표 ' + n for n in missing)}")
        unnamed = [no for no, t in sorted(tables.items()) if not t.get("key_labels_verified")]
        if unnamed:
            warnings.append(
                f"{', '.join('표 ' + n for n in unnamed)}: 서식이 이름을 달지 않은 선두 열에 "
                "회사가 다른 항목을 적어 `키N` 으로 두었습니다 — 값으로 판단하세요."
            )
    if scope == "flags":
        # 15개 핵심지표는 문서가 스스로 뽑아 앞에 실은 요약이고, 이쪽이 본문 전체의 답이다.
        # 78개 중 72개는 핵심지표가 담지 않는 사실이라 미준수 이유가 여기서 갈린다.
        flags = parse_compliance_flags(html) if html else []
        data["flags"] = flags
        data["flags_found"] = len(flags)
        # 준수율을 내지 않는다. 78개 중 일부는 준수가 아니라 **사실**을 묻고, 방향이 반대인 것도
        # 있다 — 「불성실공시법인 지정 여부」는 Y 가 제재를 받았다는 뜻이다(캐시 250건 중 14사).
        # Y 를 준수로 세면 제재받은 회사가 점수를 얻는다. 항목별로 읽어야 하는 데이터다.
        data["flags_yes"] = sum(1 for f in flags if f["complied"] is True)
        data["flags_no"] = sum(1 for f in flags if f["complied"] is False)
        if not flags:
            warnings.append("세부 준수 플래그를 읽지 못했습니다 — 원문을 확인하세요.")
        elif target_filing.get("rcept_dt", "").startswith("2026") and len(flags) != len(COMPLIANCE_FLAGS):
            warnings.append(f"문항 {len(flags)}개의 답을 읽었습니다. 2026년 제출 서식의 문항 수와 달라 원문 확인이 필요합니다.")

    if scope == "timeline":
        # 최근 N개 filings(최대 5개) 각각 원문 파싱 → 연도별 비교
        # 최신 건은 이미 위에서 파싱됐으므로 그대로 재사용, 나머지는 병렬 fetch.
        timeline_reports: list[dict[str, Any]] = []
        pending = [f for f in filings[:5] if not (f.get("rcept_no") == rcept_no and metrics)]

        async def _safe_doc(rcpt: str) -> tuple[str, str | None]:
            try:
                d = await client.get_document_cached(rcpt)
                return (d.get("html", "") if isinstance(d, dict) else ""), None
            except DartClientError as exc:
                return "", exc.status

        doc_results = await asyncio.gather(*[_safe_doc(f["rcept_no"]) for f in pending]) if pending else []
        doc_by_rcpt: dict[str, tuple[str, str | None]] = {
            f["rcept_no"]: res for f, res in zip(pending, doc_results)
        }

        for f in filings[:5]:
            if f.get("rcept_no") == rcept_no and metrics:
                # 최신 건은 이미 파싱했으므로 재사용
                timeline_reports.append({
                    "rcept_no": rcept_no,
                    "rcept_dt": f.get("rcept_dt", ""),
                    "report_nm": f.get("report_nm", ""),
                    "is_correction": f.get("is_correction", False),
                    "compliance_rate": compliance_rate,
                    "metrics": {m["label"]: m["current"] for m in metrics},
                })
                continue
            h, err = doc_by_rcpt.get(f["rcept_no"], ("", None))
            if err:
                warnings.append(f"{f.get('rcept_dt', '')} 원문 조회 실패: {err}")
                continue
            past_soup = BeautifulSoup(h, "lxml")
            t = past_soup.get_text("\n", strip=True)
            if not t:
                continue
            cr = _parse_compliance_rate(t)
            m_list, _ = _read_metrics(past_soup, t)
            timeline_reports.append({
                "rcept_no": f.get("rcept_no", ""),
                "rcept_dt": f.get("rcept_dt", ""),
                "report_nm": f.get("report_nm", ""),
                "is_correction": f.get("is_correction", False),
                "compliance_rate": cr,
                "metrics": {m["label"]: m["current"] for m in m_list},
            })
        # 연도별 지표 전환 탐지 (newer → older)
        transitions: list[dict[str, Any]] = []
        sorted_reports = sorted(timeline_reports, key=lambda r: r.get("rcept_dt", ""))
        for idx in range(1, len(sorted_reports)):
            older = sorted_reports[idx - 1]
            newer = sorted_reports[idx]
            old_values = {_metric_key(label): value for label, value in older["metrics"].items()}
            for label, new_v in newer["metrics"].items():
                old_v = old_values.get(_metric_key(label))
                if old_v and new_v and old_v != new_v:
                    if old_v in ("X", "×") and new_v in ("O", "○"):
                        direction = "improved"
                    elif old_v in ("O", "○") and new_v in ("X", "×"):
                        direction = "regressed"
                    else:
                        direction = "changed"
                    transitions.append({
                        "label": label,
                        "from_dt": older.get("rcept_dt", ""),
                        "from_val": old_v,
                        "to_dt": newer.get("rcept_dt", ""),
                        "to_val": new_v,
                        "direction": direction,
                    })
        data["timeline"] = timeline_reports
        data["transitions"] = transitions

    data["usage"] = build_usage(client.api_call_snapshot() - calls_start)
    timings_ms["total"] = int((time.perf_counter() - total_started_at) * 1000)
    data["timings_ms"] = timings_ms

    evidence_refs = [
        EvidenceRef(
            evidence_id=f"ev_cgr_{rcept_no}",
            source_type=SourceType.DART_API,
            rcept_no=rcept_no,
            rcept_dt=format_iso_date(target_filing.get("rcept_dt", "")),
            report_nm=target_filing.get("report_nm", "기업지배구조보고서"),
            section="기업지배구조보고서 원문",
            note=f"준수율 {compliance_rate}% | 지표 {compliant}/{len(metrics)} 준수" if compliance_rate is not None else f"지표 파싱 {len(metrics)}개",
        )
    ]

    # 사건은 발견됨(target_filing 있음). 파싱 실패만 PARTIAL로 처리.
    parse_failed = int(len(metrics) != 15 or bool(principle and not source))
    final_meta = build_filing_meta(
        filing_count=len(filings),  # 보고서 수
        parsed_count=len(filings) - parse_failed,
        parsing_failures=parse_failed,
    )
    data.update(final_meta)
    if len(metrics) < 15:
        warnings.append(f"핵심지표 {len(metrics)}/15개만 추출 — 원문 서식 차이 가능성")
    status = status_from_filing_meta(final_meta)

    # 시그널 부여(audit w0qo5hfse): 무료 무결성 자동감지 — compliance None / 교차검증 / 주주필드.
    _rm = data.get("report_meta") or {}
    _ov = data.get("company_overview") or {}
    _stated_cr = _rm.get("compliance_rate")
    _mp = _rm.get("metrics_parsed_count") or 0
    _mc = _rm.get("metrics_compliant") or 0
    if status == AnalysisStatus.EXACT and _stated_cr is None:
        warnings.append("compliance_rate 파싱 실패 — 원문 준수율 표 미인식")
    if _stated_cr is not None and _mp > 0:
        _calc_cr = _mc / _mp * 100
        if abs(_stated_cr - _calc_cr) > 0.2:
            warnings.append(f"compliance 교차검증 불일치: 명시 {_stated_cr} vs 계산 {_calc_cr:.1f} — 파싱 의심")
    _msh = (_ov.get("max_shareholder") or "").strip()
    if status == AnalysisStatus.EXACT and (_msh in ("(", "") or len(_msh) < 2):
        warnings.append("company_overview 주주 필드 파싱 실패(괄호/빈값) → 부분")
        status = AnalysisStatus.PARTIAL

    return ToolEnvelope(
        tool="corp_gov_report",
        status=status,
        subject=selected.get("corp_name", company_query),
        warnings=warnings,
        data=data,
        evidence_refs=evidence_refs,
        next_actions=[
            "scope=metrics로 15개 지표 상세 확인",
            "scope=principles로 세부원칙 응답 텍스트 확인",
            "scope=tables로 이사 출석률·겸직·후보 정보제공·안건별 찬반 확인",
            "scope=filings로 연도별 변화 추적",
        ],
    ).to_dict()
