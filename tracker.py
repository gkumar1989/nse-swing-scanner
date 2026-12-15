"""Entry plans, checking past picks, and reworking the plan when results are poor."""
import json
import os
from datetime import date

import ta

REPLAY_DAYS = 60    # past trading days checked on the first run
REVIEW_EVERY = 30   # finished picks between reviews
STRICT = 98         # screened shares need this score (%) on both technical and fundamental checks
MIN_GAIN = 0.10     # another version must beat the current one by this much (in R)

# wait = trading days an entry stays valid, hold = maximum trading days in the trade
LIMITS = {"swing": {"wait": 5, "hold": 40}, "short": {"wait": 3, "hold": 10}}
# score = indicators that must confirm (of 10), rr = smallest target as a multiple of the risk,
# buf = room below support for the stop, in ATR
VERSIONS = {k: [dict(score=7, rr=1.5, buf=.5), dict(score=8, rr=1.5, buf=.5),
                dict(score=7, rr=1.5, buf=1.0), dict(score=7, rr=2.0, buf=.5)] for k in LIMITS}
DONE = ("target", "stop", "time")


def outcome(b, i, p, kind, end):
    """Follow one pick from signal day i up to day end. Unclear days count as a loss."""
    lim, entry, stop, target = LIMITS[kind], p["entry"], p["stop"], p["target"]
    fill = day = None
    for j in range(i + 1, end + 1):
        if day is None:
            if b.h[j] >= entry:
                fill, day = float(max(b.o[j], entry)), j
                if fill >= target:
                    return {"status": "missed", "exitDate": b.days[j]}
            elif j - i >= lim["wait"]:
                return {"status": "expired", "exitDate": b.days[j]}
            else:
                continue
        status = price = None
        if j > day and b.o[j] <= stop:
            status, price = "stop", b.o[j]
        elif b.l[j] <= stop:
            status, price = "stop", stop
        elif b.h[j] >= target:
            status, price = "target", max(b.o[j], target) if j > day else target
        elif j - day >= lim["hold"]:
            status, price = "time", b.c[j]
        if status:
            price = float(price)
            return {"status": status, "fill": round(fill, 2), "entered": b.days[day],
                    "exit": round(price, 2), "exitDate": b.days[j],
                    "r": round((price - fill) / (entry - stop), 3),
                    "pct": round((price / fill - 1) * 100, 2)}
    if day is None:
        return {"status": "waiting"}
    return {"status": "open", "fill": round(fill, 2), "entered": b.days[day],
            "pct": round(float(b.c[end] / fill - 1) * 100, 2)}


def average(xs):
    return sum(xs) / len(xs) if xs else None


def review(rec, kind, bars, day):
    """Every 30 finished picks: if they lost money on average, try the other versions."""
    logic = rec["logic"][kind]
    done = [p for p in rec["picks"] if p["type"] == kind and not p["strict"] and p["logic"] == logic["v"]
            and p["date"] >= logic["since"] and p["status"] in DONE]
    if len(done) - logic["reviewed"] < REVIEW_EVERY:
        return
    logic["reviewed"] = len(done)
    if average([p["r"] for p in done]) > 0:
        logic["weak"] = False
        return
    signals = [p for p in rec["picks"] if p["type"] == kind and not p["strict"]
               and p["status"] not in ("waiting", "open")][-150:]
    scores = []
    for v in VERSIONS[kind]:
        rs = []
        for p in signals:
            b = bars.get(p["symbol"])
            if b is None or p["date"] not in b.at or day not in b.at:
                continue
            i = b.at[p["date"]]
            lv, _ = ta.setup(b, i, kind, v)
            o = outcome(b, i, lv, kind, b.at[day]) if lv else {}
            if o.get("status") in DONE:
                rs.append(o["r"])
        scores.append(average(rs) if len(rs) >= 20 else None)
    now = scores[logic["v"]]
    usable = [(s, k) for k, s in enumerate(scores) if s is not None]
    if now is None or not usable:
        return
    best, k = max(usable)
    changed = bool(k != logic["v"] and best >= now + MIN_GAIN)
    rec["changes"].append({"date": day, "type": kind, "changed": changed, "from": logic["v"],
                           "to": k if changed else logic["v"], "old": round(now, 2),
                           "new": round(best, 2), "n": len(signals)})
    if changed:
        logic.update(v=k, since=day, reviewed=0)
    logic["weak"] = bool((best if changed else now) <= 0)


