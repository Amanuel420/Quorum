"""
database.py
-----------
A tiny wrapper around Python's built-in SQLite database.

We use plain `sqlite3` (no ORM like SQLAlchemy) on purpose: it keeps the number
of new concepts small. SQLite stores the whole database in a single file on
disk (see DATABASE_PATH), so your watchlist survives app restarts.

Tables created here:
  * watchlist        — the stock tickers you follow
  * congress_members — members of Congress you follow (used in Phase 3)
  * news_ratings     — a cache of Gemini's rating for each news article, so we
                       don't pay to re-rate the same headline twice
  * alerted_news     — remembers which articles we've already emailed about,
                       so you don't get the same alert twice (used in Phase 2)
"""

import sqlite3
from datetime import datetime, timezone

from app.config import DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    """
    Open a connection to the SQLite file.

    `row_factory = sqlite3.Row` lets us read columns by name (row["ticker"])
    instead of by position (row[0]), which is much easier to read.
    """
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the tables if they don't already exist. Safe to call every startup."""
    conn = get_connection()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS watchlist (
                ticker   TEXT PRIMARY KEY,
                added_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS congress_members (
                name     TEXT PRIMARY KEY,
                added_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS news_ratings (
                news_id    TEXT PRIMARY KEY,
                importance TEXT NOT NULL,
                reason     TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alerted_news (
                news_id    TEXT PRIMARY KEY,
                alerted_at TEXT NOT NULL
            );

            -- Historical end-of-day prices never change, so we cache them
            -- forever. Key is the symbol + date.
            CREATE TABLE IF NOT EXISTS price_cache (
                symbol TEXT NOT NULL,
                date   TEXT NOT NULL,
                price  REAL NOT NULL,
                PRIMARY KEY (symbol, date)
            );

            -- Current quotes change constantly, so we store a fetch timestamp
            -- and treat the value as stale after a while (see prices.py).
            CREATE TABLE IF NOT EXISTS quote_cache (
                symbol     TEXT PRIMARY KEY,
                price      REAL NOT NULL,
                fetched_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def _now_iso() -> str:
    """Current UTC time as a readable string, e.g. '2026-06-26T17:40:00+00:00'."""
    return datetime.now(timezone.utc).isoformat()


# --- Watchlist -------------------------------------------------------------

def list_tickers() -> list[str]:
    """Return all watched tickers, alphabetically."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT ticker FROM watchlist ORDER BY ticker").fetchall()
        return [row["ticker"] for row in rows]
    finally:
        conn.close()


def add_ticker(ticker: str) -> None:
    """Add a ticker. `INSERT OR IGNORE` means adding a duplicate is a harmless no-op."""
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO watchlist (ticker, added_at) VALUES (?, ?)",
            (ticker, _now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def remove_ticker(ticker: str) -> None:
    conn = get_connection()
    try:
        conn.execute("DELETE FROM watchlist WHERE ticker = ?", (ticker,))
        conn.commit()
    finally:
        conn.close()


# --- Congress members to follow (Phase 3) ----------------------------------

def list_members() -> list[str]:
    """Return all followed members of Congress, alphabetically."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT name FROM congress_members ORDER BY name"
        ).fetchall()
        return [row["name"] for row in rows]
    finally:
        conn.close()


def add_member(name: str) -> None:
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO congress_members (name, added_at) VALUES (?, ?)",
            (name, _now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def remove_member(name: str) -> None:
    conn = get_connection()
    try:
        conn.execute("DELETE FROM congress_members WHERE name = ?", (name,))
        conn.commit()
    finally:
        conn.close()


# --- News rating cache -----------------------------------------------------

def get_cached_rating(news_id: str) -> dict | None:
    """Return a previously-saved {importance, reason} for this article, or None."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT importance, reason FROM news_ratings WHERE news_id = ?",
            (str(news_id),),
        ).fetchone()
        return {"importance": row["importance"], "reason": row["reason"]} if row else None
    finally:
        conn.close()


def save_rating(news_id: str, importance: str, reason: str) -> None:
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO news_ratings (news_id, importance, reason) "
            "VALUES (?, ?, ?)",
            (str(news_id), importance, reason),
        )
        conn.commit()
    finally:
        conn.close()


# --- Email alert de-duplication (Phase 2) ----------------------------------

def was_alerted(news_id: str) -> bool:
    """True if we've already emailed an alert for this article."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT 1 FROM alerted_news WHERE news_id = ?", (str(news_id),)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def mark_alerted(news_id: str) -> None:
    """Remember that we've emailed about this article, so we don't repeat it."""
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO alerted_news (news_id, alerted_at) VALUES (?, ?)",
            (str(news_id), _now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


# --- Price caches (used for estimated performance) -------------------------

def get_cached_eod(symbol: str, date: str) -> float | None:
    """Look up a cached historical end-of-day price for symbol on a date."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT price FROM price_cache WHERE symbol = ? AND date = ?",
            (symbol, date),
        ).fetchone()
        return row["price"] if row else None
    finally:
        conn.close()


def save_eod(symbol: str, date: str, price: float) -> None:
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO price_cache (symbol, date, price) VALUES (?, ?, ?)",
            (symbol, date, price),
        )
        conn.commit()
    finally:
        conn.close()


def get_fresh_quote(symbol: str, max_age_seconds: int) -> float | None:
    """
    Return a cached current price if we fetched it recently enough, else None
    (meaning the caller should fetch a fresh quote from the API).
    """
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT price, fetched_at FROM quote_cache WHERE symbol = ?", (symbol,)
        ).fetchone()
        if not row:
            return None
        age = (
            datetime.now(timezone.utc) - datetime.fromisoformat(row["fetched_at"])
        ).total_seconds()
        return row["price"] if age <= max_age_seconds else None
    finally:
        conn.close()


def save_quote(symbol: str, price: float) -> None:
    conn = get_connection()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO quote_cache (symbol, price, fetched_at) "
            "VALUES (?, ?, ?)",
            (symbol, price, _now_iso()),
        )
        conn.commit()
    finally:
        conn.close()
