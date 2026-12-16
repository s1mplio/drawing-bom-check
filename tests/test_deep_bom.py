"""Sheets that all print the top assembly's number as a reference, short part
numbers with no dash, an assembly used under two parents, four levels deep."""
from reportlab.lib.pagesizes import landscape, A4
from reportlab.pdfgen import canvas

from drawcheck.checks import assembly_counts
from drawcheck.bom import read_bom
from drawcheck.extract import read_sheets
from drawcheck.service import check_files

# parent -> [(part, description, qty per parent)]
TREE = {
    "TL-900": [("IN-910", "Infeed bed", 2), ("OUT-920", "Discharge bed", 1), ("B8", "M8 bolt", 16)],
    "IN-910": [("RL-940", "Roller cassette", 4), ("R1", "Short rail", 2)],
    "OUT-920": [("RL-940", "Roller cassette", 6), ("R2", "Long rail", 2)],
    "RL-940": [("BC-960", "Bearing insert", 2), ("T1", "Roller shell", 1)],
    "BC-960": [("H1", "Insert housing", 1), ("BR1", "Ball bearing", 1)],
}
COUNT = {"TL-900": 1, "IN-910": 2, "OUT-920": 1, "RL-940": 14, "BC-960": 28}
X = (40, 90, 190, 380, 460, 560)


def make_pdf(path):
    c = canvas.Canvas(str(path), pagesize=landscape(A4))
    for n, (no, rows) in enumerate(TREE.items(), 1):
        c.setFont("Helvetica", 12)
        c.drawString(40, 560, f"Assembly {n}")
        c.drawString(40, 545, no)
        c.drawString(40, 530, f"Sheet {n} of {len(TREE)}")
        c.drawString(40, 515, "TL-900 / REV A | BOM reference drawing")
        y = 300
        for x, t in zip(X, ("Item", "Part number", "Description", "Qty / parent", "Extended qty", "Unit")):
            c.drawString(x, y, t)
        for i, (pn, desc, q) in enumerate(rows, 1):
            y -= 16
            for x, t in zip(X, (str(i), pn, desc, str(q), str(q * COUNT[no]), "ea")):
                c.drawString(x, y, t)
        c.showPage()
    c.save()


def make_bom(path, ext=None):
    lines = ["Sheet,Parent,Item,Part number,Description,Qty per parent,Extended qty,Unit"]
    for n, (no, rows) in enumerate(TREE.items(), 1):
        for i, (pn, desc, q) in enumerate(rows, 1):
            e = (ext or {}).get((no, pn), q * COUNT[no])
            lines.append(f"{n},{no},{i},{pn},{desc},{q},{e},ea")
    path.write_text("\n".join(lines) + "\n")


def test_every_sheet_is_its_own_drawing(tmp_path):
    pdf = tmp_path / "line.pdf"
    make_pdf(pdf)
    sheets = read_sheets(str(pdf))
    assert [d.drawing_no for d in sheets] == list(TREE)
    assert [p.part_no for p in sheets[0].parts] == ["IN-910", "OUT-920", "B8"]
    assert [(p.part_no, p.total_qty) for p in sheets[4].parts] == [("H1", 28), ("BR1", 28)]


def test_counts_through_every_level(tmp_path):
    bom = tmp_path / "bom.csv"
    make_bom(bom)
    counts, how, top = assembly_counts({k: v["parts"] for k, v in read_bom(bom).items()})
    assert top == "TL-900" and counts["RL940"] == 14 and counts["BC960"] == 28


def test_wrong_extended_quantities(tmp_path):
    pdf, good, bad = tmp_path / "l.pdf", tmp_path / "good.csv", tmp_path / "bad.csv"
    make_pdf(pdf)
    make_bom(good)
    r = check_files([str(pdf)], str(good))
    assert r["summary"]["drawings"] == 5 and r["flags"] == []
    # one wrong row two levels down; and a whole assembly counted as 24 instead of 28
    make_bom(bad, {("RL-940", "T1"): 12, ("BC-960", "H1"): 24, ("BC-960", "BR1"): 24})
    flags = check_files([str(pdf)], str(bad))["flags"]
    got = sorted((f["drawing_no"], f["part_key"]) for f in flags)
    assert got == [("BC-960", None), ("RL-940", "T1")]
    assert all(f["kind"] == "total_mismatch" and f["crop"] for f in flags)
