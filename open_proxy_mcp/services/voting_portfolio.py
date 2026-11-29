"""Carry a portfolio in the caller's conversation without storing its voting reports."""
from __future__ import annotations

import base64
import hmac
import json
import logging
import zlib
from datetime import date, datetime, timedelta

from open_proxy_mcp.clock import KST

from open_proxy_mcp.dart.client import _ctx_opendart_key


def _key():
    key = _ctx_opendart_key.get()
    return hmac.digest(key.encode(), b"opm-portfolio-v1", "sha256") if key else None


def record(row):
    key = _key()
    if not key:
        return None
    body = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
    body = zlib.compress(body)
    sig = hmac.digest(key, body, "sha256")
    return base64.urlsafe_b64encode(sig + body).decode()


def read_record(token):
    key = _key()
    if not key or not isinstance(token, str):
        return None
    try:
        raw = base64.b64decode(token, altchars=b"-_", validate=True)
        if not hmac.compare_digest(raw[:32], hmac.digest(key, raw[32:], "sha256")):
            return None
        return json.loads(zlib.decompress(raw[32:]))
    except (ValueError, TypeError, UnicodeError, zlib.error):
        return None


def _gateway_unavailable(reply):
    return reply.get("error") == "judge_unreachable" or (
        reply.get("error") == "judge_http_error" and reply.get("status") in {502, 503, 504})


def decisions(items):
    for item in items:
        if item.get("decision"):
            yield item
        yield from decisions(item.get("children", []))


MEETING_TYPES = {"annual": "정기주총", "extraordinary": "임시주총"}
ISSUE_LABELS = {"against": "반대 권고 있음", "review": "검토 필요", "clear": "이슈 없음", "open": "분석 미완료"}


def issue_category(row):
    if row["status"] not in {"done", "reported"}:
        return "open"
    choices = {item["decision"] for item in decisions(row.get("groups") or [])}
    if "AGAINST" in choices:
        return "against"
    return "clear" if choices == {"FOR"} else "review"


def advice_row(view, arguments):
    report = arguments.get("report") or {}
    if not report.get("portfolio") or not view.get("company") or not view.get("receipt"):
        return None
    groups = view["groups"]
    votes = list(decisions(groups))
    case = read_record(report.get("portfolio_case"))
    verified = (case and case.get("kind") == "case" and case.get("case_id") == arguments.get("case_id")
                and case.get("receipt") == view["receipt"] and case.get("canonical") == view["company"]
                and case.get("cutoff_at") == arguments.get("cutoff_at")
                and set(case["ids"]) == {str(v["id"]) for v in votes})
    incomplete = not verified or view["problems"] or any(row.get("unchecked") for row in votes)
    prepared = read_record(report.get("portfolio_preparation"))
    name = view["company"]
    meeting_type = None
    facts = {}
    if prepared and prepared.get("canonical") == name and prepared.get("receipt") == view["receipt"]:
        name = prepared["company"]
        meeting_type = prepared.get("meeting_type")
        facts = {k: prepared[k] for k in ("ticker", "shareholder_proposal") if k in prepared}
    if not facts.get("ticker") and verified:
        facts["ticker"] = ((view.get("publication") or {}).get("metadata") or {}).get("종목코드")
    status = "reported" if report.get("portfolio_export") else "done"
    return {**facts, "company": name, "canonical": view["company"], "receipt": view["receipt"], "meeting": report.get("meeting", ""),
            "meeting_type": meeting_type, "status": "review" if incomplete else status, "groups": groups, "settings": view["settings"],
            "cutoff_at": arguments.get("cutoff_at", ""), "problems": view["problems"],
            "reason": "" if verified else "전체 표결 목록과 기준시각의 대조 필요"}


