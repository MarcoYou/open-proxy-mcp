"""dividend_data public tool — 확정 배당 원장 + 결정공시 집계. `dividend_history_data`·
`dividend_screener` 를 260903 에 합쳤다(스코프로 갈랐을 뿐 대체가 아니다 — 각자 다른 소스를 그대로 낸다).

합친 이유 — 셋이 표를 나눠 갖고 있던 게 아니라 **하나(구 `dividend_screener`)가 틀린 답을
내고 있었다.** 분기배당 판정이 원장(`div_quarterly`)의 빈칸을 봤는데, 그 칸은 회사 절반이
비워 둔다. 실측(FY2024 「2회 이상」): 원장 기준 20사 vs 결정공시 기준 84사(누락 64, 오탐 0).
회사 시계열과 스크리너가 어차피 같은 서비스 모듈(`services/dividend_data.py`)을 썼으므로
따로 둘 이유가 없었고, 합치며 그 자리에서 옳은 소스로 갈아끼웠다.
"""

from __future__ import annotations

import asyncio
from typing import Any

from open_proxy_mcp.services.contracts import as_pretty_json
from open_proxy_mcp.tools._shared import krw_short as _won_short
from open_proxy_mcp.services import dividend_data as dd
from open_proxy_mcp.tools._shared import raw_cell

_RULER = [
    "### 이 표의 숫자를 읽는 기준",
    "- **단위**: 금액 원(KRW) · DPS 주당 원 · 배당성향 %",
    "- **배당성향의 분모**: 공시 원문 `(연결)현금배당성향(%)` 을 그대로 싣는다 — **연결 기준이며 우리가 계산한 값이 아니다.** 같은 회사에서 해마다 크게 튀면 대개 분모(연결 지배순이익)가 움직인 것이다 — 삼성전자 FY2022 17.9% ↔ FY2023 67.8% 는 배당총액 9.81조원이 같은데 지배순이익이 54.7조 → 14.5조원으로 급감한 결과다. 튀는 값은 원문(`evidence`)과 순이익 추이로 먼저 확인한다",
    "- **기간**: 사업연도(`bsns_year`). 12월 결산이 아니면 `결산일` 칸이 실제 결산일이다",
    "- **결산기가 여럿인 회사**(반기·분기 결산 리츠): 한 사업연도에 사업보고서가 결산기마다 따로 나온다. 사업연도 DPS 는 **그 해 결산기 DPS 의 합**이다(롯데리츠 FY2025 = 2025-06 117원 + 2025-12 123원 = 240원) — 한 결산기만 읽으면 연 배당의 절반(반기)·4분의 1(분기)이다",
    "- **금액 출처**: DART 정기보고서 `alotMatter` — **확정치**. 추정도 결정공시 예고도 아니다",
    "- **횟수 출처**: 「현금ㆍ현물배당결정」 원문(결정공시) — 이사회 결의 시점 그대로. 온전한 해만 센다(`⚠️미완` 이 붙은 해는 결의가 아직 다 안 걷혔다)",
    "- **빈칸**: `확정`/`무배당`/`항목없음`/`보고서없음`을 가른다. 0 으로 메우지 않았다",
    "- **분기**: 누적 차분(3분기 누계 − 반기 누계). 앞 원장이 없으면 `미산출`",
    "- **자유서술 칸**: 결정공시 비고(11번 항목)는 **요약하지 않고 원문 전문**을 싣는다 — "
    "회사가 무엇이든 적는 칸이라 정규식으로 한 가지를 뽑으면 나머지가 사라진다. "
    "파생 플래그(`특별배당(힌트)`)는 힌트일 뿐이고 **정본은 원문**이다",
]


def _won(v: Any) -> str:
    if v is None:
        return "-"
    n = float(v)
    if abs(n) >= 1e12:
        return f"{n / 1e12:,.2f}조원 ({n:,.0f}원)"
    if abs(n) >= 1e8:
        return f"{n / 1e8:,.0f}억원 ({n:,.0f}원)"
    return f"{n:,.0f}원"


def _num(v: Any, suffix: str = "", fmt: str = "{:,.2f}") -> str:
    return fmt.format(v) + suffix if v is not None else "-"


def _remarks_block(decisions: list[dict[str, Any]], complete: set[int]) -> list[str]:
    """결의 한 건 = 한 덩어리. 비고(11번 「기타 투자판단과 관련한 중요사항」) **전문**을 싣는다.

    🔴 표 셀에 넣지 않고 인용 블록으로 낸다 — 중앙값 245자·최대 1,512자라 표 칸에 넣으면
    다른 열이 읽히지 않는다. 대신 어느 결의의 비고인지 머리줄에 사업연도·결의일·구분·
    DPS·접수번호를 붙여 못 헷갈리게 한다.
    🔴 「특별배당이 있는 것만」 같은 조건을 걸지 않는다 — 그 구조가 260903 에 고친 문제다.
    """
    if not decisions:
        return []
    L = ["", "### 결정공시 비고 원문 — 11. 기타 투자판단과 관련한 중요사항", "",
         "> 서식에 칸이 없는 사실이 전부 여기 몰려 있다 — 특별·기념배당, 자기주식 제외 산정, "
         "감액배당 재원, 주총 갈음, 차등배당, 「감사·주총 과정에서 변동될 수 있음」 단서. "
         "**요약하지 않고 원문 그대로** 싣는다. 판단은 읽는 쪽에서 한다.", ""]
    n_empty = 0
    for d in decisions:
        text = raw_cell(d.get("remarks"))
        fy = d.get("fiscal_year")
        mark = "" if fy in complete else " ⚠️미완"
        head = [f"FY{fy}{mark}"]
        if d.get("board_date"):
            head.append(f"{d['board_date']} 결의")
        if d.get("dividend_type_filed"):
            head.append(str(d["dividend_type_filed"]))
        if d.get("dps_common") is not None:
            head.append(f"DPS {d['dps_common']:,.0f}원")
        if d.get("amended"):
            head.append("정정")
        if d.get("has_special"):
            head.append("특별배당 힌트")
        L.append(f"- **{' · '.join(head)}** `{d.get('rcept_no') or '-'}`")
        if text:
            L.append(f"  > {text}")
        else:
            n_empty += 1
            # 「비고가 비었다」와 「원문을 못 붙였다」를 가른다 — 둘 다 침묵하면 같아 보인다.
            L.append("  > _(비고 칸이 비어 있거나 원문을 붙이지 못했다 — "
                     "「특이사항 없음」으로 읽지 말 것. `evidence` 로 원문을 확인하라.)_")
    if n_empty:
        L += ["", f"> 비고 원문이 없는 결의 {n_empty}건 — 위에 그 줄마다 표시했다."]
    return L


