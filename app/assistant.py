"""Phase 4: LLM assistant with tool calling. The LLM never computes totals - tools do."""
import json
import os
import re
from datetime import date

from app import queries, splitwise
from app import llm
from app.db import get_conn, init_db
from app.nudges import get_nudges
from app.summary import get_monthly_summary

HISTORY_LIMIT = 12
MAX_STEPS = 6

FILTER_PROPS = {
    "month": {"type": "string", "description": "YYYY-MM, e.g. 2026-11"},
    "start_date": {"type": "string", "description": "YYYY-MM-DD inclusive"},
    "end_date": {"type": "string", "description": "YYYY-MM-DD inclusive"},
    "merchant": {"type": "string", "description": "Merchant or payee name, e.g. Blinkit, Zomato"},
    "category": {"type": "string", "description": "Category, e.g. Food Delivery, Quick Commerce, Shopping, 'Commute (going)', Shopping burst, Unreviewed"},
    "payee": {"type": "string", "description": "Payee name fragment (person or business)"},
}

TOOLS = [
    {"name": "get_data_overview",
     "description": "What data exists: months loaded, row counts, date range, unreviewed count. Call first if unsure what is loaded.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_spend",
     "description": "Total spend (default debits, excluding self transfers) for any filter, optionally broken down. The ONLY source for totals.",
     "input_schema": {"type": "object", "properties": {
         **FILTER_PROPS,
         "direction": {"type": "string", "enum": ["debit", "credit"]},
         "group_by": {"type": "string", "enum": ["merchant", "category", "payee", "day", "month"]},
         "include_self": {"type": "boolean"}}}},
    {"name": "list_transactions",
     "description": "List individual transactions (newest first) for any filter.",
     "input_schema": {"type": "object", "properties": {
         **FILTER_PROPS,
         "direction": {"type": "string", "enum": ["debit", "credit"]},
         "limit": {"type": "integer"}}}},
    {"name": "tag_payee",
     "description": "Remember that a payee is something (e.g. 'my office scanner', 'rent'). Applies to all months. If the result is 'ambiguous', ask the user which candidate.",
     "input_schema": {"type": "object", "properties": {
         "payee": {"type": "string", "description": "Payee name as the user said it or as shown in transactions"},
         "label": {"type": "string", "description": "What it is, e.g. 'Office scanner'"},
         "category": {"type": "string", "description": "Optional category; defaults to the label"}},
         "required": ["payee", "label"]}},
    {"name": "get_unreviewed_days",
     "description": "Days that still have unknown/untagged payments, with top payees.",
     "input_schema": {"type": "object", "properties": {"month": {"type": "string"}, "limit": {"type": "integer"}}}},
    {"name": "compare_months",
     "description": "Compare spend between two months, grouped by category/merchant/payee.",
     "input_schema": {"type": "object", "properties": {
         "month_a": {"type": "string"}, "month_b": {"type": "string"},
         "group_by": {"type": "string", "enum": ["category", "merchant", "payee"]}},
         "required": ["month_a", "month_b"]}},
    {"name": "get_monthly_summary",
     "description": "Fast overview of one month: total spend and spend per category (self transfers excluded). Use for 'summarise my November'.",
     "input_schema": {"type": "object", "properties": {"month": {"type": "string", "description": "YYYY-MM"}},
                      "required": ["month"]}},
    {"name": "get_nudges",
     "description": "Things worth asking the user about: unknown-payment days and odd commute days.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "set_setting",
     "description": "Change a rule setting and reclassify. Keys: commute_start, commute_end (HH:MM), commute_max_amount, commute_label, burst_min_count, burst_max_amount, burst_label, self_names (comma separated names of the user, to detect self transfers).",
     "input_schema": {"type": "object", "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
                      "required": ["key", "value"]}},
    {"name": "prepare_splitwise_action",
     "description": "Prepare, but DO NOT execute, a Splitwise group/expense action from local UPI debit transactions. Call this for user requests to create a trip group, add selected friends, and/or split payments. It returns exact matching rows and total for user approval.",
     "input_schema": {"type": "object", "properties": {
         "start_date": {"type": "string", "description": "Inclusive YYYY-MM-DD"},
         "end_date": {"type": "string", "description": "Inclusive YYYY-MM-DD"},
         "query": {"type": "string", "description": "Optional merchant or payee words; leave out for all debits in the date range. Multiple words are OR-matched."},
         "group_name": {"type": "string", "description": "Name of the trip/group to create or use"},
         "create_group": {"type": "boolean", "description": "True only when the user asks to create a new group"},
         "group_type": {"type": "string", "enum": ["trip", "home", "couple", "other"]},
         "member_names": {"type": "array", "items": {"type": "string"}, "description": "Splitwise friends to add to a new group"},
         "group_id": {"type": "integer", "description": "Optional existing Splitwise group ID"},
         "split_mode": {"type": "string", "enum": ["group_equal", "friend_equal"]},
         "friend_name": {"type": "string", "description": "Friend for a friend-only equal split"},
         "expense_mode": {"type": "string", "enum": ["per_transaction", "combined"]},
         "description": {"type": "string"}},
         "required": ["start_date", "end_date", "split_mode", "expense_mode"]}},
    {"name": "confirm_splitwise_action",
     "description": "Execute the most recently previewed Splitwise action only after the user explicitly approved that preview in a later message. Never call in the same turn as prepare_splitwise_action.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "cancel_splitwise_action",
     "description": "Cancel the pending Splitwise action when the user asks to cancel or discard it.",
     "input_schema": {"type": "object", "properties": {}}},
]

