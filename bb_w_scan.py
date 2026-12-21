"""Bollinger Band W-bottom scan for NSE and BSE shares.

The rules come from a strategy described in a voice note:

1. A daily candle closes BELOW the lower Bollinger Band (20, 2). This is the first low of the W.
2. Within about a week (MAX_DAYS_BACK_INSIDE trading days) price comes back near that low,
   but this time the candle closes INSIDE the band. This is the second low of the W.
3. A confirmation candle closes above the high of that inside candle. Entry is above that
   high; stop-loss is below the inside candle's low or below the lower band, whichever is lower.
4. The expected move is up to the middle band. The further away the middle band, the bigger
   the possible rally ("room").
5. Supporting checks: MACD, RSI, moving average, volume, and the volume profile.

Run:  python bb_w_scan.py
Writes data/bb_w.json and BB_W_RESULTS.md. Prices come from Yahoo Finance (yfinance), which
can be late or wrong. This is a calculation tool, not investment advice.
"""
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
HERE = Path(__file__).parent
OUT_JSON = HERE / "data" / "bb_w.json"
OUT_MD = HERE / "BB_W_RESULTS.md"
CRORE = 1e7

# ---- Change the rules here ----
BB_PERIOD = 20
BB_SIGMA = 2.0
MAX_DAYS_BACK_INSIDE = 7    # rule 2: the inside close must come within this many days of the outside close
LOW_TOLERANCE = 0.03        # rule 2: second low within 3% of the first low (or below it)
CONFIRM_WITHIN = 2          # rule 3: confirmation candle within this many days after the inside candle
RECENT_DAYS = 3             # report confirmations from the last 3 trading days
MIN_MCAP_CR = 500           # skip companies below this market cap (crore)
MIN_VALUE_CR = 1.0          # skip shares trading less than this per day on average (crore)
PROFILE_DAYS = 60           # volume profile window
# --------------------------------


# ---------------- stock list ----------------
def universe():
    """{yahoo symbol: (exchange, code, name, market cap in crore)} for NSE shares and BSE-only shares."""
    import yfinance as yf
    from yfinance import EquityQuery as Q

    def screen(exchange):
        found, offset = {}, 0
        query = Q("and", [Q("eq", ["region", "in"]), Q("eq", ["exchange", exchange])])
        while True:
            for attempt in range(3):
                try:
                    page = yf.screen(query, offset=offset, size=250, sortField="ticker", sortAsc=True)
                    break
                except Exception as e:
                    print(f"{exchange} list problem: {e}")
                    time.sleep(3 * (attempt + 1))
            else:
                break
            quotes = page.get("quotes", [])
            for q in quotes:
                s, cap = q.get("symbol", ""), q.get("marketCap")
                name = q.get("longName") or q.get("shortName") or s
                if q.get("quoteType", "EQUITY") != "EQUITY" or " ETF" in f" {name.upper()}" or "BEES" in s:
                    continue  # shares only, no ETFs
                found[s] = (q.get("longName") or q.get("shortName") or s, cap / CRORE if cap else None)
            offset += len(quotes)
            if not quotes or offset >= page.get("total", 0):
                break
        return found

    nse = {s: v for s, v in screen("NSI").items()
           if s.endswith(".NS") and not s.endswith(("-SM.NS", "-ST.NS"))}
    bse = {s: v for s, v in screen("BSE").items() if s.endswith(".BO")}
    print(f"Yahoo lists {len(nse)} NSE and {len(bse)} BSE shares")

    nse_codes = {s[:-3] for s in nse}
    nse_names = {v[0].strip().lower() for v in nse.values()}
    out = {}
    for s, (name, cap) in nse.items():
        out[s] = ("NSE", s[:-3], name, cap)
    for s, (name, cap) in bse.items():  # keep only shares not also on NSE
        if s[:-3] in nse_codes or name.strip().lower() in nse_names:
            continue
        out[s] = ("BSE", s[:-3], name, cap)
    keep = {s: v for s, v in out.items() if v[3] is None or v[3] >= MIN_MCAP_CR}
    print(f"{len(keep)} shares at or above {MIN_MCAP_CR} crore market cap")
    return keep


