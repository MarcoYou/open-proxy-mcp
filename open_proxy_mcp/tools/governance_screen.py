"""Bulk, source-bound governance reading and LLM triage."""
from __future__ import annotations

from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

from open_proxy_mcp.services.contracts import as_pretty_json
from open_proxy_mcp.services.control_severance import provision_lines
from open_proxy_mcp.services.governance_patterns import governance_detail_lines
from open_proxy_mcp.services.seat_wording import seat_lines
from open_proxy_mcp.services.governance_screen import build_governance_screen_payload

_TRIAGE = {"priority_review": "우선 검토", "review": "검토", "monitor": "관찰",
           "procedure_review": "선임 절차 검토",
           "needs_evidence": "중요한 사실 충돌 확인 필요 (위험 확정 아님)",
           "no_adverse_signal_in_reviewed_scope": "평가한 범위에서 불리한 신호 미확인",
           "not_assessed": "평가 미완료"}
_CATEGORY = {"minority_shareholder_treatment": "소수주주 대우", "related_party_conflict": "이해상충",
             "board_accountability": "이사회 책임", "disclosure_reliability": "공시 신뢰성",
             "control_process": "경영권 관련 절차", "other": "기타"}
_FINDING = {"supported_risk": "근거 있는 우려", "no_adverse_signal": "불리한 신호 미확인", "unresolved": "미확인"}
_MATERIALITY = {"high": "높음", "moderate": "중간", "low": "낮음"}
_FACT = {"disclosed_fact": "공시된 사실", "party_claim": "당사자 주장", "court_ruling": "법원 판단",
         "conditional_plan": "조건부 계획", "unknown": "성격 미확인"}
_PROCEDURE = {"not_applicable": "해당 없음", "alleged": "혐의·주장", "filed": "신청·제기",
              "pending": "진행 중", "interim_order": "잠정적 결정", "final_ruling": "최종 판결",
              "appealed": "불복 절차", "settled": "합의·종결", "withdrawn": "취하·철회", "unknown": "미확인"}
_IMPACT = {"observed": "관찰된 영향", "prospective": "장래 영향", "unknown": "영향 미확인"}
_REELECTION_STAGE = {"proposed": "상정", "passed": "가결"}


def _details(label: str) -> str:
    return "<details><summary>" + label + "</summary>"


def audit_reelection_view(payload):
    cases = []
    for row in payload["companies"]:
        assessment = row.get("assessment") or {}
        if assessment.get("status") != "accepted_unreviewed":
            continue
        sources = {s["source_id"]: s for s in row["assessment_task"]["sources"]}
        for finding in assessment["findings"]:
            case = finding.get("early_audit_reelection")
            if not case:
                continue
            evidence = []
            for key, label in (("prior_term_refs", "종전 재직·임기"), ("resignation_refs", "사임"), ("election_refs", "분리선출")):
                for ref in case[key]:
                    url = urlsplit(sources[ref["source_id"]]["source_url"])
                    receipt = parse_qs(url.query).get("rcpNo", [""])[0]
                    evidence.append({"label": label, "receipt": receipt, "quote": ref["quote"]})
            cases.append({"company": (row.get("company") or {}).get("corp_name") or row["query"],
                          "candidate": finding["candidate_name"], "stage": _REELECTION_STAGE[case["stage"]],
                          "meeting": finding["event_date"], "evidence": evidence})
    if cases:
        return {"kind": "audit_reelection", "cases": cases, "company_count": len(payload["companies"]),
                "as_of": payload["as_of"]}


