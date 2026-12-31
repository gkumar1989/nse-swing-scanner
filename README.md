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

## Tested swing

The default list. It is the technical version that did best on 9 years of prices (see `bt2.py` on the `research` branch), and its rules are in `tested.py`. Fundamentals can be added as a second filter in the app.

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

## Swing Picks app (`/picks/`)

A separate app with three tabs: Daily, 1 week and 2 weeks. It shows only shares that pass rules 1 to 9, rank in the top quarter by past-year rise, and have just dipped (2-day RSI below 15). Buy at the next open. The stop loss trails 4 ATR (2 weeks) or 3.5 ATR (1 week) below the highest close and never moves down. There is no fixed target: the plan sells at the close of day 10 or day 5. Daily trading is not offered because every daily version tested lost money after costs. Code: `picks.py`, page: `picks/index.html`.
