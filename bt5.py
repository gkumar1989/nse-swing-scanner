"""2-week and 3-week holds for Swing Picks: strong share after a short dip, buy at the next open.
Stops: none, fixed or trailing (rises to k ATR below the highest close, never falls). Writes backtest5/."""
import itertools, time
from pathlib import Path
import numpy as np, pandas as pd
import scanner, backtest as B
from bt2 import atr
from bt3 import rsi2

OUT = Path("backtest5")
HOLDS = {"2 weeks": 10, "3 weeks": 15}
STOPS = [(0, False), (3, False), (4, False), (3, True), (4, True), (5, True)]
TARGETS = [0, 12, 15, 20]


def sim(o, h, l, c, a, cand, hold, k, trail, tg):
    out, free, n = [], -1, len(c)
    for i in cand:
        j = i + 1
        if i <= free or j + hold - 1 >= n or o[j] <= 0:
            continue
        e = o[j]; room = k * a[i]
        if k and room / e > .25:
            continue
        s = e - room if k else -1; t = e * (1 + tg / 100) if tg else 1e18; top = e
        x, st, px = j + hold - 1, "time", c[j + hold - 1]
        for q in range(j, j + hold):
            if l[q] <= s:
                x, st, px = q, "stop", (min(o[q], s) if q > j else s); break
            if h[q] >= t:
                x, st, px = q, "target", (max(o[q], t) if q > j else t); break
            top = max(top, c[q])
            if k and trail:
                s = max(s, top - room)
        out.append((i, x, st, (px / e - 1) * 100)); free = x
    return out


if __name__ == "__main__":
    t0 = time.time()
    stocks = scanner.universe()
    caps = {s: cap for s, (_, cap) in stocks.items() if cap and cap > scanner.MIN_MCAP_CR}
    frames = B.download(list(caps))
    R = [f"r{k}" for k in range(1, 11)]
    parts = []
    for s, f in frames.items():
        x = B.rules(f, caps[s]); x["sym"] = s; x["rsi2"] = rsi2(f["Close"].to_numpy(float))
        x = x[x["ok"] & x[R[:9]].all(axis=1)]; x.index = x.index.strftime("%Y-%m-%d"); parts.append(x[["sym", "mom", "rsi2"]])
    u = pd.concat(parts); u["rank"] = u.groupby(level=0)["mom"].rank(pct=True)
    u = u[(u["rank"] > .75) & (u["rsi2"] < 15)]
    rows = []
    for s, g in u.groupby("sym"):
        f = frames[s]; days = f.index.strftime("%Y-%m-%d"); pos = {d: i for i, d in enumerate(days)}
        o, h, l, c = (f[k].to_numpy(float) for k in ("Open", "High", "Low", "Close")); o = np.where(o > 0, o, c); a = atr(h, l, c)
        cand = sorted(pos[d] for d in g.index if d in pos)
        for (hn, hold), (k, tr), tg in itertools.product(HOLDS.items(), STOPS, TARGETS):
            for i, x, st, pct in sim(o, h, l, c, a, cand, hold, k, tr, tg):
                rows.append((hn, k, tr, tg, s[:-3], days[i], days[x], x - i, st, round(pct, 3)))
    T = pd.DataFrame(rows, columns=["hold", "stop", "trail", "target", "sym", "day", "exit", "days", "status", "pct"])
    OUT.mkdir(exist_ok=True); T.to_csv(OUT / "trades.csv.gz", index=False); print(len(T), "done", round(time.time() - t0))
