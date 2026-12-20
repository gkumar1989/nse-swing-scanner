"""Used by GitHub. Prints how many seconds to wait before the next run today, or "stop".

GitHub's own timer often starts late, so each run starts the next one until the day's scan is done.
"""
import json
from datetime import datetime

import scanner


def wait(now, data_day):
    """Seconds until the next run, or None when nothing more is due today."""
    at = lambda h, m: now.replace(hour=h, minute=m, second=0, microsecond=0)
    if now.weekday() > 4 or data_day >= str(now.date()):
        return None
    if now < at(5, 0):
        return None  # too early to keep a runner waiting
    if now < at(9, 20):
        return int((at(9, 20) - now).total_seconds())
    if now < at(15, 35):
        return 15 * 60
    if now < at(16, 20):
        return int((at(16, 20) - now).total_seconds()) + 1
    if now < at(20, 30):
        return 30 * 60  # today's closing prices have not arrived yet, or it is a holiday
    return None


if __name__ == "__main__":
    try:
        data = json.loads(scanner.OUT.read_text())
        day, missing = data["date"], scanner.todo(data)
    except (OSError, ValueError, KeyError):
        day, missing = "", []
    seconds = wait(datetime.now(scanner.IST), day)
    if seconds is None and missing:
        seconds = 180  # one small run to fill in company data that Yahoo refused after the scan
    print("stop" if seconds is None else seconds)
