"""A PDF with one assembly and its sub-assemblies on separate sheets, and a
multi-level BOM with Parent, Qty per parent and Qty per top assembly columns."""
from reportlab.lib.pagesizes import landscape, A4
from reportlab.pdfgen import canvas

from drawcheck.bom import load_table
from drawcheck.columns import suggest
from drawcheck.extract import read_sheets
from drawcheck.service import check_files

SHEETS = [
    ("CV-100", "Gravity roller conveyor", [("FR-110", "Side frame module", 2, 2),
                                           ("RL-120", "Roller cartridge", 6, 6),
                                           ("BL-008", "M8 x 20 hex bolt", 8, 8)]),
    ("FR-110", "Side frame module", [("LG-112", "Support leg", 2, 4),
                                     ("BL-008", "M8 x 20 hex bolt", 4, 8)]),
    ("RL-120", "Roller cartridge", [("TB-121", "Roller tube", 1, 6),
                                    ("BG-123", "Sealed bearing", 2, 12)]),
]
X = (40, 90, 190, 380, 460, 560)


def make_pdf(path):
    c = canvas.Canvas(str(path), pagesize=landscape(A4))
    for n, (no, title, rows) in enumerate(SHEETS, 1):
        c.setFont("Helvetica", 11)
        c.drawString(40, 550, title)
        c.drawString(500, 550, f"{no}    REV A")
        c.drawString(500, 535, f"SHEET {n} OF {len(SHEETS)}")
        c.drawString(40, 40, "CV-100  /  Assembly reference")
        y = 200
        for x, t in zip(X, ("Item", "Part number", "Description", "Qty / parent", "Qty / conveyor", "Unit")):
            c.drawString(x, y, t)
        for i, (pn, desc, q, tot) in enumerate(rows, 1):
            y -= 16
            for x, t in zip(X, (str(i), pn, desc, str(q), str(tot), "ea")):
                c.drawString(x, y, t)
        c.showPage()
    c.save()


def make_bom(path, change=None):
    lines = ["Sheet,Parent,Item,Part number,Description,Qty per parent,Qty per conveyor,Unit"]
    for n, (no, _t, rows) in enumerate(SHEETS, 1):
        for i, (pn, desc, q, tot) in enumerate(rows, 1):
            q, tot = (change or {}).get((no, pn), (q, tot))
            lines.append(f"{n},{no},{i},{pn},{desc},{q},{tot},ea")
    path.write_text("\n".join(lines) + "\n")


def test_one_drawing_per_sheet(tmp_path):
    pdf = tmp_path / "conveyor.pdf"
    make_pdf(pdf)
    sheets = read_sheets(str(pdf))
    assert [(d.drawing_no, d.page, d.title) for d in sheets] == [
        ("CV-100", 0, "Gravity roller conveyor"), ("FR-110", 1, "Side frame module"),
        ("RL-120", 2, "Roller cartridge")]
    assert [(p.part_no, p.qty, p.total_qty) for p in sheets[1].parts] == [
        ("LG-112", 2, 4), ("BL-008", 4, 8)]


def test_multilevel_bom_columns(tmp_path):
    bom = tmp_path / "bom.csv"
    make_bom(bom)
    m = suggest(load_table(bom))["mapping"]
    assert (m["drawing_no"], m["qty"], m["total_qty"]) == ("Parent", "Qty per parent", "Qty per conveyor")


def test_clean_and_wrong_totals(tmp_path):
    pdf, good, bad = tmp_path / "c.pdf", tmp_path / "good.csv", tmp_path / "bad.csv"
    make_pdf(pdf)
    make_bom(good)
    r = check_files([str(pdf)], str(good))
    assert r["summary"]["drawings"] == 3 and r["flags"] == [] and r["bom_without_drawing"] == []
    make_bom(bad, {("RL-120", "BG-123"): (2, 10)})
    flags = check_files([str(pdf)], str(bad))["flags"]
    assert [(f["kind"], f["drawing_no"], f["part_key"]) for f in flags] == [
        ("total_mismatch", "RL-120", "BG123")]
    assert flags[0]["crop"]