def _history_cell(years: list[int], vals: list[int | None] | None) -> str:
    """`[4,4,4,4,4]` → `4·4·4·4·4` (열 머리가 `20·21·22·23·24` 로 같은 순서 — 오름차순).
    `null` 은 `-`(상장 여부를 모름: 상장 전이거나 관측표에 없음)."""
    if not vals:
        return "-"
    parts = [("-" if v is None else str(v)) for v in vals]
    return "·".join(parts)


# ─────────────────────────────────────────────────────────────────── firm ──
def _year_totals_block(totals: list[dict[str, Any]]) -> list[str]:
    """결산기가 둘 이상인 사업연도(반기·분기 결산 리츠)의 **보통주 합**. 결산기가 하나뿐인 해만 있으면 아무것도 내지 않는다. (261021)

    원장 줄은 결산기마다 따로 있고(아래 표) 총액 칸도 그 결산기의 총액이다 — 줄을 그대로 읽으면 같은 해가 둘로 보인다. 여기서 DPS 는 결산기 DPS 의 합, 총액은 결산기 총액의 합이다.
    다만 총액이 모두 같은데 DPS 가 서로 다르면(옛 수집기가 가장 늦은 결산기 총액을 복사해 둔 꼴) 합하지 않는다(`total_basis`)."""
    multi = [t for t in totals if (t.get("n_periods") or 0) > 1]
    if not multi:
        return []
    L = ["", "### 원장 — 사업연도 합 (결산기가 둘 이상인 해, 보통주)", "",
         "| 사업연도 | 결산기 | DPS 합 | 결산기별 DPS | 배당총액 | 총액 기준 |",
         "|---|---|---|---|---|---|"]
    copied = False
    for t in multi:
        per = " + ".join(f"{p.get('stlm_dt') or '?'} {_num(p.get('dps_krw'), '원', '{:,.0f}')}" for p in t.get("periods") or [])
        basis = {"sum": "결산기 총액의 합", "ledger_copy": "† 합하지 않음(복사 꼴)", "single": "-"}.get(t.get("total_basis"), "-")
        copied = copied or t.get("total_basis") == "ledger_copy"
        L.append(f"| {t['bsns_year']} | {t['n_periods']}개 | {_num(t.get('dps_krw'), '원', '{:,.0f}')} | {per} | "
                 f"{_won(t.get('div_total_krw'))} | {basis} |")
    L += ["", "> 사업연도 DPS = 그 해 결산기 DPS 의 합이다(한 결산기만 읽으면 반기 결산은 연 배당의 절반)."]
    if copied:
        L += ["> † 총액이 결산기 줄마다 같은데 DPS 는 서로 달라, 원장이 **가장 늦은 결산기의 총액을 복사**해 둔 꼴로 보고 합하지 않았다 — 그대로 더하면 같은 금액이 여러 번 세어진다. "
              "표의 총액은 **가장 늦은 결산기 하나의 총액**이라 그 해 실제 총액보다 작다. 결산기별 실제 총액은 `dividend_disclosure` 의 사업보고서 열(당기·전기·전전기)에 있다."]
    return L


def _out_of_range_line(pay: dict[str, Any]) -> list[str]:
    """`year_to` 를 지정한 호출에서 비12월 결산의 결산 종료연도가 구간 끝을 넘어 빠진 결의를 알린다(결의를 지우지 않는다)."""
    oor = pay.get("out_of_range")
    if not oor:
        return []
    return ["> " + f"구간 밖 결의 {oor['count']}건 — year_to={oor['year_to_needed']} 로 조회 "
            f"(비12월 결산의 결산 종료연도 {', '.join(str(y) for y in oor['fiscal_years'])})."]


