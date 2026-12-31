"""Daily NSE swing scan. Applies 10 rules and writes data/data.json."""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

import company as company_checks
import fundamentals
import ta
import picks
import tested
import tracker

IST = timezone(timedelta(hours=5, minutes=30))
OUT = Path(__file__).parent / "data" / "data.json"
FORMAT = 11
CHART_DAYS = 160
CRORE = 1e7

# ---- Change your rules here ----
MIN_MCAP_CR = 500        # rule 1
MIN_VALUE_CR = 1         # rule 2
SMA_RISING_DAYS = 20     # rule 6
ABOVE_LOW = 1.30         # rule 7: at least 30% above the 52-week low
NEAR_HIGH = 0.85         # rule 8: not more than 15% below the 52-week high
VOLUME_RATIO = 1.5       # rule 10
YEAR = 252               # trading days in 52 weeks
# --------------------------------


def passing_days(df, mcap_cr):
    """The recent days on which the stock met all 10 rules (same rules as evaluate)."""
    if len(df) < YEAR or mcap_cr is None or mcap_cr <= MIN_MCAP_CR:
        return set()
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    ema50 = c.ewm(span=50, adjust=False).mean()
    sma150, sma200 = c.rolling(150).mean(), c.rolling(200).mean()
    hi, lo = h.rolling(YEAR).max(), l.rolling(YEAR).min()
    rising = (sma200.diff() > 0).astype(int).rolling(SMA_RISING_DAYS).sum() == SMA_RISING_DAYS
    ok = ((c * v / CRORE > MIN_VALUE_CR) & (ema50 > sma150) & (sma150 > sma200) & (c > ema50)
          & rising & (c >= lo * ABOVE_LOW) & (c >= hi * NEAR_HIGH) & (c < hi)
          & (v.rolling(5).mean() >= v.rolling(20).mean() * VOLUME_RATIO))
    return {str(d.date()) for d in df.index[-tracker.REPLAY_DAYS:][ok.iloc[-tracker.REPLAY_DAYS:]]}


def chart(df, b):
    """The last 160 days of candles, averages and indicators."""
    tidy = lambda s: [None if pd.isna(x) else round(float(x), 2) for x in s[-CHART_DAYS:]]
    b.prepare()
    c = df["Close"]
    return {"d": b.days[-CHART_DAYS:], "o": tidy(b.o), "h": tidy(b.h), "l": tidy(b.l), "c": tidy(b.c),
            "v": [int(x) for x in b.v[-CHART_DAYS:]], "ema20": tidy(b.ema20), "ema50": tidy(b.ema50),
            "sma150": tidy(c.rolling(150).mean().to_numpy()), "sma200": tidy(c.rolling(200).mean().to_numpy()),
            "rsi": tidy(b.rsi), "macd": tidy(b.macd), "signal": tidy(b.signal), "vwap": b.vwap_line(),
            "upper": tidy(b.upper), "lower": tidy(b.lower)}


def evaluate(df, mcap_cr):
    """Return the stock's numbers and the rules it failed, or None if history is too short."""
    df = df.dropna(subset=["Close", "High", "Low", "Volume"])
    if len(df) < YEAR:
        return None
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    close = float(c.iloc[-1])
    ema50 = float(c.ewm(span=50, adjust=False).mean().iloc[-1])
    sma150 = float(c.rolling(150).mean().iloc[-1])
    s200 = c.rolling(200).mean()
    sma200 = float(s200.iloc[-1])
    hi, lo = float(h.iloc[-YEAR:].max()), float(l.iloc[-YEAR:].min())
    v20 = float(v.iloc[-20:].mean())
    ratio = float(v.iloc[-5:].mean()) / v20 if v20 else 0.0
    value_cr = close * float(v.iloc[-1]) / CRORE
    rules = {
        1: mcap_cr is not None and mcap_cr > MIN_MCAP_CR,
        2: value_cr > MIN_VALUE_CR,
        3: ema50 > sma150,
        4: sma150 > sma200,
        5: close > ema50,
        6: bool((s200.diff().iloc[-SMA_RISING_DAYS:] > 0).all()),
        7: close >= lo * ABOVE_LOW,
        8: close >= hi * NEAR_HIGH,
        9: close < hi,
        10: ratio >= VOLUME_RATIO,
    }
    prev = float(c.iloc[-2])
    return {
        "close": round(close, 2), "change": round((close / prev - 1) * 100, 2),
        
        "ema50": round(ema50, 2), "sma150": round(sma150, 2), "sma200": round(sma200, 2),
        "hi52": round(hi, 2), "lo52": round(lo, 2), "volRatio": round(ratio, 2),
        "valueCr": round(value_cr, 2),
        "mcapCr": round(mcap_cr) if mcap_cr is not None else None,
        "failed": [k for k, ok in rules.items() if not ok],
    }


