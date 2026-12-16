"""Web API for the drawing and BOM check.

    uvicorn api.app:app --reload

POST /api/bom/columns  read a BOM's headers and suggest which column is which
POST /api/check        upload drawing PDFs and one BOM file (CSV or Excel), plus the mapping
POST /api/check/sample run the checks on the bundled sample set
GET  /api/sample.zip   download the sample drawings and BOM to try uploading
The built React page lives in public/. On Vercel the CDN serves it; locally
this app serves it too, so one `uvicorn app:app` runs everything.
"""
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from drawcheck.bom import load_table
from drawcheck.columns import FIELDS, missing_required, suggest
from drawcheck.service import check_files

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
WEB = ROOT / "public"

MAX_FILES = 50
MAX_BYTES = 10 * 1024 * 1024     # per file (Vercel caps a whole request at 4.5 MB)
BOM_TYPES = {".csv", ".xlsx", ".xls"}

app = FastAPI(title="Drawing and BOM check")


def _ensure_samples():
    if not (DATA / "drawings").exists():
        import subprocess
        import sys
        subprocess.run([sys.executable, str(DATA / "generate_samples.py")], check=True)


def _safe_name(name, fallback):
    name = Path(name or fallback).name
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) or fallback


async def _save(upload: UploadFile, folder: Path, fallback: str) -> Path:
    data = await upload.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{upload.filename} is larger than 10 MB")
    path = folder / _safe_name(upload.filename, fallback)
    path.write_bytes(data)
    return path


@app.get("/api/health")
def health():
    return {"ok": True}


def _check_bom_type(bom: UploadFile):
    if Path(bom.filename or "").suffix.lower() not in BOM_TYPES:
        raise HTTPException(400, "The BOM must be a .csv, .xlsx or .xls file")


@app.post("/api/bom/columns")
async def bom_columns(bom: UploadFile = File(...)):
    """Headers, a short preview, and the suggested mapping, for the person to confirm."""
    _check_bom_type(bom)
    with tempfile.TemporaryDirectory() as tmp:
        path = await _save(bom, Path(tmp), "bom" + Path(bom.filename).suffix.lower())
        try:
            df = load_table(path)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except Exception:
            raise HTTPException(422, "Couldn't read that file as a table")
    found = suggest(df)
    return {
        "columns": [str(c) for c in df.columns],
        "preview": df.head(4).fillna("").astype(str).values.tolist(),
        "rows": len(df),
        "fields": [{"key": k, **v} for k, v in FIELDS.items()],
        "mapping": found["mapping"],
        "method": found["method"],
        "missing": missing_required(found["mapping"]),
    }


@app.post("/api/check")
async def check(drawings: list[UploadFile] = File(...), bom: UploadFile = File(...),
                mapping: str | None = Form(None)):
    if len(drawings) > MAX_FILES:
        raise HTTPException(400, f"Upload at most {MAX_FILES} drawings at a time")
    _check_bom_type(bom)
    chosen = None
    if mapping:
        try:
            chosen = {k: v for k, v in json.loads(mapping).items() if k in FIELDS}
        except (ValueError, AttributeError):
            raise HTTPException(400, "mapping must be a JSON object")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "drawings").mkdir()
        pdfs = []
        for i, up in enumerate(drawings):
            if Path(up.filename or "").suffix.lower() != ".pdf":
                raise HTTPException(400, f"{up.filename} is not a PDF")
            pdfs.append(await _save(up, tmp / "drawings", f"drawing_{i}.pdf"))
        bom_path = await _save(bom, tmp, "bom" + Path(bom.filename).suffix.lower())
        try:
            return check_files(pdfs, bom_path, mapping=chosen)
        except ValueError as exc:
            raise HTTPException(422, str(exc))


@app.post("/api/check/sample")
def check_sample():
    _ensure_samples()
    return check_files(sorted((DATA / "drawings").glob("*.pdf")), DATA / "bom.csv",
                       ground_truth=DATA / "ground_truth.json")


@app.get("/api/sample.zip")
def sample_zip():
    _ensure_samples()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted((DATA / "drawings").glob("*.pdf")):
            z.write(p, f"sample/drawings/{p.name}")
        z.write(DATA / "bom.csv", "sample/bom.csv")
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": "attachment; filename=drawing-bom-sample.zip"})


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB / "index.html")


# Locally, serve the rest of the built page. On Vercel the CDN does this.
if WEB.exists() and not os.environ.get("VERCEL"):
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")