def history(symbols):
    import yfinance as yf
    frames = {}
    for i in range(0, len(symbols), 100):
        batch = symbols[i:i + 100]
        for attempt in range(3):
            try:
                d = yf.download(batch, period="1y", interval="1d", group_by="ticker",
                                auto_adjust=False, progress=False, threads=8)
            except Exception as e:
                print("Download problem:", e)
                d = pd.DataFrame()
            for s in batch:
                if not d.empty and s in d.columns.get_level_values(0):
                    f = d[s].dropna(subset=["Close", "High", "Low"])
                    if len(f):
                        frames[s] = f
            batch = [s for s in batch if s not in frames]
            if not batch:
                break
            time.sleep(2 * (attempt + 1))
        print(f"Prices: {len(frames)} of {min(i + 100, len(symbols))}", flush=True)
    return frames


# ---------------- indicators ----------------
def indicators(df):
    c, v = df["Close"], df["Volume"].fillna(0)
    mid = c.rolling(BB_PERIOD).mean()
    sd = c.rolling(BB_PERIOD).std(ddof=0)
    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    return pd.DataFrame({
        "o": df["Open"], "h": df["High"], "l": df["Low"], "c": c, "v": v,
        "mid": mid, "up": mid + BB_SIGMA * sd, "lo": mid - BB_SIGMA * sd,
        "rsi": 100 - 100 / (1 + gain / loss.replace(0, np.nan)),
        "mh": macd - macd.ewm(span=9, adjust=False).mean(),
        "ema9": c.ewm(span=9, adjust=False).mean(),
        "vavg": v.rolling(20).mean(),
    }, index=df.index)


def volume_poc(x, end):
    """Price with the most traded volume over the PROFILE_DAYS before `end` (point of control)."""
    w = x.iloc[max(0, end - PROFILE_DAYS):end + 1]
    if len(w) < 10 or w["v"].sum() == 0:
        return None
    typical = (w["h"] + w["l"] + w["c"]) / 3
    counts, edges = np.histogram(typical, bins=24, weights=w["v"])
    k = int(counts.argmax())
    return float((edges[k] + edges[k + 1]) / 2)


# ---------------- rules ----------------
def find_w(x):
    """Return the newest W setup in the last bars, or None.

    status "confirmed": a confirmation candle closed above the inside candle's high in the
    last RECENT_DAYS days. status "waiting": the inside candle is the latest or next-to-latest
    candle and has not been confirmed yet (buy only above its high).
    """
    n = len(x)
    if n < BB_PERIOD + 30:
        return None
    last = n - 1
    first_b = max(BB_PERIOD + 1, last - RECENT_DAYS - CONFIRM_WITHIN - 1)
    found = []
    for b in range(first_b, last + 1):              # b = inside candle (second low), earliest first
        rb = x.iloc[b]
        if pd.isna(rb.lo) or rb.c < rb.lo:
            continue
        for a in range(b - 1, max(BB_PERIOD, b - MAX_DAYS_BACK_INSIDE) - 1, -1):  # a = outside candle
            ra = x.iloc[a]
            if pd.isna(ra.lo) or ra.c >= ra.lo:
                continue
            # bars between a and b must not make a much lower low, and b must retest a's low
            first_low = float(x["l"].iloc[a:b].min())
            if rb.l > first_low * (1 + LOW_TOLERANCE):
                break
            if b > a + 1 and rb.l > float(x["l"].iloc[a + 1:b].min()):
                continue  # b must be the second low of the W, the lowest point since the first low
            # confirmation candle
            conf = None
            for k in range(b + 1, min(last, b + CONFIRM_WITHIN) + 1):
                rk = x.iloc[k]
                if rk.c > rb.h and rk.c > rk.o:
                    conf = k
                    break
            if conf is not None and conf < last - RECENT_DAYS + 1:
                break
            if conf is None and b < last - 1:
                break
            found.append({"a": a, "b": b, "conf": conf, "status": "confirmed" if conf is not None else "waiting"})
            break
    confirmed = [f for f in found if f["status"] == "confirmed"]
    if confirmed:
        return confirmed[0]          # the earliest second low that was confirmed
    return found[-1] if found else None  # otherwise the newest second low still waiting


