"""trading_data — 주가·시총·상장주식수 시계열 + 시장·섹터 시총 집계 + 단일시점 시세.

`price_multiple_data`(배수)와 갈라져 있다. 저쪽은 **배수**(PER·PBR·배당수익률), 여기는 **양(量)** —
가격·시총·주식수 그 자체다. 두 축이 한 tool 에 있으면 「PER 시계열」과 「시총 시계열」이 같은
파라미터를 두고 다투게 되고, 실제로 그래서 갈랐다(260824).

★ 시총의 정의가 `opm_val_market.cap` 과 다르다. 저쪽은 배수 분모를 가진 종목만 더한 값이라
  분자·분모 모집단이 맞는 대신 시장 전체가 아니다(실측 3.8% 낮음). 여기 `cap` 은 그 날 상장된
  **전 종목**(우선주 포함) 합이다 — KRX 공표 시총과 같은 모집단. 표를 아예 나눠 뒀다(krx_cap_agg).

★ 주간 저장 시계열(`krx_weekly`)에는 OHLC·거래량·거래대금이 없다 — 종가·시총·상장주식수 3개뿐이다.
  그 넷은 `scope=quote` 가 준다. **최근 약 10년(최신 거래일 − 10년 − 1주)은 DB**(일별 시세 저장분, 서버 백그라운드 갱신기가 매 거래일 채운다 — KRX 0콜),
  그보다 오래된 날짜만 KRX 를 직접 불러 그 날짜만 준다(2콜, 전종목 응답은 날짜별 소형 LRU 에 2일치 보관).
  `scope=firm` 시계열의 **끝점**은 일별 저장분의 그 종목 최신 한 줄(`price_latest`)이다(261018) — 주간 표는 닫힌 주만 갖게 될 것이라
  「이번 주 최신값」을 주간 표에 기대지 않는다(`_with_daily_tail`).

★ **수정주가가 아니다.** `close` 는 그 날의 실제 종가다 — 액면분할·병합 전후로 끊긴다.
  배수(PER·PBR)는 시총 기반이라 불변이지만 **가격 시계열은 그렇지 않다.** 산출물이 그 사실을
  `price_adjusted: false` 로 명시하고, 구간 안에 조정 이벤트가 있으면 경고를 단다.
"""
from __future__ import annotations

import asyncio
import os
from collections import OrderedDict
from typing import Any

from open_proxy_mcp.company_resolver import share_class_ticker
from open_proxy_mcp.dart.client import register_unbudgeted_cache as _register_unbudgeted_cache
from open_proxy_mcp import krx_api
from open_proxy_mcp.krx_daily import price_dates, read_quote

from open_proxy_mcp.krx_retention import weekly_window_note, with_daily_tail
from open_proxy_mcp.krx_ticks import TICK_ROUNDING_LABEL, is_tick_rounding
from open_proxy_mcp.market_codes import KQ as MKT_KQ, KS as MKT_KS, to_label as mkt_label
from open_proxy_mcp.services.sector_class import MAJOR, MID, canon as _class_canon, db_scheme as _db_scheme
from open_proxy_mcp.services.company import COMPANY_LOOKUP_NEXT_ACTION, company_not_found_warning
from open_proxy_mcp.services.price_multiple_data import (
    _DB_ERROR_PAYLOAD_WARN,
    _KRX_CACHE,
    _db_call,
    _fetch_live_snapshot,
    _gather_db,
    _pg_rows,
    _read_weekly,
    _resolve_listed,
    _weekly_bounds,
    COLD_CAP_AGG,
    _read_agg,
    agg_degraded_note,
)
from open_proxy_mcp.krx_retention import COLD_DEGRADED_NOTE, weekly_cold_note   # 261019 콜드 서빙(3년 하한 이전 주간 곡선)

TOOL = "trading_data"

_num = krx_api.to_int       # KRX 숫자 문자열(쉼표 포함) → 정수 — 정의는 `krx_api.to_int` 한 곳

_SCHEMES = {
    "market": "시장 전체 (KOSPI·KOSDAQ)",
    MAJOR: "업종 대분류 10",
    MID: "업종 중분류 28",
}

#: 과거일 시세의 **전종목 응답**을 날짜별로 2일치까지 보관하는 작은 LRU. 보관 창(최근 약 10년) 밖의 날짜를 조회하면 KRX 를
#: 2콜 부르는데, 종전에는 그 응답을 버리고 한 줄만 기억했다 — 한 사용자가 650종목을 훑으면 같은 날짜를 650번 불렀다(10/17 실제 사례).
#: 이제 날짜당 1회다. 구조 {basDd: {단축코드: 줄인 행}}, 가장 오래 안 쓴 날짜부터 밀려난다. 줄인 행의 모양은 `_KRX_CACHE` 와 같다(`krx_api.ROW_KEYS`).
#: `_KRX_CACHE`(32MB, 오늘 스냅샷)에는 넣지 않는다 — 임의 과거일 조회가 오늘 스냅샷을 밀어내면 `_market_for`(배수 산출)가
#: 매번 KRX 를 다시 부르게 된다. 남의 캐시를 오염시키지 않으려고 작은 장부를 따로 둔다(행을 줄이면 하루 ≈ 2~3MB).
#: ★ 한 시장이라도 비어 온 응답은 담지 않는다 — 반쪽을 담으면 비어 온 시장의 종목이 그 날짜에 영영 없는 것이 된다.
_QUOTE_DAYS: "OrderedDict[str, dict[str, dict]]" = OrderedDict()
_QUOTE_DAYS_MAX = 2

# 상한이 있는 쪽도 올린다 — **대조군**이다. 예산 없는 캐시가 자랄 때 이쪽이 평평하면
# 「자라는 건 상한 없는 것들」이 눈으로 갈린다. 하나만 보면 그 판정을 못 한다.
_register_unbudgeted_cache("trading_quote", lambda: _QUOTE_DAYS)


#: 시계열 해상도. 저장분은 **주간**이라 `weekly` 가 원본이고 `monthly` 는 월말 다운샘플이다.
#: 기본값이 스코프마다 다른 이유 — 종목 주가는 주 단위 움직임이 분석 대상이지만, 시장·섹터
#: **시총 집계**는 월 단위면 충분하다. 전 구간 주간이면 payload 가 134KB(≈35k 토큰)까지
#: 커지는데, 지수 수준에서 그 4배 해상도가 더 알려주는 것이 없다. 필요하면 명시로 올린다.
_FREQ_DEFAULT = {"firm": "weekly", "market": "monthly", "sector": "monthly"}

#: 해상도 말 → 정규 이름. 261031: 종전에는 모르는 말(「daily」 포함)을 거르지 않고 그대로 받아, 주간 점을 주면서
#:   응답에는 `freq:"daily"` 라고 적었다 — 읽는 AI 가 일간 곡선을 받은 줄 알고 차트를 그렸다(실사용 대화).
_FREQ_ALIASES = {
    "daily": "daily", "day": "daily", "d": "daily", "일간": "daily", "일별": "daily", "일": "daily", "일봉": "daily",
    "weekly": "weekly", "week": "weekly", "w": "weekly", "주간": "weekly", "주별": "weekly", "주": "weekly", "주봉": "weekly",
    "monthly": "monthly", "month": "monthly", "m": "monthly", "월간": "monthly", "월별": "monthly", "월": "monthly",
    "월말": "monthly", "월봉": "monthly",
}
#: 스코프마다 저장분이 줄 수 있는 해상도. 종목은 최근 약 10년이 일별 저장분에 있다. 시장·섹터 시총 집계는 주간 저장분뿐이다.
_FREQ_SUPPORTED = {"firm": ("daily", "weekly", "monthly"), "market": ("weekly", "monthly"), "sector": ("weekly", "monthly")}


def _norm_freq(freq: str, scope: str) -> tuple[str | None, str | None]:
    """요청 해상도 → (실제로 줄 해상도, 경고 한 줄). 모르는 말이면 (None, 안내) — 추측해서 다른 해상도로 답하지 않는다.
    그 스코프에 없는 해상도(시총 집계의 일간)는 가장 가까운 주간으로 주고 그 사실을 경고로 밝힌다 — 응답의 `freq` 는 **실제** 해상도다."""
    raw = (freq or "").strip().lower()
    if not raw:
        return _FREQ_DEFAULT[scope], None
    canon = _FREQ_ALIASES.get(raw)
    ok = _FREQ_SUPPORTED[scope]
    if canon is None:
        return None, f"freq '{freq}' 를 모릅니다 — {' / '.join(ok)} 중 하나(비우면 {_FREQ_DEFAULT[scope]})."
    if canon not in ok:
        return "weekly", (f"⚠ 요청한 해상도 {canon} 은 이 스코프에 없습니다 — 시총 집계는 주간 저장분(주 마지막 거래일)뿐이라 "
                          "주간으로 답했습니다(`data.freq` = 실제 해상도). 종목 하나의 일간 곡선은 `scope=\"firm\"`, `freq=\"daily\"`.")
    return canon, None


def _downsample(series: list[dict], freq: str) -> list[dict]:
    """월말 다운샘플. 시장·섹터는 (asof, market) 이 키라 **시장별로 따로** 접어야 한다 —
    한 덩어리로 접으면 같은 달의 KOSPI 가 KOSDAQ 에 덮여 한 시장이 통째로 사라진다."""
    if freq != "monthly":
        return series
    keep: dict[tuple, dict] = {}
    for s in series:
        keep[(s["asof"][:6], s.get("market"))] = s
    return [keep[k] for k in sorted(keep, key=lambda k: (k[0], k[1] or ""))]


