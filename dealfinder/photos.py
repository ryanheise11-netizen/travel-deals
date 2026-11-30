"""Destination photos from the Unsplash API, cached forever per city in data/photos.json.

Unsplash API guidelines followed:
  - hotlink the returned images.unsplash.com URLs (never re-host)
  - credit "Photo by <name> on Unsplash", both linked, with utm_source/utm_medium
  - ping links.download_location when a photo is first used
Demo apps get 50 requests/hour; each new photo costs 2 (search + download ping),
so we cap new lookups per run.
"""
from __future__ import annotations

import json

from . import http
from .config import DATA_DIR, UNSPLASH_ACCESS_KEY

PHOTOS_FILE = DATA_DIR / "photos.json"
API = "https://api.unsplash.com"
APP_NAME = "msp_deals"
MAX_NEW_PER_RUN = 22  # x2 requests each; demo limit is 50/hour (one run every 2 days)
UTM = f"utm_source={APP_NAME}&utm_medium=referral"


def _h() -> dict:
    return {"Authorization": f"Client-ID {UNSPLASH_ACCESS_KEY}", "Accept-Version": "v1"}


def load() -> dict:
    return json.loads(PHOTOS_FILE.read_text()) if PHOTOS_FILE.exists() else {}


def save(cache: dict) -> None:
    PHOTOS_FILE.write_text(json.dumps(cache, indent=0, sort_keys=True))


def _search(query: str) -> dict | None:
    r = http.get_json(f"{API}/search/photos",
                      {"query": query, "per_page": 5, "orientation": "landscape",
                       "content_filter": "high", "order_by": "relevant"}, _h())
    res = r.get("results") or []
    # prefer well-liked photos among the top results
    res.sort(key=lambda p: -(p.get("likes") or 0))
    return res[0] if res else None


def lookup(city: str, country: str, query: str | None = None) -> dict | None:
    p = _search(query) if query else (_search(f"{city} {country} city") or _search(city))
    if not p:
        return None
    try:  # required by the API guidelines when a photo is used
        http.get(p["links"]["download_location"], headers=_h(), retries=0)
    except Exception:
        pass
    raw = p["urls"]["raw"]
    sep = "&" if "?" in raw else "?"
    return {
        "url": f"{raw}{sep}w=1200&h=800&fit=crop&q=70&auto=format",
        "thumb": f"{raw}{sep}w=600&h=400&fit=crop&q=60&auto=format",
        "color": p.get("color") or "#556",
        "alt": p.get("alt_description") or f"{city}, {country}",
        "photographer": p["user"]["name"],
        "profile": f"{p['user']['links']['html']}?{UTM}",
        "photo_page": f"{p['links']['html']}?{UTM}",
        "unsplash": f"https://unsplash.com/?{UTM}",
    }


def ensure(cities: list[tuple[str, str, str]], log=print) -> dict:
    """cities: (city_code, city_name, country). Returns the full cache."""
    cache = load()
    if not UNSPLASH_ACCESS_KEY:
        log("  Unsplash: no key set, skipping photos")
        return cache
    new = 0
    for code, name, country, *q in cities:
        if code in cache:
            continue
        if new >= MAX_NEW_PER_RUN:
            break
        try:
            cache[code] = lookup(name, country, q[0] if q else None)
        except http.HttpError as e:
            log(f"  ! Unsplash {name}: HTTP {e.status}")
            if e.status in (403, 429):  # rate limited: stop for this run
                break
            continue
        except Exception as e:
            log(f"  ! Unsplash {name}: {e}")
            continue
        new += 1
    missing = sum(1 for c, *_ in cities if not cache.get(c))
    log(f"  Unsplash: {new} new photos, {missing} destinations still without one")
    save(cache)
    return cache
