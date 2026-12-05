"""Compare management's own explanations and dated beneficial-ownership disclosures."""
import asyncio
import re
from datetime import date, datetime
from decimal import Decimal

from lxml import html

from . import sec_edgar as sec
from .sec_sections import clean, find_headings, normalized, outline, source_url

CAUSE = re.compile(r"\b(?:driven by|attributable to|due (?:primarily )?to|primarily because|result(?:ed|ing) from|reflect(?:ed|ing|s)|contributed to)\b", re.I)
EXPECT = re.compile(r"\b(?:we (?:currently )?(?:expect|anticipate|plan|intend)|we will continue to|the company (?:believes|expects|anticipates|plans|intends)|will be sufficient|is expected to)\b", re.I)
BOILER = re.compile(r"forward.looking statements?|risks and uncertainties|actual results (?:could|may)|no obligation", re.I)


def md_evidence(raw, f, focus):
    lines, headings = outline(raw, f["url"])
    matches = find_headings(headings, "MD&A")
    if len(matches) != 1:
        # A foreign issuer may use a different Item title, e.g. Form 20-F Item 5.
        matches = find_headings(headings, "operating and financial review and prospects")
    if len(matches) != 1:
        return None
    h = matches[0]
    if focus:
        subs = find_headings([v for v in headings if h.start < v.start < h.end], focus)
        if len(subs) != 1:
            return None
        h = subs[0]
    result = {}
    for i in range(h.start+1, h.end):
        text = lines[i]
        if "|" in text or len(text) < 45 or BOILER.search(text):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text):
            for key, pattern in (("cause", CAUSE), ("outlook", EXPECT)):
                if len(sentence) < 45 or len(sentence) > 1500 or not pattern.search(sentence):
                    continue
                sections = [s for s in headings if h.start <= s.start <= i < s.end]
                where = sections[-1] if sections else h
                entries = result.setdefault(key, [])
                if len(entries) < 2 and not any(s == sentence for s, _ in entries):
                    entries.append((sentence, where))
    return h, result


async def management(client, filings, period, form, focus, accession):
    reports = [f for f in filings if f["form"].removesuffix("/A") in ({form} if form else {"10-Q", "10-K", "20-F"})
               and f["period"]]
    current = next((f for f in reports if (not period or f["period"] == period) and
                    (not accession or f["accession"] == accession)), None)
    if current is None:
        return "요청 기간에 사용할 정기보고서가 없습니다."
    old = [f for f in reports if f["form"].removesuffix("/A") == current["form"].removesuffix("/A") and f["period"] < current["period"]]
    prior = next((f for f in old if 350 <= (date.fromisoformat(current["period"])-date.fromisoformat(f["period"])).days <= 380), None)
    previous = prior or next(iter(old), None)
    out = ["## 경영진 설명 비교" + (f" · {focus}" if focus else "")]
    latest = {}
    for label, doc in (("이번 공시", current), ("전년 동기" if prior else "이전 공시", previous)):
        if not doc:
            out.append("비교할 이전 공시를 확인하지 못했습니다.")
            continue
        evidence = await asyncio.to_thread(md_evidence, await sec.read(client, doc["url"]), doc, focus)
        out.append(f"### {label} · 결산일 {doc['period']} · 제출일 {doc['filed']} · [{doc['form']} 원문]({doc['url']})")
        if not evidence:
            out.append("이 공시에서 요청한 경영진 분석 제목을 특정하지 못했습니다.")
            continue
        h, groups = evidence
        out.append(f"[{h.title}]({h.url})")
        for key, title in (("cause","실적 원인에 대한 회사 설명"),("outlook","회사 전망·계획")):
            for sentence, where in groups.get(key, []):
                out.append(f"- {title} · {sentence} [{where.title}]({where.url})")
            if not groups.get(key):
                out.append(f"- {title} · 선택한 범위에서 명시적인 문장을 식별하지 못했습니다.")
        latest[label] = groups
    if len(latest) == 2:
        old_groups = list(latest.values())[1]
        themes = {"수요": r"demand|consumption", "가격·제품 구성": r"pricing|product mix|average selling price",
                  "환율": r"foreign (?:currency|exchange)|exchange rates", "원가": r"costs?|expenses?",
                  "현금·조달": r"\bcash\b|liquidity|debt markets", "설비투자": r"capital expenditure|capital spending",
                  "클라우드": r"cloud", "인공지능": r"artificial intelligence|\bAI\b"}
        def mentioned(groups, pattern):
            return next(((sent, where) for vals in groups.values() for sent, where in vals
                         if re.search(pattern, sent, re.I)), None)
        observations = []
        for theme, pattern in themes.items():
            new = mentioned(latest["이번 공시"], pattern)
            old_ref = mentioned(old_groups, pattern)
            if new:
                label = "두 기간 모두 언급" if old_ref else "이번에 발췌한 설명에서 언급"
                refs = f"[이번 문단]({new[1].url})" + (f" · [이전 문단]({old_ref[1].url})" if old_ref else "")
                observations.append(f"- {theme} · {label} · {refs}")
        if observations:
            out.extend(["### 설명에서 비교할 요인", *observations])
    recent_release = next((f for f in filings if f["form"] == "8-K" and "2.02" in f["items"]
                           and f["filed"] > current["filed"] and (not period or period == f["period"])), None)
    if recent_release:
        out.append(f"이 정기보고서 이후 [{recent_release['filed']} 실적발표 공시]({recent_release['index']})가 있습니다. "
                   "위 발언은 표시된 결산일의 정기보고서에 나온 설명입니다.")
    out.append("분석 기준 · 같은 기간의 공시 수치와 위 원인 설명을 대조하고, 회사 전망은 추정치와 구별합니다."
               " 두 공시의 발언만으로 매출 인과관계나 가이던스 철회를 확정할 수 없습니다.")
    return "\n\n".join(out)


