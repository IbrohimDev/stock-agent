# Stock Scanner Agent

Every day this agent checks the ~1,640 stocks in `watchlist.txt` (all liquid Nasdaq + NYSE stocks; rebuild with `python build_watchlist.py`) against the rules in your Notion
**Trading** notes and writes a report showing which stocks match.

| Step | Your rule (from Notion) |
|---|---|
| Halal filter | Debt/market cap ≤ 30%, cash/market cap ≤ 30%, no banks, insurance, alcohol, tobacco or gambling |
| Reversal | Daily: price breaks the downtrend line and EMA 20 · Hourly: 2+ HL, 2+ HH, breaks resistance or a gap |
| Breakout | 1-year uptrend · resistance touched 2+ times and broken · above-average volume · HL · above EMA 20 & 50 |
| Pullback | 4h: above EMA 20 & 50 · pullback downtrend broken + HL · old resistance now support · Fibonacci 38.2–61.8% |
| Risk | SL = price − 1.5×ATR (checked against 1.5–4%) · TP = price + 2.5/3×ATR · 2% rule · 25% rule |

The report has two lists: **Full matches** (every criterion met) and **Almost there**
(one criterion missing, worth watching). Each stock shows its stop loss, take profit and a
✓/✗ for every criterion, with a link to its TradingView chart.

## The 3 AI agents (Claude Code)

The scanner finds candidates automatically. The agents then analyze one stock in depth, like a
small team:

| Agent | What it does |
|---|---|
| 🕌 **halal-checker** | Business activity, non-halal income ≤ 5%, debt and cash ≤ 30%. It reads the reports and searches the web for missing data. |
| 📈 **technical-analyst** | Weekly, daily and hourly zones, trend lines, and your Reversal, Breakout and Pullback criteria one by one, plus earnings and news. |
| 🛡️ **risk-manager** | ATR stop and take profit, the 1.5–4% check, the 2% and 25% rules, and position size. |
| 🌍 **market-analyst** | Overall market: S&P 500 / Nasdaq / Russell trend, VIX, distribution days, breadth, sector strength, futures and today's economic news. Says 🟢 / 🟡 / 🔴 and what it means for your strategies. |

**How to use them:** install Claude Code, open a terminal in this folder, and run `claude`. Then type:

```
/analyze NVDA            → swing mode: halal, quick safety check, chart setup, risk
/analyze NVDA 2000       → the same, plus position size for $2,000
/analyze NVDA long       → long-term mode: adds the full fundamental report
/market                  → overall market: S&P 500, VIX, sectors, futures, today's news
check overall market     → the same, in your own words
is ASML halal?           → only the halal-checker
where is my stop for AMD → only the risk-manager
what matched today?      → reads today's scan report
```

The agents get their numbers from `analyze.py`, so the prices and indicators are exact rather than guessed.

## Fundamental agent

`fundamentals.py` and the **fundamental-analyst** agent apply your Notion "Fundamental analysis" rules,
with five improvements:

1. **Your rule + sector peers:** each metric is also compared with the median of its industry
   (from the data of all ~1,640 stocks), and the final rating is the average of the two.
2. **Weighted categories:** Growth 25 · Profitability 20 · Valuation 15 · Health 15 · Efficiency 15 ·
   Cash & shareholders 10.
3. **3-year growth** (CAGR) and its consistency.
4. **Added:** free cash flow margin and yield, and share dilution (marked "added by Claude").
5. **Two modes:** long-term (STRONG / MIXED / WEAK decides) and swing (PASS / AVOID filter only),
   plus a ⚠️ when earnings are within 14 days. Stocks you watch or hold also get a Telegram alert
   3 days before earnings.

`python fundamentals.py NVDA` shows it for any stock.

## Candlestick confirmation (Steve Nison)

`candles.py` detects Nison's patterns (Hammer, Engulfing, Harami, Piercing Line, Morning/Evening Star,
Three White Soldiers / Black Crows, Rising/Falling Three Methods, Shooting Star, Hanging Man, Dark Cloud
Cover and more). They are used **only as extra confirmation** of your Breakout / Pullback / Reversal setups:

- A bullish pattern counts only **at a key level** (support zone, old resistance, EMA 20/50).
- Confirmed setups are marked **🕯** in the report and on Telegram, with a Nison entry
  (**buy above the pattern high**) and invalidation (**below the pattern low**).
- On stocks you hold, a bearish pattern sends a **⚠️ warning**. Your stop and target still decide.

`python candles.py NVDA` shows the last 10 days of patterns for any stock.

## Indicators (your Notion page "Technical analysis")

`indicators.py` checks EMA 50/200, RSI, MACD (with divergence), Bollinger squeeze, OBV and CMF. Each one
votes support / against / neutral, and a match shows for example "Indicators: 4 of 6 support, against: MACD"
plus warnings such as "RSI 74, overbought". This is **extra confirmation only**: it never adds or removes a
match. `python indicators.py NVDA` shows all the numbers for any stock.

## Chart patterns (same Notion page)

`patterns.py` looks for Double / Triple Top and Bottom, Head and Shoulders (and Inverse), Ascending /
Descending Triangle and Rectangle on the daily chart. 📐 lines say if a pattern is forming or confirmed and at
which price. Also **extra confirmation only**, and approximate: always look at the chart.
`python patterns.py NVDA` shows them for any stock.

## 1. Install (one time)

You need Python 3.10 or newer.

```bash
cd stock-agent
pip install -r requirements.txt
```

## 2. Run it

```bash
python scanner.py --open                 # scan everything and open the report
python scanner.py --tickers NVDA AMD ASML --open   # quick test with a few stocks
```

The first full run takes about 10–15 minutes, because it reads the halal ratios of all
~1,640 companies. Those ratios are cached for 30 days, so later runs take about 3–5 minutes.
Reports are saved in `reports/` as `report_YYYY-MM-DD.html` and a `.csv` you can open in Excel.

## 3. Make it run by itself every day

US markets close at 02:00 Tashkent time, so a run at **08:00** uses the full previous day's data
and is ready long before the market opens (18:30–19:30 Tashkent time).

**Mac / Linux**: run `crontab -e` and add this line (use your own path):
```
0 8 * * 1-5 cd /Users/YOU/stock-agent && /usr/bin/python3 scanner.py >> scan.log 2>&1
```

**Windows**: open Task Scheduler → Create Basic Task → Daily, 08:00 →
Program: `python`, Arguments: `scanner.py`, Start in: your `stock-agent` folder.

## 4. Optional: get the summary on Telegram

1. In Telegram, message **@BotFather** → `/newbot` → copy the token.
2. Send any message to your new bot, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `"chat":{"id": ...}`.
3. Set two environment variables before running (or put them in the cron line):
   ```
   TELEGRAM_BOT_TOKEN=123:abc TELEGRAM_CHAT_ID=456789 python scanner.py
   ```

## Settings

All settings are at the top of `scanner.py`:
- `CAPITAL = None`: set it, for example to `2000`, once you have capital. The report then shows how many shares to buy under the 2% and 25% rules.
- `VOLUME_MULT`, `LEVEL_TOLERANCE`, `FIB_ZONE`: make the rules stricter or looser.
- `SCAN_UNKNOWN_HALAL`: set it to `False` to skip stocks with no fundamentals data.

To change the watchlist, edit `watchlist.txt` (one ticker per line).

## Limits

- Trend lines, zones, HL/HH and patterns are found by an algorithm. It's a good filter, but it isn't
  your eye, so always confirm on the chart before you act.
- The halal check covers the debt and cash ratios and the industry. You still need to check
  non-halal income (≤ 5%) and the business activity yourself, for example on Musaffa or Zoya.
- Some tickers on the list may have been delisted or merged. They appear under "No price data".
- Price data comes from Yahoo Finance (free) and can occasionally be delayed or missing.
- This scans **your own rules** and is not investment advice.
