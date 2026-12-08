"""screener public tool — 범용 공시 스크리너 / 아침 공시 디제스트.

무인자 호출 = 오늘 아침 디제스트(전체시장 · 직전영업일 이후 · 핵심 프리셋 · scan only).
"""

from __future__ import annotations

import json
from typing import Any

from open_proxy_mcp.services.tax_screen import TaxFilters
from open_proxy_mcp.services.contracts import as_pretty_json
from open_proxy_mcp.services.disclosure_flow import build_flow_payload
from open_proxy_mcp.services.screener import build_pattern_screen, build_screener_payload, build_welfare_fund_screen, pattern_types
from open_proxy_mcp.services.control_severance import provision_lines
from open_proxy_mcp.services.governance_patterns import governance_detail_lines
from open_proxy_mcp.services.seat_wording import seat_lines

# ── 렌더 헬퍼 ──────────────────────────────────────────────────────────

def _cap(n: int | None) -> str:
    """시총(원) → 사람이 읽는 한글 단위."""
    if not n:
        return "시총 –"
    if n >= 1_0000_0000_0000:  # 1조
        return f"{n/1_0000_0000_0000:.1f}조"
    if n >= 1_0000_0000:  # 1억
        return f"{n/1_0000_0000:,.0f}억"
    return f"{n:,}원"


def _cap_label(n: int | None) -> str:
    """카드 머리의 시총 — 「시총」 이름표를 늘 붙인다(`42.0조` 만 있으면 계약금액으로 읽힌다)."""
    c = _cap(n)
    return c if c.startswith("시총") else f"시총 {c}"


def _won(n) -> str:
    if n in (None, "", 0):
        return "–"
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    if abs(n) >= 1_0000_0000_0000:
        return f"{n/1_0000_0000_0000:.2f}조원"
    if abs(n) >= 1_0000_0000:
        return f"{n/1_0000_0000:,.0f}억원"
    return f"{n:,}원"


def _pct(v) -> str:
    if v in (None, ""):
        return "–"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return f"{v}"
    # <1% 값(자사주 시총대비 등)은 1자리면 0.0%로 뭉개져 분모가 안 읽힘 → 2자리 적응형.
    return f"{f:.2f}%" if 0 < abs(f) < 1 else f"{f:.1f}%"


# 단계/유형 이모지(폰 훑기 가독성)
_TYPE_ICON = {
    "order": "📦", "treasury": "🏦", "dividend": "💰", "dilutive": "🧬",
    "agm_notice": "🗳️", "ownership5": "📊", "insider10": "👤",
    "earnings": "📈", "agm_result": "✅", "restructuring": "🔀",
    "stake_deal": "🤝", "control_change": "👑", "litigation": "⚖️",
}

_DETAIL_BADGE = {
    "parsed": "", "partial": " ⚠부분", "unparsed_image": " 🖼️이미지(원문확인)",
    "no_data": " (무자료)", "error": " (조회실패)", "skipped": " (캡초과)",
    "scan_only": "",
}


_AMEND_MD_ROWS = 3      # md 카드에 그리는 바뀐 칸 수 — 나머지는 개수만, 전체는 json `amendment.rows`
_AMEND_MD_CELL = 60     # 칸 글자 상한 — 넘으면 `…` 를 붙인다(잘랐다는 표시를 남긴다)
_AMEND_SIGN = {"added": "(추가)", "deleted": "(삭제)"}


def _amend_cell(s: str) -> str:
    v = " / ".join((s or "").split("\n")) or "-"
    return v if len(v) <= _AMEND_MD_CELL else v[:_AMEND_MD_CELL] + "…"


def _amend_lines(card: dict) -> list[str]:
    """정정 카드의 「무엇이 바뀌었나」 — 회사가 붙인 비교표를 칸 글 그대로 옮긴다."""
    a = card.get("amendment") or {}
    if not a:
        return []
    st = a.get("status")
    if st in ("skipped", "error"):
        return [f"    - 정정 비교표 못 읽음 ({a.get('note', st)}) — 원문 링크로 확인"]
    head = []
    if a.get("reason"):
        head.append(f"정정사유 「{_amend_cell(a['reason'])}」")
    if a.get("original_filed_date") or a.get("original_filed"):
        head.append(f"원공시 {a.get('original_filed_date') or a['original_filed']}")
    rows = a.get("rows") or []
    if st == "parsed":
        head.append(f"바뀐 칸 {a.get('row_count', len(rows))}개")
    out = [f"    - 🔁 {' · '.join(head)}"] if head else []
    if st != "parsed":
        out.append(f"    - _{a.get('note', '')}_")
        return out
    for r in rows[:_AMEND_MD_ROWS]:
        sign = _AMEND_SIGN.get(r.get("change"), "")
        name = " · ".join(x for x in (r.get("section"), r.get("item")) if x)
        out.append(f"        - {_amend_cell(name)}: {_amend_cell(r.get('before'))} → "
                   f"{_amend_cell(r.get('after'))} {sign}".rstrip())
    more = a.get("row_count", len(rows)) - min(len(rows), _AMEND_MD_ROWS)
    if more > 0:
        out.append(f"        - 그 밖에 {more}칸 — 전체는 `format=\"json\"` 의 `amendment.rows`")
    return out


_GAP_METRIC_LABEL = (("revenue", "매출"), ("operating_profit", "영업이익"), ("net_income_controlling", "지배순이익"))
#: 2026-08-01 이후 소각 카드 151건: 공시 금액÷주식수가 그날 종가의 ±20% 안인 것은 77건뿐이다(낮은 쪽 29 · 높은 쪽 45).
_TREASURY_FOOTNOTE = ("🏦 자기주식 카드의 「시총대비」 = 공시 금액 ÷ 보통주 시총(최신 거래일). 소각 카드의 금액은 공시의 소각예정금액이라 "
                      "장부가(취득가)인 경우가 많고, 그러면 소각 주식수 비율과 다르다 — 주식수·발행주식 대비는 `treasury_share`")
_GAP_FOOTNOTE = ("📈 컨센서스 대비 = (잠정 − 예상) ÷ |예상|. 예상은 공시일 **전** 가장 최근 주간 컨센서스 스냅샷 — "
                 "DART 공시가 아니다. 한쪽이 빈 지표·출처는 `provisional_earnings` 에 있다")


def _gap_lines(card: dict) -> list[str]:
    """실적 카드의 「컨센서스 대비」 한 줄(details=true). 계산은 `provisional_earnings` 가 했다 — 옮겨 적기만 한다.
    맞대지 못한 카드(월간·커버리지 밖·이력 밖·장애·연결/별도 불일치)엔 줄을 붙이지 않는다(261018 결정)."""
    if card["type"]["code"] != "earnings":
        return []
    f = card.get("detail_fields") or {}
    g = f.get("consensus_gap") or {}
    if not g:
        return []
    if g.get("status") == "ok":   # 카드에는 맞댄 것만 온다(`_card_gap`) — 그래도 한 번 더 본다
        parts = []
        for key, label in _GAP_METRIC_LABEL:
            c = (g.get("metrics") or {}).get(key)
            if not c:
                continue
            # 원값에서 한 번만 반올림 — 저장된 `gap_pct`(소수 둘째)를 다시 깎으면 −5.4478% 가 −5.5% 로 찍힌다
            gap = (f"{c['diff_krw'] / abs(c['consensus_krw']) * 100:+.1f}%" if c.get("gap_pct") is not None
                   else f"{_won(c.get('diff_krw'))} 차")
            loss = "·적자 예상 대비" if c.get("gap_caveat") else ""
            parts.append(f"{label} {gap}(예상 {_won(c.get('consensus_krw'))}{loss})")
        if not parts:
            return []
        return [f"    - 컨센서스 대비 {' · '.join(parts)} — 공시 {g.get('lag_days')}일 전 {g.get('as_of')} 스냅샷"]
    return []