DATE = re.compile(r"\bas of\s+([A-Z][a-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}/\d{1,2}/\d{4})", re.I)
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
COUNT = re.compile(r"([\d,]+)(?:\s*\(\d+\))?")
SUPER = str.maketrans("", "", "⁰¹²³⁴⁵⁶⁷⁸⁹")
CLASS = re.compile(r"\bclass\s+([a-z])\s+(?:common|ordinary|stock|shares)", re.I)


def owner_key(name):
    return normalized(name).removeprefix("the ")


def cell_texts(row):
    pieces = [clean("".join(c.xpath(".//text()[not(ancestor::sup)]")).replace("\u200b","")).translate(SUPER)
              for c in row.xpath("./th|./td")]
    result = []
    for piece in pieces:
        if piece == "%" and result and re.fullmatch(r"\d+(?:\.\d+)?", result[-1]):
            result[-1] += "%"
        elif piece:
            result.append(piece)
    return result


def paired_classes(rows):
    # Some US proxies put Class A and Class B above two explicit Shares / %
    # pairs, followed by an entirely different total-voting-power column.
    for first, following in zip(rows[:5], rows[1:6]):
        groups = [re.fullmatch(r"Class ([A-Z])(?: Common Stock)?", cell, re.I) for cell in cell_texts(first)]
        if len(groups) != 2 or not all(groups):
            continue
        if [v.casefold() for v in cell_texts(following)] == ["shares","%","shares","%"]:
            return ["Class " + m[1].upper() for m in groups]
    return []


def owned_amounts(pieces, classes, equity):
    if classes:
        if len(pieces) != 6:
            return []
        units = [(classes[0],pieces[1],pieces[2]),(classes[1],pieces[3],pieces[4])]
    else:
        pct = [i for i,s in enumerate(pieces) if PERCENT.fullmatch(s) or s == "*"]
        if len(pct) != 1 or pct[0] < 2:
            return []
        i = pct[0]
        units = [(equity,pieces[i-1],pieces[i])]
    amounts = []
    for kind, raw, fraction in units:
        n = COUNT.fullmatch(raw)
        if classes and re.fullmatch(r"\d+(?:\.\d+)?", fraction):
            fraction += "%"
        if n and (fraction == "*" or PERCENT.fullmatch(fraction) and Decimal(fraction[:-1]) <= 100):
            amounts.append((kind,int(n[1].replace(",","")),fraction))
    return amounts


