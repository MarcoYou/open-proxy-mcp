"""business_details — DART "II. 사업의 내용" 사업부문 데이터 추출 (신규 tool 서비스).

설계·근거: wiki/decisions/260717_1220_decision_business-content-tool-roadmap.md
           원본 census(156사)·검증부록: wiki/_local/census-biz-content-260717/

이 모듈은 순수 파싱 함수(text→struct)로 구성해 캐시로 오프라인 검증 가능하게 한다.
live fetch 오케스트레이션은 `build_business_details_payload`(파일 하단).

파싱 원칙(CLAUDE.md): XML 단독 · 이름기반 열매핑(위치 금지) · 표별 단위 파싱 ·
조정/총계 열 분리 · 결측 3분류(NOT_APPLICABLE/NOT_COLLECTED/EXTRACTION_FAILED).
"""
from __future__ import annotations
from open_proxy_mcp.clock import today_kst

import re
from dataclasses import dataclass, field
from typing import Optional

from lxml import etree

from open_proxy_mcp.dart.client import html_to_text
from open_proxy_mcp.services.biz_period import attach_mix_period, attach_segment_period
from open_proxy_mcp.services.html_fragment import (
    _LEGACY_MARKUP as _EXPORT_LEGACY_MARKUP,
    _TEXT as _EXPORT_TEXT,
    node_text as _export_node_text,
    parse_fragment,
)

# ── 결측 3분류 ──
NOT_APPLICABLE = "NOT_APPLICABLE"      # 구조적 부재(단일부문·폼 소절 부재) — 정상
NOT_COLLECTED = "NOT_COLLECTED"        # 미수집(분기 주석 등) — 데이터 없음
EXTRACTION_FAILED = "EXTRACTION_FAILED"  # 파싱 실패 — 버그/엣지
OK = "OK"

# ── 폼 판별 (목차 소절 제목 기반, KSIC 불신) ──
FORM_STANDARD = "standard7"
FORM_FINANCIAL = "financial5"
FORM_REIT = "reit"
FORM_DUAL = "dual"


def detect_form(toc: list[dict]) -> str:
    """viewer treeData toc(소절 제목 목록)로 문서 폼 판별.

    toc = [{"lvl":int, "text":str, "length":str}, ...]  (biz_census 캐시 포맷)
    """
    titles = [t.get("text", "") for t in toc]
    joined = " ".join(titles)
    # has_mfg = 제조·제품 소절 존재(표준폼 확정 신호). full biz 텍스트를 넘겨도 이 구절은
    # 프로즈에 거의 안 나오는 '소절 제목' 고유 문구라 신뢰 가능. → REIT/금융 오탐을 veto.
    has_mfg = ("원재료 및 생산설비" in joined) or ("주요 제품 및 서비스" in joined)
    # 이중템플릿: 소절 '사업의 내용'류가 (제조서비스업)+(금융업) 두 벌
    if joined.count("영업의 현황") >= 2 or (("(금융업)" in joined) and ("(제조" in joined or "(서비스" in joined)):
        return FORM_DUAL
    if not has_mfg:
        # REIT: 투자부동산/임차인/부동산투자회사 (제조·제품 소절이 없을 때만)
        if any(k in joined for k in ("부동산투자회사", "투자부동산 내역", "임차인", "자산개요")):
            return FORM_REIT
        # 금융폼: 재무건전성/영업의 현황/영업설비 (원재료·생산 없음)
        fin_marks = sum(1 for k in ("재무건전성", "영업의 현황", "영업설비") if k in joined)
        if fin_marks >= 1:
            return FORM_FINANCIAL
    return FORM_STANDARD


# ── 숫자·단위 파싱 ──
_UNIT_MAP = {"원": 1, "천원": 1_000, "백만원": 1_000_000, "십억원": 1_000_000_000, "억원": 100_000_000, "백만": 1_000_000}
_UNIT_RE = re.compile(r"\(단위\s*[:：]?\s*([가-힣]+)")
_NUM_RE = re.compile(r"^\(?\s*[△▲-]?\s*[\d,]+\s*\)?$")


def parse_unit(region: str, default: str = "백만원") -> tuple[str, int]:
    """표 구간에서 '(단위 : 백만원)' 라벨 파싱 → (단위명, 배수). 없으면 default."""
    m = _UNIT_RE.search(region)
    if m and m.group(1) in _UNIT_MAP:
        return m.group(1), _UNIT_MAP[m.group(1)]
    return default, _UNIT_MAP.get(default, 1_000_000)


def parse_number(s: str) -> Optional[float]:
    """'1,234' / '(1,234)' / '△1,234' → float(음수 처리). 숫자 아니면 None."""
    s = s.strip()
    if not _NUM_RE.match(s):
        return None
    neg = s.startswith("(") or s.startswith("△") or s.startswith("▲") or s.lstrip().startswith("-")
    digits = re.sub(r"[^\d]", "", s)
    if not digits:
        return None
    v = float(digits)
    return -v if neg else v


# ── 이익/수익 지표 라벨 화이트리스트 (다형성 대응) ──
# 우선순위: 외부/순매출(내부거래 제외) → 부문수익 → 총매출. '매출총이익'(=이익)과 배타.
REVENUE_LABELS = ["외부고객으로부터의수익", "외부고객으로부터의 수익", "외부매출액", "순매출액",
                  "총부문수익", "부문수익", "영업수익(매출액)", "영업수익", "수익(매출액)", "매출액", "총매출액"]
PROFIT_LABELS = ["영업이익(손실)", "영업이익", "영업손익", "계속영업이익(손실)", "계속영업이익", "부문영업이익",
                 "당기순이익(손실)", "당기순이익", "법인세비용차감전순이익", "법인세차감전순이익",
                 "부문이익", "보고부문이익", "매출총이익"]

# 집계/조정 열 토큰(부문 아님) — substring 매칭으로 배제. '기타부문'은 실 leaf라 제외 안 함(회귀주의).
_AGG_RE = re.compile(r"합\s*계|총\s*계|조\s*정|제\s*거|소\s*계|내부\s*(거래|매출|고객)|미배분|부문\s*간|연결\s*조정")
# 헤더가 아닌 컬럼머리·연도·회사명(㈜)·고객·비율 — ㈜/주식회사 포함 시 회사명(종속사·임차인)이라 부문 아님
_NONSEG_RE = re.compile(r"^20\d\d\s*년|^\d{4}\.\d|분기$|당기말?$|전기말?$|^제\s*\d+\s*[\(（기]|"
                        r"^[A-Z]?\s?사$|^주요\s*고객|고객사|^부\s*문|^구\s*분|^비\s*율|^금\s*액|^비\s*중|"
                        r"^지\s?역|^회사명?$|^회\s?사$|^\(?주\)?$|㈜|주식회사|\(주\)")
# 사업설명 문구(부문명 아님): 쉼표+'등'/'및'을 포함한 나열형 서술
_DESC_RE = re.compile(r"[,，].*(등|및)|(제조|판매|공사|사업).*(및|등)\s*$|용역의|재화나")

# 세그먼트 표 헤더에서 부문명이 아닌 boilerplate (제거 대상)
_HEADER_NOISE = {"기업 전체 총계", "기업 전체 총계 합계", "영업부문", "중요한 조정사항",
                 "부문간 제거한 금액", "부문간제거", "부문간 제거", "부문", "부문 합계",
                 "보고부문", "조정", "합계", "합 계", "소계", "당기", "전기", "전전기", "구분", "구 분",
                 "영업부문에 대한 공시", "영업부문에 대한 정보", "부문별 정보", "부문정보",
                 "연결조정", "연결조정 등", "연결합계", "연결 합계", "계", "사업부문", "금 액", "비 중",
                 "금액", "비중", "내부매출액", "총매출액"}

# 본문게시 세그먼트 요약 재무표 앵커 (①본문 → ②주석 fallback 순서의 ①)
_BODY_ANCHOR = re.compile(r"사업부문별\s*(요약\s*)?재무\s*(현황|정보)|부문별\s*재무\s*(현황|정보)|사업부문별\s*요약\s*재무")
# 본문 표의 연도블록 경계 ('(N기)' / '(1)' / '(2)')
_BODY_YEAR = re.compile(r"(?m)^\s*(?:\(\d+\)|[①②③]|제\s*\d+\s*[\(（])")

# 세그먼트 노트 제목 앵커: 'N. 부문별 정보/영업부문(별) 정보/영업부문 (연결)'
# (?:영업)? — SK이노베이션류 '36. 영업부문별 정보 (연결)'·'39. 영업부문 정보 (연결)' 서식.
# 260723 census(캐시 정기보고서 46건): 변형 추가로 +6 획득 / 0 상실, 회계정책 소절(2.15류)은 계속 배제.
_NOTE_ANCHOR = re.compile(
    r"(?m)^\s*(\d{1,2}(?:-\d{1,2})?)\.\s*((?:영업)?부문별?\s*정보|영업\s*부문별?\s*정보|"
    r"영업부문(?:에\s*대한\s*정보|\s*및\s*매출현황|\s*-\s*연결)?|부문별\s*보고|부문\s*정보)\s*"
    r"(\(연결\)|\(별도\))?\s*$"
)
_NEXT_NOTE = re.compile(r"(?m)^\s*(\d{1,2})\.\s+\S")
# 단일부문 선언 (다양한 표현: '하나의 보고 부문', '단일의 영업', '보고부문을 가지고')
# 단일부문 '선언' (과탐 방지 — 반드시 선언 맥락: 가지/보유/영위/운영/수행/으로/공시하지않)
_SINGLE_DECL = re.compile(
    r"보고\s*부문이?\s*단일|하나의?\s*(영업|보고)\s*부문을?\s*(가지|보유|영위|구성|운영)|"
    r"단일\s*(사업|영업)\s*부문(으로|이며|이고|이라|을\s*영위|으로\s*운영|을\s*운영)|"
    r"단일부문(으로|이며|이고|이라)|부문별?\s*정보를?\s*(공시|기재)하지\s*않|"
    r"단일의?\s*영업을?\s*(수행|영위)|단일\s*사업부문으로\s*운영"
)

# 세그먼트 헤더 수집을 멈추는 프로즈 divider (부문명 vs 제품설명·지표행 경계)
_HEADER_STOP = ("각 보고부문이", "보고부문을 식별", "각 부문의", "각 영업부문", "부문에 대한 정보의 성격")
# 지표행 라벨(부문명 아님) — 헤더에서 제외
_METRIC_ROW_NOISE = {"유ㆍ무형 감가상각비", "유·무형 감가상각비", "감가상각비", "무형자산상각비", "감가상각비및무형자산상각비",
                     "자산", "부채", "순매출액", "순매출액 합계", "내부거래", "부문간수익", "부문간 수익",
                     "부문자산", "부문부채", "자본적지출", "이자수익", "이자비용", "법인세비용", "총자산", "총부채",
                     "매출총이익", "판매비와관리비", "지분법손익", "수익(매출액)", "재화", "용역의 제공", "재화의 판매",
                     "주요 고객", "완성차업체 등", "수익", "매출", "매 출", "외부고객 매출", "내부고객 매출",
                     "외부매출", "외부매출액", "고객 매출", "외부고객으로부터의 매출", "총매출액", "순매출액",
                     "자 산", "부 채", "자 본", "총 자산", "총 부채", "매출 및 영업수익", "영업 수익"}


@dataclass
class SegmentProfit:
    status: str = EXTRACTION_FAILED
    source: str = ""            # note | body | none
    profit_metric: str = ""     # 뽑은 지표명 병기
    revenue_metric: str = ""
    unit: str = ""
    segments: list = field(default_factory=list)   # [{name, revenue, profit}]
    adjustments: list = field(default_factory=list)  # 조정/합계 열 (부문 아님)
    note_source: str = ""       # 연결/별도
    anchor: str = ""            # 매칭된 note-title
    na_reason: str = ""       # 사용자 문면(한국어 서술) — 내부 코드 금지
    na_code: str = ""         # 진단용 식별자(로그·관측성 전용)
    raw_value_counts: dict = field(default_factory=dict)
    cross_conflict: bool = False   # 본문표 vs 주석표 부문명 불일치(지주사류) → 신뢰불가, 후보반환
    selection_method: str = ""     # text_anchor | code:consolidated | code:separate — 구간을 어떻게 짚었나
    period_label: str = ""         # 격자가 읽은 부문 열의 기간 말(「3개월」「누계」…). 못 읽으면 빈 문자열
    period_columns: list = field(default_factory=list)   # 표에 있는 기간 열 전체(읽지 않은 열 포함)


def find_segment_note_region(note_full_text: str) -> tuple[Optional[str], Optional[str]]:
    """full 주석에서 note-title 앵커 → 다음 번호주석 경계까지 세그먼트 표 구간 반환.

    반환 (anchor_title, region_text) 또는 (None, None).
    회계정책 문단('2.x 영업부문 ... (주석 N 참조)')은 (연결) 꼬리표/표마커 부재로 자연 배제.
    """
    matches = list(_NOTE_ANCHOR.finditer(note_full_text))
    if not matches:
        return None, None
    # 여러 매치면 실제 데이터표(표마커 '영업부문에 대한 공시'+숫자 다수)를 가진 마지막을 우선
    best = None
    for m in matches:
        start = m.end()
        nxt = _NEXT_NOTE.search(note_full_text, start + 1)
        end = nxt.start() if nxt else min(len(note_full_text), start + 40000)
        region = note_full_text[m.start():end]
        # 표 존재 게이트: 단위 + 지표라벨 + 숫자행 다수
        has_unit = "(단위" in region
        has_metric = any(lb in region for lb in (PROFIT_LABELS + REVENUE_LABELS))
        numrows = len(re.findall(r"[\d,]{4,}", region))
        if has_unit and has_metric and numrows >= 6:
            best = (m.group(0).strip(), region)  # 마지막 유효 매치로 갱신
    if best:
        return best
    # 표게이트 실패 — 앵커는 있으나 표 없음(정책문단만) → None
    return None, None


def find_body_segment_region(biz_content_text: str) -> tuple[Optional[str], Optional[str]]:
    """본문(II.사업의 내용)의 '사업부문별 요약 재무현황/재무정보' 표 구간(첫 연도블록).

    반환 (anchor_title, region) 또는 (None, None). 주석보다 우선(fallback ①).
    """
    m = _BODY_ANCHOR.search(biz_content_text or "")
    if not m:
        return None, None
    start = m.end()
    # 첫 연도블록 다음('(2)'/'② 제N기') 경계까지, 없으면 8000자
    nxt = _BODY_YEAR.search(biz_content_text, start + 200)
    end = nxt.start() if nxt else min(len(biz_content_text), start + 8000)
    region = biz_content_text[m.start():end]
    # 표 존재 게이트
    has_unit = "(단위" in region
    has_metric = any(lb in region for lb in (PROFIT_LABELS + REVENUE_LABELS))
    numrows = len(re.findall(r"[\d,]{4,}", region))
    if has_unit and has_metric and numrows >= 4:
        return m.group(0).strip(), region
    return None, None


_YEAR_MARK = re.compile(r"^제\s*\d+\s*[\(（기]|^\(\d+\)|^[①②③④⑤]")
# 값-유사 라인: 숫자 / 퍼센트 / 대시 placeholder (표 데이터 셀)
_VALUE_LINE = re.compile(r"^\(?\s*[△▲-]?\s*[\d,]+\.?\d*\s*%?\s*\)?$|^-$|^\s*-\s*$")


def _first_data_row_line(lines: list[str]) -> int:
    """첫 '데이터행'(라벨 라인 직후 값 라인 ≥2개)의 라벨 라인 인덱스. 헤더블록 경계."""
    def is_num(s):
        return _VALUE_LINE.match(s.strip()) is not None
    for i in range(len(lines) - 1):
        t = lines[i].strip()
        if not t or is_num(t):
            continue
        # i 직후의 (빈줄 스킵) 숫자 라인 개수
        cnt = 0
        j = i + 1
        while j < len(lines) and cnt < 2:
            s = lines[j].strip()
            if s == "":
                j += 1
                continue
            if is_num(s):
                cnt += 1
                j += 1
            else:
                break
        if cnt >= 2:
            return i
    return len(lines)


