"""Period-matched issuer guidance for a shareholder-return waterfall."""

import re

from .value_up_funding import money, years

_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_UNIT = r"(?:조|억|백만|만)\s*원"
_AMOUNT = rf"(?:(?P<low>{_NUMBER})\s*(?P<low_unit>{_UNIT})?\s*[~∼～–-]\s*)?(?P<high>{_NUMBER})\s*(?P<unit>{_UNIT})"
_TERM = r"(?:20\d{2}|FY\d{2})(?:년)?(?:\s*(?:~|∼|～|–|부터)\s*(?:20\d{2}|FY\d{2}|\d{2})년?(?:까지)?)?"
_GUIDANCE = re.compile(
    rf"(?P<term>{_TERM})\s*(?:총\s*)?주주\s*환원\s*(?:예상\s*)?"
    rf"(?P<kind>잔여\s*재원|총액|규모|재원)\s*(?:\((?P<bridge>[^()]{{1,140}})\))?"
    rf"\s*(?:[은는을를:]\s*)?(?:약\s*)?{_AMOUNT}"
)
_PRIOR = re.compile(rf"(?P<years>{_TERM})(?:에)?\s*(?:이미\s*)?(?:시행|집행|환원)한\s*(?P<used>{_NUMBER}\s*{_UNIT})\s*차감")


def disclosed_outlooks(lines, source, page=None):
    records = []
    for index, line in enumerate(lines):
        if "환원" not in line:
            continue
        text = " ".join(lines[index:index + 3])
        for match in _GUIDANCE.finditer(text):
            # Neighbouring lines may complete a broken table cell, but not start a new record.
            if match.start() >= len(line):
                break
            tail = text[match.end():match.end() + 35]
            if re.match(r"\s*(?:이상|이하|초과|미만|에서|대비)", tail):
                continue
            if not re.search(r"예상|전망|계획|목표|추정", match[0] + re.split("[,.。]", tail)[0]):
                continue
            term = years(match["term"])
            high = money(match["high"] + match["unit"])
            low = money(match["low"] + (match["low_unit"] or match["unit"])) if match["low"] else high
            if not term or not low or high < low:
                continue
            prior_years, prior_amount = [], 0
            if "잔여" in match["kind"]:
                previous = _PRIOR.search(match["bridge"] or "")
                if not previous or len(term) != 1:
                    continue
                prior_years = years(previous["years"])
                if not prior_years or prior_years[-1] + 1 != term[0]:
                    continue
                prior_amount = money(previous["used"])
            records.append(dict(years=term, low=low, high=high, prior_years=prior_years,
                                prior_amount=prior_amount, source=source, page=page,
                                bridge=match["bridge"], quote=text[match.start():match.end()+len(tail)].strip()))
    return records


def confirms_policy(event, rules):
    """A fair disclosure can identify an existing policy before a periodic report cites it."""
    for record in event.get("outlooks", []):
        if not record["prior_years"]:
            continue
        rate = re.search(r"(?:FCF|잉여\s*현금\s*흐름|Free Cash Flow)\s*(?:의)?\s*(\d+(?:\.\d+)?)\s*%", record.get("bridge") or "", re.I)
        if rate and any(
            rule["component"] == "전체" and rule.get("field") == "fcf_krw"
            and rule.get("rate") == rate[1] and not rule.get("rate_high")
            and rule["years"] == record["prior_years"] + record["years"]
            for rule in rules
        ):
            return True
    return False


def policy_outlook(policy, events, end):
    if policy["component"] != "전체" or not policy["years"]:
        return None
    latest = {}
    bridges = {}
    for event in sorted(events, key=lambda e: (e["date"], e.get("id", ""))):
        if event["stage"] in ("관련성 확인 필요", "형식 재공시", "발표 예고") or event["date"].replace("-", "") > end:
            continue
        for record in event.get("outlooks", []):
            term = tuple(record["years"])
            item = dict(record, date=event["date"])
            latest[term] = item
            if record["prior_years"]:
                bridges[tuple(record["prior_years"]) + term] = item
    period = tuple(policy["years"])
    direct = latest.get(period)
    bridge = bridges.get(period)
    if bridge:
        last = latest[tuple(bridge["years"])]
        if (not last["prior_years"] or last["prior_years"] == bridge["prior_years"]) and (not direct or last["date"] > direct["date"]):
            return dict(last, years=list(period), low=last["low"] + bridge["prior_amount"], high=last["high"] + bridge["prior_amount"],
                        prior_amount=bridge["prior_amount"], prior_years=bridge["prior_years"],
                        bridge_source=bridge["source"], annual=last)
    if direct:
        return dict(direct, prior_amount=0, prior_years=[])
    return None
