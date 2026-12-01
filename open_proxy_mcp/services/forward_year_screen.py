"""동일 회계연도의 컨센서스와 리비전. 최신 게시판과 기준판을 한 번씩 읽는다."""
from collections import defaultdict
from typing import Any

from open_proxy_mcp import fwd_window
from open_proxy_mcp.db import pg_rows
from open_proxy_mcp.market_codes import to_label
from open_proxy_mcp.services.forward_estimates import TOOL, _pct, _rank_basis, _REV_MIN_GAP_DAYS
from open_proxy_mcp.services.universe import UniverseList

AMOUNTS = ("op_krw", "rev_krw", "ni_ctrl_krw")


def _amount_coverage(companies, metric):
    observed = [r[metric] for r in companies if r[metric] is not None]
    base_key = "base_" + metric
    matched = [r for r in companies if r[metric] is not None and r[base_key] is not None]
    current = sum(r[metric] for r in matched) if matched else None
    base = sum(r[base_key] for r in matched) if matched else None
    return {"current": sum(observed) if observed else None, "n_current": len(observed),
            "n_matched": len(matched), "matched_current": current, "matched_base": base,
            "delta": current - base if matched else None, "pct": _pct(current, base)}


def annual_screen(universe: UniverseList, group_by: str, fiscal_year: int | None,
                  window: str, days: int) -> dict[str, Any]:
    members = {row["ticker"]: row for row in universe.rows}
    year_condition = "" if fiscal_year is None else "AND h.fiscal_year = %s"
    params = [days, _REV_MIN_GAP_DAYS, fwd_window.window_days(), list(members)]
    if fiscal_year is not None:
        params.append(fiscal_year)
    params.append("IFRS연결")
    sql = f"""
        WITH latest AS (SELECT max(as_of) AS dd FROM fwd_asof),
        dates AS (
            SELECT dd, (SELECT coalesce(max(as_of) FILTER (WHERE as_of <= dd - %s::int),
                                        min(as_of) FILTER (WHERE as_of <= dd - %s::int))
                        FROM fwd_asof WHERE as_of >= dd - %s::int) AS base
            FROM latest
        ), current_fy AS (
            SELECT DISTINCT ON (h.stock_code, h.fiscal_year) h.*
            FROM dates d JOIN fwd_hist h ON h.as_of = d.dd
            WHERE h.is_estimate AND h.period_type = 'FY' AND h.fiscal_year IS NOT NULL
              AND h.stock_code = ANY(%s) {year_condition}
            ORDER BY h.stock_code, h.fiscal_year, (h.op_krw IS NULL), (h.rev_krw IS NULL),
                     (h.ni_ctrl_krw IS NULL), (h.period_end IS NULL),
                     (h.basis IS DISTINCT FROM %s), h.period
        )
        SELECT d.dd, d.base, c.stock_code, c.fiscal_year, c.period, c.basis,
               s.sector, s.industry, c.op_krw, c.rev_krw, c.ni_ctrl_krw,
               b.op_krw, b.rev_krw, b.ni_ctrl_krw
        FROM dates d LEFT JOIN current_fy c ON true
        LEFT JOIN fwd_stock_ver s ON s.stock_code = c.stock_code
             AND s.valid_from <= d.dd AND d.dd < s.valid_to
        LEFT JOIN fwd_hist b ON b.as_of = d.base AND b.stock_code = c.stock_code
             AND b.period = c.period AND b.fiscal_year = c.fiscal_year AND b.period_type = 'FY'
             AND b.is_estimate AND b.basis = c.basis AND b.period_end IS NOT DISTINCT FROM c.period_end
    """
    rows = pg_rows(sql, tuple(params))
    subject = universe.label or "컨센서스"
    if rows is None:
        return {"tool": TOOL, "status": "db_error", "subject": subject, "warnings": ["연간 컨센서스 저장분 조회 실패."]}
    latest, base = rows[0][:2] if rows else (None, None)
    groups = defaultdict(list)
    fields = ("ticker", "fiscal_year", "period", "basis", "sector", "industry", *AMOUNTS,
              *("base_" + metric for metric in AMOUNTS))
    for record in rows:
        company = dict(zip(fields, record[2:], strict=True))
        code = company["ticker"]
        if code is None:
            continue
        member = members[code]
        company.update(name=member.get("name"), market=to_label(member.get("market")),
                       mktcap_krw=member.get("mktcap_krw"))
        label = code if group_by == "stock" else company[group_by] or "미분류"
        groups[company["fiscal_year"], label].append(company)
        if group_by == "market":
            groups[company["fiscal_year"], "전체"].append(company)

    out = []
    for (year, label), companies in groups.items():
        row = {"fiscal_year": year, "group": label, "n_estimates": len(companies)}
        for metric in AMOUNTS:
            row[metric] = _amount_coverage(companies, metric)
        if group_by == "stock":
            for field in ("ticker", "name", "period", "basis", "sector", "industry", "market", "mktcap_krw"):
                row[field] = companies[0][field]
        op = row["op_krw"]
        row["rank_basis"] = _rank_basis(op["pct"], op["matched_base"])
        out.append(row)

    out.sort(key=lambda r: (r["fiscal_year"], r["rank_basis"] != "ranked",
                            -(r["op_krw"]["pct"] or 0), r["group"]))
    ranks = defaultdict(int)
    for row in out:
        row["rank"] = None
        if row["rank_basis"] == "ranked" and not (group_by == "market" and row["group"] == "전체"):
            ranks[row["fiscal_year"]] += 1
            row["rank"] = ranks[row["fiscal_year"]]
    warnings = [universe.notice] if universe.notice else []
    if not out:
        warnings.append(f"{fiscal_year or '요청 범위'}에 해당하는 최신 연간 추정치가 없습니다.")
    if out and base is None:
        warnings.append("비교할 이전 게시일이 없어 최신 합계만 제공합니다.")
    if base and (latest - base).days < days:
        warnings.append(f"이력 짧음. 요청한 {window} 대신 실제 {(latest - base).days}일 간격을 비교했습니다.")
    return {"tool": TOOL, "status": "ok" if out else "no_estimates", "subject": subject, "warnings": warnings,
            "data": {"scope": "annual_revision", "group_by": group_by, "fiscal_year": fiscal_year,
                     "years": sorted({r["fiscal_year"] for r in out}), "window": window,
                     "as_of": str(latest) if latest else None, "baseline_as_of": str(base) if base else None,
                     "universe_as_of": universe.as_of, "members_dd": universe.members_dd,
                     "universe_count": len(members), "unit": "KRW",
                     "note": "최신 합계는 값이 있는 모든 종목, 변화율은 양쪽 게시일에 동일 기간·회계 기준의 값이 있는 종목의 합으로 계산합니다. "
                             "분류는 최신 컨센서스의 대분류(sector)·업종(industry)입니다. 비교 영업이익이 100억원 미만이면 순위를 매기지 않습니다.",
                     "rows": out}}