def _extract_headers(region: str) -> list[str]:
    """세그먼트 표 헤더에서 부문명 추출 — 구조적: 첫 데이터행 전 헤더블록의 짧은 비-noise 토큰.

    부문명=열헤더(뒤에 숫자 없음) vs 지표라벨=행(뒤에 숫자 run) 구조를 이용해 지표라벨 누출 차단.
    """
    unit_pos = region.find("(단위")
    scan = region[unit_pos:] if unit_pos >= 0 else region
    lines = scan.split("\n")
    stop_idx = _first_data_row_line(lines)
    head_lines = lines[:stop_idx]
    # 프로즈 divider도 추가 상한
    for di, line in enumerate(head_lines):
        if any(div in line for div in _HEADER_STOP):
            head_lines = head_lines[:di]
            break
    metric_tokens = set(REVENUE_LABELS) | set(PROFIT_LABELS) | _METRIC_ROW_NOISE
    names: list[str] = []
    for line in head_lines:
        t = line.strip()
        if not t or t in _HEADER_NOISE or t in metric_tokens:
            continue
        if _VALUE_LINE.match(t) or _YEAR_MARK.match(t) or t.endswith("%"):
            continue
        if _AGG_RE.search(t) or _NONSEG_RE.search(t) or _DESC_RE.search(t):   # 집계·컬럼머리·연도·회사명·설명문 배제('기타부문'은 통과)
            continue
        if len(t) > 22:   # 장문 서술·제품설명 제외
            continue
        if t.startswith("(단위") or t.startswith("(") or t in ("당기", "전기", "제품", "상품", "용역", "-"):
            continue
        if t not in names:
            names.append(t)
    # 잔여부문(기타/공통)은 관례상 표의 마지막 열 → 헤더 순서를 값 순서에 맞춰 뒤로 이동
    residual = [n for n in names if n in _RESIDUAL_SEG or (("기타" in n or "공통" in n) and len(n) <= 10)]
    main = [n for n in names if n not in residual]
    return main + residual


_RESIDUAL_SEG = {"기타", "기타부문", "공통부문", "공통", "기타 부문", "공통 및 기타", "공통부문 및 기타", "기타 및 조정"}


_PERIOD_MARK = re.compile(r"제\s*\d+\s*기|전\s*기\b")


def _scope_region(region: str) -> str:
    """metric 스캔 범위 축소 → 당기 블록만: (1) 2번째 '(단위' (2) 2번째 기간마커(제N기/전기)
    (3) '주요 고객에 대한 공시' 이후 절단(고객표 매출 오추출 방지). 가장 이른 절단점 채택."""
    scan = region
    cut = len(scan)
    # 2번째 '(단위'
    u1 = scan.find("(단위")
    if u1 >= 0:
        u2 = scan.find("(단위", u1 + 4)
        if u2 > 0:
            cut = min(cut, u2)
    # 2번째 기간마커(당기 다음 전기) — 단, 마커가 멀리 떨어진 '세로 기간블록'일 때만.
    # 전치표는 제56/55/54기가 인접한 '열 헤더'라 자르면 안 됨(gap<150).
    pms = list(_PERIOD_MARK.finditer(scan))
    if len(pms) >= 2 and pms[1].start() - pms[0].start() > 150:
        cut = min(cut, pms[1].start())
    # 주요 고객 공시
    for mk in ("주요 고객에 대한 공시", "주요고객에 대한 공시", "주요 고객에 관한", "주요고객"):
        p = scan.find(mk)
        if p >= 0:
            cut = min(cut, p)
            break
    return scan[:cut]


_DASH_CELL = re.compile(r"^[-－–—]$")   # 단독 dash 셀(값 없음 자리표시자). 260723 캐시 49건 실측은 ASCII '-'만.


def _collect_metric_row(region: str, label: str, dash_zero: bool = False) -> list[float]:
    """지표 라벨 라인 직후 연속 값행(숫자, %는 스킵)을 리스트로.

    dash_zero=True(세그먼트 표 경로 전용): 행 중간 단독 '-'를 0.0으로 유지해 열 정렬 보존 —
    dash에서 끊으면 한화 FY2024류(조선업 열 '-')가 9부문 중 앞 3부문만 값이 잡히는 부분추출이 됨.
    단, 실숫자가 하나도 없으면(전부 dash 행) 빈 리스트 — 전부-0 유령행 방지.
    ⚠ 금액/비중 교차표(스트림에 % 셀 존재)에서는 dash_zero를 자동 비활성(260723 리뷰) —
    비중 열의 dash는 % 마커가 없어 금액 0.0으로 오인되고, 열이 밀린 오답이 검산 인증까지
    받는 채널이 재현됨. 텍스트만으로 dash의 소속 열을 판별할 수 없으므로 종전 break로
    보수 후퇴(부분수집 → 검산 불가 → 게이트가 후보 강등).
    _find_row_values(rnd·backlog·customers)는 기본 False 유지 — vals[0]이 금액이라 dash→0.0이면
    '값 없음(None)'이 '0원'으로 둔갑한다."""
    pat = re.compile(r"(?m)^\s*" + re.escape(label) + r"\s*$")
    m = pat.search(region)
    if not m:
        return []
    lines = region[m.end():].split("\n")[1:]
    if dash_zero:
        # 사전 스캔(메인 루프의 종료 조건 미러): 값 스트림 안에 % 셀이 하나라도 있으면 교차표 → 비활성
        for line in lines:
            t = line.strip()
            if t == "":
                continue
            if t.endswith("%"):
                dash_zero = False
                break
            if parse_number(t) is None and not _DASH_CELL.match(t):
                break  # 스트림 종료 — 이 지점까지 % 없음
    vals: list[float] = []
    has_real = False
    for line in lines:
        s = line.strip()
        if s == "" or s.endswith("%"):   # 빈줄·비중% 스킵(금액/비중 교차표)
            continue
        v = parse_number(s)
        if v is None:
            if dash_zero and _DASH_CELL.match(s):
                vals.append(0.0)
                continue
            break
        has_real = True
        vals.append(v)
    if dash_zero and not has_real:
        return []
    return vals


_GEO_TOKENS = {"한국", "국내", "국외", "해외", "유럽", "미주", "미국", "북미", "중남미", "아시아", "중국",
               "일본", "유럽연합", "동남아", "중동", "아프리카", "대양주", "기타지역", "지역"}


def _seg_count_by_sum(vals: list[float], k_hint: int) -> tuple[int, bool]:
    """부문 개수 확정: sum(vals[:k]) ≈ 이후 값(부문합계/총계)인 k. k_hint 우선, ±2 탐색.
    반환 (k, validated). validated=False면 정렬 미검증."""
    if len(vals) < 2 or k_hint < 1:
        return k_hint, False

    def ok(k):
        if k < 1 or k >= len(vals):
            return False
        s = sum(vals[:k])
        return any(a != 0 and abs(s - a) <= max(abs(a), 1) * 0.02 for a in vals[k:k + 3])

    if ok(k_hint):
        return k_hint, True
    for k in range(max(1, k_hint - 2), min(len(vals), k_hint + 3)):
        if ok(k):
            return k, True
    return k_hint, False


def _is_transposed(region: str) -> bool:
    """전치표(부문=행, 지표 라벨이 부문마다 반복) 감지 — 같은 지표 라벨이 ≥2회 단독 등장."""
    for lb in REVENUE_LABELS + PROFIT_LABELS:
        if len(re.findall(r"(?m)^\s*" + re.escape(lb) + r"\s*$", region)) >= 2:
            return True
    return False


_TRANS_METRIC = set(REVENUE_LABELS) | set(PROFIT_LABELS) | _METRIC_ROW_NOISE | {
    "총자산", "자산", "부채", "구분", "구 분", "금 액", "비 중", "금액", "비중", "총부문수익"}


def _parse_transposed(region: str) -> list[dict]:
    """전치표: [부문명 → 매출액/영업이익 행] 블록 순회. 부문명 직후 첫 지표행 값(당기 금액)."""
    lines = [l.strip() for l in region.split("\n")]

    def first_val(i):
        for j in range(i + 1, min(i + 4, len(lines))):
            v = parse_number(lines[j])
            if v is not None:
                return v
        return None

    order, data, cur = [], {}, None
    for i, t in enumerate(lines):
        if not t:
            continue
        if t in REVENUE_LABELS:
            if cur:
                data.setdefault(cur, {}).setdefault("revenue", first_val(i))
            continue
        if t in PROFIT_LABELS:
            if cur:
                data.setdefault(cur, {}).setdefault("profit", first_val(i))
            continue
        # 부문명 후보
        if (not _VALUE_LINE.match(t) and not t.endswith("%") and t not in _TRANS_METRIC
                and not _AGG_RE.search(t) and not _NONSEG_RE.search(t) and not _DESC_RE.search(t)
                and len(t) <= 22 and t not in _HEADER_NOISE):
            cur = t
            if t not in order:
                order.append(t)
    return [{"name": n, "revenue": data[n].get("revenue"), "profit": data[n].get("profit")}
            for n in order if data.get(n)]


def _clean_segments(segments: list[dict]) -> tuple[list[dict], bool]:
    """이름 기반 누출 제거(설명문·집계·컬럼머리) + '압도적 값' 안전망. 반환 (segments, ok).

    값 기반 총계제거는 위험(주력부문이 소부문 합과 우연히 일치 — LG엔솔) → 이름으로만 제거하고,
    한 세그먼트 값이 나머지 '전부'의 합보다 크면(실부문 불가능) 총계누출로 보고 FAILED 강등.
    """
    segs = [dict(s) for s in segments
            if not _DESC_RE.search(s.get("name", ""))
            and not _AGG_RE.search(s.get("name", ""))
            and not _NONSEG_RE.search(s.get("name", ""))]

    # 부문합계 누출: '설명형 이름' + '값이 나머지 부문 합과 일치' 둘 다일 때만 제거.
    # (LG엔솔은 값이 합과 우연히 비슷해도 이름이 정식이라 안전, 고려아연은 이름은 서술형이나 값이 합 아님)
    def _desc_like(name):
        return bool(re.search(r"제조|판매|공사|및|등|[,，]", name))

    for key in ("revenue", "profit"):
        changed = True
        while changed and len(segs) >= 3:
            changed = False
            vals = [(i, s[key]) for i, s in enumerate(segs) if s.get(key) is not None]
            if len(vals) < 3:
                break
            for i, v in vals:
                others = sum(x for j, x in vals if j != i)
                if v != 0 and abs(v - others) <= max(abs(v), 1) * 0.02 and _desc_like(segs[i].get("name", "")):
                    del segs[i]
                    changed = True
                    break
    return segs, len(segs) >= 1


_SEG_CONCEPT = "부문별_보고"
# 폼 게이트(금융·REIT) 문면 — 코드(form_*_not_supported_v1)는 na_code 로만 남긴다.
# 네 필드(부문·연구개발·수주·주요고객)가 함께 쓰므로 항목명을 박지 않는다 — 라벨이 이미 말한다.
_UNSUPPORTED_FORM_KO = "금융·REIT 서식에는 이 항목의 표가 없습니다(영업의 현황·재무건전성으로 공시)"
_TG_OPEN = re.compile(r"<TABLE-GROUP\b[^>]*>", re.I)
_TG_TOK = re.compile(r"<(/?)TABLE-GROUP\b", re.I)
_TITLE_IN = re.compile(r"<TITLE[^>]*>(.*?)</TITLE>", re.S | re.I)
# 새 경로 전용 거부 패턴 — 공용 가드(_NONSEG_RE·_GEO_TOKENS)는 건드리지 않는다.
# 공용 가드를 넓히면 기존 성공 경로가 함께 줄어든다(실측: 150→144).
_CODE_REJECT_NAME = re.compile(r"단\s*위\s*[:：]|^\(단위|^주요\s*거래선|^거래선|^매출처|^\d{1,2}[-.]")


def _table_group_bounds(html: str, aclass: str) -> Optional[tuple[int, int]]:
    """ACLASS 로 표그룹을 찾아 여닫이 스택으로 (start, end) 오프셋 반환. 없으면 None.

    블록 경계가 원문에 명시돼 있으므로 '다음 제목까지'를 추정할 필요가 없다 —
    과잉 포함도, 고정 창 절단도 생기지 않는다.
    """
    for m in _TG_OPEN.finditer(html):
        if f'ACLASS="{aclass}"' not in m.group(0):
            continue
        depth = 0
        for tk in _TG_TOK.finditer(html, m.start()):
            depth += -1 if tk.group(1) else 1
            if depth == 0:
                return m.start(), tk.end()
        return m.start(), len(html)
    return None


def _table_group_span(html: str, aclass: str) -> str:
    """ACLASS 로 표그룹을 찾아 그 블록 문자열만 반환. 없으면 ''."""
    b = _table_group_bounds(html, aclass)
    return html[b[0]:b[1]] if b else ""


def render_segment_note_md_by_code(full_html: str) -> tuple[Optional[str], str]:
    """표준 서식 식별자로 부문 주석 블록만 정확히 떠서 마크다운으로. 반환 (md, reason).

    기존 폴백은 제목 위치에서 고정 55,000자를 떠오므로 뒤 주석이 섞여 들어온다
    (실측 46건 중 8건 혼입 — 최대 6개 주석). 블록 경계를 쓰면 그 혼입이 사라지고
    반대 방향의 고정창 절단 위험도 없어진다.
    md 가 None 이면 호출측은 기존 폴백을 그대로 쓴다(단조 안전).
    """
    if not full_html:
        return None, "no_html"
    from open_proxy_mcp.services import coordinate_map
    from open_proxy_mcp.services.segment_candidates import _md_has_data_rows, _render_html_region_md

    spec = coordinate_map.concept(_SEG_CONCEPT)
    if not spec:
        return None, "map_not_loaded" if not coordinate_map.load()["loaded"] else "concept_missing"
    must = spec.get("title_must_contain") or []
    reason = "code_not_present"
    for key in ("consolidated", "separate"):
        aclass = spec.get(key)
        if not aclass:
            continue
        b = _table_group_bounds(full_html, aclass)
        if not b:
            continue
        tm = _TITLE_IN.search(full_html[b[0]:b[1]])
        title = re.sub(r"<[^>]+>|\s+", " ", tm.group(1)).strip() if tm else ""
        if must and not any(tok in title for tok in must):
            reason = f"title_mismatch:{title[:40]}"
            continue
        md = _render_html_region_md(full_html, b[0], b[1])
        if md and md.strip():
            # **확정된 구간은 버리지 않는다.** 숫자 행이 적어도(단일부문 REIT 등) 원문을 넘긴다 —
            # 게이트는 라벨만 낮추고 내용을 폐기하지 않는다(원칙: 구간 확정 = 반환 보장).
            # 실측: 이 게이트가 「3. 영업부문 (연결)」을 정확히 짚은 REIT 2건을 통째로 버렸다.
            return md, f"code:{key}" + ("" if _md_has_data_rows(md) else "+low_rows")
        reason = "empty_render"
    return None, reason


def find_segment_note_region_by_code(note_html: str) -> tuple[Optional[str], Optional[str], str]:
    """텍스트 앵커 실패 시에만 쓰는 2차 경로 — 표준 서식 식별자로 부문 주석 블록을 짚는다.

    반환 (title, region_text, reason). 채택 못 하면 (None, None, 이유)로, 이유를 호출측이
    진단에 남긴다(무표시 열화 금지).

    **제목 검증 필수**: 식별자가 부문 표가 아닌 블록에 붙은 작성사가 실재한다
    (실측 「20-2. 주요 고객」·「22. 수익(매출)」). 검증 없이 채택하면 엉뚱한 표를 읽는다.
    """
    if not note_html:
        return None, None, "no_html"
    from open_proxy_mcp.services import coordinate_map

    spec = coordinate_map.concept(_SEG_CONCEPT)
    if not spec:
        return None, None, ("map_not_loaded" if not coordinate_map.load()["loaded"]
                            else "concept_missing")
    must = spec.get("title_must_contain") or []
    rejected = ""
    for key in ("consolidated", "separate"):
        aclass = spec.get(key)
        if not aclass:
            continue
        block = _table_group_span(note_html, aclass)
        if not block:
            continue
        tm = _TITLE_IN.search(block)
        title = re.sub(r"<[^>]+>|\s+", " ", tm.group(1)).strip() if tm else ""
        if must and not any(tok in title for tok in must):
            rejected = f"title_mismatch:{title[:40]}"
            continue
        region = html_to_text(block)
        if not region.strip():
            rejected = "empty_region"
            continue
        return title, region, f"code:{key}"
    return None, None, rejected or "code_not_present"


def _code_path_acceptable(sp: "SegmentProfit", title: str) -> str:
    """새 경로 결과를 채택할지 판정. 통과면 "", 아니면 거부 이유.

    공용 가드보다 엄격하게 잡는다 — 새 경로가 만드는 오탐을 기존 경로에 전가하지 않기 위함.
    실측 근거(거부해야 하는 것): 지역표(동국제강 대한민국·외국·아메리카), 주석 제목이
    부문명으로 잡힘(삼진제약 「26. 영업부문」), 종속회사명 1건(삼천당제약 SCD JAPAN).
    """
    names = [str(s.get("name", "")).strip() for s in (sp.segments or [])]
    names = [n for n in names if n]
    if not names:
        return "no_segments"
    if any(_CODE_REJECT_NAME.search(n) for n in names):
        return "name_pattern"
    tnorm = re.sub(r"\s+", "", title)
    if any(re.sub(r"\s+", "", n) and re.sub(r"\s+", "", n) in tnorm for n in names):
        return "name_is_title"          # 제목 조각이 부문명으로 잡힌 경우
    core = [n for n in names if n not in _RESIDUAL_SEG]
    if core and all(n in _GEO_TOKENS or n.rstrip("지역") in _GEO_TOKENS
                    or n in {"대한민국", "외국", "아메리카", "기타 국가", "기타국가"} for n in core):
        return "geographic_only"
    if len(core) < 2:
        return "single_segment_unreliable"   # 실측 1부문 결과 2건 모두 오답이었다
    return ""


