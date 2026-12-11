---
description: Analyze a stock. Swing mode (default) = halal → quick check → technical → risk. Long mode = full fundamentals.
argument-hint: TICKER [swing|long] [capital]
---

Analyze the stock in **$ARGUMENTS**. The arguments are a ticker, then optionally a mode
(`swing` or `long`) and a capital amount, in any order. **If no mode is given, use swing mode.**

## Swing mode (default): for Breakout / Pullback / Reversal trades

For a trade of days or weeks the chart decides; fundamentals are only a quick safety filter.
Do **not** run the fundamental-analyst agent and don't show P/E, margins, peers or growth tables.

1. Use the **halal-checker** agent. If **NOT HALAL ❌**, stop and say the stock is excluded.
   If **DOUBTFUL ⚠️**, continue but keep the warning visible.
2. Run `python analyze.py TICKER swing` yourself (no agent). It returns `swing_filter`
   (PASS / AVOID), `red_flags` (losing money, heavy debt, can't cover interest, short of cash,
   shrinking revenue) and the earnings date. If AVOID, say why in one line and stop.
3. Use the **technical-analyst** agent: setup verdict, candle confirmation, entry zone, invalidation.
   (Steps 2 and 3 may run at the same time.)
4. Use the **risk-manager** agent with the entry zone and invalidation from step 3, plus the capital
   if given.

Summary:

| | Result |
|---|---|
| Halal | ✅ / ⚠️ / ❌ |
| Quick check | PASS ✅ / AVOID ❌ (+ red flags, if any) |
| Earnings | next date · ⚠️ if within 14 days |
| Setup | ✅ / 👀 / ❌ + strategy (x/y criteria) + 🕯 candle confirmation |
| Entry / Stop / Target | numbers |
| Fits risk rules | ✅ / ❌ |

**Overall**: one or two sentences: "meets all your rules", "wait for …", or "doesn't meet your rules
because …". Earnings within 14 days means wait until after the report. End with one line:
"For the full fundamental report: `/analyze TICKER long`."

## Long mode (`long`): for the 4–5 year portfolio

Here the fundamentals decide and the chart only times the entry.

1. **halal-checker**, as above.
2. **fundamental-analyst** agent (long-term mode): score /100, STRONG / MIXED / WEAK, the six
   category table, cheap / fair / expensive vs peers, moat / management / risk, earnings date.
3. **technical-analyst** (2 and 3 may run at the same time).
4. **risk-manager**, as above.

Summary table: Halal · Fundamentals (score, STRONG / MIXED / WEAK, cheap / fair / expensive vs
peers) · Earnings · Setup · Entry / Stop / Target · Fits risk rules, then a one- or two-sentence
**Overall**.

Both modes: this is the user's own rules applied, not investment advice. Answer in the language the
user writes in.
