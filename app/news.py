"""
news.py
-------
Fetches company news from Finnhub and asks Gemini to rate how important each
headline is (HIGH / MEDIUM / LOW) with a one-line reason.

The flow for the watchlist is:
  1. For each ticker, ask Finnhub for recent company news.
  2. For each headline, ask Gemini to rate it.
     - To save time and API quota, we first check our SQLite cache. If we've
       already rated that exact article, we reuse the saved answer.
  3. Combine everything and sort so HIGH-importance items appear first.
"""

from datetime import datetime, timedelta, timezone

import httpx

from app import database
from app.config import (
    FINNHUB_API_KEY,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    MAX_HEADLINES_PER_TICKER,
    NEWS_LOOKBACK_DAYS,
)

FINNHUB_BASE = "https://finnhub.io/api/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

# Used to sort: HIGH first, then MEDIUM, then LOW.
IMPORTANCE_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


async def fetch_company_news(client: httpx.AsyncClient, ticker: str) -> list[dict]:
    """
    Get recent news for one ticker from Finnhub.

    Finnhub's "company-news" endpoint needs a date range. We ask for the last
    NEWS_LOOKBACK_DAYS days. It returns a list of articles, newest first-ish;
    we keep only the first MAX_HEADLINES_PER_TICKER to limit how much we rate.
    """
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=NEWS_LOOKBACK_DAYS)

    response = await client.get(
        f"{FINNHUB_BASE}/company-news",
        params={
            "symbol": ticker,
            "from": start.isoformat(),
            "to": today.isoformat(),
            "token": FINNHUB_API_KEY,
        },
    )
    response.raise_for_status()
    articles = response.json()

    # Keep just the newest few so we don't rate dozens of headlines per ticker.
    return articles[:MAX_HEADLINES_PER_TICKER]


async def rate_headline(client: httpx.AsyncClient, headline: str, summary: str) -> dict:
    """
    Ask Gemini to rate one headline.

    We use Gemini's "structured output" feature: by giving it a responseSchema,
    Gemini replies with clean JSON like {"importance": "HIGH", "reason": "..."}
    instead of free-form text we'd have to parse ourselves.
    """
    prompt = (
        "You are a financial analyst. Rate how important this news is for an "
        "investor who holds this stock. Use HIGH only for material, "
        "price-moving news (earnings, M&A, lawsuits, guidance changes, "
        "regulatory action, executive changes). Use LOW for routine or "
        "promotional items. Give a concise one-line reason.\n\n"
        f"Headline: {headline}\n"
        f"Summary: {summary or '(no summary provided)'}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "importance": {"type": "STRING", "enum": ["HIGH", "MEDIUM", "LOW"]},
                    "reason": {"type": "STRING"},
                },
                "required": ["importance", "reason"],
            },
        },
    }

    response = await client.post(
        f"{GEMINI_BASE}/models/{GEMINI_MODEL}:generateContent",
        params={"key": GEMINI_API_KEY},
        json=payload,
    )
    response.raise_for_status()
    data = response.json()

    # Dig the JSON text out of Gemini's response envelope, then parse it.
    import json

    text = data["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(text)

    importance = parsed.get("importance", "LOW").upper()
    if importance not in IMPORTANCE_ORDER:
        importance = "LOW"
    return {"importance": importance, "reason": parsed.get("reason", "")}


async def get_rated_news() -> dict:
    """
    Main entry point used by the API. Returns a dict like:
        {"items": [ ...articles with ratings... ], "errors": [ ... ]}

    Each item looks like:
        {ticker, headline, summary, url, source, datetime,
         importance, reason}
    """
    # Fail loudly-but-gracefully if keys are missing, so the UI can explain.
    if not FINNHUB_API_KEY:
        return {"items": [], "errors": ["FINNHUB_API_KEY is not set."]}
    if not GEMINI_API_KEY:
        return {"items": [], "errors": ["GEMINI_API_KEY is not set."]}

    tickers = database.list_tickers()
    if not tickers:
        return {"items": [], "errors": []}

    items: list[dict] = []
    errors: list[str] = []

    # One shared HTTP client (with a timeout) for all the calls below.
    async with httpx.AsyncClient(timeout=30.0) as client:
        for ticker in tickers:
            try:
                articles = await fetch_company_news(client, ticker)
            except Exception as exc:  # noqa: BLE001 — show the user a friendly message
                errors.append(f"Could not fetch news for {ticker}: {exc}")
                continue

            for article in articles:
                news_id = str(article.get("id", article.get("url", "")))
                headline = article.get("headline", "")
                summary = article.get("summary", "")
                if not headline:
                    continue

                # Use the cached rating if we've seen this article before.
                rating = database.get_cached_rating(news_id)
                if rating is None:
                    try:
                        rating = await rate_headline(client, headline, summary)
                        database.save_rating(
                            news_id, rating["importance"], rating["reason"]
                        )
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"Could not rate a {ticker} headline: {exc}")
                        rating = {"importance": "LOW", "reason": "(rating failed)"}

                items.append(
                    {
                        "news_id": news_id,
                        "ticker": ticker,
                        "headline": headline,
                        "summary": summary,
                        "url": article.get("url", ""),
                        "source": article.get("source", ""),
                        "datetime": article.get("datetime", 0),
                        "importance": rating["importance"],
                        "reason": rating["reason"],
                    }
                )

    # Sort HIGH -> MEDIUM -> LOW, and within each group newest first.
    items.sort(key=lambda i: (IMPORTANCE_ORDER[i["importance"]], -i["datetime"]))
    return {"items": items, "errors": errors}
