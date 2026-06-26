"""
congress.py
-----------
Shows recent congressional stock trades using Financial Modeling Prep (FMP).

Why FMP instead of Finnhub?
Finnhub's congressional-trading endpoint is premium-only (it returns 403 on a
free key). FMP's free tier exposes a "latest trades" feed for both chambers,
and — importantly — it is *member-centric*: every record has the member's name.
That fits the "follow a member" feature much better.

How the free tier works (learned by probing the API):
  * Endpoints: /stable/house-latest and /stable/senate-latest
  * They return the 100 most recent trades per page (use ?page=0,1,2,...).
  * Do NOT pass a "limit" param — on the free plan a large limit returns 402.

Our approach:
  1. Pull the latest few pages from both chambers.
  2. If you follow specific members, keep only trades whose name matches.
     (Follow nobody -> show the most recent trades across everyone.)
  3. Normalize + sort newest first.
"""

from collections import Counter

import httpx

from app import database, demo_data, parties, prices
from app.config import CONGRESS_PAGES, FMP_API_KEY

FMP_BASE = "https://financialmodelingprep.com/stable"

# --- API-quota guard rails -------------------------------------------------
# FMP's free tier allows only ~250 calls/DAY, and get_trade_date_price() hits
# FMP once per (ticker, date) on a cache miss. So we bound how much pricing a
# single request can do. Cached prices are free, so these caps only limit the
# expensive *cold* loads; once a price is cached it's reused forever.
#
# When estimating a member's performance, only price their N most recent trades.
PERF_SAMPLE_TRADES = 3
# Only compute performance for the most-active members (the ones shown first).
# Others show "—" until their cards are loaded with a warmer cache.
PERF_MAX_MEMBERS = 8
# Hard cap on trade-date price lookups per profiles request (safety net).
PERF_PRICE_BUDGET = 30
# Cap how many trades the social feed prices per refresh (each is one FMP call).
FEED_PRICE_LIMIT = 15
# Cap how many feed trades we show.
FEED_MAX_TRADES = 40


async def _fetch_feed(client: httpx.AsyncClient, chamber: str) -> list[dict]:
    """
    Fetch the latest trades for one chamber ("house" or "senate").

    We page through CONGRESS_PAGES pages. Each page returns up to 100 trades.
    We stop early if a page comes back empty or short (means we hit the end).
    """
    out: list[dict] = []
    for page in range(CONGRESS_PAGES):
        response = await client.get(
            f"{FMP_BASE}/{chamber}-latest",
            params={"page": page, "apikey": FMP_API_KEY},  # note: no "limit"!
        )
        # On the FREE plan, page 0 works but page 1+ returns 402. If a *later*
        # page is paywalled, just stop and keep what we already have. If page 0
        # itself fails, that's a real error worth raising.
        if response.status_code != 200:
            if page == 0:
                response.raise_for_status()
            break
        rows = response.json()
        if not isinstance(rows, list) or not rows:
            break
        for r in rows:
            r["_chamber"] = chamber  # remember which chamber it came from
        out.extend(rows)
        if len(rows) < 100:
            break
    return out


def _full_name(trade: dict) -> str:
    """Build 'First Last' from the FMP record."""
    first = (trade.get("firstName") or "").strip()
    last = (trade.get("lastName") or "").strip()
    return f"{first} {last}".strip()


def _matches_followed(name: str, followed: list[str]) -> bool:
    """
    Forgiving name match: case-insensitive, partial in either direction.
    So following "Pelosi" matches "Nancy Pelosi", and vice-versa.
    """
    n = name.lower()
    for member in followed:
        m = member.lower().strip()
        if m and (m in n or n in m):
            return True
    return False


