"""Prepare company meetings in pages and compare verified voting recommendations."""
import asyncio
import json
import hashlib
from collections import Counter
import logging
import time
from functools import partial
from datetime import datetime

from mcp.types import ToolAnnotations

from ._meeting_views import MeetingText
from open_proxy_mcp.services.voting_portfolio import analysis_material, combine, decisions, finish_company, issue_category, prepare_company, quota_notice, record


def summary(row):
    counts = Counter(item["decision"] for item in decisions(row.get("groups", [])))
    return {"company": row["company"], "status": row["status"], "meeting": row.get("meeting"), "meeting_type": row.get("meeting_type"),
            "issue_category": issue_category(row), "counts": dict(counts)}


def progress_key(rows, quota=None):
    states = "".join("3" if r["status"] == "done" else "2" if r["status"] == "reported"
                   else "1" if r.get("receipt") else "0" for r in rows.values())
    return f"{states}|{quota['message']}" if quota else states


STANCE_NAMES = {"보수적": "conservative", "보수": "conservative", "중립": "neutral", "적극": "active", "적극적": "active"}
FIRMNESS_NAMES = {"결론우선": "decisive", "균형": "balanced", "신중": "cautious"}


async def warm_company(mcp, name, year, meeting_type, cutoff_at, policy):
    prepared = await prepare_company(name, year, meeting_type, cutoff_at)
    if prepared.get("status") != "ready":
        return None
    prepared["analysis_policy"] = policy
    rules = []
    material = await analysis_material(mcp, prepared, rules)
    return prepared, material, rules


