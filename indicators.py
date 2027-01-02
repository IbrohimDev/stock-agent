"""
Indicators from the user's Notion page "Technical analysis", used as EXTRA CONFIRMATION only.
They never add or remove a stock: the Reversal / Breakout / Pullback rules decide the setup.

Each of the 6 votes "support", "against" or "neutral" for a BUY setup, on finished daily bars:
  1. EMA 50/200   50 above 200 = support, below = against. A fresh cross is reported.
  2. RSI 14       > 70 overbought = against (warning); just back above 30 = support; 50-70 = support *
  3. MACD 12/26/9 MACD line above its signal line = support, below = against. Fresh crosses reported.
  4. Bollinger 20/2  squeeze, then a close above the upper band = support, below the lower = against.
  5. OBV          above its own 20-day average = support, below = against *
  6. CMF 20       above 0 = support (buying volume), below 0 = against.
Plus divergence: price makes a higher high while MACD makes a lower high = warning
(and the mirror image at lows = a good sign *).
  * the exact threshold isn't in the user's notes; it was added by Claude.

    python indicators.py NVDA
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

CROSS_RECENT_EMA = 10        # bars: an EMA 50/200 cross counts as "fresh"
CROSS_RECENT_MACD = 5
SQUEEZE_WINDOW = 126         # 6 months: a squeeze = band width in the lowest 20% of this window
SQUEEZE_PCT = 0.20
SQUEEZE_RECENT = 10          # the squeeze must be within the last 10 bars before the band break
DIVERGENCE_WINDOW = 90       # both swing points inside the last 90 bars
DIVERGENCE_RECENT = 15       # and the second one at most 15 bars ago


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    """Wilder's RSI (same smoothing as TradingView)."""
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 * up / (up + dn)


def macd(close: pd.Series):
    line = ema(close, 12) - ema(close, 26)
    return line, ema(line, 9)


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0):
    mid = close.rolling(n).mean()
    sd = close.rolling(n).std(ddof=0)
    return mid - k * sd, mid, mid + k * sd


def obv(df: pd.DataFrame) -> pd.Series:
    return (np.sign(df["Close"].diff()).fillna(0) * df["Volume"]).cumsum()


def cmf(df: pd.DataFrame, n: int = 20) -> pd.Series:
    rng = (df["High"] - df["Low"]).replace(0, np.nan)
    mult = (((df["Close"] - df["Low"]) - (df["High"] - df["Close"])) / rng).fillna(0)
    return (mult * df["Volume"]).rolling(n).sum() / df["Volume"].rolling(n).sum()


def last_cross(a: pd.Series, b: pd.Series, within: int):
    """(+1 up / -1 down, bars ago) of the latest cross of a over b in the last `within` bars."""
    above = (a > b).to_numpy()
    n = len(above)
    for i in range(n - 1, max(n - 1 - within, 0), -1):
        if above[i] != above[i - 1]:
            return (1 if above[i] else -1), n - 1 - i
    return None


def divergence(df: pd.DataFrame, line: pd.Series):
    """Bearish: price higher high + MACD lower high. Bullish: price lower low + MACD higher low."""
    import scanner as s                      # the scanner's swing points
    highs, lows = s.swing_points(df, k=5)
    n, m = len(df), line.to_numpy()

    def near(i, fn):                         # MACD's own extreme around that swing point
        return fn(m[max(0, i - 3):i + 4])

    out = []
    for pts, fn, sign, name in ((highs, np.max, 1, "bearish"), (lows, np.min, -1, "bullish")):
        pts = [p for p in pts if p[0] >= n - DIVERGENCE_WINDOW]
        if len(pts) < 2 or pts[-1][0] < n - 1 - DIVERGENCE_RECENT:
            continue
        (i1, v1), (i2, v2) = pts[-2], pts[-1]
        m1, m2 = near(i1, fn), near(i2, fn)
        if sign * (v2 / v1 - 1) > 0.005 and sign * (m2 - m1) < 0 and sign * m1 > 0:
            out.append({"kind": name, "from": str(df.index[i1].date()), "to": str(df.index[i2].date())})
    return out


