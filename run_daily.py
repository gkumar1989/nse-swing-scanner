"""Used by GitHub. Builds the web page in site/.

Scans if a new trading day is due, or with --force. Otherwise it refreshes today's prices.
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
if "--force" in sys.argv or stale:
    try:
        scanner.run()
    except Exception as e:
        error = str(e)[:200] or type(e).__name__
        print("Scan failed:", error)
else:
    try:
        scanner.fill()
    except Exception as e:
        print("Company data failed:", e)
if scanner.OUT.exists() and now.weekday() < 5 and (now.hour, now.minute) >= (9, 15):
    try:
        live = scanner.live()
    except Exception as e:
        print("Live prices failed:", e)
    print("Live prices:", len(live["prices"]) if live else "not available")

site = here / "site"
site.mkdir(exist_ok=True)
for name in ("index.html", "manifest.json", "icon-192.png", "icon-512.png"):
    shutil.copy(here / name, site / name)
# The separate Tested Swing app: the same page, limited to the tested list.
swing = site / "swing"
swing.mkdir(exist_ok=True)
page = (here / "index.html").read_text()
for old, new in (('<html lang="en">', '<html lang="en" data-only="tested">'), ("<title>NSE Swing Scanner</title>", "<title>Tested Swing</title>"),
                 ("<h1>NSE Swing Scanner</h1>", "<h1>Tested Swing</h1>"), ('fetch("data",', 'fetch("../data",'),
                 ('href="icon-192.png"', 'href="icon-swing-192.png"'), ('content="#0b6b50"', 'content="#8f1166"')):
    assert old in page, old
    page = page.replace(old, new)
(swing / "index.html").write_text(page)
for name in ("manifest.json", "icon-swing-192.png", "icon-swing-512.png"):
    shutil.copy(here / "swing" / name, swing / name)
# The separate Swing Picks app (1 day, 1 week, 2 weeks), with its own page.
shutil.copytree(here / "picks", site / "picks", dirs_exist_ok=True)
data = json.loads(scanner.OUT.read_text()) if scanner.OUT.exists() else {}
(site / "data").write_text(json.dumps({**data, "live": live, "status": {"scanning": False, "error": error}}))
if error:
    (here / "scan_failed").touch()