def describe(x, w):
    a, b, k = w["a"], w["b"], w["conf"]
    ra, rb = x.iloc[a], x.iloc[b]
    ref = x.iloc[k] if k is not None else rb
    entry = float(rb.h)
    stop = float(min(rb.l, rb.lo))
    target = float(ref.mid)
    risk = entry - stop
    poc = volume_poc(x, b)
    checks = {
        "rsiRising": bool(ref.rsi > x["rsi"].iloc[(k if k is not None else b) - 1]),
        "macdRising": bool(ref.mh > x["mh"].iloc[(k if k is not None else b) - 1]),
        "aboveEma9": bool(ref.c > ref.ema9),
        "volumeUp": bool(ref.v >= 1.2 * ref.vavg) if ref.vavg else False,
        "belowPoc": bool(poc is not None and entry <= poc),
    }
    return {
        "status": w["status"],
        "outsideDate": str(x.index[a].date()), "outsideClose": round(float(ra.c), 2),
        "lowerBandThen": round(float(ra.lo), 2),
        "insideDate": str(x.index[b].date()), "insideClose": round(float(rb.c), 2),
        "confirmDate": str(x.index[k].date()) if k is not None else None,
        "close": round(float(x["c"].iloc[-1]), 2),
        "entry": round(entry, 2), "stop": round(stop, 2), "target": round(target, 2),
        "roomPct": round((target - entry) / entry * 100, 1),
        "rewardRisk": round((target - entry) / risk, 2) if risk > 0 and target > entry else None,
        "rsi": round(float(ref.rsi), 1) if not pd.isna(ref.rsi) else None,
        "poc": round(poc, 2) if poc else None,
        "checks": checks, "score": sum(checks.values()),
        "chart": chart_data(x),
    }


CHART_DAYS = 120


def chart_data(x):
    """The last CHART_DAYS candles with the bands, for the chart on the page."""
    t = x.iloc[-CHART_DAYS:]
    r = lambda s: [None if pd.isna(v) else round(float(v), 2) for v in s]
    return {"d": [str(d.date()) for d in t.index], "o": r(t["o"]), "h": r(t["h"]), "l": r(t["l"]),
            "c": r(t["c"]), "v": [int(v) for v in t["v"]], "up": r(t["up"]), "mid": r(t["mid"]), "lo": r(t["lo"])}


# ---------------- links and output ----------------
def links(exchange, code):
    tv = f"https://www.tradingview.com/chart/?symbol={exchange}%3A{code}"
    sc = f"https://www.screener.in/company/{code}/"
    yh = f"https://finance.yahoo.com/quote/{code}.{'NS' if exchange == 'NSE' else 'BO'}"
    return {"tradingview": tv, "screener": sc, "yahoo": yh}


