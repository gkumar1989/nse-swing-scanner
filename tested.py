"""Tested swing: the technical-only version that did best in the 9-year test (research branch, bt2.py).

A share qualifies when it passes scan rules 1 to 9 (the volume rule is left out) and its rise over the
past year, skipping the last month, is in the top quarter of the shares that pass. Buy at the next
day's open. Stop loss 3 ATR below the buy price. Target 20% above it. Sell after 60 trading days if
neither is reached. If both are touched on one day, it counts as a stop loss.
"""
import json
import os

import numpy as np
import pandas as pd

TOP = .75
STOP_ATR = 3
TARGET = .20
HOLD = 60
DAYS = 60       # past days replayed on the first run
MAX_RISK = .25  # skip if the stop would be more than 25% below the buy price
# 2018 to 2026, after 0.3% costs, against the average share over the same days
TEST = {"trades": 8114, "target": 42.7, "stop": 46.6, "avg": 2.07, "vsMarket": 1.69, "days": 25,
        "win": 18.6, "loss": -13.4, "years": "8 of 9", "lossYears": "2018, 2022 and 2025"}


def flags(df, cap_now, k):
    """Rules 1 to 9 and past-year rise for the last DAYS days. k = scanner module, for its limits."""
    c, h, l, v = (df[x] for x in ("Close", "High", "Low", "Volume"))
    ema50 = c.ewm(span=50, adjust=False).mean()
    s150, s200 = c.rolling(150).mean(), c.rolling(200).mean()
    hi, lo = h.rolling(k.YEAR).max(), l.rolling(k.YEAR).min()
    rising = (s200.diff() > 0).astype(int).rolling(k.SMA_RISING_DAYS).sum() == k.SMA_RISING_DAYS
    jumps = (c.pct_change().abs() > .4).astype(int).rolling(k.YEAR, min_periods=1).sum()
    ok = ((cap_now * c / c.iloc[-1] > k.MIN_MCAP_CR) & (c * v / k.CRORE > k.MIN_VALUE_CR) & (ema50 > s150)
          & (s150 > s200) & (c > ema50) & rising & (c >= lo * k.ABOVE_LOW) & (c >= hi * k.NEAR_HIGH)
          & (c < hi) & (jumps == 0))
    out = pd.DataFrame({"ok": ok, "mom": c.shift(21) / c.shift(k.YEAR) - 1}).iloc[-DAYS:]
    out.index = out.index.strftime("%Y-%m-%d")
    return out[out["ok"] & out["mom"].notna()]


def select(all_flags):
    """{day: {symbol: share of passing shares it beats}} for the top quarter on each day."""
    rows = [f.assign(sym=s) for s, f in all_flags.items() if len(f)]
    if not rows:
        return {}
    u = pd.concat(rows)
    u["rank"] = u.groupby(level=0)["mom"].rank(pct=True)
    u = u[u["rank"] > TOP]
    return {d: dict(zip(g["sym"], g["rank"])) for d, g in u.groupby(level=0)}


def plan(b, i):
    """Levels from day i's close, for display. The real ones are set from the next open."""
    room = STOP_ATR * b.prepare().atr[i]
    c = float(b.c[i])
    if room / c > MAX_RISK:
        return None
    return {"entry": round(c, 2), "stop": round(c - room, 2), "target": round(c * (1 + TARGET), 2),
            "room": round(float(room), 2)}


def follow(b, p, end):
    """Where pick p stands on day `end` (a position in b)."""
    i = b.at[p["date"]]
    j = i + 1
    if j > end:
        return {"status": "waiting"}
    fill = float(b.o[j]) if b.o[j] > 0 else float(b.c[j - 1])
    stop, target = fill - p["room"], fill * (1 + TARGET)
    base = {"fill": round(fill, 2), "stop": round(stop, 2), "target": round(target, 2), "entered": b.days[j]}
    if stop <= 0 or (fill - stop) / fill > MAX_RISK:
        return {**base, "status": "skipped", "exitDate": b.days[j]}
    for k in range(j, min(end, j + HOLD - 1) + 1):
        if b.l[k] <= stop:
            px = min(b.o[k], stop) if k > j else stop
            st = "stop"
        elif b.h[k] >= target:
            px = max(b.o[k], target) if k > j else target
            st = "target"
        elif k - j == HOLD - 1:
            px, st = b.c[k], "time"
        else:
            continue
        return {**base, "status": st, "exit": round(float(px), 2), "exitDate": b.days[k],
                "pct": round((px / fill - 1) * 100, 2), "days": k - i}
    return {**base, "status": "open", "pct": round((b.c[end] / fill - 1) * 100, 2)}


def update(path, bars, chosen, days):
    """Record each day's tested picks and follow them. chosen = select() output."""
    try:
        rec = json.loads(path.read_text())
    except (OSError, ValueError):
        rec = {"lastDay": "", "liveFrom": days[-1], "picks": []}
    for p in rec["picks"]:
        b = bars.get(p["symbol"])
        if p["status"] in ("waiting", "open") and b and p["date"] in b.at:
            f = b.c[b.at[p["date"]]] / p["close"]
            if abs(f - 1) > .01:  # a split changed old prices
                p["close"], p["room"] = round(p["close"] * f, 2), round(p["room"] * f, 4)
    for day in [d for d in days[-DAYS:] if d > rec["lastDay"]]:
        active = set()
        for p in rec["picks"]:
            if p["status"] not in ("waiting", "open"):
                continue
            b = bars.get(p["symbol"])
            if b and day in b.at and p["date"] in b.at:
                p.update(follow(b, p, b.at[day]))
            if p["status"] in ("waiting", "open"):
                active.add(p["symbol"])
        for s, rank in chosen.get(day, {}).items():
            b = bars.get(s)
            if s in active or not b or day not in b.at:
                continue
            x = plan(b, b.at[day])
            if x:
                rec["picks"].append({"symbol": s, "date": day, "close": x["entry"], "room": x["room"],
                                     "rank": round(float(rank), 3), "status": "waiting",
                                     "live": day >= rec["liveFrom"]})
        rec["lastDay"] = day
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, allow_nan=False))
    os.replace(tmp, path)
    return rec


def report(rec):
    stats = {}
    for src in ("live", "replay"):
        ps = [p for p in rec["picks"] if p["live"] == (src == "live")]
        done = [p for p in ps if p["status"] in ("target", "stop", "time")]
        stats[src] = {**{s: sum(p["status"] == s for p in ps) for s in ("target", "stop", "time", "open", "waiting")},
                      "done": len(done), "avgPct": round(sum(p["pct"] for p in done) / len(done), 2) if done else None}
    recent = sorted(rec["picks"], key=lambda p: (p.get("exitDate") or "9999", p["date"]), reverse=True)
    return {"stats": stats, "liveFrom": rec["liveFrom"], "test": TEST,
            "picks": [p for p in recent if p["live"]][:150] + [p for p in recent if not p["live"]][:100]}