def _render_firm(name: str, ticker: str, d: dict[str, Any], pay: dict[str, Any]) -> str:
    L = [f"## {name} ({ticker}) — 확정 배당", ""]
    L += _RULER

    pay_rows = pay.get("rows") or []
    if pay_rows:
        L += ["", "### 결정공시 — 몇 번 배당했나 (이사회 결의 기준)", "",
              "| 사업연도 | 횟수 | 배당구분(원문) | DPS 합(보통주) | 총액 합(전 종류) | 특별배당(힌트) | 이상 |",
              "|---|---|---|---|---|---|---|"]
        complete = set(pay.get("complete_years") or [])
        for r in pay_rows:
            fy = r["fiscal_year"]
            mark = "" if fy in complete else " ⚠️미완"
            L.append(
                f"| {fy}{mark} | {r['n_payments']}회 | "
                f"{', '.join(r.get('kinds_filed') or [])} | "
                f"{_num(r.get('dps_sum'), '원', '{:,.0f}')} | {_won_short(r.get('total_sum'))} | "
                f"{'있음' if r.get('has_special') else '-'} | "
                f"{', '.join(r.get('anomalies') or []) or '-'} |")
        L += ["", "> ⚠️미완 표시가 붙은 해는 수집창 경계라 그 해 결의가 통째로 빠졌을 수 있다 "
              "— 「0회」로 읽지 말 것.",
              "> `특별배당(힌트)` 은 파서가 비고에서 「특별배당」·「기념배당」을 본 결의가 그 해에 "
              "있었다는 **표시일 뿐 정본이 아니다.** 정본은 아래 비고 원문이다 — "
              "특별배당 말고도 감액배당 재원·자기주식 제외 산정·주총 갈음·차등배당처럼 "
              "**서식에 칸이 없어 비고에만 적히는 사실**은 원문에서만 읽힌다.",
              "> 정기·특별분이 한 결의에 섞여도 **금액은 가르지 않는다** — 서식에 분리 칸이 없다."]
        _al = pay.get("fiscal_year_alignment")
        if _al:
            _em = f"{_al['end_month']}월 결산 회사라 " if _al.get("end_month") else "비12월 결산 회사라 "
            L += ["> " + f"{_em}결정공시의 사업연도를 **결산 종료연도**로 맞췄다({_al['basis']}) — 원장 표·`dividend_disclosure` 와 같은 해 번호다. "
                  f"결정공시 수집 쪽은 비12월 결산을 사업연도 **시작연도**로 저장하므로 1년씩 옮겼다(이 회사 {_al['shifted_decisions']}건). "
                  "⚠️미완 판정도 같은 만큼 옮긴 저장 사업연도로 한다."]
        _bey = pay.get("beyond_ledger_year")
        if _bey:
            L += ["> " + f"{_bey}년은 원장의 마지막 해보다 뒤다 — 비12월 결산의 올해 하반기 결의(중간·분기배당)가 결산 종료연도로는 이 해에 속한다. "
                  "사업보고서가 아직 없어 원장 표에는 이 해가 없다."]
        L += _out_of_range_line(pay)
        L += _remarks_block(pay.get("decisions") or [], complete)
        if pay.get("remarks_cold_note"):
            L += ["", f"> {pay['remarks_cold_note']}"]
    elif pay.get("status") != "ok":
        # 🔴 **조회 실패를 「없다」로 렌더하지 않는다.** 260903 실측: 표에서 죽은 칸을
        # 지웠더니 배포본의 옛 쿼리가 깨졌는데, 화면에는 「결정공시 집계가 없다」로 나왔다
        # — 「모른다」가 「안 했다」로 읽히는, 이 서비스가 내내 막아 온 바로 그 사고다.
        L += ["", "> 🔴 **결정공시 집계를 읽지 못했다 (조회 실패).** "
              "「배당 결의가 없다」가 아니라 **모른다**이다 — 아래 원장 표만 보고 "
              "「몇 번 배당했나」를 판단하지 말라. 잠시 뒤 다시 시도하라."]
    else:
        L += ["", "> 이 회사의 결정공시 집계가 이 구간에 없다."]
        L += _out_of_range_line(pay)

    ann = d.get("annual") or []
    if ann:
        L += _year_totals_block(d.get("year_totals") or [])
        L += ["", "### 원장 — 얼마 · 배당성향 (사업보고서)", "",
              "| 사업연도 | 결산일 | 주식 종류 | DPS | 배당총액(신고) | 배당성향 | 상태 | 공시번호 |",
              "|---|---|---|---|---|---|---|---|"]
        for r in ann:
            L.append(
                f"| {r['bsns_year']} | {r.get('stlm_dt') or '-'} | {r.get('stock_knd_raw') or r.get('stock_kind') or '-'} | "
                f"{_num(r.get('dps_krw'), '원', '{:,.0f}')} | {_won(r.get('div_total_krw'))} | "
                f"{_num(r.get('payout_pct'), '%')} | {r.get('row_status') or '-'} | "
                f"`{r.get('rcept_no') or '-'}` |")
        L += ["", "> 🔴 **배당총액 칸이 종류별 행에 같은 값으로 반복되는 것은 오류가 아니다.** "
              "신고총액(현금배당금총액)은 **회사 하나에 한 값**이고 보통주·우선주로 나뉘어 "
              "공시되지 않는다. 종류별로 다른 것은 DPS 뿐이다.",
              "> 보통/우선 **배분값은 내지 않는다** — 종류별 발행주식수가 이 서식에 없어 "
              "`DPS × 주식수` 로 만든 값이 신고총액과 57.2% 만 5% 이내로 맞았다(2026-09-02 검산)."]
        _folded = d.get("empty_kind_rows_folded") or 0
        if _folded:
            L += [f"> 종류주식 칸이 비어 있는 줄 {_folded}개는 접었다 — DART 서식이 회사가 "
                  "안 쓴 종류 칸도 줄 수를 맞춰 내보내는 것이라, 그대로 두면 「같은 해에 "
                  "배당했는데 무배당」으로 읽힌다. **무배당 판정이 아니다.**"]
    elif d.get("annual_failed"):
        # 🔴 연간 질의만 실패한 것 — 「원장에 없다」가 아니라 **못 읽었다**다(260903 점검).
        L += ["", "> 🔴 **연간 원장을 읽지 못했다 (조회 실패).** 「이 표에 없다」도 「배당이 없다」도 "
              "아니라 **모른다**이다 — 잠시 뒤 다시 시도하거나 `dividend_disclosure` 로 실시간 확인하라."]
    else:
        L += ["", "> 이 회사의 연간 확정 배당 원장이 이 구간에 없다. "
              "「배당이 없다」가 아니라 「이 표에 없다」이다 — `dividend_disclosure` 로 실시간 확인하라."]

    qtr = [q for q in (d.get("quarterly") or []) if q.get("row_status") == "확정"]
    if qtr:
        L += ["", "### 원장 — 분기 (정기보고서 누적차분)", "",
              "| 사업연도 | 분기 | 누계 배당총액 | 그 분기분 | 이상 | 공시번호 |",
              "|---|---|---|---|---|---|"]
        for r in qtr:
            L.append(
                f"| {r['bsns_year']} | {r.get('q_label') or r.get('reprt_code')} | "
                f"{_won(r.get('cum_div_total_krw'))} | {_won(r.get('quarterly_div_krw'))} | "
                f"{r.get('anomaly') or '-'} | `{r.get('rcept_no') or '-'}` |")
        if any(r.get("anomaly") for r in qtr):
            L += ["", "> 🔴 `음수차분` 이 붙은 줄은 **누적이라는 전제가 깨진 구간**이다. "
                  "분기 발표 뒤 결산에서 배당이 하향된 사례가 실재한다 — 그 줄은 신뢰를 낮게 "
                  "잡고 `evidence` 로 원문을 확인하라."]
    elif d.get("quarterly_failed"):
        L += ["", "> 🔴 **분기 원장을 읽지 못했다 (조회 실패).** 「분기 확정 없음」이 아니라 **모른다**이다."]
    else:
        n_all = len(d.get("quarterly") or [])
        L += ["", f"> 원장 분기 확정 없음 (그 구간 {n_all}칸 모두 미산출·무배당·보고서없음). "
              "위 결정공시 표의 횟수가 **몇 번 배당했나**의 정본이다."]
    return "\n".join(L)


