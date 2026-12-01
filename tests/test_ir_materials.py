"""Exercise IR discovery and page selection through the public MCP endpoint."""
import io
import json

import httpx
import pytest
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from starlette.testclient import TestClient

from open_proxy_mcp.dart.client import LruByteCache
from open_proxy_mcp.server import build_app
from open_proxy_mcp.services import ir_materials


@pytest.mark.parametrize(("text", "expected"), [
    ("2025년도 3분기", "matched"), ("Q3 2025", "matched"), ("2025_3Q", "matched"),
    ("3Q25", "matched"), ("3Q" + chr(96) + "25 Earnings Release", "matched"), ("2\r\n025년3분기", "matched"), ("25Q2", "mismatch"), ("2025.11.07", "unverified"),
    ("2Q25 and 3Q25", "multiple_periods"),
])
def test_cover_period(text, expected):
    assert ir_materials.cover_period_check(text, 2025, 3)[0] == expected


def test_official_document_is_bound_to_issuer_and_compares_cover_on_interior_page(monkeypatch):
    data = io.BytesIO()
    with PdfPages(data) as pdf:
        for title in ("Q2 2025 results", "Sales 250"):
            figure = Figure(figsize=(4, 2))
            figure.text(.05, .5, title)
            pdf.savefig(figure)
    archive = ir_materials.ARCHIVES["028260"][1]
    file_id = "a3f07951-b39e-416e-b7f2-0bfe07b19888"
    url = f"https://www.samsungcnt.com/file/down.do?id={file_id}"
    fetched = []

    def serve(request):
        fetched.append(str(request.url))
        if str(request.url) == archive:
            html = f"""<ul><li>2025년 3분기 실적발표<small>2025-10-29</small>
                <a href="/file/down.do?id={file_id}">보고서 다운로드</a>
                <a href="https://other.invalid/file/down.do?id={file_id}">다운로드</a></li>
                <li>2025년 2분기 실적발표<a href="/file/down.do?id={'a'*36}">다운로드</a></li></ul>"""
            return httpx.Response(200, text=html)
        assert str(request.url) == url
        return httpx.Response(200, content=data.getvalue())

    class Client:
        _doc_cache = LruByteCache(1024**2, 600, "ir-test")

        async def _throttle_web(self):
            pass

    client = Client()
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    monkeypatch.setattr(ir_materials, "get_dart_client", lambda: client)
    with TestClient(build_app()) as app:
        def call(**args):
            result = app.post("/mcp?opendart=test", headers={
                "Host": "open-proxy-mcp.fly.dev", "Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "value_up",
                    "arguments": {"scope": "ir_materials", "company": "삼성물산", "year": 2025,
                                  "quarter": 3, "ir_source": "official", "format": "json", **args}}}).json()["result"]
            assert not result.get("isError")
            return result

        listing = json.loads(call()["content"][0]["text"])
        row, = listing["documents"]
        assert row["event_date"] == "2025-10-29" and row["url"] == url
        assert call(format="md")["content"][0]["text"].startswith(f"- [원본 PDF 열기]({url})")
        assert call(year=0, quarter=0, format="md")["content"][0]["text"].startswith("## [원본 PDF 열기]")
        assert fetched == [archive]
        index = call(document_id=row["document_id"], ir_read="index")
        assert [part["type"] for part in index["content"]] == ["text"]
        assert "Sales 250" in index["content"][0]["text"]
        assert json.loads(call(document_id="wrong")["content"][0]["text"])["status"] == "unavailable"
        result = call(document_id=row["document_id"], page=2)
        detail = json.loads(result["structuredContent"]["result"])
        assert detail["cover_period_check"] == "mismatch" and "Q2 2025" in detail["cover_text"]
        assert "인용하지 마세요" in result["content"][0]["text"]
        assert detail["source"] == url + "#page=2" and "Sales 250" in detail["text"]
        assert [part["type"] for part in result["content"]] == ["text"]
        assert result["content"][0]["text"].endswith(f"[원본 2쪽 열기]({url}#page=2)")
        retry = call(document_id=row["document_id"], page=2, ir_read="table_image")
        assert retry["content"][1]["type"] == "image" and fetched == [archive, url]
        assert json.loads(call(quarter=5)["content"][0]["text"])["status"] == "invalid"
    import asyncio
    asyncio.run(client._http.aclose())


