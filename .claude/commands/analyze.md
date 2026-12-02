---
description: Full analysis of a stock with all 3 agents (halal → technical → risk)
argument-hint: TICKER [capital]
---

Analyze the stock **$ARGUMENTS** with the three agents, in this order:

1. Use the **halal-checker** agent. If the result is **NOT HALAL ❌**, stop here: show its result
   and say the stock is excluded. If it is **DOUBTFUL ⚠️**, continue, but keep the warning visible.
2. Use the **technical-analyst** agent. Collect its setup verdict, entry zone and invalidation level.
3. Use the **risk-manager** agent. Give it the entry zone and invalidation level from step 2, plus
   the capital if the user gave one after the ticker.

Then write one final summary:

| | Result |
|---|---|
| Halal | ✅ / ⚠️ / ❌ + key ratio |
| Setup | ✅ / 👀 / ❌ + strategy (x/y criteria) |
| Entry / Stop / Target | numbers |
| Fits risk rules | ✅ / ❌ |

**Overall**: one or two sentences, either "meets all your rules", "wait for …", or "doesn't meet
your rules because …". This is your own rules applied, not investment advice. Answer in the
language the user writes in.