TOOL_FUNCS = {
    "get_data_overview": queries.get_data_overview,
    "get_spend": queries.get_spend,
    "list_transactions": queries.list_transactions,
    "tag_payee": queries.tag_payee,
    "get_unreviewed_days": queries.get_unreviewed_days,
    "compare_months": queries.compare_months,
    "get_monthly_summary": get_monthly_summary,
    "get_nudges": get_nudges,
    "set_setting": queries.set_setting,
    "prepare_splitwise_action": splitwise.prepare_chat_action,
}


def system_prompt(today=None):
    today = today or date.today()
    return (
        f"You are a personal UPI spend assistant. Today is {today.isoformat()} "
        f"({today.strftime('%A')}). Currency is INR (use the ₹ symbol, Indian digit grouping is optional).\n"
        "Rules:\n"
        "- NEVER compute or estimate totals yourself. Always call tools and quote their numbers exactly.\n"
        "- Resolve 'this month', 'last month' etc. to YYYY-MM using today's date.\n"
        "- If the user tells you what a payee is (e.g. 'that is my office scanner'), call tag_payee. "
        "If the user says 'that'/'it', use the most recent payee from this conversation; if unclear, ask.\n"
        "- If tag_payee returns 'ambiguous', list the candidates and ask which one.\n"
        "- Payee names come from GPay with spaces stripped (e.g. PALAKGUPTA); you may read them naturally.\n"
        "- Category 'Commute (going)' = small weekday payments to people between 12-2pm (the return trip is by office cab, no payment). "
        "'Shopping burst' = days with many small payments, e.g. a market trip.\n"
        "- For Splitwise requests, use prepare_splitwise_action. Resolve missing years from loaded transaction dates; if unclear, ask. "
        "For 'all expenses' in a date range, omit query. Resolve friend names against Splitwise friends and do not guess if ambiguous. "
        "A group-equal split includes every group member; a friend-equal split is only between the user and that friend. "
        "Default to one expense per payment to preserve dates unless the user asks for a combined expense. "
        "Preview matching transactions, total, group, members, and split. Ask for explicit confirmation. Never execute in the same turn as the preview. "
        "On a later explicit 'yes/confirm/go ahead', call confirm_splitwise_action. If user says cancel, call cancel_splitwise_action.\n"
        "- Keep answers short and direct. Use a compact list only when showing several rows."
    )


