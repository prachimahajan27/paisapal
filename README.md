# Khata - UPI spend assistant

Your data lives in ONE file: data/upi.db (SQLite, created automatically). Close/reopen anything - it stays.
Upload each statement once; re-uploads are safe (duplicates skipped).

Start the app:   python -m app.serve            (opens http://127.0.0.1:8000)
Demo / Reel:     python -m app.demo_data ; UPI_DB_PATH=data/demo.db python -m app.serve
Setup:           pip install -r requirements.txt ; create .env (see .env.example)
LLM check:       python -m app.llm --ping
Import (CLI):    python -m app.importer data/<statement>.pdf
Tuning report:   python -m app.review
Nudges (cron):   python -m app.nudge_job
Backup:          python -m app.backup
Tests:           python -m pytest -q
(Old Streamlit UI still works: streamlit run app/ui.py)

## Splitwise backend test

Register an app at [Splitwise Apps](https://secure.splitwise.com/apps), then copy the value under **API keys** from the app details page. The backend sends it as `Authorization: Bearer ...`. Do not use the Consumer Key or Consumer Secret shown elsewhere on that page; those are for OAuth. Put the personal API key in `.env` as `SPLITWISE_API_KEY=...`, then restart the backend. Treat the key like a password. This self-serve API is intended for personal/hobby use and has conservative limits; see Splitwise's [official API terms and docs](https://dev.splitwise.com/).

With the server running, first check `GET /api/splitwise/status`, then fetch `GET /api/splitwise/groups` and `GET /api/splitwise/friends` to identify numeric IDs. Preview local debit transactions:

```sh
curl -s http://127.0.0.1:8000/api/splitwise/preview \
  -H 'Content-Type: application/json' \
  -d '{"start_date":"2026-07-02","end_date":"2026-07-05","payee":"Abhinav"}'
```

The frontend's **Share** page now has the same preview, member/group selection, split mode, and expense mode. After checking the returned transaction list and total, create the expense using the exact returned `transaction_ids`. Example for one-friend equal splits:

```sh
curl -s http://127.0.0.1:8000/api/splitwise/create \
  -H 'Content-Type: application/json' \
  -d '{"transaction_ids":[1,2],"group_id":0,"split_mode":"friend_equal","friend_id":456,"expense_mode":"per_transaction","description":"Payments to Abhinav, July 2–5","confirmed":true}'
```

The Share page can create trip groups and add friends, split among all members of a selected group, split just between you and one friend, and create one Splitwise expense per payment or one combined expense. Every write asks for confirmation. Exported transaction IDs are stored locally so they cannot be added again. A multi-expense batch can partially succeed if Splitwise returns an error midway; the API reports how many were created, so check Splitwise before retrying.

The **Ask** chat can also prepare a new group-and-expense request. For example: “Create Trip Mussoorie, add Abhinav Rana, and split all payments from 2026-11-20 through 2026-11-25 equally.” It previews matching transactions and asks for confirmation; reply “confirm” to execute or “cancel” to discard. If the year is unclear, provide it explicitly. Chat actions use the same Splitwise API key and duplicate tracking.

## Google Sheets backend test

In Google Cloud, enable the Google Sheets API and create OAuth credentials for a web application. Add `http://127.0.0.1:8000/api/sheets/oauth/callback` as an authorized redirect URI. Download the client JSON as `credentials.json` in the project root (this file is ignored by Git). Add `GOOGLE_OAUTH_CLIENT_SECRETS_FILE=credentials.json` and `GOOGLE_OAUTH_REDIRECT_URI=http://127.0.0.1:8000/api/sheets/oauth/callback` to `.env`, then restart the backend. If the OAuth consent screen is in Testing mode, add your Google account as a test user. Google requires the user to consent to the requested Sheets scope. See Google's [Sheets API quickstart](https://developers.google.com/workspace/sheets/api/quickstart/python) for setup.

With the server running, go to the frontend's **Share** page and click **Connect Google**. Or call `GET /api/sheets/auth-url` and open the returned URL. Google redirects to the backend callback and saves a refreshable token locally in `data/google_sheets_token.json` with owner-only file permissions. The scope lets the app read and edit spreadsheets in your Google account; keep the token file private. On the Share page, create a new sheet or paste the link (or ID) of an existing one, optionally select a month, then confirm sync. If sign-in fails, the Share page shows the reason; the usual ones are the Sheets API not being enabled, or your account missing from the test users. While the consent screen is in Testing mode, Google expires the sign-in after 7 days, so you will need to connect again. The API endpoints are also available for backend testing:

```sh
curl -s http://127.0.0.1:8000/api/sheets/create \
  -H 'Content-Type: application/json' \
  -d '{"title":"UPI Spend Tracker"}'

curl -s http://127.0.0.1:8000/api/sheets/sync \
  -H 'Content-Type: application/json' \
  -d '{"spreadsheet_id":"YOUR_SPREADSHEET_ID"}'
```

Sync writes transaction rows and a monthly category summary. It uses the local transaction ID in the sheet to avoid appending the same transaction twice. Add `"month":"2026-07"` to sync only that month's transaction rows and summary. `DELETE /api/sheets/connection` removes the saved local token.
