"""Run the checks on a set of files and return plain JSON for the web app."""
from pathlib import Path

from .bom import ANY_DRAWING, read_bom
from .checks import check_totals, run_checks
from .crops import crop_for_flag
from .evaluate import score
from .extract import read_sheets
from .graph import PartsGraph
from .review import KIND_LABEL


def check_files(pdf_paths, bom_path, ground_truth=None, mapping=None):
    """Read drawings and BOM, run the rules, attach an evidence crop to each flag."""
    errors = []
    drawings = []
    by_file = {}
    for path in sorted(pdf_paths, key=lambda p: Path(p).name):
        try:
            sheets = read_sheets(path)
        except Exception as exc:  # one bad PDF should not stop the rest
            errors.append(f"{Path(path).name}: could not read it ({exc})")
            continue
        for d in sheets:
            drawings.append(d)
            by_file[d.drawing_no] = (path, d.page)

    bom = read_bom(bom_path, mapping)
    if ANY_DRAWING in bom:
        if len(drawings) > 1:
            raise ValueError("This BOM has no drawing number (or parent) column, so it can only be "
                             "checked against one drawing at a time, and the PDFs hold "
                             f"{len(drawings)}. Upload one drawing, or pick the column that says "
                             "which drawing or parent assembly each row belongs to.")
        bom = {d.drawing_no: bom[ANY_DRAWING] for d in drawings}

    graph = PartsGraph()
    for d in drawings:
        graph.add_drawing(d, bom.get(d.drawing_no))

    flags = run_checks(graph) + check_totals(drawings, bom)

    no_drawing = sorted(set(bom) - {d.drawing_no for d in drawings})

    flag_out = []
    for i, f in enumerate(flags):
        info = graph.drawings.get(f.drawing_no, {})
        crop = None
        if f.drawing_no in by_file:
            try:
                crop = crop_for_flag(*by_file[f.drawing_no], f)
            except Exception:
                crop = None
        flag_out.append({
            "id": i, "drawing_no": f.drawing_no, "title": info.get("title", ""),
            "kind": f.kind, "label": KIND_LABEL.get(f.kind, f.kind),
            "part_key": f.part_key, "message": f.message,
            "drawing_value": f.drawing_value, "bom_value": f.bom_value,
            "crop": crop,
        })

    flagged = {f.drawing_no for f in flags}
    drawing_out = [{
        "drawing_no": d.drawing_no, "title": d.title, "revision": d.revision,
        "bom_revision": graph.drawings[d.drawing_no]["bom_revision"],
        "file": d.file, "sheet": d.page + 1, "parts": len(d.parts),
        "status": "flagged" if d.drawing_no in flagged else "ok",
    } for d in drawings]

    result = {
        "summary": {
            "drawings": len(drawings),
            "part_lines": sum(len(d.parts) for d in drawings),
            "bom_drawings": len(bom),
            "flags": len(flags),
            "clean": sum(1 for d in drawing_out if d["status"] == "ok"),
        },
        "drawings": drawing_out,
        "flags": flag_out,
        "errors": errors,
        "bom_without_drawing": no_drawing,
    }
    if ground_truth:
        result["score"] = score(flags, ground_truth)
    return result