async def prepare_company(company, year, meeting_type, cutoff, receipt=""):
    from .shareholder_meeting import build_shareholder_meeting_payload
    p = await build_shareholder_meeting_payload(company, scope="summary", year=year or None, meeting_type=meeting_type)
    if p.get("status") == "no_filing" and not year and not receipt and meeting_type == "extraordinary":
        p = await build_shareholder_meeting_payload(company, scope="summary", meeting_type=meeting_type,
                                                    lookback_months=60)
        if p.get("status") == "no_filing":
            return {"company": company, "status": "unavailable", "reason": "최근 5년 내 임시주총 소집공고를 찾지 못했습니다."}
    data = p.get("data") or {}
    ticker = (data.get("identifiers") or {}).get("ticker")
    notice = data.get("notice") or {}
    selection = data.get("selected_meeting") or {}
    target = notice.get("rcept_no")
    if receipt and target != receipt:
        # The candidates were resolved for this issuer. Never trust a bare receipt as a company identifier.
        matching = next((item for item in data.get("alternative_meetings") or []
                         if item.get("notice_rcept_no") == receipt), None)
        if not matching:
            return {"company": company, "status": "unavailable", "reason": "지정한 소집공고와 해당 회사의 조회 회차가 다릅니다."}
        canonical = data.get("canonical_name")
        pinned = await build_shareholder_meeting_payload(canonical or company, scope="summary", rcept_no=receipt)
        if pinned.get("status") not in {"exact", "partial"}:
            return {"company": company, "status": "unavailable", "reason": "확인한 회차의 소집공고를 읽을 수 없습니다."}
        data = {**(pinned.get("data") or {}), "canonical_name": canonical}
        selection = matching
        target = receipt
    day = selection.get("meeting_date")
    if not day or not target or p.get("status") not in {"partial", "exact"}:
        return {"company": company, "status": "unavailable", "reason": "회차 또는 소집공고를 특정할 수 없습니다."}
    cutoff = cutoff or (date.fromisoformat(day[:10]) - timedelta(days=1)).isoformat() + "T17:00:00+09:00"
    notice_info = data.get("meeting_info") or {}
    observed = {"정기": "annual", "임시": "extraordinary"}.get(notice_info.get("meeting_type"))
    if notice_info.get("meeting_type_conflict"):
        observed = None
    from .portfolio_facts import shareholder_proposals
    groups = data.get("agendas") or []
    return {"ticker": ticker, "shareholder_proposal": shareholder_proposals(groups),
            "company": company, "canonical": data.get("canonical_name") or company, "status": "ready",
            "receipt": target, "meeting": day, "meeting_type": observed, "cutoff_at": cutoff, "groups": groups}


def combine(companies, records):
    rows = {name: {"company": name, "status": "pending"} for name in companies}
    rank = {"pending": 0, "unavailable": 1, "ready": 2, "review": 3, "reported": 4, "done": 5}
    invalid = 0
    for token in records:
        row = read_record(token)
        if not row or row.get("status") not in rank:
            invalid += 1
            continue
        name = row["company"]
        if name not in rows:
            continue
        prior = rows[name]
        if prior.get("receipt") and row.get("receipt") and prior["receipt"] != row["receipt"]:
            rows[name] = {"company": name, "status": "unavailable", "conflict": True,
                          "reason": "서로 다른 주총 회차가 포함됐습니다. 비교할 회차의 기록만 선택하세요."}
        elif not prior.get("conflict") and rank[row["status"]] >= rank[prior["status"]]:
            rows[name] = row
    return rows, invalid


def _case_map(case, row):
    ballots = case.get("ballots_draft")
    if (not case.get("case_id") or not ballots or case.get("company") != row["canonical"]
            or case.get("notice_rcept_no") != row["receipt"] or case.get("cutoff_at") != row["cutoff_at"]):
        return None
    return {"case_id": case["case_id"], "ballots": {
        str(b["ballot_unit_id"]): {k: b[k] for k in ("title", "proposer") if b.get(k)}
        for b in ballots}}


async def notice_charter_clauses(row):
    """Only quote the pinned convocation notice. Later voting outcomes are outside the cutoff."""
    from .charter_vote_view import notice_comparison
    from .shareholder_meeting import build_shareholder_meeting_payload
    # A DART receipt identifies the filing day, without a publication time.
    cutoff_day = datetime.fromisoformat(row["cutoff_at"]).astimezone(KST).strftime("%Y%m%d")
    if row["receipt"][:8] >= cutoff_day:
        return None
    response = await build_shareholder_meeting_payload(
        row["canonical"], rcept_no=row["receipt"], scope="aoi_change", include_charter_view=False)
    data = response.get("data") or {}
    if (data.get("notice") or {}).get("rcept_no") != row["receipt"]:
        return None
    amendments = (data.get("aoi_change") or {}).get("amendments") or []
    comparison = notice_comparison(amendments, row.get("groups") or [], {})
    if not comparison:
        return None
    clauses = comparison["clauses"]
    visible, size = [], 0
    for clause in clauses:
        size += sum(len(str(v)) for v in clause.values())
        if size > 10000:
            break
        visible.append(clause)
    return {"receipt": row["receipt"], "clauses": visible, "total": len(clauses),
            "remaining": len(clauses) - len(visible),
            "source": {"tool": "shareholder_meeting_notice", "scope": "aoi_change", "rcept_no": row["receipt"],
                       "company": row["canonical"]}}


def quota_response(reply, step):
    operation = reply.get("tool")
    label = {"case": "새 주총 분석 자료 수집", "rules": "안건 판단 규칙 조회"}.get(operation, step)
    detail = {"step": label}
    if operation in ("case", "rules"):
        detail["operation"] = operation
    limit = reply.get("limit_per_hour")
    if type(limit) is int and limit > 0:
        detail["limit_per_hour"] = limit
    delay = reply.get("retry_after_seconds")
    logging.getLogger(__name__).info("Portfolio quota wait: step=%s hourly_limit=%s retry_seconds=%s", label, limit, delay)
    return {"error": "rate_limited", "quota": detail,
            "retry_after_seconds": max(1, delay) if isinstance(delay, (int, float)) else 3600}


