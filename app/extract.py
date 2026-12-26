"""Pull payee, UPI ID and reference ID out of a raw narration string.

Handles two common shapes:
  Bank style : UPI-SWIGGY-swiggy@icici-ICIC0000001-412345678901-Payment
  GPay style : Paid to RAMESH KUMAR  /  UPI Transaction ID: 412345678901
Anything unrecognised falls back to best-effort and payee 'UNKNOWN'.
"""
import re

UPI_ID_RE = re.compile(r"([\w.\-]{2,}@[a-zA-Z]{2,})")
REF_RE = re.compile(r"(?<!\d)(\d{12})(?!\d)")
BANK_STYLE_RE = re.compile(
    r"^UPI[-/]\s*(?P<payee>[^-/@]+?)\s*[-/]\s*(?P<upi>[\w.\-]+@[a-zA-Z]+)", re.I
)
GPAY_PAYEE_RE = re.compile(
    r"(?:Paid to|Received from|Sent to|Payment to)\s+(?P<payee>.+?)(?:\s{2,}|\s*\n|\s+UPI\b|$)",
    re.I,
)


def norm_key(text):
    """Space/punctuation-insensitive key: 'Zomato Media Pvt' == 'ZOMATOMEDIAPVT'."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _clean(name):
    name = re.sub(r"\s+", " ", name or "").strip(" -/:")
    return name.title() if name else None


def extract_fields(narration):
    text = (narration or "").strip()
    payee = upi_id = upi_ref = None

    m = BANK_STYLE_RE.match(text)
    if m:
        payee = _clean(m.group("payee"))
        upi_id = m.group("upi").lower()
    else:
        g = GPAY_PAYEE_RE.search(text)
        if g:
            payee = _clean(g.group("payee"))
        u = UPI_ID_RE.search(text)
        if u:
            upi_id = u.group(1).lower()

    r = REF_RE.search(text)
    if r:
        upi_ref = r.group(1)

    if not payee and upi_id:
        payee = _clean(upi_id.split("@")[0])
    return {
        "payee": payee or "UNKNOWN",
        "upi_id": upi_id,
        "upi_ref": upi_ref,
    }
