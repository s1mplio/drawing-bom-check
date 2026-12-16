# Drawing and BOM consistency check

A small demo that catches mismatches between engineering drawings and their bill of materials (BOM) before anyone builds from the wrong one.

A drawing has a **title block** (drawing number, revision, material) and a **parts table** (item, part number, description, quantity). The BOM is the parts list kept in the business system. When the two drift apart, the shop can order the wrong quantity or build from an old revision. Today an engineer catches that by eye.

![Sample drawing](docs/sample_drawing.png)

## What it does

1. **Reads each drawing PDF**: the title block and the parts table, with `pdfplumber`. For scanned drawings, `extract.read_with_azure` gives the same output using Azure AI Document Intelligence (layout model).
2. **Reads the BOM** export (CSV).
3. **Normalizes values**, so `brk 0042`, `BRK0042` and `BRK-0042` count as the same part, and quantities become numbers.
4. **Builds a parts graph**: Drawing, Revision and Part nodes, with `USES {qty, source}` links. It runs in memory, and `out/graph.cypher` loads the same graph into Neo4j.
5. **Runs exact rules** (plain code, not an AI model, so results are repeatable):
   - drawing revision older than the one the BOM points to
   - part on the drawing but missing from the BOM
   - part in the BOM but missing on the drawing
   - quantity differs
   - one part number described differently across drawings
6. **Writes a review page** (`out/review.html`). Each flag shows the exact row cropped from the drawing next to the BOM value, with Accept and Reject buttons. Decisions download as JSON, which becomes labelled data for improving the reading step.
7. **Answers read-only questions** about the graph, such as "which drawings use part KEY-0806 at revision A?". `drawcheck/agent.py` wraps the same lookups as tools for a LangGraph agent on Azure OpenAI. The tools can only read, never change data.

## Run it

```bash
pip install -r requirements.txt
python run_demo.py
python run_demo.py --ask "which drawings use part KEY-0806 at revision A?"
python -m pytest -q
```

Output on the sample set:

```
Read 10 drawings, 30 part lines
  [stale_revision] DRW-1003: Drawing is rev B but the BOM points to rev C
  [missing_in_bom] DRW-1005: WSH-M8 (Flat washer M8) is on the drawing but not in the BOM
  [missing_on_drawing] DRW-1006: NUT-M8 (Hex nut M8) is in the BOM but not on the drawing
  [qty_mismatch] DRW-1007: BLT-M8-25: drawing shows 4, BOM orders 6
  [description_conflict] DRW-1009: KEY-0806 is described as 'Parallel key 10 x 8' here, but as 'Parallel key 8 x 6' on DRW-1003, DRW-1008
Caught 5 of 5 planted mistakes, 0 false alarms (precision 100%, recall 100%)
```

## The sample data

`data/generate_samples.py` makes 10 self-made drawings and a BOM with 5 planted mistakes, listed in `data/ground_truth.json`. It also adds harmless formatting noise (`brk 0042`, `HSG2201`) that must not be flagged. No real company drawings are used.

The perfect score is on clean, generated PDFs. On real drawings, the hard part is reading: scans, rotated tables, merged cells and handwritten changes. That is what the Azure reader, the per-field accuracy check and the Accept/Reject loop are for.

## How to measure it on real drawings

- Reading accuracy per field (part number, quantity, revision) on a labelled set of about 50 drawings.
- For flags: precision (how many flags were real) and recall (how many real mismatches were caught), on a set with planted mistakes.
- Review time per drawing, before and after.
- Traces of every model call (LangSmith or Langfuse), so a wrong reading can be traced to its step.

## Layout

```
data/generate_samples.py   sample drawings, BOM and ground truth
drawcheck/extract.py       read title block and parts table (pdfplumber or Azure)
drawcheck/bom.py           read the BOM CSV
drawcheck/normalize.py     make part numbers, revisions and quantities comparable
drawcheck/graph.py         parts graph, read-only lookups, Neo4j export
drawcheck/checks.py        the mismatch rules
drawcheck/crops.py         cut the evidence row out of the drawing
drawcheck/review.py        review page with Accept / Reject
drawcheck/ask.py           offline question answering
drawcheck/agent.py         optional LangGraph agent with read-only tools
drawcheck/evaluate.py      precision and recall against planted mistakes
run_demo.py                runs everything
```

## Next steps

- Try the Azure reader on scanned drawings and report per-field accuracy.
- Serve the review page from a small FastAPI app on Azure Container Apps, saving decisions to a database.
- Load the graph into Neo4j and let the agent run read-only Cypher queries through an MCP tool.
