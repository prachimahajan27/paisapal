from tests.helpers import make_db
from app.classify import classify_all, is_person_like, match_merchant
from app.db import get_conn


def cat_of(db, payee):
    r = get_conn(db).execute("SELECT category, review_status FROM transactions WHERE payee=?", (payee,)).fetchone()
    return r["category"], r["review_status"]


def test_merchant_rules():
    assert match_merchant("zomatomediaprivatelimited")[0] == "Zomato"
    assert match_merchant("blinkit")[1] == "Quick Commerce"
    assert match_merchant("solankikumar") is None          # 'ola' must not match inside a name
    assert match_merchant("olacabs")[0] == "Ola"


def test_person_vs_business():
    assert is_person_like("rameshkumar")
    assert not is_person_like("zeptomarketplaceprivatelimited")
    assert not is_person_like("sarojinistall12")


def test_classification(tmp_path):
    db = make_db(tmp_path)
    assert cat_of(db, "Zomato") == ("Food Delivery", "auto")
    assert cat_of(db, "ZEPTOMARKETPLACEPRIVATELIMITED")[0] == "Quick Commerce"
    assert cat_of(db, "RAMESHKUMAR") == ("Commute (going)", "auto")
    assert cat_of(db, "ANITAKUMARI") == ("Shopping burst", "auto")
    assert cat_of(db, "RAVISHARMA") == ("Received", "auto")
    assert cat_of(db, "PRACHIMAHAJAN")[0] == "Self transfer"
    assert cat_of(db, "PALAKGUPTA") == (None, "unreviewed")


def test_saturday_is_not_commute(tmp_path):
    db = make_db(tmp_path)
    r = get_conn(db).execute("SELECT category FROM transactions WHERE payee='POOJASINGH'").fetchone()
    assert r["category"] == "Shopping burst"


def test_classify_is_idempotent_and_reports_stats(tmp_path):
    db = make_db(tmp_path)
    s1, s2 = classify_all(db), classify_all(db)
    assert s1 == s2
    assert s1["total"] == 16 and s1["unreviewed"] == 1