def _detail_line(card: dict) -> str | None:
    """유형별 핵심필드 한 줄(details=true일 때)."""
    f = card.get("detail_fields") or {}
    tc = card["type"]["code"]
    if not f:
        return None
    if tc == "order":
        parts = [f"계약금액 {_won(f.get('amount_won'))}"]
        if f.get("conditional_amount_won"):
            parts[0] += (" (전액 조건부)" if not f.get("confirmed_amount_won")
                         else f" (이 중 조건부 {_won(f['conditional_amount_won'])})")
        if f.get("revenue_ratio_pct") is not None:
            parts.append(f"매출대비 {_pct(f['revenue_ratio_pct'])}")
        if f.get("counterparty"):
            parts.append(f"상대 {f['counterparty']}")
        return " · ".join(parts)
    if tc == "treasury":
        parts = [f"금액 {_won(f.get('amount_won'))}"]
        # 분모 항상: 시총대비% — 추출기가 안 주면 amount ÷ 시총(일별 시세 저장분 최신 거래일, 이미 카드에 부착)으로 파생.
        ratio = f.get("mktcap_ratio_pct")
        if ratio is None and f.get("amount_won") and card.get("mktcap_won"):
            ratio = round(f["amount_won"] / card["mktcap_won"] * 100, 2)
        if ratio is not None:
            parts.append(f"시총대비 {_pct(ratio)}")
        if f.get("is_cancellation"):
            parts.append("소각")
        return " · ".join(parts)
    if tc == "dividend":
        parts = []
        if f.get("dps_won") is not None:
            parts.append(f"DPS {_won(f['dps_won'])}")
        if f.get("payout_ratio_pct") is not None:
            parts.append(f"성향 {_pct(f['payout_ratio_pct'])}")
        if f.get("record_date"):
            parts.append(f"기준일 {f['record_date']}")
        return " · ".join(parts) or None
    if tc == "dilutive":
        parts = [f"규모 {_won(f['amount_won'])}"] if f.get("amount_won") else []
        if f.get("allocation"):
            parts.append(f"배정 {f['allocation']}")
        if f.get("dilution_pct") is not None:
            parts.append(f"희석 {_pct(f['dilution_pct'])}")
        if f.get("reduction_ratio_pct") is not None:
            parts.append(f"감자비율 {_pct(f['reduction_ratio_pct'])}")
        if parts and f.get("matched_rcept_no"):
            # DART 구조화 응답은 정정되면 최신 정정본만 남긴다 — 이 카드의 값이 어느 접수의 것인지 밝힌다.
            parts.append(f"값은 뒤에 접수된 정정본 기준(접수번호 {f['matched_rcept_no']})")
        return " · ".join(parts) or None
    if tc == "agm_notice":
        titles = f.get("agenda_titles") or []
        if titles:
            head = "; ".join(titles[:3])
            total = max(f.get("agenda_count") or 0, len(titles))   # titles 는 12건에서 잘린다 — 수는 원래 건수로
            more = f" 외 {total-3}건" if total > 3 else ""
            return f"안건 {head}{more}"
        if f.get("agenda_status") == "undetermined":
            return "안건 미정(결의 단계 — 확정 시 정정 공시)"
        return f"안건 {f.get('agenda_count','?')}건" if f.get("agenda_count") else None
    if tc == "control_change":
        kind = f.get("control_kind")
        if kind in ("change", "transfer_contract"):
            arrow = "→" if kind == "change" else "→(예정)"
            head = f"{f.get('holder_before') or '?'} {arrow} {f.get('holder_after') or '?'}" if f.get("holder_before") \
                else f"{'변경후' if kind == 'change' else '변경예정'} {f.get('holder_after') or '?'}"
            parts = [head + (f" {f['stake_after_pct']}%" if f.get("stake_after_pct") else "")]
            if f.get("amount"):
                parts.append(f"대금 {f['amount']}원")
        elif kind == "pledge_contract":
            parts = [f"담보 {f.get('pledgor') or '?'}"]
            if f.get("stake_if_executed_pct"):
                parts.append(f"실행시 지분 {f['stake_if_executed_pct']}%")
        else:
            parts = ["계약 해제·취소" + (f" — {f['reason'][:40]}" if f.get("reason") else "")]
        if f.get("on"):
            parts.append(f.get("on"))
        return " · ".join(parts)
    if tc == "ownership5":
        parts = []
        if f.get("holder"):
            parts.append(f"보유자 {f['holder']}")
        if f.get("stake_pct") is not None:
            parts.append(f"지분 {_pct(f['stake_pct'])}")
        if f.get("purpose"):
            parts.append(f"목적 {f['purpose']}")
        return " · ".join(parts) or None
    if tc == "earnings":
        parts = []
        if f.get("fiscal_year"):
            if f.get("period_kind") == "annual":
                parts.append(f"{f['fiscal_year']} 사업연도 결산 잠정치")
            elif f.get("period_kind") == "month" and f.get("period_month"):
                # 한 달짜리 공시(월 매출·판매량)에 「3분기」를 붙이면 9월 실적이 분기 실적으로 읽힌다 —
                # `provisional_earnings` md 와 같은 「9월(월간)」 꼴(261018).
                parts.append(f"{f['fiscal_year']}년 {f['period_month']}월(월간)")
            elif f.get("fiscal_quarter"):
                parts.append(f"{f['fiscal_year']} 사업연도 {f['fiscal_quarter']}분기")
        if f.get("period"):
            per = f["period"]
            if per.get("start") and per.get("end"):
                parts.append(f"기간 {per['start']}~{per['end']}")
        if f.get("revenue_krw") is not None:
            parts.append(f"매출 {_won(f['revenue_krw'])}")
        if f.get("operating_profit_krw") is not None:
            parts.append(f"영업이익 {_won(f['operating_profit_krw'])}")
        if f.get("comparison_basis"):
            parts.append(f["comparison_basis"])
        return " · ".join(parts) or None
    return None


def _coverage_block(p: dict[str, Any]) -> list[str]:
    """「이 응답이 못 본 것」 — 불완전한 스캔 코드를 사람이 읽는 문장으로.

    한 곳에서만 만든다(service 와 renderer 가 각자 조립하면 한 화면에 두 번 찍힌다).
    그리고 **매칭 0건일 때도** 나와야 한다 — 스캔이 잘려서 0건인데 「새 공시 없음」만 보이면
    그게 가장 나쁜 침묵이다.
    """
    cut = [c for c in (p.get("coverage") or []) if not c.get("complete")]
    if not cut:
        return []
    out = ["", "### 이 응답이 못 본 것"]
    for c in cut:
        why = (f"DART 오류 {c['error']}" if c.get("error")
               else f"페이지 상한 {c['fetched_pages']}/{c['total_pages']}")
        saw = (f"본 접수일 {c['seen_from']}~{c['seen_to']}"
               if c.get("seen_from") else "받은 행 없음")
        hole = f" · 빠진 페이지 {c['missing_pages']}" if c.get("missing_pages") else ""
        out.append(f"- `{c['code']}` — {why} · {saw}{hole}")
    out.append("- 기간을 나눠 두 번 부르면 그만큼 더 본다. "
               "위 접수일 범위는 **실제로 받은 행**의 범위이지 창 전체가 아니다.")
    return out


