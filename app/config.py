"""
config.py
---------
One place to read every setting from the environment.

Other modules import from here (e.g. `from app.config import FINNHUB_API_KEY`)
so that environment variables are read in exactly one spot. This makes it easy
to see everything the app needs, and means we never hardcode a secret in code.
"""

import os

from dotenv import load_dotenv

# When running locally, load_dotenv() reads the ".env" file and copies its
# values into the environment. On Railway there is no .env file — the platform
# injects the variables for us — and load_dotenv() simply does nothing.
load_dotenv()


def _get_int(name: str, default: int) -> int:
    """Read an integer env var, falling back to a default if it's missing/blank."""
    value = os.getenv(name, "").strip()
    return int(value) if value.isdigit() else default


# --- Finnhub ---------------------------------------------------------------
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")

# --- Gemini ----------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

# --- Financial Modeling Prep (congressional trades, Phase 3) ---------------
# We read FMP_API_KEY, but also accept the shorter name "FMP" for convenience.
FMP_API_KEY = os.getenv("FMP_API_KEY") or os.getenv("FMP", "")
# How many pages (100 trades each) of the "latest" feed to scan per chamber.
# NOTE: FMP's FREE tier only serves page 0 (page 1+ returns 402). Keep this at
# 1 unless you upgrade your FMP plan, in which case raise it for more history.
CONGRESS_PAGES = _get_int("CONGRESS_PAGES", 1)

# --- Email (Phase 2) -------------------------------------------------------
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
ALERT_EMAIL_TO = os.getenv("ALERT_EMAIL_TO", "")
ALERT_EMAIL_FROM = os.getenv("ALERT_EMAIL_FROM", "onboarding@resend.dev")

# --- App settings ----------------------------------------------------------
DATABASE_PATH = os.getenv("DATABASE_PATH", "stocks.db")
NEWS_LOOKBACK_DAYS = _get_int("NEWS_LOOKBACK_DAYS", 7)
MAX_HEADLINES_PER_TICKER = _get_int("MAX_HEADLINES_PER_TICKER", 5)
