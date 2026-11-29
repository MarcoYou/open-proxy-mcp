"""Short-lived, connection-bound handoffs for signed portfolio records. No disk writes."""
from dataclasses import dataclass, field
import hashlib
import hmac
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


_batches: dict[str, Batch] = {}


def owner_machine(handle, key):
    if not isinstance(handle, str):
        return None
    match = re.fullmatch(r"([a-f0-9]{12,16})\.([-_a-zA-Z0-9]{22})\.([a-f0-9]{16})", handle)
    if not match:
        return None
    payload, tag = handle.rsplit(".", 1)
    expected = hmac.digest(key.encode(), payload.encode(), "sha256").hex()[:16]
    return match[1] if hmac.compare_digest(expected, tag) else None


def access(handle, names, additions=(), title="", selection=(), *, prepared=False):
    """Atomically merge verified completions and return a consistent copy of the roster."""
    key = _ctx_opendart_key.get()
    if not key:
        raise ValueError("연결을 확인한 뒤 비교번호를 다시 요청하세요.")
    title = title.strip()
    if len(title) > 96:
        raise ValueError("보고서 이름을 96자 이내로 적어 주세요.")
    owner = hashlib.sha256(key.encode()).digest()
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
        if handle == "named":
            if not named:
                raise ValueError("이 연결에서 해당 이름의 비교 보고서를 찾을 수 없습니다.")
            handle = named
        if handle == "new":
            if named:
                raise ValueError("이 연결에 같은 이름의 비교 보고서가 있습니다. 기존 보고서를 열거나 다른 이름을 사용하세요.")
            if not names or len(_batches) >= _BATCHES:
                raise ValueError("비교 목록을 저장할 수 없습니다. 회사 목록과 페이지별 완료 기록으로 계속할 수 있습니다.")
            handle = secrets.token_urlsafe(16)
            machine = os.getenv("FLY_MACHINE_ID", "")
            if re.fullmatch(r"[a-f0-9]{12,16}", machine):
                handle = machine + "." + handle
                handle += "." + hmac.digest(key.encode(), handle.encode(), "sha256").hex()[:16]
            _batches[handle] = Batch(owner, tuple(names), now + _TTL, selection=selection, title=title)
        batch = _batches.get(handle)
        if not batch or batch.owner != owner:
            raise ValueError("이 연결에서 비교번호를 찾을 수 없습니다. 페이지별 완료 기록으로 복원하세요.")
        if selection and batch.selection and selection != batch.selection:
            raise ValueError("비교번호의 조회 조건이 다릅니다. 같은 연도·주총 종류·기준시각을 사용하세요.")
        if names and tuple(names) != batch.names:
            raise ValueError("비교번호의 회사 목록이 다릅니다. 원래 순서를 사용하거나 회사 목록을 생략하세요.")
        updates = {}
        for row, token in verified:
            name = row["company"]
            if name not in batch.names:
                continue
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
        return handle, list(batch.names), list(batch.records.values())
