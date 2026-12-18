"""
Fundamental analysis by YOUR rules (Notion → Trading → Fundamental analysis), improved:

  1. Sector-relative: every metric gets your fixed rule AND a comparison with the median of its
     sector/industry peers (from the ~1,640-stock cache). The final rating is the average of both,
     so tech isn't punished for always "looking expensive" and energy for "low" margins.
  2. Weighted categories: overlapping metrics (P/E, P/S, P/B, P/CF…) share ONE category score.
  3. Growth uses the 3-year growth rate (CAGR) and how consistent it was, not one noisy year.
  4. Added (not in your notes): free cash flow margin, FCF yield and share dilution.
  5. Two modes:  long-term (score decides)  ·  swing (fundamentals only filter out weak companies)
     plus an earnings-date warning: earnings can gap a stock past your stop overnight.

    python fundamentals.py NVDA
"""

from __future__ import annotations

import datetime as dt
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# name: (category, unit, direction, good, bad)   direction "high": > good ✅, < bad ❌ · "low": < good ✅, > bad ❌
RULES = {
    "Revenue growth":    ("Growth", "%", "high", 10, 5),
    "EPS growth":        ("Growth", "%", "high", 10, 5),
    "P/E":               ("Valuation", "x", "low", 15, 20),
    "P/S":               ("Valuation", "x", "low", 1, 2),
    "P/B":               ("Valuation", "x", "low", 1.2, 3),
    "P/CF":              ("Valuation", "x", "low", 10, 20),
    "PEG":               ("Valuation", "x", "low", 1, 2),
    "FCF yield":         ("Valuation", "%", "high", 5, 2),
    "Gross margin":      ("Profitability", "%", "high", 40, 30),
    "Operating margin":  ("Profitability", "%", "high", 20, 10),
    "Net margin":        ("Profitability", "%", "high", 15, 5),
    "Current ratio":     ("Health", "x", "high", 1.5, 1),
    "Quick ratio":       ("Health", "x", "high", 1, 1),
    "Cash ratio":        ("Health", "x", "high", 1, 0.5),
    "Debt/Equity":       ("Health", "x", "low", 1, 2),
    "Debt/Assets":       ("Health", "x", "low", 0.3, 0.5),
    "Interest coverage": ("Health", "x", "high", 2, 1),
    "ROA":               ("Efficiency", "%", "high", 5, 3),
    "ROE":               ("Efficiency", "%", "high", 15, 5),
    "ROIC":              ("Efficiency", "%", "high", 10, 2),
    "FCF margin":        ("Cash & shareholders", "%", "high", 15, 5),
    "Share dilution":    ("Cash & shareholders", "%", "low", 0, 2),
}
ADDED = {"FCF yield", "FCF margin", "Share dilution"}           # not in the user's notes
WEIGHTS = {"Growth": 25, "Profitability": 20, "Valuation": 15, "Health": 15, "Efficiency": 15,
           "Cash & shareholders": 10}
CATEGORIES = tuple(WEIGHTS)

# metrics compared with peers: metric -> (cache field, multiplier to our unit)
PEER = {"P/E": ("trailingPE", 1), "P/S": ("priceToSalesTrailing12Months", 1), "P/B": ("priceToBook", 1),
        "Gross margin": ("grossMargins", 100), "Operating margin": ("operatingMargins", 100),
        "Net margin": ("profitMargins", 100), "ROE": ("returnOnEquity", 100), "ROA": ("returnOnAssets", 100),
        "Revenue growth": ("revenueGrowth", 100), "FCF margin": (None, 100)}
MIN_PEERS = 5
EARNINGS_WARN_DAYS = 14


def _num(x):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else x
    except (TypeError, ValueError):
        return None


def _r(x, n=2):
    return None if x is None else round(x, n)


def rate_abs(name, v):
    if v is None:
        return None
    _, _, d, good, bad = RULES[name]
    if d == "high":
        return 2 if v > good else 0 if v < bad else 1
    return 2 if v < good else 0 if v > bad else 1


def rate_rel(name, v, median):
    """vs peers: 20% better than the median = good, 20% worse = bad."""
    if v is None or median is None or median <= 0 or v <= 0:
        return None
    r = v / median
    if RULES[name][2] == "high":
        return 2 if r > 1.2 else 0 if r < 0.8 else 1
    return 2 if r < 0.8 else 0 if r > 1.2 else 1


