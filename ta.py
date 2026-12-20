"""Technical analysis: indicators, chart patterns, support and resistance, and trade levels.

Everything for day i uses only prices up to day i, so past checks cannot see the future.
"""
import numpy as np
import pandas as pd

PIVOT = 3  # a swing high or low must be the extreme of 3 days on each side
MAX_RISK = {"swing": .10, "short": .06}
rs = lambda x: f"₹{x:,.2f}"


class Bars:
    """Prices and indicators for one stock."""
    def __init__(self, df):
        self.days = [str(d.date()) for d in df.index]
        self.at = {d: i for i, d in enumerate(self.days)}
        self.c, self.h, self.l = (df[k].to_numpy(float) for k in ("Close", "High", "Low"))
        self.o = df["Open"].fillna(df["Close"]).to_numpy(float)
        self.v = df["Volume"].to_numpy(float)
        self.ready = False

    def prepare(self):
        if self.ready:
            return self
        c, h, l, v = (pd.Series(x) for x in (self.c, self.h, self.l, self.v))
        ema = lambda s, n: s.ewm(span=n, adjust=False).mean()
        wild = lambda s: s.ewm(alpha=1 / 14, adjust=False).mean()
        self.ema20, self.ema50 = ema(c, 20).to_numpy(), ema(c, 50).to_numpy()
        d = c.diff().fillna(0)
        up, down = wild(d.clip(lower=0)), wild(-d.clip(upper=0))
        self.rsi = (100 * up / (up + down).replace(0, np.nan)).fillna(50).to_numpy()
        macd = ema(c, 12) - ema(c, 26)
        self.macd, self.signal = macd.to_numpy(), ema(macd, 9).to_numpy()
        tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
        atr = wild(tr)
        self.atr = atr.to_numpy()
        hu, ld = h.diff().fillna(0), -l.diff().fillna(0)
        safe = atr.replace(0, np.nan)
        pdi = 100 * wild(hu.where((hu > ld) & (hu > 0), 0)) / safe
        mdi = 100 * wild(ld.where((ld > hu) & (ld > 0), 0)) / safe
        self.pdi, self.mdi = pdi.fillna(0).to_numpy(), mdi.fillna(0).to_numpy()
        self.adx = wild((100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)).fillna(0)).to_numpy()
        self.obv = (np.sign(d) * v).cumsum().to_numpy()
        self.obv20 = ema(pd.Series(self.obv), 20).to_numpy()
        self.mid = c.rolling(20).mean().to_numpy()
        dev = c.rolling(20).std(ddof=0).to_numpy()
        self.upper, self.lower = self.mid + 2 * dev, self.mid - 2 * dev
        self.trend = self.supertrend(atr.to_numpy())
        # Average price paid since the 120-day low, weighted by volume.
        typical = (h + l + c) / 3
        self.pv, self.cv = (typical * v).cumsum().to_numpy(), v.cumsum().to_numpy()
        n = 2 * PIVOT + 1
        self.ph = np.flatnonzero((h == h.rolling(n, center=True).max()).to_numpy())
        self.pl = np.flatnonzero((l == l.rolling(n, center=True).min()).to_numpy())
        self.ready = True
        return self

    def supertrend(self, atr, width=3):
        mid, up = (self.h + self.l) / 2, np.ones(len(self.c), bool)
        lo, hi = mid - width * atr, mid + width * atr
        for j in range(1, len(up)):
            if self.c[j - 1] > lo[j - 1]:
                lo[j] = max(lo[j], lo[j - 1])
            if self.c[j - 1] < hi[j - 1]:
                hi[j] = min(hi[j], hi[j - 1])
            up[j] = self.c[j] >= lo[j] if up[j - 1] else self.c[j] > hi[j]
        return up

    def vwap(self, i, start=None):
        """Volume-weighted average price on day i, counted from the 120-day low."""
        s = start if start is not None else i - 119 + int(np.argmin(self.l[i - 119:i + 1]))
        before = (self.pv[s - 1], self.cv[s - 1]) if s else (0, 0)
        vol = self.cv[i] - before[1]
        return (self.pv[i] - before[0]) / vol if vol else self.c[i]

    def vwap_line(self, days=160):
        """VWAP for the graph, or None before the day it starts."""
        end = len(self.c) - 1
        s = end - 119 + int(np.argmin(self.l[end - 119:end + 1]))
        return [round(float(self.vwap(j, s)), 2) if j >= s else None for j in range(len(self.c))][-days:]

    def pivots(self, i, back):
        """Confirmed swing highs and lows of the last `back` days."""
        cut = lambda p: [int(j) for j in p if i - back <= j <= i - PIVOT]
        return cut(self.ph), cut(self.pl)


