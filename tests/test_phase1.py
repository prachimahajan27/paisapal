from pathlib import Path

from app.extract import extract_fields
from app.importer import import_csv
from app.db import get_conn

FIXTURE = Path(__file__).parent / "fixtures" / "sample_statement.csv"


def test_bank_style_extraction():
    f = extract_fields("UPI-BLINKIT-blinkit@icici-ICIC0000001-412345678901-Payment")
    assert f == {"payee": "Blinkit", "upi_id": "blinkit@icici", "upi_ref": "412345678901"}


def test_gpay_style_extraction():
    f = extract_fields("Paid to RAMESH KUMAR  UPI Transaction ID: 412345678902")
    assert f["payee"] == "Ramesh Kumar"
    assert f["upi_ref"] == "412345678902"


def test_unknown_fallback():
    assert extract_fields("some random text")["payee"] == "UNKNOWN"


def test_import_is_idempotent(tmp_path):
    db = tmp_path / "t.db"
    ins1, skip1 = import_csv(FIXTURE, "HDFC", db)
    ins2, skip2 = import_csv(FIXTURE, "HDFC", db)
    assert (ins1, skip1) == (6, 0)
    assert (ins2, skip2) == (0, 6)
    conn = get_conn(db)
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 6
    assert conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE payee='UNKNOWN'"
    ).fetchone()[0] == 0
    # same payee, same amount, same day but different ref -> both kept
    assert conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE payee='Sarojini Stall 12'"
    ).fetchone()[0] == 2