def _row(df, *names, col=0):
    if df is None or getattr(df, "empty", True):
        return None
    for n in names:
        if n in df.index:
            try:
                return _num(df.loc[n].iloc[col])
            except IndexError:
                return None
    return None


def _series(df, *names):
    """All yearly values of a statement row, newest first, skipping blanks."""
    if df is None or getattr(df, "empty", True):
        return []
    for n in names:
        if n in df.index:
            return [v for v in (_num(x) for x in df.loc[n].tolist()) if v is not None]
    return []


def _div(a, b, pct=False):
    if a is None or b in (None, 0):
        return None
    return a / b * (100 if pct else 1)


def growth(values):
    """(CAGR over up to 3 years, 1-year growth, 'n/m years up') from newest-first values."""
    if len(values) < 2:
        return None, None, None
    one = (values[0] / values[1] - 1) * 100 if values[1] > 0 else None
    span = min(3, len(values) - 1)
    new, old = values[0], values[span]
    cagr = ((new / old) ** (1 / span) - 1) * 100 if new > 0 and old > 0 else None
    ups = sum(1 for k in range(span) if values[k] > values[k + 1])
    return cagr, one, f"{ups}/{span} years up"


# ─────────────────────────────── sector benchmarks ───────────────────────────────

def benchmarks(sector, industry, exclude=None, cache_file=None) -> dict:
    """Median of each metric among cached peers: same industry if ≥5 peers, else same sector."""
    f = Path(cache_file) if cache_file else ROOT / "halal_cache.json"
    if not f.exists() or not sector:
        return {}
    peers = [(t, v["fund"]) for t, v in json.loads(f.read_text()).items()
             if isinstance(v.get("fund"), dict) and t != exclude]
    group, level = [p for t, p in peers if industry and p.get("industry") == industry], industry
    if len(group) < MIN_PEERS:
        group, level = [p for t, p in peers if p.get("sector") == sector], sector
    if len(group) < MIN_PEERS:
        return {}
    med = {"_group": level, "_peers": len(group)}
    for metric, (field, mult) in PEER.items():
        if field is None:              # FCF margin = freeCashflow / totalRevenue
            vals = [_num(p.get("freeCashflow")) / _num(p.get("totalRevenue")) * mult
                    for p in group if _num(p.get("freeCashflow")) is not None and _num(p.get("totalRevenue"))]
        else:
            vals = [_num(p.get(field)) * mult for p in group if _num(p.get(field)) is not None]
        if metric in ("P/E", "P/S", "P/B"):
            vals = [v for v in vals if 0 < v < 500]          # drop losses and nonsense outliers
        if len(vals) >= MIN_PEERS:
            med[metric] = round(statistics.median(vals), 2)
    return med


# ─────────────────────────────── main calculation ───────────────────────────────

