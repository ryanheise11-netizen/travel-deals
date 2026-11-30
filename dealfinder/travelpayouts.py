"""Travelpayouts / Aviasales Data API: broad, cheap sweep of cached prices.

Docs (read 2026-11-29): support.travelpayouts.com/hc/en-us/articles/203956163
  GET /aviasales/v3/prices_for_dates   origin-only = "everywhere"
  GET /aviasales/v3/grouped_prices     group_by=month → monthly minimums (baseline bootstrap)
Defaults are currency=RUB and market=ru, so both are always set explicitly.
"""
from __future__ import annotations

import datetime as dt
import json
import time

from . import http
from .config import DATA_DIR, MONTHS_AHEAD, ORIGINS, TRAVELPAYOUTS_TOKEN

API = "https://api.travelpayouts.com/aviasales/v3"
BASELINE_CACHE = DATA_DIR / "tp_baselines.json"
BASELINE_TTL = 7 * 86400


def _headers() -> dict:
    if not TRAVELPAYOUTS_TOKEN:
        raise RuntimeError("TRAVELPAYOUTS_TOKEN is not set")
    return {"X-Access-Token": TRAVELPAYOUTS_TOKEN}


def months(n: int = MONTHS_AHEAD, today: dt.date | None = None) -> list[str]:
    """Departure months to sweep: from next month (this month's near-term fares are
    rarely deals and mostly gone) up to n months out. Includes the current month if
    it's still early (before the 20th)."""
    today = today or dt.date.today()
    out = []
    y, m = today.year, today.month
    if today.day < 20:
        out.append(f"{y:04d}-{m:02d}")
    while len(out) < n:
        m += 1
        if m > 12:
            y, m = y + 1, 1
        out.append(f"{y:04d}-{m:02d}")
    return out


def _normalize(row: dict, origin: str, one_way: bool) -> dict | None:
    try:
        price = float(row["price"])
    except (KeyError, TypeError, ValueError):
        return None
    dep = (row.get("departure_at") or "")[:10]
    ret = (row.get("return_at") or "")[:10] if not one_way else ""
    if not dep or (not one_way and not ret):
        return None
    link = row.get("link") or ""
    return {
        "source": "Travelpayouts",
        "origin": row.get("origin_airport") or origin,
        "origin_group": origin,
        "dest": row.get("destination_airport") or row.get("destination"),
        "dest_city": row.get("destination"),
        "trip": "OW" if one_way else "RT",
        "price": round(price),
        "depart": dep,
        "return": ret,
        # local departure times ("2027-01-16T07:15:00-06:00" → "07:15")
        "depart_time": (row.get("departure_at") or "")[11:16] or None,
        "return_time": ((row.get("return_at") or "")[11:16] or None) if not one_way else None,
        "airline": row.get("airline") or "",
        "flight_number": str(row.get("flight_number") or ""),
        "stops": row.get("transfers"),
        "return_stops": row.get("return_transfers") if not one_way else None,
        "duration_min": row.get("duration_to") or row.get("duration"),
        "link": f"https://www.aviasales.com{link}" if link.startswith("/") else link,
        "verified": False,
    }


def sweep_origin(origin: str, month: str, one_way: bool, limit: int = 1000) -> list[dict]:
    params = {
        "origin": origin,
        "departure_at": month,
        "one_way": "true" if one_way else "false",
        "direct": "false",
        "sorting": "price",
        "unique": "false",
        "currency": "usd",
        "market": "us",
        "limit": limit,
        "page": 1,
    }
    data = http.get_json(f"{API}/prices_for_dates", params, _headers())
    if not data.get("success", True):
        raise RuntimeError(f"Travelpayouts error: {str(data)[:200]}")
    rows = data.get("data") or []
    out = []
    for r in rows:
        n = _normalize(r, origin, one_way)
        if n:
            out.append(n)
    return out


def sweep(origins: list[str] | None = None, month_list: list[str] | None = None,
          log=print) -> list[dict]:
    """Every origin × month × (round trip, one way). ~90 calls; rate limit is 600/min."""
    origins = origins or list(ORIGINS)
    month_list = month_list or months()
    fares: list[dict] = []
    for o in origins:
        count = 0
        for m in month_list:
            for ow in (False, True):
                try:
                    got = sweep_origin(o, m, ow)
                    fares.extend(got)
                    count += len(got)
                except Exception as e:  # keep going; one bad call shouldn't kill the run
                    log(f"  ! Travelpayouts {o} {m} {'OW' if ow else 'RT'}: {e}")
                time.sleep(0.15)
        log(f"  Travelpayouts {o}: {count} fares")
    return fares


