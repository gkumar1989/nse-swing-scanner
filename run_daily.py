"""Used by GitHub. Builds the web page in site/.

Normal run: scan if a new trading day is due. With --live: only refresh today's prices.
"""
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

import app
import scanner

here = Path(__file__).parent
error = live = None
now = datetime.now(scanner.IST)
stale = app.is_stale(now)
refresh = "--live" in sys.argv and scanner.OUT.exists()
if "--force" in sys.argv or stale:
    try:
        scanner.run()
    except Exception as e:
        error = str(e)[:200] or type(e).__name__
        print("Scan failed:", error)
if refresh:
    try:
        live = scanner.live()
    except Exception as e:
        print("Live prices failed:", e)
    print("Live prices:", len(live["prices"]) if live else "not available")

site = here / "site"
site.mkdir(exist_ok=True)
for name in ("index.html", "manifest.json", "icon-192.png", "icon-512.png"):
    shutil.copy(here / name, site / name)
data = json.loads(scanner.OUT.read_text()) if scanner.OUT.exists() else {}
(site / "data").write_text(json.dumps({**data, "live": live, "status": {"scanning": False, "error": error}}))
if error:
    (here / "scan_failed").touch()
