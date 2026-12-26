from tests.helpers import make_db
from app import queries
from app.admin import delete_all_data
from app.db import get_conn
from app.nudge_job import run
from app.summary import get_monthly_summary


def test_monthly_summary_matches_live_queries(tmp_path):
    db = make_db(tmp_path)
    s = get_monthly_summary("2026-11", db)
    assert s["total"] == queries.get_spend(month="2026-11", db_path=db)["total"] == 3017.09
    d = {c["name"]: c["total"] for c in s["by_category"]}
    assert d["Food Delivery"] == 1072.09 and d["Shopping burst"] == 750.0 and d["Unreviewed"] == 500.0
    assert get_monthly_summary("2026-10", db)["total"] == 500.0
    assert get_monthly_summary("2027-01", db)["total"] == 0


def test_summary_refreshes_after_tagging(tmp_path):
    db = make_db(tmp_path)
    get_monthly_summary("2026-11", db)
    queries.tag_payee("PALAKGUPTA", "Rent", db_path=db)
    d = {c["name"]: c["total"] for c in get_monthly_summary("2026-11", db)["by_category"]}
    assert d["Rent"] == 500.0 and "Unreviewed" not in d


def test_summary_detects_stale_cache(tmp_path):
    from tests.helpers import row
    from app.importer import insert_rows
    db = make_db(tmp_path)
    get_monthly_summary("2026-11", db)
    insert_rows([row("2026-11-12", "10:00", 100, "SOMESHOP")], None, db)   # no classify
    assert get_monthly_summary("2026-11", db)["total"] == 3117.09


def test_nudge_job_writes_file(tmp_path):
    db = make_db(tmp_path)
    out = tmp_path / "n.txt"
    n = run(notify=False, db_path=db, out_path=out)
    assert n and "2026-11-02" in out.read_text()


def test_delete_all_data(tmp_path):
    db = make_db(tmp_path)
    delete_all_data(db)
    c = get_conn(db)
    for t in ("transactions", "payee_mappings", "settings", "chat_history", "monthly_summary"):
        assert c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0
