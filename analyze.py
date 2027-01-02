#!/usr/bin/env python3
"""
Data tool for the AI agents: prints exact numbers for ONE stock as JSON,
so the agents never have to guess prices or indicators.

    python analyze.py NVDA halal        # halal ratios for the Halal checker
    python analyze.py NVDA fundamental  # growth, valuation, margins, health, efficiency (your rules)
    python analyze.py NVDA swing        # swing check only: PASS/AVOID, red flags, earnings date
    python analyze.py NVDA technical    # indicators, levels, your 3 strategies
    python analyze.py NVDA risk         # ATR stop loss / take profit / position size
    python analyze.py NVDA all
    python analyze.py portfolio         # your IBKR account: cash, positions, 25% rules, correlation

If IB Gateway is running (see IBKR-SETUP.md), prices, capital and positions come from your
Interactive Brokers account (read-only). Otherwise everything falls back to Yahoo Finance.
Set USE_IBKR=0 to force Yahoo.
"""

from __future__ import annotations

import json
import math
import os
import sys

import numpy as np
import pandas as pd

import scanner as s

_IBKR = {"checked": False, "on": False}
SOURCES = set()


def ibkr_on() -> bool:
    if not _IBKR["checked"]:
        _IBKR["checked"] = True
        if os.environ.get("USE_IBKR", "1") != "0":
            try:
                import ibkr
                _IBKR["on"] = ibkr.available()
            except Exception:
                _IBKR["on"] = False
    return _IBKR["on"]


def _r(x, n=2):
    try:
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)
    except (TypeError, ValueError):
        return None


def _candle_unfinished(daily) -> bool:
    """True when the last daily bar is today's and the US market hasn't closed yet."""
    now = pd.Timestamp.now(tz="America/New_York")
    last = daily.index[-1]
    last_date = (last.tz_convert("America/New_York") if getattr(last, "tz", None) else last).date()
    return (last_date == now.date() and now.weekday() < 5
            and (9, 30) <= (now.hour, now.minute) < (16, 0))


def _get(ticker, period, interval):
    if ibkr_on():
        try:
            import ibkr
            df = ibkr.bars(ticker, period, interval)
            if df is not None and len(df):
                SOURCES.add("IBKR")
                return df
        except Exception as e:
            print(f"IBKR data failed for {ticker} {interval} ({e}); using Yahoo", file=sys.stderr)
    SOURCES.add("Yahoo Finance")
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
    over = s.halal_overrides()
    if ticker.upper() in over:
        out["auto_check"] = {"status": "fail", "reason": "non-compliant per the user's halal app (Hyssa): "
                             + (over[ticker.upper()] or "listed in halal_overrides.txt")}
        out["user_override"] = "NOT HALAL: the user's halal app rejects it; this overrides every ratio below"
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
    unfinished = _candle_unfinished(daily)
    if unfinished:                       # market open: today's candle isn't final yet
        live = {"price_now": _r(daily["Close"].iloc[-1]),
                "today_so_far": {"open": _r(daily["Open"].iloc[-1]), "high": _r(daily["High"].iloc[-1]),
                                 "low": _r(daily["Low"].iloc[-1]),
                                 "volume_so_far": int(daily["Volume"].iloc[-1])}}
        daily = daily.iloc[:-1]
        if hourly is not None and len(hourly):
            last = hourly.index[-1]
            now = pd.Timestamp.now(tz=last.tz or "America/New_York")
            if last + pd.Timedelta(hours=1) > now:
                hourly = hourly.iloc[:-1]    # the current hourly bar isn't finished either
    c = daily["Close"]
    price = float(c.iloc[-1])
    import indicators
    rsi = indicators.rsi(c)
    hi_d, lo_d = s.swing_points(daily, k=3)

    def zones(df, k, near=0.25):
        hi, lo = s.swing_points(df, k)
        lv = s.cluster_levels(hi + lo, s.LEVEL_TOLERANCE)
        lv = [x for x in lv if abs(x["price"] / price - 1) <= near]
        for x in lv:
            x["touches"] = s.distinct_touches(df, x)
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
    try:
        import candles
        out["candles_nison"] = {
            "patterns_last_5_days": [f"{p['date']}: {p['pattern']} ({p['kind']})" for p in candles.find_patterns(daily, 5)],
            "bullish_confirmation_at_key_level": candles.confirmation(daily),
            "rule": "Candle patterns are extra confirmation only: count them at a key level, on top of a strategy setup.",
        }
    except Exception as e:
        out["candles_nison"] = {"error": str(e)}
    out["indicators"] = {**(indicators.analyze(daily) or {"error": "not enough data"}),
                         "rule": "Extra confirmation only: indicators never make or cancel a setup."}
    try:
        import patterns
        out["chart_patterns"] = patterns.find(daily)
    except Exception as e:
        out["chart_patterns"] = {"error": str(e)}
    if unfinished:
        out["unfinished_candle"] = {
            **live,
            "note": "US market is open: today's candle is still forming. Strategies, zones and candle "
                    "patterns use the last FINISHED day; price_now is live. Re-check after the close "
                    "(02:00 Tashkent) before acting on a breakout or a candle pattern."}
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
    acct, held = None, None
    if ibkr_on():
        try:
            import ibkr
            acct = ibkr.account()
            held = next((x for x in ibkr.positions() if x["ticker"] == ticker), None)
        except Exception as e:
            print(f"IBKR account read failed ({e})", file=sys.stderr)
            acct = None
    if acct and acct["net_liquidation"]:
        out.update(sizing_from_account(price, p["sl"], acct, held))
    elif not s.CAPITAL:
        out["position_size_note"] = ("No capital set. Risk per share = "
                                     f"${price - p['sl']:.2f}; shares = (capital x 2%) / that, max 25% of capital.")
    return out