def _err(subject: str, status: str, *warns: str) -> dict[str, Any]:
    return {"tool": TOOL, "status": status, "subject": subject, "warnings": list(warns)}


def _not_found(company: str) -> dict[str, Any]:
    """회사를 못 찾았을 때 — 다른 도구와 같은 정본 안내(`company_not_found_warning`: 사명 변경 행선지·종목코드 탈출구·회사 명부 기준 시각).
    261018: 종전엔 입력 이름만 되풀이한 「…찾지 못했습니다.」 한 줄이라, 같은 입력을 `price_multiple_data` 는 정본 안내로 답하는데 여기만 달랐다
    (공용 해석기 `_resolve_listed` 를 거쳐 `resolve_company_query` 를 직접 부르지 않아 안내 일관성 시험에 안 걸렸다)."""
    out = _err(company, "not_found", company_not_found_warning(company, listed_only=True))
    out["next_actions"] = [COMPANY_LOOKUP_NEXT_ACTION]
    return out


def _quoted_ticker(corp: dict) -> tuple[str, str]:
    """(시세를 읽을 종목코드, 종류주 안내). 종류주(우선주 등) 코드로 물었으면 그 종류주 코드 — 회사(보통주)가 아니라 그 종목 자체의
    시세·시총·상장주식수를 준다(261018: 종전엔 원장에 보통주 코드만 있어 005935 가 「못 찾음」이었다). 아니면 원장의 종목코드, 안내 없음."""
    stock = (corp.get("stock_code") or "").strip()
    cls = share_class_ticker(corp)
    if not cls or not stock:
        return stock, ""
    return cls, (f"{cls} 는 {corp.get('corp_name') or stock}(보통주 {stock})의 종류주(우선주 등) 종목코드입니다 — 이 응답의 "
                 f"종가·시총·상장주식수는 이 종류주 자체의 값입니다(보통주 아님). 보통주는 company=\"{stock}\".")


def _subject(corp: dict, company: str, ticker: str, class_note: str) -> str:
    """응답 제목 — 「삼성전자(005930)」. 종류주면 「삼성전자 종류주(005935)」(원장에 종류주 이름이 없어 발행 회사 이름에 붙인다)."""
    return f"{corp.get('corp_name', company)}{' 종류주' if class_note else ''}({ticker})"


def declare_inferred(payload: dict[str, Any]) -> dict[str, Any]:
    """이름이 정확히 맞지 않아 **추정으로 고른** 기업을 응답 맨 앞에 밝힌다 — 다른 도구(`declare_weak_resolution`)와 같은 문장(261018).

    종전엔 이 도구만 그 고지를 버렸다 — 「삼성전자우」가 삼성전자(보통주) 시세로 경고 없이 바뀌었다(우선주 이름은 원장에 없어
    오타 교정으로 보통주 회사에 닿는다). 고지는 「종목코드로 다시」를 안내하고, 우선주는 그 종목코드로 부르면 그 종목 자체 시세를 준다.
    종류주 **코드** 고지는 싣지 않는다 — 이 도구는 그 종류주 자체의 값을 주므로 따로 적는다(`_quoted_ticker`)."""
    from open_proxy_mcp.services.contracts import _weak_resolution_warnings

    lines = _weak_resolution_warnings()
    if not lines or not isinstance(payload, dict):
        return payload
    payload["warnings"] = lines + [w for w in payload.get("warnings") or [] if w not in lines]
    return payload


# ── DB 미연결 vs DB 장애 ──────────────────────────────────────────────────────
# `_pg_rows` 는 **둘 다 None** 으로 돌려준다(`DATABASE_URL` 미설정 / 접속 실패). 종전에는 그 None
# 을 전부 「일시 장애 · 잠시 후 재시도」로 안내했는데, 스냅샷 DB 를 아예 붙이지 않은 서버에서는
# 그 안내가 **거짓**이다 — 재시도해도 영원히 안 된다(260828 U 실사용 지적 A-1). 여기서 갈라
# 낸다: 미설정이면 그렇게 말하고, 줄 수 있는 최신 1시점은 KRX 라이브로 준다.
_DB_UNSET_WARN = ("이 서버에는 스냅샷 DB(`DATABASE_URL`)가 연결돼 있지 않습니다 — **재시도해도 "
                  "되지 않습니다.** 저장 시계열(주간 시세·시총 집계)을 쓰는 조회는 이 서버에서 "
                  "제공되지 않습니다.")
#: 시총 집계 저장분이 비었을 때(배치 미실행). 261018: 사용자 문장에 표·배치 이름(종전 「krx_cap_agg 비어있음 —
#: krx_cap_agg.py 배치 미실행」)을 쓰지 않는다 — 260907 저장소 이름 정리(`_DB_UNSET_WARN` 의 「주간 시세·시총 집계」)와 같은 말.
_CAP_AGG_EMPTY_WARN = "시총 집계 저장분이 비어 있음 — 집계 배치 미실행."
#: 261019: 섹터 집계(krx_cap_agg)의 하한 이전 업종 행도 업종분류 보강분으로 다시 집계했다(콜드 서빙본 — 하한 이전 주간 시세 전 행,
#:   `scripts/krx_cap_agg.py --cold-sqlite`). 종전(261018)엔 그 구간이 보강 전 값이라 버킷 종목 수·시총이 20231016 앞뒤로 계단처럼 바뀌어
#:   (코스닥 건강관리 20231013 228 → 20231020 258종목) 그 날짜를 넘는 시계열에 경고를 붙였다 — 다시 집계 뒤 같은 두 주가 257 → 258 이라 경고를 지웠다.
_UNCLASSIFIED_BUCKET = {"bucket": "_UNCLASSIFIED", "label": "미분류"}
_LIVE_ONLY_WARN = ("⚠ **KRX 라이브 · 시계열 아님** — 스냅샷 DB 가 없어 최신 1시점만 KRX 에서 직접 "
                   "받아온 값입니다. 과거 추이·기간 비교는 이 서버에서 할 수 없습니다.")


def _db_configured() -> bool:
    return bool(os.getenv("DATABASE_URL"))


def _db_missing_payload(subject: str, *extra: str) -> dict[str, Any]:
    """DB 미설정(영구) 과 접속 실패(일시)를 status 로 가른다."""
    if _db_configured():
        return _err(subject, "db_error", _DB_ERROR_PAYLOAD_WARN)
    return _err(subject, "db_unconfigured", _DB_UNSET_WARN, *extra)


async def _live_split() -> tuple[str | None, dict[str, dict], dict[str, list]]:
    """KRX 최신 거래일 전종목 스냅샷 — (거래일, {단축코드: row}, {"KOSPI": [...], "KOSDAQ": [...]}).

    시장 합계는 그 시장 태그가 있어야 계산되므로 스냅샷의 줄인 행을 시장 태그(`krx_api.MARKET_TAG` — 호출한 endpoint 기준)로 가른다
    (추가 콜 없음. 종전에는 캐시에 시장별 원본 목록을 따로 담아 두었다).
    """
    dd, snap = await _fetch_live_snapshot()
    if not dd:
        return None, {}, {}
    kospi, kosdaq = krx_api.split_markets(snap)
    return dd, snap, {"KOSPI": kospi, "KOSDAQ": kosdaq}


# ── 1. 종목 시계열 ────────────────────────────────────────────────────────────
async def _firm_live_fallback(name: str, ticker: str) -> dict[str, Any]:
    """스냅샷 DB 가 없을 때의 **최신 1시점** 폴백 — KRX 라이브 종가·시총·상장주식수.

    시계열은 못 준다. 그래도 「아무것도 못 준다」와 「최신값은 준다」는 다르고, 같은 서버에서
    `price_multiple_data` 는 이 경로로 시총을 정상 반환하고 있었다(260828 U 실사용). 값의 출처와
    한계(`source` · `timeseries_available`)를 payload 와 md 양쪽에 박아 둔다.
    """
    dd, snap, _ = await _live_split()
    row = snap.get(ticker) if dd else None
    if not row:
        return _db_missing_payload(
            name, "KRX 라이브 폴백도 실패했습니다 — KRX 키 미설정이거나 상류가 응답하지 않습니다.")
    latest = {"asof": dd, "close_krw": _num(row.get("TDD_CLSPRC")),
              "mktcap_krw": _num(row.get("MKTCAP")), "list_shrs": _num(row.get("LIST_SHRS"))}
    return {"tool": TOOL, "status": "ok", "subject": f"{name}({ticker})",
            "data": {"scope": "firm_live", "ticker": ticker,
                     "market": mkt_label(row.get("MKT_NM") or ""),
                     "as_of": dd, "latest": latest, "series": [],
                     "timeseries_available": False, "source": "KRX 라이브",
                     "price_adjusted": False,
                     "method": "KRX 정보데이터시스템 일별매매정보(stk/ksq_bydd_trd) 원본 — "
                               "그 거래일 실제 종가. 수정주가가 아닙니다."},
            "warnings": [_DB_UNSET_WARN, _LIVE_ONLY_WARN]}


#: 종목 시계열 한 줄의 칸 — 주간 질의와 끝점 질의가 **같이 쓴다**(261018). 두 결과를 한 목록으로 잇고 아래에서 위치로 읽으므로,
#: 칸 목록을 한 곳에만 두어 한쪽만 바뀌어 칸이 조용히 어긋나는 일을 막는다.
_FIRM_COLS = "price_dd, market, close, mktcap, list_shrs"
_FIRM_WEEKLY_SQL = f"SELECT {_FIRM_COLS} FROM krx_weekly WHERE ticker=%s AND price_dd>=%s ORDER BY price_dd"
#: 같은 칸을 콜드 서빙본(같은 이름의 뷰 `krx_weekly`)에서 읽을 때의 칸 목록 — 261019(설계 v03 D2).
_FIRM_COLD_COLS = tuple(c.strip() for c in _FIRM_COLS.split(","))
#: 종목 시계열의 끝점 — 일별 저장분에서 그 종목의 가장 늦은 한 줄. ticker 조건이 뷰의 창 아래 인덱스로 내려가 한 종목만 읽는다.
_FIRM_TAIL_SQL = f"SELECT {_FIRM_COLS} FROM price_latest WHERE ticker=%s"

