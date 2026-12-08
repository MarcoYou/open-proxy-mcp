"""A rolling year of disclosed events, with a change only between comparable observations."""

from datetime import date, timedelta

from psycopg.rows import dict_row

from open_proxy_mcp.clock import today_kst
from open_proxy_mcp.services.tax_screen_history import _read_db


def year_before(day):
    return day.replace(
        year=day.year - 1, day=28 if day.month == 2 and day.day == 29 else day.day
    )


def score_pair(cur):
    cur.execute("""SELECT week_of,formula,evidence_rules,letters_checked_at FROM opm_weekly_action_weeks
                   ORDER BY week_of DESC, observed_at DESC LIMIT 1""")
    latest = cur.fetchone()
    if not latest:
        return {}, None, None
    anniversary = year_before(latest["week_of"])
    # At most three days from the anniversary, i.e. the nearest weekly observation.
    cur.execute(
        """WITH candidates AS (
        SELECT w.week_of AS day,s.company_key,s.score,0 AS priority
        FROM opm_weekly_action_weeks w JOIN opm_weekly_action_scores s USING (week_of,formula)
        WHERE w.week_of BETWEEN %(lo)s AND %(hi)s AND w.formula=%(formula)s AND w.evidence_rules=%(rules)s
        UNION ALL
        SELECT a.source_date,p.key,(p.value->>'score')::double precision,1
        FROM opm_action_score_archive a CROSS JOIN LATERAL jsonb_each(a.points) p
        WHERE a.origin IN ('saved_observation','month_record') AND a.source_date BETWEEN %(lo)s AND %(hi)s
          AND a.formula=%(formula)s AND a.evidence_rules=%(rules)s
    ), prior AS (
        SELECT DISTINCT ON (company_key) * FROM candidates
        ORDER BY company_key,abs(day-%(anniversary)s),priority,day DESC
    )
    SELECT s.company_key,s.score,p.day,p.score AS prior FROM opm_weekly_action_scores s
    JOIN prior p USING (company_key) WHERE s.week_of=%(week)s AND s.formula=%(formula)s""",
        dict(
            lo=anniversary - timedelta(days=3),
            hi=anniversary + timedelta(days=3),
            anniversary=anniversary,
            formula=latest["formula"],
            rules=latest["evidence_rules"],
            week=latest["week_of"],
        ),
    )
    pairs = {
        r["company_key"]: {
            "score": float(r["score"]),
            "prior": float(r["prior"]),
            "prior_date": r["day"].isoformat(),
            "delta": round(float(r["score"]) - float(r["prior"]), 2),
        }
        for r in cur
        if r["prior"] is not None
    }
    return pairs, latest["week_of"].isoformat(), latest["letters_checked_at"]