# ──────────────────────────────────────────────────────────────── screen ──
def _render_screen(year: int, cond: list[str], d: dict[str, Any], limit: int,
                    hist_years: list[int], hist: dict[str, list[int | None]] | None, ann_hi: int | None = None) -> str:
    """`hist=None` 은 이력열 **조회 실패**다(빈 dict 는 「셀 회사가 없다」) — 둘을 가른다."""
    rows = d.get("rows") or []
    matched = d.get("matched")
    n_uni = d.get("n_universe")
    uni = f"모집단 {n_uni}사" if n_uni is not None else "모집단 조회 실패"
    # 🔴 매칭 수·모집단 질의만 실패해도 예외로 죽거나 「None사」를 찍지 않는다 — 실은 행은
    #   실은 행대로 내고, 못 센 것은 못 셌다고 말한다(260903 점검: `len(rows) < None` 이
    #   TypeError 였다). 실은 수를 매칭 수로 읽히게 두지도 않는다.
    if matched is None:
        head = (f"**조건에 걸린 회사 수를 세지 못했다 (조회 실패)** — 아래 {len(rows)}사는 실은 "
                f"것일 뿐 전체 매칭 수가 아니다 ({uni})")
    else:
        head = f"**조건에 걸린 회사 {matched}사** ({uni} 중"
        if len(rows) < matched:
            head += f" · 아래에는 상위 {len(rows)}사만 실었다. 전부 보려면 `limit`을 올린다"
        head += ")"
    hist_label = "·".join(str(y - 2000) for y in hist_years) if hist_years else ""
    L = [f"## 배당 스크리닝 — FY{year}", "",
         f"_조건: {' · '.join(cond) if cond else '없음(배당 확정 전체)'}_",
         "",
         head,
         "",
         "### 이 표의 숫자를 읽는 기준",
         "- **단위**: DPS 주당 원 · 총액 원(KRW) · 배당성향 %",
         "- **금액 출처**: DART 정기보고서 `alotMatter` 사업보고서 — **확정치**",
         "- **횟수 출처**(`min_payments`·이력열): 결정공시 원문 — 실제 이사회 결의 건수. "
         + (f"FY{hist_years[0]}~{hist_years[-1]} 만 온전하다" if hist_years else "온전한 해가 없다"),
         "- **배당성향의 분모**: 공시 원문의 `(연결)현금배당성향(%)` 값을 그대로 싣는다 — "
         "**연결 기준이며 우리가 계산한 값이 아니다.**",
         "- **대상**: 보통주(`보통`·`미구분`) 행만. DPS 0원은 배당한 것이 아니므로 뺀다",
         "- **DPS**: 사업연도 안 결산기 DPS 의 합 — 결산기가 하나인 12월 결산 회사는 사업보고서 값 그대로, 반기·분기 결산 리츠는 결산기들의 합이다",
         "- **배당수익률**: FY" + str(year) + " 보통주 DPS ÷ 같은 회사 보통주 코드의 최신 종가 × 100 — 우리가 계산한 값이다(공시의 시가배당률이 아니다). 우선주 DPS 는 수익률에 쓰지 않는다. "
         "DPS 는 결산 당시 주식 기준이라 결산 뒤 분할·병합이 있었던 종목(`‡`)은 수익률이 주식 수 배율만큼 틀어질 수 있다 — 값은 고치지 않고 표시만 한다",
         "- **정렬**: " + ("배당수익률 큰 순(수익률 미상은 맨 뒤)" if d.get("sort") == "yield" else "배당총액 큰 순"),
         "",
         f"| 회사 | 종목코드 | DPS(FY{year}) | 종가(원) | 수익률(%) | 기준 주가일 | 배당총액(신고) | 배당성향 | 결정공시 이력({hist_label}) | 공시번호 |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    n_multi = n_copy = n_event = n_unknown = 0
    for r in rows:
        cell = "?" if hist is None else _history_cell(hist_years, hist.get(r["corp_code"]))
        n_per = r.get("n_periods") or 1
        dps_txt = _num(r.get("dps_krw"), "원", "{:,.0f}") + (f" ({n_per}결산기 합)" if n_per > 1 else "")
        copied = r.get("total_basis") == "ledger_copy"
        n_multi += n_per > 1
        n_copy += copied
        yld = r.get("yield_pct")
        event = bool(r.get("share_event"))
        n_event += event and yld is not None
        n_unknown += yld is None
        yld_txt = "수익률 미상" if yld is None else f"{yld:,.2f}{' ‡' if event else ''}"
        px_txt = "-" if r.get("price_krw") is None else f"{r['price_krw']:,.0f}"
        dd_txt = r.get("price_dd")
        dd_txt = f"{dd_txt[:4]}-{dd_txt[4:6]}-{dd_txt[6:]}" if dd_txt and len(dd_txt) == 8 else "-"
        L.append(f"| {r['name']} | `{r['ticker']}` | {dps_txt} | {px_txt} | {yld_txt} | {dd_txt} | "
                 f"{_won_short(r.get('div_total_krw'))}{' †' if copied else ''} | {_num(r.get('payout_pct'), '%')} | "
                 f"{cell} | `{r.get('rcept_no') or '-'}` |")
    if ann_hi is not None and year != ann_hi:
        L += ["", f"> ⚠️ 고른 사업연도 FY{year} 는 사업보고서가 있는 마지막 해(FY{ann_hi})가 아니다 — 수익률은 **과거 연도 DPS 를 최신 주가로 나눈 값**이다. 지금 사면 받는 배당률로 읽지 말 것."]
    if d.get("price_failed"):
        L += ["", "> 🔴 **최신 종가를 읽지 못했다 (조회 실패)** — 수익률 칸이 비어 있는 것은 「수익률이 없다」가 아니라 **모른다**이다. 잠시 뒤 다시 시도하라."]
    elif n_unknown and d.get("min_yield") is None:
        L += ["", f"> 수익률 미상 {n_unknown}사는 최신 종가가 서빙 기준일 이후로 없다(거래정지·상장폐지·신규 상장 등) — 0 으로 읽지 말 것."]
    if d.get("min_yield") is not None and d.get("n_noprice"):
        L += ["", f"> 주가가 없어 수익률 조건에서 빠진 회사 {d['n_noprice']}사 — 다른 조건은 통과했지만 수익률을 알 수 없어 `min_yield` 로 거를 수 없었다."]
    if n_event:
        L += ["", f"> ‡ {n_event}사는 DPS 결산일 뒤에 주식 수를 바꾸는 조정 이벤트(분할·병합·무상증자·감자 등)가 있었다 — 수익률이 그만큼 틀어졌을 수 있어 **표시만** 했다(수익률 순 위쪽이면 먼저 의심하라)."]
    if d.get("share_events_failed"):
        L += ["", "> 주식 수 변동 이벤트 확인(‡)을 하지 못했다 (조회 실패) — 표에 ‡ 가 없는 것이 이벤트가 없다는 뜻은 아니다."]
    if n_multi:
        L += ["", f"> {n_multi}사는 한 사업연도에 결산기가 둘 이상(반기·분기 결산)이라 DPS 가 **그 해 결산기 DPS 의 합**이다(`min_dps` 도 이 합에 건다)."]
    if n_copy:
        L += [f"> † {n_copy}사는 총액이 결산기 줄마다 같은데 DPS 는 달라 원장이 가장 늦은 결산기의 총액을 복사해 둔 꼴로 보고 총액을 더하지 않았다 — 표의 총액은 가장 늦은 결산기 하나분이라 그 해 실제 총액보다 작다."]
    if not rows and matched is not None:
        L += ["", "> 조건에 맞는 회사가 없다. 조건을 넓히거나 사업연도를 바꿔 보라. "
              "**「그런 회사가 없다」이지 「조회가 실패했다」가 아니다.**"]
    if hist is None:
        L += ["", "> 🔴 **결정공시 이력열을 읽지 못했다 (조회 실패).** `?` 는 「결의 없음」도 "
              "「상장 전」도 아니라 **모른다**이다 — 잠시 뒤 다시 시도하라."]
    L += ["", "> 이력열의 `-` 는 **상장 여부를 모른다**는 뜻이다 — 그 사업연도 말일 시점에 아직 "
          "상장 전이거나, 티커가 상장 관측표(`krx_listing`)에 없다. 0회로 읽지 말 것. "
          "`0` 은 상장 중인데 실제로 결의가 없었다는 뜻이다.",
          "> 총액은 **신고총액** 하나만 낸다 — 보통/우선 배분값은 종류별 발행주식수가 "
          "없어 검산에 실패해 내지 않는다. 회사 하나를 깊게 보려면 `dividend_disclosure`."]
    return "\n".join(L)


# ─────────────────────────────────────────────────────────────── market/sector ──
_MARKETS = ("KOSPI", "KOSDAQ")
_MARKET_LABEL = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}


