"""Technical-only swing test: entry sets x market filter x stop x target, next-day-open entry.
Choose on 2018-2021, confirm on 2022-2026. Writes backtest2/trades.csv.gz and summary.csv."""
import itertools, time
from pathlib import Path
import numpy as np, pandas as pd
import scanner, backtest as B

OUT = Path("backtest2"); HOLD = 60; COST = .3
STOPS = {"2 ATR": ("atr", 2), "3 ATR": ("atr", 3), "8%": ("pct", .08)}
TARGETS = (.10, .15, .20)


def atr(h, l, c):
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    return pd.Series(tr).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()


def sim(o, h, l, c, a, cand, stop, tgt):
    """Trades from signal days `cand` (positions), one at a time per stock."""
    out, free, n = [], -1, len(c)
    for i in cand:
        j = i + 1
        if i <= free or j >= n or o[j] <= 0:
            continue
        e = o[j]
        s = e - stop[1] * a[i] if stop[0] == "atr" else e * (1 - stop[1])
        if s <= 0 or (e - s) / e > .25:
            continue
        t = e * (1 + tgt)
        end = min(j + HOLD, n)
        sh = np.flatnonzero(l[j:end] <= s); th = np.flatnonzero(h[j:end] >= t)
        ks = sh[0] if len(sh) else 10**9; kt = th[0] if len(th) else 10**9
        if ks == kt == 10**9:
            if end - j < HOLD:
                continue  # still open at the end of the data
            k, st, px = end - 1 - j, "time", c[end - 1]
        elif ks <= kt:
            k, st = ks, "stop"; px = min(o[j + k], s) if k else s
        else:
            k, st = kt, "target"; px = max(o[j + k], t) if k else t
        x = j + k
        out.append((i, x, st, (px / e - 1) * 100))
        free = x
    return out


if __name__ == "__main__":
    t0 = time.time()
    stocks = scanner.universe()
    caps = {s: cap for s, (_, cap) in stocks.items() if cap and cap > scanner.MIN_MCAP_CR}
    frames = B.download(list(caps))
    nifty = B.download(["^NSEI"])["^NSEI"]["Close"]
    up = (nifty > nifty.rolling(200).mean()); up.index = up.index.strftime("%Y-%m-%d")
    nf = nifty.copy(); nf.index = nf.index.strftime("%Y-%m-%d")
    print("stocks", len(frames), round(time.time() - t0), flush=True)
    R = [f"r{k}" for k in range(1, 11)]
    parts = []
    for s, f in frames.items():
        x = B.rules(f, caps[s]); x["sym"] = s
        x = x[x["ok"] & x[R[:9]].all(axis=1)]
        x.index = x.index.strftime("%Y-%m-%d"); parts.append(x[["sym", "r10", "mom"]])
    u = pd.concat(parts); u.index.name = "day"
    u["rank"] = u.groupby("day")["mom"].rank(pct=True)
    u["up"] = u.index.map(up).fillna(False).astype(bool)
    sets = {"10 rules": u["r10"], "9 rules": u["r10"] | True, "9 rules, strongest quarter": u["rank"] > .75}
    rows = []
    for s, f in frames.items():
        g = u[u["sym"] == s]
        if g.empty:
            continue
        days = f.index.strftime("%Y-%m-%d"); pos = {d: i for i, d in enumerate(days)}
        o, h, l, c = (f[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
        o = np.where(o > 0, o, c); a = atr(h, l, c)
        nfa = nifty.reindex(f.index, method="ffill").to_numpy()
        for (sn, m), mk in itertools.product(sets.items(), (False, True)):
            sel = g[m[u["sym"] == s].to_numpy()]
            if mk:
                sel = sel[sel["up"]]
            cand = sorted(pos[d] for d in sel.index if d in pos)
            for (stn, st), tg in itertools.product(STOPS.items(), TARGETS):
                for i, x, status, pct in sim(o, h, l, c, a, cand, st, tg):
                    d0, d1 = days[i], days[x]
                    nr = (nfa[x] / nfa[i] - 1) * 100
                    rows.append((sn, mk, stn, int(tg * 100), s[:-3], d0, d1, x - i, status, round(pct, 3), round(nr, 3)))
    T = pd.DataFrame(rows, columns=["set", "market", "stop", "target", "sym", "day", "exit", "days", "status", "pct", "nifty"])
    OUT.mkdir(exist_ok=True); T.to_csv(OUT / "trades.csv.gz", index=False)
    T["net"] = T.pct - COST
    T["per"] = np.where(T.day < "2022", "2018-21", "2022-26")
    S = T.groupby(["set", "market", "stop", "target", "per"]).agg(
        n=("net", "size"), win=("status", lambda s: (s == "target").mean() * 100), avg=("net", "mean"),
        vs_nifty=("net", lambda x: (x - T.loc[x.index, "nifty"]).mean()), days=("days", "mean")).round(2)
    S.to_csv(OUT / "summary.csv"); print(S.to_string()); print("done", round(time.time() - t0))
