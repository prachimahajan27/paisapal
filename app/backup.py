"""Safe copy of your database.   python -m app.backup"""
import sqlite3
from datetime import datetime
from pathlib import Path

from app import db


def backup(dest_dir="data/backups"):
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    dest = Path(dest_dir) / f"{db.DB_PATH.stem}_{datetime.now():%Y%m%d_%H%M}.db"
    src, dst = sqlite3.connect(db.DB_PATH), sqlite3.connect(dest)
    with dst:
        src.backup(dst)           # consistent even if the app is running
    src.close(); dst.close()
    return dest


if __name__ == "__main__":
    print("Backup written to", backup())