def register_tools(mcp):
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True))
    async def proxy_advice_portfolio(companies: list[str] | None = None, records: list[str] | None = None,
                                     mode: str = "analyze", offset: int = -1, page_size: int | None = None,
                                     year: int | None = None, meeting_type: str | None = None, cutoff_at: str | None = None,
                                     judgments: list[dict] | None = None, batch_id: str = "", portfolio_name: str = "", work_id: str = "",
                                     known_progress: str = "", continue_analysis: bool = True,
                                     stance: str = "", firmness: str = "", read_rules: str = "", full_evidence: bool = False) -> str:
        """desc: 여러 기업의 의결권 분석. 회사별 주총을 찾아 안건을 준비하고, 검증된 권고를 한 화면에서 비교한다.
        when: 두 곳 이상의 회사명과 함께 정기·임시주총 의결권 분석을 요청할 때. 회사별 안건, 일괄 권고와 반대·검토 안건 비교.
        companies: 전체 회사명 또는 종목코드. 원래 순서를 유지하며 중복을 제거한다.
        mode: 여러 회사 분석은 기본 analyze로 시작한다. 모든 회사에 같은 종류를 전달한다(임시주총은 extraordinary). 연도 생략 시 회사별 최근 회차.
        analyze는 표결 단위·공시 원문·적용 규칙을 함께 제공한다. 같은 사용자 요청 안에서 나머지 규칙을 읽고 finish까지 수행한다.
        mode: prepare는 offset부터 page_size개 회사의 소집공고를 읽는다. compare는 새 조회 없이 모은 기록을 비교한다.
        mode=finish: 보낸 회사의 판단문을 즉시 검증하고 원본 양식 보고서를 만든다. judgments 항목은 company(요청명),
            receipt(소집공고, 같은 비교번호에 준비한 회사는 생략 가능), meeting_type(선택, 임시는 extraordinary), cutoff_at(선택), ballots(안건번호·찬반·규칙·근거 등 단일 기업 최종 판단과 같은 구조), settings(선택).
        judgments: 복잡한 회사는 회사 항목에 partial=true와 작성한 표결을 보내 안건별로 이어간다. 전체 표결을 채울 때만 회사 완료로 검증한다.
        judgments: 표결마다 filing_fact(공시에서 확인한 사실)와 decision_basis(결론을 뒷받침하는 적용 기준)를 보내면 서버가 판단문을 조합한다. 기존 reason도 받는다.
        stance: 전체 기업 주주 개입 성향. 보수적(conservative), 중립(neutral), 적극적(active). 첫 호출에 한 번 설정하면 비교번호에 유지된다.
        firmness: 전체 기업 판단 방식. 결론우선(decisive), 균형(balanced), 신중(cautious). 공시를 읽고 판단문을 작성하는 단계부터 적용한다.
        continue_analysis: 전체 분석 중에는 판단 제출 시 true. 검증 직후 남은 첫 회사의 공시와 적용 규칙까지 같은 응답으로 받는다.
        read_rules: 현재 대화에서 전문을 이미 읽은 규칙 묶음 번호. 다음 호출에 next_action의 번호를 넘기면 같은 판본의 원문 중복을 줄인다. 새 대화나 분담 작업에서는 생략한다.
        work_id: 긴 조회는 먼저 전체 회사 위젯과 작업번호를 돌려준다. 같은 사용자 요청에서 mode=resume, batch_id, work_id로 자료를 받아 판단한다.
        offset: 생략하면 완료되지 않은 첫 회사부터 이어간다. 한도 대기 후에는 같은 batch_id와 조회 조건을 유지한다.
        mode=evidence: 대량 분석 자료는 작은 쪽으로 나눠 보낸다. next_action의 batch_id·work_id·offset으로 나머지 쪽을 읽는다. 공시를 다시 조회하지 않는다.
        full_evidence: 별도 클라이언트에서 회사별 서명 기록과 전체 자료를 한 응답으로 받아야 할 때만 true. 채팅에서는 기본 쪽 나눔을 쓴다.
        records: 준비 단계 및 회사별 최종 권고 응답의 portfolio_record 목록. 동일 연결에서 발급한 기록만 사용한다.
        workflow: 한 회사의 전체 표결 판단을 작성할 때마다 같은 batch_id와 그 회사의 judgments만 보내 즉시 검증한다.
            미완료 회사는 추가 사용자 입력 없이 이어간다. 호스트가 자체 병렬 작업을 지원하면 같은 비교번호의 서로 다른 offset에서 분담할 수 있다. 최종 회사까지 기다려 모으지 않는다. 여러 회사 판단이 이미 있으면 한 번에 보내도 된다.
            finish는 조회 순서나 쪽 크기와 관계없이 제출한 회사를 검증한다. 검증 뒤 next_action으로 다음 회사에 이어간다.
        batch_id: 처음에는 생략한다. 같은 연결·목록·조건의 미완료 작업은 이어서 진행한다. 명시적으로 처음부터 다시 시작할 때만 "new"를 넣는다. 응답의 짧은 비교번호를 이후 호출에 유지한다.
            완료된 쪽은 자동 합산된다. 같은 연결에서 번호와 mode=compare만 보내면 기존 전체 결과가 한 번에 열린다. reported는 다른 OPM에서 끝내 가져온 보고서로, 이 서버에서 검증한 done과 구별한다.
            번호는 서버 메모리에 최대 2시간 유지되며 재시작 시 만료된다. records로 복원할 수 있다.
        portfolio_name: 사용자가 같은 연결의 다른 채팅에서 이름으로 다시 열도록 요청한 보고서 제목. 새 비교번호를 만들 때만 등록한다.
            기존 보고서를 보여 달라면 제목과 mode=compare를 보내면 된다. 번호나 회사 전체를 다시 입력할 필요가 없다.
        cutoff_at: 시간대가 있는 분석 기준시각. 미지정 시 각 회의 전날 오후 5시 한국시간.
        """
        from open_proxy_mcp.services.voting_batch import access
        names = list(dict.fromkeys(n.strip() for n in companies or [] if n.strip()))
        if judgments and mode == "analyze":
            mode = "finish"
        if page_size is None:
            page_size = 1 if mode == "analyze" and (batch_id or len(names) > 3) else 3
        if mode not in {"analyze", "prepare", "finish", "compare", "resume", "claim", "claim_message", "pause_automatic", "evidence"} or offset < -1 or not 1 <= page_size <= 30:
            return "조회 방식(analyze, prepare, finish, compare), 시작 위치와 한 쪽 회사 수(1~30)를 확인하세요."
        if portfolio_name and not batch_id and not names:
            batch_id = "named"
        if portfolio_name and not batch_id and mode == "compare":
            batch_id = "named"
        if not batch_id and len(names) > 1 and mode in {"prepare", "analyze", "finish"}:
            from open_proxy_mcp.dart.client import _ctx_opendart_key
            if _ctx_opendart_key.get():
                batch_id = "ongoing" if mode == "analyze" and not records else "new"
        stance = STANCE_NAMES.get(stance.strip(), stance.strip())
        firmness = FIRMNESS_NAMES.get(firmness.replace(" ", ""), firmness.strip())
        if (stance and stance not in STANCE_NAMES.values()) or (firmness and firmness not in FIRMNESS_NAMES.values()):
            return "주주 개입 성향은 보수적·중립·적극적, 판단 방식은 결론우선·균형·신중 중에서 고르세요."
        policy = {k: v for k, v in (("stance", stance), ("firmness", firmness)) if v}
        cached_records = []
        selection = (year, meeting_type, cutoff_at)
        if batch_id:
            try:
                batch_id, names, cached_records, policy, selection = access(
                    batch_id, names, records or [], portfolio_name, selection, policy=policy, include_context=True,
                    active=mode in {"analyze", "finish", "resume", "prepare", "evidence"})
            except ValueError as error:
                return str(error)
        year, meeting_type, cutoff_at = selection
        year, meeting_type, cutoff_at = year or 0, meeting_type or "auto", cutoff_at or ""
        if not names:
            return "회사 목록, 조회 방식(analyze, prepare, finish, compare), 시작 위치와 한 쪽 회사 수(1~30)를 확인하세요."
        if mode in {"claim", "claim_message", "pause_automatic"}:
            from open_proxy_mcp.services.voting_batch import claim_widget_company
            action = {"claim": "sample", "claim_message": "message", "pause_automatic": "pause"}[mode]
            from open_proxy_mcp.services.voting_jobs import widget_job
            work, waiting = widget_job(batch_id)
            if waiting and not work and action != "pause":
                return json.dumps({"claim": None, "waiting": True})
            claim = claim_widget_company(batch_id, action)
            if work and claim and action == "message":
                claim["work_id"] = work
            return json.dumps({"claim": claim}, ensure_ascii=False)
        if mode == "finish":
            submitted = [item.get("company") for item in judgments or []]
            if not submitted or any(not isinstance(n, str) or n not in names for n in submitted) or len(set(submitted)) != len(submitted):
                return "judgments에 원래 비교 목록의 회사별 판단을 회사당 한 번씩 보내세요."
            for request in judgments or []:
                overrides = request.get("settings") or {}
                if not isinstance(overrides, dict):
                    return "회사별 판단 설정의 형식을 확인하세요."
                if any(k in overrides and overrides[k] != v for k, v in policy.items()):
                    return "회사별 판단 설정이 일괄 설정과 다릅니다. 같은 설정으로 제출하세요."
            judgments = [{**j, "settings": {**(j.get("settings") or {}), **policy}} for j in judgments]
        if cutoff_at:
            try:
                if datetime.fromisoformat(cutoff_at).utcoffset() is None:
                    raise ValueError
            except ValueError:
                return "분석 기준시각에 날짜와 시간대를 포함하세요."
        rows, invalid = combine(names, [*cached_records, *(records or [])])
        if mode == "evidence":
            from open_proxy_mcp.services.voting_evidence import read_page
            page = read_page(batch_id, work_id, max(offset, 0))
            text = json.dumps(page, ensure_ascii=False, separators=(",", ":"))
            if page["status"] != "evidence_ready" or len(names) <= 3:
                return text
            # A host can display only the last tool result, including an intermediate evidence page.
            snapshot = await execute(names, rows, invalid, "compare", 0, page_size, year,
                                     meeting_type, cutoff_at, None, batch_id, policy, read_rules)
            view = snapshot.widget_meta["opm/agenda"]
            if view.get("follow_batch"):
                view["analysis_requested"] = True
            return MeetingText(text, "opm/agenda", view)
        if policy and any(row["status"] in {"done", "reported"} and
                          any((row.get("settings") or {}).get(k) != v for k, v in policy.items()) for row in rows.values()):
            return "완료 보고서의 판단 설정이 일괄 분석 설정과 다릅니다."
        from open_proxy_mcp.services.voting_jobs import quota_status
        if mode == "compare" and batch_id and known_progress and known_progress == progress_key(rows, quota_status(batch_id)):
            return MeetingText("진행 상태가 같습니다.", "opm/agenda", {"kind": "portfolio_unchanged"})
        unfinished = [i for i, name in enumerate(names) if rows[name]["status"] not in {"done", "reported"}]
        if offset == -1:
            offset = unfinished[0] if unfinished else len(names)
        if mode == "resume" and (not batch_id or not work_id):
            return "같은 비교번호와 작업번호를 지정하세요."
        if mode == "resume" or (batch_id and len(names) > 3 and mode in {"analyze", "finish", "prepare"}):
            from open_proxy_mcp.services.voting_jobs import page_result

            if mode == "analyze":
                # Bound simultaneous evidence without overriding an explicit small group.
                page_size = min(3, page_size)
            signature = hashlib.sha256(json.dumps(
                [mode, offset, page_size, selection, records, judgments, continue_analysis, read_rules], sort_keys=True,
                ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

            transient_retries = 0
            rule_pages = {}

            async def run():
                nonlocal transient_retries
                _, _, current = access(batch_id, names)
                current_rows, bad = combine(names, [*current, *(records or [])])
                result = await execute(names, current_rows, bad, mode, offset, page_size, year,
                                       meeting_type, cutoff_at, judgments, batch_id, policy, read_rules, rule_pages)
                if not isinstance(result, MeetingText):
                    return result, 0
                payload = json.loads(result)
                action = payload.get("next_action") or {}
                if (mode == "finish" and continue_analysis and action.get("mode") == "analyze"
                        and all(current_rows[name]["status"] in {"done", "reported"} for name in submitted)):
                    finished_view = result.widget_meta["opm/agenda"]
                    result = await execute(names, current_rows, bad, "analyze", action["offset"], 1, year,
                                           meeting_type, cutoff_at, None, batch_id, policy, read_rules, rule_pages)
                    if not isinstance(result, MeetingText):
                        return result, 0
                    result.widget_meta["opm/agenda"]["reports"].update(finished_view["reports"])
                    payload = json.loads(result)
                result.quota_wait = payload.get("quota")
                delay = payload.get("retry_after_seconds") or (25 if payload.get("pending_filings") else 0)
                if not delay and transient_retries < 3 and any(
                    p.get("retryable") or (p.get("analysis_material") or {}).get("retryable") for p in payload["page"]
                ):
                    transient_retries += 1
                    delay = 5 * 2 ** (transient_retries - 1)
                return result, delay

            try:
                work_id, result, delay = await page_result(batch_id, signature, run, work_id if mode == "resume" else "",
                                                          finishing=mode == "finish")
            except ValueError as error:
                return str(error)
            if result is not None:
                if not full_evidence and isinstance(result, MeetingText) and len(result.encode()) > 20000:
                    from open_proxy_mcp.services.voting_evidence import pack
                    part = pack(batch_id, json.loads(result))
                    if part:
                        part["analysis_policy"] = policy
                        part["completed"] = sum(r["status"] in {"done", "reported"}
                                                for r in result.widget_meta["opm/agenda"]["companies"])
                        part["total"] = len(names)
                        return MeetingText(json.dumps(part, ensure_ascii=False, separators=(",", ":")),
                                           "opm/agenda", result.widget_meta["opm/agenda"])
                return result
            _, _, current = access(batch_id, names)
            rows, invalid = combine(names, [*current, *(records or [])])
            snapshot = await execute(names, rows, invalid, "compare", 0, page_size, year,
                                     meeting_type, cutoff_at, None, batch_id, policy, read_rules)
            if mode in {"analyze", "resume", "finish"} and len(names) > 3:
                snapshot.widget_meta["opm/agenda"]["analysis_requested"] = True
            progress = {"status": "working", "batch_id": batch_id, "analysis_policy": policy, "work_id": work_id, "next_action": {"tool": "proxy_advice_portfolio", "mode": "resume",
                        "batch_id": batch_id, "work_id": work_id},
                        "instruction": "아직 공시 자료를 받기 전입니다. next_action을 그대로 호출하면 서버가 자료를 기다립니다. "
                                       "공시 자료와 규칙을 받은 다음 판단을 제출하세요.",
                        "retry_after_seconds": delay, "completed": sum(r["status"] in {"done", "reported"} for r in rows.values()),
                        "total": len(rows)}
            if wait := quota_status(batch_id, work_id):
                progress.update(status="waiting_for_quota", retry_at=wait["retry_at"], quota=wait,
                                instruction=wait["message"] + " 이 사유와 시각을 사용자에게 안내하세요. "
                                            "결과가 준비되면 같은 작업번호로 이어서 판단하세요.")
            return MeetingText(json.dumps(progress, ensure_ascii=False), "opm/agenda", snapshot.widget_meta["opm/agenda"])
        return await execute(names, rows, invalid, mode, offset, page_size, year,
                             meeting_type, cutoff_at, judgments, batch_id, policy, read_rules)

    async def execute(names, rows, invalid, mode, offset, page_size, year,
                      meeting_type, cutoff_at, judgments, batch_id, policy, read_rules, rule_pages=None):
        from open_proxy_mcp.services.voting_batch import access
        page = []
        publications = {}
        rule_catalog = []
        judgments_by_company = {j["company"]: j for j in judgments or [] if j.get("company")}
        if mode != "compare":
            targets = list(judgments_by_company) if mode == "finish" else names[offset:offset + page_size]
            for i, name in enumerate(targets):
                if (mode == "prepare" and rows[name]["status"] in {"ready", "review", "done", "reported"}
                        or mode in {"analyze", "finish"} and rows[name]["status"] in {"done", "reported"} or rows[name].get("conflict")):
                    continue
                if i:
                    await asyncio.sleep(.4)
                try:
                    request = judgments_by_company.get(name, {}) if mode == "finish" else {}
                    receipt = str(request.get("receipt") or "")
                    if not receipt and mode == "finish" and rows[name]["status"] == "ready":
                        receipt = rows[name]["receipt"]
                    if mode == "finish" and request.get("cutoff_at") and rows[name].get("cutoff_at") not in {None, request["cutoff_at"]}:
                        return "준비된 회차와 판단문의 기준시각이 다릅니다. 해당 회차의 기준시각을 사용하세요."
                    if receipt and (not receipt.isdigit() or len(receipt) != 14):
                        raise ValueError("Invalid meeting receipt")
                    prefetched = None
                    if mode == "analyze" and batch_id and page_size == 1 and not rule_catalog:
                        from open_proxy_mcp.services.voting_jobs import take_prefetch
                        prefetched = await take_prefetch(batch_id, name)
                    if prefetched:
                        row, material, warm_rules = prefetched
                        rule_catalog.extend(warm_rules)
                    elif rows[name]["status"] == "ready" and (not receipt or receipt == rows[name].get("receipt")):
                        row = rows[name]
                    else:
                        row = await prepare_company(name, int(receipt[:4]) if receipt else year,
                                                    request.get("meeting_type") or meeting_type,
                                                    request.get("cutoff_at") or cutoff_at, receipt)
                    if policy and row["status"] == "ready":
                        row = {**row, "analysis_policy": policy}
                    if mode == "finish" and row["status"] == "ready":
                        if batch_id and request.get("partial") is True:
                            from open_proxy_mcp.services.voting_batch import stage_ballots
                            try:
                                ballots, missing = stage_ballots(batch_id, row, request.get("ballots"), request.get("settings") or {})
                            except ValueError as error:
                                return str(error)
                            if missing:
                                page.append({"company": name, "status": "ready", "staged_ballots": len(ballots),
                                             "remaining_ballot_ids": missing, "reason": "제출한 안건 초안을 보관했습니다."})
                                continue
                            request = {**request, "ballots": ballots}
                        row, detail = await finish_company(mcp, row, {**request, "receipt": receipt})
                        if detail:
                            publications[name] = detail
                except Exception:
                    logging.getLogger(__name__).warning("Portfolio meeting lookup unavailable")
                    row = {"company": name, "status": "unavailable", "reason": "공시 조회 실패. 이 회사부터 다시 조회하세요."}
                rows[name] = row
                item = {k: v for k, v in row.items() if k not in {"groups", "analysis_case"}}
                item["portfolio_record"] = record(row)
                if batch_id and (row["status"] == "done" or mode in {"analyze", "prepare"} and row["status"] == "ready"):
                    try:
                        access(batch_id, names, [item["portfolio_record"]], prepared=row["status"] == "ready")
                    except ValueError as error:
                        return str(error)
                if row["status"] == "ready":
                    item["analysis_arguments"] = {"company": row["canonical"], "notice_rcept_no": row["receipt"],
                                                  "cutoff_at": row["cutoff_at"]}
                    if policy.get("stance"):
                        item["analysis_arguments"]["stance"] = policy["stance"]
                    if mode == "analyze" or (mode == "prepare" and len(names) <= 3):
                        try:
                            if not prefetched:
                                material = await analysis_material(mcp, row, rule_catalog, rule_pages)
                            item["analysis_material"] = material
                            if row.get("analysis_case") and material.get("case_id"):
                                item["portfolio_record"] = record(row)
                                if batch_id:
                                    access(batch_id, names, [item["portfolio_record"]], prepared=True)
                                if batch_id and len(names) > 3 and mode == "analyze" and page_size == 1:
                                    from open_proxy_mcp.services.voting_jobs import prefetch_company
                                    upcoming = next((n for n in names[offset + 1:] if rows[n]["status"] == "pending"), None)
                                    if upcoming:
                                        prefetch_company(batch_id, upcoming, partial(
                                            warm_company, mcp, upcoming, year, meeting_type, cutoff_at, policy))
                        except Exception:
                            logging.getLogger(__name__).warning("Portfolio evidence packet unavailable")
                            item["analysis_material"] = {"next_tool": "proxy_advice_start", "arguments": item["analysis_arguments"]}
                if row.get("status") == "review":
                    item["ballot_problems"] = [{"ballot_unit_id": b["id"], "problems": b.get("problems"),
                                               "unchecked": b.get("unchecked")} for b in decisions(row.get("groups", []))
                                              if b.get("problems") or b.get("unchecked")]
                page.append(item)
                if item.get("retry_after_seconds") or (item.get("analysis_material") or {}).get("error") == "rate_limited":
                    break
        if batch_id and mode == "finish":
            try:
                _, _, cached_records = access(batch_id, names)
            except ValueError as error:
                return str(error)
            completed, _ = combine(names, cached_records)
            rows.update({name: row for name, row in completed.items() if row["status"] in {"done", "reported"}})
        next_offset = offset + page_size if mode != "compare" and offset + page_size < len(names) else None
        if mode != "compare" and all(r["status"] in {"done", "reported"} for r in rows.values()):
            next_offset = None
        from open_proxy_mcp.services.portfolio_facts import enrich_rows
        await asyncio.to_thread(enrich_rows, list(rows.values()))
        for row in rows.values():
            row["issue_category"] = issue_category(row)
        view = {"kind": "portfolio", "companies": list(rows.values()), "invalid_records": invalid, "reports": publications}
        if batch_id and any(r["status"] not in {"done", "reported"} for r in rows.values()):
            from open_proxy_mcp.services.voting_jobs import quota_status
            wait = quota_status(batch_id)
            if wait:
                view.update(quota_wait=wait, quota_retry_at=wait["retry_at"])
            view["progress_key"] = progress_key(rows, wait)
            view["follow_batch"] = batch_id
            if mode == "analyze" and len(names) > 3:
                view["analysis_requested"] = True
        from open_proxy_mcp.services.voting_workbook import portfolio_workbook
        view["workbook"] = portfolio_workbook(view["companies"])
        brief = {"companies": [summary(r) for r in rows.values()], "page": page,
                 "next_offset": next_offset, "invalid_records": invalid, "human_reviewed": False, "votes_submitted": 0}
        if batch_id:
            brief["batch_id"] = batch_id
        if mode == "compare" and view.get("quota_wait"):
            brief["quota_wait"] = view["quota_wait"]
        if policy:
            brief["analysis_policy"] = view["analysis_policy"] = policy
        if rule_catalog:
            brief["rule_catalog"] = rule_catalog
            if batch_id and len(names) > 3:
                # Hash each complete variant so a changed rule can never inherit an older text.
                fingerprints = [hashlib.sha256(json.dumps(rule, sort_keys=True, ensure_ascii=False,
                                separators=(",", ":")).encode()).hexdigest()[:24] for rule in rule_catalog]
                from open_proxy_mcp.services.voting_batch import rule_checkpoint
                seen, read_rules = rule_checkpoint(batch_id, read_rules, fingerprints)
                brief["rule_catalog"] = [
                    {"id": rule["id"], "previously_read": True} if fp in seen else rule
                    for fp, rule in zip(fingerprints, rule_catalog)
                ]
        if mode in {"analyze", "prepare"} and any(item["status"] == "ready" for item in page):
            brief["next_action"] = {
                "tool": "proxy_advice_portfolio", "mode": "finish", "companies": names,
                "instruction": "아직 중간 단계입니다. 현재 요청에서 회사별 원문과 적용 규칙을 읽고 누락 자료만 보충한 뒤 "
                               "이번에 근거를 읽은 회사부터 즉시 judgments로 보내 검증하세요. 다른 회사 자료를 먼저 요청하지 마세요.",
                "judgment_fields": {"company": "이번 회사", "receipt": "준비 기록이 있으면 생략 가능",
                                    "ballots": ["ballot_unit_id", "decision", "filing_fact", "decision_basis", "rule_ids", "filings_used"],
                                    "filing_fact": "공시에서 확인한 구체적 사실",
                                    "decision_basis": "그 사실에 어떤 기준이 적용되어 이 결론이 되는지 한국어로 작성하세요. "
                                                      "서버가 두 내용을 원본 보고서 문장으로 조합합니다. 기존 reason 한 문장도 사용할 수 있습니다.",
                                    "conditional_fields": "검토는 review_unlock, 조건부 판단은 scenarios를 포함하세요. 제목·제안자는 확인한 표결에서 채웁니다."},
            }
        if mode == "finish" and any(p["status"] in {"ready", "review"} for p in page):
            brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": "finish", "companies": names,
                                    "instruction": "판단 검증이 남았습니다. page의 reason·ballot_problems를 확인하고 "
                                                   "현재 요청에서 판단을 보완해 다시 검증하세요."}
        if any(item.get("remaining_ballot_ids") for item in page):
            from open_proxy_mcp.services.voting_evidence import continuation
            for item in page:
                point = continuation(batch_id, item["company"])
                if point and item.get("remaining_ballot_ids"):
                    item["evidence"] = point
            brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": "finish",
                                    "instruction": "보관한 판단은 다시 쓰지 마세요. 남은 표결 번호의 공시·적용 규칙을 읽고 "
                                                   "보관 양식에 새 판단을 제출하세요."}
        if mode == "analyze" and page and all((p.get("analysis_material") or {}).get("retryable") for p in page):
            brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": "analyze",
                                    "instruction": "판단에 필요한 원문이나 규칙을 아직 받지 못했습니다. 같은 위치에서 자료를 다시 받으세요."}
        pending = [p["company"] for p in page if p.get("processing") or
                   (p.get("analysis_material") or {}).get("status") == "start_in_progress"]
        if pending:
            brief["pending_filings"] = pending
            brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": mode, "companies": names,
                                    "instruction": "공시 수집 중입니다. 같은 회차와 인자로 20~30초 뒤 재조회하세요. "
                                                   "이미 작성한 판단문을 유지하고 수집 중인 회사를 미완료로 둡니다."}
        wait = None
        for item in page:
            source = item if item.get("retry_after_seconds") else item.get("analysis_material") or {}
            if source.get("retry_after_seconds"):
                detail = {"company": item["company"], **(source.get("quota") or {"step": "의결권 분석"})}
                delay = max(1, source["retry_after_seconds"])
                wait = quota_notice(detail, int(time.time() + delay), scheduled=False)
                brief.update(retry_after_seconds=delay, quota=detail)
                brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": mode, "companies": names,
                                        "instruction": wait["message"] + " 미완료 회사부터 이어가세요."}
                view.update(quota_wait=wait, quota_retry_at=wait["retry_at"])
                break
        if mode == "finish" and batch_id and "next_action" not in brief:
            remaining = [i for i, name in enumerate(names) if rows[name]["status"] not in {"done", "reported"}]
            next_offset = remaining[0] if remaining else None
            brief["next_offset"] = next_offset
        if wait:
            brief["next_offset"] = None
        elif next_offset is not None and (mode == "prepare" or "next_action" not in brief):
            brief["continue_page"] = {"mode": "prepare" if mode == "prepare" else "analyze", "offset": next_offset, "page_size": page_size,
                                      "instruction": "같은 요청 안에서 다음 회사도 분석하세요. 끝나면 전체 비교를 여세요."}
        if "continue_page" in brief:
            brief["continue_page"].update(year=year, meeting_type=meeting_type, cutoff_at=cutoff_at)
            if batch_id:
                brief["continue_page"]["batch_id"] = batch_id
        if mode == "finish" and "continue_page" in brief and "next_action" not in brief:
            brief["next_action"] = {"tool": "proxy_advice_portfolio", **brief.pop("continue_page")}
            if not batch_id:
                brief["next_action"]["companies"] = names
        if "next_action" in brief:
            action = brief["next_action"]
            if action["mode"] == "finish" and batch_id and len(names) > 3:
                action["continue_analysis"] = True
                if read_rules:
                    action["read_rules"] = read_rules
            if not batch_id:
                action.update(policy)
            action.setdefault("offset", offset)
            action.update(page_size=page_size, year=year, meeting_type=meeting_type, cutoff_at=cutoff_at)
            if batch_id:
                action.pop("companies", None)
                action["batch_id"] = batch_id
            brief = {"next_action": brief.pop("next_action"), **brief}
        return MeetingText(json.dumps(brief, ensure_ascii=False, separators=(",", ":")), "opm/agenda", view)