async def get_congress_trades() -> dict:
    """
    Main entry point for the API. Returns:
        {"trades": [...], "errors": [...], "note": "..."}

    Each trade is normalized to:
        {name, chamber, ticker, transactionType, transactionDate, amount,
         asset}
    """
    if not FMP_API_KEY:
        return {
            "trades": [],
            "errors": ["FMP key is not set (add FMP=... to your .env)."],
            "note": "",
        }

    followed = database.list_members()
    note = ""
    if not followed:
        note = "Following nobody yet — showing the most recent trades across Congress. Add a member to filter to just them."

    raw: list[dict] = []
    errors: list[str] = []

    async with httpx.AsyncClient(timeout=30.0) as client:
        await parties.ensure_loaded(client)  # so we can tag each trade's party
        for chamber in ("house", "senate"):
            try:
                raw.extend(await _fetch_feed(client, chamber))
            except Exception as exc:  # noqa: BLE001 — surface a friendly message
                errors.append(f"Could not fetch {chamber} trades: {exc}")

    # Collect every member present in the (free-tier) feed, so we can show the
    # user who is actually available to filter on when their pick isn't here.
    available = sorted({_full_name(t) for t in raw if _full_name(t)})

    trades: list[dict] = []
    for t in raw:
        name = _full_name(t)
        # If following specific members, drop everyone else.
        if followed and not _matches_followed(name, followed):
            continue
        trades.append(
            {
                "name": name or "Unknown",
                "chamber": t.get("_chamber", ""),
                "party": parties.lookup_party(name),
                "ticker": t.get("symbol", ""),
                "transactionType": t.get("type", ""),
                "transactionDate": t.get("transactionDate", ""),
                "amount": t.get("amount", ""),  # already a string range like "$1,001 - $15,000"
                "asset": t.get("assetDescription", ""),
            }
        )

    # Newest first (transactionDate is an ISO date string like "2024-05-01").
    trades.sort(key=lambda x: x["transactionDate"], reverse=True)

    # When showing everyone (no member filter), cap the list so the page stays tidy.
    if not followed:
        trades = trades[:50]

    # If you're filtering by member(s) but nobody matched, explain why: on the
    # free tier we only see the most recent ~200 trades, so a member who hasn't
    # traded lately simply isn't in the feed yet.
    if followed and not trades and available:
        note = (
            "No recent trades for the member(s) you follow. FMP's free tier only "
            "shows the ~200 most recent trades, and they're not in it right now. "
            "Members currently in the feed: " + ", ".join(available)
        )

    return {"trades": trades, "errors": errors, "note": note, "available": available}


# ===========================================================================
# Social features (Phase A): profiles, feed, search
# ===========================================================================

def _state_from_district(district: str) -> str:
    """
    Derive a 2-letter state from FMP's 'district' field.
    House districts look like 'PA03' -> 'PA'. If we can't tell, return ''.
    (Party is NOT in the free data, so we don't attempt it.)
    """
    d = (district or "").strip()
    return d[:2].upper() if len(d) >= 2 and d[:2].isalpha() else ""


def _normalize(t: dict) -> dict:
    """Turn one raw FMP record into the shape our social UI uses."""
    name = _full_name(t) or "Unknown"
    # Party comes from the legislators dataset (parties.ensure_loaded must have
    # run first); "" if we couldn't confidently match the name.
    return {
        "name": name,
        "state": _state_from_district(t.get("district", "")),
        "chamber": t.get("_chamber", ""),
        "party": parties.lookup_party(name),
        "photo": parties.photo_url(name),
        "ticker": t.get("symbol", ""),
        "transactionType": t.get("type", ""),
        "transactionDate": t.get("transactionDate", ""),
        "amount": t.get("amount", ""),
        "asset": t.get("assetDescription", ""),
    }


async def _get_raw_feed(client: httpx.AsyncClient) -> tuple[list[dict], list[str]]:
    """Fetch both chambers' latest feeds. Returns (raw_records, errors)."""
    # Make sure party data is ready before we _normalize() any records.
    await parties.ensure_loaded(client)
    raw: list[dict] = []
    errors: list[str] = []
    for chamber in ("house", "senate"):
        try:
            raw.extend(await _fetch_feed(client, chamber))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Could not fetch {chamber} trades: {exc}")
    return raw, errors


