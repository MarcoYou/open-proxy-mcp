"""Render one PDFium page to stdout; the MCP process owns deadlines and concurrency."""
import base64
import io
import json
import math
import sys


def render_page(raw, page_number, *, include_cover=False):
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(raw) as doc:
        result = {"page_count": len(doc)}
        if not 1 <= page_number <= len(doc):
            return result
        page = doc[page_number - 1]
        longest = max(page.get_size())
        if not math.isfinite(longest) or longest <= 0:
            raise ValueError("Invalid PDF page size")
        text_page = page.get_textpage()
        text = text_page.get_text_bounded().strip()
        text_page.close()
        # Decorative bullets sometimes constitute the entire text layer of a slide.
        result["text"] = text[:12000] if any(c.isalnum() for c in text) else ""
        result["text_truncated"] = len(text) > 12000
        if include_cover:
            if page_number == 1:
                result["cover_text"] = result["text"][:1600]
            else:
                cover = doc[0]
                layer = cover.get_textpage()
                result["cover_text"] = layer.get_text_bounded().strip()[:1600]
                layer.close()
                cover.close()
        bitmap = page.render(scale=1800 / longest)
        img = bitmap.to_pil().convert("RGB")
        output = io.BytesIO()
        img.save(output, format="JPEG", quality=87)
        result["image"] = base64.b64encode(output.getvalue()).decode("ascii")
        bitmap.close()
        page.close()
        return result


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2, 768 * 1024**2))
    raw = sys.stdin.buffer.read(16 * 1024**2 + 1)
    if len(raw) > 16 * 1024**2:
        raise SystemExit(1)
    print(json.dumps(render_page(raw, int(sys.argv[1]), include_cover="--cover" in sys.argv[2:])))