#: 시계열 출처 설명 — 끝점을 실제로 이었는지에 따라 고른다(261018). 잇지 않았으면(지금 거의 모든 종목) 종전 문구 그대로다.
_FIRM_METHOD_WEEKLY = ("KRX 정보데이터시스템 → 주간 시세 저장분(주 마지막 거래일 보존, 매일 갱신). "
                       "mktcap=상장주식수×종가(우선주는 별도 종목). "
                       "OHLC·거래량·거래대금은 저장하지 않습니다 — `scope=quote` 참조.")
_FIRM_METHOD_TAIL = ("KRX 정보데이터시스템 → 주간 시세 저장분(주마다 그 주 마지막 거래일 한 점). "
                     "마지막 점은 주간 저장분보다 늦은 일별 시세 저장분의 그 종목 최신 거래일(매 거래일 갱신). "
                     "mktcap=상장주식수×종가(우선주는 별도 종목). "
                     "이 시계열에는 OHLC·거래량·거래대금이 없습니다 — `scope=quote` 참조.")
#: 261031 일간 곡선(freq=daily) — 일별 시세 저장분(최근 약 10년)의 그 종목 전 거래일. 그보다 이른 요청 구간은 주간 점으로 앞에 잇는다.
_FIRM_METHOD_DAILY = ("KRX 정보데이터시스템 → 일별 시세 저장분(최근 약 10년 — 최신 거래일 − 10년 − 1주, 매 거래일 갱신)의 그 종목 전 거래일. "
                      "그보다 이른 요청 구간은 주간 시세 저장분(주마다 그 주 마지막 거래일 한 점)으로 앞에 잇고 이음매는 `data.daily_from`. "
                      "mktcap=상장주식수×종가(우선주는 별도 종목). "
                      "이 시계열에는 OHLC·거래량·거래대금이 없습니다 — `scope=quote` 참조.")
#: 일간 곡선 — 일별 저장분(`krx_daily` 뷰, 보관 창 약 10년)에서 그 종목의 요청 구간 전 거래일. 칸은 주간 질의와 같은 순서다.
_FIRM_DAILY_SQL = ("SELECT trd_dd, market, close, close * list_shrs, list_shrs FROM krx_daily "
                   "WHERE ticker=%s AND trd_dd>=%s ORDER BY trd_dd")


def _splice_daily(weekly: list | None, daily: list | None) -> tuple[list | None, str | None]:
    """주간 행 + 일별 행 → (이은 행, 일별이 시작한 날). 일별 첫날보다 이른 주간 점만 앞에 남긴다(같은 날·이후는 일별이 이긴다).
    일별 읽기가 실패(None)했거나 비었으면 주간 그대로 + None — 호출자가 「일간을 못 줬다」고 밝힌다."""
    if weekly is None or not daily:
        return weekly, None
    start = daily[0][0]
    return [r for r in weekly if r[0] < start] + list(daily), start


def _with_daily_tail(rows: list | None, tail: list | None, lo: str) -> list | None:
    """주간 행 끝에 일별 최신 한 줄을 잇는다 (261018) — 규칙은 `krx_retention.with_daily_tail` 한 곳이다(배수 도구 곡선과 공용, 261021).
    주간 읽기가 실패(None)면 그대로 None, 꼬리를 쓰지 않으면 받은 `rows` 객체를 그대로 돌려준다 — 호출자는 `is` 로 꼬리를 이었는지 가린다."""
    return with_daily_tail(rows, tail, lo)


async def build_firm_series_payload(company: str, format: str = "md",
                                    since: str = "", freq: str = "") -> dict[str, Any]:
    """한 종목의 종가·시총·상장주식수 시계열 — 주간 시세 저장분 + 끝점은 일별 저장분의 최신 한 줄.
    DB 3왕복(보존 하한 → 주간·끝점 겹쳐 읽기 → 조정 이벤트)."""
    if not (company or "").strip():
        return _err(company, "invalid", "company 가 필요합니다 — 종목명 또는 6자리 코드.")
    freq, freq_err = _norm_freq(freq, "firm")
    if freq is None:
        return _err(company, "invalid", freq_err)
    # 「코스피 시총 상위 100」 같은 문장은 종목이 아니라 유니버스다 — 순위표로 답한다(260916).
    from open_proxy_mcp.services.universe import universe_phrase
    phrase = universe_phrase(company)
    if phrase:
        payload = await build_universe_payload(phrase[0], format=format)
        payload.setdefault("warnings", []).insert(
            0, f"회사명 자리의 문장을 유니버스 「{phrase[0]}」 으로 읽어 시총 순위표로 답했다. "
               "다음부터는 유니버스 조회(universe 인자)로 주면 된다.")
        return payload
    corp, early = await _resolve_listed(company)
    if early:
        early["tool"] = TOOL
        return early
    if not corp:
        return _not_found(company)
    ticker, class_note = _quoted_ticker(corp)
    if not ticker:
        return _err(corp.get("corp_name", company), "unlisted", "비상장 — 시세 시계열이 없습니다.")

    # 261017: 주간 시세는 **보존 하한(저장된 최신 주의 달력 3년 전) 이후만** 준다. `krx_weekly` 는 최근 3년 + 종목별로
    #   해마다 마지막 행(연말 행)만 남기도록 줄이는데, 하한 이전을 그대로 읽으면 촘촘한 주간 곡선 앞에 1년 간격 점이
    #   조용히 섞인다. since 가 없으면(전 기간) 하한부터, since 가 하한보다 이르면 하한으로 올려 읽고 그 사실을 말한다.
    latest_wk, floor = await _weekly_bounds()
    req = (since or "").strip()
    if len(req.replace("-", "")) == 8 and req.replace("-", "").isdigit():
        req = req.replace("-", "")
    lo = max(req, floor) if req else floor
    # 261018: 끝점(이번 주 최신값)은 일별 저장분에서 같이 읽는다. 두 읽기는 서로 입력이 필요 없어 한 왕복으로 겹친다.
    # 261019(설계 v03 D2): 주간 읽기는 `_read_weekly` 한 곳을 거친다 — 하한 이전이 필요하면 콜드 서빙(DB 밖 서빙본)을 겹쳐 읽어 앞에 잇는다.
    #   꺼져 있거나(`OPM_COLD`≠1) 필요 없으면 종전 질의 결과 그대로다. `cold` = 콜드가 한 일(None = 관여 안 함).
    # 261031: 일간(freq=daily)이면 끝점 한 줄 대신 일별 저장분의 요청 구간 전체를 같은 왕복에서 읽는다.
    want_daily = freq == "daily"
    (weekly, cold), tail = await _gather_db(
        _read_weekly(ticker, req, latest_wk, floor, _db_call(_pg_rows, _FIRM_WEEKLY_SQL, (ticker, lo)), _FIRM_COLD_COLS),
        _db_call(_pg_rows, _FIRM_DAILY_SQL if want_daily else _FIRM_TAIL_SQL,
                 (ticker, req or "00010101") if want_daily else (ticker,)))
    cold_used = bool(cold and cold.used)
    daily_from = None
    if want_daily:
        rows, daily_from = _splice_daily(weekly, tail)
        daily_end = False
    else:
        rows = _with_daily_tail(weekly, tail, lo)
        daily_end = rows is not weekly       # 끝점을 일별 저장분에서 이었나 — 출처 설명이 사실과 맞게
    window_note = (weekly_window_note(floor)
                   + " 연말 시총·배수는 `price_multiple_data` 의 `scope=firm_history` 연말 항목에서 전체 기간으로 볼 수 있습니다."
                   + (f" (요청한 since {req} 가 하한보다 이르러 하한부터 줍니다.)" if req and req < floor else ""))
    if cold is not None and not cold_used:   # 켜져 있는데 이번에 보관본을 못 읽었다 — 종전 안내 + 일시 한 줄
        window_note += " " + COLD_DEGRADED_NOTE
    if rows is None:
        name = corp.get("corp_name", company)
        if _db_configured():
            return _err(name, "db_error", _DB_ERROR_PAYLOAD_WARN)
        live = await _firm_live_fallback(name, ticker)
        if class_note and live.get("status") == "ok":
            live["subject"] = _subject(corp, company, ticker, class_note)
            live.setdefault("warnings", []).insert(0, class_note)
        return live
    if not rows:
        return _err(corp.get("corp_name", company), "no_data",
                    *([class_note] if class_note else []),
                    f"저장 시세에 {ticker} 시계열이 없습니다 (신규상장·상장폐지 가능).",
                    *([] if cold_used else [window_note]))

    if want_daily and daily_from is None:    # 일별 저장분을 못 읽었거나 그 종목 행이 없다 — 주간으로 답하고 응답 해상도도 주간이다
        freq = "weekly"
    full = [{"asof": r[0], "close_krw": r[2], "mktcap_krw": r[3], "list_shrs": r[4]} for r in rows]
    series = _downsample(full, freq)
    latest, first = full[-1], full[0]        # 최신·시작은 **원본** 기준(다운샘플이 잘라내도 사실은 그대로)

    # 조정 이벤트 — 가격 시계열은 수정주가가 아니라 여기서 끊긴다. 있으면 반드시 말한다.
    raw_ev = await asyncio.to_thread(
        _pg_rows, "SELECT event_dd, adj_factor, prev_close, base_price, market, label_confidence FROM krx_adj_events "
                  "WHERE ticker=%s AND event_dd>=%s AND event_dd<=%s AND adj_factor IS NOT NULL "
                  "AND adj_factor <> 1 ORDER BY event_dd",
        (ticker, first["asof"], latest["asof"])) or []
    # 261019: 기준가가 전일 종가를 호가단위에 맞춘 것뿐인 날(×1.0014 류 — 기업 행위 아님)은 불연속으로 세지 않고 따로 밝힌다.
    #   예전엔 하나31호스팩(469900)처럼 이런 날만 10회 있는 종목도 「기준가 조정 10회 … 불연속」이었다(`open_proxy_mcp/krx_ticks.py`).
    ev: list[tuple[str, float]] = []
    ticks: list[tuple[str, float]] = []
    for r in raw_ev:
        d, c, pc, bp, mk, conf = (list(r) + [None] * 6)[:6]
        tick = conf == TICK_ROUNDING_LABEL or is_tick_rounding(pc, bp, mk, d)
        (ticks if tick else ev).append((d, c))
    tick_days = {d for d, _ in ticks}

    warns = ([class_note] if class_note else []) + [
        f"**수정주가 아님** — 종가는 그 날 실제 종가입니다. 시총·주식수는 조정 전후로 "
        f"연속이지만 주가는 끊깁니다."]
    if not cold_used and (not req or req < floor) and (not daily_from or not req or req < daily_from):
        warns.append(window_note)
    elif cold_used and cold.first_cold:      # 261019: 하한 이전을 보관본에서 이었다 — 이음매 문장(값·주 정의는 같다)
        warns.append(weekly_cold_note(cold.first_cold, cold.seam))
    if want_daily and daily_from is None:
        warns.append("⚠ 일간 곡선을 요청했지만 일별 시세 저장분에서 이 종목 행을 읽지 못해 **주간**으로 답했습니다"
                     "(`data.freq` = 실제 해상도). 일별 저장분은 최근 약 10년만 있습니다.")
    elif daily_from and full[0]["asof"] < daily_from:
        warns.append(f"일간은 {daily_from} 부터입니다(일별 시세 저장분 = 최근 약 10년). 그보다 이른 구간은 주마다 그 주 마지막 거래일 "
                     "한 점(주간)으로 앞에 이었습니다 — 이음매 `data.daily_from`.")
    if ev:
        warns.append(f"⚠ 구간 내 기준가 조정 {len(ev)}회 "
                     f"({', '.join(f'{d}(×{c:g})' for d, c in ev[:5])}"
                     f"{' …' if len(ev) > 5 else ''}) — 가격 시계열이 그 지점에서 불연속입니다. "
                     f"연속 비교가 필요하면 시가총액을 쓰세요(조정 불변).")
    if ticks:
        warns.append(f"기준가를 호가단위에 맞춘 날 {len(ticks)}회"
                     f"({', '.join(f'{d}(×{c:g})' for d, c in ticks[:3])}{' …' if len(ticks) > 3 else ''})는 "
                     "전일 종가를 호가단위로 올리거나 내린 것뿐이라(기업 행위 아님) 불연속으로 세지 않았습니다.")
    return {"tool": TOOL, "status": "ok",
            "subject": _subject(corp, company, ticker, class_note),
            "data": {"scope": "firm", "ticker": ticker,
                     **({"issuer_ticker": (corp.get("stock_code") or "").strip()} if class_note else {}),
                     # 261019(설계 v03 D2): 콜드 서빙으로 이었을 때만 cold_until·sources — 꺼짐·강등 응답은 칸이 종전 그대로다
                     **({"cold_until": cold.seam,
                         "sources": {"cold": cold.n_cold, "db_weekly": len(full) - cold.n_cold - int(daily_end),
                                     "db_daily_tail": int(daily_end)}} if cold_used else {}),
                     "market": rows[-1][1],
                     "as_of": latest["asof"], "from": first["asof"],
                     "weekly_from": cold.start if cold_used else floor, "points": len(series),
                     "freq": freq, "points_weekly": len(full),
                     # 261031 일간: 일별 저장분에서 온 점 수와 그 첫날(이음매) — 그 앞은 주간 점이다. 주간·월간 응답에는 칸이 없다(종전 그대로).
                     **({"points_weekly": sum(1 for s in full if s["asof"] < daily_from),
                         "points_daily": sum(1 for s in full if s["asof"] >= daily_from),
                         "daily_from": daily_from} if daily_from else {}),
                     "latest": latest, "series": series,
                     "price_adjusted": False,
                     # 호가단위 맞춤도 지우지 않는다 — 그 날만 `tick_rounding: true` 를 붙여 함께 싣는다(날짜순).
                     "adj_events": [{"event_dd": d, "adj_factor": float(c), **({"tick_rounding": True} if d in tick_days else {})}
                                    for d, c in sorted(ev + ticks)],
                     "method": (_FIRM_METHOD_DAILY if daily_from
                                else _FIRM_METHOD_TAIL if daily_end else _FIRM_METHOD_WEEKLY)},
            "warnings": warns}


