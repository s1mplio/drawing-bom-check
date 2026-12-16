"""The checks are plain rules, not an AI model, so results are exact and repeatable."""
from .models import Flag
from .normalize import clean_text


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


def run_checks(graph):
    flags = []
    for dwg in sorted(graph.drawings):
        flags.extend(check_drawing(graph, dwg))
    flags.extend(check_descriptions(graph))
    return flags
