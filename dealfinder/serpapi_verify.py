"""SerpApi Google Flights: live-price verification of the top candidates only.

Free plan = 250 searches/month. BudgetGuard enforces a hard ceiling two ways:
  1. a local counter in data/serpapi_budget.json (per calendar month), and
  2. SerpApi's own Account API (free; does not count) → plan_searches_left.
A search is only made if BOTH say there is room.
"""
from __future__ import annotations

import datetime as dt
import json
import time

from . import http
from .config import (DATA_DIR, SERPAPI_HOTELS_PER_DAY, SERPAPI_KEY, SERPAPI_PER_DAY, SERPAPI_REVERIFY_HOURS,
                     SERPAPI_SAFETY_MARGIN, SERPAPI_SOFT_CAP)

SEARCH = "https://serpapi.com/search.json"
ACCOUNT = "https://serpapi.com/account.json"
BUDGET_FILE = DATA_DIR / "serpapi_budget.json"


class BudgetGuard:
    def __init__(self, soft_cap: int = SERPAPI_SOFT_CAP, per_day: int = SERPAPI_PER_DAY,
                 hotels_per_day: int = SERPAPI_HOTELS_PER_DAY):
        self.soft_cap = soft_cap
        self.per_day = per_day                # flight checks
        self.hotels_per_day = hotels_per_day  # hotel searches
        self.state = self._load()
        self.account_left: int | None = None

    @staticmethod
    def _month() -> str:
        return dt.datetime.utcnow().strftime("%Y-%m")

    @staticmethod
    def _day() -> str:
        return dt.datetime.utcnow().strftime("%Y-%m-%d")

    def _load(self) -> dict:
        s = json.loads(BUDGET_FILE.read_text()) if BUDGET_FILE.exists() else {}
        if s.get("month") != self._month():
            s = {"month": self._month(), "used": 0, "days": {}, "verified": s.get("verified", {})}
        s.setdefault("days", {})
        s.setdefault("hotel_days", {})
        s.setdefault("verified", {})
        return s

    def save(self) -> None:
        # prune verification memory older than 7 days
        cutoff = time.time() - 7 * 86400
        self.state["verified"] = {k: v for k, v in self.state["verified"].items() if v.get("t", 0) > cutoff}
        BUDGET_FILE.write_text(json.dumps(self.state, indent=1))

    def refresh_account(self) -> int | None:
        """Free call. Returns searches left on SerpApi's side (None if unavailable)."""
        try:
            acct = http.get_json(ACCOUNT, {"api_key": SERPAPI_KEY})
            self.account_left = int(acct.get("total_searches_left", acct.get("plan_searches_left")))
        except Exception:
            self.account_left = None
        return self.account_left

    @property
    def used_today(self) -> int:
        return self.state["days"].get(self._day(), 0)

    @property
    def hotels_today(self) -> int:
        return self.state["hotel_days"].get(self._day(), 0)

    def remaining(self, kind: str = "flight") -> int:
        daily = (self.per_day - self.used_today) if kind == "flight" else (self.hotels_per_day - self.hotels_today)
        local = min(self.soft_cap - self.state["used"], daily)
        if self.account_left is None:
            # If we can't confirm with SerpApi, be conservative: allow nothing.
            return 0
        return max(0, min(local, self.account_left - SERPAPI_SAFETY_MARGIN))

    def record(self, kind: str = "flight") -> None:
        self.state["used"] += 1  # monthly total covers both kinds
        if kind == "flight":
            self.state["days"][self._day()] = self.used_today + 1
        else:
            self.state["hotel_days"][self._day()] = self.hotels_today + 1
        if self.account_left is not None:
            self.account_left -= 1

    def recently_verified(self, key: str) -> dict | None:
        v = self.state["verified"].get(key)
        if v and time.time() - v["t"] < SERPAPI_REVERIFY_HOURS * 3600:
            return v
        return None

    def remember(self, key: str, result: dict | None) -> None:
        self.state["verified"][key] = {"t": int(time.time()), "result": result}


def fare_key(f: dict) -> str:
    return f"{f['origin']}-{f['dest']}-{f['trip']}-{f['depart']}-{f.get('return') or ''}"