# ── 2. 시장·섹터 시총 집계 ────────────────────────────────────────────────────
async def _market_live_fallback() -> dict[str, Any]:
    """스냅샷 DB 가 없을 때의 시장 시총 — KRX 최신 스냅샷을 시장별로 합산한다(추가 콜 없음).

    모집단은 저장분과 같다(그 날 상장된 전 종목, 우선주 포함) — 합계 정의가 바뀌지 않는다.
    바뀌는 것은 **시계열이 없다**는 것뿐이다.
    """
    dd, _, split = await _live_split()
    if not dd or not (split.get("KOSPI") and split.get("KOSDAQ")):
        return _db_missing_payload(
            "시장 시총",
            "KRX 라이브 폴백도 실패했습니다 — KRX 키 미설정이거나 상류가 응답하지 않습니다.")
    latest = []
    for mkt, rows in (("KS", split["KOSPI"]), ("KQ", split["KOSDAQ"])):
        caps = [_num(r.get("MKTCAP")) for r in rows]
        caps = [c for c in caps if c]
        latest.append({"asof": dd, "market": mkt, "cap_krw": sum(caps), "n": len(caps)})
    return {"tool": TOOL, "status": "ok", "subject": "시장 시가총액 (KOSPI·KOSDAQ)",
            "data": {"scope": "market", "scheme": "market", "scheme_desc": _SCHEMES["market"],
                     "as_of": dd, "points": 1, "freq": "none", "points_weekly": 1,
                     "latest": latest, "series": [],
                     "timeseries_available": False, "source": "KRX 라이브",
                     "method": "Σ시총 = 그 거래일 상장된 **전 종목**(우선주 포함) 합 — KRX 일별매매정보 "
                               "원본을 시장별로 합산. 시총 집계 저장분과 모집단 정의가 같습니다."},
            "warnings": [_DB_UNSET_WARN, _LIVE_ONLY_WARN]}


