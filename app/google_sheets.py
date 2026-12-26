"""Backend-only Google Sheets export using an explicit OAuth consent flow."""
import os
import re
import secrets
from datetime import datetime
from pathlib import Path

from app.db import get_conn

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8000/api/sheets/oauth/callback"
# The sign-in in progress: {"state", "code_verifier"}. Google checks the verifier when the callback
# swaps the code for a token, so it has to outlive the Flow object that made the URL.
_pending = None
_last_error = None


class SheetsError(RuntimeError):
    pass


def _explain(exc):
    """Turn a Google API failure into something the user can act on."""
    status_code = getattr(getattr(exc, "resp", None), "status", None)
    text = str(exc)
    if "SERVICE_DISABLED" in text or "accessNotConfigured" in text or "has not been used in project" in text:
        return ("The Google Sheets API is turned off for your Google Cloud project. "
                "Enable it, wait a minute, then try again.")
    if exc.__class__.__name__ == "RefreshError" or status_code == 401:
        return "Google sign-in has expired. Disconnect, then connect Google again."
    if status_code == 404:
        return "Google can't find that spreadsheet. Check the link or ID."
    if status_code == 403:
        return "Your Google account can't edit that spreadsheet."
    return (getattr(exc, "reason", None) or text or exc.__class__.__name__)[:300]


def spreadsheet_id_from(value):
    """Accept either a bare spreadsheet ID or the full docs.google.com link."""
    value = (value or "").strip()
    match = re.search(r"/spreadsheets/(?:u/\d+/)?d/([A-Za-z0-9_-]+)", value)
    return match.group(1) if match else value


def _load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def _paths():
    _load_env()
    client = os.getenv("GOOGLE_OAUTH_CLIENT_SECRETS_FILE", "credentials.json")
    token = os.getenv("GOOGLE_SHEETS_TOKEN_FILE", "data/google_sheets_token.json")
    return Path(client), Path(token)


def _libraries():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import Flow
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise SheetsError("Install Google API dependencies from requirements.txt first.") from exc
    return Request, Credentials, Flow, build


def status():
    client_path, token_path = _paths()
    return {"client_configured": client_path.is_file(), "connected": token_path.is_file(),
            "last_error": _last_error,
            "redirect_uri": os.getenv("GOOGLE_OAUTH_REDIRECT_URI", DEFAULT_REDIRECT_URI)}


def authorization_url():
    global _pending, _last_error
    client_path, _ = _paths()
    if not client_path.is_file():
        raise SheetsError(f"Google OAuth client file not found: {client_path}")
    _, _, Flow, _ = _libraries()
    redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", DEFAULT_REDIRECT_URI)
    state = secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(64)
    flow = Flow.from_client_secrets_file(str(client_path), scopes=SCOPES, state=state,
                                         redirect_uri=redirect_uri, code_verifier=code_verifier)
    url, _ = flow.authorization_url(access_type="offline", prompt="consent")
    _pending = {"state": state, "code_verifier": code_verifier}
    _last_error = None
    return {"authorization_url": url, "state": state,
            "message": "Open the URL and approve Sheets access. Google returns to the local callback."}


def finish_authorization(code, state, error=None):
    """Complete the sign-in. A failure is also kept for status(), so the Share page can show it."""
    global _last_error
    try:
        result = _finish_authorization(code, state, error)
    except SheetsError as exc:
        _last_error = str(exc)
        raise
    _last_error = None
    return result


def _finish_authorization(code, state, error):
    global _pending
    if not _pending or not secrets.compare_digest(str(state or "").encode(), _pending["state"].encode()):
        raise SheetsError("This Google sign-in is no longer active. Click Connect Google to start again.")
    pending, _pending = _pending, None
    if error == "access_denied":
        raise SheetsError("Google access was not approved. If Google blocked the sign-in, add your account "
                          "as a test user on the OAuth consent screen.")
    if error or not code:
        raise SheetsError(f"Google sign-in failed: {str(error or 'no code returned')[:100]}.")
    client_path, token_path = _paths()
    _, _, Flow, _ = _libraries()
    redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", DEFAULT_REDIRECT_URI)
    flow = Flow.from_client_secrets_file(str(client_path), scopes=SCOPES, state=pending["state"],
                                         redirect_uri=redirect_uri, code_verifier=pending["code_verifier"])
    try:
        flow.fetch_token(code=code)
    except Exception as exc:
        raise SheetsError(f"Google sign-in failed: {str(exc)[:200] or exc.__class__.__name__}") from exc
    creds = flow.credentials
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    try:
        token_path.chmod(0o600)
    except OSError:
        pass
    return {"connected": True, "token_file": str(token_path)}


def disconnect():
    _, token_path = _paths()
    if token_path.exists():
        token_path.unlink()
    return {"connected": False}


