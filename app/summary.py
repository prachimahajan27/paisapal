"""Phase 5: monthly summary cache (debits only, self transfers excluded)."""
from app.db import get_conn, init_db

_LIVE = "direction='debit' AND COALESCE(category,'') != 'Self transfer'"


def refresh_summaries(db_path=None):
    init_db(db_path)
    conn = get_conn(db_path)
    with conn:
        conn.execute("DELETE FROM monthly_summary")
        conn.execute(
            f"INSERT INTO monthly_summary (month, category, total, count) "
            f"SELECT substr(txn_date,1,7), COALESCE(category,'Unreviewed'), ROUND(SUM(amount),2), COUNT(*) "
            f"FROM transactions WHERE {_LIVE} GROUP BY 1, 2")
    conn.close()


def get_monthly_summary(month, db_path=None):
    init_db(db_path)
    conn = get_conn(db_path)
    live = conn.execute(
        f"SELECT COUNT(*) FROM transactions WHERE {_LIVE} AND substr(txn_date,1,7)=?", (month,)).fetchone()[0]
    cached = conn.execute(
        "SELECT COALESCE(SUM(count),0) FROM monthly_summary WHERE month=?", (month,)).fetchone()[0]
    conn.close()
    if live != cached:                       # cache is stale (e.g. rows imported without classify)
        refresh_summaries(db_path)
    conn = get_conn(db_path)
    rows = conn.execute(
        "SELECT category, total, count FROM monthly_summary WHERE month=? ORDER BY total DESC", (month,)).fetchall()
    conn.close()
    return {"month": month,
            "total": round(sum(r["total"] for r in rows), 2),
            "count": sum(r["count"] for r in rows),
            "by_category": [{"name": r["category"], "total": r["total"], "count": r["count"]} for r in rows]}
