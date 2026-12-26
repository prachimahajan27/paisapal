"""Tuning report for Phase 2.   python -m app.review"""
from datetime import datetime

from app.classify import is_person_like, load_settings
from app.db import get_conn


def main(db_path=None):
    conn = get_conn(db_path)
    s = load_settings(conn)

    print("=== 1. UNREVIEWED debits by payee (tag these in chat once, applies to all months) ===")
    rows = conn.execute(
        "SELECT payee, COUNT(*) n, ROUND(SUM(amount),2) total, MIN(amount) lo, MAX(amount) hi, "
        "GROUP_CONCAT(DISTINCT source_bank) banks FROM transactions "
        "WHERE review_status='unreviewed' AND direction='debit' GROUP BY payee_key ORDER BY total DESC"
    ).fetchall()
    for r in rows:
        print(f"  {r['payee'][:34]:34} x{r['n']:<2} total {r['total']:>10,.2f}  "
              f"range {r['lo']:g}-{r['hi']:g}  {r['banks']}")

    print(f"\n=== 2. Commute candidates: weekday, 11:00-15:00, <=500, person-like payee "
          f"(current rule: {s['commute_start']}-{s['commute_end']}, <= Rs{s['commute_max_amount']}) ===")
    cand = conn.execute(
        "SELECT txn_date, txn_time, amount, payee, payee_key, COALESCE(category,'-') c FROM transactions "
        "WHERE direction='debit' AND txn_time BETWEEN '11:00' AND '15:00' AND amount<=500 "
        "AND payee NOT LIKE 'Self transfer%' ORDER BY txn_date, txn_time").fetchall()
    n = 0
    for r in cand:
        d = datetime.strptime(r["txn_date"], "%Y-%m-%d")
        if d.weekday() < 5 and is_person_like(r["payee_key"]):
            n += 1
            print(f"  {r['txn_date']} {d.strftime('%a')} {r['txn_time']}  Rs{r['amount']:>6g}  "
                  f"{r['payee'][:28]:28} -> {r['c']}")
    if not n:
        print("  (none)")

    print(f"\n=== 3. Burst days (>= {s['burst_min_count']} small unmapped payments/day) ===")
    for r in conn.execute(
        "SELECT txn_date, COUNT(*) n, ROUND(SUM(amount),2) t FROM transactions WHERE category=? "
        "GROUP BY txn_date ORDER BY txn_date", (s["burst_label"],)):
        d = datetime.strptime(r["txn_date"], "%Y-%m-%d")
        pay = [x["payee"][:14] for x in conn.execute(
            "SELECT payee FROM transactions WHERE category=? AND txn_date=? LIMIT 4",
            (s["burst_label"], r["txn_date"]))]
        print(f"  {r['txn_date']} {d.strftime('%a')}  {r['n']:>2} payments  Rs{r['t']:>9,.2f}   e.g. {', '.join(pay)}")

    print("\n=== 4. Amount/time pattern of ALL weekday 11:00-15:00 debits <= 300 (to spot your commute) ===")
    for r in conn.execute(
        "SELECT txn_date, txn_time, amount, payee FROM transactions WHERE direction='debit' "
        "AND txn_time BETWEEN '11:00' AND '15:00' AND amount<=300 AND payee NOT LIKE 'Self transfer%' "
        "ORDER BY txn_date, txn_time"):
        d = datetime.strptime(r["txn_date"], "%Y-%m-%d")
        if d.weekday() < 5:
            print(f"  {r['txn_date']} {d.strftime('%a')} {r['txn_time']}  Rs{r['amount']:>5g}  {r['payee'][:30]}")
    conn.close()


if __name__ == "__main__":
    main()