async def build_cap_agg_payload(scheme: str = "market", format: str = "md",
                                since: str = "", bucket: str = "",
                                freq: str = "") -> dict[str, Any]:
    """시장 또는 섹터의 시총 시계열 (krx_cap_agg 사전계산). DB 1~2콜.

    섹터는 버킷이 28개라 전 구간 × 전 버킷이면 15,540행(≈1.5MB)이 된다. 그래서
      · 기본 = **최신 시점 전 버킷** + (bucket 지정 시) 그 버킷의 전 구간 시계열
    로 나눈다. 「어디가 큰가」와 「이 섹터가 어떻게 변했나」는 다른 질문이고, 둘을 한 번에
    다 부으면 읽는 쪽이 토큰만 태운다.
    """
    scheme = _class_canon(scheme, "market")
    if scheme not in _SCHEMES:
        return _err(scheme, "invalid", f"scheme '{scheme}' 없음 — {' / '.join(_SCHEMES)} 중 선택.")
    # 261031: 해상도 말을 먼저 거른다 — 시총 집계에 없는 일간을 받고도 `freq:"daily"` 라 적으며 주간을 주던 것을 막는다.
    freq, freq_note = _norm_freq(freq, "market" if scheme == "market" else "sector")
    if freq is None:
        return _err(scheme, "invalid", freq_note)

    if scheme == "market":
        sql = ("SELECT price_dd, market, cap, n FROM krx_cap_agg WHERE scheme='market'"
               + (" AND price_dd>=%s" if since else "") + " ORDER BY price_dd, market")
        # 261021: 3년 이음매(S) 이전은 서빙본(`krx_cap_agg_hist`, 열쇠 scheme)에서 — 꺼짐·필요 없음이면 종전 질의 그대로(`_read_agg`).
        rows, span = await _read_agg(COLD_CAP_AGG, "market", since,
                                     asyncio.to_thread(_pg_rows, sql, (since,) if since else ()),
                                     ("price_dd", "market", "cap", "n"), order=lambda x: (x[0], x[1]))
        if rows is None:
            if not _db_configured():
                return await _market_live_fallback()
            return _err("시장 시총", "db_error", _DB_ERROR_PAYLOAD_WARN)
        if not rows:
            return _err("시장 시총", "no_data", _CAP_AGG_EMPTY_WARN)
        full = [{"asof": r[0], "market": r[1], "cap_krw": r[2], "n": r[3]} for r in rows]
        series = _downsample(full, freq)
        as_of = full[-1]["asof"]
        return {"tool": TOOL, "status": "ok", "subject": "시장 시가총액 (KOSPI·KOSDAQ)",
                "data": {"scope": "market", "scheme": "market", "scheme_desc": _SCHEMES["market"],
                         "as_of": as_of, "points": len({s["asof"] for s in series}),
                         "freq": freq, "points_weekly": len({s["asof"] for s in full}),
                         "latest": [s for s in full if s["asof"] == as_of],
                         "series": series,
                         "method": "Σ시총 = 그 날 상장된 **전 종목**(우선주 포함) 합 — KRX 공표 시총과 "
                                   "같은 모집단. `price_multiple_data` 의 Σ시총(배수 분자)은 재무를 "
                                   "가진 종목만이라 3~4% 작습니다. 두 값은 서로 다른 질문의 답입니다."},
                "warnings": [*filter(None, [freq_note]), f"주간 스냅샷 기준(최신 {as_of}) — 주 마지막 거래일.",
                             *filter(None, [agg_degraded_note(span, full[0]["asof"])])]}

    # ── 섹터 ──
    # 최신일 조회와 스냅샷 조회를 **한 왕복**으로 합친다. `_pg_rows` 는 공용 커넥션 풀(`db.pg_rows`, 머신당 5커넥션)에서 연결을 빌린다 —
    #   풀이 막히면 질의마다 새로 접속(실측 핸드셰이크 124ms vs 질의 63ms)으로 떨어지고, 프로덕션은 1 CPU 라 `asyncio.to_thread` 풀도
    #   5칸뿐이다. 왕복 하나가 곧 그 5칸 중 하나(와 풀 연결 하나)다.
    snap = await asyncio.to_thread(
        _pg_rows, "SELECT market, bucket, label, cap, n, sector_asof, price_dd FROM krx_cap_agg "
                  "WHERE scheme=%s AND price_dd=(SELECT max(price_dd) FROM krx_cap_agg WHERE scheme=%s) "
                  "ORDER BY market, cap DESC", (_db_scheme(scheme), _db_scheme(scheme)))
    if snap is None:
        return _db_missing_payload(
            "섹터 시총",
            "섹터 집계는 KRX 라이브로 대체할 수 없습니다 — 업종분류 매핑이 DB 에만 있습니다. "
            "시장 전체 시총(`scope=\"market\"`)과 종목 최신 시총(`scope=\"firm\"`)은 KRX 라이브로 "
            "받을 수 있습니다.")
    if not snap:
        return _err("섹터 시총", "no_data", _CAP_AGG_EMPTY_WARN)
    as_of = snap[0][6]
    buckets = [{"market": r[0], "bucket": r[1], "label": r[2], "cap_krw": r[3], "n": r[4]}
               for r in snap]
    sector_asof = snap[0][5]

    series: list[dict] = []
    cold_note = None
    if bucket:
        want = bucket.strip()
        match = next((b for b in buckets
                      if want in (b["bucket"], b["label"]) or want.lower() == (b["label"] or "").lower()),
                     None)
        if not match and want in (_UNCLASSIFIED_BUCKET["bucket"], _UNCLASSIFIED_BUCKET["label"]):
            # 261018: 최신 시점에 미분류가 0 이면 최신 버킷 목록에 없다 — 그래도 과거 구간의 미분류 시계열은 있다.
            match = _UNCLASSIFIED_BUCKET
        if not match:
            return _err(want, "not_found",
                        f"'{want}' 버킷이 {scheme} 에 없습니다. "
                        f"가능: {', '.join(sorted({b['label'] for b in buckets}))}")
        code = match["bucket"]
        sql = ("SELECT price_dd, market, cap, n FROM krx_cap_agg WHERE scheme=%s AND bucket=%s"
               + (" AND price_dd>=%s" if since else "") + " ORDER BY price_dd, market")
        args = (_db_scheme(scheme), code, since) if since else (_db_scheme(scheme), code)
        # 261021: 3년 이음매(S) 이전은 서빙본에서 — 열쇠 scheme 한 번 읽고 버킷은 여기서 거른다(wics_industry 3년 밖 최대 약 2.3만 행).
        b_rows, b_span = await _read_agg(COLD_CAP_AGG, _db_scheme(scheme), since, asyncio.to_thread(_pg_rows, sql, args),
                                         ("price_dd", "market", "cap", "n", "bucket"),
                                         pick=lambda x, _c=code: x[:4] if x[4] == _c else None, order=lambda x: (x[0], x[1]))
        b_rows = b_rows or []
        cold_note = agg_degraded_note(b_span, b_rows[0][0] if b_rows else None)
        series = _downsample([{"asof": r[0], "market": r[1], "cap_krw": r[2], "n": r[3]} for r in b_rows],
                             freq)
        bucket = match["label"]

    warns = [*([freq_note] if freq_note and bucket else []), f"주간 스냅샷 기준(최신 {as_of})."]
    if cold_note:
        warns.append(cold_note)
    if sector_asof and sector_asof > as_of:
        warns.append(f"⚠ 업종분류는 {sector_asof} 관측을 과거에 **소급** 적용한 것입니다 "
                     "— 그때 그 업종이 아니었던 회사가 섞입니다.")
    if bucket == _UNCLASSIFIED_BUCKET["label"] and not any(b["bucket"] == _UNCLASSIFIED_BUCKET["bucket"] for b in buckets):
        warns.append(f"최신 {as_of} 미분류는 0종목입니다 — 미분류가 0 인 시점은 집계 행이 없어, 시계열은 미분류가 있던 "
                     "마지막 시점에서 끝납니다(그 뒤는 0).")
    unc = [b for b in buckets if b["bucket"] == "_UNCLASSIFIED"]
    if unc:
        tot = sum(b["cap_krw"] for b in buckets) or 1
        # 261018: 업종분류 저장분은 공급처 구성종목에 없는 상장 보통주를 기업 정보 화면의 산업(한 단계 아래)으로 채우고,
        #   화면을 못 본 종목은 직전 분류를, 우선주는 같은 회사 보통주 분류를 잇는다(scripts/refresh_sector_class.py).
        #   남는 미분류는 두 원천 모두에 분류가 없는(또는 화면의 산업이 대응표에 없는) 종목과 그 우선주다.
        warns.append(f"미분류 {sum(b['n'] for b in unc)}종목 · 시총 "
                     f"{sum(b['cap_krw'] for b in unc)/tot:.1%} — 업종분류 공급처의 구성종목 응답에도 기업 정보 화면에도 "
                     "분류가 없는 종목(화면의 산업이 하위업종 대응표에 없는 경우 포함)과 그 우선주. 구성종목에 없는 상장 보통주는 "
                     "기업 정보 화면의 산업을 하위업종으로 올려 쓰고, 화면을 못 본 종목은 직전 분류를, "
                     "우선주는 같은 회사 보통주 분류를 이어 씁니다. "
                     "버리지 않고 `_UNCLASSIFIED` 로 남겨 섹터 합 = 시장 합을 유지합니다.")
    return {"tool": TOOL, "status": "ok", "subject": f"섹터 시가총액 ({_SCHEMES[scheme]})",
            "data": {"scope": "sector", "scheme": scheme, "scheme_desc": _SCHEMES[scheme],
                     "as_of": as_of, "sector_asof": sector_asof,
                     "buckets": buckets, "bucket": bucket or None, "series": series,
                     "freq": freq,
                     "method": "Σ시총 = 그 날 상장된 전 종목(우선주 포함) 합. 섹터 합 == 시장 합 "
                               "(미분류를 버리지 않으므로 항등). bucket 지정 시 그 섹터의 전 구간 시계열."},
            "warnings": warns}


# ── 3. 단일시점 시세 (OHLC·거래량·거래대금·등락률) — 최근 약 10년은 DB, 그 이전은 KRX 라이브 ──────────────
_QUOTE_FIELDS = (
    ("TDD_CLSPRC", "close_krw", "종가"), ("TDD_OPNPRC", "open_krw", "시가"),
    ("TDD_HGPRC", "high_krw", "고가"), ("TDD_LWPRC", "low_krw", "저가"),
    ("CMPPREVDD_PRC", "change_krw", "대비"), ("ACC_TRDVOL", "volume", "거래량"),
    ("ACC_TRDVAL", "value_krw", "거래대금"), ("MKTCAP", "mktcap_krw", "시가총액"),
    ("LIST_SHRS", "list_shrs", "상장주식수"),
)
#: LRU 에 담을 때 행에서 남기는 키 — 시세 산출에 쓰는 것만(전체 행은 ~25개 키라 날짜당 수 MB 가 더 든다).
#: 정의는 `krx_api.ROW_KEYS` 한 곳이다(`_QUOTE_FIELDS` 의 원천 칸은 모두 그 안에 있다 — 시험이 대조한다).
_QUOTE_KEEP_KEYS = krx_api.ROW_KEYS

_METHOD_LIVE = ("KRX 정보데이터시스템 일별매매정보(stk/ksq_bydd_trd) 원본. "
                "그 날짜 실제 체결가 — 수정주가가 아닙니다. "
                "시가(TDD_OPNPRC)는 첫 체결가라 기준가와 다릅니다.")
