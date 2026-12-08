"""Compare approved weekly shareholder activity observations."""
import asyncio
import re
from datetime import datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from mcp.types import CallToolResult, TextContent
from pydantic import Field

from open_proxy_mcp.services.tax_screen_history import _read_db


BASIS = "대량보유 변동, 공개서한, 주주제안, 위임장 권유, 공개매수와 경영권 분쟁 등 확인된 주주활동을 반영합니다."


class TooManyCompanies(ValueError):
    pass


def weekly_view(company, limit, companies=None):
    terms = list(dict.fromkeys(t.strip() for name in [company, *(companies or [])]
                               for t in re.split(r"[,，;\n]", name) if t.strip()))
    if len(terms) > 30:
        raise TooManyCompanies("한 번에 비교할 수 있는 회사는 최대 30개입니다.")
    with _read_db() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT DISTINCT ON (week_of) week_of, observed_at, formula, evidence_rules,
                              letters_checked_at, company_count FROM public.opm_weekly_action_weeks
                       ORDER BY week_of DESC, observed_at DESC""")
        weeks = cur.fetchall()
        if not weeks:
            raise ValueError("아직 주간 점수가 적재되지 않았습니다.")
        latest = weeks[0]
        previous = weeks[1] if len(weeks) > 1 else None
        comparable = bool(previous and previous["week_of"] == latest["week_of"] - timedelta(days=7)
                          and (previous["formula"], previous["evidence_rules"]) == (latest["formula"], latest["evidence_rules"]))
        prior_week = previous["week_of"] if comparable else None
        cur.execute("""SELECT s.company_key, s.name, s.score, p.score AS prior, s.score - p.score AS delta,
                              s.evidence
                       FROM public.opm_weekly_action_scores s
                       LEFT JOIN public.opm_weekly_action_scores p ON p.company_key=s.company_key
                         AND p.week_of=%s AND p.formula=s.formula
                       WHERE s.week_of=%s AND s.formula=%s
                         AND (s.name=ANY(%s) OR s.company_key=ANY(%s) OR (%s AND s.score>p.score))
                       ORDER BY delta DESC NULLS LAST, s.company_key LIMIT %s""",
                    (prior_week, latest["week_of"], latest["formula"], terms, terms, not terms,
                     None if terms else limit))
        rows = cur.fetchall()
        matched = {key: row for row in rows for key in (row["company_key"], row["name"])}
        missing = [term for term in terms if term not in matched]
        if missing:
            cur.execute("""SELECT DISTINCT ON (company_key, name) company_key, name FROM (
                SELECT company_key,name FROM public.opm_weekly_action_scores WHERE company_key=ANY(%s) OR name=ANY(%s)
                UNION ALL SELECT p.key,p.value->>'name' FROM public.opm_action_score_archive a
                CROSS JOIN LATERAL jsonb_each(a.points) p WHERE p.key=ANY(%s) OR p.value->>'name'=ANY(%s)
            ) found ORDER BY company_key, name""", (missing, missing, missing, missing))
            archived = cur.fetchall()
            if archived:
                historic_keys = list({r["company_key"] for r in archived})
                cur.execute("""SELECT s.company_key, s.name, s.score, p.score AS prior,
                                      s.score-p.score AS delta, s.evidence
                               FROM public.opm_weekly_action_scores s LEFT JOIN public.opm_weekly_action_scores p
                                 ON p.company_key=s.company_key AND p.week_of=%s AND p.formula=s.formula
                               WHERE s.week_of=%s AND s.formula=%s AND s.company_key=ANY(%s)""",
                            (prior_week, latest["week_of"], latest["formula"], historic_keys))
                current = {r["company_key"]: r for r in cur}
                for record in archived:
                    row = current.get(record["company_key"]) or dict(record, score=None, prior=None, delta=None, evidence=[])
                    for key in (record["company_key"], record["name"]):
                        matched.setdefault(key, row)
        if terms:
            rows = [matched[term] for term in terms if term in matched]
        companies = list({row["company_key"]: row for row in rows}.values())
        missing = [term for term in terms if term not in matched]
        keys = [r["company_key"] for r in companies]
        cur.execute("""SELECT week_of,company_key,score,formula FROM public.opm_weekly_action_scores
                       WHERE company_key=ANY(%s)""", (keys,))
        history = {(r["company_key"],r["week_of"],r["formula"]): r["score"] for r in cur}
        cur.execute("""SELECT period_start,formula,origin,source_date,evidence_rules,
                        (SELECT jsonb_object_agg(k,points->k->'score') FROM unnest(%s::text[]) k) AS scores
                       FROM public.opm_action_score_archive WHERE period_start <= %s OR origin='month_record'
                       ORDER BY (origin='saved_observation') DESC, (formula=%s) DESC, (origin='then_saved_inputs') DESC, formula DESC""",
                    (keys, latest["week_of"], latest["formula"]))
        archive = cur.fetchall()
    # Select the source for a whole week. A missing company in it stays missing.
    seen = {w["week_of"] for w in weeks}
    same_formula_replays = {}
    supplemental = []
    monthly = []
    for item in archive:
        if item["formula"] == latest["formula"] and item["origin"] in {"current_inputs", "then_saved_inputs"}:
            same_formula_replays.setdefault(item["period_start"], item)
        if item["origin"] == "month_record":
            monthly.append(item)
        elif item["period_start"] not in seen:
            supplemental.append(item)
            seen.add(item["period_start"])
    for row in companies:
        key = row.pop("company_key")
        def archive_point(item, day):
            return {"week": day.isoformat(), "score": (item["scores"] or {}).get(key),
                    "origin": item["origin"], "same_formula": item["formula"] == latest["formula"],
                    "observed_on": item["source_date"].isoformat() if item["origin"] == "saved_observation" else None,
                    "basis_changed": (item["formula"],item["evidence_rules"]) !=
                                                             (latest["formula"],latest["evidence_rules"])}
        points = [archive_point(item, item["period_start"]) for item in supplemental]
        for week in weeks:
            points.append({"week": week["week_of"].isoformat(), "origin": "actual", "same_formula": week["formula"] == latest["formula"],
                           "score": history.get((key,week["week_of"],week["formula"])),
                           "basis_changed": (week["formula"],week["evidence_rules"]) !=
                                            (latest["formula"],latest["evidence_rules"])})
        row["history"] = sorted(points, key=lambda point: point["week"])
        # Offer the active formula for the overlap, with each replay explicitly labelled.
        # Once a real observation exists for the week under that formula it wins.
        actual_dates = {w["week_of"] for w in weeks if w["formula"] == latest["formula"]}
        row["formula_replays"] = [archive_point(item, day) for day,item in sorted(same_formula_replays.items())
                                   if day not in actual_dates]
        row["monthly"] = sorted((archive_point(item, item["source_date"]) for item in monthly),
                                key=lambda point: point["week"])
        # Keep the latest direct documents and a letter when recent filings would displace it.
        evidence = row["evidence"]
        recent = evidence[:5]
        letter = next((e for e in evidence if e["kind"] in {"공개서한", "서한 관련 게시"} and e["links"]), None)
        if letter and letter not in recent:
            recent.append(letter)
        row["evidence"] = recent
    zone = ZoneInfo("Asia/Seoul")
    today = datetime.now(zone)
    cutoff = today.date() - timedelta(days=today.weekday())
    if today.weekday() == 0 and today.hour < 7:
        cutoff -= timedelta(days=7)
    letters_at = latest["letters_checked_at"]
    letters_day = letters_at.astimezone(zone).date() if letters_at else None
    return {"kind":"weekly_shareholder_risk","week": latest["week_of"].isoformat(),
            "observed": latest["observed_at"].astimezone(zone).isoformat(timespec="minutes"),
            "previous": prior_week.isoformat() if comparable else None,
            "stale": latest["week_of"] < cutoff, "count": latest["company_count"], "company":terms[0] if len(terms)==1 else "",
            "comparison":len(terms)>1, "missing":missing,
            "letters_checked": letters_day.isoformat() if letters_day else None,
            "letters_lag": letters_day is None or (latest["week_of"] - letters_day).days > 2,
            "basis": BASIS, "companies":companies}


async def screen_shareholder_risk(company: str = "", limit: Annotated[int, Field(ge=1, le=30)] = 10,
                                  companies: Annotated[list[str], Field(max_length=30)] | None = None,
                                  period: Literal["week", "year"] = "week") -> CallToolResult:
    """최근 1년간 거버넌스 리스크가 커진 회사·지배구조 이슈·공시 흐름은 period=year로 한 번 호출한다. 독립이사 사임·해임까지 회사별 사건과 원문을 보여준다.
    이번 주 주주행동 리스크가 제일 많이 오른 회사, 행동주의 위험 점수 상승 순위는 이 거버넌스 스크리너로 바로 연다.
    여러 기업을 비교하면 companies에 요청한 회사들을 함께 넣고 한 번만 호출한다. company에는 쉼표로 나눈 이름도 쓸 수 있다.
    회사명 없이 전체 관측 기업의 전주 대비 상승 폭(점)을 정렬한다. 회사명·식별코드를 지정하면 그 회사의 전체 주간 이력(실제 관측·재계산 구분), 월별 보관 점수와
    반영된 공개서한·대량보유 변동·주주제안 등 공시 원문을 연다. 공개서한 수집 확인일은 주간 점수 기준일과 구분한다."""
    if period == "year":
        from open_proxy_mcp.services.annual_governance import annual_view
        terms = list(dict.fromkeys(t.strip() for name in [company, *(companies or [])]
                                   for t in re.split(r"[,，;\n]", name) if t.strip()))
        if len(terms) > 30:
            return CallToolResult(is_error=True, content=[TextContent(type="text", text="한 번에 최대 30개 회사를 조회합니다.")])
        try:
            annual = await asyncio.to_thread(annual_view, terms, limit)
        except (psycopg.Error, ValueError):
            return CallToolResult(is_error=True, content=[TextContent(type="text", text="연간 거버넌스 공시 원장을 읽을 수 없습니다.")])
        summary = [f"{annual['start']} ~ {annual['end']} 거버넌스 사건 · 근거가 있는 {annual['total']}개사",
                   "전년 실측 점수가 상승한 회사부터, 나머지는 확인된 이슈 종류 수와 공시 건수 순입니다. 연간 점수 상승은 비교 가능한 실측이 있는 회사만 표시합니다."]
        preview = []
        for c in annual["companies"]:
            change = f"전년 대비 {c['pair']['delta']:+.2f}점" if c["pair"] else "전년 비교 점수 없음"
            summary.append(f"{c['name']} · {c['count']}건 · {', '.join(c['kinds'])} · {change}")
            sample = c["events"] if len(terms) == 1 else c["events"][:2]
            for event in sample:
                summary.append(f"{event['date']} {event['kind']} · {event['detail']} · {event['links'][0]['url']}")
            preview.append(dict(c, events=sample))
        if annual["missing"]:
            summary.append("기간 내 연결된 근거 없음 · " + ", ".join(annual["missing"]))
        summary.append("독립이사 공시 확인 " + (annual["directors_day"] or "미확인") + " · 공개서한 확인 " + (annual["letters_day"] or "미확인"))
        return CallToolResult(content=[TextContent(type="text", text="\n".join(summary))],
                              structured_content={"annual_governance": dict(annual, companies=preview)},
                              meta={"opm/annual-governance": annual})
    try:
        view = await asyncio.to_thread(weekly_view, company.strip(), limit, companies)
    except TooManyCompanies as exc:
        return CallToolResult(is_error=True, content=[TextContent(type="text", text=str(exc))])
    except (psycopg.Error, ValueError):
        message = "주간 주주행동 점수 원장을 읽을 수 없습니다. 잠시 후 다시 조회해 주세요."
        return CallToolResult(is_error=True,content=[TextContent(type="text",text=message)],meta={"opm/chartStatus":message})
    summary = [f"{view['week']} 주간 주주행동 리스크 · 관측 {view['count']}개사",
               "전주 비교 기준 " + (view["previous"] or "비교 가능한 연속 관측 없음"), BASIS,
               "공개서한 등 홈페이지 자료 마지막 승인일 " + (view["letters_checked"] or "미확인")]
    if view["letters_lag"]:
        summary.append("마지막 승인 이후 공개된 서한은 이번 점수에 반영되지 않았을 수 있습니다.")
    if view["stale"]:
        summary.append("이번 주 관측 미입고 · 최근 확정 주를 표시합니다.")
    for row in view["companies"]:
        change = f"{row['delta']:+.1f}점" if row["delta"] is not None else "전주 비교 불가"
        score_text = f"{row['score']:.1f}점" if row['score'] is not None else "이번 주 미관측"
        summary.append(f"{row['name']} · {score_text} · {change}")
        if view["company"]:
            labels = {"actual": "실제 관측", "saved_observation": "보관 실측", "then_saved_inputs": "당시 자료 재계산", "current_inputs": "사후 자료 재계산"}
            for p in row["history"]:
                value = "미산정" if p["score"] is None else f"{p['score']:.1f}점"
                summary.append(f"{p['week']} · {value} · {labels[p['origin']]}")
        if row["evidence"]:
            event = row["evidence"][0]
            summary.append(f"{event['date']} {event['kind']} · {event['detail']} "
                           + " ".join(link['url'] for link in event['links'][:1]))
    if view["missing"]:
        summary.append("조회되지 않은 회사 · " + ", ".join(view["missing"]))
    if not view["companies"]:
        summary.append("해당 이름의 주간 관측 없음" if view["missing"] else
                       "비교 가능한 관측 중 상승 기업 없음" if view["previous"] else "비교 가능한 직전 주 없음")
    return CallToolResult(content=[TextContent(type="text",text="\n".join(summary))],
                          structured_content={"weekly_shareholder_risk":view},meta={"opm/weekly-shareholder-risk":view})
