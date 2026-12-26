"""Google Sheets sign-in and sync, with Google itself faked."""
import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("google_auth_oauthlib")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient
from requests_oauthlib import OAuth2Session

from app import db as dbmod
from app import google_sheets as gs
from app.demo_data import build


@pytest.fixture()
def client(tmp_path, monkeypatch):
    path = tmp_path / "demo.db"
    build(path)
    monkeypatch.setattr(dbmod, "DB_PATH", path)
    secrets_file = tmp_path / "credentials.json"
    secrets_file.write_text(json.dumps({"web": {
        "client_id": "test-client", "client_secret": "test-secret",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token"}}))
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRETS_FILE", str(secrets_file))
    monkeypatch.setenv("GOOGLE_SHEETS_TOKEN_FILE", str(tmp_path / "token.json"))
    monkeypatch.setattr(gs, "_pending", None)
    monkeypatch.setattr(gs, "_last_error", None)
    from app.api import app
    return TestClient(app)


def _start(client):
    url = client.get("/api/sheets/auth-url").json()["authorization_url"]
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def test_sign_in_sends_the_verifier_google_expects(client, monkeypatch):
    sent = {}

    def fake_fetch(self, token_uri, **kwargs):
        sent.update(kwargs)
        self.token = {"access_token": "a", "refresh_token": "r", "expires_at": 9999999999, "scope": gs.SCOPES}
        return self.token

    monkeypatch.setattr(OAuth2Session, "fetch_token", fake_fetch)
    q = _start(client)
    r = client.get("/api/sheets/oauth/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/#share"
    digest = hashlib.sha256(sent["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == q["code_challenge"]
    s = client.get("/api/sheets/status").json()
    assert s["connected"] is True and s["last_error"] is None


@pytest.mark.parametrize("params, expected", [
    ({"error": "access_denied"}, "not approved"),
    ({"code": "c", "state": "wrong"}, "no longer active"),
])
def test_failed_sign_in_returns_to_the_app_with_a_reason(client, params, expected):
    q = _start(client)
    r = client.get("/api/sheets/oauth/callback", params={"state": q["state"], **params}, follow_redirects=False)
    assert r.status_code == 303
    s = client.get("/api/sheets/status").json()
    assert s["connected"] is False and expected in s["last_error"]


class _Call:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeSheet:
    """Just enough of the Sheets API to hold rows between syncs."""
    def __init__(self):
        self.ids, self.requested = [], set()

    def values(self):
        return self

    def get(self, spreadsheetId, range=None, fields=None):
        self.requested.add(spreadsheetId)
        if fields:
            return _Call({"sheets": [{"properties": {"title": t}} for t in ("Transactions", "Monthly Summary")]})
        return _Call({"values": [[str(i)] for i in self.ids]})

    def update(self, **kwargs):
        return _Call({})

    clear = update

    def append(self, body, **kwargs):
        self.ids += [row[0] for row in body["values"]]
        return _Call({})


def test_sync_accepts_a_link_and_is_safe_to_repeat(client, monkeypatch):
    sheet = FakeSheet()
    monkeypatch.setattr(gs, "_service", lambda: sheet)
    body = {"spreadsheet_id": "https://docs.google.com/spreadsheets/d/abc_123-X/edit#gid=0"}
    first = client.post("/api/sheets/sync", json=body).json()
    assert first["spreadsheet_id"] == "abc_123-X" and sheet.requested == {"abc_123-X"}
    assert first["transactions_added"] == first["transactions_found"] > 80
    assert client.post("/api/sheets/sync", json=body).json()["transactions_added"] == 0


def test_disabled_api_is_explained(client, monkeypatch):
    class Disabled:
        def create(self, body):
            raise RuntimeError("Google Sheets API has not been used in project 1 before or it is disabled.")

    monkeypatch.setattr(gs, "_service", lambda: Disabled())
    r = client.post("/api/sheets/create", json={})
    assert r.status_code == 400 and "turned off" in r.json()["detail"]
