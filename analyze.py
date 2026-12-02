#!/usr/bin/env python3
"""
Data tool for the AI agents: prints exact numbers for ONE stock as JSON,
so the agents never have to guess prices or indicators.

    python analyze.py NVDA halal        # fundamentals for the Halal checker
    python analyze.py NVDA technical    # indicators, levels, your 3 strategies
    python analyze.py NVDA risk         # ATR stop loss / take profit / position size
    python analyze.py NVDA all
"""

from __future__ import annotations

import json
import sys

import numpy as np

import scanner as s


def _r(x, n=2):
    try:
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)
    except (TypeError, ValueError):
        return None


def _get(ticker, period, interval):
    return s.download([ticker], period, interval).get(ticker)


def halal(ticker: str) -> dict:
    import yfinance as yf
    t = yf.Ticker(ticker)
    info = t.info or {}
    out = {
        "name": info.get("longName"), "sector": info.get("sector"), "industry": info.get("industry"),
        "business_summary": (info.get("longBusinessSummary") or "")[:1200],
        "market_cap": info.get("marketCap"), "total_debt": info.get("totalDebt"),
        "total_cash": info.get("totalCash"), "total_revenue": info.get("totalRevenue"),
        "auto_check": s.evaluate_halal(info),
        "rules": {"max_debt_to_mcap": s.HALAL_MAX_DEBT_RATIO, "max_cash_to_mcap": s.HALAL_MAX_CASH_RATIO,
                  "max_non_halal_income": 0.05},
    }
    try:
        inc = t.income_stmt
        for row in ("Interest Income", "Interest Income Non Operating", "Other Income Expense"):
            if row in inc.index:
                out[row.lower().replace(" ", "_")] = _r(inc.loc[row].iloc[0], 0)
    except Exception:
        pass
    if out["market_cap"]:
        out["debt_to_mcap_pct"] = _r((out["total_debt"] or 0) / out["market_cap"] * 100, 1)
        out["cash_to_mcap_pct"] = _r((out["total_cash"] or 0) / out["market_cap"] * 100, 1)
    if out.get("interest_income") and out["total_revenue"]:
        out["interest_income_to_revenue_pct"] = _r(out["interest_income"] / out["total_revenue"] * 100, 2)
    return out