def ownership_rows(raw, f):
    doc = html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8", no_network=True))
    rows = {}
    for table in doc.xpath("//table[not(ancestor::table)]"):
        tr = table.xpath(".//tr")
        header = clean(" ".join(clean(r.text_content()) for r in tr[:3])).lower()
        if "beneficial" not in header or not any(word in header for word in ("percent", "%")):
            continue
        before = table.xpath("preceding::p[not(ancestor::table)][position()<=15] | preceding::div[not(ancestor::table or .//p or .//div or .//table)][position()<=15]")
        context = [clean(el.text_content().replace("\u200b","")) for el in before if clean(el.text_content())]
        nearby = " ".join(context[-5:] + [header])
        if not re.search(r"common\s*stock|ordinary shares", nearby, re.I):
            continue
        classes = set(CLASS.findall(header))
        pairs = paired_classes(tr)
        if not pairs and (len(classes) > 1 or "total voting power" in header or len(re.findall(r"percent(?:age)? of (?:class|common)", header)) > 1):
            continue
        equity = ("Class " + next(iter(classes)).upper() if classes else "보통주")
        day = ""
        introductions = [v for v in reversed(context) if re.search(
            r"(?:following|this) table|table (?:below|shows|sets forth)|^as of .{0,35}, (?:this table|directors owned|shareholders owned)", v, re.I)]
        introductions += [v for v in reversed(context) if re.search(
            r"(?:applicable )?percentage ownership is based on|shares of .{0,40} outstanding as of", v, re.I)]
        for label in [header, *introductions]:
            if len({m.casefold() for m in DATE.findall(label)}) > 1:
                break  # different holder-specific dates cannot label the whole table
            if m := DATE.search(label):
                for fmt in ("%m/%d/%Y", "%B %d, %Y"):
                    try:
                        day = datetime.strptime(clean(m[1]).title(),fmt).date().isoformat()
                        break
                    except ValueError:
                        pass
                if day:
                    break
        if not day:
            continue
        heading = next((e for e in reversed(before) if len(clean(e.text_content())) < 120 and
                        re.search(r"(?:security|stock) ownership|principal shareholders|beneficial owners", e.text_content(), re.I)), None)
        link = source_url(heading, f["url"], clean(heading.text_content())) if heading is not None else f["url"]
        notes = []
        for el in table.xpath("following::tr[position()<=35] | following::p[not(.//p)][position()<=55] | following::div[not(.//p or .//div or .//table)][position()<=55]"):
            t = clean(el.text_content())
            if len(t) <= 1600 and re.search(r"Schedule 13[GD]", t, re.I):
                notes.append(t)
        for r in tr:
            pieces = cell_texts(r)
            amounts = owned_amounts(pieces, pairs, equity)
            if not amounts:
                continue
            name = re.split(r"\s+\d+\s+(?=[A-Za-z])", pieces[0], maxsplit=1)[0].strip()
            name = re.sub(r"\s*\(\d+\)$", "", name).strip()
            if not name or len(name) > 180:
                continue
            named = next((t for t in notes if owner_key(name) in normalized(t)), "")
            eq_note = re.search(r"(?:as of|at)\s+([A-Z][a-z]+ \d{1,2}, \d{4})", named, re.I)
            doc_note = re.search(r"filed(?:\s+with (?:the )?(?:SEC|Commission))?\s+(?:on\s+)?([A-Z][a-z]+ \d{1,2}, \d{4})", named, re.I)
            note = "원보고 보유일 " + eq_note[1] if eq_note else ("원보고 제출일 " + doc_note[1] if doc_note else "")
            for kind, shares, percent in amounts:
                key = owner_key(name), kind
                value = (name, shares, percent, day, link, note)
                if key not in rows:
                    rows[key] = value
                elif rows[key] and rows[key][1:4] != value[1:4]:
                    rows[key] = None
    return {k:v for k,v in rows.items() if v}


