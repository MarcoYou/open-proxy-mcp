"""Small, lossless evidence pages for hosts with per-tool response limits."""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import time
import zlib

_PAGE_CHARS = 5500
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


# All calls are synchronous on the serving loop. The tool checks batch ownership
# before a packet can be read. Keep original evidence only in bounded memory.
_packets = OrderedDict()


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
        sections.extend(([item["company"], k], v) for k, v in material.items() if k != "ballots_draft")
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
    _packets.pop(key, None)
    while _packets and (len(_packets) >= 48 or sum(p.size for p in _packets.values()) + size > _MAX_BYTES):
        _packets.popitem(last=False)
    _packets[key] = Packet(batch, company, compressed, action, now + _TTL, size)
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
    last = index == total - 1
    return {"companies_in_packet": packet.company, "page_number": index + 1, "pages": total,
            "instruction": ("모든 자료 쪽을 읽은 후 이 회사의 표결 판단을 제출하세요." if last else
                            "이번 회사의 원문과 규칙입니다. 남은 쪽은 같은 work_id로 offset을 올려 읽으세요. "
                            "여러 쪽을 함께 요청할 수 있습니다. 마지막 쪽에 판단 제출 양식이 있습니다."),
            "evidence": json.loads(zlib.decompress(packet.pages[index])),
            "next_action": packet.action if last else {"tool": "proxy_advice_portfolio", "mode": "evidence",
                                                       "batch_id": batch, "work_id": key, "offset": index + 1}}
