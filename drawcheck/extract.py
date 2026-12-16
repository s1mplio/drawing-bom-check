"""Read the title block and the parts table from a drawing PDF.

Default reader: pdfplumber, which works on PDFs that have a text layer.
For scans, swap in Azure AI Document Intelligence (see read_with_azure),
which returns the same tables from an image.
"""
import os
from pathlib import Path

import pdfplumber

from .models import Drawing, PartLine
from .normalize import clean_rev, to_qty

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


def read_drawing(path: Path) -> Drawing:
    with pdfplumber.open(path) as pdf:
        tables = []
        for page in pdf.pages:
            tables.extend(page.extract_tables())
    return _from_tables(tables, Path(path).name)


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
