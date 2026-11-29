"""Keep dated filing evidence, including figures whose role cannot be determined."""
from __future__ import annotations

import re
from bs4 import BeautifulSoup

METRICS = {
    "시설·연구개발 투자": (r"시설(?:투자)?\s*(?:및|·)\s*(?:R&D|연구개발)\s*투자", "원"),
    "순현금": (r"순현금(?!흐름)", "원"),
    "현금배당": (r"현금\s*배당(?:금)?(?!\s*(?:성향|수익률|률|율))", "원"),
    "정규배당": (r"정규\s*배당(?:금)?(?!률)", "원"),
    "추가배당": (r"(?:추가|특별)\s*배당(?:금)?(?!률)", "원"),
    "주주환원 재원": (r"(?:주주\s*)?환원\s*(?:잔여\s*)?재원", "원"),
    "잉여현금흐름 환원 비율": (r"(?:잉여\s*현금\s*흐름|Free\s+Cash\s+Flow|(?<![A-Z])FCF)\s*의?\s*(?=[\d.]+\s*%\s*(?:이상|이내)?\s*[를을]?\s*(?:주주\s*)?환원)", "%"),
    "잉여현금흐름": (r"(?:잉여\s*현금\s*흐름|Free\s+Cash\s+Flow|(?<![A-Z])FCF)(?![A-Z]|\s*(?:수익률|전환율|마진))", "원"),
    "영업현금흐름": (r"영업(?:활동)?\s*현금\s*흐름", "원"),
    "부채비율": (r"부채\s*비율", "%"),
    "순차입금": (r"순차입금(?!\s*(?:비율|의존도|/))", "원"),
    "영업이익": (r"영업\s*이익(?!\s*(?:성장률|증가율|률|율))", "원"),
    "당기순이익": (r"당기\s*순이익(?!\s*(?:성장률|증가율|률|율))", "원"),
    "시설투자": (r"시설\s*투자(?:액)?(?!\s*[율률])|설비\s*투자(?:액)?(?!\s*[율률])|(?<![A-Z])CAPEX(?![A-Z])", "원"),
    "연구개발비": (r"연구개발(?:비용|비|투자액)(?![가-힣]*(?:률|율))", "원"),
    "주주환원 규모": (r"주주환원(?:\s*규모|(?=\s*(?:추진|목표|[0-9])))", "원"),
    "자사주 매입·소각": (r"(?:자기주식|자사주)\s*(?:매입|취득)\s*(?:[·ㆍ/]|및)\s*소각", "금액·주식"),
    "ROE와 자기자본비용 차이": (r"ROE\s*(?:를\s*|[-–−]\s*)?COE\s*(?:spread|스프레드)", "%"),
    "ROE": (r"ROE|자기자본\s*이익률", "%"),
    "CET1 비율": (r"CET1(?:\s*비율)?|보통주자본\s*비율", "%"),
    "총주주수익률": (r"TSR|총주주\s*수익률", "%"),
    "매출 성장률": (r"매출(?:액)?\s*(?:성장률|CAGR)", "%"),
    "매출액": (r"매출액|장기\s*매출", "원"),
    "PER": (r"(?<![a-z])PER(?![a-z])|주가\s*수익\s*비율", "배"),
    "ROIC": (r"ROIC|투하자본\s*이익률", "%"),
    "PBR": (r"PBR|주가\s*순자산\s*비율", "배"),
    "배당성향": (r"(?:현금\s*)?배당\s*성향", "%"),
    "주주환원율": (r"(?:총\s*)?주주\s*환원[율률]", "%"),
    "주당배당금": (r"DPS|주당\s*(?:(?:최소|현금)\s*)?배당금", "원"),
    "배당수익률": (r"배당\s*수익률|시가\s*배당[율률]", "%"),
    "영업이익률": (r"영업\s*이익률", "%"),
    "자사주 매입": (r"(?:자기주식|자사주)\s*(?:매입|취득)", "금액·주식"),
    "자사주 소각": (r"(?:자기주식|자사주)\s*(?:전량\s*)?(?:즉시\s*)?소각", "금액·주식"),
}
# Company-specific labels can be quantitative even when outside the core groups.
_METRIC_GROUPS = {
    "주주환원": r"배당|주주환원|총주주수익률|자사주|자기주식",
    "실적": r"매출|영업이익|순이익|ROE|ROIC|ROA|EBITDA|마진",
    "환원재원": r"잉여현금흐름|영업현금흐름|영업활동현금흐름|FCF|환원.*재원|배당가능이익",
    "자본구조": r"CET1|자본비율|부채비율|순차입금|순현금|레버리지|자기자본비율",
    "투자": r"시설투자|설비투자|연구개발|CAPEX|투자액|투자금액",
}
METRIC_GROUP_ORDER = (*_METRIC_GROUPS, "기타 정량지표")