def write_md(rows, meta):
    def table(items, waiting):
        if not items:
            return "_None today._\n"
        head = ("| Stock | Exch | Close | Buy above | Stop | Target (mid band) | Room % | R:R | Checks | Dates | Links |\n"
                "|---|---|---|---|---|---|---|---|---|---|---|\n")
        lines = []
        for r in items:
            L = r["links"]
            dates = f"out {r['outsideDate']}, in {r['insideDate']}" + ("" if waiting else f", conf {r['confirmDate']}")
            lines.append(
                f"| **{r['code']}** {r['name'][:28]} | {r['exchange']} | {r['close']} | {r['entry']} | {r['stop']} | "
                f"{r['target']} | {r['roomPct']} | {r['rewardRisk'] if r['rewardRisk'] is not None else '-'} | "
                f"{r['score']}/5 | {dates} | [TradingView]({L['tradingview']}) · [Screener]({L['screener']}) · "
                f"[Yahoo]({L['yahoo']}) |")
        return head + "\n".join(lines) + "\n"

    conf = [r for r in rows if r["status"] == "confirmed"]
    wait = [r for r in rows if r["status"] == "waiting"]
    md = f"""# Bollinger W-bottom scan

Last run: {meta['ranAt']} India time · Data up to {meta['lastDay']} · {meta['scanned']} NSE/BSE shares checked
(market cap at least {MIN_MCAP_CR} crore, average traded value at least {MIN_VALUE_CR} crore a day).

**Rules (from the voice note):** a daily close below the lower Bollinger Band ({BB_PERIOD}, {BB_SIGMA:g}), then within
{MAX_DAYS_BACK_INSIDE} days a second low near the first one that closes back inside the band (the W), then a
confirmation candle that closes above the inside candle's high. Stop below the inside candle's low or the lower band.
Target is the middle band; more room to the middle band means a bigger possible rally.

**Checks (out of 5):** RSI rising, MACD histogram rising, close above 9 EMA, volume at least 1.2x the 20-day average,
entry at or below the 60-day volume point of control.

## Confirmed in the last {RECENT_DAYS} trading days ({len(conf)})

{table(conf, False)}
## Waiting for a confirmation candle ({len(wait)})

Buy only if a later candle closes above "Buy above".

{table(wait, True)}
---
Prices from Yahoo Finance, which can be late or wrong. Check the chart on TradingView before acting.
This is a calculation tool based on one trader's described rules, not tested and not investment advice.
"""
    OUT_MD.write_text(md)


def run():
    stocks = universe()
    if len(stocks) < 500:
        raise RuntimeError(f"Only {len(stocks)} shares listed by Yahoo; not scanning")
    frames = history(list(stocks))
    from scanner import add_newest  # Yahoo often leaves the latest day out of long histories
    frames = add_newest(frames)
    rows, scanned, last_days = [], 0, []
    for sym, df in frames.items():
        exchange, code, name, cap = stocks[sym]
        if len(df) < BB_PERIOD + 30:
            continue
        x = indicators(df)
        value_cr = float((x["c"] * x["v"]).iloc[-20:].mean() / CRORE)
        if value_cr < MIN_VALUE_CR:
            continue
        scanned += 1
        last_days.append(x.index[-1])
        w = find_w(x)
        if not w:
            continue
        r = describe(x, w)
        if r["target"] <= r["entry"]:
            continue  # no room to the middle band
        if w["conf"] is not None:
            after = x.iloc[w["conf"] + 1:]
            if len(after) and (after["l"].min() <= r["stop"] or after["h"].max() >= r["target"]):
                continue  # already stopped out or already reached the target
        rows.append({"symbol": sym, "exchange": exchange, "code": code, "name": name,
                     "mcapCr": round(cap) if cap else None, **r, "links": links(exchange, code)})
    rows.sort(key=lambda r: (r["status"] != "confirmed", -r["score"], -(r["rewardRisk"] or 0)))
    meta = {"ranAt": datetime.now(IST).strftime("%Y-%m-%d %H:%M"),
            "lastDay": str(max(last_days).date()) if last_days else None, "scanned": scanned}
    OUT_JSON.parent.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps({"meta": meta, "results": rows}, separators=(",", ":")))
    write_md(rows, meta)
    print(f"Done: {scanned} checked, {sum(r['status'] == 'confirmed' for r in rows)} confirmed, "
          f"{sum(r['status'] == 'waiting' for r in rows)} waiting")


if __name__ == "__main__":
    run()
