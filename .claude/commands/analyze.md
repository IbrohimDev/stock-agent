---
description: Full analysis of a stock with all 4 agents (halal → fundamental → technical → risk)
argument-hint: TICKER [capital]
---

Analyze the stock **$ARGUMENTS** with the four agents, in this order:

1. Use the **halal-checker** agent. If the result is **NOT HALAL ❌**, stop here: show its result
   and say the stock is excluded. If it is **DOUBTFUL ⚠️**, continue, but keep the warning visible.
2. Use the **fundamental-analyst** agent. Collect its score (out of 100), verdict, and whether the
   price is cheap, fair or expensive for the company's growth.
3. Use the **technical-analyst** agent. Collect its setup verdict, candle confirmation, entry zone and
   invalidation level.
4. Use the **risk-manager** agent. Give it the entry zone and invalidation level from step 3, plus
   the capital if the user gave one after the ticker.

Steps 2 and 3 don't depend on each other, so you may run them at the same time.

Then write one final summary:

| | Result |
|---|---|
| Halal | ✅ / ⚠️ / ❌ + key ratio |
| Fundamentals | score/100 + STRONG / MIXED / WEAK + cheap / fair / expensive |
| Setup | ✅ / 👀 / ❌ + strategy (x/y criteria) + 🕯 candle confirmation |
| Entry / Stop / Target | numbers |
| Fits risk rules | ✅ / ❌ |

**Overall**: one or two sentences, either "meets all your rules", "wait for …", or "doesn't meet
your rules because …". A strong company with a weak setup means *wait for the setup*; a good setup
on a weak company is a *short swing trade at most*. This is your own rules applied, not investment
advice. Answer in the language the user writes in.
