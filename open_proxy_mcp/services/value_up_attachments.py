"""Receipt-bound KIND supplements and DART originals for value-up filings."""
from __future__ import annotations

import re
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from open_proxy_mcp.dart.as_of import get_strict_as_of
from open_proxy_mcp.dart.client import _check_web_response, dart_halts_batch
from open_proxy_mcp.services import charter_documents as documents
from open_proxy_mcp.services.rcept_channel import kind_acptno_for

_KIND = "https://kind.krx.co.kr"
_VIEWER = _KIND + "/common/disclsviewer.do"


async def _kind_bytes(client, url, params=None, limit=1024 * 1024):
    await client._throttle_kind()
    async with client._http.stream("GET", url, params=params, follow_redirects=False, timeout=12) as response:
        if response.status_code >= 300:
            if response.status_code in (403, 429):
                _check_web_response(response, "value_up_attachment")
            response.raise_for_status()
        chunks, size = [], 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > limit:
                raise ValueError("attachment size limit")
            chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw.startswith(b"%PDF-"):
        import httpx
        _check_web_response(httpx.Response(200, content=raw), "value_up_attachment")
    return raw


async def _fixed_document_url(client, receipt, doc):
    locator = await _kind_bytes(client, _VIEWER, {"method": "searchContents", "docNo": doc})
    match = re.search(rb"setPath\s*\(\s*'[^']*'\s*,\s*'([^']+)'", locator)
    if not match:
        return None
    url = urljoin(_KIND, match[1].decode("ascii"))
    path = f"/external/{receipt[:4]}/{receipt[4:6]}/{receipt[6:8]}/{receipt[8:]}/{doc}/"
    return url if re.fullmatch(re.escape(_KIND + path) + r"\d+\.htm", url) else None


async def kind_body(client, receipt):
    # The viewer may open a later correction by default. Select only this receipt's fixed HTML.
    if get_strict_as_of():
        raise ValueError("KIND intraday publication time unverified")
    raw = await _kind_bytes(client, _VIEWER, {"method": "search", "acptno": receipt})
    soup = BeautifulSoup(raw, "html.parser")
    for option in soup.select("#mainDoc option[value]")[:20]:
        doc = option["value"].split("|")[0]
        if re.fullmatch(r"\d{14}", doc):
            url = await _fixed_document_url(client, receipt, doc)
            if url:
                return {"html": (await _kind_bytes(client, url)).decode("utf-8-sig"), "url": url}
    raise ValueError("KIND original not identified")


async def kind_attachments(client, receipt, cutoff, remaining, *, read=True):
    """Accept only a dated option and a PDF within that filing's fixed external directory."""
    if not re.fullmatch(r"\d{14}", receipt) or receipt[:8] > cutoff:
        return [], []
    raw = await _kind_bytes(client, _VIEWER, {"method": "search", "acptno": receipt})
    soup = BeautifulSoup(raw, "html.parser")
    options = soup.select("#attachedDoc option[value]")
    if soup.select_one("#attachedDoc") is None:
        raise ValueError("KIND attachment list unavailable")
    attachments = []
    warnings = []
    for option in options[:8]:
        doc = option.get("value", "")
        if not doc:
            continue
        label = option.get_text(" ", strip=True)
        day = re.search(r"\((\d{4})[.-](\d\d)[.-](\d\d)\)", label)
        if not re.fullmatch(r"\d{14}", doc) or not day or "".join(day.groups()) != receipt[:8]:
            warnings.append("거래소 첨부의 접수일 또는 문서번호 확인 필요")
            continue
        if remaining <= 0:
            warnings.append("거래소 첨부 판독 한도 도달")
            break
        remaining -= 1
        url = await _fixed_document_url(client, receipt, doc)
        if not url:
            warnings.append("거래소 첨부 원문 경로 확인 필요")
            continue
        path = urlsplit(url).path.rsplit("/", 1)[0] + "/"
        wrapper = BeautifulSoup(await _kind_bytes(client, url), "html.parser", from_encoding="utf-8")
        links = []
        for anchor in wrapper.select("a[href]"):
            target = urljoin(url, anchor["href"])
            parts = urlsplit(target)
            decoded = unquote(parts.path)
            if (parts.scheme == "https" and parts.netloc == "kind.krx.co.kr" and not parts.query
                    and decoded.startswith(path) and re.fullmatch(r"[^/\\\x00-\x1f]+\.pdf", decoded[len(path):], re.I)):
                target = _KIND + quote(parts.path, safe="/%-._~")
                links.append((anchor.get_text(" ", strip=True) or label, target))
        if not links:
            attachments.append({"title": label, "source_url": url, "status": "원문 확인"})
        for title, target in links[:2]:
            item = {"title": title, "source_url": target, "status": "첨부 판독 필요"}
            if read and documents.has_visual_reader():
                try:
                    raw_pdf = await _kind_bytes(client, target, limit=documents.MAX_DOCUMENT_BYTES)
                    if raw_pdf.startswith(b"%PDF-"):
                        item = await documents.read_original_pdf(client, raw_pdf, target, f"kind:{receipt}:{doc}", title)
                except Exception as exc:
                    if dart_halts_batch(exc):
                        raise
                    warnings.append("거래소 첨부 PDF 판독 실패 · 원문 링크 확인")
            item["kind_acptno"] = receipt
            attachments.append(item)
        if len(links) > 2:
            warnings.append("거래소 첨부 파일 일부만 확인")
    if len(options) > 8:
        warnings.append("거래소 첨부 일부만 확인")
    return attachments, warnings


async def kind_pdf_files(client, receipt, cutoff):
    records, notes = await kind_attachments(client, receipt, cutoff, 8, read=False)
    files = [{"title": item["title"], "url": item["source_url"]} for item in records
             if urlsplit(item["source_url"]).path.lower().endswith(".pdf")]
    return files, notes


async def filing_attachments(client, item, cutoff, budget, mentioned):
    rc = item.get("rcept_no")
    attachments, warnings = [], []
    if rc:
        listing = await documents.discover_charter_attachments(client, rc, cutoff, filing_only=True)
        if listing["status"] != "read" or listing.get("truncated"):
            warnings.append("전자공시 첨부 목록 일부 또는 전체 미확인")
        for entry in listing["attachments"]:
            if entry["status"] == "after_as_of":
                continue
            if entry["status"] != "available" or budget <= 0:
                attachments.append({**entry, "status": "첨부 판독 필요"})
                continue
            budget -= 1
            request = {key: entry[key] for key in ("type", "rcept_no", "dcm_no")}
            attachments.append(await documents.read_charter_document(client, request, cutoff, filing_only=True))
    acptno = item.get("acptno") or (kind_acptno_for(rc) if rc else None)
    if acptno and not get_strict_as_of() and (not rc or mentioned and not any(a.get("status") == "read" for a in attachments)):
        try:
            kind_items, notes = await kind_attachments(client, acptno, cutoff, budget)
            attachments.extend(kind_items)
            warnings.extend(notes)
        except Exception as exc:
            if dart_halts_batch(exc):
                raise
            warnings.append("거래소 첨부 목록 또는 원문 미확인")
    if mentioned and not attachments:
        warnings.append("본문이 안내한 첨부 원문 확인 필요")
    return attachments, warnings
