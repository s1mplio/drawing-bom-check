"""Write a one-page review screen: each flag, the drawing evidence next to the BOM,
and Accept / Reject buttons. Decisions are kept in the browser and can be
downloaded as JSON, which becomes labelled data for the next round."""
import html
import json
from pathlib import Path

from .crops import crop_for_flag

KIND_LABEL = {
    "stale_revision": "Old revision",
    "missing_in_bom": "Missing from BOM",
    "missing_on_drawing": "Missing on drawing",
    "qty_mismatch": "Quantity differs",
    "description_conflict": "Description differs",
    "no_bom": "No BOM",
    "total_mismatch": "Total quantity differs",
}


def write_review(flags, graph, drawings_dir, out_path, scores=None):
    cards = []
    for i, f in enumerate(flags):
        info = graph.drawings.get(f.drawing_no, {})
        img = crop_for_flag(Path(drawings_dir) / info.get("file", ""), f) if info.get("file") else None
        img_html = (f'<img alt="Drawing evidence" src="data:image/png;base64,{img}">'
                    if img else '<div class="none">No matching row on the drawing</div>')
        cards.append(f"""
<article class="card" data-id="{i}">
  <header><span class="tag">{html.escape(KIND_LABEL.get(f.kind, f.kind))}</span>
    <strong>{html.escape(f.drawing_no)}</strong> {html.escape(info.get('title', ''))}</header>
  <p>{html.escape(f.message)}</p>
  <div class="cols">
    <div><h4>Drawing</h4>{img_html}<code>{html.escape(f.drawing_value)}</code></div>
    <div><h4>BOM</h4><code class="bom">{html.escape(f.bom_value)}</code></div>
  </div>
  <footer><button data-d="accept">Accept</button><button data-d="reject">Reject</button>
    <span class="state"></span></footer>
</article>""")
    summary = ""
    if scores:
        summary = (f"<p class='score'>Planted mistakes: {scores['planted']} · caught: {scores['caught']} · "
                   f"false alarms: {len(scores['false_alarms'])} · precision {scores['precision']:.0%} · "
                   f"recall {scores['recall']:.0%}</p>")
    payload = json.dumps([{"drawing": f.drawing_no, "kind": f.kind, "part": f.part_key} for f in flags])
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Drawing and BOM review</title>
<style>
body{{font:15px/1.45 system-ui,sans-serif;max-width:920px;margin:24px auto;padding:0 16px;color:#1d2430;background:#f6f7f9}}
h1{{font-size:22px;margin:0 0 4px}} .score{{color:#43506a}}
.card{{background:#fff;border:1px solid #d9dee7;border-radius:10px;padding:14px 16px;margin:14px 0}}
.card.accept{{border-color:#2e8b57}} .card.reject{{border-color:#b33;opacity:.7}}
.tag{{background:#fde7c8;color:#7a4a00;border-radius:6px;padding:2px 8px;font-size:12px;margin-right:8px}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:14px}} h4{{margin:6px 0;font-size:13px;color:#56627a}}
img{{max-width:100%;border:1px solid #e3e6ec;display:block;margin-bottom:6px}}
code{{display:block;background:#f1f3f6;padding:6px 8px;border-radius:6px;white-space:pre-wrap}}
.none{{color:#8a94a6;font-style:italic;margin-bottom:6px}}
footer{{margin-top:10px;display:flex;gap:8px;align-items:center}}
button{{border:1px solid #c5ccd8;background:#fff;border-radius:6px;padding:6px 12px;cursor:pointer}}
#export{{background:#1d2430;color:#fff;border:0}}
</style></head><body>
<h1>Drawing and BOM review</h1>
<p>{len(flags)} flags across {len(graph.drawings)} drawings. Accept a flag if it is a real mismatch.</p>
{summary}
<button id="export">Download my decisions (JSON)</button>
{''.join(cards)}
<script>
const flags = {payload};
const KEY = "drawcheck-decisions";
const saved = JSON.parse(localStorage.getItem(KEY) || "{{}}");
function paint(card, d){{ card.classList.remove("accept","reject"); if(d){{card.classList.add(d); card.querySelector(".state").textContent = d === "accept" ? "Accepted" : "Rejected";}} }}
document.querySelectorAll(".card").forEach(card => {{
  const id = card.dataset.id; paint(card, saved[id]);
  card.querySelectorAll("button").forEach(b => b.onclick = () => {{ saved[id] = b.dataset.d; localStorage.setItem(KEY, JSON.stringify(saved)); paint(card, saved[id]); }});
}});
document.getElementById("export").onclick = () => {{
  const rows = flags.map((f, i) => ({{...f, decision: saved[i] || null}}));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(rows, null, 2)], {{type: "application/json"}}));
  a.download = "review_decisions.json"; a.click();
}};
</script></body></html>"""
    Path(out_path).write_text(page)
