"""Central configuration: airports, thresholds, budgets, feeds."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SITE_DATA_DIR = ROOT / "site" / "data"


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Tiny .env loader for local testing (GitHub Actions uses real env vars)."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


load_dotenv()

TRAVELPAYOUTS_TOKEN = os.environ.get("TRAVELPAYOUTS_TOKEN", "")
SERPAPI_KEY = os.environ.get("SERPAPI_KEY", "")
UNSPLASH_ACCESS_KEY = os.environ.get("UNSPLASH_ACCESS_KEY", "")

# --- Home airports -----------------------------------------------------------
# Minnesota departures only (connections elsewhere are fine; the trip must START here).
# Add another MN airport by adding it here and in RSS_ORIGIN_KEYWORDS.
ORIGINS = {
    "MSP": {"name": "Minneapolis–St. Paul", "kind": "home"},
    "RST": {"name": "Rochester, MN", "kind": "home"},
    "DLH": {"name": "Duluth", "kind": "home"},
}

# Departure names whose RSS deals we keep (city names as they appear in headlines).
RSS_ORIGIN_KEYWORDS = {
    "MSP": ["minneapolis", "st. paul", "st paul", "msp"],
    "RST": ["rochester, mn", "rochester mn", "rst"],
    "DLH": ["duluth", "dlh"],
}

MONTHS_AHEAD = 9

# Destinations never shown: US State Dept "Level 4: Do Not Travel" style countries,
# plus Russia/Belarus (cached Aviasales data includes them; not bookable for US travelers).
EXCLUDE_COUNTRIES = {"RU", "BY", "KP", "IR", "SY", "AF", "YE", "LY", "SS", "SO", "ML", "BF", "MM", "UA", "VE", "IQ", "HT", "SD", "CF"}

# --- Scoring -----------------------------------------------------------------
DEAL_THRESHOLD = 0.30      # 30%+ below normal
MISTAKE_THRESHOLD = 0.60   # 60%+ below normal
MIN_BASELINE_POINTS = 3    # need at least this many data points for a % below claim
HISTORY_WINDOW_DAYS = 60
HISTORY_KEEP_DAYS = 180

# --- Student mode: rank trips a student would actually take ------------------
# The top of the list should be short, simple trips (not a 19-night, 2-stop, 35-hour Lagos run).
# A trip "fits" when it passes all three limits; the site's top deal prefers fitting trips.
STUDENT_MODE = {
    "enabled": True,
    "good_nights": (3, 10),      # +good_nights_bonus for round trips this long
    "good_nights_bonus": 6,
    "max_nights": 14,            # longer than this: -long_trip_penalty
    "long_trip_penalty": 10,
    "max_stops": 1,              # 2+ stops in a direction: -many_stops_penalty (per direction)
    "many_stops_penalty": 12,
    "max_outbound_hours": 20,    # outbound longer than this: -long_flight_penalty
    "long_flight_penalty": 8,
}

# --- Price age ---------------------------------------------------------------
# Cached fares can be days old. Older prices are pushed down so fresh ones lead.
PRICE_STALE_DAYS = 4       # older than this: -PRICE_STALE_PENALTY
PRICE_STALE_PENALTY = 10
PRICE_OLD_DAYS = 7         # older than this: kept out of the top 20
PRICE_OLD_PENALTY = 25
SEEN_KEEP_DAYS = 21        # forget route+dates not seen for this long

# --- SerpApi budget ----------------------------------------------------------
SERPAPI_MONTHLY_LIMIT = 250
SERPAPI_SOFT_CAP = 230          # our own ceiling (leaves 20 for manual use)
SERPAPI_SAFETY_MARGIN = 10      # never go below plan_searches_left - this
# The site updates every 2 days (~16 runs/month), so these are effectively per run.
SERPAPI_PER_DAY = 10            # live flight checks per day
SERPAPI_HOTELS_PER_DAY = 4      # live hotel searches per day (10 + 4 = 14/run ≈ 220/month; soft cap still 230)
SERPAPI_REVERIFY_HOURS = 60     # re-use the previous run's live checks for free

# --- Alerts ------------------------------------------------------------------
# OFF by default. Set to True to get a GitHub Issue (and an email / GitHub-app push)
# for standout deals. Nothing is sent while this is False.
ALERTS_ENABLED = False
ALERT_SCORE = 80

# --- RSS feeds (checked 2026-11-29) ------------------------------------------
# Fly4free was checked and dropped: its feeds are Europe-origin deals only.
# The Flight Deal has no MSP feed; its main feed is filtered to Minnesota departures.
RSS_FEEDS = {
    "The Flight Deal": "https://www.theflightdeal.com/feed/",
    "Thrifty Traveler": "https://thriftytraveler.com/feed/",
    # Cloudflare-protected (403 to scripts). Tried politely once; skipped if blocked.
    "Secret Flying": "https://www.secretflying.com/feed/",
}

USER_AGENT = "msp-deal-finder/1.0 (personal, non-commercial; GitHub Actions)"
