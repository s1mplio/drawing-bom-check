"""Make self-made sample drawings (PDF) and a BOM (CSV) with planted mistakes.

Nothing here comes from a real company. Each drawing has a title block
(drawing number, title, revision, material) and a parts table
(item, part number, description, quantity). The BOM is what the business
system says the drawing should contain. A few mistakes are planted on
purpose and written to ground_truth.json, so the checker can be scored.

Run:  python data/generate_samples.py
"""
import csv
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

HERE = Path(__file__).parent
DRAWINGS_DIR = HERE / "drawings"

# The "true" design data. Part numbers are invented.
CATALOG = {
    "BRK-0042": "Mounting bracket, steel",
    "BLT-M8-25": "Hex bolt M8 x 25",
    "WSH-M8": "Flat washer M8",
    "NUT-M8": "Hex nut M8",
    "HSG-2201": "Pump housing, cast iron",
    "IMP-3105": "Impeller, 5 vane",
    "SHF-0710": "Drive shaft, 25 mm",
    "BRG-6205": "Ball bearing 6205",
    "SEL-0090": "Lip seal, 25 x 47",
    "GSK-1120": "Flange gasket",
    "CPL-0400": "Flexible coupling",
    "MTR-0750": "Motor, 0.75 kW",
    "BSE-5000": "Base frame, welded",
    "KEY-0806": "Parallel key 8 x 6",
    "PIN-0412": "Dowel pin 4 x 12",
}

# drawing number -> (title, revision, material, [(part, qty), ...])
DESIGN = {
    "DRW-1001": ("Motor mount", "A", "S275 steel",
                 [("BRK-0042", 2), ("BLT-M8-25", 4), ("WSH-M8", 4), ("NUT-M8", 4)]),
    "DRW-1002": ("Pump casing", "B", "Cast iron",
                 [("HSG-2201", 1), ("GSK-1120", 1), ("BLT-M8-25", 8)]),
    "DRW-1003": ("Impeller assembly", "B", "Bronze",
                 [("IMP-3105", 1), ("KEY-0806", 1), ("SHF-0710", 1)]),
    "DRW-1004": ("Bearing housing", "A", "Cast iron",
                 [("BRG-6205", 2), ("SEL-0090", 1), ("PIN-0412", 2)]),
    "DRW-1005": ("Shaft seal kit", "C", "Mixed",
                 [("SEL-0090", 2), ("GSK-1120", 1), ("WSH-M8", 2)]),
    "DRW-1006": ("Coupling guard", "A", "Sheet steel",
                 [("CPL-0400", 1), ("BLT-M8-25", 4)]),
    "DRW-1007": ("Base frame", "D", "S355 steel",
                 [("BSE-5000", 1), ("BLT-M8-25", 4), ("NUT-M8", 4)]),
    "DRW-1008": ("Motor and coupling", "B", "Mixed",
                 [("MTR-0750", 1), ("CPL-0400", 1), ("KEY-0806", 1)]),
    "DRW-1009": ("Drive end", "A", "Steel",
                 [("SHF-0710", 1), ("BRG-6205", 1), ("KEY-0806", 1)]),
    "DRW-1010": ("Pump skid", "C", "Mixed",
                 [("BSE-5000", 1), ("HSG-2201", 1), ("MTR-0750", 1)]),
}

# Planted mistakes. Each entry says what the checker should find.
GROUND_TRUTH = [
    {"drawing": "DRW-1003", "kind": "stale_revision", "part": None,
     "why": "Drawing is still rev B, BOM points to rev C"},
    {"drawing": "DRW-1005", "kind": "missing_in_bom", "part": "WSH-M8",
     "why": "Washer is on the drawing but was dropped from the BOM"},
    {"drawing": "DRW-1006", "kind": "missing_on_drawing", "part": "NUT-M8",
     "why": "BOM lists nuts that the drawing never shows"},
    {"drawing": "DRW-1007", "kind": "qty_mismatch", "part": "BLT-M8-25",
     "why": "Drawing shows 4 bolts, BOM orders 6"},
    {"drawing": "DRW-1009", "kind": "description_conflict", "part": "KEY-0806",
     "why": "Same part number described differently on this drawing"},
]


