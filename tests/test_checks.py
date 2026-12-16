from drawcheck.checks import run_checks
from drawcheck.graph import PartsGraph
from drawcheck.models import Drawing, PartLine
from drawcheck.normalize import part_key


def line(p, q, d="x", src="drawing"):
    return PartLine(part_no=p, description=d, qty=q, source=src)


def graph_with(dwg_parts, bom_parts, dwg_rev="A", bom_rev="A"):
    g = PartsGraph()
    d = Drawing("DRW-1", "Test", dwg_rev, "Steel", [line(*p) for p in dwg_parts], "t.pdf")
    g.add_drawing(d, {"revision": bom_rev, "parts": [line(*p, src="bom") for p in bom_parts]})
    return g


def kinds(g):
    return sorted(f.kind for f in run_checks(g))


def test_part_key_ignores_case_and_punctuation():
    assert part_key("brk 0042") == part_key("BRK-0042") == part_key("BRK0042")


def test_clean_match_has_no_flags():
    assert kinds(graph_with([("BRK-0042", 2)], [("brk 0042", 2)])) == []


def test_each_rule():
    assert kinds(graph_with([("A-1", 1)], [("A-1", 1)], "B", "C")) == ["stale_revision"]
    assert kinds(graph_with([("A-1", 1), ("B-2", 1)], [("A-1", 1)])) == ["missing_in_bom"]
    assert kinds(graph_with([("A-1", 1)], [("A-1", 1), ("B-2", 1)])) == ["missing_on_drawing"]
    assert kinds(graph_with([("A-1", 4)], [("A-1", 6)])) == ["qty_mismatch"]
