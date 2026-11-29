"""Airport/city reference data, distances and regions.

Reference data comes from Travelpayouts' free public data files (no token needed),
compacted into data/places.json and refreshed every 30 days.
"""
from __future__ import annotations

import json
import math
import time
from functools import lru_cache

from . import http
from .config import DATA_DIR

PLACES_FILE = DATA_DIR / "places.json"
REFRESH_SECONDS = 30 * 86400
BASE = "https://api.travelpayouts.com/data/en"

CENTRAL_AMERICA_CARIBBEAN = set(
    "MX GT BZ SV HN NI CR PA CU JM HT DO PR BS BB TT AG DM GD KN LC VC AW CW SX BQ KY TC VG VI BM GP MQ BL MF AI MS".split()
)
SOUTH_AMERICA = set("CO VE EC PE BO BR PY UY AR CL GY SR GF FK".split())
OCEANIA = set("AU NZ FJ PF NC WS TO VU PG GU MP FM MH PW KI SB CK".split())
MIDDLE_EAST = set("AE QA SA OM BH KW JO IL LB SY IQ IR YE TR".split())

REGIONS = ["USA & Canada", "Mexico & Caribbean", "South America", "Europe",
           "Asia", "Middle East", "Africa", "Oceania"]


def _refresh() -> dict:
    airports = http.get_json(f"{BASE}/airports.json", timeout=60)
    cities = http.get_json(f"{BASE}/cities.json", timeout=60)
    countries = http.get_json(f"{BASE}/countries.json", timeout=60)
    airlines = http.get_json(f"{BASE}/airlines.json", timeout=60)
    out = {"fetched": int(time.time()), "airports": {}, "cities": {}, "countries": {}, "airlines": {}}
    for al in airlines:
        if al.get("code") and al.get("name"):
            out["airlines"][al["code"]] = al["name"]
    for c in countries:
        out["countries"][c["code"]] = c.get("name") or c["code"]
    for c in cities:
        co = c.get("coordinates") or {}
        if co.get("lat") is None:
            continue
        out["cities"][c["code"]] = [c.get("name") or c["code"], c.get("country_code"),
                                    round(co["lat"], 4), round(co["lon"], 4), c.get("time_zone") or ""]
    for a in airports:
        co = a.get("coordinates") or {}
        if co.get("lat") is None or not a.get("flightable", True):
            continue
        out["airports"][a["code"]] = [a.get("name") or a["code"], a.get("city_code"),
                                      round(co["lat"], 4), round(co["lon"], 4)]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PLACES_FILE.write_text(json.dumps(out, separators=(",", ":")))
    return out


@lru_cache(maxsize=1)
def places() -> dict:
    if PLACES_FILE.exists():
        data = json.loads(PLACES_FILE.read_text())
        if time.time() - data.get("fetched", 0) < REFRESH_SECONDS and "airlines" in data:
            return data
    try:
        return _refresh()
    except Exception:
        if PLACES_FILE.exists():  # stale is better than nothing
            return json.loads(PLACES_FILE.read_text())
        raise


def city_code(code: str) -> str:
    """Airport or city IATA → city IATA (HND → TYO)."""
    p = places()
    if code in p["airports"]:
        return p["airports"][code][1] or code
    return code


def city_info(code: str) -> dict | None:
    p = places()
    cc = city_code(code)
    c = p["cities"].get(cc)
    if c:
        name, country, lat, lon, tz = c
    elif code in p["airports"]:
        name, _, lat, lon = p["airports"][code]
        country, tz = None, ""
    else:
        return None
    return {"code": cc, "name": name, "country_code": country,
            "country": p["countries"].get(country or "", country or ""),
            "lat": lat, "lon": lon, "region": region_for(country, tz)}


def coords(code: str) -> tuple[float, float] | None:
    p = places()
    if code in p["airports"]:
        a = p["airports"][code]
        return a[2], a[3]
    if code in p["cities"]:
        c = p["cities"][code]
        return c[2], c[3]
    return None


def region_for(country: str | None, tz: str = "") -> str:
    if country in ("US", "CA"):
        return "USA & Canada"
    if country in CENTRAL_AMERICA_CARIBBEAN:
        return "Mexico & Caribbean"
    if country in SOUTH_AMERICA:
        return "South America"
    if country in OCEANIA:
        return "Oceania"
    if country in MIDDLE_EAST:
        return "Middle East"
    prefix = tz.split("/")[0] if tz else ""
    return {"Europe": "Europe", "Asia": "Asia", "Africa": "Africa",
            "Australia": "Oceania", "Pacific": "Oceania",
            "Atlantic": "Europe", "Indian": "Africa"}.get(prefix, "Other")


def haversine_miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def distance_miles(origin: str, dest: str) -> float | None:
    a, b = coords(origin), coords(dest)
    if not a or not b:
        return None
    return haversine_miles(a, b)


def airline_name(code: str) -> str:
    return places().get("airlines", {}).get(code, code)
