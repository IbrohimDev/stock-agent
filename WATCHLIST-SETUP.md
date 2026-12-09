# Trade Watchlist (Notion)

Your **Trade Watchlist** database is in Notion under **Trading**. It shows which stock you plan to
buy, at what price, and when, and the daily GitHub scan keeps it up to date:

| Column | Filled by | Meaning |
|---|---|---|
| Ticker, Strategy, Halal | scan | the setup that matched your rules |
| Added / Valid until | scan | when the setup appeared; it's cancelled if the entry isn't reached within 14 days |
| **Entry** | scan (you can edit) | planned buy price (the signal day's close) |
| **Stop loss / Take profit 1, 2** | scan (you can edit) | price − 1.5×ATR / price + 2.5×ATR, 3×ATR |
| Last price, To entry %, P/L % | scan | updated every weekday |
| **Status** | scan + you | see below |
| Bought price, Bought date, Shares | **you** | fill these in when you actually buy |
| Event | scan | what happened last, with the date |

**How Status changes**

```
Watching ──price reaches Entry──► Entry hit ──you buy, set "Bought"──► Bought
   ├─ falls to Stop first ► Cancelled          ├─ reaches Take profit 1 ► Target hit
   └─ 14 days pass ───────► Cancelled          └─ falls to Stop loss ───► Stopped out
```

You change only two things: **Status → Bought** (plus Bought price, date and Shares) when you buy,
and **Status → Closed** after you sell. Each change of status is also sent to your Telegram.

The watchlist only tracks and alerts. It never buys or sells. Every trade is your decision, placed by you.

## One-time setup (about 3 minutes)

The GitHub scan needs permission to write to this one database:

1. Open **notion.so/profile/integrations** → **New integration**.
   Name it `Stock Agent`, pick your workspace, type **Internal** → **Save**.
2. Under **Capabilities**, keep Read, Update and Insert content. Copy the **Internal Integration Secret** (it starts with `ntn_`).
3. In Notion, open the **Trade Watchlist** page → **•••** (top right) → **Connections** → add **Stock Agent**.
   Only this database is shared. The integration can't see your other pages.
4. On GitHub: **stock-agent → Settings → Secrets and variables → Actions → New repository secret**
   - Name: `NOTION_TOKEN`
   - Value: the secret from step 2
5. Test it: **Actions → Daily stock scan → Run workflow**, with tickers such as `NVDA AMD ASML`.
   Any full match appears in the Notion database.

## Add a stock yourself

On your Mac (in `stock-agent`, with `source .venv/bin/activate`):

```bash
export NOTION_TOKEN=ntn_...           # your secret, or add it to ~/.bash_profile
python watchlist.py add NVDA          # entry = last close
python watchlist.py add NVDA 180      # your own entry price; stop/targets move with it
```

You can also ask Claude to "add NVDA to my trade watchlist at $180".

## Tips

- Use the database's views: filter **Status = Watching or Entry hit** for "what to watch today", and
  **Status = Bought** for "what I hold".
- If you change your mind about a setup, set **Status = Cancelled**. It stays as a record.
- After some weeks, the Target hit / Stopped out rows show how well each strategy really works.
