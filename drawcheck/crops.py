"""Cut the exact row out of the drawing, so the reviewer sees the evidence."""
import base64
import io

import pdfplumber

from .normalize import part_key
import re


def _png_b64(page, bbox, resolution=110):
    x0, top, x1, bottom = bbox
    pad = 3
    crop = page.crop((max(x0 - pad, 0), max(top - pad, 0),
                      min(x1 + pad, page.width), min(bottom + pad, page.height)))
    img = crop.to_image(resolution=resolution).original
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def crop_for_flag(pdf_path, page_no, flag=None):
    """Return a base64 PNG of the row that backs the flag, or None.
    page_no is the drawing's sheet in the PDF (0 for the first)."""
    if flag is None:                      # old call: crop_for_flag(pdf_path, flag)
        page_no, flag = 0, page_no
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[page_no]
        tables = page.find_tables()
        for table in tables:
            rows = table.extract()
            header = [(c or "").strip().upper() for c in rows[0]]
            is_parts = header[:2] == ["ITEM", "PART NO"]
            if flag.kind == "stale_revision" and not is_parts:
                for row, cells in zip(table.rows, rows):
                    if (cells[0] or "").strip().upper() == "REV":
                        return _png_b64(page, row.bbox)
            if is_parts and flag.part_key:
                for row, cells in zip(table.rows[1:], rows[1:]):
                    if part_key(cells[1]) == flag.part_key:
                        return _png_b64(page, row.bbox)
            if is_parts and flag.kind == "missing_on_drawing":
                return _png_b64(page, table.bbox)
        return _crop_from_words(page, flag)


def _line_bbox(words):
    return (min(w["x0"] for w in words), min(w["top"] for w in words),
            max(w["x1"] for w in words), max(w["bottom"] for w in words))


def _crop_from_words(page, flag):
    """For drawings without ruled tables: crop the text line that holds the evidence."""
    from .extract import header_columns, page_lines
    lines = page_lines(page)
    if flag.part_key:
        for line in lines:
            if any(part_key(w["text"]) == flag.part_key for w in line):
                return _png_b64(page, _line_bbox(line))
    if flag.kind == "stale_revision":
        for line in lines:
            if re.search(r"\bREV", " ".join(w["text"] for w in line), re.I):
                return _png_b64(page, _line_bbox(line))
    if flag.kind in ("missing_on_drawing", "total_mismatch"):
        for line in lines:
            if header_columns(line):
                return _png_b64(page, _line_bbox(line))
    return None
