#!/usr/bin/env python3
"""
Trade Watchlist in Notion: which stock, at what price, and when.

    python watchlist.py                 # daily: add today's scan matches, check prices, update statuses
    python watchlist.py add NVDA        # add a stock yourself (entry = last close)
    python watchlist.py add NVDA 180    # add with your own entry price (stop/targets from ATR)

Status flow (updated automatically every weekday):

    Watching ──price reaches Entry──► Entry hit ──you buy, set "Bought"──► Bought
       │                                 │                                 │
       ├─ falls to Stop first ► Cancelled │                                 ├─ reaches Take profit 1 ► Target hit
       └─ Valid until passes ─► Cancelled └─ falls to Stop / expires ─► Cancelled └─ falls to Stop loss ──► Stopped out

You change only: Status → "Bought" (plus Bought price / date / Shares) and later "Closed".
You may also edit Entry, Stop loss, Take profit or Valid until; the check uses your numbers.

Needs NOTION_TOKEN and NOTION_DATABASE_ID (see WATCHLIST-SETUP.md). Telegram alerts use the same
TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID as the scanner. This never places trades.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import scanner as s

NOTION_TOKEN = os.environ.get("NOTION_TOKEN", "")
DATABASE_ID = os.environ.get("NOTION_DATABASE_ID") or "431786d6ca1381f38843d061f3ddaa03"  # your Trade Watchlist
VALID_DAYS = 14                  # a setup that doesn't reach its entry within 14 days is cancelled
ACTIVE = ("Watching", "Entry hit", "Bought")

# ─────────────────────────────── Notion API ───────────────────────────────


def notion(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        f"https://api.notion.com/v1/{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {NOTION_TOKEN}", "Notion-Version": "2022-06-28",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Notion API error {e.code}: {e.read().decode()[:400]}\n"
                         "Check NOTION_TOKEN and that the database is shared with your integration "
                         "(WATCHLIST-SETUP.md).")


def query_all() -> list[dict]:
    pages, cursor = [], None
    while True:
        body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        res = notion("POST", f"databases/{DATABASE_ID}/query", body)
        pages += res["results"]
        if not res.get("has_more"):
            return [_flat(p) for p in pages]
        cursor = res["next_cursor"]


def _flat(page: dict) -> dict:
    out = {"_id": page["id"]}
    for name, p in page["properties"].items():
        t = p["type"]
        if t in ("title", "rich_text"):
            out[name] = "".join(x["plain_text"] for x in p[t]).strip()
        elif t == "select":
            out[name] = p["select"]["name"] if p["select"] else None
        elif t == "date":
            out[name] = dt.date.fromisoformat(p["date"]["start"][:10]) if p["date"] else None
        elif t in ("number", "url"):
            out[name] = p[t]
    return out


def _props(**kw) -> dict:
    """Build Notion properties from simple values (keys use _ for spaces, see NAMES)."""
    out = {}
    for key, v in kw.items():
        name = NAMES[key]
        if v is None:
            continue
        if key == "ticker":
            out[name] = {"title": [{"text": {"content": v}}]}
        elif key in ("status", "strategy", "halal"):
            out[name] = {"select": {"name": v}}
        elif key in ("added", "valid_until", "last_checked"):
            out[name] = {"date": {"start": v.isoformat()}}
        elif key in ("event", "notes"):
            out[name] = {"rich_text": [{"text": {"content": v[:1900]}}]}
        elif key == "chart":
            out[name] = {"url": v}
        else:
            out[name] = {"number": round(float(v), 2)}
    return out


NAMES = {"ticker": "Ticker", "status": "Status", "strategy": "Strategy", "halal": "Halal",
         "added": "Added", "valid_until": "Valid until", "entry": "Entry", "stop": "Stop loss",
         "tp1": "Take profit 1", "tp2": "Take profit 2", "last": "Last price",
         "to_entry": "To entry %", "pl": "P/L %", "last_checked": "Last checked",
         "event": "Event", "chart": "Chart", "notes": "Notes"}

# ─────────────────────────────── logic ───────────────────────────────


def chart(t):
    return f"https://www.tradingview.com/chart/?symbol={urllib.parse.quote(t)}"


def add_setups(matches: list[dict], pages: list[dict], today: dt.date) -> list[str]:
    active = {p["Ticker"] for p in pages if p.get("Status") in ACTIVE}
    added = []
    for m in matches:
        if m["ticker"] in active:
            continue
        k = m["risk"]
        notion("POST", "pages", {"parent": {"database_id": DATABASE_ID}, "properties": _props(
            ticker=m["ticker"], status="Watching", strategy=m.get("strategy", "Manual"),
            halal={"pass": "Pass", "fail": "Fail"}.get(m.get("halal"), "Check"),
            added=today, valid_until=today + dt.timedelta(days=VALID_DAYS),
            entry=k["price"], stop=k["sl"], tp1=k["tp1"], tp2=k["tp2"], last=k["price"],
            to_entry=0, last_checked=today, chart=chart(m["ticker"]),
            event=f"{today}: new {m.get('strategy', 'Manual')} setup — entry ${k['price']:.2f}, "
                  f"stop ${k['sl']:.2f}, target ${k['tp1']:.2f}")})
        active.add(m["ticker"])
        added.append(f"🆕 {m['ticker']} ({m.get('strategy', 'Manual')}) entry ${k['price']:.2f} · "
                     f"SL ${k['sl']:.2f} · TP ${k['tp1']:.2f}")
    return added


def step(p: dict, bars, today: dt.date) -> tuple[str, str | None]:
    """Walk the new daily bars in order and return (new status, alert text or None)."""
    status, t = p["Status"], p["Ticker"]
    entry, sl, tp1 = p.get("Entry"), p.get("Stop loss"), p.get("Take profit 1")
    for day, bar in bars.iterrows():
        d = day.date()
        lo, hi = float(bar["Low"]), float(bar["High"])
        if status == "Watching":
            if sl and lo <= sl:
                return "Cancelled", f"❌ {t}: fell to the stop ${sl:.2f} on {d} before reaching entry — setup cancelled"
            if entry and lo <= entry:
                status = "Entry hit"
                alert = (f"🎯 {t}: reached your entry ${entry:.2f} on {d}. Your decision: if you buy, "
                         f"set Status = Bought in Notion. Stop ${sl:.2f}, target ${tp1:.2f}")
                rest = bars[bars.index > day]
                if len(rest):                      # keep walking the rest of the bars
                    p2 = {**p, "Status": status}
                    st2, al2 = step(p2, rest, today)
                    return st2, al2 or alert
                return status, alert
        elif status == "Entry hit":
            if sl and lo <= sl:
                return "Cancelled", f"❌ {t}: fell to the stop ${sl:.2f} on {d} (no buy recorded) — cancelled"
        elif status == "Bought":
            if sl and lo <= sl:
                return "Stopped out", f"🛑 {t}: STOP LOSS ${sl:.2f} reached on {d}. Sell per your plan, then set Status = Closed"
            if tp1 and hi >= tp1:
                return "Target hit", f"✅ {t}: TAKE PROFIT ${tp1:.2f} reached on {d}. Take profit per your plan, then set Status = Closed"
    if status in ("Watching", "Entry hit") and p.get("Valid until") and today > p["Valid until"]:
        return "Cancelled", f"⌛ {t}: entry window ended ({p['Valid until']}) — cancelled"
    return status, None


def check_prices(pages: list[dict], today: dt.date) -> list[str]:
    active = [p for p in pages if p.get("Status") in ACTIVE and p.get("Ticker")]
    if not active:
        return []
    data = s.download(sorted({p["Ticker"] for p in active}), "3mo", "1d")
    alerts = []
    for p in active:
        df = data.get(p["Ticker"])
        if df is None or not len(df):
            continue
        since = p.get("Last checked") or p.get("Added") or today
        new = df[[d.date() > since for d in df.index]]
        status, alert = step(p, new, today) if len(new) else (p["Status"], None)
        if status == "Watching" and p.get("Valid until") and today > p["Valid until"]:
            status, alert = "Cancelled", f"⌛ {p['Ticker']}: entry window ended — cancelled"
        last = float(df["Close"].iloc[-1])
        entry, bought = p.get("Entry"), p.get("Bought price") or None
        base = bought or (entry if status in ("Bought", "Target hit", "Stopped out") else None)
        update = _props(
            status=status, last=last, last_checked=today,
            to_entry=(last / entry - 1) * 100 if entry else None,
            pl=(last / base - 1) * 100 if base else None,
            event=f"{today}: {alert}" if alert else None)
        notion("PATCH", f"pages/{p['_id']}", {"properties": update})
        if alert:
            alerts.append(alert)
    return alerts


def telegram(lines: list[str]):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat and lines):
        return
    text = "📋 Trade Watchlist\n\n" + "\n\n".join(lines)
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=20)
    except Exception as e:
        print(f"Telegram failed: {e}")


def manual_add(ticker: str, entry: float | None, pages: list[dict], today: dt.date):
    df = s.download([ticker], "1y", "1d").get(ticker)
    if df is None:
        raise SystemExit(f"No price data for {ticker}")
    plan = s.risk_plan(df)
    if entry:                                  # move stop/targets to the chosen entry, same ATR distances
        shift = entry - plan["price"]
        for k in ("price", "sl", "tp1", "tp2"):
            plan[k] += shift
    halal = s.halal_status([ticker])[ticker]["status"]
    return add_setups([{"ticker": ticker, "strategy": "Manual", "halal": halal, "risk": plan}], pages, today)


def main():
    if not NOTION_TOKEN:
        print("NOTION_TOKEN not set — skipping the Notion watchlist (see WATCHLIST-SETUP.md)")
        return 0
    os.chdir(Path(__file__).resolve().parent)
    today = dt.date.today()
    pages = query_all()
    if len(sys.argv) > 2 and sys.argv[1] == "add":
        msgs = manual_add(sys.argv[2].upper(), float(sys.argv[3]) if len(sys.argv) > 3 else None, pages, today)
        print("\n".join(msgs) or f"{sys.argv[2].upper()} is already active in the watchlist")
        return 0

    alerts = check_prices(pages, today)                       # check existing first
    mfile = Path(s.REPORT_DIR, "matches.json")
    matches = json.loads(mfile.read_text()) if mfile.exists() else []
    added = add_setups(matches, query_all(), today)
    lines = alerts + added
    print("\n".join(lines) or "No watchlist changes today")
    telegram(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
