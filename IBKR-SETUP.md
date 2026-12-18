# Connect Interactive Brokers (read-only)

Once connected, your agents read data from your IBKR account:

| What | Used by |
|---|---|
| **Net value & cash** | risk-manager: real 2% / 25% position sizes and the 25% cash-reserve check |
| **Your positions** | risk-manager and `analyze.py portfolio`: 25% per-stock limit, correlation > 0.6 warnings |
| **Price history** | technical-analyst: daily, weekly and hourly bars from IBKR instead of Yahoo |

**It cannot trade.** The connection is opened with `readonly=True`, there is no order code anywhere in
the project, and in step 3 you also lock the API to read-only on IBKR's side.

The daily scanner (`scanner.py`, GitHub Actions) keeps using Yahoo. IBKR limits how fast you can
download history, so ~1,640 stocks a day is too many. IBKR is used for the stocks the agents analyze.

---

## 1. Account (one time)

- Open an IBKR account and choose a **Cash account, not Margin**. Margin is borrowing, which isn't halal under your rules.
- Use the **Paper Trading account** (free, fake money) to start: Client Portal → Settings → Paper Trading Account.
  Its username is different from your live one.

## 2. Install IB Gateway on your Mac

Download **IB Gateway – Stable** from interactivebrokers.com (search "IB Gateway download").
IB Gateway is a lighter version of TWS made for API connections.

Open it, choose **IB API** (not FIX), select **Paper Trading**, and log in with your paper username.

## 3. API settings in IB Gateway

**Configure → Settings → API → Settings**:

- ✅ **Enable ActiveX and Socket Clients**
- ✅ **Read-Only API** (this blocks trading even if code ever tried)
- **Socket port**: `4002` (paper). Live is `4001`.
- **Trusted IPs**: `127.0.0.1`
- Click **Apply / OK**.

Under **Lock and Exit**, set **Auto restart** so it doesn't log out every day. You'll still need to log in
again about once a week, because IBKR requires it.

## 4. Install the library and test

In the `stock-agent` folder:

```bash
git pull
pip install -r requirements.txt -r requirements-ibkr.txt
python3 ibkr.py NVDA
```

You should see `✅ Connected (read-only)`, your account values and positions, and the last 5 days of NVDA.

## 5. Use it

Nothing else to change. While IB Gateway is running, the agents use it automatically:

```
claude
> /analyze NVDA          → sizes use your real capital & positions
> check my portfolio     → 25% rules, cash reserve, correlations
```

If IB Gateway is closed, everything quietly falls back to Yahoo and `CAPITAL` in `scanner.py`.

## Problems

| Message | Fix |
|---|---|
| `Can't connect … 4002` | IB Gateway isn't running or logged in, or the port isn't 4002 |
| Connected, but "no price data" | IBKR needs a **market data subscription** for US stocks (Client Portal → Settings → Market Data Subscriptions, e.g. "US Securities Snapshot and Futures Value Bundle"). Until then, the agents use Yahoo prices automatically. |
| Using live instead of paper | Log in to Gateway with your live account and set `IB_PORT=4001` |
