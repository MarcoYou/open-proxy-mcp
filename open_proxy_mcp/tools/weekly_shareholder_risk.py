"""Compare approved weekly shareholder activity observations."""
import asyncio
from datetime import datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from mcp.types import CallToolResult, TextContent
from pydantic import Field

from open_proxy_mcp.services.tax_screen_history import _read_db


BASIS = "대량보유 변동, 공개서한, 주주제안, 위임장 권유, 공개매수와 경영권 분쟁 등 확인된 주주활동을 반영합니다."


def weekly_view(company, limit):
    with _read_db() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT DISTINCT ON (week_of) week_of, observed_at, formula, evidence_rules,
                              letters_checked_at, company_count FROM public.opm_weekly_action_weeks
                       ORDER BY week_of DESC, observed_at DESC LIMIT 12""")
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
                         AND ((%s AND (s.name=%s OR s.company_key=%s))
                           OR (NOT %s AND s.score>p.score))
                       ORDER BY delta DESC NULLS LAST, s.company_key LIMIT %s""",
                    (prior_week,latest["week_of"],latest["formula"],bool(company),company,company,bool(company),limit))
        companies = cur.fetchall()
        cur.execute("""SELECT s.week_of,s.company_key,s.score,s.formula FROM public.opm_weekly_action_scores s
                       WHERE s.company_key=ANY(%s) AND s.week_of=ANY(%s)""",
                    ([r["company_key"] for r in companies], [w["week_of"] for w in weeks]))
        history = {(r["company_key"],r["week_of"],r["formula"]): r["score"] for r in cur}
    for row in companies:
        key = row.pop("company_key")
        row["history"] = []
        for week in reversed(weeks):
            row["history"].append({"week": week["week_of"].isoformat(),
                                   "score": history.get((key,week["week_of"],week["formula"])),
                                   "basis_changed": (week["formula"],week["evidence_rules"]) !=
                                                    (latest["formula"],latest["evidence_rules"])})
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
            "stale": latest["week_of"] < cutoff, "count": latest["company_count"], "company":company,
            "letters_checked": letters_day.isoformat() if letters_day else None,
            "letters_lag": letters_day is None or (latest["week_of"] - letters_day).days > 2,
            "basis": BASIS, "companies":companies}


async def screen_shareholder_risk(company: str = "", limit: Annotated[int, Field(ge=1, le=30)] = 10) -> CallToolResult:
    """이번 주 주주행동 리스크가 제일 많이 오른 회사, 행동주의 위험 점수 상승 순위는 이 거버넌스 스크리너로 바로 연다.
    회사명 없이 전체 관측 기업의 전주 대비 상승 폭(점)을 정렬한다. 회사명·식별코드를 지정하면 그 회사의 주별 점수와
    반영된 공개서한·대량보유 변동·주주제안 등 공시 원문을 연다. 공개서한 수집 확인일은 주간 점수 기준일과 구분한다."""
    try:
        view = await asyncio.to_thread(weekly_view, company.strip(), limit)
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
        summary.append(f"{row['name']} · {row['score']:.1f}점 · {change}")
        if row["evidence"]:
            event = row["evidence"][0]
            summary.append(f"{event['date']} {event['kind']} · {event['detail']} "
                           + " ".join(link['url'] for link in event['links'][:1]))
    if not view["companies"]:
        summary.append("해당 이름의 주간 관측 없음" if company else
                       "비교 가능한 관측 중 상승 기업 없음" if view["previous"] else "비교 가능한 직전 주 없음")
    return CallToolResult(content=[TextContent(type="text",text="\n".join(summary))],
                          structured_content={"weekly_shareholder_risk":view},meta={"opm/weekly-shareholder-risk":view})
