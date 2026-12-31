"""Short holds: 1 day, 1 week (5 days), 2 weeks (10 days). Entry at next open.
Choose on 2018-2021, confirm on 2022-2026. Writes backtest3/."""
import itertools, time
from pathlib import Path
import numpy as np, pandas as pd
import scanner, backtest as B
from bt2 import atr

OUT = Path("backtest3")
H = {"1 day": (1, [None, 1.0], [None, .03]), "1 week": (5, [None, 1.5, 2.5], [None, .05, .08]),
     "2 weeks": (10, [None, 2.0, 3.0], [None, .08, .12])}


def rsi2(c):
    d = np.diff(c, prepend=c[0]); up = pd.Series(np.clip(d, 0, None)).ewm(alpha=.5, adjust=False).mean()
    dn = pd.Series(np.clip(-d, 0, None)).ewm(alpha=.5, adjust=False).mean()
    return (100 * up / (up + dn).replace(0, np.nan)).fillna(50).to_numpy()


def sim(o, h, l, c, a, cand, hold, k, tg):
    out, free, n = [], -1, len(c)
    for i in cand:
        j = i + 1
        if i <= free or j + hold - 1 >= n or o[j] <= 0:
            continue
        e = o[j]; s = e - k * a[i] if k else -1; t = e * (1 + tg) if tg else 1e18
        x, st, px = j + hold - 1, "time", c[j + hold - 1]
        for q in range(j, j + hold):
            if l[q] <= s:
                x, st, px = q, "stop", (min(o[q], s) if q > j else s); break
            if h[q] >= t:
                x, st, px = q, "target", (max(o[q], t) if q > j else t); break
        out.append((i, j, x, st, (px / e - 1) * 100)); free = x
    return out


if __name__ == "__main__":
    t0 = time.time()
    stocks = scanner.universe()
    caps = {s: cap for s, (_, cap) in stocks.items() if cap and cap > scanner.MIN_MCAP_CR}
    frames = B.download(list(caps))
    print("stocks", len(frames), round(time.time() - t0), flush=True)
    R = [f"r{k}" for k in range(1, 11)]
    parts, rets = [], []
    for s, f in frames.items():
        x = B.rules(f, caps[s]); x["sym"] = s
        c = f["Close"]; r = c.pct_change().clip(-.4, .4); r[~(x["ok"] & x["r1"] & x["r2"])] = np.nan; rets.append(r.rename(s))
        x["rsi2"] = rsi2(c.to_numpy(float))
        x = x[x["ok"] & x[R[:9]].all(axis=1)]
        x.index = x.index.strftime("%Y-%m-%d"); parts.append(x[["sym", "mom", "rsi2"]])
    ew = (1 + pd.concat(rets, axis=1).mean(axis=1).fillna(0)).cumprod(); ew.index = ew.index.strftime("%Y-%m-%d")
    u = pd.concat(parts); u.index.name = "day"
    u["rank"] = u.groupby("day")["mom"].rank(pct=True)
    sets = {"9 rules": u["rank"] >= 0, "strongest quarter": u["rank"] > .75,
            "strongest quarter, short dip": (u["rank"] > .75) & (u["rsi2"] < 15)}
    rows = []
    for s, f in frames.items():
        g = u[u["sym"] == s]
        if g.empty:
            continue
        days = f.index.strftime("%Y-%m-%d"); pos = {d: i for i, d in enumerate(days)}
        o, h, l, c = (f[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
        o = np.where(o > 0, o, c); a = atr(h, l, c)
        ewa = ew.reindex(days).ffill().to_numpy()
        for sn, m in sets.items():
            cand = sorted(pos[d] for d in g[m[u["sym"] == s].to_numpy()].index if d in pos)
            for hn, (hold, ks, ts) in H.items():
                for k, tg in itertools.product(ks, ts):
                    for i, j, x, st, pct in sim(o, h, l, c, a, cand, hold, k, tg):
                        mk = (ewa[x] / ewa[j - 1] - 1) * 100  # average share, close before entry to exit close
                        rows.append((hn, sn, k or 0, int((tg or 0) * 100), s[:-3], days[i], days[x], st, round(pct, 3), round(mk, 3)))
    T = pd.DataFrame(rows, columns=["hold", "set", "stop", "target", "sym", "day", "exit", "status", "pct", "mkt"])
    OUT.mkdir(exist_ok=True); T.to_csv(OUT / "trades.csv.gz", index=False)
    T["net"] = T.pct - .3; T["x"] = T.net - T.mkt; T["per"] = np.where(T.day < "2022", "2018-21", "2022-26")
    S = T.groupby(["hold", "set", "stop", "target", "per"]).agg(n=("net", "size"), win=("net", lambda v: (v > 0).mean() * 100),
        avg=("net", "mean"), vs=("x", "mean")).round(2)
    S.to_csv(OUT / "summary.csv"); print(S.to_string()); print("done", round(time.time() - t0))