def analyze(df: pd.DataFrame) -> dict | None:
    df = df.dropna(subset=["Close"])
    if len(df) < 60:
        return None
    c = df["Close"]
    price = float(c.iloc[-1])
    votes, warns, good = [], [], []

    def vote(name, v, value, text):
        votes.append({"name": name, "vote": v, "value": value, "text": text})

    # 1. EMA 50/200
    if len(c) >= 210:
        e50, e200 = ema(c, 50), ema(c, 200)
        up = e50.iloc[-1] > e200.iloc[-1]
        x = last_cross(e50, e200, CROSS_RECENT_EMA)
        text = f"EMA 50 {'above' if up else 'below'} EMA 200"
        if x:
            text += f", crossed {'up' if x[0] > 0 else 'down'} {x[1]} bar(s) ago"
            (good if x[0] > 0 else warns).append(
                "EMA 50 crossed above EMA 200" if x[0] > 0 else "EMA 50 crossed below EMA 200 (sell signal)")
        vote("EMA 50/200", "support" if up else "against",
             {"ema50": round(float(e50.iloc[-1]), 2), "ema200": round(float(e200.iloc[-1]), 2)}, text)

    # 2. RSI
    r = rsi(c)
    rv = float(r.iloc[-1])
    if rv > 70:
        vote("RSI", "against", round(rv, 1), "overbought (> 70)")
        warns.append(f"RSI {rv:.0f}, overbought")
    elif rv < 30:
        vote("RSI", "neutral", round(rv, 1), "oversold (< 30): wait until it turns back above 30")
    elif r.iloc[-10:].min() < 30:
        vote("RSI", "support", round(rv, 1), "back above 30 after oversold")
    elif rv >= 50:
        vote("RSI", "support", round(rv, 1), "50-70: buyers stronger, not overbought")
    else:
        vote("RSI", "neutral", round(rv, 1), "30-50: no signal")

    # 3. MACD
    line, sig = macd(c)
    up = line.iloc[-1] > sig.iloc[-1]
    x = last_cross(line, sig, CROSS_RECENT_MACD)
    text = f"MACD line {'above' if up else 'below'} signal line"
    if x:
        text += f", crossed {'up (buy signal)' if x[0] > 0 else 'down (sell signal)'} {x[1]} bar(s) ago"
    vote("MACD", "support" if up else "against",
         {"macd": round(float(line.iloc[-1]), 3), "signal": round(float(sig.iloc[-1]), 3)}, text)
    div = divergence(df, line)
    for d in div:
        if d["kind"] == "bearish":
            warns.append("MACD divergence: price made a higher high, MACD a lower one")
        else:
            good.append("bullish MACD divergence: price made a lower low, MACD a higher one")

    # 4. Bollinger
    lo, mid, hi = bollinger(c)
    width = (hi - lo) / mid
    w = width.iloc[-SQUEEZE_WINDOW:]
    limit = w.quantile(SQUEEZE_PCT)
    now_sq = bool(width.iloc[-1] <= limit)
    recent_sq = bool((width.iloc[-SQUEEZE_RECENT - 1:-1] <= limit).any())
    val = {"lower": round(float(lo.iloc[-1]), 2), "middle": round(float(mid.iloc[-1]), 2),
           "upper": round(float(hi.iloc[-1]), 2), "squeeze_now": now_sq}
    if price > hi.iloc[-1]:
        if recent_sq:
            vote("Bollinger", "support", val, "closed above the upper band after a squeeze (buy signal)")
        else:
            vote("Bollinger", "neutral", val, "above the upper band without a squeeze: overbought")
            warns.append("price above the upper Bollinger band (overbought)")
    elif price < lo.iloc[-1]:
        if recent_sq:
            vote("Bollinger", "against", val, "closed below the lower band after a squeeze (sell signal)")
        else:
            vote("Bollinger", "neutral", val, "below the lower band: oversold")
    else:
        vote("Bollinger", "neutral", val,
             "squeeze now: a big move may be near, wait for a close outside the bands" if now_sq
             else "inside the bands, no signal")

    # 5. OBV / 6. CMF: need real volume
    if df["Volume"].iloc[-60:].sum() > 0:
        o = obv(df)
        up = o.iloc[-1] > o.rolling(20).mean().iloc[-1]
        vote("OBV", "support" if up else "against", None,
             f"volume line {'above' if up else 'below'} its 20-day average")
        cv = float(cmf(df).iloc[-1])
        if not np.isnan(cv):
            vote("CMF", "support" if cv > 0 else "against", round(cv, 3),
                 "above 0: buying volume" if cv > 0 else "below 0: selling volume")

    n_sup = sum(v["vote"] == "support" for v in votes)
    n_ag = sum(v["vote"] == "against" for v in votes)
    return {"support": n_sup, "against": n_ag, "total": len(votes), "votes": votes,
            "warnings": warns, "good_signs": good,
            "against_names": [v["name"] for v in votes if v["vote"] == "against"]}


def short(res: dict | None) -> str:
    """One line for the report and Telegram."""
    if not res:
        return ""
    t = f"Indicators: {res['support']} of {res['total']} support"
    if res["against_names"]:
        t += f", against: {', '.join(res['against_names'])}"
    return t


if __name__ == "__main__":
    import json
    import scanner
    tk = (sys.argv[1] if len(sys.argv) > 1 else "NVDA").upper()
    data = scanner.download([tk], "2y", "1d").get(tk)
    print(json.dumps(analyze(data), indent=1, ensure_ascii=False) if data is not None else f"no data for {tk}")