def metric_group(name):
    label = re.sub(r"\s+", "", name)
    # The pool available for distributions and the distributions themselves differ.
    if re.search(_METRIC_GROUPS["환원재원"], label, re.I):
        return "환원재원"
    return next((group for group, pattern in _METRIC_GROUPS.items()
                 if re.search(pattern, label, re.I)), "기타 정량지표")


_NAMES = list(METRICS)
_METRIC = re.compile("|".join(f"(?P<m{i}>{pattern})" for i, (pattern, _) in enumerate(METRICS.values())), re.I)
_NUMBER = r"[+−-]?\d[\d,]*(?:\.\d+)?"
_UNIT = r"(?:%p|%|배|(?:조|억|만|천)?원|(?:만|천)?주|tCO[₂2]e|MWh|GWh|톤|건|명|회|개)"
_VALUE = re.compile(rf"(?<![\d.]){_NUMBER}(?:\s*{_UNIT}?\s*[~∼～–]\s*{_NUMBER})?\s*{_UNIT}", re.I)
_COMPARISON = r"(?:이상|이하|초과|미만|수준|내외)"
_YEAR = r"(?:20\d{2}|['‘’]\d{2})"
_MONTH_DAY = r"(?:\s*\d{1,2}월(?:\s*\d{1,2}일)?|[-./]\d{1,2}(?:[-./]\d{1,2})?(?!\d))"
_SUBPERIOD = rf"(?:{_MONTH_DAY}|\s*(?:제?\s*[1-4]분기|상반기|하반기))?"
_YEAR_PART = rf"(?:년\s*사업연도|사업연도|년도|년)?{_SUBPERIOD}"
_PERIOD = re.compile(
    rf"(?<!\d)(?:(?:FY\s*)?{_YEAR}|FY\s*\d{{2}})(?![\d,]|\s*{_UNIT}(?![가-힣A-Za-z]))\s*{_YEAR_PART}"
    rf"(?:\s*(?:[~∼～–-]|부터)\s*(?:FY\s*)?(?:{_YEAR}|\d{{2}}(?=년))\s*{_YEAR_PART})?"
    r"(?:\s*(?:말|평균|누적))?(?:\s*(?:까지|이내))?"
    r"|(?:향후|앞으로)\s*\d+\s*(?:개년|년|개월)(?:\s*(?:이내|내|간))?"
    r"|(?:내년|올해|금년)(?:\s*(?:상반기|하반기|[1-4]분기|말))?(?:\s*까지)?|중장기|연간"
)
_BASIS = re.compile(r"연결|별도|보통주|우선주|지배주주(?:소유주)?지분|조정|누적|연평균|(?:\d+\s*(?:개년|년)|기간)\s*평균")
_LABEL_UNIT = re.compile(rf"(.+?)\s*[(（]({_UNIT})[)）]", re.I)
_CUSTOM_LABEL = re.compile(r"[가-힣A-Za-z][가-힣A-Za-z0-9 ·/()-]{0,38}")

