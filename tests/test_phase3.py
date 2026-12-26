from tests.helpers import make_db, row
from app import queries
from app.classify import classify_all
from app.nudges import get_nudges


def test_get_spend_matches_hand_count(tmp_path):
    db = make_db(tmp_path)
    # Nov debits excluding self transfer: 457.59+500+40+60+614.50+246+750+349
    assert queries.get_spend(month="2026-11", db_path=db)["total"] == 3017.09
    assert queries.get_spend(month="2026-11", include_self=True, db_path=db)["total"] == 8017.09
    z = queries.get_spend(month="2026-11", merchant="Zomato", db_path=db)
    assert (z["total"], z["count"]) == (1072.09, 2)
    assert queries.get_spend(month="2026-11", category="Quick Commerce", db_path=db)["total"] == 595.0
    assert queries.get_spend(month="2026-11", category="Shopping burst", db_path=db)["total"] == 750.0
    assert queries.get_spend(month="2026-11", direction="credit", db_path=db)["total"] == 50.0
    assert queries.get_spend(merchant="blinkit", db_path=db)["total"] == 549.0   # Oct 200 + Nov 349


def test_group_by(tmp_path):
    db = make_db(tmp_path)
    b = queries.get_spend(month="2026-11", group_by="category", db_path=db)["breakdown"]
    d = {x["name"]: x["total"] for x in b}
    assert d["Food Delivery"] == 1072.09 and d["Commute (going)"] == 100.0 and d["Unreviewed"] == 500.0


def test_list_transactions(tmp_path):
    db = make_db(tmp_path)
    t = queries.list_transactions(month="2026-11", merchant="zomato", db_path=db)
    assert t["count"] == 2 and t["transactions"][0]["txn_date"] == "2026-11-04"


def test_compare_months(tmp_path):
    db = make_db(tmp_path)
    c = queries.compare_months("2026-10", "2026-11", "category", db_path=db)
    assert c["2026-10"] == 500.0 and c["change"] == 2517.09
    fd = next(r for r in c["rows"] if r["name"] == "Food Delivery")
    assert fd["change"] == 772.09


def test_tag_payee_applies_everywhere_and_persists(tmp_path):
    db = make_db(tmp_path)
    assert queries.get_unreviewed_days(db_path=db)["days"][0]["date"] == "2026-11-02"
    res = queries.tag_payee("palak gupta", "Rent", db_path=db)
    assert res["status"] == "saved" and res["rows_updated"] == 1
    assert queries.get_spend(month="2026-11", category="Rent", db_path=db)["total"] == 500.0
    assert queries.get_unreviewed_days(db_path=db)["days"] == []
    classify_all(db)   # re-run must not undo the user's tag
    assert queries.get_spend(category="Rent", db_path=db)["total"] == 500.0


def test_tag_payee_ambiguous_and_missing(tmp_path):
    db = make_db(tmp_path)
    r = queries.tag_payee("kumar", "Office scanner", db_path=db)
    assert r["status"] == "ambiguous" and len(r["candidates"]) >= 2
    assert queries.tag_payee("nobodyhere", "x", db_path=db)["status"] == "not_found"


def test_set_setting_changes_classification(tmp_path):
    db = make_db(tmp_path)
    queries.set_setting("commute_max_amount", "50", db_path=db)    # 60 no longer 'small'
    assert queries.get_spend(month="2026-11", category="Commute", db_path=db)["total"] == 40.0
    assert queries.set_setting("nope", "1", db_path=db)["status"] == "error"


def test_nudges_and_workday_rule(tmp_path):
    extra = [row("2026-11-06", "12:10", 40, "ARJUNVERMA"), row("2026-11-06", "13:30", 40, "KAVITAROY")]
    db = make_db(tmp_path, extra)
    n = get_nudges(db_path=db)
    assert any("2026-11-02" in x and "unreviewed" in x for x in n)
    assert any("2026-11-06" in x and "2 cab-like" in x for x in n)
    assert not any("2026-11-03" in x and "cab-like" in x for x in n)  # one payment -> no flag