def universe():
    """{symbol: (name, market cap in crore or None)} for NSE shares."""
    import yfinance as yf
    from yfinance import EquityQuery as Q

    found = {}
    try:
        query = Q("and", [Q("eq", ["region", "in"]), Q("eq", ["exchange", "NSI"])])
        offset = 0
        while True:
            page = yf.screen(query, offset=offset, size=250, sortField="ticker", sortAsc=True)
            quotes = page.get("quotes", [])
            for q in quotes:
                s = q.get("symbol", "")
                if s.endswith(".NS") and not s.endswith(("-SM.NS", "-ST.NS")):
                    cap = q.get("marketCap")
                    found[s] = (q.get("longName") or q.get("shortName") or s,
                                cap / CRORE if cap else None)
            offset += len(quotes)
            if not quotes or offset >= page.get("total", 0):
                break
    except Exception as e:
        print("Yahoo stock list failed:", e)
        found = {}
    if len(found) >= 1000:
        return found

    raise RuntimeError("Yahoo's share list is not available")


def lookup_mcap(symbol):
    import yfinance as yf
    try:
        cap = yf.Ticker(symbol).fast_info["marketCap"]
        return cap / CRORE if cap else None
    except Exception:
        return None


def history(symbols):
    import yfinance as yf
    frames = {}
    for i in range(0, len(symbols), 100):
        batch = symbols[i:i + 100]
        for attempt in range(3):
            try:
                d = yf.download(batch, period="2y", interval="1d", group_by="ticker",
                                auto_adjust=False, progress=False, threads=8)
            except Exception as e:
                print("Download problem:", e)
                d = pd.DataFrame()
            for s in batch:
                if not d.empty and s in d.columns.get_level_values(0):
                    f = d[s].dropna(subset=["Close"])
                    if len(f):
                        frames[s] = f
            batch = [s for s in batch if s not in frames]
            if not batch:
                break
            time.sleep(2 * (attempt + 1))
        print(f"Prices: {len(frames)} of {min(i + 100, len(symbols))}", flush=True)
    return frames


def newest(symbols):
    """The latest day of each stock as a one-row table."""
    import yfinance as yf
    rows = {}
    for i in range(0, len(symbols), 100):
        batch = symbols[i:i + 100]
        try:
            d = yf.download(batch, period="1d", interval="1d", group_by="ticker",
                            auto_adjust=False, progress=False, threads=8)
        except Exception as e:
            print("Newest prices:", e)
            continue
        for s in batch:
            if not d.empty and s in d.columns.get_level_values(0):
                f = d[s].dropna(subset=["Close", "High", "Low"])
                if len(f):
                    rows[s] = f.iloc[-1:]
    return rows


def add_newest(frames):
    """Yahoo leaves the last close blank in long histories for hours, so fetch that day separately."""
    for s, row in newest(list(frames)).items():
        f = frames[s]
        if row.index[-1] >= f.index[-1]:
            frames[s] = pd.concat([f[f.index < row.index[-1]], row[f.columns]])
    return frames