def quota_notice(detail, retry_at, *, scheduled):
    company = detail.get("company")
    step = detail["step"]
    limit = detail.get("limit_per_hour")
    reason = f"{company} · {step}" if company else step
    reason += f" 대기. 최근 1시간 동안 {limit}회 사용했습니다." if limit else " 대기. 의결권 분석 서버의 호출 한도에 도달했습니다."
    when = datetime.fromtimestamp(retry_at, KST).strftime("%m월 %d일 %H:%M:%S")
    action = "자동 재시도 예정" if scheduled else "재시도 가능"
    return {**detail, "retry_at": retry_at, "retry_at_kst": when,
            "message": f"{reason} {when} (한국시간) {action}."}


async def analysis_material(mcp, row, rule_catalog, rule_pages=None):
    """Resolve an issuer once and bring its evidence into the same model turn as the portfolio."""
    start = getattr(mcp, "_portfolio_proxy_advice_start", None)
    read = getattr(mcp, "_portfolio_proxy_advice_read", None)
    rules = getattr(mcp, "_portfolio_proxy_advice_rules", None)
    if not (start and read and rules):
        return {"error": "의결권 분석 확장이 설치되지 않았습니다."}
    policy = row.get("analysis_policy") or {}
    options = {"stance": policy["stance"]} if policy.get("stance") else {}
    case = json.loads(await start(company=row["canonical"], notice_rcept_no=row["receipt"], cutoff_at=row["cutoff_at"], **options))
    if case.get("status") == "start_in_progress":
        return {key: case[key] for key in ("status", "elapsed_s", "next") if key in case}
    if _gateway_unavailable(case):
        return {"error": "upstream_unavailable", "retryable": True}
    if case.get("error") == "rate_limited":
        return quota_response(case, "새 주총 분석 자료 수집")
    ballots = case.get("ballots_draft", [])
    if not ballots or not case.get("case_id"):
        return {"error": case.get("error") or "표결 단위를 확인할 수 없습니다."}
    material = {key: value for key, value in case.items() if value and key not in {
        "next", "rules", "timings_s", "notices", "schema", "human_reviewed", "votes_submitted", "portfolio_case"}}
    if policy:
        material["analysis_policy"] = policy
        for key, value in policy.items():
            choice = (material.get("settings") or {}).get(key)
            if isinstance(choice, dict):
                label = next((o["name"] for o in choice.get("options", []) if o["value"] == value), value)
                choice.update(value=value, name=label, defaulted=False)
    reads = [b.get("source", {}).get("read") or {} for b in ballots]
    headings = list(dict.fromkeys(r["find"] for r in reads
                                  if r.get("rcept_no") == row["receipt"] and isinstance(r.get("find"), str)))
    if headings:
        excerpt = json.loads(await read(rcept_no=row["receipt"], find=headings[:8],
                                        cutoff_at=row["cutoff_at"], max_chars=3500))
        if _gateway_unavailable(excerpt):
            return {"error": "upstream_unavailable", "retryable": True}
        if excerpt.get("error") == "rate_limited":
            return quota_response(excerpt, "소집공고 원문 조회")
        material["notice_sections"] = excerpt.get("sections") or excerpt
    if any(b.get("opg_category") == "art" or "정관" in (b.get("title") or "") for b in ballots):
        try:
            changes = await notice_charter_clauses(row)
        except Exception:
            changes = None  # The original notice excerpts and source handles remain available.
        if changes:
            material["charter_comparison"] = changes
    criteria = [{"ballot_unit_id": b["ballot_unit_id"], "title": b.get("title", ""),
                 "opg_category": b.get("opg_category", "")} for b in ballots]
    material["applicable_rules"] = []
    page = 1
    while True:
        key = (row["receipt"], case["case_id"], page)
        result = rule_pages.get(key) if rule_pages is not None else None
        if result is None:
            result = json.loads(await rules(ballots=criteria, case_id=case["case_id"], page=page))
            if rule_pages is not None and not result.get("error"):
                rule_pages[key] = result
        if _gateway_unavailable(result):
            return {"error": "upstream_unavailable", "retryable": True}
        if result.get("error") == "rate_limited":
            return quota_response(result, "안건 판단 규칙 조회")
        scope = {k: result[k] for k in ("guideline", "per_ballot", "shared_rules", "error", "text_mode", "copy_id") if k in result}
        scope["rule_versions"] = []
        for rule in result.get("rules", []):
            if isinstance(rule, dict) and rule.get("id"):
                # Keep issuer- and date-specific variants of the same rule separate.
                if rule not in rule_catalog:
                    rule_catalog.append(rule)
                scope["rule_versions"].append(rule_catalog.index(rule))
        material["applicable_rules"].append(scope)
        pages = int(result.get("pages", 1))
        if page >= min(3, pages):
            material["remaining_rule_pages"] = list(range(page + 1, pages + 1))
            break
        page += 1
    basis = _case_map(case, row)
    if basis:
        row["analysis_case"] = {**basis, "stance": options.get("stance") or "active"}
    return material