def _render_agg(scope: str, key: str, d: dict[str, Any]) -> str:
    L = [f"## {key} — 확정 배당 집계 ({'업종 대분류' if scope == 'sector' else '시장'})", ""]
    L += _RULER
    L += ["", "| 사업연도 | 모집단 | 배당한 회사 | 배당총액 합 | 배당성향 평균 |",
          "|---|---|---|---|---|"]
    for r in d.get("rows") or []:
        L.append(f"| {r['bsns_year']} | {r['n_universe']}사 | {r['n_payers']}사 | "
                 f"{_won(r.get('div_total_krw'))} | {_num(r.get('payout_avg'), '%')} |")
    n_guard = sum(r.get("n_copy_guard") or 0 for r in d.get("rows") or [])
    if n_guard:
        L += ["", f"> 결산기가 둘 이상인 회사(반기·분기 결산 리츠)의 배당총액은 사업연도 안 결산기 총액의 합이다. 다만 총액이 결산기 줄마다 같은데 DPS 는 달라 원장이 가장 늦은 결산기 총액을 복사해 둔 꼴로 본 "
                  f"{n_guard}개 (회사·사업연도)는 더하지 않고 그 하나를 썼다 — 이 칸들의 총액은 실제보다 작다."]
    L += ["", "> **분모를 두 벌 낸다** — 모집단(그 해 표에 있는 회사 전부)과 배당한 회사. "
          "한 벌만 보면 「배당이 줄었다」와 「배당하는 회사가 줄었다」가 구별되지 않는다.",
          "> 배당성향 평균은 **단순평균**이다(시총가중 아님). 시총가중 배당수익률은 "
          "`price_multiple_data` 의 `div_yield` 를 보라 — 그건 기준이 다른 값이다."]
    return "\n".join(L)


