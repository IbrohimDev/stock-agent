#!/usr/bin/env python3
"""
Trade Watchlist: which stock, at what price, and when. Stored in this repo
(trades.csv, with a readable table in TRADES.md) and checked every weekday by the GitHub scan.

    python watchlist.py                          # daily: check prices, add today's scan matches, alert on Telegram
    python watchlist.py show                     # print the active list
    python watchlist.py add NVDA [ENTRY]         # watch a stock yourself (entry = last close if omitted)
    python watchlist.py bought NVDA PRICE [SHARES] [YYYY-MM-DD]
    python watchlist.py close NVDA [PRICE]       # you sold it
    python watchlist.py cancel NVDA              # stop watching

Status flow:
    Watching ──price reaches Entry──► Entry hit ──"bought"──► Bought
       ├─ falls to Stop first ► Cancelled          ├─ reaches Take profit 1 ► SELL: target   (Telegram)
       └─ 14 days pass ───────► Cancelled          └─ falls to Stop loss ───► SELL: stop     (Telegram)
    After you sell: "close" ► Closed (P/L recorded)

Only tracks and alerts. It never places trades: every buy and sell is your decision.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import scanner as s

ROOT = Path(__file__).resolve().parent
CSV_FILE = ROOT / "trades.csv"
MD_FILE = ROOT / "TRADES.md"
VALID_DAYS = 14
ACTIVE = ("Watching", "Entry hit", "Bought", "SELL: target", "SELL: stop")
CLOSE_ABOVE = "close above"   # in the strategy name: entry = a daily close above the level (breakouts)
FIELDS = ["ticker", "status", "strategy", "halal", "added", "valid_until", "entry", "stop", "tp1", "tp2",
          "last", "to_entry_pct", "bought_price", "bought_date", "shares", "pl_pct",
          "closed_price", "closed_date", "last_checked", "event"]
NUM = {"entry", "stop", "tp1", "tp2", "last", "to_entry_pct", "bought_price", "shares", "pl_pct", "closed_price"}
DATE = {"added", "valid_until", "bought_date", "closed_date", "last_checked"}

# ─────────────────────────────── storage ───────────────────────────────


def load() -> list[dict]:
    if not CSV_FILE.exists():
        return []
    rows = []
    with open(CSV_FILE, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for k in FIELDS:
                v = r.get(k, "")
                r[k] = (float(v) if v else None) if k in NUM else \
                       (dt.date.fromisoformat(v) if v else None) if k in DATE else v
            rows.append(r)
    return rows


def save(rows: list[dict]):
    order = {st: i for i, st in enumerate(("SELL: stop", "SELL: target", "Entry hit", "Bought", "Watching"))}
    rows.sort(key=lambda r: (order.get(r["status"], 9), r["ticker"]))
    with open(CSV_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else
                            round(r[k], 2) if k in NUM else r[k].isoformat() if k in DATE else r[k])
                        for k in FIELDS})
    write_markdown(rows)


def money(x):
    return f"${x:,.2f}" if x is not None else "—"


def pct(x):
    return f"{x:+.1f}%" if x is not None else "—"


def write_markdown(rows: list[dict]):
    today = dt.date.today()
    act = [r for r in rows if r["status"] in ACTIVE]
    done = [r for r in rows if r["status"] not in ACTIVE][-30:]
    icon = {"SELL: stop": "🛑", "SELL: target": "✅", "Entry hit": "🎯", "Bought": "💼", "Watching": "👀"}
    lines = [f"# Trade Watchlist", "", f"_Updated {today} by the daily scan. "
             "Tell Claude \"I bought X at PRICE\" or \"I sold X\" to update it._", "",
             "## Active", "",
             "| | Stock | Status | Entry | Stop | Target | Last | To entry | Bought | P/L | Since |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in act:
        lines.append(f"| {icon.get(r['status'], '')} | [{r['ticker']}]({chart(r['ticker'])}) | {r['status']} "
                     f"({r['strategy']}) | {money(r['entry'])} | {money(r['stop'])} | {money(r['tp1'])} | "
                     f"{money(r['last'])} | {pct(r['to_entry_pct'])} | {money(r['bought_price'])} | "
                     f"{pct(r['pl_pct'])} | {r['added']} |")
    if not act:
        lines.append("| | _nothing active_ | | | | | | | | | |")
    lines += ["", "## Finished (last 30)", "", "| Stock | Result | Entry | Bought | Sold | P/L | Note |",
              "|---|---|---|---|---|---|---|"]
    for r in reversed(done):
        lines.append(f"| {r['ticker']} | {r['status']} | {money(r['entry'])} | {money(r['bought_price'])} | "
                     f"{money(r['closed_price'])} | {pct(r['pl_pct'])} | {r['event'][:80]} |")
    lines += ["", "Tracking and alerts only — every buy and sell is your own decision."]
    MD_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def chart(t):
    return f"https://www.tradingview.com/chart/?symbol={urllib.parse.quote(t)}"


def find(rows, ticker, statuses=ACTIVE):
    t = ticker.upper()
    return next((r for r in rows if r["ticker"] == t and r["status"] in statuses), None)

# ─────────────────────────────── logic ───────────────────────────────


def last_finished_day() -> dt.date:
    """Latest date whose US daily bar can be final (the bot runs before the US open, so today's bar isn't)."""
    now = dt.datetime.now(ZoneInfo("America/New_York"))
    return now.date() if now.hour >= 16 else now.date() - dt.timedelta(days=1)


def new_row(ticker, strategy, halal, plan, today) -> dict:
    r = {k: None for k in FIELDS}
    r.update(ticker=ticker, status="Watching", strategy=strategy,
             halal={"pass": "Pass", "fail": "Fail"}.get(halal, "Check"),
             added=today, valid_until=today + dt.timedelta(days=VALID_DAYS),
             entry=plan["price"], stop=plan["sl"], tp1=plan["tp1"], tp2=plan["tp2"],
             last=plan["price"], to_entry_pct=0.0, last_checked=last_finished_day(),
             event=f"{today}: new {strategy} setup")
    return r


def add_setups(rows, matches, today) -> list[str]:
    msgs = []
    for m in matches:
        if find(rows, m["ticker"]):
            continue
        k = m["risk"]
        row = new_row(m["ticker"], m.get("strategy", "Manual"), m.get("halal"), k, today)
        cd = m.get("candle")
        if m.get("earnings_warning"):
            row["event"] += f" · {m['earnings_warning']}"
        if cd:
            row["event"] += f" · 🕯 {cd['text']} — buy above {money(cd['entry_trigger'])}"
        rows.append(row)
        msgs.append(f"🆕 {m['ticker']} ({m.get('strategy', 'Manual')}): watch for entry {money(k['price'])} · "
                    f"stop {money(k['sl'])} · target {money(k['tp1'])}"
                    + (f"\n     🕯 {cd['text']} → Nison entry: above {money(cd['entry_trigger'])}" if cd else ""))
    return msgs


def step(r: dict, bars) -> str | None:
    """Walk new daily bars in order; update r['status'] and return an alert if something happened."""
    t, alert = r["ticker"], None
    for day, bar in bars.iterrows():
        d, lo, hi = day.date(), float(bar["Low"]), float(bar["High"])
        if r["status"] == "Watching" and CLOSE_ABOVE in (r.get("strategy") or ""):
            # breakout plan: the entry is a DAILY CLOSE above the level; dips inside the base are normal
            close = float(bar["Close"])
            if r["entry"] and close > r["entry"]:
                r["status"] = "Entry hit"
                alert = (f"🚀 {t}: closed at {money(close)} on {d}, above your breakout level "
                         f"{money(r['entry'])}. If you buy, tell Claude \"I bought {t} at PRICE\". "
                         f"Plan: stop {money(r['stop'])}, target {money(r['tp1'])}")
        elif r["status"] == "Watching":
            if r["stop"] and lo <= r["stop"]:
                r["status"] = "Cancelled"
                return f"❌ {t}: fell to the stop {money(r['stop'])} on {d} before reaching entry — setup cancelled"
            if r["entry"] and lo <= r["entry"]:
                r["status"] = "Entry hit"
                alert = (f"🎯 {t}: reached your entry {money(r['entry'])} on {d}. If you buy, tell Claude "
                         f"\"I bought {t} at PRICE\". Plan: stop {money(r['stop'])}, target {money(r['tp1'])}")
        elif r["status"] == "Entry hit":
            if r["stop"] and lo <= r["stop"]:
                r["status"] = "Cancelled"
                return f"❌ {t}: fell to the stop {money(r['stop'])} on {d} with no buy recorded — cancelled"
        elif r["status"] == "Bought":
            if r["stop"] and lo <= r["stop"]:
                r["status"] = "SELL: stop"
                return (f"🛑 SELL {t}: stop loss {money(r['stop'])} reached on {d}. Your rule says sell. "
                        f"After selling, tell Claude \"I sold {t} at PRICE\"")
            if r["tp1"] and hi >= r["tp1"]:
                r["status"] = "SELL: target"
                return (f"✅ SELL {t}: take profit {money(r['tp1'])} reached on {d}. Your rule says take profit "
                        f"(second target {money(r['tp2'])}). After selling, tell Claude \"I sold {t} at PRICE\"")
    return alert


def check_prices(rows, today) -> list[str]:
    active = [r for r in rows if r["status"] in ACTIVE]
    if not active:
        return []
    data = s.download(sorted({r["ticker"] for r in active}), "3mo", "1d")
    alerts, finished = [], last_finished_day()
    for r in active:
        df = data.get(r["ticker"])
        if df is None or not len(df):
            continue
        since = r["last_checked"] or r["added"] or today
        new = df[[d.date() > since for d in df.index]]
        close_plan = r["status"] == "Watching" and CLOSE_ABOVE in (r["strategy"] or "")
        if close_plan:                   # needs a real close, not today's unfinished candle
            new = new[[d.date() <= finished for d in new.index]]
        alert = step(r, new) if len(new) else None
        if alert and close_plan:
            alert += close_context(df[[d.date() <= finished for d in df.index]])
        if not alert and r["status"] in ("Watching", "Entry hit") and r["valid_until"] and today > r["valid_until"]:
            r["status"], alert = "Cancelled", f"⌛ {r['ticker']}: entry window ended ({r['valid_until']}) — cancelled"
        if not alert and r["status"] == "Bought" and len(new):
            alert = candle_warning(r, df, len(new))
        if not alert and r["status"] in ("Bought", "Watching", "Entry hit"):
            alert = earnings_warning(r)
        if not alert and r["status"] in ("SELL: target", "SELL: stop"):
            alert = f"⏰ Reminder: {r['ticker']} — {r['status']} since earlier. Sold it? Tell Claude \"I sold {r['ticker']} at PRICE\""
        r["last"] = float(df["Close"].iloc[-1])
        r["to_entry_pct"] = (r["last"] / r["entry"] - 1) * 100 if r["entry"] else None
        base = r["bought_price"]
        r["pl_pct"] = (r["last"] / base - 1) * 100 if base else None
        # remember the last FINISHED bar seen, not the run date: otherwise the next run skips a day
        r["last_checked"] = max([since] + [d.date() for d in df.index if d.date() <= finished])
        if alert:
            r["event"] = f"{today}: {alert}"
            alerts.append(alert)
    urgent = ("🛑", "✅", "🚀", "⏰")      # sells and breakout closes first
    return sorted(alerts, key=lambda a: not a.startswith(urgent))


def close_context(df) -> str:
    """Volume and overall market, added to a 'close above' alert."""
    out = ""
    if len(df) > 50:
        out += f"\n     Volume {df['Volume'].iloc[-1] / df['Volume'].iloc[-51:-1].mean():.1f}x the 50-day average"
    try:
        import market
        res = market.check()
        if not res.get("error"):
            out += f"\n     {market.status_line(res)}"
    except Exception as e:
        print(f"market check skipped: {e}")
    return out


def candle_warning(r, df, n_new) -> str | None:
    """Bearish Nison pattern on a new bar of a stock you hold: a warning, not a sell rule."""
    try:
        import candles
        pats = [p for p in candles.find_patterns(df, n_new) if p["kind"] == "bearish"]
    except Exception:
        return None
    if not pats:
        return None
    p = pats[-1]
    return (f"⚠️ {r['ticker']}: bearish {p['pattern']} on {p['date']} (Nison warning). Your plan still rules: "
            f"stop {money(r['stop'])}, target {money(r['tp1'])} — consider whether to tighten your stop or exit early")


def earnings_warning(r) -> str | None:
    """Warn once when earnings are 3 days away or less (overnight gap risk past the stop)."""
    try:
        import fundamentals
        d, days = fundamentals.next_earnings(r["ticker"])
    except Exception:
        return None
    if d is None or days is None or not 0 <= days <= 3 or f"earnings {d}" in (r.get("event") or ""):
        return None
    held = r["status"] == "Bought"
    return (f"📅 {r['ticker']}: earnings {d} (in {days} day(s)). " +
            ("You hold it: the price can gap past your stop overnight. Decide before the report whether to "
             "keep, reduce or exit." if held else
             "Entering just before earnings is a gamble; consider waiting until after the report."))


def telegram(lines):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat and lines):
        return
    parts = ["📋 Trade Watchlist"]        # Telegram's limit is 4096 characters: split, don't cut
    for line in lines:
        if len(parts[-1]) + len(line) + 2 > 3800:
            parts.append("📋 Trade Watchlist (continued)")
        parts[-1] += "\n\n" + line
    for text in parts:
        data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=20)
        except Exception as e:
            print(f"Telegram failed: {e}")

# ─────────────────────────────── commands ───────────────────────────────


def cmd_add(rows, ticker, entry, today):
    if find(rows, ticker):
        return f"{ticker} is already on the active list"
    df = s.download([ticker], "1y", "1d").get(ticker)
    if df is None:
        raise SystemExit(f"No price data for {ticker}")
    plan = s.risk_plan(df)
    if entry:
        shift = entry - plan["price"]
        for k in ("price", "sl", "tp1", "tp2"):
            plan[k] += shift
    halal = s.halal_status([ticker])[ticker]["status"]
    msg = add_setups(rows, [{"ticker": ticker, "strategy": "Manual", "halal": halal, "risk": plan}], today)[0]
    find(rows, ticker)["last_checked"] = today     # added by hand: ignore prices from before you added it
    return msg


def cmd_bought(rows, ticker, price, shares, day):
    r = find(rows, ticker)
    if not r:
        r = new_row(ticker, "Manual", "check", {"price": price, "sl": price * 0.97, "tp1": price * 1.05,
                                               "tp2": price * 1.06}, day)
        rows.append(r)
        r["event"] = f"{day}: bought (not from a scan — default stop -3% / target +5%, adjust if needed)"
    r.update(status="Bought", bought_price=price, bought_date=day, shares=shares, pl_pct=0.0, last_checked=day)
    if "bought" not in (r["event"] or ""):
        r["event"] = f"{day}: bought {'' if shares is None else f'{shares:g} '}at {money(price)}"
    return f"💼 {ticker}: bought at {money(price)}. Watching stop {money(r['stop'])} and target {money(r['tp1'])}"


def cmd_close(rows, ticker, price, today):
    r = find(rows, ticker, ("Bought", "SELL: target", "SELL: stop"))
    if not r:
        return f"{ticker} has no open position on the list"
    price = price or r["last"]
    r.update(status="Closed", closed_price=price, closed_date=today,
             pl_pct=(price / r["bought_price"] - 1) * 100 if r["bought_price"] and price else None)
    r["event"] = f"{today}: sold at {money(price)} ({pct(r['pl_pct'])})"
    return f"🏁 {ticker}: closed at {money(price)}, result {pct(r['pl_pct'])}"


def cmd_cancel(rows, ticker, today):
    r = find(rows, ticker, ("Watching", "Entry hit"))
    if not r:
        return f"{ticker} isn't being watched"
    r["status"], r["event"] = "Cancelled", f"{today}: cancelled by you"
    return f"{ticker}: removed from the watch list"


def main():
    os.chdir(ROOT)
    a = sys.argv[1:]
    today = dt.date.today()
    rows = load()
    cmd = a[0].lower() if a else "daily"
    if cmd == "show":
        for r in rows:
            if r["status"] in ACTIVE:
                print(f"{r['ticker']:6} {r['status']:13} entry {money(r['entry'])} stop {money(r['stop'])} "
                      f"target {money(r['tp1'])} last {money(r['last'])} P/L {pct(r['pl_pct'])}")
        return 0
    if cmd == "add":
        msg = cmd_add(rows, a[1].upper(), float(a[2]) if len(a) > 2 else None, today)
    elif cmd == "bought":
        msg = cmd_bought(rows, a[1].upper(), float(a[2]), float(a[3]) if len(a) > 3 else None,
                         dt.date.fromisoformat(a[4]) if len(a) > 4 else today)
    elif cmd == "close":
        msg = cmd_close(rows, a[1].upper(), float(a[2]) if len(a) > 2 else None, today)
    elif cmd == "cancel":
        msg = cmd_cancel(rows, a[1].upper(), today)
    elif cmd == "daily":
        alerts = check_prices(rows, today)
        mfile = Path(s.REPORT_DIR, "matches.json")
        added = add_setups(rows, json.loads(mfile.read_text()) if mfile.exists() else [], today)
        save(rows)
        lines = alerts + added
        print("\n".join(lines) or "No watchlist changes today")
        telegram(lines)
        return 0
    else:
        print(__doc__)
        return 1
    save(rows)
    print(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
