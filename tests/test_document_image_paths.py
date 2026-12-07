import asyncio
import io
import threading
import zipfile
from unittest.mock import AsyncMock

from open_proxy_mcp.dart.client import DartClient, html_to_text


def test_get_document_preserves_image_paths_and_renders_off_loop(monkeypatch):
    receipt = "20261207000123"
    xml = (
        '<DOCUMENT><P>그림 <IMG SRC="그림/서울-1.JpG"/> 개요</P>'
        '<P>fig.1.jpeg /도표_2.gif fig.1.jpeg</P>'
        '<P>old.png.bmp .gif diagram.PNG?rev=7 개요</P></DOCUMENT>'
    )
    expected = ["그림/서울-1.JpG", "fig.1.jpeg", "/도표_2.gif", "old.png.bmp", "diagram.PNG"]
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(receipt + "_001.xml", "<P>attachment.jpg</P>")
        z.writestr(receipt + ".xml", xml)

    client = DartClient(api_keys=["test-key"])
    fetch = AsyncMock(return_value=archive.getvalue())
    monkeypatch.setattr(client, "_request_binary", fetch)
    loop_thread = threading.get_ident()

    def render(text, images):
        assert threading.get_ident() != loop_thread
        return html_to_text(text, images=images)

    monkeypatch.setattr(client, "_html_to_text", render)
    result = asyncio.run(client.get_document(receipt))
    fetch.assert_awaited_once_with("document.xml", {"rcept_no": receipt})
    assert result == {"html": xml, "text": html_to_text(xml, images=expected), "images": expected}