def search(f: dict) -> dict:
    params = {
        "engine": "google_flights",
        "departure_id": f["origin"],
        "arrival_id": f["dest"],
        "outbound_date": f["depart"],
        "type": "2" if f["trip"] == "OW" else "1",
        "currency": "USD",
        "hl": "en",
        "gl": "us",
        "adults": "1",
        "sort_by": "2",  # by price
        "api_key": SERPAPI_KEY,
    }
    if f["trip"] == "RT":
        params["return_date"] = f["return"]
    return http.get_json(SEARCH, params, timeout=60)


def parse(resp: dict) -> dict | None:
    """Cheapest itinerary + Google's own 'typical price' range."""
    options = (resp.get("best_flights") or []) + (resp.get("other_flights") or [])
    options = [o for o in options if o.get("price")]
    insights = resp.get("price_insights") or {}
    if not options:
        return {"price": None, "typical_range": insights.get("typical_price_range"),
                "price_level": insights.get("price_level")}
    best = min(options, key=lambda o: o["price"])
    legs = best.get("flights") or []
    airlines = sorted({l.get("airline") for l in legs if l.get("airline")})
    return {
        "price": best["price"],
        "airline": ", ".join(airlines),
        "stops": max(0, len(legs) - 1),
        "duration_min": best.get("total_duration"),
        "depart_time": ((legs[0].get("departure_airport") or {}).get("time") or "")[11:16] or None if legs else None,
        "typical_range": insights.get("typical_price_range"),
        "price_level": insights.get("price_level"),
        "google_flights_url": (resp.get("search_metadata") or {}).get("google_flights_url"),
    }


def verify(candidates: list[dict], guard: BudgetGuard, log=print, allow_paid: bool = True) -> int:
    """Mutates candidates in place with live data. Returns # of paid searches made.
    Results from the last 48h are always re-applied for free, even when allow_paid=False."""
    made = 0
    # Re-apply recent verifications for free first
    todo = []
    for f in candidates:
        prev = guard.recently_verified(fare_key(f))
        if prev:
            apply(f, prev["result"], prev["t"])
        else:
            todo.append(f)
    reused = len(candidates) - len(todo)
    if reused:
        log(f"  SerpApi: re-applied {reused} live check(s) from the last {SERPAPI_REVERIFY_HOURS}h (free)")
    if not allow_paid or not SERPAPI_KEY:
        log("  SerpApi: no new paid searches this run")
        guard.save()
        return 0
    guard.refresh_account()
    log(f"  SerpApi budget: used {guard.state['used']}/{guard.soft_cap} this month, "
        f"{guard.used_today}/{guard.per_day} today, account says {guard.account_left} left")
    for f in todo:
        if guard.remaining() <= 0:
            break
        try:
            resp = search(f)
        except Exception as e:
            log(f"  ! SerpApi {fare_key(f)}: {e}")
            continue
        meta = resp.get("search_metadata") or {}
        # Only successful, non-cached searches count; count anything that wasn't an error.
        if meta.get("status") == "Success":
            guard.record()
            made += 1
        result = parse(resp)
        guard.remember(fare_key(f), result)
        apply(f, result, int(time.time()))
        log(f"  SerpApi {fare_key(f)}: cached ${f.get('cached_price')} → live "
            f"{'$' + str(result['price']) if result and result.get('price') else 'no flights'}")
    guard.save()
    return made


def apply(f: dict, result: dict | None, t: int) -> None:
    if not result:
        return
    f["typical_range"] = result.get("typical_range")
    f["price_level"] = result.get("price_level")
    if result.get("price"):
        f["cached_price"] = f.get("cached_price", f["price"])
        f["price"] = result["price"]
        f["verified"] = True
        f["verified_at"] = t
        if result.get("airline"):
            f["airline_name"] = result["airline"]
        if result.get("stops") is not None:
            f["stops"] = result["stops"]
        if result.get("duration_min"):
            f["duration_min"] = result["duration_min"]
        # times must match the live itinerary, not the cached one (Google's return leg isn't known)
        f["depart_time"] = result.get("depart_time")
        f["return_time"] = None
        if result.get("google_flights_url"):
            f["link"] = result["google_flights_url"]
    else:
        f["verified"] = False
        f["verify_failed"] = True
