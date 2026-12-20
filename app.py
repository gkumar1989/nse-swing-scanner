"""Serves the app and runs the scan after each NSE trading day. Start: python app.py"""
import json
import os
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import scanner

HERE = Path(__file__).parent
STATIC = {"/manifest.json": "application/manifest+json", "/icon-192.png": "image/png", "/icon-512.png": "image/png"}
PORT = int(os.environ.get("PORT", 7860))
RUN_AT = (16, 15)  # India time, after the 15:30 close
LIVE_EVERY = 300  # seconds between live price updates
live = {"data": None, "tried": 0}
status = {"scanning": False, "error": None}


def last_due(now):
    """Most recent weekday 16:15 IST that has passed."""
    due = now.replace(hour=RUN_AT[0], minute=RUN_AT[1], second=0, microsecond=0)
    if due > now:
        due -= timedelta(days=1)
    while due.weekday() > 4:
        due -= timedelta(days=1)
    return due


def is_stale(now):
    try:
        data = json.loads(scanner.OUT.read_text())
        done = datetime.fromisoformat(data["scannedAt"])
        due = last_due(now)
        # Yahoo can publish a day late. Keep trying every 2 hours until the newest day arrives.
        late = data["date"] < str(due.date()) and now - done > timedelta(hours=2)
        return data.get("format") != scanner.FORMAT or done < due or late
    except (OSError, ValueError, KeyError):
        return True


def worker():
    while True:
        wait, now = 60, datetime.now(scanner.IST)
        if is_stale(now) and time.time() >= status.get("retry", 0):
            status.update(scanning=True, error=None)
            try:
                scanner.run()
            except Exception as e:
                print("Scan failed:", e, flush=True)
                status["error"] = str(e)[:200]
                status["retry"] = time.time() + 1800
            status["scanning"] = False
        if time.time() >= status.get("fill", 0):
            status["fill"] = time.time() + 1200
            try:
                scanner.fill()
            except Exception as e:
                print("Company data failed:", e, flush=True)
        if scanner.market_open(now) and time.time() - live["tried"] >= LIVE_EVERY:
            live["tried"] = time.time()
            try:
                live["data"] = scanner.live() or live["data"]
            except Exception as e:
                print("Live prices failed:", e, flush=True)
        time.sleep(wait)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            self.reply((HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/data":
            try:
                data = json.loads(scanner.OUT.read_text())
            except (OSError, ValueError):
                data = {}
            self.reply(json.dumps({**data, "live": live["data"], "status": status}).encode(), "application/json")
        elif path in STATIC:
            self.reply((HERE / path[1:]).read_bytes(), STATIC[path])
        else:
            self.send_error(404)

    def reply(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=worker, daemon=True).start()
    print(f"Open http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
