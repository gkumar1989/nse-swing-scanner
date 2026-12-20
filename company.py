"""Promoter holding, next results date and recent news for each screened share, from Yahoo Finance.

Pledged shares are not here: the official sources do not allow automated collection, so the app
links to the official page and the user records the answer on their own phone.
"""
import re
import time
from datetime import date, datetime, timedelta, timezone

LOW_HOLDING = .35     # flag promoter and insider holding below this
RESULTS_SOON = 14     # flag results due within this many days
NEWS_DAYS = 30
RISK = re.compile(r"\b(fraud|scam|probe|investigat\w*|raid\w*|sebi|penalt\w*|fined|default\w*|insolven\w*|bankrupt\w*|"
                  r"resign\w*|quits?|auditors?|pledg\w*|downgrad\w*|lawsuit|arrest\w*|bann?ed|recall\w*|"
                  r"plung\w*|slump\w*|crash\w*|loss(?:es)?|warning)\b", re.I)
COMMON = {"india", "indian", "shree", "shri", "global", "national", "united", "general", "bharat", "hindustan", "first"}


def quarter_end(d):
    """The first calendar quarter end on or after day d."""
    m = (d.month + 2) // 3 * 3
    return date(d.year + m // 12, m % 12 + 1, 1) - timedelta(days=1)


def next_results(today, last_quarter, dates, estimated):
    """Yahoo's date when it has a future one, otherwise the legal window: 45 days after a quarter, 60 after March."""
    ahead = sorted(d for d in dates if d >= today)
    if ahead:
        days = (ahead[0] - today).days
        return {"soon": days <= RESULTS_SOON, "text": f"{'Expected around' if estimated else 'Due on'} {ahead[0]:%-d %b %Y} (Yahoo). Confirm the date on NSE."}
    if not last_quarter:
        # Without Yahoo's help, use the calendar: the quarter that ended last, if its results may still be due.
        ended = date(today.year, (today.month - 1) // 3 * 3 + 1, 1) - timedelta(days=1)
        last = ended + timedelta(days=60 if ended.month == 3 else 45)
        if today <= last:
            return {"soon": True, "text": f"Results for the quarter to {ended:%-d %b %Y} are due by {last:%-d %b %Y} and may already be out. Check NSE."}
        last_quarter = ended
    q = quarter_end(last_quarter + timedelta(days=1))
    last = q + timedelta(days=60 if q.month == 3 else 45)
    if today > last:
        return {"soon": None, "text": f"Results for the quarter to {q:%-d %b %Y} should be out, but Yahoo does not show them. Check NSE."}
    return {"soon": today > q, "text": f"No exact date yet. By rule they come after {q:%-d %b %Y} and by {last:%-d %b %Y}."
            + (" They could come any day." if today > q else "")}


def about(title, symbol, name):
    """Whether a headline names this company, as Yahoo also returns general market news."""
    words = re.findall(r"[A-Za-z0-9&]+", name)
    key = words[0] if words and len(words[0]) >= 5 and words[0].lower() not in COMMON else " ".join(words[:2])
    found = lambda k: len(k) >= 3 and re.search(rf"\b{re.escape(k)}\b", title, re.I)
    return bool(found(key) or found(symbol))


def headlines(items, symbol, name, now):
    out = []
    for n in items or []:
        c = n.get("content") or n
        title, link = c.get("title"), (c.get("canonicalUrl") or {}).get("url") or c.get("link")
        try:
            when = datetime.fromisoformat(c["pubDate"].replace("Z", "+00:00"))
        except (KeyError, ValueError, AttributeError):
            continue
        if title and link and link.startswith("https://") and (now - when).days <= NEWS_DAYS and about(title, symbol, name):
            out.append({"title": title[:160], "url": link, "by": (c.get("provider") or {}).get("displayName") or "",
                        "on": str(when.date()), "risk": bool(RISK.search(title))})
    return sorted(out, key=lambda x: x["on"], reverse=True)[:5]


def one(symbol, name, today, funda=None):
    """Checks for one company. Its holding and last quarter come with the fundamentals."""
    import yfinance as yf
    t, funda = yf.Ticker(symbol + ".NS"), funda or {}
    out = {"holding": funda.get("holding"), "news": None, "dated": False}
    last, dates, estimated = date.fromisoformat(funda["quarter"]) if funda.get("quarter") else None, [], True
    try:
        cal = t.calendar or {}
        out["dated"] = bool(cal)
        dates = [d.date() if isinstance(d, datetime) else d for d in cal.get("Earnings Date") or []]
        estimated = cal.get("Is Earnings Date Estimate", True)
    except Exception as e:
        print(f"Results date for {symbol}: {e}")
    out["results"] = next_results(today, last, dates, estimated)
    try:
        out["news"] = headlines(t.news, symbol, name, datetime.now(timezone.utc))
    except Exception as e:
        print(f"News for {symbol}: {e}")
    if out["holding"] is not None:
        out["low"] = out["holding"] < LOW_HOLDING * 100
    return out
