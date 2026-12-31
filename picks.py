"""Hold-time picks for the separate Swing Picks app: 1 day, 1 week and 2 weeks.

Each plan was chosen on 2018-2021 prices and checked on 2022-2026 (research branch, bt3.py and bt4.py).
Shares: pass scan rules 1 to 9, rank in the top quarter by past-year rise (skipping the last month),
and have just dipped (2-day RSI below 15). Buy at the next open. The stop starts `stop` ATR below the
buy price and each day rises to that distance below the highest close since buying. It never moves down.
"""
import json
import os

import numpy as np
import pandas as pd

TOP, DIP, DAYS, MAX_RISK = .75, 15, 60, .25
PLANS = {
    "2w": {"name": "2 weeks", "hold": 10, "stop": 4, "target": None, "ok": True},
    "1w": {"name": "1 week", "hold": 5, "stop": 3.5, "target": None, "ok": True},
    "1d": {"name": "Daily", "hold": 1, "ok": False},
}
# 9-year results, 2018 to 2026, after 0.3% costs a trade (research branch, bt3.py and bt4.py)
TESTS = {
    "2w": {"trades": 5022, "up": 50.7, "avg": 1.1, "win": 8.6, "loss": -6.6, "days": 9.8, "lossYears": "2018, 2022 and 2025",
           "noStop": 1.27, "vsMarket": 1.0},
    "1w": {"trades": 6023, "up": 47.8, "avg": 0.12, "win": 5.5, "loss": -4.8, "days": 5.0, "lossYears": "2018, 2022 and 2025"},
    "1d": {"range": [-0.7, -0.3]},
}


def rsi2(c):
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.clip(d, 0, None)).ewm(alpha=.5, adjust=False).mean()
    dn = pd.Series(np.clip(-d, 0, None)).ewm(alpha=.5, adjust=False).mean()
    return (100 * up / (up + dn).replace(0, np.nan)).fillna(50).to_numpy()


def select(tflags, bars):
    """{day: {symbol: rank}} for shares in the top quarter (from tested.flags) that have just dipped."""
    rows = [f.assign(sym=s) for s, f in tflags.items() if len(f)]
    if not rows:
        return {}
    u = pd.concat(rows)
    u["rank"] = u.groupby(level=0)["mom"].rank(pct=True)
    u = u[u["rank"] > TOP]
    out = {}
    for s, g in u.groupby("sym"):
        b = bars[s]
        r = rsi2(b.c)
        for d, rank in zip(g.index, g["rank"]):
            if d in b.at and r[b.at[d]] < DIP:
                out.setdefault(d, {})[s] = (float(rank), round(float(r[b.at[d]]), 1))
    return out


def levels(b, i, plan):
    c, a = float(b.c[i]), float(b.prepare().atr[i])
    room = plan["stop"] * a if plan.get("stop") else None
    if room and room / c > MAX_RISK:
        return None
    return {"entry": round(c, 2), "room": round(room, 4) if room else None,
            "stop": round(c - room, 2) if room else None,
            "target": round(c * (1 + plan["target"]), 2) if plan.get("target") else None}


def follow(b, p, plan, end):
    """Pick p on day `end`: entered at the next open, trailing stop, target, sell after `hold` days."""
    i = b.at[p["date"]]
    j = i + 1
    if j > end:
        return {"status": "waiting"}
    fill = float(b.o[j]) if b.o[j] > 0 else float(b.c[i])
    room, tg, hold = p.get("room"), plan.get("target"), plan["hold"]
    stop = fill - room if room else None
    target = fill * (1 + tg) if tg else None
    top = fill
    base = {"fill": round(fill, 2), "entered": b.days[j]}
    for k in range(j, min(end, j + hold - 1) + 1):
        if stop is not None and b.l[k] <= stop:
            px, st = (min(b.o[k], stop) if k > j else stop), "stop"
        elif target is not None and b.h[k] >= target:
            px, st = (max(b.o[k], target) if k > j else target), "target"
        elif k - j == hold - 1:
            px, st = b.c[k], "time"
        else:
            top = max(top, b.c[k])
            if room:
                stop = max(stop, top - room)
            continue
        return {**base, "status": st, "exit": round(float(px), 2), "exitDate": b.days[k], "pct": round((px / fill - 1) * 100, 2)}
    left = hold - (end - j + 1)
    return {**base, "status": "open", "pct": round((b.c[end] / fill - 1) * 100, 2), "daysLeft": left,
            "stopNow": round(stop, 2) if stop is not None else None, "target": round(target, 2) if target else None,
            "sellBy": None}


def update(path, bars, chosen, days):
    try:
        rec = json.loads(path.read_text())
    except (OSError, ValueError):
        rec = {"lastDay": "", "liveFrom": days[-1], "picks": []}
    for day in [d for d in days[-DAYS:] if d > rec["lastDay"]]:
        active = set()
        for p in rec["picks"]:
            if p["status"] not in ("waiting", "open"):
                continue
            b = bars.get(p["symbol"])
            if b and day in b.at and p["date"] in b.at:
                p.update(follow(b, p, PLANS[p["plan"]], b.at[day]))
            if p["status"] in ("waiting", "open"):
                active.add((p["symbol"], p["plan"]))
        for s, (rank, r2) in chosen.get(day, {}).items():
            b = bars.get(s)
            for key, plan in PLANS.items():
                if not plan["ok"] or (s, key) in active or not b or day not in b.at:
                    continue
                x = levels(b, b.at[day], plan)
                if x:
                    rec["picks"].append({"symbol": s, "plan": key, "date": day, "close": x["entry"], "room": x["room"],
                                         "rank": round(rank, 3), "status": "waiting", "live": day >= rec["liveFrom"]})
        rec["lastDay"] = day
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, allow_nan=False))
    os.replace(tmp, path)
    return rec


def report(rec, chosen_today, bars, results):
    """Everything the Swing Picks app shows."""
    names = {r["symbol"]: r for r in results}
    out = {}
    for key, plan in PLANS.items():
        ps = [p for p in rec["picks"] if p["plan"] == key]
        stats = {}
        for src in ("live", "replay"):
            q = [p for p in ps if p["live"] == (src == "live")]
            done = [p for p in q if p["status"] in ("target", "stop", "time")]
            stats[src] = {"done": len(done), "up": int(sum(p["pct"] > 0 for p in done)), "open": sum(p["status"] == "open" for p in q),
                          "avgPct": round(sum(p["pct"] for p in done) / len(done), 2) if done else None}
        today = []
        if plan["ok"]:
            for s, (rank, r2) in sorted(chosen_today.items(), key=lambda x: -x[1][0]):
                b = bars.get(s)
                x = levels(b, len(b.c) - 1, plan) if b else None
                if not x:
                    continue
                r = names.get(s, {})
                today.append({"symbol": s, "name": r.get("name", s), "rank": round(rank, 3), "rsi2": r2, **x,
                              "close": x["entry"], "change": r.get("change"), "funda": (r.get("funda") or {}).get("score"),
                              "spark": [round(float(v), 2) for v in b.c[-40:]]})
        opened = sorted([p for p in ps if p["status"] in ("open", "waiting")], key=lambda p: p["date"], reverse=True)
        closed = sorted([p for p in ps if p["status"] in ("target", "stop", "time")], key=lambda p: p["exitDate"], reverse=True)
        out[key] = {**{k: v for k, v in plan.items()}, "test": TESTS.get(key), "today": today, "stats": stats,
                    "open": opened[:60], "closed": closed[:60], "liveFrom": rec["liveFrom"]}
    return out
