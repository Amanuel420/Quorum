"""
prices.py
---------
Fetches stock prices so we can estimate how a congressional trade has performed.

Two prices are needed per estimate:
  * the price on/near the TRADE DATE  -> FMP historical end-of-day endpoint
  * the CURRENT price                 -> Finnhub /quote endpoint

Both are cached in SQLite to stay inside the free API limits:
  * Historical prices never change -> cached forever (price_cache table).
  * Current quotes change all day  -> cached for QUOTE_TTL_SECONDS (quote_cache).

Everything degrades gracefully: if a price can't be fetched, the function
returns None and the caller simply shows "—" instead of a number.
"""

from datetime import datetime, timedelta

import httpx

from app import database
from app.config import FINNHUB_API_KEY, FMP_API_KEY

FMP_BASE = "https://financialmodelingprep.com/stable"
FINNHUB_BASE = "https://finnhub.io/api/v1"

# How long to trust a cached current price before re-fetching (6 hours).
# Generous on purpose — disclosures are days old, so minute-level accuracy
# doesn't matter and this protects our daily API quota.
QUOTE_TTL_SECONDS = 6 * 60 * 60


async def get_current_price(client: httpx.AsyncClient, symbol: str) -> float | None:
    """Current price via Finnhub /quote, cached for QUOTE_TTL_SECONDS."""
    if not symbol or not FINNHUB_API_KEY:
        return None

    cached = database.get_fresh_quote(symbol, QUOTE_TTL_SECONDS)
    if cached is not None:
        return cached

    try:
        r = await client.get(
            f"{FINNHUB_BASE}/quote", params={"symbol": symbol, "token": FINNHUB_API_KEY}
        )
        r.raise_for_status()
        price = r.json().get("c")  # "c" = current price
        if price:
            database.save_quote(symbol, price)
            return price
    except Exception:  # noqa: BLE001 — caller handles None
        return None
    return None


async def get_trade_date_price(
    client: httpx.AsyncClient, symbol: str, trade_date: str
) -> float | None:
    """
    Price on (or just after) the trade date via FMP's historical EOD endpoint.

    Disclosures give a date but markets are closed on weekends/holidays, so we
    ask for a small window starting at the trade date and take the earliest
    trading day at or after it. Result is cached forever under the trade date.
    """
    if not symbol or not trade_date or not FMP_API_KEY:
        return None

    cached = database.get_cached_eod(symbol, trade_date)
    if cached is not None:
        return cached

    try:
        # Window: trade_date .. trade_date + 6 days (covers weekends/holidays).
        start = datetime.fromisoformat(trade_date)
        end = start + timedelta(days=6)
        r = await client.get(
            f"{FMP_BASE}/historical-price-eod/light",
            params={
                "symbol": symbol,
                "from": start.date().isoformat(),
                "to": end.date().isoformat(),
                "apikey": FMP_API_KEY,
            },
        )
        r.raise_for_status()
        rows = r.json()  # newest first: [{symbol, date, price, volume}, ...]
        if not isinstance(rows, list) or not rows:
            return None
        # Pick the earliest date >= trade_date (the trade-day or next session).
        rows_sorted = sorted(rows, key=lambda x: x["date"])
        chosen = next((row for row in rows_sorted if row["date"] >= trade_date), rows_sorted[0])
        price = chosen.get("price")
        if price:
            database.save_eod(symbol, trade_date, price)
            return price
    except Exception:  # noqa: BLE001
        return None
    return None


def pct_change(old: float | None, new: float | None) -> float | None:
    """Percent change from old price to new price, or None if we can't compute."""
    if not old or not new:
        return None
    return round((new - old) / old * 100, 1)
