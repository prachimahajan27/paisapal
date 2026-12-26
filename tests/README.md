# UPI Spend Assistant

Your data lives in ONE file: data/upi.db (SQLite, created automatically). Close/reopen anything - it stays.
Upload each statement once; re-uploads are safe (duplicates skipped).

Setup:     pip install -r requirements.txt ; create .env (see .env.example)
Import:    python -m app.importer data/<statement>.pdf     (or .csv)
Classify:  python -m app.classify
Review:    python -m app.review
Chat UI:   streamlit run app/ui.py
Nudges:    python -m app.nudge_job
Backup:    python -m app.backup
Demo/Reel: python -m app.demo_data ; UPI_DB_PATH=data/demo.db streamlit run app/ui.py
Tests:     python -m pytest -q
LLM check: python -m app.llm --ping
