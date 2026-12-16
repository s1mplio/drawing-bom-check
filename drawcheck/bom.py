"""Load the BOM export (CSV or Excel from the business system)."""
from collections import defaultdict
from pathlib import Path

import pandas as pd

from .models import PartLine
from .normalize import clean_rev, to_qty

COLUMNS = ["drawing_no", "drawing_rev", "part_no", "description", "qty"]


def _load_table(path):
    suffix = Path(path).suffix.lower()
    if suffix in (".xlsx", ".xls"):
        return pd.read_excel(path, dtype=str)
    return pd.read_csv(path, dtype=str)


def read_bom(path):
    """Returns {drawing_no: {"revision": str, "parts": [PartLine]}}."""
    df = _load_table(path)
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"BOM is missing column(s): {', '.join(missing)}. "
                         f"Expected: {', '.join(COLUMNS)}")
    df = df.dropna(subset=["drawing_no", "part_no"]).fillna("")
    out = defaultdict(lambda: {"revision": "", "parts": []})
    for row in df.itertuples(index=False):
        entry = out[str(row.drawing_no).strip()]
        entry["revision"] = clean_rev(row.drawing_rev)
        entry["parts"].append(PartLine(part_no=str(row.part_no).strip(),
                                       description=str(row.description).strip(),
                                       qty=to_qty(row.qty), source="bom"))
    return dict(out)
