# Drawing and BOM consistency check

**Live demo: https://drawing-bom-check-k163.vercel.app** (press *Try with sample files*)

A small demo that catches mismatches between engineering drawings and their bill of materials (BOM) before anyone builds from the wrong one.

A drawing has a **title block** (drawing number, revision, material) and a **parts table** (item, part number, description, quantity). The BOM is the parts list kept in the business system. When the two drift apart, the shop can order the wrong quantity or build from an old revision. Today an engineer catches that by eye.

![Sample drawing](docs/sample_drawing.png)

## What it does

1. **Reads each drawing PDF**: the title block and the parts table, with `pdfplumber`. It reads ruled tables first; when a drawing has none, it finds the parts list from the text itself (a header line such as Item, Part number, Description, Qty, then the rows under it) and the drawing number from labels like `ASM-100 / REV A` or `DRAWING NO`. A PDF with several sheets, each with its own drawing number (an assembly and its sub-assemblies), is read as one drawing per sheet. A number printed on every sheet, such as a reference to the top assembly, isn't taken as each sheet's own number, and part numbers can be any shape (`B8`, `R1` as well as `BRK-0042`). For scanned drawings, `extract.read_with_azure` gives the same output using Azure AI Document Intelligence (layout model).
2. **Reads the BOM** export (CSV or Excel), whatever its column names are (see below).
3. **Normalizes values**, so `brk 0042`, `BRK0042` and `BRK-0042` count as the same part, and quantities become numbers.
4. **Builds a parts graph**: Drawing, Revision and Part nodes, with `USES {qty, source}` links. It runs in memory, and `out/graph.cypher` loads the same graph into Neo4j.
5. **Runs exact rules** (plain code, not an AI model, so results are repeatable):
   - drawing revision older than the one the BOM points to
   - part on the drawing but missing from the BOM
   - part in the BOM but missing on the drawing
   - quantity differs
   - one part number described differently across drawings
   - in a multi-level BOM, a quantity per top assembly (such as Qty per conveyor) that doesn't equal quantity per parent times how many of that parent the top assembly uses, counted through every level and adding up an assembly used under several parents. When every row of an assembly is off the same way, it is reported once, on that assembly
6. **Writes a review page** (`out/review.html`). Each flag shows the exact row cropped from the drawing next to the BOM value, with Accept and Reject buttons. Decisions download as JSON, which becomes labelled data for improving the reading step.
7. **Answers read-only questions** about the graph, such as "which drawings use part KEY-0806 at revision A?". `drawcheck/agent.py` wraps the same lookups as tools for a LangGraph agent on Azure OpenAI. The tools can only read, never change data.

## Run it

```bash
pip install -r requirements-dev.txt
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

## Web app

A React page where you upload drawing PDFs and a BOM (CSV or Excel), and it shows every mismatch with the cropped row from the drawing, the BOM value, and **Real mistake** / **False alarm** buttons. **Try with sample files** runs the bundled set in one click, and **Download sample files** gives you the same files to upload yourself.

```bash
pip install -r requirements-dev.txt
uvicorn app:app --reload      # page and API on http://localhost:8000
```

To change the page, edit `web/src`, then `cd web && npm install && npm run build`. The build goes to `public/`, which is committed so the deploy needs no Node step. `npm run dev` gives a live-reloading page on :5173 that calls the API on :8000.

### BOM column mapping

Business systems name BOM columns differently: `Dwg No.`, `Assembly`, `Item Code`, `Component`, `Qty Per`, `Quantity`. `drawcheck/columns.py` works out which column is which:

1. **By name**, against a list of common synonyms. Lookalikes such as `Pos`, `Item`, `UOM` and `Level` are ignored.
2. **By contents**: a quantity column must hold numbers, and if no column is named like a quantity, the one numeric column left over is used.
3. **By AI, only if set up**: when `LLM_API_KEY` is set (any OpenAI-compatible endpoint, with `LLM_BASE_URL` and `LLM_MODEL`), fields still unmatched are sent to the model with the header names and 5 sample rows. Its answer is checked the same way, so a text column is never accepted as a quantity.

It also skips title or date rows above the headers in an Excel export, and reads semicolon-separated CSVs. Part number and quantity are required. In a multi-level BOM, a Parent column counts as the drawing number, the quantity is the one per parent, and a second quantity such as `Extended qty`, `Qty per conveyor` or `Total qty` is read as the quantity per top assembly. Drawing number, revision and description are optional: without a drawing number column, the BOM is checked against one drawing at a time, and without a revision column, the old-revision check is skipped.

On the web page, picking a BOM shows each field, the column matched to it and how it was matched, with a preview of the first rows. You can change any of them before running the check. `tests/test_columns.py` checks ERP-style, SAP-style and plain naming, an Excel file with title rows, a semicolon CSV with no revision column, and a correction made by hand: all give the same five flags.

### Put it online with Vercel

Import this repo in Vercel with **Root Directory** left as the repo root (not `web`) and **Framework Preset** set to **FastAPI**. Vercel may suggest `web` and Vite because it finds the React source there; that builds only the page, looks for a `dist` folder and fails. Vercel finds FastAPI in `requirements.txt`, runs the app from `app.py` as one Python function, and serves `public/` from its CDN. `vercel.json` sets a 60 second limit and keeps dev files out of the function.

Limits on the free plan: one check can upload up to **4.5 MB** in total (the page stops at 4 MB with a clear message), and a check must finish within 60 seconds. The 10 sample drawings are 40 KB together, so this only matters for large real drawings. The `Dockerfile` runs the same app anywhere without those limits.

API:

| Endpoint | What it does |
|---|---|
| `POST /api/bom/columns` | form field `bom`; returns its columns, a preview and the suggested mapping |
| `POST /api/check` | form fields `drawings` (one or more PDFs), `bom` (CSV, XLSX or XLS) and optional `mapping` (JSON, field to column); returns flags with evidence crops |
| `POST /api/check/sample` | runs the bundled sample set and scores it against the planted mistakes |
| `GET /api/sample.zip` | the sample drawings and BOM |

Uploaded files are checked in a temporary folder and deleted straight after; nothing is stored. A PDF that can't be read is reported and the rest are still checked.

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
drawcheck/bom.py           read the BOM (CSV or Excel), find the header row
drawcheck/columns.py       map the BOM's own column names to the fields the check needs
drawcheck/normalize.py     make part numbers, revisions and quantities comparable
drawcheck/graph.py         parts graph, read-only lookups, Neo4j export
drawcheck/checks.py        the mismatch rules
drawcheck/crops.py         cut the evidence row out of the drawing
drawcheck/review.py        review page with Accept / Reject
drawcheck/ask.py           offline question answering
drawcheck/agent.py         optional LangGraph agent with read-only tools
drawcheck/evaluate.py      precision and recall against planted mistakes
drawcheck/service.py       one call that runs everything and returns JSON
app.py                     entry point for Vercel and uvicorn
api/app.py                 FastAPI: upload endpoint, sample run, serves the page
public/                    the built React page
web/src/App.jsx            React page: upload, flag cards, review, export
vercel.json                Vercel function settings
Dockerfile                 page + API in one container
run_demo.py                runs everything from the command line
```

## Next steps

- Try the Azure reader on scanned drawings and report per-field accuracy.
- Save review decisions to a database and feed them back as labelled data.
- Load the graph into Neo4j and let the agent run read-only Cypher queries through an MCP tool.
