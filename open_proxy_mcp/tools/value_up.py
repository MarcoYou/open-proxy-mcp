"""value_up public tool."""

from __future__ import annotations

from typing import Any

from open_proxy_mcp.services.contracts import as_pretty_json
from open_proxy_mcp.tools._shared import company_id_line
from open_proxy_mcp.services.value_up import build_value_up_payload




# 섹션 태그는 엔진 내부 이름이다 — services.value_up 의 한글 매핑을 재사용한다(260728).
def _tag_ko(tag: str) -> str:
    from open_proxy_mcp.services.value_up import SECTION_LABELS_KO
    # 출처: services/value_up.py `_classify_value_up_item()` — plan · progress ·
    # pre_announcement · meta_amendment. 「정정공시」는 DART 에서 기재정정을 뜻하므로 오역이다
    # (본문이 스스로 "형식 재공시"라고 설명한다) — 계획 수정으로 오독된다(260728 QA 지적).
    extra = {"plan": "본계획", "progress": "이행현황", "pre_announcement": "예고",
             "meta_amendment": "형식 재공시", "meta_reference": "메타/참조", "-": "-"}
    return SECTION_LABELS_KO.get(tag) or extra.get(tag) or (tag.replace("_", " ") if tag else "-")

def _render_error(payload: dict[str, Any]) -> str:
    lines = [f"# value_up: {payload.get('subject', '')}", "", "밸류업 공시를 확정하지 못했다."]
    for warning in payload.get("warnings", []):
        lines.append(f"- {warning}")
    return "\n".join(lines)


def _render_ambiguous(payload: dict[str, Any]) -> str:
    data = payload.get("data", {})
    lines = [f"# value_up: {data.get('query', payload.get('subject', ''))}", "", "회사 식별이 애매해 밸류업 공시를 자동 선택하지 않았다.", "", "| 회사명 | ticker | corp_code | company_id |", "|------|--------|-----------|------------|"]
    for item in data.get("candidates", []):
        lines.append(f"| {item['corp_name']} | `{item['ticker']}` | `{item['corp_code']}` | `{item['company_id']}` |")
    return "\n".join(lines)


