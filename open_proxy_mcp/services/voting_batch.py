"""Short-lived, connection-bound handoffs for signed portfolio records. No disk writes."""
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from threading import Lock

from open_proxy_mcp.dart.client import _ctx_opendart_key
from .voting_portfolio import read_record

_TTL = 2 * 60 * 60
_BATCHES = 96
_BYTES = 12 * 1024 * 1024
_lock = Lock()


@dataclass
class Batch:
    owner: bytes
    names: tuple[str, ...]
    expires: float
    selection: tuple = ()
    title: str = ""
    records: dict[str, str] = field(default_factory=dict)
    policy: dict[str, str] = field(default_factory=dict)
    completed: set[str] = field(default_factory=set)
    widget_claim_until: float = 0
    widget_company: str = ""
    last_activity: float = field(default_factory=time.monotonic)
    prompted_count: int = -1
    prompted_evidence: int = -1
    prompted_ballots: int = -1
    drafts: dict = field(default_factory=dict)
    automatic_paused: bool = False
    rule_sets: dict[str, frozenset[str]] = field(default_factory=dict)


_batches: dict[str, Batch] = {}


def new_handle(key):
    handle = secrets.token_urlsafe(16)
    machine = os.getenv("FLY_MACHINE_ID", "")
    if re.fullmatch(r"[a-f0-9]{12,16}", machine):
        handle = machine + "." + handle
        handle += "." + hmac.digest(key.encode(), handle.encode(), "sha256").hex()[:16]
    return handle


def owner_machine(handle, key):
    if not isinstance(handle, str):
        return None
    match = re.fullmatch(r"([a-f0-9]{12,16})\.([-_a-zA-Z0-9]{22})\.([a-f0-9]{16})", handle)
    if not match:
        return None
    payload, tag = handle.rsplit(".", 1)
    expected = hmac.digest(key.encode(), payload.encode(), "sha256").hex()[:16]
    return match[1] if hmac.compare_digest(expected, tag) else None


def access(handle, names, additions=(), title="", selection=(), *, prepared=False, policy=None, include_context=False, active=False):
    """Atomically merge verified completions and return a consistent copy of the roster."""
    key = _ctx_opendart_key.get()
    if not key:
        raise ValueError("연결을 확인한 뒤 비교번호를 다시 요청하세요.")
    title = title.strip()
    if len(title) > 96:
        raise ValueError("보고서 이름을 96자 이내로 적어 주세요.")
    owner = hashlib.sha256(key.encode()).digest()
    default_selection = (0, "auto", "")
    resolved = tuple(default if value is None else value for value, default in zip(selection, default_selection))
    verified = []
    for token in additions:
        row = read_record(token)
        if row and (row.get("status") in {"done", "reported"} or prepared and row.get("status") == "ready"):
            verified.append((row, token))
    now = time.monotonic()
    with _lock:
        for old in [i for i, item in _batches.items() if item.expires <= now]:
            del _batches[old]
        named = next((i for i, item in _batches.items() if title and item.owner == owner and item.title == title), None)
        if handle == "ongoing":
            matches = [i for i, b in _batches.items() if b.owner == owner and b.names == tuple(names)
                       and b.selection == resolved and b.policy == (policy or {}) and b.title == title
                       and len(b.completed) < len(b.names)]
            handle = matches[-1] if matches else "new"
        if handle == "named":
            if not named:
                raise ValueError("이 연결에서 해당 이름의 비교 보고서를 찾을 수 없습니다.")
            handle = named
        creating = handle == "new"
        if creating:
            if named:
                raise ValueError("이 연결에 같은 이름의 비교 보고서가 있습니다. 기존 보고서를 열거나 다른 이름을 사용하세요.")
            if not names or len(_batches) >= _BATCHES:
                raise ValueError("비교 목록을 저장할 수 없습니다. 회사 목록과 페이지별 완료 기록으로 계속할 수 있습니다.")
            handle = new_handle(key)
            batch = Batch(owner, tuple(names), now + _TTL, selection=resolved, title=title, policy=dict(policy or {}))
        else:
            batch = _batches.get(handle)
        if not batch or batch.owner != owner:
            raise ValueError("이 연결에서 비교번호를 찾을 수 없습니다. 페이지별 완료 기록으로 복원하세요.")
        if selection and batch.selection and any(v is not None and v != old for v, old in zip(selection, batch.selection)):
            raise ValueError("비교번호의 조회 조건이 다릅니다. 같은 연도·주총 종류·기준시각을 사용하세요.")
        if names and tuple(names) != batch.names:
            raise ValueError("비교번호의 회사 목록이 다릅니다. 원래 순서를 사용하거나 회사 목록을 생략하세요.")
        if policy and any(batch.policy.get(k) != v for k, v in policy.items()):
            raise ValueError("같은 비교번호에서는 주주 개입 성향과 판단 방식을 바꿀 수 없습니다. 다른 설정은 새 분석으로 시작하세요.")
        updates = {}
        for row, token in verified:
            name = row["company"]
            if name not in batch.names:
                continue
            if row["status"] in {"done", "reported"} and any((row.get("settings") or {}).get(k) != v for k, v in batch.policy.items()):
                raise ValueError("완료 보고서의 판단 설정이 일괄 분석 설정과 다릅니다.")
            existing = updates.get(name) or batch.records.get(name)
            if existing:
                previous = read_record(existing)
                if previous.get("status") == "ready" and previous.get("receipt") == row.get("receipt") and previous.get("cutoff_at") == row.get("cutoff_at"):
                    updates[name] = token
                    continue
                if row.get("status") == "ready" and previous.get("status") in {"done", "reported"}:
                    continue
                if any(previous.get(k) != row.get(k) for k in ("receipt", "cutoff_at", "settings", "groups")):
                    raise ValueError("같은 회사에 서로 다른 회차 또는 권고가 있습니다. 새 비교번호로 분리하세요.")
                if previous.get("status") == "done" or row["status"] == "reported":
                    continue
            updates[name] = token
        size = sum(len(t) for item in _batches.values() for t in item.records.values())
        increase = sum(len(token) - len(batch.records.get(name, "")) for name, token in updates.items())
        if size + increase > _BYTES:
            raise ValueError("임시 비교 용량이 찼습니다. 페이지별 완료 기록으로 비교하세요.")
        if updates:
            batch.expires = now + _TTL
        batch.records.update(updates)
        batch.completed.update(row["company"] for row, _ in verified if row["company"] in updates and row["status"] in {"done", "reported"})
        for name in updates:
            if name in batch.completed:
                batch.drafts.pop(name, None)
        if active or updates:
            batch.last_activity = now
        if creating:
            _batches[handle] = batch
        result = handle, list(batch.names), list(batch.records.values())
        return (*result, dict(batch.policy), batch.selection or default_selection) if include_context else result


