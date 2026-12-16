"""Read the title block and the parts table from a drawing PDF.

Default reader: pdfplumber, which works on PDFs that have a text layer.
It first looks for ruled tables (a boxed title block and parts list). When a
drawing has no boxed tables, or names its columns differently, it falls back
to reading words by position: it finds the parts list header (Item, Part
number, Qty and similar, matched the same way as BOM columns) and reads the
rows under it, and finds the drawing number and revision in the text.
A PDF with several sheets, each with its own drawing number and parts list
(an assembly and its sub-assemblies), is read as one drawing per sheet; see
read_sheets. When the parts list gives two quantities (per parent and per
top assembly), the second is kept as total_qty.
For scans, swap in Azure AI Document Intelligence (see read_with_azure),
which returns the same tables from an image.
"""
import os
import re
from pathlib import Path

import pdfplumber

from .columns import IGNORE, PARENT_WORDS, TOTAL_WORDS, _score, norm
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


def _phrases(words):
    """Split a run of header words into column names: at each word take the
    best-scoring phrase of 1 to 4 words, the longer one on a tie, so a tightly
    spaced "Item Part number" splits into Item | Part number."""
    out, i = [], 0
    while i < len(words):
        best = (0.0, 1, None)
        for n in (1, 2, 3, 4):
            if i + n > len(words):
                break
            kind, sc = _classify(" ".join(w["text"] for w in words[i:i + n]))
            if kind and sc >= best[0]:
                best = (sc, n, kind)
        _, n, kind = best
        out.append((kind, words[i]["x0"], " ".join(w["text"] for w in words[i:i + n])))
        i += n
    return out


def _clusters(line):
    """Group a line's words into cells: a gap wider than about two spaces starts a new cell."""
    groups = [[line[0]]]
    for prev, w in zip(line, line[1:]):
        size = max(prev["bottom"] - prev["top"], 1)
        if w["x0"] - prev["x1"] > 1.2 * size:
            groups.append([w])
        else:
            groups[-1].append(w)
    return groups


def _quantity_roles(cols):
    """With two or more quantity columns, the per-parent one stays qty and the
    next becomes total_qty (per top assembly); any others are ignored."""
    qty = [j for j, c in enumerate(cols) if c[0] == "qty"]
    if len(qty) < 2:
        return cols
    words = {j: set(norm(cols[j][2]).split()) for j in qty}
    main = (next((j for j in qty if words[j] & PARENT_WORDS), None)
            or next((j for j in qty if not words[j] & TOTAL_WORDS), None) or qty[0])
    cols = list(cols)
    total_done = False
    for j in qty:
        if j != main:
            kind = "other" if total_done else "total_qty"
            cols[j] = (kind,) + cols[j][1:]
            total_done = True
    return cols


def header_columns(line):
    """[(kind, x0, text)] for a parts-list header line, or None when it isn't one."""
    if not line:
        return None
    cols = []
    for group in _clusters(line):
        phrases = _phrases(group)
        known = [p for p in phrases if p[0]]
        if len(known) == 1:
            # one header plus loose words ("Qty / conveyor"): one column
            cols.append((known[0][0], group[0]["x0"], " ".join(w["text"] for w in group)))
        else:
            cols.extend((k or "other", x, t) for k, x, t in phrases)
    cols = _quantity_roles(cols)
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
            try:
                total = to_qty(cells["total_qty"]) if cells.get("total_qty") else None
            except ValueError:
                total = None
            parts.append(PartLine(part_no=part_no, description=cells.get("description", ""),
                                  qty=qty, item=item, source="drawing", total_qty=total))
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
        # The title often shares a line with the number block ("Pump base  P-100 REV A").
        line = CODE_THEN_REV.sub(" ", line)
        line = DWG_LABEL.sub(" ", line)
        line = REV_LABEL.sub(" ", line)
        line = re.sub(r"\bSHEET\s+\d+\s*(OF\s*\d+)?", " ", line, flags=re.I)
        line = line.replace(drawing_no, " ").strip(" /|-:\t")
        if re.search(r"[A-Za-z]{3}", line):
            title = re.sub(r"\s{2,}", " ", line)
            break
    return drawing_no.strip(), clean_rev(revision), title