def found(name, start, level, stop, height, lines, stop_text, target_text):
    return dict(name=name, start=start, level=level, stop=stop, height=height, lines=lines,
                stop_text=stop_text, target_text=target_text)


def usable(b, i, level, since):
    """Price is near the breakout level and did not already break out some days ago."""
    a = b.atr[i]
    old = b.c[since + 1:i - 2]
    return level - 3 * a <= b.c[i] <= level + 1.5 * a and not (len(old) and old.max() > level)


def cup_handle(b, i):
    highs, _ = b.pivots(i, 160)
    for r in reversed([j for j in highs if 5 <= i - j <= 25]):
        for left in [j for j in highs if 30 <= r - j <= 130]:
            rim, right = b.h[left], b.h[r]
            m = left + int(np.argmin(b.l[left:r + 1]))
            low, span = b.l[m], r - left
            depth = rim - low
            if not (.12 <= depth / rim <= .35 and .95 <= right / rim <= 1.05
                    and .25 <= (m - left) / span <= .75):
                continue
            if b.h[left + 1:r].max() > max(rim, right) * 1.01:
                continue
            if np.mean(b.c[left:r + 1] < low + depth / 3) < .2:  # a V shape is not a cup
                continue
            handle = b.l[r + 1:i + 1].min()
            if handle < right - depth / 2 or not usable(b, i, right, r):
                continue
            return found("Cup and handle", left, right, handle, right - low,
                         [[left, rim, m, low], [m, low, r, right], [r, right, i, right]],
                         "the low of the handle", "the depth of the cup")


def tightening(b, i):
    highs, lows = b.pivots(i, 90)
    turns = []
    for j, kind in sorted([(j, "h") for j in highs] + [(j, "l") for j in lows]):
        if turns and turns[-1][1] == kind:
            old = turns[-1][0]
            if (b.h[j] > b.h[old]) if kind == "h" else (b.l[j] < b.l[old]):
                turns[-1] = (j, kind)
        else:
            turns.append((j, kind))
    if turns and turns[-1][1] == "h":
        turns.pop()
    if len(turns) < 6 or turns[-6][1] != "h":
        return
    p = [t[0] for t in turns[-6:]]
    drops = [(b.h[p[k]] - b.l[p[k + 1]]) / b.h[p[k]] for k in (0, 2, 4)]
    tops = [b.h[p[k]] for k in (0, 2, 4)]
    level = tops[2]
    if not (drops[0] > 1.2 * drops[1] > 1.44 * drops[2] and .06 <= drops[0] <= .35
            and drops[2] <= .10 and max(tops) / min(tops) <= 1.08):
        return
    if b.l[p[5]:i + 1].min() < b.l[p[5]] or not usable(b, i, level, p[4]):
        return
    return found("Volatility contraction", p[0], level, b.l[p[5]], b.h[p[0]] - b.l[p[1]],
                 [[p[k], b.h[p[k]] if k % 2 == 0 else b.l[p[k]],
                   p[k + 1], b.l[p[k + 1]] if k % 2 == 0 else b.h[p[k + 1]]] for k in range(5)]
                 + [[p[4], level, i, level]],
                 "the low of the last and smallest pullback", "the height of the first pullback")


