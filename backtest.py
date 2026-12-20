"""Backtest of every rule, check, signal and pattern on past NSE prices. Writes backtest/*.csv.gz

Only prices up to the signal day are used. Entries are at the next day's open or later.
Limits: today's stock list (failed and delisted companies are missing), and past market cap is
estimated from today's share count.
"""
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

import scanner
import ta
import tracker

OUT = Path("backtest")
HOLD = (5, 10, 20, 60)
JUMP = .40  # a one-day move this large is nearly always a data error on NSE


def download(symbols, period="10y"):
    import yfinance as yf
    frames = {}
    for i in range(0, len(symbols), 50):
        batch = symbols[i:i + 50]
        for attempt in range(3):
            try:
                d = yf.download(batch, period=period, interval="1d", group_by="ticker",
                                auto_adjust=False, progress=False, threads=8)
            except Exception as e:
                print("Download:", e)
                d = pd.DataFrame()
            for s in batch:
                if not d.empty and s in d.columns.get_level_values(0):
                    f = d[s].dropna(subset=["Close", "High", "Low", "Volume"])
                    if len(f) > 300:
                        frames[s] = f[["Open", "High", "Low", "Close", "Volume"]]
            batch = [s for s in batch if s not in frames]
            if not batch:
                break
            time.sleep(2 + 2 * attempt)
    return frames


def rules(df, cap_now):
    """The app's 10 rules for every day, plus forward returns from the next open."""
    c, h, l, v, o = (df[k] for k in ("Close", "High", "Low", "Volume", "Open"))
    o = o.where(o > 0, c)
    ema50 = c.ewm(span=50, adjust=False).mean()
    s150, s200 = c.rolling(150).mean(), c.rolling(200).mean()
    hi, lo = h.rolling(252).max(), l.rolling(252).min()
    cap = cap_now * c / c.iloc[-1]
    r = pd.DataFrame({
        "r1": cap > scanner.MIN_MCAP_CR, "r2": c * v / 1e7 > scanner.MIN_VALUE_CR,
        "r3": ema50 > s150, "r4": s150 > s200, "r5": c > ema50,
        "r6": (s200.diff() > 0).astype(int).rolling(20).sum() == 20,
        "r7": c >= lo * scanner.ABOVE_LOW, "r8": c >= hi * scanner.NEAR_HIGH, "r9": c < hi,
        "r10": v.rolling(5).mean() >= v.rolling(20).mean() * scanner.VOLUME_RATIO})
    for n in HOLD:
        r[f"f{n}"] = (c.shift(-n) / o.shift(-1) - 1).astype("float32")
    bad = (c.pct_change().abs() > JUMP).astype(int)
    near = bad.rolling(252, min_periods=1).sum() + bad[::-1].rolling(61, min_periods=1).sum()[::-1]
    r["ok"] = (near == 0) & hi.notna()
    r["cap"], r["mom"] = cap.astype("float32"), (c.shift(21) / c.shift(252) - 1).astype("float32")
    r["close"] = c
    return r


def detail(job):
    """All checks, signals and trades on the days one stock passed the 10 rules."""
    sym, df, days = job
    b = ta.Bars(df).prepare()
    rows, trades, busy = [], [], {}
    for day in days:
        i = b.at[day]
        if i < 260:
            continue
        t = ta.overview(b, i)
        rows.append([sym, day, *[int(x[0]) for x in t["checks"]], *[int(x[1]) for x in t["six"]]])
        for kind in tracker.VERSIONS:
            for n, v in enumerate(tracker.VERSIONS[kind]):
                if i <= busy.get((kind, n), -1):
                    continue  # this stock already has a pick of this kind
                p, _ = ta.setup(b, i, kind, v)
                if not p:
                    continue
                end = min(i + 70, len(b.c) - 1)
                x = tracker.outcome(b, i, p, kind, end)
                busy[kind, n] = b.at[x["exitDate"]] if "exitDate" in x else end
                trades.append([sym, day, kind, n, p["pattern"], p["score"], p["entry"], p["stop"], p["target"],
                               x["status"], x.get("entered"), x.get("exitDate"), x.get("r"), x.get("pct")])
    return rows, trades