def update(path, bars, passed, days, scores):
    """Process every trading day not yet recorded. passed = {symbol: set of days it met all rules}.

    scores = {symbol: fundamental score}. It is known only for the latest day, so it is never
    applied to past days. Screened shares are recorded separately, marked strict.
    """
    try:
        rec = json.loads(path.read_text())
    except FileNotFoundError:
        rec = {"lastDay": "", "liveFrom": days[-1], "picks": [], "changes": [],
               "logic": {k: {"v": 0, "since": "", "reviewed": 0, "weak": False} for k in VERSIONS}}
    # A split changes old prices, so move the saved levels by the same amount.
    for p in rec["picks"]:
        b = bars.get(p["symbol"])
        if p["status"] in ("waiting", "open") and b and p["date"] in b.at:
            f = b.c[b.at[p["date"]]] / p["close"]
            if abs(f - 1) > .01:
                for k in ("close", "entry", "stop", "target"):
                    p[k] = round(p[k] * f, 2)
    for day in [d for d in days[-REPLAY_DAYS:] if d > rec["lastDay"]]:
        active = {}
        for p in rec["picks"]:
            if p["status"] not in ("waiting", "open"):
                continue
            b = bars.get(p["symbol"])
            if b and day in b.at and p["date"] in b.at:
                p.update(outcome(b, b.at[p["date"]], p, p["type"], b.at[day]))
            elif (date.fromisoformat(day) - date.fromisoformat(p["date"])).days > 90:
                p.update(status="expired", exitDate=day)  # no longer has prices
            if p["status"] in ("waiting", "open"):
                active[p["symbol"], p["type"], p["strict"]] = p
        for kind in VERSIONS:
            review(rec, kind, bars, day)
            v = rec["logic"][kind]["v"]
            for s, ok in passed.items():
                if day not in ok:
                    continue
                b = bars[s]
                p, _ = ta.setup(b, b.at[day], kind, VERSIONS[kind][v])
                if not p:
                    continue
                best = (day == days[-1] and 10 * p["score"] >= STRICT and scores.get(s, 0) >= STRICT)
                for strict in (False, True) if best else (False,):
                    if (s, kind, strict) in active:
                        continue
                    rec["picks"].append({"symbol": s, "type": kind, "date": day, "logic": v,
                                         "strict": strict, "close": round(float(b.c[b.at[day]]), 2), "status": "waiting",
                                         "live": day >= rec["liveFrom"],
                                         **{k: p[k] for k in ("entry", "stop", "target", "pattern", "score")}})
        rec["lastDay"] = day
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, allow_nan=False))
    os.replace(tmp, path)
    return rec


def report(rec):
    """Summary for the Results tab."""
    source = lambda p: "strict" if p["strict"] else "live" if p["live"] else "replay"
    stats = {}
    for src in ("strict", "live", "replay"):
        for kind in VERSIONS:
            ps = [p for p in rec["picks"] if source(p) == src and p["type"] == kind]
            count = {s: sum(p["status"] == s for p in ps)
                     for s in ("target", "stop", "time", "open", "waiting", "expired", "missed")}
            done = [p for p in ps if p["status"] in DONE]
            stats[f"{src}-{kind}"] = {
                **count, "done": len(done), "avgR": average([p["r"] for p in done]),
                "avgPct": average([p["pct"] for p in done])}
    patterns = {}
    for p in rec["picks"]:
        if p["status"] in DONE:
            patterns.setdefault(f"{source(p)}-{p['pattern']}", []).append(p)
    patterns = {k: {"done": len(ps), "target": sum(p["status"] == "target" for p in ps),
                    "avgPct": average([p["pct"] for p in ps])} for k, ps in patterns.items()}
    recent = sorted(rec["picks"], key=lambda p: p.get("exitDate") or "9999", reverse=True)
    return {"stats": stats, "patterns": patterns, "strict": STRICT,
            "picks": [{**p, "src": src} for src, most in (("strict", 200), ("live", 200), ("replay", 150))
                      for p in [x for x in recent if source(x) == src][:most]],
            "changes": rec["changes"][-20:][::-1], "liveFrom": rec["liveFrom"],
            "logic": {k: {**VERSIONS[k][x["v"]], **LIMITS[k], "v": x["v"], "weak": x["weak"]}
                      for k, x in rec["logic"].items()}, "versions": VERSIONS}
