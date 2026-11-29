"""Prepare company meetings in pages and compare verified voting recommendations."""
import asyncio
import json
import hashlib
from collections import Counter
import logging
from datetime import datetime

from mcp.types import ToolAnnotations

from ._meeting_views import MeetingText
from open_proxy_mcp.services.voting_portfolio import analysis_material, combine, decisions, finish_company, issue_category, prepare_company, record


def summary(row):
    counts = Counter(item["decision"] for item in decisions(row.get("groups", [])))
    return {"company": row["company"], "status": row["status"], "meeting": row.get("meeting"), "meeting_type": row.get("meeting_type"),
            "issue_category": issue_category(row), "counts": dict(counts)}


def progress_key(rows):
    return "".join("3" if r["status"] == "done" else "2" if r["status"] == "reported"
                   else "1" if r.get("receipt") else "0" for r in rows.values())


def register_tools(mcp):
    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True))
    async def proxy_advice_portfolio(companies: list[str] | None = None, records: list[str] | None = None,
                                     mode: str = "analyze", offset: int = -1, page_size: int = 3,
                                     year: int = 0, meeting_type: str = "auto", cutoff_at: str = "",
                                     judgments: list[dict] | None = None, batch_id: str = "", portfolio_name: str = "", work_id: str = "",
                                     known_progress: str = "", continue_analysis: bool = False) -> str:
        """desc: 여러 기업의 의결권 분석. 회사별 주총을 찾아 안건을 준비하고, 검증된 권고를 한 화면에서 비교한다.
        when: 두 곳 이상의 회사명과 함께 정기·임시주총 의결권 분석을 요청할 때. 회사별 안건, 일괄 권고와 반대·검토 안건 비교.
        companies: 전체 회사명 또는 종목코드. 원래 순서를 유지하며 중복을 제거한다.
        mode: 여러 회사 분석은 기본 analyze로 시작한다. 모든 회사에 같은 종류를 전달한다(임시주총은 extraordinary). 연도 생략 시 회사별 최근 회차.
        analyze는 표결 단위·공시 원문·적용 규칙을 함께 제공한다. 같은 사용자 요청 안에서 나머지 규칙을 읽고 finish까지 수행한다.
        mode: prepare는 offset부터 page_size개 회사의 소집공고를 읽는다. compare는 새 조회 없이 모은 기록을 비교한다.
        mode=finish: 보낸 회사의 판단문을 즉시 검증하고 원본 양식 보고서를 만든다. judgments 항목은 company(요청명),
            receipt(소집공고, 같은 비교번호에 준비한 회사는 생략 가능), meeting_type(선택, 임시는 extraordinary), cutoff_at(선택), ballots(안건번호·찬반·규칙·근거 등 단일 기업 최종 판단과 같은 구조), settings(선택).
        continue_analysis: 전체 분석 중에는 판단 제출 시 true. 검증 직후 남은 첫 회사의 공시와 적용 규칙까지 같은 응답으로 받는다.
        work_id: 긴 조회는 먼저 전체 회사 위젯과 작업번호를 돌려준다. 같은 사용자 요청에서 mode=resume, batch_id, work_id로 자료를 받아 판단한다.
        offset: 생략하면 완료되지 않은 첫 회사부터 이어간다. 한도 대기 후에는 같은 batch_id와 조회 조건을 유지한다.
        records: 준비 단계 및 회사별 최종 권고 응답의 portfolio_record 목록. 동일 연결에서 발급한 기록만 사용한다.
        workflow: 한 회사의 전체 표결 판단을 작성할 때마다 같은 batch_id와 그 회사의 judgments만 보내 즉시 검증한다.
            최종 회사까지 기다려 모으지 않는다. 여러 회사 판단이 이미 있으면 한 번에 보내도 된다.
            finish는 조회 순서나 쪽 크기와 관계없이 제출한 회사를 검증한다. 검증 뒤 next_action으로 다음 회사에 이어간다.
        batch_id: 여러 쪽을 분석할 때 첫 조회에 "new"를 넣는다. 응답의 짧은 비교번호를 이후 호출에 유지한다.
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
        if mode not in {"analyze", "prepare", "finish", "compare", "resume"} or offset < -1 or not 1 <= page_size <= 30:
            return "조회 방식(analyze, prepare, finish, compare), 시작 위치와 한 쪽 회사 수(1~30)를 확인하세요."
        if portfolio_name and not batch_id and not names:
            batch_id = "named"
        if portfolio_name and not batch_id and mode == "compare":
            batch_id = "named"
        if not batch_id and len(names) > 1 and mode in {"prepare", "analyze", "finish"}:
            from open_proxy_mcp.dart.client import _ctx_opendart_key
            if _ctx_opendart_key.get():
                batch_id = "new"
        cached_records = []
        selection = (year, meeting_type, cutoff_at)
        if batch_id:
            try:
                batch_id, names, cached_records = access(batch_id, names, records or [], portfolio_name,
                                                         selection if mode not in {"compare", "resume"} else ())
            except ValueError as error:
                return str(error)
        if not names:
            return "회사 목록, 조회 방식(analyze, prepare, finish, compare), 시작 위치와 한 쪽 회사 수(1~30)를 확인하세요."
        if mode == "finish":
            submitted = [item.get("company") for item in judgments or []]
            if not submitted or any(not isinstance(n, str) or n not in names for n in submitted) or len(set(submitted)) != len(submitted):
                return "judgments에 원래 비교 목록의 회사별 판단을 회사당 한 번씩 보내세요."
        if cutoff_at:
            try:
                if datetime.fromisoformat(cutoff_at).utcoffset() is None:
                    raise ValueError
            except ValueError:
                return "분석 기준시각에 날짜와 시간대를 포함하세요."
        rows, invalid = combine(names, [*cached_records, *(records or [])])
        if mode == "compare" and batch_id and known_progress and known_progress == progress_key(rows):
            return MeetingText("진행 상태가 같습니다.", "opm/agenda", {"kind": "portfolio_unchanged"})
        unfinished = [i for i, name in enumerate(names) if rows[name]["status"] not in {"done", "reported"}]
        if offset == -1:
            offset = unfinished[0] if unfinished else len(names)
        if mode == "resume" and (not batch_id or not work_id):
            return "같은 비교번호와 작업번호를 지정하세요."
        if mode == "resume" or (batch_id and len(names) > 3 and mode in {"analyze", "finish", "prepare"}):
            from open_proxy_mcp.services.voting_jobs import page_result

            if mode == "analyze":
                # A single evidence packet fits the host context and can be judged immediately.
                page_size = 1
            signature = hashlib.sha256(json.dumps(
                [mode, offset, page_size, selection, records, judgments, continue_analysis], sort_keys=True,
                ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

            transient_retries = 0

            async def run():
                nonlocal transient_retries
                _, _, current = access(batch_id, names)
                current_rows, bad = combine(names, [*current, *(records or [])])
                result = await execute(names, current_rows, bad, mode, offset, page_size, year,
                                       meeting_type, cutoff_at, judgments, batch_id)
                if not isinstance(result, MeetingText):
                    return result, 0
                payload = json.loads(result)
                action = payload.get("next_action") or {}
                if (mode == "finish" and continue_analysis and action.get("mode") == "analyze"
                        and all(current_rows[name]["status"] in {"done", "reported"} for name in submitted)):
                    finished_view = result.widget_meta["opm/agenda"]
                    result = await execute(names, current_rows, bad, "analyze", action["offset"], 1, year,
                                           meeting_type, cutoff_at, None, batch_id)
                    if not isinstance(result, MeetingText):
                        return result, 0
                    result.widget_meta["opm/agenda"]["reports"].update(finished_view["reports"])
                    payload = json.loads(result)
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
                return result
            _, _, current = access(batch_id, names)
            rows, invalid = combine(names, [*current, *(records or [])])
            snapshot = await execute(names, rows, invalid, "compare", 0, page_size, year,
                                     meeting_type, cutoff_at, None, batch_id)
            progress = {"batch_id": batch_id, "work_id": work_id, "next_action": {"tool": "proxy_advice_portfolio", "mode": "resume",
                        "batch_id": batch_id, "work_id": work_id},
                        "instruction": "서버가 수집·검증 중입니다. 같은 질문에서 다음 호출로 결과를 받아 판단을 이어가세요.",
                        "retry_after_seconds": delay, "companies": [summary(r) for r in rows.values()]}
            return MeetingText(json.dumps(progress, ensure_ascii=False), "opm/agenda", snapshot.widget_meta["opm/agenda"])
        return await execute(names, rows, invalid, mode, offset, page_size, year,
                             meeting_type, cutoff_at, judgments, batch_id)

    async def execute(names, rows, invalid, mode, offset, page_size, year,
                      meeting_type, cutoff_at, judgments, batch_id):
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
                    if rows[name]["status"] == "ready" and (not receipt or receipt == rows[name].get("receipt")):
                        row = rows[name]
                    else:
                        row = await prepare_company(name, int(receipt[:4]) if receipt else year,
                                                    request.get("meeting_type") or meeting_type,
                                                    request.get("cutoff_at") or cutoff_at, receipt)
                    if mode == "finish" and row["status"] == "ready":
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
                    if mode == "analyze" or (mode == "prepare" and len(names) <= 3):
                        try:
                            material = await analysis_material(mcp, row, rule_catalog)
                            item["analysis_material"] = material
                            if row.get("analysis_case") and material.get("case_id"):
                                item["portfolio_record"] = record(row)
                                if batch_id:
                                    access(batch_id, names, [item["portfolio_record"]], prepared=True)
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
            view["progress_key"] = progress_key(rows)
            view["follow_batch"] = batch_id
        from open_proxy_mcp.services.voting_workbook import portfolio_workbook
        view["workbook"] = portfolio_workbook(view["companies"])
        brief = {"companies": [summary(r) for r in rows.values()], "page": page,
                 "next_offset": next_offset, "invalid_records": invalid, "human_reviewed": False, "votes_submitted": 0}
        if batch_id:
            brief["batch_id"] = batch_id
        if rule_catalog:
            brief["rule_catalog"] = rule_catalog
        if mode in {"analyze", "prepare"} and any(item["status"] == "ready" for item in page):
            brief["next_action"] = {
                "tool": "proxy_advice_portfolio", "mode": "finish", "companies": names,
                "instruction": "아직 중간 단계입니다. 현재 요청에서 회사별 원문과 적용 규칙을 읽고 누락 자료만 보충한 뒤 "
                               "이번에 근거를 읽은 회사부터 즉시 judgments로 보내 검증하세요. 다른 회사 자료를 먼저 요청하지 마세요.",
                "judgment_fields": {"company": "이번 회사", "receipt": "준비 기록이 있으면 생략 가능",
                                    "ballots": ["ballot_unit_id", "decision", "reason", "rule_ids", "filings_used"],
                                    "reason": "각 판단문은 ‘공시에서 확인한 사실인데 적용 기준에 해당하기 때문에 결론’ 한 문장으로 쓰세요.",
                                    "conditional_fields": "검토는 review_unlock, 조건부 판단은 scenarios를 포함하세요. 제목·제안자는 확인한 표결에서 채웁니다."},
            }
        if mode == "finish" and any(p["status"] in {"ready", "review"} for p in page):
            brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": "finish", "companies": names,
                                    "instruction": "판단 검증이 남았습니다. page의 reason·ballot_problems를 확인하고 "
                                                   "현재 요청에서 판단을 보완해 다시 검증하세요."}
        pending = [p["company"] for p in page if p.get("processing") or
                   (p.get("analysis_material") or {}).get("status") == "start_in_progress"]
        if pending:
            brief["pending_filings"] = pending
            brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": mode, "companies": names,
                                    "instruction": "공시 수집 중입니다. 같은 회차와 인자로 20~30초 뒤 재조회하세요. "
                                                   "이미 작성한 판단문을 유지하고 수집 중인 회사를 미완료로 둡니다."}
        waits = [p.get("retry_after_seconds") or (p.get("analysis_material") or {}).get("retry_after_seconds") for p in page]
        waits = [n for n in waits if isinstance(n, (int, float))]
        if waits:
            brief["retry_after_seconds"] = max(1, max(waits))
            brief["next_action"] = {"tool": "proxy_advice_portfolio", "mode": mode, "companies": names,
                                    "instruction": "한도가 풀리는 시각부터 미완료 회사만 이어가세요."}
        if mode == "finish" and batch_id and "next_action" not in brief:
            remaining = [i for i, name in enumerate(names) if rows[name]["status"] not in {"done", "reported"}]
            next_offset = remaining[0] if remaining else None
            brief["next_offset"] = next_offset
        if waits:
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
            action.setdefault("offset", offset)
            action.update(page_size=page_size, year=year, meeting_type=meeting_type, cutoff_at=cutoff_at)
            if batch_id:
                action.pop("companies", None)
                action["batch_id"] = batch_id
            brief = {"next_action": brief.pop("next_action"), **brief}
        return MeetingText(json.dumps(brief, ensure_ascii=False, separators=(",", ":")), "opm/agenda", view)
