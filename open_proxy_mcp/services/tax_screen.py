"""Market and disclosure evidence for Inheritance and Gift Tax Act §63(4)."""
from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime
import json
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from open_proxy_mcp.dart.as_of import get_as_of, get_strict_as_of
from . import tax_screen_sources as src
from .tax_owner_value import add_owner_values
from .tax_screen_history import completed_halves, dividend_changes, peer_history

LAW_DIR = Path(__file__).resolve().parents[1] / "data/laws"
RULE = json.loads((LAW_DIR / "law_provisions.json").read_text())["inheritance_and_gift_tax"]["listed_share_valuation"]
EFFECTIVE = date.fromisoformat(RULE["effective_date"])
REVIEWED = {src.BILL: RULE["passed_date"] + " 원안가결", src.STATUTE: "[법률 제21065호,", src.DECREE: "[대통령령 제36741호,"}
DECISIONS = LAW_DIR / "stock_valuation_decisions.json"
GROUPS = {
    "candidates": "가격 조건 후보", "peer": "업종 순위 예외 후보 (추정)", "returns": "순위·주주환원 예외 후보 (추정)",
    "review": "가격 후보 중 공개 예외 단서 미확인", "distress": "경영난 공시 단서", "borderline": "업종 상위 절반 정확히 3회 (추정)", "unknown": "판단 자료 부족",
    "applied": "적용 결정 원문 확인", "exempt": "예외 결정 원문 확인", "all": "전체 종목",
}
PEER_BASIS = "직전 완료된 6개 달력 반기 마지막 거래주 보통주 시총과 당시 가용 지배자본, 당시 업종 중분류 내 관측 종목 순위. 시행령 기준의 법정 순위는 별도 확인."
LIMITS = "KIND 분기말 PBR은 탐색값입니다. 실제 평가는 해당 최대주주 등의 상속·증여일 전후 각 2개월 시세 및 법정 순자산가치, 시행령·소명·결정 근거를 확인해야 합니다."


class TaxFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    market: Literal["all", "KOSPI", "KOSDAQ"] = "all"
    company: str = Field(default="", max_length=100, description="회사명 또는 종목코드. 정확히 일치하는 회사를 우선합니다.")
    group: Literal["candidates", "peer", "returns", "review", "distress", "borderline", "unknown", "applied", "exempt", "all"] = Field(
        default="candidates", description="candidates 가격 후보, peer 업종 예외 신호, borderline 상위 반기 정확히 3회, "
        "returns 순위와 환원 복합 신호, 경영난 단서·공개 예외 단서 미확인·자료 부족, "
        "applied·exempt 개별 결정 원문 확인, all 전체")
    designated: bool | None = Field(default=None, description="거래소 저PBR 지정 명단 등재 여부. 세법의 가격 조건과 별도로 적용합니다.")
    industry: str = Field(default="", max_length=80)
    min_pbr: float | None = Field(default=None, ge=0)
    max_pbr: float | None = Field(default=None, ge=0)
    increased_dividend: bool | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if self.min_pbr is not None and self.max_pbr is not None and self.min_pbr > self.max_pbr:
            raise ValueError("최소 PBR이 최대 PBR보다 큽니다.")
        return self


def decisions(today):
    """Only dated, individually reviewed public decisions can set a legal outcome."""
    by_ticker = {}
    for case in json.loads(DECISIONS.read_text()):
        host = urlsplit(case["url"])
        if (host.username or host.password or not re.fullmatch(r"[0-9A-Z]{6}", case["ticker"]) or host.scheme != "https" or not any(host.hostname == org or (host.hostname or "").endswith("." + org)
                for org in ("nts.go.kr", "tt.go.kr", "scourt.go.kr", "law.go.kr")) or
                not case["authority"].strip() or case["outcome"] not in {"applied", "exempt"} or not case["reason"].strip()):
            raise ValueError("결정 원문 또는 결과 검수 필요")
        event, ruled = date.fromisoformat(case["event_date"]), date.fromisoformat(case["decision_date"])
        if EFFECTIVE <= event <= ruled <= today:
            by_ticker.setdefault(case["ticker"], []).append(case)
    return by_ticker


