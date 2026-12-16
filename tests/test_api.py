from pathlib import Path

from fastapi.testclient import TestClient

from api.app import app

DATA = Path(__file__).resolve().parent.parent / "data"
client = TestClient(app)


def test_sample_run_catches_all_planted_mistakes():
    body = client.post("/api/check/sample").json()
    assert body["score"]["caught"] == body["score"]["planted"] == 5
    assert body["score"]["false_alarms"] == []
    assert all(f["crop"] for f in body["flags"])


def test_upload_matches_sample_run():
    files = [("drawings", (p.name, p.read_bytes(), "application/pdf"))
             for p in sorted((DATA / "drawings").glob("*.pdf"))]
    files.append(("bom", ("bom.csv", (DATA / "bom.csv").read_bytes(), "text/csv")))
    body = client.post("/api/check", files=files).json()
    assert body["summary"]["flags"] == 5
    assert body["summary"]["drawings"] == 10


def test_bad_bom_columns_give_a_clear_error():
    res = client.post("/api/check", files=[
        ("drawings", ("a.pdf", b"x", "application/pdf")),
        ("bom", ("bom.csv", b"a,b\n1,2\n", "text/csv"))])
    assert res.status_code == 422
    assert "Couldn't find the BOM column" in res.json()["detail"]


def test_unreadable_pdf_is_reported_not_fatal():
    res = client.post("/api/check", files=[
        ("drawings", ("broken.pdf", b"not a pdf", "application/pdf")),
        ("bom", ("bom.csv", (DATA / "bom.csv").read_bytes(), "text/csv"))])
    assert res.status_code == 200
    assert res.json()["errors"][0].startswith("broken.pdf")