def _render(payload: dict[str, Any], scope: str) -> str:
    data = payload.get("data", {})
    latest = data.get("latest", {})
    window = data.get("window", {})
    lines = [f"# {data.get('canonical_name', payload.get('subject', ''))} 밸류업", ""]
    plan = data.get("latest_plan") or {}
    for attachment in plan.get("pdf_attachments", []):
        title = attachment["title"].strip("[] ")
        lines.append(f"- 밸류업 첨부 PDF · [{title}]({attachment['url']}) "
                     f"· KIND {plan['acptno']} · PDF {attachment['pdf_index']}번")
    _cid = company_id_line(data)
    if _cid:
        lines.append(_cid)
    if window:
        lines.append(f"- 조사 구간: `{window.get('start_date', '')}` ~ `{window.get('end_date', '')}`")
    lines.append("")
    if payload.get("warnings"):
        lines.append("## 유의사항")
        for warning in payload["warnings"]:
            lines.append(f"- {warning}")
        lines.append("")

    if data.get("no_filing"):
        lines.extend([
            "## 공시 없음",
            "- 조사 구간 내 기업가치제고(밸류업) 공시 없음 (정상).",
            "",
        ])

    if latest:
        lines.append("## 최신 공시")
        lines.append(f"- 공시일: {latest.get('disclosure_date', '-')}")
        lines.append(f"- 공시명: {latest.get('report_name', '-')}")
        if latest.get("category"):
            lines.append(f"- 카테고리: {_tag_ko(latest.get('category') or '')}")
        if latest.get("plan_title"):
            lines.append(f"- 계획서 명칭: {latest.get('plan_title')}")
        if latest.get("rcept_no"):
            lines.append(f"- 공시번호 {latest.get('rcept_no', '')}")
        if latest.get("acptno"):
            lines.append(f"- KIND acptno: `{latest.get('acptno', '')}`")

    latest_plan = data.get("latest_plan")
    if latest_plan:
        lines.append("")
        lines.append("## 본계획")
        lines.append(f"- 공시일: {latest_plan.get('disclosure_date', '-')}")
        lines.append(f"- 공시명: {latest_plan.get('report_name', '-')}")
        lines.append(f"- 카테고리: {_tag_ko(latest_plan.get('category') or '-')}")
        if latest_plan.get("plan_title"):
            lines.append(f"- 계획서 명칭: {latest_plan.get('plan_title')}")
        if latest_plan.get("rcept_no"):
            lines.append(f"- 공시번호 {latest_plan.get('rcept_no', '')}")
        if latest_plan.get("note"):
            lines.append(f"- 비고: {latest_plan.get('note')}")
    latest_status = data.get("latest_status")
    if latest_status:
        lines.append("")
        lines.append("## 최신 이행현황")
        lines.append(f"- 공시일: {latest_status.get('disclosure_date', '-')}")
        lines.append(f"- 공시명: {latest_status.get('report_name', '-')}")
        lines.append(f"- 카테고리: {_tag_ko(latest_status.get('category') or '-')}")
        if latest_status.get("plan_title"):
            lines.append(f"- 계획서 명칭: {latest_status.get('plan_title')}")
        if latest_status.get("rcept_no"):
            lines.append(f"- 공시번호 {latest_status.get('rcept_no', '')}")
        if latest_status.get("note"):
            lines.append(f"- 비고: {latest_status.get('note')}")

    latest_result = data.get("latest_result")
    if latest_result:
        lines.append("")
        lines.append("## 이행결과")
        lines.append(f"- 공시일: {latest_result.get('disclosure_date', '-')}")
        lines.append(f"- 공시명: {latest_result.get('report_name', '-')}")
        if latest_result.get("plan_title"):
            lines.append(f"- 계획서 명칭: {latest_result.get('plan_title')}")
        for section in latest_result.get("implementation_sections", [])[:5]:
            lines.append(f"- **{_tag_ko(section.get('tag', ''))}** {section.get('text', '')}")

    meta_amendment = data.get("meta_amendment")
    if meta_amendment:
        lines.append("")
        lines.append("## 메타/재공시")
        lines.append(f"- 공시일: {meta_amendment.get('disclosure_date', '-')}")
        lines.append(f"- 공시명: {meta_amendment.get('report_name', '-')}")
        lines.append(f"- 비고: {meta_amendment.get('note', '')}")

    if not latest_plan and not latest_status:
        diagnostic = data.get("search_diagnostics", {}).get("diagnostic_window", {})
        sample_filings = diagnostic.get("sample_filings", [])
        if sample_filings:
            lines.extend(["## 진단 구간에서 확인된 관련 공시", "| 소스 | 날짜 | 공시명 | 식별자 |", "|------|------|--------|--------|"])
            for item in sample_filings:
                filing_id = item.get("rcept_no") or item.get("acptno", "")
                lines.append(
                    f"| {item.get('source', '')} | {item.get('disclosure_date', '')} | {item.get('report_name', '')} | `{filing_id}` |"
                )

    if scope in {"summary", "timeline"}:
        lines.extend(["", "## 공시 타임라인", "| 날짜 | 공시명 | 제출인 | 공시번호 |", "|------|--------|--------|----------|"])
        for item in data.get("items", []):
            filing_id = item.get("rcept_no") or item.get("acptno", "")
            lines.append(f"| {item.get('disclosure_date', '')} | {item.get('report_name', '')} | {item.get('filer_name', '')} | `{filing_id}` |")

    # 수치 목표 ↔ 최신 실적 대조. **핵심 문장(원문)보다 위에 두되 원문을 대체하지 않는다.**
    target_rows = data.get("numeric_targets") or []
    unparsed = data.get("numeric_targets_unparsed") or []
    if target_rows or unparsed:
        lines.extend(["", "## 수치 목표 vs 최신 실적"])
    if target_rows:
        lines.extend([
            "목표는 회사 공시 원문에서 뽑았고, 실적은 **다른 도구가 이미 내는 값을 그대로** 가져왔다"
            "(재무비율=`financial_metrics` · PER/PBR·배당수익률=`price_multiple_data`). 새로 계산하지 않았다.",
            "",
            "| 지표 | 목표(원문) | 최신 실적 | 달성 | 실적 기준 |",
            "|------|-----------|-----------|------|-----------|",
        ])
        _mark = {"달성": "✅ 달성", "미달": "❌ 미달",
                 "판정 보류": "⚠️ 판정 보류", "대조 못 함": "— 대조 못 함"}
        for row in target_rows:
            unit = row.get("unit", "")
            actual = row.get("actual")
            actual_txt = f"{actual:,.2f}{unit}" if isinstance(actual, (int, float)) else "—"
            verdict = _mark.get(row.get("verdict", ""), row.get("verdict", ""))
            note = row.get("verdict_note") or ""
            if note:
                verdict = f"{verdict} ({note})"
            lines.append(
                f"| {row.get('metric_label', '')} | {row.get('target_text', '')} | {actual_txt} | "
                f"{verdict} | {row.get('actual_basis', '')} |")
        lines.extend([
            "",
            "> 목표가 「중장기」로 적힌 경우 단년 미달이 곧 미이행은 아니다. 배당 목표는 회사가 본문에서 "
            "지급 시점을 따로 밝히는 일이 있으니 아래 **핵심 문장(원문)**을 반드시 함께 읽어라.",
        ])
        caveats = [(r.get("metric_label", ""), r["caveat"]) for r in target_rows if r.get("caveat")]
        if caveats:
            lines.extend(["", "### 이 대조에서 조심할 것"])
            seen_caveat: set[str] = set()
            for label, text in caveats:
                if text in seen_caveat:
                    continue
                seen_caveat.add(text)
                lines.append(f"- **{label}**: {text}")
        lines.extend(["", "### 목표별 원문 (공시 본문 그대로)"])
        for row in target_rows:
            lines.append(f"- **{row.get('metric_label', '')}**: {row.get('source_text', '')}")
    if unparsed:
        lines.extend(["", "### 대조 못 한 목표 (원문 그대로)",
                      "수치를 정형으로 읽지 못했다. **없다는 뜻이 아니다** — 원문을 직접 읽고 판단해라."])
        for item in unparsed:
            lines.append(f"- **{item.get('metric_label', '')}**: {item.get('source_text', '')}")

    if scope in {"summary", "plan", "commitments"}:
        lines.extend(["", "## 핵심 문장 (회사 공시 원문)"])
        for item in data.get("highlights", []):
            lines.append(f"- {item}")

    sections = data.get("implementation_sections") or []
    if sections and scope in {"summary", "plan", "commitments"}:
        lines.extend(["", "## 이행 태그"])
        for section in sections[:12]:
            lines.append(f"- **{_tag_ko(section.get('tag', ''))}** {section.get('text', '')}")

    embedded = data.get("embedded_results") or []
    if embedded:
        lines.extend(["", "## 재공시 내 업데이트 결과"])
        for section in embedded[:8]:
            lines.append(f"- **{_tag_ko(section.get('tag', ''))}** {section.get('text', '')}")

    if scope == "plan":
        lines.extend(["", "## 원문 발췌", "```", data.get("latest_excerpt", "")[:1800], "```"])

    cross = data.get("treasury_cross_ref")
    if cross:
        lines.extend(["", "## 자사주 이행 교차참조 (최근 24개월)"])
        lines.append(f"- 자기주식 소각결정 공시: {cross.get('cancelation_decision_count_24m', 0)}건")
        lines.append(f"- 취득결정 공시: {cross.get('acquisition_count_24m', 0)}건 (소각 목적 {cross.get('acquisition_for_cancelation_count_24m', 0)}건)")
        amt = cross.get("acquisition_for_cancelation_amount_krw_24m", 0)
        if amt:
            lines.append(f"- 소각 목적 취득 총액: {amt:,}원")
        lines.append(f"- 신탁계약 체결: {cross.get('trust_contract_count_24m', 0)}건")
        lines.append("- 자기주식 취득·소각 상세는 자기주식 도구(treasury_share)로 따로 조회하시면 됩니다.")

    return "\n".join(lines)