def register_tools(mcp):

    @mcp.tool()
    async def dividend_data(
        company: str = "",
        scope: str = "firm",
        sector: str = "",
        year_from: int = 0,
        year_to: int = 0,
        bsns_year: int = 0,
        min_payout: float = -1,
        max_payout: float = -1,
        min_dps: float = -1,
        min_payments: int = 0,
        min_yield: float = -1,
        sort: str = "",
        quarterly_only: bool = False,
        limit: int = 50,
        format: str = "auto",
        market: str = "KOSPI",
    ) -> str:
        """desc: 확정 배당 — 회사 시계열 / 조건 스크리닝 / 시장·섹터 집계. DART 정기보고서(alotMatter) 전수 수집본(코스피 약 830사 + 코스닥 × 2020~, 매주 갱신 — 사업보고서가 아직 없는 올해는 1분기·반기 행만)과 결정공시 집계(온전한 해만 횟수)를 DB 에서 읽는다. DART 를 실시간 호출하지 않는다. 한 회사의 배당이 늘었는지, 여러 해의 주당배당금을 물으면 scope="firm" 기본 형식으로 조회하고 반환된 표시 도구를 같은 답변에서 호출한다. 명시적인 그림 요청은 format="chart". 채팅에서 선택할 수 있는 차트와 수치 표를 반환한다.
        when: 여러 해를 가로로 보거나(firm) · 조건으로 회사를 거르거나(screen — 「배당수익률 5% 이상」「코스피 배당수익률 상위」는 `min_yield`·`sort=yield`) · 시장·섹터를 볼 때(market/sector). 회사 하나를 깊게(정책신호·최신 미확정분·실시간 원문)는 `dividend_disclosure`. 시총가중 배당수익률·forward DPS·DY 는 `price_multiple_data`/`forward_estimates_data`.
        scope: `firm` 회사 하나(company 필요, 시계열+결정공시 횟수+**결의별 비고 원문 전문**) / `screen` 조건으로 거르기(bsns_year) / `market` 시장 전체(`market` 인자 — 기본 KOSPI) / `sector` 업종 대분류(sector 필요)
        rule: 금액(DPS·총액·배당성향)은 원장 `alotMatter` 확정치, **횟수**(min_payments·이력열)는 결정공시 원문 — 서로 다른 소스라 합치지 않는다. 결정공시는 온전한 해만 센다(그 밖은 `scope_incomplete` — 수집이 이어지면 해가 늘어난다). screen 의 기본 사업연도는 **사업보고서가 있는 마지막 해**다(올해 분기 행만 있는 해가 아니다). 총액은 신고총액 하나만(보통/우선 배분 불가). 비고(11번 「기타 투자판단과 관련한 중요사항」)는 **결의마다 전문을 그대로** 낸다 — 특별·기념배당, 감액배당 재원, 자기주식 제외 산정, 주총 갈음, 차등배당은 그 칸에만 적힌다. 파생 플래그는 힌트일 뿐이니 **원문을 읽고 판단하라.**
        min_yield: screen 전용. **배당수익률(%) 하한** — 그 해(`bsns_year`) 보통주 연 DPS ÷ 같은 회사 보통주 코드의 최신 종가 × 100(우리가 계산한 값 — 공시의 시가배당률이 아니다. 우선주 DPS 는 쓰지 않는다). 주가가 없는 종목은 수익률 미상이라 빠지고 그 수를 표 아래에 적는다. 거르기는 limit 으로 자르기 **전에** 그 해 모집단 전체에 건다. 사업보고서가 있는 마지막 해가 아닌 해를 고르면 「과거 연도 DPS 를 최신 주가로 나눈 값」이라고 경고한다.
        sort: screen 전용. 비우거나 `total` = 배당총액 큰 순(종전), `yield` = 배당수익률 큰 순(수익률 미상은 맨 뒤) — 배당총액 상위 limit 개 안에서만 줄 세우지 않고 **그 해 모집단 전체**에서 줄 세운 뒤 limit 으로 자른다. 비운 호출은 종전 순서이고 표에 수익률 칸이 덧붙을 뿐이다. 결산 뒤 분할·병합이 있었던 종목은 수익률이 틀어질 수 있어 `‡` 로 표시한다(값은 안 고친다).
        min_payments: screen 전용. **그 해에 실제로 결의된 배당 횟수**가 이 값 이상인 회사(결정공시 기준 — 원장 분기 빈칸 추정이 아니다). `quarterly_only=True` 는 `min_payments=2` 의 별칭(하위호환).
        market: `KOSPI`(기본) 또는 `KOSDAQ` — screen·market·sector 집계가 읽는 시장. 회사 하나(`firm`)는 회사 코드로 읽어 시장과 무관하다. 코스닥 원장은 2020~ 수집본이다.
        ref: dividend_disclosure, price_multiple_data, forward_estimates_data, screener, evidence
        """
        mk = (market or "KOSPI").strip().upper()
        if mk not in _MARKETS:
            return f"## market 값 오류 (`status=invalid`)\n\n> `market` 은 `KOSPI`(기본) 또는 `KOSDAQ` 이다. 받은 값: `{market}`"
        # 261018: 아래 `dd.*` 는 전부 **동기 DB 호출**이다. async 함수 안에서 그대로 부르면 질의가 끝날 때까지 서버 전체(다른 도구·/health)가
        #   멈춘다 — 연도 범위 질의만 평균 475ms(차가운 캐시 1.5초)였다. 스레드로 보내 루프를 비워 둔다.
        # screen 은 사업보고서가 있는 마지막 해(`latest_annual_year`)도 곧 필요하다 — 서로 입력이 필요 없는 두 읽기라 함께 보낸다(풀 왕복 하나 절약).
        if scope == "screen":
            rng, ann_hi = await asyncio.gather(asyncio.to_thread(dd.year_range, mk), asyncio.to_thread(dd.latest_annual_year, mk))
        else:
            rng, ann_hi = await asyncio.to_thread(dd.year_range, mk), None
        if rng is None:
            return "## 배당 원장 DB 조회 실패 (`status=db_error`)\n\n> 일시 장애일 수 있다. 잠시 뒤 다시."
        lo, hi = rng
        y0 = year_from or lo
        y1 = year_to or hi

        if scope == "market":
            data = await asyncio.to_thread(dd.aggregate_history, "market", _MARKET_LABEL[mk], y0, y1, mk)
            if data.get("status") != "ok":
                return "## 시장 배당 집계 조회 실패 (`status=db_error`)"
            return as_pretty_json(data) if format == "json" else _render_agg("market", _MARKET_LABEL[mk], data)

        if scope == "sector":
            if not sector:
                names = await asyncio.to_thread(dd.sector_list)
                return ("## 섹터를 지정하라 (`status=invalid`)\n\n"
                        + "\n".join(f"- {s}" for s in names))
            data = await asyncio.to_thread(dd.aggregate_history, "sector", sector, y0, y1, mk)
            if data.get("status") != "ok":
                return "## 섹터 배당 집계 조회 실패 (`status=db_error`)"
            if not data.get("rows"):
                return (f"## {sector} — 해당 없음 (`status=not_found`)\n\n"
                        "> 그 섹터로 잡힌 회사가 이 표에 없다. 섹터 이름을 확인하라.")
            return as_pretty_json(data) if format == "json" else _render_agg("sector", sector, data)

        if scope == "screen":
            # 261019: 연간 확정치(사업보고서)만 거르는 화면이다 — 기본 연도는 사업보고서가 있는 마지막 해.
            #   원장이 매주 갱신되며 올해 1분기·반기 행이 먼저 들어오므로 `hi`(모든 보고서 기준)를 쓰면 빈 결과가 난다.
            if ann_hi is None:
                return "## 배당 원장 DB 조회 실패 (`status=db_error`)\n\n> 일시 장애일 수 있다. 잠시 뒤 다시."
            year = bsns_year or ann_hi
            if not (lo <= year <= hi):
                return (f"## 사업연도 범위 밖 (`status=invalid`)\n\n"
                        f"> 이 표가 담고 있는 구간은 **FY{lo}~FY{hi}** 다(사업보고서 기준 FY{lo}~FY{ann_hi}).")
            if year > ann_hi:
                return (f"## FY{year} 사업보고서 아직 없음 (`status=invalid`)\n\n"
                        f"> 스크리닝은 연간 확정치(사업보고서)로 거른다 — 사업보고서가 있는 해는 **FY{lo}~FY{ann_hi}** 다. "
                        f"FY{year} 는 분기 보고서(1분기·반기 등) 행만 실려 있다. 그 해 분기 배당은 `scope=firm`(분기 표)이나 "
                        "`dividend_disclosure`(실시간) 로 본다.")
            mp = min_payments if min_payments > 0 else (2 if quarterly_only else None)
            if sort not in dd.SORTS:
                return (f"## sort 값 오류 (`status=invalid`)\n\n> `sort` 는 비우거나 `total`(배당총액 큰 순) · `yield`(배당수익률 큰 순) 중 하나다. 받은 값: `{sort}`")
            yield_mode = min_yield >= 0 or sort == "yield"
            # 261022: 수익률의 분모 — 서빙 기준일(DB 의 최신 거래일) 이후 종가만 쓴다. 비운 호출은 이 기준일을 못 읽어도 종전대로 답한다(수익률 칸만 비어 「모른다」로 나간다).
            from open_proxy_mcp.services.price_multiple_data import _serving_price_dd
            price_dd = await _serving_price_dd()
            if yield_mode and not price_dd:
                return ("## 주가 기준일을 읽지 못했다 (`status=db_error`)\n\n> 배당수익률은 최신 종가가 있어야 셀 수 있다. 일시 장애일 수 있다 — 잠시 뒤 다시. "
                        "**수익률이 없다는 뜻이 아니라 모른다는 뜻이다.**")

            cond = []
            if min_payout >= 0:
                cond.append(f"배당성향 ≥ {min_payout}%")
            if max_payout >= 0:
                cond.append(f"배당성향 ≤ {max_payout}%")
            if min_dps >= 0:
                cond.append(f"DPS ≥ {min_dps:,.0f}원")
            if mp:
                cond.append(f"그 해 배당 {mp}회 이상 (결정공시)")
            if min_yield >= 0:
                cond.append(f"배당수익률 ≥ {min_yield:g}% (FY{year} 보통주 DPS ÷ 최신 종가)")
            if sort == "yield":
                cond.append("정렬: 배당수익률 큰 순")
            if sector:
                cond.append(f"섹터 {sector}")

            lim = max(1, min(limit, 300))
            # 온전한 해 목록(`payment_scope_years`)은 거른 결과와 무관하다 — 거르는 질의와 함께 보낸다(아래 이력 질의가 쓴다).
            data, complete = await asyncio.gather(
                asyncio.to_thread(
                    dd.screen,
                    year,
                    min_payout=min_payout if min_payout >= 0 else None,
                    max_payout=max_payout if max_payout >= 0 else None,
                    min_dps=min_dps if min_dps >= 0 else None,
                    min_payments=mp,
                    sector=sector,
                    limit=lim,
                    min_yield=min_yield if min_yield >= 0 else None,
                    sort=sort,
                    price_dd=price_dd,
                    market=mk,
                ),
                asyncio.to_thread(dd.payment_scope_years, mk),
            )
            if data.get("status") == "scope_incomplete":
                cy = data.get("complete_years") or []
                return (f"## FY{year} 결정공시 집계 미완 (`status=scope_incomplete`)\n\n"
                        f"> `min_payments` 는 결정공시가 온전한 해만 쓸 수 있다 — "
                        f"**FY{min(cy)}~FY{max(cy)}** (그 밖 해는 결의 누락 구간).")
            if data.get("status") == "price_unavailable":
                return ("## 주가 기준일을 읽지 못했다 (`status=db_error`)\n\n> 배당수익률은 최신 종가가 있어야 셀 수 있다. 잠시 뒤 다시.")
            if data.get("status") != "ok":
                return "## 배당 스크리닝 조회 실패 (`status=db_error`)"

            hist_years = list(range(min(complete), max(complete) + 1)) if complete else []
            pairs = [(r["corp_code"], r["ticker"]) for r in (data.get("rows") or [])]
            # None = 이력 질의 실패(렌더가 「모른다」로 낸다) · {} = 셀 회사가 없다.
            # 261022: 수익률 칸(비운 호출만 — 수익률 모드는 SQL 이 이미 붙인다)·결산 뒤 주식 수 변동 표시·결정공시 이력은 서로 입력이 필요 없다 — 함께 보낸다.
            _hist_q = (asyncio.to_thread(dd.payment_history, pairs, hist_years[0], hist_years[-1])
                       if pairs and hist_years else asyncio.sleep(0, {}))
            if yield_mode:
                data["price_failed"] = False
                hist, _ = await asyncio.gather(_hist_q, asyncio.to_thread(dd.flag_share_events, data, year))
            else:
                hist, _, _ = await asyncio.gather(_hist_q, asyncio.to_thread(dd.attach_prices, data, price_dd),
                                                  asyncio.to_thread(dd.flag_share_events, data, year))

            if format == "json":
                return as_pretty_json({"status": "ok", "data": data, "conditions": cond,
                                       "bsns_year": year, "payment_history": hist,
                                       "payment_history_failed": hist is None,
                                       "payment_history_years": hist_years, "latest_annual_year": ann_hi})
            return _render_screen(year, cond, data, lim, hist_years, hist, ann_hi)

        # scope == firm
        if not company:
            return "## 회사를 지정하라 (`status=invalid`)\n\n> `company` 에 회사명이나 종목코드."
        from open_proxy_mcp.services.price_multiple_data import _resolve_listed
        corp, early = await _resolve_listed(company)
        if early:
            return as_pretty_json(early) if format == "json" else (
                "## 회사 식별 모호 (`status=ambiguous`)\n\n"
                + "\n".join(f"- {c.get('corp_name')} `{c.get('stock_code')}`"
                            for c in early["data"]["candidates"]))
        if not corp:
            # 261018: 다른 도구와 같은 정본 안내(사명 변경 행선지·종목코드 탈출구·회사 명부 기준 시각). 종전엔 제목 한 줄뿐이었다.
            from open_proxy_mcp.services.company import COMPANY_LOOKUP_NEXT_ACTION, company_not_found_warning
            warn = company_not_found_warning(company, listed_only=True)
            if format == "json":
                return as_pretty_json({"status": "not_found", "subject": company, "warnings": [warn],
                                       "next_actions": [COMPANY_LOOKUP_NEXT_ACTION]})
            return f"## '{company}' 을(를) 찾지 못했다 (`status=not_found`)\n\n> {warn}\n\n다음: {COMPANY_LOOKUP_NEXT_ACTION}"
        # 261021: 원장 시계열(`firm_history`)과 결정공시 횟수(`payment_counts`)는 서로 입력이 필요 없다 — 차례로 기다리던 두 DB 왕복을 동시에 보낸다.
        data, pay = await asyncio.gather(
            asyncio.to_thread(dd.firm_history, corp.get("corp_code", ""), y0, y1),
            asyncio.to_thread(dd.payment_counts, corp.get("corp_code", ""), y0, y1, **({"year_to_explicit": True} if year_to else {})),
        )
        # 261021: 비고(remarks)를 콜드 보관본으로 옮긴 행은 DB 가 NULL — 그 회사의 서빙본 행으로 채운다(NULL 이 없으면 아무것도 읽지 않는다).
        pay = await dd.fill_remarks_from_cold(pay, corp.get("corp_code", ""))
        if data.get("status") != "ok":
            return "## 배당 원장 조회 실패 (`status=db_error`)"
        if format == "json":
            return as_pretty_json({"status": "ok", "subject": corp.get("corp_name"),
                                   "data": data, "payment_counts": pay})
        name = corp.get("corp_name", company)
        text = _render_firm(name, corp.get("stock_code", "-"), data, pay)
        if format == "auto" and scope == "firm":
            periods = {r["bsns_year"] for r in data.get("annual") or []
                       if r.get("row_status") == "확정" and r.get("dps_krw") is not None}
            if len(periods) >= 2:
                from ._charts import with_trend_view

                return await with_trend_view(text, "dividend_data", {"subject": name, "data": data})
        return text
