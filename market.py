#!/usr/bin/env python3
"""
Overall market check for the market-analyst agent and the daily scan.

    python market.py          # JSON: regime, indexes, VIX, distribution days, breadth, sectors
    python market.py --line   # one status line (used in the scan report and Telegram)

Common best practices it follows:
  • Trend: index above / below its 50- and 200-day averages, and the direction of the 50-day
    (moving-average trend filters, Weinstein stage analysis).
  • Distribution days (William O'Neil / IBD): S&P 500 down ≥ 0.2% on higher volume than the day
    before, counted over the last 25 sessions. 5 or more = heavy institutional selling.
  • VIX: < 20 calm, 20–30 nervous, > 30 fear.
  • Breadth: equal-weight S&P 500 (RSP) vs the normal one (SPY), and how many of the 11 sectors
    are above their 50-day average. A rally carried by a few giants is fragile.
  • Sector rotation: sectors ranked by 1-month strength relative to the S&P 500.
Prices come from Yahoo Finance (daily bars, so "today" = the last finished session).
"""

from __future__ import annotations

import json
import sys

import pandas as pd

INDEXES = {"S&P 500": "^GSPC", "Nasdaq": "^IXIC", "Russell 2000": "^RUT"}
SECTORS = {"Technology": "XLK", "Communication": "XLC", "Consumer Discretionary": "XLY",
           "Consumer Staples": "XLP", "Health Care": "XLV", "Financials": "XLF",
           "Industrials": "XLI", "Energy": "XLE", "Utilities": "XLU", "Real Estate": "XLRE",
           "Materials": "XLB"}
OTHER = {"vix": "^VIX", "spy": "SPY", "rsp": "RSP", "yield10": "^TNX"}
ALL = list(INDEXES.values()) + list(SECTORS.values()) + list(OTHER.values())

DIST_DAYS_WINDOW = 25
DIST_DAY_DROP = -0.2          # %
DIST_DAYS_WARN = 5

ADVICE = {
    "green": {"label": "🟢 Uptrend",
              "summary": "Healthy market: trade your setups normally.",
              "Breakout": "Best conditions for breakouts.",
              "Pullback": "Buy pullbacks to support in leading stocks.",
              "Reversal": "Fewer reversal setups; take only clean ones."},
    "yellow": {"label": "🟡 Under pressure",
               "summary": "Mixed market: be selective, consider smaller positions, keep stops tight.",
               "Breakout": "Breakouts fail more often: wait for volume and a candle confirmation.",
               "Pullback": "Prefer pullbacks in stocks stronger than the S&P 500.",
               "Reversal": "Only when the S&P 500 itself starts to turn up."},
    "red": {"label": "🔴 Downtrend",
            "summary": "Weak market: mostly wait and protect capital; most stocks fall with the market.",
            "Breakout": "Avoid breakouts: most fail in a falling market.",
            "Pullback": "Only the strongest stocks, small size.",
            "Reversal": "Watch the S&P 500 for a turn (higher low, back above the 50-day) first."},
}


def _r(x, n=2):
    return None if x is None or pd.isna(x) else round(float(x), n)


def _pct(c: pd.Series, n: int):
    return _r((c.iloc[-1] / c.iloc[-1 - n] - 1) * 100) if len(c) > n else None


def trend(df: pd.DataFrame) -> dict:
    c = df["Close"].dropna()
    s50, s200 = c.rolling(50).mean(), c.rolling(200).mean()
    last = c.iloc[-1]
    hi = c.iloc[-252:].max()
    out = {"close": _r(last), "chg_1d": _pct(c, 1), "chg_5d": _pct(c, 5), "chg_1m": _pct(c, 21),
           "sma50": _r(s50.iloc[-1]), "sma200": _r(s200.iloc[-1]),
           "above_50": bool(last > s50.iloc[-1]) if pd.notna(s50.iloc[-1]) else None,
           "above_200": bool(last > s200.iloc[-1]) if pd.notna(s200.iloc[-1]) else None,
           "sma50_rising": bool(s50.iloc[-1] > s50.iloc[-11]) if len(s50.dropna()) > 11 else None,
           "from_52w_high_pct": _r((last / hi - 1) * 100)}
    out["golden_cross"] = (None if pd.isna(s200.iloc[-1]) else bool(s50.iloc[-1] > s200.iloc[-1]))
    return out


def distribution_days(df: pd.DataFrame) -> dict:
    d = df[["Close", "Volume"]].dropna().iloc[-(DIST_DAYS_WINDOW + 1):]
    chg = d["Close"].pct_change() * 100
    hit = (chg <= DIST_DAY_DROP) & (d["Volume"] > d["Volume"].shift(1))
    dates = [str(i.date()) if hasattr(i, "date") else str(i) for i in d.index[hit]]
    return {"count": len(dates), "window_sessions": DIST_DAYS_WINDOW, "dates": dates,
            "warning": len(dates) >= DIST_DAYS_WARN}


def vix_state(df: pd.DataFrame) -> dict:
    c = df["Close"].dropna()
    v = c.iloc[-1]
    return {"value": _r(v), "chg_5d": _pct(c, 5),
            "state": "calm" if v < 20 else "nervous" if v <= 30 else "fear"}


