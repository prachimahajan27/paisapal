"""Inspect how many entries the parser finds:  python -m app.pdf_debug data/file.pdf"""
import sys
from collections import Counter
from app.pdf_parser import parse_pdf

rows = parse_pdf(sys.argv[1])
print(f"Parsed {len(rows)} entries")
debit = sum(r["amount"] for r in rows if r["direction"] == "debit")
credit = sum(r["amount"] for r in rows if r["direction"] == "credit")
print(f"Total sent (debit)    : {debit:,.2f}")
print(f"Total received (credit): {credit:,.2f}")
print("By account:", dict(Counter(r["source_bank"] for r in rows)))
print("First 3:")
for r in rows[:3]:
    print("  ", r["txn_date"], r["txn_time"], r["amount"], r["direction"], r["payee"], r["source_bank"])