def ascending_triangle(b, i):
    for back in (60, 45, 30):
        highs, lows = b.pivots(i, back)
        if len(highs) < 2 or len(lows) < 2:
            continue
        tops, level = b.h[highs], b.h[highs].max()
        first, last = lows[0], lows[-1]
        if tops.min() < level * .98 or highs[-1] - highs[0] < 10 or last - first < 8:
            continue
        if any(b.l[y] <= b.l[x] for x, y in zip(lows, lows[1:])) or b.l[last] < b.l[first] * 1.02:
            continue
        if level - b.l[first] < 2.5 * b.atr[i] or b.l[last:i + 1].min() < b.l[last]:
            continue
        if not usable(b, i, level, highs[-1]):
            continue
        return found("Ascending triangle", min(first, highs[0]), level, b.l[last], level - b.l[first],
                     [[highs[0], level, i, level], [first, b.l[first], last, b.l[last]]],
                     "the last rising low of the triangle", "the height of the triangle")


def double_bottom(b, i):
    highs, lows = b.pivots(i, 100)
    for x, y in [(x, y) for y in reversed(lows) for x in lows if 10 <= y - x <= 60]:
        lo = min(b.l[x], b.l[y])
        n = x + int(np.argmax(b.h[x:y + 1]))
        neck = b.h[n]
        if abs(b.l[x] - b.l[y]) / lo > .03 or b.l[x:i + 1].min() < lo:
            continue
        if neck - lo < max(3 * b.atr[i], .06 * lo) or b.h[max(0, x - 30):x].max() < neck:
            continue
        if i - y > 30 or not usable(b, i, neck, y):
            continue
        return found("Double bottom", x, neck, b.l[y], neck - lo,
                     [[x, b.l[x], n, neck], [n, neck, y, b.l[y]], [n, neck, i, neck]],
                     "the second bottom", "the height from the bottoms to the neckline")


def flat_base(b, i):
    for back in (50, 35, 25):
        s = i - back
        highs, lows = b.pivots(i, back)
        if s < 60 or len(highs) < 2 or not lows:
            continue
        level, low = b.h[highs].max(), b.l[s:i + 1].min()
        near = [j for j in highs if b.h[j] >= level * .98]
        if (level - low) / level > .15 or level - low < 2 * b.atr[i]:
            continue
        if len(near) < 2 or near[-1] - near[0] < 10 or level < 1.10 * b.l[s - 60:s].min():
            continue
        if not usable(b, i, level, near[-1]):
            continue
        return found("Flat base", s, level, (level + low) / 2, level - low,
                     [[near[0], level, i, level], [s, low, i, low]],
                     "the middle of the base", "the height of the base")


def bull_flag(b, i):
    s = i - 18
    top = s + int(np.argmax(b.h[s:i - 2]))
    n = i - top
    if n < 3 or top - 15 < 0:
        return
    base = top - 15 + int(np.argmin(b.l[top - 15:top + 1]))
    pole, low = b.h[top] - b.l[base], b.l[top + 1:i + 1].min()
    if pole < max(.10 * b.l[base], 4 * b.atr[i]) or b.h[top] - low > pole / 2:
        return
    if b.h[top + 1:i + 1].max() > b.h[top] * 1.01:
        return
    # Upper flag line: from the top of the pole along the highest days after it.
    js = np.arange(top + 2, i)
    if not len(js):
        return
    slope = min(0, ((b.h[js] - b.h[top]) / (js - top)).max())
    level = b.h[top] + slope * n
    if not level - 2 * b.atr[i] <= b.c[i] <= level + 1.5 * b.atr[i]:
        return
    return found("Bull flag", base, level, low, .618 * pole,
                 [[base, b.l[base], top, b.h[top]], [top, b.h[top], i, level]],
                 "the low of the flag", "61.8% of the rise before the flag")


def turn_up(b, i):
    """Name of a bullish candle on day i, or None."""
    o, h, l, c = b.o, b.h, b.l, b.c
    if c[i] <= o[i]:
        return None
    body, size = c[i] - o[i], h[i] - l[i]
    if c[i] >= o[i - 1] > c[i - 1] >= o[i]:
        return "bullish engulfing candle"
    if size > 0 and min(o[i], c[i]) - l[i] >= 2 * body and h[i] - c[i] <= .3 * size:
        return "hammer candle"
    if c[i] > h[i - 1] and c[i] >= l[i] + .7 * size:
        return "strong close above the previous day's high"
    return None