async def build_profiles(search: str = "") -> dict:
    """
    Build a profile card for every member currently in the feed.

    Each profile: name, state, chamber, party, trade_count, top_tickers,
    est_performance (avg % price change of their recent trades since trade date),
    last_trade_date, and is_following.

    `search` (optional) filters profiles by name (case-insensitive substring).
    """
    if not FMP_API_KEY:
        return {"profiles": [], "errors": ["FMP key is not set."]}

    followed = database.list_members()
    q = search.lower().strip()

    async with httpx.AsyncClient(timeout=30.0) as client:
        raw, errors = await _get_raw_feed(client)

        # Group every trade by member name.
        by_member: dict[str, list[dict]] = {}
        for record in raw:
            norm = _normalize(record)
            by_member.setdefault(norm["name"], []).append(norm)

        # Phase 1 — build every card CHEAPLY (no price calls yet). Each card
        # keeps its recent trades so we can price the top ones in phase 2.
        profiles: list[dict] = []
        for name, trades in by_member.items():
            if q and q not in name.lower():
                continue

            tickers = [t["ticker"] for t in trades if t["ticker"]]
            top = [sym for sym, _ in Counter(tickers).most_common(3)]
            last_date = max((t["transactionDate"] for t in trades), default="")

            profiles.append(
                {
                    "name": name,
                    "state": trades[0]["state"],
                    "chamber": trades[0]["chamber"],
                    # Party + photo already resolved per-record in _normalize().
                    "party": trades[0]["party"],
                    "photo": trades[0]["photo"],
                    "trade_count": len(trades),
                    "top_tickers": top,
                    "est_performance": None,  # filled in below for the top members
                    "last_trade_date": last_date,
                    "is_following": _matches_followed(name, followed),
                    "_recent": sorted(trades, key=lambda x: x["transactionDate"], reverse=True),
                }
            )

        # Most active first, so the members shown at the top get priced.
        profiles.sort(key=lambda p: p["trade_count"], reverse=True)

        # Phase 2 — estimate performance for only the top few members, under a
        # hard call budget. Keeps a cold load well within FMP's daily quota.
        budget = PERF_PRICE_BUDGET
        for p in profiles[:PERF_MAX_MEMBERS]:
            changes: list[float] = []
            for t in p["_recent"][:PERF_SAMPLE_TRADES]:
                if budget <= 0:
                    break
                if not t["ticker"]:
                    continue
                tp = await prices.get_trade_date_price(client, t["ticker"], t["transactionDate"])
                budget -= 1  # one FMP call (or a free cache hit) consumed
                cp = await prices.get_current_price(client, t["ticker"])  # Finnhub
                pc = prices.pct_change(tp, cp)
                if pc is not None:
                    changes.append(pc)
            if changes:
                p["est_performance"] = round(sum(changes) / len(changes), 1)

        # Drop the internal helper field before returning.
        for p in profiles:
            p.pop("_recent", None)

    # Live feed unavailable (e.g. rate limit) and nothing to show? Fall back to
    # sample data so the UI is still viewable. Disappears once FMP recovers.
    if errors and not profiles:
        return _demo_profiles(followed, q)

    # Already sorted most-active-first above.
    return {"profiles": profiles, "errors": errors}


def _demo_profiles(followed: list[str], q: str) -> dict:
    """Sample profile cards, with live follow-state and search applied."""
    out = []
    for p in demo_data.DEMO_PROFILES:
        if q and q not in p["name"].lower():
            continue
        out.append({
            **p,
            "photo": parties.photo_url(p["name"]),
            "is_following": _matches_followed(p["name"], followed),
        })
    out.sort(key=lambda p: p["trade_count"], reverse=True)
    return {"profiles": out, "errors": [], "note": demo_data.DEMO_NOTE, "demo": True}


async def get_followed_feed() -> dict:
    """
    Social feed: recent trades from members you follow, newest first, each
    enriched with an estimated return (trade-date price vs current price).
    """
    if not FMP_API_KEY:
        return {"trades": [], "errors": ["FMP key is not set."], "note": ""}

    followed = database.list_members()
    if not followed:
        return {
            "trades": [],
            "errors": [],
            "note": "You're not following anyone yet. Follow members to build your feed.",
        }

    async with httpx.AsyncClient(timeout=30.0) as client:
        raw, errors = await _get_raw_feed(client)

        # Keep only followed members, newest first, capped for quota safety.
        mine = [_normalize(r) for r in raw]
        mine = [t for t in mine if _matches_followed(t["name"], followed)]
        mine.sort(key=lambda x: x["transactionDate"], reverse=True)
        mine = mine[:FEED_MAX_TRADES]

        # Only price the most recent FEED_PRICE_LIMIT posts (each trade-date
        # lookup is one FMP call on a cache miss). Older posts still show, just
        # without an estimated return until a warmer cache fills them in.
        for i, t in enumerate(mine):
            if i >= FEED_PRICE_LIMIT:
                t["trade_price"] = t["current_price"] = t["est_return"] = None
                continue
            tp = await prices.get_trade_date_price(client, t["ticker"], t["transactionDate"])
            cp = await prices.get_current_price(client, t["ticker"])
            t["trade_price"] = tp
            t["current_price"] = cp
            t["est_return"] = prices.pct_change(tp, cp)

    # Live feed unavailable and nothing for the people you follow? Show a sample
    # feed so the design is viewable. Replaced by real data once FMP recovers.
    if errors and not mine:
        feed = [{**t, "photo": parties.photo_url(t["name"])} for t in demo_data.DEMO_FEED]
        return {"trades": feed, "errors": [], "note": demo_data.DEMO_NOTE, "demo": True}

    return {"trades": mine, "errors": errors, "note": ""}
