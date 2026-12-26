"""Phase 3: query tools. Plain functions, no LLM. All totals are computed here in SQL."""
from app.classify import DEFAULT_SETTINGS, classify_all, load_settings
from app.db import get_conn, init_db
from app.extract import norm_key


def _filters(month=None, start_date=None, end_date=None, merchant=None,
             category=None, payee=None, direction="debit", include_self=False):
    w, p = [], []
    if direction in ("debit", "credit"):
        w.append("direction=?"); p.append(direction)
    if month:
        w.append("substr(txn_date,1,7)=?"); p.append(month)
    if start_date:
        w.append("txn_date>=?"); p.append(start_date)
    if end_date:
        w.append("txn_date<=?"); p.append(end_date)
    if merchant:
        k = f"%{norm_key(merchant)}%"
        w.append("(payee_key LIKE ? OR REPLACE(LOWER(COALESCE(merchant,'')),' ','') LIKE ?)")
        p += [k, k]
    if category:
        w.append("LOWER(COALESCE(category,'unreviewed')) LIKE ?"); p.append(f"%{category.lower()}%")
    if payee:
        w.append("payee_key LIKE ?"); p.append(f"%{norm_key(payee)}%")
    if not include_self:
        w.append("COALESCE(category,'') != 'Self transfer'")
    return (" WHERE " + " AND ".join(w)) if w else "", p


GROUPS = {
    "merchant": "COALESCE(merchant, payee)",
    "category": "COALESCE(category, 'Unreviewed')",
    "payee": "payee",
    "day": "txn_date",
    "month": "substr(txn_date,1,7)",
}


def get_spend(month=None, start_date=None, end_date=None, merchant=None, category=None,
              payee=None, direction="debit", group_by=None, include_self=False, db_path=None):
    where, params = _filters(month, start_date, end_date, merchant, category, payee, direction, include_self)
    conn = get_conn(db_path)
    row = conn.execute(f"SELECT COALESCE(SUM(amount),0) t, COUNT(*) n FROM transactions{where}", params).fetchone()
    out = {"total": round(row["t"], 2), "count": row["n"], "direction": direction,
           "filters": {k: v for k, v in dict(month=month, start_date=start_date, end_date=end_date,
                       merchant=merchant, category=category, payee=payee).items() if v}}
    if group_by in GROUPS:
        g = GROUPS[group_by]
        order = "g" if group_by in ("day", "month") else "total DESC"
        rows = conn.execute(
            f"SELECT {g} g, ROUND(SUM(amount),2) total, COUNT(*) n FROM transactions{where} GROUP BY g ORDER BY {order} LIMIT 20",
            params).fetchall()
        out["breakdown"] = [{"name": r["g"], "total": r["total"], "count": r["n"]} for r in rows]
    conn.close()
    return out


def list_transactions(month=None, start_date=None, end_date=None, merchant=None, category=None,
                      payee=None, direction="debit", limit=25, include_self=False, db_path=None):
    where, params = _filters(month, start_date, end_date, merchant, category, payee, direction, include_self)
    limit = max(1, min(int(limit), 100))
    conn = get_conn(db_path)
    rows = conn.execute(
        f"SELECT txn_date, txn_time, amount, direction, payee, COALESCE(merchant,'') merchant, "
        f"COALESCE(category,'Unreviewed') category, source_bank, review_status "
        f"FROM transactions{where} ORDER BY txn_date DESC, txn_time DESC LIMIT ?", params + [limit]).fetchall()
    conn.close()
    return {"count": len(rows), "transactions": [dict(r) for r in rows]}