def last_leg(b, i, back):
    """The last rise and the pullback after it: (start, top, pullback low), or None."""
    top = i - back + int(np.argmax(b.h[i - back:i]))
    base = max(0, top - back) + int(np.argmin(b.l[max(0, top - back):top + 1]))
    low = b.l[top:i + 1].min()
    leg = b.h[top] - b.l[base]
    if i - top < 2 or top - base < 2 or leg < 3 * b.atr[i] or b.h[top] - low > .786 * leg:
        return None
    return base, top, low


def retest(b, i, name, where, stop, stop_text, back, candle=None):
    """A pullback to a support area that turns up. The target repeats the last rise."""
    candle, leg = candle or turn_up(b, i), last_leg(b, i, back)
    if not candle or not leg:
        return None
    base, top, low = leg
    p = found(f"{name}, {candle}", base, b.h[i], stop, low + b.h[top] - b.l[base] - b.h[i],
              [[base, b.l[base], top, b.h[top]], [top, b.h[top], i, b.l[i]]], stop_text,
              "the last rise repeats from the pullback low")
    p["where"] = where
    return p


def ema_pullback(b, i):
    if b.c[i] > b.ema20[i] and b.l[i - 2:i + 1].min() <= b.ema20[i] + .5 * b.atr[i]:
        return retest(b, i, "20 EMA pullback", "the 20 EMA", b.l[i - 2:i + 1].min(),
                      "the low of the pullback", 20)


def gaps(b, i, back, bull=True):
    """Open fair value gaps (first day, bottom, top), newest first.

    Three candles where a strong middle candle leaves prices that the first and third never traded.
    A gap is closed once a day closes through its far side.
    """
    out = []
    for j in range(i, max(i - back, 2), -1):
        body = (b.c[j - 1] - b.o[j - 1]) * (1 if bull else -1)
        lo, hi = (b.h[j - 2], b.l[j]) if bull else (b.h[j], b.l[j - 2])
        if body < .8 * b.atr[j] or hi - lo < .25 * b.atr[j]:
            continue
        after = b.c[j + 1:i + 1]
        if len(after) and (after.min() < lo if bull else after.max() > hi):
            continue
        out.append((j - 2, float(lo), float(hi)))
    return out


def order_blocks(b, i, back):
    """Last falling candle before a strong rise that broke the previous 10-day high, newest first."""
    out = []
    for j in range(i - 2, i - back, -1):
        if b.c[j] - b.o[j] < b.atr[j] or b.c[j] <= b.h[j - 10:j].max():
            continue
        k = next((k for k in range(j - 1, j - 6, -1) if b.c[k] < b.o[k]), None)
        if k is not None and b.c[j + 1:i + 1].min() >= b.l[k] and all(k != x[0] for x in out):
            out.append((k, float(b.l[k]), float(b.h[k])))
    return out


def gap_retest(back):
    def find(b, i):
        for j, lo, hi in gaps(b, i - 2, back):
            if lo <= b.l[i - 2:i + 1].min() <= hi and b.c[i] >= (lo + hi) / 2 and b.c[i - 1:i + 1].min() >= lo:
                return retest(b, i, "Fair value gap retest", f"an open fair value gap ({rs(lo)} to {rs(hi)})",
                              lo, "the bottom of the fair value gap", back)
    return find


def block_retest(back):
    def find(b, i):
        for k, lo, hi in order_blocks(b, i - 2, back):
            if lo <= b.l[i - 2:i + 1].min() <= hi and b.c[i] > hi and b.c[i - 1] >= lo:
                return retest(b, i, "Order block retest", f"a bullish order block ({rs(lo)} to {rs(hi)})",
                              lo, "the low of the order block", back)
    return find


def liquidity_sweep(b, i):
    """Price dips below an earlier swing low, where many stops sit, then closes back above it."""
    _, lows = b.pivots(i - 2, 40)
    dip = b.l[i - 2:i + 1].min()
    for j in reversed(lows):
        if b.c[j:i - 2].min() < b.l[j]:
            continue  # already broken earlier
        if b.l[j] - 1.5 * b.atr[i] <= dip < b.l[j] < b.c[i]:
            return retest(b, i, "Liquidity sweep", f"just below the earlier low of {rs(b.l[j])}, where many stop orders sit,",
                          dip, "the low of the sweep", 40)