# 식별자 경로가 남기는 사유 코드 → 사용자 문면. **코드는 na_code(진단)에만 남긴다.**
# 260802 실측: `map_not_loaded` 가 「…아래 원문에서 직접 확인하세요 map_not_loaded」처럼
# 사람이 읽는 문장 끝에 그대로 붙어 나갔다(삼성증권 revenue_breakdown, 67ecb5ce 이후 상시).
# 모르는 코드는 **빈 문자열**로 떨군다 — `get(code, code)` 로 두면 새 코드가 그대로 다시 샌다.
_CODE_REASON_KO = {
    "no_html": "부문 주석 원문을 받지 못했습니다",
    "map_not_loaded": "부문 좌표 맵을 불러오지 못했습니다",
    "concept_missing": "부문 좌표 맵에 영업부문 항목이 없습니다",
    "code_not_present": "원문에 표준 서식의 부문 표 식별자가 없습니다",
    "empty_region": "식별자로 짚은 구간이 비어 있습니다",
    "empty_render": "식별자로 짚은 구간을 표로 옮기지 못했습니다",
    "code:consolidated": "연결 기준 부문 주석 구간을 짚었습니다",
    "code:separate": "별도 기준 부문 주석 구간을 짚었습니다",
}
# 식별자로 표를 찾고도 채택하지 않은 이유 — 이쪽은 원문에 대한 정보라 읽는 사람에게 쓸모가 있다.
_CODE_REJECT_KO = {
    "parse_failed": "표를 값으로 읽지 못했습니다",
    "no_segments": "부문명을 하나도 얻지 못했습니다",
    "name_pattern": "부문명 자리에 단위·거래처 표기가 들어 있습니다",
    "name_is_title": "제목 조각이 부문명으로 잡혔습니다",
    "geographic_only": "사업부문이 아니라 지역 구분이었습니다",
    "single_segment_unreliable": "부문이 하나뿐이라 그대로 믿을 수 없었습니다",
}


def code_reason_ko(code: str) -> str:
    """식별자 경로 사유 코드 → 한국어 한 문장. 모르는 코드는 ""(문장에 코드를 흘리지 않는다).

    합성 코드 두 가지를 함께 푼다 — `title_mismatch:{제목}` · `{base}/rejected:{거부사유}`.
    """
    code = (code or "").strip()
    if not code:
        return ""
    base, sep, rej = code.partition("/rejected:")
    if sep:
        why = _CODE_REJECT_KO.get(rej, "")
        return "식별자로 찾은 표를 채택하지 않았습니다" + (f" — {why}" if why else "")
    if base.startswith("title_mismatch:"):
        title = base.split(":", 1)[1].strip()
        return ("표준 서식 식별자가 부문 표가 아닌 구간"
                + (f"(「{title}」)" if title else "") + "에 붙어 있습니다")
    return _CODE_REASON_KO.get(base, "")


_MD_NOTE = ("아래는 영업부문 주석(K-IFRS 1108) 원문을 마크다운으로 옮긴 것입니다. "
            "여기서 사업부문별 매출·영업이익을 읽으세요. 합계/조정/부문간/미배분 열·행은 제외.")

# 부문이 '없는' 이유를 가르는 독립 판정. 조합형으로 쓴다 — 표현 변형마다 대안을 덧붙이면
# 목록이 끝없이 늘고 놓치는 표현이 계속 생긴다(실측: 「단일의 보고부문으로 구성되어」·
# 「하나의 영업부문으로 분류되기」·「단일 부문으로 사업을 수행」이 모두 기존 목록에서 누락).
_ONE_SEG_SUBJ = r"(?:단일|하나)\s*의?\s*(?:사업|영업|보고)?\s*부문"
_ONE_SEG_VERB = r"(?:구성|분류|결정|운영|영위|수행|보유|가지|해당|이며|이고|입니다|합니다|이다|으로|로)"
_ONE_SEGMENT = re.compile(_ONE_SEG_SUBJ + r"[^.。\n]{0,40}?" + _ONE_SEG_VERB)
# 부정문 제외 — 「단일 부문이 아니며」·「단일부문이 아닌」·「아님」
# 한글은 음절 블록이라 '아니'가 '아닌'을 포함하지 않는다(닌 ≠ 니) → 종성별로 열거해야 한다.
# '않·없'은 넣지 않는다 — 「단일 보고부문으로 결정하였으며 별도 공시는 없습니다」를 부정문으로 오판한다.
_ONE_SEG_NEG = re.compile(_ONE_SEG_SUBJ + r"[^.。\n]{0,12}?아[니닌님]")
# 주석 자체를 생략한 경우(분기보고서 등) — 데이터 미수집이지 파싱 실패가 아니다
_NOTE_OMITTED = re.compile(r"해당\s*사항\s*(?:이)?\s*없|기재하지\s*않|작성\s*대상\s*기간\s*현재\s*해당")


def _quote(text: str, m: re.Match, span: int = 70) -> str:
    """판정 근거를 원문 인용으로 남긴다 — 라벨만 주면 사용자가 검증할 수 없다.

    인용은 **문장 시작부터** 자른다. 고정 오프셋으로 자르면 「'에 따른 보고부문이…」처럼
    말 중간에서 시작해 읽을 수 없다.
    """
    head = text[max(0, m.start() - 120):m.start()]
    cut = max(head.rfind("."), head.rfind("。"), head.rfind("\n"), head.rfind(")"))
    s = m.start() - (len(head) - cut - 1) if cut >= 0 else max(0, m.start() - 12)
    out = re.sub(r"\s+", " ", text[max(0, s):m.end() + span]).strip()
    return (out[:110].rsplit(" ", 1)[0] + "…") if len(out) > 110 else out


def classify_absence(note_text: str, biz_text: str = "") -> Optional[tuple[str, str]]:
    """부문 데이터가 없을 때 '왜 없는가'를 판정. 반환 (status, 근거 인용) 또는 None(불명).

    None 을 돌려주는 것이 중요하다 — 모르는 것을 '단일부문 추정'으로 단정하면 오진이 조용히 나간다.
    """
    for src in (note_text or "", biz_text or ""):
        if not src:
            continue
        m = _ONE_SEGMENT.search(src)
        if m and not _ONE_SEG_NEG.search(src[max(0, m.start() - 20):m.end() + 20]):
            return NOT_APPLICABLE, f"단일부문 선언 — 「{_quote(src, m)}」"
    body = re.sub(r"^\s*\d+\.\s*[^\n]*\n", "", note_text or "", count=1)   # 첫 줄(구간 제목) 제외
    if len(re.sub(r"\s+", "", body)) < 120:
        m = _NOTE_OMITTED.search(note_text or "")
        if m:
            return NOT_COLLECTED, f"주석 미기재 — 「{_quote(note_text, m, 30)}」"
        if len(re.sub(r"\s+", "", note_text or "")) < 60:
            return NOT_COLLECTED, "주석 구간이 비어 있음(분기보고서 생략 등)"
    return None


def build_segment_fallback(full_html: str, na_reason: str = "",
                           note_text: str = "", biz_text: str = "",
                           na_code: str = "") -> tuple[dict, str]:
    """정형 파싱이 실패했을 때 무엇을 반환할지 결정. 반환 (segment dict, warning).

    설계(260718 사용자): '어느 표인지' 점수매기지 말고 영업부문 주석 구간을 통째로 마크다운으로
    넘겨 호출측 AI가 읽게 한다. 구간 확정이 되면 값 추출이 실패해도 정보는 잃지 않는다.

    순서 — ① 표준 서식 식별자로 블록 경계를 확정해 렌더(과잉·절단 없음)
           ② 실패 시 기존 제목+고정창 렌더 ③ 부문표 후보 신호가 있으면 II.사업의내용 마크다운
           ④ 그마저 없으면 후보표 raw ⑤ 부문 신호 전무면 N/A(단일부문 추정)

    live fetch 밖의 순수 함수로 둔다 — 캐시만으로 이 결정 전체를 검증할 수 있어야 한다
    (오케스트레이터 안에 있으면 검증 스크립트가 재구현하게 되고, 그 재구현이 곧 측정 오류가 된다).
    """
    from open_proxy_mcp.services.segment_candidates import (
        render_segment_note_markdown, render_biz_section_markdown, _md_has_data_rows,
        find_segment_candidates as _find_cands)

    note_md, md_method = render_segment_note_md_by_code(full_html)
    if not note_md:
        note_md = render_segment_note_markdown(full_html)
        md_method = "title_window" if note_md else md_method
    if note_md:
        return ({"status": "NEEDS_REVIEW", "source": "note_markdown",
                 "region": "연결 영업부문 주석", "note": _MD_NOTE,
                 "region_method": md_method, "segment_note_md": note_md}, "")
    cands = _find_cands(full_html)
    if cands:
        biz_md = render_biz_section_markdown(full_html)
        warn = "사업부문: 정형 저신뢰 → 원문 마크다운/후보 반환(호출측 추출)"
        if biz_md and _md_has_data_rows(biz_md):
            return ({"status": "NEEDS_REVIEW", "source": "biz_markdown",
                     "region": "II.사업의 내용", "note": _MD_NOTE,
                     "region_method": md_method, "segment_note_md": biz_md}, warn)
        return ({"status": "NEEDS_REVIEW", "source": "raw_candidates",
                 "note": "부문표 후보(상위)에서 사업부문별 매출·영업이익을 읽으세요. 합계/조정/총계 열 제외.",
                 "region_method": md_method, "candidates": cands[:5]}, warn)
    # 여기까지 오면 부문 원문이 없다 — '왜 없는지'를 근거와 함께 가른다.
    # 예전에는 무조건 NOT_APPLICABLE + "단일 영업부문 추정"이라 근거 없는 단정이 나갔다.
    cls = classify_absence(note_text, biz_text)
    if cls:
        st, why = cls
        return ({"status": st, "source": "none", "region_method": md_method, "na_reason": why}, "")
    return ({"status": EXTRACTION_FAILED, "source": "none", "region_method": md_method,
             "na_reason": na_reason or "사업부문 정보가 공시에 없거나 읽을 수 없는 형태입니다",
             "na_code": na_code or "absent_or_unparseable"},
            "사업부문: 부문 구간을 찾지 못했습니다(사유 불명)")


def parse_segment_table(anchor: str, region: str, note_source: str = "") -> SegmentProfit:
    """세그먼트 표 구간 → SegmentProfit. 전치/컬럼 자동감지 → 구조정렬 + 검증가드 + 총계누출 안전망."""
    sp = SegmentProfit(source="note", anchor=anchor, note_source=note_source)
    region = _scope_region(region)
    unit_name, _ = parse_unit(region)
    sp.unit = unit_name

    headers = _extract_headers(region)

    # 전치표 경로 — 컬럼 헤더가 2개 미만이고 지표라벨이 반복될 때만(부문=행 레이아웃)
    if len(headers) < 2 and _is_transposed(region):
        rev_label = next((lb for lb in REVENUE_LABELS if re.search(r"(?m)^\s*" + re.escape(lb) + r"\s*$", region)), "")
        prof_label = next((lb for lb in PROFIT_LABELS if re.search(r"(?m)^\s*" + re.escape(lb) + r"\s*$", region)), "")
        segs = _parse_transposed(region)
        segs, clean_ok = _clean_segments(segs)
        if clean_ok and len(segs) >= 1 and any(s.get("revenue") is not None or s.get("profit") is not None for s in segs):
            sp.revenue_metric, sp.profit_metric = rev_label, prof_label
            sp.segments = segs
            sp.raw_value_counts = {"transposed": len(segs)}
            sp.status = OK
            return sp
        sp.status = EXTRACTION_FAILED
        sp.na_reason = "부문 표를 값으로 읽지 못했습니다(세로형 표) — 아래 원문에서 직접 확인하세요"; sp.na_code = "transposed_parse_failed" if not clean_ok else "transposed_no_values"
        return sp
    rev_label = next((lb for lb in REVENUE_LABELS if re.search(r"(?m)^\s*" + re.escape(lb) + r"\s*$", region)), "")
    prof_label = next((lb for lb in PROFIT_LABELS if re.search(r"(?m)^\s*" + re.escape(lb) + r"\s*$", region)), "")
    sp.revenue_metric = rev_label
    sp.profit_metric = prof_label
    rev_vals = _collect_metric_row(region, rev_label, dash_zero=True) if rev_label else []
    prof_vals = _collect_metric_row(region, prof_label, dash_zero=True) if prof_label else []
    sp.raw_value_counts = {"headers": len(headers), "revenue": len(rev_vals), "profit": len(prof_vals)}

    if not headers or (not rev_vals and not prof_vals):
        sp.status = EXTRACTION_FAILED
        sp.na_reason = "부문 표의 머리행 또는 값을 읽지 못했습니다 — 아래 원문에서 직접 확인하세요"; sp.na_code = "no_headers_or_values"
        return sp

    # G2: 잔여부문(기타 등) 제외한 실부문이 전부 지역명이면 사업부문 아님 → NA(geographic_only)
    core_h = [h for h in headers if h not in _RESIDUAL_SEG]
    if core_h and all(h in _GEO_TOKENS or h.rstrip("지역") in _GEO_TOKENS for h in core_h):
        sp.status = NOT_APPLICABLE
        sp.na_reason = "사업부문이 아니라 지역별 표만 공시되어 있습니다"; sp.na_code = "geographic_only"
        sp.segments = []
        return sp

    k = len(headers)
    # 검증가드: 값이 헤더보다 많으면 sum≈부문합계로 k 확정. 매출 우선, 없으면 이익.
    guard_vals = rev_vals if len(rev_vals) > k else (prof_vals if len(prof_vals) > k else rev_vals or prof_vals)
    if len(guard_vals) > k:
        k2, validated = _seg_count_by_sum(guard_vals, k)
        if validated:
            k = k2
        else:
            # 정렬 미검증 + 초과값 존재 = 오정렬 위험 → 조용한 오답 대신 강등
            sp.status = EXTRACTION_FAILED
            sp.na_reason = "부문과 값의 대응을 검산하지 못했습니다 — 아래 원문에서 직접 확인하세요"; sp.na_code = "alignment_unverified"
            sp.segments = [{"name": h, "revenue": None, "profit": None} for h in headers]
            return sp

    headers = headers[:k]
    built = [{"name": name,
              "revenue": rev_vals[i] if i < len(rev_vals) else None,
              "profit": prof_vals[i] if i < len(prof_vals) else None}
             for i, name in enumerate(headers)]
    # 초과분(합계/조정) 분리 기록 — 기준은 부문명 개수(len(headers)): 검증 k가 부문명보다 크면
    # (한화 FY2024: 부문 9 + 연결조정 열 → k=10) 그 사이 조정열 값을 버리지 않고 excess에 보존해야
    # _segment_confident의 '부문합+조정 ≈ 총계' 검산이 성립한다.
    n_seg = len(headers)
    extra = {}
    if len(rev_vals) > n_seg:
        extra["revenue_excess"] = rev_vals[n_seg:]
    if len(prof_vals) > n_seg:
        extra["profit_excess"] = prof_vals[n_seg:]
    if extra:
        sp.adjustments = [extra]
    # 값기반 총계-누출 안전망 — 못 지운 총계가 남으면 강등(조용한 오답 금지)
    segs, clean_ok = _clean_segments(built)
    if not clean_ok or not segs:
        sp.status = EXTRACTION_FAILED
        sp.na_reason = "합계 행과 부문 행을 가려내지 못했습니다 — 아래 원문에서 직접 확인하세요"; sp.na_code = "total_leak_unresolved"
        sp.segments = built
        return sp
    sp.segments = segs
    sp.status = OK
    return sp