def drawing_rows(dwg):
    """Parts table rows as printed on the drawing (with some harmless noise)."""
    _, _, _, parts = DESIGN[dwg]
    rows = []
    for i, (part, qty) in enumerate(parts, start=1):
        desc = CATALOG[part]
        printed_part = part
        # Harmless formatting noise: must NOT be flagged.
        if dwg == "DRW-1001" and part == "BRK-0042":
            printed_part = "brk 0042"
        if dwg == "DRW-1010" and part == "HSG-2201":
            printed_part = "HSG2201"
        # Planted: description conflict on DRW-1009.
        if dwg == "DRW-1009" and part == "KEY-0806":
            desc = "Parallel key 10 x 8"
        rows.append((str(i), printed_part, desc, str(qty)))
    return rows


def bom_rows():
    """What the business system says each drawing contains."""
    rows = []
    for dwg, (title, rev, _mat, parts) in DESIGN.items():
        bom_rev = "C" if dwg == "DRW-1003" else rev          # planted stale revision
        for part, qty in parts:
            if dwg == "DRW-1005" and part == "WSH-M8":
                continue                                     # planted: dropped from BOM
            if dwg == "DRW-1007" and part == "BLT-M8-25":
                qty = 6                                      # planted: qty mismatch
            rows.append({"drawing_no": dwg, "drawing_rev": bom_rev,
                         "part_no": part, "description": CATALOG[part],
                         "qty": qty})
        if dwg == "DRW-1006":
            rows.append({"drawing_no": dwg, "drawing_rev": rev,
                         "part_no": "NUT-M8", "description": CATALOG["NUT-M8"],
                         "qty": 4})                          # planted: not on drawing
    return rows


def draw_pdf(dwg, path):
    title, rev, material, _ = DESIGN[dwg]
    w, h = landscape(A4)
    c = canvas.Canvas(str(path), pagesize=(w, h))
    c.setTitle(f"{dwg} {title}")

    # Border and a simple sketch area so it looks like a drawing.
    c.setLineWidth(2)
    c.rect(20, 20, w - 40, h - 40)
    c.setLineWidth(0.8)
    c.setStrokeColor(colors.grey)
    c.circle(250, 360, 90)
    c.circle(250, 360, 35)
    c.rect(400, 290, 220, 140)
    c.line(160, 360, 340, 360)
    c.setStrokeColor(colors.black)
    c.setFont("Helvetica-Oblique", 9)
    c.drawString(160, 250, "Sketch only - sample drawing for a demo")

    # Parts table (top right).
    data = [("ITEM", "PART NO", "DESCRIPTION", "QTY")] + drawing_rows(dwg)
    t = Table(data, colWidths=[40, 90, 170, 40])
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
    ]))
    tw, th = t.wrap(0, 0)
    t.drawOn(c, w - 40 - tw, h - 50 - th)

    # Title block (bottom right).
    tb = [("DRAWING NO", dwg), ("TITLE", title), ("REV", rev),
          ("MATERIAL", material), ("SCALE", "1:5")]
    t2 = Table(tb, colWidths=[90, 180])
    t2.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.8, colors.black),
        ("FONT", (0, 0), (0, -1), "Helvetica-Bold", 8),
        ("FONT", (1, 0), (1, -1), "Helvetica", 9),
    ]))
    tw2, _ = t2.wrap(0, 0)
    t2.drawOn(c, w - 40 - tw2, 40)
    c.showPage()
    c.save()


def main():
    DRAWINGS_DIR.mkdir(exist_ok=True)
    for dwg in DESIGN:
        draw_pdf(dwg, DRAWINGS_DIR / f"{dwg}.pdf")
    with open(HERE / "bom.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["drawing_no", "drawing_rev",
                                               "part_no", "description", "qty"])
        writer.writeheader()
        writer.writerows(bom_rows())
    (HERE / "ground_truth.json").write_text(json.dumps(GROUND_TRUTH, indent=2))
    print(f"Wrote {len(DESIGN)} drawings, bom.csv and ground_truth.json")


if __name__ == "__main__":
    main()
