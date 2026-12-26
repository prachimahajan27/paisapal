"""Streamlit chat UI.  Run:  streamlit run app/ui.py"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from app import assistant, llm, queries
from app.admin import delete_all_data
from app.db import DB_PATH, init_db
from app.ingest import ingest_file, save_upload
from app.nudges import get_nudges

st.set_page_config(page_title="UPI Spend Assistant", page_icon="💸")
init_db()

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

with st.sidebar:
    if "demo" in DB_PATH.name:
        st.info("DEMO MODE - fake data, safe to screen-record")
    st.header("Statements")
    files = st.file_uploader("Upload GPay PDF / bank CSV", type=["pdf", "csv"], accept_multiple_files=True)
    if files and st.button("Import"):
        for f in files:
            res = ingest_file(save_upload(f.name, f.getvalue()))
            st.success(f"{f.name}: +{res['inserted']} new, {res['skipped_duplicates']} duplicates. "
                       f"Auto-tagged {res['auto_pct']}%.")
    ov = queries.get_data_overview()
    st.caption(f"{ov['transactions']} transactions | months: {', '.join(ov['months']) or 'none'}")
    st.caption(f"{ov['unreviewed_payments']} unreviewed payments")
    st.divider()
    st.subheader("Danger zone")
    if st.checkbox("I want to delete ALL my data") and st.button("Delete everything"):
        delete_all_data()
        st.session_state.pop("messages", None)
        st.rerun()

st.title("💸 UPI Spend Assistant")

nudges = get_nudges()
if nudges:
    with st.expander(f"{len(nudges)} things I'd like to ask you about", expanded=True):
        for n in nudges:
            st.write("• " + n)

if "messages" not in st.session_state:
    st.session_state.messages = assistant.load_history()

for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

ok, hint = llm.configured()
if not ok:
    st.warning(hint)
elif prompt := st.chat_input("Ask about your spending, or tell me what a payee is..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        with st.spinner("Checking your transactions..."):
            try:
                reply = assistant.chat(prompt)
            except llm.LLMError as e:
                reply = f"⚠️ {e}"
        st.markdown(reply)
    st.session_state.messages.append({"role": "assistant", "content": reply})
