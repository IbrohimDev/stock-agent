#!/usr/bin/env python3
"""
Stock Scanner Agent
===================
Every run, scans your watchlist of US stocks against YOUR rules (from your Notion notes):

  1. Halal filter        - debt / market cap <= 30%, cash / market cap <= 30%,
                           no banks / insurance / alcohol / tobacco / gambling
  2. Reversal strategy   - daily downtrend line + EMA20 break, hourly HL/HH, resistance or gap break
  3. Breakout strategy   - 1-year uptrend, resistance touched 2+ times then broken,
                           above-average volume, higher low, price above EMA20 & EMA50
  4. Pullback strategy   - 4h above EMA20 & EMA50, pullback downtrend broken + HL,
                           old resistance held as support, pullback in Fibonacci 38.2-61.8% zone
  5. Risk management     - Stop loss = price - 1.5*ATR (should be 1.5-4%), take profit = price + 2.5/3*ATR,
                           position size by the 2% rule and the 25% rule (if CAPITAL is set)

Writes reports/report_YYYY-MM-DD.html (+ .csv). Optional Telegram summary.

Usage:
    pip install -r requirements.txt
    python scanner.py                      # scan watchlist.txt
    python scanner.py --open               # ...and open the report in the browser
    python scanner.py --tickers NVDA AMD   # scan only some tickers

This is a rule-based scan of your own criteria, not investment advice.
Always check the chart yourself before trading.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import math
import os
import sys
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

# ─────────────────────────────── SETTINGS (edit these) ───────────────────────────────

WATCHLIST_FILE = "watchlist.txt"
REPORT_DIR = "reports"

CAPITAL = None                # e.g. 2000  -> adds position size. None = no capital yet.
RISK_PER_TRADE = 0.02         # "Закон 2%"
MAX_POSITION = 0.25           # "Закон 25%"

ATR_PERIOD = 14
SL_ATR_MULT = 1.5
TP_ATR_MULTS = (2.5, 3.0)
SL_PCT_RANGE = (1.5, 4.0)     # stop loss should be 1.5-4% for swing trading

HALAL_MAX_DEBT_RATIO = 0.30   # AAOIFI: total debt / market cap
HALAL_MAX_CASH_RATIO = 0.30   # interest-bearing assets / market cap
HALAL_BLOCKED_INDUSTRIES = (
    "bank", "insurance", "credit services", "mortgage", "capital markets",
    "asset management", "tobacco", "brewers", "winer", "distiller",
    "gambling", "casino",
)
HALAL_CACHE_FILE = "halal_cache.json"
HALAL_CACHE_DAYS = 30         # fundamentals change quarterly; refresh monthly
HALAL_OVERRIDES_FILE = "halal_overrides.txt"   # tickers the user's halal app rejects: always "fail"
HALAL_FETCH_THREADS = 4       # more parallel requests get throttled by Yahoo (empty answers)
SCAN_UNKNOWN_HALAL = True     # scan stocks whose halal data is missing (marked "check")

VOLUME_MULT = 1.0             # breakout volume must be > average * this
LEVEL_TOLERANCE = 0.015       # 1.5%: how close prices must be to count as the same zone
FIB_ZONE = (0.382, 0.618)
FIB_TOLERANCE = 0.03
BREAK_MARGIN = 0.005          # a trend line / level counts as broken only on a close 0.5%+ beyond it
TOUCH_PULLBACK = 0.02         # two touches of a zone count separately only if price moved 2%+ away between them
RESISTANCE_LOOKBACK = 252     # breakout: look for tested resistance over 1 year of daily bars

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# ─────────────────────────────── indicators & helpers ───────────────────────────────


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def atr(df: pd.DataFrame, n: int = ATR_PERIOD) -> pd.Series:
    prev = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"],
                    (df["High"] - prev).abs(),
                    (df["Low"] - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def swing_points(df: pd.DataFrame, k: int):
    """Pivot highs/lows: a bar whose high (low) is the extreme of the k bars on each side."""
    h, l = df["High"].to_numpy(), df["Low"].to_numpy()
    highs, lows = [], []
    for i in range(k, len(df) - k):
        if h[i] == h[i - k:i + k + 1].max():
            if highs and i - highs[-1][0] <= k:      # same peak (flat top): keep one pivot
                if h[i] > highs[-1][1]:
                    highs[-1] = (i, float(h[i]))
            else:
                highs.append((i, float(h[i])))
        if l[i] == l[i - k:i + k + 1].min():
            if lows and i - lows[-1][0] <= k:
                if l[i] < lows[-1][1]:
                    lows[-1] = (i, float(l[i]))
            else:
                lows.append((i, float(l[i])))
    return highs, lows


def rising_steps(points) -> int:
    """How many times in a row (counting back from the latest) each pivot is above the previous one."""
    c = 0
    for j in range(len(points) - 1, 0, -1):
        if points[j][1] > points[j - 1][1]:
            c += 1
        else:
            break
    return c


def downtrend_break(df: pd.DataFrame, k: int, window: int, lookback: int):
    """
    Downtrend line = from the highest swing high in `window` through a LATER LOWER swing high
    (2 touches), drawn only through highs made before the line was broken, and only if no close
    went clearly above it between the two touches. A break = a close BREAK_MARGIN (0.5%) above the
    line. Returns (ok, detail): ok if it broke within `lookback` bars and price is still above it.
    """
    close = df["Close"].to_numpy()
    n = len(close)
    highs, _ = swing_points(df, k)
    highs = [p for p in highs if p[0] >= n - window]
    if len(highs) < 2:
        return False, "no downtrend line found"
    i1, v1 = max(highs, key=lambda p: p[1])

    def line_of(i2, v2):
        sl = (v2 - v1) / (i2 - i1)
        return lambda i: v1 + sl * (i - i1)  # noqa: E731

    def first_break(line, start):
        return next((b for b in range(start, n) if close[b] > line(b) * (1 + BREAK_MARGIN)), None)

    best = None                                   # (i2, v2, line, break_bar)
    for i2, v2 in highs:
        if i2 <= i1 or v2 >= v1:
            continue
        if best is not None and best[3] is not None and best[3] < i2:
            break                                 # later highs came after the break: not part of the downtrend
        line = line_of(i2, v2)
        if any(close[b] > line(b) * (1 + BREAK_MARGIN) for b in range(i1 + 1, i2)):
            continue                              # price was above this line before its 2nd touch
        best = (i2, v2, line, first_break(line, i2 + 1))
    if best is None:
        return False, "no downtrend line found"
    i2, v2, line, brk = best
    where = f"line {v1:.2f} → {v2:.2f}"
    if brk is None:
        return False, f"{where}: not broken yet (now at {line(n - 1):.2f})"
    ago = n - 1 - brk
    if close[-1] <= line(n - 1):
        return False, f"{where}: broke but fell back below the line"
    if ago > lookback:
        return False, f"{where}: broke {ago} bars ago (too old)"
    return True, f"{where}: broke {ago} bar(s) ago"


def crossed_above(close: pd.Series, ref: pd.Series, lookback: int):
    c, r = close.to_numpy(), ref.to_numpy()
    n = len(c)
    if c[-1] <= r[-1]:
        return False, "below"
    for b in range(n - 1, max(n - lookback, 1) - 1, -1):
        if c[b - 1] <= r[b - 1] and c[b] > r[b]:
            return True, f"crossed {n - 1 - b} bar(s) ago"
    return False, "above, but crossed long ago"


def cluster_levels(points, tol: float):
    """Group swing highs that are within `tol` of each other into price zones."""
    levels = []
    for i, v in sorted(points, key=lambda p: p[1]):
        if levels and v <= levels[-1]["low"] * (1 + 2 * tol):
            lv = levels[-1]
            lv["price"] = max(lv["price"], v)
            lv["touches"] += 1
            lv["first"] = min(lv["first"], i)
            lv["last"] = max(lv["last"], i)
            lv["members"].append(i)
        else:
            levels.append({"price": v, "low": v, "touches": 1, "first": i, "last": i, "members": [i]})
    return levels


def distinct_touches(df: pd.DataFrame, level: dict) -> int:
    """Touches of a zone that are separate tests: price moved TOUCH_PULLBACK (2%) away between them."""
    close = df["Close"].to_numpy()
    idx = sorted(level["members"])
    price = level["price"]
    count = 1
    prev = idx[0]
    for i in idx[1:]:
        between = close[prev + 1:i]
        if len(between) and np.max(np.abs(between / price - 1)) >= TOUCH_PULLBACK:
            count += 1
            prev = i
    return count


def to_4h(hourly: pd.DataFrame) -> pd.DataFrame:
    # 4h candles like TradingView for US stocks: 09:30-13:30 and 13:30-16:00 New York time
    return hourly.resample("4h", offset="9h30min").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    ).dropna()


def check(label, ok, detail=""):
    return {"label": label, "ok": bool(ok), "detail": detail}

# ─────────────────────────────── strategies ───────────────────────────────


def reversal(daily: pd.DataFrame, hourly: pd.DataFrame | None):
    checks = []
    ok, d = downtrend_break(daily, k=5, window=180, lookback=10)
    checks.append(check("Daily: broke downtrend line", ok, d))
    ok, d = crossed_above(daily["Close"], ema(daily["Close"], 20), lookback=10)
    checks.append(check("Daily: crossed above EMA 20", ok, d))

    if hourly is None or len(hourly) < 60:
        checks += [check("Hourly: 2+ higher lows", False, "no hourly data"),
                   check("Hourly: 2+ higher highs", False, "no hourly data"),
                   check("Hourly: broke resistance or gap", False, "no hourly data")]
        return checks
    h = hourly.iloc[-160:]                      # ~1 month of hourly bars
    highs, lows = swing_points(h, k=3)
    hl, hh = rising_steps(lows), rising_steps(highs)
    checks.append(check("Hourly: 2+ higher lows", hl >= 2, f"{hl} HL in a row"))
    checks.append(check("Hourly: 2+ higher highs", hh >= 2, f"{hh} HH in a row"))

    # resistance: nearest hourly swing high above price at the start of the HL sequence
    res_ok, res_d = False, "no resistance above"
    if hl >= 1:
        start = lows[len(lows) - 1 - hl][0]
        start_px = float(h["Close"].iloc[start])
        above = [v for i, v in highs if i < start and v > start_px]
        if above:
            lvl = min(above)
            res_ok = float(h["Close"].iloc[-1]) > lvl
            res_d = f"resistance {lvl:.2f}"
    # gap: daily gap down (>=1%) in last 30 days that price has closed above
    gap_ok, gap_d = False, ""
    d30 = daily.iloc[-31:]
    for b in range(1, len(d30)):
        top = float(d30["Low"].iloc[b - 1])
        if float(d30["Open"].iloc[b]) < top * 0.99 and float(d30["Close"].iloc[-1]) > top:
            gap_ok, gap_d = True, f"filled gap at {top:.2f}"
    checks.append(check("Hourly: broke resistance or gap", res_ok or gap_ok,
                        gap_d if gap_ok and not res_ok else res_d))
    return checks


def breakout(daily: pd.DataFrame):
    checks = []
    c = daily["Close"]
    n = len(daily)
    if n >= 253:
        y = c.iloc[-252:].to_numpy()
        slope = np.polyfit(np.arange(252), y, 1)[0]
        up = c.iloc[-1] > c.iloc[-252] and slope > 0
        checks.append(check("Uptrend for 1 year", up,
                            f"{(c.iloc[-1] / c.iloc[-252] - 1) * 100:+.0f}% in 1y"))
    else:
        checks.append(check("Uptrend for 1 year", False, "less than 1y of data"))

    highs, lows = swing_points(daily, k=3)
    zone_pts = [p for p in highs if n - RESISTANCE_LOOKBACK <= p[0] < n - 5]
    levels = []
    for lv in cluster_levels(zone_pts, LEVEL_TOLERANCE):
        lv["touches"] = distinct_touches(daily, lv)
        if lv["touches"] >= 2:
            levels.append(lv)
    closes = c.to_numpy()
    brk_lvl, brk_bar = None, None
    for lv in sorted(levels, key=lambda x: -x["price"]):
        L = lv["price"]
        # real ceiling: no close clearly above it between first touch and the breakout window
        if closes[lv["first"]:n - 5].max() > L * (1 + LEVEL_TOLERANCE):
            continue
        for b in range(n - 5, n):
            if closes[b - 1] <= L * (1 + BREAK_MARGIN) < closes[b] and closes[-1] > L:
                brk_lvl, brk_bar = lv, b
                break
        if brk_lvl:
            break
    checks.append(check("Resistance touched 2+ times and broken", brk_lvl is not None,
                        f"{brk_lvl['price']:.2f} ({brk_lvl['touches']} touches)" if brk_lvl
                        else "no recent break of a tested resistance"))

    vol = daily["Volume"]
    if brk_bar is not None:
        avg = vol.iloc[max(0, brk_bar - 50):brk_bar].mean()
        v = vol.iloc[brk_bar]
    else:
        avg, v = vol.iloc[-51:-1].mean(), vol.iloc[-1]
    ratio = v / avg if avg else 0
    checks.append(check("Volume above average", ratio > VOLUME_MULT, f"{ratio:.1f}x avg"))

    hl = len(lows) >= 2 and lows[-1][1] > lows[-2][1]
    checks.append(check("Higher low (HL)", hl,
                        f"{lows[-2][1]:.2f} -> {lows[-1][1]:.2f}" if len(lows) >= 2 else ""))
    e20, e50 = ema(c, 20).iloc[-1], ema(c, 50).iloc[-1]
    checks.append(check("Price above EMA 20 & EMA 50", c.iloc[-1] > e20 and c.iloc[-1] > e50,
                        f"EMA20 {e20:.2f}, EMA50 {e50:.2f}"))
    return checks


def pullback(hourly: pd.DataFrame | None):
    if hourly is None or len(hourly) < 200:
        return [check(x, False, "no hourly data") for x in
                ("4h: above EMA 20 & EMA 50", "4h: pullback downtrend broken + HL",
                 "4h: old resistance held as support", "4h: pullback in Fibonacci zone")]
    df = to_4h(hourly)
    c = df["Close"]
    n = len(df)
    checks = []
    e20, e50 = ema(c, 20).iloc[-1], ema(c, 50).iloc[-1]
    checks.append(check("4h: above EMA 20 & EMA 50", c.iloc[-1] > e20 and c.iloc[-1] > e50,
                        f"EMA20 {e20:.2f}, EMA50 {e50:.2f}"))

    ok, d = downtrend_break(df, k=3, window=60, lookback=6)
    _, lows = swing_points(df, k=2)
    hl = len(lows) >= 2 and lows[-1][1] > lows[-2][1]
    checks.append(check("4h: pullback downtrend broken + HL", ok and hl,
                        d + ("" if hl else "; no higher low")))

    # pullback geometry: A (swing start) -> B (peak) -> C (pullback low)
    lo, hi = df["Low"].to_numpy(), df["High"].to_numpy()
    iC = n - 20 + int(np.argmin(lo[-20:]))
    s = max(0, iC - 40)
    iB = s + int(np.argmax(hi[s:iC])) if iC > s else iC
    s2 = max(0, iB - 60)
    iA = s2 + int(np.argmin(lo[s2:iB])) if iB > s2 else iB
    A, B, C = lo[iA], hi[iB], lo[iC]

    highs, _ = swing_points(df.iloc[:iB], k=3) if iB > 10 else ([], [])
    held = [v for i, v in highs if i >= iB - 120 and v < B
            and v * (1 - LEVEL_TOLERANCE) <= C <= v * (1 + LEVEL_TOLERANCE) and c.iloc[-1] > v]
    checks.append(check("4h: old resistance held as support", bool(held),
                        f"support at {held[0]:.2f}" if held else "no retest of old resistance"))

    if B > A and iA < iB < iC:
        r = (B - C) / (B - A)
        ok = FIB_ZONE[0] - FIB_TOLERANCE <= r <= FIB_ZONE[1] + FIB_TOLERANCE
        checks.append(check("4h: pullback in Fibonacci zone", ok, f"retraced {r * 100:.0f}%"))
    else:
        checks.append(check("4h: pullback in Fibonacci zone", False, "no clear swing"))
    return checks


def risk_plan(daily: pd.DataFrame):
    price = float(daily["Close"].iloc[-1])
    a = float(atr(daily).iloc[-1])
    sl = price - SL_ATR_MULT * a
    sl_pct = (price - sl) / price * 100
    plan = {
        "price": price, "atr": a, "sl": sl, "sl_pct": sl_pct,
        "sl_ok": SL_PCT_RANGE[0] <= sl_pct <= SL_PCT_RANGE[1],
        "tp1": price + TP_ATR_MULTS[0] * a, "tp2": price + TP_ATR_MULTS[1] * a,
        "rr": TP_ATR_MULTS[0] / SL_ATR_MULT, "shares": None, "cost": None,
    }
    if CAPITAL:
        risk_shares = math.floor(CAPITAL * RISK_PER_TRADE / (price - sl))
        cap_shares = math.floor(CAPITAL * MAX_POSITION / price)
        plan["shares"] = max(0, min(risk_shares, cap_shares))
        plan["cost"] = plan["shares"] * price
    return plan

# ─────────────────────────────── data ───────────────────────────────


def load_watchlist(path: str) -> list[str]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        t = line.replace("•", "").strip().upper().replace(".", "-")
        if t and t.replace("-", "").isalpha() and len(t) <= 6 and t not in out:
            out.append("BRK-B" if t == "BRK" else t)
    return out


def _split(raw: pd.DataFrame, tickers: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    if raw is None or raw.empty:
        return out
    if not isinstance(raw.columns, pd.MultiIndex):
        raw = pd.concat({tickers[0]: raw}, axis=1)
    lvl0 = set(raw.columns.get_level_values(0))
    for t in tickers:
        if t in lvl0:
            df = raw[t].dropna(how="all")
            df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
            if len(df):
                out[t] = df
    return out


def download(tickers: list[str], period: str, interval: str, chunk: int = 80):
    import yfinance as yf
    data = {}
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        print(f"  {interval}: {i + len(part)}/{len(tickers)}", file=sys.stderr, flush=True)
        raw = yf.download(part, period=period, interval=interval, group_by="ticker",
                          auto_adjust=True, threads=True, progress=False)
        data.update(_split(raw, part))
    return data


BENCH_FIELDS = ("sector", "industry", "trailingPE", "priceToSalesTrailing12Months", "priceToBook",
                "grossMargins", "operatingMargins", "profitMargins", "returnOnEquity", "returnOnAssets",
                "revenueGrowth", "earningsGrowth", "freeCashflow", "totalRevenue", "marketCap")


def halal_overrides() -> dict[str, str]:
    """Tickers the user's halal app (Hyssa) marks non-compliant, with the note. These always fail:
    the app sees revenue by source, this scanner only sees interest income and balance-sheet ratios."""
    out = {}
    p = Path(HALAL_OVERRIDES_FILE)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            t, _, note = line.partition("#")
            t = t.strip().upper()
            if t:
                out[t] = note.strip()
    return out


def halal_status(tickers: list[str]) -> dict[str, dict]:
    cache = {}
    if Path(HALAL_CACHE_FILE).exists():
        cache = json.loads(Path(HALAL_CACHE_FILE).read_text())
    today = dt.date.today()
    def is_stale(t):
        c = cache.get(t)
        if not c or "fund" not in c:
            return True
        age = (today - dt.date.fromisoformat(c["date"])).days
        # an empty Yahoo answer (often rate limiting) is retried on the next day's run, not kept 30 days
        return age > HALAL_CACHE_DAYS or (c.get("reason") == "no fundamentals data" and age >= 1)

    stale = [t for t in tickers if is_stale(t)]

    def fetch(t):
        import time
        import yfinance as yf
        info = {}
        for attempt in range(3):           # Yahoo throttles bursts: back off and retry
            try:
                info = yf.Ticker(t).info or {}
            except Exception:
                info = {}
            if info.get("marketCap"):
                break
            time.sleep(3 * (attempt + 1))
        res = evaluate_halal(info)
        # also keep a few fundamentals: fundamentals.py builds sector medians from them
        res["fund"] = {k: info.get(k) for k in BENCH_FIELDS}
        return t, res

    if stale:
        print(f"  checking halal ratios for {len(stale)} stocks (cached for {HALAL_CACHE_DAYS} days)…")
        with ThreadPoolExecutor(HALAL_FETCH_THREADS) as ex:
            for n, (t, res) in enumerate(ex.map(fetch, stale), 1):
                res["date"] = today.isoformat()
                cache[t] = res
                if n % 100 == 0:           # save progress so an interrupted run isn't lost
                    print(f"    {n}/{len(stale)}", file=sys.stderr, flush=True)
                    Path(HALAL_CACHE_FILE).write_text(json.dumps(cache, indent=1))
        Path(HALAL_CACHE_FILE).write_text(json.dumps(cache, indent=1))
    over = halal_overrides()
    out = {}
    for t in tickers:
        out[t] = cache[t]
        if t in over:
            out[t] = {**cache[t], "status": "fail",
                      "reason": f"non-compliant per your halal app ({over[t] or 'halal_overrides.txt'})"}
    return out


def evaluate_halal(info: dict) -> dict:
    industry = (info.get("industry") or "").lower()
    mcap, debt, cash = info.get("marketCap"), info.get("totalDebt"), info.get("totalCash")
    reasons = []
    if any(b in industry for b in HALAL_BLOCKED_INDUSTRIES):
        reasons.append(f"industry: {info.get('industry')}")
    if not mcap:
        return {"status": "check" if not reasons else "fail",
                "reason": "; ".join(reasons) or "no fundamentals data", "industry": industry}
    dr = (debt or 0) / mcap
    cr = (cash or 0) / mcap
    if dr > HALAL_MAX_DEBT_RATIO:
        reasons.append(f"debt/mcap {dr * 100:.0f}%")
    if cr > HALAL_MAX_CASH_RATIO:
        reasons.append(f"cash/mcap {cr * 100:.0f}%")
    return {"status": "fail" if reasons else "pass",
            "reason": "; ".join(reasons) or f"debt {dr * 100:.0f}%, cash {cr * 100:.0f}%",
            "industry": industry}

# ─────────────────────────────── scan ───────────────────────────────


def market_context(daily: dict) -> str:
    spy = daily.get("SPY")
    if spy is None or len(spy) < 200:
        return "S&P 500: no data"
    c = spy["Close"]
    e50, e200 = ema(c, 50).iloc[-1], ema(c, 200).iloc[-1]
    trend = ("uptrend" if c.iloc[-1] > e50 > e200 else
             "downtrend" if c.iloc[-1] < e50 < e200 else "sideways / mixed")
    chg = (c.iloc[-1] / c.iloc[-2] - 1) * 100
    return f"S&P 500 (SPY) {c.iloc[-1]:.2f} ({chg:+.2f}% last day) — {trend}"


def scan(tickers, daily, hourly, halal):
    results = []
    for t in tickers:
        d = daily.get(t)
        if d is None or len(d) < 60:
            continue
        h = hourly.get(t)
        strategies = {"Reversal": reversal(d, h), "Breakout": breakout(d), "Pullback": pullback(h)}
        candle, ind, pats = None, None, []
        if any(sum(x["ok"] for x in c) >= len(c) - 1 for c in strategies.values()):
            try:                         # Nison candle at a key level = extra confirmation
                import candles
                candle = candles.confirmation(d)
            except Exception:
                candle = None
            ind, pats = indicator_check(d), chart_patterns(d)
        for name, checks in strategies.items():
            passed = sum(x["ok"] for x in checks)
            results.append({"ticker": t, "strategy": name, "checks": checks,
                            "passed": passed, "total": len(checks),
                            "halal": halal.get(t, {}), "risk": risk_plan(d), "candle": candle,
                            "indicators": ind, "patterns": pats})
    return results


def indicator_check(d: pd.DataFrame) -> dict | None:
    """RSI, MACD, Bollinger, OBV, CMF, EMA 50/200: extra information, never changes a match."""
    try:
        import indicators
        return indicators.analyze(d)
    except Exception as e:
        print(f"    indicators skipped: {e}", file=sys.stderr)
        return None


def chart_patterns(d: pd.DataFrame) -> list[dict]:
    """Double / Triple Top and Bottom, Head and Shoulders, triangles, Rectangle: extra information."""
    try:
        import patterns
        return patterns.find(d)
    except Exception as e:
        print(f"    chart patterns skipped: {e}", file=sys.stderr)
        return []


def _extra_lines(r) -> list[tuple[str, str]]:
    """(css class, text) lines with the extra confirmation of a match, for the report and Telegram."""
    out = []
    ind = r.get("indicators")
    if ind:
        import indicators
        out.append(("muted", f"📈 {indicators.short(ind)}"))
        out += [("ok", f"👍 {g}") for g in ind["good_signs"]]
        out += [("warn", f"⚠️ {w}") for w in ind["warnings"]]
    for p in r.get("patterns") or []:        # every match is a buy setup: bearish patterns are warnings
        cls = {"bullish": "ok", "bearish": "warn"}.get(p["kind"], "muted")
        out.append((cls, f"{'⚠️ ' if p['kind'] == 'bearish' else ''}📐 {p['text']}"))
    return out


def market_warning(regime: str | None, strategy: str) -> str | None:
    if regime == "red":
        return ("⚠️ weak market (downtrend): most breakouts fail now" if strategy == "Breakout"
                else "⚠️ weak market (downtrend): only the strongest setups, small size")
    if regime == "yellow" and strategy == "Breakout":
        return "⚠️ market under pressure: wait for volume and a candle confirmation"
    return None


def run(tickers, fetch_daily=None, fetch_hourly=None, fetch_halal=None, fetch_market=None):
    fetch_daily = fetch_daily or (lambda ts: download(ts, "2y", "1d"))
    fetch_hourly = fetch_hourly or (lambda ts: download(ts, "6mo", "60m"))
    fetch_halal = fetch_halal or halal_status

    print(f"Scanning {len(tickers)} stocks")
    print("1/4 Halal filter")
    halal = fetch_halal(tickers)
    allowed = [t for t in tickers if halal[t]["status"] == "pass"
               or (SCAN_UNKNOWN_HALAL and halal[t]["status"] == "check")]
    print(f"    {len(allowed)} allowed, {len(tickers) - len(allowed)} excluded")
    print("2/4 Daily prices")
    daily = fetch_daily(allowed + ["SPY"])
    print("3/4 Hourly prices")
    hourly = fetch_hourly([t for t in allowed if t in daily])
    print("4/4 Checking strategies")
    results = scan(allowed, daily, hourly, halal)
    missing = [t for t in allowed if t not in daily]
    if len(allowed) >= 20 and len(missing) > 0.5 * len(allowed):
        raise SystemExit(f"Price data missing for {len(missing)} of {len(allowed)} stocks "
                         "— the data source may be blocking this computer. Scan stopped.")
    excluded = {t: halal[t] for t in tickers if t not in allowed}
    context = market_context(daily)
    try:                                  # overall market check (market.py)
        import market
        mres = market.check(fetch_market)
        if not mres.get("error"):
            context = market.status_line(mres)
            for r in results:
                r["market_warning"] = market_warning(mres["regime"], r["strategy"])
    except Exception as e:
        print(f"    market check skipped: {e}")
    return results, context, missing, excluded

# ─────────────────────────────── report ───────────────────────────────

CSS = """
body{font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1d2330}
main{max-width:1150px;margin:auto;padding:28px 20px}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:30px 0 10px}
.muted{color:#667085} .ctx{background:#fff;border:1px solid #e4e7ec;border-radius:10px;padding:12px 16px;margin:14px 0}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e4e7ec;border-radius:10px;overflow:hidden}
th,td{padding:8px 10px;border-bottom:1px solid #eef0f3;text-align:left;vertical-align:top}
th{background:#f9fafb;font-weight:600;font-size:12px;color:#475467;text-transform:uppercase;letter-spacing:.03em}
td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.tag{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;font-weight:600}
.Reversal{background:#ede9fe;color:#5b21b6}.Breakout{background:#dcfce7;color:#166534}.Pullback{background:#dbeafe;color:#1e40af}
.ok{color:#15803d}.no{color:#b42318}.warn{color:#b54708}
ul.c{margin:0;padding-left:0;list-style:none;font-size:12.5px} a{color:#1d4ed8;text-decoration:none;font-weight:600}
details summary{cursor:pointer;margin:20px 0 8px;font-weight:600}
.note{font-size:12.5px;margin-top:30px}
"""


def _checks_html(checks):
    return "<ul class='c'>" + "".join(
        f"<li class='{'ok' if c['ok'] else 'no'}'>{'✓' if c['ok'] else '✗'} {html.escape(c['label'])}"
        f"<span class='muted'> — {html.escape(c['detail'])}</span></li>" for c in checks) + "</ul>"


def _row(r, full=True):
    k = r["risk"]
    halal = r["halal"].get("status", "?")
    hcls = {"pass": "ok", "check": "warn"}.get(halal, "no")
    link = f"https://www.tradingview.com/chart/?symbol={urllib.parse.quote(r['ticker'])}"
    sl_cls = "ok" if k["sl_ok"] else "warn"
    size = f"{k['shares']} sh (${k['cost']:,.0f})" if k["shares"] is not None else "—"
    return (f"<tr><td><a href='{link}' target='_blank'>{r['ticker']}</a><br>"
            f"<span class='tag {r['strategy']}'>{r['strategy']}</span>{_candle_html(r)}{_extra_html(r)}{_fund_html(r)}"
            + (f"<br><span class='warn'>{html.escape(r['market_warning'])}</span>" if r.get("market_warning") else "")
            + "</td>"
            f"<td class='num'>${k['price']:.2f}</td>"
            f"<td class='num'>${k['sl']:.2f}<br><span class='{sl_cls}'>-{k['sl_pct']:.1f}%</span></td>"
            f"<td class='num'>${k['tp1']:.2f}<br><span class='muted'>${k['tp2']:.2f}</span></td>"
            f"<td class='num'>{size}</td>"
            f"<td class='{hcls}'>{halal}</td>"
            f"<td>{r['passed']}/{r['total']}{_checks_html(r['checks'])}</td></tr>")


def add_fundamentals(rows):
    """Fundamental score (your Notion rules) for the few full matches only."""
    try:
        import fundamentals
    except Exception:
        return
    cache = {}
    for r in rows:
        t = r["ticker"]
        if t not in cache:
            try:
                cache[t] = fundamentals.fetch(t)
            except Exception:
                cache[t] = None
        r["fundamental"] = cache[t]


def _fund_html(r):
    f = r.get("fundamental")
    if not f or f.get("score") is None:
        return ""
    v = f["verdict_long_term"]
    cls = {"STRONG": "ok", "MIXED": "warn"}.get(v.split()[0], "no")
    out = (f"<br><span class='{cls}'>📊 Fundamentals {f['score']}/100 {html.escape(v)}</span>"
           f"<span class='muted'> · swing filter: {html.escape(f['swing_filter'])}</span>")
    if f.get("earnings_warning"):
        out += f"<br><span class='warn'>{html.escape(f['earnings_warning'])}</span>"
    return out


def _extra_html(r):
    return "".join(f"<br><span class='{cls}'>{html.escape(t)}</span>" for cls, t in _extra_lines(r))


def _candle_html(r):
    cd = r.get("candle")
    if not cd:
        return "<br><span class='muted'>no candle confirmation yet</span>"
    return (f"<br><span class='ok'>🕯 {html.escape(cd['text'])}</span>"
            f"<br><span class='muted'>buy above ${cd['entry_trigger']:.2f} · invalid below ${cd['pattern_stop']:.2f}</span>")


HEAD = ("<tr><th>Stock</th><th>Price</th><th>Stop loss</th><th>Take profit</th>"
        "<th>Size</th><th>Halal</th><th>Your criteria</th></tr>")


def write_report(results, context, missing, excluded, out_dir=REPORT_DIR):
    Path(out_dir).mkdir(exist_ok=True)
    today = dt.date.today().isoformat()
    full = sorted([r for r in results if r["passed"] == r["total"]],
                  key=lambda r: (r.get("candle") is None, r["strategy"], r["ticker"]))
    add_fundamentals(full)
    near = sorted([r for r in results if r["passed"] == r["total"] - 1],
                  key=lambda r: (r["strategy"], r["ticker"]))

    parts = [f"<!doctype html><meta charset='utf-8'><title>Scan {today}</title><style>{CSS}</style><main>",
             f"<h1>Stock scan — {today}</h1>",
             f"<div class='muted'>{len({r['ticker'] for r in results})} stocks checked against your "
             f"Reversal, Breakout and Pullback rules</div>",
             f"<div class='ctx'>{html.escape(context)}</div>",
             f"<h2>✅ Full matches ({len(full)})</h2>"]
    parts.append(f"<table>{HEAD}{''.join(_row(r) for r in full)}</table>" if full
                 else "<p class='muted'>No stock meets every criterion today.</p>")
    parts.append(f"<h2>👀 Almost there — 1 criterion missing ({len(near)})</h2>")
    parts.append(f"<table>{HEAD}{''.join(_row(r) for r in near)}</table>" if near
                 else "<p class='muted'>None.</p>")
    if excluded:
        rows = "".join(f"<tr><td>{t}</td><td>{html.escape(v.get('reason', ''))}</td></tr>"
                       for t, v in sorted(excluded.items()))
        parts.append(f"<details><summary>Excluded by halal filter ({len(excluded)})</summary>"
                     f"<table><tr><th>Stock</th><th>Reason</th></tr>{rows}</table></details>")
    if missing:
        parts.append(f"<details><summary>No price data ({len(missing)})</summary>"
                     f"<p class='muted'>{', '.join(missing)}</p></details>")
    parts.append(
        "<p class='note muted'>Stop loss = price − 1.5×ATR (orange if outside your 1.5–4% range). "
        "Take profit = price + 2.5×ATR / 3×ATR. Halal “check” = no fundamentals data; verify the business "
        "activity and non-halal income (≤5%) manually — those can't be read from price data. "
        "Trend lines, zones and patterns are detected automatically and approximately — always confirm "
        "on the chart. This is a scan of your own rules, not investment advice.</p></main>")
    html_path = Path(out_dir) / f"report_{today}.html"
    html_path.write_text("".join(parts), encoding="utf-8")

    csv_path = Path(out_dir) / f"report_{today}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ticker", "strategy", "passed", "total", "price", "stop_loss", "sl_pct",
                    "tp1", "tp2", "shares", "halal", "missing_criteria"])
        for r in sorted(results, key=lambda r: (-r["passed"] / r["total"], r["ticker"])):
            k = r["risk"]
            w.writerow([r["ticker"], r["strategy"], r["passed"], r["total"], f"{k['price']:.2f}",
                        f"{k['sl']:.2f}", f"{k['sl_pct']:.1f}", f"{k['tp1']:.2f}", f"{k['tp2']:.2f}",
                        k["shares"] or "", r["halal"].get("status", ""),
                        "; ".join(c["label"] for c in r["checks"] if not c["ok"])])
    return html_path, full, near


def send_telegram(context, full, near):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    lines = [f"📊 Stock scan {dt.date.today()}", context, ""]
    lines += [f"{'✅🕯' if r.get('candle') else '✅'} {r['ticker']} — {r['strategy']}  ${r['risk']['price']:.2f}  "
              f"SL ${r['risk']['sl']:.2f}  TP ${r['risk']['tp1']:.2f}"
              + (f"\n     🕯 {r['candle']['text']} → buy above ${r['candle']['entry_trigger']:.2f}"
                 if r.get("candle") else "\n     (no candle confirmation yet — wait for one at the zone)")
              + "".join(f"\n     {t}" for _, t in _extra_lines(r))
              + (f"\n     📊 {r['fundamental']['score']}/100 {r['fundamental']['verdict_long_term']}"
                 f" · swing {r['fundamental']['swing_filter']}"
                 if (r.get("fundamental") or {}).get("score") is not None else "")
              + (f"\n     {r['fundamental']['earnings_warning']}"
                 if (r.get("fundamental") or {}).get("earnings_warning") else "")
              + (f"\n     {r['market_warning']}" if r.get("market_warning") else "")
              for r in full] or ["✅ No full matches"]
    lines += ["", "🕯 = confirmed by a Nison candle pattern at a key level"] if full else []
    if near:
        lines += ["", "👀 Almost: " + ", ".join(f"{r['ticker']} ({r['strategy'][0]})" for r in near[:30])]
    if full:
        lines += ["", "Charts: " + "  ".join(
            f"tradingview.com/chart/?symbol={r['ticker']}" for r in full[:10])]
    if os.environ.get("RUN_URL"):
        lines += ["", f"Full report: {os.environ['RUN_URL']} (Artifacts → scan-report)"]
    try:
        for text in split_message(lines):
            data = urllib.parse.urlencode({"chat_id": TELEGRAM_CHAT_ID, "text": text}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage", data, timeout=20)
        print("Telegram summary sent")
    except Exception as e:
        print(f"Telegram failed: {e}")


def split_message(lines: list[str], limit: int = 3900) -> list[str]:
    """Telegram allows 4096 characters a message: split a long scan between stocks, not inside one."""
    parts, cur = [], ""
    for ln in lines:
        ln = ln[:limit]
        if cur and len(cur) + 1 + len(ln) > limit:
            parts.append(cur)
            cur = ln
        else:
            cur = f"{cur}\n{ln}" if cur else ln
    return [x for x in parts + [cur] if x.strip()]


def main():
    ap = argparse.ArgumentParser(description="Scan your watchlist against your trading rules")
    ap.add_argument("--tickers", nargs="*", help="scan only these tickers")
    ap.add_argument("--open", action="store_true", help="open the report in the browser")
    args = ap.parse_args()
    os.chdir(Path(__file__).resolve().parent)

    tickers = [t.upper() for t in args.tickers] if args.tickers else load_watchlist(WATCHLIST_FILE)
    results, context, missing, excluded = run(tickers)
    path, full, near = write_report(results, context, missing, excluded)
    print(f"\n{context}\nFull matches: {len(full)}   Almost: {len(near)}\nReport: {path.resolve()}")
    # hand today's full matches to watchlist.py (Notion Trade Watchlist)
    Path(REPORT_DIR, "matches.json").write_text(json.dumps(
        [{"ticker": r["ticker"], "strategy": r["strategy"],
          "halal": r["halal"].get("status", "check"), "risk": r["risk"],
          "candle": r.get("candle"),
          "indicators": r.get("indicators"), "patterns": r.get("patterns"),
          "fundamental_score": (r.get("fundamental") or {}).get("score"),
          "earnings_warning": (r.get("fundamental") or {}).get("earnings_warning"),
          "market_warning": r.get("market_warning")} for r in full], indent=1))
    send_telegram(context, full, near)
    if args.open:
        webbrowser.open(path.resolve().as_uri())


if __name__ == "__main__":
    sys.exit(main())
