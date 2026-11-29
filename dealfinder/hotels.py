"""Where to stay: live hotel prices for the best trips, via SerpApi's Google Hotels engine.

Shares the SerpApi free plan (250/month) with flight checks: BudgetGuard allows
SERPAPI_HOTELS_PER_DAY hotel searches a day (default 4; one run every 2 days). One search returns many
properties (3-4 star, rated 4.0+, Google's default order); we keep up to three picks:
  - "Budget pick": the cheapest
  - "Mid-range pick": the middle price (what a normal, decent hotel costs there)
  - "Best rated value": highest rating among places within 1.3x of the mid-range price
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


# Amenities worth showing on a card, Booking.com-style (Google lists 20-40 per hotel)
PERKS = [("Free breakfast", ["free breakfast"]),
         ("Pool", ["pool"]), ("Beach access", ["beach access"]), ("Free Wi-Fi", ["free wi-fi"]),
         ("Free parking", ["free parking"]), ("Airport shuttle", ["airport shuttle"]),
         ("Kitchen", ["kitchen"]), ("Fitness center", ["fitness"])]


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
    am = " | ".join(p.get("amenities") or []).lower()
    perks = [label for label, words in PERKS if any(w in am for w in words)]
    return {
        "name": p.get("name"),
        "type": p.get("type") or "hotel",
        "per_night": round(night),
        "total": round(total),
        "rating": p.get("overall_rating"),
        "reviews": p.get("reviews"),
        "stars": p.get("extracted_hotel_class") or p.get("hotel_class"),
        "image": img,
        "perks": perks[:4],
        "location_rating": p.get("location_rating"),
        "deal": p.get("deal_description") or p.get("deal"),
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
        "hotel_class": "3,4",  # mid-range hotels, not hostels or luxury
        "rating": "8",         # 4.0+ only, so "cheapest" isn't a dump
        "api_key": SERPAPI_KEY,
    }
    return http.get_json(SEARCH, params, timeout=60)


def parse(resp: dict, city: str, country: str, checkin: str, checkout: str) -> dict:
    props = [x for x in (_pick(p, city, country, checkin, checkout) for p in resp.get("properties") or []) if x and plausible(x)]
    out = {"t": int(time.time()), "adults": ADULTS, "picks": [],
           "search_url": google_hotels_url(city, country, checkin, checkout)}
    if not props:
        return out
    by_price = sorted(props, key=lambda x: x["total"])
    budget = by_price[0]
    budget["pick"] = "Budget pick"
    out["picks"].append(budget)
    if len(by_price) >= 3:
        mid = by_price[len(by_price) // 2]
        mid["pick"] = "Mid-range pick"
        out["picks"].append(mid)
        pool = [x for x in props if x is not budget and x is not mid and x["total"] <= mid["total"] * 1.3 and x.get("rating")]
        if pool:
            best = max(pool, key=lambda x: (x["rating"], x.get("reviews") or 0))
            if (best.get("rating") or 0) > max(budget.get("rating") or 0, mid.get("rating") or 0):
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
    from . import hotel_rates
    cache = load()
    rates = hotel_rates.load()
    made = 0
    eligible = [d for d in deals if d.get("trip") == "RT" and d.get("depart") and d.get("return")
                and d.get("city") and 2 <= (d.get("nights") or 0) <= 21]
    for d in eligible:  # free re-use first
        k = stay_key(d["city"], d.get("country", ""), d["depart"], d["return"])
        if k in cache:
            cache[k].setdefault("city_code", d["dest_city"])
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
            cache[k]["city_code"] = d["dest_city"]
            apply(d, cache[k])
            p = cache[k]["picks"]
            log(f"  Hotels {d['city']} {d['depart']}→{d['return']}: "
                + (f"{p[0]['name']} ${p[0]['total']} total (${p[0]['per_night']}/night)" if p else "no properties"))
        guard.save()
    save(cache)
    for v in cache.values():  # every real search teaches us what hotels cost in that city
        if v.get("city_code"):
            hotel_rates.record(rates, v["city_code"], v)
    hotel_rates.save(rates)
    with_stay = sum(1 for d in deals if d.get("stay"))
    log(f"  Hotels: {made} new search(es), {with_stay} trip(s) with a stay price")
    return made
