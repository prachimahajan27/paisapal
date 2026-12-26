"""Backend-only Splitwise integration for manually reviewing UPI expenses."""
import json
import os
import re
import uuid
from datetime import date

import httpx

from app.db import get_conn, init_db
from app.extract import norm_key

BASE_URL = "https://secure.splitwise.com/api/v3.0"


class SplitwiseError(RuntimeError):
    pass


def _load_env():
    # API processes may not load .env themselves, so support it here too.
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def _key():
    _load_env()
    key = os.getenv("SPLITWISE_API_KEY", "").strip()
    if not key:
        raise SplitwiseError("Splitwise is not configured. Set SPLITWISE_API_KEY in .env and restart the backend.")
    return key


def _request(method, endpoint, **kwargs):
    try:
        response = httpx.request(
            method, f"{BASE_URL}/{endpoint.lstrip('/')}",
            headers={"Authorization": f"Bearer {_key()}"}, timeout=20, **kwargs,
        )
    except httpx.HTTPError as exc:
        raise SplitwiseError(f"Could not reach Splitwise: {exc.__class__.__name__}.") from exc
    if response.status_code == 429:
        raise SplitwiseError("Splitwise rate limit reached. Wait a little and retry.")
    if response.status_code in (401, 403):
        raise SplitwiseError("Splitwise rejected the API key or access. Check the key and account permissions.")
    if response.status_code >= 400:
        raise SplitwiseError(f"Splitwise returned HTTP {response.status_code}: {response.text[:300]}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise SplitwiseError("Splitwise returned an unreadable response.") from exc
    if payload.get("errors"):
        raise SplitwiseError(f"Splitwise could not complete the request: {payload['errors']}")
    return payload


def status():
    _load_env()
    configured = bool(os.getenv("SPLITWISE_API_KEY", "").strip())
    return {"configured": configured, "auth": "personal API key" if configured else None}


def current_user():
    return _request("GET", "get_current_user").get("user", {})


def groups():
    payload = _request("GET", "get_groups")
    return payload.get("groups", [])


def friends():
    payload = _request("GET", "get_friends")
    return payload.get("friends", [])


def preview(start_date, end_date, payee=None, merchant=None, query=None, db_path=None):
    """Find debit transactions in a date interval that have not been exported."""
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except (TypeError, ValueError) as exc:
        raise SplitwiseError("Use start_date and end_date in YYYY-MM-DD format.") from exc
    if end < start:
        raise SplitwiseError("end_date must be on or after start_date.")
    where = ["t.direction='debit'", "t.txn_date>=?", "t.txn_date<=?", "e.transaction_id IS NULL"]
    params = [start_date, end_date]
    if payee:
        where.append("t.payee_key LIKE ?")
        params.append(f"%{norm_key(payee)}%")
    if merchant:
        key = f"%{norm_key(merchant)}%"
        where.append("(t.payee_key LIKE ? OR REPLACE(LOWER(COALESCE(t.merchant,'')),' ','') LIKE ?)")
        params.extend([key, key])
    if query:
        terms = [norm_key(t) for t in re.findall(r"[a-zA-Z0-9]+", query)
                 if t.lower() not in {"and", "or", "similar", "like", "related", "to"}]
        terms = list(dict.fromkeys(t for t in terms if t))
        if not terms:
            raise SplitwiseError("Add a payee or merchant name to search for.")
        conditions = []
        for term in terms:
            key = f"%{term}%"
            conditions.append("(t.payee_key LIKE ? OR REPLACE(LOWER(COALESCE(t.merchant,'')),' ','') LIKE ?)")
            params.extend([key, key])
        where.append("(" + " OR ".join(conditions) + ")")
    conn = get_conn(db_path)
    rows = conn.execute(
        "SELECT t.id, t.txn_date, t.txn_time, t.amount, t.payee, t.merchant, t.category, t.upi_ref "
        "FROM transactions t LEFT JOIN splitwise_exports e ON e.transaction_id=t.id WHERE "
        + " AND ".join(where) + " ORDER BY t.txn_date, t.txn_time, t.id", params,
    ).fetchall()
    conn.close()
    txns = [dict(r) for r in rows]
    total = round(sum(float(t["amount"]) for t in txns), 2)
    return {"start_date": start_date, "end_date": end_date, "count": len(txns),
            "total": total, "currency_code": "INR", "transactions": txns,
            "transaction_ids": [t["id"] for t in txns]}


def create_group(name, member_ids, group_type="trip", confirmed=False):
    if not confirmed:
        raise SplitwiseError("Set confirmed=true after reviewing the group name and members.")
    name = (name or "").strip()
    if not name:
        raise SplitwiseError("Group name is required.")
    if group_type not in {"home", "trip", "couple", "other", "apartment", "house"}:
        raise SplitwiseError("Unsupported group type.")
    ids = list(dict.fromkeys(int(i) for i in member_ids))
    if any(i <= 0 for i in ids):
        raise SplitwiseError("Member IDs must be positive Splitwise friend IDs.")
    payload = {"name": name, "group_type": group_type}
    payload.update({f"users__{idx}__user_id": user_id for idx, user_id in enumerate(ids)})
    result = _request("POST", "create_group", json=payload)
    if result.get("success") is False:
        raise SplitwiseError(f"Splitwise did not create the group: {result.get('errors') or 'unknown error'}")
    group = result.get("group") or {}
    if not group.get("id"):
        raise SplitwiseError("Splitwise response did not include a created group ID.")
    return {"status": "created", "group": group}


def add_group_members(group_id, member_ids, confirmed=False):
    if not confirmed:
        raise SplitwiseError("Set confirmed=true after reviewing the group and members.")
    group_id = int(group_id)
    ids = list(dict.fromkeys(int(i) for i in member_ids))
    if group_id <= 0 or not ids or any(i <= 0 for i in ids):
        raise SplitwiseError("Choose a valid group and at least one valid friend.")
    added = []
    for user_id in ids:
        result = _request("POST", "add_user_to_group", json={"group_id": group_id, "user_id": user_id})
        if result.get("success") is False:
            raise SplitwiseError(f"Splitwise did not add friend {user_id}: {result.get('errors') or 'unknown error'}")
        added.append(user_id)
    return {"status": "updated", "group_id": group_id, "member_ids_added": added}


def create_expenses(transaction_ids, group_id, split_mode, description, friend_id=None,
                    expense_mode="per_transaction", confirmed=False, db_path=None):
    """Create Splitwise expenses for selected local UPI debit transactions."""
    if not confirmed:
        raise SplitwiseError("Set confirmed=true only after reviewing the preview and split.")
    ids = sorted(set(int(i) for i in transaction_ids))
    if not ids:
        raise SplitwiseError("Select at least one transaction.")
    if group_id < 0:
        raise SplitwiseError("group_id must be 0 or greater.")
    if split_mode not in {"group_equal", "friend_equal"}:
        raise SplitwiseError("split_mode must be group_equal or friend_equal.")
    if split_mode == "group_equal" and group_id == 0:
        raise SplitwiseError("Choose an existing group for an equal group split.")
    if split_mode == "friend_equal" and (friend_id is None or int(friend_id) <= 0):
        raise SplitwiseError("Choose the friend to split with.")
    if expense_mode not in {"per_transaction", "combined"}:
        raise SplitwiseError("expense_mode must be per_transaction or combined.")
    desc = (description or "").strip()
    if not desc:
        raise SplitwiseError("description is required.")
    init_db(db_path)
    conn = get_conn(db_path)
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT id, txn_date, txn_time, amount, direction, payee, merchant, upi_ref "
        f"FROM transactions WHERE id IN ({marks}) ORDER BY txn_date, txn_time", ids,
    ).fetchall()
    if len(rows) != len(ids):
        conn.close()
        raise SplitwiseError("One or more transaction IDs were not found in the local database.")
    if any(r["direction"] != "debit" for r in rows):
        conn.close()
        raise SplitwiseError("Only debit transactions can be sent as paid expenses.")
    already = conn.execute(
        f"SELECT transaction_id FROM splitwise_exports WHERE transaction_id IN ({marks})", ids,
    ).fetchall()
    if already:
        conn.close()
        raise SplitwiseError(f"Already exported transaction IDs: {[r['transaction_id'] for r in already]}")

    try:
        user = current_user()
        user_id = int(user["id"])
    except Exception:
        conn.close()
        raise
    batches = [rows] if expense_mode == "combined" else [[r] for r in rows]
    created = []
    try:
        for batch in batches:
            total = round(sum(float(r["amount"]) for r in batch), 2)
            start, end = batch[0]["txn_date"], batch[-1]["txn_date"]
            details = "UPI refs: " + ", ".join((r["upi_ref"] or f"row-{r['id']}") for r in batch)
            payload = {
                "cost": f"{total:.2f}", "description": desc,
                "details": f"Imported from {len(batch)} UPI payment(s), {start} to {end}. {details}",
                "date": f"{batch[0]['txn_date']}T{batch[0]['txn_time']}:00Z",
                "currency_code": "INR", "group_id": int(group_id),
            }
            if split_mode == "group_equal":
                payload["split_equally"] = True
            else:
                other_id = int(friend_id)
                friend_share = round(total / 2, 2)
                user_share = round(total - friend_share, 2)
                payload.update({
                    "users__0__user_id": user_id, "users__0__paid_share": f"{total:.2f}",
                    "users__0__owed_share": f"{user_share:.2f}",
                    "users__1__user_id": other_id, "users__1__paid_share": "0.00",
                    "users__1__owed_share": f"{friend_share:.2f}",
                })
            result = _request("POST", "create_expense", json=payload)
            expenses = result.get("expenses") or []
            if not expenses or not expenses[0].get("id"):
                raise SplitwiseError("Splitwise did not return an expense ID after creating an expense.")
            expense_id = int(expenses[0]["id"])
            batch_ids = [int(r["id"]) for r in batch]
            with conn:
                conn.executemany(
                    "INSERT INTO splitwise_exports (transaction_id, expense_id) VALUES (?,?)",
                    [(tx_id, expense_id) for tx_id in batch_ids],
                )
            created.append({"expense_id": expense_id, "transaction_ids": batch_ids, "total": total})
    except Exception as exc:
        conn.close()
        if created:
            raise SplitwiseError(
                f"Stopped after creating {len(created)} expense(s). They were saved locally; "
                f"check Splitwise before retrying. Details: {str(exc)[:200]}"
            ) from exc
        if isinstance(exc, SplitwiseError):
            raise
        raise SplitwiseError(str(exc)[:300]) from exc
    finally:
        if conn:
            conn.close()
    return {"status": "created", "expense_count": len(created), "expenses": created,
            "total": round(sum(x["total"] for x in created), 2), "currency_code": "INR",
            "split_mode": split_mode, "expense_mode": expense_mode}