_METHOD_DB = ("KRX 정보데이터시스템 일별매매정보(stk/ksq_bydd_trd) 원본을 서버가 매 거래일 보관한 최근 약 10년(최신 거래일 − 10년 − 1주) 저장분. "
              "그 날짜 실제 체결가 — 수정주가가 아닙니다. 시가는 첫 체결가라 기준가와 다릅니다. "
              "시가총액 = 종가 × 상장주식수. 대비·등락률 = KRX 공표값(기준가 대비 — 휴장 다음 날·권리락일에도 KRX 와 같습니다)을 함께 보관해 씁니다. "
              "공표값이 보관되지 않은 날만 직전 평일 종가 대비로 계산하고, 직전 평일 행이 없거나(휴장 다음 날·빠진 날) "
              "변동이 일일 제한폭(±30%)을 넘거나(액면분할·권리락 등 기준가 조정일) 직전 행이 없으면(보관 첫날·신규상장일) KRX 공표값을 받아 씁니다.")

#: KRX 일일 가격제한폭. 전일 종가 대비 이보다 큰 변동은 정상 거래일의 변동이 아니다 — 기준가 조정일이거나, 사이의 거래일이 빠진 비교다.
_DAILY_LIMIT_PCT = 30.0


def _prev_weekday(dd: str) -> str:
    """`dd` 의 직전 평일(YYYYMMDD) — 주말만 아는 거래일 달력(`krx_daily.price_dates`)이다. 휴장일은 모른다 — 보관 창 안의 휴장은 달력 표
    `krx_day`(`_calendar_day`)에 적혀 있지만 이 판정은 그것을 읽지 않는다. 직전 평일 행이 없으면 휴장 다음 날과 KRX 가 빠뜨린 날을 가르지 못해
    `_change_is_reliable` 이 거짓이 되고, 호출자는 KRX 공표값을 확인한다(2콜 더 — 날짜 LRU 라 같은 날짜는 한 번)."""
    from datetime import date
    d = date(int(dd[:4]), int(dd[4:6]), int(dd[6:]))
    return next(x for x in price_dates(d) if x < dd)


def _change_is_reliable(dd: str, r: dict) -> bool:
    """DB 가 계산한 대비·등락률이 KRX 공표값과 같다고 믿을 수 있나.

    DB 의 「전 거래일」은 같은 종목의 직전 **보관 행**이다. 그것이 진짜 직전 거래일이 아닐 수 있다 —
      · 보관 창의 첫날·신규상장일 → 직전 행이 없다
      · 직전 평일 행이 없다 → 휴장일일 수도, KRX 가 0행을 줘서 빠진 날일 수도 있다(이 판정은 `krx_day` 달력을 읽지 않는다 — `_prev_weekday`)
      · 변동이 ±30% 를 넘는다 → 액면분할·병합·권리락·감자 등 기준가 조정일(KRX 공표 등락률은 기준가 대비)
    이 셋이면 틀린 숫자를 조용히 내지 않고 KRX 공표값으로 확인한다."""
    if not r.get("prev_close") or r.get("chg_pct") is None or not r.get("prev_dd"):
        return False
    if r["prev_dd"] != _prev_weekday(dd):
        return False
    return abs(float(r["chg_pct"])) <= _DAILY_LIMIT_PCT


def _quote_day_get(basDd: str) -> dict[str, dict] | None:
    day = _QUOTE_DAYS.get(basDd)
    if day is not None:
        _QUOTE_DAYS.move_to_end(basDd)          # LRU — 방금 쓴 날짜는 맨 뒤(가장 나중에 밀린다)
    return day


def _quote_day_put(basDd: str, kospi: list, kosdaq: list) -> None:
    """두 시장 모두 온 응답만 담는다. 날짜가 2개를 넘으면 가장 오래 안 쓴 날짜를 민다."""
    if not (kospi and kosdaq):
        return
    _QUOTE_DAYS[basDd] = krx_api.index_rows(*([krx_api.reduce_row(r, mkt) for r in rows if r.get("ISU_CD")]
                                              for mkt, rows in ((MKT_KS, kospi), (MKT_KQ, kosdaq))))
    _QUOTE_DAYS.move_to_end(basDd)
    while len(_QUOTE_DAYS) > _QUOTE_DAYS_MAX:
        _QUOTE_DAYS.popitem(last=False)


class KrxQuoteError(Exception):
    """KRX 호출이 **실패**해 그 날짜 시세를 확인하지 못했다(`status` = `krx_api` 의 실패 상태) — 「그 날 자료 없음」(휴장·거래정지)과 다르다.
    `_krx_quote_row` 가 올린다. 호출자는 이것을 휴장·자료 없음 문구로 답하지 않는다(DATA-PX8)."""

    def __init__(self, status: str):
        super().__init__(status)
        self.status = status


async def _krx_quote_row(basDd: str, ticker: str) -> dict | None:
    """그 날짜 그 종목의 KRX 줄인 행(보관 창 밖의 날짜용). 날짜 LRU·`_KRX_CACHE` 에 전종목 응답이 있으면 공짜(0콜), 없으면 2콜.
    **행이 없다(None) = KRX 가 그 날 그 종목을 주지 않았다**(휴장·상장 전·거래정지)는 답이다. KRX 호출이 실패해서 못 찾았으면
    None 이 아니라 `KrxQuoteError` 를 올린다(261021, DATA-PX8 — 종전에는 키 만료·한도·장애가 None 과 같아 「휴장·거래정지」로 답했다).

    ★ 받아온 전종목 응답은 **날짜별 소형 LRU(`_QUOTE_DAYS`, 2일치)** 에 보관한다 — 같은 날짜의 다음 종목은 KRX 를 다시 부르지 않는다.
      `_KRX_CACHE` 에는 넣지 **않는다**(임의 과거일 조회가 오늘 스냅샷을 밀어내면 `_market_for` 가 매번 KRX 를 다시 부른다).
    """
    day = _quote_day_get(basDd)
    if day is not None:
        return day.get(ticker)
    cached = _KRX_CACHE.get(basDd)          # 일일 갱신·폴백이 이미 받아뒀으면 그대로 쓴다(0콜)
    if cached is not None:
        return cached.get(ticker)

    kospi, kosdaq, _, status = await krx_api.fetch_day(basDd, both=True)
    row = next((r for rows in (kospi, kosdaq) for r in rows if r.get("ISU_CD") == ticker), None)
    # ★ **빈 결과·반쪽 결과·실패는 캐시하지 않는다.** KRX 는 이미 게시한 거래일을 일시적으로 0행으로 돌려줄 때가
    #   있다(260703 실측: 금요일 데이터가 이틀째 0행 / 260824 실측: 20260821 이 0행인데
    #   20260820 은 2,763행). 그 순간의 빈 응답을 캐시하면 프로세스가 살아 있는 동안 그 날짜가
    #   **영영 없는 것**이 된다 — 상류가 복구돼도 우리만 계속 못 본다. 한 시장만 온 응답·실패한 응답도 마찬가지다
    #   (실패한 시장은 행이 비어 오므로 `_quote_day_put` 의 「두 시장 모두 있을 때만」이 그대로 막는다).
    _quote_day_put(basDd, kospi, kosdaq)
    if row is None and status in krx_api.ERROR_STATUSES:
        raise KrxQuoteError(status)
    return row


def _quote_from_krx_row(row: dict) -> tuple[dict, str | None]:
    q = {out: _num(row.get(src)) for src, out, _ in _QUOTE_FIELDS}
    try:
        q["change_pct"] = float(str(row.get("FLUC_RT", "")).replace(",", "") or 0)
    except Exception:
        q["change_pct"] = None
    return q, mkt_label(row.get("MKT_NM") or "")


def _published_change(r: dict) -> bool:
    """그 행에 KRX 공표 대비(`krx_chg` — 저장한 `CMPPREVDD_PRC`)가 있나. 있으면 대비·등락률은 그것이다(KRX 라이브 경로와 같은 값)."""
    return r.get("krx_chg") is not None


def _quote_from_db_row(r: dict) -> tuple[dict, str | None]:
    """`krx_daily_v` 한 줄 → KRX 라이브 경로와 **같은 키·같은 단위**의 시세. 시총은 뷰가 계산한 값이다.
    대비·등락률은 KRX 공표값(`krx_chg`·`krx_chg_pct` — 라이브 경로의 `CMPPREVDD_PRC`·`FLUC_RT` 와 같은 값, 원본 1년치 전수 재현 확인)이고,
    공표값이 보관되지 않은 행(교체 직후 옮겨 온 행 등)만 직전 보관 행 대비 계산값(`chg`·`chg_pct`)을 쓴다."""
    pub = _published_change(r)
    chg, pct = (r["krx_chg"], r.get("krx_chg_pct")) if pub else (r["chg"], r["chg_pct"])
    q = {"close_krw": r["close"], "open_krw": r["open"], "high_krw": r["high"], "low_krw": r["low"],
         "change_krw": chg, "volume": r["volume"], "value_krw": r["value"],
         "mktcap_krw": r["mktcap"], "list_shrs": r["list_shrs"],
         "change_pct": float(pct) if pct is not None else None}
    return q, mkt_label(r["market"])


#: 보관 창 안에서 행이 없는 날 — 달력(`krx_day`)에 휴장으로 적혀 있나 · 그 앞뒤로 보관된 거래일. 달력은 수백 행이라 한 왕복이 싸다.
#: `dd` 는 YYYYMMDD 문자열이라 문자열 비교가 날짜 순서와 같다.
_DAY_CAL_SQL = ("SELECT (SELECT closed FROM krx_day WHERE dd = %s), "
                "(SELECT max(dd) FROM krx_day WHERE n > 0 AND dd < %s), "
                "(SELECT min(dd) FROM krx_day WHERE n > 0 AND dd > %s)")
_WEEKDAY_KO = "월화수목금토일"


