"""2 to 3 week swing: holds of 10, 12 and 15 trading days for the dip entry, with trailing stops and targets.
Choose on 2018-2021, confirm on 2022-2026 and 2024-2026. Writes backtest5/trades.csv.gz."""
import itertools, time
from pathlib import Path
import numpy as np, pandas as pd
import scanner, backtest as B
from bt2 import atr
from bt3 import rsi2

OUT = Path("backtest5")
HOLDS, STOPS, TARGETS = (10, 12, 15), (0, 3, 4, 5), (0, 12, 15, 20)

def sim(o, h, l, c, a, cand, hold, k, tg, tr):
    out, free, n = [], -1, len(c)
    for i in cand:
        j = i + 1
        if i <= free or j + hold - 1 >= n or o[j] <= 0:
            continue
        e = o[j]; s = e - k * a[i]; t = e * (1 + tg / 100) if tg else 1e18; top = e
        x, st, px = j + hold - 1, "time", c[j + hold - 1]
        for q in range(j, j + hold):
            if l[q] <= s:
                x, st, px = q, "stop", (min(o[q], s) if q > j else s); break
            if h[q] >= t:
                x, st, px = q, "target", (max(o[q], t) if q > j else t); break
            top = max(top, c[q])
            if tr:
                s = max(s, top - tr * a[i])  # moved after the close, used from the next day
        out.append((i, j, x, st, (px / e - 1) * 100)); free = x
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
    sets = {"dip": (u["rank"] > .75) & (u["rsi2"] < 15), "all": u["rank"] >= 0}
    rows = []
    for s, f in frames.items():
        g = u[u["sym"] == s]
        if g.empty:
            continue
        days = f.index.strftime("%Y-%m-%d"); pos = {d: i for i, d in enumerate(days)}
        o, h, l, c = (f[k].to_numpy(float) for k in ("Open", "High", "Low", "Close")); o = np.where(o > 0, o, c); a = atr(h, l, c)
        for sn, m in sets.items():
            cand = sorted(pos[d] for d in g[m[u["sym"] == s].to_numpy()].index if d in pos)
            for hold, k, tg in itertools.product(HOLDS, STOPS, TARGETS):
                if sn == "all" and (k or tg):
                    continue
                for i, j, x, st, pct in sim(o, h, l, c, a, cand, hold, k if k else 1e9, tg, k):
                    rows.append((sn, hold, k, tg, s[:-3], days[i], days[x], st, round(pct, 3)))
    T = pd.DataFrame(rows, columns=["set", "hold", "stop", "target", "sym", "day", "exit", "status", "pct"])
    OUT.mkdir(exist_ok=True); T.to_csv(OUT / "trades.csv.gz", index=False); print(len(T), "done", round(time.time() - t0))
