"""Store drawings, revisions and parts as a small graph.

Nodes:  Drawing, Revision, Part
Links:  (Drawing)-[:HAS_REVISION]->(Revision)
        (Revision)-[:USES {qty, source}]->(Part)

The demo keeps the graph in memory so it runs anywhere. to_cypher() writes
the same graph as Cypher statements you can paste into Neo4j.
"""
from collections import defaultdict


class PartsGraph:
    def __init__(self):
        self.parts = {}                       # key -> {"part_no", "descriptions": {drawing: desc}}
        self.drawings = {}                    # drawing_no -> {"title", "revision", "bom_revision", "file"}
        self.uses = defaultdict(dict)         # (drawing_no, source) -> {part_key: qty}
        self.lines = defaultdict(dict)        # (drawing_no, source) -> {part_key: PartLine}

    def add_drawing(self, drawing, bom_entry):
        self.drawings[drawing.drawing_no] = {
            "title": drawing.title, "revision": drawing.revision,
            "bom_revision": (bom_entry or {}).get("revision", ""),
            "file": drawing.file,
        }
        for line in drawing.parts:
            self._add_use(drawing.drawing_no, "drawing", line)
        for line in (bom_entry or {}).get("parts", []):
            self._add_use(drawing.drawing_no, "bom", line)

    def _add_use(self, drawing_no, source, line):
        node = self.parts.setdefault(line.key, {"part_no": line.part_no, "descriptions": {}})
        if source == "drawing":
            node["descriptions"][drawing_no] = line.description
        self.uses[(drawing_no, source)][line.key] = self.uses[(drawing_no, source)].get(line.key, 0) + line.qty
        self.lines[(drawing_no, source)][line.key] = line

    # Read-only questions -------------------------------------------------
    def drawings_using(self, part_no, revision=None):
        from .normalize import part_key, clean_rev
        key = part_key(part_no)
        hits = []
        for dwg, info in sorted(self.drawings.items()):
            if key in self.uses[(dwg, "drawing")]:
                if revision is None or info["revision"] == clean_rev(revision):
                    hits.append({"drawing": dwg, "revision": info["revision"],
                                 "qty": self.uses[(dwg, "drawing")][key], "file": info["file"]})
        return hits

    def parts_of(self, drawing_no):
        return dict(self.uses[(drawing_no, "drawing")])

    # Export -------------------------------------------------------------
    def to_cypher(self) -> str:
        def q(s):
            return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'") + "'"
        out = ["// Paste into Neo4j Browser. Safe to run more than once."]
        for key, node in sorted(self.parts.items()):
            out.append(f"MERGE (:Part {{key: {q(key)}, part_no: {q(node['part_no'])}}});")
        for dwg, info in sorted(self.drawings.items()):
            out.append(f"MERGE (d:Drawing {{no: {q(dwg)}}}) SET d.title = {q(info['title'])};")
            out.append(f"MATCH (d:Drawing {{no: {q(dwg)}}}) MERGE (d)-[:HAS_REVISION]->"
                       f"(:Revision {{drawing: {q(dwg)}, rev: {q(info['revision'])}}});")
            for source in ("drawing", "bom"):
                for key, qty in sorted(self.uses[(dwg, source)].items()):
                    out.append(
                        f"MATCH (r:Revision {{drawing: {q(dwg)}, rev: {q(info['revision'])}}}), "
                        f"(p:Part {{key: {q(key)}}}) MERGE (r)-[:USES {{source: {q(source)}, qty: {qty}}}]->(p);")
        return "\n".join(out) + "\n"
