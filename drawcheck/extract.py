"""Read the title block and the parts table from a drawing PDF.

Default reader: pdfplumber, which works on PDFs that have a text layer.
It first looks for ruled tables (a boxed title block and parts list). When a
drawing has no boxed tables, or names its columns differently, it falls back
to reading words by position: it finds the parts list header (Item, Part
number, Qty and similar, matched the same way as BOM columns) and reads the
rows under it, and finds the drawing number and revision in the text.
For scans, swap in Azure AI Document Intelligence (see read_with_azure),
which returns the same tables from an image.
"""
import os
import re
from pathlib import Path

import pdfplumber

from .columns import IGNORE, _score, norm
from .models import Drawing, PartLine
from .normalize import clean_rev, part_key, to_qty

TITLE_FIELDS = {"DRAWING NO": "drawing_no", "TITLE": "title",
                "REV": "revision", "MATERIAL": "material"}
PARTS_HEADER = ("ITEM", "PART NO", "DESCRIPTION", "QTY")


def _from_tables(tables, file_name: str) -> Drawing:
    title = {}
    parts = []
    for table in tables:
        header = tuple((c or "").strip().upper() for c in table[0])
        if header == PARTS_HEADER:
            for item, part_no, desc, qty in table[1:]:
                parts.append(PartLine(part_no=part_no.strip(), description=desc.strip(),
                                      qty=to_qty(qty), item=item.strip(), source="drawing"))
        elif len(table[0]) == 2:
            for label, value in table:
                field = TITLE_FIELDS.get((label or "").strip().upper())
                if field:
                    title[field] = (value or "").strip()
    if "drawing_no" not in title:
        raise ValueError(f"{file_name}: no title block found")
    return Drawing(drawing_no=title["drawing_no"], title=title.get("title", ""),
                   revision=clean_rev(title.get("revision", "")),
                   material=title.get("material", ""), parts=parts, file=file_name)


# ---- fallback: read words by position -------------------------------------

PART_FIELDS = ("part_no", "description", "qty")
CODE = r"[A-Z]{1,8}[-_ ]?\d{2,}[A-Z0-9\-_.]*"
DWG_LABEL = re.compile(r"\b(?:DRAWING|DWG|DRG)\.?\s*(?:NO\b|NUMBER\b|NUM\b|#)\.?\s*[:#.]?\s*"
                       r"([A-Z0-9][A-Z0-9\-_./]*[A-Z0-9])", re.I)
REV_LABEL = re.compile(r"\bREV(?:ISION)?(?:\s*[:#.]\s*|\s+)([A-Z0-9]{1,3})\b", re.I)
CODE_THEN_REV = re.compile(r"(" + CODE + r")\s*[/|,\-]?\s*REV(?:ISION)?\.?\s*[:#]?\s*([A-Z0-9]{1,3})\b", re.I)


def page_lines(page, tol=3):
    """Words grouped into text lines, top to bottom, each sorted left to right."""
    words = sorted(page.extract_words(keep_blank_chars=False, use_text_flow=False),
                   key=lambda w: (round(w["top"]), w["x0"]))
    lines = []
    for w in words:
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(l, key=lambda w: w["x0"]) for l in lines]


def _classify(text):
    """(kind, score) for a header phrase: a parts-list field, 'other' for a known
    non-part column (item, unit), or (None, 0) when it is no header word."""
    if norm(text) in IGNORE:
        return "other", 1.0
    best, field = 0.0, None
    for f in PART_FIELDS:
        sc = _score(text, f)
        if sc > best:
            best, field = sc, f
    return (field, best) if best >= 0.6 else (None, 0.0)


def header_columns(line):
    """[(kind, x0, text)] for a header line, or None when it isn't one. At each word
    it takes the best-scoring phrase of 1 to 3 words, the longer one on a tie,
    so "Item Part number" splits into Item | Part number."""
    cols, i = [], 0
    while i < len(line):
        best = (0.0, 1, None)
        for n in (1, 2, 3):
            if i + n > len(line):
                break
            kind, sc = _classify(" ".join(w["text"] for w in line[i:i + n]))
            if kind and sc >= best[0]:
                best = (sc, n, kind)
        _, n, kind = best
        text = " ".join(w["text"] for w in line[i:i + n])
        cols.append((kind or "other", line[i]["x0"], text))
        i += n
    kinds = [c[0] for c in cols]
    if "part_no" in kinds and "qty" in kinds and kinds.count("part_no") == 1:
        return cols
    return None


