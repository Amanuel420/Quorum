"""
parties.py
----------
Adds party affiliation (Democrat / Republican / Independent) to members.

Why a separate source?
FMP's free congressional-trading feed does NOT include party. So we enrich it
with the public-domain **unitedstates/congress-legislators** dataset, which lists
every current member of Congress with their name, state, chamber and party.

  Source: https://unitedstates.github.io/congress-legislators/legislators-current.json
  License: public domain (CC0). No API key required.

How it works:
  1. On first use we download the dataset once and build a name -> party map.
  2. We cache it in memory for the life of the process AND on disk (a small JSON
     file next to the database) so restarts don't re-download. Cache is refreshed
     when it's older than PARTY_CACHE_TTL_DAYS.
  3. lookup_party("Nancy Pelosi") -> "Democrat" (or "" if we can't match).

Name matching is forgiving: Congress disclosure names don't always match the
dataset exactly (nicknames, middle names), so we try a full-name match first and
fall back to a unique last-name match.
"""

import json
import os
import time

import httpx

# Where to cache the downloaded dataset. Sits next to the SQLite db.
_CACHE_PATH = os.path.join(os.path.dirname(__file__), "..", "parties_cache.json")
LEGISLATORS_URL = (
    "https://unitedstates.github.io/congress-legislators/legislators-current.json"
)
PARTY_CACHE_TTL_DAYS = 7

# Official headshots from the public-domain unitedstates/images project,
# keyed by the same bioguide id that's in the legislators dataset. 225x275 is
# the smallest size (fast to load). No API key required.
PHOTO_URL = "https://unitedstates.github.io/images/congress/225x275/{bioguide}.jpg"

# In-process caches (built once, reused across requests).
_full_name_party: dict[str, str] = {}   # "nancy pelosi" -> "Democrat"
_last_name_party: dict[str, str | None] = {}  # "pelosi" -> "Democrat" (None = ambiguous)
_full_name_bioguide: dict[str, str] = {}   # "nancy pelosi" -> "P000197"
_last_name_bioguide: dict[str, str | None] = {}  # "pelosi" -> bioguide (None = ambiguous)
_loaded = False


def _norm(s: str) -> str:
    """Lower-case and collapse whitespace for forgiving comparisons."""
    return " ".join((s or "").lower().split())


def _build_maps(legislators: list[dict]) -> None:
    """Populate the in-process lookup maps from the raw dataset."""
    global _full_name_party, _last_name_party
    global _full_name_bioguide, _last_name_bioguide
    full: dict[str, str] = {}
    full_bio: dict[str, str] = {}
    last_seen: dict[str, set[str]] = {}  # last name -> set of parties seen
    last_bio: dict[str, set[str]] = {}   # last name -> set of bioguide ids seen

    for member in legislators:
        name = member.get("name", {})
        terms = member.get("terms") or [{}]
        party = terms[-1].get("party", "")
        bioguide = member.get("id", {}).get("bioguide", "")
        if not party:
            continue

        first = name.get("first", "")
        last = name.get("last", "")
        official = name.get("official_full", "")

        # Index under every reasonable spelling of the full name.
        for variant in (official, f"{first} {last}"):
            key = _norm(variant)
            if key:
                full[key] = party
                if bioguide:
                    full_bio[key] = bioguide

        if last:
            last_seen.setdefault(_norm(last), set()).add(party)
            if bioguide:
                last_bio.setdefault(_norm(last), set()).add(bioguide)

    # A last-name fallback is only safe when it's unambiguous. If two members
    # share a last name (different party/person), we record None (don't guess).
    _last_name_party = {
        last: (next(iter(p)) if len(p) == 1 else None) for last, p in last_seen.items()
    }
    _last_name_bioguide = {
        last: (next(iter(b)) if len(b) == 1 else None) for last, b in last_bio.items()
    }
    _full_name_party = full
    _full_name_bioguide = full_bio


def _load_from_disk() -> list[dict] | None:
    """Return cached legislators if the on-disk cache exists and is fresh."""
    try:
        if not os.path.exists(_CACHE_PATH):
            return None
        age_days = (time.time() - os.path.getmtime(_CACHE_PATH)) / 86400
        if age_days > PARTY_CACHE_TTL_DAYS:
            return None
        with open(_CACHE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001 — a bad cache should never break the app
        return None


def _save_to_disk(legislators: list[dict]) -> None:
    try:
        with open(_CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump(legislators, fh)
    except Exception:  # noqa: BLE001 — caching is best-effort
        pass


async def ensure_loaded(client: httpx.AsyncClient) -> None:
    """
    Make sure the party maps are built. Cheap to call repeatedly — it returns
    immediately once loaded. Uses the disk cache first, downloads if needed.
    Never raises: if we can't get the data, lookups just return "".
    """
    global _loaded
    if _loaded:
        return

    legislators = _load_from_disk()
    if legislators is None:
        try:
            resp = await client.get(LEGISLATORS_URL, timeout=30.0)
            resp.raise_for_status()
            legislators = resp.json()
            _save_to_disk(legislators)
        except Exception:  # noqa: BLE001 — degrade gracefully to no party data
            _loaded = True
            return

    _build_maps(legislators)
    _loaded = True


def lookup_party(name: str) -> str:
    """
    Return "Democrat" / "Republican" / "Independent" for a member name,
    or "" if we can't confidently match. Call ensure_loaded() first.
    """
    key = _norm(name)
    if not key:
        return ""

    # 1) Exact full-name match.
    if key in _full_name_party:
        return _full_name_party[key]

    # 2) Unique last-name fallback ("First Last" -> match on "Last").
    parts = key.split()
    if parts:
        party = _last_name_party.get(parts[-1])
        if party:
            return party

    return ""


def lookup_bioguide(name: str) -> str:
    """Return the member's bioguide id, or "" if we can't confidently match."""
    key = _norm(name)
    if not key:
        return ""
    if key in _full_name_bioguide:
        return _full_name_bioguide[key]
    parts = key.split()
    if parts:
        bio = _last_name_bioguide.get(parts[-1])
        if bio:
            return bio
    return ""


def photo_url(name: str) -> str:
    """Official headshot URL for a member, or "" if we can't match them."""
    bio = lookup_bioguide(name)
    return PHOTO_URL.format(bioguide=bio) if bio else ""
