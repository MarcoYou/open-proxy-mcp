"""Build the portfolio download from the same issuer rows displayed in the widget."""
import base64
from collections import Counter
from io import BytesIO

from xlsxwriter import Workbook

from .portfolio_facts import PROPOSAL_LABELS
from .voting_portfolio import ISSUE_LABELS, MEETING_TYPES, decisions, issue_category

_STATUS = {"done": "분석 완료", "reported": "가져온 보고서", "ready": "분석 준비",
           "pending": "미조회", "review": "검증 필요", "unavailable": "조회 확인 필요"}
_VOTE = {"FOR": "찬성", "AGAINST": "반대", "REVIEW": "검토", "ABSTAIN": "기권", "NO_VOTE": "표결 제외"}


def portfolio_workbook(companies):
    buffer = BytesIO()
    with Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        issuers = book.add_worksheet("회사별 비교")
        ballots = book.add_worksheet("안건별 권고")
        header = book.add_format({"bold": True, "bg_color": "#174D54", "font_color": "#FFFFFF"})
        against = book.add_format({"bold": True, "font_color": "#942E2B", "bg_color": "#FAEBE8"})
        review = book.add_format({"font_color": "#805717", "bg_color": "#FAF3E1"})
        reason = book.add_format({"text_wrap": True, "valign": "top"})
        for sheet, titles, widths in (
            (issuers, ["회사", "분석 상태", "주총일", "찬성", "반대", "검토", "기타", "판단 기준시각", "공시 접수번호", "주총 구분", "이슈 구분",
                      "종목코드", "시장", "시가총액(원)", "시세 기준일", "주주제안"],
             [22, 18, 15, 10, 10, 10, 10, 30, 20, 14, 18, 13, 12, 24, 15, 12]),
            (ballots, ["회사", "주총일", "안건 번호", "안건", "권고", "판단 근거", "제안자", "공시 접수번호", "주총 구분"],
             [22, 15, 12, 47, 12, 80, 20, 20, 14]),
        ):
            sheet.write_row(0, 0, titles, header)
            sheet.freeze_panes(1, 1)
            for column, width in enumerate(widths):
                sheet.set_column(column, column, width)
        issuers.set_column(13, 13, 24, book.add_format({"num_format": "#,##0"}))
        j = 1
        for i, row in enumerate(companies, 1):
            status = row["status"]
            complete = status in {"done", "reported"}
            votes = list(decisions(row.get("groups") or [])) if complete else []
            tally = Counter(b["decision"] for b in votes)
            counts = [tally.pop(v, 0) for v in ("FOR", "AGAINST", "REVIEW")]
            counts.append(sum(tally.values()))
            meeting = MEETING_TYPES.get(row.get("meeting_type"), "미확인")
            issuers.write_row(i, 0, [row["company"], _STATUS.get(status, status), row.get("meeting"),
                                     *(counts if complete else [None] * 4), row.get("cutoff_at"), row.get("receipt"),
                                     meeting, ISSUE_LABELS[issue_category(row)], row.get("ticker"), row.get("market"),
                                     row.get("cap_krw"), row.get("cap_asof"), PROPOSAL_LABELS[row.get("shareholder_proposal")]])
            for item in votes:
                decision = item["decision"]
                ballots.write_row(j, 0, [row["company"], row.get("meeting"), str(item["id"]), item.get("title")])
                ballots.write(j, 4, _VOTE.get(decision, decision),
                              against if decision == "AGAINST" else review if decision == "REVIEW" else None)
                ballots.write(j, 5, item.get("reason"), reason)
                ballots.write_row(j, 6, [item.get("proposer"), row.get("receipt"), meeting])
                j += 1
        issuers.autofilter(0, 0, len(companies), 15)
        ballots.autofilter(0, 0, max(1, j - 1), 8)
    return {"name": f"의결권-비교-{len(companies)}개사.xlsx",
            "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "blob": base64.b64encode(buffer.getvalue()).decode("ascii")}