def _cells(line, cols):
    cells = {}
    for w in line:
        idx = 0
        for j, (_, x0, _t) in enumerate(cols):
            if w["x0"] >= x0 - 3:
                idx = j
        kind = cols[idx][0]
        key = f"{kind}{idx}" if kind == "other" else kind
        cells[key] = (cells.get(key, "") + " " + w["text"]).strip()
    return cells


def find_parts(lines):
    """Returns (parts, header_line_index) from the first parts-list header found."""
    for h, line in enumerate(lines):
        cols = header_columns(line)
        if not cols:
            continue
        item_idx = next((j for j, (k, _, t) in enumerate(cols)
                         if k == "other" and norm(t) in ("item", "item no", "pos", "position",
                                                         "find no", "balloon")), None)
        parts = []
        for row in lines[h + 1:]:
            cells = _cells(row, cols)
            part_no = cells.get("part_no", "")
            try:
                qty = to_qty(cells.get("qty", ""))
            except ValueError:
                break
            if not part_no:
                break
            item = cells.get(f"other{item_idx}", "") if item_idx is not None else ""
            parts.append(PartLine(part_no=part_no, description=cells.get("description", ""),
                                  qty=qty, item=item, source="drawing"))
        if parts:
            return parts, h
    return [], None


def find_title(text, part_keys, file_name):
    """Drawing number, revision and title from the page text."""
    drawing_no = revision = ""
    m = CODE_THEN_REV.search(text)
    if m:
        drawing_no, revision = m.group(1), m.group(2)
    m = DWG_LABEL.search(text)
    if m:
        drawing_no = m.group(1)
    if not revision:
        m = REV_LABEL.search(text)
        if m:
            revision = m.group(1)
    if not drawing_no:
        for code in re.findall(CODE, text):
            if part_key(code) not in part_keys:
                drawing_no = code
                break
    if not drawing_no:
        drawing_no = Path(file_name).stem
    title = ""
    for line in text.splitlines():
        line = line.strip()
        if (re.search(r"[A-Za-z]{3}", line) and drawing_no not in line
                and not DWG_LABEL.search(line) and not REV_LABEL.search(line)):
            title = line
            break
    return drawing_no.strip(), clean_rev(revision), title


def _from_words(pages, file_name: str) -> Drawing:
    text, parts = "", []
    for page in pages:
        text += (page.extract_text() or "") + "\n"
        if not parts:
            parts, _ = find_parts(page_lines(page))
    if not text.strip():
        raise ValueError("this PDF has no text layer (it looks like a scan), "
                         "so it needs the OCR reader")
    drawing_no, revision, title = find_title(text, {p.key for p in parts}, file_name)
    return Drawing(drawing_no=drawing_no, title=title, revision=revision, material="",
                   parts=parts, file=file_name)


def read_drawing(path: Path) -> Drawing:
    name = Path(path).name
    with pdfplumber.open(path) as pdf:
        tables = []
        for page in pdf.pages:
            tables.extend(page.extract_tables())
        try:
            drawing = _from_tables(tables, name)
            if drawing.parts:
                return drawing
        except ValueError:
            drawing = None
        fallback = _from_words(pdf.pages, name)
    if drawing is None:
        return fallback
    drawing.parts = fallback.parts
    return drawing


def read_with_azure(path: Path) -> Drawing:
    """Same output, read by Azure AI Document Intelligence (layout model).

    Needs: pip install azure-ai-documentintelligence, and the env vars
    AZURE_DI_ENDPOINT and AZURE_DI_KEY. Not used by the offline demo.
    """
    from azure.ai.documentintelligence import DocumentIntelligenceClient
    from azure.core.credentials import AzureKeyCredential

    client = DocumentIntelligenceClient(os.environ["AZURE_DI_ENDPOINT"],
                                        AzureKeyCredential(os.environ["AZURE_DI_KEY"]))
    with open(path, "rb") as f:
        result = client.begin_analyze_document("prebuilt-layout", f).result()
    tables = []
    for t in result.tables or []:
        grid = [["" for _ in range(t.column_count)] for _ in range(t.row_count)]
        for cell in t.cells:
            grid[cell.row_index][cell.column_index] = cell.content
        tables.append(grid)
    return _from_tables(tables, Path(path).name)


def read_all(folder: Path, reader=read_drawing) -> list:
    return [reader(p) for p in sorted(Path(folder).glob("*.pdf"))]