PATTERNS = {"swing": [cup_handle, ascending_triangle, tightening, double_bottom, flat_base,
                      gap_retest(50), block_retest(50)],
            "short": [bull_flag, liquidity_sweep, gap_retest(20), block_retest(20), ema_pullback]}


def zones(b, i, before=None):
    """Support and resistance: swing points of the past year grouped within one ATR."""
    highs, lows = ([j for j in p if before is None or j < before] for p in b.pivots(i, 252))
    if before is not None:  # overhead resistance: highs from which the price really turned down
        highs = [j for j in highs if b.h[j] - b.l[j:min(j + 11, i + 1)].min() >= 2 * b.atr[j]]
        lows = []
    groups = []
    for p, j in sorted([(b.h[j], j) for j in highs] + [(b.l[j], j) for j in lows]):
        if groups and p - groups[-1][0][0] <= b.atr[i]:
            groups[-1].append((p, j))
        else:
            groups.append([(p, j)])
    out = []
    for g in groups:
        touches, last = 0, -99
        for j in sorted(j for _, j in g):
            if j - last >= 10:  # days close together are one touch
                touches, last = touches + 1, j
        out.append((float(np.mean([p for p, _ in g])), touches))
    return out


def indicators(b, i):
    vwap = b.vwap(i)
    highs, _ = b.pivots(i, 60)
    broken = [j for j in highs if b.c[j + 1:i + 1].max() > b.h[j]]
    top = i - 60 + int(np.argmax(b.h[i - 60:i + 1]))
    base = max(0, top - 60) + int(np.argmin(b.l[max(0, top - 60):top + 1]))
    rise = b.h[top] - b.l[base]
    back = (b.h[top] - b.l[top:i + 1].min()) / rise if rise > 0 else 1
    up_vol = b.v[i - 4:i + 1].mean() / max(b.v[i - 19:i + 1].mean(), 1)
    return [
        [50 <= b.rsi[i] <= 75, f"RSI is {b.rsi[i]:.0f} (wanted: 50 to 75, strong but not overheated)"],
        [b.macd[i] > b.signal[i], f"MACD is {'above' if b.macd[i] > b.signal[i] else 'below'} its signal line"],
        [b.adx[i] >= 20 and b.pdi[i] > b.mdi[i], f"ADX is {b.adx[i]:.0f}, with {'buyers' if b.pdi[i] > b.mdi[i] else 'sellers'} stronger (wanted: 20 or more, buyers stronger)"],
        [b.c[i] > b.ema20[i], f"Price is {'above' if b.c[i] > b.ema20[i] else 'below'} the 20 EMA"],
        [up_vol >= 1.2, f"5-day volume is {up_vol:.1f} times the 20-day average"],
        [b.obv[i] > b.obv20[i], f"OBV shows {'buying' if b.obv[i] > b.obv20[i] else 'selling'} pressure"],
        [b.trend[i], f"Supertrend (14, 3) is {'up' if b.trend[i] else 'down'}"],
        [b.c[i] > vwap, f"Price is {'above' if b.c[i] > vwap else 'below'} the VWAP of {rs(vwap)}, counted from the 120-day low"],
        [bool(broken) and i - broken[-1] <= 40, "A recent swing high was broken (break of structure)" if broken and i - broken[-1] <= 40 else "No recent swing high has been broken (no break of structure)"],
        [back <= .618, f"The pullback gave up {back:.0%} of the last rise (Fibonacci limit: 61.8%)"],
    ]


def breakaway_gap(b, i, back=60):
    """Newest gap up that broke a 20-day high on strong volume and is not filled: (first day, bottom, top)."""
    for j in range(i, i - back, -1):
        bottom, top = b.h[j - 1], b.l[j]
        if (top - bottom >= .25 * b.atr[j] and b.c[j] > b.h[j - 20:j].max()
                and b.v[j] >= 1.5 * b.v[j - 20:j].mean() and b.l[j:i + 1].min() > bottom):
            return j - 1, float(bottom), float(top)
    return None


