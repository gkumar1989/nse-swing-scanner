# NSE Swing Scanner

Runs 10 swing rules on NSE stocks after each trading day and publishes the results as a web page.

## Set up

1. In this repository, open Settings, then Pages. Under "Build and deployment", set Source to "GitHub Actions".
2. Open Actions, choose "Daily scan", then "Run workflow".
3. When it finishes, the page address is shown on the run and in Settings, Pages.

After that it runs by itself Monday to Friday, at about 16:20 India time (14:50 Dubai time). Each run starts the next one, so it keeps going once GitHub has started it in the morning.

While NSE is open (09:15 to 15:30 India time) it also refreshes prices about every 15 minutes.
Before the open, on weekends and on holidays it shows the previous trading day's closing prices.

## Install on a phone

Open the page address. On Android Chrome choose the menu, then "Add to Home screen".
On iPhone Safari choose Share, then "Add to Home Screen".

## Run on a Windows computer instead

Install Python from python.org, unzip this folder and double-click `Start-Windows.bat`.
The app opens at http://localhost:7860 and updates only while that window is open.

## Change the rules

Edit the numbers at the top of `scanner.py`. Fundamental limits are at the top of `fundamentals.py`. Chart patterns, indicators and trade levels are in `ta.py`. The settings it can switch between are in `tracker.py`.
Then run the workflow again. The wording on the Rules tab is in `index.html`.

## Your record

`data/record.json` holds the history of picks and results. Do not delete it.
Trades you add in "My trades" stay in your own browser and are never uploaded.

## Data

Prices and market caps come from Yahoo Finance through the unofficial yfinance library.
They can be late, missing or wrong, so confirm on NSE or your broker before trading.
This is a calculation tool, not investment advice.

## Bollinger W-bottom scan

A second scan, separate from the 10 swing rules, for the Bollinger Band W-bottom strategy:

1. A daily candle closes below the lower Bollinger Band (20, 2): the first low of the W.
2. Within about a week, a second low near the first one closes back inside the band.
3. A green candle closes above the high of that inside candle: the confirmation.
4. Entry above the inside candle's high, stop-loss below its low or the lower band, target the middle band.
5. Supporting checks: RSI and MACD rising, close above the 9 EMA, volume, and the volume profile.

It checks NSE shares and BSE-only shares (market cap at least 500 crore) with Yahoo Finance data,
Monday to Friday at about 16:47 India time (15:17 Dubai time). To run it now: Actions, "Bollinger W scan", "Run workflow".

- Charts with the W lows, entry, stop-loss and target marked: `bbw.html` on the web page
  (the page address followed by `/bbw.html`).
- A plain table with TradingView, Screener.in and Yahoo links: `BB_W_RESULTS.md`.
- The same rules for your TradingView chart: `tradingview/bb_w_bottom.pine`. In TradingView open
  Pine Editor, paste it, and choose "Add to chart". It draws the entry, stop-loss and target lines and has alerts.
- Change the rules at the top of `bb_w_scan.py`.
