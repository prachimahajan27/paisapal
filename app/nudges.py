"""Phase 5 (slice): nudges about unknown days + the workday cab rule."""
from app import queries
from app.classify import load_settings
from app.db import get_conn


def get_nudges(max_days=5, db_path=None):
    nudges = []
    for d in queries.get_unreviewed_days(limit=max_days, db_path=db_path)["days"]:
        nudges.append(
            f"{d['date']}: {d['count']} unreviewed payment(s) worth ₹{d['total']:,.2f} "
            f"(top: {', '.join(d['top_payees'])}). Who were these to?")
    conn = get_conn(db_path)
    label = load_settings(conn)["commute_label"]
    # Workday rule: flag weekdays with 2+ cab-like payments in the window; weekdays with none are ignored.
    for r in conn.execute(
        "SELECT txn_date, COUNT(*) n, GROUP_CONCAT(payee, ', ') p FROM transactions "
        "WHERE category=? AND direction='debit' GROUP BY txn_date HAVING n>=2 ORDER BY txn_date DESC LIMIT ?",
        (label, max_days)):
        nudges.append(f"{r['txn_date']}: {r['n']} cab-like payments in the commute window ({r['p']}). "
                      "You usually pay once going - is one of these something else?")
    conn.close()
    return nudges
