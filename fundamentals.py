"""
Fundamental analysis by YOUR rules (Notion → Trading → Fundamental analysis).

Every metric is rated  ✅ good (2) · 🟡 average (1) · ❌ bad (0)  with your thresholds, grouped into
5 categories, and summed into a score out of 100.

    python fundamentals.py NVDA

Categories and rules
  Growth       Revenue growth, EPS growth            >10% good · 5–10% average · <5% bad
  Valuation    P/E   <15 cheap · 15–20 normal · >20 expensive
               P/S   <1 · 1–2 · >2          P/B  <1.2 · 1.2–3 · >3
               P/CF  <10 · 10–20 · >20      PEG  <1 · 1–2 · >2  (P/E ÷ EPS growth %)
  Profitability Gross margin >40 · 30–40 · <30%   Operating >20 · 10–20 · <10%   Net >15 · 5–15 · <5%
  Health       Current ratio >1.5 · 1–1.5 · <1    Quick ratio >1 · <1    Cash ratio >1 · 0.5–1 · <0.5
               Debt/Equity <1 · 1–2 · >2           Debt/Assets <0.3 · 0.3–0.5 · >0.5
               Interest coverage (EBITDA / interest) >2 · 1–2 · <1
  Efficiency   ROA >5 · 3–5 · <3%    ROE >15 · 5–15 · <5%    ROIC >10 · 2–10 · <2%
               (your notes: also compare with same-industry peers and the company's own history)
"""

from __future__ import annotations

import json
import math
import sys

# name: (category, unit, direction, good_threshold, bad_threshold)
#   direction "high": >= good → good, < bad → bad, else average
#   direction "low":  <= good → good, > bad → bad, else average
RULES = {
    "Revenue growth":    ("Growth", "%", "high", 10, 5),
    "EPS growth":        ("Growth", "%", "high", 10, 5),
    "P/E":               ("Valuation", "x", "low", 15, 20),
    "P/S":               ("Valuation", "x", "low", 1, 2),
    "P/B":               ("Valuation", "x", "low", 1.2, 3),
    "P/CF":              ("Valuation", "x", "low", 10, 20),
    "PEG":               ("Valuation", "x", "low", 1, 2),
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
}
CATEGORIES = ("Growth", "Valuation", "Profitability", "Health", "Efficiency")
LABEL = {2: "✅ good", 1: "🟡 average", 0: "❌ bad"}
VAL_LABEL = {2: "✅ cheap", 1: "🟡 normal", 0: "❌ expensive"}