def _render_digest(payload: dict[str, Any]) -> str:
    p = payload
    if p.get("status") == "needs_input":
        # 260918: 유니버스를 못 읽으면 조회하지 않고 되묻는다 — 시장 전체 결과를 대신 내지 않는다.
        L = ["# 📬 공시 디제스트 — 조회하지 않음", "", f"> ❓ {p.get('question', '')}", ""]
        return "\n".join(L + [f"- {w}" for w in p.get("warnings", [])])
    period = p.get("period", {})
    uni = p.get("universe", {})
    counts = p.get("counts", {})
    as_of = (p.get("as_of") or "")[:16].replace("T", " ")

    # 헤더
    lines = [f"# 📬 공시 디제스트 · {as_of} KST", ""]
    span = f"{period.get('bgn_de','')}~{period.get('end_de','')}"
    pg = p.get("paging", {})
    _matched = pg.get("matched", counts.get("hits", 0))
    _ret = pg.get("returned", counts.get("returned", 0))
    _off = pg.get("offset", 0)
    head = f"**{uni.get('label','전체시장')}** · 기간 `{span}` · 스캔 {counts.get('scanned',0):,}건 → **{_matched}건 포착**"
    if _ret != _matched:
        head += f" · 이 중 {_off+1}~{_off+_ret}번째를 아래 싣는다"
    lines.append(head)
    lines.append("")

    # 조회실패 vs 신규없음 구분
    if p.get("status") == "error":
        lines.append("> ⚠️ **조회 실패** — DART 응답 오류로 스캔이 완료되지 않았다. 아래 경고 참조.")
        for w in p.get("warnings", []):
            lines.append(f"> - {w}")
        return "\n".join(lines)

    if p.get("no_new"):
        _cut = [c for c in (p.get("coverage") or []) if not c.get("complete")]
        lines.append("> ✨ **새 공시 없음** — 지정 기간·유형·유니버스에서 신규 공시가 없다."
                     + (" (조회는 정상)" if not _cut else " **다만 스캔이 온전하지 않았다 — 아래 참조.**"))
        lines += _coverage_block(p)
        if p.get("warnings"):
            lines.append("")
            lines += [f"- {w}" for w in p["warnings"]]
        lines.append("")
        lines.append(f"_다음 실행 커서: `{p.get('next_cursor','')}`_")
        return "\n".join(lines)

    if p.get("status") == "partial":
        lines.append("> ⚠️ 부분 결과 — 일부 코드 스캔이 중단됐다(아래 경고). 포착분만 표시.")
        lines.append("")

    # 유형별 그룹 카드
    hits = p.get("hits", [])
    by_type: dict[str, list[dict]] = {}
    for h in hits:
        by_type.setdefault(h["type"]["code"], []).append(h)

    # 유형 표시 순서 = 첫 등장 순(이미 시총순 정렬됨)
    seen: list[str] = []
    for h in hits:
        if h["type"]["code"] not in seen:
            seen.append(h["type"]["code"])

    gap_any = False   # 컨센서스 대비 줄이 한 장이라도 있으면 각주를 한 번 단다
    for tc in seen:
        rows = by_type[tc]
        icon = _TYPE_ICON.get(tc, "•")
        label = rows[0]["type"]["label"]
        lines.append(f"## {icon} {label} ({len(rows)})")
        for h in rows:
            corr = "🔁[정정] " if h.get("is_correction") else ""
            stage = h.get("stage", "")
            cap = _cap_label(h.get("mktcap_won"))
            code = h.get("stock_code") or "–"
            name = h.get("corp_name", "")
            title = h.get("title", "")
            # 카드 헤드라인 — 자기주식은 취득·처분·소각·신탁(체결·해지)을, 자회사 공시는 그 사실을 머리에 적는다
            head = f"- {corr}**{name}** `{code}` · {cap} · _{stage}_"
            if h.get("flr_nm") and h.get("type", {}).get("code") in {"tender_offer", "proxy_solicitation"}:
                # 공개매수·권유는 **누가 냈는지**가 핵심이다(신고서·결과보고서=공개매수자, 의견표명서=대상회사).
                head += f" · 제출인 {h['flr_nm']}"
            if h.get("treasury_action"):
                head += f" · 자기주식 {h['treasury_action']}"
            if h.get("subsidiary_matter"):
                head += " · 자회사 공시"
            lines.append(head)
            if h.get("interpretation") == "discovery_only" and title:
                # 발견 전용 카드는 값을 뽑지 않는다 — **공시명이 곧 내용**이다(임상 단계·대상, 어느 특수관계인과의 무슨 거래인지가 제목 괄호에 있다).
                lines.append(f"    - 공시명: {' '.join(title.split())}")
            off = h.get("offeror")
            if off:
                # 누가 제안했나 — 제출인이 아니라 신고서 요약정보 칸 그대로(의견표명서의 제출인은 대상회사다).
                who = ", ".join(
                    f"{o['name']}" + (f"({o['type']})" if o.get("type") else "") + (f" · {o['relation_to_target']}" if o.get("relation_to_target") else "")
                    for o in off.get("offerors", [])[:3])
                purpose = f" · 목적 {'·'.join(off['purpose'])}" if off.get("purpose") else ""
                lines.append(f"    - 공개매수자: {who}{purpose}" + (" _(같은 회사의 신고서에서)_" if off.get("inferred") else ""))
            # 상세 한 줄(details)
            dl = _detail_line(h)
            badge = _DETAIL_BADGE.get(h.get("detail_status", ""), "")
            if dl:
                lines.append(f"    - {dl}{badge}")
            elif h.get("subsidiary_matter") and h.get("detail_note"):
                lines.append(f"    - _{h['detail_note']}_")
            elif badge and h.get("detail_status") not in ("scan_only", "parsed"):
                lines.append(f"    - _{title}_{badge}")
            for c in h.get("companions") or []:
                lines.append(f"    - 같은 날 접수된 {c.get('subtype', '')} 공시 1건을 이 카드에 묶었다: "
                             f"[DART]({c.get('dart_url', '')}) `{c.get('rcept_no', '')}`")
            gap = _gap_lines(h)
            gap_any = gap_any or bool(gap)
            lines.extend(gap)
            lines.extend(_amend_lines(h))
            # 링크
            dart = h.get("dart_url", "")
            link = f"    - [DART]({dart})" if dart else ""
            if h.get("suggested_tool"):
                link += f" · `{h['suggested_tool']}`"
            if link.strip():
                lines.append(link)
        lines.append("")

    # 푸터
    foot = []
    if p.get("paging", {}).get("has_more"):
        foot.append(f"전체 {p['paging']['matched']}건 중 {p['paging']['returned']}건만 실었다 — "
                    f"이어받기 `offset={p['paging']['next_offset']}`")
    if counts.get("truncated_details"):
        foot.append("details 캡 초과분 존재")
    if counts.get("truncated_scan"):
        # 「상한 도달」 여섯 글자로는 **무엇이 빠졌는지**를 알 수 없다 — 어느 코드가 몇 페이지 중
        # 몇을 봤고 어느 날짜부터 안 보이는지까지 적는다(json 에만 있으면 사람은 못 본다).
        foot.append("스캔 페이지 상한 도달")
    if counts.get("deduped_away"):
        foot.append(f"정정본이 원본을 대체한 건 {counts['deduped_away']}건")
    if counts.get("companion_merged"):
        foot.append(f"같은 결의의 기준일 공시를 배당 카드에 묶은 건 {counts['companion_merged']}건(각 카드에 접수번호)")
    if foot:
        lines.append("> " + " · ".join(foot))
    if gap_any:
        lines.append(f"> {_GAP_FOOTNOTE}")
    if any((h.get("detail_fields") or {}).get("amount_won") for h in by_type.get("treasury", [])):
        lines.append(f"> {_TREASURY_FOOTNOTE}")
    lines += _coverage_block(p)
    if p.get("warnings"):
        lines.append("")
        lines.append("### 유의")
        lines += [f"- {w}" for w in p["warnings"]]
    lines.append("")
    lines.append(f"_다음 실행 커서: `{p.get('next_cursor','')}` · DART {p.get('usage',{}).get('dart_api_calls','?')}콜_")
    return "\n".join(lines)