_TARGET = re.compile(r"목표|방침|계획|예정|추진|최소|목표치")
_ACTUAL = re.compile(r"\(이행\)|실적|이행결과|실제|기록|시현|완료|달성했|달성하였|달성함|집행액")
_OUTLOOK = re.compile(r"전망|예측|추정|예상")
_SCHEDULE = re.compile(r"공시\s*예정일|(?:공시|발표|검토|점검|업데이트|공개).{0,18}(?:주기|예정|매년|분기별|반기별)|(?:매년|매분기|매반기|분기별|반기별|연\s*\d+회|\d+년\s*주기).{0,30}(?:공시|발표|검토|점검|업데이트|공개)")


def body_lines(html: str, text: str) -> list[str]:
    if html:
        soup = BeautifulSoup(html, "html.parser")
        for node in soup(["head", "script", "style"]):
            node.decompose()
        for node in soup.find_all("br"):
            node.replace_with("\n")
        for node in soup.find_all(["tr", "p", "div", "tu", "title"]):
            node.append("\n")
        for node in soup.find_all(["td", "th", "te"]):
            node.append(" ")
        text = soup.get_text() or text
    return [clean for line in re.split(r"[\r\n]+|(?<=[다음])\.\s+|\s+[□■▶]\s*", text)
            if (clean := " ".join(line.split()))]


_QUALITATIVE_SUBJECT = re.compile(
    r"이사회|지배구조|거버넌스|투명성|주주|투자자|소통|기업설명회|자본배분|포트폴리오|"
    r"사업구조|사업\s*구조|신사업|신성장|경쟁력|사업재편|M&A|인수합병|지속가능|탄소|안전|ESG|독립성", re.I)
_QUALITATIVE_ACTION = re.compile(r"개선|강화|정비|공개|확대|도입|개편|추진|확보|전환|설치|개최|신설|완료|시행|수립")


def qualitative_notes(lines, source, page=None):
    """Keep the company's words and evidence location, without assigning completion."""
    return [{"quote": line[:500], "source": source, "page": page} for line in dict.fromkeys(lines)
            if _QUALITATIVE_SUBJECT.search(line) and _QUALITATIVE_ACTION.search(line)
            and not _VALUE.search(line) and not _SCHEDULE.search(line)]


def schedule_notes(lines: list[str]) -> list[str]:
    notes = []
    for i, line in enumerate(lines):
        if _SCHEDULE.search(line):
            if re.search(r"공시\s*예정일\s*[:：]?\s*$", line) and i + 1 < len(lines):
                line += " " + lines[i + 1]
            notes.append(line[:400])
    return list(dict.fromkeys(notes))[:10]


def _role(text: str) -> str:
    if _OUTLOOK.search(text):
        return "전망"
    if _ACTUAL.search(text) and not _TARGET.search(text):
        return "공시 실적"
    if _TARGET.search(text) and not _ACTUAL.search(text):
        return "목표"
    return "원문 확인"


def _periods(text, role):
    periods = []
    for match in _PERIOD.finditer(text):
        following = text[match.end():].lstrip()
        if re.match(r"(?:에\s*)?(?:공시|발표|수립)(?:한|된|일|에서)", following):
            continue
        if role == "목표" and re.match(r"(?:도?\s*)?(?:대비|기준)", following):
            continue
        periods.append(match[0].strip())
    return list(dict.fromkeys(periods))


def _custom_observation(label, text, source, page, unit=""):
    """A company's own label needs an explicit role and a single unit-bearing value."""
    if (not _CUSTOM_LABEL.fullmatch(label) or _role(label) != "원문 확인"
            or label in {"구분", "비고", "내용", "지표", "주요 내용", "기타"}):
        return None
    role = _role(text)
    periods = _periods(text, role)
    # Strip time expressions before counting values (e.g. the period's final day).
    rest = _PERIOD.sub("", text)
    values = list(_VALUE.finditer(rest))
    if role not in {"목표", "공시 실적", "전망"} or len(values) != 1 or len(periods) > 1:
        return None
    value = values[0]
    if unit and not value[0].endswith(unit):
        return None
    qualifier = re.match(rf"\s*({_COMPARISON})", rest[value.end():])
    prefix = re.search(r"(최소|최대)\s*$", rest[:value.start()])
    return {"metric": label, "role": role, "period": next(iter(periods), ""),
            "value": (prefix[1] + " " if prefix else "") + value[0] + (" " + qualifier[1] if qualifier else ""),
            "basis": " · ".join(dict.fromkeys(_BASIS.findall(label + " " + text))),
            "quote": (label + " · " + text)[:500], "source": source, "page": page}