def extract_segment_profit(biz_content_text: str, note_full_text: str, note_source: str = "",
                           note_html: str = "") -> SegmentProfit:
    """3단 fallback: ①단일부문 선언 감지 ②note-title 재앵커 표 파싱 (본문 폴백은 P0-A에서).

    (현 단계: 주석 경로 우선 구현. 본문게시 폴백은 A필드 빌드 시 통합.)
    """
    # ① 본문게시 표 + ② 주석 표를 둘 다 파싱해 교차검증(get_document는 1콜에 둘 다 있어 추가비용 0).
    b_anchor, b_region = find_body_segment_region(biz_content_text or "")
    spb = parse_segment_table(b_anchor, b_region) if (b_anchor and b_region) else None
    if spb:
        spb.source = "body"
    n_anchor, n_region = find_segment_note_region(note_full_text or "")
    method, code_reason = "text_anchor", ""
    spn = parse_segment_table(n_anchor, n_region, note_source) if (n_anchor and n_region) else None
    if not (spn and spn.status == OK and spn.segments) and note_html:
        # 텍스트 앵커가 구간을 못 잡았거나 값을 못 뽑았을 때만 식별자 경로를 한 번 더 시도.
        c_anchor, c_region, code_reason = find_segment_note_region_by_code(note_html)
        if c_anchor and c_region:
            spc = parse_segment_table(c_anchor, c_region, note_source)
            reject = _code_path_acceptable(spc, c_anchor) if spc.status == OK else "parse_failed"
            if not reject:
                spn, n_anchor, method = spc, c_anchor, code_reason
            else:
                code_reason = f"{code_reason}/rejected:{reject}"
    if spn:
        spn.source = "note"
        spn.selection_method = method
        if code_reason and method == "text_anchor":
            # 코드는 진단 필드(na_code)로, 문장에는 한국어 문면만 — 260802 `map_not_loaded` 누출.
            spn.na_code = f"{spn.na_code}+{code_reason}" if spn.na_code else code_reason
            ko = code_reason_ko(code_reason)
            if ko:
                # 괄호로 곁말임을 표시한다 — 안 그러면 「…직접 확인하세요 · 좌표 맵을…」처럼
                # 행동 안내 뒤에 사유가 매달려 무엇을 하라는 문장인지 흐려진다.
                spn.na_reason = f"{spn.na_reason} ({ko})" if spn.na_reason else ko
    b_ok = bool(spb and spb.status == OK and spb.segments)
    n_ok = bool(spn and spn.status == OK and spn.segments)

    # 둘 다 부문표를 냈으면 부문명 대조 — 불일치(지주사가 본문에 자회사표를 실은 케이스)면 cross_conflict.
    if b_ok and n_ok:
        if _seg_names_agree(spb, spn):
            return spb                              # 동의 → 본문(값 동일, 선점)
        spn.cross_conflict = True                   # 불일치 → K-IFRS 1108 권위 주석 채택 + 충돌표시
        return spn                                  # (오케스트레이터가 충돌 시 후보반환으로 강등)
    if b_ok:
        return spb
    if n_ok:
        return spn
    # geographic_only 등 NA 선언(본문 우선)
    if spb and spb.status == NOT_APPLICABLE:
        return spb
    if spn and spn.status == NOT_APPLICABLE:
        return spn
    # ③ 표를 못 찾았을 때만 단일부문 '선언' 확인 → NA (다부문사는 위에서 이미 반환됨)
    _cls = classify_absence(note_full_text or "", biz_content_text or "")
    if _cls:
        return SegmentProfit(status=_cls[0], source="none", na_reason=_cls[1])
    if _SINGLE_DECL.search(note_full_text or "") or _SINGLE_DECL.search(biz_content_text or ""):
        return SegmentProfit(status=NOT_APPLICABLE, source="none", na_reason="사업부문이 하나뿐인 회사입니다", na_code="single_segment")
    if spn is not None:
        return spn        # 파싱 실패라도 주석 앵커·부분정보 보존 — 격자 재판독의 재료
    if n_anchor:          # 앵커는 찾았으나 표 게이트에서 걸러진 경우도 앵커만 보존
        return SegmentProfit(status=EXTRACTION_FAILED, source="note", anchor=n_anchor,
                             na_reason="부문 구간은 찾았으나 표를 값으로 읽지 못했습니다 — 아래 원문에서 직접 확인하세요", na_code="segment_table_parse_failed")
    return SegmentProfit(status=EXTRACTION_FAILED, source="none", na_reason="공시에서 사업부문 표를 찾지 못했습니다", na_code="no_segment_table_found")


def _norm_seg_name(nm: str) -> str:
    """부문명 정규화(대조용): 공백·부문/사업 접미사·괄호주석·대소문자 제거.

    접미사는 **긴 것부터** 제거한다 — 짧은 것("사업")을 먼저 지우면 긴 것("사업부")의
    제거가 영원히 도달 불가능해져 잔여가 남는다(260723 리뷰: '전지사업부'→'전지부'로
    남아 담당부문 매핑 miss + 연도 간 시계열 동치 실패).
    """
    nm = re.sub(r"[\(（*].*", "", nm)                 # 괄호주석·별표 이후 제거
    nm = nm.replace(" ", "")
    for suffix in ("사업부문", "사업부", "부문", "사업"):
        nm = nm.replace(suffix, "")
    return nm.strip().lower()


def _seg_names_agree(a: "SegmentProfit", b: "SegmentProfit", thr: float = 0.6) -> bool:
    """두 부문 리스트의 부문명 집합이 thr 이상 겹치면 동의로 본다."""
    na = {_norm_seg_name(s.get("name", "")) for s in a.segments if s.get("name")}
    nb = {_norm_seg_name(s.get("name", "")) for s in b.segments if s.get("name")}
    na.discard(""); nb.discard("")
    if not na or not nb:
        return False
    return len(na & nb) >= min(len(na), len(nb)) * thr


# ── A필드 추출기 (본문/주석) ──
UNSUPPORTED_FORM = "UNSUPPORTED_FORM"


def _find_row_values(text: str, labels: list[str]) -> tuple[str, list[float]]:
    """라벨 화이트리스트 중 본문에 한 줄로 존재하는 첫 라벨의 직후 값행."""
    for lb in labels:
        if re.search(r"(?m)^\s*" + re.escape(lb) + r"\s*$", text):
            return lb, _collect_metric_row(text, lb)
    return "", []


def extract_rnd(biz_content_text: str) -> dict:
    """연구개발비용(총계·당기) + 매출대비 비율. 소절6 '[연구개발비용]' 표."""
    t = biz_content_text or ""
    lb, vals = _find_row_values(t, ["연구개발비용 총계", "연구개발비용계", "연구개발비용 계", "연구개발비 총계"])
    amount = vals[0] if vals else None
    # 비율: '연구개발비 / 매출액 비율' 직후 % 또는 숫자
    ratio = None
    rm = re.search(r"연구개발비\s*/?\s*매출액\s*비율", t)
    if rm:
        for line in t[rm.end():].split("\n")[1:8]:
            s = line.strip()
            m = re.match(r"\(?([\d,]+\.?\d*)\s*%?\)?$", s)
            if m:
                try:
                    ratio = float(m.group(1).replace(",", ""))
                except ValueError:
                    pass
                break
    if amount is None and ratio is None:
        return {"status": NOT_APPLICABLE, "na_reason": "연구개발비 표를 찾지 못했습니다",
                "na_code": "no_rnd_table"}
    return {"status": OK, "amount": amount, "unit": parse_unit(t[:2000])[0] if amount else None,
            "ratio_to_sales_pct": ratio, "label": lb}


def extract_backlog(biz_content_text: str) -> dict:
    """수주잔고(있으면). 소절4 수주상황. 있음/해당없음 이분."""
    t = biz_content_text or ""
    if re.search(r"수주(에 의한 생산|생산에 의한).{0,20}(아니|없|해당\s*없)", t) or \
       re.search(r"수주\s*상황.{0,60}해당\s*(사항\s*)?없", t):
        return {"status": NOT_APPLICABLE, "na_reason": "수주에 의한 생산이 아니라고 공시했습니다",
                "na_code": "not_order_based"}
    lb, vals = _find_row_values(t, ["수주잔고", "수주잔액", "수주총액"])
    if not vals:
        m = re.search(r"수주\s*(잔고|잔액|총액)", t)
        if not m:
            return {"status": NOT_APPLICABLE, "na_reason": "수주잔고 표기가 없습니다",
                    "na_code": "no_backlog"}
        return {"status": OK, "present": True, "values": None, "note": "수주 언급 존재(표 미파싱)"}
    return {"status": OK, "present": True, "label": lb, "values": vals[:6],
            "unit": parse_unit(t[:3000])[0]}


def _seg_chapter(source: str) -> str:
    """`source` 는 어느 층에서 표를 얻었는지다 — note / note_grid / body / body_grid.
    접두로 판별한다: 정확일치 맵으로 두면 격자 경로(`note_grid`)가 빠져 장(章)이 빈
    「원문 위치:  → 37. 부문정보」가 나간다(260802 파일럿 실측)."""
    s = (source or "").lower()
    if s.startswith("note"):
        return "III. 재무에 관한 사항 — 재무제표 주석"
    if s.startswith("body"):
        return "II. 사업의 내용"
    return ""


def _seg_basis(note_source: str, anchor: str) -> str:
    """연결/별도만 뽑는다. `note_source` 는 「연결재무제표 주석」 같은 라벨이라 그대로 쓰면
    「연결재무제표 주석 기준」처럼 어색해진다. 라벨에 없으면 절 제목에서 찾는다."""
    for text in (note_source or "", anchor or ""):
        if "연결" in text:
            return "연결"
        if "별도" in text:
            return "별도"
    return ""


def _seg_source_location(sp: "SegmentProfit") -> dict | None:
    """부문 표가 **이 회사 원문의 어느 절**에서 나왔는지. 파서는 절 제목(anchor)을 이미
    알고 있었는데 payload 에 안 실어 읽는 쪽이 원문을 못 찾았다(260802 파일럿에서 발견).
    지역별(segment_grid.source_location)과 같은 모양으로 맞춘다."""
    if not sp.anchor:
        return None                      # 모르면 적지 않는다 — 빈 「원문 위치: →」가 더 나쁘다
    return {"chapter": _seg_chapter(sp.source),
            "note_section": sp.anchor,
            "basis": _seg_basis(sp.note_source, sp.anchor),
            "selection_method": sp.selection_method,
            "how_to_find": "DART 원문에서 위 절을 찾아 표의 부문명으로 대조하세요."}


# ── 「못 찾음」과 「원문에 없음」을 가른다 (260802) ────────────────────────────
# `biz_fields` 의 NOT_COLLECTED 는 **폴백 체인의 분기 신호**라 손대면 안 된다(5곳에서
# 조건으로 쓴다 — 바꿨더니 signal_paragraph 회수가 안 돌아 SUCCESS 가 사라졌다).
# 그래서 체인이 다 끝난 뒤 **읽는 쪽을 위한 별도 키**만 단다.
#
# 왜 필요한가: 렌더가 「해당 없음」으로 뭉뚱그려 내보내면 원문에 없는 것과 우리가 못 찾은
# 것이 구분되지 않는다. 둘 중 상당수는 **원문에 그 소절 어휘조차 없다** — 「찾지 못했습니다」라고 하면 없는 걸 찾으러 보낸다. 어휘 유무로 가른다.
def _absence_probe(field: str):
    """필드별 헤딩 패턴 — 사전을 새로 만들지 않고 `biz_fields` 것을 그대로 재사용한다
    (단일 출처라 사전이 어긋날 일이 없다). import 는 지연 — 모듈 순환을 피한다."""
    from open_proxy_mcp.services import biz_fields as _b
    return {
        "sites": _b._SITE_HEAD, "utilization": _b._UTIL_HEAD, "rnd": _b._RND_HEAD,
        "backlog": _b._BL_HEAD, "customers": _b._CUST_HEAD,
        # 원재료는 구성·가격 두 소절로 나뉘어 있어 둘 다 본다
        "raw_materials": list(_b._RAW_MATERIALS_HEAD) + list(_b._RAW_INPUT_PRICE_HEAD),
        "product_pricing": _b._PRODUCT_PRICING_HEAD,
    }.get(field) or []


# 공시가 **스스로** 부재를 선언하는 문장. 소절 제목 뒤 창에서 이게 나오면
# 「우리가 못 읽은 것」이 아니라 「회사가 없다고 쓴 것」이다 —
# "해당사항이 없습니다" · "산정하기 어렵습니다" · "제조업체가 아니므로" 형태가 지배적이다.
_ABSENCE_DECL_RE = re.compile(
    r"(해당\s*사항\s*(이|은)?\s*없|해당\s*없|해당사항없"
    r"|산정(하기)?\s*(가|이)?\s*(어렵|불가)|산출(하기)?\s*(가|이)?\s*(어렵|불가)"
    r"|비교(하기)?\s*어렵|산출이?\s*불가|산출할\s*수\s*없|기재할\s*수\s*없"
    r"|기재를?\s*생략|작성하지\s*않|제조업(체)?\s*가?\s*아니|영위하지\s*않|존재하지\s*않)")
# 소절 머리표. DART 서식은 「4. 매출 및 수주상황」 아래 「가. 매출실적」식으로 내려간다.
#   · 「가」~「하」는 **앞이 한글이면 아니다** — "…없습니다."의 「다.」를 머리표로 세면 안 된다.
#   · 숫자 머리표는 **뒤에 공백이 와야** 한다 — 그러지 않으면 "8.01" 의 「8.」을 머리표로 센다.
_SUBHEAD_RE = re.compile(
    r"(?:(?<![가-힣])[가-하]\s*[.)]\s*\S|\(?\s*\d{1,2}\s*[.)]\s+\S|[①-⑨]\s*\S)")
# 표가 뒤따르는지. DART 표는 거의 예외 없이 「(단위 :」·「기준일」 머리를 달고,
# 값은 **홀로 선 숫자 토큰**으로 늘어선다. 문장 속 숫자는 조사·쉼표에 붙어 있어 갈린다
# ("8.01%, 정제주정 8.80%" 같은 서술을 표로 오인하지 않도록 이걸로 가른다).
_TABLE_NUM_RE = re.compile(r"(?<=\s)[\d,]+(?:\.\d+)?%?(?=\s)")
# 「여기 말고 저기 있다」 — 사용자가 요구한 셋째 경우. 부재도 미탐도 아니다.
_XREF_RE = re.compile(r"참(?:고|조)(?:하[시여]|\s*바랍|해\s*주)|를?\s*참(?:고|조)하시기")
# DART 표 머리. 「작성기준일 현재」 같은 **문장 속** 어휘와 갈라야 한다 — 콜론·괄호를 요구한다.
_TABLE_HEAD_RE = re.compile(r"\(\s*단위|단위\s*[::]|\(\s*기준일|(?<!작성)기준일\s*[::]")
_ABS_WINDOW = 400
_PARENT_LOOKAHEAD = 25      # 이 안에 **다른** 소절 머리표가 오면 방금 건 상위 제목이다
# 서식의 **상위 제목** — 내용이 없어도 늘 찍히므로 「소절이 있다」의 근거가 못 된다.
# 복합 제목(「A 및 B」)의 뒤쪽만 걸리는 경우를 되짚기 위한 집합.
_PARENT_HEAD_PATS = {r"매출\s*및\s*수주\s*상황", r"주요계약\s*및\s*연구개발활동"}
# 부재 probe 에서 **아예 빼는** 앵커. 추출기는 이것들을 상위절 앵커로 일부러 쓰고
# content-gate 로 거르는 설계다(HL만도·HLB처럼 「생산 및 설비」 절 안에 가동률 표를 넣는 회사).
# 그러니 이 제목이 있다는 사실은 「가동률 표가 있다」의 근거가 못 된다 — 그 절엔 유형자산
# 장부가 표만 있을 수 있고, 그걸 「우리가 못 읽었다」고 말하면 과잉 주장이 된다.
_UPPER_SECTION_PATS = _PARENT_HEAD_PATS | {
    r"생산\s*설비\s*[,·]?\s*사업장의?\s*현황",
    r"생산\s*및\s*설비(?:에?\s*관한\s*사항|\s*\(|의?\s*현황)?",
    r"생산\s*설비에?\s*관한\s*사항",
}


def _absence_hit(field: str, biz_text: str):
    """부재 사유를 따질 **소절**을 찾는다 — 서식 상위 제목은 소절이 아니다.

    DART 서식은 내용이 없어도 「4. 매출 및 수주상황」, 「6. 주요계약 및 연구개발활동」 같은
    상위 제목을 늘 찍는다. 그걸 소절로 세면 바로 뒤에 오는 형제 소절(가. 매출실적 /
    경영상의 주요계약)의 표를 보고 「우리가 못 읽었다」고 말하게 된다.
    상위 제목을 사전에서 빼고, 그래도 **직후에 다른 소절 머리표가 오면** 다음 후보로 넘어간다.
    """
    for pat in _absence_probe(field):
        if pat in _UPPER_SECTION_PATS:
            continue
        try:
            it = list(re.finditer(pat, biz_text or ""))
        except re.error:
            continue
        for m in it:
            # 「주요계약 **및 연구개발활동**」처럼 상위 제목의 뒤쪽만 걸리는 경우 —
            # 앞을 되짚어 상위 제목인지 본다.
            back = biz_text[max(0, m.start() - 20):m.end()]
            if any(re.search(pp, back) for pp in _PARENT_HEAD_PATS):
                continue
            if _SUBHEAD_RE.search(biz_text[m.end():m.end() + _PARENT_LOOKAHEAD]):
                continue                     # 상위 제목 — 뒤따르는 표는 형제 소절 것이다
            return m
    return None


def _absence_window(biz_text: str, end: int) -> str:
    """소절 뒤 창 — **다음 제목에서 끊는다**. 안 끊으면 다음 절의 표를 이 소절 것으로 읽는다
    (「가격변동 현황」 뒤 창이 「3. 원재료 및 생산설비」 표까지 삼킬 수 있다)."""
    win = biz_text[end:end + _ABS_WINDOW]
    nxt = _SUBHEAD_RE.search(win, 5)
    return win[:nxt.start()] if nxt else win


