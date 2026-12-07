"""Short-lived, key-bound delivery of prepared widget data across MCP calls."""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
from threading import Lock
import time
import zlib

from mcp.types import CallToolResult, TextContent

from open_proxy_mcp.dart.client import _ctx_opendart_key
from .voting_batch import new_handle


DISPLAY_TOOLS = {"screen_shareholder_risk", "screen_low_pbr", "us_market", "display_chart", "display_value_up", "quarterly_earnings", "compare_stock_returns", "screen_audit_reelections", "meeting_agenda", "company_money_flows", "supply_chain"}
_TTL = 600
_MAX_BYTES = 16 * 1024 * 1024
_MAX_ITEMS = 256


@dataclass(frozen=True)
class View:
    owner: bytes
    tool: str
    expires: float
    body: bytes


_views: OrderedDict[str, View] = OrderedDict()
_lock = Lock()


def _display_tool(meta):
    tracker = meta.get("opm/value-up", {}).get("data", {})
    if tracker.get("events") or tracker.get("funding") or meta.get("opm/value-up-query"):
        return "display_value_up"
    agenda = meta.get("opm/agenda", {})
    if (agenda.get("cases") or agenda.get("groups") or agenda.get("meetings") or agenda.get("companies")
            or agenda.get("publication") or meta.get("opm/chart", {}).get("svg")
            or meta.get("opm/charter", {}).get("meetings")):
        return "display_chart"
    return None


def offer_view(result):
    if not isinstance(result, CallToolResult) or result.is_error or not result.meta:
        return
    tool = _display_tool(result.meta)
    key = _ctx_opendart_key.get()
    if not tool or not key:
        return
    # Store only widget metadata, never the whole disclosure text or the API key.
    meta = {k: v for k, v in result.meta.items() if k in {"opm/chart", "opm/value-up", "opm/value-up-query", "opm/agenda", "opm/charter"}}
    body = zlib.compress(json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode(), level=1)
    if len(body) > _MAX_BYTES:
        result.content.append(TextContent(type="text", text="화면 데이터가 너무 큽니다. 조회 본문을 사용하거나 기간을 줄여 주세요."))
        return
    handle = new_handle(key)
    now = time.monotonic()
    with _lock:
        while _views and next(iter(_views.values())).expires <= now:
            _views.popitem(last=False)
        total = len(body) + sum(len(view.body) for view in _views.values())
        while _views and (len(_views) >= _MAX_ITEMS or total > _MAX_BYTES):
            total -= len(_views.popitem(last=False)[1].body)
        _views[handle] = View(hashlib.sha256(key.encode()).digest(), tool, now + _TTL, body)
    result.structured_content = {**(result.structured_content or {}), "display": {"tool": tool, "view_id": handle}}
    if tool == "display_value_up":
        hint = (f'이행 현황을 화면으로 보여줄 때는 같은 응답에서 이 회사·기간의 표시 도구를 아직 호출하지 않았다면 '
                f'display_value_up(view_id="{handle}")을 지금 호출하세요. 화면 번호는 조회 준비가 끝났다는 뜻입니다.')
    else:
        hint = f'사용자가 이 조회 자체를 요청한 경우 같은 답변에서 display_chart(view_id="{handle}")로 표시하세요. 다른 분석의 참고자료로만 조회한 경우에는 그 분석에 맞는 화면을 여세요.'
    # Keep the first JSON block machine-readable, including top-level arrays.
    if result.content and isinstance(result.content[0], TextContent) and not result.content[0].text.lstrip().startswith(("{", "[")):
        result.content[0].text = hint + "\n\n" + result.content[0].text
    else:
        result.content.append(TextContent(type="text", text=hint))


def open_view(tool, view_id):
    key = _ctx_opendart_key.get()
    with _lock:
        view = _views.get(view_id)
    owner = hashlib.sha256(key.encode()).digest() if key else None
    if not view or view.owner != owner or view.tool != tool or view.expires <= time.monotonic():
        message = "화면 번호가 만료됐거나 이 연결에서 열 수 없습니다. 원래 조회를 다시 실행하세요."
        return CallToolResult(is_error=True, content=[TextContent(type="text", text=message)],
                              meta={"opm/chartStatus": message})
    meta = json.loads(zlib.decompress(view.body))
    return CallToolResult(content=[TextContent(type="text", text="채팅 앱에 표시할 데이터를 준비했습니다.")], meta=meta)
