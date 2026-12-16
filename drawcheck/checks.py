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
    parts list {parent_no: [PartLine]}. Returns ({part_key: count}, top_no),
    or ({}, None) when there isn't exactly one top assembly."""
    children = {l.key for lines in tree.values() for l in lines}
    tops = [p for p in tree if part_key(p) not in children]
    if len(tops) != 1:
        return {}, None
    uses = {}                                   # child key -> [(parent key, qty)]
    for parent, lines in tree.items():
        for l in lines:
            uses.setdefault(l.key, []).append((part_key(parent), l.qty))
    counts, busy = {part_key(tops[0]): 1}, set()

    def count(key):
        if key in counts:
            return counts[key]
        if key in busy:                         # a loop in the BOM: give up on this branch
            return None
        busy.add(key)
        total = 0
        for parent, qty in uses.get(key, []):
            c = count(parent)
            if c is None:
                return None
            total += c * qty
        counts[key] = total
        return total

    for parent in tree:
        count(part_key(parent))
    return counts, tops[0]


def check_totals(drawings, bom):
    """Where a parts list also gives the quantity per top assembly (Qty per
    conveyor, Total qty), check it equals quantity per parent x how many of
    that parent one top assembly needs."""
    tree = {d: e["parts"] for d, e in bom.items()} or {d.drawing_no: d.parts for d in drawings}
    counts, top = assembly_counts(tree)
    if top is None:
        return []
    flags = []
    sources = [(no, e["parts"], "BOM") for no, e in sorted(bom.items())]
    sources += [(d.drawing_no, d.parts, "drawing") for d in drawings]
    for parent, lines, where in sources:
        n = counts.get(part_key(parent))
        if n is None:
            continue
        for l in lines:
            if l.total_qty is None:
                continue
            expected = l.qty * n
            if l.total_qty != expected:
                flags.append(Flag(parent, "total_mismatch", l.key,
                                  f"{l.part_no}: the {where} gives {l.total_qty} per {top}, but "
                                  f"{l.qty} per {parent} x {n} {parent} per {top} = {expected}",
                                  f"{l.total_qty} per {top}" if where == "drawing" else "-",
                                  f"{l.total_qty} per {top}" if where == "BOM" else "-"))
    return flags


def run_checks(graph):
    flags = []
    for dwg in sorted(graph.drawings):
        flags.extend(check_drawing(graph, dwg))
    flags.extend(check_descriptions(graph))
    return flags
