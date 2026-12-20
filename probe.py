import json, time, fundamentals as F, yfinance as yf
out = {}
for s in "GOCOLORS ROUTE RELAXO HAPPSTMNDS IEX EPACK NEWGEN FIRSTCRY KEC CLEAN OSWALPUMPS LATENTVIEW SHAKTIPUMP AWFIS ZAGGLE PRAJIND EMSLIMITED JWL CEINSYS MAPMYINDIA KALAMANDIR WHIRLPOOL RVNL KPITTECH INDIAMART MANYAVAR SIGACHI IONEXCHANG CMSINFO AHLUCONT".split():
    r = F.fetch(s, tries=2) or {}
    t = yf.Ticker(s + ".NS")
    try:
        i = t.info or {}
        r["name"], r["price"], r["cap"], r["hi52"] = i.get("longName"), i.get("currentPrice"), i.get("marketCap"), i.get("fiftyTwoWeekHigh")
        q = t.quarterly_income_stmt
        r["np"] = [[str(k.date()), round(v / 1e7, 1)] for k, v in q.loc["Net Income"].dropna().items()][:5] if "Net Income" in q.index else None
        y = t.income_stmt
        r["npy"] = [[str(k.date()), round(v / 1e7, 1)] for k, v in y.loc["Net Income"].dropna().items()][:4] if "Net Income" in y.index else None
    except Exception as e:
        r["err"] = str(e)[:100]
    out[s] = r
    time.sleep(1)
print("JSON" + json.dumps(out))