async def ownership(client, filings, holder, accession="", period=""):
    proxies = [f for f in filings if f["form"] == "DEF 14A"]
    if accession:
        active = next((i for i,f in enumerate(proxies) if f["accession"] == accession), None)
        proxies = proxies[active:] if active is not None else []
    out = ["## 보통주 실질 보유 현황 · 회사 위임장 공시"]
    snapshots = []
    same_meeting = set()
    for f in proxies[:5]:
        if f["period"] and f["period"] in same_meeting:
            continue
        vals = await asyncio.to_thread(ownership_rows, await sec.read(client, f["url"]), f)
        if period and vals and all(v[3] > period for v in vals.values()):
            continue
        if period:
            vals = {key: value for key, value in vals.items() if value[3] <= period}
        same_meeting.add(f["period"])
        snapshots.append((f,vals))
        if len(snapshots) == 2:
            break
    for index, (doc, values) in enumerate(snapshots):
        label = "최근 위임장" if index == 0 else "이전 위임장"
        status = f"판독한 지분 {len(values)}행" if values else "보유 주식수와 지분율 열 미확인"
        out.append(f"[{label} · 제출일 {doc['filed']} · {doc['accession']}]({doc['url']}) · {status}")
    if not any(values for _,values in snapshots):
        return "\n".join(out + ["지정한 범위에서 비교할 수 있는 공시 표가 없습니다."])
    new = snapshots[0][1]
    old = snapshots[1][1] if len(snapshots)>1 else {}
    out += ["| 주주 · 종류 | 이전 표 기준일 · 주식수 · 지분율 | 최근 표 기준일 · 주식수 · 지분율 | 공시 지분율 변화 |",
            "|---|---|---|---|"]
    holder = {"블랙록":"BlackRock", "젠슨 황":"Huang", "팀 쿡":"Tim Cook", "팀쿡":"Tim Cook",
              "사티아 나델라":"Nadella", "뱅가드":"Vanguard"}.get(holder.strip(),holder)
    match = owner_key(holder)
    def cell(row):
        return f"[{row[3]}]({row[4]}) · {row[1]:,}주 · {row[2]}" + (f" ({row[5]})" if row[5] else "") if row else "해당 표에서 미확인"
    count = 0
    for key in sorted(new.keys() | old.keys(),key=lambda k: -(new.get(k) or old[k])[1]):
        if match and match not in key[0]:
            continue
        a,b = old.get(key),new.get(key)
        change = "산출 보류"
        if a and b and a[2] != "*" and b[2] != "*" and a[3] < b[3]:
            delta = Decimal(b[2][:-1]) - Decimal(a[2][:-1])
            change = f"{delta:+f}%p" if delta else "0%p"
            if delta and a[1] == b[1]:
                change += " · 공시 주식수 동일"
        if a and b and a[3] < b[3] and a[1] != b[1]:
            change += f" · {b[1] - a[1]:+,}주"
        out.append(f"| {(b or a)[0]} · {key[1]} | {cell(a)} | {cell(b)} | {change} |")
        count += 1
    if not count:
        out.append("지정한 이름을 표에서 확인하지 못했습니다.")
    out.append("표 기준일은 위임장에 적힌 날짜입니다. 기관 보유량은 다른 날짜의 대량보유 보고를 재인용할 수 있습니다. "
               "별표는 원문 기호로 보존하며 숫자로 환산하지 않습니다. 명단에서 빠진 경우는 미확인으로 표시합니다. "
               "보유 주식수·발행 주식수·주식분할과 원보고 기준일을 함께 확인해야 실제 매매를 판단할 수 있습니다.")
    return "\n".join(out)
