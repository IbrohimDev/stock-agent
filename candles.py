"""
Japanese candlestick patterns (Steve Nison, "Japanese Candlestick Charting Techniques").

Used as EXTRA CONFIRMATION for the Breakout / Pullback / Reversal strategies — never as a signal
on its own. Nison's rule: a pattern matters only where it appears (at support / resistance, after
a move) and the next candles should confirm it. So:

  - confirmation(df): the latest BULLISH pattern that formed AT A KEY LEVEL (support zone, old
    resistance, EMA 20 / EMA 50) after a decline/pullback, with an entry trigger above the
    pattern's high and a stop below its low.
  - warnings(df):      BEARISH reversal patterns, used as exit warnings for stocks you hold.

    python candles.py NVDA     # show patterns of the last 10 days
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

LEVEL_TOL = 0.015            # pattern low within 1.5% of a level counts as "at the level"

BULLISH = ("Hammer", "Inverted Hammer", "Bullish Engulfing", "Bullish Harami", "Piercing Line",
           "Morning Star", "Three White Soldiers", "Rising Three Methods", "Bullish Marubozu",
           "Dragonfly Doji")
BEARISH = ("Hanging Man", "Shooting Star", "Bearish Engulfing", "Bearish Harami", "Dark Cloud Cover",
           "Evening Star", "Three Black Crows", "Three Inside Down", "Falling Three Methods")


def _arrays(df):
    return (df["Open"].to_numpy(float), df["High"].to_numpy(float),
            df["Low"].to_numpy(float), df["Close"].to_numpy(float))


def find_patterns(df: pd.DataFrame, last: int = 3) -> list[dict]:
    """Patterns whose final candle is one of the last `last` bars."""
    o, h, l, c = _arrays(df)
    n = len(c)
    if n < 25:
        return []
    body = np.abs(c - o)
    rng = np.maximum(h - l, 1e-9)
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    bull = c > o
    bear = c < o
    avg = pd.Series(body).rolling(20, min_periods=10).mean().to_numpy()

    def trend_before(i, k=5):          # +1 up, -1 down, 0 flat: close move over k bars before i
        j = i - k
        if j < 0:
            return 0
        ch = (c[i - 1] - c[j]) / c[j]
        return 1 if ch > 0.02 else -1 if ch < -0.02 else 0

    def big(i):
        return body[i] > avg[i - 1] * 1.0 if not np.isnan(avg[i - 1]) else False

    def small(i):
        return body[i] < avg[i - 1] * 0.5 if not np.isnan(avg[i - 1]) else False

    out = []

    def add(name, i, start):
        out.append({"pattern": name, "kind": "bullish" if name in BULLISH else "bearish",
                    "bar": i, "date": str(df.index[i].date()),
                    "high": float(h[start:i + 1].max()), "low": float(l[start:i + 1].min())})

    for i in range(max(n - last, 22), n):
        t = trend_before(i - 0) if i >= 6 else 0
        # ── one-candle patterns
        hammer_shape = lower[i] >= 2 * body[i] and upper[i] <= max(body[i] * 0.5, rng[i] * 0.1) and body[i] > 0
        inv_shape = upper[i] >= 2 * body[i] and lower[i] <= max(body[i] * 0.5, rng[i] * 0.1) and body[i] > 0
        if hammer_shape and t < 0:
            add("Hammer", i, i)
        if hammer_shape and t > 0:
            add("Hanging Man", i, i)
        if inv_shape and t < 0:
            add("Inverted Hammer", i, i)
        if inv_shape and t > 0:
            add("Shooting Star", i, i)
        if body[i] <= rng[i] * 0.1 and lower[i] >= rng[i] * 0.6 and t < 0:
            add("Dragonfly Doji", i, i)
        if bull[i] and body[i] >= rng[i] * 0.9 and not np.isnan(avg[i - 1]) and body[i] > 1.5 * avg[i - 1]:
            add("Bullish Marubozu", i, i)
        # ── two-candle patterns
        p = i - 1
        if bear[p] and bull[i] and o[i] <= c[p] and c[i] >= o[p] and body[i] > body[p] and t <= 0:
            add("Bullish Engulfing", i, p)
        if bull[p] and bear[i] and o[i] >= c[p] and c[i] <= o[p] and body[i] > body[p] and t >= 0:
            add("Bearish Engulfing", i, p)
        if bear[p] and big(p) and bull[i] and o[i] > c[p] and c[i] < o[p] and body[i] < body[p] * 0.5 and t <= 0:
            add("Bullish Harami", i, p)
        if bull[p] and big(p) and bear[i] and o[i] < c[p] and c[i] > o[p] and body[i] < body[p] * 0.5 and t >= 0:
            add("Bearish Harami", i, p)
        mid_p = (o[p] + c[p]) / 2
        if bear[p] and big(p) and bull[i] and o[i] < c[p] and mid_p < c[i] < o[p] and t <= 0:
            add("Piercing Line", i, p)
        if bull[p] and big(p) and bear[i] and o[i] > c[p] and o[p] < c[i] < mid_p and t >= 0:
            add("Dark Cloud Cover", i, p)
        # ── three-candle patterns
        a, b = i - 2, i - 1
        if bear[a] and big(a) and small(b) and bull[i] and c[i] > (o[a] + c[a]) / 2 and trend_before(a) <= 0:
            add("Morning Star", i, a)
        if bull[a] and big(a) and small(b) and bear[i] and c[i] < (o[a] + c[a]) / 2 and trend_before(a) >= 0:
            add("Evening Star", i, a)
        if all(bull[k] for k in (a, b, i)) and c[a] < c[b] < c[i] and o[a] < o[b] <= c[a] and o[b] < o[i] <= c[b] \
                and all(upper[k] <= body[k] * 0.3 for k in (a, b, i)):
            add("Three White Soldiers", i, a)
        if all(bear[k] for k in (a, b, i)) and c[a] > c[b] > c[i] and c[a] <= o[b] < o[a] and c[b] <= o[i] < o[b] \
                and all(lower[k] <= body[k] * 0.3 for k in (a, b, i)):
            add("Three Black Crows", i, a)
        if bull[a] and big(a) and bear[b] and o[b] < c[a] and c[b] > o[a] and body[b] < body[a] * 0.5 \
                and bear[i] and c[i] < o[a]:
            add("Three Inside Down", i, a)
        # ── five-candle continuation patterns
        f = i - 4
        if f >= 0:
            inside = range(f + 1, i)
            if bull[f] and big(f) and all(h[k] <= h[f] and l[k] >= l[f] and small(k) for k in inside) \
                    and bull[i] and c[i] > c[f]:
                add("Rising Three Methods", i, f)
            if bear[f] and big(f) and all(h[k] <= h[f] and l[k] >= l[f] and small(k) for k in inside) \
                    and bear[i] and c[i] < c[f]:
                add("Falling Three Methods", i, f)
    return out


def key_levels(df: pd.DataFrame) -> list[tuple[str, float]]:
    """Support/resistance zones (swing points of ~6 months) plus EMA 20 / EMA 50."""
    import scanner as s                     # reuse the scanner's swing-point and zone logic
    d = df.iloc[-130:]
    highs, lows = s.swing_points(d, k=3)
    levels = [("zone", lv["price"]) for lv in s.cluster_levels(highs + lows, s.LEVEL_TOLERANCE)]
    c = df["Close"]
    levels += [("EMA 20", float(s.ema(c, 20).iloc[-1])), ("EMA 50", float(s.ema(c, 50).iloc[-1]))]
    return levels


def _at_level(low: float, high: float, levels) -> tuple[str, float] | None:
    best = None
    for name, lv in levels:
        if low * (1 - LEVEL_TOL) <= lv <= high * (1 + LEVEL_TOL) or abs(low / lv - 1) <= LEVEL_TOL:
            d = abs(low / lv - 1)
            if best is None or d < best[0]:
                best = (d, name, lv)
    return (best[1], best[2]) if best else None


def confirmation(df: pd.DataFrame, last: int = 3) -> dict | None:
    """Latest bullish pattern AT a key level, with Nison-style entry trigger and stop."""
    pats = [p for p in find_patterns(df, last) if p["kind"] == "bullish"]
    if not pats:
        return None
    levels = key_levels(df)
    for p in sorted(pats, key=lambda x: -x["bar"]):
        lvl = _at_level(p["low"], p["high"], levels)
        if lvl:
            name, price = lvl
            where = "support zone" if name == "zone" else name
            return {**p, "level": f"{where} ${price:.2f}", "level_price": round(price, 2),
                    "entry_trigger": round(p["high"] * 1.001, 2),     # buy only above the pattern high
                    "pattern_stop": round(p["low"] * 0.998, 2),       # invalid below the pattern low
                    "text": f"{p['pattern']} at {where} ${price:.2f} ({p['date']})"}
    return None


def warnings(df: pd.DataFrame, last: int = 1) -> list[dict]:
    """Bearish reversal patterns on the latest bar(s) — exit warnings for positions you hold."""
    return [p for p in find_patterns(df, last) if p["kind"] == "bearish"]


if __name__ == "__main__":
    import json
    import scanner as s
    t = (sys.argv[1] if len(sys.argv) > 1 else "SPY").upper()
    df = s.download([t], "1y", "1d").get(t)
    if df is None:
        sys.exit(f"no data for {t}")
    print(json.dumps({"patterns_last_10_days": find_patterns(df, 10),
                      "bullish_confirmation_at_level": confirmation(df, 3),
                      "bearish_warnings_today": warnings(df, 1)}, indent=1))
