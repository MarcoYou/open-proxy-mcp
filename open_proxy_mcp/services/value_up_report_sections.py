"""Read the dividend chapter and transaction evidence from a fixed annual/interim filing."""

from __future__ import annotations

import asyncio
import re

from open_proxy_mcp.dart.client import (
    LruByteCache,
    _require_strict_receipt,
    html_to_text,
)


# Only receipt evidence is shared. A lookup always rebuilds policy calculations and fetches forecasts.
_evidence = LruByteCache(4 * 1024 * 1024, 24 * 3600, "value_up_report")
_inflight = {}
_TITLE = re.compile(
    r"<TITLE\b[^>]*>\s*\d+\s*[.]\s*배당에\s*관한\s*사항\s*</TITLE>", re.I
)
_BURN = re.compile(r"소각\s*(?:<[^>]{1,200}>\s*)*완료")


def evidence_document(html):
    match = _TITLE.search(html)
    if not match:
        return {"text": html_to_text(html), "html": html}
    end = html.find("</SECTION-", match.end())
    if end < 0:
        end = len(html)
    chapter = html[match.start() : end]
    # Keep the complete XML for XBRL payment tables and their unit headers. Only the
    # small dividend chapter and dated cancellation references require plain text.
    text = "\n6. 배당에 관한 사항\n" + html_to_text(html[match.end() : end])
    excerpts = [
        html_to_text(html[max(0, hit.start() - 1600) : hit.end()])
        for hit in _BURN.finditer(html)
    ]
    return {
        "text": text + "\n7.\n" + "\n".join(excerpts),
        "html": html,
        "dividend_html": chapter,
    }


async def periodic_receipt(client, filing, parse):
    rc = filing["rcept_no"]
    if not hasattr(client, "read_document_xml"):
        doc = await client.get_document_cached(rc)
        return await asyncio.to_thread(parse, doc, filing) if doc else None
    _require_strict_receipt(rc, "document.xml")
    key = rc + "/" + filing["rcept_dt"]
    cached = _evidence.get(key)
    if cached is not None:
        return cached
    request = (client, key)
    task = _inflight.get(request)
    if task is None:

        def extract(html):
            return parse(evidence_document(html), filing)

        async def fetch():
            try:
                result = await client.read_document_xml(rc, extract)
                _evidence.put(key, result)
                return result
            finally:
                _inflight.pop(request, None)

        task = asyncio.create_task(fetch())
        # A timed-out caller leaves the bounded report read to finish for a refresh.
        task.add_done_callback(
            lambda done: None if done.cancelled() else done.exception()
        )
        _inflight[request] = task
    return await asyncio.shield(task)
