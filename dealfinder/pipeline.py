"""Phases 2+: enrich → baseline → score → verify → photos → write site data."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import time

from . import geo, history, hotels, photos, scoring, seen, serpapi_verify, travelpayouts
from .config import EXCLUDE_COUNTRIES, ORIGINS, PRICE_OLD_DAYS, PRICE_STALE_DAYS, SITE_DATA_DIR, TRAVELPAYOUTS_TOKEN

MAX_OUTPUT = 240
MAX_PER_CITY = 3
BOOTSTRAP_MAX_PER_RUN = 450


def enrich(f: dict) -> dict | None:
    o = ORIGINS.get(f["origin_group"]) or ORIGINS.get(f["origin"])
    if not o:
        return None  # Minnesota departures only
    f["origin_kind"] = o["kind"]
    f["origin_name"] = o["name"]
    if f.get("dest"):
        info = geo.city_info(f["dest"])
        if not info or info["country_code"] in EXCLUDE_COUNTRIES:
            return None
        f["dest_city"] = info["code"]
        f.update({"city": info["name"], "country": info["country"], "region": info["region"],
                  "lat": info["lat"], "lon": info["lon"]})
    else:
        f.update({"city": f.get("dest_text") or "?", "country": "", "region": "Other",
                  "lat": None, "lon": None})
    if f.get("airline") and not f.get("airline_name"):
        f["airline_name"] = geo.airline_name(f["airline"])
    # don't show trips to your own metro (MSP→MSP city)
    home_cities = {geo.city_code(c) for c in ORIGINS}
    if f.get("dest_city") in home_cities:
        return None
    return f


def best_per_route_month(fares: list[dict]) -> list[dict]:
    best: dict[tuple, dict] = {}
    for f in fares:
        k = (f["origin"], f["dest_city"], f["trip"], (f.get("depart") or "")[:7])
        if k not in best or f["price"] < best[k]["price"]:
            best[k] = f
    return list(best.values())


def deal_id(f: dict) -> str:
    raw = f"{f['source']}|{f['origin']}|{f.get('dest_city')}|{f['trip']}|{f.get('depart')}|{f.get('return')}|{f.get('link','')[:80]}"
    return hashlib.sha1(raw.encode()).hexdigest()[:10]


def rescore(f: dict, hist: dict, mins: dict) -> None:
    key = history.route_key(f["origin"], f.get("dest_city") or "?", f["trip"])
    b, src, pts = scoring.pick_baseline(f, history.baseline(hist, key), mins.get(key))
    scoring.score(f, b, src, pts)


TOP_FRESH = 20  # prices older than PRICE_OLD_DAYS never make the top 20


def select_output(fares: list[dict]) -> list[dict]:
    fares = sorted(fares, key=lambda f: -f["score"])
    fresh = [f for f in fares if (scoring.price_age_days(f) or 0) <= PRICE_OLD_DAYS]
    old = [f for f in fares if (scoring.price_age_days(f) or 0) > PRICE_OLD_DAYS]
    fares = fresh[:TOP_FRESH] + sorted(fresh[TOP_FRESH:] + old, key=lambda f: -f["score"])
    out, per_city = [], {}
    for f in fares:
        c = f.get("dest_city") or f.get("city")
        if per_city.get(c, 0) >= MAX_PER_CITY and f["label"] == "fare":
            continue
        per_city[c] = per_city.get(c, 0) + 1
        out.append(f)
        if len(out) >= MAX_OUTPUT:
            break
    return out


PUBLIC_FIELDS = ["id", "source", "origin", "origin_name", "origin_kind", "dest", "dest_city", "city",
                 "country", "region", "lat", "lon", "trip", "price", "cached_price", "depart", "return",
                 "nights", "airline", "airline_name", "stops", "return_stops", "duration_min", "link",
                 "verified", "verified_at", "verify_failed", "price_level", "baseline", "baseline_source",
                 "baseline_points", "pct_below", "label", "score", "miles", "per_1000mi", "headline",
                 "published", "origin_text", "dest_text", "stay", "trip_total_pp",
                 "typical_range", "by_month", "history", "hotel_night",
                 "depart_time", "return_time", "student_fit", "price_seen"]


def run(tp: list[dict], rss: list[dict], args, log=print) -> int:
    t0 = time.time()
    log("== Scoring")
    fares = [f for f in (enrich(f) for f in tp) if f]
    cands = best_per_route_month(fares)
    log(f"  {len(fares)} fares → {len(cands)} route-month candidates")

    hist = history.load()
    today = dt.date.today().isoformat()

    # How old is each price? The fare API's found_at where it has one, else our own first-seen.
    seen_db = seen.load()
    found = {}
    if TRAVELPAYOUTS_TOKEN and not getattr(args, "no_found_at", False):
        log("  checking when each price was found")
        found = travelpayouts.found_at_index(log=log)
    seen_now = int(time.time())
    seen.stamp(cands, seen_db, found, seen_now)
    log(f"  price age: {sum(1 for f in cands if f.get('price_seen_src') == 'found')} from the fare API, "
        f"{sum(1 for f in cands if f.get('price_seen_src') == 'first_seen')} from our own tracking")

    # Baseline bootstrap for routes without enough history
    need = sorted({(f["origin"], f["dest_city"], f["trip"] == "OW") for f in cands
                   if history.baseline(hist, history.route_key(f["origin"], f["dest_city"], f["trip"]))[1]
                   < scoring.HISTORY_MIN_DAYS})
    # longest routes first (international deals matter most)
    need.sort(key=lambda r: -(geo.distance_miles(r[0], r[1]) or 0))
    mins: dict = {}
    if TRAVELPAYOUTS_TOKEN and need:
        log(f"  bootstrapping baselines for {min(len(need), BOOTSTRAP_MAX_PER_RUN)} of {len(need)} routes "
            f"(cached 7 days)")
        mins = travelpayouts.bootstrap_baselines(need[:BOOTSTRAP_MAX_PER_RUN], log=log)

    for f in cands:
        rescore(f, hist, mins)

    # Verify the best candidates with live prices (budget-guarded)
    if True:  # always re-apply recent live checks; only paid searches are optional
        log("== Live verification (SerpApi)")
        pool, picked = [], set()
        for f in sorted(cands, key=lambda f: -f["score"]):
            rk = (f["origin"], f["dest_city"], f["trip"])
            if rk in picked or f["pct_below"] is None:
                continue
            picked.add(rk)
            pool.append(f)
            if len(pool) >= 30:
                break
        # Spend live checks on the newest promising prices first: old ones are probably gone.
        pool.sort(key=lambda f: ((scoring.price_age_days(f) or 0) > PRICE_STALE_DAYS, -f["score"]))
        guard = serpapi_verify.BudgetGuard()
        if getattr(args, "verify_max", None) is not None:
            guard.per_day = min(guard.per_day, guard.used_today + args.verify_max)
        serpapi_verify.verify(pool, guard, log=log, allow_paid=not getattr(args, "no_verify", False))
        for f in pool:
            if f.get("verified") or f.get("verify_failed"):
                rescore(f, hist, mins)

        log("== Where to stay (SerpApi Google Hotels)")
        if getattr(args, "hotels_max", None) is not None:
            guard.hotels_per_day = min(guard.hotels_per_day, guard.hotels_today + args.hotels_max)
        hotels.enrich(cands, guard, allow_paid=not getattr(args, "no_verify", False), log=log)

    # RSS deals: compare against our history for the same route if we have it
    for d in rss:
        d = enrich(d)
        if not d:
            continue
        rescore(d, hist, mins)
        d["score"] += 15  # human-curated deal bonus
        cands.append(d)

    for f in cands:
        f["id"] = deal_id(f)

    out = select_output(cands)

    # Context for each deal's detail view: cheapest month to go + our own price history
    log("== Price context (cheapest month, history)")
    this_month = dt.date.today().strftime("%Y-%m")
    routes = sorted({(f["origin"], f["dest_city"], f["trip"] == "OW") for f in out
                     if f.get("source") == "Travelpayouts" and f.get("dest_city")})
    mp = travelpayouts.month_prices(routes, log=log) if TRAVELPAYOUTS_TOKEN else {}
    for f in out:
        if not f.get("dest_city"):
            continue
        key = history.route_key(f["origin"], f["dest_city"], f["trip"])
        bm = {m: round(v) for m, v in sorted((mp.get(key) or {}).items()) if m >= this_month}
        if len(bm) >= 2:
            f["by_month"] = bm
        series = [[d, v["min"]] for d, v in sorted((hist.get(key) or {}).items())][-45:]
        if len(series) >= 2:
            f["history"] = series
    # Nightly hotel rate for every round trip (for the "include hotel" switch on the site)
    from . import hotel_rates
    rates = hotel_rates.load()
    for f in out:
        if f["trip"] == "RT" and f.get("dest_city") and f.get("nights"):
            f["hotel_night"] = hotel_rates.nightly(rates, f["dest_city"], f.get("region"))
    log(f"  hotel nightly rates: {sum(1 for f in out if (f.get('hotel_night') or {}).get('src') == 'city')} from real "
        f"searches, {sum(1 for f in out if (f.get('hotel_night') or {}).get('src') == 'estimate')} estimated")
    log(f"  {sum(1 for f in out if f.get('by_month'))} deals with a by-month chart, "
        f"{sum(1 for f in out if f.get('history'))} with price history")

    log("== Photos")
    cities = []
    for f in out:
        if f.get("dest_city") and (f["dest_city"], f["city"], f["country"]) not in cities:
            cities.append((f["dest_city"], f["city"], f["country"]))
    pcache = photos.ensure(cities, log=log)

    deals = []
    for f in out:
        d = {k: f.get(k) for k in PUBLIC_FIELDS if f.get(k) is not None}
        p = pcache.get(f.get("dest_city") or "")
        if p:
            d["photo"] = p
        deals.append(d)

    history.record(hist, fares, today)
    history.save(hist)
    seen.record(seen_db, fares, seen_now)
    seen.save(seen_db, seen_now)

    meta = {
        "generated_at": dt.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        "origins": ORIGINS,
        "counts": {
            "travelpayouts_fares": len(tp),
            "candidates": len(cands),
            "rss_deals": len(rss),
            "deals": sum(1 for d in deals if d.get("label") == "deal"),
            "mistakes": sum(1 for d in deals if d.get("label") == "mistake"),
            "verified": sum(1 for d in deals if d.get("verified")),
        },
        "routes_tracked": len(hist),
        "history_days": max((len(v) for v in hist.values()), default=0),
        "serpapi": {k: v for k, v in json.loads(serpapi_verify.BUDGET_FILE.read_text()).items()
                    if k in ("month", "used")} if serpapi_verify.BUDGET_FILE.exists() else {},
        "runtime_s": round(time.time() - t0, 1),
    }
    SITE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    (SITE_DATA_DIR / "deals.json").write_text(json.dumps({"meta": meta, "deals": deals},
                                                         separators=(",", ":")))

    log("== Royal Caribbean cruises")
    from . import cruises
    try:
        cruises.build(log=log, fares=fares)
    except Exception as e:  # cruises must never break the flight deals
        log(f"  ! cruises: {e}")

    from . import alerts
    from .config import ALERTS_ENABLED
    log("== Alerts")
    if ALERTS_ENABLED:
        alerts.send(deals, threshold=getattr(args, "alert_score", None) or alerts.ALERT_SCORE, log=log)
    else:
        log("  Alerts are turned off (ALERTS_ENABLED = False in dealfinder/config.py)")

    print(f"\n== Top 25 of {len(deals)} (labels: {meta['counts']['deals']} deals, "
          f"{meta['counts']['mistakes']} possible mistake fares)")
    for f in deals[:25]:
        pct = f"{f['pct_below']*100:+.0f}%" if f.get("pct_below") is not None else "  n/a"
        per = f"${f['per_1000mi']}/1kmi" if f.get("per_1000mi") else ""
        print(f"  {f['score']:>6} {f['label']:<7} {f['origin']:>4}→{(f.get('dest_city') or '?'):<4} "
              f"{f['city'][:20]:<20} ${f['price']:>5} {f['trip']} {f.get('depart',''):<10} "
              f"{pct:>5} vs ${f.get('baseline','?')} ({f.get('baseline_source','')}) {per} "
              f"{'✓' if f.get('verified') else ''}{f['source']}")
    return 0
