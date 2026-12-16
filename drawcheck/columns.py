"""Work out which BOM column is which, whatever the business system called it.

Step 1 (no API key needed): match header names against known synonyms, then
check the column's contents (a quantity column must hold numbers).
Step 2 (optional): if LLM_API_KEY is set, ask a language model only about the
fields still unmapped, sending the header names and a few sample rows.
The person always sees the result and can change it before the check runs.
"""
import json
import os
import re
import urllib.request

import pandas as pd

FIELDS = {
    "drawing_no": {"label": "Drawing number", "required": False},
    "drawing_rev": {"label": "Drawing revision", "required": False},
    "part_no": {"label": "Part number", "required": True},
    "description": {"label": "Description", "required": False},
    "qty": {"label": "Quantity", "required": True},
    "total_qty": {"label": "Quantity per top assembly", "required": False},
}

SYNONYMS = {
    "drawing_no": ["drawing no", "drawing number", "drawing", "drawing id", "dwg", "dwg no",
                   "dwg number", "drawing num", "assembly", "assembly no", "assembly number",
                   "assy", "assy no", "parent", "parent part", "parent item", "parent no",
                   "document no", "doc no", "document number", "top level", "fg code"],
    "drawing_rev": ["drawing rev", "dwg rev", "rev", "revision", "rev level", "revision level",
                    "rev no", "issue", "version", "drawing revision", "assembly rev"],
    "part_no": ["part no", "part number", "part num", "part", "pn", "p n", "part code",
                "item code", "item number", "component", "component no", "component number",
                "component material", "material number", "material no", "child part",
                "child item", "sku", "article no", "article number", "code"],
    "description": ["description", "desc", "part description", "item description",
                    "component description", "material description", "part name", "name",
                    "title", "text", "short text", "item text"],
    "qty": ["qty", "quantity", "qty per", "quantity per", "qty per assembly", "qty per assy",
            "qty req", "required qty", "count", "no off", "nos", "usage", "component quantity",
            "qty required", "per assy", "qty per parent", "quantity per parent", "qty parent",
            "per parent", "qty each"],
    "total_qty": ["total qty", "qty total", "total quantity", "total", "extended qty", "ext qty",
                  "extended quantity", "qty per top", "qty per top assembly", "qty per end item",
                  "rollup qty", "cumulative qty", "overall qty"],
}

# In a multi-level BOM the quantity column is the one per parent. A second
# quantity column named "Qty per <something else>" (per conveyor, per machine)
# is taken as the quantity per top assembly.
PARENT_WORDS = {"parent", "each", "assy", "assembly", "ea"}
TOTAL_WORDS = {"total", "ext", "extended", "cumulative", "rollup", "overall"}

# Words that look close but mean something else (balloon position, unit of measure).
IGNORE = {"item", "pos", "position", "find no", "find number", "uom", "unit", "units",
          "line", "line no", "level", "sr no", "s no", "sl no"}


def norm(header) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(header).lower()).strip()
    text = re.sub(r"\b(number|num)\b", "no", text)
    return re.sub(r"\s+", " ", text)


def _tokens(text):
    return set(text.split())


def _score(header, field):
    h = norm(header)
    if not h or h in IGNORE:
        return 0.0
    best = 0.0
    for syn in SYNONYMS[field]:
        s = norm(syn)
        if h == s:
            return 1.0
        st, ht = _tokens(s), _tokens(h)
        if st and st <= ht:                       # every synonym word is in the header
            best = max(best, 0.6 + 0.3 * len(st) / len(ht))
    return best


def _numeric_share(series):
    vals = [str(v) for v in series.dropna().head(50) if str(v).strip()]
    if not vals:
        return 0.0
    return sum(bool(re.fullmatch(r"\s*\d+(\.0+)?\s*\w{0,4}\s*", v)) for v in vals) / len(vals)


def _fits(field, series):
    """A content check, so 'Qty' full of text or a numeric 'Code' don't slip through."""
    if field in ("qty", "total_qty"):
        return _numeric_share(series) >= 0.8
    if field == "drawing_rev":
        vals = [str(v).strip() for v in series.dropna().head(50) if str(v).strip()]
        return all(len(v) <= 8 for v in vals)
    return True


