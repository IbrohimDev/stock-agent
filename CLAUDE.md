# Stock agents project

This folder is the user's halal stock-analysis workspace. All rules come from their Notion
"Trading" notes.

- `scanner.py`: daily scan of all 548 stocks in `watchlist.txt`. It writes `reports/report_DATE.html`.
- `analyze.py TICKER [halal|technical|risk|all]`: exact numbers for one stock as JSON.
  Always use it for prices and indicators; never guess numbers.
- Agents in `.claude/agents/`:
  - **halal-checker**: Shariah filter (AAOIFI 30% ratios, 5% non-halal income, business activity)
  - **technical-analyst**: the user's Reversal, Breakout and Pullback strategies
  - **risk-manager**: ATR stop loss and take profit, the 2% and 25% rules
- `/analyze TICKER [capital]` runs all three in order and gives one summary.

When the user asks about the daily scan's results ("what matched today?"), read the newest report
in `reports/` and offer to run `/analyze` on the full matches.

- `ibkr.py`: **read-only** Interactive Brokers connection (IB Gateway on port 4002, paper by default).
  When it's running, `analyze.py` uses IBKR prices plus the real capital and positions;
  `python analyze.py portfolio` checks the 25% / cash / correlation rules. Setup: `IBKR-SETUP.md`.
  Never add order-placing code to this project.

The user's market is US stocks. The user has no trading capital yet (`CAPITAL = None` in
`scanner.py`); with IB Gateway running, the paper account's value is used instead. Never place trades, and never recommend margin, short selling, options or day
trading, which are not halal per the user's rules.
