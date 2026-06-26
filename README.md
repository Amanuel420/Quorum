# 📈 Stock Monitor

A small stock-monitoring web app:

- **Watchlist** — add/remove tickers (e.g. `MSFT`), stored in SQLite so they persist.
- **News monitoring** — pulls recent company news from **Finnhub**, sends each
  headline to **Google Gemini**, which rates importance **HIGH / MEDIUM / LOW**
  with a one-line reason. Shown sorted, HIGH first.
- **Email alerts** — emails you (via **Resend**) when a HIGH item appears.
  Exposed as a function you can run on a schedule.
- **Congress tracker** — follow members of Congress and see their recent stock
  trades from Financial Modeling Prep's congressional-trades feed.

**Stack:** FastAPI backend · plain HTML/CSS/JS frontend (no framework) · SQLite ·
deployable on Railway's free tier.

---

## How it's organized

```
app/
  config.py        # reads every setting from environment variables
  database.py      # tiny SQLite wrapper (watchlist, members, caches)
  news.py          # Finnhub news + Gemini rating
  email_alerts.py  # Resend email + the schedulable run_alert_check()
  congress.py      # congressional trades (Financial Modeling Prep)
  main.py          # FastAPI routes + serves the frontend
static/
  index.html       # the page
  app.js           # all frontend logic (fetch + render)
  style.css        # styling
requirements.txt   # Python dependencies
Procfile           # start command (works on Railway and many PaaS)
railway.json       # Railway build/deploy config
.env.example       # template for your secrets — copy to .env
```

---

## 1. Run locally

### Prerequisites
- Python 3.10+ (developed on 3.12)
- Free API keys:
  - **Finnhub** (company news): https://finnhub.io/register
  - **Gemini** (news rating): https://aistudio.google.com/apikey
  - **Financial Modeling Prep** (congress trades): https://site.financialmodelingprep.com
  - **Resend** (only needed for email): https://resend.com

### Steps

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set up your secrets
cp .env.example .env
#    then open .env and paste in your keys

# 4. Run the server (auto-reloads on code changes)
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000** in your browser.

Add a ticker (e.g. `MSFT`), then click **Refresh news**. The first refresh is a
little slow because each headline is rated by Gemini; ratings are then cached in
SQLite, so refreshing again is fast.

> **No keys yet?** The app still runs. The watchlist and "follow member" features
> work without keys; the news and trades panels show a friendly "key not set"
> message instead of crashing.

---

## 2. Email alerts (Resend)

Fill these in your `.env`:

```
RESEND_API_KEY=...           # from resend.com
ALERT_EMAIL_TO=you@example.com
ALERT_EMAIL_FROM=onboarding@resend.dev   # works without verifying a domain
```

> Resend lets you send from `onboarding@resend.dev` immediately. To send from
> your own address (e.g. `alerts@yourdomain.com`) you must verify your domain in
> the Resend dashboard first.

### Trigger it

Three ways, all calling the same `run_alert_check()` function:

```bash
# A) As a script — ideal for a scheduler/cron
python -m app.email_alerts

# B) From the running web app
curl -X POST http://127.0.0.1:8000/api/run-alerts

# C) Import run_alert_check() from your own code
```

It finds HIGH-importance items it hasn't emailed before, sends one digest email,
and records them so you won't get duplicates.

### Run it on a schedule on Railway

Add a **second service** in your Railway project (or a cron plugin) whose start
command is:

```
python -m app.email_alerts
```

Set it to run on a cron schedule (e.g. every hour: `0 * * * *`). Give it the
**same environment variables** and the same database as the web service.

> ⚠️ Railway's free SQLite file lives on the container's local disk and is **not
> shared** between services and is wiped on redeploy. For real scheduled alerts
> + persistence, either (a) run the scheduler inside the web service, or
> (b) attach a Railway **Volume**, or (c) move to Railway Postgres. SQLite is
> perfect for local dev and a single-service demo.

---

## 3. Congress tracker

Uses **Financial Modeling Prep (FMP)** — get a free key at
https://site.financialmodelingprep.com and put it in `.env` as `FMP=...`.

How it works:

1. The app pulls FMP's "latest trades" feed for both the House and Senate.
2. If you follow specific members, it shows only their trades.
   (Follow nobody → it shows the most recent trades across all of Congress.)

Unlike a symbol-based source, this is **member-centric**: a member's trades show
up even if that stock isn't on your watchlist.

> ⚠️ **FMP free-tier limits (the app already respects these):**
> - Only **page 0** of the feed is free (≈100 most recent trades per chamber);
>   page 1+ returns `402 Payment Required`. `CONGRESS_PAGES` is set to `1`.
> - Don't add a `limit` query param — a large limit also 402s on the free plan.
>
> If you upgrade your FMP plan, raise `CONGRESS_PAGES` for deeper history. All of
> this lives in `app/congress.py`.

> **Why not Finnhub?** Finnhub's congressional-trading endpoint is premium-only
> (returns `403` on a free key), so we use FMP for this feature instead. Finnhub
> is still used for company **news**.

---

## 4. Deploy to Railway

1. Push this project to a GitHub repo.
2. Go to https://railway.app → **New Project** → **Deploy from GitHub repo** and
   pick your repo.
3. Railway auto-detects Python (via Nixpacks) and uses `railway.json` /
   `Procfile`. The start command is already set:
   ```
   uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```
   (`$PORT` is provided by Railway — don't hardcode it.)
4. Open the service's **Variables** tab and add your secrets:
   ```
   FINNHUB_API_KEY=...
   FMP=...
   GEMINI_API_KEY=...
   GEMINI_MODEL=gemini-2.5-flash
   RESEND_API_KEY=...
   ALERT_EMAIL_TO=you@example.com
   ALERT_EMAIL_FROM=onboarding@resend.dev
   ```
   (Do **not** upload your `.env` file — set variables in the dashboard.)
5. Railway builds and gives you a public URL. Open it and you're live.

---

## API reference (handy for testing)

| Method | Path                          | Purpose                                   |
|--------|-------------------------------|-------------------------------------------|
| GET    | `/api/health`                 | Is the server up?                         |
| GET    | `/api/watchlist`              | List tickers                              |
| POST   | `/api/watchlist`              | Add ticker — body `{"ticker":"MSFT"}`     |
| DELETE | `/api/watchlist/{ticker}`     | Remove ticker                             |
| GET    | `/api/news`                   | Watchlist news, rated, HIGH first         |
| POST   | `/api/run-alerts`             | Run the email alert check now             |
| GET    | `/api/congress/members`       | List followed members                     |
| POST   | `/api/congress/members`       | Follow — body `{"name":"Nancy Pelosi"}`   |
| DELETE | `/api/congress/members/{name}`| Unfollow                                  |
| GET    | `/api/congress/trades`        | Congressional trades for watchlist        |

FastAPI also auto-generates interactive docs at **`/docs`** while the app runs.

---

## Troubleshooting

- **"FINNHUB_API_KEY is not set"** in the news panel → add the key to `.env`
  (local) or Variables (Railway), then restart.
- **News refresh is slow the first time** → expected; Gemini rates each headline,
  then results are cached.
- **Email didn't arrive** → check `RESEND_API_KEY` and `ALERT_EMAIL_TO`; remember
  alerts only fire for **new HIGH** items you haven't been emailed about before.
- **Empty congress panel** → make sure the relevant stock is on your watchlist
  (trades are looked up by symbol — see section 3).
