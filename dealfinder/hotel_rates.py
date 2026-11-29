"""Nightly hotel price per destination, for the site's "include hotel in price" switch.

Only a few trips per update get a real Google Hotels search (SerpApi budget), so every
round trip gets a nightly rate from the best source available:
  1. "live"      the trip's own Google Hotels search (exact dates)
  2. "city"      real searches for the same city in the last 120 days (other dates)
  3. "estimate"  the rough table below

The table is a rough guide to a typical mid-range (3-4 star, rated 4.0+) double room in
USD per night. Budget is about 60% of that. It's a starting point only. Real searches
replace it city by city as the site runs, and the site labels which source it used.
"""
from __future__ import annotations

import json
import statistics
import time

from . import geo
from .config import DATA_DIR

RATES_FILE = DATA_DIR / "hotel_rates.json"
KEEP_DAYS = 120
BUDGET_SHARE = 0.6

REGION_MID = {
    "USA & Canada": 160, "Mexico & Caribbean": 150, "Europe": 140, "Asia": 90,
    "Middle East": 130, "Africa": 100, "South America": 90, "Oceania": 170, "Other": 130,
}
COUNTRY_MID = {
    # Europe
    "GB": 170, "IE": 170, "CH": 220, "IS": 200, "NO": 170, "DK": 170, "SE": 140, "FI": 130, "FR": 150,
    "NL": 160, "BE": 130, "DE": 120, "AT": 130, "IT": 140, "ES": 120, "PT": 110, "GR": 110, "HR": 110,
    "PL": 80, "CZ": 90, "HU": 85, "RO": 75, "BG": 65, "TR": 80, "EE": 95, "LV": 85, "LT": 85,
    # Americas
    "MX": 110, "BS": 260, "JM": 170, "DO": 120, "AW": 260, "BB": 230, "CR": 120, "PA": 100, "GT": 80,
    "BR": 90, "AR": 70, "CL": 100, "PE": 80, "CO": 70, "EC": 75, "CA": 160,
    # Asia & Pacific
    "JP": 130, "KR": 110, "SG": 190, "HK": 160, "TW": 100, "CN": 80, "TH": 60, "VN": 50, "ID": 70,
    "PH": 70, "MY": 60, "IN": 60, "LK": 60, "NP": 45, "AU": 160, "NZ": 150, "FJ": 180, "PF": 300,
    # Middle East & Africa
    "AE": 160, "IL": 220, "QA": 150, "JO": 100, "OM": 120, "SA": 120,
    "ZA": 90, "MA": 80, "EG": 70, "KE": 110, "TZ": 120, "NG": 120, "GH": 110,
}
CITY_MID = {  # pricey (or cheap) cities that differ a lot from their country
    "NYC": 260, "SFO": 230, "BOS": 230, "WAS": 210, "CHI": 190, "LAX": 200, "SEA": 200, "MIA": 210,
    "SAN": 190, "HNL": 280, "OGG": 300, "KOA": 260, "LIH": 280, "SJU": 200, "NAS": 280, "CUN": 170,
    "LAS": 140, "ORL": 130, "DEN": 150, "AUS": 170, "NSH": 200, "BNA": 200, "MSY": 170, "PHX": 150,
    "LON": 220, "PAR": 210, "AMS": 200, "REK": 230, "ZRH": 260, "GVA": 250, "VCE": 220, "DUB": 200,
    "MIL": 170, "ROM": 160, "BCN": 160, "TYO": 150, "SEL": 120, "BKK": 70, "DXB": 160,
}


def load() -> dict:
    return json.loads(RATES_FILE.read_text()) if RATES_FILE.exists() else {}


def save(rates: dict) -> None:
    cutoff = time.time() - KEEP_DAYS * 86400
    rates = {c: [r for r in v if r["t"] > cutoff] for c, v in rates.items()}
    RATES_FILE.write_text(json.dumps({c: v for c, v in rates.items() if v}, separators=(",", ":"), sort_keys=True))


def record(rates: dict, city_code: str, stay: dict) -> None:
    """Remember a real search's nightly prices for this city (budget + mid-range)."""
    from .hotels import plausible
    picks = {p.get("pick"): p for p in stay.get("picks") or [] if plausible(p)}
    b, m = picks.get("Budget pick"), picks.get("Mid-range pick")
    if not b:
        return
    entry = {"t": stay.get("t") or int(time.time()), "budget": b["per_night"], "mid": (m or b)["per_night"],
             "has_mid": bool(m)}
    lst = rates.setdefault(city_code, [])
    if not any(abs(e["t"] - entry["t"]) < 60 and e["budget"] == entry["budget"] for e in lst):
        lst.append(entry)


def estimate(city_code: str, region: str | None) -> dict:
    info = geo.city_info(city_code) or {}
    mid = CITY_MID.get(city_code) or COUNTRY_MID.get(info.get("country_code") or "") \
        or REGION_MID.get(region or info.get("region") or "Other", 130)
    return {"budget": round(mid * BUDGET_SHARE), "mid": mid, "src": "estimate"}


def nightly(rates: dict, city_code: str, region: str | None) -> dict:
    """{budget, mid, src} nightly USD for one room for two."""
    real = rates.get(city_code) or []
    if real:
        b = round(statistics.median(r["budget"] for r in real))
        mids = [r["mid"] for r in real if r.get("has_mid")]
        m = round(statistics.median(mids)) if mids else max(b, estimate(city_code, region)["mid"])
        return {"budget": b, "mid": m, "src": "city", "n": len(real)}
    return estimate(city_code, region)