def render_governance_screen(payload: dict[str, Any]) -> str:
    lines = ["# 거버넌스 검토", "", payload["notice"], ""]
    if payload.get("warnings"):
        lines += ["## 회사 식별 확인", "", *payload["warnings"], ""]
    lines += [
             f"기준일: {payload['as_of']} · 대상: {len(payload['companies'])}개사", "",
             "| 회사 | 현재 상태 | 검토 순서 | 임기 중 감사위원 분리선출 |", "|---|---|---|---|"]
    for row in payload["companies"]:
        name = (row.get("company") or {}).get("corp_name") or row["query"]
        status = {"assessed": "LLM 평가 수용", "assessment_pending": "LLM 판독 대기",
                  "company_failed": "원천 조회 실패", "company_unresolved": "회사 식별 필요"}.get(row["status"], row["status"])
        triage = _TRIAGE.get((row.get("triage") or {}).get("disposition"), "해당 회사만 재조회")
        markers = [f"{f['candidate_name']} ({_REELECTION_STAGE[case['stage']]})"
                   for f in (row.get("assessment") or {}).get("findings", [])
                   if (case := f.get("early_audit_reelection"))]
        lines.append(f"| {name.replace('|', '/')} | {status} | {triage} | {', '.join(markers) or '—'} |")
    for row in payload["companies"]:
        name = (row.get("company") or {}).get("corp_name") or row["query"]
        lines += ["", f"## {name}", ""]
        lines += row.get("warnings") or []
        if not row.get("assessment_task"):
            lines += ["이 회사의 식별 또는 원천 조회를 완료하지 못했습니다. 다른 회사 결과는 계속 사용할 수 있습니다."]
            continue
        task = row["assessment_task"]
        if task.get("pattern_sources"):
            lines += ["### 정관·발행 원문 검토 후보", ""]
        for record in task.get("pattern_sources", []):
            for signal in record["signals"]:
                lines.append(f"- {signal['label']} · {signal['check']} [{record.get('report_name') or '공시 원문'}]({record['source_url']})")
                lines.extend(provision_lines(signal) + seat_lines(signal) + governance_detail_lines(signal))
        for pair in task.get("severance_dispute_followups", []):
            rc = pair["dispute_receipt"]
            lines.append(f"- 분쟁 공시 이후의 퇴직보상 변경안 · {pair['dispute_published']} → {pair['amendment_published']} · 실제 개시일과 가결 여부 확인 [분쟁 공시](https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rc})")
        for pair in task.get("allotment_followups", []):
            lines.append(f"- 정관 변경안 이후 제3자배정 공시 · 가결·시행일과 인용 조항 대조 필요 ({pair['amendment']}, {pair['allotment']})")
        lines += ["최근 1년의 일부 공시 종류·쪽·원문만 읽은 범위입니다. 조회되지 않은 항목은 문제가 없다는 뜻이 아닙니다.",
                  "기준일 당일 공시와 주총 결과를 포함한 회사 검토입니다. 당일 공시의 장중 선후관계는 검증하지 않았습니다.",
                  f"원문 {len(task['sources'])}건 · 새 접수번호 후보 {len(row['delta']['items'])}건 · 검토 중요도 기준 {_MATERIALITY[task['review_materiality']]}"]
        if row["delta"]["items"]:
            lines += ["", "새로 확인할 공시:"]
            for item in row["delta"]["items"]:
                rc = item["rcept_no"]
                lines.append(f"- {item.get('published', '')} [{item.get('report_nm') or rc}](https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rc}) · {rc}")
        lines += ["", _details("다음 호출에 사용할 checkpoint"), "", "```json",
                  as_pretty_json(row["delta"]["checkpoint"]), "```", "", "</details>"]
        accepted = row.get("assessment") or {}
        if accepted.get("status") == "accepted_unreviewed":
            lines += ["", accepted["summary"]]
            for finding in accepted["findings"]:
                lines += ["", f"### {_CATEGORY[finding['category']]}: {_FINDING[finding['disposition']]} ({_MATERIALITY[finding['materiality']]})",
                          f"- 당사자: {finding['actor']} · 사건: {finding['event']}",
                          f"- 관찰: {finding['observation']}", f"- 판단: {finding['rationale']}",
                          f"- 근거 성격: {_FACT[finding['fact_status']]} · 절차: {_PROCEDURE[finding['procedural_state']]} · {_IMPACT[finding['impact_state']]}",
                          f"- 회사·후보와의 관련성: {finding['relevance']}"]
                if finding.get("event_date") or finding.get("case_or_round"):
                    lines.append(f"- 사건일: {finding.get('event_date') or '미상'} · 사건·회차: {finding.get('case_or_round') or '미상'}")
                if finding.get("pattern"):
                    from open_proxy_mcp.services.governance_patterns import PATTERNS
                    label = "정관 변경 후 제3자배정" if finding["pattern"] == "allotment_after_amendment" else PATTERNS[finding["pattern"]][0]
                    lines.append(f"- 검토 유형 · {label}")
                if comp := finding.get("severance_comparison"):
                    lines.append(f"- 공시상 추가 보상 총액 {comp['additional_total_krw']:,}원")
                    for key, label in (("pct_of_cash", "현금및현금성자산"), ("pct_of_acquisition_price", "인수가격")):
                        if comp[key] is not None:
                            lines.append(f"  - {label} 대비 {comp[key]:g}%")
                if case := finding.get("early_audit_reelection"):
                    lines.append(f"- 임기 중 감사위원 분리선출 {_REELECTION_STAGE[case['stage']]} · "
                                 f"종전 만료일 {case['prior_term_end']} · 주총일 기준 잔여 {case['remaining_days_at_meeting']}일")
                    if timing := case.get("voting_cap_change"):
                        relation = "구간 안" if timing["between_meeting_and_prior_term_end"] else "구간 밖"
                        lines.append(f"- 최대주주 합산 3% 적용 확대 시행일 {timing['effective_date']} · "
                                     f"주총일 다음 날부터 종전 만료일까지의 {relation}. 회사·후보별 적용 요건 확인 필요.")
                    for label, field in (("종전 재직·임기", "prior_term_refs"), ("사임", "resignation_refs"),
                                         ("분리선출 안건", "election_refs")):
                        for ref in case[field]:
                            source = next(s for s in task["sources"] if s["source_id"] == ref["source_id"])
                            lines.append(f"- [{label} 근거]({source['source_url']}) {ref['quote']}")
                for ref in finding["evidence_refs"]:
                    source = next(s for s in task["sources"] if s["source_id"] == ref["source_id"])
                    lines.append(f"- [공시 원문]({source['source_url']}): {ref['quote']}")
                for ref in finding["counterevidence"]:
                    source = next(s for s in task["sources"] if s["source_id"] == ref["source_id"])
                    lines.append(f"- [반대 근거·보완 공시]({source['source_url']}): {ref['quote']}")
                for gap in finding["gaps"]:
                    lines.append(f"- 미확인: {gap['question']} · 다음 확인: {gap['next_action']}")
            skips = [*accepted["skipped_checks"], *accepted["implicit_skipped_checks"]]
            if skips:
                lines += ["", "평가에서 건너뛴 항목:"] + [f"- {_CATEGORY[g['category']]}: {g['question']}" for g in skips]
        elif accepted.get("status") == "rejected":
            lines += ["", "제출 평가의 과업 식별 또는 원문 인용이 맞지 않아 수용하지 않았습니다. 다른 회사 평가에는 영향이 없습니다."]
        lines += ["", _details("LLM 판독 과업 · 원문 · 이어 읽기"), "",
                  "```json", as_pretty_json(task), "```", "", "</details>"]
    if payload["submission_errors"] or payload["unmatched_task_ids"]:
        lines += ["", "## 제출 확인", "", "일부 입력 또는 이전 과업 평가를 수용하지 않았습니다.",
                  "```json", as_pretty_json({"submission_errors": payload["submission_errors"],
                                             "unmatched_task_ids": payload["unmatched_task_ids"]}), "```"]
    lines += ["", _details("평가 제출 JSON 명세"), "", "```json",
              as_pretty_json(payload["assessment_schema"]), "```", "", "</details>", "",
              "누락은 해당 항목만 표시하고 진행합니다. 다음 조회는 사용자가 호출할 때 실행하며 예약 작업이나 실제 투표를 만들지 않습니다."]
    return "\n".join(lines)