def _from_words(pages, file_name: str) -> Drawing:
    text, parts = "", []
    for page in pages:              # a parts list can run on over several sheets
        text += (page.extract_text() or "") + "\n"
        parts += find_parts(page_lines(page))[0]
    if not text.strip():
        raise ValueError("this PDF has no text layer (it looks like a scan), "
                         "so it needs the OCR reader")
    drawing_no, revision, title = find_title(text, {p.key for p in parts}, file_name)
    return Drawing(drawing_no=drawing_no, title=title, revision=revision, material="",
                   parts=parts, file=file_name)


def _combine(tables_drawing, words_drawing):
    if tables_drawing is None:
        return words_drawing
    if not tables_drawing.parts:
        tables_drawing.parts = words_drawing.parts
    return tables_drawing


def _read_pages(pages, name):
    try:
        drawing = _from_tables([t for p in pages for t in p.extract_tables()], name)
        if drawing.parts:
            return drawing
    except ValueError:
        drawing = None
    return _combine(drawing, _from_words(pages, name))


def read_drawing(path: Path) -> Drawing:
    """The whole PDF as one drawing."""
    with pdfplumber.open(path) as pdf:
        return _read_pages(pdf.pages, Path(path).name)


def _sheet_numbers(text, part_keys):
    """Codes on a sheet that could be its drawing number, best first: labelled
    ones ("DRAWING NO: X", "X REV A"), then codes standing alone on a line.
    Part numbers from the sheet's own parts list are left out."""
    found = [m.group(1) for m in DWG_LABEL.finditer(text)]
    found += [m.group(1) for m in CODE_THEN_REV.finditer(text)]
    for line in text.splitlines():
        m = re.fullmatch(r"\s*(" + CODE + r")\s*", line)
        if m:
            found.append(m.group(1))
    out = []
    for code in (c.strip() for c in found):
        if code and part_key(code) not in part_keys and code not in out:
            out.append(code)
    return out


def _own_numbers(pages):
    """The drawing number each sheet states for itself, or None. A code printed
    on every sheet (a reference to the top assembly, a footer) only counts for a
    sheet that has no other number."""
    cands = []
    for page in pages:
        text = page.extract_text() or ""
        parts, _ = find_parts(page_lines(page))
        cands.append(_sheet_numbers(text, {p.key for p in parts}))
    common = set.intersection(*(set(c) for c in cands)) if len(cands) > 1 else set()
    own = []
    for c in cands:
        mine = [x for x in c if x not in common]
        own.append(mine[0] if mine else (c[0] if c else None))
    return own


def read_sheets(path: Path) -> list:
    """One drawing per sheet when the PDF holds several drawings (for example an
    assembly on sheet 1 and its sub-assemblies on the next sheets). A sheet that
    states no drawing number of its own, or the same one as the sheet before,
    continues that drawing. A PDF with one drawing gives a list of one."""
    name = Path(path).name
    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) < 2:
            return [_read_pages(pdf.pages, name)]
        numbers = _own_numbers(pdf.pages)
        if len({n for n in numbers if n}) < 2:
            return [_read_pages(pdf.pages, name)]
        groups = []
        for i, (page, number) in enumerate(zip(pdf.pages, numbers)):
            if groups and (not number or number == groups[-1][0]):
                groups[-1][1].append(page)
            else:
                groups.append((number, [page], i))
        drawings = []
        for number, pages, first in groups:
            d = _read_pages(pages, name)
            if number and d.drawing_no != number:
                # the sheet's text also names another drawing (the top assembly)
                d.drawing_no = number
                d.title = d.title.replace(number, "").strip(" /|-:")
            d.page = first
            drawings.append(d)
        return drawings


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
