"""Build a FAKE database for demos / Reels.   python -m app.demo_data
Then run:  UPI_DB_PATH=data/demo.db streamlit run app/ui.py
All names and numbers are invented (seeded, so identical every run).
"""
import random
from datetime import date, timedelta

from app.classify import classify_all
from app.db import get_conn, init_db
from app.importer import insert_rows

DEMO_PATH = "data/demo.db"
DRIVERS = ["RAMESH YADAV", "SURESH PAL", "MOHAN LAL", "DEEPAK RANA", "ANIL MEHRA"]
STALLS = ["KAMLA DEVI", "SEEMA ARORA", "POOJA NAGPAL", "RITU SETHI", "MEENA KOHLI", "NEHA BATRA", "ASHA GILL"]
ORDERS = [("Zomato", 180, 650), ("Swiggy", 150, 600), ("Blinkit", 120, 900), ("Zepto", 100, 700),
          ("Myntra", 600, 2500), ("Uber India Systems Private Limited", 120, 450)]
_n = [700000000000]


def _row(d, hh, mm, amount, payee, direction="debit", bank="HDFC-1234"):
    _n[0] += 1
    return {"txn_date": d.isoformat(), "txn_time": f"{hh:02d}:{mm:02d}", "amount": float(amount),
            "direction": direction, "narration": f"Paid to {payee}", "payee": payee,
            "upi_id": None, "upi_ref": str(_n[0]), "source_bank": bank}


def generate(months=((2026, 10), (2026, 11))):
    rnd = random.Random(42)
    rows = []
    for y, m in months:
        d, last = date(y, m, 1), None
        rows.append(_row(d, 9, 5, 15000, "ANITA SHARMA", bank="HDFC-1234"))            # rent, left untagged
        rows.append(_row(d + timedelta(days=4), 22, 10, 25000, "Self transfer to Demo Bank 5678", bank="HDFC-1234"))
        rows.append(_row(d + timedelta(days=17), 22, 14, 10000, "Self transfer to Demo Bank 5678", bank="HDFC-1234"))
        rows.append(_row(d + timedelta(days=9), 18, 30, 500, "ARJUN MALIK", "credit"))
        saturdays = 0
        while d.month == m:
            if d.weekday() < 5:
                if rnd.random() < 0.85:                                                  # commute payment
                    rows.append(_row(d, 12, rnd.randint(5, 55), rnd.choice([40, 50, 60]), rnd.choice(DRIVERS)))
                if rnd.random() < 0.5:
                    name, lo, hi = rnd.choice(ORDERS)
                    rows.append(_row(d, rnd.randint(19, 22), rnd.randint(0, 59), rnd.randint(lo, hi), name,
                                     bank=rnd.choice(["HDFC-1234", "Demo-5678"])))
            elif d.weekday() == 5:
                saturdays += 1
                if saturdays % 2 == 0:                                                   # shopping trip
                    for i in range(rnd.randint(5, 8)):
                        rows.append(_row(d, 11 + i // 2, rnd.randint(0, 59), rnd.choice([100, 150, 200, 250, 300]),
                                         rnd.choice(STALLS), bank="Demo-5678"))
            d += timedelta(days=1)
        rows.append(_row(date(y, m, 14), 20, 15, 1850, "RAHUL VERMA"))                   # unknown person, evening
        rows.append(_row(date(y, m, 23), 16, 40, 760, "SUNITA BHATIA"))
    return rows


def build(db_path=DEMO_PATH):
    from pathlib import Path
    Path(db_path).unlink(missing_ok=True)
    init_db(db_path)
    insert_rows(generate(), None, db_path)
    conn = get_conn(db_path)
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('self_names','demo user')")
    conn.close()
    return classify_all(db_path)


if __name__ == "__main__":
    s = build()
    print(f"Demo DB at {DEMO_PATH}: {s['total']} rows, auto-tagged {s['auto_pct']}%, unreviewed {s['unreviewed']}")
    print("Run:  UPI_DB_PATH=data/demo.db streamlit run app/ui.py")