# ── 흐름 보기 (공시 원장 합산, 260918) ─────────────────────────────────

_FLOW_WORDS = {"flow", "흐름", "흐름보기", "업종별", "업종흐름", "평소대비", "추이"}
_FLOW_ROWS_INDUSTRY = 25
_FLOW_ROWS_COVERAGE = 20


def _is_flow(view: str) -> bool:
    return (view or "").strip().lower().replace(" ", "") in _FLOW_WORDS


def _times(v) -> str:
    return f"{v:.1f}배" if v is not None else "–"


def _corr_delta(r: dict[str, Any]) -> str:
    """누적 수주의 정정 증감 칸 — 「+26억원 (40/72)」. 괄호 = 정정 표에 계약금액이 있던 정정 수/정정 수."""
    if not r.get("corrections"):
        return "–"
    d = r.get("correction_delta_krw")
    head = "–" if d is None else ("±0" if d == 0 else ("+" if d > 0 else "−") + _won(abs(d)))
    return f"{head} ({r.get('corrections_read', 0)}/{r['corrections']})"


def _cnt(v) -> str:
    return f"{v:.1f}건" if v is not None else "–"


def _flow_table(lv: dict[str, Any], kind: str, max_rows: int | None) -> list[str]:
    is_order = kind == "order"
    if is_order:
        L = ["| 업종 | 새 계약 | 평소(같은 일수) | 평소 대비 | 금액 합 (확인 건수) | 평균 매출 대비 | 정정 | 해지 |",
             "|---|---|---|---|---|---|---|---|"]
    else:
        L = ["| 업종 | 새 공시 | 평소(같은 일수) | 평소 대비 | 금액 합 (확인 건수) | 세부 | 정정 |",
             "|---|---|---|---|---|---|---|"]
    # 이번에 아무것도 없고 평소도 1건 미만인 줄은 md 에서 뺀다(json 에는 남는다) — 0배 줄이 표를 덮는다.
    shown_all = [r for r in lv["rows"] if r["new"] or r["corrections"] or r.get("cancels") or not r["thin_base"]]
    rows = shown_all if max_rows is None else shown_all[:max_rows]
    for r in rows + [lv["total"]]:
        name = f"**{r['bucket']}**" if r is lv["total"] else r["bucket"]
        vs = _times(r["vs_base"]) + (" · 평소 적음" if r["thin_base"] and r is not lv["total"] else "")
        amt = f"{_won(r['amount_krw'])} ({r['amount_n']})" if r["amount_n"] else "–"
        if is_order:
            L.append(f"| {name} | {r['new']} | {_cnt(r['expected'])} | {vs} | {amt} | {_pct(r['avg_ratio_pct'])} "
                     f"| {r['corrections']} | {r['cancels'] or 0} |")
        else:
            sub = " · ".join(f"{k} {v}" for k, v in list(r["subtypes"].items())[:2]) or "–"
            L.append(f"| {name} | {r['new']} | {_cnt(r['expected'])} | {vs} | {amt} | {sub} | {r['corrections']} |")
    hidden = len(lv["rows"]) - len(rows)
    notes = []
    if hidden:
        notes.append(f"{lv['level_label']} {len(lv['rows'])}개 중 {hidden}개(이번에 없고 평소도 드문 곳 포함)는 줄였다. 전체는 format=\"json\"")
    wd = lv["total"].get("withdrawals") or 0
    if wd:
        notes.append(f"결정을 접은 철회·취소 공시 {wd}건은 새 공시로 세지 않았다")
    dups = lv["total"].get("subsidiary_duplicates") or 0
    if dups:
        notes.append(f"자회사가 직접 낸 공시와 겹치는 모회사 공시 {dups}건은 중복이라 뺐다")
    if notes:
        L += ["", "> " + ". ".join(notes) + "."]
    return L


def _render_flow(p: dict[str, Any]) -> str:
    d = p.get("data") or {}
    if p.get("status") not in ("ok", "no_data") or not d.get("flows"):
        tail = "조회하지 않음, 되물음" if p.get("status") == "needs_input" else "볼 수 없음"
        L = [f"# {p.get('subject') or '공시 흐름'} — {tail}", ""]
        L += [f"- {w}" for w in p.get("warnings", [])]
        return "\n".join(L)
    per, base, led, uni = d["period"], d["baseline"], d["ledger"], d["universe"]
    L = [f"# {p['subject']}", "",
         f"_{uni['label']} · {per['days']}일 · 비교 기준 직전 {base['weeks']}주 ({base['start']} ~ {base['end']}) "
         f"· 원장 수록 {led['first_day']} ~ {led['last_day']}_"]
    for f in d["flows"]:
        for lv_code in d["levels"]:
            lv = f["levels"][lv_code]
            L += ["", f"## {f['label']} — {lv['level_label']}", ""]
            L += _flow_table(lv, f["kind"], _FLOW_ROWS_INDUSTRY if lv_code == "industry" else None)
    lo = d.get("large_orders")
    if lo is not None:
        L += ["", f"## 큰 수주 — 매출 대비 {lo['min_ratio_pct']:g}% 이상 새 계약 ({lo['matched']}건)", ""]
        if lo["rows"]:
            L += ["| 일자 | 회사 | 중분류 | 금액 | 매출 대비 | 상대방 | 원문 |", "|---|---|---|---|---|---|---|"]
            for r in lo["rows"]:
                cp = (r.get("counterparty") or "비공개")[:30]
                name = r["corp_name"] + (" (자회사 계약)" if r.get("via_subsidiary") else "")
                L.append(f"| {r['rcept_dt'][5:]} | {name} | {r.get('industry') or '–'} | "
                         f"{_won(r['amount_krw'])} | {_pct(r['revenue_ratio_pct'])} | {cp} | [DART]({r['dart_url']}) |")
        else:
            L.append("해당 없음.")
        extra = []
        if lo["ratio_unread"]:
            extra.append(f"매출 대비 비율을 아직 못 읽은 새 계약 {lo['ratio_unread']}건은 목록에 없다")
        if lo["corrections_over_min"]:
            extra.append(f"기준 이상인 정정 공시 {lo['corrections_over_min']}건은 새 계약이 아니라 뺐다")
        if extra:
            L += ["", "> " + ". ".join(extra) + "."]
    cov = d.get("order_coverage")
    if cov is not None:
        L += ["", f"## 올해 누적 수주 — 매출 대비 합 상위 {_FLOW_ROWS_COVERAGE} ({cov['start']} ~ {cov['end']})", ""]
        if cov["rows"]:
            L += ["| 회사 | 중분류 | 시총 | 새 계약 | 매출 대비 합 | 금액 합 | 비율 확인 | 정정 증감 (금액 정정/정정) | 해지 |",
                  "|---|---|---|---|---|---|---|---|---|"]
            for r in cov["rows"][:_FLOW_ROWS_COVERAGE]:
                L.append(f"| {r['corp_name']} | {r.get('industry') or '–'} | {_cap(r.get('mktcap_krw'))} | {r['new']} | "
                         f"{_pct(r['ratio_sum_pct'])} | {_won(r['amount_krw'])} | {r['ratio_n']}/{r['new']} | {_corr_delta(r)} | {r['cancels']} |")
            L += ["", f"> {cov['companies']}개사 · 새 계약 {cov['new_contracts']}건 중 매출 대비 비율을 읽은 것 {cov['ratio_read']}건. "
                  "매출이 작은 회사는 합이 수백~수천 %까지 커진다 — 시총을 같이 볼 것. 자회사 계약을 다시 낸 공시는 "
                  "자회사 매출 기준이라 이 합에서 뺐다. **「금액 합」은 새 계약 공시에 적힌 값만 더한 것이다.** 「정정 증감」은 올해 접수된 정정의 "
                  "(정정 후 − 정정 전) 금액 합이고 괄호는 정정 표에 계약금액이 있던 정정 수/정정 수다(나머지는 기간·조건만 고친 정정) — "
                  "지난해 계약의 정정도 들어오므로 금액 합에 그대로 더하지 말 것. 금액을 처음 공개한 정정과 해지된 계약의 금액은 "
                  "어느 칸에도 없다(해지는 건수만)."]
        else:
            L.append("해당 없음.")
    L += ["", f"> {d['method']}"]
    L += [f"> {w}" for w in p.get("warnings", [])]
    return "\n".join(L)


