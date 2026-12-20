"""Ten fundamental checks for one company, from Yahoo Finance reports."""
import json
import time
from datetime import date, datetime, timezone

import pandas as pd

# ---- Change the fundamental limits here ----
MIN_ROE = .15            # return on equity
MAX_DEBT = 1.0           # total debt / equity
MIN_SALES_GROWTH = .10   # latest quarter against the same quarter last year
MIN_PROFIT_GROWTH = .10
MIN_MARGIN = .08         # net profit / sales
MIN_CURRENT = 1.0        # short-term assets / short-term debts
MAX_PE = 40
VERSION = 4              # raise this after changing a limit, so saved scores are worked out again
KEEP_DAYS = 7            # reuse saved company data for this long
# --------------------------------------------


def row(table, *names):
    """Values of one report line, newest first."""
    if table is None or table.empty:
        return []
    for n in names:
        if n in table.index:
            s = table.loc[n]
            s = s.iloc[0] if isinstance(s, pd.DataFrame) else s
            s.index = pd.to_datetime(s.index)
            return [float(x) for x in s.sort_index(ascending=False).dropna()]
    return []


def year_ago(table, *names):
    """Newest quarter and the quarter one year before it, matched by date."""
    if table is None or table.empty:
        return None
    for n in names:
        if n in table.index:
            s = table.loc[n]
            s.index = pd.to_datetime(s.index)
            s = s.dropna().sort_index(ascending=False)
            for d in s.index[1:]:
                if 350 <= (s.index[0] - d).days <= 380:
                    return float(s.iloc[0]), float(s[d])
    return None


def growth(pair):
    return pair[0] / pair[1] - 1 if pair and pair[1] > 0 else None


def assess(info, yearly, quarterly, balance, cash, cap_cr=None):
    """Each check is [True, False, None if it does not apply, or "missing"], with its text."""
    num = lambda k: info[k] if isinstance(info.get(k), (int, float)) and info[k] == info[k] else None
    first = lambda xs: xs[0] if xs else None
    bank = info.get("sector") == "Financial Services"
    profit = row(yearly, "Net Income", "Net Income Common Stockholders")
    sales = row(yearly, "Total Revenue", "Operating Revenue")
    equity = first(row(balance, "Stockholders Equity", "Common Stock Equity"))
    quarters = row(quarterly, "Net Income", "Net Income Common Stockholders")[:4]
    if quarterly is not None and not quarterly.empty:
        dates = sorted(pd.to_datetime(quarterly.columns), reverse=True)[:4]
        if len(dates) < 4 or (dates[0] - dates[3]).days > 300:
            quarters = []  # a quarter is missing, and it could have been a loss

    roe = num("returnOnEquity")
    if roe is None and profit and equity and equity > 0:
        roe = profit[0] / equity
    debt = num("debtToEquity")
    debt = debt / 100 if debt is not None else None  # Yahoo gives a percentage
    total = first(row(balance, "Total Debt"))
    if debt is None and total is not None and equity and equity > 0:
        debt = total / equity
    sales_up = growth(year_ago(quarterly, "Total Revenue", "Operating Revenue"))
    sales_up = num("revenueGrowth") if sales_up is None else sales_up
    pair = year_ago(quarterly, "Net Income", "Net Income Common Stockholders")
    profit_up = growth(pair)
    if profit_up is None:
        profit_up = num("earningsGrowth")
    margin = num("profitMargins")
    if margin is None and profit and sales and sales[0] > 0:
        margin = profit[0] / sales[0]
    cash_in = first(row(cash, "Operating Cash Flow", "Cash Flow From Continuing Operating Activities"))
    cash_in = num("operatingCashflow") if cash_in is None else cash_in
    current = num("currentRatio")
    assets, dues = (first(row(balance, n)) for n in ("Current Assets", "Current Liabilities"))
    if current is None and assets is not None and dues:
        current = assets / dues
    pe = num("trailingPE")
    if pe is None and cap_cr and len(quarters) == 4:
        pe = cap_cr * 1e7 / sum(quarters) if sum(quarters) > 0 else -1

    def check(name, value, ok, show, wanted, applies=True):
        if not applies:
            return [None, f"{name}: does not apply to banks and finance companies"]
        if value is None:
            return ["missing", f"{name}: no data on Yahoo, so it cannot be confirmed"]
        return [bool(ok(value)), f"{name} is {show(value)} (wanted: {wanted})"]

    pct = lambda x: f"{x * 100:.1f}".removesuffix(".0") + "%"
    checks = [
        check("Return on equity", roe, lambda x: x >= MIN_ROE, pct, f"{pct(MIN_ROE)} or more"),
        check("Debt to equity", debt, lambda x: 0 <= x <= MAX_DEBT, lambda x: f"{x:.2f}", f"{MAX_DEBT:g} or less", not bank),
        check("Quarterly sales growth over a year", sales_up, lambda x: x >= MIN_SALES_GROWTH, pct, f"{pct(MIN_SALES_GROWTH)} or more"),
        check("Quarterly profit growth over a year", profit_up, lambda x: x >= MIN_PROFIT_GROWTH, pct, f"{pct(MIN_PROFIT_GROWTH)} or more"),
        check("Net profit margin", margin, lambda x: x >= MIN_MARGIN, pct, f"{pct(MIN_MARGIN)} or more"),
        check("Cash from the business last year", cash_in, lambda x: x > 0, lambda x: f"₹{x / 1e7:,.0f} crore", "above zero", not bank),
        check("Current ratio", current, lambda x: x >= MIN_CURRENT, lambda x: f"{x:.2f}", f"{MIN_CURRENT:g} or more", not bank),
        check("P/E ratio", pe, lambda x: 0 < x <= MAX_PE, lambda x: f"{x:.0f}" if x > 0 else "negative, as the company made a loss", f"above 0, up to {MAX_PE}"),
        check("Yearly profit over the last 3 reports", profit[:3] if len(profit) >= 3 else None,
              lambda x: x[0] > x[2] and x[0] > 0, lambda x: "higher" if x[0] > x[2] else "not higher", "higher than at the start"),
        check("Loss-making quarters in the last 4", quarters if len(quarters) == 4 else None,
              lambda x: min(x) > 0, lambda x: str(sum(q <= 0 for q in x)), "0"),
    ]
    used = [c for c in checks if c[0] is not None]
    return {"score": round(100 * sum(c[0] is True for c in used) / len(used)), "checks": checks,
            "sector": info.get("sector") or ""}


