"""Small, lossless evidence pages for hosts with per-tool response limits."""
from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
import json
import time
import zlib

_PAGE_CHARS = 10500
_MAX_BYTES = 6 * 1024 * 1024
_TTL = 1800


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _entries(path, value):
    if len(_json(value)) < 2600:
        yield {"field": path, "value": value}
    elif isinstance(value, (dict, list)):
        pairs = value.items() if isinstance(value, dict) else enumerate(value)
        for key, child in pairs:
            yield from _entries([*path, key], child)
    else:
        for start in range(0, len(value), 1700):
            yield {"field": path, "start": start, "text": value[start:start + 1700]}


@dataclass
class Packet:
    batch: str
    company: list
    pages: list
    action: dict
    expires: float
    size: int
    topics: list
    seen: set = field(default_factory=set)


# All calls are synchronous on the serving loop. The tool checks batch ownership
# before a packet can be read. Keep original evidence only in bounded memory.
_packets = OrderedDict()


def _rule_scope(pages):
    """Keep exact rule IDs while listing ballots with the same rule set together."""
    result = []
    for page in pages:
        page = dict(page)
        grouped = {}
        for ballot, ids in page.pop("per_ballot", {}).items():
            grouped.setdefault(tuple(ids), []).append(ballot)
        if grouped:
            page["rules_by_ballot"] = [{"ballots": ballots, "rule_ids": ids} for ids, ballots in grouped.items()]
        result.append(page)
    return result


def pack(batch, payload):
    items = payload.get("page") or []
    if not items or not any((r.get("analysis_material") or {}).get("ballots_draft") for r in items):
        return None
    company = [r["company"] for r in items]
    sections = []
    for item in items:
        material = item.get("analysis_material") or {}
        identity = {k: v for k, v in item.items() if k not in {"analysis_material", "portfolio_record"}}
        sections.append(([item["company"], "meeting"], identity))
        # Read ballot identity first, then the original case facts and source excerpts.
        if "ballots_draft" in material:
            sections.append(([item["company"], "ballots_draft"], material["ballots_draft"]))
        for k, value in material.items():
            if k != "ballots_draft":
                sections.append(([item["company"], k], _rule_scope(value) if k == "applicable_rules" else value))
    sections.append((["rule_catalog"], payload.get("rule_catalog", [])))
    pages, current, length = [], [], 0
    for path, value in sections:
        for entry in _entries(path, value):
            n = len(_json(entry)) + 1
            if current and length + n > _PAGE_CHARS:
                pages.append(current)
                current, length = [], 0
            current.append(entry)
            length += n
    if current:
        pages.append(current)
    compressed = [zlib.compress(_json(p).encode()) for p in pages]
    size = sum(map(len, compressed))
    if size > _MAX_BYTES:
        return None
    action = payload.get("next_action") or {}
    digest = hashlib.sha256(_json([batch, company, action]).encode())
    for part in compressed:
        digest.update(part)
    key = digest.hexdigest()[:24]
    now = time.monotonic()
    for old in [k for k, v in _packets.items() if v.expires <= now]:
        del _packets[old]
    if key in _packets:
        return read_page(batch, key, 0)
    while _packets and (len(_packets) >= 48 or sum(p.size for p in _packets.values()) + size > _MAX_BYTES):
        _packets.popitem(last=False)
    topics = [list(dict.fromkeys(e["field"][1] if e["field"][0] != "rule_catalog" else "rule_catalog"
                                 for e in page)) for page in pages]
    _packets[key] = Packet(batch, company, compressed, action, now + _TTL, size, topics)
    return read_page(batch, key, 0)


def read_page(batch, key, index):
    packet = _packets.get(key)
    if not packet or packet.batch != batch or packet.expires <= time.monotonic():
        return {"status": "evidence_expired", "next_action": {"mode": "analyze", "batch_id": batch},
                "instruction": "같은 비교번호로 첫 미완료 회사의 자료를 다시 받으세요."}
    total = len(packet.pages)
    if not 0 <= index < total:
        return {"status": "invalid_page", "pages": total,
                "next_action": {"mode": "evidence", "batch_id": batch, "work_id": key, "offset": 0}}
    packet.expires = time.monotonic() + _TTL
    _packets.move_to_end(key)
    packet.seen.add(index)
    first_unread = next((i for i in range(total) if i not in packet.seen), None)
    submit = dict(packet.action)
    if any(i not in packet.seen and "rule_catalog" in topics for i, topics in enumerate(packet.topics)):
        submit.pop("read_rules", None)
    return {"status": "evidence_ready", "companies_in_packet": packet.company, "page_number": index + 1, "pages": total,
            "work_id": key, "page_topics": packet.topics if index == 0 else packet.topics[index],
            "instruction": "쪽별 주제에서 이 표결의 원문·적용 규칙을 찾아 필요한 offset을 읽으세요. "
                           "원문과 규칙을 대조한 안건부터 보관 양식에 담아 제출하세요. 근거가 부족한 사실은 추정하지 마세요.",
            "submit": submit, "judgment_template": {"company": packet.company[0], "partial": True, "ballots": []},
            "evidence": json.loads(zlib.decompress(packet.pages[index])),
            "next_action": submit if first_unread is None else {"tool": "proxy_advice_portfolio", "mode": "evidence",
                                                       "batch_id": batch, "work_id": key, "offset": first_unread}}


def continuation(batch, company):
    for key, packet in reversed(_packets.items()):
        if packet.batch == batch and company in packet.company and packet.expires > time.monotonic():
            unseen = next((i for i in range(len(packet.pages)) if i not in packet.seen), None)
            return {"company": company, "work_id": key, "received": len(packet.seen),
                    "pages": len(packet.pages), "offset": unseen}
    return None