def find_header_row(raw: pd.DataFrame, look=10) -> int:
    """Some exports put a title or date above the headers. Pick the row that
    looks most like a header row among the first few."""
    best_row, best = 0, -1.0
    for i in range(min(look, len(raw))):
        cells = [c for c in raw.iloc[i].tolist() if isinstance(c, str) and c.strip()]
        score = sum(max(_score(c, f) for f in FIELDS) for c in cells)
        if score > best:
            best_row, best = i, score
    return best_row


def rule_mapping(df: pd.DataFrame):
    """Greedy best-first match of fields to columns. Returns {field: column or None}."""
    pairs = []
    for col in df.columns:
        for field in FIELDS:
            s = _score(col, field)
            if s > 0 and _fits(field, df[col]):
                pairs.append((s, field, col))
    mapping, used = {f: None for f in FIELDS}, set()
    for s, field, col in sorted(pairs, key=lambda p: -p[0]):
        if mapping[field] is None and col not in used:
            mapping[field] = col
            used.add(col)
    # Content fallback for quantity: the one numeric column nobody claimed.
    if mapping["qty"] is None:
        numeric = [c for c in df.columns if c not in used and norm(c) not in IGNORE
                   and _numeric_share(df[c]) >= 0.9]
        if len(numeric) == 1:
            mapping["qty"] = numeric[0]
            used.add(numeric[0])
    if mapping["total_qty"] is None and mapping["qty"] is not None:
        for col in df.columns:
            words = _tokens(norm(col))
            if (col not in used and _score(col, "qty") > 0 and "per" in words
                    and not words & PARENT_WORDS and _fits("total_qty", df[col])):
                mapping["total_qty"] = col
                break
    return mapping


def _llm_complete(prompt: str) -> str:
    """Any OpenAI-compatible chat endpoint (OpenAI, Azure OpenAI, local servers)."""
    base = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    body = json.dumps({
        "model": os.environ.get("LLM_MODEL", "gpt-4o-mini"),
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {os.environ['LLM_API_KEY']}",
        "api-key": os.environ["LLM_API_KEY"],
    })
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())["choices"][0]["message"]["content"]


def llm_mapping(df, missing, taken, complete=_llm_complete):
    """Ask a model which remaining column fits each missing field. Only header
    names and 5 sample rows are sent. Answers naming a column that doesn't
    exist, or one already used, are dropped."""
    free = [c for c in df.columns if c not in taken]
    if not missing or not free:
        return {}
    sample = df[free].head(5).astype(str).to_dict(orient="records")
    prompt = (
        "You map columns of a bill of materials export to standard fields.\n"
        f"Fields to fill: {json.dumps({f: FIELDS[f]['label'] for f in missing})}\n"
        f"Available columns: {json.dumps([str(c) for c in free])}\n"
        f"Sample rows: {json.dumps(sample)[:3000]}\n"
        'Reply with JSON only, like {"qty": "Menge"}. Use null when no column fits. '
        "Use each column at most once."
    )
    try:
        answer = json.loads(complete(prompt))
    except Exception:
        return {}
    names = {str(c): c for c in free}
    out, used = {}, set()
    for field in missing:
        col = names.get(str(answer.get(field))) if isinstance(answer, dict) else None
        if col is not None and col not in used and _fits(field, df[col]):
            out[field] = col
            used.add(col)
    return out


def suggest(df: pd.DataFrame, use_llm=None):
    """Returns {"mapping": {field: col|None}, "method": {field: "name"|"content"|"ai"|None}}."""
    mapping = rule_mapping(df)
    method = {}
    for f, col in mapping.items():
        named = _score(col, f) > 0 or (f == "total_qty" and _score(col, "qty") > 0) if col else False
        method[f] = None if col is None else ("name" if named else "content")
    if use_llm is None:
        use_llm = bool(os.environ.get("LLM_API_KEY"))
    missing = [f for f, c in mapping.items() if c is None]
    if use_llm and missing:
        taken = {c for c in mapping.values() if c is not None}
        for f, col in llm_mapping(df, missing, taken).items():
            mapping[f], method[f] = col, "ai"
    return {"mapping": mapping, "method": method}


def missing_required(mapping):
    return [f for f, meta in FIELDS.items() if meta["required"] and not mapping.get(f)]