def _mark_absence_kind(node: dict, field: str, biz_text: str) -> None:
    """값이 없을 때 **왜 없는지**를 셋으로 가른다(in place).

    사용자 요구: 「없는 건지 · 있는데 다른 데 있는 건지 · 서술만 있는 건지」.
      not_disclosed    — 소절이 아예 없거나, 있어도 회사가 부재를 밝혔다
      narrative_only   — 소절은 있는데 표 없이 문장 서술만이다
      extraction_failed— 소절과 표가 있는데 우리가 못 읽었다(= 개선 지점)
    판정 근거(어느 소절·어느 문장)를 함께 실어 읽는 쪽이 원문에서 확인할 수 있게 한다.
    """
    if not isinstance(node, dict) or node.get("status") == "MARKDOWN":
        return
    # 파서가 이미 부재 선언을 읽은 경우에도 **근거는 다시 만든다** — `na_reason` 은
    # 원문 조각이라 "105.7" · "원재료 및 생산설비 " 처럼 뜻이 안 통하는 값이 섞인다.
    declared = node.get("extraction_status") == "NOT_APPLICABLE"
    hit = _absence_hit(field, biz_text)
    if declared:
        node["absence_kind"] = "not_disclosed"
        if hit:
            node["absence_section"] = biz_text[hit.start():hit.end()].strip()[:60]
            win = _absence_window(biz_text, hit.end())
            d = _ABSENCE_DECL_RE.search(win)
            node["absence_note"] = (
                f"원문이 부재를 밝혔습니다 — 「…{win[max(0, d.start() - 30):d.end() + 20].strip()}…」"
                if d else f"「{node['absence_section']}」 소절에 낼 수 있는 값이 없습니다.")
        else:
            node["absence_note"] = "이 보고서 「II. 사업의 내용」에 해당 소절이 없습니다."
        return
    if not hit:
        node["absence_kind"] = "not_disclosed"
        node["absence_note"] = "이 보고서 「II. 사업의 내용」에 해당 소절이 없습니다."
        return
    node["absence_section"] = biz_text[hit.start():hit.end()].strip()[:60]
    win = _absence_window(biz_text, hit.end())
    decl = _ABSENCE_DECL_RE.search(win)
    if decl:
        node["absence_kind"] = "not_disclosed"
        node["absence_note"] = ("소절은 있으나 회사가 부재를 밝혔습니다 — "
                                f"「…{win[max(0, decl.start() - 30):decl.end() + 20].strip()}…」")
        return
    if _TABLE_HEAD_RE.search(win) or len(_TABLE_NUM_RE.findall(win)) >= 3:
        node["absence_kind"] = "extraction_failed"
        node["absence_note"] = "소절과 표가 원문에 있으나 우리가 읽어내지 못했습니다."
        return
    xref = _XREF_RE.search(win)
    if xref:
        node["absence_kind"] = "cross_reference"
        node["absence_note"] = ("소절은 있으나 다른 절을 가리킵니다 — "
                                f"「…{win[max(0, xref.start() - 60):xref.end() + 10].strip()}…」")
        return
    node["absence_kind"] = "narrative_only"
    node["absence_note"] = "소절은 있으나 표 없이 문장 서술만 있어 수치를 낼 수 없습니다."


def _sp_to_dict(sp: "SegmentProfit") -> dict:
    return {"status": sp.status, "source": sp.source, "revenue_metric": sp.revenue_metric,
            "profit_metric": sp.profit_metric, "unit": sp.unit, "na_reason": sp.na_reason,
            "na_code": sp.na_code,
            "segments": sp.segments, "adjustments": sp.adjustments,
            # 구간을 무엇으로 짚었는지 — 층별 적용률을 운영에서 관측하기 위함
            "selection_method": sp.selection_method,
            "source_location": _seg_source_location(sp)}


# ══════════════════════════════════════════════════════════════════
# Live 오케스트레이션 (build_business_details_payload) + 단계별 타이머
# 설계: 정형 primary → 저신뢰시 후보표 raw 반환(호출측 LLM 추출) → N/A. 내부 LLM/pandas 없음.
# ══════════════════════════════════════════════════════════════════
import time as _time

_NODE_FIELDS = ("text", "rcpNo", "dcmNo", "eleId", "offset", "length", "dtd", "tocNo")


def _extract_node_tree(main_html: str) -> list[dict]:
    """viewer main.do treeData의 모든 node(node1/2/3…) 계층+부모+좌표 추출 (census 검증 로직)."""
    parts = re.split(r"var\s+(node\d+)\s*=\s*\{\};", main_html)
    nodes, last_at = [], {}
    for k in range(1, len(parts), 2):
        lvl = int(re.match(r"node(\d+)", parts[k]).group(1))
        body = parts[k + 1]
        vals = {"lvl": lvl}
        for f in _NODE_FIELDS:
            m = re.search(rf"\['{f}'\]\s*=\s*\"([^\"]*)\"", body)
            if m:
                vals[f] = m.group(1)
        parent = last_at.get(lvl - 1)
        vals["parent_text"] = parent.get("text") if parent else None
        last_at[lvl] = vals
        for dl in [d for d in last_at if d > lvl]:
            del last_at[dl]
        nodes.append(vals)
    return nodes or _single_document_node(main_html)


#: 문서가 하나뿐인 공시(거래소 수시공시 서식 등)는 뷰어에 목차(treeData)가 없고, 첫 화면을 여는 호출 한 줄만 있다.
_SINGLE_DOC_CALL = re.compile(
    r'viewDoc\(\s*"(\d{14})"\s*,\s*"(\d+)"\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"')
_VIEWER_TITLE = re.compile(r"<title>\s*([^<]*?)\s*</title>", re.I)


def _single_document_node(main_html: str) -> list[dict]:
    """목차 없는 공시 → 문서 전체를 가리키는 절 하나. 없으면 빈 목록(종전과 같다).

    거래소 서식(주식소각결정·단일판매공급계약 등 접수번호 9번째 자리 8·9)이 이 꼴이라, 목차가 없다는 이유로
    원문 절 읽기가 「목차를 찾지 못했습니다」로 끝났다. 제목은 뷰어 `<title>` 의 「회사/공시명/날짜」에서 공시명을 쓴다.
    """
    call = _SINGLE_DOC_CALL.search(main_html or "")
    if not call:
        return []
    title = _VIEWER_TITLE.search(main_html)
    parts = [x.strip() for x in (title.group(1) if title else "").split("/")]
    text = parts[1] if len(parts) >= 3 and parts[1] else "본문"
    rcp, dcm, ele, offset, length, dtd = call.groups()
    return [{"lvl": 1, "text": text, "rcpNo": rcp, "dcmNo": dcm, "eleId": ele, "offset": offset,
             "length": length, "dtd": dtd, "parent_text": None}]


def _node_fetchable(n: dict) -> bool:
    return {"rcpNo", "dcmNo", "eleId", "offset", "length", "dtd"} <= set(n)


async def _find_report_candidates(client, corp_code: str, period: str) -> list[dict]:
    """정기보고서 후보를 rcept_dt 내림차순으로. [0]=최신, 이후=정정폴백용(동일기수).
    최신이 첨부/기재정정이면 document.xml이 부재(014)일 수 있어 — 같은 기수 원본으로 폴백하려고
    전 후보를 반환한다(KB금융·삼성화재: 최신 정정 014 → 하루 전 원본은 get_document 정상).
    period="latest"(기본)=사업·반기·분기 통틀어 rcept_dt 최신(분기보고서가 연간보다 신선). II.사업의
    내용은 분기/반기도 완전구조라 동일 필드 파싱 — [[사업의내용_ksic별양식]]."""
    if period == "annual":
        toks = ["사업보고서"]
    elif period in ("half", "semiannual", "반기"):
        # 🔴 260823 추가 — "quarterly" 는 분기와 반기를 함께 잡는다. 최신이 반기면 반기가
        #    나와서 **분기만 콕 집을 방법이 없었다.** 금융사는 분기마다 사용제한 잔액이
        #    크게 움직여 기준시점이 판단을 좌우한다 — 둘을 갈라 부를 수 있어야 한다.
        toks = ["반기보고서"]
    elif period in ("quarter", "분기"):
        toks = ["분기보고서"]
    elif period == "quarterly":
        toks = ["분기보고서", "반기보고서"]
    else:  # "latest"(기본) — 정기보고서 3종 중 가장 최근 제출분
        toks = ["사업보고서", "분기보고서", "반기보고서"]
    end = today_kst().strftime("%Y%m%d")
    # 🔴 261018: 종전엔 상세유형마다 따로 물었다(latest 3번·quarterly 2번). 그런데 DART list.json 은 `pblntf_ty` 를 함께 주면
    #    `pblntf_detail_ty` 를 무시하고 그 대분류(A=정기공시) 전체를 준다(실측: 삼성전자 A001·A003 모두 11건 같은 목록, detail 만 주면 사업보고서 3건 —
    #    `dilution_allottees` 의 C001 실측과 같은 동작). 그래서 같은 목록을 2~3번 받아 **같은 보고서가 2~3번** 후보에 들었고, 최신 보고서의
    #    원문이 014 면 같은 접수번호를 다시 받으러 갔다. 한 번 받아 보고서 이름으로 거른다 — 결과 집합은 그대로다(2026 신규 관측 43사 실측:
    #    세 검색의 건수가 늘 같았고, 013 도 셋이 함께였다). 상세유형만 보내는 쪽으로 바꾸지 않는 까닭: 받는 범위를 지금과 같게 둔다.
    res = await client.search_filings(bgn_de="20240101", end_de=end, corp_code=corp_code,
                                      pblntf_ty="A", page_count=30)
    out: list[dict] = []
    seen: set[str] = set()
    for r in res.get("list", []):
        if any(t in r.get("report_nm", "") for t in toks) and r.get("rcept_no") not in seen:
            seen.add(r.get("rcept_no"))
            out.append(r)
    out.sort(key=lambda r: r.get("rcept_dt", ""), reverse=True)
    return out


def _report_period_tag(r: dict) -> str | None:
    """report_nm의 기수 라벨 '(2025.12)' → '2025.12'. 정정폴백을 같은 기수로 제한(작년데이터 금지)."""
    m = re.search(r"\((\d{4})[.\s]*(\d{1,2})\)", r.get("report_nm", "") or "")
    return f"{m.group(1)}.{int(m.group(2))}" if m else None


_REPRT_CODE_INFO = {
    "11011": ("A001", ["사업보고서"]),   # 사업(연간)
    "11012": ("A002", ["반기보고서"]),   # 반기
    "11013": ("A003", ["분기보고서"]),   # 1분기
    "11014": ("A003", ["분기보고서"]),   # 3분기
}


async def _find_report_for_bsns_year(client, corp_code: str, bsns_year: str, reprt_code: str) -> list[dict]:
    """특정 사업연도·보고서유형(DART 표준 reprt_code: 11011=사업/11012=반기/11013=1분기/11014=3분기)의
    정기보고서를 report_nm 기수라벨 '(YYYY.MM)'로 정밀 매칭 — 시계열(추이) 조회용, period(latest 스냅샷)와
    별개 경로. 결산월을 몰라도(3월결산 등) 안전하도록 절대월을 가정하지 않고, 분기보고서(11013/11014)가
    연내 2회 등장하면 tag 월의 상대순서(빠른 쪽=1분기/늦은 쪽=3분기)로만 구분한다."""
    info = _REPRT_CODE_INFO.get(reprt_code)
    if info is None or not bsns_year.strip().isdigit():
        return []
    detail_ty, toks = info
    year = int(bsns_year)
    from datetime import date
    end = min(f"{year + 1}0630", today_kst().strftime("%Y%m%d"))
    res = await client.search_filings(bgn_de=f"{year}0101", end_de=end, corp_code=corp_code,
                                       pblntf_ty="A", pblntf_detail_ty=detail_ty, page_count=100)
    cands = [r for r in res.get("list", [])
             if any(t in r.get("report_nm", "") for t in toks)
             and (_report_period_tag(r) or "").startswith(f"{year}.")]
    if reprt_code in ("11013", "11014") and len({_report_period_tag(r) for r in cands}) > 1:
        def _tag_month(r):
            tag = _report_period_tag(r)
            return int(tag.split(".")[1]) if tag else 0
        months = sorted({_tag_month(r) for r in cands})
        want = months[0] if reprt_code == "11013" else months[-1]
        cands = [r for r in cands if _tag_month(r) == want]
    cands.sort(key=lambda r: r.get("rcept_dt", ""), reverse=True)
    return cands


async def _fetch_biz(client, rcept_no: str) -> dict:
    """main.do(목차) + II.사업의 내용 chapter만 fetch [2콜]. 주석 노드는 좌표만 반환(lazy)."""
    main_html = await client._fetch_viewer_main_html(rcept_no)
    nodes = _extract_node_tree(main_html)
    out = {"toc": [{"lvl": n["lvl"], "text": n.get("text", "")} for n in nodes]}
    biz = [n for n in nodes if n["lvl"] == 1 and "사업의 내용" in n.get("text", "") and _node_fetchable(n)]
    if biz:
        h = await client._fetch_viewer_section_html(biz[0])
        out["biz_html"], out["biz_text"] = h, client._html_to_text(h)
    # 주석 노드 좌표만 보관(연결 우선, 없으면 별도) — fetch는 필요 시에만
    notes = [n for n in nodes if n.get("parent_text") and "재무에 관한" in n["parent_text"]
             and "연결재무제표 주석" in n.get("text", "") and _node_fetchable(n)]
    if not notes:
        notes = [n for n in nodes if n.get("parent_text") and "재무에 관한" in n["parent_text"]
                 and "재무제표 주석" in n.get("text", "") and _node_fetchable(n)]
    out["_note_node"] = notes[0] if notes else None
    return out


async def _fetch_note(client, note_node: dict) -> dict:
    """주석 노드 HTML+text fetch [1콜, 대용량]. 필요 시에만(lazy)."""
    if not note_node:
        return {}
    h = await client._fetch_viewer_section_html(note_node)
    return {"note_html": h, "note_text": client._html_to_text(h),
            "note_source": note_node.get("text", "")}


# ── get_document 기반 fetch (1 API콜, viewer 3웹콜보다 ~3x 빠름) + 섹셔닝 ──
# DART 표준 섹션 코드 (<TITLE AASSOCNOTE="...">) — 구간 경계용 구조 앵커.
_AASSOC_BIZ = "D-0-2-0-0"        # II. 사업의 내용
_AASSOC_FIN = "D-0-3-0-0"        # III. 재무에 관한 사항
_AASSOC_NOTE_CONN = "D-0-3-3-0"  # 연결재무제표 주석
_AASSOC_NOTE_SEP = "D-0-3-5-0"   # 재무제표 주석(별도)
_AASSOC_TITLE_RE = re.compile(r'<TITLE\b[^>]*\bAASSOCNOTE="(D-0-[0-9-]+)"[^>]*>(.*?)</TITLE>',
                              re.IGNORECASE | re.DOTALL)
# 코드는 목차 '위치' 좌표라 서식 개정 시 의미가 이동할 수 있다 → 제목 키워드 이중검증.
# 불일치 앵커는 없는 것으로 취급(그 섹션만 텍스트 폴백) — 미래 서식 재편 방어.
_AASSOC_EXPECT = {
    _AASSOC_BIZ: re.compile(r"사업의\s*내용"),
    _AASSOC_FIN: re.compile(r"재무에\s*관한"),
    _AASSOC_NOTE_CONN: re.compile(r"연결\s*재무제표\s*주석"),
    _AASSOC_NOTE_SEP: re.compile(r"재무제표\s*주석"),
}


def _aassoc_positions(html: str) -> tuple[dict[str, list[int]], set[str]]:
    """html(DART XML)에서 D-계열 AASSOCNOTE 앵커 → (코드별 위치 목록, 제목 불일치 코드 집합).

    제목 불일치 코드는 섹션 '시작' 앵커로는 무효(의미 이동 의심 → 텍스트 폴백)지만,
    위치 자체는 어떤 섹션의 시작이므로 이전 섹션의 '끝' 경계로는 그대로 유효하다."""
    pos: dict[str, list[int]] = {}
    unverified: set[str] = set()
    for m in _AASSOC_TITLE_RE.finditer(html):
        code = m.group(1)
        pos.setdefault(code, []).append(m.start())
        expect = _AASSOC_EXPECT.get(code)
        if expect is not None:
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(2))).strip()
            if not expect.search(title):
                unverified.add(code)
    return pos, unverified


