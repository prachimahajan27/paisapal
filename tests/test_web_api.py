import pytest

pytest.importorskip("httpx")
from fastapi.testclient import TestClient

from app import db as dbmod
from app.demo_data import build


@pytest.fixture()
def client(tmp_path, monkeypatch):
    path = tmp_path / "demo.db"
    build(path)
    monkeypatch.setattr(dbmod, "DB_PATH", path)
    from app.api import app
    return TestClient(app)


def test_status_and_page(client):
    s = client.get("/api/status").json()
    assert s["transactions"] > 80 and s["demo"] is True and "2026-11" in s["months"]
    assert "Khata" in client.get("/").text


def test_overview_matches_queries(client):
    from app import queries
    o = client.get("/api/overview", params={"month": "2026-11"}).json()
    assert o["total"] == queries.get_spend(month="2026-11")["total"]
    assert sum(c["total"] for c in o["by_category"]) == pytest.approx(o["total"], abs=0.01)
    assert sum(d["total"] for d in o["days"]) == pytest.approx(o["total"], abs=0.01)
    assert o["prev_month"] == "2026-10" and o["prev_total"] > 0 and o["moved_between_accounts"] == 35000.0


def test_transactions_filters_and_paging(client):
    r = client.get("/api/transactions", params={"month": "2026-11", "category": "Commute (going)", "limit": 5}).json()
    assert r["total_count"] >= 10 and len(r["rows"]) == 5
    r2 = client.get("/api/transactions", params={"month": "2026-11", "category": "Commute (going)", "limit": 5, "offset": 5}).json()
    assert r2["rows"][0]["id"] != r["rows"][0]["id"]
    assert client.get("/api/transactions", params={"q": "zomato"}).json()["total_count"] >= 1
    assert client.get("/api/transactions", params={"category": "Unlabelled", "month": "2026-11"}).json()["total_count"] == 3
    d = client.get("/api/transactions", params={"day": "2026-11-01"}).json()
    assert all(x["txn_date"] == "2026-11-01" for x in d["rows"])


def test_review_and_tag_flow(client):
    names = [p["payee"] for p in client.get("/api/review").json()["payees"]]
    assert "ANITA SHARMA" in names
    r = client.post("/api/tag", json={"payee": "ANITA SHARMA", "label": "Rent"})
    assert r.status_code == 200 and r.json()["rows_updated"] == 2     # Oct + Nov
    assert "ANITA SHARMA" not in [p["payee"] for p in client.get("/api/review").json()["payees"]]
    o = client.get("/api/overview", params={"month": "2026-11"}).json()
    assert any(c["name"] == "Rent" and c["total"] == 15000 for c in o["by_category"])
    assert client.post("/api/tag", json={"payee": "NOBODY HERE", "label": "x"}).status_code == 409


def test_settings_chat_errors_and_delete(client, monkeypatch):
    assert client.get("/api/settings").json()["commute_max_amount"] == "150"
    assert client.post("/api/settings", json={"key": "commute_max_amount", "value": "100"}).status_code == 200
    assert client.post("/api/settings", json={"key": "bogus", "value": "1"}).status_code == 400
    assert client.post("/api/chat", json={"message": "  "}).status_code == 400
    from app import assistant, llm
    def boom(*a, **k): raise llm.LLMError("quota hit")
    monkeypatch.setattr(assistant, "chat", boom)
    r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 503 and "quota" in r.json()["detail"]
    assert client.delete("/api/data").status_code == 400
    assert client.delete("/api/data", params={"confirm": "DELETE"}).status_code == 200
    assert client.get("/api/status").json()["transactions"] == 0


def test_upload_csv(client, tmp_path, monkeypatch):
    from app import ingest
    monkeypatch.setattr(ingest, "UPLOAD_DIR", tmp_path / "up")
    csv = b"Date,Narration,Withdrawal Amt.,Deposit Amt.\n03/12/2026,UPI-BLINKIT-blinkit@icici-ICIC0000001-412345678999-Payment,100.00,\n"
    r = client.post("/api/upload", files=[("files", ("s.csv", csv, "text/csv")), ("files", ("x.txt", b"hi", "text/plain"))]).json()
    assert r["results"][0]["inserted"] == 1 and "error" in r["results"][1]