def _service():
    _, Credentials, _, build = _libraries()
    _, token_path = _paths()
    if not token_path.is_file():
        raise SheetsError("Google Sheets is not connected. Start OAuth at /api/sheets/auth-url.")
    try:
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if not creds.valid:
            if not creds.expired or not creds.refresh_token:
                raise SheetsError("Google token is invalid. Disconnect and connect Google again.")
            Request, _, _, _ = _libraries()
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
            token_path.chmod(0o600)
        return build("sheets", "v4", credentials=creds, cache_discovery=False).spreadsheets()
    except SheetsError:
        raise
    except Exception as exc:
        raise SheetsError(f"Could not use the saved Google sign-in. {_explain(exc)}") from exc


def create_spreadsheet(title="UPI Spend Tracker"):
    title = (title or "").strip() or "UPI Spend Tracker"
    try:
        result = _service().create(body={
            "properties": {"title": title},
            "sheets": [{"properties": {"title": "Transactions"}},
                       {"properties": {"title": "Monthly Summary"}}],
        }).execute()
    except SheetsError:
        raise
    except Exception as exc:
        raise SheetsError(f"Could not create the spreadsheet. {_explain(exc)}") from exc
    return {"spreadsheet_id": result["spreadsheetId"], "title": title, "url": result.get("spreadsheetUrl")}


def _ensure_tab(service, spreadsheet_id, title):
    meta = service.get(spreadsheetId=spreadsheet_id, fields="sheets.properties.title").execute()
    names = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if title not in names:
        service.batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": [
            {"addSheet": {"properties": {"title": title}}}
        ]}).execute()


def sync(spreadsheet_id, month=None):
    spreadsheet_id = spreadsheet_id_from(spreadsheet_id)
    if not spreadsheet_id:
        raise SheetsError("spreadsheet_id is required.")
    if month:
        try:
            datetime.strptime(month, "%Y-%m")
        except ValueError as exc:
            raise SheetsError("month must use YYYY-MM format.") from exc
    conn = get_conn()
    sql = ("SELECT id, txn_date, txn_time, amount, direction, payee, merchant, category, narration, upi_ref "
           "FROM transactions")
    params = []
    if month:
        sql += " WHERE substr(txn_date,1,7)=?"
        params.append(month)
    txns = [dict(r) for r in conn.execute(sql + " ORDER BY txn_date, txn_time, id", params).fetchall()]
    summaries = conn.execute(
        "SELECT substr(txn_date,1,7) month, COALESCE(category,'Unreviewed') category, "
        "ROUND(SUM(CASE WHEN direction='debit' THEN amount ELSE 0 END),2) spend, "
        "SUM(CASE WHEN direction='debit' THEN 1 ELSE 0 END) count "
        "FROM transactions GROUP BY month, category ORDER BY month, category"
    ).fetchall()
    conn.close()
    if month:
        summaries = [r for r in summaries if r["month"] == month]
    service = _service()
    try:
        _ensure_tab(service, spreadsheet_id, "Transactions")
        _ensure_tab(service, spreadsheet_id, "Monthly Summary")
        values_api = service.values()
        existing = values_api.get(spreadsheetId=spreadsheet_id, range="Transactions!A2:A").execute().get("values", [])
        existing_ids = {str(row[0]) for row in existing if row}
        new_rows = [[t["id"], t["txn_date"], t["txn_time"], t["amount"], t["direction"],
                     t["payee"] or "", t["merchant"] or "", t["category"] or "Unreviewed",
                     t["narration"] or "", t["upi_ref"]] for t in txns if str(t["id"]) not in existing_ids]
        header = [["Transaction ID", "Date", "Time", "Amount (INR)", "Direction", "Payee",
                   "Merchant", "Category", "Narration", "UPI Reference"]]
        values_api.update(spreadsheetId=spreadsheet_id, range="Transactions!A1:J1",
                          valueInputOption="RAW", body={"values": header}).execute()
        if new_rows:
            values_api.append(spreadsheetId=spreadsheet_id, range="Transactions!A:J",
                              valueInputOption="RAW", insertDataOption="INSERT_ROWS",
                              body={"values": new_rows}).execute()
        summary_values = [["Month", "Category", "Debit total (INR)", "Transaction count"]]
        summary_values.extend([[r["month"], r["category"], r["spend"], r["count"]] for r in summaries])
        values_api.clear(spreadsheetId=spreadsheet_id, range="'Monthly Summary'!A:D", body={}).execute()
        values_api.update(spreadsheetId=spreadsheet_id,
                          range=f"'Monthly Summary'!A1:D{len(summary_values)}",
                          valueInputOption="RAW", body={"values": summary_values}).execute()
    except Exception as exc:
        if isinstance(exc, SheetsError):
            raise
        raise SheetsError(f"Could not sync the spreadsheet. {_explain(exc)}") from exc
    return {"spreadsheet_id": spreadsheet_id, "month_filter": month,
            "transactions_found": len(txns), "transactions_added": len(new_rows),
            "transactions_already_present": len(txns) - len(new_rows),
            "summary_rows_written": len(summaries),
            "url": f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"}