def compute(info: dict, inc=None, bal=None, cf=None, bench=None, today=None) -> dict:
    today = today or dt.date.today()
    i = lambda k: _num(info.get(k))  # noqa: E731
    mcap = i("marketCap")
    revenue = _row(inc, "Total Revenue") or i("totalRevenue")
    net = _row(inc, "Net Income", "Net Income Common Stockholders") or i("netIncomeToCommon")
    equity = _row(bal, "Stockholders Equity", "Total Equity Gross Minority Interest", "Common Stock Equity")
    assets = _row(bal, "Total Assets")
    debt = _row(bal, "Total Debt") or i("totalDebt")
    cur_assets, cur_liab = _row(bal, "Current Assets"), _row(bal, "Current Liabilities")
    inventory = _row(bal, "Inventory") or 0
    cash = _row(bal, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
    op_cf = _row(cf, "Operating Cash Flow") or i("operatingCashflow")
    capex = _row(cf, "Capital Expenditure")
    fcf = _row(cf, "Free Cash Flow")
    if fcf is None and op_cf is not None and capex is not None:
        fcf = op_cf - abs(capex)
    if fcf is None:
        fcf = i("freeCashflow")
    ebitda = _row(inc, "EBITDA", "Normalized EBITDA") or i("ebitda")
    interest = _row(inc, "Interest Expense", "Interest Expense Non Operating")
    ebit = _row(inc, "EBIT", "Operating Income")
    tax_rate = _row(inc, "Tax Rate For Calcs")
    invested = _row(bal, "Invested Capital") or ((debt or 0) + equity if equity else None)

    rev_cagr, rev_1y, rev_cons = growth(_series(inc, "Total Revenue"))
    eps_cagr, eps_1y, eps_cons = growth(_series(inc, "Diluted EPS", "Basic EPS"))
    rev_g = rev_cagr if rev_cagr is not None else rev_1y
    if rev_g is None and i("revenueGrowth") is not None:
        rev_g = i("revenueGrowth") * 100
    eps_g = eps_cagr if eps_cagr is not None else eps_1y
    if eps_g is None and i("earningsGrowth") is not None:
        eps_g = i("earningsGrowth") * 100
    shares = _series(inc, "Diluted Average Shares", "Basic Average Shares")
    dilution = (shares[0] / shares[1] - 1) * 100 if len(shares) >= 2 and shares[1] > 0 else None
    pe = i("trailingPE") or _div(mcap, net if net and net > 0 else None)

    m = {
        "Revenue growth": rev_g, "EPS growth": eps_g,
        "P/E": pe if pe and pe > 0 else None,
        "P/S": i("priceToSalesTrailing12Months") or _div(mcap, revenue),
        "P/B": i("priceToBook") or _div(mcap, equity if equity and equity > 0 else None),
        "P/CF": _div(mcap, op_cf if op_cf and op_cf > 0 else None),
        "PEG": (pe / eps_g) if pe and eps_g and eps_g > 0 else None,
        "FCF yield": _div(fcf, mcap, pct=True),
        "Gross margin": i("grossMargins") * 100 if i("grossMargins") is not None
        else _div(_row(inc, "Gross Profit"), revenue, pct=True),
        "Operating margin": i("operatingMargins") * 100 if i("operatingMargins") is not None
        else _div(_row(inc, "Operating Income"), revenue, pct=True),
        "Net margin": i("profitMargins") * 100 if i("profitMargins") is not None else _div(net, revenue, pct=True),
        "Current ratio": i("currentRatio") or _div(cur_assets, cur_liab),
        "Quick ratio": i("quickRatio") or _div((cur_assets - inventory) if cur_assets else None, cur_liab),
        "Cash ratio": _div(cash, cur_liab),
        "Debt/Equity": _div(debt, equity) if equity and equity > 0
        else (i("debtToEquity") / 100 if i("debtToEquity") is not None else None),
        "Debt/Assets": _div(debt, assets),
        "Interest coverage": _div(ebitda, abs(interest) if interest else None),
        "ROA": i("returnOnAssets") * 100 if i("returnOnAssets") is not None else _div(net, assets, pct=True),
        "ROE": i("returnOnEquity") * 100 if i("returnOnEquity") is not None else _div(net, equity, pct=True),
        "ROIC": _div(ebit * (1 - (tax_rate if tax_rate is not None else 0.21)) if ebit else None, invested, pct=True),
        "FCF margin": _div(fcf, revenue, pct=True),
        "Share dilution": dilution,
    }

    bench = bench or {}
    metrics, cats = {}, {c: [] for c in CATEGORIES}
    for name, v in m.items():
        cat, unit = RULES[name][0], RULES[name][1]
        a = rate_abs(name, v)
        rel = rate_rel(name, v, bench.get(name)) if name in PEER else None
        final = None if a is None else (a if rel is None else (a + rel) / 2)
        words = ("✅ cheap", "🟡 fair", "❌ expensive") if cat == "Valuation" else ("✅ good", "🟡 average", "❌ bad")

        def lab(r):
            return None if r is None else words[0] if r >= 1.5 else words[1] if r >= 0.75 else words[2]
        metrics[name] = {"value": _r(v), "unit": unit, "your_rule": lab(a), "vs_peers": lab(rel),
                         "peer_median": bench.get(name), "rating": lab(final),
                         **({"source": "added by Claude (not in your notes)"} if name in ADDED else {})}
        if final is not None:
            cats[cat].append(final)
    metrics["Revenue growth"]["detail"] = {"cagr_3y": _r(rev_cagr), "last_year": _r(rev_1y), "consistency": rev_cons}
    metrics["EPS growth"]["detail"] = {"cagr_3y": _r(eps_cagr), "last_year": _r(eps_1y), "consistency": eps_cons}

    cat_scores = {c: (round(sum(v) / (2 * len(v)) * 100) if v else None) for c, v in cats.items()}
    avail = {c: sc for c, sc in cat_scores.items() if sc is not None}
    score = round(sum(sc * WEIGHTS[c] for c, sc in avail.items()) / sum(WEIGHTS[c] for c in avail)) if avail else None

    nxt, days = _earnings(info, today)
    return {
        "score": score,
        "verdict_long_term": None if score is None else
        "STRONG ✅" if score >= 65 else "MIXED 🟡" if score >= 45 else "WEAK ❌",
        "swing_filter": None if score is None else "PASS ✅" if score >= 45 else "AVOID ❌ weak company",
        "category_scores": cat_scores, "weights": WEIGHTS, "metrics": metrics,
        "peers": {"group": bench.get("_group"), "count": bench.get("_peers")} if bench else
        "no peer data yet (the next full scan collects it)",
        "next_earnings": str(nxt) if nxt else None, "days_to_earnings": days,
        "earnings_warning": (f"⚠️ earnings in {days} day(s) ({nxt}): the price can gap past your stop"
                             if days is not None and 0 <= days <= EARNINGS_WARN_DAYS else None),
        "forward_pe": _r(i("forwardPE")),
        "missing": [n for n, v in m.items() if v is None],
        "sector": info.get("sector"), "industry": info.get("industry"),
        "how_to_read": "rating = average of your fixed rule and the comparison with sector peers; "
                       "long-term: the score decides · swing: only avoid WEAK companies and earnings week",
    }


def _earnings(info, today):
    ts = info.get("earningsTimestampStart") or info.get("earningsTimestamp")
    if not isinstance(ts, (int, float)) or ts <= 0:
        return None, None
    d = dt.datetime.fromtimestamp(ts, dt.timezone.utc).date()
    return d, (d - today).days


def fetch(ticker: str) -> dict:
    import yfinance as yf
    t = yf.Ticker(ticker)
    info = t.info or {}

    def safe(attr):
        try:
            return getattr(t, attr)
        except Exception:
            return None
    bench = benchmarks(info.get("sector"), info.get("industry"), exclude=ticker)
    res = compute(info, safe("income_stmt"), safe("balance_sheet"), safe("cashflow"), bench)
    res.update(ticker=ticker, name=info.get("longName"))
    return res


def next_earnings(ticker: str):
    """(date, days from today) of the next earnings report, or (None, None)."""
    import yfinance as yf
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception:
        return None, None
    return _earnings(info, dt.date.today())


def swing_check(res: dict) -> dict:
    """The short fundamental check for a swing trade: avoid weak companies and earnings week.
    No valuation, no peers: for a trade of days or weeks the chart decides."""
    if not res or res.get("score") is None:
        return {"swing_filter": "no data (check manually)", "red_flags": [], "earnings_warning": None}
    m = res.get("metrics", {})

    def val(name):
        return (m.get(name) or {}).get("value")

    flags = []
    if (v := val("Net margin")) is not None and v < 0:
        flags.append(f"losing money (net margin {v}%)")
    if (v := val("Debt/Equity")) is not None and v > 2:
        flags.append(f"heavy debt (Debt/Equity {v})")
    if (v := val("Interest coverage")) is not None and v < 1:
        flags.append(f"can't cover interest (coverage {v})")
    if (v := val("Current ratio")) is not None and v < 1:
        flags.append(f"short of cash for bills (current ratio {v})")
    if (v := (m.get("Revenue growth") or {}).get("detail", {}).get("last_year")) is not None and v < -10:
        flags.append(f"revenue shrinking ({v}% last year)")
    weak = res["score"] < 45 or len(flags) >= 2
    return {
        "swing_filter": "AVOID ❌ weak company" if weak else "PASS ✅",
        "score": res["score"],
        "red_flags": flags,
        "next_earnings": res.get("next_earnings"),
        "days_to_earnings": res.get("days_to_earnings"),
        "earnings_warning": res.get("earnings_warning"),
    }


def short(res: dict, mode: str = "long") -> str:
    if not res or res.get("score") is None:
        return "Fundamentals: no data"
    v = res["swing_filter"] if mode == "swing" else res["verdict_long_term"]
    return f"Fundamentals {res['score']}/100 {v}"


if __name__ == "__main__":
    t = (sys.argv[1] if len(sys.argv) > 1 else "NVDA").upper().replace(".", "-")
    print(json.dumps(fetch(t), indent=1, ensure_ascii=False, default=str))
