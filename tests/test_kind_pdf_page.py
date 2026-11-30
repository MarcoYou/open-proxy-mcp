"""Exercise the public value-up tool with a real image-only PDF behind a KIND viewer."""
import asyncio
import base64
import io
import json

import httpx
from PIL import Image

from open_proxy_mcp.dart.client import LruByteCache
from open_proxy_mcp.services import kind_pdf_page
from open_proxy_mcp.tools.value_up import register_tools


def test_read_original_pdf_pages(monkeypatch):
    receipt = "20260114000134"
    doc = "20260114000861"
    directory = f"/external/2026/01/14/000134/{doc}/"
    stream = io.BytesIO()
    Image.new("RGB", (80, 40), "red").save(
        stream, format="PDF", save_all=True, append_images=[Image.new("RGB", (80, 40), "blue")]
    )
    downloads = []

    def respond(request):
        path = request.url.path
        if request.url.params.get("method") == "search":
            return httpx.Response(200, text=f'<select id="attachedDoc"><option value="{doc}">첨부 (2026.01.14)</option></select>')
        if request.url.params.get("method") == "searchContents":
            return httpx.Response(200, text=f"setPath('','{directory}99998.htm')")
        if path.endswith(".htm"):
            return httpx.Response(200, text='<a href="plan.pdf">계획</a><a href="https://example.com/other.pdf">기타</a>')
        assert path == directory + "plan.pdf"
        downloads.append(path)
        return httpx.Response(200, content=stream.getvalue())

    class Client:
        _doc_cache = LruByteCache(1024**2, 600, "test")

        async def _throttle_kind(self):
            pass

    class Registrar:
        def tool(self):
            def register(fn):
                self.call = fn
                return fn
            return register

    app = Registrar()
    register_tools(app)
    client = Client()
    monkeypatch.setattr(kind_pdf_page, "get_dart_client", lambda: client)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client._http:
            for page in (1, 2):
                result = await app.call(scope="attachment", kind_acptno=receipt, page=page)
                meta = json.loads(result.structured_content["result"])
                assert meta["page_count"] == 2 and meta["page"] == page
                assert meta["next_page"] == (2 if page == 1 else None)
                assert meta["source"].endswith(f"plan.pdf#page={page}") and len(meta["attachments"]) == 1
                assert meta["text"] == "" and not result.meta
                jpg = Image.open(io.BytesIO(base64.b64decode(result.content[1].data)))
                red, green, blue = jpg.getpixel((100, 100))
                assert red > blue if page == 1 else blue > red
            assert "총 2쪽" in await app.call(scope="attachment", kind_acptno=receipt, page=3)
            assert len(downloads) == 1
            assert "접수번호" in await app.call(scope="attachment", kind_acptno="unknown")
    asyncio.run(run())


def test_selectable_pdf_text_is_preserved():
    from matplotlib.backends.backend_pdf import FigureCanvasPdf
    from matplotlib.figure import Figure
    from open_proxy_mcp.services._pdf_page_worker import render_page

    pdf = io.BytesIO()
    figure = Figure(figsize=(3, 2))
    figure.text(0.1, 0.5, "2030 target: 50%")
    FigureCanvasPdf(figure).print_pdf(pdf)
    result = render_page(pdf.getvalue(), 1)
    assert result["page_count"] == 1 and "2030 target: 50%" in result["text"]
    assert result["text_truncated"] is False
