"""Load the BOM export (CSV from the business system)."""
from collections import defaultdict

import pandas as pd

from .models import PartLine
from .normalize import clean_rev, to_qty


def read_bom(path):
    """Returns {drawing_no: {"revision": str, "parts": [PartLine]}}."""
    df = pd.read_csv(path, dtype=str)
    out = defaultdict(lambda: {"revision": "", "parts": []})
    for row in df.itertuples(index=False):
        entry = out[row.drawing_no.strip()]
        entry["revision"] = clean_rev(row.drawing_rev)
        entry["parts"].append(PartLine(part_no=row.part_no.strip(),
                                       description=row.description.strip(),
                                       qty=to_qty(row.qty), source="bom"))
    return dict(out)
