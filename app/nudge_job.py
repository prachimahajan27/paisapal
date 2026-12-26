"""Scheduled nudge job.   python -m app.nudge_job [--no-notify]

Writes data/nudges.txt, prints the nudges, and (macOS) shows a notification.
Cron example (daily 9pm):
  0 21 * * * cd "/path/to/Gpay" && .venv/bin/python -m app.nudge_job >> data/nudge.log 2>&1
"""
import subprocess
import sys
from pathlib import Path

from app.nudges import get_nudges


def run(notify=True, db_path=None, out_path="data/nudges.txt"):
    nudges = get_nudges(db_path=db_path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not nudges:
        out.write_text("")
        print("No nudges today.")
        return []
    text = "\n".join(f"- {n}" for n in nudges)
    out.write_text(text + "\n")
    print(text)
    if notify and sys.platform == "darwin":
        msg = f"{len(nudges)} things to review - open the chat"
        subprocess.run(["osascript", "-e",
                        f'display notification "{msg}" with title "UPI Spend Assistant"'], check=False)
    return nudges


if __name__ == "__main__":
    run(notify="--no-notify" not in sys.argv)