def fetch(symbol, cap_cr=None, tries=1):
    """One company's checks. Marked partial when Yahoo refuses its details, which a later run fills in."""
    import yfinance as yf
    last = None
    for attempt in range(tries):
        try:
            t = yf.Ticker(symbol + ".NS")
            info = t.info or {}
            parts = t.income_stmt, t.quarterly_income_stmt, t.balance_sheet, t.cashflow
            if not info.get("marketCap") and all(p is None or p.empty for p in parts):
                raise ValueError("no company data")
            last = assess(info, *parts, cap_cr)
            held, quarter = info.get("heldPercentInsiders"), info.get("mostRecentQuarter")
            last["holding"] = round(held * 100, 1) if isinstance(held, (int, float)) and held == held else None
            last["quarter"] = str(datetime.fromtimestamp(quarter, timezone.utc).date()) if quarter else None
            if info.get("sector"):
                return last
            last["partial"] = True
            raise ValueError("Yahoo refused part of the data")
        except Exception as e:
            print(f"Fundamentals for {symbol}: {e}")
            if attempt + 1 < tries:
                time.sleep(5)
    return last


def check_all(symbols, path, today=None, caps=None):
    """{symbol: result or None}, with caps = {symbol: market cap in crore}, reusing data saved in the last few days."""
    today = today or date.today()
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        saved = {}
    saved = {s: x for s, x in saved.items() if x.get("version") == VERSION and (today - date.fromisoformat(x["on"])).days < KEEP_DAYS}
    out = {}
    for s in symbols:
        if s not in saved:
            r = fetch(s, (caps or {}).get(s))
            if r and not r.get("partial"):
                saved[s] = {**r, "on": str(today), "version": VERSION}
            out[s] = r
        else:
            out[s] = saved[s]
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(saved))
    return out