def register_tools(mcp):
    @mcp.tool()
    async def governance_screen(
        companies: list[str], as_of: str = "", governance_assessments: list[dict[str, Any]] | None = None,
        evidence_sources: list[dict[str, Any]] | None = None, review_materiality: str = "moderate",
        since: str = "", known_receipts: list[str] | None = None, format: str = "md", pattern_review: bool | Literal["퇴직금", "이사정원", "정관"] = False,
    ) -> str:
        """desc: 명시한 최대 30개사의 공시 원문을 모아 호출 LLM이 거버넌스 우려를 검토하고 중요도별 검토 순서를 반환. 사람 미검토 파일럿.
        when: 최근 1년 거버넌스 리스크 상승 기업과 공시 타임라인은 screen_shareholder_risk(period=year). 이번 주 주주행동 리스크 상승 회사와 공개서한·공시 근거는 screen_shareholder_risk를 바로 호출한다. 시장 전체에서 감사위원 자진사임 후 분리선출한 회사를 찾을 때는 screen_audit_reelections부터 호출한다. 개별 회사의 소수주주 대우·이해상충·이사회 책임·공시 신뢰성·경영권 절차, 감사위원 자진사임 후 같은 사람을 분리선출했는지 확인할 때는 후보 회사별 종전 재직·사임·상정 또는 가결 원문을 대조해 평가를 제출한다. 근로복지기금에 자사주를 출연한 사유와 주주 영향도 회사별 공시로 검토한다. 시장 전체의 출연 결정·실제 수령 공시 찾기는 screener의 기금출연 보기.
        pattern_review: 정관·주총의 조건부 상정·묶음 표결·선임 인원 상한과 허용 문구·임기 분산·제3자배정 확대, 경영권 변동 특별퇴직금(황금낙하산)·퇴직금 별도 한도, 전환사채(CB)·교환사채(EB)의 발행조건을 검토할 때 true. 전체시장 후보는 screener의 정관·발행 보기.
            "이사정원"이면 주총 소집공고·결과·소집결의·위임장 권유 공시를 먼저 읽는다. "퇴직금"이면 회사 주총 공고, 지분증권 증권신고서와 사업보고서를 우선 읽는다.
        format: md/json/chart. 정관 신구대조·조항 선택·같이 표결한 안건은 format=chart로 조회. "정관" 검토는 소집공고·결과 공시의 같은 회의일과 의안번호를 대조.
        rule: 먼저 assessment_task 원문을 읽고 같은 인자+governance_assessments로 재호출. 공개매수·행동주의·소송 자체는 부정 신호가 아니며 당사자 주장과 판결·계약과 결제를 구분. 누락은 해당 항목만 건너뜀. 실제 투표 없음.
        evidence_sources: [{company: 입력 회사명, sources: [{type: dart, rcept_no: 14자리, focus_terms?: [...], text_offset?: 0, text_chars?: 12000}]}]. 회사당 최대 5건. 현재 source 요청을 유지하고 필요한 원문 창을 추가/교체하면 task_id도 변경.
        since: YYYYMMDD. known_receipts와 함께 새 접수번호 목록을 좁힐 뿐 평가 원문 범위는 유지. 호출자가 checkpoint를 보존하며 예약 작업은 만들지 않음.
        ref: proxy_contest, evidence, company
        """
        if format not in {"md", "json"}:
            raise ValueError("format must be md or json")
        payload = await build_governance_screen_payload(
            companies, as_of=as_of, governance_assessments=governance_assessments,
            evidence_sources=evidence_sources, review_materiality=review_materiality,
            since=since, known_receipts=known_receipts, pattern_review=pattern_review)
        text = as_pretty_json(payload) if format == "json" else render_governance_screen(payload)
        if pattern_review == "정관" and format != "json":
            from ._meeting_views import MeetingText
            meetings = [{**m, "company": (r.get("company") or {}).get("corp_name") or r["query"]}
                        for r in payload["companies"] for m in r.get("charter_meetings", [])]
            if meetings:
                return MeetingText(text, "opm/charter", {"meetings": meetings, "notes": payload.get("warnings", [])})
        audit = audit_reelection_view(payload)
        if audit:
            from ._meeting_views import MeetingText
            return MeetingText(text, "opm/agenda", audit)
        return text
