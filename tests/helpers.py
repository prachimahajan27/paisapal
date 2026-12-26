from app.classify import classify_all
from app.importer import insert_rows

_n = [0]


def row(date, time, amount, payee, direction="debit", bank="HDFC-5074"):
    _n[0] += 1
    return {"txn_date": date, "txn_time": time, "amount": amount, "direction": direction,
            "narration": f"Paid to {payee}", "payee": payee, "upi_id": None,
            "upi_ref": f"{600000000000 + _n[0]}", "source_bank": bank}


NOV = [
    row("2026-11-02", "18:00", 457.59, "Zomato"),
    row("2026-11-02", "19:00", 500, "PALAKGUPTA"),
    row("2026-11-03", "12:37", 40, "RAMESHKUMAR"),           # Tue, in window -> commute
    row("2026-11-04", "12:50", 60, "SURESHKUMAR"),           # Wed -> commute
    row("2026-11-04", "14:42", 614.50, "ZomatoMediaPrivateLimited"),
    row("2026-11-05", "14:18", 246, "ZEPTOMARKETPLACEPRIVATELIMITED"),
    row("2026-11-07", "11:10", 150, "ANITAKUMARI"),          # Saturday burst (5 x 150)
    row("2026-11-07", "11:40", 150, "SEEMADEVI"),
    row("2026-11-07", "12:30", 150, "POOJASINGH"),
    row("2026-11-07", "13:15", 150, "RITUSHARMA"),
    row("2026-11-07", "15:20", 150, "MEENAGUPTA"),
    row("2026-11-08", "10:00", 50, "RAVISHARMA", "credit"),
    row("2026-11-09", "09:00", 5000, "PRACHIMAHAJAN", bank="JK-1234"),  # self transfer
    row("2026-11-10", "20:00", 349, "Blinkit"),
]
OCT = [
    row("2026-10-10", "13:00", 300, "Zomato"),
    row("2026-10-12", "21:00", 200, "Blinkit"),
]


def make_db(tmp_path, extra=()):
    db = tmp_path / "t.db"
    insert_rows(NOV + OCT + list(extra), None, db)
    from app.db import get_conn
    c = get_conn(db)
    with c:
        c.execute("INSERT OR REPLACE INTO settings (key,value) VALUES ('self_names','prachimahajan')")
    c.close()
    classify_all(db)
    return db