def six_signals(b, i, above, below):
    """MACD, Bollinger Bands, support and resistance, FVG, order block and breakaway gap."""
    c, hist = b.c[i], b.macd - b.signal
    width = (b.upper - b.lower)[i - 119:i + 1] / b.mid[i - 119:i + 1]
    squeeze = " The bands are narrow, so a big move may be near." if width[-1] <= np.nanquantile(width, .2) else ""
    if c > b.upper[i]:
        band = f"Price is above the upper band ({rs(b.upper[i])}), so it may be stretched."
    elif c > b.mid[i]:
        band = f"Price is in the upper half, between {rs(b.mid[i])} and {rs(b.upper[i])}."
    else:
        band = f"Price is below the middle band ({rs(b.mid[i])})."
    gap = next((x for x in gaps(b, i, 50) if x[1] < c), None)
    block = next((x for x in order_blocks(b, i, 50) if x[1] < c), None)
    away = breakaway_gap(b, i)
    room, risk = above[0] - c, c - below[0] if below else None
    zone = lambda x: f"{rs(x[1])} to {rs(x[2])}, from {b.days[x[0]]}"
    out = [
        ["MACD", hist[i] > 0, f"{'Above' if hist[i] > 0 else 'Below'} its signal line, and momentum is {'rising' if hist[i] > hist[i - 1] else 'fading'}."],
        ["Bollinger Bands", b.mid[i] < c <= b.upper[i], band + squeeze],
        ["Support and resistance", risk is not None and room > risk,
         f"Resistance {rs(above[0])} is {room / c:.1%} above" + (f", support {rs(below[0])} is {risk / c:.1%} below. " if below else ", with no clear support below. ")
         + ("More room up than down." if risk is not None and room > risk else "Little room before resistance.")],
        ["Fair value gap", gap is not None, f"Open gap below the price: {zone(gap)}." if gap else "No open bullish gap in the last 50 days."],
        ["Order block", block is not None, f"Buyers' zone below the price: {zone(block)}." if block else "No active bullish order block in the last 50 days."],
        ["Breakaway gap", away is not None, f"Unfilled breakout gap: {zone(away)}." if away else "No unfilled breakout gap in the last 60 days."],
    ]
    return [[n, bool(ok), t] for n, ok, t in out], away


def overview(b, i):
    """Technical checks and the nearest levels to watch, for any share, with or without a pattern."""
    b.prepare()
    highs, lows = b.pivots(i, 120)
    c = b.c[i]
    above = [(b.h[j], f"the swing high of {b.days[j]}") for j in highs if b.h[j] > c]
    above = above or [(b.h[max(0, i - 251):i + 1].max(), "the 52-week high")]
    below = [(b.l[j], f"the swing low of {b.days[j]}") for j in lows if b.l[j] < c]
    below += [(x, t) for x, t in ((b.ema20[i], "the 20 EMA"), (b.ema50[i], "the 50 EMA")) if x < c]
    level = lambda x: [round(float(x[0]), 2), x[1]] if x else None
    up, down = level(min(above)), level(max(below, default=None))
    six, away = six_signals(b, i, up, down)
    return {"checks": [[bool(ok), t] for ok, t in indicators(b, i)], "above": up, "below": down, "six": six,
            "boxes": [["FVG", *x] for x in gaps(b, i, 60)[:3]] + [["OB", *x] for x in order_blocks(b, i, 60)[:2]]
            + ([["BAG", *away]] if away else []),
            "zones": [[round(x, 2), n] for x, n in zones(b, i) if n >= 3]}