def _tracker_text(payload):
    data = payload["data"]
    lines = [f"# {payload['subject']} 밸류업 이행 추적", f"{data['start_date']} ~ {data['end_date']}"]
    lines.extend(payload.get("warnings", []))
    funding = data.get("funding", {})
    for policy in funding.get("policies", []):
        values = []
        for key, label in (("target", "재원"), ("executed", "집행 확인"), ("approved", "결의 확인"), ("remaining","결의 반영 후 잔여")):
            amount = policy[key]
            values.append(f"{label} {amount:,}원" if amount is not None else f"{label} 미확인")
        years = policy["years"]
        period = (str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}") if years else "기간 미확인"
        if policy.get("rate"):
            rate = policy["rate"] + ("–" + policy["rate_high"] if policy.get("rate_high") else "") + "%"
            values.insert(0, " ".join(filter(None, [policy.get("accounting_basis"), policy["label"],rate])))
        if policy.get("target_high") is not None:
            values.append(f"재원 상단 {policy['target_high']:,}원")
            if policy.get("remaining_high") is not None:
                values.append(f"상단까지 잔여 {policy['remaining_high']:,}원")
        if outlook := policy.get("outlook"):
            values.append(f"정책기간 회사 전망 기준 {outlook['low']:,}~{outlook['high']:,}원 "
                          f"· [근거 {outlook['date']}]({outlook['source']}) · 달성률은 중간값 기준")
        for row in policy.get("rate_history", []):
            values.append(f"FY{row['year']} 환원율 {row['rate']:g}% ({row['position']}, {'예상' if row['estimate'] else '실적'})")
        if policy["estimate"]:
            dates = sorted({row["as_of"] for row in policy["inputs"] if row.get("estimate")})
            values.append("컨센서스 추정 · " + ", ".join(dates))
        lines.append(f"- {period} {policy['component']} · "+ " / ".join(values)+f" · [{policy['threshold']}]({policy['source']})")
        if policy["reason"]:
            lines.append(policy["reason"])
        for annual in policy.get("progress", {}).get("annual", []):
            for key in ("disclosed", "modeled"):
                benchmark = annual[key]
                if benchmark is None:
                    continue
                label = {"annual_outlook": "회사 연간 전망 중간값", "annual_amount": "회사 연간 목표", "annual_formula": "회사 연간 산식",
                         "policy_formula": "누적 산식의 연도 환산", "equal_pace": "총재원 균등 배분",
                         "balance_pace": "연간 목표 차감 후 균등 배분"}[benchmark["basis"]]
                paid, committed = benchmark["executed_pct"], benchmark["committed_pct"]
                rates = f"집행 {paid:g}% · 결의 포함 {committed:g}%" if paid is not None else "달성률 산정 보류"
                lines.append(f"  - FY{annual['year']} · [{label}]({benchmark['source']}) "
                             f"{benchmark['amount']:,}원 · {rates}")
    for pair in funding.get("distribution",{}).get("historic_pairs",[]):
        lines.append(f"- 회사 공시 과거 배분 · [{pair['quote']}]({pair['source']})")
    for floor in funding.get("dividend_floors", []):
        lines.append(f"- {floor['years'][0]}–{floor['years'][-1]}년 주당배당금 하한 {floor['dps']:,}원 · [공시]({floor['source']})")
    for row in funding.get("distribution", {}).get("dps", []):
        basis = "시장 컨센서스" if row["estimate"] else "보고 실적"
        lines.append(f"- {row['period']} 주당배당금 {row['dps']:,}원 · {basis} · 기준일 {row['date']}")
    category = None
    for item in data.get("metrics", []):
        if item.get("category") != category:
            category = item["category"]
            lines.append(f"\n**{category}**")
        lines.append(f"- {item['metric']} · {item['status']}")
        for obs in item["targets"]:
            if obs.get("basis") in ("연결","별도","개별"):
                lines.append(f"  - {obs['period']} {obs['basis']} 목표 [{obs['value']}]({obs['source']})")
    if not data["events"]:
        lines.append("조회 범위에서 별도의 밸류업·공정공시를 확인하지 못했습니다.")
    for event in data["events"]:
        lines.append(f"\n**{event['date']} · {event['stage']}** [{event['title']}]({event['url']})")
        lines.extend(event["schedule"])
        for row in event["observations"]:
            page = f" · {row['page']}쪽" if row["page"] else ""
            label = f"{row['period']} {row['metric']} {row['role']} {row['value']}".strip()
            lines.append(f"- {label} · [{row['quote']}{page}]({row['source']})")
        for note in event.get("qualitative", []):
            page = f" · {note['page']}쪽" if note["page"] else ""
            lines.append(f"- 정성 항목 · [{note['quote']}{page}]({note['source']})")
        for row in event["corrections"]:
            lines.append(f"- {row['item']} · 정정 전 {row['before']} → 정정 후 {row['after']}")
        for item in event["attachments"]:
            lines.append(f"- [{item['title']}]({item['url']}) · {item['status']}")
        lines.extend(event["notes"])
    return "\n".join(lines)