# --- Baseline bootstrap ---------------------------------------------------------

def _load_cache() -> dict:
    if BASELINE_CACHE.exists():
        return json.loads(BASELINE_CACHE.read_text())
    return {}


def _grouped(origin: str, dest_city: str, one_way: bool, cache: dict) -> dict:
    """Cheapest cached price per departure month on this route ({"2027-01": 412.0}). Cached 7 days."""
    key = f"{origin}-{dest_city}-{'OW' if one_way else 'RT'}"
    hit = cache.get(key)
    if hit and "by_month" in hit and time.time() - hit["t"] < BASELINE_TTL:
        return hit["by_month"]
    params = {"origin": origin, "destination": dest_city, "group_by": "month",
              "currency": "usd", "market": "us", "direct": "false"}
    if not one_way:
        # grouped_prices treats a missing return_at as one-way; trip duration
        # bounds force round-trip results.
        params.update({"min_trip_duration": 2, "max_trip_duration": 30})
    try:
        data = http.get_json(f"{API}/grouped_prices", params, _headers())
        by_month = {m[:7]: float(r["price"]) for m, r in (data.get("data") or {}).items() if r.get("price")}
    except Exception:
        by_month = {}
    cache[key] = {"t": int(time.time()), "by_month": by_month, "prices": sorted(by_month.values())}
    return by_month


def monthly_minimums(origin: str, dest_city: str, one_way: bool, cache: dict) -> list[float]:
    """Cheapest cached price for each upcoming month on this route. Cached for 7 days."""
    return sorted(_grouped(origin, dest_city, one_way, cache).values())


def month_prices(routes: list[tuple[str, str, bool]], log=print) -> dict:
    """For the site's "cheapest month to go" chart. routes: (origin, dest_city, one_way)."""
    cache = _load_cache()
    out = {}
    for origin, dest_city, ow in routes:
        fresh = cache.get(f"{origin}-{dest_city}-{'OW' if ow else 'RT'}", {}).get("by_month") is None
        out[f"{origin}-{dest_city}-{'OW' if ow else 'RT'}"] = _grouped(origin, dest_city, ow, cache)
        if fresh:
            time.sleep(0.1)
    BASELINE_CACHE.write_text(json.dumps(cache, separators=(",", ":")))
    return out


def bootstrap_baselines(routes: list[tuple[str, str, bool]], log=print) -> dict:
    """routes: (origin, dest_city, one_way). Returns {route_key: [monthly mins]}."""
    cache = _load_cache()
    out = {}
    for origin, dest_city, ow in routes:
        out[f"{origin}-{dest_city}-{'OW' if ow else 'RT'}"] = monthly_minimums(origin, dest_city, ow, cache)
        time.sleep(0.1)
    BASELINE_CACHE.write_text(json.dumps(cache, separators=(",", ":")))
    return out


# --- When each price was found ----------------------------------------------------

def found_at_index(origins: list[str] | None = None, log=print, pages: int = 3) -> dict:
    """The v3 prices_for_dates rows don't say when a price was found; the older
    /v2/prices/latest endpoint does (found_at, UTC). Returns {seen.key: epoch seconds}.
    ~18 calls; a failure just means we fall back to our own first-seen tracking."""
    out: dict[str, int] = {}
    for o in origins or list(ORIGINS):
        for ow in (False, True):
            for page in range(1, pages + 1):
                params = {"origin": o, "currency": "usd", "period_type": "year", "one_way": str(ow).lower(),
                          "limit": 1000, "page": page, "sorting": "price", "show_to_affiliates": "true"}
                try:
                    rows = http.get_json("https://api.travelpayouts.com/v2/prices/latest", params, _headers()).get("data") or []
                except Exception as e:
                    log(f"  ! found_at {o} {'OW' if ow else 'RT'} p{page}: {e}")
                    break
                for r in rows:
                    fa, dep = r.get("found_at"), r.get("depart_date")
                    if not fa or not dep:
                        continue
                    try:
                        t = int(dt.datetime.fromisoformat(fa[:19]).replace(tzinfo=dt.timezone.utc).timestamp())
                    except ValueError:
                        continue
                    k = "|".join([o, r.get("destination") or "?", "OW" if ow else "RT", dep[:10],
                                  "" if ow else (r.get("return_date") or "")[:10]])
                    out[k] = max(out.get(k, 0), t)
                if len(rows) < 1000:
                    break
                time.sleep(0.15)
    log(f"  found_at times for {len(out)} route+dates")
    return out
