"""Classify cited capital-return disclosures without allocating an issuer total to classes."""
import asyncio
import re

from . import sec_edgar as sec
from .sec_sections import FOOT, outline

RULES = {
    "배당 지급·선언과 주당 금액": r"(?=.*dividend)(?=.*(?:per share|cash dividends (?:on common stock )?were|paid dividends|dividends paid))",
    "우선주 배당 조건": r"(?=.*dividends?)(?=.*(?:cumulative at|preferred stock|depositary share))",
    "자사주 매입 집행": r"(?:repurchased\s+(?:approximately\s+)?[\d$]|(?:no|zero) (?:share )?repurchases|repurchases of .{1,95}(?:were|totaled) \$)",
    "매입 승인·남은 한도": r"(?=.*repurchas)(?=.*(?:authoriz|remaining availability|remained available|program to repurchase up to|additional program))",
    "종류주 의결·배당 권리": r"(?=.*(?:Class [A-Z]|preferred stock|common stock))(?=.*(?:votes? per share|one vote on each|one vote for each|no voting rights|unequal per share dividends|liquidation and dividend rights))",
}


def return_tables(lines, heads):
    """Keep period headers, units and issuer footnotes with each relevant table."""
    i = 0
    while i < len(lines):
        if "|" not in lines[i]:
            i += 1
            continue
        start = i
        while i < len(lines) and "|" in lines[i]:
            i += 1
        table = "\n".join(lines[start:i])
        parents = [h for h in heads if h.start <= start < h.end]
        if not parents:
            continue
        heading = parents[-1]
        title = heading.title
        if (re.search(r"preferred (?:stock|shares)", title, re.I)
                and re.search(r"series [A-Z]", table, re.I)
                and re.search(r"dividend|contractual rate", table, re.I)):
            label = "우선주 배당 조건"
        elif (re.search(r"repurchases?|issuer purchases", title, re.I)
              and re.search(r"class [A-Z]|shares .*?(?:purchased|repurchased)|average price paid", table, re.I)
              and re.search(r"\d", table)):
            label = "자사주 매입 집행"
        else:
            continue
        end = i
        while end < heading.end and FOOT.match(lines[end]):
            end += 1
        intro = lines[start-1] if start > heading.start + 1 else ""
        block = "\n".join(filter(None, [intro, table, *lines[i:end]]))
        if len(block) > 7000:
            block = f"{title} · 전체 표와 각주는 section으로 이 절의 원문을 조회하세요."
        yield label, block, heading.url


def classified(raw, f, voting_only=False):
    lines, heads = outline(raw, f["url"])
    found = {label: [] for label in RULES}
    for i, line in enumerate(lines):
        if len(line) < 32 or len(line) > 3500 or "|" in line or not re.search(r"dividend|repurchas|vot",line,re.I):
            continue
        # Keep the whole paragraph including unit, quarter vs YTD, dates and exceptions.
        parents = [h for h in heads if h.start <= i < h.end]
        if not parents or re.search(r"proposal|executive compensation", parents[-1].title, re.I):
            continue
        where = parents[-1]
        for label, rule in RULES.items():
            if voting_only and label != "종류주 의결·배당 권리":
                continue
            if not re.search(rule, line, re.I):
                continue
            if label.startswith("배당 지급") and re.search(r"preferred stock|depositary share",line,re.I) and not re.search(r"cash dividends on common stock",line,re.I):
                continue
            if label.startswith("우선주") and not re.search(r"\$|\d+(\.\d+)?%",line):
                continue
            if label.startswith("배당 지급") and not re.search(r"\$|\d+(?:\.\d+)?%",line):
                continue
            score = (int(any(h.rank == 3 for h in parents)), int(bool(re.search(r"class [abc]|per share|no repurchases|votes per share",line,re.I))))
            if not any(v[1] == line for v in found[label]):
                found[label].append((score,line,where.url))
    if not voting_only:
        for label, block, url in return_tables(lines, heads):
            found[label].append(((2, 1), block, url))
    for values in found.values():
        values.sort(key=lambda x:x[0], reverse=True)
    return found


async def capital_returns(client, filings, period, form, accession):
    reports = [f for f in filings if f["form"].removesuffix("/A") in {"10-K","10-Q","20-F","40-F"}]
    doc = next((f for f in reports if (not period or f["period"] == period) and
                (not form or f["form"].removesuffix("/A") == form) and
                (not accession or f["accession"] == accession)), None)
    if not doc:
        return "지정한 범위에서 환원 정책을 확인할 정기보고서가 없습니다."
    evidence = await asyncio.to_thread(classified, await sec.read(client,doc["url"]), doc)
    rights = "종류주 의결·배당 권리"
    extra = []
    concrete_votes = re.compile(r"(?:(?:one|ten|10|1) votes? per share|one vote (?:on|for) each)", re.I)
    if not any(concrete_votes.search(t) for _,t,_ in evidence[rights]):
        for forms, title in (({"10-K","20-F"},"연차보고서"), ({"DEF 14A"},"위임장")):
            prior_doc = next((f for f in filings if f["form"] in forms and f["filed"] <= doc["filed"]
                              and f["accession"] != doc["accession"]), None)
            if not prior_doc:
                continue
            prior = await asyncio.to_thread(classified, await sec.read(client,prior_doc["url"]),prior_doc,True)
            extra = [f"- {title} · {prior_doc['filed']} 제출 · {t} [원문]({u})" for _,t,u in prior[rights]
                     if concrete_votes.search(t)][:1]
            if extra:
                break
    result = [f"## 배당·자사주 매입·종류주 권리 · 결산일 {doc['period']} · 제출일 {doc['filed']} · [{doc['form']}]({doc['url']})"]
    for label, values in evidence.items():
        body = [f"- {t} [근거 문단]({u})" for _,t,u in values[:3]]
        if label == rights:
            body += extra
        result.extend([f"### {label}", *(body or ["해당 내용을 판독한 근거 문단이 없습니다."])])
    result.append("주당 배당, 종류별 총지급액, 회사 합계를 구분합니다. 승인액·잔여 한도와 당기 집행액은 별개입니다. "
                  "종류별 배분은 공시에 적힌 범위에서만 해석하고 미공개 금액은 역산하지 않습니다.")
    return "\n\n".join(result)
