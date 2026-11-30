"""Render one PDFium page to stdout; the MCP process owns deadlines and concurrency."""
import base64
import io
import json
import math
import re
import sys


def _image_reason(page, text):
    from pypdfium2 import raw as pdfium_raw

    # Scans sometimes carry a selectable page number or a short footer.
    chars = [char for char in text if not char.isspace()]
    if (sum(char.isalpha() for char in chars) < 3
            or sum(char == "�" or "\ue000" <= char <= "\uf8ff" for char in chars) > len(chars) * 0.15):
        return "unreadable_text"
    if len(chars) < 100 and len(text.splitlines()) <= 4:
        page_area = page.get_width() * page.get_height()
        for obj in page.get_objects(filter=[pdfium_raw.FPDF_PAGEOBJ_IMAGE], max_depth=1):
            left, bottom, right, top = obj.get_bounds()
            if (right - left) * (top - bottom) > 0.5 * page_area:
                return "image_with_caption"
    # A PDF chart/table can emit its cells as a run of detached numeric lines.
    detached = 0
    for line in text.splitlines():
        if re.fullmatch(r"[\d,.()+−%↑↓–-]+", line.strip()) and any(c.isdigit() for c in line):
            detached += 1
            if detached >= 4:
                return "detached_cells"
        else:
            detached = 0
    return ""


def _index(doc, start):
    entries = []
    for i in range(start - 1, min(len(doc), start - 1 + 32)):
        page = doc[i]
        layer = page.get_textpage()
        lines = layer.get_text_bounded().splitlines()
        entries.append({"page": i + 1, "preview": " · ".join(
            line.strip() for line in lines if any(c.isalpha() for c in line))[:160]})
        layer.close()
        page.close()
    return entries


def render_page(raw, page_number, *, include_cover=False, read_mode="image"):
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(raw) as doc:
        result = {"page_count": len(doc)}
        if not 1 <= page_number <= len(doc):
            return result
        if read_mode == "index":
            result["pages"] = _index(doc, page_number)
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
        if read_mode == "auto":
            reason = _image_reason(page, text)
            if not reason:
                return result
            result["image_reason"] = reason
        elif read_mode == "table_image":
            result["image_reason"] = "unclear_table"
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
    print(json.dumps(render_page(raw, int(sys.argv[1]), include_cover="--cover" in sys.argv[3:], read_mode=sys.argv[2])))