def sizing_from_account(price, sl, acct, held):
    """Position size from the real IBKR account: 2% rule, 25% per stock, keep 25% cash."""
    net, cash = acct["net_liquidation"], acct["cash"] or 0
    held_value = held["value"] if held else 0
    by_risk = math.floor(net * s.RISK_PER_TRADE / (price - sl)) if price > sl else 0
    by_25 = max(0, math.floor((net * s.MAX_POSITION - held_value) / price))
    by_cash = max(0, math.floor((cash - net * 0.25) / price))
    shares = max(0, min(by_risk, by_25, by_cash))
    limit = min((by_risk, "2% risk rule"), (by_25, "25% per-stock rule"), (by_cash, "keep 25% cash rule"))[1]
    return {
        "capital": round(net, 2), "capital_source": "IBKR account (net liquidation)",
        "cash": round(cash, 2), "cash_pct": acct["cash_pct"],
        "already_holding": held,
        "shares": shares, "cost": round(shares * price, 2),
        "shares_limited_by": limit if shares else "no room under your rules",
        "max_loss_at_stop": round(shares * (price - sl), 2),
    }


def portfolio() -> dict:
    if not ibkr_on():
        return {"error": "IB Gateway not reachable. Start IB Gateway and log in (see IBKR-SETUP.md)."}
    import ibkr
    acct, pos = ibkr.account(), ibkr.positions()
    warnings = []
    if acct["cash_pct"] is not None and acct["cash_pct"] < 25:
        warnings.append(f"Cash is {acct['cash_pct']}% — your rule keeps at least 25% in reserve")
    for p in pos:
        if p["weight_pct"] and p["weight_pct"] > 25:
            warnings.append(f"{p['ticker']} is {p['weight_pct']}% of the account — above your 25% limit")
    high_corr = []
    if len(pos) >= 2:
        closes = {}
        for p in pos:
            d = _get(p["ticker"], "1y", "1d")
            if d is not None:
                closes[p["ticker"]] = d["Close"]
        if len(closes) >= 2:
            import pandas as pd
            corr = pd.DataFrame(closes).pct_change().corr()
            tick = list(corr.columns)
            for i in range(len(tick)):
                for j in range(i + 1, len(tick)):
                    c = corr.iloc[i, j]
                    if c > 0.6:
                        high_corr.append({"pair": f"{tick[i]} / {tick[j]}", "correlation": _r(c)})
                        warnings.append(f"{tick[i]} and {tick[j]} move together (correlation {c:.2f} > 0.6)")
    return {"account": acct, "positions": pos, "high_correlation_pairs": high_corr,
            "rule_warnings": warnings or ["All positions within your 25% / cash / correlation rules"]}


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    if sys.argv[1].lower() == "portfolio":
        print(json.dumps({"portfolio": portfolio(), "data_source": sorted(SOURCES) or ["IBKR"]},
                         indent=1, ensure_ascii=False, default=str))
        return 0
    ticker = sys.argv[1].upper().replace(".", "-")
    section = sys.argv[2].lower() if len(sys.argv) > 2 else "all"
    out = {"ticker": ticker}
    if section in ("halal", "all"):
        out["halal"] = halal(ticker)
    if section in ("fundamental", "all"):
        import fundamentals
        out["fundamental"] = fundamentals.fetch(ticker)
    if section == "swing":
        import fundamentals
        out["swing_check"] = fundamentals.swing_check(fundamentals.fetch(ticker))
    if section in ("technical", "all"):
        out["technical"] = technical(ticker)
    if section in ("risk", "all"):
        out["risk"] = risk(ticker)
    out["data_source"] = sorted(SOURCES)
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