def observations(lines: list[str], source: str, page: int | None = None) -> list[dict]:
    rows = []
    section_role = ""
    buyback_plan = ""
    return_plan = None
    for index, line in enumerate(lines):
        # A dated target bullet may repeat the percentage directly under a named metric.
        dated = re.fullmatch(r"\s*[-•]\s*(?P<period>(?:FY\s*\d{2,4}|(?:20\d{2}|['‘’]\d{2})년))"
                             r"\s+(?P<value>\d+(?:\.\d+)?%)\s*(?:Target|목표)\s*", line, re.I)
        if dated and index:
            named = re.fullmatch(r"[①-⑳\s]*(.+?)\s*[:：]\s*(\d+(?:\.\d+)?%)", lines[index-1])
            metric = _METRIC.fullmatch(named[1]) if named and named[2] == dated["value"] else None
            if metric and METRICS[_NAMES[int(metric.lastgroup[1:])]][1] == "%":
                rows.append(dict(metric=_NAMES[int(metric.lastgroup[1:])], role="목표", period=dated["period"],
                                 value=dated["value"], basis="", source=source, page=page,
                                 quote=lines[index-1]+" / "+line))
                continue
        # Sub-items only inherit the period of their immediately enclosing return plan.
        if return_plan and re.fullmatch(rf"[-•]\s*(?:현금배당|(?:자사주|자기주식)\s*(?:매입|취득)(?:\s*(?:[·ㆍ/]|및)\s*소각)?)\s*{_VALUE.pattern}(?:\s*{_COMPARISON})?", line):
            period, heading = return_plan
            for row in observations([period + " 목표 " + line.lstrip("-• ")], source, page):
                row["quote"] = heading + " / " + line
                rows.append(row)
            continue
        return_plan = None
        if re.search(r"주주환원\s*(?:추진|계획|목표)\s*$", line):
            plan_periods = _periods(line, "목표")
            if len(plan_periods) == 1:
                return_plan = plan_periods[0], line
        # Section labels can carry the role down to subsequent bullet points.
        heading = re.fullmatch(r"(?:[□■▶]|[0-9]+[.)])?\s*(목표\s*설정|이행실적|이행결과|현황 분석|향후 계획|추진 계획|실적 전망|실행계획)\s*", line)
        if heading:
            section_role = {"목표 설정": "목표", "이행실적": "공시 실적", "이행결과": "공시 실적",
                            "현황 분석": "원문 확인", "실적 전망": "전망"}.get(heading[1], "목표")
        elif re.match(r"^\d+\.\s+[^:]{1,24}$", line):
            section_role = ""
        if re.search(r"(?:자사주|자기주식)\s*(?:매입|취득)(?:\s*및\s*소각)?\s*계획", line):
            buyback_plan = line
        elif buyback_plan and re.match(r"^[-ㆍ•]?\s*(?:매입|취득)\s*규모", line):
            for row in observations(["자사주 매입 계획 · " + line], source, page):
                row["quote"] = buyback_plan + " · " + line
                rows.append(row)
            buyback_plan = ""
            continue
        elif re.match(r"^\s*[□■]|배당정책", line):
            buyback_plan = ""
        changed = re.fullmatch(r"(.+?달성)\s*[,，]\s*((?:기존\s*)?목표.+)", line)
        if changed and not (_TARGET.search(changed[1]) or _OUTLOOK.search(changed[1])):
            names = list(_METRIC.finditer(changed[1]))
            if len(names) == 1 and not _METRIC.search(changed[2]):
                label = names[0].group()
                past = observations([changed[1]], source, page)
                future = observations([label + " " + changed[2]], source, page)
                if len(past) == len(future) == 1 and past[0]["value"] and future[0]["value"]:
                    past[0]["role"] = "공시 실적"
                    future[0]["quote"] = line[:500]
                    rows.extend([past[0], future[0]])
                    continue
        # A paired goal has two denominators. A value from one basis cannot supply the other.
        pair = re.fullmatch(
            r"\s*[-•]?\s*(?P<period>(?:FY\s*)?(?:20\d{2}|['‘’]\d{2})년?(?:\s*말|까지)?)\s*"
            r"(?P<metric>(?:총)?주주\s*환원[율률]|배당성향|ROE)\s*(?:목표)?\s*[:：]?\s*"
            r"(?P<first>연결|별도|개별)(?:\s*기준)?\s*(?P<v1>\d+(?:\.\d+)?%)\s*"
            r"(?:[&·/,]|및|와|과)\s*(?P<second>연결|별도|개별)(?:\s*기준)?\s*(?P<v2>\d+(?:\.\d+)?%)"
            r"\s*(?P<role>목표|실적|달성)?[.\s]*", line)
        if pair and pair["first"] != pair["second"]:
            role = _role(line)
            if role == "원문 확인" and not (_TARGET.search(line) or _ACTUAL.search(line)):
                role = section_role or role
            for basis, value in ((pair["first"], pair["v1"]), (pair["second"], pair["v2"])):
                rows.append(dict(metric=_NAMES[int(_METRIC.fullmatch(pair["metric"]).lastgroup[1:])],
                                 role=role or "원문 확인", period=pair["period"], value=value, basis=basis,
                                 source=source, page=page, quote=line[:500]))
            continue
        # A comparison in parentheses describes the old plan, not another target period.
        quantified = re.sub(r"\([^()]*대비[^()]*\)\s*$", "", line).strip()
        if re.search(r"(?:총)?주주환원|자사주", quantified) and re.search(r"추진|계획|목표", quantified):
            terms = _periods(quantified, "목표")
            amounts = list(re.finditer(r"(?<![\d.,])\d[\d,]*(?:\.\d+)?\s*(?:조|억|백만)원", quantified))
            if len(terms) == len(amounts) == 1 and (
                re.search(r"(?:기본|총)\s*주주환원\s*"+re.escape(amounts[0][0]), quantified)
                or re.search(r"자사주.*"+re.escape(amounts[0][0])+r"\s*(?:매입|취득)[·/ㆍ]소각", quantified)
            ):
                rows.append(dict(metric="자사주 매입·소각" if "자사주" in quantified else "주주환원 규모",
                                 period=terms[0],role="목표",value=amounts[0][0],basis="누적" if "누적" in quantified else "",
                                 quote=line[:500],source=source,page=page))
                continue
        for clause in re.split(r"[;；|•]|(?<=[%배원주])\s*,\s*(?!\d)", line):
            hits = list(_METRIC.finditer(clause))
            if not hits:
                named = re.fullmatch(r"[-•\s]*(.+?)\s*[:：]\s*(.+)", clause)
                if named:
                    row = _custom_observation(named[1], named[2], source, page)
                else:
                    # An explicit period, metric name, role and amount can also form a statement.
                    period = _PERIOD.match(clause.strip())
                    body = clause.strip()[period.end():].strip() if period else ""
                    match = re.fullmatch(r"(.{2,38}?)\s+(목표(?:치)?|실적|전망)\s*[:：]?\s*(.+)", body)
                    row = None
                    if match and re.search(r"(?:[율률액금량수]|비중|강도|원단위|비용|인원)$", match[1]):
                        row = _custom_observation(match[1], period[0] + " " + match[2] + " " + match[3], source, page)
                if row:
                    row["quote"] = clause.strip()[:500]
                    rows.append(row)
                continue
            if hits and len({h.lastgroup for h in hits}) == 1:
                hits = hits[-1:]
            for index, hit in enumerate(hits):
                metric = _NAMES[int(hit.lastgroup[1:])]
                # A shared sentence with multiple metrics rarely shares all their qualifiers.
                start = 0 if len(hits) == 1 else hit.start()
                end = hits[index + 1].start() if index + 1 < len(hits) else len(clause)
                segment = clause[start:end].strip(" ,·")
                tail = clause[hit.end():end]
                values = list(_VALUE.finditer(tail))
                if not values and len(hits) == 1:
                    before = clause[:hit.start()]
                    candidates = list(_VALUE.finditer(before))
                    if len(candidates) == 1 and re.fullmatch(r"\s*(?:이상|이하|초과|미만|내외|규모)?(?:의|로)?\s*", before[candidates[0].end():]):
                        tail, values = before, candidates
                role = _role(segment)
                if role == "원문 확인" and not (_TARGET.search(segment) or _ACTUAL.search(segment)):
                    role = section_role or role
                if role == "원문 확인" and re.search(r"까지.*달성", segment) and not _ACTUAL.search(segment):
                    role = "목표"
                if role == "원문 확인" and len(values) == 1 and re.fullmatch(r"\s*(?:확보|달성)(?:함)?[.!]?\s*", tail[values[0].end():]) and not _TARGET.search(segment):
                    role = "공시 실적"
                periods = _periods(segment, role)
                value = ""
                if len(values) == 1 and values[0].start() <= 40 and len(periods) <= 1:
                    number = values[0].group().strip()
                    unit = METRICS[metric][1]
                    if number.endswith(unit) or (unit == "금액·주식" and number.endswith(("원", "주"))):
                        bound = re.match(r"\s*(이상|이하|초과|미만|수준|내외)", tail[values[0].end():])
                        bound_before = re.search(r"최소|최대|약(?=\s*$)", segment[:segment.find(number)])
                        prefix = bound_before[0] + " " if bound_before else ""
                        value = prefix + number + (" " + bound[1] if bound else "")
                if re.search(r"증감|증가율|전년\s*대비|개선폭|상승폭", segment):
                    value = ""
                if not value:
                    role = "원문 확인"
                row = {"metric": metric, "role": role, "value": value, "period": periods[0].strip() if len(periods) == 1 else "",
                       "basis": " · ".join(dict.fromkeys(_BASIS.findall(segment))),
                       "quote": segment[:500], "source": source, "page": page}
                if row not in rows:
                    rows.append(row)
    return rows