def technical(ticker: str, daily=None, hourly=None, weekly=None, spy=None) -> dict:
    daily = daily if daily is not None else _get(ticker, "2y", "1d")
    hourly = hourly if hourly is not None else _get(ticker, "6mo", "60m")
    weekly = weekly if weekly is not None else _get(ticker, "5y", "1wk")
    spy = spy if spy is not None else _get("SPY", "2y", "1d")
    if daily is None:
        return {"error": f"no price data for {ticker}"}
    c = daily["Close"]
    price = float(c.iloc[-1])
    delta = c.diff()
    rs = delta.clip(lower=0).ewm(alpha=1 / 14).mean() / (-delta.clip(upper=0)).ewm(alpha=1 / 14).mean()
    rsi = 100 - 100 / (1 + rs)
    hi_d, lo_d = s.swing_points(daily, k=3)

    def zones(df, k, near=0.25):
        hi, lo = s.swing_points(df, k)
        lv = s.cluster_levels(hi + lo, s.LEVEL_TOLERANCE)
        lv = [x for x in lv if abs(x["price"] / price - 1) <= near]
        return {"resistance_above": sorted({_r(x["price"]) for x in lv if x["price"] > price})[:4],
                "support_below": sorted({_r(x["price"]) for x in lv if x["price"] <= price}, reverse=True)[:4],
                "strong_zones_2plus_touches": [_r(x["price"]) for x in lv if x["touches"] >= 2]}

    out = {
        "price": _r(price), "date": str(daily.index[-1].date()),
        "change_1d_pct": _r((c.iloc[-1] / c.iloc[-2] - 1) * 100),
        "change_1y_pct": _r((c.iloc[-1] / c.iloc[-252] - 1) * 100) if len(c) > 252 else None,
        "high_52w": _r(daily["High"].iloc[-252:].max()), "low_52w": _r(daily["Low"].iloc[-252:].min()),
        "daily": {"ema20": _r(s.ema(c, 20).iloc[-1]), "ema50": _r(s.ema(c, 50).iloc[-1]),
                  "ema200": _r(s.ema(c, 200).iloc[-1]), "rsi14": _r(rsi.iloc[-1], 1),
                  "atr14": _r(s.atr(daily).iloc[-1]),
                  "volume_vs_50d_avg": _r(daily["Volume"].iloc[-1] / daily["Volume"].iloc[-51:-1].mean()),
                  "last_swing_highs": [_r(v) for _, v in hi_d[-5:]],
                  "last_swing_lows": [_r(v) for _, v in lo_d[-5:]]},
        "daily_zones_1y": zones(daily.iloc[-252:], 3),
        "weekly_main_zones_5y": zones(weekly, 3, near=0.5) if weekly is not None and len(weekly) > 20 else None,
        "market_sp500": s.market_context({"SPY": spy}) if spy is not None else None,
        "your_strategies": {},
    }
    if hourly is not None and len(hourly) > 50:
        h4 = s.to_4h(hourly)
        hh, hl = s.swing_points(hourly.iloc[-160:], k=3)
        out["4h"] = {"ema20": _r(s.ema(h4["Close"], 20).iloc[-1]), "ema50": _r(s.ema(h4["Close"], 50).iloc[-1])}
        out["hourly"] = {"higher_lows_in_a_row": s.rising_steps(hl), "higher_highs_in_a_row": s.rising_steps(hh),
                         "last_swing_highs": [_r(v) for _, v in hh[-5:]],
                         "last_swing_lows": [_r(v) for _, v in hl[-5:]]}
    for name, checks in {"Reversal": s.reversal(daily, hourly), "Breakout": s.breakout(daily),
                         "Pullback": s.pullback(hourly)}.items():
        out["your_strategies"][name] = {
            "passed": f"{sum(x['ok'] for x in checks)}/{len(checks)}",
            "criteria": [f"{'✓' if x['ok'] else '✗'} {x['label']} — {x['detail']}" for x in checks]}
    return out


def risk(ticker: str, daily=None) -> dict:
    daily = daily if daily is not None else _get(ticker, "1y", "1d")
    if daily is None:
        return {"error": f"no price data for {ticker}"}
    p = s.risk_plan(daily)
    price = p["price"]
    _, lows = s.swing_points(daily.iloc[-120:], k=3)
    support = max((v for _, v in lows if v < price), default=None)
    out = {k: (_r(v) if isinstance(v, float) else v) for k, v in p.items()}
    out.update({
        "stop_loss_pct": _r(p["sl_pct"]), "stop_loss_in_your_1.5_4_range": p["sl_ok"],
        "nearest_swing_low_support": _r(support),
        "stop_below_support": _r(support * 0.99) if support else None,
        "capital": s.CAPITAL,
        "rules": {"stop_loss": "price - 1.5 x ATR", "take_profit": "price + 2.5 or 3 x ATR",
                  "max_risk_per_trade": "2% of capital", "max_per_stock": "25% of capital",
                  "cash_reserve": "keep 25% of capital", "correlation": "avoid two stocks with correlation > 0.6"},
    })
    if not s.CAPITAL:
        out["position_size_note"] = ("No capital set. Risk per share = "
                                     f"${price - p['sl']:.2f}; shares = (capital x 2%) / that, max 25% of capital.")
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    ticker = sys.argv[1].upper().replace(".", "-")
    section = sys.argv[2].lower() if len(sys.argv) > 2 else "all"
    out = {"ticker": ticker}
    if section in ("halal", "all"):
        out["halal"] = halal(ticker)
    if section in ("technical", "all"):
        out["technical"] = technical(ticker)
    if section in ("risk", "all"):
        out["risk"] = risk(ticker)
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
