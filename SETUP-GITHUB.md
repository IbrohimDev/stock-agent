# Run the scanner every day on GitHub (Mac can be off)

Setup takes about 10 minutes. After that, every weekday at **08:00 Tashkent time**, GitHub scans
your ~1,640 stocks and sends the result to your Telegram.

## Step 1: Create a Telegram bot

1. In Telegram, open **@BotFather** → send `/newbot` → choose a name → **copy the token**
   (it looks like `123456789:AAH...`).
2. Open your new bot and send it any message, for example "hi".
3. In a browser, open `https://api.telegram.org/bot<TOKEN>/getUpdates` (put your token in place of `<TOKEN>`).
   Find `"chat":{"id":123456789` and **copy that number**. That's your chat ID.

## Step 2: Create a private GitHub repository

1. Go to **github.com/new**.
2. Name: `stock-agent` → choose **Private** → don't add a README → **Create repository**.

## Step 3: Upload the project from your Mac

In the terminal, inside your `stock-agent` folder (replace `YOUR-USERNAME`):

```bash
git init
git add .
git commit -m "Stock scanner agent"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/stock-agent.git
git push -u origin main
```

If it asks for a password, GitHub needs a **personal access token** instead of your password:
github.com → Settings → Developer settings → Personal access tokens → Generate (tick **repo** and **workflow**).
If you have the GitHub CLI, `gh auth login` is easier.

## Step 4: Add your Telegram secrets

In the repository on GitHub: **Settings → Secrets and variables → Actions → New repository secret**

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from Step 1 |
| `TELEGRAM_CHAT_ID` | the chat ID from Step 1 |

Secrets are encrypted. They never appear in the code or the logs.

## Step 5: Test it

1. In the repository, open the **Actions** tab → **Daily stock scan** → **Run workflow**.
2. For a quick first test, type `NVDA AMD ASML` in the tickers box → **Run workflow**.
3. After about 2 minutes you should get a Telegram message.
4. Then run it once with the tickers box **empty** to scan everything. The first full run takes about 15 minutes,
   because it checks the halal ratios of all ~1,640 companies. Later runs take about 5 minutes.

That's it. From now on it runs automatically every weekday.

## On your phone

- **Telegram**: the daily summary, plus a ⚠️ message if a scan ever fails.
- **GitHub app**: Actions → Daily stock scan → **Run workflow** to scan any time. Open a run → **Artifacts** for the full HTML report.
- **Claude app**: open Claude Code on this repository and type `/analyze NVDA` to run the AI agents.

## Changing things

- **Time**: edit `cron: "0 3 * * 1-5"` in `.github/workflows/daily-scan.yml`. The time is UTC, and Tashkent = UTC+5.
- **Watchlist or settings**: edit `watchlist.txt` or the top of `scanner.py`, then `git add . && git commit -m "update" && git push`.
- **Before you edit on your Mac**, run `git pull` first, because the bot saves `halal_cache.json` to the repo after each run.

## If the Yahoo data gets blocked

If you get "Price data missing … Scan stopped", Yahoo is blocking GitHub's servers. Tell Claude,
and it can switch the scanner to a free data API key (stored as another secret).
