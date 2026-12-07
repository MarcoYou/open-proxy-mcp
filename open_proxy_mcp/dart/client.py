"""OpenDART API 클라이언트 — API 호출을 한 곳에서 관리

⚠️ DART 접근 시 주의사항 — **한도는 API 와 웹이 다르다**:
  - OpenDART API: 한도가 **키마다** 걸린다. 분당 1,000회를 넘기면 그 키가 막힌다
    (실측 2~3시간). 하루 한도는 키당 20,000회 — 넘기면 status 020 이고 자정(KST)에 풀린다
    (개발가이드 020 설명 · 실측 2026-08-15 00:01). 여러 배치가 한 키를 나눠 쓰면 하루 쪽에 먼저 닿는다
    (2026-10-19 운영 배치가 그랬다).
    사용자 키는 요청마다 다르므로 한 사용자가 다른 사용자를 막지는 않는다 —
    위험한 건 **우리 자신의 키**(배치·스크립트)다.
  - DART 웹 스크래핑(원문·KIND): 위 한도와 **별개**이고 공표된 수치도 차단 기준도 없다.
    「한도가 없다」가 아니라 **「한도를 모른다」**이므로 수치가 아니라 예의로 다룬다.
  - 최소 간격 강제: API 0.066초(=분당 910), 웹 2초.
  - 배치 작업 시 CLAUDE.md의 "OpenDART API 한도" 절 반드시 참조.
"""

from open_proxy_mcp.clock import today_kst
import os
import gzip
import io
import re
import sys
import json
import time
import asyncio
import datetime as _dt
from itertools import islice as _islice
import itertools as _itertools
import contextlib
import calendar
import collections
import logging
import sqlite3
import tempfile
import threading
import zipfile
import xml.etree.ElementTree as ET
import contextvars
import copy
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
import httpx
from dotenv import load_dotenv

from open_proxy_mcp.dart.as_of import (
    clamp_end_de, get_as_of, get_strict_as_of, note_row_drop,
    note_strict_exclusion, publication_day, strict_receipt_allowed, window_is_empty,
)

load_dotenv()

def _as_of_filter_rows(endpoint: str, data: dict) -> dict:
    """기준일 이후 접수분을 응답 행에서 걷어낸다.

    `search_filings` 의 `end_de` 잘라내기만으로는 **날짜 인자가 없는 API 가 새어 나온다.**
    260828 실측: 게이트를 걸고도 대량보유 상황보고 2026-04-07(주총 12일 후)이 지분 근거로
    들어왔다 — `majorstock.json` 은 corp_code 하나로 전 기간을 돌려주기 때문이다.
    행마다 `rcept_dt` 가 붙어 오므로 그 값으로 거른다. **`rcept_dt` 가 없는 응답은 건드리지
    않는다**(재무제표 API 등) — 모르는 것을 자르지 않는다.

    게이트가 꺼져 있으면(기본값) 아무 일도 하지 않는다.
    """
    as_of = get_as_of()
    if not as_of:
        return data
    if get_strict_as_of():
        # Identity lookup is permitted only for resolving a company. Current
        # CEO/fiscal month/industry/address values are not historical evidence.
        if endpoint == "company.json":
            allowed = {"status", "message", "corp_name", "corp_code", "stock_code"}
            removed = len(set(data) - allowed)
            if removed:
                note_strict_exclusion(endpoint, reason="identity_metadata_only", count=removed)
            return {key: value for key, value in data.items() if key in allowed}
        protocol = {key: value for key, value in data.items()
                    if key in {"status", "message", "page_no", "page_count", "total_count", "total_page"}}
        rows = data.get("list")
        if not isinstance(rows, list):
            note_strict_exclusion(endpoint, reason="publication_unknown")
            return {**protocol, "list": []}
        kept = []
        for row in rows:
            if not isinstance(row, dict):
                note_strict_exclusion(endpoint, reason="publication_unknown")
                continue
            receipt = row.get("rcept_no") or ""
            raw_day = row.get("rcept_dt")
            dated = publication_day(raw_day)
            receipt_day = (publication_day(receipt[:8])
                           if isinstance(receipt, str) and re.fullmatch(r"\d{14}", receipt) else None)
            reason = None
            if (raw_day not in (None, "") and dated is None) or (receipt and receipt_day is None):
                reason = "publication_invalid"
            elif dated is not None and receipt_day is not None and dated != receipt_day:
                reason = "publication_date_conflict"
            elif dated is None and receipt_day is None:
                reason = "publication_unknown"
            elif (dated or receipt_day) > as_of:
                reason = "after_cutoff"
            if reason:
                note_strict_exclusion(endpoint, receipt=receipt, reason=reason)
            else:
                kept.append(row)
        note_row_drop(endpoint, len(rows) - len(kept))
        return {**protocol, "list": kept}
    rows = data.get("list")
    if not isinstance(rows, list) or not rows:
        return data
    def _after(row) -> bool:
        if not isinstance(row, dict):
            return False
        # 서식이 API 마다 갈린다 — `20260407`(list.json) 와 `2026-04-07`(majorstock.json)
        # 둘 다 온다. 문자열로 그냥 비교하면 하이픈 쪽이 항상 작게 나와 **필터가 통째로
        # 사문이 된다**(260828 실측: 걸었는데 한 건도 안 걸러졌다). 숫자만 남겨 비교한다.
        digits = "".join(ch for ch in (row.get("rcept_dt") or "") if ch.isdigit())
        return len(digits) == 8 and digits > as_of

    kept = [r for r in rows if not _after(r)]
    if len(kept) != len(rows):
        note_row_drop(endpoint, len(rows) - len(kept))
        data = dict(data)
        data["list"] = kept
    return data


def _require_strict_receipt(receipt: str, endpoint: str) -> None:
    if not strict_receipt_allowed(receipt, endpoint):
        raise DartClientError("STRICT_PIT_UNAVAILABLE", "판단 기준시점 이전 공개를 확인하지 못한 원문은 사용하지 않습니다.")


def _require_strict_versioned_source(endpoint: str) -> None:
    """Unversioned live endpoints have no historical-content guarantee."""
    if get_strict_as_of():
        note_strict_exclusion(endpoint, reason="unversioned_source")
        raise DartClientError("STRICT_PIT_UNAVAILABLE", "이 경로는 당시 공개된 원문 버전을 확인할 수 없어 제외합니다.")


# ── 요청별 API 키 (URL 쿼리 파라미터 → contextvar) ──
_ctx_opendart_key: ContextVar[str | None] = ContextVar("opendart_key", default=None)

# ── 요청 장부 (per-request 계측) ──
# **ContextVar 는 아래로만 흐른다.** 자식 task 는 부모 문맥의 *사본*을 받으므로, 하류에서
# `.set()` 해도 부모(ASGI 미들웨어)는 영원히 못 본다. 260804 실측: 종전 `_ctx_doc_cache_hit`
# 이 이 방식이었고 266,615건 **전부 NULL** 이었다 — 같은 줄에서 기록되는 response_bytes 는
# 정상이었는데(그건 미들웨어가 제 손으로 센 값이다) 이것만 한 번도 안 들어왔다.
#
# 그래서 값을 올려보내지 않는다. **미들웨어가 빈 장부를 먼저 만들어 내려보내고**, 하류는
# 그 장부를 고치기만 한다. 사본이 전달돼도 가리키는 dict 는 하나라 변경이 위에서도 보인다.
#
# 겸사겸사 종전 boolean 의 두 결함도 사라진다 —
#   ① 문서를 10건 받아도 마지막 1건만 남던 것 → 건수로 센다.
#   ② 디스크 적중을 메모리 적중과 뭉뚱그리던 것 → 나눠 센다(예산은 **메모리** 것이므로
#      섞으면 캐시 크기 판단이 왜곡된다).
_ctx_ledger: ContextVar[dict | None] = ContextVar("request_ledger", default=None)


def new_request_ledger() -> dict:
    """요청 시작 시 **미들웨어가** 만든다. 하류는 만들지 않고 고치기만 한다."""
    ledger: dict = {
        "doc_mem_hits": 0, "doc_disk_hits": 0, "doc_misses": 0,
        # 폴백 경로를 따로 센다. 주 경로(document.xml API)는 doc_misses 가 이미 세므로
        # 여기 없는 것이 정상이다. web_wait_ms 는 웹 스로틀에서 **실제로 잠든** 시간(ms).
        "fetch_viewer": 0, "fetch_kind": 0, "web_wait_ms": 0,
        "corp_codes": [], "weak_resolutions": [],
        # 260824: **조용한 대체**. 원래 답을 못 줘서 다른 것으로 바꿔 답한 경우의 종류.
        "degradations": [],
        # 260824: 이 요청이 도는 동안 **함께 돌던 요청의 최대 수**. 아래 등록부가 채운다.
        "inflight_max": 0,
    }
    _ctx_ledger.set(ledger)
    return ledger


# ── 동시 진행 등록부 ──
# **왜 필요한가.** 260824 에 business_details 의 178초를 진단하는 데 반나절이 들었다.
# 장부에는 「178,000ms 걸렸다」밖에 없어서, 그 호출이 스스로 178초를 쓴 것인지 남을
# 기다린 것인지 구분할 방법이 없었다. 결국 **호출들의 종료시각이 같은 초에 몰린 것**을
# 보고 거꾸로 짜맞춰야 했다(같은 캐시히트 호출이 한가할 땐 0.7초였다).
# 그 역산을 다시 하지 않으려고, 두 숫자를 그 자리에서 남긴다 —
#   `inflight_max` (여기)  … 그때 몇 건이 함께 돌고 있었나
#   `cpu_ms`     (미들웨어) … 그동안 프로세스가 실제로 CPU 를 얼마나 썼나
# 둘을 함께 읽으면 갈린다:
#   cpu≈latency & inflight>1 → **줄에 서 있었다**(피해자)
#   cpu≈latency & inflight=1 → **이 호출 자신이 무겁다**(원인)
#   cpu≪latency             → 기다리고 있었다(네트워크)
# 단일 이벤트루프라 락이 필요 없다. 목록이라 O(n) 이지만 n 은 실측 최대 32 다.
_ACTIVE_LEDGERS: list[dict] = []


def ledger_enter(ledger: dict) -> None:
    """요청 시작. 지금 도는 모든 장부의 `inflight_max` 를 함께 올린다 —
    **나중에 들어온 요청도 앞사람의 기록을 갱신해야** 「그 호출이 도는 내내 몇 건이
    겹쳤나」가 된다. 들어올 때 한 번만 재면 첫 요청은 영원히 1 로 남는다."""
    _ACTIVE_LEDGERS.append(ledger)
    n = len(_ACTIVE_LEDGERS)
    for act in _ACTIVE_LEDGERS:
        if n > act.get("inflight_max", 0):
            act["inflight_max"] = n


def ledger_exit(ledger: dict) -> None:
    """요청 종료. **반드시 finally 에서** 부른다 — 빠뜨리면 목록이 자라 이후 모든
    요청의 동시 수가 부풀고, 그 왜곡은 에러가 아니라 **틀린 숫자**로 나타난다."""
    try:
        _ACTIVE_LEDGERS.remove(ledger)
    except ValueError:
        pass


def inflight_now() -> int:
    """현재 진행 중인 요청 수(/health 노출용)."""
    return len(_ACTIVE_LEDGERS)


# ── 이벤트루프 지연(lag) 표본기 ──
# **왜 필요한가.** `cpu_ms` 가 낮은 요청이 두 종류인데 구분이 안 됐다:
#   ① 네트워크를 기다린 것 — 루프는 한가하다
#   ② **CPU 차례를 못 받은 것** — 루프가 돌고 싶어도 못 돈다
# 260827 실측이 그 벽이었다. `law_lookup` 은 `await` 도 HTTP 도 없는 **순수 로컬 조회**인데
# 15.1~16.4초가 걸렸다(할 일은 3.8초어치, 즉 코어의 1/4). 기다릴 상대가 없는데 늦었으니
# 남는 설명은 「우리 차례가 안 왔다」뿐이다. 그런데 집계는 그걸 「대기(네트워크)」라고 적었다.
#
# 재는 법: 0.1초마다 깨는 표본기를 두고 **얼마나 늦게 깼는지**를 누적한다. 루프가 한가하면
# 0 에 가깝고, 동기 코드가 붙들고 있거나 VM 이 CPU 를 못 받으면 그만큼 밀린다.
# 둘의 구분은 `cpu_ms` 가 한다 — 붙들려 있으면 CPU 를 쓰고 있고, 못 받으면 안 쓰고 있다.
_LAG_INTERVAL = 0.1
_lag_total_ms = 0.0
_lag_due = 0.0          # 표본기가 **깨기로 한** 시각(loop.time 기준)
_lag_task = None
_lag_loop = None


async def _lag_sampler() -> None:
    global _lag_total_ms, _lag_due
    loop = asyncio.get_running_loop()
    while True:
        _lag_due = loop.time() + _LAG_INTERVAL
        await asyncio.sleep(_LAG_INTERVAL)
        drift = loop.time() - _lag_due
        if drift > 0:
            _lag_total_ms += drift * 1000


def ensure_lag_sampler() -> None:
    """서빙 루프에서 표본기를 띄운다(없으면). 루프가 바뀌면 다시 띄운다 —
    `asyncio.Task` 도 락처럼 만든 루프에 묶인다(`_loop_locks` 와 같은 이유)."""
    global _lag_task, _lag_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return                      # 루프 밖(스크립트·import 시점) — 조용히 통과
    if _lag_task is not None and _lag_loop is loop and not _lag_task.done():
        return
    _lag_loop = loop
    _lag_task = loop.create_task(_lag_sampler())


def loop_lag_ms() -> float:
    """켠 이래 누적된 지연(ms). 요청 시작·끝에서 두 번 읽어 **차이**를 쓴다.

    ★ 누적분에 **진행 중인 지각**을 더해서 낸다. 표본기는 다음에 깨어날 때야 자기
    지각을 적는데, 요청은 막힌 **직후** 이 값을 읽는다 — 더하지 않으면 그 요청의
    lag 이 0 으로 적히고, 정작 **막혔던 그 요청만** 신호를 놓친다(260827 실측: 루프를
    0.8초 붙들었는데 lag=0). 다음 요청에 뒤늦게 얹히면 엉뚱한 쪽을 범인으로 만든다.
    """
    try:
        pending = asyncio.get_running_loop().time() - _lag_due
    except RuntimeError:
        pending = 0.0
    return _lag_total_ms + max(0.0, pending) * 1000


def _note_doc(kind: str) -> None:
    """문서 1건의 출처를 장부에 적는다. 장부가 없으면(스크립트·테스트) 조용히 통과."""
    ledger = _ctx_ledger.get()
    if ledger is not None:
        ledger[kind] = ledger.get(kind, 0) + 1


def _note_web_wait(seconds: float) -> None:
    """웹 스로틀에서 **실제로 잠든** 시간을 누적한다(ms).

    「2초 간격이 비싼가」는 빈도만으론 답이 안 나온다 — 폴백이 드물면 2초는 아무 비용도
    아니고, 잦으면 그건 간격이 아니라 **주 경로가 자주 실패한다**는 뜻이다. 둘을 가르려면
    「몇 번 갔나」와 「그래서 얼마나 기다렸나」를 같이 봐야 한다."""
    ledger = _ctx_ledger.get()
    if ledger is not None:
        ledger["web_wait_ms"] = ledger.get("web_wait_ms", 0) + int(seconds * 1000)


def _note_corp(corp_code: str | None) -> None:
    """이 요청이 **해석해 낸** 기업을 적는다. 사용자가 친 원문이 아니라 8자리 코드다
    (`삼성전자`·`005930`·`삼전`이 한 값으로 모여야 집계가 뜻을 가진다).
    한 요청이 여러 기업을 건드리면(비교·스크리너) 순서대로 쌓되 상한을 둔다 —
    시장 전수 스캔이 장부를 수천 건으로 부풀리는 걸 막는다."""
    ledger = _ctx_ledger.get()
    if ledger is None or not corp_code:
        return
    codes = ledger["corp_codes"]
    if corp_code not in codes and len(codes) < _LEDGER_MAX_CORPS:
        codes.append(corp_code)


_LEDGER_MAX_CORPS = 20
_LEDGER_MAX_WEAK = 5


def note_weak_resolution(query: str, corp_name: str, kind: str, candidates: int,
                         *, inactive: dict | None = None) -> None:
    """이름이 정확히 맞지 않아 **추정으로 고른** 기업을 적는다.

    `_note_corp` 와 같은 관문에서 적는다 — 확정 지점이 하나이므로 여기서 놓치면 어디서도
    못 잡는다. 읽는 쪽은 `ToolEnvelope.to_dict()` 하나뿐이라, tool 이 늘어도 전파가 끊기지
    않는다(23개 서비스가 해석기의 `confidence` 를 전부 버리고 있던 게 이 결함의 원인이었다).

    `inactive` = 활성 회사엔 맞는 이름이 없어 비활성(상장폐지·합병·코넥스 등) 회사 하나로 확정했을 때
    `{"ticker": 종목코드, "as_of": 활성 명부 기준 거래일}` — 고지 문장에 「상장폐지·코넥스 등」을 덧붙인다(261018).
    """
    ledger = _ctx_ledger.get()
    if ledger is None or not query or not corp_name:
        return
    weak = ledger.setdefault("weak_resolutions", [])
    if len(weak) >= _LEDGER_MAX_WEAK or any(w["query"] == query for w in weak):
        return
    entry = {"query": query, "corp_name": corp_name, "kind": kind, "candidates": candidates}
    if inactive:
        entry["inactive"] = {"ticker": str(inactive.get("ticker") or ""), "as_of": str(inactive.get("as_of") or "")}
    weak.append(entry)


def weak_resolutions() -> list[dict]:
    ledger = _ctx_ledger.get()
    return list((ledger or {}).get("weak_resolutions") or [])


def note_share_class_resolution(corp: dict | None) -> None:
    """종류주(우선주 등) 코드로 물어 **발행 회사로** 해석한 것을 적는다(261018).

    `note_weak_resolution` 과 같은 관문·같은 장부 — 읽는 쪽은 `ToolEnvelope.to_dict()`·`declare_weak_resolution` 하나다.
    회사 단위 도구(공시·재무·배수)는 005935 를 삼성전자로 답하므로, 어느 코드를 어느 회사로 읽었는지 응답 맨 앞에 밝힌다.
    해석기 결과가 종류주 코드 일치가 아니면 아무것도 하지 않는다."""
    ledger = _ctx_ledger.get()
    meta = ((corp or {}).get("_resolution") or {}).get("share_class") or {}
    if ledger is None or not meta.get("ticker"):
        return
    seen = ledger.setdefault("share_class_resolutions", [])
    if len(seen) >= _LEDGER_MAX_WEAK or any(s["ticker"] == meta["ticker"] for s in seen):
        return
    seen.append({"ticker": meta["ticker"], "issuer_ticker": meta.get("issuer_ticker") or "",
                 "corp_name": (corp or {}).get("corp_name") or ""})


def share_class_resolutions() -> list[dict]:
    ledger = _ctx_ledger.get()
    return list((ledger or {}).get("share_class_resolutions") or [])


#: **조용한 대체의 종류 — 닫힌 목록.**
#:
#: 오타로 새 범주가 생기면 집계가 조용히 갈라진다(그것 자체가 오늘 고치려는 병이다).
#: 새 종류를 더할 땐 여기에 먼저 적는다 — 테스트가 호출부의 문자열을 이 목록과 대조한다.
DEGRADATION_KINDS = frozenset({
    "universe_fallback",   # 요청한 종목 범위를 못 만들어 **더 넓은 범위**로 답했다
    "universe_approximated",  # 지수 구성종목 원장을 못 읽어 **시총 순위로 근사**해 답했다(261018)
    "period_fallback",     # 요청한 기간을 못 읽어 기본 기간으로 답했다
    "report_substituted",  # 요청한 보고서가 없어 다른 보고서(반기·분기·전년)로 답했다
    "statement_basis",     # 연결(CFS)이 없어 별도(OFS)로 답했다 — 기준이 섞인다
    "year_substituted",    # 요청·추정한 연도를 못 찾아 다른 연도로 답했다
    "parse_timeout",       # 파싱이 시간을 넘겨 더 거친 경로로 답했다
    "period_clamped",      # 요청한 기간이 상한을 넘어 **잘라서** 답했다(시장스캔 3개월 하드캡)
    "scan_page_truncated", # 스캔 페이지 상한에 걸려 **창의 일부만** 보고 답했다
    "pay_absent_with_limit",  # 보수 한도는 읽혔는데 지급액만 비었다 — 서식 전환 의심 신호
})

#: 한 요청이 같은 종류를 여러 번 밟아도 한 번만 센다(상한도 겸한다).
_LEDGER_MAX_DEGRADATIONS = 16


def note_degradation(kind: str) -> None:
    """원래 답 대신 **다른 것으로 대체해 답했다**를 적는다. 종류만 — 원문·회사명은 안 적는다.

    ★ 왜 필요한가(260824). `screener` 의 유니버스 폴백이 「krx_weekly 조회 실패 → 전체시장으로
      대체」를 **모든 kospi200 호출에서 100% 발화**하고 있었다. 그 문장은 사용자 응답에
      실려 나갔지만 우리가 보는 곳 어디에도 안 쌓였고, 오류율은 1% 대로 조용했다.
      실측: 그 사용자는 우리가 깨뜨린 2시간 반 뒤부터 밤새 58건을 다시 눌렀다.
      **에러가 아니라 대체**로 나타나는 고장을 보려면 대체를 세야 한다.

    적는 곳은 대체가 확정되는 지점, 읽는 곳은 미들웨어 하나다(`weak_resolutions` 와 같은 구조).
    장부가 없으면(스크립트·테스트) 조용히 통과한다.
    """
    ledger = _ctx_ledger.get()
    if ledger is None or not kind:
        return
    seen = ledger.setdefault("degradations", [])
    if kind in seen or len(seen) >= _LEDGER_MAX_DEGRADATIONS:
        return
    seen.append(kind)


def degradations() -> list[str]:
    ledger = _ctx_ledger.get()
    return list((ledger or {}).get("degradations") or [])


def set_request_api_key(opendart: str):
    """HTTP 요청의 쿼리 파라미터 ?opendart=키 값을 contextvar에 세팅"""
    _ctx_opendart_key.set(opendart)

logger = logging.getLogger(__name__)
# OpenDART 인증키는 query string으로 전달된다. httpx INFO request 로그는 전체 URL을
# 출력하므로 서버·stdio 모두에서 비활성화하고, warning 이상 전송 오류만 남긴다.
logging.getLogger("httpx").setLevel(logging.WARNING)

OPENDART_BASE_URL = "https://opendart.fss.or.kr/api"
DART_WEB_BASE_URL = "https://dart.fss.or.kr"

# ── Rate Limiting ──
# API와 웹 스크래핑에 각각 다른 최소 간격 적용
# API 최소 간격: 순간 burst를 시간축에 펴는 평활화용(분당 window cap과 별개).
# 0.066초 = 분당 상한 910 = _API_RATE_LIMIT_PER_MINUTE와 정합 → 단일 흐름이 window cap에
# 도달 가능하면서 초당 ~15로 burst 평활. (이전 0.1초는 분당 600 상한이라 window cap을

#: **한 요청이 `list.json` 페이지에 쓸 수 있는 총 콜.** 세 서비스가 각자 상한을 추측하던 것을
#: 한 곳으로 모은다(종전: screener 20 / risk_events 200 — 같은 endpoint 인데 10배 차이).
#: 근거는 위 분당 한도 하나뿐이다 — 한 요청이 키 창의 1/3 을 넘게 잡으면 같은 머신의 아침
#: 디제스트·배치가 굶는다. 팬아웃(코드 수)으로 나눠 쓰므로 코드가 늘어도 총량은 그대로다.
LIST_PAGE_BUDGET_PER_REQUEST = 300
_LIST_PAGE_MIN_SHARE = 5          # 팬아웃이 커도 코드 하나가 0 페이지가 되지는 않게


