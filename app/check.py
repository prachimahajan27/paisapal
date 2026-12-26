"""Phase 1 exit check:  python -m app.check"""
from app.db import get_conn


def main():
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    unknown = conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE payee IS NULL OR payee='UNKNOWN'"
    ).fetchone()[0]
    print(f"Total transactions : {total}")
    print(f"Payee = UNKNOWN    : {unknown}")
    print("\nPer month (compare Sent/Received with the PDF header):")
    for r in conn.execute(
        """SELECT substr(txn_date,1,7) m, COUNT(*) n,
                  ROUND(SUM(CASE WHEN direction='debit'  THEN amount ELSE 0 END),2) sent,
                  ROUND(SUM(CASE WHEN direction='credit' THEN amount ELSE 0 END),2) received
           FROM transactions WHERE payee NOT LIKE 'Self transfer%' GROUP BY m ORDER BY m"""
    ):
        print(f"  {r['m']}: {r['n']} rows | sent {r['sent']:,.2f} | received {r['received']:,.2f}")
    st = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(amount),0) t FROM transactions WHERE payee LIKE 'Self transfer%'").fetchone()
    print(f"\nSelf transfers (excluded above, like the PDF header): {st['n']} rows | {st['t']:,.2f}")
    print("\nBy account:")
    for r in conn.execute(
        "SELECT source_bank, COUNT(*) n FROM transactions GROUP BY source_bank"
    ):
        print(f"  {r['source_bank']}: {r['n']}")
    print("\nSample of UNKNOWN narrations (fix the regex for these):")
    for r in conn.execute(
        "SELECT narration FROM transactions WHERE payee='UNKNOWN' LIMIT 10"
    ):
        print("  ", r["narration"])


if __name__ == "__main__":
    main()