def _explicit_confirmation(text):
    normalized = re.sub(r"[^a-z ]", "", (text or "").lower()).strip()
    if normalized in {"yes", "y", "yeah", "yep", "yes please", "yes do it", "yes go ahead",
                      "yes please do it", "confirm", "confirm it", "confirmed", "go ahead",
                      "do it", "please do", "please create it", "create it", "add it",
                      "add those", "sounds good", "looks good", "proceed"}:
        return True
    return bool(re.fullmatch(
        r"(yes|yeah|yep|sure|ok|okay)( please)?( add| create| do| approve| proceed| go ahead)?"
        r"( (it|them|this|that|these|those|all|the group|the expenses|the payments|the transactions))*",
        normalized,
    ))


def _explicit_cancel(text):
    normalized = re.sub(r"[^a-z ]", "", (text or "").lower()).strip()
    return normalized in {"cancel", "cancel it", "cancel that", "never mind", "nevermind", "no", "stop", "discard it"}


def run_tool(name, args, db_path=None, allow_confirm=False, allow_cancel=False, pending_id=None):
    if name == "confirm_splitwise_action":
        if not allow_confirm or not pending_id:
            return {"error": "Confirmation is allowed only after a preview and an explicit user approval in a later message."}
        try:
            return splitwise.confirm_chat_action(pending_id, db_path)
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}
    if name == "cancel_splitwise_action":
        if not allow_cancel:
            return {"error": "Only cancel a pending action when the user explicitly asks to cancel it."}
        return splitwise.cancel_chat_action(db_path)
    fn = TOOL_FUNCS.get(name)
    if not fn:
        return {"error": f"unknown tool {name}"}
    try:
        return fn(**(args or {}), db_path=db_path)
    except Exception as e:  # return the error to the model so it can recover
        return {"error": f"{type(e).__name__}: {e}"}


def load_history(db_path=None, limit=HISTORY_LIMIT):
    conn = get_conn(db_path)
    rows = conn.execute("SELECT role, content FROM chat_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    msgs = [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


def save_turn(user_msg, reply, db_path=None):
    conn = get_conn(db_path)
    with conn:
        conn.execute("INSERT INTO chat_history (role, content) VALUES ('user', ?)", (user_msg,))
        conn.execute("INSERT INTO chat_history (role, content) VALUES ('assistant', ?)", (reply,))
    conn.close()


def chat(user_msg, db_path=None, provider=None, today=None):
    init_db(db_path)
    pending_before = splitwise.pending_chat_action(db_path)
    allow_confirm = bool(pending_before and _explicit_confirmation(user_msg))
    allow_cancel = bool(pending_before and _explicit_cancel(user_msg))
    if allow_confirm:
        try:
            result = splitwise.confirm_chat_action(pending_before["id"], db_path)
            group = f"Created **{result['group_name']}** and " if result.get("group_name") else ""
            reply = (f"{group}added {result.get('expense_count', 0)} Splitwise expense(s) "
                     f"totalling ₹{result.get('total', 0):.2f}.")
        except Exception as exc:
            reply = f"I couldn’t finish the Splitwise action: {str(exc)[:250]}"
        save_turn(user_msg, reply, db_path)
        return reply
    if allow_cancel:
        splitwise.cancel_chat_action(db_path)
        reply = "Cancelled the pending Splitwise action. Nothing was sent."
        save_turn(user_msg, reply, db_path)
        return reply

    provider = provider or llm.make_provider()
    msgs = [{"role": m["role"], "text": m["content"]} for m in load_history(db_path)]
    msgs.append({"role": "user", "text": user_msg})
    reply = None
    for _ in range(MAX_STEPS):
        resp = provider.generate(system_prompt(today), msgs, TOOLS)
        msgs.append({"role": "assistant", "text": resp.text, "tool_calls": resp.tool_calls, "raw": resp.raw})
        if not resp.tool_calls:
            reply = resp.text.strip() or "I couldn't produce an answer - could you rephrase?"
            break
        results = [{"id": c["id"], "name": c["name"], "output": run_tool(
                       c["name"], c["args"], db_path, allow_confirm, allow_cancel,
                       pending_before["id"] if pending_before else None)}
                   for c in resp.tool_calls]
        msgs.append({"role": "tool", "results": results})
    if reply is None:
        reply = "I got stuck working that out - could you rephrase or narrow it down?"
    save_turn(user_msg, reply, db_path)
    return reply
