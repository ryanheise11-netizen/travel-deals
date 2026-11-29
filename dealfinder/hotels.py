"""Where to stay: live hotel prices for the best trips, via SerpApi's Google Hotels engine.

Shares the SerpApi free plan (250/month) with flight checks: BudgetGuard allows
SERPAPI_HOTELS_PER_DAY hotel searches a day (default 4; one run every 2 days). One search returns many
properties; we keep up to two picks:
  - "Budget pick": cheapest place rated 4.0+ (search is filtered to 4.0+ and sorted by price)
  - "Best rated value": highest rating among places within 1.6x of the budget pick
Results are cached 7 days per city + dates (data/hotels_cache.json), so a trip that
stays on the site keeps its stay info without new searches.

Prices are for `adults=2` (one room for two, the usual double). The site divides by
the number of travelers sharing.
"""
from __future__ import annotations

import json
import time
import urllib.parse

from . import http
from .config import DATA_DIR, SERPAPI_KEY

CACHE_FILE = DATA_DIR / "hotels_cache.json"
TTL = 7 * 86400
SEARCH = "https://serpapi.com/search.json"
ADULTS = 2
MIN_PER_NIGHT = 25   # below this it's almost always a listing error or a dorm bed
MIN_REVIEWS = 15     # a 4.5 from 3 reviews isn't a real rating


def plausible(p: dict) -> bool:
    return (p.get("per_night") or 0) >= MIN_PER_NIGHT and (p.get("reviews") or 0) >= MIN_REVIEWS


def stay_key(city: str, country: str, checkin: str, checkout: str) -> str:
    return f"{city}|{country}|{checkin}|{checkout}"


def load() -> dict:
    if not CACHE_FILE.exists():
        return {}
    c = json.loads(CACHE_FILE.read_text())
    return {k: v for k, v in c.items() if time.time() - v.get("t", 0) < TTL}


def save(cache: dict) -> None:
    CACHE_FILE.write_text(json.dumps(cache, indent=0, sort_keys=True))


def google_hotels_url(city: str, country: str, checkin: str, checkout: str) -> str:
    q = urllib.parse.quote_plus(f"hotels in {city}, {country}")
    return f"https://www.google.com/travel/search?q={q}&checkin={checkin}&checkout={checkout}&adults={ADULTS}&hl=en&gl=us&curr=USD"


def _pick(p: dict, city: str, country: str, checkin: str, checkout: str) -> dict | None:
    total = (p.get("total_rate") or {}).get("extracted_lowest")
    night = (p.get("rate_per_night") or {}).get("extracted_lowest")
    if not total or not night:
        return None
    img = (p.get("images") or [{}])[0].get("thumbnail")
    return {
        "name": p.get("name"),
        "type": p.get("type") or "hotel",
        "per_night": round(night),
        "total": round(total),
        "rating": p.get("overall_rating"),
        "reviews": p.get("reviews"),
        "stars": p.get("extracted_hotel_class") or p.get("hotel_class"),
        "image": img,
        "link": p.get("link") or google_hotels_url(city, country, checkin, checkout),
    }


def search(city: str, country: str, checkin: str, checkout: str) -> dict:
    params = {
        "engine": "google_hotels",
        "q": f"{city}, {country}",
        "check_in_date": checkin,
        "check_out_date": checkout,
        "adults": str(ADULTS),
        "currency": "USD",
        "gl": "us",
        "hl": "en",
        "sort_by": "3",   # lowest price
        "rating": "8",    # 4.0+ only, so "cheapest" isn't a dump
        "api_key": SERPAPI_KEY,
    }
    return http.get_json(SEARCH, params, timeout=60)


def parse(resp: dict, city: str, country: str, checkin: str, checkout: str) -> dict:
    props = [x for x in (_pick(p, city, country, checkin, checkout) for p in resp.get("properties") or []) if x and plausible(x)]
    out = {"t": int(time.time()), "adults": ADULTS, "picks": [],
           "search_url": google_hotels_url(city, country, checkin, checkout)}
    if not props:
        return out
    budget = min(props, key=lambda x: x["total"])
    budget["pick"] = "Budget pick"
    out["picks"].append(budget)
    pool = [x for x in props if x is not budget and x["total"] <= budget["total"] * 1.6 and x.get("rating")]
    if pool:
        best = max(pool, key=lambda x: (x["rating"], x.get("reviews") or 0))
        if (best.get("rating") or 0) > (budget.get("rating") or 0):
            best["pick"] = "Best rated value"
            out["picks"].append(best)
    return out


def apply(deal: dict, stay: dict) -> None:
    if not stay or not stay.get("picks"):
        return
    stay = {**stay, "picks": [p for p in stay["picks"] if plausible(p)]}  # also cleans older cached results
    if not stay["picks"]:
        return
    deal["stay"] = {"adults": stay["adults"], "picks": stay["picks"], "search_url": stay["search_url"],
                    "checked_at": stay["t"]}
    deal["trip_total_pp"] = round(deal["price"] + stay["picks"][0]["total"] / stay["adults"])


def enrich(deals: list[dict], guard, allow_paid: bool = True, log=print) -> int:
    """Attach stays to round trips. Cached results are free; new searches only for the
    best live-verified trips, within the guard's daily hotel allowance."""
    cache = load()
    made = 0
    eligible = [d for d in deals if d.get("trip") == "RT" and d.get("depart") and d.get("return")
                and d.get("city") and 2 <= (d.get("nights") or 0) <= 21]
    for d in eligible:  # free re-use first
        k = stay_key(d["city"], d.get("country", ""), d["depart"], d["return"])
        if k in cache:
            apply(d, cache[k])
    if allow_paid and SERPAPI_KEY:
        if guard.account_left is None:
            guard.refresh_account()
        todo = sorted([d for d in eligible if d.get("verified") and "stay" not in d], key=lambda d: -d["score"])
        for d in todo:
            if guard.remaining("hotel") <= 0:
                break
            k = stay_key(d["city"], d.get("country", ""), d["depart"], d["return"])
            try:
                resp = search(d["city"], d.get("country", ""), d["depart"], d["return"])
            except Exception as e:
                log(f"  ! Hotels {d['city']}: {e}")
                continue
            if (resp.get("search_metadata") or {}).get("status") == "Success":
                guard.record("hotel")
                made += 1
            cache[k] = parse(resp, d["city"], d.get("country", ""), d["depart"], d["return"])
            apply(d, cache[k])
            p = cache[k]["picks"]
            log(f"  Hotels {d['city']} {d['depart']}→{d['return']}: "
                + (f"{p[0]['name']} ${p[0]['total']} total (${p[0]['per_night']}/night)" if p else "no properties"))
        guard.save()
    save(cache)
    with_stay = sum(1 for d in deals if d.get("stay"))
    log(f"  Hotels: {made} new search(es), {with_stay} trip(s) with a stay price")
    return made