def classify(row, ranks, dividend, distress, cases, today, plan=None, disclosure_coverage=True):
    value = row["pbr"]
    low = value is not None and value < 0.8
    top = sum(r["upper_half"] is True for r in ranks)
    outside = sum(r["outside_bottom_quarter"] is True for r in ranks)
    flags = set()
    if low:
        flags.add("candidates")
        if top >= 3:
            flags.add("peer")
        if outside == 6 and (plan or dividend and dividend["increased"]):
            flags.add("returns")
        # Exactly three positive observations with all six decided. This is the proxy's threshold.
        if top == 3 and len(ranks) == 6 and all(r["upper_half"] is not None for r in ranks):
            flags.add("borderline")
        ranked = len(ranks) == 6 and all(
            r["upper_half"] is not None and r["outside_bottom_quarter"] is not None for r in ranks)
        if (ranked and disclosure_coverage and not distress and not cases and top < 3
                and (outside < 6 or (not plan and dividend is not None and not dividend["increased"]))):
            flags.add("review")
    if distress:
        flags.add("distress")
    if value in (None, 0.8) or low and (len(ranks) < 6 or not disclosure_coverage or dividend is None or
            any(r["upper_half"] is None or r["outside_bottom_quarter"] is None for r in ranks)):
        flags.add("unknown")
    flags.update(c["outcome"] for c in cases)
    return {**row, "groups": sorted(flags), "top_halves": top, "above_bottom_halves": outside,
            "observed_halves": len(ranks), "industry": ranks[-1]["industry"] if ranks else None,
            "ranks": ranks, "dividend": dividend, "plan": plan, "distress": distress, "decisions": cases,
            "legal_status": ("개별 거래 결정 원문 있음" if cases else "시행 전" if today < EFFECTIVE else "개별 결정 미확인")}


def matches(row, f):
    value = row["pbr"]
    return ((f.group == "all" or f.group in row["groups"])
            and (f.designated is None or f.designated is row["designated"])
            and (not f.industry or f.industry in (row["industry"] or ""))
            and (f.min_pbr is None or value is not None and value >= f.min_pbr)
            and (f.max_pbr is None or value is not None and value <= f.max_pbr)
            and (f.increased_dividend is None or (row["dividend"] or {}).get("increased") is f.increased_dividend))


