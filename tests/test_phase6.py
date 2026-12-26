import sqlite3

from app import backup as backup_mod
from app.db import get_conn
from app.demo_data import build


def test_demo_db_is_realistic(tmp_path):
    db = tmp_path / "demo.db"
    s = build(db)
    assert s["total"] > 80 and s["auto_pct"] >= 85 and s["unreviewed"] >= 2
    c = get_conn(db)
    assert c.execute("SELECT COUNT(*) FROM transactions WHERE category='Commute (going)'").fetchone()[0] >= 20
    assert c.execute("SELECT COUNT(DISTINCT txn_date) FROM transactions WHERE category='Shopping burst'").fetchone()[0] >= 2
    assert c.execute("SELECT COUNT(*) FROM transactions WHERE category='Self transfer'").fetchone()[0] == 4
    # re-building gives identical data (seeded)
    assert build(db)["total"] == s["total"]


def test_backup_copies_data(tmp_path, monkeypatch):
    db = tmp_path / "upi.db"
    build(db)
    monkeypatch.setattr(backup_mod.db, "DB_PATH", db)
    dest = backup_mod.backup(tmp_path / "bk")
    n = sqlite3.connect(dest).execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    assert n == get_conn(db).execute("SELECT COUNT(*) FROM transactions").fetchone()[0] > 0
