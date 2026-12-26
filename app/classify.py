"""Phase 2: rule-based classification.

Precedence (first match wins):
  1. saved payee mapping (user told us)      -> status 'confirmed'
  2. self transfer (names in settings)       -> 'auto'
  3. credits                                 -> 'Received'
  4. merchant rules (Blinkit, Zomato, ...)   -> 'auto'
  5. commute rule (weekday, window, small, person-like) -> 'auto'
  6. burst day (many small unmapped payments, e.g. Sarojini) -> 'auto'
  7. otherwise                               -> 'unreviewed'
Rows the user confirmed are never overwritten.
"""
from collections import defaultdict
from datetime import datetime

from app.db import get_conn, init_db
from app.extract import norm_key

DEFAULT_SETTINGS = {
    "commute_start": "12:00",
    "commute_end": "14:00",
    "commute_max_amount": "150",
    "commute_label": "Commute (going)",
    "burst_min_count": "4",
    "burst_max_amount": "500",
    "burst_label": "Shopping burst",
    "self_names": "",   # comma separated, e.g. "prachi mahajan, prachi"
}

# (fragments, merchant, category). Fragments match on the normalized payee key:
# startswith, or substring when the fragment is 5+ chars (avoids 'ola' in 'solanki').
MERCHANTS = [
    (["zomato"], "Zomato", "Food Delivery"),
    (["swiggyinstamart", "instamart"], "Swiggy Instamart", "Quick Commerce"),
    (["swiggy", "bundl"], "Swiggy", "Food Delivery"),
    (["blinkit", "grofers"], "Blinkit", "Quick Commerce"),
    (["zepto", "kiranakart"], "Zepto", "Quick Commerce"),
    (["bigbasket", "innovativeretail"], "BigBasket", "Quick Commerce"),
    (["dunzo"], "Dunzo", "Quick Commerce"),
    (["myntra"], "Myntra", "Shopping"),
    (["amazonpaygroceries"], "Amazon Fresh", "Groceries"),
    (["amazon", "amzn"], "Amazon", "Shopping"),
    (["inditex", "zara"], "Zara (Inditex)", "Shopping"),
    (["applemediaservices"], "Apple", "Subscriptions"),
    (["flipkart"], "Flipkart", "Shopping"),
    (["nykaa"], "Nykaa", "Shopping"),
    (["ajio"], "Ajio", "Shopping"),
    (["meesho"], "Meesho", "Shopping"),
    (["uber"], "Uber", "Cabs & Transport"),
    (["olacabs", "olamoney", "anitechnologies", "ola"], "Ola", "Cabs & Transport"),
    (["rapido", "roppen"], "Rapido", "Cabs & Transport"),
    (["irctc"], "IRCTC", "Cabs & Transport"),
    (["redbus"], "RedBus", "Cabs & Transport"),
    (["delhimetro", "dmrc"], "Delhi Metro", "Cabs & Transport"),
    (["airtel"], "Airtel", "Bills & Recharge"),
    (["jio", "reliancejio"], "Jio", "Bills & Recharge"),
    (["vodafone", "bsnl"], "Mobile/Broadband", "Bills & Recharge"),
    (["netflix"], "Netflix", "Entertainment"),
    (["spotify"], "Spotify", "Entertainment"),
    (["bookmyshow", "bigtree"], "BookMyShow", "Entertainment"),
    (["hotstar", "jiohotstar"], "Hotstar", "Entertainment"),
    (["dmart", "avenuesupermarts"], "DMart", "Groceries"),
    (["googleplay", "googleindia"], "Google", "Subscriptions"),
]

BUSINESS_HINTS = [
    "pvt", "private", "limited", "ltd", "bank", "store", "mart", "enterprise",
    "traders", "services", "solutions", "technolog", "retail", "foods", "restaurant",
    "cafe", "pharma", "medical", "hospital", "stationer", "supermarket", "kirana",
    "wholesale", "fashion", "garment", "bazaar", "shop", "india", "payments", "llp",
    "stall", "bakery", "sweets", "dhaba", "hotel", "mobile", "electronics",
]


def _frag_match(key, frag):
    return key.startswith(frag) or (len(frag) >= 5 and frag in key)