def run():
    stocks = universe()
    # Known small companies can never pass rule 1 and are kept out to save time.
    wanted = [s for s, (_, cap) in stocks.items() if cap is None or cap > MIN_MCAP_CR]
    frames = add_newest(history(wanted))
    print("Newest day per stock:", pd.Series([str(f.index[-1].date()) for f in frames.values()]).value_counts().head(4).to_dict())
    if len(frames) < 0.7 * len(wanted) or not frames:
        raise RuntimeError(f"Only {len(frames)} of {len(wanted)} stocks downloaded; "
                           "keeping the previous results")
    # Before 16:00 India time, today's prices are not final.
    now = datetime.now(IST)
    final = now.date() if now.hour >= 16 else now.date() - timedelta(days=1)
    frames = {s: f[[d.date() <= final for d in f.index]].dropna(subset=["High", "Low", "Volume"])
              for s, f in frames.items()}
    frames = {s: f for s, f in frames.items() if len(f)}
    days = pd.Series([f.index[-1].date() for f in frames.values()])
    day = days.mode().iloc[-1]  # the trading day most stocks have
    results, prices, checked = [], {}, 0
    bars, passed, tflags = {}, {}, {}
    for s, f in frames.items():
        f = f[[d.date() <= day for d in f.index]]
        if len(f):
            bars[s[:-3]] = ta.Bars(f)
        if f.empty or f.index[-1].date() != day:
            continue  # suspended, or price not updated
        name, cap = stocks[s]
        sym = s[:-3]
        prices[sym] = round(float(f["Close"].iloc[-1]), 2)
        r = evaluate(f, cap)
        if r is None:
            continue
        checked += 1
        if cap is None and len(r["failed"]) <= 2:
            cap = lookup_mcap(s)
            r = evaluate(f, cap)
        passed[sym] = passing_days(f, cap)
        if cap and len(f) >= YEAR + 21:
            tflags[sym] = tested.flags(f, cap, sys.modules[__name__])
        if len(r["failed"]) <= 1:
            results.append({"symbol": sym, "name": name, **r})
    results.sort(key=lambda r: (len(r["failed"]), -r["volRatio"]))
    seen = pd.Series([d for b in bars.values() for d in b.days]).value_counts()
    calendar = sorted(seen[seen >= len(bars) * .5].index)
    chosen = tested.select(tflags)
    today = chosen.get(str(day), {})
    trec = tested.update(OUT.with_name("tested.json"), bars, chosen, calendar)
    dips = picks.select(tflags, bars)
    prec = picks.update(OUT.with_name("picks.json"), bars, dips, calendar)
    for r in results:
        if r["symbol"] in today:
            r["tested"] = round(today[r["symbol"]], 3)
            r["rise"] = round(float(tflags[r["symbol"]].loc[str(day), "mom"]) * 100, 1)
    checked_ok = [r["symbol"] for r in results if not r["failed"] or "tested" in r]
    company = fundamentals.check_all(checked_ok, OUT.with_name("fundamentals.json"), day,
                                     {r["symbol"]: r["mcapCr"] for r in results})
    scores = {s: x["score"] for s, x in company.items() if x}
    record = tracker.update(OUT.with_name("record.json"), bars, passed, calendar, scores)
    for r in results:
        b, r["funda"] = bars[r["symbol"]], company.get(r["symbol"])
        r["company"] = None if r["failed"] and "tested" not in r else company_checks.one(r["symbol"], r["name"], day, r["funda"])
        r["chart"], r["plans"], r["noPlan"] = chart(frames[r["symbol"] + ".NS"].iloc[:len(b.c)], b), {}, {}
        cut = max(0, len(b.c) - CHART_DAYS)
        r["tech"] = ta.overview(b, len(b.c) - 1)
        r["tech"]["boxes"] = [[t, j - cut, round(lo, 2), round(hi, 2)] for t, j, lo, hi in r["tech"]["boxes"]]
        for kind, x in record["logic"].items():
            p, reason = ta.setup(b, len(b.c) - 1, kind, tracker.VERSIONS[kind][x["v"]])
            if p:
                p["start"] -= cut
                p["boxes"] = [[t, j - cut, round(lo, 2), round(hi, 2)] for t, j, lo, hi in p["boxes"]]
                p["lines"] = [[x1 - cut, y1, x2 - cut, y2] for x1, y1, x2, y2 in p["lines"]]
                r["plans"][kind] = p
            else:
                r["noPlan"][kind] = reason
        if "tested" in r:
            x = tested.plan(b, len(b.c) - 1)
            if x:
                r["plans"]["tested"] = {**x, "open": True, "pattern": "Tested swing", "score": 2, "start": len(r["chart"]["c"]) - 45,
                    "lines": [], "boxes": [], "zones": [], "checks": [
                        [True, "Passes scan rules 1 to 9. The volume rule is not needed, as it did not help in testing."],
                        [True, f"Its rise over the past year, skipping the last month, beats {r['tested'] * 100:.0f}% of the shares that pass."]],
                    "why": {"entry": f"Buy at the next trading day's open. The levels here use today's close of ₹{x['entry']:,.2f}.",
                            "stop": f"3 ATR below your buy price, about ₹{x['room']:,.2f} a share. ATR is the average daily movement over 14 days, so normal swings are less likely to stop you out.",
                            "target": "20% above your buy price. If neither level is reached in 60 trading days, sell at that day's close."}}
            else:
                r["noPlan"]["tested"] = "Its daily swings are too large: the stop would be more than 25% below the buy price."
    # Of the stocks that missed one rule, keep only those with a setup, so the page stays light.
    passed_all = [r for r in results if not r["failed"]]
    results = passed_all + [r for r in results if r["failed"] and "tested" in r] + [r for r in results if r["failed"] and "tested" not in r and r["plans"]][:60]
    data = {"format": FORMAT, "track": tracker.report(record), "tested": tested.report(trec), "picks": picks.report(prec, dips.get(str(day), {}), bars, results), "date": str(day), "scannedAt": datetime.now(IST).isoformat(timespec="minutes"),
            "checked": checked, "results": results, "prices": prices}
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False))
    os.replace(tmp, OUT)
    print(f"{day}: checked {checked}, all 10 rules: {sum(not r['failed'] for r in results)}")
    return data


