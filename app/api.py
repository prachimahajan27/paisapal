"""Web backend + UI host.   uvicorn app.api:app --reload   then open http://127.0.0.1:8000"""
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import assistant, dashboard, db, google_sheets, llm, queries, splitwise
from app.admin import delete_all_data
from app.classify import DEFAULT_SETTINGS, load_settings
from app.ingest import ingest_file, save_upload
from app.nudges import get_nudges

WEB_DIR = Path(__file__).parent / "web"
app = FastAPI(title="Khata - UPI spend assistant")
db.init_db()


class ChatIn(BaseModel):
    message: str


class TagIn(BaseModel):
    payee: str
    label: str
    category: Optional[str] = None


class SettingIn(BaseModel):
    key: str
    value: str


class SplitwisePreviewIn(BaseModel):
    start_date: str
    end_date: str
    payee: Optional[str] = None
    merchant: Optional[str] = None
    query: Optional[str] = None


class SplitwiseCreateIn(BaseModel):
    transaction_ids: List[int]
    group_id: int = 0
    split_mode: str = "friend_equal"
    friend_id: Optional[int] = None
    expense_mode: str = "per_transaction"
    description: str = "UPI expense"
    confirmed: bool = False


class SplitwiseGroupCreateIn(BaseModel):
    name: str
    group_type: str = "trip"
    member_ids: List[int] = Field(default_factory=list)
    confirmed: bool = False


class SplitwiseGroupMembersIn(BaseModel):
    group_id: int
    member_ids: List[int]
    confirmed: bool = False


class SheetCreateIn(BaseModel):
    title: str = "UPI Spend Tracker"


class SheetSyncIn(BaseModel):
    spreadsheet_id: str
    month: Optional[str] = None


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/status")
def status():
    ov = queries.get_data_overview()
    ok, hint = llm.configured()
    return {**ov, "llm": {"configured": ok, "hint": "" if ok else hint, "provider": llm.provider_name()},
            "demo": "demo" in db.DB_PATH.name}


@app.get("/api/overview")
def overview(month: str):
    return dashboard.month_overview(month)


@app.get("/api/categories")
def categories():
    return dashboard.list_categories()


@app.get("/api/transactions")
def transactions(month: Optional[str] = None, category: Optional[str] = None, q: Optional[str] = None,
                 direction: str = "debit", day: Optional[str] = None, include_self: bool = False,
                 limit: int = 50, offset: int = 0):
    return dashboard.search_transactions(month, category, q, direction, day, include_self, limit, offset)


@app.get("/api/review")
def review():
    return {"payees": dashboard.unreviewed_payees()}


@app.post("/api/tag")
def tag(body: TagIn):
    res = queries.tag_payee(body.payee, body.label.strip(), (body.category or "").strip() or None)
    if res["status"] != "saved":
        raise HTTPException(409, res.get("message") or "That name matches several payees. Pick the exact one.")
    return res


@app.get("/api/nudges")
def nudges():
    return {"nudges": get_nudges()}


@app.get("/api/history")
def history():
    return {"messages": dashboard.chat_history()}


@app.delete("/api/history")
def clear_history():
    dashboard.clear_chat()
    return {"status": "cleared"}


@app.post("/api/chat")
def chat(body: ChatIn):
    msg = body.message.strip()
    if not msg:
        raise HTTPException(400, "Type a question first.")
    try:
        return {"reply": assistant.chat(msg)}
    except llm.LLMError as e:
        raise HTTPException(503, str(e))
    except Exception as e:  # surface a readable message instead of a stack trace
        raise HTTPException(500, f"Something went wrong: {str(e)[:200]}")


@app.post("/api/upload")
async def upload(files: List[UploadFile]):
    out = []
    for f in files:
        name = f.filename or "statement"
        if not name.lower().endswith((".pdf", ".csv")):
            out.append({"file": name, "error": "Only PDF and CSV files are supported."})
            continue
        path = save_upload(name, await f.read())
        try:
            res = await run_in_threadpool(ingest_file, path)
            out.append({"file": name, **res})
        except Exception as e:
            out.append({"file": name, "error": str(e)[:300]})
    return {"results": out}


@app.get("/api/settings")
def get_settings():
    conn = db.get_conn()
    s = load_settings(conn)
    conn.close()
    return {k: s[k] for k in DEFAULT_SETTINGS}


@app.post("/api/settings")
def set_setting(body: SettingIn):
    res = queries.set_setting(body.key, body.value)
    if res["status"] != "saved":
        raise HTTPException(400, res["message"])
    return res


@app.post("/api/backup")
def make_backup():
    from app import backup
    return {"path": str(backup.backup())}


def _splitwise_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except splitwise.SplitwiseError as e:
        code = 503 if "not configured" in str(e).lower() else 400
        raise HTTPException(code, str(e))


@app.get("/api/splitwise/status")
def splitwise_status():
    return splitwise.status()


@app.get("/api/splitwise/groups")
def splitwise_groups():
    return _splitwise_call(splitwise.groups)


@app.get("/api/splitwise/friends")
def splitwise_friends():
    return _splitwise_call(splitwise.friends)


@app.post("/api/splitwise/preview")
def splitwise_preview(body: SplitwisePreviewIn):
    return _splitwise_call(splitwise.preview, body.start_date, body.end_date,
                            body.payee, body.merchant, body.query)


@app.post("/api/splitwise/create")
def splitwise_create(body: SplitwiseCreateIn):
    return _splitwise_call(
        splitwise.create_expenses, body.transaction_ids, body.group_id, body.split_mode,
        body.description, body.friend_id, body.expense_mode, body.confirmed,
    )


@app.post("/api/splitwise/groups")
def splitwise_create_group(body: SplitwiseGroupCreateIn):
    return _splitwise_call(splitwise.create_group, body.name, body.member_ids,
                           body.group_type, body.confirmed)


@app.post("/api/splitwise/group-members")
def splitwise_add_group_members(body: SplitwiseGroupMembersIn):
    return _splitwise_call(splitwise.add_group_members, body.group_id,
                           body.member_ids, body.confirmed)


def _sheets_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except google_sheets.SheetsError as e:
        code = 503 if "not connected" in str(e).lower() or "not found" in str(e).lower() else 400
        raise HTTPException(code, str(e))


@app.get("/api/sheets/status")
def sheets_status():
    return google_sheets.status()


@app.get("/api/sheets/auth-url")
def sheets_auth_url():
    return _sheets_call(google_sheets.authorization_url)


@app.get("/api/sheets/oauth/callback")
def sheets_oauth_callback(code: Optional[str] = None, state: Optional[str] = None,
                          error: Optional[str] = None):
    try:
        google_sheets.finish_authorization(code, state, error)
    except google_sheets.SheetsError:
        pass  # kept in google_sheets.status(); the Share page shows it
    return RedirectResponse(url="/#share", status_code=303)


@app.delete("/api/sheets/connection")
def sheets_disconnect():
    return google_sheets.disconnect()


@app.post("/api/sheets/create")
def sheets_create(body: SheetCreateIn):
    return _sheets_call(google_sheets.create_spreadsheet, body.title)


@app.post("/api/sheets/sync")
def sheets_sync(body: SheetSyncIn):
    return _sheets_call(google_sheets.sync, body.spreadsheet_id, body.month)


@app.delete("/api/data")
def wipe(confirm: str = ""):
    if confirm != "DELETE":
        raise HTTPException(400, "Type DELETE to confirm.")
    return delete_all_data()
