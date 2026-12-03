"""
READ-ONLY connection to Interactive Brokers.

Reads your account (cash, net value), your positions and price history from
IB Gateway / TWS running on your Mac. It can NOT trade:
  - it connects with readonly=True,
  - there is no order code anywhere in this project,
  - and you also tick "Read-Only API" in IB Gateway (see IBKR-SETUP.md).

    python ibkr.py              # test: prints account + positions
    python ibkr.py NVDA         # test: also prints the last 5 daily bars of NVDA

Ports: 4002 = IB Gateway paper (default) · 4001 = IB Gateway live
       7497 = TWS paper · 7496 = TWS live
"""

from __future__ import annotations

import json
import os
import sys

import pandas as pd

IB_HOST = os.environ.get("IB_HOST", "127.0.0.1")
IB_PORT = int(os.environ.get("IB_PORT", "4002"))
IB_CLIENT_ID = int(os.environ.get("IB_CLIENT_ID", "17"))
IB_TIMEOUT = 8

# yfinance-style request  ->  IBKR duration / bar size
_BARS = {
    ("2y", "1d"): ("2 Y", "1 day"),
    ("1y", "1d"): ("1 Y", "1 day"),
    ("5y", "1wk"): ("5 Y", "1 week"),
    ("6mo", "60m"): ("3 M", "1 hour"),
}

_ib = None


def connect():
    """Connect once (read-only) and reuse the connection. Raises if Gateway isn't running."""
    global _ib
    if _ib is not None and _ib.isConnected():
        return _ib
    from ib_async import IB
    ib = IB()
    ib.connect(IB_HOST, IB_PORT, clientId=IB_CLIENT_ID, timeout=IB_TIMEOUT, readonly=True)
    _ib = ib
    return ib


def available() -> bool:
    try:
        connect()
        return True
    except Exception:
        return False


def _ib_symbol(ticker: str) -> str:
    return ticker.upper().replace("-", " ")        # BRK-B -> "BRK B"


def _yf_symbol(symbol: str) -> str:
    return symbol.upper().replace(" ", "-")


def account() -> dict:
    """Cash, net liquidation value, and how much is invested."""
    ib = connect()
    vals = {}
    for v in ib.accountSummary():
        if v.currency in ("USD", "BASE", "") and v.tag in (
                "NetLiquidation", "TotalCashValue", "GrossPositionValue",
                "AvailableFunds", "AccountType"):
            vals.setdefault(v.tag, v.value)
    num = lambda k: float(vals[k]) if vals.get(k) not in (None, "") else None  # noqa: E731
    net = num("NetLiquidation")
    cash = num("TotalCashValue")
    return {
        "account_type": vals.get("AccountType"),
        "net_liquidation": net,
        "cash": cash,
        "invested": num("GrossPositionValue"),
        "cash_pct": round(cash / net * 100, 1) if net and cash is not None else None,
    }


def positions() -> list[dict]:
    """Stocks you hold, with value and weight in the account."""
    ib = connect()
    net = account()["net_liquidation"] or 0
    out = []
    for p in ib.portfolio():
        if p.contract.secType != "STK" or not p.position:
            continue
        out.append({
            "ticker": _yf_symbol(p.contract.symbol),
            "shares": p.position,
            "avg_cost": round(p.averageCost, 2),
            "price": round(p.marketPrice, 2),
            "value": round(p.marketValue, 2),
            "weight_pct": round(p.marketValue / net * 100, 1) if net else None,
            "unrealized_pnl": round(p.unrealizedPNL, 2),
        })
    return sorted(out, key=lambda x: -x["value"])


def bars(ticker: str, period: str, interval: str) -> pd.DataFrame | None:
    """Price history from IBKR in the same shape as the scanner uses (Open/High/Low/Close/Volume)."""
    if (period, interval) not in _BARS:
        return None
    from ib_async import Stock
    ib = connect()
    contract = Stock(_ib_symbol(ticker), "SMART", "USD")
    if not ib.qualifyContracts(contract):
        return None
    duration, size = _BARS[(period, interval)]
    data = ib.reqHistoricalData(contract, endDateTime="", durationStr=duration,
                                barSizeSetting=size, whatToShow="TRADES",
                                useRTH=True, formatDate=1, timeout=60)
    if not data:
        return None
    df = pd.DataFrame([{"Date": b.date, "Open": b.open, "High": b.high, "Low": b.low,
                        "Close": b.close, "Volume": float(b.volume)} for b in data])
    df.index = pd.to_datetime(df.pop("Date"), utc=True).dt.tz_convert("America/New_York")
    return df


def disconnect():
    global _ib
    if _ib is not None:
        _ib.disconnect()
        _ib = None


if __name__ == "__main__":
    try:
        connect()
    except Exception as e:
        print(f"❌ Can't connect to IB Gateway on {IB_HOST}:{IB_PORT} — {e}\n"
              "Is IB Gateway running and logged in, with the API enabled? See IBKR-SETUP.md.")
        sys.exit(1)
    print(f"✅ Connected (read-only) to {IB_HOST}:{IB_PORT}")
    print(json.dumps({"account": account(), "positions": positions()}, indent=1))
    if len(sys.argv) > 1:
        df = bars(sys.argv[1], "1y", "1d")
        print(df.tail() if df is not None else "no price data (market data subscription?)")
    disconnect()