def _render_welfare_fund(p: dict[str, Any]) -> str:
    paging = p["candidate_paging"]
    lines = ["# 근로복지기금 자사주 출연", "",
             f"{p['universe']['label']} · {p['period']['bgn_de']}~{p['period']['end_de']}",
             f"처분 공시 {paging['matched']}건 중 이번 페이지 {paging['returned']}건 · "
             f"출연 결정 또는 기금 수령 {len(p['matches'])}건 · 추가 확인 {len(p['followups'])}건"]
    if p["status"] in {"partial", "error"}:
        lines.append("공시 목록이나 원문을 모두 확인하지 못했습니다.")
    for title, group in (("출연 결정 또는 기금 수령", p["matches"]), ("추가 확인", p["followups"])):
        if not group:
            continue
        lines.extend(["", f"### {title}", ""])
        for item in group:
            ev = item["evidence"]
            status = ev["status"]
            if status == "contribution_in_decision":
                why = "처분 목적 · " + ev["purpose"]
                if ev.get("recipient"):
                    why += " / 처분 상대방 · " + ev["recipient"]
            elif status == "recipient_in_result":
                why = "실제 수령 · " + ", ".join(
                    f"{row['recipient']} {row['row_shares']:,}주" for row in ev["result_rows"]
                    if (row["row_shares"] or 0) > 0 and not row["shared_recipient_row"])
            elif status == "unassessed":
                why = "원문 또는 표를 확인하지 못함"
            elif status == "amendment_to_check":
                why = "정정·철회 전 공시와 대조 필요"
            else:
                why = "주식 출연 여부 확인 필요 · " + (ev.get("purpose") or ev.get("excerpt") or ev.get("recipient") or "수령처별 거래표 확인")
            lines.append(f"- {item['corp_name']} · 공시일 {item['filed_at']} · {why} [{item['title']}]({item['dart_url']})")
    if paging["has_more"]:
        lines += ["", f"다음 처분 공시는 같은 조건에서 offset={paging['next_offset']}으로 이어보세요."]
    lines += _coverage_block(p)
    lines.extend(f"- {w}" for w in p["warnings"])
    return "\n".join(lines + ["", p["note"]])


def _render_patterns(p: dict) -> str:
    paging = p["paging"]
    lines = ["# 공시 원문 기반 거버넌스 검토", "",
             f"{p['universe']['label']} · {p['period']['bgn_de']}~{p['period']['end_de']}",
             f"대상 공시 {paging['matched']}건 · 이번 페이지 {paging['returned']}건 · 단서가 있는 공시 {p['counts']['pattern_receipts']}건",
             p["pattern_note"]]
    if review := p.get("original_review"):
        lines.append(f"첨부 원본 확인 대상 {review['count']}건 · 사용자에게 먼저 안내한 뒤 원본을 직접 확인하세요.")
        lines.append(f"안내 문구 · {review['notice']}")
    for hit in p["hits"]:
        if (hit["pattern_read_status"] == "read" and not hit["pattern_signals"]
                and not hit.get("attachment_amendment", {}).get("original_review")):
            continue
        lines.extend(["", f"**{hit['corp_name']}** · {hit['filed_at']} [{hit['title']}]({hit['dart_url']})"])
        if hit["pattern_read_status"] == "unassessed":
            lines.append("- 원문 미확인")
        elif hit["pattern_read_status"] == "method_unverified":
            lines.append("- 배정 방식 미확인 · 유상증자 결정 원문을 확인하세요.")
        elif hit["pattern_read_status"] == "check_amendment":
            lines.append("- 원공시의 조건이 유지되는지 정정·철회 범위를 대조하세요.")
        if attachment := hit.get("attachment_amendment"):
            for item in attachment["attachments"]:
                lines.append(f"- [첨부 · {item['title']}]({item['dart_url']})")
            if attachment.get("status") == "comparison_read":
                lines.append(f"- 첨부 정정표 · {attachment['reason'] or '사유 미확인'}")
                for row in attachment["changes"]:
                    lines.append(f"  - {row['item']} · 변경 전 {row['before']} / 변경 후 {row['after']}")
            if visual := attachment.get("visual_reading"):
                for role, original in visual.get("originals", {}).items():
                    if original.get("status") != "read":
                        continue
                    version = {"before":"변경 전", "after":"변경 후", "current":"해당 접수"}.get(role, role)
                    page = original["page"]
                    method = "문자 인식" if original["method"] == "ocr" else "PDF 본문"
                    facts = original.get("fields", {}).values()
                    parts = [f"{fact['label']} {fact['value']:,}{fact['unit']}" for fact in facts]
                    if "value" in original:
                        parts.append(f"전환가액 {original['value']:,}원")
                    lines.append(f"- {version} · {', '.join(parts)} · [{method} {page}쪽]({original['url']})")
                if visual.get("status") != "read":
                    lines.append("- 첨부 수치 또는 판본 미확인 · 원본 대조가 필요합니다.")
            if review := attachment.get("original_review"):
                lines.append(f"- [확인할 DART 원본]({review['viewer_url']}) · 판독 후 근거가 있는 쪽을 인용하세요.")
                if call := review.get("next_call"):
                    lines.append(f"  - 후속 호출 · {call['tool']} {json.dumps(call['arguments'], ensure_ascii=False)}")
            for key, label in (("related_body", "당시 본문"), ("later_body", "기간 내 후속 본문")):
                if body := attachment.get(key):
                    lines.append(f"- [{label}]({body['dart_url']}) · {body.get('quote') or body['title']}")
                    if body.get("price_won"):
                        lines.append(f"  - 후속 본문 전환가 {body['price_won']}원")
        for signal in hit["pattern_signals"]:
            lines.append(f"- {signal['label']} · {signal['filing_state']} · {signal['check']}")
            lines.extend(provision_lines(signal) + seat_lines(signal) + governance_detail_lines(signal))
            for followup in signal.get("followups", []):
                lines.append(f"  - [후속 공시]({followup['dart_url']}) · {followup['quote']}")
            if signal.get("quote") and not signal.get("provisions") and signal["pattern"] not in {"seat_wording", "staggered_terms"}:
                lines.append(f"  - 원문 · {signal['quote']}")
            for ballot in signal.get("ballots", []):
                lines.append(f"  - 의안 {ballot['agenda']} · " + ", ".join(ballot["clauses_and_topics"]))
            if signal.get("nominee_terms"):
                lines.append("  - 후보별 임기 · " + ", ".join(f"{r['name']} {r['years']}년" for r in signal["nominee_terms"]))
            for change in signal.get("clauses", []):
                lines.append(f"  - {change['clause']} · 변경 전 {change['before']} / 변경안 {change['after']}")
            terms = signal.get("terms", {})
            fields = (("series", "회차"), ("issuing_subsidiary", "발행 자회사"), ("amount_won", "권면총액(원)"), ("target_stock", "대상 주식"),
                      ("price_won", "가격(원)"), ("adjustment_floor_won", "최저 조정가액(원)"),
                      ("potential_shares", "대상 주식 수(주)"), ("reported_share_pct", "공시상 비율(%)"),
                      ("new_common_shares", "신규 보통주(주)"), ("existing_common_shares", "증자 전 보통주(주)"),
                      ("call_limit_won", "콜옵션 취득한도(원)"), ("call_limit_pct", "콜옵션 대상 사채 비율(%)"),
                      ("call_adjusted_max_shares", "전환가 조정 후 콜옵션 최대 주식 수(주)"),
                      ("method", "발행 방식"), ("charter_basis", "근거 조항"), ("call_option_excerpt", "콜옵션 문구"))
            values = [f"{label} {terms[key]}" for key, label in fields if key in terms]
            if values:
                lines.append("  - " + " · ".join(values))
            if signal.get("subscribers"):
                names = [f"{row['name']} ({row['reported_relationship']})" if row.get("reported_relationship") not in {None, "", "-", "—"}
                         else row["name"] for row in signal["subscribers"]]
                omitted = signal["subscriber_count"] - len(names)
                lines.append("  - 공시상 배정 대상 · " + ", ".join(names) + (f" 외 {omitted}건" if omitted else ""))
    if paging["has_more"]:
        lines.append(f"\n같은 조건에서 offset={paging['next_offset']}으로 이어보세요.")
    return "\n".join(lines + _coverage_block(p) + [f"- {w}" for w in p["warnings"]])


