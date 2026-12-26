"""Start Khata and open it in your browser.   python -m app.serve
Demo (fake data):  UPI_DB_PATH=data/demo.db python -m app.serve
"""
import threading
import webbrowser

import uvicorn

HOST, PORT = "127.0.0.1", 8000     # localhost only: nobody else on your network can open it

if __name__ == "__main__":
    threading.Timer(1.2, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    uvicorn.run("app.api:app", host=HOST, port=PORT, log_level="warning")
