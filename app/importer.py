"""Idempotent CSV importer.  Usage:
    python -m app.importer data/hdfc_nov.csv --bank HDFC
Dedup is enforced by the UNIQUE(date, time, amount, upi_ref) constraint.
"""
import argparse
import hashlib

import pandas as pd

from app.db import get_conn, init_db
from app.extract import extract_fields, norm_key

# Accepted header names (lower-cased) -> canonical column
ALIASES = {
    "date": ["date", "txn date", "transaction date", "value dt"],
    "time": ["time", "txn time"],
    "narration": ["narration", "description", "details", "particulars", "remarks"],
    "debit": ["debit", "withdrawal amt.", "withdrawal", "debit amount", "dr"],
    "credit": ["credit", "deposit amt.", "deposit", "credit amount", "cr"],
    "amount": ["amount"],
    "direction": ["direction", "type", "dr/cr"],
}


def _rename(df):
    lower = {c.lower().strip(): c for c in df.columns}
    out = {}
    for canon, names in ALIASES.items():
        for n in names:
            if n in lower:
                out[lower[n]] = canon
                break
    return df.rename(columns=out)


def _num(v):
    if pd.isna(v) or str(v).strip() == "":
        return 0.0
    return float(str(v).replace(",", "").strip())


def normalize(df):
    """Return rows as dicts: txn_date, txn_time, amount, direction, narration."""
    df = _rename(df)
    for need in ("date", "narration"):
        if need not in df.columns:
            raise ValueError(f"CSV is missing a '{need}' column. Found: {list(df.columns)}")
    rows = []
    for _, r in df.iterrows():
        dt = pd.to_datetime(r["date"], dayfirst=True, errors="coerce")
        if pd.isna(dt):
            continue
        if "time" in df.columns and not pd.isna(r.get("time")):
            t = pd.to_datetime(str(r["time"]), errors="coerce")
            time_s = t.strftime("%H:%M") if not pd.isna(t) else "00:00"
        else:
            time_s = dt.strftime("%H:%M") if (dt.hour or dt.minute) else "00:00"

        if "debit" in df.columns or "credit" in df.columns:
            d, c = _num(r.get("debit")), _num(r.get("credit"))
            if d > 0:
                amount, direction = d, "debit"
            elif c > 0:
                amount, direction = c, "credit"
            else:
                continue
        elif "amount" in df.columns:
            amount = abs(_num(r["amount"]))
            raw = str(r.get("direction", "debit")).lower()
            direction = "credit" if raw.startswith(("cr", "rec")) else "debit"
        else:
            raise ValueError("Need debit/credit columns or amount (+ direction).")

        rows.append({
            "txn_date": dt.strftime("%Y-%m-%d"),
            "txn_time": time_s,
            "amount": amount,
            "direction": direction,
            "narration": str(r["narration"]),
        })
    return rows


def insert_rows(rows, bank=None, db_path=None):
    """Insert normalized rows. Returns (inserted, skipped)."""
    init_db(db_path)
    conn = get_conn(db_path)
    inserted = skipped = 0
    with conn:
        for row in rows:
            f = extract_fields(row["narration"])
            for k in ("payee", "upi_id", "upi_ref"):
                if row.get(k):
                    f[k] = row[k]
            row_bank = row.get("source_bank") or bank
            ref = f["upi_ref"] or "NOREF-" + hashlib.sha1(
                f'{row["txn_date"]}{row["txn_time"]}{row["amount"]}{row["narration"]}'.encode()
            ).hexdigest()[:10]
            cur = conn.execute(
                """INSERT OR IGNORE INTO transactions
                   (txn_date, txn_time, amount, direction, narration,
                    payee, upi_id, upi_ref, source_bank, payee_key)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (row["txn_date"], row["txn_time"], row["amount"], row["direction"],
                 row["narration"], f["payee"], f["upi_id"], ref, row_bank, norm_key(f["payee"])),
            )
            if cur.rowcount:
                inserted += 1
            else:
                skipped += 1
    conn.close()
    return inserted, skipped


def import_pdf(path, bank=None, db_path=None):
    from app.pdf_parser import parse_pdf
    rows = parse_pdf(path)
    if not rows:
        raise ValueError("No transactions parsed from PDF - run app.pdf_debug to inspect.")
    return insert_rows(rows, bank, db_path)


def import_csv(path, bank=None, db_path=None):
    df = pd.read_csv(path, dtype=str)
    return insert_rows(normalize(df), bank, db_path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--bank", default=None)
    a = ap.parse_args()
    if a.csv.lower().endswith(".pdf"):
        ins, skip = import_pdf(a.csv, a.bank)
    else:
        ins, skip = import_csv(a.csv, a.bank)
    print(f"Inserted: {ins} | Skipped (duplicates): {skip}")
