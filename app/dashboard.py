"""Read-models for the web UI (dashboard, payments table, review queue)."""
from datetime import date

from app.db import get_conn

_SPEND = "direction='debit' AND COALESCE(category,'') != 'Self transfer'"


def _prev_month(month):
    y, m = int(month[:4]), int(month[5:7])
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def list_categories(db_path=None):
    conn = get_conn(db_path)
    rows = conn.execute(
        "SELECT COALESCE(category,'Unlabelled') c, COUNT(*) n FROM transactions GROUP BY c ORDER BY n DESC").fetchall()
    conn.close()
    return [{"name": r["c"], "count": r["n"]} for r in rows]


def month_overview(month, db_path=None):
    conn = get_conn(db_path)
    q = lambda sql, *p: conn.execute(sql, p)
    row = q(f"SELECT COALESCE(SUM(amount),0) t, COUNT(*) n FROM transactions WHERE {_SPEND} AND substr(txn_date,1,7)=?", month).fetchone()
    prev_m = _prev_month(month)
    prev = q(f"SELECT COALESCE(SUM(amount),0) t, COUNT(*) n FROM transactions WHERE {_SPEND} AND substr(txn_date,1,7)=?", prev_m).fetchone()
    received = q("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE direction='credit' AND COALESCE(category,'')!='Self transfer' AND substr(txn_date,1,7)=?", month).fetchone()[0]
    moved = q("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE direction='debit' AND category='Self transfer' AND substr(txn_date,1,7)=?", month).fetchone()[0]
    days = q(f"SELECT txn_date d, ROUND(SUM(amount),2) t, COUNT(*) n, "
             f"SUM(CASE WHEN review_status='unreviewed' THEN 1 ELSE 0 END) u "
             f"FROM transactions WHERE {_SPEND} AND substr(txn_date,1,7)=? GROUP BY txn_date ORDER BY txn_date", month).fetchall()
    cats = q(f"SELECT COALESCE(category,'Unlabelled') c, ROUND(SUM(amount),2) t, COUNT(*) n FROM transactions "
             f"WHERE {_SPEND} AND substr(txn_date,1,7)=? GROUP BY c ORDER BY t DESC", month).fetchall()
    tops = q(f"SELECT COALESCE(merchant,payee) p, ROUND(SUM(amount),2) t, COUNT(*) n FROM transactions "
             f"WHERE {_SPEND} AND substr(txn_date,1,7)=? GROUP BY COALESCE(merchant,payee_key) ORDER BY t DESC LIMIT 8", month).fetchall()
    un = q(f"SELECT COUNT(*) n, COALESCE(SUM(amount),0) t FROM transactions WHERE {_SPEND} AND review_status='unreviewed' AND substr(txn_date,1,7)=?", month).fetchone()
    conn.close()
    return {
        "month": month, "prev_month": prev_m,
        "total": round(row["t"], 2), "count": row["n"],
        "prev_total": round(prev["t"], 2), "prev_count": prev["n"],
        "received": round(received, 2), "moved_between_accounts": round(moved, 2),
        "days": [{"date": d["d"], "total": d["t"], "count": d["n"], "unlabelled": d["u"]} for d in days],
        "by_category": [{"name": c["c"], "total": c["t"], "count": c["n"]} for c in cats],
        "top_payees": [{"name": t["p"], "total": t["t"], "count": t["n"]} for t in tops],
        "unlabelled": {"count": un["n"], "total": round(un["t"], 2)},
    }


def search_transactions(month=None, category=None, q=None, direction="debit", day=None,
                        include_self=False, limit=50, offset=0, db_path=None):
    w, p = [], []
    if direction in ("debit", "credit"):
        w.append("direction=?"); p.append(direction)
    if month:
        w.append("substr(txn_date,1,7)=?"); p.append(month)
    if day:
        w.append("txn_date=?"); p.append(day)
    if category:
        if category == "Unlabelled":
            w.append("category IS NULL")
        else:
            w.append("category=?"); p.append(category)
    if q:
        w.append("(LOWER(payee) LIKE ? OR LOWER(COALESCE(merchant,'')) LIKE ?)")
        p += [f"%{q.lower()}%"] * 2
    if not include_self and category != "Self transfer":
        w.append("COALESCE(category,'') != 'Self transfer'")
    where = (" WHERE " + " AND ".join(w)) if w else ""
    limit, offset = max(1, min(int(limit), 200)), max(0, int(offset))
    conn = get_conn(db_path)
    tot = conn.execute(f"SELECT COUNT(*) n, COALESCE(SUM(amount),0) t FROM transactions{where}", p).fetchone()
    rows = conn.execute(
        f"SELECT id, txn_date, txn_time, amount, direction, payee, merchant, category, source_bank, review_status "
        f"FROM transactions{where} ORDER BY txn_date DESC, txn_time DESC LIMIT ? OFFSET ?", p + [limit, offset]).fetchall()
    conn.close()
    return {"total_count": tot["n"], "total_amount": round(tot["t"], 2), "limit": limit, "offset": offset,
            "rows": [dict(r) for r in rows]}


def unreviewed_payees(db_path=None):
    conn = get_conn(db_path)
    rows = conn.execute(
        "SELECT payee, COUNT(*) n, ROUND(SUM(amount),2) total, MIN(amount) lo, MAX(amount) hi, "
        "MAX(txn_date) last_date, MIN(txn_time) t_min, MAX(txn_time) t_max, GROUP_CONCAT(DISTINCT source_bank) banks "
        "FROM transactions WHERE review_status='unreviewed' AND direction='debit' "
        "GROUP BY payee_key ORDER BY total DESC").fetchall()
    conn.close()
    return [{"payee": r["payee"], "count": r["n"], "total": r["total"], "min_amount": r["lo"],
             "max_amount": r["hi"], "last_date": r["last_date"], "earliest_time": r["t_min"],
             "latest_time": r["t_max"], "accounts": r["banks"]} for r in rows]


def chat_history(limit=50, db_path=None):
    conn = get_conn(db_path)
    rows = conn.execute("SELECT role, content FROM chat_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def clear_chat(db_path=None):
    conn = get_conn(db_path)
    with conn:
        conn.execute("DELETE FROM chat_history")
    conn.close()