def rate(name: str, v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    _, _, d, good, bad = RULES[name]
    if d == "high":
        return 2 if v > good else 0 if v < bad else 1
    return 2 if v < good else 0 if v > bad else 1


def _num(x):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else x
    except (TypeError, ValueError):
        return None


def _row(df, *names, col=0):
    """First available row of a yfinance statement (columns = periods, newest first)."""
    if df is None or getattr(df, "empty", True):
        return None
    for n in names:
        if n in df.index:
            try:
                return _num(df.loc[n].iloc[col])
            except IndexError:
                return None
    return None


def _div(a, b, pct=False):
    if a is None or b in (None, 0):
        return None
    return a / b * (100 if pct else 1)


def _growth(df, *names):
    new, old = _row(df, *names, col=0), _row(df, *names, col=1)
    if new is None or old in (None, 0):
        return None
    return (new / old - 1) * 100 * (1 if old > 0 else -1)


def compute(info: dict, inc=None, bal=None, cf=None) -> dict:
    """Pure calculation: yfinance-style info + statements → metrics, ratings and score."""
    i = lambda k: _num(info.get(k))  # noqa: E731
    mcap = i("marketCap")
    revenue = _row(inc, "Total Revenue") or i("totalRevenue")
    net = _row(inc, "Net Income", "Net Income Common Stockholders") or i("netIncomeToCommon")
    equity = _row(bal, "Stockholders Equity", "Total Equity Gross Minority Interest", "Common Stock Equity")
    assets = _row(bal, "Total Assets")
    debt = _row(bal, "Total Debt") or i("totalDebt")
    cur_assets = _row(bal, "Current Assets")
    cur_liab = _row(bal, "Current Liabilities")
    inventory = _row(bal, "Inventory") or 0
    cash = _row(bal, "Cash And Cash Equivalents", "Cash Cash Equivalents And Short Term Investments")
    op_cf = _row(cf, "Operating Cash Flow") or i("operatingCashflow")
    ebitda = _row(inc, "EBITDA", "Normalized EBITDA") or i("ebitda")
    interest = _row(inc, "Interest Expense", "Interest Expense Non Operating")
    ebit = _row(inc, "EBIT", "Operating Income")
    tax_rate = _row(inc, "Tax Rate For Calcs")
    invested = _row(bal, "Invested Capital") or ((debt or 0) + equity if equity else None)

    rev_g = _growth(inc, "Total Revenue")
    if rev_g is None and i("revenueGrowth") is not None:
        rev_g = i("revenueGrowth") * 100
    eps_g = _growth(inc, "Diluted EPS", "Basic EPS")
    if eps_g is None and i("earningsGrowth") is not None:
        eps_g = i("earningsGrowth") * 100
    pe = i("trailingPE") or _div(mcap, net if net and net > 0 else None)

    m = {
        "Revenue growth": rev_g,
        "EPS growth": eps_g,
        "P/E": pe if pe and pe > 0 else None,
        "P/S": i("priceToSalesTrailing12Months") or _div(mcap, revenue),
        "P/B": i("priceToBook") or _div(mcap, equity if equity and equity > 0 else None),
        "P/CF": _div(mcap, op_cf if op_cf and op_cf > 0 else None),
        "PEG": (pe / eps_g) if pe and eps_g and eps_g > 0 else None,
        "Gross margin": (i("grossMargins") * 100) if i("grossMargins") is not None else
                        _div(_row(inc, "Gross Profit"), revenue, pct=True),
        "Operating margin": (i("operatingMargins") * 100) if i("operatingMargins") is not None else
                            _div(_row(inc, "Operating Income"), revenue, pct=True),
        "Net margin": (i("profitMargins") * 100) if i("profitMargins") is not None else _div(net, revenue, pct=True),
        "Current ratio": i("currentRatio") or _div(cur_assets, cur_liab),
        "Quick ratio": i("quickRatio") or _div((cur_assets - inventory) if cur_assets else None, cur_liab),
        "Cash ratio": _div(cash, cur_liab),
        "Debt/Equity": _div(debt, equity if equity and equity > 0 else None)
                       if equity else ((i("debtToEquity") / 100) if i("debtToEquity") is not None else None),
        "Debt/Assets": _div(debt, assets),
        "Interest coverage": _div(ebitda, abs(interest) if interest else None),
        "ROA": (i("returnOnAssets") * 100) if i("returnOnAssets") is not None else _div(net, assets, pct=True),
        "ROE": (i("returnOnEquity") * 100) if i("returnOnEquity") is not None else _div(net, equity, pct=True),
        "ROIC": _div(ebit * (1 - (tax_rate if tax_rate is not None else 0.21)) if ebit else None,
                     invested, pct=True),
    }

    metrics, cats = {}, {c: [] for c in CATEGORIES}
    for name, v in m.items():
        cat, unit = RULES[name][0], RULES[name][1]
        r = rate(name, v)
        metrics[name] = {"value": None if v is None else round(v, 2), "unit": unit,
                         "rating": None if r is None else (VAL_LABEL if cat == "Valuation" else LABEL)[r]}
        if r is not None:
            cats[cat].append(r)
    cat_scores = {c: (round(sum(v) / (2 * len(v)) * 100) if v else None) for c, v in cats.items()}
    rated = [r for v in cats.values() for r in v]
    score = round(sum(rated) / (2 * len(rated)) * 100) if rated else None
    verdict = (None if score is None else "STRONG ✅" if score >= 65 else "MIXED 🟡" if score >= 45 else "WEAK ❌")
    missing = [n for n, v in m.items() if v is None]
    return {"score": score, "verdict": verdict, "category_scores": cat_scores, "metrics": metrics,
            "missing": missing, "sector": info.get("sector"), "industry": info.get("industry"),
            "note": "Your notes: compare ROA/ROE/ROIC with same-industry peers and the company's own history."}


def fetch(ticker: str) -> dict:
    import yfinance as yf
    t = yf.Ticker(ticker)
    info = t.info or {}

    def safe(attr):
        try:
            return getattr(t, attr)
        except Exception:
            return None
    res = compute(info, safe("income_stmt"), safe("balance_sheet"), safe("cashflow"))
    res["ticker"] = ticker
    res["name"] = info.get("longName")
    return res


def short(res: dict) -> str:
    """One line for reports/Telegram, e.g. 'Fundamentals 72/100 STRONG ✅ (Growth 100 · Valuation 20 …)'."""
    if not res or res.get("score") is None:
        return "Fundamentals: no data"
    cs = " · ".join(f"{c} {v}" for c, v in res["category_scores"].items() if v is not None)
    return f"Fundamentals {res['score']}/100 {res['verdict']} ({cs})"


if __name__ == "__main__":
    t = (sys.argv[1] if len(sys.argv) > 1 else "NVDA").upper().replace(".", "-")
    print(json.dumps(fetch(t), indent=1, ensure_ascii=False))
