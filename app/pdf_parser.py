"""Parse a Google Pay transaction-statement PDF into importer rows.

Each entry in the PDF text looks like (spaces may be missing):
    01Nov,2026 PaidtoZomato ₹457.59
    05:59PM UPITransactionID:630591500520
    PaidbyHDFCBank5074
Regexes use \\s* everywhere so both spaced and space-stripped text work.
"""
import logging
import re
from datetime import datetime

ENTRY_RE = re.compile(
    r"(?P<date>\d{1,2}\s*[A-Za-z]{3}\s*,?\s*\d{4})\s+"
    r"(?P<kind>Paid\s*to|Received\s*from|Self\s*transfer\s*to)\s*(?P<payee>.+?)\s*"
    r"₹\s*(?P<amt>[\d,]+(?:\.\d+)?)\s*"
    r"(?P<time>\d{1,2}:\d{2}\s*[AP]M)\s*"
    r"UPI\s*Transaction\s*ID\s*:?\s*(?P<ref>\d{6,20})\s*"
    r"(?P<flow>Paid\s*by|Credited\s*to|Received\s*in|Paid\s*to)\s*(?P<acct>.+?)"
    r"(?=\s*\d{1,2}\s*[A-Za-z]{3}\s*,?\s*\d{4}\s+(?:Paid|Received|Self\s*transfer)|\s*Note:|\s*Page\s*\d|\Z)",
    re.S | re.I,
)


def _bank(acct):
    raw = re.sub(r"\s+", "", acct)
    last4 = re.search(r"(\d{4})$", raw)
    low = raw.lower()
    if "hdfc" in low:
        name = "HDFC"
    elif "jammu" in low or "j&k" in low or "jk" in low:
        name = "JK"
    else:
        name = re.sub(r"\d+$", "", raw)[:20] or "UNKNOWN"
    return f"{name}-{last4.group(1)}" if last4 else name


def parse_text(text):
    rows = []
    for m in ENTRY_RE.finditer(text):
        d = re.sub(r"\s+", "", m.group("date")).replace(",", "")
        txn_date = datetime.strptime(d, "%d%b%Y").strftime("%Y-%m-%d")
        t = re.sub(r"\s+", "", m.group("time")).upper()
        txn_time = datetime.strptime(t, "%I:%M%p").strftime("%H:%M")
        payee = re.sub(r"\s+", " ", m.group("payee")).strip()
        is_self = m.group("kind").lower().startswith("self")
        if is_self:
            payee = "Self transfer to " + payee
        kind = "credit" if m.group("kind").lower().startswith("rec") else "debit"
        rows.append({
            "txn_date": txn_date,
            "txn_time": txn_time,
            "amount": float(m.group("amt").replace(",", "")),
            "direction": kind,
            "narration": f"{'' if is_self else m.group('kind') + ' '}{payee} | UPI Transaction ID: {m.group('ref')}",
            "payee": payee,
            "upi_id": None,
            "upi_ref": m.group("ref"),
            "source_bank": _bank(m.group("acct")),
        })
    return rows


def parse_pdf(path):
    import pdfplumber
    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    chunks = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            chunks.append(page.extract_text(x_tolerance=1) or "")
    return parse_text("\n".join(chunks))