def tag_payee(payee, label, category=None, db_path=None):
    """Save 'this payee is <label>' and apply it to ALL months."""
    init_db(db_path)
    conn = get_conn(db_path)
    q = norm_key(payee)
    if not q:
        return {"status": "error", "message": "empty payee"}
    cands = conn.execute(
        "SELECT payee, payee_key, COUNT(*) n, ROUND(SUM(amount),2) total FROM transactions "
        "WHERE payee_key LIKE ? GROUP BY payee_key ORDER BY n DESC", (f"%{q}%",)).fetchall()
    exact = [c for c in cands if c["payee_key"] == q]
    chosen = exact or (cands if len(cands) == 1 else None)
    if not cands:
        conn.close()
        return {"status": "not_found", "message": f"No payee matching '{payee}'."}
    if chosen is None:
        conn.close()
        return {"status": "ambiguous", "candidates": [dict(c) for c in cands[:8]]}
    key = chosen[0]["payee_key"]
    cat = category or label
    with conn:
        conn.execute("INSERT OR REPLACE INTO payee_mappings (match_key, label, category) VALUES (?,?,?)",
                     (key, label, cat))
        cur = conn.execute(
            "UPDATE transactions SET category=?, merchant=?, review_status='confirmed' WHERE payee_key=?",
            (cat, label, key))
    conn.close()
    from app.summary import refresh_summaries
    refresh_summaries(db_path)
    return {"status": "saved", "payee": chosen[0]["payee"], "label": label,
            "category": cat, "rows_updated": cur.rowcount}


def get_unreviewed_days(month=None, limit=10, db_path=None):
    conn = get_conn(db_path)
    w, p = "direction='debit' AND review_status='unreviewed'", []
    if month:
        w += " AND substr(txn_date,1,7)=?"; p.append(month)
    days = conn.execute(
        f"SELECT txn_date, COUNT(*) n, ROUND(SUM(amount),2) total FROM transactions WHERE {w} "
        f"GROUP BY txn_date ORDER BY txn_date DESC LIMIT ?", p + [int(limit)]).fetchall()
    out = []
    for d in days:
        pay = conn.execute(
            f"SELECT payee, ROUND(SUM(amount),2) amt FROM transactions WHERE {w} AND txn_date=? "
            f"GROUP BY payee ORDER BY amt DESC LIMIT 3", p + [d["txn_date"]]).fetchall()
        out.append({"date": d["txn_date"], "count": d["n"], "total": d["total"],
                    "top_payees": [x["payee"] for x in pay]})
    conn.close()
    return {"days": out}


def compare_months(month_a, month_b, group_by="category", db_path=None):
    a = get_spend(month=month_a, group_by=group_by, db_path=db_path)
    b = get_spend(month=month_b, group_by=group_by, db_path=db_path)
    da = {x["name"]: x["total"] for x in a.get("breakdown", [])}
    db_ = {x["name"]: x["total"] for x in b.get("breakdown", [])}
    rows = []
    for name in sorted(set(da) | set(db_)):
        x, y = da.get(name, 0.0), db_.get(name, 0.0)
        rows.append({"name": name, month_a: x, month_b: y, "change": round(y - x, 2)})
    rows.sort(key=lambda r: -abs(r["change"]))
    return {"group_by": group_by, month_a: a["total"], month_b: b["total"],
            "change": round(b["total"] - a["total"], 2), "rows": rows}


def get_data_overview(db_path=None):
    conn = get_conn(db_path)
    r = conn.execute("SELECT COUNT(*) n, MIN(txn_date) a, MAX(txn_date) b FROM transactions").fetchone()
    months = conn.execute("SELECT substr(txn_date,1,7) m, COUNT(*) n FROM transactions GROUP BY m ORDER BY m").fetchall()
    unrev = conn.execute("SELECT COUNT(*) FROM transactions WHERE review_status='unreviewed' AND direction='debit'").fetchone()[0]
    conn.close()
    return {"transactions": r["n"], "first_date": r["a"], "last_date": r["b"],
            "months": {m["m"]: m["n"] for m in months}, "unreviewed_payments": unrev}


def set_setting(key, value, db_path=None):
    if key not in DEFAULT_SETTINGS:
        return {"status": "error", "message": f"Unknown setting. Allowed: {list(DEFAULT_SETTINGS)}"}
    init_db(db_path)
    conn = get_conn(db_path)
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", (key, str(value)))
    conn.close()
    stats = classify_all(db_path)
    return {"status": "saved", "key": key, "value": str(value), "reclassified": stats["total"]}