def list_pages_per_code(fanout: int) -> int:
    """팬아웃 코드 하나가 쓸 수 있는 페이지 수. 상한을 코드 수로 나눈다."""
    if fanout <= 0:
        return LIST_PAGE_BUDGET_PER_REQUEST
    return max(_LIST_PAGE_MIN_SHARE, LIST_PAGE_BUDGET_PER_REQUEST // fanout)

# 무력화 = 과보수. race는 _api_rate_lock이 직렬화로 보장하므로 간격과 무관.)
_MIN_INTERVAL_API = 0.066
#: 웹 스크래핑(DART 웹 원문 viewer · KIND) 요청 간격 — **한 규칙, 한 시계**(260810 통일).
#: 종전엔 DART 웹 2.0 고정 / KIND 1~3 랜덤으로 갈려 있었는데, 둘은 이미 `_last_web_request`
#: 라는 **같은 시계**를 공유하고 있었다. 즉 두 정책이 아니라 한 흐름의 간격만 호출 경로에
#: 따라 달랐던 것 — 근거 없는 불일치라 하나로 합쳤다.
#:
#: 랜덤인 이유: 고정 간격은 요청이 정확히 규칙적으로 나가 기계 티가 그대로 난다. 지터는
#: 예의 스크래핑의 표준 관행이다.
#: 260906 사용자 결정: **0.4~1초**(평균 0.7초) + **분당 상한 40건/프로세스**. 종전 1~2초는 KIND 가 쓰던 하한을 그대로
#: 가져온 「예의」였고 측정된 안전선이 아니었다. 같은 날 확인: 시계가 키별 인스턴스에 있어
#: 실제로는 N 명이면 N 배로 나가고 있었는데 차단은 없었다(다만 뷰어 경로가 폴백에만 쓰여
#: 동시성이 낮았을 가능성이 크다 — 「빨라도 됐다」의 증거는 아니다). 그래서 간격을 내리는
#: 대신 시계를 프로세스 하나로 묶고(`_WebClock`), 차단 감지(`web_block_stats`)를 붙였다.
#: 차단은 총량보다 지속 볼륨·병렬·정체불명 UA 같은 **패턴**이 좌우한다. 규칙은 이 셋이다:
#:   ① 시계는 프로세스에 하나(키가 몇 개든 합산이 이 간격)  ② 배치·병렬 금지 — 하한 0.4초는
#:      「0초 간격 두 건 = 서버가 보기엔 병렬」을 막는 최소값이고, 분당 상한은 간격만으로 못 막는
#:      지속 볼륨(절 100개 연속 읽기 같은)을 막는다  ③ 차단 신호(403·429·차단 페이지)가 잡히면
#:      `_WEB_BACKOFF_SEC` 동안 안전 간격 (1.0, 2.0) 으로 되돌린다
#: 다시 볼 계기: `web_block_stats()`·`fetch_viewer`/`fetch_kind`/`web_wait_ms`.
_WEB_INTERVAL_RANGE = (0.4, 1.0)
_WEB_INTERVAL_RANGE_SAFE = (1.0, 2.0)   # 차단이 잡혔을 때 되돌릴 값 (규칙 ③)
_WEB_PER_MINUTE = int(os.environ.get("OPM_WEB_PER_MINUTE", "40"))       # 프로세스당 롤링 창 상한
_WEB_WINDOW_SEC = float(os.environ.get("OPM_WEB_WINDOW_SEC", "60"))     # 창 길이(테스트에서 줄인다)


#: 웹 차단 신호 장부 — `/health` 의 `web_block` 로 나간다. 종전엔 차단이 조용히 실패해
#: 사용자 불평이 첫 신호였다(260906). 403·429 와 「차단 페이지」(HTML 인데 본문이 아닌 것)를 센다.
_web_block: dict = {"count": 0, "last_status": None, "last_at": None, "last_where": None}
_WEB_BACKOFF_SEC = float(os.environ.get("OPM_WEB_BACKOFF_SEC", "600"))   # 차단 신호 뒤 안전 간격 유지 시간


def _web_interval_now() -> tuple[float, float]:
    """지금 쓸 간격. 차단 신호가 최근 `_WEB_BACKOFF_SEC` 안에 있었으면 안전 간격(규칙 ③ 자동화)."""
    last = _web_block["last_at"]
    if last is not None and time.time() - last < _WEB_BACKOFF_SEC:
        return _WEB_INTERVAL_RANGE_SAFE
    return _WEB_INTERVAL_RANGE
_BLOCK_PAGE_MARKERS = ("접근이 제한", "비정상적인 접근", "Access Denied", "차단", "captcha")


def _note_web_block(status: int | None, where: str) -> None:
    _web_block["count"] += 1
    _web_block["last_status"] = status
    _web_block["last_at"] = time.time()
    _web_block["last_where"] = where
    logger.warning(f"[WEB_BLOCK] {where} status={status} count={_web_block['count']}")


def _check_web_response(response, where: str) -> None:
    """웹 응답이 차단 신호인지 본다. 403·429 는 상태로, 차단 페이지는 짧은 HTML 의 표지 문구로.
    예외는 그대로 올린다(호출자가 종전처럼 처리) — 여기서는 **세기만** 한다."""
    st = getattr(response, "status_code", None)
    if st in (403, 429):
        _note_web_block(st, where)
        return
    text = getattr(response, "text", "") or ""
    if st == 200 and len(text) < 4000 and any(m in text for m in _BLOCK_PAGE_MARKERS):
        _note_web_block(st, where)


def web_block_stats() -> dict:
    """/health 가 본다 — 차단 신호가 몇 번, 마지막이 언제·어디서."""
    _web_clock.purge(time.monotonic())
    return dict(_web_block, interval=_web_interval_now(), backing_off=_web_interval_now() is _WEB_INTERVAL_RANGE_SAFE,
                per_minute=_WEB_PER_MINUTE, in_window=len(_web_clock.stamps))


class _WebClock:
    """웹 긁기 시계 — **프로세스에 하나.**

    260906 실측: 종전엔 `_last_web_request` 가 인스턴스 속성이었고 인스턴스는 **API 키별** 싱글턴이라,
    시계가 키 수만큼 있었다. 사용자 10명이 동시에 뷰어를 긁으면 1~2초 간격이 10개 겹쳐 IP 로는
    초당 5~10건이 나간다. 웹 차단은 IP 기준이라 「키마다 시계」는 예의가 아니다. 위 주석 ②
    「시계는 계속 공유한다」가 뜻한 것은 이것이다 — 이제 코드가 그 말대로다.

    락은 만든 루프에 묶이므로 루프가 바뀌면 다시 잡는다(`_loop_locks` 와 같은 이유).
    """

    def __init__(self):
        self.last = 0.0
        self.stamps: collections.deque[float] = collections.deque()   # 롤링 창(분당 상한용)
        self._lock: asyncio.Lock | None = None
        self._loop = None

    def purge(self, now: float) -> None:
        while self.stamps and now - self.stamps[0] > _WEB_WINDOW_SEC:
            self.stamps.popleft()

    def lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._loop is not loop or self._lock is None:
            self._lock = asyncio.Lock()
            self._loop = loop
        return self._lock


_web_clock = _WebClock()


async def throttle_web_request(counter: str) -> None:
    """인증키 없는 수집기도 기존 프로세스 웹 시계·분당 상한을 그대로 공유한다."""
    import random
    _note_doc(counter)
    # 락 안에서 재고-자고-찍는다. 락 밖에서 자면 두 코루틴이 같은 `_last_web_request` 를
    #   보고 같은 만큼 자다가 동시에 깨어난다 — 그게 260824 에 잡힌 레이스다.
    async with _web_clock.lock():
        # ① 분당 상한 — 창이 가득이면 가장 오래된 것이 빠질 때까지 잔다 (`_throttle_api` 와 같은 구조)
        now = time.monotonic()
        _web_clock.purge(now)
        if len(_web_clock.stamps) >= _WEB_PER_MINUTE:
            wait_win = _WEB_WINDOW_SEC - (now - _web_clock.stamps[0]) + 0.05
            if wait_win > 0:
                logger.warning(f"[웹 스크래핑] 분당 상한 {_WEB_PER_MINUTE} 도달 — {wait_win:.1f}초 대기 ({counter})")
                await asyncio.sleep(wait_win)
                _note_web_wait(wait_win)
                _web_clock.purge(time.monotonic())
        # ② 최소 간격(지터)
        wait = random.uniform(*_web_interval_now())
        elapsed = time.monotonic() - _web_clock.last
        if elapsed < wait:
            sleep_for = wait - elapsed
            logger.debug(f"[웹 스크래핑] {sleep_for:.1f}초 대기 ({counter})")
            await asyncio.sleep(sleep_for)
            _note_web_wait(sleep_for)
        now = time.monotonic()
        _web_clock.last = now
        _web_clock.stamps.append(now)


# DART OpenAPI 분당 한도 1000회 — 초과 시 **그 키**가 막힌다(실측 2~3시간).
# 실제 cap을 910으로 둠 (9% buffer, batch 동시 호출 race도 cover).
_API_RATE_LIMIT_PER_MINUTE = 910

_KIND_VALUE_UP_DISCLOSURE_CODE = "0184"
_TRANSIENT_HTTP_ERRORS = (
    httpx.ReadError,
    httpx.ConnectError,
    httpx.ReadTimeout,
    httpx.RemoteProtocolError,
)



_STYLE_SCRIPT_BLOCK = re.compile(r"(?is)<(style|script)\b[^>]*>.*?</\1\s*>")


_ENTITY = re.compile(r'&(?:#(\d{1,7})|#[xX]([0-9a-fA-F]{1,6})|([a-zA-Z]+));')
_ENTITY_KEEP = {"amp": "&", "lt": "<", "gt": ">"}


def _entity_text(m: re.Match) -> str:
    if m.group(3):
        return _ENTITY_KEEP.get(m.group(3), ' ')
    code = int(m.group(1)) if m.group(1) else int(m.group(2), 16)
    # 공백류(160 nbsp 등)·제어문자·범위 밖은 공백 — 평문에 보이지 않는 글자를 남기지 않는다.
    ch = chr(code) if 32 < code < 0x110000 and not 0xD800 <= code <= 0xDFFF else ' '
    return ch if ch.isprintable() and not ch.isspace() else ' '


def _main_document_xml(data: bytes, rcept_no: str) -> str:
    """Decode the original receipt's main XML member, including older multi-member ZIPs."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = [name for name in archive.namelist() if name.endswith(".xml")]
        if not files:
            raise DartClientError("NO_DOC", "ZIP에 XML 문서가 없습니다.")
        name = f"{rcept_no}.xml"
        if name not in files:
            name = max(files, key=lambda f: archive.getinfo(f).file_size)
        content = archive.read(name)
    for encoding in ("utf-8", "euc-kr", "cp949"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


# 경로가 시작하는 위치에서만 검사한다. 한 경로 안의 각 문자에서 나머지를 다시 훑지 않는다.
_DOCUMENT_IMAGE_PATH = re.compile(r'(?<![\w./-])[\w./-]+\.(?:jpg|jpeg|png|gif|bmp)', re.IGNORECASE)


def html_to_text(html: str, images: list[str] | None = None) -> str:
    """HTML/XML을 파서 친화적인 평문으로 정규화.

    get_document의 text 필드가 이 함수로 생성된다. 문서 일부(html 슬라이스)에 적용해도
    전체 적용 결과의 해당 구간과 내용이 일치한다(치환이 전부 로컬) — 구간 슬라이스의
    text화에도 재사용(business_details._slice_getdoc_sections).
    """
    # 260901: 치환을 한 번의 순회로 합치려다 **되돌렸다.** 옛 코드는 `<[^>]+>` 를 별도
    #   패스로 돌리므로, 앞선 치환이 만들어 낸 새 `< ... >` 구간까지 한 번 더 먹는다.
    #   깨진 태그가 섞인 원문에서 그 차이가 드러난다 — 무작위 3,000건 대조에서 589건이
    #   갈렸다. 속도 이득도 없었다(1.4M자 0.04s vs 0.03s). **파서 출력이 바뀌는 위험을
    #   0의 이득과 바꾸지 않는다.** transient 를 줄이려면 사본 횟수가 아니라 「문서 전체를
    #   평문으로 만들지 않는 길」(구간 슬라이스)로 가야 한다.
    # 261114: `<style>`·`<script>` 는 **본문째** 버린다. 태그만 걷으면 CSS 가 평문 머리에 남는다 — 거래소 서식(XForms)은
    #   `.xforms * { font-family … }` 가 평문의 절반(저장 문서 810건 중 609건, 건당 약 1,080자)이었고, 원문 절 읽기가 그것부터 보여 줬다.
    #   닫는 태그가 없으면 건드리지 않는다. 본문 글자는 그대로다(609건 모두 「옛 평문 = CSS 머리 + 새 평문」으로 대조).
    text = _STYLE_SCRIPT_BLOCK.sub(' ', html)
    text = re.sub(r'<(?:br|BR)\s*/?>', '\n', text)
    text = re.sub(r'</(?:p|P|div|DIV|tr|TR|li|LI|h\d|H\d|table|TABLE|td|TD|th|TH)>', '\n', text)
    text = re.sub(r'<[^>]+>', ' ', text)
    # 261115: 글자 참조를 **지우지 않고 푼다** — `&amp;`·`&lt;`·`&gt;` 와 숫자 참조(`&#8211;`)만. 종전엔 이름 참조를 모두 공백으로 바꿔
    #   「KT&amp;G」가 「KT G」, 「&lt;5% 미만」이 「5% 미만」이 됐고 숫자 참조는 그대로 남았다. 나머지 이름 참조(`&nbsp;`·DART 의 `&cr;` 등)는
    #   종전대로 공백이다 — 태그를 걷은 **뒤**에 풀므로 풀린 `<` 가 태그로 먹히지 않는다.
    text = _ENTITY.sub(_entity_text, text)
    if images:
        for img in images:
            text = text.replace(img, '')
    text = re.sub(r'[^\S\n]+', ' ', text)
    text = re.sub(r'\n\s*\n+', '\n\n', text)
    return text.strip()


class DartClientError(Exception):
    """OpenDART API 에러"""
    def __init__(self, status: str, message: str):
        self.status = status
        super().__init__(f"DART API 에러 [{status}]: {message}")


#: 261019: **키 하나의 사정** — 다른 키라면 받을 수 있다. 020 요청 한도 초과(키의 하루 한도) · 010 등록되지 않은 키 · 011 쓸 수 없는 키 ·
#: 901 개인정보 보유기간 만료로 쓸 수 없는 키. 클라이언트는 이 답이면 남은 키를 **모두** 차례로 본 뒤에야 오류를 올린다(`_request`·
#: `_request_binary`) — 종전엔 보조 키로 한 번만 돌아, 연달아 두 키가 막혔으면 셋째 키가 놀아도 오류였다.
_KEY_SCOPED_STATUSES = frozenset({"010", "011", "020", "901"})

#: 261019: 남은 요청도 **모두 같은 답**을 받을 상태 — 위 키의 사정(남은 키까지 다 본 뒤다) · 012 접근할 수 없는 IP · 800 시스템 점검.
#: 배치(연간·분기 재무 수집)는 이 오류에서 멈추고, 그 항목과 남은 항목의 행은 그대로 둔다 — 다음 실행의 재개 규칙이 그 자리부터 받는다.
#: 종전엔 항목마다 err 로 적고 다음 항목을 쉬지 않고 불렀다 — 10-19 운영: 연간 재무 다시 받기가 키의 하루 한도에 닿은 뒤 남은 2,074건을
#: 몇 분 안에 불러 모두 `err:DART API 에러 [020]…` 으로 적었다(분당 수백 콜, 전부 거절).
#: 021(조회 가능한 회사 개수 초과 — 최대 100건)은 그 요청의 사정이라 넣지 않는다.
DART_BATCH_HALT_STATUSES = _KEY_SCOPED_STATUSES | frozenset({"012", "800"})


def dart_halts_batch(e: BaseException) -> bool:
    """배치가 여기서 멈춰야 하는 DART 오류인가(`DART_BATCH_HALT_STATUSES`)."""
    return isinstance(e, DartClientError) and str(getattr(e, "status", "")) in DART_BATCH_HALT_STATUSES


def dart_batch_halt_line(e: BaseException, done: str = "") -> str:
    """멈춘 배치가 남기는 한 줄. GitHub Actions 안이면 경고 주석(`::warning::`)으로 낸다 — 종전엔 err 행이 표에 남아 막힌 것이
    보였는데 이제 행을 남기지 않으므로, 잡이 초록으로 끝나도 실행 요약에 뜨게."""
    line = f"{e} — 중단{f'({done})' if done else ''} · 남은 것은 다음 실행이 이어받는다(행은 그대로)"
    return f"::warning::{line}" if os.getenv("GITHUB_ACTIONS") == "true" else line


#: 261021: 요청 단위 메모(`DartClient._request`)의 한 요청당 상한 — 항목 수와 **바이트**. 한 도구 호출이 서로 다른 DART 질의를 이만큼 넘게
#: 부르는 일은 없다(실측 최대 수십 건). 바이트는 주요계정 다중회사(100사/콜)처럼 큰 응답이 몇백 건 쌓여 요청 하나가 메모리를 먹지 않게 하는
#: 안전판이다(예산을 개수만으로 잡다 260804 OOM 이 났다 — 위 캐시 주석). 넘으면 **메모만 포기**하고 호출은 그대로 한다.
_REQUEST_MEMO_MAX = 512
_MEMO_IDENTS = _itertools.count(1)
_REQUEST_MEMO_MAX_BYTES = 8 * 1024 * 1024
#: 숫자 상태지만 **다시 하면 달라질 수 있는** DART 답 — 800 시스템 점검 · 900 알 수 없는 오류(`services/dart_safety` 의 재시도 가능 kind).
#: 요청 단위 메모는 이 둘을 기억하지 않는다.
_MEMO_TRANSIENT_STATUSES = frozenset({"800", "900"})


class _RequestMemo(dict):
    """한 요청의 메모 — (엔드포인트, 인자) → 진행 중이거나 끝난 공동 호출. `nbytes` 는 기억 중인 성공 응답의 JSON 길이 합."""
    nbytes = 0


def _request_memo() -> "_RequestMemo | None":
    """이 호출의 요청 단위 메모 — 요청 장부(`_ctx_ledger`)에 매단다. 장부가 없거나 기준일이 걸려 있으면 None(메모 안 함).

    장부는 서버가 요청마다 새로 만들어 하류에 내려보내는 dict 하나라(위 `new_request_ledger` 주석), 동시에 도는 자식 task 도 같은
    메모를 본다. 요청이 끝나 장부를 놓으면 메모도 함께 사라진다."""
    ledger = _ctx_ledger.get()
    if ledger is None or get_as_of() or get_strict_as_of():
        return None
    memo = ledger.get("dart_memo")
    if memo is None:
        memo = ledger["dart_memo"] = _RequestMemo()
    return memo


def _memo_settle(memo: "_RequestMemo", key, task: "asyncio.Future") -> None:
    """공동 호출이 끝났을 때 — 기억할 결과만 남기고 나머지는 지운다(다음 호출이 새로 시도)."""
    if task.cancelled():
        memo.pop(key, None)
        return
    exc = task.exception()          # 가져가는 이가 없어도 「Task exception was never retrieved」가 안 뜨게 여기서 읽는다
    if exc is None:
        try:
            size = len(json.dumps(task.result(), ensure_ascii=False))
        except (TypeError, ValueError):
            size = _REQUEST_MEMO_MAX_BYTES + 1          # JSON 으로 못 재는 응답은 기억하지 않는다
        if memo.nbytes + size > _REQUEST_MEMO_MAX_BYTES:
            memo.pop(key, None)                         # 예산 초과 — 이 항목은 기억하지 않는다(받은 쪽은 이미 결과를 가졌다)
        else:
            memo.nbytes += size
        return
    # DART 가 숫자 상태로 답한 오류(013·020 …)만 이 요청 안에서 기억한다. 전송 오류·점유(busy) 같은 것은 지운다.
    # 숫자 상태라도 점검(800)·알 수 없는 오류(900)는 다시 하면 달라질 수 있는 답이라 지운다 — 같은 요청 안의 재시도
    # (예: proxy_advise 상류 3회 재시도)가 기억된 오류만 다시 받으면 재시도가 무력해진다.
    status = str(getattr(exc, "status", ""))
    if not (isinstance(exc, DartClientError) and status.isdigit() and status not in _MEMO_TRANSIENT_STATUSES):
        memo.pop(key, None)


# 기업 코드 매핑 캐시 (모듈 레벨 — 한번 로드하면 프로세스 동안 유지)
_corp_code_cache: list[dict] | None = None

#: 원장(corpCode·정기보고서 명부) **관측용 메타**. 값이 아니라 「언제 것이고 얼마나 무거운가」만.
#:
#: 왜 `_CACHE_REGISTRY` 에 안 넣나 — 거기는 `LruByteCache` 전용이고 이 둘은 평범한 list/frozenset 이다.
#: 그리고 `/health` 는 자주 불리는데 118,583사 dict 를 매번 재귀로 재면 **관측이 그 자체로 비용**이 된다
#: (`_cache_entry_bytes` 는 항목마다 getsizeof 를 돈다). 그래서 **적재 시점에 한 번, 표본으로** 잰다.
_registry_meta: dict[str, dict] = {}


def _note_registry(name: str, items, *, source: str, fetched_at: "datetime | None" = None) -> None:
    """원장 적재를 기록한다 — 개수·기준일·대략 바이트·적재 시각(+ DART 에서 받은 시각).

    바이트는 **표본 추정**이다. 전수 계산은 118k 항목을 재귀로 도는 일이라 적재 경로를 몇 초
    늘린다(그 경로는 이미 6~15초짜리 콜드스타트다). 여기서 필요한 건 정확한 값이 아니라
    「이게 66MB 급 상주 소비자다」를 잊지 않는 것이다 — 260804 OOM 이 안 보이던 캐시에서 났다.

    `fetched_at` 은 그 원장을 **DART 에서 받은 시각**이다(sqlite `_meta.last_updated` 와 같은 기준, 시간대 없는 로컬
    시각). 261018: `loaded_at`(메모리에 올린 시각)만 보이던 탓에, 배포 직후 /health 는 「0.2시간」인데 원장은 열흘 전
    것이었다 — 신규상장사를 못 찾는 이유가 안 보였다. 둘을 함께 싣는다.
    """
    try:
        n = len(items)
        # ★ `list(items)[:500]` 로 자르면 **전체 사본이 먼저 생긴다** — 명부는 frozenset 118k 라
        #   관측하려다 그 순간 메모리를 두 배로 쓴다. islice 는 앞 500개만 꺼낸다.
        sample = list(_islice(items, 500)) if n else []
        avg = (sum(_cache_entry_bytes(x) for x in sample) / len(sample)) if sample else 0
        as_of = ""
        if sample and isinstance(sample[0], dict):
            # 기준일은 전수를 봐야 최댓값이 나온다. 문자열 비교라 118k 도 수 ms 다(실측 7ms).
            as_of = max((str(x.get("modify_date") or "") for x in items), default="")
        meta = {
            "entries": n,
            "bytes_est": int(avg * n),
            "as_of": as_of or None,
            "loaded_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "source": source,
        }
        if fetched_at is not None:
            # 시간대 없는 로컬 시각 → UTC 로 적는다(`astimezone` 은 시간대 없는 값을 로컬로 본다)
            meta["fetched_at"] = fetched_at.astimezone(_dt.timezone.utc).isoformat(timespec="seconds")
        _registry_meta[name] = meta
    except Exception as exc:   # noqa: BLE001 — 관측이 서빙을 깨면 안 된다
        logger.debug("registry meta 기록 실패 (%s): %s", name, exc)


def _hours_since(iso: str | None, now: "_dt.datetime") -> float | None:
    try:
        return round((now - _dt.datetime.fromisoformat(iso)).total_seconds() / 3600, 1) if iso else None
    except Exception:  # noqa: BLE001
        return None


def registry_stats() -> dict:
    """`/health` 노출용. 나이(시간)는 볼 때 계산한다 — 저장해 두면 그 값이 낡는다.

    `age_hours` 는 메모리에 올린 뒤 지난 시간, `fetched_age_hours` 는 **DART 에서 받은 뒤** 지난 시간이다(신선도는 뒤쪽).
    회사 목록에는 갱신 상태(`refresh` — 마지막 시도·이유·결과·횟수)를 붙인다."""
    out: dict[str, dict] = {}
    now = _dt.datetime.now(_dt.timezone.utc)
    for name, m in _registry_meta.items():
        row = {**m, "age_hours": _hours_since(m.get("loaded_at"), now)}
        if "fetched_at" in m:
            row["fetched_age_hours"] = _hours_since(m.get("fetched_at"), now)
        if name == "corp_master":
            row["refresh"] = corp_refresh_stats()
        out[name] = row
    return out
_corp_code_lock: asyncio.Lock | None = None  # lazy init (asyncio loop 필요)


# ── 메모리 캐시 (바이트 예산 LRU) ──
# 260804 OOM 사고: fly 머신이 exit_code=137(oom_killed)로 죽었다. 원인은 캐시 예산을
# **항목 수**로 잡아 둔 것이었다. 「200 entry × ~500KB = ~100MB」라는 주석이 있었지만
# 실측하면 항목 크기가 두 자릿수 배 어긋난다(아래 실측표). 그래서 이제 개수가 아니라
# **바이트**로 자른다 — 항목 크기 가정이 틀려도 예산은 안 틀린다.
#
# 실측 (2026-08-04). 문서 크기는 **디스크 캐시 전수 1,865건**(서버가 실제로 받아 온 것들)
# 이 표본이다. 처음엔 74건짜리 부분표본으로 쟀는데 소집공고에 치우쳐 tail 을 놓쳤다 —
# 표본을 키우자 상한이 29MB 에서 62MB 로 뛰었다. 작은 표본으로 예산을 정하면 안 된다.
#   문서 (n=1,865, mem/disk≈1.54)  p50 0.78MB · p90 10.5MB · p99 26.6MB · 최대 62.0MB
#                                  평균 3.78MB · 8MB 초과가 17.5%
#   list.json 검색결과 (n=10, page_count=100)  평균 9.8KB · 최대 16.2KB
#   alotMatter 배당    (n=10)                  평균 11.2KB
# 옛 가정(500KB)은 평균의 1/7, p99 의 1/53 이다. **개수 200 을 실제로 채워 보니 828MB**
# (아래 before/after 참조) — 그게 768MB VM 을 죽인 값이고, 같은 상한을 쓰는 캐시가
# doc·viewer 둘이라 실제 수용량은 그 두 배였다.
# 문서 항목의 90%는 원문 `html`(사업보고서 본문 XML 4~13M자)이고, 한글이라 파이썬 str 이
# 문자당 2바이트를 쓴다. 이 필드는 파서 20여 곳이 직접 읽으므로 뺄 수 없다.
#
# before/after (서로 다른 문서 200건을 production 경로로 통과시키며 실측):
#   옛 동작(개수 200)   캐시 보유 828.3MB — 계속 증가, evict 0회
#   이번 수정(96MB)     캐시 보유  92.8MB — 평평, evict 179회
#   MCP 부하(30사·동시 3, phys_footprint)  peak 557 → 428MB · 상시 549 → 262MB
#
# 예산 산정 (1GB VM): baseline 172MB(인터프리터 20 + import 87 + corpCode 118,583사 66)
#   + 문서 96 + 배당 16 + 검색 0.5 ≈ 285MB 상주. 나머지는 파싱 transient 몫으로 남긴다
#   (html_to_text 가 13M자 문자열에 re.sub 를 7번 돌려 매번 새 사본을 만든다 — 동시 3건에서
#    이 transient 만으로 footprint 가 230MB 넘게 뛴다. 캐시보다 이쪽이 이제 더 큰 항목이다).
def _cache_entry_bytes(obj, _seen: set[int] | None = None) -> int:
    """캐시 항목의 실제 메모리 바이트. 페이로드가 문자열 지배적이라 getsizeof 합이 정확하다."""
    if _seen is None:
        _seen = set()
    oid = id(obj)
    if oid in _seen:
        return 0
    _seen.add(oid)
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        for k, v in obj.items():
            size += _cache_entry_bytes(k, _seen) + _cache_entry_bytes(v, _seen)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for item in obj:
            size += _cache_entry_bytes(item, _seen)
    return size


#: **캐시 수위 (SSOT — 메모리·디스크가 함께 쓴다).**
#:
#: 종전엔 상한에 닿으면 「딱 들어갈 만큼만」 밀어냈다. 그러면 캐시가 100% 에 붙박이고
#: **삽입마다 evict** 가 난다 — 260824 실측: `document` 가 몇 시간에 3,722건을 밀어냈고
#: 항목 수는 696→528 로 줄었는데 용량은 82→95MB 로 늘었다(큰 문서가 작은 것들을 계속
#: 밀어내는 중이었다). 밀려난 문서는 다음 요청에 DART 를 다시 부른다.
#:
#: 그래서 **고수위에 닿으면 저수위까지 한 번에 쓸어낸다.** 그 사이 20% 는 evict 없이
#: 들어가므로 밀어내기가 삽입마다가 아니라 가끔 한 번이 된다.
#:   0.95 = 한계의 5% 앞에서 발동 · 0.75 = 한 번에 20% 확보
_CACHE_HIGH_RATIO = float(os.environ.get("OPM_CACHE_HIGH_RATIO", "0.95"))
_CACHE_LOW_RATIO = float(os.environ.get("OPM_CACHE_LOW_RATIO", "0.75"))
if not 0 < _CACHE_LOW_RATIO < _CACHE_HIGH_RATIO <= 1.0:   # 뒤집힌 값이면 무한 evict
    _CACHE_HIGH_RATIO, _CACHE_LOW_RATIO = 0.95, 0.75


#: **살아 있는 캐시 장부.** `cache_stats()` 가 여기를 훑는다.
#:
#: 종전엔 `/health` 가 캐시 셋을 **손으로 나열**했다. 그 사이 `krx`(32MB)·`proxy_advise`(128MB)·
#: `screener_scan`(24MB) 이 생겼고 전부 관측 밖이었다 — 선언 예산 296MB 중 184MB 가
#: 안 보였다(260824 실측). 「예산을 정해 놓고 채워지는 걸 못 보면 같은 일이 반복된다」는
#: 게 이 함수가 있는 이유인데 정작 그 함수가 그러고 있었다.
#: 이제 캐시가 **스스로 등록**하므로 새로 만들면 자동으로 보인다.
_CACHE_REGISTRY: "list[LruByteCache]" = []


class LruByteCache:
    """LRU + TTL 캐시 — 항목 수가 아니라 **총 바이트**로 evict 한다.

    항목 크기가 20KB(소집공고)에서 62MB(대형 사업보고서)까지 3자릿수 배 흩어져 있어서
    개수 상한은 메모리 상한이 되지 못한다. 예산보다 큰 단일 항목은 아예 담지 않는다
    (담으면 캐시 전체를 비우고도 못 들어가므로).

    evict 는 **고수위/저수위**로 한다 — `_CACHE_HIGH_RATIO` 주석 참조.
    """

    def __init__(self, max_bytes: int, ttl_sec: float, name: str):
        # key → (value, expires_at_unix, nbytes). dict 삽입순서 = LRU 순서(오래된 것이 앞).
        self._entries: dict[str, tuple[object, float, int]] = {}
        self._total_bytes = 0
        self._max_bytes = max_bytes
        self._ttl_sec = ttl_sec
        self._name = name
        self._lock = threading.Lock()
        self._high_bytes = int(max_bytes * _CACHE_HIGH_RATIO)
        self._low_bytes = int(max_bytes * _CACHE_LOW_RATIO)
        self.evictions = 0
        self.rejections = 0   # 단일 항목이 예산보다 커서 안 담긴 횟수
        self.hits = self.misses = self.expirations = 0
        self._last_expiry_sweep = 0.0
        self.sweeps = 0       # 고수위에 닿아 저수위까지 쓸어낸 횟수 (evict 와 따로 센다)
        _CACHE_REGISTRY.append(self)

    def get(self, key: str):
        """LRU + TTL get. 만료면 제거하고 None."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.misses += 1
                return None
            value, expires_at, nbytes = entry
            if time.time() >= expires_at:
                del self._entries[key]
                self._total_bytes -= nbytes
                self.misses += 1
                self.expirations += 1
                return None
            self.hits += 1
            # LRU touch — 맨 뒤(최근)로 이동
            del self._entries[key]
            self._entries[key] = entry
            return value

    def put(self, key: str, value, ttl_sec: float | None = None) -> None:
        """`ttl_sec` 로 **항목마다** 수명을 달리 줄 수 있다.

        만료 시각은 원래부터 항목마다 들고 있었다 — 상한만 캐시 공통이었을 뿐이다.
        260824: screener 가 「끝날짜가 과거면 안 변한다」를 쓰려고 열었다.
        """
        nbytes = _cache_entry_bytes(value)
        if time.time() - self._last_expiry_sweep >= 60:
            self.purge_expired()
        with self._lock:
            old = self._entries.pop(key, None)
            if old is not None:
                self._total_bytes -= old[2]
            if nbytes > self._max_bytes:
                # 예산보다 큰 단일 항목 — 담으면 캐시를 다 비우고도 못 들어간다.
                self.rejections += 1
                logger.warning(
                    f"[CACHE] {self._name}: 항목이 예산보다 큼 — 캐시 생략 "
                    f"({nbytes/1024/1024:.1f}MB > {self._max_bytes/1024/1024:.0f}MB) key={key}"
                )
                return
            # 넣기 전에 총 바이트가 얼마 아래여야 하나.
            #   평소  = 상한만 지키면 된다(밀어낼 일 자체가 없다).
            #   고수위 = 저수위까지 쓸어낸다.
            #
            # ★ 이게 **evict 총량을 줄이지는 않는다.** 워킹셋이 예산보다 크면 들어온
            #   바이트만큼 나가야 하는 산수라 어떤 정책도 그걸 못 바꾼다. 수위가 주는 것은
            #   **여유 공간**이다 — 종전엔 항상 (상한−항목크기)~상한 사이에 붙어 있었고
            #   (실측 90~100%), 이제 저수위~고수위 사이에 산다(75~95%). 당시 1GB 머신에서
            #   그 10MB 가 260804 OOM 여유다. 부수적으로 스윕 **횟수**가 줄어 디스크 쪽
            #   (스윕마다 디렉터리 전체 stat)에서는 일 자체도 준다.
            #
            # ★ `min` 인 이유: 저수위보다 큰 항목이 들어오면 저수위만으로는 상한을 넘긴다.
            #   그때는 상한 조건이 더 엄해야 한다. 반대로 `low - nbytes` 로 잡으면
            #   저수위 **아래로** 과하게 파내려가 오히려 evict 가 늘어난다(설계 중 실측).
            if self._total_bytes + nbytes > self._high_bytes:
                target = min(self._low_bytes, self._max_bytes - nbytes)
                self.sweeps += 1
            else:
                target = self._max_bytes - nbytes
            target = max(0, target)
            while self._total_bytes > target and self._entries:
                # dict 는 삽입순서를 지키므로 첫 키가 가장 오래 안 쓰인 항목이다.
                oldest = next(iter(self._entries))
                self._total_bytes -= self._entries.pop(oldest)[2]
                self.evictions += 1
            ttl = self._ttl_sec if ttl_sec is None else ttl_sec
            self._entries[key] = (value, time.time() + ttl, nbytes)
            self._total_bytes += nbytes

    def pop(self, key: str, default=None):
        with self._lock:
            entry = self._entries.pop(key, None)
            if entry is None:
                return default
            self._total_bytes -= entry[2]
            return entry[0]

    def purge_expired(self) -> int:
        """Remove expired entries independently of whether their keys are read again."""
        now, freed = time.time(), 0
        with self._lock:
            for key, (_, expires, size) in list(self._entries.items()):
                if now >= expires:
                    del self._entries[key]
                    self._total_bytes -= size
                    self.expirations += 1
                    freed += size
            self._last_expiry_sweep = now
        return freed

    def trim_bytes(self, requested: int) -> int:
        """Evict the oldest entries only until requested payload bytes are released."""
        freed = 0
        with self._lock:
            while freed < requested and self._entries:
                size = self._entries.pop(next(iter(self._entries)))[2]
                self._total_bytes -= size
                self.evictions += 1
                freed += size
        return freed

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._total_bytes = 0

    def stats(self) -> dict:
        with self._lock:
            return {
                "name": self._name,
                "entries": len(self._entries),
                "bytes": self._total_bytes,
                "max_bytes": self._max_bytes,
                "fill_pct": round(100 * self._total_bytes / self._max_bytes, 1) if self._max_bytes else 0.0,
                "evictions": self.evictions,
                "rejections": self.rejections,
                "hits": self.hits, "misses": self.misses,
                "expirations": self.expirations,
                "sweeps": self.sweeps,
                "high_pct": round(100 * _CACHE_HIGH_RATIO),
                "low_pct": round(100 * _CACHE_LOW_RATIO),
            }

    def __len__(self) -> int:
        return len(self._entries)


def _env_mb(name: str, default_mb: int) -> int:
    """운영 중 예산 조정용 — 잘못된 값이면 기본값으로 되돌린다(부팅 실패보다 낫다)."""
    try:
        value = int(os.environ.get(name, default_mb))
        return value * 1024 * 1024 if value > 0 else default_mb * 1024 * 1024
    except ValueError:
        return default_mb * 1024 * 1024


#: 오늘을 포함하는 list.json 조회 결과의 수명 — 이 안에서만 「방금 뜬 공시」가 안 보인다.
_SEARCH_CACHE_LIVE_TTL_SEC = 120
_DOC_CACHE_TTL_SEC = 24 * 60 * 60   # 24h — rcept_no 는 immutable 이지만 영구 점유는 막는다.

#: 261021: 회사 개황(company.json) 프로세스 캐시 — 1시간 · 최대 512사(항목당 약 1KB, 합 0.5MB 안팎). 값은 (만료 monotonic, 응답).
_COMPANY_INFO_TTL_SEC = 3600.0
_COMPANY_INFO_CACHE_MAX = 512
_COMPANY_INFO_CACHE: "collections.OrderedDict[str, tuple[float, dict]]" = collections.OrderedDict()

# 프로세스 전역 — DartClient 인스턴스마다 캐시를 들면 안 된다.
# `_instances` 는 **API 키마다** DartClient 를 하나씩 만든다. 캐시가 인스턴스 소유면
# 예산이 키 개수만큼 곱해져 「예산」이라는 말이 무의미해진다(사용자 20명 = 20배).
# 캐시 내용은 rcept_no·corp_code 로 찍히는 **공개 데이터라 키와 무관**하고, 디스크 캐시
# (opm_cache)는 이미 인스턴스 간 공유돼 왔다. 전역화는 정책 변경이 아니라 정합성 회복이다.
# 96MB: 실측 p90(10.5MB) 문서 9건 또는 p50(0.78MB) 문서 120여 건. 메모리에서 밀려나도
# 디스크 캐시가 받아 주므로 **evict 가 DART 콜을 늘리지 않는다** — 보수적으로 잡아도 되는 이유.
_DOC_CACHE = LruByteCache(_env_mb("OPM_DOC_CACHE_MB", 96), _DOC_CACHE_TTL_SEC, "document")
# 과거 연도 배당(alotMatter) — 확정된 과거 연도는 안 변해 원래 「영구 캐시」였다(260607).
# 영구 = 무제한이라 프로세스 수명 내내 자란다. 항목 11.2KB × (상장 2,700사 × 캐시 대상 연도)
# 면 상한이 150MB 대다. 16MB(≈1,400건) + 24h TTL 로 문서 캐시와 같은 규율을 준다.
_DIVIDEND_CACHE = LruByteCache(_env_mb("OPM_DIVIDEND_CACHE_MB", 16), _DOC_CACHE_TTL_SEC, "dividend")

#: 디스크 캐시 — 메모리에서 밀려난 것과 **프로세스가 다시 뜬 뒤**를 받는 자리.
#: 종전엔 `/tmp/opm_cache` 였고, 그건 컨테이너 이미지 안이라 **배포마다 통째로 사라졌다.**
#: 받침의 존재 이유는 본체가 죽었을 때 살아 있는 것인데 같이 죽으면 받침이 아니다
#: (260810 실측: 배포 직후 적중률 0%, 24h 평균 36%, 디스크 적중은 24h 13건뿐).
#: 그래서 운영은 볼륨을 가리킨다 — `OPM_DOC_CACHE_DIR=/data/opm_cache`(fly.toml).
#:
#: **경로 이동과 예산·청소는 한 몸이다.** `/tmp` 는 상한이 필요 없었다(배포가 비워줬다).
#: 볼륨엔 그 자동 청소가 없고, 같은 볼륨에 master.db(회사코드 원장 14MB)가 산다 —
#: 캐시가 볼륨을 채우면 **원장 쓰기가 실패한다.**
#:
#: 예산 640MB — 실측 볼륨 974MB, master.db 14MB, 문서 평균 0.58MB 라 약 1,100건이
#: 들어가고 320MB 가 남는다. **볼륨은 머신마다 따로다** — 2대라고 2GB 가 아니라
#: 「974MB 짜리 두 벌」이고, A 에 받아둔 문서는 B 에겐 없다. 그래서 예산은 대당으로 잡는다.
#: 디스크는 RAM 을 안 먹으므로 260804 OOM 과는 무관하다(메모리 예산 96MB 는 그대로).
#:
#: 청소 트리거는 **바이트**다. 종전 「32건마다」는 크기를 못 봤다 — 실측 문서가
#: 20KB~42MB 로 2,000배 흩어져 있어, 큰 것만 연달아 오면 청소 전에 32×42MB=1.3GB 가
#: 쌓여 예산이 무의미해진다(개수 예산으로 터졌던 260804 OOM 과 똑같은 실수다).
#: 32MB 마다 훑으면 초과분은 크기 분포와 무관하게 **32MB + 문서 한 건**으로 묶인다.
#:
#: 퇴출 순서는 **LRU**(가장 오래 안 쓴 것부터)다 — `_load_from_disk` 가 적중마다 mtime 을
#: 올려 「마지막 사용 시각」으로 쓴다. 빈도(LFU)로 안 가는 이유는 둘이다.
#:   ① 디스크는 **메모리 뒤에 있다.** 뜨거운 문서는 메모리에서 끝나 디스크까지 안 온다 —
#:      디스크가 보는 건 이미 걸러진 차가운 꼬리라 빈도 신호 자체가 약하다.
#:   ② LFU 는 횟수를 파일마다 들고 있어야 해서 사이드카 인덱스가 필요하고(정합성·손상
#:      위험), 한때 인기였던 항목이 영영 안 나가는 문제가 있다. LRU 는 그게 없다.
#: 볼륨 이전 전의 디스크 적중은 24h 13건뿐이라 분포를 논할 표본이 아니었다.
#: **먼저 LRU 로 두고 적중 분포를 재본 뒤** 필요하면 그때 빈도를 얹는다.
#:
#: 로컬 기본 경로는 회귀 원문이므로 자동 퇴출하지 않는다. 대신 2 GiB 상한에 닿으면
#: 새 사본 저장만 생략한다. 기존 원문을 지우지 않으며 요청 결과는 그대로 반환한다.
_DISK_CACHE_DIR = (os.environ.get("OPM_DOC_CACHE_DIR")
                   or os.path.join(tempfile.gettempdir(), "opm_cache"))
_DISK_CACHE_MANAGED = bool(os.environ.get("OPM_DOC_CACHE_DIR"))
_DISK_CACHE_MAX_BYTES = _env_mb("OPM_DOC_DISK_CACHE_MB", 640)
_DISK_CORPUS_MAX_BYTES = _env_mb("OPM_DOC_CORPUS_MB", 2048)
_DISK_CORPUS_MAX_FILES = 4096
_DISK_TEMP_MAX_BYTES = 32 * 1024**2
_DISK_TEMP_MAX_FILES = 64
_DISK_SWEEP_BYTES = _env_mb("OPM_DOC_DISK_SWEEP_MB", 32)   # 이만큼 쓰면 한 번 훑는다
_disk_bytes_since_sweep = _DISK_SWEEP_BYTES    # 첫 write 에서 한 번 — 부팅 시 초과분 정리
_disk_evictions = 0
_disk_corpus_blocked = 0
_disk_admission_reason = ""
_disk_write_lock = threading.Lock()


@contextlib.contextmanager
def _disk_write_guard(directory):
    with _disk_write_lock, open(os.path.join(directory, ".write.lock"), "a") as lock:
        if os.name == "posix":
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        # ponytail: non-POSIX uses one writer process; add a process lock if needed there.
        yield


def _expire_disk_cache_temps(directory):
    """Only our unpublished, day-old files; the writer lock excludes live writers."""
    cutoff = time.time() - 86400
    with os.scandir(directory) as entries:
        for entry in entries:
            if (re.fullmatch(r"\.\d{14}-[a-z0-9_]{8}\.tmp", entry.name)
                    and entry.is_file(follow_symlinks=False) and not entry.is_symlink()
                    and entry.stat().st_mtime < cutoff):
                os.unlink(entry.path)


def _note_corpus_blocked(reason="corpus_limit"):
    global _disk_corpus_blocked, _disk_admission_reason
    if not _disk_corpus_blocked or _disk_admission_reason != reason:
        title = "문서 캐시 임시파일 상한" if reason == "temporary_limit" else "로컬 회귀 원문 보관 상한"
        logger.warning(f"{title} — 새 디스크 사본만 생략; 기존 자료·조회 결과 유지")
    _disk_admission_reason = reason
    _disk_corpus_blocked += 1


def _sweep_disk_cache(written: int = 0, force: bool = False) -> int:
    """예산 초과분을 **오래된 것부터** 지운다. 반환 = 지운 바이트.

    실패는 전부 삼킨다 — 캐시 청소가 사용자 요청을 깨뜨리면 본말전도다.
    `force=False` 면 마지막 청소 이후 쓴 바이트가 `_DISK_SWEEP_BYTES` 를 넘을 때만
    실제로 훑는다 — **개수가 아니라 바이트**로 세는 이유는 위 주석 참조."""
    global _disk_bytes_since_sweep, _disk_evictions
    if not force:
        if not _DISK_CACHE_MANAGED:
            return 0            # 경로를 안 정해준 곳 = 지킬 볼륨이 없다 (위 주석)
        _disk_bytes_since_sweep += written
        if _disk_bytes_since_sweep < _DISK_SWEEP_BYTES:
            return 0
    _disk_bytes_since_sweep = 0
    entries = []
    try:
        with os.scandir(_DISK_CACHE_DIR) as it:
            for e in it:
                if not _is_disk_cache_file(e.name):
                    continue    # 260823 압축 전환 — 두 형식이 한동안 섞여 산다
                try:
                    st = e.stat()
                except OSError:
                    continue
                entries.append((st.st_mtime, st.st_size, e.path))
    except OSError:
        return 0
    total = sum(size for _, size, _ in entries)
    # 메모리 캐시와 **같은 수위**를 쓴다(SSOT `_CACHE_HIGH_RATIO`). 종전엔 상한까지만
    #   쓸어서 곧바로 다시 찼고, 매번 전체 디렉터리를 stat 하는 스윕이 되풀이됐다.
    if total <= int(_DISK_CACHE_MAX_BYTES * _CACHE_HIGH_RATIO):
        return 0
    target = int(_DISK_CACHE_MAX_BYTES * _CACHE_LOW_RATIO)
    # key= 를 명시한다. 튜플 전체비교면 mtime 동률일 때 경로까지 비교하게 된다.
    # mtime 은 `_load_from_disk` 가 적중마다 갱신하므로 **마지막 사용 시각**이다 —
    # 즉 이 정렬은 FIFO 가 아니라 LRU 다. 빈도(LFU)로 안 가는 이유는 위 주석 참조.
    entries.sort(key=lambda t: t[0])            # 가장 오래 안 쓴 것부터
    freed = 0
    for _, size, path in entries:
        if total - freed <= target:
            break
        try:
            os.remove(path)
        except OSError:
            continue
        freed += size
        _disk_evictions += 1
    if freed:
        logger.info(f"disk cache swept: {freed / 1024 / 1024:.1f}MB freed "
                    f"({total / 1024 / 1024:.1f}MB → {(total - freed) / 1024 / 1024:.1f}MB)")
    return freed


def _is_disk_cache_file(name: str) -> bool:
    return name.endswith((".json", ".json.gz"))


def _disk_cache_stats(directory=None, strict=False, temporary_only=False) -> dict:
    """디스크는 **메모리 예산 밖**이라 따로 센다.

    `persistent` 는 「이 캐시가 배포를 견디는가」다 — 종전 사고가 정확히 그 지점이라
    숫자보다 먼저 보이게 둔다."""
    entries = 0
    nbytes = 0
    temp_entries = temp_bytes = 0
    try:
        with os.scandir(directory or _DISK_CACHE_DIR) as it:
            for e in it:
                if temporary_only and not e.name.endswith(".tmp"):
                    continue
                if e.name.endswith(".tmp"):
                    try:
                        temp_bytes += e.stat().st_size
                        temp_entries += 1
                    except OSError:
                        if strict: raise
                if not _is_disk_cache_file(e.name):
                    continue
                try:
                    nbytes += e.stat().st_size
                except OSError:
                    if strict: raise
                    continue
                entries += 1
    except OSError:
        if strict: raise
        pass
    space = {}
    try:
        import shutil
        usage = shutil.disk_usage(_DISK_CACHE_DIR)
        space = {"volume_free_bytes": usage.free, "volume_total_bytes": usage.total}
    except OSError:
        pass
    limit = _DISK_CACHE_MAX_BYTES if _DISK_CACHE_MANAGED else _DISK_CORPUS_MAX_BYTES
    return {
        **space,
        "name": "document_disk",
        "dir": _DISK_CACHE_DIR,
        "persistent": not _DISK_CACHE_DIR.startswith(tempfile.gettempdir()),
        "swept": _DISK_CACHE_MANAGED,     # 예산이 집행되는 곳인가 (로컬 회귀 소재는 안 건드림)
        "entries": entries,
        "bytes": nbytes,
        "temporary_entries": temp_entries,
        "temporary_bytes": temp_bytes,
        "retained_bytes": nbytes + temp_bytes,
        "max_bytes": limit,
        "max_files": None if _DISK_CACHE_MANAGED else _DISK_CORPUS_MAX_FILES,
        "fill_pct": round(100 * (nbytes + temp_bytes) / limit, 1) if limit else 0.0,
        "evictions": _disk_evictions,
        "admission_blocked": _disk_corpus_blocked,
        "admission_reason": _disk_admission_reason,
        "temporary_max_bytes": _DISK_TEMP_MAX_BYTES,
        "temporary_max_files": _DISK_TEMP_MAX_FILES,
    }


# doc(document.xml)과 viewer(HTML 폴백)가 예산을 공유하므로 키 네임스페이스로 가른다.
def _doc_key(rcept_no: str) -> str:
    return f"doc:{rcept_no}"


def _viewer_key(rcept_no: str, keywords: tuple[str, ...]) -> str:
    return f"viewer:{rcept_no}|{'|'.join(keywords)}"


def cache_stats() -> dict:
    """캐시 점유 현황 — /health 가 노출한다.

    260804 OOM 은 「죽고 나서야」 보였다. 예산을 정해 놓고 채워지는 걸 못 보면 같은 일이
    반복되므로, 예산 대비 점유율·evict 횟수를 상시 관측 가능하게 둔다.
    (검색 캐시는 인스턴스 소유 + 실측 0.5MB 규모라 여기 넣지 않는다.)

    260824: 셋을 손으로 나열하던 것을 **장부 순회**로 바꿨다. 나열식이면 캐시를 더할 때
    한쪽만 고쳐지고, 실제로 184MB 가 관측 밖에 있었다. 이제 만들면 자동으로 보인다.
    """
    out = {c._name: c.stats() for c in _CACHE_REGISTRY}
    out["document_disk"] = _disk_cache_stats()
    # 선언된 메모리 예산 총합. **다만 이 합만 봐서는 OOM 을 못 본다** — 260901·260909 둘 다
    # 이 값이 낮은 채로 죽었다(각각 33%·0%). 예산 밖은 `unbudgeted_cache` 가 본다.
    out["_budget_mb"] = round(sum(c._max_bytes for c in _CACHE_REGISTRY) / 1024 / 1024)
    out["_used_mb"] = round(sum(c._total_bytes for c in _CACHE_REGISTRY) / 1024 / 1024, 1)
    return out


#: **예산 없는 전역 캐시 장부.** `_CACHE_REGISTRY` 는 `LruByteCache` 전용이라, 서비스가 모듈
#: 전역에 둔 평범한 dict 캐시는 거기 안 들어간다 — 그리고 그런 캐시는 상한도 evict 도 없다.
#:
#: 왜 필요한가(260901·260909). 260901 에 두 머신이 동시에 OOM(exit 137) 했을 때 캐시 점유는
#: 예산 296MB 의 33% 였고 실사용은 950MB 였다. 260909 에도 같은 모양이 났다 — 부팅 직후
#: 242MB 인 프로세스가 30분 만에 708MB 가 되고 2~3시간마다 죽는데, `cache_stats()` 는
#: 내내 `_used_mb: 0.0` 을 보고했다. **자라는 것이 우리가 보는 자리 밖에 있다.**
#:
#: 260824 교훈을 그대로 가져온다 — 나열하지 말고 장부로 돌린다. 등록하면 자동으로 보인다.
_UNBUDGETED_CACHES: "list[tuple[str, Any]]" = []

#: 바이트는 **표본 추정**이다(`_note_registry` 와 같은 이유). 값이 통짜 페이로드일 수 있어
#: 전수 재귀는 헬스체크 한 번을 수백 ms 로 만든다. 그리고 그 계산 자체가 메모리를 흔든다 —
#: 재는 행위가 재려는 대상을 바꾸면 안 된다.
_UNBUDGETED_SAMPLE = 20
_UNBUDGETED_TTL_SEC = 60.0
_unbudgeted_memo: "dict[str, tuple[float, int, int]]" = {}


def register_unbudgeted_cache(name: str, getter) -> None:
    """예산 없는 모듈 전역 캐시를 관측 장부에 올린다.

    `getter` 는 **호출 가능한 것**을 받는다 — dict 를 직접 받으면 `_X_CACHE = None` 으로
    시작해 나중에 재바인딩되는 캐시에서 옛 객체를 붙들게 된다(그러면 영영 0 을 보고한다).
    """
    if not any(n == name for n, _ in _UNBUDGETED_CACHES):
        _UNBUDGETED_CACHES.append((name, getter))


def unbudgeted_cache_stats() -> dict:
    """예산 없는 캐시들의 개수·대략 바이트. `/health` 가 노출한다.

    항목 수는 매번 세고(싸다), 바이트는 60초에 한 번만 다시 잰다.
    """
    out: dict = {}
    total = 0
    now = time.time()
    for name, getter in _UNBUDGETED_CACHES:
        try:
            obj = getter()
        except Exception:                      # 관측이 서빙을 깨면 안 된다
            continue
        n = len(obj) if obj is not None else 0
        memo = _unbudgeted_memo.get(name)
        if memo and now - memo[0] < _UNBUDGETED_TTL_SEC and memo[1] == n:
            est = memo[2]
        else:
            try:
                vals = list(_islice(obj.values(), _UNBUDGETED_SAMPLE)) if isinstance(obj, dict) else []
                avg = (sum(_cache_entry_bytes(v) for v in vals) / len(vals)) if vals else 0
                est = int(avg * n)
            except Exception:
                est = 0
            _unbudgeted_memo[name] = (now, n, est)
        total += est
        out[name] = {"entries": n, "bytes_est": est}
    out["_total_mb"] = round(total / 1024 / 1024, 1)
    return out


def cache_clear(disk: bool = False) -> dict:
    """메모리 캐시를 **전부** 비운다. 반환 = 비우기 전후 대조.

    260901: 두 머신이 08:30 동시에 OOM(exit 137) 으로 죽었다. 그때 캐시 점유는 예산
    296MB 중 33% 였는데 VM 실사용(anon)은 950MB 였다 — **예산 안에 있어도 죽는다.**
    그래서 「지금 비워라」를 밖에서 부를 수 있어야 하고, 비운 것이 실제로 비워졌는지
    같은 응답으로 확인할 수 있어야 한다(before/after 를 함께 낸다).

    디스크는 기본으로 **안 건드린다.** RAM 예산 밖이라 OOM 과 무관하고, 지우면 되레
    원문을 다시 받아 오느라 상류 호출이 는다. `disk=True` 는 볼륨을 비울 때만 쓴다.
    """
    before = cache_stats()
    for c in _CACHE_REGISTRY:
        c.clear()
    freed = None
    if disk:
        freed = _sweep_disk_cache(force=True)
    after = cache_stats()
    return {"before": before, "after": after, "disk_freed_bytes": freed,
            "scope": "registered_memory_caches", "excluded": ["static_data", "client_connections"],
            "removed_bytes": sum(c["bytes"] for k, c in before.items()
                                 if isinstance(c, dict) and k != "document_disk")}


def cache_reclaim(target_bytes: int = 0) -> dict:
    """Expired first, then limited oldest payloads from the largest cache. No GC/disk IO deletion."""
    before = cache_stats()
    expired = sum(c.purge_expired() for c in _CACHE_REGISTRY)
    removed = expired
    for c in sorted(_CACHE_REGISTRY, key=lambda c: c.stats()["bytes"], reverse=True):
        if removed >= target_bytes:
            break
        removed += c.trim_bytes(target_bytes - removed)
    return {"before": before, "after": cache_stats(), "removed_bytes": removed,
            "expired_bytes": expired, "scope": "registered_memory_caches",
            "excluded": ["disk", "static_data", "client_connections"]}


# ── sqlite master cache (KIS 참고, iter27 ship) ──
# corpCode.xml 50MB 영구 cache → cold start 6-15s → ms.
# fly.io volume mount 시 machine restart에도 영구.
_MASTER_DB_PATH = Path(os.environ.get("OPM_MASTER_DB_PATH", "configs/master.db"))
#: **프로세스가 뜰 때** sqlite 를 그대로 믿는 상한. 이보다 오래됐으면 첫 적재가 DART 에서 새로 받는다(그동안 첫 요청이 기다린다).
#: 평소의 신선도는 이 값이 아니라 아래 「회사 명부 신선도」가 맡는다 — 이 값은 갱신기가 오래 못 돈 볼륨을 위한 바닥이다.
_MASTER_DB_TTL_HOURS = 168   # 7d (corpCode 변경 빈도 낮음, 24h이었지만 idle 후 첫 호출마다 50MB 재다운로드 발생)

# ── 회사 명부 신선도 (261018) ──
# 🔴 종전엔 만료가 sqlite 층(7일)에만 있었고, 그것도 **프로세스가 뜰 때 한 번** 봤다. 메모리에 올라간 명부는 프로세스가
#    죽을 때까지 그대로라, 신규상장사를 최대 7일+ 「그런 상장사 없다」로 답했다(261018 실측: 운영 두 머신 모두 명부 기준일
#    20261008·119,601사 — 10/15 상장 멜콘(179880)이 price_multiple_data·trading_data 에서 not_found. 새로 받은 명부는 119,664사이고
#    멜콘 행의 종목코드가 비어 있다가 179880 으로 채워져 있었다).
# 이제 세 길로 새로 받는다 — 셋 다 **실패하면 옛 명부를 그대로 쓴다**(받은 것이 검증을 못 넘어도 마찬가지):
#   ① 정기: 서버 백그라운드 갱신기(`services/corp_registry_refresher.py`)가 기동 직후와 1시간마다 나이를 보고 하루 한 번 받는다.
#   ② 신규상장 신호: 일별 시세 저장분(`krx_daily`) 최신일에 있는 보통주 코드가 명부에 없으면(= 새로 상장했는데 명부가 모른다) 받는다.
#      우선주(끝자리 5·7·9·K…)는 원래 DART 명부에 없어(261018 실측 114개 — 전부 우선주) 보통주 코드(끝자리 0)만 센다.
#   ③ 해석 실패: 종목코드·corp_code·회사명 조회가 비었을 때 명부가 1시간보다 오래됐으면 한 번 받고 다시 찾는다(시간당 1회 상한).
# 받기는 프로세스에 하나만 돈다(동시 요청은 같은 받기를 기다린다). 머신마다 볼륨(sqlite)이 따로라 두 머신은 각자 받는다 —
#   서로 기다리거나 덮어쓸 것이 없고, 잠깐 한쪽만 새 명부여도 다른 쪽은 ③ 이 메운다.
#: ① 정기 갱신 기준 — 갱신기가 1시간마다 보므로 23시간이면 하루 한 번(23~24시간 사이)이 된다.
_CORP_REFRESH_AGE_HOURS = 23
#: ③ 해석 실패발 재수신은 명부가 이만큼 묵었을 때만 — 방금 받은 명부를 또 받지 않는다.
_CORP_MISS_MIN_AGE_SEC = 3600
#: ②·③ 의 시도 사이 최소 간격(성공·실패 모두 센다) = 시간당 1회 상한. DART 가 계속 실패해도 매 요청이 다시 받지 않는다.
_CORP_TRIGGER_MIN_GAP_SEC = 3600
#: ③ 에서 요청이 받기를 기다리는 상한(초). 넘으면 지금 명부로 답하고 받기는 뒤에서 마저 한다.
_CORP_MISS_WAIT_SEC = 20.0
#: 새로 받은 명부의 상장사 수가 지금 명부의 이 비율 밑이면 버린다 — DART 의 반쪽 응답이 상장사 수백 곳을 하루 동안 지우지
#: 않게 한다(검증 `_validate_corp_master` 의 절대 하한 3,000 은 3,999 → 3,100 같은 손실을 못 막는다). 상장폐지는 주에 몇 곳이다.
_CORP_LISTED_MIN_RATIO = 0.97
#: 단, 지금 명부가 이보다 묵었으면(= 며칠째 같은 이유로 버리고 있으면) 줄어든 명부도 받는다 — DART 가 정말로 정리한 것(예: 상장폐지
#: 법인의 남은 종목코드 일괄 삭제)이라면 영영 못 받고 굳는 편이 더 나쁘다. WARNING 으로 남긴다.
_CORP_SHRINK_ACCEPT_AFTER_SEC = 3 * 86400
#: corpCode.xml(약 30MB)을 먹이는 조각 크기. 통째 파싱은 C 호출 한 번이라 그동안 GIL 을 안 놓는다(스레드로 빼도 루프가 멈춘다).
_CORP_XML_CHUNK = 256 * 1024
#: 보통주 단축코드 모양 — 숫자로 시작하는 6자리 영숫자(「005930」·「0126Z0」). 끝자리는 따로 본다.
_TICKER_SHAPE_RE = re.compile(r"[0-9][0-9A-Z]{5}")

#: 명부 새로 받기 줄은 이 로거로 — 운영 루트 로거는 WARNING 이라, 갱신기(`corp_registry_refresher._install_log`)가 여기에
#: stderr 핸들러를 달아 「새로 받음 — 새 종목코드 …」 INFO 가 운영 로그에 보이게 한다.
_corp_log = logging.getLogger("open_proxy_mcp.dart.corp_registry")

#: 지금 메모리 명부의 출처와 갱신 상태. `fetched_at` = 그 명부를 DART 에서 받은 시각(시간대 없는 로컬 — sqlite `_meta` 와 같은 기준).
_corp_registry_state: dict = {
    "fetched_at": None, "source": None,
    "last_attempt_mono": None, "last_attempt_at": None, "last_reason": None,
    "last_outcome": None, "last_error": None, "last_added": None,
    "attempts": 0, "refreshed": 0, "failed": 0, "rejected": 0,
    #: 「일별 시세엔 있는데 **새로 받은 뒤에도** 명부엔 없던」 보통주 코드 — 같은 코드로 매시간 다시 받지 않게(DART 가 늦게 싣는 경우).
    #: 받기가 실패한 코드는 넣지 않는다(다음 확인 때 다시 받는다).
    "krx_baseline": None,
}
#: 진행 중인 받기(단일 실행). 끝났거나 다른 이벤트 루프 것이면 새로 띄운다.
_corp_refresh_task: "asyncio.Task | None" = None
#: (id(명부), 종목코드 집합) — 명부가 바뀔 때만 다시 만든다(119k 순회 약 10ms)
_corp_ticker_cache: "tuple[int, frozenset[str]] | None" = None


def _master_db_updated_at() -> "datetime | None":
    """sqlite 명부를 DART 에서 받은 시각(`_meta.last_updated`). 파일·값이 없거나 못 읽으면 None."""
    if not _MASTER_DB_PATH.exists():
        return None
    try:
        conn = sqlite3.connect(_MASTER_DB_PATH)
        try:
            row = conn.execute("SELECT value FROM _meta WHERE key='last_updated'").fetchone()
        finally:
            conn.close()
        return datetime.fromisoformat(row[0]) if row and row[0] else None
    except (sqlite3.Error, ValueError):
        return None


def _parse_corp_zip(data: bytes) -> list[dict]:
    """corpCode.xml ZIP → 회사 목록. 조각(`_CORP_XML_CHUNK`)씩 먹이는 풀 파서로 읽는다.

    통째 파싱(`ET.fromstring`)은 약 30MB XML 을 C 호출 한 번으로 읽어 그동안 GIL 을 놓지 않는다 — 백그라운드 갱신을
    스레드로 빼도 그 몇 초 동안 이벤트 루프(다른 요청)가 멈춘다. 조각으로 먹이면 조각 사이마다 루프가 돈다.
    메모리 정점도 낮다(261018 실측 119,664사: 정점 261MB → 69MB, 시간은 1.6초 → 1.8초).
    """
    corps: list[dict] = []

    def _drain(parser) -> None:
        for _event, el in parser.read_events():
            if el.tag != "list":
                continue
            corps.append({
                "corp_code": el.findtext("corp_code", ""),
                "corp_name": el.findtext("corp_name", ""),
                "corp_eng_name": el.findtext("corp_eng_name", ""),
                "stock_code": el.findtext("stock_code", "").strip(),
                "modify_date": el.findtext("modify_date", ""),
            })
            el.clear()

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parser = ET.XMLPullParser(events=("end",))
        with z.open(z.namelist()[0]) as f:
            while chunk := f.read(_CORP_XML_CHUNK):
                parser.feed(chunk)
                _drain(parser)
        parser.close()
        _drain(parser)
    return corps


def _corp_tickers(corps: list[dict]) -> frozenset[str]:
    """명부의 종목코드 집합(대문자). 명부가 바뀔 때만 다시 만든다."""
    global _corp_ticker_cache
    cached = _corp_ticker_cache
    if cached is not None and cached[0] == id(corps):
        return cached[1]
    tickers = frozenset(str(c.get("stock_code") or "").strip().upper() for c in corps if c.get("stock_code"))
    _corp_ticker_cache = (id(corps), tickers)
    return tickers


def _install_corp_codes(corps: list[dict], *, source: str, fetched_at: "datetime | None") -> None:
    """메모리 명부를 통째로 바꿔 끼운다(대입 한 번 — 읽는 쪽은 옛 목록이나 새 목록 중 하나를 본다).

    해석기(`company_resolver.get_company_resolver`)는 명부 객체가 바뀌면 다음 조회 때 색인을 새로 만든다.
    """
    global _corp_code_cache
    _corp_code_cache = corps
    _corp_registry_state["fetched_at"] = fetched_at
    _corp_registry_state["source"] = source
    _note_registry("corp_master", corps, source=source, fetched_at=fetched_at)


def _corp_registry_age_sec(now: "datetime | None" = None) -> float | None:
    """지금 메모리 명부를 DART 에서 받은 뒤 지난 초. 출처를 모르면(시험이 직접 꽂은 명부 등) None."""
    fetched = _corp_registry_state.get("fetched_at")
    if fetched is None:
        return None
    return ((now or datetime.now()) - fetched).total_seconds()


def corp_registry_as_of() -> str | None:
    """지금 메모리 명부를 DART 에서 받은 시각 — 「2026-10-18 22:04 KST」. 출처를 모르면(시험이 직접 꽂은 명부 등) None.

    「못 찾았다」 안내에 싣는다(261018) — 그 뒤에 상장했거나 사명을 바꾼 회사는 명부에 아직 없을 수 있어, 사용자가 신규상장 여부를 가늠한다.
    `fetched_at` 은 시간대 없는 그 머신의 로컬 시각이라(운영 머신은 UTC) 로컬로 읽어 KST 로 옮긴다."""
    fetched = _corp_registry_state.get("fetched_at")
    if fetched is None:
        return None
    try:
        return fetched.astimezone(_dt.timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")
    except (ValueError, OverflowError, OSError):
        return None


def _corp_trigger_gap_ok() -> bool:
    """신호(②·③)로 받는 시도가 지난 시도에서 `_CORP_TRIGGER_MIN_GAP_SEC` 이상 지났나 — 시간당 상한."""
    last = _corp_registry_state.get("last_attempt_mono")
    return last is None or time.monotonic() - last >= _CORP_TRIGGER_MIN_GAP_SEC


def _corp_auto_refresh_off() -> bool:
    """`OPM_CORP_REFRESHER=0` — 자동으로 새로 받는 길(백그라운드 갱신기·해석 실패 재수신)을 모두 끈다(시험·비상용).
    프로세스가 뜰 때의 첫 적재(sqlite 7일 상한)는 그대로 돈다."""
    return (os.environ.get("OPM_CORP_REFRESHER") or "").strip().lower() in {"0", "false", "off", "no"}


def _corp_refresh_inflight() -> bool:
    task = _corp_refresh_task
    if task is None or task.done():
        return False
    try:
        return task.get_loop() is asyncio.get_running_loop()
    except RuntimeError:
        return False


def corp_registry_miss_kind(query: str, results: list[dict], corps: list[dict]) -> str | None:
    """이 조회 결과가 「명부가 낡아서 못 찾았을 수 있는」 실패인가 → 'ticker' · 'corp_code' · 'name' · None.

    - 종목코드 모양(숫자로 시작하는 6자리 영숫자): 결과에 그 코드가 없고 **명부에도 없는** 보통주 코드(끝자리 0)일 때만.
      명부에 이미 있는데 못 찾은 것(영숫자 코드 해석 등)은 명부가 낡아서가 아니다 — 받아도 안 바뀐다.
      우선주 코드(끝자리 5·7·9·K…)는 원래 DART 명부에 없다 — 받아도 안 바뀐다.
    - corp_code(8자리 숫자)·회사명: 결과가 하나도 없을 때. 약한 추정이라도 결과가 있으면 실패로 보지 않는다.
      단, 지금 거래되는 회사엔 맞는 이름이 없어 **비활성 회사 하나로** 확정했거나 그런 회사 여럿을 고르지 않은 후보로 돌려준 결과
      (`is_inactive_fallback`)는 실패와 같이 본다 —
      명부가 낡아 신규상장사를 모르면, 이름이 겹치는 옛 법인이 그 자리를 차지하기 때문이다(받고 다시 찾으면 신규상장사가 이긴다).
    """
    from open_proxy_mcp.company_resolver import is_inactive_fallback

    q = (query or "").strip()
    if not q:
        return None
    up = q.upper()
    if _TICKER_SHAPE_RE.fullmatch(up):
        if not up.endswith("0") or up in _corp_tickers(corps):
            return None
        if any(str(r.get("stock_code") or "").strip().upper() == up for r in results):
            return None
        return "ticker"
    if results and not is_inactive_fallback(results):
        return None
    return "corp_code" if re.fullmatch(r"\d{8}", q) else "name"


def corp_refresh_stats() -> dict:
    """`/health` 의 `registry.corp_master.refresh` — 마지막 시도·이유·결과와 누적 횟수. 키 값은 싣지 않는다."""
    st = _corp_registry_state
    return {
        "last_attempt_at": st.get("last_attempt_at"),
        "last_reason": st.get("last_reason"),
        "last_outcome": st.get("last_outcome"),
        "last_error": st.get("last_error"),
        "last_added_tickers": st.get("last_added"),
        "attempts": st.get("attempts", 0),
        "refreshed": st.get("refreshed", 0),
        "failed": st.get("failed", 0),
        "rejected": st.get("rejected", 0),
        "inflight": _corp_refresh_inflight(),
        "policy": {"daily_hours": _CORP_REFRESH_AGE_HOURS, "miss_min_age_sec": _CORP_MISS_MIN_AGE_SEC,
                   "trigger_min_gap_sec": _CORP_TRIGGER_MIN_GAP_SEC},
    }

# ── 정기보고서 제출 법인 명부 ──
# 🔴 **「상장사냐」가 아니라 「공시 의무가 있느냐」로 판별해야 한다.** 260823 실측 —
#    DART 는 상장폐지돼도 stock_code 를 지우지 않고(신한은행 000010·우리은행 000030·
#    KB손해보험 002550 전부 미상장인데 코드가 남아 있다), 반대로 농협금융지주·농협생명보험·
#    NH농협손해보험은 **한 번도 상장된 적 없어 코드가 없는데 정기보고서를 꼬박꼬박 낸다.**
#    stock_code 로 거르면 앞은 우연히 통과하고 뒤는 영영 막힌다.
#
#    같은 명부가 **동명 법인**도 가른다. 국민은행은 원장에 셋인데(00386937·00104467·00104476)
#    정기보고서를 내는 것은 00386937 하나뿐이다. 하나은행·미래에셋증권도 같다.
#    DART 가 소멸 법인을 2017-06-30 상태로 남겨두기 때문에 생기는 문제다.
#
#    실측(2026-08-23): 400일 · 3개월 창 5구간 · API 183회 · 162초 → **3,424개 법인.**
#    유동화 SPC·소형 자산운용사는 정기보고서를 안 내므로 자동으로 빠진다 —
#    이름 규칙(「제○차」·「유동화전문」)을 손으로 관리할 필요가 없다.
_FILERS_TTL_HOURS = 168      # 7d — 정기보고서는 분기마다 몰려 나오므로 주 1회면 충분
_FILERS_LOOKBACK_DAYS = 400  # 사업보고서 1주기(1년) + 여유
#: **corp_code 없는 조회의 기간 상한.** 세 곳이 각자 다른 일수로 추측하던 것(client 85 ·
#: risk_events 90 · screener 92)을 여기 하나로 모은다.
#:
#: 상한은 **일수가 아니라 3역월(calendar month)** 이다 — DART 가 그렇게 말하고(status 100:
#: "corp_code가 없는 경우 검색기간은 3개월만 가능합니다"), 260909 실측이 그걸 확인했다.
#: 그래서 허용 일수는 시작일에 따라 **89~92일로 달라진다**:
#:
#:   2026-02-06 ~ 05-06 (89일, =3역월) → 000  ·  ~05-07 (90일) → **100 거부**
#:   2026-06-09 ~ 09-09 (92일, =3역월) → 000  ·  ~09-10 (93일) → **100 거부**
#:
#: ★ 고정 일수를 쓰면 안 된다. 92 로 두면 2월 시작 구간이 통째로 막히고(전체 시작일의 약
#:   42%), 90 으로 둬도 3역월이 89일인 구간에서 조용히 거부당한다. 그 거부는
#:   `_build_filers` 의 `except Exception` 에 삼켜져 **명부가 영영 안 만들어지는** 모양으로
#:   나타난다 — 에러가 아니라 침묵이라 더 나쁘다.
#:
#: 방향도 **전진**이다(`bgn + 3역월 >= end`, `end − 3역월` 이 아니라). 월말에서 둘이 갈리고,
#: 실측은 전진 쪽이었다: `02-28 ~ 05-31`(92일) 거부 · `01-29 ~ 04-30`(91일) 거부.
MARKET_WINDOW_MAX_MONTHS = 3


def _shift_months(d: "_dt.date", months: int) -> "_dt.date":
    """역월 단위 이동. 말일은 짧은 달의 말일로 눌린다(1/31 +1월 = 2/28)."""
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def market_window_end(bgn: "_dt.date", *, months: int = MARKET_WINDOW_MAX_MONTHS) -> "_dt.date":
    """`bgn` 과 함께 쓸 수 있는 **가장 늦은 종료일**. 앞으로 훑어 나갈 때 쓴다."""
    return _shift_months(bgn, months)


def market_window_start(end: "_dt.date", *, months: int = MARKET_WINDOW_MAX_MONTHS) -> "_dt.date":
    """`end` 와 함께 쓸 수 있는 **가장 이른 시작일**. 사용자 구간을 뒤로 자를 때 쓴다.

    `end − 3역월` 을 그대로 쓰면 안 된다 — 규칙이 전진이라 말일에서 어긋난다.
    (end=5/31 이면 `end − 3역월` = 2/28 인데, 2/28 +3역월 = 5/28 < 5/31 이라 거부된다.)
    그래서 뒤로 민 뒤 조건을 만족할 때까지 하루씩 당긴다 — 최대 세 걸음이다.
    """
    b = _shift_months(end, -months)
    while market_window_end(b, months=months) < end:
        b += _dt.timedelta(days=1)
    return b
_FILERS_MIN_EXPECTED = 2_000


def _filers_bundled_load() -> "frozenset[str] | None":
    """패키지에 동봉된 명부. 없거나 덜 차 있으면 None(= 없던 것으로 취급).

    ★ 경로가 아니라 **패키지 데이터**로 읽는다 — 260814 교훈: `wiki/` 경로 의존은
      「Dockerfile COPY + cwd + 실행 방식」 세 우연의 곱이라 하나만 어긋나면 조용히 0이 된다.
    """
    try:
        from importlib.resources import files
        raw = (files("open_proxy_mcp.data.dart") / "periodic_filers.json").read_text(encoding="utf-8")
        codes = json.loads(raw).get("filers") or {}
    except Exception as exc:
        logger.info(f"periodic_filers 동봉본 없음({type(exc).__name__}) — sqlite/수집으로 진행")
        return None
    if len(codes) < _FILERS_MIN_EXPECTED:
        logger.warning(f"periodic_filers 동봉본 {len(codes)}건뿐 — 덜 찬 것으로 보고 쓰지 않는다")
        return None
    return frozenset(codes)  # 이보다 적으면 수집이 덜 된 것으로 보고 명부를 쓰지 않는다

_periodic_filers_cache: frozenset[str] | None = None
_periodic_filers_lock: "asyncio.Lock | None" = None
#: 백그라운드 수집 태스크 — 요청은 절대 이것을 기다리지 않는다
_filers_build_task: "asyncio.Task | None" = None

# 법인격 suffix 제거 패턴
_CORP_SUFFIX_RE = re.compile(
    r'\s*[\(（]?주[\)）]?\s*$'     # (주), ㈜, 주)
    r'|\s*㈜\s*$'
    r'|\s*주식회사\s*$'
    r'|\s*co\.,?\s*ltd\.?\s*$'
    r'|\s*inc\.?\s*$'
    r'|\s*corp\.?\s*$',
    re.IGNORECASE
)

# 법인격 prefix 제거 패턴 — DART 정식명은 「(주)광무」·「주식회사솔루엠」처럼 앞에 붙는다.
# suffix 만 떼면 우리 툴이 스스로 출력한 회사명으로 재조회했을 때 식별 실패한다
# (실측 100사 라이브 스윕에서 14곳). 「주성엔지니어링」처럼 '주'로 시작하는 정상 상호를
# 깎지 않도록 닫는 괄호나 '식회사'를 반드시 요구한다.
_CORP_PREFIX_RE = re.compile(
    r'^\s*[\(（]\s*[주유재사]\s*[\)）]\s*'      # (주) (유) (재) (사)
    r'|^\s*[㈜㈐]\s*'
    r'|^\s*(?:주식|유한|합자|합명)\s*회사\s*'
    r'|^\s*(?:재단|사단)\s*법인\s*',
)

# 알려진 약칭/영문명 → DART 정식 한글명 매핑 (lowercase key)
_CORP_ALIASES: dict[str, str] = {
    # ── 영문/약칭 → DART 정식명 ──
    "ls electric": "엘에스일렉트릭",
    "ls일렉트릭": "엘에스일렉트릭",
    "sk바이오팜": "에스케이바이오팜",
    "kt&g": "케이티앤지",
    "ktng": "케이티앤지",
    "tkg휴켐스": "티케이지휴켐스",
    "휴켐스": "티케이지휴켐스",
    # ── 슬랭/약칭 ──
    "삼전": "삼성전자",
    "삼성화재": "삼성화재해상보험",
    "엘지전자": "LG전자",
    "엘지화학": "LG화학",
    "엘지에너지솔루션": "LG에너지솔루션",
    "한국전력": "한국전력공사",
    "현차": "현대자동차",
    "현대차": "현대자동차",
    "기아차": "기아",
    # 옛 사명·한글 음차라 역음차로도 안 닿는다(「에쓰오일」→'s오일'은 'soil'과 다르고,
    # 「기아자동차」는 2021 사명변경 전 이름이다). 실측 라이브 스윕에서 둘 다 error 였다.
    "기아자동차": "기아",
    "에쓰오일": "S-Oil",
    "에스오일": "S-Oil",
    "에스-오일": "S-Oil",
    "셀트리온헬스케어": "셀트리온",
    "카뱅": "카카오뱅크",
    "카페": "카카오페이",
    "네이버": "NAVER",  # DART 정식명=영문 "NAVER"(2017 사명변경) — 한글 그대로면 자회사(네이버웹툰컴퍼니 등)로 오매칭
    "크래프톤": "크래프톤",
    # ── 사명 변경 ──
    "lig aerospace": "LIG넥스원",
    "lig aerospace & defense": "LIG넥스원",
    "lig에어로스페이스": "LIG넥스원",
    "하이브": "하이브",
    "sk이노베이션": "SK이노베이션",
    # ── K-POP ──
    "sm": "에스엠",
    "sm엔터테인먼트": "에스엠",
    "에스엠엔터테인먼트": "에스엠",
    "sm엔터": "에스엠",
    "jyp엔터테인먼트": "JYP Ent.",
    "jyp엔터": "JYP Ent.",
    "와이지엔터테인먼트": "와이지엔터테인먼트",
    "yg": "와이지엔터테인먼트",
    # ── 사명 변경 (리브랜딩) ──
    "dgb금융지주": "iM금융지주",
    "dgb": "iM금융지주",
    "아이엠금융지주": "iM금융지주",
    "대구은행": "아이엠뱅크",
    "im뱅크": "아이엠뱅크",
    # ── 금융지주 영문 약칭 ──
    "jb": "JB금융지주",
    "bnk": "BNK금융지주",
    "kb": "KB금융",
    "kb금융지주": "KB금융",  # KB금융지주는 KB금융으로 사명 변경
    "신한금융지주": "신한지주",
    "하나금융": "하나금융지주",
    # ── 코스닥 대형 (발음 한글화 변형) ──
    "cj이엔엠": "CJ ENM",
    "cj이엔앰": "CJ ENM",
    # ── 한국타이어 사명 변경 (한국타이어 → 한국타이어앤테크놀로지, 2019.05) ──
    "한국타이어": "한국타이어앤테크놀로지",
    "한국타이어월드와이드": "한국앤컴퍼니",  # 지주회사 분리
    # ── 영문 그룹사 → DART 정식 등록명 ──
    # 주의: DART corp_name이 영문 그대로인 경우와 한글인 경우 구분.
    # "엘지"로 변환하면 "엘지데이콤" (옛 통신사) 첫 매칭 fail. "LG" 그대로 사용해야 003550 정확.
    "kt": "케이티",
    "sk": "SK",            # corp_name="SK", stock=034730
    "lg": "LG",            # corp_name="LG", stock=003550
    "gs": "GS",            # corp_name="GS", stock=078930
    "cj": "CJ",            # corp_name="CJ", stock=001040
    # ── 사명 변경 (DART 등록명 정확 매핑) ──
    "엔씨소프트": "NC",         # 2022~ 사명 변경, corp_name="NC", stock=036570
    "ncsoft": "NC",
    "엔씨": "NC",
    "lig넥스원": "LIG디펜스앤에어로스페이스",  # 2024 사명 변경, stock=079550
    "lig넥스": "LIG디펜스앤에어로스페이스",
    "ligdefense": "LIG디펜스앤에어로스페이스",
    # ── 포스코 그룹 (2022 분할) ──
    "포스코": "POSCO홀딩스",
    "posco": "POSCO홀딩스",
    "포스코그룹": "POSCO홀딩스",
    # ── HD현대 그룹 사명 (2022 변경) ──
    "현대중공업": "HD현대중공업",
    "현대미포조선": "HD현대미포",
    "현대일렉트릭": "HD현대일렉트릭",
    "현대로보틱스": "HD현대로보틱스",
    # ── 셀트리온헬스케어 합병 (2024) ──
    # 주의: 셀트리온제약(068760)은 별도 상장 회사로 존속. alias 매핑하지 않음.
    # 옛 코멘트 "합병 후 셀트리온"은 잘못된 매핑으로 자회사 query → 모회사로 잘못 해석되어 제거 (260508).
    # ── 두산 그룹 사명 ──
    "두산인프라코어": "HD현대인프라코어",  # 2021 매각
    "두산밥캣": "두산밥캣",
    # ── 일반 약칭 ──
    "고려아연": "고려아연",
    "kcc": "케이씨씨",
    "포스코홀딩스": "POSCO홀딩스",
    "롯데칠성": "롯데칠성음료",
    "삼화콘덴서": "삼화콘덴서공업",
    "한국단자": "한국단자공업",
    "di동일": "디아이동일",
    "유진투자증권": "유진증권",
    "kcc글라스": "케이씨씨글라스",
    "f&f홀딩스": "F&F 홀딩스",
    "m레거시증권": "미래에셋증권",
    "m레거시생명": "미래에셋생명",
    "m레거시벤처투자": "미래에셋벤처투자",
    "lg에너지": "LG에너지솔루션",
    "이마트": "이마트",
    "이베이코리아": "이마트",  # 일부 alias
}

def _normalize_corp_name(name: str) -> str:
    """법인격 suffix 제거 후 소문자 변환 (매칭용)"""
    name = _CORP_PREFIX_RE.sub("", name.strip())
    name = _CORP_SUFFIX_RE.sub("", name.strip())
    return name.strip().lower()

def _sort_corp_results(corps: list[dict]) -> list[dict]:
    """상장(stock_code 있음) 우선, 동점 시 modify_date 최신 순"""
    return sorted(
        corps,
        key=lambda c: (0 if c.get("stock_code") else 1, -(int(c.get("modify_date") or "0"))),
    )


def _validate_corp_master(corps: list[dict]) -> None:
    listed = [corp for corp in corps if corp.get("stock_code")]
    english_coverage = (
        sum(bool(corp.get("corp_eng_name")) for corp in listed) / len(listed)
        if listed else 0.0
    )
    if len(corps) < 100_000 or len(listed) < 3_000 or english_coverage < 0.9:
        raise ValueError(
            f"corpCode master validation failed: total={len(corps)}, "
            f"listed={len(listed)}, english={english_coverage:.1%}"
        )


class DartClient:
    """OpenDART API 호출 래퍼

    하는 일:
    - API 키를 .env에서 읽어서 자동으로 붙임 (속도 제한 시 보조 키로 자동 전환)
    - 요청 보내고 JSON 파싱
    - 에러 상태(status != "000")면 예외 발생
    - 종목코드/회사명 → corp_code 변환 (corpCode.xml 캐싱)
    """

    def __init__(self, api_keys: list[str] | None = None):
        self._api_keys = []
        if api_keys:
            self._api_keys = list(api_keys)
        elif (ctx_key := _ctx_opendart_key.get()):
            # **사용자 요청은 그 사용자의 키 하나만 쓴다.** 예비키를 뒤에 붙이면 사용자 키가
            # 한도에 걸렸을 때 `_rotate_key()` 가 조용히 **우리 키**로 넘어간다. 그러면
            #   ① 한 사용자의 과다 호출이 우리 키를 태우고, 우리 키가 막히면 **다른 사용자와
            #      배치 작업이 전부 함께 멈춘다**(CLAUDE.md: 한도는 키마다다).
            #   ② 사용자는 자기 키가 한도에 걸린 걸 모른 채 계속 쓴다 — 알려야 할 것을 덮는다.
            # 풀이 1개면 `_rotate_key()` 가 False 를 내므로 회전 자체가 일어나지 않는다.
            self._api_keys.append(ctx_key)
        else:
            # 사용자 키가 없는 경로(로컬 스크립트·배치·부팅 시 corpCode 적재)만 env 키를 쓴다.
            # OPENDART_API_KEY_2, _3, _4, ... 순번 있는 만큼 전부 로드(260705, 키 2개 초과 지원).
            # 분당 스로틀(_api_call_timestamps)은 인스턴스 하나가 전 키 공유 — 키를 늘려도 IP레벨
            # 분당한도(910)는 그대로 지켜짐, 늘어나는 건 하루 총 쿼터(키당 2만 — 020)뿐.
            primary = os.getenv("OPENDART_API_KEY")
            if primary:
                self._api_keys.append(primary)
            i = 2
            while True:
                k = os.getenv(f"OPENDART_API_KEY_{i}")
                if not k:
                    break
                self._api_keys.append(k)
                i += 1
        if not self._api_keys:
            raise ValueError("OPENDART_API_KEY가 설정되어 있지 않습니다. 쿼리 파라미터(?opendart=키) 또는 .env에 설정하세요.")
        self._key_index = 0
        self.api_key = self._api_keys[0]
        # 261116: 키의 사정(`_KEY_SCOPED_STATUSES`)으로 막힌 키 → 막힌 날(KST). 그날은 다시 쓰지 않는다(020 은 자정에 풀린다).
        self._dead_keys: dict[str, tuple[date, str]] = {}
        # Rate limiting — 마지막 요청 시각 추적
        self._last_api_request = 0.0
        # `_last_web_request` 는 프로퍼티 — 프로세스 시계(`_web_clock`)를 가리킨다. 아래 property 참조.
        # Rolling window rate limiter (분당 한도 강제) — DART 1000/min 정책 hard guard
        self._api_call_timestamps: collections.deque[float] = collections.deque()
        # ★ 락은 **만든 이벤트루프에 묶인다.** 이 클라이언트는 키별 모듈 싱글턴이라
        #   루프가 바뀌면(테스트의 asyncio.run 여러 번, 재기동 등) 「다른 루프에 묶임」으로
        #   깨진다. 그래서 생성자에서 만들지 않고 **쓰는 루프에서** 잡는다
        #   (`_corp_code_lock` 이 이미 같은 이유로 lazy 다).
        self._api_rate_lock: asyncio.Lock | None = None
        # 웹 락은 프로세스 시계 것을 쓴다 — `_loop_locks` 참조.
        self._lock_loop = None
        # Document caching (메모리 + 디스크)
        # 메모리 캐시는 **프로세스 전역**이다(모듈 상단 _DOC_CACHE 주석 참조 — 인스턴스 소유면
        # API 키 수만큼 예산이 곱해진다). 여기서는 그 전역 캐시를 가리키기만 한다.
        # doc 과 viewer 는 **하나의 바이트 예산을 공유**한다. 예전엔 200개씩 따로 잡혀
        # 문서화된 예산의 두 배(400개)를 담을 수 있었다. 키 앞에 네임스페이스를 붙여 구분한다.
        self._doc_cache = _DOC_CACHE
        self._disk_cache_dir = _DISK_CACHE_DIR      # 전역 (모듈 상단 주석 참조)
        # 같은 문서를 동시에 요청하면 첫 요청만 DART를 호출하고 나머지는 결과를
        # 함께 기다린다. 서비스별 asyncio.gather가 겹치는 경로에서 중복 다운로드를
        # 막는 per-client single-flight 등록부다.
        self._doc_inflight: dict[str, asyncio.Task] = {}
        # Search result caching (세션 기반)
        # 실측 평균 9.8KB · 최대 16.2KB(page_count=100) → 50건이면 ~0.5MB. 문서 캐시의
        # 1/500 수준이라 개수 상한으로 충분하다(260804 OOM 조사에서 확인, 변경 불필요).
        # 값은 (결과, 만료시각|None). 260904: 종전엔 TTL 이 없어서 **종료일이 오늘 이후인 구간**
        # (회차 탐색은 오늘+90일까지 본다)이 프로세스가 사는 동안 첫 조회 결과로 굳었다 —
        # 그 뒤에 접수된 공시는 다음 날(키의 end_de 가 바뀔 때)까지 보이지 않았다. 「방금 뜬
        # 공시를 사용자가 말해 줘야 안다」의 원인. 오늘을 포함하는 구간만 짧게 산다.
        self._search_cache: dict[str, tuple[dict, float | None]] = {}
        self._MAX_SEARCH_CACHE = 50
        # 과거 연도 배당(alotMatter) — 전역 바이트 예산 LRU (모듈 상단 _DIVIDEND_CACHE 참조)
        self._dividend_cache = _DIVIDEND_CACHE
        # 사용량 추적 (각 service가 snapshot으로 차이 계산)
        self._request_counter = 0
        # Persistent HTTP client — connection pool 재사용으로 TLS handshake 중복 제거.
        # 매 요청마다 새 AsyncClient 생성 시 100-300ms TLS 비용 → 재사용 시 0ms.
        # fly machine restart 시 OS가 자동 정리, leak 위험 최소.
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(
                max_connections=20,
                max_keepalive_connections=10,
                keepalive_expiry=60.0,
            ),
        )

    def invalidate_document(self, rcept_no: str) -> None:
        """문서 메모리 캐시 무효화 — cold fetch 를 재현하는 성능 스크립트용.
        (디스크 캐시는 호출측이 따로 지운다.)"""
        self._doc_cache.pop(_doc_key(rcept_no))

    def api_call_snapshot(self) -> int:
        """현재까지 누적된 DART API 호출 수. service가 시작·종료 시점에 찍어 차이를 계산."""
        return self._request_counter

    def _mark_key_dead(self, key: str, status: str) -> None:
        """키의 사정(020 하루 한도·010·011·901)으로 막힌 키를 오늘 하루 쓰지 않게 적는다."""
        self.__dict__.setdefault("_dead_keys", {})[key] = (today_kst(), status)

    def _live_key(self, tried=()) -> str | None:
        """261116: 이번 요청이 쓸 키 — 공유 번호부터 차례로 보며 **오늘 막히지 않았고 이번 요청이 아직 안 쓴** 첫 키.

        종전엔 요청마다 공유 번호를 +1 씩 돌렸다(`_rotate_key`). 동시 요청이 서로의 회전을 덮어,
        한 요청이 살아 있는 키로 옮기자마자 다른 요청이 그 너머 죽은 키들로 다시 돌려 버렸다
        (2026-11-16 운영: 키 5개 중 하나가 살아 있었는데 재무 배치의 조회가 020 으로 끝났다).
        이제 막힌 키는 모든 요청이 함께 건너뛰고, 고른 키를 공유 번호에 적어 다음 요청이 바로 쓴다.
        없으면 None.
        """
        keys = self.__dict__.get("_api_keys") or []  # 시험이 생성자 없이 만든 클라이언트는 키 목록이 없다
        dead_keys = self.__dict__.get("_dead_keys", {})
        day = today_kst()
        for step in range(len(keys)):
            i = (self.__dict__.get("_key_index", 0) + step) % len(keys)
            key = keys[i]
            blocked = dead_keys.get(key)
            if key in tried or (blocked is not None and blocked[0] == day):
                continue
            self._key_index, self.api_key = i, key
            return key
        return None

    def _request_key(self) -> str:
        key = self._live_key()
        if key is not None:
            return key
        if not self.__dict__.get("_api_keys"):
            return self.api_key  # 생성자를 거치지 않는 시험용 클라이언트
        _, status = self._dead_keys[self.api_key]
        raise DartClientError(status, "오늘 사용할 수 있는 DART API 키가 없습니다.")

    def _rotate_key(self) -> bool:
        """현재 키를 제외하고 오늘 사용할 수 있는 다음 키를 고른다."""
        return self._live_key({self.api_key}) is not None

    def _memo_id(self) -> int:
        """요청 단위 메모의 키에 넣는 클라이언트 번호(프로세스 안에서 겹치지 않는다 — `id()` 는 객체가 사라지면 재사용된다)."""
        mid = self.__dict__.get("_memo_ident")
        if mid is None:
            mid = self.__dict__["_memo_ident"] = next(_MEMO_IDENTS)
        return mid

    async def _request(self, endpoint: str, params: dict) -> dict:
        """공통 API 호출 메서드 (JSON 응답용) — **한 요청 안에서 같은 (엔드포인트, 인자)는 한 번만** 부른다.

        261021: 한 도구 호출(=서버가 연 요청 장부 하나) 안에서 서비스 여러 곳이 같은 질의를 따로 불렀다
        (배수 도구 firm 14콜 중 company.json · 사업보고서 재무제표 · 배당 3콜이 동일 인자 중복). 동시에 오면
        진행 중인 한 호출을 함께 기다리고(get_document_cached 의 single-flight 와 같은 꼴), 끝난 뒤에 오면 그 결과를 쓴다.

        - 메모는 **클라이언트(API 키 풀)마다 따로**다 — 키의 사정인 020·010 이 다른 키에 번지지 않게.
        - **요청 장부가 없으면 메모하지 않는다**(배치·스크립트 — 요청 경계가 없다). 장부는 요청마다 새로 만들어지고 응답이
          끝나면 버려지므로 **요청 경계를 넘는 공유는 없다**.
        - 기준일(`as_of`·엄격 모드)이 걸린 호출은 건드리지 않는다 — 응답 행을 걸러내는 일이 호출자의 문맥에 달려 있고 그 기록
          (`note_row_drop` 등)도 호출마다 남아야 한다.
        - 호출자마다 **복사본**을 준다(받은 쪽이 고쳐도 다른 호출자·기억된 값이 안 변한다).
        - 오류: DART 가 **답으로** 준 오류(013 자료 없음 · 020 한도 등 — 숫자 상태)는 이 요청 안에서 기억한다. 전송 실패·시간 초과·
          취소, 그리고 숫자 상태라도 800 점검·900 알 수 없는 오류처럼 **다시 하면 달라질 수 있는 것**은 기억하지 않아 다음 호출이 다시 시도한다.
        - `dart_api_calls`(실제 HTTP 수)·키 회전·020 처리는 `_request_http` 안에 그대로 있다 — 메모 적중은 세지 않는다.
        """
        memo = _request_memo()
        if memo is None:
            return await self._request_http(endpoint, params)
        # 키에 **이 클라이언트(=API 키 풀)의 번호**를 넣는다 — 한도(020)·등록 안 된 키(010) 같은 답은 키마다 달라서, 다른 키의 오류를 물려받으면 안 된다.
        key = (self._memo_id(), endpoint, tuple(sorted((str(k), str(v)) for k, v in params.items() if k != "crtfc_key")))
        entry = memo.get(key)
        if entry is None:
            if len(memo) >= _REQUEST_MEMO_MAX:
                return await self._request_http(endpoint, params)    # 상한 — 메모만 포기하고 호출은 그대로
            # 자식 task 는 지금의 문맥(요청 장부·사용자 키·기준일)을 사본으로 받는다. 호출자 사전은 건드리지 않게 복사해 넘긴다.
            entry = asyncio.create_task(self._request_http(endpoint, dict(params)))
            memo[key] = entry
            entry.add_done_callback(lambda t, _m=memo, _k=key: _memo_settle(_m, _k, t))
        # 호출자 취소가 함께 기다리는 다른 호출자의 공동 호출까지 취소하지 않도록 보호한다.
        result = await asyncio.shield(entry)
        return copy.deepcopy(result)

    async def _request_http(self, endpoint: str, params: dict) -> dict:
        """`_request` 의 본체 — 실제 HTTP 한 번(재시도·키 회전 포함). 메모는 `_request` 가 맡는다."""
        params = dict(params)
        if get_strict_as_of():
            if endpoint == "list.json":
                params["last_reprt_at"] = "N"
            if "end_de" in params:
                params["end_de"] = clamp_end_de(params["end_de"])
                if window_is_empty(params.get("bgn_de", ""), params["end_de"]):
                    note_strict_exclusion(endpoint, reason="after_cutoff_window")
                    raise DartClientError("013", "조회 구간이 판단 기준시점 이후여서 제외했습니다.")
            if "rcept_no" in params:
                _require_strict_receipt(params["rcept_no"], endpoint)
        await self._throttle_api()
        params["crtfc_key"] = self._request_key()
        self._request_counter += 1
        url = f"{OPENDART_BASE_URL}/{endpoint}"

        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                response = await self._http.get(url, params=params, timeout=30)
                break
            except _TRANSIENT_HTTP_ERRORS as exc:
                last_exc = exc
                if attempt < 2:
                    wait = 0.5 * (2 ** attempt)
                    logger.warning(f"{endpoint} attempt {attempt+1} failed ({type(exc).__name__}): retry in {wait}s")
                    await asyncio.sleep(wait)
        else:
            raise last_exc or DartClientError("TRANSPORT_ERROR", f"{endpoint} 요청 실패")
        response.raise_for_status()
        data = response.json()

        # DART API는 status "000"이 정상
        status = data.get("status", "")
        if status != "000":
            # 키의 하루 한도("020") 등 키의 사정이면 보조 키로 재시도.
            # 261116: 키의 사정이면 그 키를 오늘 막힌 키로 적고, 공유 번호를 돌리는 대신 살아 있는 키를 고른다(`_live_key`).
            if status in _KEY_SCOPED_STATUSES:
                tried = {params["crtfc_key"]}
                self._mark_key_dead(params["crtfc_key"], status)
                while (key := self._live_key(tried)) is not None:
                    tried.add(key)
                    params["crtfc_key"] = key
                    response = await self._http.get(url, params=params, timeout=30)
                    response.raise_for_status()
                    data = response.json()
                    status = data.get("status", "")
                    if status == "000":
                        return _as_of_filter_rows(endpoint, data)
                    if status not in _KEY_SCOPED_STATUSES:
                        break
                    self._mark_key_dead(key, status)
            # 261116: 키와 무관한 답(013 자료 없음·100 인자 오류 등)은 다른 키로 다시 부르지 않는다. 종전엔 한 번 돌렸는데,
            #   돌린 키가 한도에 걸린 키면 원래 답 013 이 020 으로 바뀌어 올라갔고(재무 분기 조회가 「한도 초과」로 실패),
            #   공유 번호도 죽은 키로 옮겨 동시 요청까지 그 키를 썼다.
            message = data.get("message", "알 수 없는 에러")
            raise DartClientError(status, message)

        return _as_of_filter_rows(endpoint, data)

    async def _request_binary(self, endpoint: str, params: dict) -> bytes:
        """공통 API 호출 메서드 (바이너리 응답용 — ZIP 등)

        비정상 응답(XML 에러) 수신 시:
        1. XML 에러면 DartClientError 발생 (접수번호 오류 등)
        2. ZIP도 XML도 아니면 보조 키로 전환 후 재시도
        """
        if get_strict_as_of():
            if endpoint == "document.xml":
                _require_strict_receipt(params.get("rcept_no", ""), endpoint)
            elif endpoint != "corpCode.xml":
                _require_strict_versioned_source(endpoint)
        await self._throttle_api()
        params = {**params, "crtfc_key": self._request_key()}
        url = f"{OPENDART_BASE_URL}/{endpoint}"

        # corpCode.xml은 50MB라 cold start 시 60s 부족 → 120s
        timeout = 120 if endpoint == "corpCode.xml" else 60
        response = await self._http.get(url, params=params, timeout=timeout)
        response.raise_for_status()

        content = response.content

        # ZIP 파일은 PK 시그니처(50 4B)로 시작
        if content[:2] == b'PK':
            return content

        # XML 에러 응답 체크 (접수번호 오류, 한도 초과 등)
        if content[:5] == b'<?xml':
            import re
            status_m = re.search(r'<status>(\d+)</status>', content.decode('utf-8', errors='replace'))
            msg_m = re.search(r'<message>(.+?)</message>', content.decode('utf-8', errors='replace'))
            if status_m:
                status = status_m.group(1)
                # 260906: 한도 초과(020 키의 하루 한도 · 021 조회 회사 수 초과)는 **문서의 사정이 아니다** —
                #   JSON 경로(`_request`)처럼 보조 키로 한 번 더 간다. 그날 .env 에 보조 키 4개가
                #   놀고 있는데 document.xml 만 020 으로 그냥 죽었다. 사용자 키 하나뿐이면
                #   `_rotate_key` 가 False 라 그대로 올린다(남의 키로 안 넘어간다).
                # 261019: 키 하나의 사정(`_KEY_SCOPED_STATUSES`)이면 남은 키를 모두 차례로(키마다 한 번) — JSON 경로와 같다.
                #   021 은 종전처럼 한 번만 더 간다.
                # 261116: 키의 사정은 JSON 경로처럼 막힌 키를 적고 살아 있는 키를 고른다(`_live_key`).
                async def _again(key):
                    nonlocal content, status_m, msg_m
                    params["crtfc_key"] = key
                    response = await self._http.get(url, params=params, timeout=timeout)
                    response.raise_for_status()
                    content = response.content
                    if content[:2] == b'PK':
                        return True
                    status_m = re.search(r'<status>(\d+)</status>', content.decode('utf-8', errors='replace'))
                    msg_m = re.search(r'<message>(.+?)</message>', content.decode('utf-8', errors='replace'))
                    return False
                if status in _KEY_SCOPED_STATUSES:
                    tried = {params["crtfc_key"]}
                    self._mark_key_dead(params["crtfc_key"], status)
                    while (key := self._live_key(tried)) is not None:
                        tried.add(key)
                        if await _again(key):
                            return content
                        if status_m is None:
                            continue  # 형식을 읽을 수 없는 응답은 이 키의 차단 증거가 아니다.
                        status = status_m.group(1)
                        if status not in _KEY_SCOPED_STATUSES:
                            break
                        self._mark_key_dead(key, status)
                elif status == "021" and (key := self._live_key({params["crtfc_key"]})) is not None:
                    if await _again(key):
                        return content
                    status = status_m.group(1) if status_m else status
                    if status in _KEY_SCOPED_STATUSES:
                        self._mark_key_dead(key, status)
                raise DartClientError(status, msg_m.group(1) if msg_m else "알 수 없는 에러")

        # ZIP도 XML도 아닌 비정상 응답 → 보조 키로 재시도(261116: 오늘 막힌 키는 건너뛴다)
        if (spare := self._live_key({params["crtfc_key"]})) is not None:
            params["crtfc_key"] = spare
            response = await self._http.get(url, params=params, timeout=60)
            response.raise_for_status()
            content = response.content
            if content[:5] == b'<?xml':
                import re
                status_m = re.search(r'<status>(\d+)</status>', content.decode('utf-8', errors='replace'))
                msg_m = re.search(r'<message>(.+?)</message>', content.decode('utf-8', errors='replace'))
                if status_m:
                    status = status_m.group(1)
                    if status in _KEY_SCOPED_STATUSES:
                        self._mark_key_dead(spare, status)
                    raise DartClientError(status, msg_m.group(1) if msg_m else "알 수 없는 에러")

        return content

    # ── 기업 코드 매핑 ──

    @staticmethod
    def _master_db_load(*, require_english: bool = True, allow_stale: bool = False) -> list[dict] | None:
        """sqlite master.db에서 corp_codes 로드 (TTL 7d 검증).

        Returns:
            list[dict] (cache fresh) 또는 None (없거나 stale)
        """
        if not _MASTER_DB_PATH.exists():
            return None
        try:
            conn = sqlite3.connect(_MASTER_DB_PATH)
            cur = conn.cursor()
            # _meta.last_updated 검증
            cur.execute("CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, value TEXT)")
            cur.execute("SELECT value FROM _meta WHERE key='last_updated'")
            row = cur.fetchone()
            if not row:
                conn.close()
                return None
            try:
                last = datetime.fromisoformat(row[0])
            except ValueError:
                conn.close()
                return None
            if not allow_stale and datetime.now() - last > timedelta(hours=_MASTER_DB_TTL_HOURS):
                conn.close()
                return None
            columns = {r[1] for r in cur.execute("PRAGMA table_info(corp_codes)").fetchall()}
            if "corp_eng_name" not in columns:
                if require_english:
                    cur.execute("ALTER TABLE corp_codes ADD COLUMN corp_eng_name TEXT NOT NULL DEFAULT ''")
                    conn.commit()
                    conn.close()
                    # Existing rows cannot be backfilled without corpCode.xml. Force one refresh.
                    return None
                english_column = "''"
            else:
                english_column = "corp_eng_name"
            cur.execute(f"SELECT corp_code, corp_name, {english_column}, stock_code, modify_date FROM corp_codes")
            corps = [
                {"corp_code": r[0], "corp_name": r[1], "corp_eng_name": r[2] or "",
                 "stock_code": r[3] or "", "modify_date": r[4] or ""}
                for r in cur.fetchall()
            ]
            conn.close()
            listed = [corp for corp in corps if corp["stock_code"]]
            if require_english and listed and sum(bool(corp["corp_eng_name"]) for corp in listed) / len(listed) < 0.9:
                return None
            return corps if corps else None
        except sqlite3.Error as exc:
            logger.warning(f"sqlite master load 실패 (download fallback): {exc}")
            return None

    @staticmethod
    def lookup_former_name(name: str) -> dict | None:
        """옛 사명으로 물었을 때 지금 회사를 찾아준다 — 없으면 None.

        corpCode.xml 스냅샷 이력(`corp_name_history`)에서 이 이름을 쓴 적이 있는 법인을 찾고,
        그 법인의 **현재** 사명이 다를 때만 「바뀐 것」으로 본다. 같으면 그냥 현재 이름이다.

        한계 — 이력은 우리가 스냅샷을 남기기 시작한 뒤의 변경만 담는다. 그 전에 이미 바뀐
        사명(예: 영풍정밀 → 케이젯정밀)은 DART 어디에도 남아 있지 않아 복구할 수 없다.
        """
        if not name or not _MASTER_DB_PATH.exists():
            return None
        try:
            conn = sqlite3.connect(_MASTER_DB_PATH)
            row = conn.execute(
                "SELECT h.corp_code, c.corp_name, c.stock_code, h.last_seen"
                "  FROM corp_name_history h JOIN corp_codes c ON c.corp_code = h.corp_code"
                " WHERE h.corp_name = ? AND c.corp_name <> h.corp_name"
                " ORDER BY h.last_seen DESC LIMIT 1",
                (name.strip(),),
            ).fetchone()
            conn.close()
        except sqlite3.Error:
            return None
        if not row:
            return None
        return {"corp_code": row[0], "current_name": row[1],
                "stock_code": row[2] or "", "last_seen_as": row[3]}

    @staticmethod
    def _master_db_save(corps: list[dict]) -> None:
        """sqlite master.db에 corp_codes 저장 + _meta.last_updated 갱신."""
        try:
            _MASTER_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(_MASTER_DB_PATH)
            cur = conn.cursor()
            cur.execute("CREATE TABLE IF NOT EXISTS corp_codes (corp_code TEXT PRIMARY KEY, corp_name TEXT NOT NULL, corp_eng_name TEXT NOT NULL DEFAULT '', stock_code TEXT, modify_date TEXT)")
            columns = {r[1] for r in cur.execute("PRAGMA table_info(corp_codes)").fetchall()}
            if "corp_eng_name" not in columns:
                cur.execute("ALTER TABLE corp_codes ADD COLUMN corp_eng_name TEXT NOT NULL DEFAULT ''")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_stock_code ON corp_codes(stock_code) WHERE stock_code != ''")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_corp_name ON corp_codes(corp_name)")
            cur.execute("CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, value TEXT)")

            # 사명 이력 — DART 는 옛 이름을 **어디에도** 주지 않는다. corpCode.xml 에는 현재
            # 사명만 있고, 공시 목록(list.json)의 corp_name·flr_nm 조차 과거 공시에까지 현재
            # 사명을 소급해 채워준다(실측: 2024년 공시가 「KZ정밀」로 나온다. 당시엔 영풍정밀).
            # 그래서 우리가 스냅샷을 남기지 않으면 「구 사명으로 조회」는 영원히 불가능하다.
            # 아래 DELETE 가 매 갱신마다 옛 이름을 지우므로, 지우기 전에 적재한다.
            cur.execute(
                "CREATE TABLE IF NOT EXISTS corp_name_history ("
                " corp_code TEXT NOT NULL, corp_name TEXT NOT NULL,"
                " first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,"
                " PRIMARY KEY (corp_code, corp_name))"
            )
            cur.execute("CREATE INDEX IF NOT EXISTS idx_hist_name ON corp_name_history(corp_name)")
            now = datetime.now().isoformat()
            # 이번에 본 (코드, 이름) 을 전부 적재한다. PRIMARY KEY 가 중복을 흡수하므로 실제로
            # 행이 느는 건 사명이 바뀐 회사뿐이다. 「과거 이름」은 나중에 현재 사명과 달라진
            # 행으로 정의된다 — 변경 시점을 따로 판정할 필요가 없다.
            cur.executemany(
                "INSERT INTO corp_name_history (corp_code, corp_name, first_seen, last_seen)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(corp_code, corp_name) DO UPDATE SET last_seen = excluded.last_seen",
                [(c["corp_code"], c["corp_name"], now, now) for c in corps if c.get("corp_name")],
            )

            cur.execute("DELETE FROM corp_codes")  # 전체 reload
            cur.executemany(
                "INSERT INTO corp_codes (corp_code, corp_name, corp_eng_name, stock_code, modify_date) VALUES (?, ?, ?, ?, ?)",
                [(c["corp_code"], c["corp_name"], c.get("corp_eng_name", ""), c["stock_code"], c["modify_date"]) for c in corps],
            )
            cur.execute("INSERT OR REPLACE INTO _meta (key, value) VALUES ('last_updated', ?)", (datetime.now().isoformat(),))
            conn.commit()
            conn.close()
            logger.info(f"sqlite master saved: {len(corps)} corps → {_MASTER_DB_PATH}")
        except sqlite3.Error as exc:
            logger.warning(f"sqlite master save 실패 (memory cache만 사용): {exc}")

    async def _download_corp_codes(self) -> list[dict]:
        """DART 에서 corpCode.xml 을 받아 검증까지 마친 회사 목록을 돌려준다. 실패하면 예외(메모리·sqlite 는 건드리지 않는다).

        F6/F7 (Phase 4): httpx ReadError/ConnectError 시 3회 retry (1/2/4s backoff).
        해석은 작업 스레드에서 조각씩 한다(`_parse_corp_zip`) — 백그라운드 갱신이 이벤트 루프를 붙들지 않게.
        """
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                data = await self._request_binary("corpCode.xml", {})
                corps = await asyncio.to_thread(_parse_corp_zip, data)
                _validate_corp_master(corps)
                return corps
            except (httpx.ReadError, httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt < 2:
                    wait = 1.0 * (2 ** attempt)  # 1s / 2s / 4s
                    logger.warning(f"corpCode 받기 attempt {attempt+1} failed ({type(exc).__name__}): retry in {wait}s")
                    await asyncio.sleep(wait)
            except DartClientError:
                raise
            except Exception as exc:
                logger.warning(f"corpCode master parse/validation 실패: {type(exc).__name__}: {exc}")
                raise
        assert last_exc is not None
        raise last_exc

    async def _load_corp_codes(self) -> list[dict]:
        """corpCode.xml 로드 — 3-layer cache: memory → sqlite (TTL 7d) → DART download.

        F6/F7 (Phase 4): asyncio.Lock으로 동시 다운로드 race 제거 + httpx
        ReadError/ConnectError 시 3회 retry (1/2/4s backoff).
        iter27 (KIS 참고): sqlite master cache (7d TTL) — cold start 6-15s → ms.
        OPM_MASTER_DB_PATH env로 위치 변경 가능 (fly.io volume mount 등).
        261018: 여기는 **처음 올리는** 길이다. 올린 뒤 새로 받는 것은 `refresh_corp_codes`(정기·신규상장 신호·해석 실패)가 한다.

        Returns:
            [{"corp_code": "00126380", "corp_name": "삼성전자",
              "stock_code": "005930", "modify_date": "20240101"}, ...]
        """
        global _corp_code_lock
        # Layer 1: memory cache
        if _corp_code_cache is not None:
            return _corp_code_cache

        if _corp_code_lock is None:
            _corp_code_lock = asyncio.Lock()

        async with _corp_code_lock:
            if _corp_code_cache is not None:
                return _corp_code_cache

            # Layer 2: sqlite cache (TTL 7d) — 12만 행 읽기는 작업 스레드에서(그동안 다른 요청이 멈추지 않게)
            corps = await asyncio.to_thread(self._master_db_load)
            if corps:
                logger.info(f"corp_codes loaded from sqlite master ({len(corps)} corps, fresh ≤7d)")
                _install_corp_codes(corps, source="sqlite", fetched_at=_master_db_updated_at())
                return corps

            # Layer 3: DART download (3회 retry)
            try:
                corps = await self._download_corp_codes()
            except Exception as exc:
                last_exc: Exception = exc
            else:
                fetched = datetime.now()
                _install_corp_codes(corps, source="download", fetched_at=fetched)
                # sqlite save (실패해도 memory cache로 계속)
                await asyncio.to_thread(self._master_db_save, corps)
                return corps

            fallback_corps = await asyncio.to_thread(self._master_db_load, require_english=False, allow_stale=True)
            if fallback_corps:
                logger.warning("corpCode 영문명 갱신 실패 — 기존 한글 master로 fail-open")
                _install_corp_codes(fallback_corps, source="stale_sqlite", fetched_at=_master_db_updated_at())
                return fallback_corps
            raise DartClientError("CORPCODE_DOWNLOAD_FAILED", f"corpCode.xml 3회 retry 모두 실패: {type(last_exc).__name__}: {last_exc}")

    # ── 회사 명부 새로 받기 (261018) — 정책은 모듈 상단 「회사 명부 신선도」 ──

    async def refresh_corp_codes(self, *, reason: str, wait: float | None = None) -> bool:
        """명부를 DART 에서 새로 받아 바꿔 끼운다. 새 명부가 들어갔으면 True.

        **프로세스에 하나만 돈다** — 이미 받는 중이면 새로 받지 않고 그 받기를 기다린다. 기다리던 요청이 취소되거나
        `wait` 초를 넘겨도 받기 자체는 끝까지 간다(`shield`). 받기는 요청 문맥(사용자 키·호출 장부·기준일)을 물려받지
        않는 빈 문맥에서 서버 키로 돈다 — 서버 키가 없을 때만 이 클라이언트(요청자의 키)를 쓴다.
        """
        global _corp_refresh_task
        loop = asyncio.get_running_loop()
        task = _corp_refresh_task if _corp_refresh_inflight() else None
        if task is None:
            client = self._corp_refresh_client()
            task = contextvars.Context().run(
                loop.create_task, client._refresh_corp_codes_once(reason), name="corp-registry-refresh")
            _corp_refresh_task = task
        try:
            if wait is None:
                return await asyncio.shield(task)
            return await asyncio.wait_for(asyncio.shield(task), timeout=wait)
        except asyncio.TimeoutError:
            _corp_log.info(f"회사 명부 받기가 {wait:.0f}초를 넘겼다 — 지금 명부로 답하고 받기는 뒤에서 마저 한다 ({reason})")
            return False

    def _corp_refresh_client(self) -> "DartClient":
        """명부 받기에 쓸 클라이언트 — 서버 키가 있으면 서버 키 클라이언트(사용자 키를 쓰지 않는다), 없으면 자신."""
        if os.getenv("OPENDART_API_KEY"):
            try:
                return contextvars.Context().run(get_dart_client)
            except Exception:  # noqa: BLE001 — 못 만들면 자신으로
                pass
        return self

    async def _refresh_corp_codes_once(self, reason: str) -> bool:
        """한 번 받아 검증하고, 통과하면 메모리 → sqlite 순으로 바꾼다. 어떤 실패도 예외로 새지 않는다(옛 명부 유지)."""
        st = _corp_registry_state
        st["last_attempt_mono"] = time.monotonic()
        st["last_attempt_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
        st["last_reason"] = reason
        st["attempts"] = st.get("attempts", 0) + 1
        try:
            corps = await self._download_corp_codes()
        except Exception as exc:  # noqa: BLE001 — 네트워크·한도·검증 실패 — 옛 명부를 그대로 쓴다
            st["failed"] = st.get("failed", 0) + 1
            st["last_outcome"] = "failed"
            # 예외 문자열에는 요청 URL(키 포함)이 섞일 수 있다 — /health 에는 종류와 DART 상태 코드만 싣는다.
            status = getattr(exc, "status", "")
            st["last_error"] = f"{type(exc).__name__}[{status}]" if status else type(exc).__name__
            _corp_log.warning(f"회사 명부 새로 받기 실패({reason}, {st['last_error']}) — 지금 명부(기준 {st.get('fetched_at')})를 계속 쓴다")
            return False
        old = _corp_code_cache
        old_tickers = _corp_tickers(old) if old else frozenset()
        new_tickers = _corp_tickers(corps)
        shrunk = bool(old) and len(new_tickers) < len(old_tickers) * _CORP_LISTED_MIN_RATIO
        if shrunk and (_corp_registry_age_sec() or 0) >= _CORP_SHRINK_ACCEPT_AFTER_SEC:
            _corp_log.warning(f"회사 명부 새로 받기({reason}): 상장사 {len(old_tickers)} → {len(new_tickers)} 로 줄었지만 지금 명부가 "
                              f"{_CORP_SHRINK_ACCEPT_AFTER_SEC // 86400}일 넘게 묵어 받아들인다 — DART 쪽 정리인지 확인 필요")
        elif shrunk:
            st["rejected"] = st.get("rejected", 0) + 1
            st["last_outcome"] = "rejected"
            st["last_error"] = f"listed {len(old_tickers)}→{len(new_tickers)}"
            _corp_log.warning(f"회사 명부 새로 받기({reason}): 상장사 {len(old_tickers)} → {len(new_tickers)} 로 줄어 "
                           f"반쪽 응답으로 보고 버린다 — 지금 명부를 계속 쓴다")
            return False
        _install_corp_codes(corps, source="refresh", fetched_at=datetime.now())
        await asyncio.to_thread(self._master_db_save, corps)
        added = sorted(new_tickers - old_tickers)
        st["refreshed"] = st.get("refreshed", 0) + 1
        st["last_outcome"] = "refreshed"
        st["last_error"] = None
        st["last_added"] = added[:20]
        _corp_log.info(f"회사 명부 새로 받음({reason}): {len(corps)}사 · 상장 {len(new_tickers)} "
                    f"(새 종목코드 {len(added)}{': ' + ', '.join(added[:10]) if added else ''})")
        # 색인을 지금 만들어 둔다 — 옛 명부를 붙든 해석기가 바로 풀리고, 다음 요청이 색인 만드는 시간을 안 낸다.
        with contextlib.suppress(Exception):
            from open_proxy_mcp.company_resolver import get_company_resolver
            await get_company_resolver(corps, _CORP_ALIASES, await self.periodic_filers())
        return True

    async def _refresh_corp_codes_on_miss(self, kind: str) -> bool:
        """해석 실패(③) — 명부가 `_CORP_MISS_MIN_AGE_SEC` 보다 묵었고 시간당 상한 안이면 한 번 받고 기다린다.
        이미 받는 중이면 조건 없이 그 받기를 기다린다(새로 받지 않는다). 새 명부가 들어갔으면 True."""
        if _corp_auto_refresh_off():
            return False
        if not _corp_refresh_inflight():
            age = _corp_registry_age_sec()
            if age is None or age < _CORP_MISS_MIN_AGE_SEC or not _corp_trigger_gap_ok():
                return False
        return await self.refresh_corp_codes(reason=f"miss:{kind}", wait=_CORP_MISS_WAIT_SEC)

    async def _krx_listed_missing(self, corps: list[dict]) -> "frozenset[str] | None":
        """일별 시세 저장분 최신일(활성 상장 명부)에 있는데 회사 명부에 없는 **보통주** 코드. 시세 맥락이 없으면 None."""
        from open_proxy_mcp.company_resolver import load_market_context
        ctx = await load_market_context()
        active = ctx.active_tickers
        if not active:
            return None
        tickers = _corp_tickers(corps)
        return frozenset(t for t in active if t.upper().endswith("0") and t.upper() not in tickers)

    async def corp_registry_tick(self) -> str:
        """백그라운드 갱신기의 한 번 확인 → 'refreshed' · 'refresh_failed' · 'reloaded' · 'fresh'.

        ① 명부가 아직 안 올라왔으면 올린다(기동 직후 예열). 같은 sqlite 를 다른 프로세스가 더 새로 받아 두었으면 받지 않고 그것을 올린다.
        ② 받은 지 `_CORP_REFRESH_AGE_HOURS` 시간이 넘었으면 받는다(정기).
        ③ 일별 시세 최신일에 있는 보통주 코드가 명부에 없으면 받는다(신규상장 신호, 시간당 상한). 새로 받은 뒤에도 남은 코드
           (DART 가 늦게 싣는 경우)는 기준선에 두어 다시 세지 않는다. 받기가 실패하면 기준선을 바꾸지 않아 다음 확인 때 다시 받는다.
        """
        corps = await self._load_corp_codes()
        st = _corp_registry_state
        disk = await asyncio.to_thread(_master_db_updated_at)
        mem = st.get("fetched_at")
        # 여유 5분 — 이 프로세스가 받은 직후 저장하는 시각(저장이 몇 초 걸린다)을 「남이 더 새로 받았다」로 읽지 않게.
        if disk is not None and mem is not None and disk > mem + timedelta(minutes=5):
            fresh = await asyncio.to_thread(self._master_db_load)
            if fresh:
                _install_corp_codes(fresh, source="sqlite", fetched_at=disk)
                _corp_log.info(f"회사 명부: 같은 sqlite 의 더 새 명부(받은 시각 {disk.isoformat(timespec='seconds')})를 올렸다")
                return "reloaded"
        age = _corp_registry_age_sec()
        if age is None or age >= _CORP_REFRESH_AGE_HOURS * 3600:
            return "refreshed" if await self.refresh_corp_codes(reason="daily") else "refresh_failed"
        missing = await self._krx_listed_missing(corps)
        if missing is None:
            return "fresh"
        new = missing - (st.get("krx_baseline") or frozenset())
        if not new:
            st["krx_baseline"] = missing
            return "fresh"
        if not _corp_trigger_gap_ok():
            return "fresh"      # 기준선을 바꾸지 않는다 — 다음 확인 때 다시 본다
        _corp_log.info(f"회사 명부: 일별 시세에 있는데 명부에 없는 보통주 코드 {len(new)}개({', '.join(sorted(new)[:10])}) — 새로 받는다")
        ok = await self.refresh_corp_codes(reason="krx_new_listing")
        if ok:
            # 새로 받았는데도 남은 코드(DART 가 늦게 싣는 경우)만 기준선에 넣는다 — 같은 코드로 매시간 다시 받지 않게.
            after = await self._krx_listed_missing(_corp_code_cache or corps)
            st["krx_baseline"] = after if after is not None else missing
        # 받기가 실패·거절됐으면 기준선을 그대로 둔다 — 넣어 버리면 다음 정기 갱신(최대 23시간 뒤)까지 이 신호가 다시 안 선다.
        #   다음 확인(시간당 상한)에 같은 신호로 다시 받는다.
        return "refreshed" if ok else "refresh_failed"


    # ── 정기보고서 제출 법인 명부 ──

    @staticmethod
    def _filers_db_load() -> frozenset[str] | None:
        """sqlite 에서 명부 로드 (TTL 7d). 없거나 상하면 None."""
        if not _MASTER_DB_PATH.exists():
            return None
        try:
            conn = sqlite3.connect(_MASTER_DB_PATH)
            cur = conn.cursor()
            cur.execute("CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, value TEXT)")
            cur.execute("SELECT value FROM _meta WHERE key='filers_updated'")
            row = cur.fetchone()
            if not row:
                conn.close()
                return None
            try:
                last = datetime.fromisoformat(row[0])
            except ValueError:
                conn.close()
                return None
            if datetime.now() - last > timedelta(hours=_FILERS_TTL_HOURS):
                conn.close()
                return None
            cur.execute("CREATE TABLE IF NOT EXISTS periodic_filers ("
                        " corp_code TEXT PRIMARY KEY, last_rcept_dt TEXT)")
            codes = {r[0] for r in cur.execute("SELECT corp_code FROM periodic_filers")}
            conn.close()
            return frozenset(codes) if len(codes) >= _FILERS_MIN_EXPECTED else None
        except sqlite3.Error as exc:
            logger.warning(f"periodic_filers sqlite load 실패: {exc}")
            return None

    @staticmethod
    def _filers_db_save(filers: dict[str, str]) -> None:
        try:
            _MASTER_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(_MASTER_DB_PATH)
            cur = conn.cursor()
            cur.execute("CREATE TABLE IF NOT EXISTS periodic_filers ("
                        " corp_code TEXT PRIMARY KEY, last_rcept_dt TEXT)")
            cur.execute("CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, value TEXT)")
            cur.execute("DELETE FROM periodic_filers")
            cur.executemany("INSERT INTO periodic_filers (corp_code, last_rcept_dt) VALUES (?, ?)",
                            list(filers.items()))
            cur.execute("INSERT INTO _meta (key, value) VALUES ('filers_updated', ?)"
                        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (datetime.now().isoformat(),))
            conn.commit()
            conn.close()
        except sqlite3.Error as exc:
            logger.warning(f"periodic_filers sqlite save 실패: {exc}")

    async def periodic_filers(self) -> frozenset[str]:
        """최근 400일 안에 **정기보고서를 낸 법인**의 corp_code 집합.

        못 만들면 **빈 집합**을 돌려준다 — 호출부는 「명부가 없으면 예전대로」로 동작해야
        한다. 명부를 못 받았다는 이유로 조회를 막으면 안 된다(fail-open).
        """
        global _periodic_filers_cache, _periodic_filers_lock
        if _periodic_filers_cache is not None:
            return _periodic_filers_cache
        if _periodic_filers_lock is None:
            _periodic_filers_lock = asyncio.Lock()
        async with _periodic_filers_lock:
            if _periodic_filers_cache is not None:
                return _periodic_filers_cache
            cached = self._filers_db_load()
            if cached is not None:
                logger.info(f"periodic_filers loaded from sqlite ({len(cached)} corps)")
                _periodic_filers_cache = cached
                _note_registry("periodic_filers", cached, source="sqlite")
                return cached
            # 260823: sqlite 도 비었으면 **패키지 동봉본**을 쓴다. 배포 직후엔 볼륨에
            #   명부가 없어 여기로 온다 — 동봉본이 없으면 그동안 비상장 금융사가 안 열리고
            #   동명 법인이 AMBIGUOUS 로 남는 창이 생긴다(수집이 3분 걸리므로).
            #   동봉본은 월 1회 cron 이 갱신한다(scripts/refresh_periodic_filers.py).
            bundled = _filers_bundled_load()
            if bundled is not None:
                logger.info(f"periodic_filers loaded from bundle ({len(bundled)} corps)")
                _periodic_filers_cache = bundled
                _note_registry("periodic_filers", bundled, source="bundled")
                # 동봉본은 최대 한 달 낡을 수 있다 — 뒤에서 최신본을 만들어 덮는다.
                self._start_filers_build()
                return bundled
        # 🔴 **요청 경로에서 명부를 만들면 안 된다.** 260823 프로덕션 실측 — 첫 조회가
        #    183 API콜(약 3분)을 동기로 돌다 프록시 타임아웃에 걸려 502 가 났고, 저장을
        #    못 하니 **다음 요청도 같은 3분을 다시 돌아 영구히 낫지 않았다.**
        #    없으면 **빈 집합으로 즉시 돌려주고**(= 명부 없던 때의 동작) 뒤에서 만든다.
        self._start_filers_build()
        return frozenset()

    def _start_filers_build(self) -> None:
        """명부를 백그라운드에서 만든다. 이미 만드는 중이면 아무것도 하지 않는다."""
        global _filers_build_task
        if _filers_build_task is not None and not _filers_build_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        _filers_build_task = loop.create_task(self._build_filers())

    async def _build_filers(self) -> None:
        global _periodic_filers_cache
        try:
            filers = await self._fetch_periodic_filers()
        except Exception as exc:      # 네트워크·쿼터 — 다음 기회에 다시 만든다
            logger.warning(f"periodic_filers 수집 실패({type(exc).__name__}) — 명부 없이 진행")
            return
        if len(filers) < _FILERS_MIN_EXPECTED:
            logger.warning(f"periodic_filers {len(filers)}건뿐 — 덜 모인 것으로 보고 쓰지 않는다")
            return
        self._filers_db_save(filers)
        _periodic_filers_cache = frozenset(filers)
        _note_registry("periodic_filers", filers, source="download")
        logger.info(f"periodic_filers 백그라운드 수집 완료 ({len(filers)} corps)")

    async def _fetch_periodic_filers(self) -> dict[str, str]:
        """DART 에서 명부를 만든다. corp_code 없는 조회는 3개월 창이 상한이라 나눠 돈다.

        **회사명은 담지 않는다.** 이름은 corp_codes 원장(118,744사·7일 갱신)에 있고
        corp_code 로 이으면 된다. 여기 또 담으면 월 1회 갱신인 이쪽이 더 낡아, 같은 사실이
        두 곳에서 어긋난다(260823~24 에 반복해서 본 형태).
        """
        today = today_kst()
        filers: dict[str, str] = {}
        cur = today - timedelta(days=_FILERS_LOOKBACK_DAYS)
        while cur < today:
            end = min(market_window_end(cur), today)
            page = 1
            while True:
                res = await self.search_filings(
                    bgn_de=cur.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"),
                    pblntf_ty="A", page_no=page, page_count=100,
                )
                for item in res.get("list") or []:
                    code = item.get("corp_code")
                    if not code:
                        continue
                    dt = item.get("rcept_dt", "")
                    if dt > filers.get(code, ""):
                        filers[code] = dt
                total_page = int(res.get("total_page") or 1)
                if page >= total_page:
                    break
                page += 1
            cur = end + timedelta(days=1)
        return filers

    async def lookup_corp_code(self, query: str) -> dict | None:
        """종목코드/회사명/약칭/영문명으로 corp_code 조회 (단일 결과)

        동명 기업이 있을 경우 modify_date 최신 + 상장 기업 우선.
        여러 후보가 필요하면 lookup_corp_code_all() 사용.

        Args:
            query: 종목코드(6자리), corp_code(8자리), 회사명, 약칭, 영문명

        Returns:
            {"corp_code": ..., "corp_name": ..., "stock_code": ..., "modify_date": ...} 또는 None
        """
        results = await self.lookup_corp_code_all(query)
        if not results:
            return None
        resolution = results[0].get("_resolution") or {}
        if resolution.get("inferred") and not resolution.get("auto_selected"):
            return None
        # **확정된** 것만 적는다 — 후보 목록(lookup_corp_code_all)은 적지 않는다.
        # 「무엇을 조사했나」는 서버가 그 기업이라고 결론 낸 것이지, 스쳐간 후보가 아니다.
        _note_corp(results[0].get("corp_code"))
        note_share_class_resolution(results[0])
        return results[0]

    async def lookup_corp_code_all(self, query: str) -> list[dict]:
        """query에 매칭되는 기업 전체 목록 반환 (우선순위 정렬)

        우선순위: 식별자 → curated alias → 공식명 → 정규화 → token/부분/fuzzy.
        같은 tier에서는 최신 KRX 활성 여부와 시총 prior를 사용한다.
        """
        from open_proxy_mcp.company_resolver import get_company_resolver

        corps = await self._load_corp_codes()
        resolver = await get_company_resolver(corps, _CORP_ALIASES,
                                              await self.periodic_filers())
        results = resolver.search(query)
        # 261018: 못 찾은 것이 「명부가 낡아서」일 수 있으면(신규상장 종목코드·새 회사명) 한 번 새로 받고 다시 찾는다.
        #   조건·상한은 `_refresh_corp_codes_on_miss` — 명부가 1시간보다 묵었고 시간당 1회, 받는 중이면 그것을 기다린다.
        kind = corp_registry_miss_kind(query, results, corps)
        if kind and await self._refresh_corp_codes_on_miss(kind):
            corps = await self._load_corp_codes()
            resolver = await get_company_resolver(corps, _CORP_ALIASES,
                                                  await self.periodic_filers())
            results = resolver.search(query)
        return results

    async def suggest_corp_candidates(self, query: str, limit: int = 5) -> list[dict]:
        """조회 실패 시 보여줄 근접 후보. 자동 선택이 아니라 사람이 고르게 하는 용도."""
        from open_proxy_mcp.company_resolver import get_company_resolver

        corps = await self._load_corp_codes()
        resolver = await get_company_resolver(corps, _CORP_ALIASES,
                                              await self.periodic_filers())
        return resolver.suggest(query, limit)

    async def get_portal_corp_profile(self, stock_code: str) -> dict:
        """포털 금융 페이지에서 업종명 조회 (웹 스크래핑)

        Returns:
            {"sector_name": "반도체와반도체장비", "sector_code": "278"} 또는 {}
        """
        if get_strict_as_of():
            note_strict_exclusion("portal_corp_profile", reason="unversioned_source")
            return {}
        try:
            await asyncio.sleep(2.0)  # 웹 스크래핑 최소 간격
            r = await self._http.get(
                f"https://finance.naver.com/item/coinfo.naver?code={stock_code}",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=10,
            )
            # 업종 링크에서 no 추출
            m = re.search(r'sise_group_detail\.naver\?type=upjong&no=(\d+)', r.text)
            if not m:
                return {}
            sector_code = m.group(1)

            await asyncio.sleep(2.0)
            r2 = await self._http.get(
                f"https://finance.naver.com/sise/sise_group_detail.naver?type=upjong&no={sector_code}",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=10,
            )
            # title: "반도체와반도체장비 : Npay 증권"
            m2 = re.search(r'<title>([^:]+)\s*:', r2.text)
            sector_name = m2.group(1).strip() if m2 else ""
            return {"sector_name": sector_name, "sector_code": sector_code}
        except Exception:
            return {}

    # ── 기업 기본정보 ──

    async def get_company_info(self, corp_code: str) -> dict:
        """기업 기본정보 (company.json) — 대표이사, 결산월 등

        Returns:
            {"corp_name": ..., "ceo_nm": ..., "fiscal_month": ..., ...}
        """
        # 261021: 회사 개황은 하루에도 거의 안 바뀌는데 도구 호출마다 새로 받았다(배수·재무·주총 …이 각자 부름). 프로세스 메모리에
        #   1시간 둔다 — 키마다 따로 두면 키 수만큼 곱해지므로 **프로세스 전역 하나**(문서 캐시와 같은 이유). 개수 상한이 있고,
        #   기준일이 걸린 호출(엄격 모드는 신원 칸만 남기는 거름이 있다)은 건드리지 않으며, 오류는 두지 않는다.
        if get_as_of() or get_strict_as_of():
            return await self._request("company.json", {"corp_code": corp_code})
        now = time.monotonic()
        hit = _COMPANY_INFO_CACHE.get(corp_code)
        if hit is not None and hit[0] > now:
            _COMPANY_INFO_CACHE.move_to_end(corp_code)
            return copy.deepcopy(hit[1])
        info = await self._request("company.json", {"corp_code": corp_code})
        if isinstance(info, dict) and info.get("status") == "000":
            _COMPANY_INFO_CACHE[corp_code] = (now + _COMPANY_INFO_TTL_SEC, copy.deepcopy(info))
            _COMPANY_INFO_CACHE.move_to_end(corp_code)
            while len(_COMPANY_INFO_CACHE) > _COMPANY_INFO_CACHE_MAX:
                _COMPANY_INFO_CACHE.popitem(last=False)
        return info

    # ── 공시 검색 ──

    async def search_filings(
        self,
        bgn_de: str,
        end_de: str,
        pblntf_ty: str = "",
        pblntf_detail_ty: str = "",
        corp_code: str = "",
        corp_name: str = "",
        corp_cls: str = "",
        page_no: int = 1,
        page_count: int = 100,
        last_reprt_at: str = "",
    ) -> dict:
        """공시 검색 (list.json)

        Args:
            bgn_de: 검색 시작일 (YYYYMMDD)
            end_de: 검색 종료일 (YYYYMMDD)
            pblntf_ty: 공시유형 (A=정기, B=주요사항, E=기타공시 등)
            pblntf_detail_ty: 상세 공시유형 (I001=주요경영사항 등). 지정 시
                서버단에서 detail로 좁혀 page 수를 줄인다 (pblntf_ty보다 좁음).
            corp_code: DART 기업코드 (8자리)
            corp_name: 회사명 (부분 매치)
            corp_cls: 법인구분 (Y=유가, K=코스닥, N=코넥스, E=기타)
            page_no: 페이지 번호
            page_count: 페이지당 건수 (최대 100)
            last_reprt_at: "Y" 시 정정공시 자동 정리 (최종본만 반환).
                "" 또는 "N"이면 원본 + 정정 모두 반환 (default).

        Returns:
            {"list": [...], "total_count": ..., ...}
        """
        # ── as_of 게이트 (260828) ──
        # list.json 은 이 서버의 **모든** 공시 목록 조회가 지나는 유일한 통로다. 기준일이
        # 걸려 있으면 여기서 종료일을 잘라, 어느 upstream 이 무엇을 부르든 기준일 이후 접수분은
        # 애초에 손에 들어오지 않게 한다. 서비스마다 인자를 심으면 한 곳만 빠뜨려도 구멍이 나고
        # 그 구멍은 조용하다. 게이트가 꺼져 있으면(기본값) 아무 일도 하지 않는다.
        end_de = clamp_end_de(end_de)
        if get_strict_as_of():
            # The API's current final filing may supersede a pre-cutoff original.
            # Keep the chain and let bounded, date-filtered source selection choose.
            last_reprt_at = "N"
        if window_is_empty(bgn_de, end_de):
            # 조회 구간 전체가 기준일 이후 — 그 시점엔 볼 것이 없었다는 뜻이다.
            # DART 가 빈 구간에 주는 것과 같은 「데이터 없음」으로 돌려준다(전 호출부가 처리 중).
            raise DartClientError(
                "013", f"조회된 데이터가 없습니다 (기준일 {get_as_of()} 이후 구간은 보지 않습니다)")

        # 캐싱: corp_code 있고 page_no==1, page_count==100일 때만
        _cacheable = bool(corp_code) and not corp_name and not corp_cls and page_no == 1 and page_count == 100
        if _cacheable:
            _cache_key = f"{corp_code}|{bgn_de}|{end_de}|{pblntf_ty}|{pblntf_detail_ty}|{last_reprt_at}"
            _hit = self._search_cache.get(_cache_key)
            if _hit is not None:
                _val, _exp = _hit
                if _exp is None or time.time() < _exp:
                    return _as_of_filter_rows("list.json", _val) if get_strict_as_of() else _val
                self._search_cache.pop(_cache_key, None)

        params = {
            "bgn_de": bgn_de,
            "end_de": end_de,
            "page_no": str(page_no),
            "page_count": str(page_count),
        }
        if pblntf_ty:
            params["pblntf_ty"] = pblntf_ty
        if pblntf_detail_ty:
            params["pblntf_detail_ty"] = pblntf_detail_ty
        if corp_code:
            params["corp_code"] = corp_code
        if corp_name:
            params["corp_name"] = corp_name
        if corp_cls:
            params["corp_cls"] = corp_cls
        if last_reprt_at in ("Y", "N"):
            params["last_reprt_at"] = last_reprt_at

        result = await self._request("list.json", params)

        if _cacheable and not get_strict_as_of():
            if len(self._search_cache) >= self._MAX_SEARCH_CACHE:
                self._search_cache.pop(next(iter(self._search_cache)))
            # 종료일이 오늘(KST) 이후면 그 구간엔 아직 접수될 공시가 남아 있다 — 짧게만 산다.
            _live = end_de >= today_kst().strftime("%Y%m%d")
            self._search_cache[_cache_key] = (
                result, (time.time() + _SEARCH_CACHE_LIVE_TTL_SEC) if _live else None)

        return _as_of_filter_rows("list.json", result) if get_strict_as_of() else result

    async def search_filings_by_ticker(
        self,
        ticker: str,
        bgn_de: str,
        end_de: str,
        pblntf_ty: str = "",
        page_no: int = 1,
        page_count: int = 100,
    ) -> dict:
        """종목코드 또는 회사명으로 공시 검색 (편의 메서드)

        Args:
            ticker: 종목코드 (예: "033780") 또는 회사명 (예: "KT&G")
            bgn_de: 검색 시작일 (YYYYMMDD)
            end_de: 검색 종료일 (YYYYMMDD)
            pblntf_ty: 공시유형

        Returns:
            {"list": [...], "total_count": ..., "corp_info": {...}, ...}
        """
        corp = await self.lookup_corp_code(ticker)
        if not corp:
            raise DartClientError("404", f"'{ticker}'에 해당하는 기업을 찾을 수 없습니다.")

        result = await self.search_filings(
            bgn_de=bgn_de,
            end_de=end_de,
            pblntf_ty=pblntf_ty,
            corp_code=corp["corp_code"],
            page_no=page_no,
            page_count=page_count,
        )
        result["corp_info"] = corp
        return result

    # ── 공시 본문 ──

    async def get_document(self, rcept_no: str) -> dict:
        """공시 본문 텍스트 가져오기

        document.xml API로 ZIP 다운로드 → XML 추출 → 텍스트 변환
        이미지 파일명은 본문에서 제거하고 별도 목록으로 반환.

        Args:
            rcept_no: 접수번호

        Returns:
            {"text": 본문 텍스트, "images": [이미지 파일명 목록]}
        """
        _require_strict_receipt(rcept_no, "document.xml")
        data = await self._request_binary("document.xml", {"rcept_no": rcept_no})
        return await asyncio.to_thread(self._render_document, data, rcept_no)

    def _render_document(self, data: bytes, rcept_no: str) -> dict:
        text_html = _main_document_xml(data, rcept_no)
        images = list(dict.fromkeys(m.group() for m in _DOCUMENT_IMAGE_PATH.finditer(text_html)))
        text = self._html_to_text(text_html, images=images)
        return {"text": text, "html": text_html, "images": images}

    async def read_document_xml(self, rcept_no: str, reader):
        """Read selected evidence under the normal document gate, without building a full text copy."""
        _require_strict_receipt(rcept_no, "document.xml")
        async with self.doc_gate_slot():
            doc = self._doc_cache.get(_doc_key(rcept_no))
            if doc is None:
                doc = await asyncio.to_thread(self._load_from_disk, rcept_no)
            if doc and doc.get("html"):
                return await asyncio.to_thread(reader, doc["html"])
            data = await self._request_binary("document.xml", {"rcept_no": rcept_no})
            return await asyncio.to_thread(lambda: reader(_main_document_xml(data, rcept_no)))

    def _html_to_text(self, html: str, images: list[str] | None = None) -> str:
        """HTML/XML을 파서 친화적인 평문으로 정규화 (모듈 함수 html_to_text 위임)."""
        return html_to_text(html, images=images)

    # ── Rate Limiting ──

    def _loop_locks(self) -> tuple["asyncio.Lock", "asyncio.Lock"]:
        """현재 루프에 묶인 (api, web) 락. 루프가 바뀌었으면 새로 잡는다.

        검사-후-설정 사이에 `await` 가 없으므로 단일 루프에서는 원자적이다 —
        두 코루틴이 각각 락을 만들어 서로 다른 락을 잡는 일은 생기지 않는다.
        """
        loop = asyncio.get_running_loop()
        if self._lock_loop is not loop or self._api_rate_lock is None:
            self._api_rate_lock = asyncio.Lock()
            self._lock_loop = loop
        # 웹 락은 **프로세스 시계**의 것 — API 는 키마다 한도라 인스턴스 락, 웹은 IP 한도라 프로세스 락.
        return self._api_rate_lock, _web_clock.lock()

    @property
    def _last_web_request(self) -> float:
        return _web_clock.last

    @_last_web_request.setter
    def _last_web_request(self, value: float) -> None:
        _web_clock.last = value

    async def _throttle_api(self):
        """API 요청 분당 한도 hard guard (rolling window 60s).

        DART OpenAPI 분당 1000회 초과 시 그 키가 막힌다(실측 2~3시간). 실제 cap을 _API_RATE_LIMIT_PER_MINUTE
        (default 900)로 두어 10% buffer + batch 동시 호출 race 모두 cover.

        구조:
        1. 60s 윈도우 안의 timestamps deque 유지
        2. 윈도우 가득 차면 oldest 만료까지 sleep (하나 expire 후 진행)
        3. 그 외엔 _MIN_INTERVAL_API (race 방지) 만 강제
        """
        api_lock, _ = self._loop_locks()
        async with api_lock:
            now = time.monotonic()
            # purge timestamps older than 60s
            while self._api_call_timestamps and now - self._api_call_timestamps[0] > 60:
                self._api_call_timestamps.popleft()
            # rate window 가득 — oldest expire까지 wait
            if len(self._api_call_timestamps) >= _API_RATE_LIMIT_PER_MINUTE:
                wait = 60 - (now - self._api_call_timestamps[0]) + 0.05
                if wait > 0:
                    logger.warning(
                        f"[DART API] rate limit window full ({_API_RATE_LIMIT_PER_MINUTE}/min) — wait {wait:.1f}s"
                    )
                    await asyncio.sleep(wait)
                    now = time.monotonic()
                    while self._api_call_timestamps and now - self._api_call_timestamps[0] > 60:
                        self._api_call_timestamps.popleft()
            # 최소 간격 (race 방지)
            elapsed = now - self._last_api_request
            if elapsed < _MIN_INTERVAL_API:
                await asyncio.sleep(_MIN_INTERVAL_API - elapsed)
                now = time.monotonic()
            self._api_call_timestamps.append(now)
            self._last_api_request = now

    async def _throttle_scrape(self, counter: str):
        """DART 웹·KIND·독립 수집기가 같은 프로세스 제한기를 공유한다."""
        await throttle_web_request(counter)

    async def _throttle_web(self):
        """DART 웹 원문 viewer 용 — 간격은 `_throttle_scrape` 가 하나로 관리한다."""
        await self._throttle_scrape("fetch_viewer")

    # ── DART 웹 스크래핑 (viewer HTML 폴백용) ──
    # NOTE: _fetch_dcm_no (PDF 다운로드용 dcm_no 추출)는 2026-07-12 폐기 —
    #       get_document_pdf와 함께 open-proxy-ai로 이관.

    async def _fetch_viewer_main_html(self, rcept_no: str) -> str:
        """DART 메인 viewer 페이지 HTML을 가져온다."""
        _require_strict_receipt(rcept_no, "viewer_main")
        _require_strict_versioned_source("viewer_main")
        await self._throttle_web()
        url = f"{DART_WEB_BASE_URL}/dsaf001/main.do?rcpNo={rcept_no}"

        response = await self._http.get(
            url,
            timeout=30,
            headers={
                "User-Agent": "OpenProxyMCP/1.0 (research; +https://github.com/MarcoYou/open-proxy-mcp)",
            },
        )
        _check_web_response(response, "viewer_main")
        response.raise_for_status()
        return response.text

    def _extract_viewer_nodes(self, main_html: str) -> list[dict]:
        """main.do의 목차 treeData 정의에서 viewer section 메타를 추출한다."""
        blocks = re.findall(
            r"var\s+node1\s*=\s*\{\};(.*?)treeData\.push\(node1\);",
            main_html,
            re.S,
        )
        nodes: list[dict] = []
        for block in blocks:
            values = {}
            for field in ("text", "rcpNo", "dcmNo", "eleId", "offset", "length", "dtd", "tocNo"):
                match = re.search(rf"\['{field}'\]\s*=\s*\"([^\"]*)\"", block)
                if match:
                    values[field] = match.group(1)
            if {"text", "rcpNo", "dcmNo", "eleId", "offset", "length", "dtd"} <= values.keys():
                nodes.append(values)
        return nodes

    async def _fetch_viewer_section_html(self, node: dict[str, str]) -> str:
        """report/viewer.do로 개별 section HTML을 가져온다."""
        _require_strict_receipt(node.get("rcpNo", ""), "viewer_section")
        _require_strict_versioned_source("viewer_section")
        await self._throttle_web()
        params = {
            "rcpNo": node["rcpNo"],
            "dcmNo": node["dcmNo"],
            "eleId": node["eleId"],
            "offset": node["offset"],
            "length": node["length"],
            "dtd": node["dtd"],
        }
        response = await self._http.get(
            f"{DART_WEB_BASE_URL}/report/viewer.do",
            params=params,
            timeout=30,
            headers={
                "User-Agent": "OpenProxyMCP/1.0 (research; +https://github.com/MarcoYou/open-proxy-mcp)",
            },
        )
        _check_web_response(response, "viewer_section")
        response.raise_for_status()
        return response.text

    async def get_viewer_document(
        self,
        rcept_no: str,
        section_keywords: list[str] | None = None,
    ) -> dict:
        """DART viewer HTML 크롤링 기반 본문.

        API/XML 구조가 깨졌을 때만 2차 경로로 사용한다.
        """
        _require_strict_receipt(rcept_no, "viewer_document")
        # The existing aggregate cache omits each node's receipt/version. It
        # cannot establish that an old main page contains only old sections.
        _require_strict_versioned_source("viewer_document")
        keywords = tuple(section_keywords or [])
        cache_key = _viewer_key(rcept_no, keywords)
        cached = self._doc_cache.get(cache_key)
        if cached is not None:
            return cached

        main_html = await self._fetch_viewer_main_html(rcept_no)
        nodes = self._extract_viewer_nodes(main_html)
        if not nodes:
            raise DartClientError("NO_VIEWER_NODES", f"DART viewer 목차를 찾지 못했습니다. (rcept_no={rcept_no})")

        selected_nodes = nodes
        if keywords:
            lowered = [keyword.lower() for keyword in keywords]
            selected_nodes = [
                node for node in nodes
                if any(keyword in node.get("text", "").lower() for keyword in lowered)
            ] or nodes

        parts = []
        for node in selected_nodes:
            try:
                parts.append(await self._fetch_viewer_section_html(node))
            except Exception as exc:
                logger.warning(
                    f"[DART 웹] viewer section 조회 실패: rcept_no={rcept_no} "
                    f"eleId={node.get('eleId')} text={node.get('text')} err={exc}"
                )
        if not parts:
            raise DartClientError("NO_VIEWER_BODY", f"DART viewer 본문을 가져오지 못했습니다. (rcept_no={rcept_no})")

        html = "\n".join(parts)
        payload = {
            "text": self._html_to_text(html),
            "html": html,
            "nodes": [
                {
                    "text": node.get("text", ""),
                    "eleId": node.get("eleId", ""),
                    "tocNo": node.get("tocNo", ""),
                }
                for node in selected_nodes
            ],
            "source": "viewer_html",
        }
        self._doc_cache.put(cache_key, payload)
        return payload

    # NOTE: get_document_pdf (공시 본문 PDF 다운로드)는 2026-07-12 폐기.
    # OPM은 XML 단독 경로(get_document/get_document_cached)만 유지한다.
    # PDF 다운로드는 고급 프로덕트 open-proxy-ai(pipeline/pdf_download.py)로 이관했다.

    # ── Ownership API (DS002 정기보고서) ──

    async def get_major_shareholders(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """최대주주 현황 (hyslrSttus) — 최대주주+특수관계인 지분

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("hyslrSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_major_shareholder_changes(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """최대주주 변동현황 (hyslrChgSttus)

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("hyslrChgSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_minority_shareholders(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """소액주주 현황 (mrhlSttus)

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("mrhlSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_stock_total(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """주식의 총수 현황 (stockTotqySttus) — 발행총수, 자기주식수, 유통주식수

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("stockTotqySttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_share_change_status(self, corp_code: str, bsns_year: str,
                                      reprt_code: str = "11011") -> dict:
        """증자(감자) 현황 (irdsSttus) — 주식수가 **왜** 변했는지.

        `stockTotqySttus`(총수 스냅샷)는 「얼마인가」만 답한다. 이쪽은 유상·무상·주식배당·전환
        같은 **변동 사유**를 시계열로 준다 — 그리고 `dilutive_issuance` 의 24개월 창 **밖 과거**까지
        덮는다(정기보고서 한 표라 1콜).

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("irdsSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_capital_use_public(self, corp_code: str, bsns_year: str,
                                     reprt_code: str = "11011") -> dict:
        """공모자금의 사용내역 (pssrpCptalUseDtls).

        조달 **계획**은 `piicDecsn` 의 `fdpp_*` 로 이미 본다. 이쪽은 그 계획 대비 **실제 사용**이다.
        둘을 자동으로 대조하지 않는다 — 항목명이 자유서술이라 결정론적 매칭은 오답을 만든다.
        두 표를 나란히 주고 판단은 읽는 쪽이 한다.
        """
        return await self._request("pssrpCptalUseDtls.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_capital_use_private(self, corp_code: str, bsns_year: str,
                                      reprt_code: str = "11011") -> dict:
        """사모자금의 사용내역 (prvsrpCptalUseDtls). 공모와 같은 계약."""
        return await self._request("prvsrpCptalUseDtls.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_treasury_stock(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """자기주식 취득 및 처분 현황 (tesstkAcqsDspsSttus) — 기초/취득/처분/소각/기말

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("tesstkAcqsDspsSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    # ── Director/board API (DS002 정기보고서 임원·보수 정형) ──

    async def get_executive_status(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """임원 현황 (exctvSttus) — 성명·직위·등기/미등기·상근/비상근·담당업무·재직기간·임기만료일

        연도간 명단 diff로 신규선임/사퇴(중도이탈) 감지에 쓴다(스냅샷이라 사유는 별도 수시공시).

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("exctvSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_director_pay_limit(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """이사·감사 전체의 보수현황 - 주주총회 승인금액 (drctrAdtAllMendngSttusGmtsckConfmAmount)

        인원수(nmpr) + 주총 승인 보수총액(gmtsck_confm_amount = 한도). 새 주총 결의 없는 해엔
        공백("-")일 수 있어 최근 유효값 lookback 필요.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("drctrAdtAllMendngSttusGmtsckConfmAmount.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_director_pay_actual(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """이사·감사 전체의 보수현황 - 유형별 지급금액 (drctrAdtAllMendngSttusMendngPymntamtTyCl)

        유형별(등기이사(사외·감사위 제외)/사외이사/감사위원 등) 인원(nmpr)·지급총액(pymnt_totamt)·
        1인평균 보수액(psn1_avrg_pymntamt)이 이미 계산되어 제공됨. 소진율 분자.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("drctrAdtAllMendngSttusMendngPymntamtTyCl.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_individual_pay(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """이사·감사 개인별 보수현황 (hmvAuditIndvdlBySttus) — 5억원 이상 법정공개 대상만

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("hmvAuditIndvdlBySttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_unregistered_pay(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """미등기임원 보수현황 (unrstExctvMendngSttus) — se·인원(nmpr)·연급여총액·1인평균(jan_salary_am)

        등기이사 보수(get_director_pay_actual)와 합치면 경영진 전체 보수 그림. 미등기 집행임원은
        주총 승인한도 밖(등기 안 됨)이라 별개 지표.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("unrstExctvMendngSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_outside_director_changes(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """사외이사 및 그 변동현황 (outcmpnyDrctrNdChangeSttus) — 이사총수·사외이사총수·
        선임/해임/중도퇴임 인원(집계, 개별 성명은 없음).

        director_board의 roster scope(exctvSttus 연도간 diff, 이름 기반 추론)와 독립적인
        DART 공식 집계값 — diff 결과의 교차검증(sanity check)에 쓴다.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("outcmpnyDrctrNdChangeSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_employee_status(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """직원 현황 (empSttus) — 사업부문·성별 행별 인원(정규/계약)·1인평균급여·연급여총액

        이사 인당보수 ÷ 직원 평균급여 = 경영진-직원 보수 격차 배수(스튜어드십 신호) 계산에 쓴다.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request("empSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    # ── Ownership API (DS004 수시보고) ──

    async def get_block_holders(self, corp_code: str) -> dict:
        """5% 대량보유 상황보고 (majorstock) — 전체 이력 반환, 날짜 필터 없음

        Args:
            corp_code: DART 기업코드 (8자리)
        """
        return await self._request("majorstock.json", {
            "corp_code": corp_code,
        })

    async def get_executive_holdings(self, corp_code: str) -> dict:
        """임원/주요주주 소유보고 (elestock) — 전체 이력 반환, 대량 데이터 주의

        Args:
            corp_code: DART 기업코드 (8자리)
        """
        return await self._request("elestock.json", {
            "corp_code": corp_code,
        })

    # ── Ownership API (DS005 주요사항보고서) ──

    async def get_treasury_acquisition(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """자기주식 취득 결정 (tsstkAqDecsn)

        Args:
            corp_code: DART 기업코드 (8자리)
            bgn_de: 검색 시작일 (YYYYMMDD)
            end_de: 검색 종료일 (YYYYMMDD)
        """
        return await self._request("tsstkAqDecsn.json", {
            "corp_code": corp_code,
            "bgn_de": bgn_de,
            "end_de": end_de,
        })

    async def get_treasury_disposal(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """자기주식 처분 결정 (tsstkDpDecsn)

        Args:
            corp_code: DART 기업코드 (8자리)
            bgn_de: 검색 시작일 (YYYYMMDD)
            end_de: 검색 종료일 (YYYYMMDD)
        """
        return await self._request("tsstkDpDecsn.json", {
            "corp_code": corp_code,
            "bgn_de": bgn_de,
            "end_de": end_de,
        })

    async def get_treasury_trust_contract(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """자기주식취득 신탁계약 체결 결정 (tsstkAqTrctrCnsDecsn)

        Args:
            corp_code: DART 기업코드 (8자리)
            bgn_de: 검색 시작일 (YYYYMMDD)
            end_de: 검색 종료일 (YYYYMMDD)
        """
        return await self._request("tsstkAqTrctrCnsDecsn.json", {
            "corp_code": corp_code,
            "bgn_de": bgn_de,
            "end_de": end_de,
        })

    async def get_treasury_trust_termination(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """자기주식취득 신탁계약 해지 결정 (tsstkAqTrctrCcDecsn)

        Args:
            corp_code: DART 기업코드 (8자리)
            bgn_de: 검색 시작일 (YYYYMMDD)
            end_de: 검색 종료일 (YYYYMMDD)
        """
        return await self._request("tsstkAqTrctrCcDecsn.json", {
            "corp_code": corp_code,
            "bgn_de": bgn_de,
            "end_de": end_de,
        })

    # ── Corporate Restructuring API (DS005 주요사항보고서) ──

    async def get_merger_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """회사합병결정 (cmpMgDecsn) — 합병비율, 상대방, 신주, 외부평가, 매수청구권."""
        return await self._request("cmpMgDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    async def get_division_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """회사분할결정 (cmpDvDecsn) — 분할방법, 분할비율, 신설/존속회사, 재상장 여부."""
        return await self._request("cmpDvDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    async def get_division_merger_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """회사분할합병결정 (cmpDvmgDecsn) — 분할 후 합병 동시 결정."""
        return await self._request("cmpDvmgDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    async def get_stock_exchange_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """주식교환·이전 결정 (stkExtrDecsn) — 교환종류, 비율, 대상회사, 일정, 매수청구권."""
        return await self._request("stkExtrDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    # ── Dilutive Issuance API (DS005 주요사항보고서) ──

    async def get_rights_offering_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """유상증자 결정 (piicDecsn) — 발행주식수, 배정방식, 자금조달 목적."""
        return await self._request("piicDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    async def get_convertible_bond_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """전환사채 발행결정 (cvbdIsDecsn) — 전환가, 전환비율, 잠재희석, 만기, 풋옵션."""
        return await self._request("cvbdIsDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    async def get_warrant_bond_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """신주인수권부사채 발행결정 (bdwtIsDecsn) — 행사가, 분리/비분리, 신주 발행 조건."""
        return await self._request("bdwtIsDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    async def get_capital_reduction_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """감자결정 (crDecsn) — 감자비율, 자본금 전/후, 감자 방법·사유, 일정."""
        return await self._request("crDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    async def get_exchangeable_bond_decision(self, corp_code: str, bgn_de: str, end_de: str) -> dict:
        """교환사채권 발행결정 (exbdIsDecsn) — 교환가액, 교환대상(자기주식 등), 교환비율, 만기.

        ⚠️ 정정·철회된 EB는 DART 구조화 응답이 최신본(철회)만 반환하며 교환 조건이
        비어 있을 수 있다. 이 경우 service 레이어가 원본 문서를 파싱해 복원한다.
        """
        return await self._request("exbdIsDecsn.json", {
            "corp_code": corp_code, "bgn_de": bgn_de, "end_de": end_de,
        })

    # ── Dividend API (DS002 정기보고서) ──

    async def get_dividend_info(self, corp_code: str, bsns_year: str, reprt_code: str = "11011") -> dict:
        """배당에 관한 사항 (alotMatter) — 배당금, 배당률, 기준일

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        # 과거 연도(2년 전 이전)는 사업보고서 확정 후 안 변하므로 캐시 대상.
        # 당해/전년은 정정 가능성 있어 캐시 X.
        # 값이 안 변한다고 **무제한**으로 들고 있을 이유는 없다 — 상장 2,700사 × 캐시 대상
        # 연도면 상한이 150MB 대다(260804 OOM 조사). 바이트 예산 LRU + TTL 로 문서 캐시와
        # 같은 규율을 적용한다. evict 돼도 다음 조회 때 alotMatter 1콜이면 복구된다.
        from datetime import date as _date
        cacheable = reprt_code == "11011" and bsns_year.isdigit() and int(bsns_year) <= today_kst().year - 2
        cache_key = f"{corp_code}|{bsns_year}|{reprt_code}"
        if cacheable:
            cached = self._dividend_cache.get(cache_key)
            if cached is not None:
                return _as_of_filter_rows("alotMatter.json", cached) if get_strict_as_of() else cached
        result = await self._request("alotMatter.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })
        if cacheable and not get_strict_as_of():
            self._dividend_cache.put(cache_key, result)
        return _as_of_filter_rows("alotMatter.json", result) if get_strict_as_of() else result

    # ── 재무제표 / 주요지표 / 감사의견 (DS003) ──

    async def get_fnltt_singl_acnt(
        self,
        corp_code: str,
        bsns_year: str,
        reprt_code: str = "11011",
        fs_div: str = "CFS",
    ) -> dict:
        """단일회사 주요계정 (fnlttSinglAcnt) — 재무상태표 + 손익계산서 핵심.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
            fs_div: CFS(연결, 한국 표준 default) / OFS(별도)
        """
        return await self._request("fnlttSinglAcnt.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
            "fs_div": fs_div,
        })

    async def get_fnltt_singl_indx(
        self,
        corp_code: str,
        bsns_year: str,
        reprt_code: str = "11011",
        idx_cl_code: str = "M210000",
    ) -> dict:
        """단일회사 주요 재무지표 (fnlttSinglIndx) — DART 산출 ROE/ROA/부채비율 등.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
            idx_cl_code: 지표분류 — M210000(수익성), M220000(안정성), M230000(성장성), M240000(활동성)
        """
        return await self._request("fnlttSinglIndx.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
            "idx_cl_code": idx_cl_code,
        })

    async def get_fnltt_singl_acnt_all(
        self,
        corp_code: str,
        bsns_year: str,
        reprt_code: str = "11011",
        fs_div: str = "CFS",
    ) -> dict:
        """단일회사 전체 재무제표 (fnlttSinglAcntAll) — 현금흐름표 + 자본변동표 포함.

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
            fs_div: CFS(연결, default) / OFS(별도)
        """
        return await self._request("fnlttSinglAcntAll.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
            "fs_div": fs_div,
        })

    async def get_fnltt_xbrl(self, rcept_no: str, reprt_code: str = "11011") -> bytes:
        """재무제표 원본 파일(fnlttXbrl) — 그 보고서의 XBRL 인스턴스·스키마·링크베이스 ZIP 바이트.

        261018: 분기 재무 수집(`scripts/market_fund_quarterly.py`)이 전체 재무제표(fnlttSinglAcntAll) 응답에서 지배 순이익·자본을
        찾지 못한 보고서만 이걸로 다시 본다(재무상태표가 빠진 응답 등). 서버 도구는 쓰지 않는다.

        Args:
            rcept_no: 접수번호(14자리)
            reprt_code: 11011(사업), 11012(반기), 11013(1분기), 11014(3분기)
        """
        return await self._request_binary("fnlttXbrl.xml", {"rcept_no": rcept_no, "reprt_code": reprt_code})

    async def get_other_corp_investment(
        self,
        corp_code: str,
        bsns_year: str,
        reprt_code: str = "11011",
    ) -> dict:
        """타법인 출자현황 (otrCprInvstmntSttus) — 사업보고서 XII.상세표. 표준화 구조화 표.

        지분증권 보유의 **표준 소스**(재무주석 명세보다 깨끗). 컬럼:
          inv_prm(법인명) · frst_acqs_amount(최초취득금액=원가) · trmend_blce_acntbk_amount(기말장부가액)
          · trmend_blce_qota_rt(기말지분율) · incrs_dcrs_evl_lstmn(평가손익)
          · recent_bsns_year_fnnr_sttus_tot_assets(피투자사 총자산). 상장=장부가액≈공정가치.
        자산저평가 지분증권 트랙의 원가 vs 시가 gap을 파싱 없이 확보. 필드 상세는 opendart 공식 가이드.
        """
        return await self._request("otrCprInvstmntSttus.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    async def get_audit_opinion(
        self,
        corp_code: str,
        bsns_year: str,
        reprt_code: str = "11011",
    ) -> dict:
        """회계감사인 + 감사의견 (accnutAdtorNmNdAdtOpinion) — 감사인/의견/강조사항/KAM.

        사업보고서 기준만 의미 있음 (반기/분기는 감사 없음).

        Args:
            corp_code: DART 기업코드 (8자리)
            bsns_year: 사업연도 (예: "2024")
            reprt_code: 11011(사업)이 표준. 반기/분기는 감사의견 없음.
        """
        return await self._request("accnutAdtorNmNdAdtOpinion.json", {
            "corp_code": corp_code,
            "bsns_year": bsns_year,
            "reprt_code": reprt_code,
        })

    # ── 주가 시세 조회 (포털 시세 → KRX fallback) ──

    async def get_stock_price(self, stock_code: str, base_date: str) -> dict | None:
        """특정 종목의 일별 시세 (종가). 포털 시세 우선, KRX Open API fallback.

        Args:
            stock_code: 종목코드 6자리 (예: "005930")
            base_date: 기준일 YYYYMMDD (예: "20260404")

        Returns:
            {"closing_price": int, "base_date": str, "source": str}
            또는 None (데이터 없음)
        """
        if get_strict_as_of():
            normalized_day = publication_day(base_date)
            if normalized_day is None or normalized_day > get_as_of():
                note_strict_exclusion("stock_price", reason="publication_invalid" if normalized_day is None else "after_cutoff")
                return None
            base_date = normalized_day
        # 1차: KRX Open API (공식)
        result = await self._krx_stock_price(stock_code, base_date)
        if result:
            return result

        # 2차: 포털 시세 (fallback)
        result = await self._portal_stock_price(stock_code, base_date)
        if result:
            return result

        return None

    async def _portal_stock_price(self, stock_code: str, base_date: str) -> dict | None:
        """포털 시세 API — 일별 종가"""
        if get_strict_as_of():
            # This adapter does not establish an as-published adjustment vintage.
            note_strict_exclusion("portal_stock_price", reason="unversioned_source")
            return None
        try:
            await self._throttle_api()
            url = "https://api.finance.naver.com/siseJson.naver"
            params = {
                "symbol": stock_code,
                "requestType": "1",
                "startTime": base_date,
                "endTime": base_date,
                "timeframe": "day",
            }
            resp = await self._http.get(url, params=params, timeout=15,
                                   headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                return None

            # 응답 파싱: [["날짜","시가","고가","저가","종가","거래량","외국인소진율"],\n["20251230",119100,121200,118700,119900,...]]
            import re as _re
            rows = _re.findall(r'\["(\d{8})",\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)', resp.text)
            if rows:
                date_str, open_p, high, low, close = rows[0]
                return {
                    "closing_price": int(close),
                    "base_date": date_str,
                    "source": "portal",
                }

            # 해당 날짜 데이터 없으면 (비거래일) — 범위 넓혀서 직전 거래일
            start = str(int(base_date) - 7)  # 7일 전부터
            params["startTime"] = start
            resp2 = await self._http.get(url, params=params, timeout=15,
                                    headers={"User-Agent": "Mozilla/5.0"})
            rows2 = _re.findall(r'\["(\d{8})",\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+)', resp2.text)
            if rows2:
                # 마지막 행이 가장 최근
                date_str, open_p, high, low, close = rows2[-1]
                return {
                    "closing_price": int(close),
                    "base_date": date_str,
                    "source": "portal",
                }
            return None
        except Exception as e:
            logger.warning(f"[포털 시세] 조회 실패: {e}")
            return None

    async def _krx_stock_price(self, stock_code: str, base_date: str) -> dict | None:
        """KRX Open API — 일별 시세 (서비스 승인 필요). 호출은 `krx_api.fetch_day` 한 곳이다(키·주소·호출 장부·상태 판정).

        종목코드가 **정확히 같은** 행만 받는다(종전에는 코스피만 불렀고 `stock_code in ticker` 부분 일치였다 — 코스닥 종목은 늘 포털로 넘어가고,
        짧은 코드가 다른 종목에 걸릴 수 있었다). 코스피에 있으면 코스닥은 부르지 않는다(1콜), 없으면 코스닥까지(2콜).
        KRX 호출이 실패해도(키·한도·장애) 값을 만들어 내지 않고 None 으로 돌려 포털 시세로 넘어간다 — 이유는 `krx_api` 가 경고로 남긴다."""
        if get_strict_as_of():
            normalized_day = publication_day(base_date)
            if normalized_day is None or normalized_day > get_as_of():
                note_strict_exclusion("krx_stock_price", reason="publication_invalid" if normalized_day is None else "after_cutoff")
                return None
            base_date = normalized_day
        from open_proxy_mcp import krx_api
        if not krx_api.api_key():
            return None
        try:
            day = await krx_api.fetch_day(base_date, ticker=stock_code, http=self._http)
            for item in (*day.kospi, *day.kosdaq):
                if item.get("ISU_CD") != stock_code:
                    continue
                if get_strict_as_of():
                    reported_day = publication_day(item.get("BAS_DD"))
                    if reported_day is None or reported_day > get_as_of() or reported_day != base_date:
                        note_strict_exclusion("krx_stock_price", reason="publication_unknown" if reported_day is None else "publication_date_conflict")
                        continue
                return {
                    "closing_price": int(str(item.get("TDD_CLSPRC", "0")).replace(",", "") or "0"),
                    "base_date": item.get("BAS_DD", base_date),
                    "source": "krx",
                }
            return None
        except Exception as e:
            logger.warning(f"[KRX] 시세 조회 실패: {e}")
            return None

    # ── 뉴스 검색 API ──

    async def news_search(self, query: str, display: int = 100, sort: str = "date") -> list[dict]:
        """뉴스 검색 API

        Args:
            query: 검색어 (예: '"김용관" "삼성전자"')
            display: 결과 수 (최대 100)
            sort: "date" (최신순) 또는 "sim" (정확도순)

        Returns:
            [{"title", "link", "originallink", "description", "pubDate"}, ...]
        """
        if get_strict_as_of():
            # Current snippets are not immutable historical article versions.
            note_strict_exclusion("news_search", reason="unversioned_source")
            return []
        # 260820: 검색 API 제공처가 도메인·경로·헤더를 **셋 다** 바꿨다. 키도 두 종류라 서로
        # 바꿔 끼울 수 없다 — HUB 키는 구 방식에서, 개발자센터 키는 HUB 에서 401 이다(실측).
        # 260926: 종전엔 개발자센터 키 이름을 읽어 HUB 로 보내서 **늘 401 → 조용히 []** 였다.
        # 그래서 키 짝마다 주소·헤더를 묶어 둔다. HUB 우선, 개발자센터는 2027-06-30 까지만.
        # 응답 items 필드(title·originallink·link·description·pubDate)는 둘이 같아 파서는 유지.
        hub_id = os.getenv("NAVER_API_HUB_CLIENT_ID")
        hub_secret = os.getenv("NAVER_API_HUB_CLIENT_SECRET")
        dev_id = os.getenv("NAVER_SEARCH_API_CLIENT_ID")
        dev_secret = os.getenv("NAVER_SEARCH_API_CLIENT_SECRET")
        if hub_id and hub_secret:
            url = "https://naverapihub.apigw.ntruss.com/search/v1/news"
            headers = {"X-NCP-APIGW-API-KEY-ID": hub_id, "X-NCP-APIGW-API-KEY": hub_secret}
        elif dev_id and dev_secret:
            url = "https://openapi.naver.com/v1/search/news.json"
            headers = {"X-Naver-Client-Id": dev_id, "X-Naver-Client-Secret": dev_secret}
        else:
            logger.warning("[뉴스 검색] API 키가 설정되지 않았습니다")
            return []

        await self._throttle_api()
        params = {"query": query, "display": display, "sort": sort}

        try:
            resp = await self._http.get(url, params=params, headers=headers, timeout=15)
            if resp.status_code != 200:
                logger.warning(f"[뉴스 검색] HTTP {resp.status_code}: {resp.text[:200]}")
                return []
            data = resp.json()
            return data.get("items", [])
        except Exception as e:
            logger.warning(f"[뉴스 검색] 실패: {e}")
            return []

    # ── KRX KIND 크롤링 ──

    async def _throttle_kind(self):
        """KIND 용 — DART 웹과 **같은 규칙·같은 시계**를 쓴다(260810 통일).
        종전엔 여기만 1~3초 랜덤이라 DART 웹의 고정 2초와 갈려 있었다."""
        await self._throttle_scrape("fetch_kind")

    async def kind_fetch_document(self, acptno: str) -> str:
        """KIND에서 공시 본문 HTML 가져오기 (3단계 iframe 크롤링)

        1. 메인 페이지에서 docNo 추출
        2. searchContents에서 본문 URL 추출
        3. 본문 HTML 다운로드

        Args:
            acptno: 접수번호 (예: "20260130000495")

        Returns:
            본문 HTML 텍스트
        """
        # The dynamic viewer picks a current default docNo. Strict callers use
        # the separately date-gated fixed external HTML source adapter instead.
        _require_strict_versioned_source("kind_document")
        kind_base = "https://kind.krx.co.kr"
        headers = {
            "User-Agent": "OpenProxyMCP/1.0 (research; +https://github.com/MarcoYou/open-proxy-mcp)",
        }

        # Step 1: 메인 페이지 → docNo 추출
        await self._throttle_kind()
        url1 = f"{kind_base}/common/disclsviewer.do"
        resp1 = await self._http.get(url1, params={
            "method": "search", "acptno": acptno,
        }, timeout=30, headers=headers)
        _check_web_response(resp1, "kind_doc_1")
        resp1.raise_for_status()

        # <select id="mainDoc"> 안의 <option value="docNo|Y">
        m = re.search(r"<option[^>]+value=['\"](\d+)\|?[^'\"]*['\"]", resp1.text)
        if not m:
            raise DartClientError("KIND_NO_DOC", f"KIND에서 docNo를 찾을 수 없습니다 (acptno={acptno})")
        doc_no = m.group(1)

        # Step 2: searchContents → 본문 URL 추출
        await self._throttle_kind()
        resp2 = await self._http.get(url1, params={
            "method": "searchContents", "docNo": doc_no,
        }, timeout=30, headers=headers)
        _check_web_response(resp2, "kind_doc_2")
        resp2.raise_for_status()

        # setPath('목차URL', '본문URL') — 두 번째 인자가 본문 (목차가 빈 문자열일 수 있음)
        m2 = re.search(r"setPath\s*\(\s*'([^']*)'\s*,\s*'([^']+)'", resp2.text)
        if not m2:
            raise DartClientError("KIND_NO_PATH", f"KIND에서 본문 URL을 찾을 수 없습니다 (docNo={doc_no})")
        body_path = m2.group(2)

        # Step 3: 본문 HTML 다운로드
        await self._throttle_kind()
        body_url = f"{kind_base}{body_path}" if body_path.startswith("/") else body_path
        resp3 = await self._http.get(body_url, timeout=30, headers=headers)
        _check_web_response(resp3, "kind_doc_3")
        resp3.raise_for_status()

        logger.info(f"[KIND] 본문 다운로드 완료: {len(resp3.text):,} chars (acptno={acptno})")
        return resp3.text

    @staticmethod
    def _kind_strip_html(fragment: str) -> str:
        text = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        text = unescape(text)
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    def _parse_kind_disclosure_rows(self, html: str) -> list[dict]:
        rows: list[dict] = []
        for match in re.finditer(r"<tr[^>]*>(.*?)</tr>", html, re.IGNORECASE | re.DOTALL):
            row_html = match.group(1)
            acptno_match = re.search(
                r"openDisclsViewer\('(\d+)'\s*,\s*''\)",
                row_html,
                re.IGNORECASE,
            )
            if not acptno_match:
                continue
            acptno = acptno_match.group(1)
            td_matches = re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.IGNORECASE | re.DOTALL)
            cells = [self._kind_strip_html(cell) for cell in td_matches]
            if len(cells) < 5:
                continue
            company_match = re.search(
                r"id=['\"]companysum['\"][^>]*title=['\"]([^'\"]+)['\"]",
                row_html,
                re.IGNORECASE,
            )
            report_match = re.search(
                r"openDisclsViewer\('\d+'\s*,\s*''\)[^>]*title=['\"]([^'\"]+)['\"]",
                row_html,
                re.IGNORECASE,
            )
            company_name = company_match.group(1).strip() if company_match else cells[2]
            report_name = report_match.group(1).strip() if report_match else cells[3]
            rows.append({
                "acptno": acptno,
                "disclosure_datetime": cells[1],
                "disclosure_date": cells[1][:10].replace("-", ""),
                "corp_name": company_name,
                "report_name": report_name,
                "filer_name": cells[4],
            })
        return rows

    async def kind_search_disclosures(
        self,
        *,
        stock_code: str,
        corp_name: str,
        from_date: str,
        to_date: str,
        disclosure_type_code: str,
    ) -> list[dict]:
        """KIND 상세검색에서 특정 공시분류를 검색.

        Args:
            stock_code: 종목코드 6자리
            corp_name: 회사명
            from_date: YYYY-MM-DD
            to_date: YYYY-MM-DD
            disclosure_type_code: KIND 공시세부코드 (예: 0184=기업가치 제고 계획)
        """
        if get_strict_as_of():
            start, end = publication_day(from_date), publication_day(to_date)
            if start is None or end is None:
                note_strict_exclusion("kind_search", reason="publication_invalid")
                return []
            end = min(end, get_as_of())
            if start > end:
                note_strict_exclusion("kind_search", reason="after_cutoff_window")
                return []
            to_date = f"{end[:4]}-{end[4:6]}-{end[6:]}"
        kind_base = "https://kind.krx.co.kr"
        headers = {
            "User-Agent": "OpenProxyMCP/1.0 (research; +https://github.com/MarcoYou/open-proxy-mcp)",
        }
        payload = {
            "method": "searchDetailsSub",
            "forward": "details_sub",
            "searchCorpName": corp_name,
            "oldSearchCorpName": corp_name,
            "repIsuSrtCd": f"A{stock_code}" if stock_code else "",
            "allRepIsuSrtCd": f"A{stock_code}" if stock_code else "",
            "fromDate": from_date,
            "toDate": to_date,
            "currentPageSize": "100",
            "pageIndex": "1",
            "disclosureType01": disclosure_type_code,
            "pDisclosureType01": disclosure_type_code,
            "disclosureTypeArr01": disclosure_type_code,
        }

        await self._throttle_kind()
        response = await self._http.post(
            f"{kind_base}/disclosure/details.do",
            data=payload,
            timeout=30,
            headers=headers,
        )
        # KIND 도 차단 장부에 넣는다 — 시계(_throttle_kind)는 이미 공유하는데 감지만 빠져 있어서,
        # KIND 가 403/429 를 내면 `/health` 의 web_block 이 0 을 유지했다(운영자가 못 본다).
        _check_web_response(response, "kind_search")
        response.raise_for_status()

        rows = self._parse_kind_disclosure_rows(response.text)
        if not get_strict_as_of():
            return rows
        accepted = []
        for row in rows:
            day = publication_day(row.get("disclosure_date"))
            if day is None or day > get_as_of():
                note_strict_exclusion("kind_search", receipt=row.get("acptno", ""),
                                      reason="publication_unknown" if day is None else "after_cutoff")
            else:
                accepted.append(row)
        return accepted

    async def kind_value_up_roster_page(self, path, method, fields):
        """Read one public KIND value-up list page using the shared web clock."""
        await self._throttle_kind()
        url = f"https://kind.krx.co.kr/valueup/{path}.do"
        response = await self._http.post(url, timeout=30,
            headers={"Referer": f"{url}?method={method}Main"},
            data={**fields, "method": method + "Sub", "forward": method + "_sub"})
        _check_web_response(response, "kind_value_up_roster")
        response.raise_for_status()
        return response.text

    async def kind_admin_issue_page(self, page: int, size: int) -> str:
        await self._throttle_kind()
        url = "https://kind.krx.co.kr/investwarn/adminissue.do"
        response = await self._http.post(url, timeout=30,
            headers={"Referer": url + "?method=searchAdminIssueList"},
            data={"method": "searchAdminIssueSub", "forward": "adminissue_sub", "locale": "ko_KR",
                  "currentPageSize": str(size), "pageIndex": str(page)})
        _check_web_response(response, "kind_admin_issue")
        response.raise_for_status()
        return response.text

    async def kind_search_value_up(
        self,
        *,
        stock_code: str,
        corp_name: str,
        from_date: str,
        to_date: str,
    ) -> list[dict]:
        """KIND에서 기업가치 제고 계획 공시 검색."""
        return await self.kind_search_disclosures(
            stock_code=stock_code,
            corp_name=corp_name,
            from_date=from_date,
            to_date=to_date,
            disclosure_type_code=_KIND_VALUE_UP_DISCLOSURE_CODE,
        )

    # ── Document Caching ──

    def _disk_cache_path(self, rcept_no: str) -> str:
        """새로 쓰는 자리 — **gzip**. 옛 평문(.json)은 `_disk_cache_paths` 가 같이 본다."""
        return os.path.join(self._disk_cache_dir, f"{rcept_no}.json.gz")

    def _disk_cache_paths(self, rcept_no: str) -> tuple[str, str]:
        """(gzip 경로, 옛 평문 경로). 260823 압축 전환 — 기존 캐시를 버리지 않는다."""
        base = os.path.join(self._disk_cache_dir, rcept_no)
        return f"{base}.json.gz", f"{base}.json"

    def _load_from_disk(self, rcept_no: str) -> dict | None:
        """적중하면 **mtime 을 지금으로 올린다** — 청소가 LRU 로 돌게 하는 장치다.

        안 올리면 mtime 은 「처음 쓴 때」로 굳어 청소가 FIFO 가 된다. 그러면 매일 읽히는
        문서도 오래됐다는 이유로 나가고, 나가자마자 DART 왕복으로 다시 받아 온다.
        메모리 캐시는 이미 LRU 인데(`get()` 이 맨 뒤로 옮긴다) 디스크만 FIFO 면
        두 층의 규칙이 어긋난다.

        깨진 파일은 **지우고 miss 로 취급**한다. `/tmp` 시절엔 부분 파일이 배포 때
        사라져 저절로 나았지만 볼륨에서는 안 낫는다 — 한 번 잘린 json 이 그 rcept_no 를
        **영구히** 못 읽게 만든다."""
        gz_path, legacy_path = self._disk_cache_paths(rcept_no)
        for path, opener in ((gz_path, lambda p: gzip.open(p, "rt", encoding="utf-8")),
                             (legacy_path, lambda p: open(p, "r", encoding="utf-8"))):
            try:
                with opener(path) as f:
                    doc = json.load(f)
                try:
                    os.utime(path, None)    # 적중 = 최근 사용. 실패해도 캐시는 유효하다
                except OSError:
                    pass
                return doc
            except FileNotFoundError:
                continue                    # gz 없으면 옛 평문을 본다(전환기)
            except (json.JSONDecodeError, OSError, UnicodeDecodeError, EOFError) as e:
                # gzip 은 잘리면 EOFError/BadGzipFile 로 온다 — 평문 때와 같이 지우고 miss 처리
                logger.warning(f"disk cache 손상 — 삭제하고 다시 받는다: {rcept_no} ({e})")
                try:
                    os.remove(path)
                except OSError:
                    pass
                return None
        return None

    def _save_to_disk(self, rcept_no: str, doc: dict):
        """임시 파일에 쓰고 rename 한다 — 쓰다 죽어도 **부분 파일이 캐시로 읽히지 않게**."""
        tmp = None
        try:
            os.makedirs(self._disk_cache_dir, exist_ok=True)
            path = self._disk_cache_path(rcept_no)
            # 260823 gzip 전환. 금융사 정기보고서가 20~42MB 라 평문으로 두면 볼륨이 금방 찬다
            # (실측 42.2MB → 2.0MB, 4%). 푸는 비용은 0.01초라 읽기 경로에 영향이 없다.
            # level 6(기본) — 9 로 올려도 공시 문서는 1%p 남짓 더 줄고 쓰기만 느려진다.
            with _disk_write_guard(self._disk_cache_dir):
                _expire_disk_cache_temps(self._disk_cache_dir)
                # Managed admission needs scratch sizes only; full accounting stays
                # in health/the byte-triggered sweep, not every small document write.
                stats = _disk_cache_stats(self._disk_cache_dir, strict=True,
                                          temporary_only=_DISK_CACHE_MANAGED)
                if (stats["temporary_bytes"] >= _DISK_TEMP_MAX_BYTES
                        or stats["temporary_entries"] >= _DISK_TEMP_MAX_FILES):
                    _note_corpus_blocked("temporary_limit")
                    return
                if not _DISK_CACHE_MANAGED:
                    if (stats["retained_bytes"] >= _DISK_CORPUS_MAX_BYTES
                            or stats["entries"] + stats["temporary_entries"] >= _DISK_CORPUS_MAX_FILES):
                        _note_corpus_blocked()
                        return
                fd, tmp = tempfile.mkstemp(prefix=f".{rcept_no}-", suffix=".tmp", dir=self._disk_cache_dir)
                os.close(fd)
                with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
                    json.dump(doc, f, ensure_ascii=False)
                written = os.path.getsize(tmp)
                legacy = self._disk_cache_paths(rcept_no)[1]
                if not _DISK_CACHE_MANAGED:
                    used = _disk_cache_stats(self._disk_cache_dir, strict=True)["retained_bytes"]
                    # The current tmp is already counted. Only gzip replacement is atomic;
                    # legacy deletion can fail, so its bytes cannot finance the new copy.
                    replaced = os.path.getsize(path) if os.path.isfile(path) else 0
                    if used - replaced > _DISK_CORPUS_MAX_BYTES:
                        _note_corpus_blocked()
                        return
                os.replace(tmp, path)           # 같은 파일시스템 내 원자적 교체
                if os.path.exists(legacy):
                    try:
                        os.remove(legacy)
                    except OSError:
                        pass
        except OSError as e:
            logger.warning(f"disk cache 쓰기 실패(무시): {rcept_no} ({e})")
            return
        finally:
            if tmp is not None:
                with contextlib.suppress(OSError): os.remove(tmp)
        _sweep_disk_cache(written)

    def _own_gate(self) -> "asyncio.Semaphore":
        """**이 키 전용** 문. 인스턴스가 곧 키다(`_instances` 가 키별 싱글턴).
        세마포어는 만든 루프에 묶이므로 여기서도 lazy 하게 만든다."""
        sem = getattr(self, "_doc_own_sem", None)
        if sem is None:
            sem = asyncio.Semaphore(_DOC_OWN_GATE)
            self._doc_own_sem = sem
        return sem

    async def get_document_cached(self, rcept_no: str) -> dict:
        """get_document 결과를 캐싱 (메모리 바이트예산 LRU + TTL 24h, 디스크는 보조).
        중복 API 호출 방지. 메모리에서 evict 돼도 디스크가 받아주므로 **DART 왕복은 안 는다**
        — 예산을 보수적으로 잡아도 되는 이유다."""
        _require_strict_receipt(rcept_no, "document_cache")
        cache_key = _doc_key(rcept_no)
        cached = self._doc_cache.get(cache_key)
        if cached is not None:
            _note_doc("doc_mem_hits")
            return cached
        disk_doc = self._load_from_disk(rcept_no)
        if disk_doc:
            self._doc_cache.put(cache_key, disk_doc)
            _note_doc("doc_disk_hits")         # 메모리 예산과 무관 — 따로 센다
            return disk_doc
        task = self._doc_inflight.get(cache_key)
        if task is None:
            _note_doc("doc_misses")            # 실제 DART 왕복은 single-flight owner만 센다
            task = asyncio.create_task(self._fetch_and_cache_document(rcept_no, cache_key))
            self._doc_inflight[cache_key] = task
        try:
            # 호출자 취소가 공동 fetch까지 취소하지 않도록 보호한다.
            return await asyncio.shield(task)
        finally:
            if task.done() and self._doc_inflight.get(cache_key) is task:
                self._doc_inflight.pop(cache_key, None)

    @contextlib.asynccontextmanager
    async def doc_gate_slot(self):
        """문서 수신·파싱 자리 하나 — **내 키 문 먼저, 그다음 전체 문**. 나갈 때 역순으로 놓는다.

        `_fetch_and_cache_document`(document.xml) 와 확장 패키지의 뷰어 절 읽기가
        같은 문을 쓴다 — 메모리 피크는 경로가 아니라 **프로세스**에서 겹치므로 문은 하나여야 한다(260901).
        붐비면 `DartClientError("busy")` — 무한정 세워 두지 않는다.
        """
        # 문은 둘이다 — **내 것 먼저, 그다음 전체**. (260901)
        #   순서가 중요하다: 전체 문을 먼저 잡으면 한 사용자가 자기 차례를 기다리는 동안
        #   전체 자리를 붙들고 있게 된다. 내 문을 먼저 통과해야 전체 자리를 짚는다.
        #   🔴 **키별 1건인 이유** — 260901 실측: 10초 넘은 문서 조회 70여 건 중 67건이
        #   **한 사용자**였다. 전체 상한만 두면 그 한 사람이 두 자리를 다 차지해 나머지
        #   153명이 밀린다. 계산은 어차피 직렬이라 그 사용자의 총 처리 시간은 거의 같고,
        #   달라지는 것은 **남의 자리를 안 뺏는다**는 것뿐이다.
        own, sem = self._own_gate(), _doc_gate()
        deadline = time.monotonic() + _DOC_GATE_WAIT_SEC
        try:
            await asyncio.wait_for(own.acquire(), timeout=_DOC_GATE_WAIT_SEC)
        except asyncio.TimeoutError:
            raise DartClientError(
                "busy",
                "앞서 요청하신 자료를 아직 가져오는 중이에요. "
                "한 번에 한 건씩 처리하고 있어서, 그것만 끝나면 바로 이어서 해드릴게요. "
                "30초쯤 뒤에 다시 불러 주세요.") from None
        try:
            await asyncio.wait_for(sem.acquire(),
                                   timeout=max(0.1, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            own.release()
            # 🔴 무한정 세워 두지 않는다 — 대기 줄 자체가 메모리를 먹고, 사용자는
            #    답도 못 받고 붙들린다. 붐빈다는 사실을 그대로 돌려준다.
            raise DartClientError(
                "busy",
                "지금 큰 보고서를 여러 건 읽고 있어서 잠깐 순서를 기다려야 해요. "
                "1분쯤 뒤에 다시 시도하시면 대개 바로 처리됩니다. "
                "요청이 잘못된 것은 아니니 그대로 다시 물어보셔도 괜찮아요.") from None
        try:
            yield
        finally:
            sem.release()
            own.release()

    async def _fetch_and_cache_document(self, rcept_no: str, cache_key: str) -> dict:
        """문서 1건을 받아 메모리·디스크 캐시에 저장하는 single-flight 본체.

        🔴 **여기서만 문을 좁힌다** (260901). 캐시 적중은 이 함수에 오지 않으므로
        빠른 답이 느린 답 뒤에 서지 않는다 — 좁히는 것은 「새로 받아 파싱하는 길」뿐이다.

        왜 — 문서 한 건 처리에 RSS 가 **+123MB** 튄다(13MB 사업보고서 실측). 동시 3~5건이면
        370~600MB 가 한꺼번에 잡히고, 여기에 상시 점유가 얹혀 당시 한도 1,024MB 를 넘었다.
        (260909 에 2,048MB 로 올렸다 — 그래도 이 문이 없으면 같은 산수가 성립한다.)
        260901 실측: 08:30 두 머신 동시 OOM · 15:57 또 한 번. 그때 동시 건수가 3~5 였다.
        2 로 두는 이유는 **계산이 어차피 직렬**이기 때문이다(단일 이벤트루프) — 3으로 늘려
        얻는 것은 내려받기 겹침(0.4초)뿐인데 비용은 +123MB 다. 남는 장사가 아니다.
        """
        try:
            async with self.doc_gate_slot():
                doc = await self.get_document(rcept_no)
                self._doc_cache.put(cache_key, doc)
                self._save_to_disk(rcept_no, doc)
                # 이미지 기반 공고 감지
                images = doc.get("images", [])
                notice_images = [img for img in images if any(
                    kw in img for kw in ["소집", "통지", "주총", "공고"]
                )]
                if notice_images:
                    logger.warning(
                        f"[IMAGE_NOTICE] 소집공고 본문이 이미지에 포함된 것으로 추정: "
                        f"{rcept_no} | images={notice_images}"
                    )
                return doc
        finally:
            # 예외가 난 task도 다음 호출이 재시도할 수 있게 한다. 대기 중인 호출은
            # 같은 예외를 받고, 등록부는 owner/대기자 중 마지막 호출이 정리한다.
            if self._doc_inflight.get(cache_key) is asyncio.current_task():
                self._doc_inflight.pop(cache_key, None)


#: 문서 수신·파싱 동시 실행 상한 (260901). 프로세스 하나가 한 번에 이만큼만 받는다 —
#: 메모리 피크는 **키가 아니라 프로세스**에서 겹치므로 모듈 수준이다.
_DOC_GATE = int(os.environ.get("OPM_DOC_CONCURRENCY", "2"))
_DOC_GATE_WAIT_SEC = float(os.environ.get("OPM_DOC_GATE_WAIT_SEC", "60"))
_doc_gate_sem: "asyncio.Semaphore | None" = None


_DOC_OWN_GATE = int(os.environ.get("OPM_DOC_CONCURRENCY_PER_KEY", "1"))


def _doc_gate() -> "asyncio.Semaphore":
    """★ 세마포어는 **만든 루프에 묶인다** — `_corp_code_lock` 과 같은 이유로 lazy 다."""
    global _doc_gate_sem
    if _doc_gate_sem is None:
        _doc_gate_sem = asyncio.Semaphore(_DOC_GATE)
    return _doc_gate_sem


def doc_gate_stats() -> dict:
    """/health 가 본다 — 문이 실제로 좁혀져 있나, 지금 몇이 통과 중인가."""
    sem = _doc_gate_sem
    free = getattr(sem, "_value", None) if sem is not None else None
    return {"limit": _DOC_GATE, "per_key": _DOC_OWN_GATE,
            "wait_sec": _DOC_GATE_WAIT_SEC,
            "in_use": (_DOC_GATE - free) if free is not None else 0,
            "waiting": len(getattr(sem, "_waiters", None) or []) if sem is not None else 0}


# ── Client Factory ──

#: 키별 인스턴스 등록부. **상한과 유휴 만료가 있다** (260901).
#:
#: 왜 — 종전에는 키가 하나 들어올 때마다 만들고 **영영 안 지웠다.** 실측 개당 908KB
#:   (httpx.AsyncClient + ssl 컨텍스트 + 인스턴스 캐시들)이고, 하루 고유 키가 139개다
#:   (`ops_tool_calls` 260901 실측, 7일 239개). 종일 살아 있는 머신 한 대가 그것만으로
#:   125MB 를 쥔다 — 등록 캐시(296MB) 를 전부 비워도 810MB 가 안 줄던 자리가 여기다.
#:   이 저장소에서 **유일하게 단조증가**하는 항목이었다.
#:
#: 🔴 **유휴한 것만 버린다.** throttle 시계가 인스턴스에 붙어 있어, 쓰는 중인 키를
#:   버리면 그 키의 분당 한도(910회) 창이 리셋돼 **DART 가 그 키를 막을 수 있다.**
#:   그래서 ① 마지막 사용이 10분 넘게 지난 것만 ② 진행 중 요청이 없는 것만 버린다.
#:   분당 창이라 10분이면 남은 부채가 없다. 활성 사용자가 동시에 48명을 넘지 않는 한
#:   버려지는 일 자체가 없다.
#: 🔴 버릴 때 **소켓을 닫는다.** 그냥 참조만 끊으면 httpx 연결이 GC 될 때까지 남는다.
_INSTANCE_MAX = int(os.environ.get("OPM_CLIENT_MAX", "48"))
_INSTANCE_IDLE_SEC = float(os.environ.get("OPM_CLIENT_IDLE_SEC", "600"))
_instances: dict[str, "DartClient"] = {}
_instance_seen: dict[str, float] = {}
_instance_evictions = 0
_active_client_keys: dict[str, int] = {}


def client_request_enter() -> str:
    key = _ctx_opendart_key.get() or os.getenv("OPENDART_API_KEY") or "__default__"
    _active_client_keys[key] = _active_client_keys.get(key, 0) + 1
    return key


def client_request_exit(key: str) -> None:
    count = _active_client_keys.get(key, 0) - 1
    if count > 0:
        _active_client_keys[key] = count
    else:
        _active_client_keys.pop(key, None)



def _close_client(cli: "DartClient") -> None:
    """소켓을 닫는다. 루프가 없으면(동기 문맥) 조용히 넘어간다 — GC 가 걷는다."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    try:
        loop.create_task(cli._http.aclose())
    except Exception:                      # noqa: BLE001 — 청소가 요청을 깨면 본말전도
        pass


def _evict_idle_clients() -> None:
    global _instance_evictions
    if len(_instances) <= _INSTANCE_MAX:
        return
    now = time.time()
    # 오래 안 쓴 것부터. 진행 중 문서 요청이 있는 인스턴스는 건너뛴다.
    for key in sorted(_instance_seen, key=lambda k: _instance_seen.get(k, 0)):
        if len(_instances) <= _INSTANCE_MAX:
            break
        if now - _instance_seen.get(key, 0) < _INSTANCE_IDLE_SEC:
            break                          # 정렬돼 있으니 여기부터는 전부 최근 것이다
        cli = _instances.get(key)
        if cli is None:
            _instance_seen.pop(key, None)
            continue
        if getattr(cli, "_doc_inflight", None) or _active_client_keys.get(key, 0):
            continue                       # 아직 일하는 중 — 손대지 않는다
        _instances.pop(key, None)
        _instance_seen.pop(key, None)
        _instance_evictions += 1
        _close_client(cli)


def client_registry_stats() -> dict:
    """Occupancy is not activity. Recent and busy sets overlap and are never exposed by key."""
    now = time.time()
    recent = busy = eligible = 0
    for key, cli in list(_instances.items()):
        is_recent = now - _instance_seen.get(key, 0) < _INSTANCE_IDLE_SEC
        is_busy = bool(getattr(cli, "_doc_inflight", None)) or _active_client_keys.get(key, 0) > 0
        recent += is_recent
        busy += is_busy
        eligible += not is_recent and not is_busy
    return {"entries": len(_instances), "max": _INSTANCE_MAX,
            "evictions": _instance_evictions, "recent": recent, "busy": busy,
            "evictable": eligible, "idle_sec": _INSTANCE_IDLE_SEC,
            "over_limit": max(0, len(_instances) - _INSTANCE_MAX),
            "est_mb": round(len(_instances) * 0.908, 1)}


def get_dart_client() -> DartClient:
    """DartClient 팩토리 — API 키별 인스턴스 캐싱, 전 tool에서 throttle 공유"""
    ctx_key = _ctx_opendart_key.get()
    cache_key = ctx_key or os.getenv("OPENDART_API_KEY") or "__default__"
    if cache_key not in _instances:
        _instances[cache_key] = DartClient()
        _evict_idle_clients()
    _instance_seen[cache_key] = time.time()
    return _instances[cache_key]