def setup(b, i, kind, v):
    """Return (plan, None), or (None, reason) when there is no valid setup."""
    if i < 180:
        return None, "Not enough price history."
    b.prepare()
    a = b.atr[i]
    checks = [[bool(ok), t] for ok, t in indicators(b, i)]
    score = sum(ok for ok, _ in checks)
    reason = "No clear chart pattern has formed near the current price."
    for find in PATTERNS[kind]:
        p = find(b, i)
        if not p:
            continue
        name, level = p["name"], p["level"]
        broke = b.c[i] > level
        entry = (max(level, b.h[i]) if broke else level) + .1 * a
        stop, stop_text = p["stop"] - v["buf"] * a, p["stop_text"]
        base = p["stop"]
        groups = zones(b, i)
        if (entry - stop) / entry > MAX_RISK[kind]:
            # The pattern low is too far away, so look for a nearer support.
            near = [(x, f"a support zone touched {n} times") for x, n in groups if n >= 2]
            near += [(lo, "the bottom of a fair value gap") for _, lo, _ in gaps(b, i, 50)]
            near += [(lo, "the low of an order block") for _, lo, _ in order_blocks(b, i, 50)]
            near += [(b.ema20[i], "the 20 EMA"), (b.ema50[i], "the 50 EMA")]
            near = [(x, t) for x, t in near if x < b.c[i] and entry - (x - v["buf"] * a) >= a
                    and (entry - x + v["buf"] * a) / entry <= MAX_RISK[kind]]
            if not near:
                reason = f"{name} found, but the nearest support is too far away for a sensible stop loss."
                continue
            base, t = min(near)
            stop, stop_text = base - v["buf"] * a, f"{t}, because {p['stop_text']} is too far away"
        if entry - stop < a:
            base, stop, stop_text = entry, entry - a, "entry, because the pattern low is inside normal daily movement"
        risk = entry - stop
        target = level + p["height"]
        target_why = f"{rs(target)} is the {name.split(',')[0].lower()} target: {p['target_text']} ({rs(p['height'])}) added to the breakout level."
        if "where" in p:
            target_why = f"{rs(target)} is where the price would be if {p['target_text']}."
        # The pattern's own highs are what the breakout must clear, so only older ones count here.
        above = [(x, f"resistance at {rs(x)}, which the price has touched {n} times", True)
                 for x, n in zones(b, i, p["start"]) if n >= 2]
        above += [(lo, f"an open gap left by sellers at {rs(lo)} to {rs(hi)}", False)
                  for j, lo, hi in gaps(b, i, 120, bull=False) if j < p["start"]]
        above = sorted(x for x in above if max(entry + .5 * a, level + a) < x[0] < target)
        if above:
            x, n, strong = above[0]
            block = next((z for z in above if z[2]), None)
            if block and block[0] - entry < risk:
                x = block[0]
                reason = f"{name} found, but strong resistance at {rs(x)} is too close above the entry."
                continue
            if x - .1 * a - entry >= v["rr"] * risk:
                target = x - .1 * a
                target_why = f"{rs(target)} is just below {n}."
            else:
                target_why += f" On the way there is {n}, which may slow the price."
        if target - entry < v["rr"] * risk:
            reason = f"{name} found, but the possible gain is too small for the risk."
            continue
        if score < v["score"]:
            reason = f"{name} found, but only {score} of {len(checks)} checks confirm it ({v['score']} needed)."
            continue
        entry, stop, target = (round(float(x), 2) for x in (entry, stop, target))
        if not 0 < stop < entry < target:
            continue
        if broke:
            entry_why = f"The price has closed above the {name.split(',')[0].lower()} breakout level of {rs(level)}. {rs(entry)} is just above the last day's high, to confirm buyers are still in control."
        elif "where" in p:
            entry_why = f"The price pulled back to {p['where']} and turned up with a {name.split(', ')[1]}. {rs(entry)} is just above that candle's high."
        else:
            entry_why = f"{rs(entry)} is just above the {name.lower()} breakout level of {rs(level)}. Moving above it completes the pattern."
        gap = v["buf"]
        stop_why = (f"{rs(stop)} is one ATR ({rs(a)}) below {stop_text}." if stop_text.startswith("entry")
                    else f"{rs(stop)} is {gap:g} ATR ({rs(gap * a)}) below {stop_text} at {rs(base)}. ATR is the normal daily movement, so this leaves room for it. A fall below this level breaks the pattern.")
        return {"entry": entry, "stop": stop, "target": target, "pattern": name.split(",")[0],
                "score": score, "start": p["start"], "checks": checks,
                "lines": [[int(x), round(float(y), 2), int(z), round(float(w), 2)] for x, y, z, w in p["lines"]],
                "boxes": [["FVG", *x] for x in gaps(b, i, 60)[:3]] + [["OB", *x] for x in order_blocks(b, i, 60)[:2]],
                "zones": [[round(x, 2), n] for x, n in groups if n >= 3],
                "why": {"entry": entry_why, "stop": stop_why, "target": target_why}}, None
    return None, reason
