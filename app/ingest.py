"""Upload -> import -> classify. Used by the UI/API."""
import shutil
from pathlib import Path

from app.classify import classify_all
from app.importer import import_csv, import_pdf

UPLOAD_DIR = Path("data/uploads")


def ingest_file(path, bank=None, db_path=None):
    path = str(path)
    ins, skip = (import_pdf if path.lower().endswith(".pdf") else import_csv)(path, bank, db_path)
    stats = classify_all(db_path)
    return {"inserted": ins, "skipped_duplicates": skip, **stats}


def save_upload(name, data: bytes):
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOAD_DIR / Path(name).name
    dest.write_bytes(data)
    return dest
