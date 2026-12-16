"""BOMs from different systems name their columns differently. Each of these
must give the same five flags as the sample BOM."""
import io
import json
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from api.app import app
from drawcheck.bom import load_table, read_bom
from drawcheck.columns import llm_mapping, suggest

DATA = Path(__file__).resolve().parent.parent / "data"
client = TestClient(app)
BASE = pd.read_csv(DATA / "bom.csv", dtype=str)

STYLES = {
    "erp": {"drawing_no": "Dwg No.", "drawing_rev": "Issue", "part_no": "Item Code",
            "description": "Item Description", "qty": "Quantity"},
    "sap": {"drawing_no": "Assembly", "drawing_rev": "Rev Level", "part_no": "Component",
            "description": "Component Description", "qty": "Qty Per"},
    "plain": {"drawing_no": "Drawing Number", "drawing_rev": "Revision", "part_no": "Part Number",
              "description": "Description", "qty": "QTY"},
}


def _renamed(style):
    df = BASE.rename(columns=STYLES[style])
    df.insert(0, "Pos", range(1, len(df) + 1))   # a balloon/position column must be ignored
    df["UOM"] = "EA"                                # unit of measure must not be taken as qty
    return df


def _flags(bom_bytes, name, mapping=None):
    files = [("drawings", (p.name, p.read_bytes(), "application/pdf"))
             for p in sorted((DATA / "drawings").glob("*.pdf"))]
    files.append(("bom", (name, bom_bytes, "application/octet-stream")))
    data = {"mapping": json.dumps(mapping)} if mapping else None
    res = client.post("/api/check", files=files, data=data)
    assert res.status_code == 200, res.text
    return sorted((f["drawing_no"], f["kind"]) for f in res.json()["flags"])


EXPECTED = _flags((DATA / "bom.csv").read_bytes(), "bom.csv")


def test_expected_has_five_flags():
    assert len(EXPECTED) == 5


def test_each_naming_style_is_mapped_by_rules(tmp_path):
    for style, names in STYLES.items():
        path = tmp_path / f"{style}.csv"
        _renamed(style).to_csv(path, index=False)
        got = suggest(load_table(path), use_llm=False)
        assert got["mapping"] == {"total_qty": None, **names}, style
        assert _flags(path.read_bytes(), path.name) == EXPECTED, style


def test_excel_with_title_rows_above_the_headers(tmp_path):
    path = tmp_path / "export.xlsx"
    df = _renamed("sap")
    with pd.ExcelWriter(path) as xl:
        pd.DataFrame([["Bill of materials export"], ["Printed 2026-12-16"]]).to_excel(
            xl, index=False, header=False)
        df.to_excel(xl, index=False, startrow=3)
    assert list(load_table(path).columns)[:3] == ["Pos", "Assembly", "Rev Level"]
    assert _flags(path.read_bytes(), path.name) == EXPECTED


def test_semicolon_csv_without_revision_column(tmp_path):
    path = tmp_path / "eu.csv"
    _renamed("erp").drop(columns=["Issue"]).to_csv(path, index=False, sep=";")
    got = suggest(load_table(path), use_llm=False)
    assert got["mapping"]["drawing_rev"] is None
    flags = _flags(path.read_bytes(), path.name)
    # Without revisions the stale-revision check can't run; the other four still fire.
    assert flags == [f for f in EXPECTED if f[1] != "stale_revision"]


def test_quantity_found_by_content_when_name_is_unknown(tmp_path):
    path = tmp_path / "odd.csv"
    _renamed("erp").rename(columns={"Quantity": "Menge"}).to_csv(path, index=False)
    got = suggest(load_table(path), use_llm=False)
    assert got["mapping"]["qty"] == "Menge" and got["method"]["qty"] == "content"


def test_person_can_correct_the_mapping(tmp_path):
    path = tmp_path / "x.csv"
    _renamed("erp").rename(columns={"Item Code": "Ref"}).to_csv(path, index=False)
    res = client.post("/api/bom/columns", files=[("bom", ("x.csv", path.read_bytes(), "text/csv"))])
    body = res.json()
    assert "part_no" in body["missing"] and "Ref" in body["columns"]
    mapping = {**body["mapping"], "part_no": "Ref"}
    assert _flags(path.read_bytes(), "x.csv", mapping) == EXPECTED


def test_unmapped_required_column_gives_a_clear_error(tmp_path):
    path = tmp_path / "x.csv"
    _renamed("erp").rename(columns={"Item Code": "Ref"}).to_csv(path, index=False)
    try:
        read_bom(path)
    except ValueError as exc:
        assert "part number" in str(exc) and "Ref" in str(exc)
    else:
        raise AssertionError("expected an error")


def test_ai_fallback_fills_only_what_is_missing_and_checks_its_answer(tmp_path):
    path = tmp_path / "x.csv"
    _renamed("erp").rename(columns={"Item Code": "Ref"}).to_csv(path, index=False)
    df = load_table(path)
    seen = {}

    def fake(prompt):
        seen["prompt"] = prompt
        return json.dumps({"part_no": "Ref", "qty": "Item Description"})

    got = llm_mapping(df, ["part_no", "qty"], {"Quantity"}, complete=fake)
    assert got == {"part_no": "Ref"}          # text column refused as a quantity
    assert '"Quantity"' not in seen["prompt"].split("Available columns:")[1].split("\n")[0]
    assert llm_mapping(df, ["part_no"], set(), complete=lambda p: "not json") == {}
    assert llm_mapping(df, ["part_no"], set(), complete=lambda p: '{"part_no": "Nope"}') == {}