def _calendar_day(dd: str) -> tuple[bool, str | None, str | None] | None:
    """(달력에 휴장으로 적혔나, 직전 보관 거래일, 다음 보관 거래일). 못 읽으면 None(호출자는 지금처럼 KRX 로 확인한다)."""
    rows = _pg_rows(_DAY_CAL_SQL, (dd, dd, dd))
    if not rows:
        return None
    closed, prev_dd, next_dd = rows[0]
    return bool(closed), prev_dd, next_dd


def _closed_day_payload(subject: str, ticker: str, issuer: str | None, dd: str, why: str,
                        prev_dd: str | None, next_dd: str | None, warns: list[str]) -> dict[str, Any]:
    """보관 창 안의 휴장일 — KRX 를 부르지 않고 「휴장일」이라고 답한다(상태는 예전과 같은 no_data — 시세가 없다는 뜻은 같다)."""
    from datetime import date
    wd = _WEEKDAY_KO[date(int(dd[:4]), int(dd[4:6]), int(dd[6:])).weekday()]
    hops = " · ".join(x for x in (f"직전 거래일 {prev_dd}" if prev_dd else "",
                                  f"다음 거래일 {next_dd}" if next_dd else "") if x)
    msg = (f"{dd}({wd}) 은 휴장일입니다 — {why}. 그 날 체결이 없어 {ticker} 시세가 없습니다."
           + (f" {hops} 시세는 as_of 로 다시 부르세요." if hops else ""))
    return {"tool": TOOL, "status": "no_data", "subject": f"{subject} {dd} 시세",
            "data": {"scope": "quote", "ticker": ticker, **({"issuer_ticker": issuer} if issuer else {}),
                     "as_of": dd, "market_closed": True,
                     "prev_trading_day": prev_dd, "next_trading_day": next_dd},
            "warnings": [*warns, msg]}


def _krx_failed_payload(subject: str, ticker: str, dd: str, status: str, warns: list[str]) -> dict[str, Any]:
    """KRX 호출이 실패해 그 날 시세를 확인하지 못했다 — 「휴장일·상장 전·거래정지」로 답하지 않는다(DATA-PX8).
    상태 값은 종전 그대로 no_data(상태 어휘를 늘리지 않는다)이고, 실패라는 사실은 경고 문구와 `data.krx_status` 로 올린다."""
    msg = (f"{dd} 에 {ticker} 시세를 확인하지 못했습니다 — {krx_api.STATUS_LABEL[status]}. 휴장일·상장 전·거래정지 같은 「그 날 시세가 없다」는 답이 "
           "아니라 KRX 호출이 실패한 것입니다. 잠시 뒤 다시 부르세요(키·한도 문제면 서버 운영자가 고쳐야 합니다).")
    return {"tool": TOOL, "status": "no_data", "subject": f"{subject} {dd} 시세",
            "data": {"scope": "quote", "ticker": ticker, "as_of": dd, "krx_status": status},
            "warnings": [*warns, msg]}


async def build_quote_payload(company: str, format: str = "md",
                              as_of: str = "") -> dict[str, Any]:
    """특정 거래일 전체 시세 — OHLC·거래량·거래대금·등락률.

    ① `as_of` 가 비었거나 **보관 창(최근 약 10년) 안**이면 DB 한 왕복(KRX 0콜).
    ② 더 오래된 날짜·휴장일·보관 구멍·DB 미연결이면 KRX 라이브(최대 2콜, 날짜별 LRU 라 같은 날짜는 1회)."""
    if not (company or "").strip():
        return _err(company, "invalid", "company 가 필요합니다 — 종목명 또는 6자리 코드.")
    dd = (as_of or "").strip().replace("-", "")
    if dd and (len(dd) != 8 or not dd.isdigit()):
        return _err(company, "invalid", f"as_of '{as_of}' 형식 오류 — YYYYMMDD.")
    corp, early = await _resolve_listed(company)
    if early:
        early["tool"] = TOOL
        return early
    if not corp:
        return _not_found(company)
    ticker, class_note = _quoted_ticker(corp)
    if not ticker:
        return _err(corp.get("corp_name", company), "unlisted", "비상장 — 시세가 없습니다.")

    warns: list[str] = [class_note] if class_note else []
    row = None              # KRX 원본 행(라이브 경로)
    db_row = None           # krx_daily_v 한 줄(DB 경로)
    lookup = await asyncio.to_thread(read_quote, ticker, dd)    # DB 한 왕복 — 읽을 수 없으면 ok=False
    if lookup.ok and lookup.day_present:
        # 이 날짜는 보관돼 있다 — 종목이 없으면 KRX 를 부르지 않고 「없다」고 답한다.
        dd = lookup.day or dd
        if lookup.row is not None:
            if _published_change(lookup.row) or _change_is_reliable(dd, lookup.row):
                db_row = lookup.row
            else:
                # 대비·등락률을 DB 만으로는 믿을 수 없다(`_change_is_reliable`) → KRX 공표값으로 채운다.
                # 날짜별 LRU 라 이 날짜는 KRX 를 한 번만 부른다. 못 받으면 DB 값에서 그 두 칸만 비운다.
                krx_failed = None
                try:
                    row = await _krx_quote_row(dd, ticker)
                except KrxQuoteError as exc:        # KRX 호출 실패 — 「그 날 공표값이 없다」와 다르다
                    row, krx_failed = None, exc.status
                if not row:
                    db_row = {**lookup.row, "chg": None, "chg_pct": None}
                    warns.append("전 거래일 대비 변동을 믿을 수 없는 날(보관 첫날·신규상장일·휴장 다음 날·기준가 조정일)인데 KRX 공표값을 "
                                 "받지 못해 대비·등락률은 비웠습니다(나머지 값은 그대로입니다)."
                                 + (f" 받지 못한 이유는 {krx_api.STATUS_LABEL[krx_failed]} 입니다 — 잠시 뒤 다시 부르면 채워질 수 있습니다."
                                    if krx_failed else ""))
    elif not dd:
        # ★ 저장분의 최신일을 그대로 KRX 에 묻지 않는다. DB 를 못 읽거나 표가 비었을 때만 이 경로다 — KRX 가 저장분에 있는 날짜를
        #   0행으로 돌려줄 수 있어서다(260824 실측: 20260821 저장분은 있는데 API 는 0행, 20260820 은 2,763행).
        #   **KRX 가 실제로 가진 최신 거래일**을 찾는다 — `_fetch_live_snapshot` 이 평일을 거슬러 올라가며 그걸 한다.
        #   이 경로는 전종목 스냅샷을 `_KRX_CACHE` 에 넣지만, 최신일 스냅샷은 `_market_for` 도 쓰는 것이라
        #   오염이 아니라 공유다(임의 과거일만 따로 처리한다).
        from open_proxy_mcp.services.price_multiple_data import _fetch_live_snapshot
        dd, snap = await _fetch_live_snapshot()
        if not dd:
            return _err(corp.get("corp_name", company), "no_data",
                        "KRX 최근 거래일 시세를 받지 못했습니다 (키 미설정·상류 장애).")
        row = snap.get(ticker)
    else:
        lo, hi = lookup.window if lookup.ok else (None, None)
        try:
            from datetime import date
            weekend = date(int(dd[:4]), int(dd[4:6]), int(dd[6:])).weekday() >= 5
        except ValueError:            # 없는 날짜(20260231 등) — 지름길을 타지 않고 예전처럼 둔다
            weekend, lo, hi = False, None, None
        if lo and hi and lo <= dd <= hi and (corp.get("corp_cls") or "").upper() != "N":
            # 보관 창 안인데 그 날 행이 없다 — 주말이거나 달력에 휴장으로 적힌 평일이면 KRX 를 부르지 않는다.
            # 예전엔 휴장으로 적힌 날(한글날 20261009·연말 20251231)도 매번 KRX 2콜(빈 응답은 캐시 안 함) 뒤
            # 「휴장일·상장 전·거래정지 또는 KRX 키 미설정」 일반 문구로 답했다. 달력에 없는 평일(서버가 쉰 날 등)은
            # 지금처럼 KRX 에 확인한다 — 「없다」고 단정할 근거가 없다. 코넥스는 아래 「수록 대상 아님」 안내가 먼저다.
            cal = await asyncio.to_thread(_calendar_day, dd)
            if cal is not None and (cal[0] or weekend):
                why = ("주말(토·일)이라 시장이 열리지 않았습니다" if weekend
                       else "거래소 달력(서버가 매 거래일 보관하는 시세의 날짜표)에 휴장으로 적힌 평일입니다")
                issuer = (corp.get("stock_code") or "").strip() if class_note else None
                return _closed_day_payload(_subject(corp, company, ticker, class_note), ticker, issuer,
                                           dd, why, cal[1], cal[2], warns)
        try:
            row = await _krx_quote_row(dd, ticker)
        except KrxQuoteError as exc:
            # 코넥스는 KRX 가 응답했어도 행이 없는 종목이다 — 호출 실패와 무관하게 아래 「수록 대상 아님」(unsupported_market)이 답이다.
            if (corp.get("corp_cls") or "").upper() != "N":
                return _krx_failed_payload(_subject(corp, company, ticker, class_note), ticker, dd, exc.status, warns)
            row = None

    if not row and not db_row:
        # KONEX(corp_cls="N")는 **구조적 미수록**이다 — 시세 소스가 KOSPI·KOSDAQ 두 endpoint 뿐이라
        # 애초에 들어올 수 없다. 그걸 「휴장일·거래정지」로 말하면 분석가가 시장 상태 문제로 오독한다
        # (거래정지 신호로 읽으면 사실과 반대의 리스크 판단을 한다).
        if (corp.get("corp_cls") or "").upper() == "N":
            return _err(corp.get("corp_name", company), "unsupported_market",
                        f"{ticker} 는 KONEX 종목입니다 — 이 도구의 시세 소스는 KOSPI·KOSDAQ 두 곳뿐이라 "
                        f"코넥스는 **수록 대상이 아닙니다**(휴장·거래정지와 무관). 공시 기반 도구는 그대로 씁니다.")
        return _err(corp.get("corp_name", company), "no_data", *warns,
                    f"{dd} 에 {ticker} 시세가 없습니다 — 휴장일·상장 전·거래정지 또는 KRX 키 미설정.")

    q, market = _quote_from_db_row(db_row) if db_row else _quote_from_krx_row(row)
    if not q.get("volume"):
        # 실측 함정(field_registry): 무거래일은 OHLC 가 0 으로 온다 — 종가 0 은 가격이 아니다.
        warns.append("⚠ 거래량 0 — 무거래일입니다. KRX 는 이 경우 시·고·저가를 0 으로 보냅니다"
                     "(가격이 0 이라는 뜻이 아닙니다).")
    return {"tool": TOOL, "status": "ok",
            "subject": f"{_subject(corp, company, ticker, class_note)} {dd} 시세",
            "data": {"scope": "quote", "ticker": ticker,
                     **({"issuer_ticker": (corp.get("stock_code") or "").strip()} if class_note else {}),
                     "as_of": dd,
                     "market": market, "quote": q,
                     "price_adjusted": False,
                     "source": "db" if db_row else "krx_live",
                     "method": _METHOD_DB if db_row else _METHOD_LIVE},
            "warnings": warns}