def _slice_by_aassoc(html: str, images: list | None = None) -> tuple[str, str, str]:
    """AASSOCNOTE 코드 앵커로 html을 구간 슬라이스 → text화한 (biz, note, src).

    - biz  = [D-0-2-0-0, D-0-3-0-0)  — 사이의 L-계열 소절 앵커는 경계로 쓰지 않음
    - note = [연결 D-0-3-3-0, 다음 D-앵커) · 연결 없으면 [별도 D-0-3-5-0, 다음 D-앵커)
    방어: 앵커가 중복 출현하면 그 섹션은 코드 경로 포기("" 반환) → 호출측이 섹션별로
    텍스트 폴백. text화는 get_document text와 동일 함수(html_to_text)라 내용 일치.
    """
    pos, unverified = _aassoc_positions(html)
    all_starts = sorted(p for ps in pos.values() for p in ps)

    def _unique(code: str) -> int | None:
        ps = pos.get(code, [])
        return ps[0] if len(ps) == 1 and code not in unverified else None

    def _next_anchor_after(start: int) -> int | None:
        nxt = [p for p in all_starts if p > start]
        return nxt[0] if nxt else None

    biz = ""
    b0, b1 = _unique(_AASSOC_BIZ), _unique(_AASSOC_FIN)
    if b0 is not None and b1 is not None and b0 < b1:
        biz = html_to_text(html[b0:b1], images=images)

    note, src = "", ""
    for code, label in ((_AASSOC_NOTE_CONN, "연결재무제표 주석"),
                        (_AASSOC_NOTE_SEP, "재무제표 주석")):
        n0 = _unique(code)
        if n0 is None:
            continue
        n1 = _next_anchor_after(n0)
        if n1 is None:
            continue        # 끝 경계 불명 → 텍스트 폴백에 맡김 (60KB cap 로직 보유)
        note, src = html_to_text(html[n0:n1], images=images), label
        break
    return biz, note, src


def _slice_getdoc_sections(text: str, html: str = "",
                           images: list | None = None) -> tuple[str, str, str]:
    """get_document 전체 → (biz=II.사업의내용, note=연결재무제표주석 격리, note_source).

    1차: 코드 앵커(html). 2차: 섹션별 텍스트 폴백(코드 앵커 없는 구형 문서·비표준 서식).

    핵심: 연결+별도 주석이 다 들어있어 '30.부문별보고'가 중복 → 연결 주석만 격리해야 파서 정확.
    연결 주석 끝 = 별도 'N. 재무제표'(주석 아닌 것) heading(텍스트 폴백) / 다음 D-앵커(코드).
    """
    biz, note, src = _slice_by_aassoc(html, images=images) if html else ("", "", "")
    if not biz:
        # biz: II.사업의 내용 → III.재무에 관한. 목차(TOC)에도 같은 제목이 있어 첫 매치를 잡으면
        # 대형사(SK하이닉스·한화솔루션 등 48/155)에서 목차 stub(수백B)만 떠내진다 → II→III 구간 중
        # '가장 긴 span'을 실제 body로 택한다(목차 span은 짧고 본문 span은 김).
        i2s = [m.start() for m in re.finditer(r"(?m)^\s*II\.\s*사업의\s*내용", text)]
        i3s = [m.start() for m in re.finditer(r"(?m)^\s*III\.\s*재무에\s*관한", text)]
        for a in i2s:
            nb = [b for b in i3s if b > a]
            if nb and (nb[0] - a) > len(biz):
                biz = text[a:nb[0]]
    if not note:
        nconn = re.search(r"(?m)^\s*\d*\.?\s*연결재무제표\s*주석", text)
        if nconn:
            after = text[nconn.end():]
            sep = re.search(r"(?m)^\s*\d+\.\s*재무제표\s*$", after)   # 별도 재무제표 시작
            note = text[nconn.start(): nconn.end() + sep.start()] if sep else text[nconn.start():nconn.start() + 60000]
            src = "연결재무제표 주석"
        else:   # 연결 없으면(별도만) 재무제표 주석
            nsep = re.search(r"(?m)^\s*\d*\.?\s*재무제표\s*주석", text)
            if nsep:
                note = text[nsep.start():nsep.start() + 60000]
                src = "재무제표 주석"
    return biz, note, src


def _biz_html_region(html: str) -> str:
    """html에서 II.사업의내용 구간만(III.재무 앞까지) 슬라이스 — 목차(TOC) stub 회피 max-span.
    D-트랙 시그니처 폴백(_find_by_signature)이 III.재무 주석의 회계표(공정가치 서열체계·
    투자부동산 장부금액)를 REIT 투자부동산으로 오발하던 것 차단(NH올원·이리츠코크렙). 경계 못
    찾으면 원본 반환(graceful — 최소 기존 동작 유지)."""
    if not html:
        return html
    # 실제 장 제목(<TITLE>)을 먼저 고른다. 회사개요의 "II. 사업의 내용을 참조" 문구에서
    # 다음 III 제목까지가 2KB를 넘는 문서는 길이 휴리스틱만으로 참조문을 본문으로 오인한다.
    title_i2 = [
        match.start()
        for match in re.finditer(
            r"<TITLE\b[^>]*>\s*II\s*\.\s*사업의?\s*내용", html, re.IGNORECASE
        )
    ]
    title_i3 = [
        match.start()
        for match in re.finditer(
            r"<TITLE\b[^>]*>\s*III\s*\.\s*재무에?\s*관한", html, re.IGNORECASE
        )
    ]
    for a in title_i2:
        nb = [b for b in title_i3 if b > a]
        if nb and (nb[0] - a) > 2000:
            return html[a:nb[0]]
    i2 = [m.start() for m in re.finditer(r"II\s*\.\s*사업의?\s*내용", html)]
    i3 = [m.start() for m in re.finditer(r"III\s*\.\s*재무에?\s*관한", html)]
    # 본문 II는 목차·재무부록보다 먼저 온다 → 앞에서부터 첫 '실질' 구간(목차 stub 수십자 skip).
    # max-span은 금물: 한화생명류는 말미에 종속사 사업보고서가 embedded돼 그 II→III span이
    # 본문보다 커 오선택(→본문 DP Real Estate·종속REIT 서술 통째 누락)한다.
    for a in i2:
        nb = [b for b in i3 if b > a]
        if nb and (nb[0] - a) > 2000:
            return html[a:nb[0]]
    return html


async def _fetch_getdoc(client, rcept_no: str) -> dict:
    """get_document 1 API콜로 전체 보고서 → biz/note 슬라이스 + html(후보용). viewer보다 ~3x 빠름."""
    doc = await client.get_document_cached(rcept_no)
    text = doc.get("text", "") if isinstance(doc, dict) else ""
    html = doc.get("html", "") if isinstance(doc, dict) else ""
    images = doc.get("images") if isinstance(doc, dict) else None
    biz, note, src = _slice_getdoc_sections(text, html=html, images=images)
    # 후보표용 html은 full 그대로 넘김 — find_segment_candidates가 정규식으로 <table>만 뽑아
    # 프리필터하므로 22MB도 <250ms. (구간 슬라이스는 TOC 오매칭으로 부문표 누락시켜 폐기)
    # detect_form은 has_mfg(제조·제품 소절)가 REIT/금융을 veto하므로 full biz 텍스트로 충분.
    # (유통사가 리츠 자회사 보유→프로즈의 '부동산투자회사'가 REIT 오탐하던 것 방지)
    return {"biz_text": biz, "note_text": note, "note_source": src, "full_text": text,
            "note_html": html, "biz_html": _biz_html_region(html), "toc": [{"lvl": 1, "text": biz}]}


_EXP_UNITS = {"원": 1, "천원": 1_000, "백만원": 1_000_000, "십억원": 1_000_000_000,
              "억원": 100_000_000}
_EXP_NUM = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)")
_TRADE_LABELS = {"수출": "수출", "국내": "내수", "내수": "내수"}
_TOTAL_LABELS = {"소계", "합계", "총계", "총합계"}
_TRADE_NOTE_PREFIXES = ("※", "주)", "(주)", "상기", "위 표")
_EXP_NOISE = re.compile(r"특허|디자인|실용신안|상\s*표\s*권|소\s*재\s*지|연구")


_EXPORT_PREVIOUS_UNIT = etree.XPath(
    "(preceding::text()[contains(., '단위')] | preceding::comment()[contains(., '단위')])[last()]",
    smart_strings=False,
)
def _is_export_table(blob: str) -> bool:
    return bool(re.search(r"매출|수익", blob[:400]) and not _EXP_NOISE.search(blob[:300])
                and re.search(r"수\s*출", blob))


def _export_candidate_rows_bs4(biz_html: str):
    """특수 선언·네임스페이스·직접 파서가 거절한 입력은 기존 파싱을 유지한다."""
    from bs4 import BeautifulSoup
    try:
        soup = BeautifulSoup(biz_html, "lxml")
    except Exception:
        return
    from open_proxy_mcp.services.segment_candidates import _table_to_grid
    for table in soup.find_all("table"):
        if table.find("table") or not _is_export_table(table.get_text(" ", strip=True)):
            continue
        unit = str(table.find_previous(string=re.compile(r"단위")) or "")
        captions = [t.get_text(" ", strip=True) for t in table.find_previous_siblings(limit=3) if t.name == "p"]
        captions.extend(note for t in table.find_next_siblings(limit=2) if t.name == "p"
                        and (note := t.get_text(" ", strip=True)).startswith(_TRADE_NOTE_PREFIXES))
        yield unit, _table_to_grid(table), captions


def _export_candidate_rows(biz_html: str):
    from itertools import islice
    from open_proxy_mcp.services.segment_candidates import _rows_to_grid, _TreeCell
    root = parse_fragment(biz_html)
    if root is None:
        yield from _export_candidate_rows_bs4(biz_html)
        return
    for table in root.iter("table"):
        if next(table.iterdescendants("table"), None) is not None or not _is_export_table(_export_node_text(table)):
            continue
        units = _EXPORT_PREVIOUS_UNIT(table)
        unit = str(units[-1]) if units else ""
        captions = [_export_node_text(t) for t in islice(table.itersiblings(preceding=True), 3) if t.tag == "p"]
        captions.extend(note for t in islice(table.itersiblings(), 2) if t.tag == "p"
                        and (note := _export_node_text(t)).startswith(_TRADE_NOTE_PREFIXES))
        grid = _rows_to_grid([_TreeCell(cell) for cell in row.iterchildren("td", "th", "te", "tu")]
                             for row in table.iterdescendants("tr"))
        yield unit, grid, captions


def _trade_amount(cell: str) -> int | None:
    value = cell.strip()
    if value in {"-", "–", "—"}:
        return 0
    negative = value.startswith("-") or (value.startswith("(") and value.endswith(")"))
    digits = value[1:-1] if value.startswith("(") and value.endswith(")") else value.removeprefix("-")
    if not _EXP_NUM.fullmatch(digits):
        return None
    return (-1 if negative else 1) * int(digits.replace(",", ""))


def _trade_amounts(rows):
    """공시 합계 → 해당 범위 소계 → 나머지 품목 순서로, 겹치지 않는 행만 센다."""
    details = []
    totals = {}
    for row in rows:
        labels = [re.sub(r"\s+", "", cell) for cell in row]
        for i, label in enumerate(labels[:-1]):
            if label not in _TRADE_LABELS or labels[i + 1] == label:
                continue
            direction = _TRADE_LABELS[label]
            # 바로 옆 당기 칸이 비거나 해석되지 않아도 뒤의 전기 금액을 가져오지 않는다.
            value = _trade_amount(row[i + 1])
            prefix = tuple(x for x in labels[:i] if x)
            scope = next((prefix[:j] for j, part in enumerate(prefix) if part in _TOTAL_LABELS), None)
            if scope is None:
                details.append((prefix, direction, value))
            else:
                pair = totals.setdefault(scope, {})
                # 같은 범위의 소계가 반복되어 어느 금액이 맞는지 판별할 수 없다.
                pair[direction] = value if direction not in pair else None
            break

    # 상위 합계가 있으면 하위 합계와 품목은 모두 제외한다.
    scopes = {key for key in totals if not any(key[:n] in totals for n in range(len(key)))}
    if any(totals[key].keys() != {"수출", "내수"} for key in scopes):
        return None
    selected = [(side, value) for key in scopes for side, value in totals[key].items()]
    selected.extend((side, value) for key, side, value in details
                    if not any(key[:n] in scopes for n in range(len(key) + 1)))
    if {side for side, _ in selected} != {"수출", "내수"} or any(value is None for _, value in selected):
        return None
    exports = [value for side, value in selected if side == "수출"]
    domestic = sum(value for side, value in selected if side == "내수")
    return sum(exports), domestic, len(exports)


def _export_from_biz_table(biz_html: str) -> dict | None:
    """II 매출실적표에 공시된 당기 수출·내수와 표 주변에 명시된 회계 기준."""
    if not biz_html:
        return None
    for unit_text, rows, captions in _export_candidate_rows(biz_html):
        amounts = _trade_amounts(rows)
        if amounts is None:
            continue
        exports, domestic, count = amounts
        total = exports + domestic
        um = re.search(r"단위\s*[:：]?\s*([가-힣]*원)", unit_text)
        unit = _EXP_UNITS.get(um.group(1), 1_000_000) if um else 1_000_000
        bases = set(re.findall(r"(연결|별도|개별)(?:재무정보|재무제표)?기준",
                               re.sub(r"\s+", "", " ".join(captions))))
        basis = f"({bases.pop()} 기준)" if len(bases) == 1 else ""
        return {"export_krw": exports * unit, "domestic_krw": domestic * unit,
                "export_share_pct": round(exports / total * 100, 1) if total else None,
                "rows_summed": count, "basis": f"II. 사업의 내용 4. 매출 및 수주상황 — 매출실적표{basis}",
                "caveat": "수출·내수는 회사가 매출실적표에서 구분한 금액입니다. "
                          "재무제표 주석의 지역별 매출과 집계 기준이 다를 수 있습니다."}
    return None


async def _fetch_viewer_sec(client, rcept_no: str) -> dict:
    """get_document 실패(014 등) 폴백 — viewer 웹fetch로 biz+note 받아 _fetch_getdoc 호환 sec 구성.
    KB금융·삼성화재류(사업보고서 document.xml 부재). 웹콜이라 느리지만 극소수 firm."""
    b = await _fetch_biz(client, rcept_no)                      # {toc, biz_html, biz_text, _note_node}
    note = await _fetch_note(client, b.get("_note_node")) if b.get("_note_node") else {}
    biz_html = b.get("biz_html", "") or ""
    note_html = note.get("note_html", "") or ""
    biz_text = b.get("biz_text", "") or ""
    note_text = note.get("note_text", "") or ""
    # note_html에 biz_html+note_html 결합 — 필드는 biz구간, 부문주석은 note구간에서 렌더됨.
    # biz_html은 viewer가 이미 II 챕터만 fetch한 것이라 그대로 D-트랙 필드 전용으로 넘김.
    return {"biz_text": biz_text, "note_text": note_text, "note_source": note.get("note_source", ""),
            "full_text": biz_text + "\n" + note_text,
            "note_html": biz_html + "\n" + note_html, "biz_html": biz_html, "toc": b.get("toc", [])}


# 지역별/지역정보 표를 부문표로 오인 방지(HL만도 한국/중국/미국·이오테크닉스 '본사 소재지 국가'/외국).
# 부문명을 정규화(부문/사업 접미사 제거)해 대조하므로 '국내부문'→'국내', '해외부문'→'해외'도 걸림.
_GEO_NAMES = {"한국", "국내", "해외", "국외", "외국", "중국", "미국", "일본", "유럽", "유렵", "인도",
              "아시아", "북미", "남미", "미주", "동남아", "베트남", "인도네시아", "유럽연합", "중동",
              "아프리카", "대양주", "북아메리카", "남아메리카", "기타지역", "본사", "지역", "폴란드",
              "헝가리", "대만", "태국", "멕시코", "브라질", "러시아", "본사소재지국가", "소재지국가"}
# 재무라인·표제목·집계열이 부문명으로 새는 것(유한양행 '3)비유동자산'·대한전선 '보고부문의 수익 및 성과'·
# 두산 '연결 후 금액'·SK케미칼 '감가상각비(주2)'). substring 매칭이라 괄호주석 붙어도 걸림.
_JUNK_NAME_RE = re.compile(r"^\s*\d+\s*[).]|유동자산|자산총계|부채총계|자본총계|연결회사|연결실체|"
                           r"^합\s*계|총자산|총부채|연결\s*후|소재지|보고부문|주요\s*재무|"
                           r"수익\s*및\s*성과|감가상각|상각비|재무지표|비\s*고$")


def _scrub_segments(sp: "SegmentProfit") -> None:
    """정형 부문 리스트에서 데이터 없는 행·재무라인 junk 제거(in place). 진짜 부문만 남긴다."""
    keep = []
    for s in sp.segments:
        nm = s.get("name", "")
        if s.get("revenue") is None and s.get("profit") is None:
            continue                                  # 값 없는 행(수익유형 설명 등)
        if _JUNK_NAME_RE.search(nm):
            continue                                  # 재무제표 라인 누출
        keep.append(s)
    sp.segments = keep