async def finish_company(mcp, row, request):
    from open_proxy_mcp.tools._meeting_views import advice_view

    start = getattr(mcp, "_portfolio_proxy_advice_start", None)
    finish = getattr(mcp, "_portfolio_proxy_advice_finish", None)
    if not start or not finish:
        return {**row, "status": "unavailable", "reason": "이 서버에 의결권 권고 도구가 설치되지 않았습니다."}, None
    if request.get("receipt") != row["receipt"]:
        return {**row, "status": "unavailable", "reason": "판단문과 소집공고의 접수번호가 다릅니다."}, None
    company, receipt, cutoff = row["canonical"], row["receipt"], row["cutoff_at"]
    options = request.get("settings") or {}
    basis = row.get("analysis_case")
    if basis and (basis.get("stance") or "active") != (options.get("stance") or "active"):
        basis = None
    reused = bool(basis)
    if not basis:
        st = json.loads(await start(company=company, notice_rcept_no=receipt, cutoff_at=cutoff, stance=options.get("stance", "")))
        if _gateway_unavailable(st):
            return {**row, "reason": "검증 서버 응답 대기", "retryable": True}, None
        if st.get("error") == "rate_limited":
            return {**row, "reason": "새 주총 분석 자료 수집 대기", **quota_response(st, "새 주총 분석 자료 수집")}, None
        if st.get("status") == "start_in_progress":
            return {**row, "status": "ready", "processing": True, "reason": st.get("next") or "공시를 수집하고 있습니다."}, None
        basis = _case_map(st, row)
        if not basis:
            return {**row, "status": "unavailable", "reason": "분석 기준시각의 표결 목록을 확인할 수 없습니다."}, None
    expected = set(basis["ballots"])
    ballots = request.get("ballots") or []
    if not all(isinstance(b, dict) for b in ballots):
        return {**row, "status": "ready", "reason": "표결별 판단 입력을 확인하세요."}, None
    ids = [str(b.get("ballot_unit_id", "")) for b in ballots]
    if len(ids) != len(set(ids)) or set(ids) != expected:
        return {**row, "reason": "소집공고의 표결 번호와 대조하세요.", "expected_ballot_ids": sorted(expected)}, None
    ballots = [{**basis["ballots"][bid], **ballot} for bid, ballot in zip(ids, ballots)]
    for ballot in ballots:
        fact = ballot.pop("filing_fact", None)
        criterion = ballot.pop("decision_basis", None)
        if isinstance(fact, str) and fact.strip() and isinstance(criterion, str) and criterion.strip() and not ballot.get("reason"):
            outcome = {"FOR": "찬성", "AGAINST": "반대", "REVIEW": "검토"}.get(ballot.get("decision"))
            if outcome:
                ballot["reason"] = f"공시에서 확인한 사실은 ‘{fact.strip()}’인데, 판단 근거는 ‘{criterion.strip()}’이기 때문에 {outcome}."

    settings = {k: v for k, v in options.items() if k in {"stance", "firmness"}}
    report = {"company": company, "meeting": row["meeting"], "notice_rcept_no": receipt, "portfolio": True,
              "portfolio_preparation": record(row), "portfolio_case": record({
                  "kind": "case", "case_id": basis["case_id"], "canonical": company, "receipt": receipt,
                  "cutoff_at": cutoff, "ids": sorted(expected)})}
    args = {"case_id": basis["case_id"], "cutoff_at": cutoff, "ballots": ballots, "settings": settings, "report": report}
    upstream_report = {k: v for k, v in report.items() if not k.startswith("portfolio")}
    raw = await finish(**{**args, "report": upstream_report})
    finished = json.loads(raw)
    if reused and finished.get("error") == "case_state_lost":
        fresh = {k: v for k, v in row.items() if k != "analysis_case"}
        return await finish_company(mcp, fresh, request)
    if finished.get("error") == "rate_limited":
        return {**row, "reason": "권고 검증 대기", **quota_response(finished, "권고 검증")}, None
    if _gateway_unavailable(finished):
        return {**row, "reason": "검증 서버 응답 대기", "retryable": True}, None
    view = advice_view("proxy_advice_finish", raw, args)
    if not view:
        return {**row, "reason": "권고 검증 응답을 확인할 수 없습니다."}, None
    return advice_row(view, args), view