# ── universe: 종목 순위표 (260916) ────────────────────────────────────────────
# 「코스피 시총 상위 100 이 뭐야」에 답하는 유일한 일괄 목록. `screener` 의 유니버스 해석기를
# 그대로 쓰고(공시 필터가 아니라 목록으로), 시세 저장분(보관된 최신 거래일) 1콜 + 회사 원장(캐시)로 이름을 붙인다.
# 종목마다 `scope=firm` 을 100번 부르던 루틴(260914 실측)이 이 한 번으로 끝난다.
#: 지수 유니버스 표의 시총 비중 칸에 붙이는 설명(2026-10-22). 공식 지수의 비중이 아니다.
_INDEX_WEIGHT_NOTE = ("시총 비중(weight_pct) = 구성종목 각자의 시총(최신 상장주식수 × 종가) ÷ 이 표 구성종목 시총 합 — 합 100%. "
                      "유동비율(시장에 실제 유통되는 주식 비율)을 반영한 공식 지수 비중이 아니다: 공식 지수는 유동비율을 곱한 시총으로 비중을 매기므로 "
                      "최대주주 지분이 큰 종목의 공식 비중은 이 값보다 작다.")


def _index_weights(ul: Any) -> int:
    """「코스피200」·「코스닥150」을 지수 구성종목 원장으로 푼 표(대체 시총 순위가 아닌 경우)에 시총 비중(%) 칸을 붙인다.
    반환 = 비중 분모(구성종목 시총 합, 원). 지수 표가 아니거나 시총이 하나도 없으면 0 이고 행을 건드리지 않는다."""
    from open_proxy_mcp.index_members import INDEXES
    if not ul.members_dd or ul.spec not in INDEXES:
        return 0
    total = sum(r["mktcap_krw"] for r in ul.rows if r.get("mktcap_krw"))
    if not total:
        return 0
    for r in ul.rows:
        r["weight_pct"] = round(r["mktcap_krw"] / total * 100, 4) if r.get("mktcap_krw") else None
    return int(total)


async def build_universe_payload(universe: str, format: str = "md", as_of: str = "") -> dict[str, Any]:
    from open_proxy_mcp.services.universe import list_universe

    raw = (universe or "").strip()
    if not raw:
        return _err("유니버스", "invalid",
                    "universe 를 지정하세요 — 예: \"코스피 시총 상위 100\" · \"코스닥 상위 50\" · "
                    "\"코스피200\" · \"코스닥150\" · \"코스피 전체\" · \"삼성전자, SK하이닉스\"(이름·코드 나열) · "
                    "\"반도체 업종\" · \"중분류 반도체와반도체장비\" · \"코스피 IT 섹터 상위 10\"(업종 구성·비중).")
    ul = await (list_universe(raw, as_of) if (as_of or "").strip() else list_universe(raw))
    subject = ul.label or raw
    if ul.question:
        return _err(subject, "invalid", ul.question)
    if not ul.db_ok:
        return _db_missing_payload(
            subject, "종목 순위표는 시세 저장분에서만 만들 수 있어 KRX 라이브로 대체하지 않습니다.")
    if not ul.resolved:
        return _err(subject, "no_data", ul.notice or "유니버스를 해석하지 못했습니다 — 표현을 바꿔 다시 부르세요.")
    if not ul.rows:
        return _err(subject, "no_data", f"{ul.as_of} 기준 저장분에 해당 종목이 없습니다.")
    if ul.sector is not None:
        return _sector_universe_payload(raw, subject, ul, as_of)
    warnings = [f"보관된 최신 거래일 기준({ul.as_of}) — 그 날 종가로 셈한 시총이지 오늘 장중 시총이 아닙니다."]
    weight_total = _index_weights(ul)
    if weight_total:
        warnings.append(_INDEX_WEIGHT_NOTE)
    if (as_of or "").strip():
        warnings.insert(0, "`as_of` 는 업종 구성(universe=\"반도체 업종\" 처럼 업종을 준 경우)에만 쓴다 — 이 순위표는 보관된 최신 거래일 기준이다.")
    if ul.excluded_pref:
        warnings.append(f"우선주 {ul.excluded_pref}종목은 순위에서 뺐습니다 — 같은 회사의 보통주가 순위에 있고 "
                        "회사 원장에는 보통주 코드만 있습니다. 우선주 시세는 그 종목코드로 종목 시계열을 따로 부르세요.")
    if ul.notice:
        warnings.append(ul.notice)
    if ul.members_dd:
        # 261018: 지수는 구성종목 원장에서 — 정원으로 자르지 않는다(분할 신설회사 편입으로 정원을 잠시 넘길 수 있다).
        basis = (f"종목은 지수 구성종목 원장에서(KRX 공식 지수 합계와 맞춰 본 구성, 마지막 확인 {ul.members_dd}) — "
                 "정원으로 자르지 않는다. 순위는 그 안에서 시총 내림차순. ")
    else:
        basis = "순위는 요청한 시장 안에서 시총 내림차순. "
    return {"tool": TOOL, "status": "ok", "subject": subject,
            "data": {"scope": "universe", "universe": raw, "spec": ul.spec, "label": ul.label,
                     "as_of": ul.as_of, "n": len(ul.rows), "rows": ul.rows,
                     **({"members_dd": ul.members_dd} if ul.members_dd else {}),
                     **({"weight_total_krw": weight_total, "weight_basis": _INDEX_WEIGHT_NOTE} if weight_total else {}),
                     "method": "시총 = 그 날 상장주식수 × 종가(우선주는 별도 종목). " + basis +
                               "이름은 DART 회사 원장에서 붙였고 없으면 「-」. "
                               "이 목록을 `forward_estimates_data(universe=…)`·`screener(universe=…)` "
                               "에 그대로 넘길 수 있습니다."},
            "warnings": warnings}


def _sector_universe_payload(raw: str, subject: str, ul: Any, as_of: str) -> dict[str, Any]:
    """업종 구성·비중 응답(261021) — 계산은 `services/sector_universe.compute`, 여기서는 모양만 짠다."""
    sec = ul.sector
    market = f" 중 {sec['market']} 종목" if sec.get("market") else ""
    unit = ("주간 시세(주 마지막 거래일 한 점)" if ul.granularity == "weekly" else "일별 시세")
    snap_rule = ("그 날 이하 스냅샷이 없어 가장 이른 것을 소급" if sec.get("classification_retro") else "그 날 이하 가장 최근")
    method = (f"구성 = {ul.as_of} {unit}의 전 종목 중 분류 스냅샷({sec['classification_asof']}, {snap_rule})이 "
              f"{sec['level']} 「{sec['name']}」로 둔 **보통주**{market}(우선주는 싣지 않는다 — 시세는 종목 코드로 부른다). 시총 = 그 날 상장주식수 × 종가. "
              "비중 = 종목 시총 ÷ 이 업종(선택한 시장 안)의 보통주 시총 합 — 상위 N 으로 잘라도 분모는 같고, 자르지 않으면 합이 100%. "
              "시장 안 업종 몫(`share_of_market_pct`)의 분모도 우선주를 뺀 시장 시총이다. "
              "`scope=\"sector\"`(시총 집계)는 우선주를 포함한 합이라 업종 구성의 시총 합과 우선주 몫"
              f"(`data.sector.preferred_cap_krw` {sec.get('preferred_cap_krw', 0):,}원 · {sec.get('preferred_n', 0)}종목)만큼 다르다 — "
              "구성 시총 + 우선주 몫 = `data.sector.cap_incl_preferred_krw`. "
              "순위는 업종 안 시총 내림차순. 종목 코드는 `data.rows[].ticker` — `screener(universe=\"코드,코드,…\")` 처럼 쉼표로 이어 넘길 수 있다.")
    return {"tool": TOOL, "status": "ok", "subject": subject,
            "data": {"scope": "universe", "universe": raw, "spec": ul.spec, "label": ul.label,
                     "as_of": ul.as_of, **({"requested_as_of": as_of.strip()} if (as_of or "").strip() else {}),
                     "granularity": ul.granularity, "n": len(ul.rows), "rows": ul.rows, "sector": sec, "method": method},
            "warnings": list(ul.extra_warnings)}

