"""Read an original PDF page chosen from a specific KIND filing's attachment list."""
import asyncio
import json
import re
import sys
from urllib.parse import urlsplit

import httpx
from mcp.types import CallToolResult, ImageContent, TextContent

from open_proxy_mcp.clock import today_kst
from open_proxy_mcp.dart.as_of import get_as_of, get_strict_as_of, publication_day
from open_proxy_mcp.dart.client import get_dart_client
from .charter_documents import MAX_DOCUMENT_BYTES
from .value_up_attachments import _kind_bytes, kind_attachments


_slots = asyncio.Semaphore(2)


async def _render(raw, page, *, include_cover=False, read_mode="image"):
    # PDFium is not thread safe. Isolate each bounded page read from the serving process.
    async with _slots:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "open_proxy_mcp.services._pdf_page_worker", str(page), read_mode,
            *(["--cover"] if include_cover else []),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            output, _ = await asyncio.wait_for(proc.communicate(raw), 12)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode:
            raise ValueError("PDF를 열지 못했습니다. 원문에서 확인하세요.")
        return json.loads(output)


async def attachment_page(receipt, page, index):
    cutoff = min(get_as_of() or "99999999", today_kst().strftime("%Y%m%d"))
    if (not re.fullmatch(r"[0-9]{14}", receipt) or not publication_day(receipt[:8])
            or receipt[:8] > cutoff or page < 1 or index < 1):
        return "KIND 접수번호 14자리와 1부터 시작하는 PDF 번호·쪽 번호를 확인하세요."
    if get_strict_as_of():
        return "KIND 첨부의 당일 공개 시각을 검증할 수 없어 과거 판단 기준시각에서는 열지 않습니다."
    client = get_dart_client()
    viewer = f"https://kind.krx.co.kr/common/disclsviewer.do?method=search&acptno={receipt}"
    try:
        records, notes = await kind_attachments(client, receipt, cutoff, 8, read=False)
    except (ValueError, httpx.HTTPError):
        return f"첨부 목록을 읽지 못했습니다. [KIND 공시]({viewer})"
    files = [{"title": r["title"], "url": r["source_url"]} for r in records
             if urlsplit(r["source_url"]).path.lower().endswith(".pdf")]
    if not 1 <= index <= len(files):
        return f"KIND 접수번호 {receipt}에서 확인된 PDF {len(files)}건. [첨부 목록]({viewer}) " + " ".join(notes)
    return await original_page(client, files[index - 1], page, viewer, notes, {
        "kind_acptno": receipt, "pdf_index": index, "attachments": files,
    })


async def original_page(client, item, page, viewer, notes, context, fetch=_kind_bytes, check_cover=None, read_mode="image"):
    """Read a file whose exact URL has already been bound to its publisher listing."""
    url = item["url"]
    try:
        cache_key = "kind-original-pdf:" + url
        raw = client._doc_cache.get(cache_key)
        if raw is None:
            raw = await fetch(client, url, limit=MAX_DOCUMENT_BYTES)
            if not raw.startswith(b"%PDF-"):
                raise ValueError("PDF 원본을 확인하지 못했습니다.")
            client._doc_cache.put(cache_key, raw, ttl_sec=600)
        rendered = await _render(raw, page, include_cover=check_cover is not None, read_mode=read_mode)
    except (ValueError, asyncio.TimeoutError, httpx.HTTPError):
        return f"첨부 PDF 쪽을 판독하지 못했습니다. [PDF 원문]({url})"
    count = rendered["page_count"]
    if not 1 <= page <= count:
        return f"이 PDF는 총 {count}쪽입니다. 1~{count}쪽 중에서 선택하세요. [PDF 원문]({url})"
    if read_mode == "index":
        entries = rendered["pages"]
        lines = [f"{item['title']} · [원본 PDF 열기]({url})"]
        for entry in entries:
            number = entry["page"]
            lines.append(f"[{number}쪽]({url}#page={number}) · " + (entry["preview"] or "텍스트 미확인"))
        last = entries[-1]["page"]
        if last < count:
            lines.append(f"다음 쪽 목록은 {last + 1}쪽부터입니다.")
        return CallToolResult(content=[TextContent(type="text", text="\n".join([*lines, *notes]))],
                              structured_content={"result": json.dumps({
                                  **context, **rendered, "source": url, "warnings": notes,
                                  "next_page": last + 1 if last < count else None}, ensure_ascii=False)})
    if check_cover:
        rendered["cover_period_check"], notice = check_cover(rendered["cover_text"])
        if notice:
            notes = [*notes, notice]
    jpg = rendered.pop("image", None)
    link = url + f"#page={page}"
    result = {**rendered, **context, "page": page, "source": link, "warnings": notes, "next_page": page + 1 if page < count else None}
    text = f"{item['title']} · {page}/{count}쪽 · [자료 출처]({viewer}) · [원본 {page}쪽 열기]({link})"
    if rendered["text"]:
        text += "\n\n" + rendered["text"]
    else:
        text += "\n\n텍스트층에서 본문을 추출할 수 없습니다. 첨부된 원본 쪽 이미지를 읽어 주세요."
    if rendered.get("image_reason"):
        text += "\n\n수치와 항목의 대응은 첨부된 원본 쪽 이미지에서 확인하세요."
    if notes:
        text += "\n" + "\n".join(notes)
    if check_cover:
        text += f"\n\n이 쪽에서 확인한 금액·단위를 답할 때 값 바로 뒤에 붙일 출처: [원본 {page}쪽 열기]({link})"
    content = [TextContent(type="text", text=text)]
    if jpg:
        content.append(ImageContent(type="image", mime_type="image/jpeg", data=jpg))
    return CallToolResult(content=content,
                          structured_content={"result": json.dumps(result, ensure_ascii=False)})
