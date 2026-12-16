"""The checks are plain rules, not an AI model, so results are exact and repeatable."""
from .models import Flag
from .normalize import clean_text, part_key


def check_drawing(graph, drawing_no):
    flags = []
    info = graph.drawings[drawing_no]
    on_dwg = graph.uses[(drawing_no, "drawing")]
    in_bom = graph.uses[(drawing_no, "bom")]
    dwg_lines = graph.lines[(drawing_no, "drawing")]
    bom_lines = graph.lines[(drawing_no, "bom")]

    if not in_bom:
        flags.append(Flag(drawing_no, "no_bom", None, "No BOM found for this drawing"))
        return flags

    if info["bom_revision"] and info["revision"] != info["bom_revision"]:
        flags.append(Flag(drawing_no, "stale_revision", None,
                          f"Drawing is rev {info['revision']} but the BOM points to rev {info['bom_revision']}",
                          info["revision"], info["bom_revision"]))

    for key in sorted(set(on_dwg) - set(in_bom)):
        line = dwg_lines[key]
        flags.append(Flag(drawing_no, "missing_in_bom", key,
                          f"{line.part_no} ({line.description}) is on the drawing but not in the BOM",
                          f"item {line.item}: {line.part_no} x{line.qty}", "-"))

    for key in sorted(set(in_bom) - set(on_dwg)):
        line = bom_lines[key]
        flags.append(Flag(drawing_no, "missing_on_drawing", key,
                          f"{line.part_no} ({line.description}) is in the BOM but not on the drawing",
                          "-", f"{line.part_no} x{line.qty}"))

    for key in sorted(set(on_dwg) & set(in_bom)):
        if on_dwg[key] != in_bom[key]:
            flags.append(Flag(drawing_no, "qty_mismatch", key,
                              f"{bom_lines[key].part_no}: drawing shows {on_dwg[key]}, BOM orders {in_bom[key]}",
                              str(on_dwg[key]), str(in_bom[key])))
    return flags


def check_descriptions(graph):
    """One part number described two different ways across drawings."""
    flags = []
    for key, node in sorted(graph.parts.items()):
        texts = {}
        for dwg, desc in node["descriptions"].items():
            texts.setdefault(clean_text(desc), []).append(dwg)
        if len(texts) > 1:
            # Flag the drawings that disagree with the most common wording.
            common = max(texts, key=lambda t: len(texts[t]))
            for text, dwgs in texts.items():
                if text == common:
                    continue
                for dwg in dwgs:
                    flags.append(Flag(dwg, "description_conflict", key,
                                      f"{node['part_no']} is described as '{node['descriptions'][dwg]}' here, "
                                      f"but as '{node['descriptions'][texts[common][0]]}' on "
                                      f"{', '.join(texts[common])}",
                                      node["descriptions"][dwg], node["descriptions"][texts[common][0]]))
    return flags


def assembly_counts(tree):
    """How many of each assembly one top assembly needs, from a multi-level
    parts list {parent_no: [PartLine]}, through every level, adding up an
    assembly used under several parents. Returns ({part_key: count},
    {part_key: how it adds up}, top_no), or ({}, {}, None) when there isn't
    exactly one top assembly."""
    children = {l.key for lines in tree.values() for l in lines}
    tops = [p for p in tree if part_key(p) not in children]
    if len(tops) != 1:
        return {}, {}, None
    names = {part_key(p): p for p in tree}
    uses = {}                                   # child key -> [(parent key, qty)]
    for parent, lines in tree.items():
        for l in lines:
            uses.setdefault(l.key, []).append((part_key(parent), l.qty))
    counts, how, busy = {part_key(tops[0]): 1}, {}, set()

    def count(key):
        if key in counts:
            return counts[key]
        if key in busy:                         # a loop in the BOM: give up on this branch
            return None
        busy.add(key)
        total, terms = 0, []
        for parent, qty in uses.get(key, []):
            c = count(parent)
            if c is None:
                return None
            total += c * qty
            terms.append(f"{qty} per {names[parent]}" + (f" x {c} {names[parent]}" if c != 1 else ""))
        counts[key], how[key] = total, " + ".join(terms)
        return total

    for parent in tree:
        count(part_key(parent))
    return counts, how, tops[0]


def _total_flags(tree, where):
    counts, how, top = assembly_counts(tree)
    if top is None:
        return []
    flags = []
    for parent, lines in sorted(tree.items()):
        n = counts.get(part_key(parent))
        rows = [l for l in lines if l.total_qty is not None and l.qty]
        if n is None or not rows:
            continue
        wrong = [l for l in rows if l.total_qty != l.qty * n]
        if not wrong:
            continue
        implied = {l.total_qty / l.qty for l in rows}
        explain = f"{how[part_key(parent)]} = {n}" if part_key(parent) in how else f"{n}"
        if len(wrong) == len(rows) and len(implied) == 1 and len(rows) > 1:
            # every row is off the same way: the count of this assembly is the problem
            c = implied.pop()
            c = int(c) if c == int(c) else round(c, 2)
            flags.append(Flag(parent, "total_mismatch", None,
                              f"Every extended quantity in the {where} for {parent} assumes {c} {parent} "
                              f"per {top}, but {explain}",
                              f"{c} per {top}" if where == "drawing" else "-",
                              f"{c} per {top}" if where == "BOM" else "-"))
            continue
        for l in wrong:
            flags.append(Flag(parent, "total_mismatch", l.key,
                              f"{l.part_no}: the {where} gives {l.total_qty} per {top}, but "
                              f"{l.qty} per {parent} x {n} {parent} per {top} = {l.qty * n}"
                              + (f" ({n} {parent} = {how[part_key(parent)]})"
                                 if " + " in how.get(part_key(parent), "") else ""),
                              f"{l.total_qty} per {top}" if where == "drawing" else "-",
                              f"{l.total_qty} per {top}" if where == "BOM" else "-"))
    return flags


def check_totals(drawings, bom):
    """Where a parts list also gives the quantity per top assembly (extended
    qty, Qty per conveyor, Total qty), check each one equals quantity per
    parent x how many of that parent one top assembly needs. The BOM is checked
    against its own structure and the drawings against theirs, so a quantity
    that differs between the two is reported once (as qty_mismatch) and not
    again for every part below it."""
    flags = _total_flags({no: e["parts"] for no, e in bom.items()}, "BOM")
    if len(drawings) > 1:
        flags += _total_flags({d.drawing_no: d.parts for d in drawings}, "drawing")
    return flags


def run_checks(graph):
    flags = []
    for dwg in sorted(graph.drawings):
        flags.extend(check_drawing(graph, dwg))
    flags.extend(check_descriptions(graph))
    return flags