def todo(data):
    """Shares that passed the rules but still lack company data. Gives up after 3 tries a day."""
    if data.get("tries", 0) >= 3:
        return []
    return [r for r in data.get("results", []) if (not r["failed"] or "tested" in r) and (
        not r.get("funda") or r["funda"].get("partial") or not (r.get("company") or {}).get("dated"))]


def fill():
    """Get missing company data in a small separate run, because Yahoo limits requests after a full scan."""
    try:
        data = json.loads(OUT.read_text())
    except (OSError, ValueError):
        return
    rows = todo(data)
    if not rows:
        return
    saved_path, day = OUT.with_name("fundamentals.json"), datetime.now(IST).date()
    try:
        saved = json.loads(saved_path.read_text())
    except (OSError, ValueError):
        saved = {}
    for r in rows:
        s = r["symbol"]
        if not r.get("funda") or r["funda"].get("partial"):
            f = fundamentals.fetch(s, r["mcapCr"])
            if f and not f.get("partial"):
                r["funda"] = f
                saved[s] = {**f, "on": str(day), "version": fundamentals.VERSION}
        fresh = company_checks.one(s, r["name"], day, r.get("funda"))
        if fresh["news"] is None and r.get("company"):
            fresh["news"] = r["company"]["news"]
        r["company"] = fresh
        time.sleep(1)
    data["tries"] = data.get("tries", 0) + 1
    saved_path.write_text(json.dumps(saved))
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False))
    os.replace(tmp, OUT)
    print(f"Company data: {len(rows)} missing before, {len(todo({**data, 'tries': 0}))} after")


def market_open(now):
    """NSE hours, 09:15 to 15:30 India time, with 20 minutes more because prices arrive late."""
    return now.weekday() < 5 and (9, 15) <= (now.hour, now.minute) <= (15, 50)


def live(now=None):
    """Today's prices so far as {symbol: [last, high, low]}, or None when there are none.

    Only the displayed prices use this. Setups always use finished days, because a candle
    can look complete at noon and be gone by the close.
    """
    now = now or datetime.now(IST)
    try:
        data = json.loads(OUT.read_text())
    except (OSError, ValueError):
        return None
    if data["date"] >= str(now.date()):
        return None  # today's closing prices are already in the scan
    symbols = list(data["prices"])
    prices = {x[:-3]: [round(float(f[k].iloc[-1]), 2) for k in ("Close", "High", "Low")]
              for x, f in newest([x + ".NS" for x in symbols]).items() if f.index[-1].date() == now.date()}
    if len(prices) < .3 * len(symbols):
        return None  # a holiday, or Yahoo has no prices for today
    return {"date": str(now.date()), "at": now.isoformat(timespec="minutes"), "prices": prices}


if __name__ == "__main__":
    run()