def _segment_confident(sp: "SegmentProfit") -> bool:
    """정형 신뢰게이트: ①부문명 clean(junk 없음) ②sum(부문 매출)≈총계. 하나라도 아니면 False→후보반환.

    junk(설명문·집계·컬럼머리·지표라벨)가 하나라도 섞이면 confident 아님 → 조용한 오답 대신 호출측에 후보 넘김.
    """
    names = [s.get("name", "") for s in sp.segments]
    for nm in names:
        if _DESC_RE.search(nm) or _AGG_RE.search(nm) or _NONSEG_RE.search(nm) or nm in _METRIC_ROW_NOISE:
            return False
    # 매출유형별 표 오인: '제품매출액/상품매출액/기타매출액'류는 사업부문 아닌 매출유형(휴스틸) → 후보로
    if names and all(re.search(r"(제품|상품|용역|기타|서비스)\s*매출", n) for n in names):
        return False
    # 지역별/지역정보 표 오인: 정규화(부문/사업 접미사 제거) 후 지역명이 절반 이상 or 전부 → 사업부문 아님.
    # ('국내부문'·'해외부문'·'본사 소재지 국가'/외국 등 K-IFRS 지역정보 disclosure를 후보로 강등)
    geo = sum(1 for n in names if _norm_seg_name(n) in _GEO_NAMES or n.replace(" ", "") in _GEO_NAMES)
    if names and (geo == len(names) or geo >= max(2, (len(names) + 1) // 2)):
        return False
    # 음수 매출: '기타/공통/조정/내부' 아닌 주요부문이 음수면 정렬 어긋난 제거·조정행 누출(대한전선 '전선'·
    # 명문제약 '서비스부문') → 후보로. (기타·조정 부문은 내부거래로 정상적으로 음수일 수 있어 허용)
    for s in sp.segments:
        rev = s.get("revenue")
        if rev is not None and rev < 0 and not re.search(r"기타|공통|조정|내부|소계", s.get("name", "")):
            return False
    # 이름 형태 불일치: 짧은 clean명(<7) + 긴 설명명(≥14) 혼재 = 설명이 junk → 후보반환
    lens = [len(n) for n in names]
    if len(lens) >= 2 and max(lens) >= 14 and min(lens) < 7:
        return False
    revs = [s["revenue"] for s in sp.segments if s.get("revenue") is not None]
    if not revs:
        return False
    # ②검산: 총계열(초과값)이 없으면 sum≈총계를 확인할 수 없다 → confident 아님(후보반환).
    # 260723 실측: 총계 부재 시 무조건 True이던 구멍으로 부분추출이 통과 —
    #   SK이노베이션 FY2024(분할합병 부분표 2/6부문·transposed 무검산)·한화 FY2024(dash에서
    #   값수집 중단 → 9부문 중 3부문만 값 보유, 무검산 통과). 검산 못 한 정형추출은 OK로 내지 않는다.
    ex = (sp.adjustments[0].get("revenue_excess") if sp.adjustments else None) or []
    if not ex:
        return False
    s = sum(revs)
    # 검산 성립 = ⓐ부문합 ≈ 초과값(총계) 직접 매칭, 또는 ⓑ부문합 + 조정 누적 ≈ 후속 초과값 —
    # 합계 직전에 조정열이 끼는 표(한화 FY2024: 부문9 + 연결조정 -10.5조 + 합계)는 ⓑ로만 성립.
    # 260723 리뷰 강화(오답-인증 채널 차단): ⓑ의 흡수 대상을 **음수**(내부거래 제거·연결조정 성격)
    # 최대 2회로 한정. 헤더 추출에서 부문명이 탈락하면 그 부문의 '양수 매출'이 excess로 밀리는데,
    # 이를 조정으로 흡수하면 오정렬 표(name↔value 한 칸 밀림)가 "검산 통과" 인증을 받는다 —
    # 재현 확인된 회귀. 양수 초과값은 총계 후보(직접/누적 비교 대상)로만 취급하고 흡수하지 않는다.
    # (잔여 위험: 부문합이 우연히 다른 초과값과 ±3% 일치하는 직접매칭 오인증 — cca184b strict에도
    #  동일하게 존재하던 채널로, 이름 정보 없이는 원리적으로 제거 불가. 그리드 접근 검토로 이관.)
    run = s
    absorbed = 0
    for a in ex:
        tol = max(abs(a), 1) * 0.03
        if a != 0 and (abs(s - a) <= tol or abs(run - a) <= tol):
            return True
        if a < 0 and absorbed < 2:
            run += a
            absorbed += 1
    return False


# 매출 분해는 축이 셋이고 축마다 출처·감사여부가 다르다. 한 필드로 묶되 평평하게 섞지 않는다 —
# 섞으면 제품+지역을 더해 매출이 두 배가 되고, 감사받은 주석과 공시서식 기재사항이 구분되지 않는다.
# (260728: `segments`만 물어본 호출측이 「단일부문 선언」만 보고 제품 구성을 놓치던 문제)
_REVENUE_AXES = {"segments": "by_segment",
                 "revenue_mix_form": "by_product",
                 # 260802: 지역·수출 축도 같은 서랍장으로. 넷 다 「같은 매출을 다르게 자른 것」이라
                 # 성격이 같은데, 종전엔 지역이 독립 필드(geo_revenue)로 따로 있고 수출/내수는
                 # 그 안에 중첩돼 있어 매출 축을 세 군데서 봐야 했다.
                 "geo_revenue": "by_region",
                 "export_domestic": "by_trade"}
_REVENUE_AXIS_SOURCE = {
    "by_segment": "III. 재무제표 주석 · K-IFRS 1108 영업부문 · 외부감사 대상 (매출 + 영업이익)",
    "by_product": "II. 사업의 내용 2-가 · 기업공시서식 기재사항 · 외부감사 대상 아님 (매출만)",
    # 연결/별도와 귀속기준을 **여기 못박지 않는다** — 회사마다 다르고, 못박으면 거짓이 된다.
    #   · 별도 절을 읽고도 「연결 기준」이라 말한 건이 실측 95건 중 5건
    #   · 귀속기준(고객 소재지)을 실제로 공시한 건 5.8%뿐이고 57건은 「본사 소재지 국가」(법인 소재지)
    # 실제 기준은 축 노드의 `basis`(XBRL 코드로 판별)와 `basis_caption`(원문 캡션)이 싣는다.
    "by_region": "III. 재무제표 주석 · K-IFRS 1108 ¶33 전사 차원 (매출만)",
    "by_trade": "II. 사업의 내용 4 매출실적표 · 수출/내수 (매출만)",
}
# 이익이 있는 축은 by_segment 하나뿐이다 — K-IFRS 1108 이 이익을 영업부문(¶23)에만 요구하고
# 지역(¶33)엔 수익·비유동자산만 요구하기 때문이다. 지역별 이익이 필요하면 부문명이 지역·현지법인인
# 회사(오로라: 본사/미국/영국/홍콩 사업본부)의 by_segment 를 본다 — 실측 205건 확인.
_REVENUE_AXIS_PROFIT = {"by_segment"}
# 안내문은 짧게, 그리고 서술문으로 — 매 호출마다 데이터보다 먼저 나온다. 경고 이모지·금지문은
# 읽는 사람이 뭘 잘못한 것처럼 느끼게 한다. 자료의 성격을 알려주는 것이지 나무라는 게 아니다. 나머지(감사여부·검산·어느 축에 값이 있나)는
# 축별 `source` 라벨과 `available`/`self_check` 줄이 이미 말하므로 여기서 반복하지 않는다.
_REVENUE_BREAKDOWN_GUIDANCE = (
    "네 축은 같은 매출을 다르게 자른 것이라 합하지 않습니다. "
    "지역별 매출과 수출·내수는 공시 표의 집계 기준을 확인하세요. "
    "제품별·부문별 매출 구분은 K-IFRS 기준과 다를 수 있습니다.")

# 기본 반환 세트. 네 축은 revenue_breakdown 안으로 들어가므로 여기 없다 —
# 옛 이름(segments·revenue_mix_form·geo_revenue)은 fields 로 명시하면 평평하게 그대로
# 나온다(별칭). 옛 호출을 깨지 않으려는 것이지 새 이름이 아니다 — 새 코드는 축 이름을 쓴다.
BUSINESS_DETAILS_FIELDS = (
    "revenue_breakdown", "sites", "utilization", "rnd", "backlog", "customers", "raw_materials",
    "product_pricing", "financial_ops", "financial_soundness", "investment_property",
    "key_contracts",
)
# 위치 슬라이스 대신 이름 기반(필드 추가 시 조용한 오분류 방지 — 이름 기반 접근 원칙)
_STANDARD_BIZ_FIELDS = {"sites", "utilization", "rnd", "backlog", "customers",
                        "raw_materials", "product_pricing",
                        # II-2-가 매출구성 · II-6-가 주요계약 (260728 신설)
                        "revenue_mix_form", "key_contracts"}
_FINANCIAL_BIZ_FIELDS = {"financial_ops", "financial_soundness", "investment_property"}
# 전사 차원(부문 축이 아닌) 공시 — 지역별 수익과 수출/내수. 축 이름으로 묶이기 전의
# 평평한 키가 계산 게이트다(`revenue_breakdown` 요청 시 want 에 자동으로 합쳐진다).
_ENTITY_WIDE_FIELDS = {"geo_revenue", "export_domestic"}
_CANDIDATE_CONTEXT_FIELDS = {"sites", "utilization", "rnd", "backlog", "customers"}
_CANDIDATE_CONTEXT_DEFAULT_CHARS = 20_000
_CANDIDATE_CONTEXT_MAX_CHARS = 60_000
# 소절 원문 상한 — 하드코딩이 아니라 호출 파라미터다. 정보가 모자라면 호출측 AI 가 올려서 다시 부른다.
# 기본 20,000 은 제조·서비스사를 덮는다. 금융지주는 계열사 반복으로 한 소절이 70k 를 넘는다
# (실측: KB금융지주 재무건전성 70,710 · 미래에셋증권 영업의현황 50,584).
SECTION_CHARS_DEFAULT = 20_000
SECTION_CHARS_MAX = 200_000


async def build_business_details_payload(company_query: str, period: str = "latest",
                                         fields: list[str] | None = None,
                                         bsns_year: str = "", reprt_code: str = "",
                                         context_mode: str = "strict",
                                         context_chars: int = _CANDIDATE_CONTEXT_DEFAULT_CHARS,
                                         section_chars: int = SECTION_CHARS_DEFAULT) -> dict:
    """II.사업의 내용 구조화 추출 tool 진입점. 단계별 타이머(data.timings_ms)로 병목 실측.
    period 기본="latest"(사업·반기·분기 중 최신=최신 데이터). "annual"/"quarterly"로 명시 override.
    bsns_year+reprt_code 둘 다 지정 시 특정 과거 시점(시계열 추이용)을 조회 — period보다 우선."""
    from open_proxy_mcp.services.contracts import ToolEnvelope, AnalysisStatus
    from open_proxy_mcp.services.company import (COMPANY_LOOKUP_NEXT_ACTION,
                                                 company_ambiguous_warning,
                                                 company_not_found_warning,
                                                 resolve_company_query)
    from open_proxy_mcp.dart.client import get_dart_client
    from open_proxy_mcp.services.segment_candidates import find_segment_candidates

    want = set(fields or BUSINESS_DETAILS_FIELDS)
    # 묶음을 요청하면 세 축을 실제로 계산해야 한다. 축 이름을 직접 준 호출은 평평하게 받는다.
    _flat_axes = {k for k in _REVENUE_AXES if k in want}
    if "revenue_breakdown" in want:
        want |= set(_REVENUE_AXES)
    mode = (context_mode or "strict").strip().lower()
    if mode not in {"strict", "candidate"}:
        return ToolEnvelope(tool="business_details", status=AnalysisStatus.ERROR, subject=company_query,
                            warnings=["context_mode는 엄격 또는 candidate여야 합니다"]).to_dict()
    if not isinstance(section_chars, int) or isinstance(section_chars, bool) \
            or not 2_000 <= section_chars <= SECTION_CHARS_MAX:
        return ToolEnvelope(tool="business_details", status=AnalysisStatus.ERROR, subject=company_query,
                            warnings=[f"section_chars는 2000~{SECTION_CHARS_MAX} 사이의 정수여야 합니다"]).to_dict()
    if mode == "candidate":
        if not isinstance(context_chars, int) or isinstance(context_chars, bool):
            return ToolEnvelope(tool="business_details", status=AnalysisStatus.ERROR, subject=company_query,
                                warnings=["context_chars는 1~60000 사이의 정수여야 합니다"]).to_dict()
        if not 1 <= context_chars <= _CANDIDATE_CONTEXT_MAX_CHARS:
            return ToolEnvelope(tool="business_details", status=AnalysisStatus.ERROR, subject=company_query,
                                warnings=["candidate context_chars는 1~60000 사이여야 합니다"]).to_dict()
        if len(want) != 1 or not want <= _CANDIDATE_CONTEXT_FIELDS:
            return ToolEnvelope(tool="business_details", status=AnalysisStatus.ERROR, subject=company_query,
                                warnings=["context_mode=candidate는 sites/utilization/rnd/backlog/customers 중 "
                                          "하나의 fields만 지정해야 합니다"]).to_dict()

    T, t0 = {}, _time.perf_counter()

    def _lap(name):
        nonlocal t0
        T[name] = round((_time.perf_counter() - t0) * 1000)
        t0 = _time.perf_counter()

    resolution = await resolve_company_query(company_query)
    _lap("resolve")
    # AMBIGUOUS 를 **먼저** 잡는다 — 그건 selected 가 항상 None 이라 아래 가드에 먼저 걸려
    # 후보를 손에 쥐고도 「찾지 못했다」로 답해 왔다.
    if resolution.status == AnalysisStatus.AMBIGUOUS:
        return ToolEnvelope(
            tool="business_details", status=AnalysisStatus.AMBIGUOUS, subject=company_query,
            data={"query": company_query, "candidates": resolution.candidates, "timings_ms": T},
            warnings=[company_ambiguous_warning(company_query, resolution.candidates)],
            next_actions=[COMPANY_LOOKUP_NEXT_ACTION]).to_dict()
    if resolution.status == AnalysisStatus.ERROR or not resolution.selected:
        return ToolEnvelope(tool="business_details", status=resolution.status,
                            subject=company_query, data={"timings_ms": T},
                            warnings=[company_not_found_warning(company_query)],
                            next_actions=[COMPANY_LOOKUP_NEXT_ACTION]).to_dict()
    corp = resolution.selected
    client = get_dart_client()

    # KSIC(업종코드)로 금융·REIT 판별 — content 마커 오발 방지(카카오·한화·아모레퍼시픽 등 배제).
    # 64/65/66=금융·보험·금융지원, 68=부동산. 64992=지주회사는 충돌(신한금융 vs SK)이라 content가 최종판정.
    induty = ""
    try:
        _ci = await client.get_company_info(corp["corp_code"])
        induty = (_ci.get("induty_code") or "").strip()
    except Exception:
        pass
    _ind2 = induty[:2]
    _fin_ksic = _ind2 in ("64", "65", "66")      # 금융권
    _reit_ksic = _ind2 == "68"                    # 부동산(REIT 후보)

    if bsns_year or reprt_code:
        if not (bsns_year and reprt_code):
            return ToolEnvelope(tool="business_details", status=AnalysisStatus.ERROR,
                                subject=corp.get("corp_name", ""), data={"timings_ms": T},
                                warnings=["bsns_year와 reprt_code는 함께 지정해야 합니다"]).to_dict()
        reps = await _find_report_for_bsns_year(client, corp["corp_code"], bsns_year, reprt_code)
        _lap("search")
        if not reps:
            return ToolEnvelope(tool="business_details", status=AnalysisStatus.NO_FILING,
                                subject=corp.get("corp_name", ""), data={"timings_ms": T},
                                warnings=[f"{bsns_year}년 reprt_code={reprt_code} 정기보고서 없음"]).to_dict()
    else:
        reps = await _find_report_candidates(client, corp["corp_code"], period)
        _lap("search")
        if not reps:
            return ToolEnvelope(tool="business_details", status=AnalysisStatus.NO_FILING,
                                subject=corp.get("corp_name", ""), data={"timings_ms": T},
                                warnings=[f"{period} 정기보고서 없음"]).to_dict()

    from open_proxy_mcp.dart.client import DartClientError
    latest = reps[0]
    tag0 = _report_period_tag(latest)
    rept = latest
    sec = None
    fetch_method = "get_document"
    fetch_warn = None
    last_err = None
    # 1) 최신 → (014면) 동일기수 원본 순으로 get_document. 첨부/기재정정은 document.xml 부재(014)라도
    #    같은 기수 원본은 본문을 담고 있음(KB금융·삼성화재). 작년 기수로는 폴백 안 함(tag0 일치만).
    for i, cand in enumerate(reps):
        if i > 0 and tag0 and _report_period_tag(cand) != tag0:
            continue
        try:
            sec = await _fetch_getdoc(client, cand["rcept_no"])
            rept = cand
            if i > 0:
                fetch_method = "get_document(정정폴백)"
                fetch_warn = (f"최신 {latest.get('report_nm','')}({latest['rcept_no']}) document.xml 부재(014) "
                              f"→ 동일기수 {cand.get('report_nm','')}({cand['rcept_no']})로 폴백")
            break
        except DartClientError as e:
            last_err = e
            continue
    # 2) get_document 전부 실패 → viewer 웹fetch 폴백(최신 기준). 극소수·느림.
    if sec is None:
        try:
            sec = await _fetch_viewer_sec(client, latest["rcept_no"])
            rept = latest
            fetch_method = "viewer_fallback"
            fetch_warn = f"원문 XML 내려받기 실패(DART {getattr(last_err, 'status', '?')}) → 뷰어 폴백"
        except Exception as ve:
            _lap("fetch")
            return ToolEnvelope(tool="business_details", status=AnalysisStatus.ERROR,
                                subject=corp.get("corp_name", ""),
                                data={"report": {"rcept_no": latest["rcept_no"], "report_nm": latest.get("report_nm")},
                                      "timings_ms": T},
                                warnings=[f"원문 다운로드 실패(DART {getattr(last_err, 'status', '?')}, "
                                          f"뷰어도 실패: {type(ve).__name__})"]).to_dict()
    _lap("fetch")

    form = detect_form(sec.get("toc", []))
    warnings: list[str] = []
    if fetch_warn:
        warnings.append(fetch_warn)
    if not sec.get("biz_text"):
        warnings.append("II.사업의 내용 섹션 미검출(정정본 가능) — 확인 필요")

    # segment_profit: 정형(1콜로 본문+주석 다 있음) → 신뢰게이트 → 후보 raw → N/A
    if form in (FORM_FINANCIAL, FORM_REIT):
        segment = {"status": UNSUPPORTED_FORM, "source": "none",
                   "na_reason": _UNSUPPORTED_FORM_KO,
                   "na_code": f"form_{form}_not_supported_v1"}
    elif "segments" not in want:
        segment = None
    else:
        sp = extract_segment_profit(sec.get("biz_text", ""), sec.get("note_text", ""), sec.get("note_source", ""),
                                    note_html=sec.get("note_html", ""))
        if sp.status == OK and sp.segments:
            _scrub_segments(sp)          # 값없는 행·재무라인 junk 제거 후 신뢰게이트
        # 격자 재판독: 텍스트 경로가 고른 앵커의 표를 행×열 구조로 다시 읽어 이름↔값을
        # 열 인덱스로 결합(외부매출 행 우선 = 연도 간 개념 일관). 기존 게이트(클린+검산)를
        # 통과할 때만 채택 — 실패 시 텍스트 결과 유지(단조 안전).
        try:
            from open_proxy_mcp.services.segment_grid import grid_refine
            gsp = grid_refine(sec.get("note_html", ""), sp)
        except Exception:
            gsp = None
        if gsp is not None:
            _scrub_segments(gsp)
            if gsp.segments and _segment_confident(gsp):
                sp = gsp
        _lap("segment")
        if sp.status == OK and sp.segments and not sp.cross_conflict and _segment_confident(sp):
            segment = {"status": OK, "source": "deterministic", "revenue_metric": sp.revenue_metric,
                       "profit_metric": sp.profit_metric, "unit": sp.unit, "items": sp.segments,
                       "reconciliation": "부문합≈총계 검산 통과",
                       # 이 표가 **이 회사 원문의 어느 절**에서 나왔는지. 회사마다 절 번호·제목이
                       # 다르므로(실측 101건: 번호 26가지) 「III 주석」만으론 원문을 못 찾는다.
                       "source_location": _seg_source_location(sp),
                       "self_check": "이 값이 맥락과 안 맞아 보이면 그대로 쓰지 마세요: "
                                     "① revenue_metric이 외부매출 계열인지 확인(총부문수익류면 내부거래 포함) "
                                     "② 부문합이 연결 매출과 크게 다르면 의심 "
                                     "③ 의심 시 이 tool을 fields=segments로 재호출하면 검산 실패 시 "
                                     "주석 원문 마크다운이 반환되니 원문으로 직접 판단하세요."}
        else:
            segment, _fb_warn = build_segment_fallback(
                sec.get("note_html", ""), sp.na_reason,
                note_text=sec.get("note_text", ""), biz_text=sec.get("biz_text", ""),
                na_code=sp.na_code)
            if _fb_warn:
                warnings.append(_fb_warn)
        # 정형 부문표에 기간(분기 단독·누계·연간)을 붙인다 — 반기·분기보고서의 주석 표는 「3개월」과 「누적」 열이
        # 나란한데 이 표는 첫 열(3개월)을 읽는다. 읽은 열이 무엇인지 밝혀 제품별 표(반기 누계)와 맞춰 보게 한다.
        attach_segment_period(segment, sp, rept.get("report_nm"))

    data = {
        "corp": {"name": corp.get("corp_name"), "corp_code": corp.get("corp_code"), "stock_code": corp.get("stock_code")},
        "report": {"rcept_no": rept["rcept_no"], "report_nm": rept.get("report_nm"), "rcept_dt": rept.get("rcept_dt")},
        "form_type": form,
        "segments": segment if "segments" in want else None,
    }
    # 전사 차원 공시(지역별·제품별 수익) — 부문 주석 구간 격자 판독(검산 통과분만 정형)
    if want & _ENTITY_WIDE_FIELDS:
        if form in (FORM_FINANCIAL, FORM_REIT):
            _ew_base = {"status": UNSUPPORTED_FORM, "extraction_status": "UNSUPPORTED_FORM",
                        "na_reason": "금융·REIT 서식에는 지역별·제품별 수익 표가 없습니다",
                        "na_code": f"form_{form}_not_supported_v1"}
            _ew = {"geo": None, "product": None}
        else:
            _ew_base = {"status": "NOT_COLLECTED", "extraction_status": "NOT_COLLECTED",
                        "na_reason": "검산 가능한 지역별/제품별 수익 표 미검출"}
            _ew_anchor = sp.anchor if ("segments" in want and form not in (FORM_FINANCIAL, FORM_REIT)) else ""
            if not _ew_anchor:
                _ew_anchor = (find_segment_note_region(sec.get("note_text", "") or "")[0]) or ""
            try:
                from open_proxy_mcp.services.segment_grid import scan_entity_wide
                _seg_ok = bool(isinstance(segment, dict) and segment.get("status") == OK)
                _excl = ({_norm_seg_name(s0.get("name", "")) for s0 in sp.segments}
                         if _seg_ok and "segments" in want else set())
                _ew = scan_entity_wide(sec.get("note_html", ""), _ew_anchor, _GEO_NAMES,
                                       product_fallback=not _seg_ok,
                                       exclude_names={n for n in _excl if n})
            except Exception:
                _ew = {"geo": None, "product": None}
        if "geo_revenue" in want:
            _geo = _ew["geo"] or dict(_ew_base)
            if not _ew["geo"]:
                # 「없는가 vs 못 뽑았는가」를 밝힌다 — NOT_COLLECTED 만 내면 읽는 쪽이
                # 회사가 공시를 안 한 건지 우리가 못 읽은 건지 구분할 수 없다.
                try:
                    from open_proxy_mcp.services.segment_grid import absence_signal
                    _geo.update(absence_signal(sec.get("note_html", "")))
                except Exception:
                    pass
                # 기본 period="latest" 는 분기보고서를 고를 수 있는데, 분·반기는 지역별
                # 정보를 생략하는 회사가 있다(자본시장법 시행령 §170). 「없다」로만 내면
                # 사업보고서엔 있는 줄 모른다 — 동우팜투테이블 실측(분기 없음·사업 있음).
                if _geo.get("absence_kind") in ("not_disclosed", "no_segment_note") \
                        and re.search(r"분기|반기", rept.get("report_nm", "") or ""):
                    _geo["absence_hint"] = (
                        f"이 값은 {rept.get('report_nm')} 기준입니다 — 분·반기는 지역별 정보를 "
                        "생략하는 회사가 있습니다. 사업보고서에는 있을 수 있으니 "
                        "reprt_code='11011'(사업보고서)로 다시 조회해 보세요.")
            data["geo_revenue"] = _geo
        # II 매출실적표의 수출/내수 — 260802부터 **독립 축(by_trade)**이다.
        # 종전엔 geo_revenue 안에 중첩돼 있었는데, 기준이 달라(별도 수출 vs 연결 외국 수익)
        # 같은 서랍에 넣으면 한 값의 하위 항목처럼 읽힌다. 실제로는 상호보완이다 —
        # 실측 75건: III 부문 주석이 없는 34건 중 **31건이 II 에 수출 표기**를 갖는다.
        # ⚠ 두 값을 더하거나 비교하지 말 것 — 현대차 1.4x·대한제분 0.5x 로 **방향이 양쪽으로
        #   갈린다**(현지생산 vs 내부거래 제거).
        if want & {"geo_revenue", "export_domestic"}:
            # get_document 경로는 같은 전체 HTML의 경계를 fetch 때 이미 구했다.
            # 뷰어 폴백은 주석 HTML과 사업 HTML이 별개이므로 기존 선택을 유지한다.
            _trade_html = (sec["biz_html"] if fetch_method.startswith("get_document") and "biz_html" in sec
                           else _biz_html_region(sec.get("note_html", "")) or sec.get("biz_html", ""))
            _exp = _export_from_biz_table(_trade_html)
            if "export_domestic" in want:
                # status 를 명시적으로 붙인다 — 묶음의 `available` 판정이 status 를 보므로,
                # 없으면 표가 나왔는데도 「값이 나온 축」에서 빠져 읽는 쪽이 없는 줄 안다
                # (260802 파일럿에서 실측: 현대차 수출 92.73조가 렌더는 되는데 목록엔 없었다).
                data["export_domestic"] = ({**_exp, "status": "SUCCESS"} if _exp else {
                    "status": "NOT_COLLECTED", "extraction_status": "NOT_COLLECTED",
                    "na_reason": "II 매출실적표에서 수출/내수 구분을 찾지 못했습니다"})
            # 옛 호출 호환 — `fields="geo_revenue"` 로 직접 부르던 쪽은 중첩 위치에서 계속 읽는다.
            if _exp and isinstance(data.get("geo_revenue"), dict):
                data["geo_revenue"]["ii_export_domestic"] = _exp
    # 추가 필드: markdown-primary(소절 원문 마크다운 → 호출측 AI 추출). biz 텍스트=hint, full html=md.
    from open_proxy_mcp.services import biz_fields as _bf
    _biz_t = sec.get("biz_text", "")
    _full_html = sec.get("note_html", "")
    # D-트랙(금융·REIT) 시그니처 폴백은 II.사업의내용 구간만 스캔 — III.재무 주석 회계표 오발 차단.
    _biz_html = sec.get("biz_html") or _full_html
    _standard_fields = _STANDARD_BIZ_FIELDS
    _want_financial_ops = "financial_ops" in want and _fin_ksic
    _want_financial_soundness = "financial_soundness" in want and _fin_ksic
    _want_investment_property = "investment_property" in want and (_reit_ksic or _ind2 == "65")
    _full_region_index = _bf.build_region_index(_full_html) if want & _standard_fields else None
    _biz_region_index = (_bf.build_region_index(_biz_html)
                         if _want_financial_ops or _want_financial_soundness or _want_investment_property
                         else None)
    if "sites" in want:
        data["sites"] = _bf.extract_sites(_biz_t, _full_html, _full_region_index)
    if "utilization" in want:
        data["utilization"] = _bf.extract_utilization(_biz_t, _full_html, _full_region_index)
    if "rnd" in want:
        data["rnd"] = _bf.extract_rnd(_biz_t, _full_html, _full_region_index)
    if "backlog" in want:
        data["backlog"] = _bf.extract_backlog(_biz_t, _full_html, _full_region_index)
    if "customers" in want:
        data["customers"] = _bf.extract_customers(_biz_t, _full_html, _full_region_index)
    if "raw_materials" in want:
        data["raw_materials"] = _bf.extract_raw_materials(_biz_t, _full_html, _full_region_index)
    if "product_pricing" in want:
        data["product_pricing"] = _bf.extract_product_pricing(_biz_t, _full_html, _full_region_index)
    if "revenue_mix_form" in want:
        data["revenue_mix_form"] = _bf.extract_revenue_mix_form(_biz_t, _full_html, _full_region_index, section_chars)
        attach_mix_period(data["revenue_mix_form"], rept.get("report_nm"))
    # 폴백 체인이 다 끝난 뒤에 부재 사유를 판정한다 — 체인 도중에 상태를 바꾸면
    # NOT_COLLECTED 를 분기 신호로 쓰는 회수 경로(signal_paragraph 등)가 죽는다.
    for _k in ("sites", "utilization", "rnd", "backlog", "customers",
               "raw_materials", "product_pricing"):
        if _k in data:
            _mark_absence_kind(data[_k], _k, _biz_t)
    if "key_contracts" in want:
        data["key_contracts"] = _bf.extract_key_contracts(_biz_t, _full_html, _full_region_index, section_chars)
    if mode == "candidate":
        candidate_field = next(iter(want))
        strict_result = data.get(candidate_field, {})
        if strict_result.get("extraction_status") == "NOT_COLLECTED":
            candidate = _bf.render_candidate_context(
                candidate_field, _full_html, context_chars, _full_region_index,
            )
            data["candidate_context"] = candidate or {
                "status": "NOT_FOUND",
                "field": candidate_field,
                "context_chars": context_chars,
                "warning": "저신뢰 보조 문맥에 사용할 헤딩 후보를 찾지 못했습니다.",
            }
    # D-트랙 금융·REIT 필드 = KSIC 게이트(금융권만) + content-signature. KSIC로 비금융 원천 배제.
    if _want_financial_ops:
        data["financial_ops"] = _bf.extract_financial_ops(_biz_t, _biz_html, _biz_region_index, section_chars)
    if _want_financial_soundness:
        data["financial_soundness"] = _bf.extract_financial_soundness(_biz_t, _biz_html, _biz_region_index, section_chars)
    # 투자부동산: 부동산(68=REIT)·보험(65=투자부동산 보유)만. 지주(64)는 primary가 영업현황이라 제외
    # (broadened 임대료/임차인 시그니처가 지주 프로즈에 과발하던 것 방지). _biz_html=II구간만(III회계표 배제).
    if _want_investment_property:
        data["investment_property"] = _bf.extract_investment_property(_biz_t, _biz_html, _biz_region_index, section_chars)
    # 자산가치(토지·투자부동산·지분증권 원가vs공정가치)는 별도 tool asset_holdings로 이관(260720).
    # 세 축을 한 서랍장으로 묶는다. 칸막이(출처 라벨)는 남기고, 축 이름을 직접 요청한 경우에만
    # 평평한 키도 함께 남긴다 — 기본 호출에서 같은 내용이 두 번 실리지 않게.
    if "revenue_breakdown" in want:
        axes, available, needs_review = {}, [], []
        for flat, axis in _REVENUE_AXES.items():
            val = data.get(flat)
            if val is None:
                val = {"status": "NOT_COLLECTED", "extraction_status": "NOT_COLLECTED",
                       "na_reason": "이 보고서에서 해당 축을 산출하지 않음"}
            axes[axis] = {**val, "source": _REVENUE_AXIS_SOURCE[axis]}
            # 수출/내수는 by_trade 로 독립했다. geo_revenue 에 남긴 중첩본은 **옛 평평 호출
            # 전용 호환**이라, 묶음 안에서까지 실으면 같은 표가 두 번 나온다(260802 파일럿
            # 실측: HD현대일렉트릭에서 지역별 안에 한 번·수출/내수 축에 또 한 번).
            if axis == "by_region":
                axes[axis].pop("ii_export_domestic", None)
            # 값이 나온 축과 '원문만 있고 값은 못 믿는' 축을 섞지 않는다 — 섞으면 안내가 거짓이 된다
            # (남광토건: 제품별이 시공실적 표라 검토필요인데 available 에 들어가 있었다).
            st, ext = val.get("status"), val.get("extraction_status")
            if st in ("OK", "MARKDOWN", "SUCCESS") or ext == "SUCCESS":
                available.append(axis)
            elif st == "NEEDS_REVIEW" or ext == "NEEDS_REVIEW":
                needs_review.append(axis)
            if flat not in _flat_axes:
                data.pop(flat, None)
        data["revenue_breakdown"] = {**axes, "available": available,
                                     "needs_review": needs_review,
                                     "guidance": _REVENUE_BREAKDOWN_GUIDANCE}
    data["induty_code"] = induty or None
    _lap("Afields")
    data["fetch_method"] = fetch_method   # "get_document"(1 API콜) | "viewer_fallback"(014 등 웹fetch)

    T["total"] = sum(v for k, v in T.items())
    data["timings_ms"] = T
    return ToolEnvelope(tool="business_details", status=AnalysisStatus.EXACT,
                        subject=corp.get("corp_name", ""), data={k: v for k, v in data.items() if v is not None},
                        warnings=warnings).to_dict()
