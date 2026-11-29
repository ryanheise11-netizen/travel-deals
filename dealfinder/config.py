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
# kind: "home" = your airports; "drive" = worth-a-drive options.
# drive_hours = rough driving time from Rochester, MN (for the badge).
ORIGINS = {
    "MSP": {"name": "Minneapolis–St. Paul", "kind": "home", "drive_hours": 1.3},
    "RST": {"name": "Rochester, MN", "kind": "home", "drive_hours": 0.2},
    "LSE": {"name": "La Crosse, WI", "kind": "home", "drive_hours": 1.3},
    "ORD": {"name": "Chicago O'Hare", "kind": "drive", "drive_hours": 5.5},
    "DSM": {"name": "Des Moines", "kind": "drive", "drive_hours": 3.3},
}

# Hub cities whose RSS deals we keep (city names as they appear in headlines).
RSS_ORIGIN_KEYWORDS = {
    "MSP": ["minneapolis", "st. paul", "st paul", "msp"],
    "RST": ["rochester, mn", "rochester mn", "rst"],
    "LSE": ["la crosse", "lse"],
    "ORD": ["chicago", "ord", "o'hare"],
    "DSM": ["des moines", "dsm"],
}
# Deals from these get a "nearby hub" tag (still a drive/cheap hop away).
RSS_NEARBY_KEYWORDS = ["milwaukee", "madison", "omaha", "sioux falls", "fargo", "eau claire",
                       "multiple us cities", "many us cities", "various us cities", "several us cities"]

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

# --- SerpApi budget ----------------------------------------------------------
SERPAPI_MONTHLY_LIMIT = 250
SERPAPI_SOFT_CAP = 230          # our own ceiling (leaves 20 for manual use)
SERPAPI_SAFETY_MARGIN = 10      # never go below plan_searches_left - this
SERPAPI_PER_DAY = 5             # live flight checks per day
SERPAPI_HOTELS_PER_DAY = 2      # live hotel searches per day (5 + 2 = 7/day ≈ 210/month)
SERPAPI_REVERIFY_HOURS = 48

# --- Alerts ------------------------------------------------------------------
# OFF by default. Set to True to get a GitHub Issue (and an email / GitHub-app push)
# for standout deals. Nothing is sent while this is False.
ALERTS_ENABLED = False
ALERT_SCORE = 80

# --- RSS feeds (checked 2026-11-29) ------------------------------------------
# Fly4free was checked and dropped: its feeds are Europe-origin deals only.
# The Flight Deal only has per-city feeds for big hubs (Chicago yes, MSP no).
RSS_FEEDS = {
    "The Flight Deal": "https://www.theflightdeal.com/feed/",
    "The Flight Deal (Chicago)": "https://www.theflightdeal.com/category/flight-deals/chicago/feed/",
    "Thrifty Traveler": "https://thriftytraveler.com/feed/",
    # Cloudflare-protected (403 to scripts). Tried politely once; skipped if blocked.
    "Secret Flying": "https://www.secretflying.com/feed/",
}

USER_AGENT = "msp-deal-finder/1.0 (personal, non-commercial; GitHub Actions)"
