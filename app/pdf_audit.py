"""Compare parser output with raw PDF text.   python -m app.pdf_audit data/file.pdf"""
import re
import sys

from app.pdf_parser import ENTRY_RE, parse_text


def raw_text(path):
    import logging
    import pdfplumber
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    with pdfplumber.open(path) as pdf:
        return "\n".join((p.extract_text(x_tolerance=1) or "") for p in pdf.pages)


def audit(text):
    rows = parse_text(text)
    parsed_refs = {r["upi_ref"] for r in rows}
    raw_refs = re.findall(r"UPI\s*Transaction\s*ID\s*:?\s*(\d{6,20})", text, re.I)
    print(f"Refs in raw text: {len(raw_refs)} (unique {len(set(raw_refs))}) | parsed rows: {len(rows)}")
    missing = [r for r in dict.fromkeys(raw_refs) if r not in parsed_refs]
    print(f"Refs NOT parsed: {len(missing)}")
    for ref in missing:
        i = text.find(ref)
        print("-" * 60)
        print(text[max(0, i - 160): i + 120])
    print("\n=== Credits ===")
    for r in rows:
        if r["direction"] == "credit":
            print(r["txn_date"], r["amount"], r["payee"], r["source_bank"])
    print("\n=== Rows not on the main HDFC card ===")
    for r in rows:
        if r["source_bank"] != "HDFC-5074":
            print(r["txn_date"], r["amount"], r["direction"], r["payee"], "|", r["source_bank"])
    print("\n=== Raw 'Paid by / Credited to' variants (should be few) ===")
    variants = {}
    for m in ENTRY_RE.finditer(text):
        k = re.sub(r"\s+", "", m.group("flow") + m.group("acct"))
        variants[k] = variants.get(k, 0) + 1
    for k, n in variants.items():
        print(n, k)
    big = [r for r in rows if r["amount"] == 1000]
    print("\n=== Rows with amount exactly 1000 ===")
    for r in big:
        print(r["txn_date"], r["direction"], r["payee"], r["source_bank"])


if __name__ == "__main__":
    audit(raw_text(sys.argv[1]))
