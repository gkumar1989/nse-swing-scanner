"""Trailing stop test. Stop starts k ATR below the buy price and each day rises to k ATR below the
highest close since buying. It never moves down. Writes backtest4/."""
import time
from pathlib import Path
import numpy as np, pandas as pd
import scanner, backtest as B
from bt2 import atr
from bt3 import rsi2

OUT = Path("backtest4")
PLANS = [("2 weeks", "dip", 10, k, t) for k in (None, 2, 3, 4) for t in (None, .12)] + \
        [("1 week", "dip", 5, k, None) for k in (None, 1.5, 2.5, 3.5)] + \
        [("Tested swing", "top", 60, k, t, fixed) for k, fixed in ((3, True), (3, False), (4, False), (5, False)) for t in (.20, None)]


def sim(o, h, l, c, a, cand, hold, k, tg, fixed=False):
    out, free, n = [], -1, len(c)
    for i in cand:
        j = i + 1
        if i <= free or j + hold - 1 >= n or o[j] <= 0:
            continue
        e = o[j]; room = k * a[i] if k else None; s = e - room if k else -1; t = e * (1 + tg) if tg else 1e18
        if k and room / e > .25:
            continue
        x, st, px, top = j + hold - 1, "time", c[j + hold - 1], e
        for q in range(j, j + hold):
            if l[q] <= s:
                x, st, px = q, "stop", (min(o[q], s) if q > j else s); break
            if h[q] >= t:
                x, st, px = q, "target", (max(o[q], t) if q > j else t); break
            if k and not fixed:
                top = max(top, c[q]); s = max(s, top - room)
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
    sets = {"dip": (u["rank"] > .75) & (u["rsi2"] < 15), "top": u["rank"] > .75}
    rows = []
    for s, f in frames.items():
        g = u[u["sym"] == s]
        if g.empty:
            continue
        days = f.index.strftime("%Y-%m-%d"); pos = {d: i for i, d in enumerate(days)}
        o, h, l, c = (f[k].to_numpy(float) for k in ("Open", "High", "Low", "Close")); o = np.where(o > 0, o, c); a = atr(h, l, c)
        for p in PLANS:
            name, sn, hold, k, tg = p[:5]; fixed = p[5] if len(p) > 5 else False
            cand = sorted(pos[d] for d in g[sets[sn][u["sym"] == s].to_numpy()].index if d in pos)
            lab = f"{name} | stop {'none' if not k else f'{k} ATR ' + ('fixed' if fixed else 'trailing')} | target {'none' if not tg else f'{tg:.0%}'}"
            for i, x, st, pct in sim(o, h, l, c, a, cand, hold, k, tg, fixed):
                rows.append((lab, s[:-3], days[i], days[x], x - i, st, round(pct, 3)))
    T = pd.DataFrame(rows, columns=["plan", "sym", "day", "exit", "days", "status", "pct"])
    OUT.mkdir(exist_ok=True); T.to_csv(OUT / "trades.csv.gz", index=False)
    T["net"] = T.pct - .3; T["per"] = np.where(T.day < "2022", "2018-21", "2022-26")
    S = T.groupby(["plan", "per"]).agg(n=("net", "size"), win=("net", lambda v: (v > 0).mean() * 100), avg=("net", "mean"),
        worst=("net", "min"), days=("days", "mean")).round(2)
    S.to_csv(OUT / "summary.csv"); print(S.to_string()); print("done", round(time.time() - t0))
