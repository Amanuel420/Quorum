"""
demo_data.py
------------
Sample data used ONLY as a graceful fallback when the live FMP feed can't be
reached (e.g. the free-tier rate limit returns 429). It lets the UI render the
full social experience — profile cards, party badges, feed posts, estimated
returns — so the design is viewable even when the upstream feed is unavailable.

The API marks these responses with `"demo": true` and a note, and the frontend
shows a small banner. As soon as FMP responds again, real data takes over and
none of this is used.

Names/parties below are real, well-known congressional traders so the party
badges look correct; the trade details and returns are illustrative samples.
"""

# Profile cards. Shape matches build_profiles()'s output exactly.
DEMO_PROFILES = [
    {"name": "Nancy Pelosi", "state": "CA", "chamber": "house", "party": "Democrat",
     "trade_count": 38, "top_tickers": ["NVDA", "AAPL", "GOOGL"],
     "est_performance": 12.4, "last_trade_date": "2026-06-18"},
    {"name": "Tommy Tuberville", "state": "AL", "chamber": "senate", "party": "Republican",
     "trade_count": 29, "top_tickers": ["MSFT", "XOM", "JPM"],
     "est_performance": 4.1, "last_trade_date": "2026-06-15"},
    {"name": "Ro Khanna", "state": "CA", "chamber": "house", "party": "Democrat",
     "trade_count": 57, "top_tickers": ["MU", "AMT", "VMC"],
     "est_performance": -2.7, "last_trade_date": "2026-06-12"},
    {"name": "Josh Gottheimer", "state": "NJ", "chamber": "house", "party": "Democrat",
     "trade_count": 22, "top_tickers": ["AMZN", "META", "DIS"],
     "est_performance": 6.8, "last_trade_date": "2026-06-10"},
    {"name": "Dan Crenshaw", "state": "TX", "chamber": "house", "party": "Republican",
     "trade_count": 14, "top_tickers": ["LMT", "RTX", "CVX"],
     "est_performance": 3.2, "last_trade_date": "2026-06-08"},
    {"name": "Mark Warner", "state": "VA", "chamber": "senate", "party": "Democrat",
     "trade_count": 27, "top_tickers": ["FITB", "IWD", "LNG"],
     "est_performance": -1.1, "last_trade_date": "2026-06-05"},
    {"name": "John Boozman", "state": "AR", "chamber": "senate", "party": "Republican",
     "trade_count": 44, "top_tickers": ["SCHP", "CMBS", "VTI"],
     "est_performance": 1.9, "last_trade_date": "2026-06-03"},
]

# Feed posts. Shape matches get_followed_feed()'s output exactly.
DEMO_FEED = [
    {"name": "Nancy Pelosi", "state": "CA", "chamber": "house", "party": "Democrat",
     "ticker": "NVDA", "transactionType": "Purchase", "transactionDate": "2026-06-18",
     "amount": "$1,000,001 - $5,000,000", "asset": "NVIDIA Corp",
     "trade_price": 142.10, "current_price": 159.80, "est_return": 12.5},
    {"name": "Josh Gottheimer", "state": "NJ", "chamber": "house", "party": "Democrat",
     "ticker": "AMZN", "transactionType": "Purchase", "transactionDate": "2026-06-16",
     "amount": "$15,001 - $50,000", "asset": "Amazon.com Inc",
     "trade_price": 198.40, "current_price": 211.90, "est_return": 6.8},
    {"name": "Tommy Tuberville", "state": "AL", "chamber": "senate", "party": "Republican",
     "ticker": "XOM", "transactionType": "Sale", "transactionDate": "2026-06-15",
     "amount": "$50,001 - $100,000", "asset": "Exxon Mobil Corp",
     "trade_price": 118.60, "current_price": 114.20, "est_return": -3.7},
    {"name": "Dan Crenshaw", "state": "TX", "chamber": "house", "party": "Republican",
     "ticker": "LMT", "transactionType": "Purchase", "transactionDate": "2026-06-08",
     "amount": "$1,001 - $15,000", "asset": "Lockheed Martin Corp",
     "trade_price": 472.30, "current_price": 487.50, "est_return": 3.2},
    {"name": "Mark Warner", "state": "VA", "chamber": "senate", "party": "Democrat",
     "ticker": "LNG", "transactionType": "Purchase", "transactionDate": "2026-06-05",
     "amount": "$15,001 - $50,000", "asset": "Cheniere Energy Inc",
     "trade_price": 231.00, "current_price": 228.40, "est_return": -1.1},
]

DEMO_NOTE = (
    "Showing sample data — the live congressional feed is temporarily "
    "unavailable (FMP free-tier rate limit). This is a preview of the design; "
    "real trades return automatically once the limit resets."
)