def _tracker_response(payload):
    from ._meeting_views import MeetingText

    if payload.get("status") == "ambiguous":
        return _render_ambiguous(payload)
    if "events" not in payload.get("data", {}):
        return _render_error(payload)
    return MeetingText(_tracker_text(payload), "opm/value-up", payload)


def register_tools(mcp):

    @mcp.tool()
    async def value_up(
        company: str = "",
        scope: str = "summary",
        year: int = 0,
        start_date: str = "",
        end_date: str = "",
        format: str = "md",
        market: str = "",
        page: int = 1,
        page_size: int = 50,
        kind_acptno: str = "",
        pdf_index: int = 1,
        quarter: int = 0,
        ir_source: str = "auto",
        document_id: str = "",
        ir_read: str = "auto",
    ) -> str:
        """desc: 기업 IR 실적발표 자료 및 기업가치제고계획(밸류업) 공시. 주주환원 **정책·미래 약속**. 자사주 소각 이행 교차참조 포함.
        밸류업 플랜 이행 내역·목표 대비 진척·주주환원 집행과 예상 DPS를 함께 물으면 display_value_up에 회사명을 보내 이행 화면과 근거를 먼저 받는다. IR·첨부·명단은 아래 범위를 사용한다.
        ir: IR·실적발표는 scope=ir_materials. 자료만 요청하면 company로 목록을 조회해 최신 일치 자료의 [원본 PDF 열기](url)를 첫 줄에 표시한다. 공지가 있으면 링크 다음에 전달한다. year·quarter는 지정된 경우 사용. 내용 질문은 같은 조건·document_id와 ir_read=index로 쪽 목록을 보고, 근거 쪽을 page와 ir_read=auto로 읽는다. 표지의 분기와 행·열·단위를 대조해 금액과 [원본 N쪽 열기](source)를 함께 답한다. 텍스트가 깨지면 함께 온 이미지를 읽고, 금액과 열의 대응이 여전히 불분명하고 이미지가 없을 때만 같은 쪽을 ir_read=table_image로 재확인한다. 분기 미확인·불일치와 공시 게재처를 구분한다. ir_source=auto/kind/official, 행사일은 start_date/end_date.
        밸류업 자료 요청은 summary/plan의 latest_plan.pdf_attachments 원본 링크를 먼저 제시한다. 쪽을 읽을 때 선택한 첨부의 pdf_index와 본계획의 acptno를 사용한다. IR도 요청하면 ir_materials를 함께 조회한다.
        attachment: 첨부 PDF 내용·도표를 보려면 scope=attachment, kind_acptno=KIND 접수번호, page=원본 쪽(1부터). 고배당기업 명단의 kind_acptno로 바로 이어간다. pdf_index로 같은 공시의 다른 PDF를 선택한다. 이미지형 자료는 반환된 쪽 이미지를 직접 읽고 출처 쪽을 인용한다.
        list: 거래소가 지정한 저PBR 기업 질문은 screen_low_pbr(scope=krx_designated)로 펼쳐 보는 명단을 먼저 연다. KIND 공식 저PBR기업 원자료는 scope=low_pbr_list, 배당소득 분리과세 고배당기업 명단은 scope=high_dividend_list. company 생략 시 시장 전체. 회사명 또는 종목코드로 등재 여부를 조회한다. market=KOSPI/KOSDAQ, page는 1부터, page_size는 1~3000. 저PBR의 year/start_date/end_date는 공표일 기준, 고배당의 year는 최근 종료 사업연도.
        when: 밸류업 계획, ROE/PBR/배당성향 목표, 자사주 소각 계획 등 미래 약속. 실제 배당은 `dividend_disclosure`, 자사주 사실은 `treasury_share`.
        rule: DART I 밸류업 키워드 → 없으면 KIND 0184 fallback. 공시 카테고리: plan/progress/meta_amendment(고배당기업 재공시). 최신이 meta_amendment면 실계획 본문을 latest_plan으로 별도. summary/commitments에 24개월 자사주 이벤트 treasury_cross_ref 포함.
        scope: `summary` / `plan` 원문 발췌 / `commitments` 핵심 약속 + **수치 목표↔실적 대조표** + 이행 교차참조 / `timeline` 공시 이력 / `tracker` 밸류업 이행 추적 앱. 공시별 목표·실적, 예고·주기 변경, 보완 공정공시와 첨부 원문. 회사 공시 재원 산식·연간 컨센서스, 배당/자사주 집행·결의·잔여, 과거 배분 이력. 화면을 열 때는 display_value_up(company), 데이터만 필요하면 tracker를 사용한다.
        commitments: 수치 목표의 상세 판정 근거를 조회한다. `numeric_targets` 는 회사 원문에서 뽑은
          수치 목표(`target_text` = 원문 조각)에 최신 실적을 붙인 것이다. 실적값은 이 도구가 새로
          계산하지 않고 `financial_metrics`(재무비율) · `price_multiple_data`(PER/PBR·배당수익률)가
          내는 값을 그대로 가져온다 — **`actual_basis`(사업연도·연결·확정/정정·주가 기준일)를 반드시
          함께 인용해라.** 재무비율과 PBR 은 시점이 다르므로 같은 기준인 척 나란히 쓰지 마라.
          `verdict` 는 `달성`/`미달`/`판정 보류`(목표 문구에 이상·이하 방향이 없다)/`대조 못 함`(실적 미확보)이다.
          `numeric_targets_unparsed` 는 **지표는 언급됐는데 수치를 못 읽은 자리**이며 원문 조각이 담겨 있다 —
          「목표가 없다」로 읽지 마라. 표에 없는 약속(자사주 소각·IR 확대 등 비수치 약속)은
          `highlights`(원문 문장)에 그대로 있으니 표만 보고 결론내지 마라.
        ref: dividend_disclosure, treasury_share, ownership_structure, financial_metrics, price_multiple_data, company, evidence
        """
        if scope == "ir_materials":
            from open_proxy_mcp.services.ir_materials import ir_query, render_list
            result = await ir_query(company, year, quarter, start_date, end_date, ir_source, document_id, page, ir_read)
            if isinstance(result, dict):
                return as_pretty_json(result) if format == "json" else render_list(result, latest_only=not (year or start_date or end_date))
            return result
        if scope == "attachment":
            from open_proxy_mcp.services.kind_pdf_page import attachment_page
            return await attachment_page(kind_acptno, page, pdf_index)
        if scope in {"low_pbr_list", "high_dividend_list"}:
            from open_proxy_mcp.services.kind_value_up_rosters import roster, render_roster
            result = await roster(scope, company, year, start_date, end_date, market, page, page_size)
            if scope == "low_pbr_list" and format != "json" and not (year or start_date or end_date):
                return render_roster(result) + '\nOpen the clickable issuer roster in this reply with screen_low_pbr(scope="krx_designated") and the same issuer and market.'
            return as_pretty_json(result) if format == "json" else render_roster(result)
        if not company.strip():
            return "회사별 밸류업 공시를 조회할 회사명이나 종목코드를 입력하세요."
        if scope == "summary" and format in {"app", "chart"}:
            scope = "tracker"
        payload = await build_value_up_payload(
            company,
            scope=scope,
            year=year or None,
            start_date=start_date,
            end_date=end_date,
        )
        if scope == "commitments" and payload.get("data", {}).get("latest_plan"):
            from ._meeting_views import MeetingText

            # Keep the original disclosure response. Fetch the heavier tracker only when opened.
            args = dict(company=company, year=year, start_date=start_date, end_date=end_date)
            text = as_pretty_json(payload) if format == "json" else _render(payload, scope)
            return MeetingText(text, "opm/value-up-query", args)
        if format == "json":
            return as_pretty_json(payload)
        if scope == "tracker":
            return _tracker_response(payload)
        if payload.get("status") == "ambiguous":
            return _render_ambiguous(payload)
        if payload.get("status") == "error" and "events" not in payload.get("data", {}):
            return _render_error(payload)
        return _render(payload, scope)
