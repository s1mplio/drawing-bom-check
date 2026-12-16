"""Glue: read drawings and BOM, build the graph."""
from pathlib import Path

from .bom import read_bom
from .extract import read_all
from .graph import PartsGraph

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def build_graph(drawings_dir=DATA / "drawings", bom_path=DATA / "bom.csv"):
    drawings = read_all(drawings_dir)
    bom = read_bom(bom_path)
    graph = PartsGraph()
    for d in drawings:
        graph.add_drawing(d, bom.get(d.drawing_no))
    return graph, drawings