def rule_checkpoint(handle, previous, received):
    """Only omit exact rule variants the caller explicitly acknowledges in this batch."""
    key = _ctx_opendart_key.get()
    owner = hashlib.sha256(key.encode()).digest() if key else None
    with _lock:
        batch = _batches.get(handle)
        if not batch or batch.owner != owner or batch.expires <= time.monotonic():
            return frozenset(), ""
        known = batch.rule_sets.get(previous, frozenset())
        combined = known.union(received)
        if len(combined) > 2048:
            combined = frozenset(received)
        fingerprint = hashlib.sha256("".join(sorted(combined)).encode()).hexdigest()[:20]
        if fingerprint not in batch.rule_sets:
            if len(batch.rule_sets) >= 32:
                del batch.rule_sets[next(iter(batch.rule_sets))]
            batch.rule_sets[fingerprint] = combined
        return known, fingerprint

def stage_ballots(handle, row, ballots, settings):
    """Keep partial judgments for one exact case until the regular whole-company validation."""
    key = _ctx_opendart_key.get()
    owner = hashlib.sha256(key.encode()).digest() if key else None
    case = row.get("analysis_case") or {}
    expected = case.get("ballots") or {}
    if not expected or not isinstance(ballots, list) or not ballots:
        raise ValueError("이 회사의 공시와 표결을 먼저 받고, 작성한 표결 판단을 보내세요.")
    if any(not isinstance(b, dict) for b in ballots):
        raise ValueError("표결별 판단 입력을 확인하세요.")
    ids = [str(b.get("ballot_unit_id", "")) for b in ballots]
    if not set(ids) <= expected.keys() or len(set(ids)) != len(ids):
        raise ValueError("같은 회차의 표결 번호만 중복 없이 보내세요.")
    name = row["company"]
    with _lock:
        batch = _batches.get(handle)
        if not batch or batch.owner != owner or name not in batch.names or batch.expires <= time.monotonic():
            raise ValueError("이 연결에서 비교번호를 찾을 수 없습니다.")
        if name in batch.completed:
            raise ValueError("이 회사의 검증이 이미 끝났습니다.")
        basis = (row["receipt"], row["cutoff_at"], case["case_id"],
                 settings.get("stance") or "active", settings.get("firmness") or "decisive")
        old = batch.drafts.get(name)
        if old and old[0] != basis:
            raise ValueError("저장된 판단 초안의 회차가 다릅니다. 새 비교번호로 분리하세요.")
        merged = dict(old[1]) if old else {}
        merged.update(zip(ids, ballots))
        size = len(json.dumps(merged, ensure_ascii=False).encode())
        previous_size = old[2] if old else 0
        if size > 400000 or sum(v[2] for b in _batches.values() for v in b.drafts.values()) + size - previous_size > _BYTES:
            raise ValueError("표결 초안 보관 용량을 넘었습니다. 회사 전체 판단으로 제출하세요.")
        batch.drafts[name] = (basis, merged, size)
        now = time.monotonic()
        batch.last_activity = now
        batch.expires = now + _TTL
        return [merged[i] for i in expected if i in merged], [i for i in expected if i not in merged]


def claim_widget_company(handle, action="sample"):
    """Serialize host-model requests from multiple widgets attached to the same roster."""
    key = _ctx_opendart_key.get()
    owner = hashlib.sha256(key.encode()).digest() if key else None
    now = time.monotonic()
    with _lock:
        batch = _batches.get(handle)
        if not batch or batch.owner != owner or batch.expires <= now:
            return None
        if action == "pause":
            batch.automatic_paused = True
            return {"paused": True}
        if batch.automatic_paused:
            return None
        if action == "message":
            count = len(batch.completed)
            if count >= len(batch.names) or now - batch.last_activity < 90:
                return None
            from .voting_evidence import continuation
            company = next(n for n in batch.names if n not in batch.completed)
            point = continuation(handle, company)
            received = point["received"] if point else 0
            staged = len(batch.drafts[company][1]) if company in batch.drafts else 0
            if batch.prompted_count == count and received <= batch.prompted_evidence and staged <= batch.prompted_ballots:
                return None
            batch.prompted_count = count
            batch.prompted_evidence = received
            batch.prompted_ballots = staged
            return {"completed": count, "total": len(batch.names), **({"evidence": point} if point else {}),
                    **({"staged_ballots": staged} if staged else {})}
        if batch.widget_claim_until > now and batch.widget_company not in batch.completed:
            return None
        for offset, name in enumerate(batch.names):
            if name not in batch.completed:
                batch.widget_company = name
                batch.widget_claim_until = now + 300
                return {"company": name, "offset": offset}
        return None