def analyze(data: dict[str, pd.DataFrame]) -> dict:
    """data: ticker → daily OHLCV DataFrame (about 2 years)."""
    sp = data.get(INDEXES["S&P 500"])
    if sp is None or len(sp) < 210:
        return {"error": "No S&P 500 data (the data source may be blocked)."}
    idx = {name: trend(data[t]) for name, t in INDEXES.items() if t in data and len(data[t]) > 60}
    s = idx["S&P 500"]

    vol_src = data.get("SPY") if data.get("SPY") is not None else sp
    dist = distribution_days(vol_src)
    vix = vix_state(data["^VIX"]) if data.get("^VIX") is not None else None

    spy_1m = trend(data["SPY"])["chg_1m"] if data.get("SPY") is not None else s["chg_1m"]
    sectors = []
    for name, t in SECTORS.items():
        if data.get(t) is None or len(data[t]) < 60:
            continue
        tr = trend(data[t])
        sectors.append({"sector": name, "etf": t, "chg_1d": tr["chg_1d"], "chg_1m": tr["chg_1m"],
                        "vs_sp500_1m": _r((tr["chg_1m"] or 0) - (spy_1m or 0)),
                        "above_50": tr["above_50"]})
    sectors.sort(key=lambda x: x["vs_sp500_1m"] or 0, reverse=True)
    above = sum(1 for x in sectors if x["above_50"])
    breadth = {"sectors_above_50d": f"{above}/{len(sectors)}"}
    if data.get("RSP") is not None and data.get("SPY") is not None:
        rsp_1m = trend(data["RSP"])["chg_1m"]
        gap = _r((rsp_1m or 0) - (spy_1m or 0))
        breadth["equal_weight_vs_sp500_1m"] = gap
        breadth["note"] = ("narrow: a few big stocks carry the index" if gap is not None and gap < -2
                           else "broad: most stocks take part" if gap is not None and gap > 1
                           else "normal")

    # ── regime score (max 6) ──
    score, reasons = 0, []
    def add(cond, pts, why):
        nonlocal score
        if cond:
            score += pts
            reasons.append(f"{'+' if pts > 0 else ''}{pts} {why}")
    add(s["above_200"], 1, "S&P 500 above its 200-day")
    add(s["above_50"], 1, "S&P 500 above its 50-day")
    add(s["golden_cross"], 1, "50-day above 200-day")
    add(s["sma50_rising"], 1, "50-day rising")
    if vix:
        add(vix["value"] < 20, 1, "VIX calm (< 20)")
        add(vix["value"] > 30, -1, "VIX fear (> 30)")
    add(dist["warning"], -1, f"{dist['count']} distribution days in {DIST_DAYS_WINDOW} sessions")
    if sectors:
        add(above >= 7, 1, f"{above}/{len(sectors)} sectors above 50-day")
        add(above <= 3, -1, f"only {above}/{len(sectors)} sectors above 50-day")

    regime = "green" if score >= 5 else "yellow" if score >= 2 else "red"
    if not s["above_200"] and regime == "green":
        regime = "yellow"                       # never "uptrend" below the 200-day
    if not s["above_200"] and not s["above_50"] and s["sma50_rising"] is False:
        regime = "red"                          # below both averages with a falling 50-day

    return {"regime": regime, **{k: v for k, v in ADVICE[regime].items()},
            "score": score, "score_max": 6, "score_reasons": reasons,
            "indexes": idx, "vix": vix, "distribution_days": dist, "breadth": breadth,
            "sectors_strongest_first": sectors,
            "yield_10y": _r(data["^TNX"]["Close"].dropna().iloc[-1])
            if data.get("^TNX") is not None and len(data["^TNX"]) else None,
            "as_of": str(sp.index[-1].date()) if hasattr(sp.index[-1], "date") else str(sp.index[-1]),
            "not_included": "futures, today's economic calendar and news: search the web for these"}


def status_line(res: dict) -> str:
    if not res or res.get("error"):
        return "Market: no data"
    s = res["indexes"]["S&P 500"]
    pos = ("above" if s["above_50"] else "below") + " 50-day, " + \
          ("above" if s["above_200"] else "below") + " 200-day"
    parts = [f"{res['label']} market", f"S&P 500 {s['close']:,.0f} ({s['chg_1d']:+.2f}%) {pos}"]
    if res.get("vix"):
        parts.append(f"VIX {res['vix']['value']} {res['vix']['state']}")
    parts.append(f"{res['distribution_days']['count']} distribution days")
    top = [x["sector"] for x in res["sectors_strongest_first"][:2]]
    if top:
        parts.append("strongest: " + ", ".join(top))
    return " · ".join(parts)


def fetch(period: str = "2y") -> dict[str, pd.DataFrame]:
    from scanner import download            # lazy: scanner imports this module
    return download(ALL, period, "1d")


def check(fetcher=None) -> dict:
    try:
        return analyze((fetcher or fetch)())
    except Exception as e:
        return {"error": f"market data failed: {e}"}


if __name__ == "__main__":
    res = check()
    if "--line" in sys.argv:
        print(status_line(res))
    else:
        print(json.dumps(res, indent=1, ensure_ascii=False, default=str))
