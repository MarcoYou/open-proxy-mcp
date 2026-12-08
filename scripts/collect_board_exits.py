"""Refresh DART's final E005 list for a rolling year and read only newly seen receipts."""

import asyncio
import os
import sys
from datetime import timedelta
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open_proxy_mcp.clock import today_kst
from open_proxy_mcp.dart.client import DartClient, DartClientError
from open_proxy_mcp.services.director_departures import director_departures


from open_proxy_mcp.services.annual_governance import year_before


async def final_filings(client, start, end):
    filings = {}
    while start <= end:
        stop = min(end, start + timedelta(days=59))
        items = []
        page = 1
        while True:
            try:
                result = await client.search_filings(
                    bgn_de=start.strftime("%Y%m%d"),
                    end_de=stop.strftime("%Y%m%d"),
                    pblntf_detail_ty="E005",
                    last_reprt_at="Y",
                    page_no=page,
                )
            except DartClientError as exc:
                if exc.status == "013" and page == 1:
                    break
                raise
            items.extend(result["list"])
            if page >= int(result["total_page"]):
                if len({r["rcept_no"] for r in items}) != int(result["total_count"]):
                    raise ValueError(
                        "E005 목록 건수가 달라져 다음 실행에서 재조회합니다"
                    )
                break
            page += 1
        for item in items:
            if item["corp_cls"] in {"Y", "K", "N"} and item.get("stock_code"):
                filings[item["rcept_no"]] = item
        start = stop + timedelta(days=1)
    return filings


async def collect():
    from dotenv import load_dotenv

    load_dotenv()
    today = today_kst()
    start = year_before(today) + timedelta(days=1)
    client = DartClient()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        if not db.execute("SELECT pg_try_advisory_lock(672241106)").fetchone()[0]:
            raise RuntimeError("E005 수집이 이미 진행 중입니다")
        filings = await final_filings(client, start, today)
        previous = db.execute(
            "SELECT count(*) FROM opm_board_exit_filings WHERE current_filing AND filed_on BETWEEN %s AND %s",
            (start, today),
        ).fetchone()[0]
        if not filings or len(filings) < previous * 0.8:
            raise ValueError("최종본 목록이 비었거나 크게 줄어 기존 자료를 유지합니다")
        known = {
            row[0]
            for row in db.execute(
                "SELECT receipt FROM opm_board_exit_filings WHERE filed_on >= %s",
                (start,),
            )
        }
        missing = [f for key, f in filings.items() if key not in known]
        print(f"final_filings={len(filings)} new={len(missing)}", flush=True)

        async def read(f):
            result = await client.read_document_xml(f["rcept_no"], director_departures)
            return (
                f["rcept_no"],
                f["rcept_dt"],
                f["stock_code"],
                f["corp_name"],
                "정정" in f["report_nm"],
                Jsonb(result),
            )

        for offset in range(0, len(missing), 20):
            # Durable receipts allow an interrupted run to resume before publishing.
            rows = await asyncio.gather(
                *(read(f) for f in missing[offset : offset + 20])
            )
            with db.transaction(), db.cursor() as cur:
                cur.executemany(
                    """INSERT INTO opm_board_exit_filings
                    (receipt,filed_on,ticker,name,amended,body) VALUES (%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (receipt) DO NOTHING""",
                    rows,
                )
            if offset % 200 == 0:
                print(f"processed={min(offset + 20, len(missing))}", flush=True)
            await asyncio.sleep(0.6)
        with db.transaction():
            keys = list(filings)
            db.execute(
                """UPDATE opm_board_exit_filings SET current_filing=(receipt=ANY(%s))
                          WHERE filed_on BETWEEN %s AND %s AND current_filing IS DISTINCT FROM (receipt=ANY(%s))""",
                (keys, start, today, keys),
            )
            db.execute(
                """INSERT INTO dart_events_scan (scan_dd,code,total,complete,scanned_at)
                          VALUES (%s,'E005.final.1y',%s,true,now()) ON CONFLICT (scan_dd,code)
                          DO UPDATE SET total=excluded.total,complete=true,scanned_at=now()""",
                (today, len(keys)),
            )
    print("published", today, flush=True)


if __name__ == "__main__":
    asyncio.run(collect())
