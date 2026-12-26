from app.db import get_conn, init_db


def delete_all_data(db_path=None):
    """Wipe everything (Phase 5: 'delete all my data')."""
    init_db(db_path)
    conn = get_conn(db_path)
    with conn:
        for t in ("transactions", "payee_mappings", "settings", "chat_history", "monthly_summary"):
            conn.execute(f"DELETE FROM {t}")
    conn.execute("VACUUM")
    conn.close()
    return {"status": "deleted"}