async def screen(f, offset=0, limit=25):
    today = datetime.now(src.KR).date()
    cutoff = get_as_of()
    if get_strict_as_of() or (cutoff and cutoff < today.strftime("%Y%m%d")):
        return {"status": "unavailable", "message": "이 화면은 현재 공개된 거래소 자료를 사용합니다. 과거 시점의 화면 복원은 지원하지 않습니다."}
    if offset < 0 or not 1 <= limit <= 100:
        return {"status": "invalid", "message": "offset은 0 이상, 한 번에 표시할 회사 수는 1~100입니다."}
    markets = list(src.MARKETS) if f.market == "all" else [f.market]
    requests = {}
    for market in markets:
        requests[market] = src.source(market, lambda m=market: src.market_rows(m))
        requests["명단"+market] = src.source("명단"+market, lambda m=market: src.designations(m))
    requests.update({
        "밸류업공시": src.source("밸류업공시", lambda: src.plans(today)),
        "경영난": src.source("경영난", src.distress),
        "업종순위": src.source("업종순위", lambda: asyncio.to_thread(peer_history, today), 21600),
        "배당": src.source("배당", lambda: asyncio.to_thread(dividend_changes, today), 21600),
        "결정원문": asyncio.to_thread(decisions, today),
    })
    for url in REVIEWED:
        requests[url] = src.source(url, lambda u=url: src.legal_source(u), 21600)
    results = dict(zip(requests, await asyncio.gather(*requests.values(), return_exceptions=True)))
    failed = [k for k, v in results.items() if isinstance(v, BaseException)]
    data = {k: v for k, v in results.items() if k not in failed}
    warnings = ["조회 실패 · " + k for k in failed]
    law = [data[u] for u in REVIEWED if u in data]
    legal_check = "검토 기준 일치" if all(u in data and v in data[u]["version"] for u, v in REVIEWED.items()) else "원문 재검토 필요"
    if legal_check != "검토 기준 일치":
        warnings.append("법령 판본이 변경되었거나 원문을 확인할 수 없습니다. 아래 조건은 2026-12-02 의결안 기준입니다.")
    if not any(m in data for m in markets) and not any("명단"+m in data for m in markets):
        return {"status": "unavailable", "message": "거래소 지표와 지정 명단을 모두 조회하지 못했습니다. 잠시 뒤 다시 조회하세요."}
    disclosure_coverage = all(k in data for k in ("경영난", "밸류업공시", "결정원문"))
    all_rows = []
    for market in markets:
        named = data.get("명단"+market)
        market_rows = data.get(market, [])
        prefix_counts = Counter(r["ticker"][:5] for r in market_rows)
        listed = {r["kind_issuer_id"]: r for r in (named or {}).values() if r.get("kind_issuer_id")}
        plan_names = data.get("밸류업공시", {})
        plan_ids = {}
        for item in plan_names.values():
            issuer_id = item.get("kind_issuer_id")
            if issuer_id and (issuer_id not in plan_ids or item["url"] > plan_ids[issuer_id]["url"]):
                plan_ids[issuer_id] = item  # KIND receipt numbers begin with the filing date.
        matched_names = set()
        for row in market_rows:
            ticker = row["ticker"]
            issuer = ticker[:5]
            designation = (named or {}).get(row["company"])
            if designation and designation.get("kind_issuer_id") != issuer:
                designation = None
            plan = plan_names.get(row["company"])
            if plan and plan.get("kind_issuer_id") and plan["kind_issuer_id"] != issuer:
                plan = None
            if prefix_counts[issuer] == 1:
                designation = designation or listed.get(issuer)
                plan = plan_ids.get(issuer) or plan
            if designation:
                matched_names.add(designation["company"])
            known = named is not None and (designation is not None or issuer not in listed)
            row = dict(row, designated=bool(designation) if known else None, designation=designation)
            all_rows.append(classify(row, data.get("업종순위", {}).get(ticker, []), data.get("배당", {}).get(ticker),
                                     data.get("경영난", {}).get(row["company"]), data.get("결정원문", {}).get(ticker, []),
                                     today, plan, disclosure_coverage))
        # Suspended or recently renamed issuers can appear only in the designation roster.
        # Keep their official designation without inventing a ticker or an indicator.
        for name in (named or {}).keys() - matched_names:
            designation = named[name]
            row = dict(company=name, market=market, ticker="", pbr=None, raw_pbr="미확인",
                       pbr_month="—", designated=True, designation=designation)
            all_rows.append(classify(row, [], None, data.get("경영난", {}).get(name), [], today, plan_names.get(name)))
    if legal_check != "검토 기준 일치":
        for row in all_rows:
            if not row["decisions"]:
                row["legal_status"] = "법령 판본 재확인 필요"
    company = f.company.strip().casefold()
    scoped = all_rows
    if company:
        exact, partial = [], []
        for row in all_rows:
            names = (row["company"].casefold(), (row["designation"] or {}).get("company", "").casefold())
            if company == row["ticker"].casefold() or company in names:
                exact.append(row)
            elif any(company in name for name in names):
                partial.append(row)
        scoped = exact or partial
    selected = sorted((r for r in scoped if matches(r, f)), key=lambda r: (r["pbr"] is None, r["pbr"] or 0, r["ticker"], r["company"]))
    other_filters = f.model_copy(update={"group": "all"})
    counts = Counter(group for r in scoped if matches(r, other_filters) for group in r["groups"])
    page = selected[offset:offset+limit]
    await add_owner_values(page)
    return dict(kind="tax_screen", status="partial" if warnings else "ok", as_of=str(today), group=f.group,
                groups=GROUPS, filters=f.model_dump(), offset=offset, limit=limit, total=len(all_rows),
                matched=len(selected), counts=dict(counts), next_offset=offset+limit if offset+limit < len(selected) else None,
                rows=page, sources={"시장 지표": src.KIND, "거래소 지정 명단": src.ROSTER,
                    "경영난 지정사유": src.ADMIN, "국회 의결안 제63조": RULE["source"], "부칙 적용례": RULE["source"].replace("#page=19", "#page=25")},
                law=law, legal_check=legal_check, effective=str(EFFECTIVE), reviewed_bill=RULE["bill_no"] + " · " + RULE["passed_date"],
                months=completed_halves(today), limits=LIMITS, peer_basis=PEER_BASIS,
                decision_coverage="공개되어 검수한 개별 거래 결정만 포함합니다. 비공개 과세 결정의 전수 명단은 제공되지 않습니다.",
                warnings=warnings)


