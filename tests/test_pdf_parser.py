from app.importer import insert_rows
from app.pdf_parser import parse_text
from app.db import get_conn

# Fake names, same layout as the real GPay text (spaces stripped).
SAMPLE = """Transaction statement
Date&time Transactiondetails Amount
01Nov,2026 PaidtoZomato ₹457.59
05:59PM UPITransactionID:630591500520
PaidbyHDFCBank5074
01Nov,2026 PaidtoASHAVERMA ₹500
07:00PM UPITransactionID:630592831717
PaidbyHDFCBank5074
04Nov,2026 PaidtoZEPTOMARKETPLACEPRIVATELIMITED ₹3,000.50
12:37AM UPITransactionID:630802730152
PaidbyJammuandKashmirBank1234
05Nov,2026 ReceivedfromRAVISHARMA ₹50
10:12PM UPITransactionID:630977064335
CreditedtoHDFCBank5074
Note:ThisstatementreflectspaymentsmadebyyouontheGooglePayapp.
Page1of13
06Nov,2026 Paid to Blinkit ₹99
09:05 AM UPI Transaction ID: 630977064999
Paid by HDFC Bank 5074
"""


def test_parse_counts_and_fields():
    rows = parse_text(SAMPLE)
    assert len(rows) == 5
    a = rows[0]
    assert (a["txn_date"], a["txn_time"], a["amount"]) == ("2026-11-01", "17:59", 457.59)
    assert a["payee"] == "Zomato" and a["upi_ref"] == "630591500520"
    assert a["source_bank"] == "HDFC-5074" and a["direction"] == "debit"
    assert rows[2]["amount"] == 3000.50 and rows[2]["source_bank"] == "JK-1234"
    assert rows[2]["txn_time"] == "00:37"
    assert rows[3]["direction"] == "credit"
    assert rows[4]["payee"] == "Blinkit"  # spaced variant also works


def test_pdf_rows_import_idempotently(tmp_path):
    db = tmp_path / "p.db"
    rows = parse_text(SAMPLE)
    assert insert_rows(rows, None, db) == (5, 0)
    assert insert_rows(rows, None, db) == (0, 5)
    n = get_conn(db).execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    assert n == 5