def _resolve_friend(name, friend_list):
    q = norm_key(name)
    if not q:
        raise SplitwiseError("A friend name is required.")
    exact = [f for f in friend_list if norm_key(" ".join(filter(None, [f.get("first_name"), f.get("last_name")]))) == q]
    matches = exact or [f for f in friend_list if q in norm_key(" ".join(filter(None, [f.get("first_name"), f.get("last_name")]))) ]
    if len(matches) != 1:
        options = [" ".join(filter(None, [f.get("first_name"), f.get("last_name")])) for f in matches[:8]]
        if options:
            raise SplitwiseError(f"Friend name '{name}' is ambiguous. Matches: {options}")
        raise SplitwiseError(f"Couldn't find Splitwise friend '{name}'. Check the spelling or load friends first.")
    return matches[0]


def prepare_chat_action(start_date, end_date, query=None, group_name=None, create_group=False,
                        group_type="trip", member_names=None, group_id=None,
                        split_mode="group_equal", friend_name=None,
                        expense_mode="per_transaction", description=None, db_path=None):
    """Prepare an assistant-requested action. No Splitwise writes happen here."""
    if split_mode not in {"group_equal", "friend_equal"}:
        raise SplitwiseError("Choose a group-equal split or a friend-equal split.")
    if expense_mode not in {"per_transaction", "combined"}:
        raise SplitwiseError("Choose one expense per payment or one combined expense.")
    match = preview(start_date, end_date, query=query, db_path=db_path)
    if not match["transactions"]:
        raise SplitwiseError("No unexported debit payments matched those dates and search words.")

    friend_list = friends()
    resolved_members = [_resolve_friend(name, friend_list) for name in (member_names or [])]
    member_ids = list(dict.fromkeys(int(f["id"]) for f in resolved_members))
    friend_id = int(_resolve_friend(friend_name, friend_list)["id"]) if friend_name else None
    if split_mode == "friend_equal" and create_group and friend_id and friend_id not in member_ids:
        member_ids.append(friend_id)

    target_group_id = int(group_id or 0)
    if group_name:
        if create_group:
            if group_type not in {"home", "trip", "couple", "other", "apartment", "house"}:
                raise SplitwiseError("Unsupported Splitwise group type.")
            if split_mode == "group_equal" and not member_ids:
                raise SplitwiseError("Choose at least one friend for a new group-equal split.")
            target_group_id = 0
        else:
            matches = [g for g in groups() if norm_key(g.get("name")) == norm_key(group_name)]
            if len(matches) != 1:
                if not matches:
                    raise SplitwiseError(f"Couldn't find group '{group_name}'. Ask to create it, or choose a group in Share.")
                raise SplitwiseError(f"More than one Splitwise group is named '{group_name}'. Choose one in Share.")
            target_group_id = int(matches[0]["id"])
    if split_mode == "group_equal" and not (create_group or target_group_id):
        raise SplitwiseError("A group name or group ID is required for a group-equal split.")
    if split_mode == "friend_equal" and not friend_id:
        raise SplitwiseError("Name the one friend to split with.")

    payload = {
        "transaction_ids": match["transaction_ids"], "start_date": start_date, "end_date": end_date,
        "query": query, "group_name": group_name if create_group else None,
        "group_type": group_type, "member_ids": member_ids,
        "group_id": target_group_id, "split_mode": split_mode, "friend_id": friend_id,
        "expense_mode": expense_mode, "description": description or group_name or "Shared UPI expense",
    }
    init_db(db_path)
    conn = get_conn(db_path)
    with conn:
        active = conn.execute(
            "SELECT id FROM splitwise_pending_actions WHERE status='pending' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if active:
            conn.close()
            raise SplitwiseError("There is already a Splitwise action waiting for confirmation. Confirm or cancel that one first.")
        action_id = uuid.uuid4().hex[:12]
        conn.execute("INSERT INTO splitwise_pending_actions (id, payload) VALUES (?,?)",
                     (action_id, json.dumps(payload)))
    conn.close()
    return {"status": "awaiting_confirmation", "pending_id": action_id,
            "transaction_count": match["count"], "total": match["total"],
            "currency_code": match["currency_code"],
            "transactions": match["transactions"], "group_name": payload["group_name"],
            "member_names": [" ".join(filter(None, [f.get("first_name"), f.get("last_name")])) for f in resolved_members],
            "split_mode": split_mode, "expense_mode": expense_mode,
            "instruction": "Show this preview and ask for explicit confirmation. Do not call confirm until the user confirms in a later message."}


def pending_chat_action(db_path=None):
    conn = get_conn(db_path)
    row = conn.execute(
        "SELECT id, payload FROM splitwise_pending_actions WHERE status='pending' ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    conn.close()
    if not row:
        return None
    return {"id": row["id"], "payload": json.loads(row["payload"])}


def confirm_chat_action(expected_pending_id=None, db_path=None):
    pending = pending_chat_action(db_path)
    if not pending:
        raise SplitwiseError("There is no pending Splitwise action to confirm. Ask for a preview first.")
    action_id, payload = pending["id"], pending["payload"]
    if expected_pending_id and action_id != expected_pending_id:
        raise SplitwiseError("The pending Splitwise action changed. Ask for a fresh preview.")
    conn = get_conn(db_path)
    try:
        if payload.get("group_name") and not payload.get("group_id"):
            result = create_group(payload["group_name"], payload.get("member_ids", []),
                                  payload.get("group_type", "trip"), confirmed=True)
            payload["group_id"] = int(result["group"]["id"])
            with conn:
                conn.execute("UPDATE splitwise_pending_actions SET payload=? WHERE id=?",
                             (json.dumps(payload), action_id))
        ids = payload.get("transaction_ids", [])
        if ids:
            marks = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT transaction_id FROM splitwise_exports WHERE transaction_id IN ({marks})", ids
            ).fetchall()
            already = {int(r["transaction_id"]) for r in rows}
            remaining = [int(i) for i in ids if int(i) not in already]
        else:
            remaining = []
        if remaining:
            result = create_expenses(
                remaining, payload.get("group_id", 0), payload["split_mode"],
                payload["description"], payload.get("friend_id"), payload["expense_mode"],
                confirmed=True, db_path=db_path,
            )
        else:
            result = {"status": "already_created", "expense_count": 0, "total": 0}
        with conn:
            conn.execute("UPDATE splitwise_pending_actions SET status='confirmed' WHERE id=?", (action_id,))
        return {"status": "created", "group_id": payload.get("group_id"),
                "group_name": payload.get("group_name"), **result}
    finally:
        conn.close()


def cancel_chat_action(db_path=None):
    pending = pending_chat_action(db_path)
    if not pending:
        return {"status": "none_pending"}
    conn = get_conn(db_path)
    with conn:
        conn.execute("UPDATE splitwise_pending_actions SET status='cancelled' WHERE id=?", (pending["id"],))
    conn.close()
    return {"status": "cancelled", "pending_id": pending["id"]}
