"""
main.py
-------
The FastAPI application: defines the web routes and serves the frontend.

Routes (Phase 1):
  GET    /                      -> the HTML page
  GET    /api/health            -> quick check that the server is up
  GET    /api/watchlist         -> list watched tickers
  POST   /api/watchlist         -> add a ticker        body: {"ticker": "MSFT"}
  DELETE /api/watchlist/{ticker}-> remove a ticker
  GET    /api/news              -> watchlist news, rated by Gemini, HIGH first
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import congress, database, email_alerts, news

app = FastAPI(title="Stock Monitor")

# Folder that holds index.html / app.js / style.css
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.on_event("startup")
def on_startup() -> None:
    """Create database tables (if needed) the moment the server boots."""
    database.init_db()


# --- Request body shapes (FastAPI validates these for us) ------------------

class TickerIn(BaseModel):
    ticker: str


class MemberIn(BaseModel):
    name: str


# --- API routes ------------------------------------------------------------

@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/watchlist")
def get_watchlist() -> dict:
    return {"tickers": database.list_tickers()}


@app.post("/api/watchlist")
def add_to_watchlist(body: TickerIn) -> dict:
    # Normalize to uppercase, no surrounding spaces: "msft " -> "MSFT".
    ticker = body.ticker.strip().upper()
    if not ticker:
        raise HTTPException(status_code=400, detail="Ticker cannot be empty.")
    database.add_ticker(ticker)
    return {"tickers": database.list_tickers()}


@app.delete("/api/watchlist/{ticker}")
def delete_from_watchlist(ticker: str) -> dict:
    database.remove_ticker(ticker.strip().upper())
    return {"tickers": database.list_tickers()}


@app.get("/api/news")
async def get_news() -> dict:
    """Fetch + rate news for everything on the watchlist (HIGH first)."""
    return await news.get_rated_news()


@app.post("/api/run-alerts")
async def run_alerts() -> dict:
    """
    Check for new HIGH-importance news and email it (Phase 2).

    Handy for testing email from the browser/curl. In production you'd usually
    trigger `python -m app.email_alerts` on a schedule instead (see README).
    """
    return await email_alerts.run_alert_check()


@app.post("/api/test-email")
async def test_email() -> dict:
    """Send a single sample email now, to verify Resend is set up correctly."""
    return await email_alerts.send_test_email()


# --- Congress tracker (Phase 3) --------------------------------------------

@app.get("/api/congress/members")
def get_members() -> dict:
    return {"members": database.list_members()}


@app.post("/api/congress/members")
def add_member(body: MemberIn) -> dict:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name cannot be empty.")
    database.add_member(name)
    return {"members": database.list_members()}


@app.delete("/api/congress/members/{name}")
def delete_member(name: str) -> dict:
    database.remove_member(name.strip())
    return {"members": database.list_members()}


@app.get("/api/congress/trades")
async def get_congress() -> dict:
    """Recent congressional trades for watchlist tickers, filtered by followed members."""
    return await congress.get_congress_trades()


@app.get("/api/congress/profiles")
async def congress_profiles(search: str = "") -> dict:
    """Profile cards for members in the feed (optionally filtered by ?search=)."""
    return await congress.build_profiles(search=search)


@app.get("/api/congress/feed")
async def congress_feed() -> dict:
    """Social feed: recent trades from followed members, with estimated returns."""
    return await congress.get_followed_feed()


# --- Frontend --------------------------------------------------------------
# Serve the static assets (app.js, style.css) under /static, and the page at /.

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