def main(frames, caps):
    OUT.mkdir(exist_ok=True)
    R = [f"r{k}" for k in range(1, 11)]
    parts = []
    for s, f in frames.items():
        x = rules(f, caps[s])
        x["sym"] = s[:-3]
        parts.append(x[x["ok"] & x["r1"] & x["r2"]])
    u = pd.concat(parts)
    u.index = u.index.strftime("%Y-%m-%d")
    u.index.name = "day"
    F = [f"f{n}" for n in HOLD]
    u[F] = u[F].clip(-.6, 1.5)
    count = u.groupby("day").size()
    u = u[u.index.map(count) >= 200]  # days with a broad enough market
    base = u.groupby("day")[F].mean()
    print("Stocks", len(frames), "stock-days", len(u), u.index.min(), u.index.max(), flush=True)

    # Every rule alone, every rule left out, and all together, as daily averages over the market.
    out = []
    M = u[R].to_numpy(bool)
    sets = {"all 10": M.all(1), "top-fifth momentum": (u.groupby("day")["mom"].rank(pct=True) > .8).to_numpy()}
    for k in range(2, 10):
        sets[f"only rule {k + 1}"] = M[:, k]
        sets[f"without rule {k + 1}"] = np.delete(M, k, 1).all(1)
    for name, mask in sets.items():
        g = u.loc[mask, F].groupby("day")
        e = g.mean() - base.reindex(g.mean().index)
        e["n"], e["set"] = g.size(), name
        out.append(e.reset_index())
    pd.concat(out).to_csv(OUT / "rules.csv.gz", index=False, float_format="%.5f")
    base.assign(n=u.groupby("day").size(), breadth=u.groupby("day")["r5"].mean()).to_csv(OUT / "market.csv.gz", float_format="%.5f")

    hit = u[M.all(1)]
    print("Days that passed all 10 rules:", len(hit), flush=True)
    jobs = [(s, frames[s + ".NS"], list(g.index)) for s, g in hit.groupby("sym")]
    rows, trades = [], []
    with Pool() as pool:
        for k, (a, t) in enumerate(pool.imap_unordered(detail, jobs, chunksize=4)):
            rows += a
            trades += t
            if k % 200 == 0:
                print("Stocks tested:", k, flush=True)
    C = [f"c{k}" for k in range(1, 11)] + [f"s{k}" for k in range(1, 7)]
    d = pd.DataFrame(rows, columns=["sym", "day", *C]).merge(
        hit.reset_index()[["sym", "day", "cap", "mom", "close", *F]], on=["sym", "day"])
    d.to_csv(OUT / "signals.csv.gz", index=False, float_format="%.5g")
    pd.DataFrame(trades, columns=["sym", "day", "kind", "version", "pattern", "score", "entry", "stop", "target",
                                  "status", "entered", "exit", "r", "pct"]).to_csv(OUT / "trades.csv.gz", index=False)
    print("Signals", len(d), "trades", len(trades))


def company_reports(symbols, limit=2400):
    """Yearly report lines by company, where Yahoo gives them. Stops after `limit` seconds."""
    import yfinance as yf
    from concurrent.futures import ThreadPoolExecutor
    start, want = time.time(), {
        "income_stmt": ["Net Income", "Total Revenue"],
        "balance_sheet": ["Stockholders Equity", "Total Debt", "Current Assets", "Current Liabilities"],
        "cashflow": ["Operating Cash Flow"]}

    def one(s):
        got = []
        if time.time() - start > limit:
            return got
        for attr, names in want.items():
            for attempt in range(2):
                try:
                    t = getattr(yf.Ticker(s + ".NS"), attr)
                    for n in names:
                        if t is not None and n in t.index:
                            got += [[s, str(pd.Timestamp(k).date()), n, float(x)] for k, x in t.loc[n].dropna().items()]
                    break
                except Exception:
                    time.sleep(5)
        return got

    with ThreadPoolExecutor(4) as ex:
        rows = [x for r in ex.map(one, symbols) for x in r]
    d = pd.DataFrame(rows, columns=["sym", "year_end", "item", "value"])
    print("Companies with reports:", d["sym"].nunique(), "of", len(symbols))
    d.to_csv(OUT / "reports.csv.gz", index=False)


if __name__ == "__main__":
    stocks = scanner.universe()
    caps = {s: cap for s, (_, cap) in stocks.items() if cap and cap > scanner.MIN_MCAP_CR}
    print("Listed now above the market cap limit:", len(caps), flush=True)
    frames = download(list(caps))
    nifty = download(["^NSEI"])
    main(frames, caps)
    if nifty:
        nifty["^NSEI"].to_csv(OUT / "nifty.csv.gz")
    sig = pd.read_csv(OUT / "signals.csv.gz")
    company_reports(sorted(sig.loc[sig["day"] >= "2022-06", "sym"].unique()))
