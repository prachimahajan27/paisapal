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


REAL_LAYOUT = """05 Nov, 2026 Paid to Abhinav Test ₹10,691
10:18 PM UPI Transaction ID: 630977129692
Paid by HDFC Bank 5074
05 Nov, 2026 Self transfer to Jammu & Kashmir Bank 0208 ₹20,000
10:20 PM UPI Transaction ID: 630977202018
Paid by HDFC Bank 5074
10 Nov, 2026 Paid to APPLE MEDIA SERVICES ₹219
12:48 AM UPI Transaction ID: 10444667
Paid by Jammu & Kashmir Bank 0208
15 Nov, 2026 Received from Test Person ₹50
06:10 PM UPI Transaction ID: 132900543575
Paid to HDFC Bank 5074
15 Nov, 2026 Paid to Md Test Alam ₹1,000
06:35 PM UPI Transaction ID: 631938913765
Paid by HDFC Bank 5074
28 Nov, 2026 Self transfer to HDFC Bank 5074 ₹2,000
04:38 PM UPI Transaction ID: 133464970042
Paid by Jammu & Kashmir Bank 0208
28 Nov, 2026 Paid to UBER INDIA SYSTEMS PRIVATE LIMITED ₹51.30
04:40 PM UPI Transaction ID: 633320976940
Paid by HDFC Bank 5074
Note: This statement reflects payments made by you on the Google Pay app.
"""


def test_real_layout_self_transfers_credits_and_short_refs():
    rows = parse_text(REAL_LAYOUT)
    assert len(rows) == 7
    by_ref = {r["upi_ref"]: r for r in rows}
    s = by_ref["630977202018"]
    assert s["payee"] == "Self transfer to Jammu & Kashmir Bank 0208"
    assert (s["amount"], s["direction"], s["source_bank"]) == (20000.0, "debit", "HDFC-5074")
    assert by_ref["133464970042"]["source_bank"] == "JK-0208"
    a = by_ref["10444667"]
    assert (a["payee"], a["amount"], a["source_bank"]) == ("APPLE MEDIA SERVICES", 219.0, "JK-0208")
    c = by_ref["132900543575"]
    assert (c["direction"], c["amount"], c["source_bank"]) == ("credit", 50.0, "HDFC-5074")
    d = by_ref["631938913765"]          # must NOT be swallowed by the credit above
    assert (d["direction"], d["amount"], d["payee"]) == ("debit", 1000.0, "Md Test Alam")
    assert by_ref["630977129692"]["source_bank"] == "HDFC-5074"   # not polluted by next entry
    sent = sum(r["amount"] for r in rows if r["direction"] == "debit" and not r["payee"].startswith("Self"))
    assert round(sent, 2) == round(10691 + 219 + 1000 + 51.30, 2)
