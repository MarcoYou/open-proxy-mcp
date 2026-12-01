"""ECOS 매크로 원문과 변경된 관측값을 한 트랜잭션에 저장한다."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open_proxy_mcp.macro_series import SERIES, Series

CAP = 10000
KST = timezone(timedelta(hours=9))


def day_floor(today: date) -> date:
    try:
        return today.replace(year=today.year - 20)
    except ValueError:
        return today.replace(year=today.year - 20, day=28)


def parse(raw: bytes, spec: Series, start: date, end: date) -> dict[date, Decimal]:
    payload = json.loads(raw)
    if "StatisticSearch" not in payload:
        raise ValueError("ECOS 응답 오류 " + str(payload.get("RESULT", {}).get("CODE", "unknown"))[:24])
    data = payload["StatisticSearch"]
    rows = data["row"]
    if not 0 < len(rows) == int(data["list_total_count"]) <= CAP:
        raise ValueError("ECOS 행 수 불일치")
    points = {}
    fmt = "%Y%m%d" if spec.cycle == "D" else "%Y%m"
    for row in rows:
        if (row["STAT_CODE"] != spec.table or row["UNIT_NAME"] != spec.unit or
                tuple(row.get(f"ITEM_CODE{i}") for i in range(1, 5) if row.get(f"ITEM_CODE{i}")) != spec.items):
            raise ValueError("ECOS 항목 또는 단위 변경")
        d = datetime.strptime(row["TIME"], fmt).date()
        val = Decimal(row["DATA_VALUE"])
        if d.strftime(fmt) != row["TIME"] or not start <= d <= end or d in points or not val.is_finite():
            raise ValueError("ECOS 날짜 또는 값 오류")
        points[d] = val
    return points


def collect(client, key, today, maxima, full):
    results = {}
    for code, spec in SERIES.items():
        floor = day_floor(today)
        if full or code not in maxima:
            start = floor
        else:
            overlap = 60 if spec.cycle == "D" else 745
            start = max(floor, maxima[code] - timedelta(days=overlap))
        if spec.cycle == "M":
            start = start.replace(day=1)
        fmt = "%Y%m%d" if spec.cycle == "D" else "%Y%m"
        path = "/".join((spec.table, spec.cycle, start.strftime(fmt), today.strftime(fmt), *spec.items))
        try:
            response = client.get(f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/{CAP}/{path}")
        except httpx.HTTPError as exc:
            raise ValueError(f"ECOS 전송 실패 {type(exc).__name__}") from None
        if response.status_code != 200:
            raise ValueError(f"ECOS HTTP {response.status_code}")
        points = parse(response.content, spec, start, today)
        if ((today - max(points)).days > (21 if spec.cycle == "D" else 105) or
                (min(points) - start).days > (21 if spec.cycle == "D" else 62)):
            raise ValueError(f"{code} 원천 기간 부족")
        results[code] = response.content, points
        time.sleep(0.5)
    return results


def persist(con, results, observed):
    changes = {}
    for code, (raw, points) in results.items():
        existing = dict(con.execute("""
            SELECT DISTINCT ON (period) period, value FROM ecos_macro_obs
            WHERE series=%s AND period BETWEEN %s AND %s ORDER BY period, observed_at DESC
        """, (code, min(points), max(points))).fetchall())
        if existing.keys() - points.keys():
            raise ValueError(f"{code} 원천에서 기존 관측일 누락")
        changed = [(d, v) for d, v in points.items() if existing.get(d) != v]
        changes[code] = len(changed)
        if not changed:
            continue
        digest = hashlib.sha256(raw).digest()
        con.execute("INSERT INTO ecos_macro_raw (sha,body_gzip) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (digest, gzip.compress(raw, mtime=0)))
        con.execute("""INSERT INTO ecos_macro_obs (series,period,value,observed_at,raw_sha)
                       SELECT %s, p, v, %s, %s FROM unnest(%s::date[],%s::numeric[]) AS src(p,v)""",
                    (code, observed, digest, [d for d, v in changed], [v for d, v in changed]))
    return changes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true", help="최근 20년 전체를 대조")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    observed = datetime.now(KST)
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as con:
        with con.transaction():
            # 겹쳐 받은 오래된 응답이 나중에 정정본으로 기록되는 것을 막는다.
            if not con.execute("SELECT pg_try_advisory_xact_lock(727062250)").fetchone()[0]:
                raise RuntimeError("기존 매크로 수집 실행 중")
            maxima = dict(con.execute("SELECT series,max(period) FROM ecos_macro_obs GROUP BY series").fetchall())
            with httpx.Client(timeout=35) as client:
                data = collect(client, os.environ["ECOS_API_KEY"], observed.date(), maxima,
                               args.full or observed.strftime("%m%d") == "0102")
            print("관측", {k: len(v[1]) for k, v in data.items()})
            if not args.dry_run:
                print("신규·정정", persist(con, data, observed))


if __name__ == "__main__":
    main()
