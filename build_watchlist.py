"""Rebuild watchlist.txt from every common stock listed on Nasdaq and the NYSE.

    python build_watchlist.py            # rebuild (keeps every ticker already in watchlist.txt)
    python build_watchlist.py --dry-run  # only print the counts

Steps:
  1. official symbol lists from nasdaqtrader.com (all Nasdaq + NYSE listings)
  2. drop ETFs, test issues, warrants, units, rights, preferred shares, notes,
     and Nasdaq companies that are behind on their filings
  3. liquidity: last close >= MIN_PRICE and 50-day average dollar volume >= MIN_DOLLAR_VOLUME
     (thin stocks give false signals and wide spreads)
Stocks that failed halal on BUSINESS ACTIVITY (in halal_cache.json) are left out for good.
The ratio-based halal filter is applied by scanner.py on every run (ratios change each quarter).
"""
import io
import sys
import urllib.request
from pathlib import Path

import pandas as pd

WATCHLIST_FILE = "watchlist.txt"
HALAL_CACHE_FILE = "halal_cache.json"
MIN_PRICE = 10.0                  # dollars
MIN_DOLLAR_VOLUME = 20_000_000    # 50-day average of close x volume
EXCHANGES = {"N"}                 # in otherlisted.txt: N = NYSE (A = NYSE American, P = NYSE Arca: skipped)
SOURCES = {
    "nasdaq": "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt",
    "other": "https://www.nasdaqtrader.com/dynamic/symdir/otherlisted.txt",
}
BAD_NAME_WORDS = ("warrant", "right", " unit", "units", "preferred", "preference", "notes due",
                  "debenture", "% ", "subordinated", "fixed-to-floating", "fixed rate", "trust pref",
                  "contingent value", "when issued", "acquisition corp")


def fetch(url: str) -> pd.DataFrame:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    text = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if not ln.startswith("File Creation Time")]
    return pd.read_csv(io.StringIO("\n".join(lines)), sep="|", dtype=str).fillna("")


def listed_common_stocks() -> list[str]:
    nq = fetch(SOURCES["nasdaq"])
    nq = nq[(nq["ETF"] == "N") & (nq["Test Issue"] == "N") & (nq["Financial Status"] == "N")]
    ot = fetch(SOURCES["other"])
    ot = ot[(ot["ETF"] == "N") & (ot["Test Issue"] == "N") & (ot["Exchange"].isin(EXCHANGES))]
    rows = [(s, n) for s, n in zip(nq["Symbol"], nq["Security Name"])]
    rows += [(s, n) for s, n in zip(ot["ACT Symbol"], ot["Security Name"])]
    out = []
    for sym, name in rows:
        low = name.lower()
        if any(w in low for w in BAD_NAME_WORDS):
            continue
        if any(c in sym for c in "$=^+#"):           # preferred / when-issued / special classes
            continue
        sym = sym.replace(".", "-")                    # BRK.B -> BRK-B (Yahoo style)
        if not sym.replace("-", "").isalpha() or len(sym) > 6:
            continue
        out.append(sym)
    return sorted(set(out))


def liquid(tickers: list[str], chunk: int = 200) -> list[str]:
    import yfinance as yf
    keep = []
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        print(f"  liquidity: {i + len(part)}/{len(tickers)}", file=sys.stderr, flush=True)
        raw = yf.download(part, period="3mo", interval="1d", group_by="ticker",
                          auto_adjust=True, threads=True, progress=False)
        if raw is None or raw.empty:
            continue
        for t in part:
            try:
                df = raw[t].dropna()
            except KeyError:
                continue
            if len(df) < 40:
                continue
            dollar_vol = (df["Close"] * df["Volume"]).tail(50).mean()
            if df["Close"].iloc[-1] >= MIN_PRICE and dollar_vol >= MIN_DOLLAR_VOLUME:
                keep.append(t)
    return keep


def business_fails() -> set[str]:
    """Stocks that failed halal on business activity (banks, insurance, alcohol…): these never
    become halal, so they stay off the list. Ratio failures are kept: ratios change each quarter."""
    import json
    p = Path(HALAL_CACHE_FILE)
    if not p.exists():
        return set()
    cache = json.loads(p.read_text())
    return {t for t, v in cache.items() if v.get("status") == "fail" and "industry:" in v.get("reason", "")}


def main():
    dry = "--dry-run" in sys.argv
    current = [ln.strip() for ln in Path(WATCHLIST_FILE).read_text().splitlines() if ln.strip()]
    stocks = listed_common_stocks()
    print(f"Nasdaq + NYSE common stocks: {len(stocks)}")
    keep = liquid(stocks)
    print(f"Liquid (price >= ${MIN_PRICE:.0f}, avg dollar volume >= ${MIN_DOLLAR_VOLUME / 1e6:.0f}M): {len(keep)}")
    final = sorted((set(keep) | set(current)) - business_fails())
    print(f"New watchlist: {len(final)} ({len(final) - len(current):+d} vs the current {len(current)})")
    if not dry:
        Path(WATCHLIST_FILE).write_text("\n".join(final) + "\n")
        print(f"Wrote {WATCHLIST_FILE}")


if __name__ == "__main__":
    main()
