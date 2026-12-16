"""Load the BOM export (CSV or Excel), whatever its column names are."""
from collections import defaultdict
from pathlib import Path

import pandas as pd

from .columns import FIELDS, find_header_row, missing_required, suggest
from .models import PartLine
from .normalize import clean_rev, to_qty

# Key used when the BOM has no drawing number column: every row belongs to
# the one drawing checked with it.
ANY_DRAWING = "*"


def load_table(path) -> pd.DataFrame:
    """Read the sheet, find the header row, drop empty rows and columns."""
    suffix = Path(path).suffix.lower()
    if suffix in (".xlsx", ".xls"):
        raw = pd.read_excel(path, header=None, dtype=str)
    else:
        raw = pd.read_csv(path, header=None, dtype=str, sep=None, engine="python")
    raw = raw.dropna(how="all").dropna(axis=1, how="all").reset_index(drop=True)
    if raw.empty:
        raise ValueError("The BOM file is empty")
    row = find_header_row(raw)
    headers, seen = [], {}
    for i, h in enumerate(raw.iloc[row].tolist()):
        name = str(h).strip() if isinstance(h, str) and h.strip() else f"Column {i + 1}"
        seen[name] = seen.get(name, 0) + 1
        headers.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    df = raw.iloc[row + 1:].reset_index(drop=True)
    df.columns = headers
    return df


def read_bom(path, mapping=None):
    """Returns {drawing_no: {"revision": str, "parts": [PartLine]}}.

    mapping is {field: column name}; when left out it is worked out from the file.
    Without a drawing number column all rows go under ANY_DRAWING."""
    df = load_table(path)
    if mapping is None:
        mapping = suggest(df)["mapping"]
    unknown = [c for c in mapping.values() if c and c not in df.columns]
    if unknown:
        raise ValueError(f"The BOM has no column named {', '.join(map(repr, unknown))}")
    missing = missing_required(mapping)
    if missing:
        names = ", ".join(FIELDS[f]["label"].lower() for f in missing)
        raise ValueError(f"Couldn't find the BOM column for: {names}. "
                         f"Columns in the file: {', '.join(map(str, df.columns))}")

    def col(field):
        c = mapping.get(field)
        return df[c].fillna("").astype(str) if c else pd.Series([""] * len(df))

    dwg, rev, part, desc, qty, total = (col(f) for f in ("drawing_no", "drawing_rev", "part_no",
                                                         "description", "qty", "total_qty"))
    per_drawing = bool(mapping.get("drawing_no"))
    out = defaultdict(lambda: {"revision": "", "parts": []})
    for i in range(len(df)):
        d = dwg[i].strip() if per_drawing else ANY_DRAWING
        p = part[i].strip()
        if not d or not p:
            continue
        try:
            q = to_qty(qty[i])
        except ValueError:
            raise ValueError(f"Row {i + 1}: quantity {qty[i]!r} for {p} is not a number")
        entry = out[d]
        if rev[i].strip():
            entry["revision"] = clean_rev(rev[i])
        try:
            t = to_qty(total[i]) if total[i].strip() else None
        except ValueError:
            t = None
        entry["parts"].append(PartLine(part_no=p, description=desc[i].strip(), qty=q,
                                       source="bom", total_qty=t))
    if not out:
        raise ValueError("No BOM rows had both a drawing number and a part number" if per_drawing
                         else "No BOM rows had a part number")
    return dict(out)