def register_tools(mcp):

    @mcp.tool()
    async def screener(
        types: str = "core",
        period: str = "since_yesterday",
        universe: str = "all",
        details: bool | None = None,
        max_hits: int = 200,
        offset: int = 0,
        cursor: str = "",
        custom_start: str = "",
        custom_end: str = "",
        start_date: str = "",
        end_date: str = "",
        format: str = "md",
        view: str = "",
        level: str = "both",
        baseline_weeks: int = 13,
        large_min_pct: float = 10.0,
        tax_filters: TaxFilters | None = None,
    ) -> str:
        """desc: **전체시장 공시 스크리너 / 아침 공시 디제스트. 감사위원 자진사임 후 동일인 분리선출 사례 검색은 screen_audit_reelections.** 직전 실행 이후~오늘 전종목에 뜬 주요 공시를 카드형으로 요약(기업명+시총+유형+단계+정정+DART 링크). 무인자 호출=오늘 아침 디제스트. 주간 주주행동 리스크 순위와 최근 1년 거버넌스 이슈 기업은 screen_shareholder_risk(연간은 period=year). scan(무엇이 떴나, 싸게)=디폴트, details=true면 필요 건만 문서 열어 유형별 핵심숫자(금액·분모%·DPS·안건·지분%).
        주가누르기방지법, 상증세법 제63조 적용 후보·예외 조사: view="주가누르기방지법", tax_filters로 시장·거래소 등재·업종·PBR·그룹을 조합한다. 일반 질문은 최대주주 본인·지분율·공개 나이와 장부 순자산을 함께 보여주는 screen_low_pbr(scope="tax_candidates")부터 연다. 간신히 넘기는 예외 후보는 screen_low_pbr(scope="tax_borderline"), 거래소 지정은 같은 도구의 krx_designated로 조회한다.
        가치투자·경영권 대결: 통합 view="가치투자", 개별 view="수익가치형"/"자산할인형"(초과현금·유휴자산)/"지주할인형"/"경영권분쟁"/"분쟁우선". universe에 전체·코스피·코스닥·회사명·종목코드. 공시일과 기준일, 근거, 다음 offset을 함께 제공.
        governance_evidence: 배드 거버넌스·레드플래그·지난달 원문 단서는 view="거버넌스단서". 주총·보상, 사채 발행과 이행, 자기주식 EB, 계열사 보증·대여와 자회사 상장을 공시 본문에서 검색한다. original_review가 있으면 원본을 내려받아 확인한다고 한 번 안내한 뒤 해당 공시의 next_call 또는 DART 원본 링크로 직접 읽고 쪽수·근거를 답한다.
        when: "오늘/어제 무슨 공시 떴어", "최근 며칠/일주일 잠정실적 발표", 매일 아침 공시 브리핑, 전체시장 **영업(잠정)실적**·수주·자사주·배당·증자·주총·5%보유 훑기, 특정 유형만 필터, 시총상위/지정종목만. **「최근 N개월 공개매수 나온 회사」「요즘 공개매수 뭐 있어」(market-wide tender offers) = `types="공개매수"`** (카드마다 **공개매수자와 유형** — 대상회사 본인(자사주)·최대주주 또는 임원·계열사·기타 제3자, 회사/개인, 목적 체크 — 가 신고서 본문에서 붙는다; 제출인은 의견표명서에서 대상회사라 제안자가 아니다). 특정 회사 1곳 심층은 개별 tool(provisional_earnings·order_contracts·dividend_disclosure 등) — 공개매수 한 건의 가격·수량·기간·결과·대상회사 의견은 `proxy_contest(scope="tender_offer")`. 감사위원 사임 뒤 같은 사람을 분리선출한 회사를 찾으면 types="officer_change"로 기간 내 후보 공시를 찾고, 후보 회사와 접수번호를 governance_screen에 보내 종전 임기·사임·선임 안건을 대조한다. 제목 일치나 기사만으로 재선출을 확정하지 않는다.
        types: `core`(**영업잠정실적**·수주·자사주·배당·증자CB·주총소집·5%보유) / `governance`(공개매수·위임장권유·최대주주변경·소송·자사주·5%보유·재편·주식양수도) / `all` / **사람 말 쉼표구분** — "자사주, 배당", "공개매수", "위임장", "거버넌스", "수주", "실적", "주총", "지분", "합병", "소송", "증자" 등. 코드도 그대로: earnings(잠정실적: 회계연도·기간·매출·영업익),order,treasury,dividend,dilutive,agm_notice,ownership5,agm_result,restructuring,stake_deal,control_change,litigation,insider10,tender_offer,proxy_solicitation.
        discovery: `discovery`(또는 「그 밖의 공시」) = **발견 전용 24유형** — 기본 디제스트·`all` 에 없고 이름을 불러야 나온다. 값은 뽑지 않고 제목·시총·접수번호만 주며, 본문은 카드의 접수번호로 `filing_section(rcept_no=…)` 를 부른다(거래소 서식도 「문서 전체」 절 하나로 열린다). 사람 말: 「주식병합」「액면분할」stock_split / 「확정실적」earnings_confirmed(매출·손익 30% 변동) / 「실적예고」earnings_schedule / 「공정공시」「실적전망」「가이던스」「경영계획」fair_disclosure / 「채무보증」「담보제공」「금전대여」guarantee_lending / 「시설투자」「유형자산」asset_deal / 「특수관계인」「내부거래」related_party / 「소유주식변동」major_holder_change / 「자사주결과」treasury_result / 「전환가액조정」「리픽싱」「만기전취득」「발행결과」「감자완료」「영구채」「권리락」capital_followup / 「합병종료」restructuring_followup / 「독립이사」「대표이사」officer_change / 「스톡옵션」stock_option / 「밸류업」value_up_plan / 「철회공시」「철회신고서」withdrawal_notice(증자·사채·합병 결정의 철회는 그 유형의 「철회/취소」 단계 카드로 나온다 — `types="증자"` 만 불러도 같이 훑는다) / 「합병신고서」「합병비율」merger_registration(합병·분할·주식교환 증권신고서 — 합병비율 근거·평가방법 요약표는 여기에) / 「경영권변경계약」control_contract(코스닥 「경영권 변경 등에 관한 계약 체결」) / 「자회사편입」「지주회사」holding_subsidiary(지주회사의 자회사 편입·탈퇴) / 「종속회사상장」「중복상장」「해외상장」subsidiary_listing(종속회사 상장 찬성 여부·주주영향평가·해외증권시장 상장 결정) / 「리츠배당」reit_dividend(부동산투자회사 금전배당 — 일반 배당 유형과 서식이 다르다) / 「감사보고서」audit_report(감사보고서 제출 — 감사의견이 처음 공개되는 공시. 3개년 감사의견은 `financial_metrics(scope="audit_opinion")`) / 「공모신고서」「증권신고서」equity_registration(지분증권 증권신고서 — 공모 유상증자·상장) / 「자율공시」voluntary_disclosure / 「임상」「품목허가」「기술이전」「투자판단」investment_judgment(바이오 임상시험 계획·승인·결과가 이 서식으로 온다 — 무엇에 관한 것인지는 카드의 공시명에, 내용·결정일은 `risk_events(category="investment_judgment", include_details=True)`). 「소각」은 자기주식(treasury)에 들어 있다(제목 「주식소각결정」).
        governance: 제목에서 발견한 공시는 조사 대상이며 부정 신호 판정이 아니다. hits의 corp_code/stock_code를 회사별 중복 제거해 최대 30개씩 governance_screen(companies=[...])으로 전달하고 원문을 읽어 평가한다. 공시 수와 회사 수를 구별하고 paging.has_more면 다음 페이지도 확인. 공개매수·위임장권유는 scan-only이며 서로 다른 제출자를 합치지 않는다. 이 호출은 예약 작업을 만들지 않는다.
        period: **사람 말로 받는다**(카드 보기·흐름 보기 같은 뜻, 오늘 기준) — 날: "오늘"/"어제"/"어제부터"/"그저께" · 달력: "이번 주"(월~오늘)/"지난주"(지난주 월~일)/"이번 달"/"지난달"(1일~말일)/"이번 분기"/"지난 분기"/"올해"/"작년" · 굴러가는 창: "최근 7일"(오늘 포함 7일)/"최근 2주"/"지난 한 달"/"최근 3개월"/"3일 전부터" · 절대: "8월"/"2026년 8월"/"3분기"/"2026년 2분기"/"상반기"/"2025년"/"2026-09-01"/"9월 1일"/"9/1" · 범위: "8월 1일부터 8월 20일까지"/"20260801~20260820"/"4월부터 8월 10일 사이" · 시작만: "9월 1일부터"(~오늘). 연도 없는 월·분기는 오늘 이전의 가장 최근 것. 시작 없는 "~까지"는 추측하지 않고 되묻는 안내를 단다. 또는 `start_date`/`end_date`(레포 공통 인자, YYYYMMDD — 2026.09.01 꼴도 받음). 옛 코드(today/yesterday/since_yesterday/last_7d/last_30d/custom+custom_start·custom_end)와 this_week·last_week·this_month·last_month·ytd 같은 코드도 받는다. 디폴트 since_yesterday. 카드 보기는 시장스캔 3개월 하드캡(넘으면 잘라서 밝히고 흐름 보기를 안내).
        universe: **사람 말로 받는다** — "전체"(디폴트) / "코스피"·"코스닥"(시장 전체) / "코스피200"·"코스닥150"(지수 구성종목 원장 — `universe.members_dd` 가 마지막 확인 거래일, 원장을 못 읽으면 시총 상위 정원으로 대체하고 경고) / "코스피 시총 상위 30"·"코스닥 상위 50"·"시총 상위 100"·"코스피 시가총액 상위 200개 기업"(숫자 뒤 개·종목·기업·회사·개사·곳 무관) / "삼성전자, SK하이닉스"(이름 나열, 자동 코드화). 나열에서 회사를 하나도 못 찾거나 「코스피 120」처럼 수인지 이름인지 모를 때는 **조회하지 않고 되묻는다**(status=needs_input — 시장 전체로 바꿔 보이지 않는다). 옛 문법(all·kospi200·kosdaq150·kospi:N·kosdaq:N·top_mktcap:N·market:kospi|kosdaq·custom:…)도 그대로 동작. 각 카드에 시총 병기.
        details: 비우면(디폴트) **유니버스가 200종목 이하이고 기간이 7일 이하일 때만 자동으로 켠다**(금액·시총 대비·DPS 등 숫자까지, 응답 유의에 밝힘) — 전체시장·코스피 전체처럼 넓거나 기간이 길면 scan만. false 를 명시하면 늘 끈다(scan만) / true 는 문서 열어 숫자 — **이번 페이지 건만** 연다. 기간>30일이면 자동 off, 기간>7일이면 preview. 콜은 늘 응답당 러닝 캡 안. 카드 머리의 「시총」은 회사 시가총액이고 수주 카드의 「계약금액」과 다른 값이다. 자기주식 카드는 취득·처분·소각·신탁 체결·신탁 해지를 머리에 적고, 「자회사 공시」 카드(상장 모회사가 자회사 소식을 대신 낸 공시)는 모회사 숫자와 섞이지 않게 배당·실적 숫자를 싣지 않는다. 같은 날 같은 결의의 배당 결정·기준일 공시는 카드 한 장에 묶는다(`companions`).
        offset: 이어받기 위치(디폴트 0). 응답의 `paging.next_offset` 을 그대로 넣으면 다음 묶음이 온다. **매칭 수(`paging.matched`)와 이번에 실은 수(`paging.returned`)는 다른 값이다** — 표시된 건수를 전체로 읽지 말 것.
        rule: DART list.json 전체시장 필러(corp_code 無)를 유형별 detail코드로 스캔 → report_nm 키워드 분류 → 시총(일별 시세 저장분에 보관된 최신 거래일 기준 — 유니버스 순위도 같은 날) 부착 → dedup(정정=최신본만). 정정=`[기재정정]` 프리픽스, 단계태깅(결정≠결과≠소각). details는 유형별 파서(order_contracts 등) 디스패치. 빈 결과는 no_new(신규없음)/status=error(조회실패)로 구분.
        view: 비우면 카드 보기(위 설명 전부). **"흐름"이면 흐름 보기** — 매일 밤 쌓이는 공시 원장만 읽어(DART 0콜) ① 업종 대분류·중분류별 새 공시 건수·금액을 직전 N주 같은 일수 환산 평소와 비교(「평소 대비 몇 배」) ② 매출 대비 비율이 기준 이상인 큰 수주 목록 ③ 올해 회사별 누적 수주(공시에 적힌 매출 대비 %의 합)를 준다. "지난주 업종별 수주 평소보다 많이 떴나"·"올해 수주가 매출 대비 가장 많이 쌓인 회사"·"업종별 자사주·증자 흐름"은 이것. 흐름 보기의 types 기본은 수주, period 기본은 원장 최신일까지 최근 7일(나머지 말은 카드 보기와 같은 뜻, 3개월 한도 없음 — 「이번 주·달·분기·올해」는 원장 최신일까지, 원장이 아직 그 칸에 없으면 가장 최근 칸을 보이고 밝힌다), universe 는 카드 보기와 같은 문법. 정정·해지는 새 공시로 세지 않고 따로 센다. 원장은 밤 배치라 오늘 뜬 공시는 카드 보기로.
        기금출연: 사내·공동근로복지기금에 자사주를 출연한 회사 찾기는 view="기금출연". 자기주식 처분결정·결과 원문에서 출연 목적과 실제 수령처별 주식 수를 확인한다. 한 번에 처분 공시 30건까지. candidate_paging.next_offset으로 마지막 페이지까지 확인하고 긴 기간은 3개월씩 나눈다.
        정관·발행: view="정관·발행"으로 조건부 안건 폐기·묶음 표결·이사 임기 분산·제3자배정 변경·CB·EB·경영권 변동 특별퇴직금을 검토한다. types는 "정관", "이사정원"(선임 인원 문구), "퇴직금"(황금낙하산·별도한도), "별도한도", "제3자배정", "CB", "EB"를 쉼표로 조합. types="퇴직금"은 주총 공시의 특별보상과 별도 한도·보수한도 제외 문구를 찾는다. 기본은 모두. 한 페이지에 공시 최대 30건. 회사별 연결은 governance_screen(pattern_review=true).
        level: 흐름 보기의 업종 분류 단계 — "둘 다"(기본) / "대분류"(10) / "중분류"(28).
        baseline_weeks: 흐름 보기의 비교 기준 주 수(기본 13, 1~52).
        large_min_pct: 흐름 보기 큰 수주의 매출 대비 기준 %(기본 10).
        ref: order_contracts·treasury_share·dividend_disclosure·dilutive_issuance·shareholder_meeting_notice·ownership_structure·proxy_contest (유형별 심층 — 공개매수 본문은 proxy_contest), governance_screen (최대 30개사 원문 기반 거버넌스 검토)
        """
        market_views = {"가치투자":"overview", "수익가치형":"earnings", "자산할인형":"assets", "초과현금":"cash",
                        "지주할인형":"holding", "경영권분쟁":"contest", "분쟁우선":"contest"}
        selected = (view or types).strip().replace(" ", "")
        if selected in {"주가누르기", "주가누르기방지법", "tax_screen"}:
            from open_proxy_mcp.services.tax_screen import screen, render as render_tax
            filters = tax_filters or TaxFilters()
            if universe.strip().lower() not in {"all", "전체", ""}:
                mapping = {"코스피":"KOSPI", "코스닥":"KOSDAQ", "KOSPI":"KOSPI", "KOSDAQ":"KOSDAQ"}
                market = mapping.get(universe.strip().upper())
                if market and filters.market not in {"all", market} or not market and filters.company and filters.company != universe:
                    raise ValueError("시장 또는 회사 조건이 서로 다릅니다.")
                filters = filters.model_copy(update={"market": market} if market else {"company": universe.strip()})
            if cursor or custom_start or custom_end or start_date or end_date or period != "since_yesterday":
                raise ValueError("이 화면은 최근 공표 자료를 사용합니다. 현재 조건과 offset으로 조회하세요.")
            result = await screen(filters, offset, min(max_hits, 100))
            return as_pretty_json(result) if format == "json" else render_tax(result)
        if tax_filters is not None:
            raise ValueError("tax_filters에는 view=주가누르기방지법을 지정하세요.")
        if selected in market_views:
            if cursor or custom_start or custom_end or start_date or end_date or period != "since_yesterday":
                result = {"status":"unsupported", "note":"시장 스크리너는 표시한 기준일 자료를 사용합니다. 다음 페이지에는 offset을 사용하세요."}
            else:
                try:
                    from opm_ext.value_screen import overview, screen, render
                except ModuleNotFoundError as exc:
                    if exc.name not in {"opm_ext", "opm_ext.value_screen"}:
                        raise
                    result = {"status":"unavailable", "note":"이 서버에서 시장 스크리너 자료를 제공하지 않습니다."}
                else:
                    limit = max(1, min(50, max_hits))
                    if market_views[selected] == "overview":
                        result = await overview(universe, limit, max(0, offset))
                    else:
                        result = await screen(market_views[selected], universe, limit, max(0, offset), selected == "분쟁우선")
                    return as_pretty_json(result) if format=="json" else render(result)
            return as_pretty_json(result) if format=="json" else result["note"]
        pattern_view = view.strip().replace(" ", "").lower() in {"정관·발행", "정관발행", "governance_patterns"}
        kinds = pattern_types(types)
        if view.strip() in {"퇴직금", "특별퇴직금", "황금낙하산", "별도한도", "이사정원", "선임인원"}:
            pattern_view, kinds = True, pattern_types(view)
        if (view or types).strip().lower() in {"거버넌스단서", "거버넌스 단서", "레드플래그", "governance_evidence"}:
            from open_proxy_mcp.services.governance_disclosure_evidence import EXTRA_SOURCES
            pattern_view = True
            kinds = pattern_types("정관,제3자배정,CB,EB") | EXTRA_SOURCES.keys()
        if pattern_view or (not view and kinds):
            if not kinds:
                if types.lower().strip() not in {"core", "all", "governance", ""}:
                    raise ValueError('정관·발행 보기의 유형은 정관, 이사정원, 퇴직금, 별도한도, 제3자배정, CB, EB입니다.')
                kinds = pattern_types("정관,제3자배정,CB,EB")
            payload = await build_pattern_screen(
                kinds, period=period, universe=universe, max_hits=max_hits, offset=offset, cursor=cursor,
                start_date=start_date or custom_start, end_date=end_date or custom_end)
            if format == "json":
                return as_pretty_json(payload)
            return _render_digest(payload) if payload["status"] == "needs_input" else _render_patterns(payload)
        if (view or types).strip().lower().replace(" ", "") in {"기금출연", "자사주기금출연", "welfare_fund"}:
            payload = await build_welfare_fund_screen(
                period=period, universe=universe, max_hits=max_hits, offset=offset, cursor=cursor,
                start_date=start_date or custom_start, end_date=end_date or custom_end)
            if format == "json":
                return as_pretty_json(payload)
            if payload.get("status") == "needs_input":
                return _render_digest(payload)
            return _render_welfare_fund(payload)
        if _is_flow(view):
            payload = await build_flow_payload(
                types=types, period=period, universe=universe, start_date=start_date or custom_start,
                end_date=end_date or custom_end, level=level, baseline_weeks=baseline_weeks,
                large_min_pct=large_min_pct)
            if format == "json":
                return as_pretty_json(payload)
            return _render_flow(payload)
        payload = await build_screener_payload(
            types=types, period=period, universe=universe, details=details,
            start_date=start_date, end_date=end_date,
            max_hits=max(1, min(max_hits, 500)), offset=max(0, offset), cursor=cursor,
            custom_start=custom_start, custom_end=custom_end,
        )
        if format == "json":
            return as_pretty_json(payload)
        return _render_digest(payload)