def annual_view(terms, limit):
    end = today_kst()
    start = year_before(end) + timedelta(days=1)
    groups = {}
    names = {}

    def add(key, name, day, kind, detail, links):
        if not key or not links or not start.isoformat() <= day <= end.isoformat():
            return
        urls = tuple(
            sorted(
                link["url"]
                for link in links
                if link.get("url", "").startswith(("https://", "http://"))
            )
        )
        if not urls:
            return
        names.setdefault(key, name)
        events = groups.setdefault(key, {})
        events.setdefault(
            (day, kind, urls, detail),
            dict(date=day, kind=kind, detail=detail, links=links),
        )

    def dart(receipt):
        return [
            {
                "label": "DART 공시",
                "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + receipt,
            }
        ]

    with _read_db() as conn, conn.cursor(row_factory=dict_row) as cur:
        pairs, score_day, letters = score_pair(cur)
        cur.execute(
            """SELECT s.company_key,s.name,s.evidence FROM opm_weekly_action_scores s
                       WHERE s.week_of BETWEEN %s AND %s AND jsonb_array_length(s.evidence)>0
                       ORDER BY s.week_of DESC""",
            (start, end),
        )
        for r in cur:
            for event in r["evidence"]:
                kind = event["kind"]
                if kind == "공시·주주활동" and "경영진 제안" in event["detail"]:
                    kind = "주총 표결"
                add(
                    r["company_key"],
                    r["name"],
                    event["date"],
                    kind,
                    event["detail"].strip(),
                    event["links"],
                )
        cur.execute(
            """SELECT stock_code,corp_name,rcept_no,rcept_dt,report_nm,kind
                       FROM dart_events WHERE rcept_dt BETWEEN %s AND %s AND stock_code <> ''
                       AND (kind='litigation' AND report_nm ~ '경영권|의결권|주주총회|주주명부|회계장부|직무집행정지'
                         OR kind='control_change' AND report_nm ~ '최대주주변경|경영권변경')
                       ORDER BY rcept_dt DESC""",
            (start, end),
        )
        for r in cur:
            kind = (
                "경영권 분쟁" if r["kind"] == "litigation" else "최대주주·경영권 변동"
            )
            links = dart(r["rcept_no"])
            # Prefer Miller's description when it links to this same filing.
            key = r["stock_code"]
            add(
                key,
                r["corp_name"],
                r["rcept_dt"].isoformat(),
                kind,
                r["report_nm"].strip(),
                links,
            )
        cur.execute(
            """SELECT receipt,filed_on,ticker,name,amended,body FROM opm_board_exit_filings
                       WHERE current_filing AND filed_on BETWEEN %s AND %s AND (body->'departures' <> '[]'::jsonb OR body->>'review'='true')
                       ORDER BY filed_on DESC""",
            (start, end),
        )
        for r in cur:
            by_action = {}
            for person in r["body"]["departures"]:
                if person["action"] not in {"사임", "해임"}:
                    continue
                parts = [
                    person["name"],
                    person["reported_as"],
                    person["term_end"],
                    person["reason"],
                ]
                by_action.setdefault(person["action"], []).append(
                    " · ".join(p for p in parts if p and p != "-")
                )
            if r["body"]["review"] and not r["body"]["departures"]:
                by_action["변동 확인 필요"] = [
                    "요약 인원과 퇴임 표가 일치하지 않아 상세 내용은 원문 대조가 필요합니다."
                ]
            for action, people in by_action.items():
                add(
                    r["ticker"],
                    r["name"],
                    r["filed_on"].isoformat(),
                    "독립이사 " + action,
                    ("정정 공시 · " if r["amended"] else "")
                    + " / ".join(people)
                    + (
                        " · 요약 인원과 상세 표 대조 필요"
                        if r["body"]["review"] and r["body"]["departures"]
                        else ""
                    ),
                    dart(r["receipt"]),
                )
        cur.execute(
            "SELECT max(scan_dd) AS day FROM dart_events_scan WHERE code='E005.final.1y' AND complete"
        )
        directors_day = cur.fetchone()["day"]
        cur.execute(
            """SELECT count(*) AS n FROM opm_board_exit_filings WHERE current_filing AND filed_on BETWEEN %s AND %s
                       AND body->>'review'='true'""",
            (start, end),
        )
        review = cur.fetchone()["n"]
        cur.execute(
            "SELECT max(rcept_dt) AS day FROM dart_events WHERE kind IN ('litigation','control_change') AND rcept_dt<=%s",
            (end,),
        )
        ledger_day = cur.fetchone()["day"]

    companies = []
    matches = set()
    for key, group in groups.items():
        name = names[key]
        if terms and name not in terms and key not in terms:
            continue
        matches.update((name, key))
        events = []
        # Each official filing is a single timeline entry even when present in both ledgers.
        by_url = {}
        for event in group.values():
            url = next(
                (
                    ref["url"]
                    for ref in event["links"]
                    if "dart.fss.or.kr/" in ref["url"]
                ),
                None,
            )
            if url and url in by_url:
                previous = by_url[url]
                if event["detail"] not in previous["detail"] and event[
                    "kind"
                ].startswith("독립이사"):
                    previous["kind"] += "·" + event["kind"].removeprefix("독립이사 ")
                    previous["detail"] += " / " + event["detail"]
                continue
            if url:
                by_url[url] = event
            events.append(event)
        events.sort(key=lambda e: (e["date"], e["kind"], e["detail"]), reverse=True)
        kinds = sorted({e["kind"] for e in events})
        companies.append(
            dict(
                key=key,
                name=name,
                kinds=kinds,
                events=events,
                count=len(events),
                pair=pairs.get(key),
            )
        )
    if terms:
        companies.sort(
            key=lambda c: min(
                i for i, t in enumerate(terms) if t in (c["name"], c["key"])
            )
        )
    else:
        companies.sort(
            key=lambda c: (
                max(0, c["pair"]["delta"]) if c["pair"] else 0,
                len(c["kinds"]),
                c["count"],
                c["events"][0]["date"],
                c["key"],
            ),
            reverse=True,
        )
    return dict(
        kind="annual_governance",
        start=start.isoformat(),
        end=end.isoformat(),
        total=len(companies),
        score_date=score_day,
        letters_day=letters.date().isoformat() if letters else None,
        directors_day=directors_day.isoformat() if directors_day else None,
        review=review,
        ledger_day=ledger_day.isoformat() if ledger_day else None,
        companies=companies if terms else companies[:limit],
        missing=[t for t in terms if t not in matches],
    )
