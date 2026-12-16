"""Drawings whose parts list is plain text (no ruled table) and BOMs with no drawing column."""
from reportlab.lib.pagesizes import landscape, A4
from reportlab.pdfgen import canvas

from drawcheck.extract import read_drawing
from drawcheck.service import check_files

ROWS = [("1", "PL-100", "Tapped base plate", "1"),
        ("2", "PL-101", "Cover plate", "1"),
        ("3", "SC-006", "M6 x 16 socket head screw", "2")]


def make_pdf(path):
    c = canvas.Canvas(str(path), pagesize=landscape(A4))
    c.setFont("Helvetica", 11)
    c.drawString(40, 550, "Two-screw cover assembly")
    c.drawString(40, 535, "ASM-100 / REV A")
    c.drawString(40, 520, "Exploded front view | Not to scale")
    y = 200
    for x, t in zip((40, 90, 190, 420, 470), ("Item", "Part number", "Description", "Qty", "Unit")):
        c.drawString(x, y, t)
    for item, pn, desc, qty in ROWS:
        y -= 16
        for x, t in zip((40, 90, 190, 420, 470), (item, pn, desc, qty, "ea")):
            c.drawString(x, y, t)
    c.save()


def make_csv(path, rows):
    path.write_text("Item,Part number,Description,Qty,Unit\n"
                    + "".join(f"{i},{p},{d},{q},ea\n" for i, p, d, q in rows))


def test_reads_text_only_parts_list(tmp_path):
    pdf = tmp_path / "plate.pdf"
    make_pdf(pdf)
    d = read_drawing(str(pdf))
    assert (d.drawing_no, d.revision, d.title) == ("ASM-100", "A", "Two-screw cover assembly")
    assert [(p.part_no, p.qty) for p in d.parts] == [("PL-100", 1), ("PL-101", 1), ("SC-006", 2)]


def test_bom_without_drawing_column(tmp_path):
    pdf, good, bad = tmp_path / "plate.pdf", tmp_path / "good.csv", tmp_path / "bad.csv"
    make_pdf(pdf)
    make_csv(good, ROWS)
    make_csv(bad, ROWS[:2] + [("3", "SC-006", "M6 x 16 socket head screw", "4"), ("4", "WS-006", "M6 washer", "4")])
    assert check_files([str(pdf)], str(good))["flags"] == []
    flags = check_files([str(pdf)], str(bad))["flags"]
    assert sorted(f["kind"] for f in flags) == ["missing_on_drawing", "qty_mismatch"]
    assert all(f["crop"] for f in flags)