@pytest.mark.parametrize("wrong", [False, True])
def test_kind_event_identity_and_unspecified_quarter(wrong):
    import asyncio

    def respond(request):
        assert b"repIsuSrtCd=A253450" in request.content
        code = "12345" if wrong else "25345"
        html = f"""<div class="info"><em>1</em></div><table class="list" summary="번호, 회사명, 일자, 제목, 첨부">
            <tbody><tr><td>1</td><td><a onclick="companysummary_open('{code}')">예시</a></td>
            <td>2025-05-13</td><td>기업설명회</td><td>
            <a href="/external/dst/irReference/34/plan.pdf" download="IR Book">자료</a>
            <a href="https://other.invalid/plan.pdf" download="other">자료</a></td></tr></tbody></table>"""
        return httpx.Response(200, content=html.encode("cp949"))

    class Client:
        _doc_cache = LruByteCache(1024**2, 600, "kind-ir-test")

        async def _throttle_kind(self):
            pass

    async def run():
        client = Client()
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client._http:
            if wrong:
                with pytest.raises(ValueError, match="일치"):
                    await ir_materials.kind_rows(client, "253450", "2025-05-01", "2025-05-31")
            else:
                rows, total = await ir_materials.kind_rows(client, "253450", "2025-05-01", "2025-05-31")
                assert total == len(rows) == 1 and rows[0]["quarter"] is None
                assert rows[0]["event_date"] == "2025-05-13"
    asyncio.run(run())


def test_ir_text_first_scan_and_detached_cells():
    from PIL import Image
    from open_proxy_mcp.services._pdf_page_worker import render_page

    pdf = io.BytesIO()
    Image.new("RGB", (100, 50), "white").save(pdf, format="PDF")
    scan = render_page(pdf.getvalue(), 1, read_mode="auto")
    assert scan["image_reason"] == "unreadable_text" and scan["image"]

    pdf = io.BytesIO()
    with PdfPages(pdf) as pages:
        figure = Figure(figsize=(4, 3))
        for i, line in enumerate(("Operating profit", "25", "70", "99", "110")):
            figure.text(.1, .85 - i * .15, line)
        pages.savefig(figure)
    broken = render_page(pdf.getvalue(), 1, read_mode="auto")
    assert broken["image_reason"] == "detached_cells" and broken["image"]


def test_read_only_ir_discovery_in_mcp():
    headers = {"Host": "open-proxy-mcp.fly.dev", "Accept": "application/json, text/event-stream"}
    with TestClient(build_app()) as app:
        def rpc(method, params):
            return app.post("/mcp?opendart=test", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params}).json()["result"]

        tools = rpc("tools/list", {})["tools"]
        tool = next(t for t in tools if t["name"] == "ir_materials")
        assert tool["annotations"]["readOnlyHint"] and "공식 IR" in tool["title"]
        assert tool["inputSchema"]["required"] == ["company"]
        result = rpc("tools/call", {"name": "ir_materials", "arguments": {"company": "삼성전자", "page": 2}})
        assert "자료를 먼저 선택" in result["content"][0]["text"]


def test_kakao_earnings_links_use_quarter_row_and_exclude_fact_sheet():
    from bs4 import BeautifulSoup
    html = """<table><tr><td>2026년도 3분기 실적발표</td><td>
        <a href="/6111.pdf">실적보고서 PT<span>다운로드</span></a>
        <a href="/6112.pdf">Fact Sheet(PDF)<span>다운로드</span></a></td></tr>
        <tr><td>2026년도 2분기 실적발표</td><td><a href="/6030.pdf">실적보고서 PT</a></td></tr></table>"""
    assert list(ir_materials.archive_entries(BeautifulSoup(html, "html.parser"), "035720")) == [
        ("/6111.pdf", "2026년도 3분기 실적발표", ""),
        ("/6030.pdf", "2026년도 2분기 실적발표", ""),
    ]
