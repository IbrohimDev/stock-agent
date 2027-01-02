# Stock agents project

This folder is the user's halal stock-analysis workspace. All rules come from their Notion
"Trading" notes.

- `scanner.py`: daily scan of all ~1,640 stocks in `watchlist.txt` (every liquid Nasdaq + NYSE common stock: price ≥ $10, 50-day avg dollar volume ≥ $20M, plus the original 548, minus businesses that fail halal: banks, insurers, etc.). Rebuild it with `python build_watchlist.py`. It writes `reports/report_DATE.html`.
- `analyze.py TICKER [halal|fundamental|swing|technical|risk|all]`: exact numbers for one stock as JSON.
  Always use it for prices and indicators; never guess numbers.
- `fundamentals.py`: the user's fundamental rules (Notion → Fundamental analysis), improved: each
  metric is rated by the fixed rule AND against industry peers (medians from the cached data of all the watchlist
  stocks), weighted categories, 3-year growth, plus FCF and dilution (added by Claude, label them
  so). Two modes: long-term (score decides) and swing (PASS/AVOID filter only), plus an earnings
  warning. `python analyze.py TICKER fundamental`. Don't change the user's Notion notes unless asked.
- Agents in `.claude/agents/`:
  - **halal-checker**: Shariah filter (AAOIFI 30% ratios, 5% non-halal income, business activity).
    Its revenue check only sees interest income, so a pass is a ratio-screen pass: the user confirms
    in their halal app (Hyssa), which wins. Stocks the app rejects go in `halal_overrides.txt`
    (always "fail" in the scan and `analyze.py`). When the user says "X isn't halal", add it there.
  - **fundamental-analyst**: the user's fundamental rules, score /100, cheap / fair / expensive
  - **technical-analyst**: the user's Reversal, Breakout and Pullback strategies
  - **risk-manager**: ATR stop loss and take profit, the 2% and 25% rules
  - **market-analyst**: overall market (S&P 500, VIX, distribution days, breadth, sectors, futures,
    economic calendar). `python market.py` gives the numbers. When the user says "check overall
    market" or similar, use this agent (or `/market`).
- `/analyze TICKER [swing|long] [capital]`: **swing** (default) = halal → quick check (`analyze.py TICKER swing`:
  PASS/AVOID, red flags, earnings date; no fundamental agent) → technical → risk. **long** = halal →
  full fundamental-analyst → technical → risk. One summary at the end.

- `/market`: the market-analyst agent. The daily scan also puts a market status line at the top of
  the report and Telegram, and adds a ⚠️ to matches when the market is weak (🔴) or to breakouts when
  it is under pressure (🟡).

When the user asks about the daily scan's results ("what matched today?"), read the newest report
in `reports/` and offer to run `/analyze` on the full matches.

- `watchlist.py`: the **Trade Watchlist** in `trades.csv` (readable table: `TRADES.md`). The daily
  workflow adds full matches (entry, stop, target), checks prices and sends Telegram alerts:
  Watching → Entry hit → Bought → "SELL: target" / "SELL: stop" → Closed, or Cancelled.
  The user reports trades in chat; update the file with the matching command, then commit and push:
  - "I bought NVDA at 182 (5 shares)" → `python watchlist.py bought NVDA 182 5`
  - "I sold NVDA at 195" → `python watchlist.py close NVDA 195`
  - "watch AMD at 150" → `python watchlist.py add AMD 150`; "stop watching AMD" → `python watchlist.py cancel AMD`
  - "what am I holding / watching?" → `python watchlist.py show`
  - Breakout plans: put "close above" in the row's strategy (e.g. "Breakout (close above)"); the entry then
    triggers on a daily close above the level, and dips inside the base don't cancel it.
  Run `git pull --rebase` first, because the daily bot also commits to these files.
- `candles.py`: Steve Nison candlestick patterns, used **only as extra confirmation** at key levels.
  The scan marks confirmed setups with 🕯 and gives a Nison entry (above the pattern high) and stop
  (below the pattern low); bearish patterns on held stocks send ⚠️ warnings. `python candles.py NVDA`
  shows recent patterns.
- `indicators.py`: RSI, MACD (+ divergence), Bollinger squeeze, OBV, CMF and the EMA 50/200 cross from the
  user's Notion page "Technical analysis", used **only as extra confirmation** ("4 of 6 support" + warnings) in
  `/analyze`, the report and Telegram. They never add, remove or reorder a match. `python indicators.py NVDA`.
- `patterns.py`: Double/Triple Top and Bottom, Head and Shoulders (and Inverse), Ascending/Descending Triangle,
  Rectangle from the same Notion page, also **extra confirmation only** (📐 lines). Not detected yet: wedges,
  channels, symmetrical triangles. `python patterns.py NVDA`.
- `ibkr.py`: **read-only** Interactive Brokers connection (IB Gateway on port 4002, paper by default).
  When it's running, `analyze.py` uses IBKR prices plus the real capital and positions;
  `python analyze.py portfolio` checks the 25% / cash / correlation rules. Setup: `IBKR-SETUP.md`.
  Never add order-placing code to this project.

The user's market is US stocks. The user has no trading capital yet (`CAPITAL = None` in
`scanner.py`); with IB Gateway running, the paper account's value is used instead. Never place trades yourself (only record what the user says they did), and never recommend margin, short selling, options or day
trading, which are not halal per the user's rules.
