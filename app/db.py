import os
import sqlite3
from pathlib import Path

# Override with UPI_DB_PATH=data/demo.db to run against the fake demo database.
DB_PATH = Path(os.getenv("UPI_DB_PATH", "data/upi.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    txn_date      TEXT NOT NULL,          -- YYYY-MM-DD
    txn_time      TEXT NOT NULL,          -- HH:MM
    amount        REAL NOT NULL,
    direction     TEXT NOT NULL,          -- 'debit' | 'credit'
    narration     TEXT,                   -- raw text, never edited
    payee         TEXT,
    upi_id        TEXT,
    upi_ref       TEXT NOT NULL,
    source_bank   TEXT,                   -- 'HDFC' | 'JK' | ...
    category      TEXT,                   -- filled in Phase 2
    review_status TEXT DEFAULT 'unreviewed',
    created_at    TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (txn_date, txn_time, amount, upi_ref)
);

CREATE TABLE IF NOT EXISTS payee_mappings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    match_key  TEXT NOT NULL UNIQUE,      -- upi_id or normalized payee name
    label      TEXT NOT NULL,             -- e.g. 'Office scanner'
    category   TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS monthly_summary (
    month      TEXT NOT NULL,
    category   TEXT NOT NULL,
    total      REAL NOT NULL,
    count      INTEGER NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (month, category)
);

CREATE TABLE IF NOT EXISTS chat_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    role       TEXT NOT NULL,             -- 'user' | 'assistant'
    content    TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS splitwise_exports (
    transaction_id INTEGER PRIMARY KEY,
    expense_id     INTEGER NOT NULL,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS splitwise_pending_actions (
    id         TEXT PRIMARY KEY,
    payload    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def get_conn(db_path=None):
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


MIGRATIONS = [
    ("transactions", "payee_key", "TEXT"),   # normalized payee (lowercase, alnum only)
    ("transactions", "merchant", "TEXT"),    # display label, e.g. 'Blinkit', 'Office scanner'
]


def _migrate(conn):
    for table, col, typ in MIGRATIONS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_txn_date ON transactions(txn_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_txn_payee_key ON transactions(payee_key)")


def init_db(db_path=None):
    conn = get_conn(db_path)
    with conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
    conn.close()


if __name__ == "__main__":
    init_db()
    print("DB ready at", DB_PATH)