def render(result):
    if "rows" not in result:
        return result["message"]
    lines = ["## 주가누르기방지법 사전 점검", f"{result['as_of']} · {GROUPS[result['group']]} · 조회 범위 {result['total']}개사 · 조건 일치 {result['matched']}개사",
             f"적용 개시 {result['effective']} 이후 상속·증여분 · 법령 {result['legal_check']}", result["limits"], result["peer_basis"], result["decision_coverage"], *result["warnings"],
             "최대주주는 보통주 본인 보유분입니다. 장부 순자산은 결산기 자본을 자기주식 제외 주식 수로 나눈 단순 비교값입니다. 세법상 평가에는 별도 자료가 필요합니다.",
             "| 회사 | 시장 | 분기말 PBR | 산출월 | 거래소 지정 | 업종 상위 반기 | 최대주주 · 유형 · 나이 | 본인 지분율 | 주당 종가 → 장부 순자산 | 본인 보유분 시가 → 장부액 | 판단 근거 |",
             "|---|---|---:|---|---|---|---|---:|---:|---:|---|"]

    def won(value):
        return f"{value:,}원" if value is not None else "미확인"

    for r in result["rows"]:
        flags = [GROUPS[g] for g in r["groups"] if g not in {"candidates", "unknown"}]
        d = r["dividend"]
        if d and d["increased"]:
            flags.append(f"[주당배당 증가]({d['urls'][-1]})")
        if r["plan"]:
            flags.append(f"[밸류업 공시]({r['plan']['url']})")
        for case in r["decisions"]:
            flags.append(f"[{case['decision_date']} {case['reason']}]({case['url']})")
        naming = {True: "등재", False: "미등재", None: "미확인"}[r["designated"]]
        owner = r.get("owner") or {}
        book = owner.get("book") or {}
        for h in owner.get("holders") or [{}]:
            name = f"[{h['name']}]({h['source']}) · {h['kind']}" if h else "미확인"
            if owner.get("basis"):
                name += f" ({owner['basis']})"
            if h.get("age"):
                name += f" · [{h['age']}]({h['age_source']})"
            pct = f"{h['stake_pct']:g}%" if h.get("stake_pct") is not None else "미확인"
            per_share = f"{won(book.get('price_krw'))} → {won(book.get('bps_krw'))}"
            if book:
                per_share += f" ([{book['basis']} 결산]({book['equity_source']})" + (f", {book['quote_date']} 종가" if book.get("quote_date") else "") + ")"
            position = f"{won(h.get('market_value_krw'))} → {won(h.get('book_value_krw'))}"
            lines.append(f"| {r['company']} | {r['market']} | {r['raw_pbr']} | {r['pbr_month']} | {naming} | {r['top_halves']} / {r['observed_halves']} 관측 | {name} | {pct} | {per_share} | {position} | {', '.join(flags) or r['legal_status']} |")
    if result["next_offset"] is not None:
        lines.append(f"다음 페이지 offset={result['next_offset']}")
    lines.append(" · ".join(f"[{k}]({u})" for k, u in result["sources"].items()))
    return "\n".join(lines)