def match_merchant(key):
    for frags, merchant, category in MERCHANTS:
        if any(_frag_match(key, f) for f in frags):
            return merchant, category
    return None


def is_person_like(key):
    return bool(key) and key.isalpha() and not any(h in key for h in BUSINESS_HINTS)


def load_settings(conn):
    s = dict(DEFAULT_SETTINGS)
    for r in conn.execute("SELECT key, value FROM settings"):
        s[r["key"]] = r["value"]
    return s


def _self_keys(settings):
    return [k for k in (norm_key(x) for x in settings["self_names"].split(",")) if len(k) >= 4]


def classify_row(row, settings, mappings):
    """row: dict(payee_key, direction, amount, txn_date, txn_time).
    Returns (category, merchant, status) or None if no rule fired yet."""
    key = row["payee_key"] or ""
    if key in mappings:
        label, cat = mappings[key]
        return (cat or label, label, "confirmed")
    if key.startswith("selftransfer") or any(sk in key for sk in _self_keys(settings)):
        return ("Self transfer", "Self", "auto")
    if row["direction"] == "credit":
        return ("Received", None, "auto")
    m = match_merchant(key)
    if m:
        return (m[1], m[0], "auto")
    d = datetime.strptime(row["txn_date"], "%Y-%m-%d")
    if (d.weekday() < 5
            and settings["commute_start"] <= row["txn_time"] <= settings["commute_end"]
            and row["amount"] <= float(settings["commute_max_amount"])
            and is_person_like(key)):
        return (settings["commute_label"], None, "auto")
    return None


def classify_all(db_path=None):
    init_db(db_path)
    conn = get_conn(db_path)
    with conn:
        conn.execute("UPDATE transactions SET payee_key=NULL WHERE payee_key=''")
        for r in conn.execute("SELECT id, payee FROM transactions WHERE payee_key IS NULL").fetchall():
            conn.execute("UPDATE transactions SET payee_key=? WHERE id=?", (norm_key(r["payee"]), r["id"]))
        settings = load_settings(conn)
        mappings = {r["match_key"]: (r["label"], r["category"])
                    for r in conn.execute("SELECT match_key, label, category FROM payee_mappings")}
        rows = conn.execute(
            "SELECT * FROM transactions WHERE review_status IS NOT 'confirmed'"
        ).fetchall()

        results, leftovers = {}, defaultdict(list)
        for r in rows:
            res = classify_row(r, settings, mappings)
            if res:
                results[r["id"]] = res
            elif r["direction"] == "debit":
                leftovers[r["txn_date"]].append(r)
            else:
                results[r["id"]] = (None, None, "unreviewed")

        burst_min = int(settings["burst_min_count"])
        burst_max = float(settings["burst_max_amount"])
        for day, items in leftovers.items():
            small = [i for i in items if i["amount"] <= burst_max]
            burst_ids = {i["id"] for i in small} if len(small) >= burst_min else set()
            for i in items:
                if i["id"] in burst_ids:
                    results[i["id"]] = (settings["burst_label"], None, "auto")
                else:
                    results[i["id"]] = (None, None, "unreviewed")

        for rid, (cat, merchant, status) in results.items():
            conn.execute(
                "UPDATE transactions SET category=?, merchant=?, review_status=? WHERE id=?",
                (cat, merchant, status, rid),
            )
        total = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        unrev = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE review_status='unreviewed'"
        ).fetchone()[0]
        cats = conn.execute(
            "SELECT COALESCE(category,'(unreviewed)') c, COUNT(*) n FROM transactions GROUP BY c ORDER BY n DESC"
        ).fetchall()
    conn.close()
    from app.summary import refresh_summaries
    refresh_summaries(db_path)
    auto = total - unrev
    return {
        "total": total, "auto_tagged": auto, "unreviewed": unrev,
        "auto_pct": round(100 * auto / total, 1) if total else 0.0,
        "by_category": {c["c"]: c["n"] for c in cats},
    }


if __name__ == "__main__":
    s = classify_all()
    print(f"Total {s['total']} | auto-tagged {s['auto_tagged']} ({s['auto_pct']}%) | unreviewed {s['unreviewed']}")
    for c, n in s["by_category"].items():
        print(f"  {c}: {n}")