def table_observations(html: str, source: str) -> list[dict]:
    """A single-level header supplies each value's period and role. Skip merged grids."""
    rows = []
    if not html:
        return rows
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        header = []
        for tr in table.find_all("tr"):
            if tr.find_parent("table") is not table:
                continue
            cells = tr.find_all(["td", "th", "te"], recursive=False)
            if any(c.get("colspan", "1") != "1" or c.get("rowspan", "1") != "1" for c in cells):
                header = []
                continue
            fields = [c.get_text(" ", strip=True) for c in cells]
            if len(fields) < 2:
                continue
            if all(_PERIOD.search(f) and _role(f) != "원문 확인" for f in fields[1:]):
                header = fields
                continue
            if len(fields) != len(header):
                continue
            label, unit = fields[0], ""
            if labeled := _LABEL_UNIT.fullmatch(label):
                label, unit = labeled.groups()
            for col, cell in zip(header[1:], fields[1:]):
                number = cell
                if unit and (bare := re.fullmatch(rf"({_NUMBER}(?:\s*[~∼～–]\s*{_NUMBER})?)\s*({_COMPARISON})?", cell)):
                    number = bare[1] + unit + (" " + bare[2] if bare[2] else "")
                if not re.fullmatch(rf"{_VALUE.pattern}(?:\s*{_COMPARISON})?", number, re.I):
                    continue
                if _METRIC.fullmatch(label):
                    parsed = observations([col + " · " + label + " " + number], source)
                else:
                    row = _custom_observation(label, col + " " + number, source, None, unit)
                    parsed = [row] if row else []
                for row in parsed:
                    row["quote"] = " · ".join([fields[0], col, cell])
                    rows.append(row)
    return rows
